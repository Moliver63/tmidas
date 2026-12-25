"""MOMENTUM V2 NA BITGET, EM MODO SECO. Monta as ordens e mostra. NAO ENVIA NADA.

Quem decide e o medidor em papel (momentum_medidor.py): este programa repete na Bitget cada compra e venda dele.

    python executor.py seco [BANCA]      um ciclo: ultimo sinal de segunda, com a conta e os precos de agora. Nao grava
    python executor.py iniciar BANCA     prepara o acompanhamento, com a banca simulada em USDT
    python executor.py agendar           cria a tarefa no Windows, que liga e religa sozinha
    python executor.py rodar             acompanha o medidor nesta janela
    python executor.py status            mostra se esta vivo, posicoes simuladas e travas
    python executor.py religar BANCA     volta a operar depois da trava total
    python executor.py desagendar        remove a tarefa. Os registros ficam
"""
import csv
import json
import logging
import logging.handlers
import os
import shutil
import socket
import sys
import tempfile
import threading
import time
from collections import Counter
from pathlib import Path

import regras
from bitget_leitura import Bolsa, SemMoeda, arredondar, conectar, minimo_usdt

m, medidor = regras.carregar()

PASTA = m.PASTA.with_name("bitget_seco")
MEDIDOR = medidor.PASTA / "estado.json"
PORTA, TAREFA, OLHAR = 47654, "Momentum Bitget Seco", 10
AQUI = Path(__file__).resolve()
log = logging.getLogger("bitget_seco")


def avisar(titulo, texto, pasta=PASTA):
    log.warning("%s: %s", titulo, texto)
    try:
        with open(pasta / "AVISOS.txt", "a", encoding="utf-8") as f:
            f.write(f"{medidor.hora_br(int(time.time() * 1000))} {titulo}: {texto}\n")
    except OSError:
        pass
    if os.name == "nt":
        import ctypes
        threading.Thread(target=lambda: ctypes.windll.user32.MessageBoxW(0, texto, titulo, 0x40030), daemon=True).start()


