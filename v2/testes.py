"""Testes do modo seco. Nao usam internet nem a conta.   python testes.py"""
import json
import os
import re
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import requests

os.environ["PAPER_MODE"] = "0"                              # de proposito: o programa tem de ligar o modo papel sozinho
import regras
import executor as x
from bitget_leitura import Bolsa, EnvioBloqueado, SemMoeda, arredondar, conectar

m, medidor = x.m, x.medidor
RESPOSTA = mock.Mock(status_code=200, text="", json=lambda: {"code": "00000", "msg": "teste", "data": []})
PASTA_LOG = Path(tempfile.mkdtemp())
with mock.patch.object(requests, "request", return_value=RESPOSTA):      # o conector consulta a Bitget ao ser carregado
    conectar(PASTA_LOG)
SEG = m.ms("2026-12-28")
MIN = 60_000


def contrato(par, passo="1", minimo="1", usdt="5", status="normal"):
    return {"symbol": par, "sizeMultiplier": passo, "minTradeNum": minimo, "minTradeUSDT": usdt, "volumePlace": "0", "takerFeeRate": "0.0006", "symbolStatus": status}


class Falsa(Bolsa):
    """Bolsa de mentira: precos fixos, livro de um nivel."""

    def __init__(self, precos, binance=None, conta=None, **ajuste):
        self.p, self.conta, self.info, self.mapa, self.taxas = precos, conta or {}, {k: contrato(k, **ajuste) for k in precos}, {}, []
        ref = binance or precos
        self.bn = mock.Mock()
        self.bn.get.side_effect = lambda rota, symbol: {"price": ref[symbol]}

    def contratos(self):
        return self.info

    def preco(self, par):
        return self.p[par]

    def livro(self, par):
        return {"asks": [[self.p[par], 1e12]], "bids": [[self.p[par], 1e12]]}

    def funding(self, par, desde, ate):
        return [z for z in self.taxas if desde < z[0] <= ate]

    def ocupados(self):
        if self.conta == "falha":
            raise RuntimeError("posicoes nao lidas")
        return self.conta


def op(s, evento="COMPRA", preco=1.0, devido=SEG, motivo="entrada top 5"):
    return {"quando": devido, "devido": devido, "moeda": s, "evento": evento, "motivo": motivo, "preco_papel": preco, "preco": preco, "obs": ""}


def med(ops, pos=(), giro=SEG):
    return {"ops": ops, "pos": {p: {} for p in pos}, "giro": giro, "plano": [], "vivo": SEG}


class Base(unittest.TestCase):
    def setUp(self):
        self.d = Path(tempfile.mkdtemp())
        self.avisos = []
        self.addCleanup(shutil.rmtree, self.d, True)

    def carteira(self, bolsa, banca=1000.0):
        c = x.Carteira(bolsa, self.d, banca, avisar=lambda *a: self.avisos.append(a))
        c.salvar()
        return c

    def reabrir(self, bolsa):
        return x.Carteira(bolsa, self.d, avisar=lambda *a: self.avisos.append(a))


class Regras(Base):
    def test_iguais_ao_backtest_e_ao_medidor(self):
        self.assertEqual(regras.conferir(m=m), [])

    def test_falha_se_qualquer_valor_mudar(self):
        for n in regras.NOMES:
            v = getattr(m, n)
            novo = {**v, "X": ("Y", 1)} if isinstance(v, dict) else v * 1.01 if isinstance(v, float) else v + 1
            with self.subTest(n), mock.patch.object(m, n, novo):
                self.assertIn("um valor da estrategia mudou", regras.conferir(m=m))

    def test_falha_se_uma_trava_mudar(self):
        for n, v in (("TRAVA_DIA", .06), ("TRAVA_TOTAL", .4), ("ALAVANCAGEM", 2), ("MARGEM", "crossed"), ("DIFERENCA_PRECO", .1)):
            with self.subTest(n), mock.patch.object(regras, n, v):
                self.assertIn("um valor das travas mudou", regras.conferir(m=m))

    def test_falha_se_um_arquivo_mudar(self):
        for n in regras.ARQUIVOS:
            shutil.copy(regras.MOMENTUM / n, self.d / n)
        self.assertEqual(regras.conferir(self.d, m), [])
        with open(self.d / "momentum_medidor.py", "a") as f:
            f.write("\n")
        self.assertEqual(regras.conferir(self.d, m), ["momentum_medidor.py mudou"])

    def test_codigo_do_sinal_e_o_importado(self):
        self.assertEqual(Path(m.__file__).resolve().parent, regras.MOMENTUM.resolve())
        self.assertIs(medidor.m, m)

    def test_nenhum_ajuste_no_env(self):
        for f in ("regras.py", "executor.py", "bitget_leitura.py"):
            lidos = set(re.findall(r"environ(?:\.get\(|\[)[\"'](\w+)", (x.AQUI.parent / f).read_text(encoding="utf-8")))
            self.assertLessEqual(lidos, {"PASTA_MOMENTUM", "PAPER_MODE", "LOG_LEVEL"})


