"""Diagnostico da conexao com a Bitget. SO LEITURA: um GET de saldo de Futuros.
Nao abre ordem, nao altera nada, nao grava log e nao mostra os segredos.

Coloque na pasta do bot (junto do .env) e rode:  python testar_bitget.py
"""
import base64
import hashlib
import hmac
import http.client
import json
import os
import socket
import ssl
import time
from pathlib import Path

HOST = "api.bitget.com"
NOMES = ("BITGET_API_KEY", "BITGET_API_SECRET", "BITGET_API_PASSPHRASE")
SALDO = "/api/v2/mix/account/accounts?productType=USDT-FUTURES"

DIAGNOSTICO = {
    "40018": ("IP", "Cadastre na chave o IP mostrado acima."),
    "40009": ("ASSINATURA", "O Secret nao corresponde a esta API Key."),
    "40012": ("CHAVE OU PASSPHRASE", "A passphrase (ou a chave) esta errada."),
    "40011": ("PASSPHRASE", "A passphrase chegou vazia."),
    "40036": ("PASSPHRASE", "A passphrase esta errada."),
    "40006": ("CHAVE", "A API Key e invalida."),
    "40037": ("CHAVE", "A API Key nao existe: foi apagada ou expirou."),
    "40014": ("PERMISSAO", "Falta permissao de Futuros na chave."),
    "40005": ("HORARIO DO PC", "Sincronize o relogio do Windows."),
    "40008": ("HORARIO DO PC", "Sincronize o relogio do Windows."),
    "40085": ("CONTA UNIFICADA", "A conta nao aceita a API v2 classica; o bot precisa ser adaptado."),
}


def ler_env(caminho):
    dados = {}
    for linha in caminho.read_text(encoding="utf-8-sig").splitlines():
        if "=" in linha and not linha.lstrip().startswith("#"):
            nome, valor = linha.split("=", 1)
            dados[nome.strip()] = valor
    return dados


class Conexao(http.client.HTTPSConnection):
    """HTTPS que usa so IPv4 ou so IPv6, conforme a familia pedida."""

    def __init__(self, host, familia):
        super().__init__(host, timeout=15, context=ssl.create_default_context())
        self.familia = familia

    def connect(self):
        info = socket.getaddrinfo(self.host, 443, self.familia, socket.SOCK_STREAM)[0]
        cru = socket.socket(info[0], info[1])
        cru.settimeout(self.timeout)
        cru.connect(info[4])
        self.sock = self._context.wrap_socket(cru, server_hostname=self.host)


def get(host, caminho, familia, cabecalhos=None):
    con = Conexao(host, familia)
    try:
        con.request("GET", caminho, headers={"User-Agent": "tmidas-diagnostico", **(cabecalhos or {})})
        resp = con.getresponse()
        return resp.status, resp.read().decode("utf-8", "replace")
    finally:
        con.close()


def main():
    caminho = Path(__file__).resolve().parent / ".env"
    if not caminho.exists():
        print("Nao achei o .env nesta pasta.")
        return
    env = ler_env(caminho)

    print("1) CREDENCIAIS")
    cred = {}
    for nome in NOMES:
        bruto = env.get(nome, "")
        limpo = bruto.strip().strip("'\"")
        estado = "FALTANDO OU VAZIA" if not limpo else "ok" if bruto == bruto.strip() else "ESPACO SOBRANDO"
        print(f"   {nome}: {estado}")
        # O bot da prioridade a variavel do Windows sobre o .env (override=False).
        sistema = os.environ.get(nome)
        if sistema is not None and sistema != limpo:
            print("      ATENCAO: ha um valor DIFERENTE nas variaveis do Windows, e o bot usa esse.")
            limpo = sistema
        cred[nome] = limpo
    if not all(cred.values()):
        print("Preencha o que falta e rode de novo.")
        return

    print("\n2) IP PUBLICO")
    for rotulo, familia, host in (("IPv4", socket.AF_INET, "api.ipify.org"), ("IPv6", socket.AF_INET6, "api6.ipify.org")):
        try:
            print(f"   {rotulo}: {get(host, '/', familia)[1].strip()}")
        except OSError:
            print(f"   {rotulo}: sem conexao")

    print("\n3) TESTE DE SALDO (so leitura)")
    for rotulo, familia in (("IPv4", socket.AF_INET), ("IPv6", socket.AF_INET6)):
        try:
            hora = int(json.loads(get(HOST, "/api/v2/public/time", familia)[1])["data"]["serverTime"])
            print(f"   [{rotulo}] diferenca do relogio do PC: {(time.time() * 1000 - hora) / 1000:+.1f} s")
            ts = str(int(time.time() * 1000))
            sinal = hmac.new(cred[NOMES[1]].encode(), f"{ts}GET{SALDO}".encode(), hashlib.sha256).digest()
            status, corpo = get(HOST, SALDO, familia, {
                "ACCESS-KEY": cred[NOMES[0]],
                "ACCESS-SIGN": base64.b64encode(sinal).decode(),
                "ACCESS-TIMESTAMP": ts,
                "ACCESS-PASSPHRASE": cred[NOMES[2]],
                "Content-Type": "application/json",
            })
            dados = json.loads(corpo)
        except OSError as erro:
            print(f"   [{rotulo}] sem conexao com a Bitget ({type(erro).__name__})")
            continue
        except (ValueError, KeyError, TypeError):
            print(f"   [{rotulo}] a Bitget devolveu uma resposta fora do esperado")
            continue

        codigo, msg = str(dados.get("code")), str(dados.get("msg"))
        for valor in cred.values():
            msg = msg.replace(valor, "***")
        print(f"   [{rotulo}] HTTP {status} | codigo {codigo} | {msg}")
        if codigo == "00000":
            for conta in dados.get("data") or []:
                print(f"   [{rotulo}] {conta.get('marginCoin')}: {conta.get('accountEquity')}")
            print(f"   [{rotulo}] => A API FUNCIONA por este caminho.")
        else:
            causa, passo = DIAGNOSTICO.get(codigo, ("CODIGO NAO MAPEADO", "Me mande o codigo e a mensagem."))
            print(f"   [{rotulo}] => {causa}. {passo}")


if __name__ == "__main__":
    main()