# ---------------- CARTEIRA SIMULADA ----------------
class Carteira:
    """Aplica as decisoes do medidor a banca simulada, com contratos, precos e taxas da Bitget."""

    def __init__(self, bolsa, pasta=PASTA, banca=None, avisar=avisar, gravar=True):
        self.x, self.pasta, self.avisar, self.gravar = bolsa, pasta, avisar, gravar
        self.arq = pasta / "estado.json"
        self.e = None if banca is not None else self._abrir()
        if self.e is None:
            if banca is None:
                raise SystemExit("PAROU: ainda nao iniciado. Rode: python executor.py iniciar BANCA")
            self.e = {"banca": banca, "caixa": banca, "pos": {}, "reg": [], "fila": [], "lidas": 0, "dia": None, "abertura": banca,
                      "trava_dia": None, "trava_total": None, "eq_seg": None, "slots": {}, "vivo": 0, "travas": []}

    def _abrir(self):
        for p in (self.arq, self.arq.with_suffix(".bak")):
            try:
                return json.loads(p.read_text(encoding="utf-8"))
            except (FileNotFoundError, ValueError):
                continue
        if self.arq.exists():
            raise SystemExit("PAROU: estado.json e a copia estao ilegiveis. Nao recomeco sozinho.")
        return None

    def salvar(self):
        if not self.gravar:
            return
        tmp = self.arq.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.e, ensure_ascii=False), encoding="utf-8")
        if self.arq.exists():
            shutil.copyfile(self.arq, self.arq.with_suffix(".bak"))
        os.replace(tmp, self.arq)

    # ---- saldo e travas
    def equity(self):
        return self.e["caixa"] + sum(p["qtd"] * p["ultimo"] - p["funding"] for p in self.e["pos"].values())

    def marcar(self, t):
        for p in self.e["pos"].values():
            if t // m.HORA * m.HORA > p["fund_ate"]:
                for q, taxa in self.x.funding(p["par"], p["fund_ate"], t):
                    p["funding"] += p["qtd"] * p["ultimo"] * taxa
                    p["fund_ate"] = q
            p["ultimo"] = self.x.preco(p["par"])

    def virar_dia(self, t):
        """A abertura do dia e o saldo as 00:00 UTC, antes das compras de segunda."""
        hoje = t // m.DIA * m.DIA
        if self.e["dia"] != hoje:
            self.marcar(t)
            self.e.update(dia=hoje, abertura=self.equity(), trava_dia=None)
            log.info("dia %s: abertura %.2f", m.dia_txt(hoje), self.e["abertura"])
            self.salvar()

    def conferir_travas(self, t):
        eq, dia = self.equity(), m.dia_txt(t)
        if not self.e["trava_total"] and eq <= self.e["banca"] * (1 - regras.TRAVA_TOTAL):
            self.e["trava_total"] = dia
            self.e["travas"].append([t, "TOTAL", eq])
            self.salvar()
            self.avisar("TRAVA TOTAL", f"A banca simulada caiu para {eq:.2f}, 50% ou mais abaixo dos {self.e['banca']:.2f} iniciais. Fechei tudo na simulacao e parei. Para voltar: python executor.py religar BANCA")
        elif not self.e["trava_total"] and not self.e["trava_dia"] and eq <= self.e["abertura"] * (1 - regras.TRAVA_DIA):
            self.e["trava_dia"] = dia
            self.e["travas"].append([t, "DIA", eq])
            self.salvar()
            self.avisar("LIMITE DO DIA", f"O saldo simulado caiu para {eq:.2f}, 5% ou mais abaixo da abertura ({self.e['abertura']:.2f}). Nao abro posicao ate 00:00 UTC. As abertas seguem a estrategia.")
        if self.e["trava_total"]:
            for s in sorted(self.e["pos"]):
                self.fechar(s, {"quando": t, "devido": t, "moeda": s, "motivo": "trava total de 50%"}, t)

    # ---- registro
    def anotar(self, op, t, situacao, **x):
        r = {"quando": t, "devido": op["devido"], "semana": medidor._segunda_de(op["devido"]), "moeda": op["moeda"], "evento": op.get("evento", "VENDA"),
             "motivo": op["motivo"], "situacao": situacao, "obs": "", **x}
        self.e["reg"].append(r)
        log.info("%s %s: %s%s", r["evento"], r["moeda"], situacao, f" ({r['obs']})" if r["obs"] else "")
        return r

    def divergencia(self, op, t, obs, **x):
        return self.anotar(op, t, "DIVERGENCIA", obs=obs, **x)

    # ---- ordens simuladas
    def ordem(self, op, t, lado, par, c, q, ofertas, esperado, reduzir, funding=0.0):
        preco, feito = medidor.andar_no_livro(ofertas, q)
        obs = ""
        if feito < q:
            obs = f"livro raso: {feito / q * 100:.0f}% atendido"
            if lado == "comprar":
                q = arredondar(c, feito)
            else:
                preco = (preco * feito + float(ofertas[-1][0]) * (q - feito)) / q
        if float(c.get("maxMarketOrderQty") or 0) and q > float(c["maxMarketOrderQty"]):
            obs = (obs + "; " if obs else "") + "acima do maximo por ordem: seria dividida"
        taxa = q * preco * float(c.get("takerFeeRate") or 0.0006)
        pior = (preco / esperado - 1) * (1 if lado == "comprar" else -1) * 1e4 if esperado else None
        self.anotar(op, t, "ORDEM SIMULADA", par=par, lado=lado, tipo="mercado", margem=regras.MARGEM, alavancagem=regras.ALAVANCAGEM, so_reduz=reduzir,
                    qtd=q, esperado=esperado, preco=preco, valor=q * preco, taxa=taxa, funding=funding, bps=pior, atraso_s=(t - op["devido"]) / 1000, obs=obs)
        return q, preco, taxa

    def fechar(self, s, op, t, fracao=1.0):
        p = self.e["pos"][s]
        self.marcar_funding(p, t)
        c = self.x.contratos().get(p["par"], {})
        q = p["qtd"] if fracao >= 1 else arredondar(c, p["qtd"] * fracao)
        if q <= 0:
            return self.divergencia(op, t, "ajuste menor que o passo minimo do contrato")
        esperado = op["preco_papel"] / p["fator"] if op.get("preco_papel") else None
        parte = q / p["qtd"]
        fund = p["funding"] * parte
        ofertas = self.x.livro(p["par"])["bids"] if c.get("symbolStatus") == "normal" else [[p["ultimo"], q]]
        _, preco, taxa = self.ordem(op, t, "vender", p["par"], c, q, ofertas, esperado, True, fund)
        self.e["caixa"] += q * preco - taxa - fund
        if fracao >= 1:
            del self.e["pos"][s]
        else:
            p["qtd"] -= q
            p["funding"] -= fund
        self.salvar()

    def marcar_funding(self, p, t):
        for q, taxa in self.x.funding(p["par"], p["fund_ate"], t):
            p["funding"] += p["qtd"] * p["ultimo"] * taxa
            p["fund_ate"] = q

    def abrir(self, op, t, valor):
        s, minha = op["moeda"], self.e["pos"].get(op["moeda"])
        if self.e["trava_total"]:
            return self.divergencia(op, t, "trava total de 50%")
        if self.e["trava_dia"]:
            return self.divergencia(op, t, "limite de 5% do dia")
        if t - op["devido"] > medidor.ATRASO_MAX:
            return self.divergencia(op, t, f"atraso de {(t - op['devido']) / 60000:.0f} min")
        try:
            c, f = self.x.achar(s)
        except SemMoeda as e:
            return self.divergencia(op, t, str(e))
        par = c["symbol"]
        lado = self.x.ocupados().get(par)
        if lado is not None:
            return self.divergencia(op, t, f"{par} ja tem posicao na conta ({lado}): nao abro", par=par)
        if not minha and any(p["par"] == par for p in self.e["pos"].values()):
            return self.divergencia(op, t, f"{par} ja esta na carteira simulada", par=par)
        livro = self.x.livro(par)
        topo, taxa = float(livro["asks"][0][0]), float(c.get("takerFeeRate") or 0.0006)
        valor = min(valor, self.e["caixa"] / (1 + taxa))
        q = arredondar(c, max(valor, 0) / topo)
        for _ in range(3):                                   # o preco medio sobe com o tamanho: ajusta para caber
            if q <= 0:
                break
            preco, feito = medidor.andar_no_livro(livro["asks"], q)
            if feito < q or q * preco <= valor * 1.000001:
                break
            q = arredondar(c, valor / preco)
        minimo = minimo_usdt(c, topo)
        if q <= 0 or q < float(c.get("minTradeNum") or 0) or q * topo < float(c.get("minTradeUSDT") or 0):
            return self.divergencia(op, t, f"slot em caixa: {valor:.2f} USDT e menos que o minimo de {par} ({minimo:.2f} USDT)", par=par, minimo=minimo)
        q, preco, taxa = self.ordem(op, t, "comprar", par, c, q, livro["asks"], op["preco_papel"] / f if op.get("preco_papel") else None, False)
        self.e["reg"][-1]["minimo"] = minimo
        self.e["caixa"] -= q * preco + taxa
        if minha:
            minha.update(entrada=(minha["entrada"] * minha["qtd"] + q * preco) / (minha["qtd"] + q), qtd=minha["qtd"] + q)
        else:
            self.e["pos"][s] = {"par": par, "fator": f, "qtd": q, "entrada": preco, "ultimo": preco, "funding": 0.0, "fund_ate": t, "desde": t}
        self.salvar()

    # ---- decisoes do medidor
    def aplicar(self, op, t):
        s, minha = op["moeda"], self.e["pos"].get(op["moeda"])
        if m.segunda(op["devido"]) and (self.e["eq_seg"] or [0])[0] != op["devido"]:
            self.marcar(t)
            self.e["eq_seg"] = [op["devido"], self.equity()]    # saldo de referencia, antes das trocas de segunda
        eq = (self.e["eq_seg"] or [0, self.equity()])[1]
        ev = op["evento"]
        if ev == "COMPRA":
            self.abrir(op, t, eq * m.PESO)
        elif ev == "VENDA":
            if minha:
                self.fechar(s, op, t)
            else:
                self.anotar(op, t, "SEM POSICAO", obs="o papel vendeu, aqui nao havia posicao")
        elif ev in ("AUMENTO", "REDUCAO"):
            if not minha:
                return self.divergencia(op, t, "ajuste do papel sem posicao aqui")
            falta = eq * m.PESO - minha["qtd"] * minha["ultimo"]
            if ev == "AUMENTO" and falta > 0:
                self.abrir(op, t, falta)
            elif ev == "REDUCAO" and falta < 0:
                self.fechar(s, op, t, -falta / (minha["qtd"] * minha["ultimo"]))
            else:
                self.divergencia(op, t, "aqui o peso nao pedia ajuste")
        elif ev == "BLOQUEIO":
            self.anotar(op, t, "SLOT EM CAIXA", obs="o proprio papel bloqueou pelo fluxo")
        else:                                                  # NAO EXECUTOU
            self.anotar(op, t, "SLOT EM CAIXA", obs="o papel tambem nao executou: " + op.get("obs", ""))

    def receber(self, ops):
        """Coloca na fila as decisoes novas do medidor."""
        if len(ops) < self.e["lidas"]:
            raise SystemExit("PAROU: o registro do medidor encolheu. Nao sei o que ja foi feito. Nada foi alterado.")
        novas = ops[self.e["lidas"]:]
        if novas:
            campos = ("quando", "devido", "moeda", "evento", "motivo", "preco_papel", "preco", "obs")
            self.e["fila"] += [{k: o.get(k) for k in campos} for o in novas]
            self.e["lidas"] = len(ops)
            self.salvar()

    def seguir_fila(self, t):
        """Na ordem do medidor. Se uma leitura falha, a decisao fica na fila; compra espera a venda pendente."""
        erro, resta, preso = None, [], False
        fila, self.e["fila"] = self.e["fila"], []
        for i, op in enumerate(fila):
            compra = op["evento"] in ("COMPRA", "AUMENTO")
            if preso and compra and t - op["devido"] <= medidor.ATRASO_MAX:
                resta.append(op)
                continue
            op["obs"] = op.get("obs") or ""
            try:
                self.aplicar(op, t)
                self.e["fila"] = resta + fila[i + 1:]
                self.salvar()
            except (RuntimeError, OSError) as e:
                erro, preso = e, True
                resta.append(op)
        self.e["fila"] = resta
        if erro:
            self.salvar()
            raise RuntimeError(f"{erro}. {len(resta)} decisao(oes) na fila, tento de novo")

    def anotar_slots(self, med):
        """Depois do giro de segunda, quantos dos slots ficaram em caixa."""
        seg = med.get("giro")
        if seg and not med.get("plano") and not self.e["fila"] and str(seg) not in self.e["slots"] and self.e["dia"] == seg:
            self.e["slots"][str(seg)] = {"ocupados": len(self.e["pos"]), "so_no_papel": sorted(set(med["pos"]) - set(self.e["pos"]))}
            self.salvar()

    def passo(self, t, med):
        self.e["vivo"] = t
        self.virar_dia(t)
        self.marcar(t)
        self.conferir_travas(t)
        self.receber(med["ops"])
        if self.e["trava_total"]:
            for op in self.e["fila"]:
                if op["evento"] in ("COMPRA", "AUMENTO"):
                    self.divergencia(op, t, "trava total de 50%")
            self.e["fila"] = []
            return "fim" if not self.e["pos"] else "fechando"
        self.seguir_fila(t)
        self.conferir_travas(t)
        self.anotar_slots(med)
        return "ok"


