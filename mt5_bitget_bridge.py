#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
mt5_bitget_bridge.py — Bridge Ultra Estável v3.3 (CORRIGIDO COMPLETO)
Com todos os endpoints necessários, tratamento completo de erros e cache otimizado.
"""

from __future__ import annotations

import os, logging, time, signal, atexit, threading, socket, sys, traceback
from functools import wraps
from typing import Any, Dict, Optional, Tuple
from datetime import datetime
from requests.exceptions import Timeout, ConnectionError, HTTPError

# ========== CONFIGURAÇÃO DE CRASH PREVENTION ==========
os.environ['FLASK_ENV'] = 'production'
os.environ['PYTHONWARNINGS'] = 'ignore'

# ========== LOGGING ==========
logging.basicConfig(
    level=getattr(logging, os.getenv("LOG_LEVEL", "INFO").upper()),
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S"
)
log = logging.getLogger("bridge")

# ========== CONFIGURAÇÕES ==========
BRIDGE_HOST = os.getenv("FLASK_HOST") or os.getenv("BRIDGE_HOST", "127.0.0.1")
BRIDGE_PORT = int(os.getenv("FLASK_PORT") or os.getenv("BRIDGE_PORT", "5000"))
BRIDGE_API_KEY_HEADER = os.getenv("BRIDGE_API_KEY", "tmidas-secret-key-2024")

# ========== CACHE INTELIGENTE ==========
candles_cache = {}
balance_cache = {"data": None, "timestamp": 0}
positions_cache = {"data": None, "timestamp": 0}
_cache_lock = threading.Lock()
CACHE_TTL = int(os.getenv("BRIDGE_CANDLES_TTL", "90"))
BALANCE_CACHE_TTL = 5  # Cache de balance por 5 segundos
POSITIONS_CACHE_TTL = 3  # Cache de positions por 3 segundos

def get_cached_candles(symbol: str, period: str, limit: int) -> Optional[dict]:
    """Cache thread-safe para candles"""
    cache_key = f"{symbol}_{period}_{limit}"
    with _cache_lock:
        if cache_key in candles_cache:
            data, timestamp = candles_cache[cache_key]
            if time.time() - timestamp < CACHE_TTL:
                return data
    return None

def set_cached_candles(symbol: str, period: str, limit: int, data: dict):
    """Armazena no cache de forma segura"""
    cache_key = f"{symbol}_{period}_{limit}"
    with _cache_lock:
        candles_cache[cache_key] = (data, time.time())

def get_cached_balance():
    """Retorna balance do cache se válido"""
    with _cache_lock:
        if balance_cache["data"] and (time.time() - balance_cache["timestamp"]) < BALANCE_CACHE_TTL:
            return balance_cache["data"]
    return None

def set_cached_balance(data):
    """Armazena balance no cache"""
    with _cache_lock:
        balance_cache["data"] = data
        balance_cache["timestamp"] = time.time()

def get_cached_positions():
    """Retorna positions do cache se válido"""
    with _cache_lock:
        if positions_cache["data"] and (time.time() - positions_cache["timestamp"]) < POSITIONS_CACHE_TTL:
            return positions_cache["data"]
    return None

def set_cached_positions(data):
    """Armazena positions no cache"""
    with _cache_lock:
        positions_cache["data"] = data
        positions_cache["timestamp"] = time.time()

def clear_stale_cache():
    """Limpa cache antigo periodicamente"""
    current_time = time.time()
    to_delete = []
    
    with _cache_lock:
        for key, (data, timestamp) in list(candles_cache.items()):
            if current_time - timestamp > CACHE_TTL:
                to_delete.append(key)
        for key in to_delete:
            del candles_cache[key]
    
    if to_delete:
        log.debug("🧹 Cache limpo: %d entradas", len(to_delete))

def start_cache_cleaner():
    """Inicia limpador de cache em background"""
    def cleaner_loop():
        while True:
            time.sleep(60)
            clear_stale_cache()
    
    thread = threading.Thread(target=cleaner_loop, daemon=True)
    thread.start()

# ========== IMPORT SEGURO COM FALLBACK ROBUSTO ==========
BITGET_AVAILABLE = False
DEFAULT_PRODUCT_TYPE = os.getenv("BITGET_PRODUCT_TYPE", "umcbl")

# ========== NORMALIZAÇÃO DE SÍMBOLOS ==========
def _norm_symbol(symbol: str) -> str:
    """
    Normaliza símbolo removendo sufixos duplicados e padronizando formato.
    """
    if not symbol:
        return ""
    
    s = symbol.upper().strip()
    
    # Remove sufixos duplicados
    suffixes = ["_UMCBL", "_CMCBL", "_USDC"]
    for suffix in suffixes:
        while s.count(suffix) > 1:
            idx = s.rfind(suffix)
            s = s[:idx] + s[idx+len(suffix):]
    
    return s

# Mock functions robustas para quando o connector falhar
def mock_futures_candles(symbol: str, period: str = "1m", limit: int = 100, productType: str = None, **kwargs):
    log.warning("⚠️  Usando mock para candles: %s", symbol)
    
    # Gera candles mock realistas
    import random
    base_price = 50000 if "BTC" in symbol else 3000 if "ETH" in symbol else 100
    candles = []
    current_time = int(time.time() * 1000)
    
    for i in range(limit):
        timestamp = current_time - (i * 60000)
        open_price = base_price + random.uniform(-50, 50)
        close_price = open_price + random.uniform(-20, 20)
        high_price = max(open_price, close_price) + random.uniform(0, 30)
        low_price = min(open_price, close_price) - random.uniform(0, 30)
        volume = 1000 + random.randint(-100, 100)
        
        candles.append([
            timestamp,
            str(round(open_price, 2)),
            str(round(high_price, 2)),
            str(round(low_price, 2)),
            str(round(close_price, 2)),
            str(volume)
        ])
    
    return {"code": "00000", "data": list(reversed(candles))}

def mock_generic_fail(**kwargs):
    log.warning("⚠️  Usando mock para API Bitget (conector indisponível)")
    return {"code": "99999", "data": [], "msg": "mock_data_connector_unavailable"}

def mock_futures_ticker(symbol: str, productType: str = None, **kwargs):
    import random
    base_price = 50000 if "BTC" in symbol else 3000 if "ETH" in symbol else 100
    price = base_price + random.uniform(-100, 100)
    
    log.warning("⚠️  Usando mock para ticker: %s", symbol)
    return {
        "code": "00000",
        "data": {
            "symbol": symbol,
            "last": str(round(price, 2)),
            "bid": str(round(price - 10, 2)),
            "ask": str(round(price + 10, 2)),
            "high": str(round(price + 50, 2)),
            "low": str(round(price - 50, 2)),
            "volume": str(random.randint(1000, 5000))
        }
    }

def mock_futures_balance(productType: str = None, **kwargs):
    log.warning("⚠️  Usando mock para balance (MODO SIMULADO)")
    # equity já representa o total - available e frozen são subconjuntos
    return {
        "code": "00000", 
        "data": [
            {
                "marginCoin": "USDT",
                "available": "1500.00",
                "frozen": "0.00",
                "equity": "1500.00",   # equity = available + frozen + unrealizedPnL
                "usdtEquity": "1500.00"
            }
        ]
    }

def mock_futures_positions(productType: str = None, **kwargs):
    log.warning("⚠️  Usando mock para positions")
    return {"code": "00000", "data": []}

def mock_futures_set_leverage(symbol: str = None, leverage: int = 1, productType: str = None, **kwargs):
    log.warning("⚠️  Usando mock para set_leverage")
    return {"code": "00000", "data": {"success": True}}

def mock_futures_place_order(**kwargs):
    log.warning("⚠️  Usando mock para place_order")
    return {"code": "00000", "data": {"orderId": f"mock_{int(time.time())}"}}

def mock_futures_place_tpsl(**kwargs):
    log.warning("⚠️  Usando mock para place_tpsl")
    return {"code": "00000", "data": {"success": True}}

def mock_futures_contracts(**kwargs):
    log.warning("⚠️  Usando mock para contracts")
    return {
        "code": "00000",
        "data": [
            {"symbol": "BTCUSDTUMCBL", "symbolName": "BTCUSDT"},
            {"symbol": "ETHUSDTUMCBL", "symbolName": "ETHUSDT"},
            {"symbol": "SOLUSDTUMCBL", "symbolName": "SOLUSDT"},
            {"symbol": "ADAUSDTUMCBL", "symbolName": "ADAUSDT"},
            {"symbol": "DOTUSDTUMCBL", "symbolName": "DOTUSDT"}
        ]
    }

# Sistema de importação robusto com múltiplos fallbacks
try:
    sys.path.append(os.path.dirname(__file__))
    
    # PRIMEIRA TENTATIVA: Importar do connector principal
    try:
        from bitget_connector import (
            futures_contracts, futures_candles, futures_balance,
            futures_positions, futures_set_leverage, futures_place_order,
            futures_place_tpsl, futures_place_pos_tpsl, futures_ticker,
            # Mesa OTC
            spot_assets, spot_ticker, spot_place_order, spot_order_info,
            asset_coin_info, asset_withdraw, asset_withdraw_record,
            convert_quote, convert_trade, convert_record,
        )
        BITGET_AVAILABLE = True
        log.info("✅ Bitget connector principal carregado com sucesso")
        
    # SEGUNDA TENTATIVA: Se falhar, tentar importar funções individualmente
    except ImportError as e:
        log.warning("⚠️  Importação em bloco falhou, tentando individual: %s", e)
        
        # Tenta importar cada função individualmente
        from bitget_connector import futures_contracts
        from bitget_connector import futures_candles
        from bitget_connector import futures_balance
        from bitget_connector import futures_positions
        from bitget_connector import futures_set_leverage
        from bitget_connector import futures_place_order
        from bitget_connector import futures_place_tpsl
        from bitget_connector import futures_ticker
        
        BITGET_AVAILABLE = True
        log.info("✅ Bitget connector carregado individualmente")
        
    # TERCEIRA TENTATIVA: Testar se as funções estão funcionando
    try:
        # Testa uma função simples para verificar se a API está respondendo
        test_result = futures_contracts()
        if test_result and test_result.get("code") == "00000":
            log.info("✅ API Bitget respondendo corretamente")
        else:
            raise Exception(f"API retornou erro: {test_result.get('msg', 'Unknown error')}")
            
    except Exception as e:
        log.warning("⚠️  API não está respondendo: %s", e)
        raise ImportError("API não funcional")
        
except Exception as e:
    log.error("❌ Bitget connector falhou: %s", e)
    log.info("🔧 Iniciando em modo MOCK - Sistema funcionará com dados simulados")
    
    # Usar funções mock
    futures_contracts = mock_futures_contracts
    futures_candles = mock_futures_candles  
    futures_balance = mock_futures_balance
    futures_positions = mock_futures_positions
    futures_set_leverage = mock_futures_set_leverage
    futures_place_order = mock_futures_place_order
    futures_place_tpsl = mock_futures_place_tpsl
    futures_ticker = mock_futures_ticker
    
    BITGET_AVAILABLE = False

# ========== FLASK ==========
from flask import Flask, jsonify, request, send_file

app = Flask(__name__)

app.config['JSONIFY_PRETTYPRINT_REGULAR'] = False
app.config['JSON_SORT_KEYS'] = False

# ========== MIDDLEWARE ==========
@app.before_request
def before_request():
    if request.path != '/health':
        log.debug("📥 %s %s", request.method, request.path)

@app.after_request  
def after_request(response):
    response.headers['X-Content-Type-Options'] = 'nosniff'
    response.headers['X-Frame-Options'] = 'DENY'
    response.headers['Cache-Control'] = 'no-cache'
    return response

# ========== DECORATORS ==========
BRIDGE_USER = os.getenv("FLASK_USER", "admin")
BRIDGE_PASS = os.getenv("FLASK_PASS", "securepass123")

def requires_auth(fn):
    """Aceita X-API-Key header OU HTTP Basic Auth para compatibilidade maxima"""
    @wraps(fn)
    def _wrap(*a, **kw):
        # Metodo 1: X-API-Key header (preferencial)
        api_key = request.headers.get("X-API-Key")
        if api_key and api_key == BRIDGE_API_KEY_HEADER:
            return fn(*a, **kw)
        # Metodo 2: HTTP Basic Auth (compatibilidade legada)
        auth = request.authorization
        if auth and auth.username == BRIDGE_USER and auth.password == BRIDGE_PASS:
            return fn(*a, **kw)
        log.warning("Acesso nao autorizado: X-API-Key=%s, BasicAuth=%s",
                    api_key, auth.username if auth else "none")
        return jsonify({"ok": False, "error": "Authentication failed"}), 401
    return _wrap

def protect(fn):
    @wraps(fn)
    def _wrap(*a, **kw):
        try:
            return fn(*a, **kw)
        except Exception as e:
            log.error("❌ Erro protegido em %s: %s", fn.__name__, e, exc_info=True)
            return jsonify({"ok": False, "error": str(e)}), 500
    return _wrap

# ========== ENDPOINTS ==========
@app.route('/mesa')
@app.route('/mesa/')
def mesa_web():
    """Serve o app web da Mesa OTC — acesse http://localhost:5000/mesa"""
    import os, sys

    # Candidatos em ordem de prioridade
    candidatos = [
        # 1. Mesma pasta do script
        os.path.join(os.path.dirname(os.path.abspath(__file__)), 'web', 'index.html'),
        # 2. Diretório de trabalho atual
        os.path.join(os.getcwd(), 'web', 'index.html'),
        # 3. Pasta do executável (PyInstaller)
        os.path.join(getattr(sys, '_MEIPASS', ''), 'web', 'index.html'),
        # 4. Pasta pai do diretório atual
        os.path.join(os.path.dirname(os.getcwd()), 'web', 'index.html'),
    ]

    for html_path in candidatos:
        if html_path and os.path.exists(html_path):
            return send_file(html_path)

    # Não encontrou — mostrar onde procurou
    tentados = '<br>'.join(candidatos)
    return f'''<html><body style="font-family:monospace;background:#0a0a0f;color:#e8e8f0;padding:40px">
        <h2 style="color:#f5c842">⚠️ Mesa OTC — arquivo não encontrado</h2>
        <p>Crie a pasta <code>web/</code> ao lado de <code>mt5_bitget_bridge.py</code><br>
        e coloque <code>mesa_otc_web.html</code> dentro dela renomeado para <code>index.html</code></p>
        <p style="color:#7a7a9a;margin-top:24px">Locais procurados:<br>{tentados}</p>
    </body></html>''', 404


