'''
bitget_connector.py — Conector Bitget API v2 - COMPLETO E CORRIGIDO
'''

from __future__ import annotations

import os, sys, hmac, json, math, time, base64, hashlib, logging, threading, uuid
from logging.handlers import RotatingFileHandler
from decimal import Decimal, ROUND_CEILING
from typing import Any, Dict, Optional
from urllib.parse import urlencode

import requests

try:
    from dotenv import load_dotenv, find_dotenv
    import pathlib
    # Prioridade: .env na pasta do conector → pasta de trabalho atual → busca automática
    _env_candidates = [
        pathlib.Path(__file__).parent / '.env',   # mesmo diretório do script
        pathlib.Path.cwd() / '.env',              # diretório de trabalho
    ]
    _loaded = False
    for _env_path in _env_candidates:
        if _env_path.exists():
            load_dotenv(_env_path, override=False)
            _loaded = True
            break
    if not _loaded:
        load_dotenv(find_dotenv(usecwd=True))     # fallback busca automática
except Exception:
    pass

logger = logging.getLogger(__name__)
logger.setLevel(getattr(logging, os.getenv("LOG_LEVEL","INFO").upper()))
logger.propagate = False

if not logger.handlers:
    handler = logging.StreamHandler()
    formatter = logging.Formatter("%(asctime)s [%(levelname)s] bitget_connector: %(message)s")
    handler.setFormatter(formatter)
    logger.addHandler(handler)

# ------------- LOG DE ERROS EM ARQUIVO -------------
# Guarda codigo e mensagem de todo erro da Bitget e o modo de conta ativo.
# Nunca recebe cabecalhos, assinatura ou credenciais.
_LOG_DIR = os.path.dirname(os.path.abspath(sys.executable if getattr(sys, "frozen", False) else __file__))
_file_log = logging.getLogger("bitget_arquivo")
_file_log.setLevel(logging.INFO)
_file_log.propagate = False
if not _file_log.handlers:
    try:
        _fh = RotatingFileHandler(os.path.join(_LOG_DIR, "bitget_erros.log"),
                                  maxBytes=2_000_000, backupCount=3, encoding="utf-8", delay=True)
        _fh.setFormatter(logging.Formatter("%(asctime)s [%(levelname)s] %(message)s"))
        _file_log.addHandler(_fh)
    except OSError as e:
        logger.warning("Nao foi possivel criar bitget_erros.log: %s", e)

# Configurações
BITGET_BASE = os.environ.get("BITGET_BASE_URL", "https://api.bitget.com")

API_KEY = os.environ.get("BITGET_API_KEY", "")
API_SECRET = os.environ.get("BITGET_API_SECRET", "")
API_PASSPHRASE = os.environ.get("BITGET_API_PASSPHRASE", "")

DEFAULT_PRODUCT_TYPE = os.environ.get("BITGET_PRODUCT_TYPE", "USDT-FUTURES")

# Validação das credenciais
if not API_KEY or not API_SECRET or not API_PASSPHRASE:
    logger.error("❌ CREDENCIAIS BITGET NÃO ENCONTRADAS!")
    logger.error("Verifique se BITGET_API_KEY, BITGET_API_SECRET e BITGET_API_PASSPHRASE estão definidos no .env")
else:
    logger.info("✅ Credenciais Bitget carregadas")

def _limpar(texto: Any) -> str:
    """Remove as credenciais de qualquer texto antes de ir para log ou resposta."""
    s = str(texto)
    for segredo in (API_KEY, API_SECRET, API_PASSPHRASE):
        if segredo:
            s = s.replace(segredo, "***")
    return s[:500]

def _log_erro(method: str, path: str, http: Any, code: Any, msg: Any) -> None:
    linha = f"{method.upper()} {path} | HTTP {http} | codigo {code} | {_limpar(msg)}"
    logger.error("[BITGET] %s", linha)
    _file_log.error("modo=%s | %s", _modo_atual or "indefinido", linha)

# ------------- MODO PAPER -------------
# Ligado por padrao. So PAPER_MODE=0 libera envio real para a Bitget.
PAPER_MODE = os.environ.get("PAPER_MODE", "1").strip().strip("'\"").lower() not in ("0", "false", "nao", "não", "no", "off")

# ------------- MODO DA CONTA -------------
# classica = API v2 | unificada = API v3 | auto = testa a v2 e troca se vier 40085
COD_CONTA_UNIFICADA = "40085"
ACCOUNT_MODE = os.environ.get("ACCOUNT_MODE", "auto").strip().strip("'\"").lower().replace("á", "a")
if ACCOUNT_MODE not in ("classica", "unificada", "auto"):
    logger.warning("ACCOUNT_MODE invalido; usando auto")
    ACCOUNT_MODE = "auto"
_modo_atual: Optional[str] = None
_modo_lock = threading.RLock()

SESSION = requests.Session()
SESSION.headers.update({"Content-Type":"application/json"})

# ------------- HELPER FUNCTIONS -------------
def _ts_ms() -> str:
    return str(int(time.time()*1000))

def _pt_v2(product_type: Optional[str]) -> str:
    if not product_type:
        return "USDT-FUTURES"
    p = product_type.strip().upper()
    if p in ("UMCBL", "USDT", "USDT-FUTURES", "USDT_FUTURES"):
        return "USDT-FUTURES"
    if p in ("CMCBL", "COIN", "COIN-FUTURES", "COIN_FUTURES"):
        return "COIN-FUTURES"
    if p in ("USDC", "USDC-FUTURES", "USDC_FUTURES"):
        return "USDC-FUTURES"
    return p