# ---------------- RELATORIO DA SEMANA ----------------
def relatorio(e):
    tab = lambda c, l: ["| " + " | ".join(c) + " |", "|" + "---|" * len(c)] + ["| " + " | ".join(map(str, z)) + " |" for z in l] + [""]
    n = lambda x, k="{:.4f}": "-" if x is None else k.format(x)
    t = ["# Momentum v2 na Bitget, modo seco", "", "**Nenhuma ordem foi enviada.** Precos lidos no livro da Bitget, taxa e funding pela tabela dela.", "",
         f"Banca inicial: {e['banca']:.2f} USDT. Trava do dia: {e['trava_dia'] or 'livre'}. Trava total: {e['trava_total'] or 'livre'}.", ""]
    semanas = sorted({r["semana"] for r in e["reg"]} | {int(k) for k in e["slots"]}, reverse=True)
    if not semanas:
        t += ["Ainda nao houve decisao do papel desde o inicio.", ""]
    for s in semanas:
        reg = [r for r in e["reg"] if r["semana"] == s]
        ords, div = [r for r in reg if r["situacao"] == "ORDEM SIMULADA"], [r for r in reg if r["situacao"] == "DIVERGENCIA"]
        bps = [r["bps"] for r in ords if r["bps"] is not None]
        sl = e["slots"].get(str(s))
        t += [f"## Semana de {m.dia_txt(s)}", ""]
        t += tab(["Medida", "Valor"], [["Decisoes do papel", len([r for r in reg if r["motivo"] != "trava total de 50%"])], ["Ordens simuladas", len(ords)], ["Divergencias", len(div)],
                                       ["Taxa", f"{sum(r['taxa'] for r in ords):.4f} USDT"], ["Funding das posicoes fechadas (positivo = pago)", f"{sum(r['funding'] for r in ords):+.4f} USDT"],
                                       ["Diferenca media para o preco do papel (positivo = pior)", f"{sum(bps) / len(bps):+.1f} bps" if bps else "-"],
                                       ["Slots em caixa depois do giro", f"{m.TOP - sl['ocupados']} de {m.TOP}" if sl else "-"],
                                       ["Abertas so no papel", ", ".join(sl["so_no_papel"]) or "nenhuma" if sl else "-"]])
        if reg:
            t += tab(["Hora UTC", "Sinal do papel", "Moeda", "Situacao", "Par na Bitget", "Qtd", "Preco esperado", "Preco simulado", "Dif. (bps)", "Valor", "Taxa", "Motivo e observacao"],
                     [[medidor.utc(r["quando"]), r["evento"], r["moeda"], r["situacao"], r.get("par", "-"), n(r.get("qtd"), "{:g}"), n(r.get("esperado"), "{:.6g}"), n(r.get("preco"), "{:.6g}"),
                       n(r.get("bps"), "{:+.1f}"), n(r.get("valor"), "{:.2f}"), n(r.get("taxa")), r["motivo"] + (f": {r['obs']}" if r["obs"] else "")] for r in reg])
    cont = Counter(r["obs"].split(":")[0] for r in e["reg"] if r["situacao"] == "DIVERGENCIA")
    if cont:
        t += ["## Divergencias desde o inicio", ""] + [f"- {k}: {v}" for k, v in cont.most_common()] + [""]
    if e["travas"]:
        t += ["## Travas", ""] + [f"- {medidor.utc(q)} UTC, {nome}: saldo {eq:.2f}" for q, nome, eq in e["travas"]] + [""]
    return "\n".join(t)