@app.route("/health", methods=["GET"])
def health_check():
    return jsonify({"ok": True, "status": "alive", "bitget_available": BITGET_AVAILABLE,
                    "version": "3.4", "timestamp": int(time.time())})

# ---- Aliases sem prefixo /futures/ para compatibilidade ----
@app.get("/contracts")
@requires_auth
@protect
def http_contracts_alias():
    return http_contracts()

@app.get("/balance")
@requires_auth
@protect
def http_balance_alias():
    return http_balance()

@app.get("/positions")
@requires_auth
@protect
def http_positions_alias():
    return http_positions()

@app.get("/futures/balance")
@requires_auth
@protect
def http_balance():
    """Endpoint de balance com cache e fallback"""
    try:
        # Tenta usar cache primeiro
        cached = get_cached_balance()
        if cached:
            log.debug("✅ Balance do cache")
            return jsonify(cached)
        
        ptype = request.args.get("productType", DEFAULT_PRODUCT_TYPE)
        raw = futures_balance(ptype)
        
        if raw and raw.get("code") == "00000":
            data = raw.get("data", [])
            total_usdt = 0.0
            
            for acc in data:
                try:
                    # "equity" ja inclui available + frozen + unrealizedPnL
                    # Usar apenas equity para nao triplicar o saldo
                    equity = float(acc.get("equity", 0) or acc.get("usdtEquity", 0))
                    coin = acc.get("marginCoin", "") or acc.get("coin", "")
                    if coin == "USDT":
                        total_usdt += equity
                except Exception as e:
                    log.warning("Erro ao processar conta: %s", e)
                    continue
            
            result = {"ok": True, "data": {"total": total_usdt, "accounts": data}}
            set_cached_balance(result)
            return jsonify(result)
        else:
            # Sem saldo confirmado: devolve erro, nunca um valor estimado
            code = raw.get("code", "?") if raw else "?"
            msg = raw.get("msg", "sem resposta") if raw else "sem resposta"
            log.warning("⚠️ Balance falhou: [%s] %s", code, msg)
            return jsonify({"ok": False, "error": f"[{code}] {msg}"})
            
    except Exception as e:
        log.error("❌ Erro em /futures/balance: %s", e)
        return jsonify({"ok": False, "error": str(e)}), 200