# Normaliza DEFAULT_PRODUCT_TYPE agora que _pt_v2 esta definida
DEFAULT_PRODUCT_TYPE = _pt_v2(DEFAULT_PRODUCT_TYPE)

def _norm_symbol(symbol: str) -> str:
    """Normaliza simbolo removendo sufixos"""
    s = (symbol or "").upper().strip()
    for suf in ("_UMCBL", "_CMCBL", "_USDC"):
        if s.endswith(suf):
            s = s[:-len(suf)]
    return s

def _full_symbol(base: str, product_type: str) -> str:
    """Monta simbolo completo para API v2 sem duplicar sufixo"""
    base = _norm_symbol(base)
    pt = _pt_v2(product_type)
    if pt == "USDT-FUTURES":
        return base if base.endswith("USDT") else f"{base}USDT"
    elif pt == "COIN-FUTURES":
        return base if base.endswith("USD") else f"{base}USD"
    elif pt == "USDC-FUTURES":
        return base if base.endswith("USDC") else f"{base}USDC"
    return base

def _sign(ts: str, method: str, path: str, body: str, query: Optional[Dict[str,Any]]=None) -> str:
    qs = ""
    if query:
        qs = "?" + urlencode(query)
    msg = f"{ts}{method.upper()}{path}{qs}{body}"
    mac = hmac.new(API_SECRET.encode(), msg.encode(), hashlib.sha256).digest()
    return base64.b64encode(mac).decode()

def _auth_headers(ts: str, sign: str) -> Dict[str,str]:
    return {
        "ACCESS-KEY": API_KEY,
        "ACCESS-SIGN": sign,
        "ACCESS-TIMESTAMP": ts,
        "ACCESS-PASSPHRASE": API_PASSPHRASE,
        "Content-Type": "application/json",
    }

def _request_json(method: str, path: str, params: Optional[Dict[str,Any]]=None, 
                 body: Optional[Dict[str,Any]]=None, auth: bool=False,
                 retries: Optional[int]=None) -> Any:
    
    url_path = path if path.startswith("/") else ("/" + path)
    url = f"{BITGET_BASE}{url_path}"
    data = "" if not body else json.dumps(body, separators=(",", ":"))
    headers = {"Content-Type": "application/json"}

    if PAPER_MODE and auth and method.upper() != "GET":
        logger.info("[PAPER] %s %s NAO enviado: %s", method.upper(), url_path, _limpar(data))
        _file_log.info("[PAPER] %s %s nao enviado", method.upper(), url_path)
        oid = f"paper-{uuid.uuid4().hex[:16]}"
        return {"code": "00000", "msg": "paper", "data": {"orderId": oid, "paper": True}}

    timeout_val = int(os.getenv("BITGET_HTTP_TIMEOUT", "30"))
    if retries is None:
        max_retries = int(os.getenv("BITGET_HTTP_MAX_RETRIES", "3"))
    else:
        max_retries = retries
    last_exc = None

    for attempt in range(max_retries + 1):
        try:
            if auth:
                ts = _ts_ms()
                sign = _sign(ts, method, url_path, data, params)
                headers.update(_auth_headers(ts, sign))

            logger.debug(f"🔧 Request: {method} {url} | params: {params}")

            resp = requests.request(
                method.upper(),
                url,
                params=params,
                data=data if data else None,
                headers=headers,
                timeout=timeout_val
            )

            # Tratamento de rate limit
            if resp.status_code == 429:
                wait_s = (attempt + 1) * 10
                logger.warning(f"⏳ Rate limit. Aguardando {wait_s}s")
                time.sleep(wait_s)
                continue

            # Tratamento de erro de servidor
            elif resp.status_code >= 500:
                if attempt < max_retries:
                    wait_s = (attempt + 1) * 5
                    logger.warning(f"🔧 Server error {resp.status_code}. Retry in {wait_s}s")
                    time.sleep(wait_s)
                    continue

            # Erro HTTP: devolve o codigo e a mensagem da propria Bitget.
            # Recusa (4xx) nao e repetida, porque a resposta seria a mesma.
            if resp.status_code >= 400:
                try:
                    erro = resp.json()
                except ValueError:
                    erro = None
                if not isinstance(erro, dict) or "code" not in erro:
                    erro = {"code": f"HTTP{resp.status_code}", "msg": resp.text[:200]}
                _log_erro(method, url_path, resp.status_code, erro.get("code"), erro.get("msg"))
                return {"code": str(erro.get("code")), "msg": _limpar(erro.get("msg")), "data": erro.get("data") or []}

            result = resp.json()
            logger.debug(f"✅ Response: {result.get('code', 'N/A')} - {result.get('msg', 'Success')}")
            if str(result.get("code")) != "00000":
                _log_erro(method, url_path, resp.status_code, result.get("code"), result.get("msg"))
            
            return result

        except requests.exceptions.Timeout as e:
            last_exc = e
            logger.warning(f"⏱️ Timeout tentativa {attempt + 1}/{max_retries + 1}")
            if attempt < max_retries:
                time.sleep(5)
                continue
            else:
                _log_erro(method, url_path, "-", "TIMEOUT", "sem resposta da Bitget")
                raise

        except requests.exceptions.ConnectionError as e:
            last_exc = e
            logger.warning(f"🔌 Connection error tentativa {attempt + 1}/{max_retries + 1}")
            if attempt < max_retries:
                time.sleep(5)
                continue
            else:
                _log_erro(method, url_path, "-", "CONEXAO", type(e).__name__)
                raise

        except Exception as e:
            last_exc = e
            _log_erro(method, url_path, "-", "INESPERADO", f"{type(e).__name__}: {e}")
            if attempt < max_retries:
                time.sleep(5)
                continue
            raise

    if last_exc:
        raise last_exc
    _log_erro(method, url_path, 429, "429", "limite de requisicoes atingido")
    raise RuntimeError("Erro desconhecido em _request_json")