def gravar_relatorio(e, pasta=PASTA):
    tmp = pasta / "relatorio_semanal.tmp"
    tmp.write_text(relatorio(e), encoding="utf-8")
    os.replace(tmp, pasta / "relatorio_semanal.md")
    campos = ["quando", "devido", "moeda", "evento", "motivo", "situacao", "par", "lado", "tipo", "margem", "alavancagem", "so_reduz", "qtd", "esperado", "preco", "valor", "taxa", "funding", "bps", "atraso_s", "obs"]
    tmp = pasta / "ordens.tmp"
    with open(tmp, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, campos, delimiter=";", extrasaction="ignore")
        w.writeheader()
        w.writerows({**r, "quando": medidor.utc(r["quando"]), "devido": medidor.utc(r["devido"])} for r in e["reg"])
    os.replace(tmp, pasta / "ordens.csv")


# ---------------- LEITURA DO MEDIDOR ----------------
class LeitorMedidor:
    """Le o estado do medidor sem atrapalhar: so depois de 3 s sem gravacao, e so se mudou."""

    def __init__(self, arq=MEDIDOR):
        self.arq, self.visto, self.e = arq, None, None

    def ler(self):
        try:
            q = self.arq.stat().st_mtime
        except FileNotFoundError:
            raise SystemExit("PAROU: o medidor ainda nao gravou nada. Ligue-o antes: python momentum_medidor.py agendar") from None
        if q != self.visto and time.time() - q >= 3:
            try:
                self.e, self.visto = json.loads(self.arq.read_bytes().decode("utf-8")), q
            except (OSError, ValueError):
                pass                                           # pegou no meio da troca: tenta na proxima volta
        return self.e