class SemEnvio(Base):
    def test_nada_alem_de_leitura_sai_do_pc(self):
        b = conectar(self.d)
        self.assertTrue(b.PAPER_MODE)
        with mock.patch.object(requests, "request", return_value=RESPOSTA) as rede, mock.patch.object(b, "_modo_atual", "unificada"), mock.patch.object(b, "PAPER_MODE", False):
            for modo in ("unificada", "classica"):
                b._modo_atual = modo
                b.futures_place_order("INITUSDT", "buy", "market", 100)
                b.futures_set_leverage("INITUSDT", 1)
                b.futures_place_pos_tpsl("INITUSDT", "USDT", "long", 1, .5)
            for metodo, rota in (("POST", "/api/v3/trade/place-order"), ("GET", "/api/v2/spot/wallet/withdrawal"), ("DELETE", "/api/v2/mix/market/x")):
                with self.assertRaises(EnvioBloqueado):
                    b._request_json(metodo, rota)
            enviados = [c for c in rede.call_args_list if c.args[0] != "GET"]
            self.assertEqual(enviados, [])

    def test_executor_nao_chama_funcao_de_ordem(self):
        for f in ("executor.py", "bitget_leitura.py"):
            t = (x.AQUI.parent / f).read_text(encoding="utf-8")
            self.assertNotRegex(t, r"place_order|place_tpsl|place_pos|set_leverage|withdraw|\"POST\"")