# ------------- SELECAO DO MODO DE CONTA -------------
def _definir_modo(modo: str, motivo: str) -> None:
    global _modo_atual
    if _modo_atual != modo:
        _modo_atual = modo
        api = "v3" if modo == "unificada" else "v2"
        texto = f"MODO DE CONTA ATIVO: {modo.upper()} (API {api}) | {motivo} | PAPER_MODE={'ligado' if PAPER_MODE else 'DESLIGADO'}"
        logger.info(texto)
        _file_log.info(texto)

def modo_conta() -> Optional[str]:
    """'classica', 'unificada' ou None quando nao foi possivel identificar."""
    with _modo_lock:
        if ACCOUNT_MODE != "auto":
            _definir_modo(ACCOUNT_MODE, "definido no .env")
        elif _modo_atual is None:
            r = _request_json("GET", "/api/v2/mix/account/accounts",
                              params={"productType": DEFAULT_PRODUCT_TYPE}, auth=True, retries=0)
            code = str((r or {}).get("code"))
            if code == "00000":
                _definir_modo("classica", "auto: a v2 respondeu")
            elif code == COD_CONTA_UNIFICADA:
                _definir_modo("unificada", "auto: a v2 devolveu 40085")
            # Outro erro (IP, chave, permissao...): nao adivinha. Tenta de novo na proxima chamada.
        return _modo_atual

def _por_modo(v2, v3) -> Any:
    """Executa v2 ou v3 conforme a conta. Sem modo identificado, nada e enviado."""
    modo = modo_conta()
    if modo is None:
        return {"code": "MODO_INDEFINIDO", "data": [],
                "msg": "conta nao identificada; veja o codigo da Bitget em bitget_erros.log"}
    if modo == "unificada":
        return v3()
    r = v2()
    # Conta migrada com o bot ligado: a v2 recusou (nada foi executado), segue pela v3.
    if ACCOUNT_MODE == "auto" and str((r or {}).get("code")) == COD_CONTA_UNIFICADA:
        _definir_modo("unificada", "auto: a conta migrou durante a execucao")
        return v3()
    return r

# ------------- CONTA UNIFICADA (API v3) -------------
# As respostas saem com os nomes de campo da v2, que o resto do bot ja le.
def _v3_saldo() -> Any:
    r = _request_json("GET", "/api/v3/account/assets", auth=True)
    if r.get("code") != "00000":
        return r
    ativos = (r.get("data") or {}).get("assets") or []
    return {"code": "00000", "msg": r.get("msg"), "data": [{
        "marginCoin": a.get("coin", ""),
        "equity": a.get("equity", "0"),
        "accountEquity": a.get("equity", "0"),
        "usdtEquity": a.get("equity", "0") if a.get("coin") == "USDT" else "0",
        "available": a.get("available", "0"),
        "locked": a.get("locked", "0"),
    } for a in ativos]}

def _v3_posicoes(pt: str) -> Any:
    r = _request_json("GET", "/api/v3/position/current-position", params={"category": pt}, auth=True)
    if r.get("code") != "00000":
        return r
    lista = (r.get("data") or {}).get("list") or []
    return {"code": "00000", "msg": r.get("msg"), "data": [{
        "symbol": p.get("symbol"),
        "marginCoin": p.get("marginCoin"),
        "holdSide": p.get("posSide"),
        "posMode": p.get("holdMode"),
        "marginMode": p.get("marginMode"),
        "marginSize": p.get("positionBalance"),
        "leverage": p.get("leverage"),
        "total": p.get("total") or "0",
        "available": p.get("available") or "0",
        "openPriceAvg": p.get("avgPrice"),
        "breakEvenPrice": p.get("breakEvenPrice"),
        "markPrice": p.get("markPrice") or "0",
        "liquidationPrice": p.get("liquidationPrice") or "0",
        "unrealizedPL": p.get("unrealisedPnl") or "0",
        "achievedProfits": p.get("curRealisedPnl") or "0",
        "cTime": p.get("createdTime"),
        "uTime": p.get("updatedTime"),
    } for p in lista]}

def _v3_enviar_ordem(body: Dict[str, Any]) -> Any:
    """Envia uma unica vez. Sem resposta clara, confere pelo clientOid em vez de reenviar."""
    try:
        r = _request_json("POST", "/api/v3/trade/place-order", body=body, auth=True, retries=0)
    except requests.exceptions.RequestException as e:
        r = {"code": "SEM_RESPOSTA", "data": {}, "msg": type(e).__name__}
    if str(r.get("code")) not in ("SEM_RESPOSTA", "40010", "40725", "45001") and not str(r.get("code")).startswith("HTTP5"):
        return r
    for _ in range(3):
        time.sleep(1)
        try:
            q = _request_json("GET", "/api/v3/trade/order-info",
                              params={"clientOid": body["clientOid"]}, auth=True, retries=0)
        except requests.exceptions.RequestException:
            continue
        d = q.get("data") or {}
        if q.get("code") == "00000" and isinstance(d, dict) and d.get("orderId"):
            if d.get("orderStatus") == "cancelled" and float(d.get("cumExecQty") or 0) == 0:
                break
            return {"code": "00000", "msg": "confirmada pelo clientOid",
                    "data": {"orderId": d["orderId"], "clientOid": body["clientOid"]}}
    return r