# ---------------- UM CICLO NA TELA ----------------
class RelogioParado(medidor.Api):
    """Leituras de agora, com o relogio logo depois da virada de segunda, para o medidor decidir como decidiu la."""
    fixo = 0

    def agora(self):
        return self.fixo


def ultimo_sinal(api, seg, pasta):
    """Decisoes de segunda-feira tomadas pelo proprio codigo do medidor, com a carteira vazia."""
    api.fixo = seg + 2 * medidor.MIN
    med = medidor.Medidor(api, pasta)
    med.e["inicio_papel"] = seg                                # carteira de ensaio: comeca nesta segunda
    med.rodar_em_paralelo = lambda f: f()
    med.buscar_sinal(seg)
    if med.sinal["erro"]:
        raise RuntimeError(f"nao consegui montar o sinal: {med.sinal['erro']}")
    med.girar_segunda()
    return med


def mostrar_conta(x):
    print(f"Conta: {x.b.modo_conta() or 'NAO IDENTIFICADA'} | saldo {x.saldo():.2f} USDT")
    oc = x.ocupados()
    print("Pares ocupados, que ficam bloqueados: " + (", ".join(f"{k} ({v})" for k, v in sorted(oc.items())) or "nenhum"))


def cmd_seco(banca=1000.0):
    print("MODO SECO. Nenhuma ordem e enviada e nada e gravado.")
    print("Regras iguais as do backtest e do medidor: OK")
    api = RelogioParado()
    api.acertar_relogio()
    agora = int(time.time() * 1000) + api.desvio
    if m.segunda(agora) and agora % m.DIA < 45 * medidor.MIN:
        raise RuntimeError("segunda logo apos as 21:00 de Brasilia o medidor esta buscando o sinal. Rode depois das 21:45")
    x = Bolsa(conectar(Path(tempfile.gettempdir()) / "bitget_seco"), api)
    mostrar_conta(x)
    seg = medidor._segunda_de(agora)
    print(f"\nBuscando o sinal de {m.dia_txt(seg)} em todos os contratos. Leva alguns minutos...")
    m.salvar = lambda s, serie: None
    with tempfile.TemporaryDirectory() as d:
        med = ultimo_sinal(api, seg, Path(d))
        c = Carteira(x, Path(d), banca, avisar=lambda *a: print("AVISO", *a), gravar=False)
        c.e.update(dia=seg, abertura=banca)
        ops = [{**o, "preco_papel": o.get("preco") or o["preco_papel"]} for o in med.e["ops"]]   # compara com o livro da Binance de agora
        c.receber(ops)
        c.seguir_fila(api.agora())
    print(f"\nORDENS QUE SERIAM MONTADAS (banca simulada de {banca:.2f} USDT, precos de agora)")
    for r in c.e["reg"]:
        if r["situacao"] == "ORDEM SIMULADA":
            dif = f", {r['bps']:+.1f} bps da Binance" if r["bps"] is not None else ""
            print(f"  {r['lado'].upper()} {r['par']} | {r['qtd']:g} a mercado | ~{r['preco']:.6g}{dif} | {r['valor']:.2f} USDT | taxa {r['taxa']:.4f} | isolada 1x" + (f" | {r['obs']}" if r["obs"] else ""))
        else:
            print(f"  {r['moeda']}: {r['situacao']} - {r['obs'] or r['motivo']}")
    if not c.e["reg"]:
        print("  nenhuma: a v2 ficou toda em caixa nesta segunda")
    print(f"Slots em caixa: {m.TOP - len(c.e['pos'])} de {m.TOP} | caixa que sobra: {c.e['caixa']:.2f} USDT")
    mins = [r["minimo"] for r in c.e["reg"] if r.get("minimo")]
    if mins:
        print(f"Banca minima para esses contratos: {max(mins) / m.PESO:.0f} USDT")
    print("\nCICLO SECO OK. Nada foi enviado.")
    return 0