class Ordens(Base):
    def test_compra_isolada_1x_com_20_por_cento(self):
        c = self.carteira(Falsa({"AUSDT": 2.0}))
        c.passo(SEG + MIN, med([op("AUSDT", preco=2.0)], ["AUSDT"]))
        r = c.e["reg"][0]
        self.assertEqual((r["situacao"], r["lado"], r["margem"], r["alavancagem"], r["qtd"]), ("ORDEM SIMULADA", "comprar", "isolated", 1, 100))
        self.assertAlmostEqual(c.e["caixa"], 1000 - 200 - 200 * .0006)
        self.assertEqual(c.e["slots"][str(SEG)]["ocupados"], 1)

    def test_cinco_compras_cabem_na_banca(self):
        s = {f"{k}USDT": 3.0 for k in "ABCDE"}
        c = self.carteira(Falsa(s, passo="0.001", minimo="0.001"))
        c.passo(SEG + MIN, med([op(k, preco=3.0) for k in s]))
        self.assertEqual(len(c.e["pos"]), 5)
        self.assertGreaterEqual(c.e["caixa"], -1e-9)

    def test_abaixo_do_minimo_fica_em_caixa(self):
        c = self.carteira(Falsa({"AUSDT": 1.0}), 20.0)
        c.passo(SEG + MIN, med([op("AUSDT")]))
        self.assertEqual((c.e["pos"], c.e["caixa"]), ({}, 20.0))
        self.assertIn("slot em caixa", c.e["reg"][0]["obs"])

    def test_tamanho_arredonda_para_baixo(self):
        self.assertEqual(arredondar(contrato("A", "0.1"), 1.99), 1.9)
        self.assertEqual(arredondar(contrato("A", "10"), 19), 10)
        self.assertEqual(arredondar(contrato("A", "0.1"), .3), .3)

    def test_nao_abre_em_par_ocupado(self):
        c = self.carteira(Falsa({"ZECUSDT": 1.0}, conta={"ZECUSDT": "long"}))
        c.passo(SEG + MIN, med([op("ZECUSDT")]))
        self.assertEqual(c.e["pos"], {})
        self.assertIn("ja tem posicao na conta", c.e["reg"][0]["obs"])

    def test_sem_ler_as_posicoes_nao_abre_e_tenta_de_novo(self):
        b = Falsa({"AUSDT": 1.0}, conta="falha")
        c = self.carteira(b)
        with self.assertRaises(RuntimeError):
            c.passo(SEG + MIN, med([op("AUSDT")]))
        self.assertEqual((c.e["pos"], len(c.e["fila"])), ({}, 1))
        b.conta = {}
        self.reabrir(b).passo(SEG + 2 * MIN, med([op("AUSDT")]))
        self.assertEqual(list(self.reabrir(b).e["pos"]), ["AUSDT"])

    def test_compra_atrasada_vira_divergencia(self):
        c = self.carteira(Falsa({"AUSDT": 1.0}))
        c.passo(SEG + 3 * m.HORA, med([op("AUSDT")]))
        self.assertIn("atraso", c.e["reg"][0]["obs"])

    def test_religar_o_programa_nao_repete_ordem(self):
        b, ops = Falsa({"AUSDT": 1.0, "BUSDT": 1.0}), [op("AUSDT")]
        self.carteira(b).passo(SEG + MIN, med(ops))
        c = self.reabrir(b)
        c.passo(SEG + 2 * MIN, med(ops + [op("BUSDT")]))
        self.assertEqual([r["moeda"] for r in c.e["reg"]], ["AUSDT", "BUSDT"])

    def test_venda_segue_o_medidor(self):
        b = Falsa({"AUSDT": 1.0})
        c = self.carteira(b)
        c.passo(SEG + MIN, med([op("AUSDT")]))
        b.p["AUSDT"], b.taxas = 1.1, [(SEG + 4 * m.HORA, .001)]
        c.passo(SEG + 5 * m.HORA, med([op("AUSDT"), op("AUSDT", "VENDA", 1.1, SEG + 5 * m.HORA, "trailing de protecao")]))
        self.assertEqual(c.e["pos"], {})
        self.assertAlmostEqual(c.e["caixa"], 1000 - 200 * .0006 + 20 - 220 * .0006 - c.e["reg"][1]["funding"])
        self.assertGreater(c.e["reg"][1]["funding"], .19)

    def test_reducao_volta_ao_peso(self):
        b = Falsa({"AUSDT": 1.0}, passo="0.01", minimo="0.01")
        c = self.carteira(b)
        c.passo(SEG + MIN, med([op("AUSDT")]))
        b.p["AUSDT"] = 3.0
        s2 = SEG + 7 * m.DIA
        c.passo(s2 + MIN, med([op("AUSDT"), op("AUSDT", "REDUCAO", 3.0, s2, "ajuste para 20%")], giro=s2))
        self.assertAlmostEqual(c.e["pos"]["AUSDT"]["qtd"] * 3 / c.e["eq_seg"][1], .20, 3)


class Moedas(Base):
    def test_moeda_ausente_vira_divergencia(self):
        c = self.carteira(Falsa({"AUSDT": 1.0}))
        c.passo(SEG + MIN, med([op("BTRUSDT")]))
        self.assertEqual((c.e["reg"][0]["situacao"], c.e["reg"][0]["obs"]), ("DIVERGENCIA", "moeda nao existe na Bitget"))

    def test_nome_e_escala_diferentes(self):
        c, f = Falsa({"PEPEUSDT": .00001}, {"1000PEPEUSDT": .01}).achar("1000PEPEUSDT")
        self.assertEqual((c["symbol"], f), ("PEPEUSDT", 1000))
        c, f = Falsa({"1000CATUSDT": 5.0}, {"CATUSDT": .005}).achar("CATUSDT")
        self.assertEqual((c["symbol"], f), ("1000CATUSDT", .001))

    def test_mesmo_nome_com_outro_preco_nao_serve(self):
        with self.assertRaisesRegex(SemMoeda, "preco nao confere"):
            Falsa({"CATUSDT": 400.0}, {"CATUSDT": .005}).achar("CATUSDT")

    def test_fora_de_negociacao(self):
        with self.assertRaisesRegex(SemMoeda, "fora de negociacao"):
            Falsa({"AUSDT": 1.0}, status="off").achar("AUSDT")