def _lado_fechamento(hold_side: Optional[str]) -> tuple:
    """(side que fecha, posSide) a partir de long/short ou buy/sell."""
    pos = "short" if (hold_side or "").strip().lower() in ("short", "sell") else "long"
    return ("sell" if pos == "long" else "buy"), pos

def _v3_tpsl(sym: str, pt: str, hold_side: Optional[str], pos_mode: str, trigger: str,
             tp: Optional[str], sl: Optional[str], qty: Optional[str]) -> Any:
    side, pos_side = _lado_fechamento(hold_side)
    gatilho = "mark" if trigger == "mark_price" else "market"
    body: Dict[str, Any] = {"category": pt, "symbol": sym, "type": "tpsl", "side": side,
                            "tpslMode": "partial" if qty else "full",
                            "clientOid": f"tmdsl-{uuid.uuid4().hex[:20]}"}
    if qty:
        body["qty"] = qty
    if pos_mode == "hedge_mode":
        body["posSide"] = pos_side
    else:
        body["reduceOnly"] = "yes"
    if tp:
        body.update(takeProfit=tp, tpTriggerBy=gatilho, tpOrderType="market")
    if sl:
        body.update(stopLoss=sl, slTriggerBy=gatilho, slOrderType="market")
    logger.info("TPSL SEND (v3) BODY: %s", json.dumps(body, ensure_ascii=False))
    return _request_json("POST", "/api/v3/trade/place-strategy-order", body=body, auth=True, retries=0)

def futures_pos_mode(productType: str = DEFAULT_PRODUCT_TYPE) -> Any:
    """Modo de posicao da conta: one_way_mode ou hedge_mode."""
    def v2():
        r = _request_json("GET", "/api/v2/mix/account/accounts",
                          params={"productType": _pt_v2(productType)}, auth=True)
        d = r.get("data")
        if r.get("code") == "00000" and isinstance(d, list) and d:
            return {"code": "00000", "data": {"posMode": d[0].get("posMode", "one_way_mode")}}
        return r if r.get("code") != "00000" else None
    def v3():
        r = _request_json("GET", "/api/v3/account/settings", auth=True)
        if r.get("code") != "00000":
            return r
        return {"code": "00000", "data": {"posMode": (r.get("data") or {}).get("holdMode") or "one_way_mode"}}
    try:
        return _por_modo(v2, v3)
    except Exception as e:
        logger.error(f"❌ Erro ao buscar modo de posicao: {e}")
        return {"code": "99999", "data": {}, "msg": str(e)}

# ------------- API FUNCTIONS -------------
def futures_contracts(productType: str = DEFAULT_PRODUCT_TYPE) -> Any:
    """Obtém lista de contratos disponíveis"""
    try:
        return _request_json("GET", "/api/v2/mix/market/contracts", 
                           params={"productType": _pt_v2(productType)}, auth=False)
    except Exception as e:
        logger.error(f"❌ Erro ao buscar contratos: {e}")
        return {"code": "99999", "data": [], "msg": str(e)}

def futures_candles(symbol: str, period: str="1m", limit: int=100, 
                   productType: str=DEFAULT_PRODUCT_TYPE, 
                   startTime: Optional[int]=None, endTime: Optional[int]=None) -> Any:
    """Obtém candles históricos"""
    try:
        # Mapeamento de período
        mp = {"1m":60,"3m":180,"5m":300,"15m":900,"30m":1800,
              "1h":3600,"2h":7200,"4h":14400,"6h":21600,
              "12h":43200,"1d":86400,"1w":604800}
        
        gran = mp.get(period.lower(), 60)
        params = {
            "symbol": _full_symbol(symbol, productType),  # Usar símbolo completo
            "productType": _pt_v2(productType),
            "granularity": gran,
            "limit": max(1, min(int(limit or 100), 300)),
        }
        if startTime is not None: 
            params["startTime"] = int(startTime)
        if endTime is not None: 
            params["endTime"] = int(endTime)
            
        return _request_json("GET", "/api/v2/mix/market/candles", params=params, auth=False)
    except Exception as e:
        logger.error(f"❌ Erro ao buscar candles: {e}")
        return {"code": "99999", "data": [], "msg": str(e)}

def futures_balance(productType: str = DEFAULT_PRODUCT_TYPE) -> Any:
    """Obtém saldo da conta"""
    try:
        return _por_modo(
            lambda: _request_json("GET", "/api/v2/mix/account/accounts",
                                  params={"productType": _pt_v2(productType)}, auth=True),
            _v3_saldo)
    except Exception as e:
        logger.error(f"❌ Erro ao buscar saldo: {e}")
        return {"code": "99999", "data": [], "msg": str(e)}