@app.get("/futures/positions")
@requires_auth
@protect
def http_positions():
    """Endpoint de positions com cache"""
    try:
        # Tenta usar cache primeiro
        cached = get_cached_positions()
        if cached:
            log.debug("✅ Positions do cache")
            return jsonify(cached)
        
        ptype = request.args.get("productType", DEFAULT_PRODUCT_TYPE)
        raw = futures_positions(ptype)
        
        if raw and raw.get("code") == "00000":
            result = {"ok": True, "data": raw.get("data", [])}
            set_cached_positions(result)
            return jsonify(result)
        else:
            # Falha de leitura nao e "nenhuma posicao": devolve erro
            code = raw.get("code", "?") if raw else "?"
            msg = raw.get("msg", "sem resposta") if raw else "sem resposta"
            log.warning("⚠️ Positions falhou: [%s] %s", code, msg)
            return jsonify({"ok": False, "error": f"[{code}] {msg}", "data": []})
            
    except Exception as e:
        log.error("❌ Erro em /futures/positions: %s", e)
        return jsonify({"ok": False, "error": str(e), "data": []}), 200


# ========== TRAVA: UMA POSICAO POR PAR ==========
# Vale para posicao do bot ou aberta a mao. Nao mexe no que ja esta aberto.
_ordem_lock = threading.Lock()
_aberturas_recentes: Dict[str, float] = {}
_ABERTURA_RECENTE_SEG = 10  # cobre o atraso ate a posicao nova aparecer na consulta

