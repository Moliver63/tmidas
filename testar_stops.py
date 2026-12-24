"""SO LEITURA: mostra as posicoes abertas e os stops ativos na conta unificada.
Forca o PAPER_MODE, entao nada e enviado. Nao mostra as credenciais.

Na pasta do bot, rode:  python testar_stops.py
"""
import os

os.environ["PAPER_MODE"] = "1"
os.environ["LOG_LEVEL"] = "CRITICAL"

import bitget_connector as b

CATEGORIA = "USDT-FUTURES"
TIPOS = ("tpsl", "oco", "trailing_stop", "trigger")


def preco(ordem, campo):
    try:
        return ordem.get(campo) if float(ordem.get(campo) or 0) > 0 else None
    except (TypeError, ValueError):
        return None


def main():
    assert b.PAPER_MODE, "PAPER_MODE deveria estar ligado"
    if b.modo_conta() != "unificada":
        print("Este teste vale so para a conta unificada. Modo:", b.modo_conta())
        return

    r = b.futures_positions()
    if r.get("code") != "00000":
        print(f"FALHOU ao ler posicoes: {r.get('code')} | {r.get('msg')}")
        return
    posicoes = [p for p in r["data"] if float(p.get("total") or 0) > 0]

    ordens = {}
    for tipo in TIPOS:
        r = b._request_json("GET", "/api/v3/trade/unfilled-strategy-orders",
                            params={"category": CATEGORIA, "type": tipo}, auth=True)
        if r.get("code") != "00000":
            print(f"FALHOU ao ler ordens {tipo}: {r.get('code')} | {r.get('msg')}")
            print("Sem essa lista nao da para afirmar quem esta sem stop.")
            return
        for o in r.get("data") or []:
            ordens.setdefault(o.get("orderId") or id(o), {**o, "type": tipo})

    print(f"POSICOES ABERTAS: {len(posicoes)}")
    sem_stop = []
    for p in posicoes:
        sym, lado = p.get("symbol"), p.get("holdSide")
        print(f"\n{sym} {lado} | qtd {p['total']} | {p.get('leverage')}x | entrada {p.get('openPriceAvg')}"
              f" | marca {p.get('markPrice')} | liq {p.get('liquidationPrice')} | PnL {p.get('unrealizedPL')}")
        do_par = [o for o in ordens.values()
                  if o.get("symbol") == sym and str(o.get("posSide") or lado).lower() == lado]
        for o in do_par:
            print(f"   {o['type']}: qtd {o.get('qty') or 'toda'} | TP {preco(o, 'takeProfit') or '-'}"
                  f" | SL {preco(o, 'stopLoss') or '-'} | {o.get('status')}")
        if not any(preco(o, "stopLoss") for o in do_par):
            sem_stop.append(sym)
            print("   STOP LOSS: NAO ENCONTRADO")

    print("\nSEM STOP LOSS ENCONTRADO:", ", ".join(sem_stop) or "nenhuma")


if __name__ == "__main__":
    main()