class Travas(Base):
    def comprada(self, preco=1.0):
        b = Falsa({f"{k}USDT": preco for k in "ABCDEF"})
        self.ops = [op(f"{k}USDT") for k in "ABCDE"]
        c = self.carteira(b)
        c.passo(SEG + MIN, med(self.ops))
        return b, c

    def test_limite_do_dia(self):
        b, c = self.comprada()
        for k in "ABCDE":
            b.p[f"{k}USDT"] = .94
        ops = self.ops + [op("AUSDT", "VENDA", .94, SEG + m.HORA, "Supertrend vendido"), op("FUSDT", devido=SEG + m.HORA)]
        c.passo(SEG + m.HORA, med(ops))
        self.assertEqual([a[0] for a in self.avisos], ["LIMITE DO DIA"])
        self.assertEqual(c.e["reg"][-2]["situacao"], "ORDEM SIMULADA")            # as abertas seguem a v2
        self.assertEqual(c.e["reg"][-1]["obs"], "limite de 5% do dia")
        self.assertEqual(len(c.e["pos"]), 4)
        c.passo(SEG + m.DIA + MIN, med(ops + [op("FUSDT", devido=SEG + m.DIA)]))      # no dia seguinte libera
        self.assertIn("FUSDT", c.e["pos"])

    def test_queda_menor_que_5_nao_trava(self):
        b, c = self.comprada()
        for k in "ABCDE":
            b.p[f"{k}USDT"] = .96
        c.passo(SEG + m.HORA, med(self.ops))
        self.assertEqual(self.avisos, [])

    def test_trava_total_fecha_tudo_e_para(self):
        b, c = self.comprada()
        for k in "ABCDE":
            b.p[f"{k}USDT"] = .49
        self.assertEqual(c.passo(SEG + m.HORA, med(self.ops)), "fim")
        self.assertEqual((c.e["pos"], self.avisos[0][0]), ({}, "TRAVA TOTAL"))
        c = self.reabrir(b)                                                       # nem religando o PC ele volta
        self.assertEqual(c.passo(SEG + 2 * m.HORA, med(self.ops + [op("FUSDT", devido=SEG + 2 * m.HORA)])), "fim")
        self.assertEqual((c.e["pos"], c.e["reg"][-1]["obs"]), ({}, "trava total de 50%"))

    def test_posicao_manual_nao_entra_na_conta(self):
        b, c = self.comprada()
        b.conta = {"ZECUSDT": "long"}
        eq = c.equity()
        c.passo(SEG + m.HORA, med(self.ops))
        self.assertAlmostEqual(c.equity(), eq)
        self.assertNotIn("ZECUSDT", [p["par"] for p in c.e["pos"].values()])


class Relatorio(Base):
    def test_semana_mostra_ordens_slots_e_divergencias(self):
        c = self.carteira(Falsa({"AUSDT": 1.01}, {"AUSDT": 1.0}))
        c.passo(SEG + MIN, med([op("AUSDT"), op("BTRUSDT"), op("CUSDT", "BLOQUEIO", motivo="fluxo abaixo de 50%")], ["AUSDT", "BTRUSDT"]))
        x.gravar_relatorio(c.e, self.d)
        t = (self.d / "relatorio_semanal.md").read_text(encoding="utf-8")
        for trecho in ("Semana de 2026-12-28", "| Ordens simuladas | 1 |", "| Divergencias | 1 |", "| Slots em caixa depois do giro | 4 de 5 |", "| Abertas so no papel | BTRUSDT |", "+100.0 bps", "moeda nao existe na Bitget"):
            self.assertIn(trecho, t)
        self.assertTrue((self.d / "ordens.csv").exists())


class Seguranca(Base):
    raiz = x.AQUI.parents[1]

    def test_gitignore_cobre_o_env(self):
        g = (self.raiz / ".gitignore").read_text().split()
        self.assertIn(".env", g)
        self.assertIn("*.log", g)

    def test_nenhum_segredo_no_codigo(self):
        p = re.compile(r"(?:bg_[0-9a-f]{20,}|gh[pousr]_\w{20,}|(?:secret|passphrase|api_key)[\"']?\s*[:=]\s*[\"'][^\"'\s]{8,}[\"'])", re.I)
        for f in list(self.raiz.glob("*.py")) + list((self.raiz / "v2").glob("*.py")) + [self.raiz / ".env.example"]:
            self.assertIsNone(p.search(f.read_text(encoding="utf-8")), f.name)

    def test_nao_grava_na_pasta_do_medidor_nem_do_papel(self):
        self.assertNotIn(x.PASTA, (medidor.PASTA, m.PASTA))


if __name__ == "__main__":
    unittest.main(verbosity=2)