# ---------------- COMANDOS ----------------
def cmd_iniciar(banca):
    if not MEDIDOR.exists():
        raise RuntimeError("o medidor ainda nao gravou nada. Ligue-o antes: python momentum_medidor.py agendar")
    estado = json.loads(MEDIDOR.read_text(encoding="utf-8"))
    if (PASTA / "estado.json").exists():
        raise RuntimeError("ja foi iniciado. Veja com: python executor.py status")
    PASTA.mkdir(parents=True, exist_ok=True)
    c = Carteira(None, PASTA, banca)
    c.e["lidas"] = len(estado["ops"])
    c.salvar()
    print(f"Iniciado com banca simulada de {banca:.2f} USDT.")
    if estado["pos"]:
        print(f"O papel ja tem {', '.join(estado['pos'])}. Essas nao entram aqui: comeco nas proximas compras.")
    print("Agora: python executor.py agendar")
    return 0


def cmd_religar(banca):
    c = Carteira(None)
    if not c.e["trava_total"]:
        raise RuntimeError("a trava total nao esta ativa")
    if c.e["pos"]:
        raise RuntimeError("ainda ha posicao simulada para fechar. Deixe o programa rodar e tente de novo")
    estado = json.loads(MEDIDOR.read_text(encoding="utf-8"))
    c.e.update(banca=banca, caixa=banca, abertura=banca, trava_total=None, trava_dia=None, fila=[], lidas=len(estado["ops"]), eq_seg=None)
    c.salvar()
    print(f"Religado com banca simulada de {banca:.2f} USDT. Volta nas proximas compras do papel.")
    return 0