def futures_positions(productType: str = DEFAULT_PRODUCT_TYPE) -> Any:
    """Obtém posições abertas"""
    try:
        return _por_modo(
            lambda: _request_json("GET", "/api/v2/mix/position/all-position",
                                  params={"productType": _pt_v2(productType)}, auth=True),
            lambda: _v3_posicoes(_pt_v2(productType)))
    except Exception as e:
        logger.error(f"❌ Erro ao buscar posições: {e}")
        return {"code": "99999", "data": [], "msg": str(e)}

def futures_set_leverage(symbol: str, leverage: int, productType: str = DEFAULT_PRODUCT_TYPE, 
                        marginMode: str = "crossed", holdSide: Optional[str]=None, 
                        marginCoin: Optional[str]=None) -> Any:
    """Configura alavancagem"""
    try:
        # marginCoin e obrigatorio na API v2 — default USDT
        mc = marginCoin if marginCoin else "USDT"
        body = {
            "symbol": _full_symbol(symbol, productType),
            "productType": _pt_v2(productType),
            "leverage": str(leverage),
            "marginMode": marginMode,
            "marginCoin": mc,
        }
        if holdSide:
            body["holdSide"] = holdSide
        if marginCoin:
            body["marginCoin"] = marginCoin
            
        def v3():
            b3 = {"category": body["productType"], "symbol": body["symbol"],
                  "leverage": body["leverage"], "marginMode": marginMode}
            if marginMode == "isolated" and holdSide:
                b3["posSide"] = _lado_fechamento(holdSide)[1]
            return _request_json("POST", "/api/v3/account/set-leverage", body=b3, auth=True)

        return _por_modo(
            lambda: _request_json("POST", "/api/v2/mix/account/set-leverage", body=body, auth=True), v3)
    except Exception as e:
        logger.error(f"❌ Erro ao configurar leverage: {e}")
        return {"code": "99999", "data": {}, "msg": str(e)}

def futures_place_order(symbol: str, side: str, type_: str, quantity: float, 
                       productType: str = DEFAULT_PRODUCT_TYPE, marginMode: str = "crossed", 
                       marginCoin: str = "USDT", reduceOnly: str = "NO", 
                       price: Optional[float] = None, clientOid: Optional[str] = None, 
                       timeInForceValue: str = "normal", tradeSide: Optional[str] = None,
                       posMode: str = "one_way_mode") -> Any:
    """Coloca uma ordem respeitando minTradeNum/sizeMultiplier da Bitget."""
    try:
        if not clientOid:
            clientOid = f"tmd-{int(time.time()*1000)}"

        sym = _full_symbol(symbol, productType)
        pt = _pt_v2(productType)
        size_str = _normalize_order_size(sym, pt, quantity)

        body = {
            "symbol": sym,
            "productType": pt,
            "marginMode": marginMode,
            "marginCoin": marginCoin.upper(),
            "side": side.lower(),
            "orderType": type_.lower(),
            "size": size_str,
            "clientOid": clientOid,
            "reduceOnly": reduceOnly,
        }

        tif_map = {"normal": "gtc", "gtc": "gtc", "ioc": "ioc", "fok": "fok", "post_only": "post_only"}
        body["force"] = tif_map.get((timeInForceValue or "normal").lower(), "gtc")

        if posMode == "hedge_mode":
            if not tradeSide:
                tradeSide = "close" if str(reduceOnly).upper() == "YES" else "open"
            body["tradeSide"] = tradeSide

        if type_.lower() == "limit" and price is not None:
            meta = _contract_meta(sym, pt)
            price_place = int(meta.get('pricePlace', 2))
            body["price"] = str(normalize_price(float(price), price_place))

        def v3():
            fechando = str(reduceOnly).upper() == "YES"
            b3 = {"category": pt, "symbol": sym, "side": body["side"], "orderType": body["orderType"],
                  "qty": size_str, "marginMode": marginMode, "clientOid": clientOid}
            if posMode == "hedge_mode":
                comprado = body["side"] == "buy"
                b3["posSide"] = "long" if comprado != fechando else "short"
            else:
                b3["reduceOnly"] = "yes" if fechando else "no"
            if body["orderType"] == "limit":
                b3["price"] = body.get("price")
                b3["timeInForce"] = body["force"]
            logger.info("ORDER SEND (v3) BODY: %s", json.dumps(b3, ensure_ascii=False))
            return _v3_enviar_ordem(b3)

        def v2():
            logger.info("ORDER SEND BODY: %s", json.dumps(body, ensure_ascii=False))
            return _request_json("POST", "/api/v2/mix/order/place-order", body=body, auth=True)

        return _por_modo(v2, v3)
    except Exception as e:
        logger.error(f"❌ Erro ao colocar ordem: {e}")
        return {"code": "99999", "data": {}, "msg": str(e)}

# ─────────────────────────────────────────────────────────────────────────────
# FUNÇÕES UTILITÁRIAS DE PRECISÃO E VALIDAÇÃO
# ─────────────────────────────────────────────────────────────────────────────

def normalize_size(size: float, precision: int) -> float:
    """Garante que o size respeita volumePlace do contrato"""
    if size is None or size <= 0:
        return 0.0
    return float(f"{size:.{precision}f}")

def normalize_price(price: float, precision: int) -> float:
    """Garante que o price respeita pricePlace do contrato"""
    if price is None or price <= 0:
        return 0.0
    return float(f"{price:.{precision}f}")

