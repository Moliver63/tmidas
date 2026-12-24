"""Teste SO DE LEITURA da conexao do bot com a Bitget, na conta classica ou unificada.
Forca o PAPER_MODE, entao nada e enviado. Nao mostra as credenciais.

Na pasta do bot, rode:  python testar_modos.py
"""
import os

os.environ["PAPER_MODE"] = "1"
os.environ["LOG_LEVEL"] = "CRITICAL"

import bitget_connector as b


def main():
    assert b.PAPER_MODE, "PAPER_MODE deveria estar ligado"
    print("ACCOUNT_MODE:", b.ACCOUNT_MODE)
    print("Modo ativo:  ", b.modo_conta() or "NAO IDENTIFICADO")
    for nome, funcao in (("Saldo", b.futures_balance), ("Modo de posicao", b.futures_pos_mode),
                         ("Posicoes", b.futures_positions)):
        r = funcao() or {"code": "?", "msg": "sem resposta"}
        ok = r.get("code") == "00000"
        print(f"\n{nome}: {'OK' if ok else 'FALHOU'} | codigo {r.get('code')}" + ("" if ok else f" | {r.get('msg')}"))
        if not ok:
            continue
        dados = r.get("data") or []
        if nome == "Saldo":
            usdt = [a for a in dados if a.get("marginCoin") == "USDT"]
            valor = float(usdt[0].get("equity") or usdt[0].get("usdtEquity") or 0) if usdt else 0.0
            print(f"   USDT: {valor:.2f}")
        elif nome == "Modo de posicao":
            print("  ", dados.get("posMode"))
        else:
            print(f"   abertas: {len(dados)}")
            for p in dados:
                print(f"   {p.get('symbol')} {p.get('holdSide')} qtd {p.get('total')} | PnL {p.get('unrealizedPL')}")
    print("\nErros, se houver, estao em bitget_erros.log")


if __name__ == "__main__":
    main()