def cmd_rodar():
    if not (PASTA / "estado.json").exists():
        raise RuntimeError("ainda nao iniciado. Rode: python executor.py iniciar BANCA")
    unico = socket.socket()
    try:
        unico.bind(("127.0.0.1", PORTA))
    except OSError:
        print("Ja esta rodando.")
        return 0
    h = logging.handlers.RotatingFileHandler(PASTA / "bitget_seco.log", maxBytes=2_000_000, backupCount=5, encoding="utf-8")
    h.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
    log.addHandler(h)
    if sys.stdout:
        log.addHandler(logging.StreamHandler(sys.stdout))
    log.setLevel(logging.INFO)
    api = medidor.Api()
    c, leitor = Carteira(Bolsa(conectar(PASTA), api)), LeitorMedidor()
    if c.e["trava_total"] and not c.e["pos"]:
        print("Trava total ativa. Para voltar: python executor.py religar BANCA")
        return 0
    log.info("ligado em modo seco. Nenhuma ordem e enviada")
    falhas, gravado, parado, n = 0, 0, False, -1
    while True:
        espera = OLHAR
        try:
            if time.time() - gravado > 3600 or not gravado:
                api.acertar_relogio()
            med = leitor.ler()
            if med:
                t = api.agora()
                sumiu = t - med["vivo"] > 20 * medidor.MIN
                if sumiu and not parado:
                    avisar("MEDIDOR PARADO", "O medidor em papel nao da sinal ha mais de 20 minutos. Sem ele, nao ha decisao nova.")
                parado = sumiu
                fim = c.passo(t, med)
                if len(c.e["reg"]) != n or time.time() - gravado > 3600:
                    gravar_relatorio(c.e)
                    n = len(c.e["reg"])
                if time.time() - gravado > 300:
                    c.salvar()
                    gravado = time.time()
                if fim == "fim":
                    c.salvar()
                    log.info("parado pela trava total")
                    return 0
            falhas = 0
        except KeyboardInterrupt:
            c.salvar()
            return 0
        except (RuntimeError, OSError) as e:
            falhas += 1
            espera = min(60, 10 * falhas)
            if falhas in (1, 5) or falhas % 60 == 0:
                log.warning("falha %d: %s", falhas, e)
        except Exception:
            log.exception("erro inesperado. O agendador religa em ate 5 minutos")
            return 1
        try:
            time.sleep(espera)
        except KeyboardInterrupt:
            return 0