def validate_tpsl_payload(tp: float, sl: float, size: float) -> bool:
    """Retorna False se o payload for inválido — evita erro 400 na Bitget"""
    if (tp is None or tp <= 0) and (sl is None or sl <= 0):
        logger.warning("validate_tpsl_payload: tp e sl ambos inválidos")
        return False
    if size is None or size <= 0:
        logger.warning("validate_tpsl_payload: size inválido (%s)", size)
        return False
    return True

def sanitize_order_params(symbol: str, size: float, price: float,
                           volume_precision: int, price_precision: int) -> tuple:
    """Normaliza symbol, size e price para os valores aceitos pela Bitget"""
    size  = normalize_size(size, volume_precision)
    price = normalize_price(price, price_precision) if price else price
    return symbol, size, price


_CONTRACT_CACHE: Dict[str, Dict[str, Any]] = {}


def _dec_str(v: Any) -> str:
    s = format(Decimal(str(v)), 'f')
    if '.' in s:
        s = s.rstrip('0').rstrip('.')
    return s or '0'


def _contract_meta(symbol: str, productType: str = DEFAULT_PRODUCT_TYPE) -> Dict[str, Any]:
    sym = _full_symbol(symbol, productType)
    key = f"{_pt_v2(productType)}:{sym}"
    if key in _CONTRACT_CACHE:
        return _CONTRACT_CACHE[key]

    try:
        resp = futures_contracts(productType)
        data = resp.get('data', []) if isinstance(resp, dict) else []
        for item in data if isinstance(data, list) else [data]:
            if str(item.get('symbol', '')).upper() == sym.upper():
                _CONTRACT_CACHE[key] = item
                return item
    except Exception as e:
        logger.warning(f"contract meta lookup falhou para {sym}: {e}")

    meta = {
        'symbol': sym,
        'minTradeNum': '0.001',
        'sizeMultiplier': '0.001',
        'volumePlace': '3',
        'pricePlace': '2',
    }
    _CONTRACT_CACHE[key] = meta
    return meta


def _normalize_order_size(symbol: str, productType: str, size) -> str:
    meta = _contract_meta(symbol, productType)
    qty = Decimal(str(size))
    min_qty = Decimal(str(meta.get('minTradeNum', '0.001')))
    step = Decimal(str(meta.get('sizeMultiplier') or '0'))
    if step <= 0:
        vp = int(meta.get('volumePlace', 3))
        step = Decimal('1').scaleb(-vp)

    qty = max(qty, min_qty)
    steps = (qty / step).to_integral_value(rounding=ROUND_CEILING)
    normalized = steps * step
    return _dec_str(normalized)


def _map_hold_side(raw_side: Optional[str], pos_mode: str = 'one_way_mode') -> str:
    s = (raw_side or '').strip().lower()
    if pos_mode == 'one_way_mode':
        mapping = {
            'long': 'buy', 'buy': 'buy',
            'short': 'sell', 'sell': 'sell',
        }
        return mapping.get(s, 'buy')
    mapping = {
        'long': 'long', 'buy': 'long',
        'short': 'short', 'sell': 'short',
    }
    return mapping.get(s, 'long')


def futures_place_tpsl(symbol: str, marginCoin: str,
                      planType: str = "profit_plan",
                      triggerPrice: Optional[float] = None,
                      executePrice: Optional[float] = None,
                      size: Optional[float] = None,
                      holdSide: Optional[str] = None,
                      side: Optional[str] = None,
                      **kwargs) -> Any:
    """
    TP ou SL separado.
    Endpoint: /api/v2/mix/order/place-tpsl-order
    IMPORTANTE: holdSide é obrigatório também no one_way_mode, mas com valores buy/sell.
    """
    try:
        pt  = _pt_v2(kwargs.get('productType', DEFAULT_PRODUCT_TYPE))
        sym = _full_symbol(symbol, pt)

        pos_mode = kwargs.get("posMode", "one_way_mode")

        pt_map = {
            "pos_profit":"profit_plan","profit":"profit_plan",
            "pos_loss":"loss_plan","loss":"loss_plan",
            "profit_plan":"profit_plan","loss_plan":"loss_plan",
        }
        plan = pt_map.get(planType.lower(), planType.lower())

        try:
            trg_float = float(triggerPrice) if triggerPrice is not None else 0
        except (ValueError, TypeError):
            trg_float = 0
        if trg_float <= 0:
            logger.error("place-tpsl-order: triggerPrice inválido (%s)", triggerPrice)
            return {"code":"99999","data":{},"msg":"triggerPrice inválido"}

        size_str = _normalize_order_size(sym, pt, size) if size else None
        if not size_str or Decimal(size_str) <= 0:
            logger.error("place-tpsl-order: size inválido (%s)", size)
            return {"code":"99999","data":{},"msg":"size inválido"}

        meta = _contract_meta(sym, pt)
        price_prec = int(kwargs.get("pricePlace", meta.get("pricePlace", 2)))
        trg_norm = normalize_price(float(trg_float), price_prec)

        raw_side = holdSide or side or "long"
        hold_side_mapped = _map_hold_side(raw_side, pos_mode)

        body = {
            "symbol":       sym,
            "productType":  pt,
            "marginCoin":   marginCoin.upper(),
            "planType":     plan,
            "triggerType":  kwargs.get("triggerType", "mark_price"),
            "triggerPrice": str(trg_norm),
            "executePrice": "0",
            "holdSide":     hold_side_mapped,
            "size":         size_str,
        }

        skip = {'symbol','productType','marginCoin','planType','holdSide',
                'side','triggerType','executePrice','posMode',
                'volumePlace','pricePlace'}
        for k, v in kwargs.items():
            if k not in skip and v is not None:
                body[k] = v

        def v2():
            logger.info("TPSL SEND (tpsl-order) BODY: %s", json.dumps(body, ensure_ascii=False))
            return _request_json("POST", "/api/v2/mix/order/place-tpsl-order", body=body, auth=True)

        def v3():
            preco = _dec_str(trg_norm)
            if plan not in ("profit_plan", "loss_plan"):
                return {"code": "99999", "data": {}, "msg": f"planType sem equivalente na v3: {plan}"}
            return _v3_tpsl(sym, pt, raw_side, pos_mode, body["triggerType"],
                            tp=preco if plan == "profit_plan" else None,
                            sl=preco if plan == "loss_plan" else None, qty=size_str)

        return _por_modo(v2, v3)
    except Exception as e:
        logger.error(f"❌ Erro place-tpsl-order: {e}")
        return {"code": "99999", "data": {}, "msg": str(e)}