def _par(symbol: str) -> str:
    s = (symbol or "").upper().strip()
    for suf in ("_UMCBL", "_CMCBL", "_USDC"):
        s = s[:-len(suf)] if s.endswith(suf) else s
    return s if s.endswith(("USDT", "USD", "USDC")) else s + "USDT"

def _bloqueio_do_par(symbol: str, ptype: str, usar_cache: bool = False) -> Optional[str]:
    """Motivo para nao mexer no par, ou None se estiver livre. Na duvida, bloqueia."""
    par = _par(symbol)
    if time.time() - _aberturas_recentes.get(par, 0) < _ABERTURA_RECENTE_SEG:
        return f"{par} acabou de ter uma ordem de abertura"
    raw = get_cached_positions() if usar_cache else None
    if raw is None:
        raw = futures_positions(ptype)
        if not raw or raw.get("code") != "00000":
            cod = raw.get("code", "?") if raw else "?"
            return f"nao foi possivel conferir as posicoes [{cod}]"
        set_cached_positions({"ok": True, "data": raw.get("data") or []})
    for p in raw.get("data") or []:
        if _par(p.get("symbol", "")) == par and float(p.get("total") or 0) > 0:
            return f"{par} ja tem posicao aberta ({p.get('holdSide')})"
    return None

@app.get("/futures/candles")
@requires_auth
@protect
def http_candles():
    """Endpoint de candles com cache"""
    try:
        symbol = request.args.get("symbol", "")
        period = request.args.get("period", "1m")
        limit = int(request.args.get("limit", 100))
        ptype = request.args.get("productType", DEFAULT_PRODUCT_TYPE)
        
        if not symbol:
            return jsonify({"ok": False, "error": "symbol required"}), 400
        
        # Normaliza símbolo
        symbol = _norm_symbol(symbol)
        
        # Tenta usar cache
        cached = get_cached_candles(symbol, period, limit)
        if cached:
            log.debug("✅ Candles do cache: %s", symbol)
            return jsonify(cached)
        
        # Busca da API
        raw = futures_candles(symbol, period, limit, ptype)
        
        if raw and raw.get("code") == "00000":
            result = {"ok": True, "data": raw.get("data", [])}
            set_cached_candles(symbol, period, limit, result)
            return jsonify(result)
        else:
            error_msg = raw.get("msg", "Unknown error") if raw else "No response"
            log.warning("⚠️ Candles falhou para %s: %s", symbol, error_msg)
            return jsonify({"ok": False, "error": error_msg, "data": []}), 200
            
    except Exception as e:
        log.error("❌ Erro em /futures/candles: %s", e)
        return jsonify({"ok": False, "error": str(e), "data": []}), 500