def cmd_status():
    c = Carteira(None)
    e, parado = c.e, (time.time() * 1000 - c.e["vivo"]) / 60000
    print("NUNCA RODOU" if not e["vivo"] else f"{'VIVO' if parado < 11 else 'PARADO'}: ultimo sinal ha {parado:.0f} min")
    print(f"Banca inicial {e['banca']:.2f} | saldo simulado {c.equity():.2f} | posicoes simuladas: {', '.join(p['par'] for p in e['pos'].values()) or 'nenhuma'}")
    print(f"Trava do dia: {e['trava_dia'] or 'livre'} | trava total: {e['trava_total'] or 'livre'} | na fila: {len(e['fila'])}")
    for r in e["reg"][-8:]:
        print(f"  {medidor.hora_br(r['quando'])} {r['evento']} {r['moeda']}: {r['situacao']}" + (f" - {r['obs']}" if r["obs"] else ""))
    print(f"Relatorio: {PASTA / 'relatorio_semanal.md'}")
    return 0


def cmd_agendar():
    if not (PASTA / "estado.json").exists():
        raise RuntimeError("ainda nao iniciado. Rode: python executor.py iniciar BANCA")
    exe = Path(sys.executable)
    quieto = exe.with_name("pythonw.exe")
    q = lambda x: str(x).replace("'", "''")
    medidor.powershell("$ErrorActionPreference='Stop';"
                       f"$a=New-ScheduledTaskAction -Execute '{q(quieto if quieto.exists() else exe)}' -Argument '\"{q(AQUI)}\" rodar' -WorkingDirectory '{q(AQUI.parent)}';"
                       "$t=New-ScheduledTaskTrigger -Once -At (Get-Date) -RepetitionInterval (New-TimeSpan -Minutes 5);"
                       "$s=New-ScheduledTaskSettingsSet -MultipleInstances IgnoreNew -ExecutionTimeLimit ([TimeSpan]::Zero) -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries;"
                       f"Register-ScheduledTask -TaskName '{TAREFA}' -Action $a -Trigger $t -Settings $s -Description 'Momentum v2 na Bitget em modo seco. Nao envia ordem.' -Force | Out-Null;"
                       f"Start-ScheduledTask -TaskName '{TAREFA}'")
    print(f"Tarefa '{TAREFA}' criada e ligada. Confira em 1 minuto com: python executor.py status")
    return 0


def cmd_desagendar():
    medidor.powershell(f"$ErrorActionPreference='Stop'; Stop-ScheduledTask -TaskName '{TAREFA}'; Unregister-ScheduledTask -TaskName '{TAREFA}' -Confirm:$false")
    print("Tarefa removida. Os registros ficam.")
    return 0


def main():
    if sys.stdout and hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")
    a = sys.argv[1:]
    try:
        banca = [float(v.replace(",", ".")) for v in a[1:]]
    except ValueError:
        banca = [-1.0]
    com, sem = {"seco": cmd_seco, "iniciar": cmd_iniciar, "religar": cmd_religar}, {"seco": cmd_seco, "rodar": cmd_rodar, "status": cmd_status, "agendar": cmd_agendar, "desagendar": cmd_desagendar}
    cmd = (com if len(a) == 2 else sem if len(a) == 1 else {}).get(a[0] if a else "")
    if not cmd or (banca and not 0 < banca[0] < 1e7):
        print(__doc__)
        return 1
    try:
        return cmd(*banca)
    except (RuntimeError, OSError) as e:
        print(f"\nPAROU: {e}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
