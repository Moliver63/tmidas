"""Bitget em modo SO LEITURA. Reaproveita a conexao do TMIDAS (conta classica e unificada).

Qualquer chamada que nao seja GET para aqui, antes de sair do PC. Nao existe caminho de envio de ordem.
"""
import logging
import logging.handlers
import os
import sys
import time
from decimal import ROUND_FLOOR, Decimal
from pathlib import Path

import regras

os.environ["PAPER_MODE"] = "1"                              # vale mais que o .env
os.environ["LOG_LEVEL"] = "CRITICAL"

ROTAS = ("/api/v2/mix/market/", "/api/v2/mix/account/accounts", "/api/v2/mix/position/all-position", "/api/v3/account/assets",
         "/api/v3/account/settings", "/api/v3/position/current-position")
# nome na Binance -> nome na Bitget. So vale se o preco confirmar
APELIDOS = {"LUNA2": "LUNA", "BEAMX": "BEAM", "RAYSOL": "RAY", "DODOX": "DODO", "NEIRO": "NEIROCTO", "BROCCOLI714": "BROCCOLI",
            "HK0700": "TENCENTHKD", "HK1810": "XIAOMIHKD", "HK0992": "LENOVOHKD", "GIGADEV": "GIGADEVICE", "PAYP": "PYPL"}


class EnvioBloqueado(RuntimeError):
    pass


class SemMoeda(Exception):
    """A moeda do sinal nao pode ser operada na Bitget. Vira divergencia, nao erro."""


def conectar(pasta_log):
    """Importa o conector com o log dele desviado para a pasta deste programa e trava tudo que nao for leitura."""
    arq = logging.getLogger("bitget_arquivo")
    if not arq.handlers:
        Path(pasta_log).mkdir(parents=True, exist_ok=True)
        h = logging.handlers.RotatingFileHandler(Path(pasta_log) / "bitget_leitura.log", maxBytes=2_000_000, backupCount=3, encoding="utf-8", delay=True)
        h.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
        arq.addHandler(h)
    raiz = str(Path(__file__).resolve().parents[1])
    if raiz not in sys.path:
        sys.path.insert(0, raiz)
    import bitget_connector as b
    if not b.PAPER_MODE:
        raise SystemExit("PAROU: PAPER_MODE desligado.")
    if not getattr(b, "_so_leitura", False):
        original = b._request_json

        def so_leitura(method, path, *a, **k):
            if method.upper() != "GET" or not path.startswith(ROTAS):
                raise EnvioBloqueado(f"modo seco: {method.upper()} {path} bloqueado, nada foi enviado")
            return original(method, path, *a, **k)
        b._request_json, b._so_leitura = so_leitura, True
    return b