@app.get("/futures/ticker")
@requires_auth
@protect
def http_ticker():
    """Endpoint de ticker (preço atual)"""
    try:
        symbol = request.args.get("symbol", "")
        ptype = request.args.get("productType", DEFAULT_PRODUCT_TYPE)
        
        if not symbol:
            return jsonify({"ok": False, "error": "symbol required"}), 400
        
        symbol = _norm_symbol(symbol)
        raw = futures_ticker(symbol, ptype)
        
        if raw and raw.get("code") == "00000":
            # Bitget v2 retorna ticker como lista com 1 elemento OU como dict
            ticker_data = raw.get("data", {})
            if isinstance(ticker_data, list):
                ticker_data = ticker_data[0] if ticker_data else {}
            # Normalizar nomes dos campos: v2 usa lastPr/bidPr/askPr
            if isinstance(ticker_data, dict):
                ticker_data.setdefault("last", ticker_data.get("lastPr", "0"))
                ticker_data.setdefault("bid",  ticker_data.get("bidPr",  "0"))
                ticker_data.setdefault("ask",  ticker_data.get("askPr",  "0"))
            return jsonify({"ok": True, "data": ticker_data})
        else:
            error_msg = raw.get("msg", "Unknown error") if raw else "No response"
            return jsonify({"ok": False, "error": error_msg}), 200
            
    except Exception as e:
        log.error("❌ Erro em /futures/ticker: %s", e)
        return jsonify({"ok": False, "error": str(e)}), 500

@app.get("/futures/contracts")
@requires_auth
@protect
def http_contracts():
    """Endpoint de contratos disponíveis"""
    try:
        ptype = request.args.get("productType", DEFAULT_PRODUCT_TYPE)
        raw = futures_contracts(ptype)
        
        if raw and raw.get("code") == "00000":
            return jsonify({"ok": True, "data": raw.get("data", [])})
        else:
            error_msg = raw.get("msg", "Unknown error") if raw else "No response"
            return jsonify({"ok": False, "error": error_msg, "data": []}), 200
            
    except Exception as e:
        log.error("❌ Erro em /futures/contracts: %s", e)
        return jsonify({"ok": False, "error": str(e), "data": []}), 500

@app.get("/futures/pos-mode")
@requires_auth
@protect
def http_get_pos_mode():
    """Retorna o modo de posição: one_way_mode ou hedge_mode"""
    try:
        ptype = request.args.get("productType", DEFAULT_PRODUCT_TYPE)
        raw = _request_pos_mode(ptype)
        if raw and raw.get("code") == "00000":
            pos_mode = raw.get("data", {}).get("posMode", "one_way_mode")
            log.info(f"posMode detectado: {pos_mode}")
            return jsonify({"ok": True, "data": {"posMode": pos_mode}})
        # Fallback seguro — sua conta está em one_way_mode
        log.warning("posMode não detectado — usando one_way_mode como padrão")
        return jsonify({"ok": True, "data": {"posMode": "one_way_mode"}})
    except Exception as e:
        log.error("❌ /futures/pos-mode: %s", e)
        return jsonify({"ok": True, "data": {"posMode": "one_way_mode"}})


def _request_pos_mode(ptype):
    """Modo de posicao pelo conector, que escolhe v2 ou v3 conforme a conta."""
    try:
        from bitget_connector import futures_pos_mode
        r = futures_pos_mode(ptype)
        return r if r and r.get("code") == "00000" else None
    except Exception as e:
        log.error("❌ pos-mode: %s", e)
        return None


@app.post("/futures/leverage")
@requires_auth
@protect
def http_set_leverage():
    """Endpoint para configurar alavancagem"""
    try:
        data = request.get_json() or {}
        symbol = data.get("symbol", "")
        leverage = data.get("leverage", 1)
        ptype = data.get("productType", DEFAULT_PRODUCT_TYPE)
        margin_mode = data.get("marginMode", "crossed")
        
        if not symbol:
            return jsonify({"ok": False, "error": "symbol required"}), 400
        
        motivo = _bloqueio_do_par(symbol, ptype, usar_cache=True)
        if motivo:
            log.info("Alavancagem nao alterada: %s", motivo)
            return jsonify({"ok": False, "error": motivo}), 200

        margin_coin = data.get("marginCoin", "USDT")
        raw = futures_set_leverage(
            symbol=symbol,
            leverage=int(leverage),
            productType=ptype,
            marginMode=margin_mode,
            marginCoin=margin_coin
        )
        
        if raw and raw.get("code") == "00000":
            return jsonify({"ok": True, "data": raw.get("data", {})})
        else:
            error_msg = raw.get("msg", "Unknown error") if raw else "No response"
            log.warning("⚠️ Set leverage falhou: %s", error_msg)
            return jsonify({"ok": False, "error": error_msg}), 200
            
    except Exception as e:
        log.error("❌ Erro em /futures/leverage: %s", e)
        return jsonify({"ok": False, "error": str(e)}), 500