def futures_place_pos_tpsl(symbol: str, marginCoin: str,
                           holdSide: str = "long",
                           tp_price: Optional[float] = None,
                           sl_price: Optional[float] = None,
                           productType: str = None,
                           triggerType: str = "mark_price",
                           posMode: str = "one_way_mode") -> Any:
    """
    TP e SL juntos.
    OBS: algumas contas/ambientes Bitget têm comportamento inconsistente nesse endpoint.
    Se falhar, o fluxo deve cair para o fallback com tpsl-order separados.
    """
    try:
        if (tp_price is None or tp_price <= 0) and (sl_price is None or sl_price <= 0):
            logger.error("place-pos-tpsl: tp e sl ambos inválidos")
            return {"code":"99999","data":{},"msg":"tp e sl inválidos"}

        pt  = _pt_v2(productType or DEFAULT_PRODUCT_TYPE)
        sym = _full_symbol(symbol, pt)
        hs = _map_hold_side(holdSide, posMode)

        body: Dict[str, Any] = {
            "symbol":      sym,
            "productType": pt,
            "marginCoin":  marginCoin.upper(),
            "holdSide":    hs,
        }

        if tp_price is not None and float(tp_price) > 0:
            body["stopSurplusTriggerPrice"] = str(tp_price)
        if sl_price is not None and float(sl_price) > 0:
            body["stopLossTriggerPrice"] = str(sl_price)

        def v2():
            logger.info("TPSL SEND (pos) BODY: %s", json.dumps(body, ensure_ascii=False))
            return _request_json("POST", "/api/v2/mix/order/place-pos-tpsl", body=body, auth=True)

        def v3():
            tp3, sl3 = body.get("stopSurplusTriggerPrice"), body.get("stopLossTriggerPrice")
            return _v3_tpsl(sym, pt, holdSide, posMode, triggerType,
                            tp=_dec_str(tp3) if tp3 else None, sl=_dec_str(sl3) if sl3 else None, qty=None)

        return _por_modo(v2, v3)
    except Exception as e:
        logger.error(f"❌ Erro place-pos-tpsl: {e}")
        return {"code": "99999", "data": {}, "msg": str(e)}



def futures_ticker(symbol: str, productType: str = DEFAULT_PRODUCT_TYPE) -> Any:
    """Obtém ticker de preço — bid, ask, last, volume"""
    try:
        return _request_json("GET", "/api/v2/mix/market/ticker",
                             params={"symbol": _full_symbol(symbol, productType),
                                     "productType": _pt_v2(productType)},
                             auth=False)
    except Exception as e:
        logger.error(f"❌ Erro ao buscar ticker: {e}")
        return {"code": "99999", "data": {}, "msg": str(e)}


# Teste de conexão inicial
# ═══════════════════════════════════════════════════════════════════════════
# MESA OTC — SPOT + ASSET FUNCTIONS
# ═══════════════════════════════════════════════════════════════════════════

def spot_assets(coin: str = "") -> Any:
    """Saldo spot do usuário (BRL, USDT, etc)"""
    try:
        params = {}
        if coin:
            params["coin"] = coin.upper()
        return _request_json("GET", "/api/v2/spot/account/assets",
                             params=params, auth=True)
    except Exception as e:
        logger.error(f"❌ spot_assets: {e}")
        return {"code": "99999", "data": [], "msg": str(e)}


def spot_ticker(symbol: str = "USDTBRL") -> Any:
    """Cotação spot em tempo real"""
    try:
        return _request_json("GET", "/api/v2/spot/market/tickers",
                             params={"symbol": symbol}, auth=False)
    except Exception as e:
        logger.error(f"❌ spot_ticker: {e}")
        return {"code": "99999", "data": [], "msg": str(e)}


def spot_place_order(symbol: str, side: str, order_type: str,
                     quantity: float = None, quote_qty: float = None,
                     client_oid: str = "") -> Any:
    """
    Ordem spot — comprar USDT com BRL ou vender USDT por BRL.
    side: 'buy' ou 'sell'
    order_type: 'market' ou 'limit'
    quantity: quantidade base (USDT)
    quote_qty: quantidade quote (BRL) — para compra com valor em BRL
    """
    try:
        if not client_oid:
            client_oid = f"mesa-{int(time.time()*1000)}"
        body: Dict[str, Any] = {
            "symbol":    symbol.upper(),
            "side":      side.lower(),
            "orderType": order_type.lower(),
            "clientOid": client_oid,
            "force":     "gtc",
        }
        if quote_qty is not None:
            body["quoteSize"] = str(quote_qty)   # comprar com X BRL
        elif quantity is not None:
            body["size"] = str(quantity)          # comprar X USDT
        logger.info(f"SPOT ORDER: {body}")
        return _request_json("POST", "/api/v2/spot/trade/place-order",
                             body=body, auth=True)
    except Exception as e:
        logger.error(f"❌ spot_place_order: {e}")
        return {"code": "99999", "data": {}, "msg": str(e)}