class Bolsa:
    """Leituras da Bitget que o executor usa. `binance` e a leitura publica do medidor."""

    def __init__(self, conector, binance):
        self.b, self.bn, self.info, self.info_em, self.mapa = conector, binance, {}, 0, {}

    def _ok(self, r, o_que):
        if not isinstance(r, dict) or str(r.get("code")) != "00000":
            raise RuntimeError(f"Bitget nao respondeu {o_que} (codigo {(r or {}).get('code')})")
        return r.get("data")

    def _get(self, rota, o_que, **q):
        try:
            return self._ok(self.b._request_json("GET", "/api/v2/mix/market/" + rota, params={"productType": "USDT-FUTURES", **q}, retries=1), o_que)
        except EnvioBloqueado:
            raise
        except Exception as e:
            raise RuntimeError(f"Bitget nao respondeu {o_que} ({type(e).__name__})") from None

    def contratos(self):
        if not self.info or time.time() - self.info_em > 3600:
            x = {c["symbol"]: c for c in self._get("contracts", "a lista de contratos") or []}
            if not x:
                raise RuntimeError("Bitget devolveu a lista de contratos vazia")
            self.info, self.info_em, self.mapa = x, time.time(), {}
        return self.info

    def preco(self, par):
        d = self._get("ticker", f"o preco de {par}", symbol=par)
        d = d[0] if isinstance(d, list) and d else d
        p = float((d or {}).get("lastPr") or 0)
        if p <= 0:
            raise RuntimeError(f"Bitget sem preco para {par}")
        return p

    def livro(self, par):
        d = self._get("merge-depth", f"o livro de {par}", symbol=par, limit="max")
        if not d or not d.get("asks") or not d.get("bids"):
            raise RuntimeError(f"livro de {par} vazio na Bitget")
        return d

    def funding(self, par, desde, ate):
        """[(instante, taxa)] em (desde, ate]."""
        d = self._get("history-fund-rate", f"o funding de {par}", symbol=par, pageSize="100") or []
        return sorted((int(x["fundingTime"]), float(x["fundingRate"])) for x in d if desde < int(x["fundingTime"]) <= ate)

    def candidatos(self, s):
        """[(par na Bitget, unidades de la por 1 unidade da Binance)]"""
        base = s[:-4]
        num = next((n for n in (1_000_000, 1000) if base.startswith(str(n)) and len(base) > len(str(n))), 1)
        cru = base[len(str(num)):] if num > 1 else base
        cru = APELIDOS.get(cru, cru)
        nomes = [(base, 1), (cru, num), (APELIDOS.get(base, base), 1), ("1000" + cru, num / 1000), ("1000000" + cru, num / 1e6), ("1M" + cru, num / 1e6), (cru + "STOCK", num)]
        vistos, saida = set(), []
        for n, f in nomes:
            if n + "USDT" in self.contratos() and n not in vistos:
                vistos.add(n)
                saida.append((n + "USDT", f))
        return saida

    def achar(self, s):
        """(contrato, fator). SemMoeda se nao existe, se o preco nao confere ou se nao esta negociando."""
        cont = self.contratos()
        if s not in self.mapa:
            cand = self.candidatos(s)
            if not cand:
                raise SemMoeda("moeda nao existe na Bitget")
            ref = float(self.bn.get("ticker/price", symbol=s)["price"])
            for par, f in cand:
                if abs(self.preco(par) * f / ref - 1) <= regras.DIFERENCA_PRECO:
                    self.mapa[s] = (par, f)
                    break
            else:
                raise SemMoeda(f"{cand[0][0]} existe na Bitget, mas o preco nao confere: pode ser outro ativo")
        par, f = self.mapa[s]
        if cont[par].get("symbolStatus") != "normal":
            raise SemMoeda(f"{par} fora de negociacao na Bitget ({cont[par].get('symbolStatus')})")
        return cont[par], f

    def ocupados(self):
        """Pares com posicao aberta na conta. Erro se nao der para ler: sem leitura, nada abre."""
        try:
            d = self._ok(self.b.futures_positions(), "as posicoes da conta")
        except EnvioBloqueado:
            raise
        except Exception as e:
            raise RuntimeError(str(e) if isinstance(e, RuntimeError) else f"posicoes nao lidas ({type(e).__name__})") from None
        if not isinstance(d, list):
            raise RuntimeError("posicoes da conta vieram em formato desconhecido")
        return {p["symbol"]: p.get("holdSide", "?") for p in d if float(p.get("total") or 0) > 0}

    def saldo(self):
        d = self._ok(self.b.futures_balance(), "o saldo") or []
        u = [a for a in d if a.get("marginCoin") == "USDT"]
        return float(u[0].get("usdtEquity") or u[0].get("equity") or 0) if u else 0.0


def passo(c):
    x = Decimal(str(c.get("sizeMultiplier") or 0))
    return x if x > 0 else Decimal(1).scaleb(-int(c.get("volumePlace", 0)))


def arredondar(c, q):
    """Sempre para baixo: nunca aumenta a ordem para alcancar o minimo."""
    p = passo(c)
    return float((Decimal(repr(q)) * (1 + Decimal("1e-12")) / p).to_integral_value(ROUND_FLOOR) * p)


def minimo_usdt(c, preco):
    return max(float(c.get("minTradeUSDT") or 0), float(c.get("minTradeNum") or 0) * preco)