@app.post("/futures/order")
@requires_auth
@protect
def http_place_order():
    """Endpoint para executar ordens"""
    try:
        data = request.get_json() or {}
        
        # Parâmetros obrigatórios
        symbol = data.get("symbol", "")
        side = data.get("side", "")
        order_type = data.get("orderType", "market")
        quantity = data.get("quantity") or data.get("size")
        
        if not all([symbol, side, quantity]):
            return jsonify({"ok": False, "error": "symbol, side, and quantity required"}), 400
        
        # Parâmetros opcionais
        ptype = data.get("productType", DEFAULT_PRODUCT_TYPE)
        margin_mode = data.get("marginMode", "crossed")
        margin_coin = data.get("marginCoin", "USDT")
        reduce_only = data.get("reduceOnly", "NO")
        price = data.get("price")
        client_oid = data.get("clientOid")
        
        pos_mode = "one_way_mode"
        pos_mode_data = _request_pos_mode(ptype)
        if pos_mode_data and pos_mode_data.get("code") == "00000":
            pos_mode = pos_mode_data.get("data", {}).get("posMode", "one_way_mode")

        abrindo = str(reduce_only).upper() != "YES"
        with _ordem_lock:
            motivo = _bloqueio_do_par(symbol, ptype) if abrindo else None
            if motivo:
                raw = {"code": "PAR_BLOQUEADO", "msg": motivo}
            else:
                raw = futures_place_order(
                    symbol=symbol,
                    side=side,
                    type_=order_type,
                    quantity=float(quantity),
                    productType=ptype,
                    marginMode=margin_mode,
                    marginCoin=margin_coin,
                    reduceOnly=reduce_only,
                    price=float(price) if price else None,
                    clientOid=client_oid,
                    posMode=pos_mode
                )
                if abrindo and raw and raw.get("code") == "00000":
                    _aberturas_recentes[_par(symbol)] = time.time()
        
        if raw and raw.get("code") == "00000":
            # Invalida cache de positions após ordem
            with _cache_lock:
                positions_cache["data"] = None
                positions_cache["timestamp"] = 0
            
            return jsonify({"ok": True, "data": raw.get("data", {})})
        else:
            error_msg = raw.get("msg", "Unknown error") if raw else "No response"
            log.warning("⚠️ Place order falhou: %s", error_msg)
            return jsonify({"ok": False, "error": error_msg}), 200
            
    except Exception as e:
        log.error("❌ Erro em /futures/order: %s", e)
        return jsonify({"ok": False, "error": str(e)}), 500

@app.post("/futures/tpsl")
@requires_auth
@protect
def http_place_tpsl():
    """
    Endpoint legado — TP ou SL separados.
    Usa /api/v2/mix/order/place-tpsl-order com parâmetros corretos.
    """
    try:
        data = request.get_json() or {}
        if not data:
            return jsonify({"ok": False, "error": "payload required"}), 400

        log.info(f"TPSL request: sym={data.get('symbol')} "
                 f"planType={data.get('planType')} holdSide={data.get('holdSide')} "
                 f"trigger={data.get('triggerPrice')} size={data.get('size')}")

        raw = futures_place_tpsl(**data)

        if raw and raw.get("code") == "00000":
            log.info(f"TPSL OK: {data.get('symbol')} {data.get('planType')}")
            return jsonify({"ok": True, "data": raw.get("data", {})})
        else:
            err_msg  = raw.get("msg", "No response") if raw else "No response"
            err_code = raw.get("code", "?") if raw else "?"
            log.warning(f"⚠️ TPSL [{err_code}]: {err_msg} | "
                       f"{data.get('symbol')} {data.get('planType')} "
                       f"holdSide={data.get('holdSide')}")
            return jsonify({"ok": False, "error": f"[{err_code}] {err_msg}"}), 200
    except Exception as e:
        log.error("❌ /futures/tpsl: %s", e)
        return jsonify({"ok": False, "error": str(e)}), 500


@app.route("/futures/pos-tpsl", methods=["POST"])
@requires_auth
@protect
def http_place_pos_tpsl():
    """
    TP E SL juntos em uma chamada — endpoint recomendado.
    Usa /api/v2/mix/order/place-pos-tpsl
    Body: {symbol, marginCoin, holdSide, tp_price, sl_price, productType}
    """
    try:
        data = request.get_json() or {}
        if not data:
            return jsonify({"ok": False, "error": "payload required"}), 400

        sym      = data.get("symbol", "")
        mc       = data.get("marginCoin", "USDT")
        hs       = data.get("holdSide", "long")
        tp       = data.get("tp_price")
        sl       = data.get("sl_price")
        pt       = data.get("productType", DEFAULT_PRODUCT_TYPE)
        ttype    = data.get("triggerType", "mark_price")

        log.info(f"POS-TPSL: {sym} holdSide={hs} TP={tp} SL={sl}")

        # Detectar posMode para passar ao conector
        pos_mode_data = _request_pos_mode(pt)
        pos_mode = "one_way_mode"
        if pos_mode_data and pos_mode_data.get("code") == "00000":
            pos_mode = pos_mode_data.get("data", {}).get("posMode", "one_way_mode")

        # Validação antes de enviar
        if not tp and not sl:
            log.error("pos-tpsl: tp e sl ambos ausentes para %s", sym)
            return jsonify({"ok": False, "error": "tp e sl não fornecidos"}), 400

        raw = futures_place_pos_tpsl(
            symbol=sym, marginCoin=mc, holdSide=hs,
            tp_price=float(tp) if tp else None,
            sl_price=float(sl) if sl else None,
            productType=pt, triggerType=ttype,
            posMode=pos_mode
        )

        if raw and raw.get("code") == "00000":
            log.info(f"POS-TPSL OK: {sym}")
            return jsonify({"ok": True, "data": raw.get("data", {})})
        else:
            err_msg  = raw.get("msg", "No response") if raw else "No response"
            err_code = raw.get("code", "?") if raw else "?"
            log.warning(f"⚠️ POS-TPSL [{err_code}]: {err_msg} | {sym}")
            return jsonify({"ok": False, "error": f"[{err_code}] {err_msg}"}), 200
    except Exception as e:
        log.error("❌ /futures/pos-tpsl: %s", e)
        return jsonify({"ok": False, "error": str(e)}), 500