def spot_order_info(order_id: str = "", client_oid: str = "",
                    symbol: str = "") -> Any:
    """Status de uma ordem spot pelo ID"""
    try:
        params: Dict[str, Any] = {}
        if order_id:    params["orderId"]   = order_id
        if client_oid:  params["clientOid"] = client_oid
        if symbol:      params["symbol"]    = symbol.upper()
        return _request_json("GET", "/api/v2/spot/trade/orderInfo",
                             params=params, auth=True)
    except Exception as e:
        logger.error(f"❌ spot_order_info: {e}")
        return {"code": "99999", "data": {}, "msg": str(e)}


def asset_coin_info(coin: str = "USDT") -> Any:
    """
    Redes disponíveis para saque de uma moeda.
    Retorna chains com taxas e mínimos.
    """
    try:
        return _request_json("GET", "/api/v2/common/coin-info",
                             params={"coin": coin.upper()}, auth=False)
    except Exception as e:
        logger.error(f"❌ asset_coin_info: {e}")
        return {"code": "99999", "data": [], "msg": str(e)}


def asset_withdraw(coin: str, address: str, chain: str,
                   amount: float, remark: str = "",
                   client_oid: str = "") -> Any:
    """
    Sacar USDT para carteira externa.
    chain: 'TRC20', 'ERC20', 'BEP20', 'SOL', 'MATIC', etc.
    """
    try:
        if not client_oid:
            client_oid = f"wd-{int(time.time()*1000)}"
        body = {
            "coin":      coin.upper(),
            "address":   address.strip(),
            "chain":     chain.upper(),
            "size":      str(amount),
            "clientOid": client_oid,
            "transferType": "on_chain",
        }
        if remark:
            body["remark"] = remark
        logger.info(f"WITHDRAW: coin={coin} chain={chain} addr={address[:8]}... amt={amount}")
        return _request_json("POST", "/api/v2/asset/withdraw",
                             body=body, auth=True)
    except Exception as e:
        logger.error(f"❌ asset_withdraw: {e}")
        return {"code": "99999", "data": {}, "msg": str(e)}


def asset_withdraw_record(coin: str = "USDT", limit: int = 20) -> Any:
    """Histórico de saques"""
    try:
        return _request_json("GET", "/api/v2/asset/deposit-withdraw-record",
                             params={"coin": coin.upper(),
                                     "type": "withdraw",
                                     "limit": str(limit)},
                             auth=True)
    except Exception as e:
        logger.error(f"❌ asset_withdraw_record: {e}")
        return {"code": "99999", "data": [], "msg": str(e)}


def convert_quote(from_coin: str, to_coin: str, amount: float,
                  side: str = "buy") -> Any:
    """
    Cotação prévia para conversão direta (ex: BRL → USDT).
    Retorna preço + taxa antes de executar.
    """
    try:
        body = {
            "fromCoin":   from_coin.upper(),
            "toCoin":     to_coin.upper(),
            "fromCoinSize": str(amount),
            "side":       side,
        }
        return _request_json("POST", "/api/v2/convert/quoted-price",
                             body=body, auth=True)
    except Exception as e:
        logger.error(f"❌ convert_quote: {e}")
        return {"code": "99999", "data": {}, "msg": str(e)}


def convert_trade(from_coin: str, to_coin: str, amount: float,
                  quote_id: str = "", side: str = "buy") -> Any:
    """
    Executar conversão direta BRL → USDT.
    Usar quote_id retornado por convert_quote para travar o preço.
    """
    try:
        body = {
            "fromCoin":     from_coin.upper(),
            "toCoin":       to_coin.upper(),
            "fromCoinSize": str(amount),
            "side":         side,
        }
        if quote_id:
            body["quoteId"] = quote_id
        return _request_json("POST", "/api/v2/convert/trade",
                             body=body, auth=True)
    except Exception as e:
        logger.error(f"❌ convert_trade: {e}")
        return {"code": "99999", "data": {}, "msg": str(e)}


def convert_record(limit: int = 20) -> Any:
    """Histórico de conversões"""
    try:
        return _request_json("GET", "/api/v2/convert/convert-record",
                             params={"limit": str(limit)}, auth=True)
    except Exception as e:
        logger.error(f"❌ convert_record: {e}")
        return {"code": "99999", "data": [], "msg": str(e)}


def test_connection():
    """Testa a conexão com a API Bitget"""
    try:
        logger.info("🔍 Testando conexão com Bitget API...")
        result = futures_contracts()
        if result and result.get("code") == "00000":
            logger.info("✅ Conexão com Bitget API estabelecida com sucesso!")
            return True
        else:
            logger.error(f"❌ Falha na conexão: {result.get('msg', 'Unknown error')}")
            return False
    except Exception as e:
        logger.error(f"❌ Erro ao testar conexão: {e}")
        return False

# Executar teste de conexão ao importar
if __name__ != "__main__":
    test_connection()