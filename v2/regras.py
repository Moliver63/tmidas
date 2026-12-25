"""Regras fixas. Nao ha ajuste no .env nem em painel.

As regras da estrategia ficam so em momentum_v2.py e a medicao em momentum_medidor.py, na pasta momentum.
Este arquivo guarda a impressao digital dos dois: se qualquer valor mudar, o programa nao liga e o teste falha.
"""
import hashlib
import os
import sys
from pathlib import Path

# ---------------- TRAVAS DA CONTA (nao alterar) ----------------
TRAVA_DIA = 0.05          # queda desde 00:00 UTC: nao abre mais nada ate o dia seguinte
TRAVA_TOTAL = 0.50        # queda desde a banca inicial: fecha tudo e para
ALAVANCAGEM = 1
MARGEM = "isolated"
DIFERENCA_PRECO = 0.03    # acima disso, a moeda da Bitget nao e a mesma da Binance
# ---------------- IMPRESSOES DIGITAIS --------------------------
VALORES = "a169e0d8e08ba285d90a3ae9a331f792b85fac8c0060997dfff8b2b456ecf271"
ARQUIVOS = {
    "momentum_v2.py": "dfc7b7d3dc55ea2150f88e8b22ff163b042fcdf83c077b8de9302b9d8b081fe9",
    "momentum_medidor.py": "7f4aef4b12819a7f3809261aaab82342f950af402147eebcba597daef2452097",
}
TRAVAS = "d0aca213bb820ace1d2da2dc9d3423ce1ed61a589c29d4015d55ed94b5307f70"
# ---------------------------------------------------------------

MOMENTUM = Path(os.environ.get("PASTA_MOMENTUM") or Path(__file__).resolve().parents[2] / "momentum")
NOMES = ("TOP", "PESO", "FORMACAO", "JANELA_FLUXO", "FLUXO_MIN", "TRAIL_GATILHO", "TRAIL_DIST", "TRAIL_PISO",
         "ST_ATR", "ST_MULT", "BANDA", "CUSTO", "MIN_DIAS", "MIN_VOLUME", "RENOMES")


def digital(x):
    return hashlib.sha256(repr(x).encode()).hexdigest()


def digital_valores(m):
    return digital([(n, getattr(m, n)) for n in NOMES])


def digital_travas():
    return digital((TRAVA_DIA, TRAVA_TOTAL, ALAVANCAGEM, MARGEM, DIFERENCA_PRECO))


def conferir(pasta=None, m=None):
    """Lista do que mudou. Vazia = tudo igual ao backtest e ao medidor."""
    erros = []
    for nome, certo in ARQUIVOS.items():
        p = (pasta or MOMENTUM) / nome
        if not p.exists():
            erros.append(f"nao achei {p}")
        elif hashlib.sha256(p.read_bytes()).hexdigest() != certo:
            erros.append(f"{nome} mudou")
    if m is not None and digital_valores(m) != VALORES:
        erros.append("um valor da estrategia mudou")
    if digital_travas() != TRAVAS:
        erros.append("um valor das travas mudou")
    return erros


def carregar():
    """Importa o codigo do papel e do medidor. Para se algo mudou."""
    erros = conferir()
    if not erros:
        if str(MOMENTUM) not in sys.path:
            sys.path.insert(0, str(MOMENTUM))
        import momentum_medidor as medidor
        import momentum_v2 as m
        erros = conferir(m=m)
        if not erros:
            return m, medidor
    raise SystemExit("PAROU: " + "; ".join(erros) + ". As regras tem de ser identicas as do backtest.")