# ========== INICIALIZAÇÃO ROBUSTA ==========
def check_port_available(host, port):
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        try:
            s.settimeout(1)
            s.bind((host, port))
            return True
        except socket.error:
            return False

def signal_handler(signum, frame):
    log.info("👋 Recebido sinal de desligamento")
    sys.exit(0)

# ═══════════════════════════════════════════════════════════════════════════
# MESA OTC — ENDPOINTS
# ═══════════════════════════════════════════════════════════════════════════

@app.get("/mesa/saldo")
@requires_auth
@protect
def mesa_saldo():
    try:
        raw = spot_assets()
        if raw and raw.get("code") == "00000":
            data = raw.get("data", [])
            filtered = [
                {"coin": a.get("coin",""),
                 "available": float(a.get("available",0) or 0),
                 "frozen":    float(a.get("frozen",0) or 0),
                 "total": float(a.get("available",0) or 0)+float(a.get("frozen",0) or 0)}
                for a in data
                if a.get("coin","") in {"USDT","BRL","BTC","ETH","BNB"}
                   or float(a.get("available",0) or 0) > 0
            ]
            return jsonify({"ok": True, "data": filtered})
        return jsonify({"ok": False, "error": raw.get("msg","erro")})
    except Exception as e:
        log.error("❌ /mesa/saldo: %s", e)
        return jsonify({"ok": False, "error": str(e)}), 500


@app.get("/mesa/cotacao")
@requires_auth
@protect
def mesa_cotacao():
    try:
        raw = spot_ticker("USDTBRL")
        if raw and raw.get("code") == "00000":
            data = raw.get("data", [])
            t = data[0] if isinstance(data, list) and data else data
            return jsonify({"ok": True,
                "last":   float(t.get("lastPr") or t.get("last") or 0),
                "bid":    float(t.get("bidPr")  or t.get("bid")  or 0),
                "ask":    float(t.get("askPr")  or t.get("ask")  or 0),
                "change": float(t.get("change24h") or 0)})
        return jsonify({"ok": False, "error": "cotação indisponível"})
    except Exception as e:
        log.error("❌ /mesa/cotacao: %s", e)
        return jsonify({"ok": False, "error": str(e)}), 500


@app.get("/mesa/cotacao-previa")
@requires_auth
@protect
def mesa_cotacao_previa():
    try:
        amount_brl = float(request.args.get("amount_brl", 0))
        if amount_brl <= 0:
            return jsonify({"ok": False, "error": "Valor inválido"}), 400
        raw = convert_quote("BRL", "USDT", amount_brl)
        if raw and raw.get("code") == "00000":
            return jsonify({"ok": True, "data": raw.get("data", {})})
        # Fallback: cotação de mercado
        cot_raw = spot_ticker("USDTBRL")
        if cot_raw and cot_raw.get("code") == "00000":
            d = cot_raw.get("data",[])
            t = d[0] if isinstance(d,list) and d else d
            last = float(t.get("lastPr") or t.get("last") or 0)
            if last > 0:
                return jsonify({"ok": True, "data": {
                    "toSize": round(amount_brl / last, 2),
                    "price": last, "estimated": True}})
        return jsonify({"ok": False, "error": "preview indisponível"})
    except Exception as e:
        log.error("❌ /mesa/cotacao-previa: %s", e)
        return jsonify({"ok": False, "error": str(e)}), 500


@app.post("/mesa/converter")
@requires_auth
@protect
def mesa_converter():
    try:
        data = request.get_json() or {}
        amount_brl = float(data.get("amount_brl", 0))
        if amount_brl <= 0:
            return jsonify({"ok": False, "error": "Valor BRL inválido"}), 400
        raw = spot_place_order(symbol="USDTBRL", side="buy",
                               order_type="market", quote_qty=amount_brl)
        if raw and raw.get("code") == "00000":
            log.info(f"MESA CONVERTER: BRL={amount_brl} → {raw.get('data',{})}")
            return jsonify({"ok": True, "data": raw.get("data", {})})
        return jsonify({"ok": False, "error": raw.get("msg","erro")})
    except Exception as e:
        log.error("❌ /mesa/converter: %s", e)
        return jsonify({"ok": False, "error": str(e)}), 500


@app.get("/mesa/redes")
@requires_auth
@protect
def mesa_redes():
    try:
        raw = asset_coin_info("USDT")
        if raw and raw.get("code") == "00000":
            data = raw.get("data", [])
            coins = data if isinstance(data, list) else [data]
            chains = []
            for ci in coins:
                for ch in ci.get("chains", []):
                    chains.append({
                        "chain":      ch.get("chain",""),
                        "withdrawable": ch.get("withdrawable", True),
                        "fee":        float(ch.get("withdrawFee", 0) or 0),
                        "min_amount": float(ch.get("minWithdrawAmount", 0) or 0),
                        "confirm":    ch.get("withdrawConfirm", 0),
                    })
            chains.sort(key=lambda x: x["fee"])
            return jsonify({"ok": True, "data": chains})
        return jsonify({"ok": False, "error": raw.get("msg","erro")})
    except Exception as e:
        log.error("❌ /mesa/redes: %s", e)
        return jsonify({"ok": False, "error": str(e)}), 500


@app.post("/mesa/sacar")
@requires_auth
@protect
def mesa_sacar():
    try:
        data    = request.get_json() or {}
        address = data.get("address","").strip()
        chain   = data.get("chain","").strip().upper()
        amount  = float(data.get("amount", 0))
        if not address:
            return jsonify({"ok": False, "error": "Endereço inválido"}), 400
        if not chain:
            return jsonify({"ok": False, "error": "Rede inválida"}), 400
        if amount <= 0:
            return jsonify({"ok": False, "error": "Valor inválido"}), 400
        # Validação básica de endereço
        validators = {
            "TRC20":   (34, 34, "T"),
            "ERC20":   (42, 42, "0x"),
            "BEP20":   (42, 42, "0x"),
            "POLYGON": (42, 42, "0x"),
        }
        if chain in validators:
            mn, mx, pfx = validators[chain]
            if not address.startswith(pfx):
                return jsonify({"ok": False,
                    "error": f"Endereço {chain} deve começar com '{pfx}'"}), 400
        raw = asset_withdraw("USDT", address, chain, amount)
        if raw and raw.get("code") == "00000":
            log.info(f"MESA SAQUE: chain={chain} addr={address[:8]}... amt={amount}")
            return jsonify({"ok": True, "data": raw.get("data", {})})
        return jsonify({"ok": False, "error": raw.get("msg","erro")})
    except Exception as e:
        log.error("❌ /mesa/sacar: %s", e)
        return jsonify({"ok": False, "error": str(e)}), 500


@app.get("/mesa/historico")
@requires_auth
@protect
def mesa_historico():
    try:
        saques     = asset_withdraw_record("USDT", limit=30)
        conversoes = convert_record(limit=30)
        historico  = []
        if saques and saques.get("code") == "00000":
            for s in saques.get("data", []):
                historico.append({
                    "tipo": "saque", "moeda": "USDT",
                    "valor": float(s.get("size", 0) or 0),
                    "chain": s.get("chain",""), "status": s.get("status",""),
                    "txid": s.get("txId",""), "dest": s.get("toAddress",""),
                    "ts": s.get("cTime",""),
                })
        if conversoes and conversoes.get("code") == "00000":
            for c in conversoes.get("data", []):
                historico.append({
                    "tipo": "conversao",
                    "moeda": f"{c.get('fromCoin','')}→{c.get('toCoin','')}",
                    "valor": float(c.get("fromCoinSize", 0) or 0),
                    "recebeu": float(c.get("toCoinSize", 0) or 0),
                    "status": c.get("status",""), "txid": c.get("tradeId",""),
                    "ts": c.get("cTime",""),
                })
        historico.sort(key=lambda x: x.get("ts",""), reverse=True)
        return jsonify({"ok": True, "data": historico[:50]})
    except Exception as e:
        log.error("❌ /mesa/historico: %s", e)
        return jsonify({"ok": False, "error": str(e)}), 500


if __name__ == "__main__":
    signal.signal(signal.SIGINT, signal_handler)
    signal.signal(signal.SIGTERM, signal_handler)
    
    import gc
    try:
        gc.collect()
    except Exception:
        pass
    
    log.info("🚀 Iniciando Bridge v3.3 - Ultra Estável (CORRIGIDO COMPLETO)")
    
    start_cache_cleaner()
    
    if not check_port_available(BRIDGE_HOST, BRIDGE_PORT):
        log.error("❌ Porta %s:%s ocupada!", BRIDGE_HOST, BRIDGE_PORT)
        sys.exit(1)
    
    try:
        from werkzeug.serving import run_simple, WSGIRequestHandler
        
        class SilentWSGIRequestHandler(WSGIRequestHandler):
            def log_request(self, *args, **kwargs):
                pass
        
        log.info("📍 Servidor: http://%s:%s", BRIDGE_HOST, BRIDGE_PORT)
        log.info("🔗 Bitget: %s", "DISPONÍVEL" if BITGET_AVAILABLE else "MOCK")
        log.info("💾 Cache: Ativo (TTL: %ds)", CACHE_TTL)
        log.info("🔑 API Key: %s", BRIDGE_API_KEY_HEADER[:10] + "...")
        
        run_simple(
            hostname=BRIDGE_HOST,
            port=BRIDGE_PORT,
            application=app,
            use_reloader=False,
            use_debugger=False,
            threaded=True,
            request_handler=SilentWSGIRequestHandler
        )
        
    except KeyboardInterrupt:
        log.info("👋 Bridge finalizado pelo usuário")
    except Exception as e:
        log.error("💥 Crash fatal: %s", e)
        sys.exit(1)