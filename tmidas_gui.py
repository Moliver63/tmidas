#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
TMIDAS PRO v4.0 - Flow Intelligence System
- Flow Engine: Order Book Imbalance + Delta + Absorcao + Spoofing
- Flow Score 0-10 (minimo 6.0 para entrar — nível institucional)
- Position Sizing dinamico por confianca do flow
- TP/SL dinamico por ATR + confianca
- Kill Switch: 3 losses seguidos = pausa 30min
- Kill Switch: win rate 1h < 30% = reduz risco
- Multi-asset: BTC flow como lider de mercado
- Spread Net Inteligente + OCO obrigatorio
- Trailing Stop progressivo + Breakeven automatico
"""

import os, sys, logging, threading, time, subprocess, json, math
import tkinter as tk
from tkinter import font as tkfont
import requests
from dataclasses import dataclass, field
from datetime    import date
from typing      import Optional, Dict

try:
    from PIL import Image, ImageTk
    _PIL_OK = True
except ImportError:
    _PIL_OK = False

# =========================================================================
# FUSO HORÁRIO — BRASÍLIA (BRT = UTC-3)
# Garante horário correto independente da configuração do Windows
# =========================================================================
_BRT_OFFSET = -3 * 3600  # segundos

def _brt_now() -> time.struct_time:
    """Retorna time.struct_time no horário de Brasília"""
    return time.gmtime(time.time() + _BRT_OFFSET)

def _brt_ts(ts: float) -> time.struct_time:
    """Converte timestamp Unix para horário de Brasília"""
    return time.gmtime(ts + _BRT_OFFSET)

def _brt_str(fmt="%H:%M:%S", ts: float = None) -> str:
    """Retorna string formatada no horário de Brasília"""
    t = _brt_now() if ts is None else _brt_ts(ts)
    return time.strftime(fmt, t)

def _brt_hour(ts: float = None) -> int:
    """Retorna hora atual em BRT (0-23)"""
    t = _brt_now() if ts is None else _brt_ts(ts)
    return int(time.strftime("%H", t))

import matplotlib
matplotlib.use("TkAgg")
import warnings
warnings.filterwarnings("ignore", message=".*tight_layout.*")
warnings.filterwarnings("ignore", category=UserWarning, module="matplotlib")
import matplotlib.pyplot as plt
from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg
from matplotlib.figure import Figure
import matplotlib.gridspec as gridspec
import matplotlib.ticker  as mticker
import numpy as np

# =========================================================================
# CONFIGURACAO
# =========================================================================
os.environ.setdefault("BRIDGE_API_KEY",        "tmidas-secret-key-2024")
os.environ.setdefault("BITGET_PRODUCT_TYPE",   "USDT-FUTURES")

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[
        logging.StreamHandler(),
        logging.FileHandler("tmidas.log", mode="a", encoding="utf-8"),
    ],
)
log = logging.getLogger("TMIDAS")

# =========================================================================
# PALETA MIDAS
# =========================================================================
C = {
    "bg":"#080808","bg2":"#0F0F0F","bg3":"#161410",
    "border":"#2C2410","border2":"#B8860B",
    "gold":"#D4A017","gold2":"#F5C842","gold3":"#8B6914",
    "accent":"#D4A017","accent2":"#F5C842",
    "green":"#00E676","red":"#FF3D3D",
    "blue":"#00BFFF","purple":"#B06AFF",
    "orange":"#FF8C00","teal":"#00CED1","yellow":"#F5C842",
    "text":"#F0E6D0","text2":"#7A6A4A","text3":"#C8B87A",
    "candle_up":"#00E676","candle_dn":"#FF3D3D","grid":"#1A1610",
}
plt.rcParams.update({
    "figure.facecolor":C["bg2"],"axes.facecolor":C["bg2"],
    "axes.edgecolor":C["border"],"grid.color":C["grid"],
    "grid.linestyle":"--","grid.alpha":0.4,
    "text.color":C["text"],"font.family":"monospace",
    "xtick.color":C["text2"],"ytick.color":C["text2"],
})

# Todos os pares monitorados — usados no filtro da boleta e no motor
SYMBOLS = [
    # Bluechips
    "BTCUSDT","ETHUSDT","BNBUSDT","SOLUSDT","XRPUSDT","ADAUSDT","AVAXUSDT",
    "DOGEUSDT","DOTUSDT","LTCUSDT","BCHUSDT",
    # DeFi
    "LINKUSDT","UNIUSDT","AAVEUSDT","ATOMUSDT","POLUSDT","RUNEUSDT",
    "LDOUSDT","COMPUSDT","CRVUSDT","SUSHIUSDT","GMXUSDT","DYDXUSDT",
    # Layer2 / Novas
    "ARBUSDT","OPUSDT","NEARUSDT","APTUSDT","SUIUSDT","SEIUSDT","INJUSDT",
    "TIAUSDT","STXUSDT","CFXUSDT",
    # AI / Data
    "FETUSDT","AIUSDT","RENDERUSDT","WLDUSDT",
    # Gaming / NFT
    "SANDUSDT","AXSUSDT","GALAUSDT","ENJUSDT","CHZUSDT","FLOWUSDT",
    # Memecoins
    "PEPEUSDT","SHIBUSDT","1000BONKUSDT","WIFUSDT","MEMEUSDT",
    # Outros
    "ORDIUSDT","BLURUSDT","HYPEUSDT","TRUMPUSDT",
]
# Grupos para o filtro da boleta
SYMBOL_GROUPS = {
    "Todos":      None,
    "Bluechips":  ["BTCUSDT","ETHUSDT","BNBUSDT","SOLUSDT","XRPUSDT","ADAUSDT","AVAXUSDT","DOGEUSDT","DOTUSDT","LTCUSDT","BCHUSDT"],
    "DeFi":       ["LINKUSDT","UNIUSDT","AAVEUSDT","ATOMUSDT","POLUSDT","RUNEUSDT","LDOUSDT","COMPUSDT","CRVUSDT","SUSHIUSDT","GMXUSDT","DYDXUSDT"],
    "Layer2":     ["ARBUSDT","OPUSDT","NEARUSDT","APTUSDT","SUIUSDT","SEIUSDT","INJUSDT","TIAUSDT","STXUSDT","CFXUSDT"],
    "AI":         ["FETUSDT","AIUSDT","RENDERUSDT","WLDUSDT"],
    "Gaming":     ["SANDUSDT","AXSUSDT","GALAUSDT","ENJUSDT","CHZUSDT","FLOWUSDT"],
    "Memecoins":  ["PEPEUSDT","SHIBUSDT","1000BONKUSDT","WIFUSDT","MEMEUSDT"],
    "Novos":      ["HYPEUSDT","TRUMPUSDT","ORDIUSDT","BLURUSDT"],
}
PERIODS = {"1m":60,"5m":300,"15m":900,"1h":3600,"4h":14400,"1d":86400}

# =========================================================================
# PARAMETROS GLOBAIS
# =========================================================================
def _ef(k,d): return float(os.getenv(k,str(d)))
def _ei(k,d): return int(os.getenv(k,str(d)))

FEE_MAKER      = _ef("FEE_MAKER",    0.0002)
FEE_TAKER      = _ef("FEE_TAKER",    0.0006)
SLIPPAGE_BASE  = _ef("SLIPPAGE_BASE",0.0002)
MIN_RR         = _ef("MIN_RR_RATIO", 1.5)
MIN_NET_PROFIT = _ef("MIN_NET_PROFIT",0.0008)

RISK_PCT       = _ef("AUTO_RISK_PCT",  0.005)
MIN_USDT       = _ef("MIN_USDT",      10.0)
MAX_OPEN       = _ei("MAX_OPEN_POSITIONS",3)
MAX_DAILY      = _ei("AUTO_MAX_TRADES_PER_DAY",6)
MAX_DAILY_LOSS = _ef("MAX_DAILY_LOSS_PCT",0.05)
MIN_BALANCE    = _ef("AUTO_MIN_BALANCE",20.0)

SC_PERIOD=os.getenv("SCALP_PERIOD","5m")
SC_EMA_F=_ei("SCALP_EMA_FAST",9); SC_EMA_S=_ei("SCALP_EMA_SLOW",21)
SC_RSI_B=_ef("SCALP_RSI_BUY",32.0); SC_RSI_S=_ef("SCALP_RSI_SELL",68.0)
SC_TP=_ef("SCALP_TP_PCT",0.006); SC_SL=_ef("SCALP_SL_PCT",0.003)
SC_LEV=_ei("SCALP_LEVERAGE",3); SC_COOL=_ei("SCALP_COOLDOWN",120)

SW_PERIOD=os.getenv("SWING_PERIOD","1h")
SW_EMA_F=_ei("SWING_EMA_FAST",20); SW_EMA_S=_ei("SWING_EMA_SLOW",50)
SW_RSI_B=_ef("SWING_RSI_BUY",38.0); SW_RSI_S=_ef("SWING_RSI_SELL",65.0)
SW_TP=_ef("SWING_TP_PCT",0.018); SW_SL=_ef("SWING_SL_PCT",0.009)
SW_LEV=_ei("SWING_LEVERAGE",2); SW_COOL=_ei("SWING_COOLDOWN",3600)

TRAIL_ACT   = _ef("TRAIL_ACTIVATE_PCT",0.003)

# =========================================================================
# SISTEMA DE FASES DE CAPITAL — CRESCIMENTO EXPONENCIAL
# =========================================================================
# Cada fase aumenta o RISK_PCT conforme o saldo cresce.
# O bot automaticamente passa para a próxima fase — sem intervenção manual.
# Kill switch ainda se aplica dentro de cada fase.
CAPITAL_PHASES = [
    # (saldo_min, saldo_max, risk_pct, max_open, label)
    (0,    50,   0.005, 2, "FASE 1 — Preservação"),
    (50,   100,  0.008, 2, "FASE 2 — Crescimento"),
    (100,  250,  0.010, 3, "FASE 3 — Expansão"),
    (250,  500,  0.012, 3, "FASE 4 — Aceleração"),
    (500,  1000, 0.015, 4, "FASE 5 — Institucional"),
    (1000, 9e9,  0.020, 5, "FASE 6 — Composto Pleno"),
]

def get_capital_phase(saldo: float) -> tuple:
    """Retorna (risk_pct, max_open, label) para o saldo atual"""
    for lo, hi, risk, max_op, label in CAPITAL_PHASES:
        if lo <= saldo < hi:
            return risk, max_op, label
    return 0.020, 5, "FASE 6 — Composto Pleno"
TRAIL_STEP  = _ef("TRAIL_STEP_PCT",    0.002)
BREAKEVEN   = _ef("BREAKEVEN_PCT",     0.002)
MIN_ATR_PCT = _ef("MIN_ATR_PCT",       0.0008)
MAX_SPREAD  = _ef("MAX_SPREAD_RAW",    0.0010)
MIN_VOL24H  = _ef("MIN_VOL24H_USDT",  500000.0)
# Motor escaneia TODOS os pares da lista SYMBOLS automaticamente
DEFAULT_SYMS= SYMBOLS  # todos os 66 pares

# =========================================================================
# INDICADORES
# =========================================================================
def _ema(closes,n):
    k,r=2/(n+1),[]
    for i,v in enumerate(closes): r.append(v if i==0 else v*k+r[-1]*(1-k))
    return r

def _rsi(closes,n=14):
    if len(closes)<n+2: return 50.0
    g,l=[],[]
    for i in range(1,len(closes)):
        d=closes[i]-closes[i-1]; g.append(max(d,0)); l.append(max(-d,0))
    ag=sum(g[:n])/n; al=sum(l[:n])/n
    for i in range(n,len(g)): ag=(ag*(n-1)+g[i])/n; al=(al*(n-1)+l[i])/n
    return 100.0 if al==0 else 100-(100/(1+ag/al))

def _atr(candles,n=14):
    if len(candles)<n+2: return 0.0
    trs=[]
    for i in range(1,len(candles)):
        h,l,pc=candles[i]["h"],candles[i]["l"],candles[i-1]["c"]
        trs.append(max(h-l,abs(h-pc),abs(l-pc)))
    v=sum(trs[:n])/n
    for t in trs[n:]: v=(v*(n-1)+t)/n
    return v

def _adx(candles,n=14):
    if len(candles)<n*2: return 0.0
    pDM,nDM,TR=[],[],[]
    for i in range(1,len(candles)):
        h,l=candles[i]["h"],candles[i]["l"]
        ph,pl,pc=candles[i-1]["h"],candles[i-1]["l"],candles[i-1]["c"]
        up=h-ph; dn=pl-l
        pDM.append(up if up>dn and up>0 else 0)
        nDM.append(dn if dn>up and dn>0 else 0)
        TR.append(max(h-l,abs(h-pc),abs(l-pc)))
    def ws(vals):
        s=sum(vals[:n]); r=[s]
        for v in vals[n:]: s=s-s/n+v; r.append(s)
        return r
    trs,pdm,ndm=ws(TR),ws(pDM),ws(nDM)
    dx_vals=[]
    for i in range(len(trs)):
        pdi=100*pdm[i]/trs[i] if trs[i] else 0
        ndi=100*ndm[i]/trs[i] if trs[i] else 0
        s=pdi+ndi; dx_vals.append(100*abs(pdi-ndi)/s if s else 0)
    return sum(dx_vals[-n:])/n if len(dx_vals)>=n else 0.0

def _stoch_rsi(closes,rp=14,kp=3,dp=3):
    if len(closes)<rp*2+kp+dp: return 50.0,50.0
    rv=[]
    for i in range(rp,len(closes)+1): rv.append(_rsi(closes[i-rp:i],rp))
    if len(rv)<rp: return 50.0,50.0
    kv=[]
    for i in range(rp-1,len(rv)):
        win=rv[i-rp+1:i+1]; mn,mx=min(win),max(win)
        kv.append(0.0 if mx==mn else (rv[i]-mn)/(mx-mn)*100)
    if len(kv)<kp: return 50.0,50.0
    k=sum(kv[-kp:])/kp; d=sum(kv[-dp:])/dp
    return round(k,2),round(d,2)

def parse_candles(raw):
    out=[]
    for r in raw:
        try:
            if isinstance(r,dict): out.append(r)
            else: out.append({"ts":int(r[0]),"o":float(r[1]),"h":float(r[2]),
                               "l":float(r[3]),"c":float(r[4]),"v":float(r[5])})
        except: pass
    return out

def vol_spike(candles,win=20,factor=1.5):
    if len(candles)<win+1: return False
    avg=sum(c["v"] for c in candles[-win-1:-1])/win
    return candles[-1]["v"]>avg*factor

def is_ranging(candles,atr_v,lookback=20):
    if len(candles)<lookback: return False
    hi=max(c["h"] for c in candles[-lookback:])
    lo=min(c["l"] for c in candles[-lookback:])
    return (hi-lo)<atr_v*1.5*lookback/5

def analyze(candles,emf,ems):
    if len(candles)<ems+5: return {}
    cl=[c["c"] for c in candles]
    ef=_ema(cl,emf); es=_ema(cl,ems)
    rsi=_rsi(cl); atr=_atr(candles); adx=_adx(candles)
    sk,sd=_stoch_rsi(cl)
    vspk=vol_spike(candles); rng=is_ranging(candles,atr)
    last=candles[-1]; prev=candles[-2]
    bull_engulf=(last["c"]>last["o"] and prev["c"]<prev["o"] and
                 last["c"]>prev["o"] and last["o"]<prev["c"])
    bear_engulf=(last["c"]<last["o"] and prev["c"]>prev["o"] and
                 last["c"]<prev["o"] and last["o"]>prev["c"])
    body=abs(last["c"]-last["o"]); wick=last["h"]-last["l"]
    bull_pin=(wick>0 and (min(last["o"],last["c"])-last["l"])>0.6*wick and body<0.3*wick)
    bear_pin=(wick>0 and (last["h"]-max(last["o"],last["c"]))>0.6*wick and body<0.3*wick)
    return {
        "close":cl[-1],"ema_f":ef[-1],"ema_s":es[-1],
        "ema_f_prev":ef[-2],"ema_s_prev":es[-2],
        "rsi":rsi,"adx":adx,"sk":sk,"sd":sd,
        "atr":atr,"atr_pct":atr/cl[-1] if cl[-1] else 0,
        "vol_spike":vspk,"ranging":rng,
        "bull_engulf":bull_engulf,"bear_engulf":bear_engulf,
        "bull_pin":bull_pin,"bear_pin":bear_pin,
        "trend_up":ef[-1]>es[-1],"trend_dn":ef[-1]<es[-1],
        "cross_up":ef[-2]<=es[-2] and ef[-1]>es[-1],
        "cross_dn":ef[-2]>=es[-2] and ef[-1]<es[-1],
        "candle":last,
    }

# =========================================================================
# SPREAD NET INTELIGENTE
# =========================================================================
@dataclass
class SpreadNet:
    bid:float; ask:float; mid:float
    raw:float; fee_rt:float; slip:float
    total_cost:float; net_tp:float; net_sl:float
    viable:bool; rr:float; reason:str=""

def calc_spread_net(bid,ask,tp_pct,sl_pct,vol24=0):
    if bid<=0 or ask<=0:
        return SpreadNet(0,0,0,0,0,0,0,0,0,False,0,"bid/ask invalido")
    mid=(bid+ask)/2; raw=(ask-bid)/mid
    if   vol24>10_000_000: slip=SLIPPAGE_BASE
    elif vol24>1_000_000:  slip=SLIPPAGE_BASE*1.5
    else:                  slip=SLIPPAGE_BASE*2.5
    fee_rt=FEE_TAKER*2; total=raw+fee_rt+slip*2
    net_tp=tp_pct-total; net_sl=sl_pct+total
    rr=net_tp/net_sl if net_sl>0 else 0
    if raw>MAX_SPREAD: return SpreadNet(bid,ask,mid,raw,fee_rt,slip,total,net_tp,net_sl,False,rr,f"spread alto {raw*100:.3f}%")
    if net_tp<=0:      return SpreadNet(bid,ask,mid,raw,fee_rt,slip,total,net_tp,net_sl,False,rr,f"TP liquido neg {net_tp*100:.3f}%")
    if net_tp<MIN_NET_PROFIT: return SpreadNet(bid,ask,mid,raw,fee_rt,slip,total,net_tp,net_sl,False,rr,f"lucro insuf {net_tp*100:.3f}%")
    if rr<MIN_RR:      return SpreadNet(bid,ask,mid,raw,fee_rt,slip,total,net_tp,net_sl,False,rr,f"R:R {rr:.2f}<{MIN_RR}")
    return SpreadNet(bid,ask,mid,raw,fee_rt,slip,total,net_tp,net_sl,True,rr,"OK")

# =========================================================================
# ESTADO DO TRADE
# =========================================================================
@dataclass
class Trade:
    symbol:str; side:str; mode:str
    entry:float; qty:float; tp:float; sl:float; leverage:int
    opened_at:float=field(default_factory=time.time)
    trail_active:bool=False; trail_peak:float=0.0
    breakeven:bool=False; peak_pnl:float=0.0

    def pnl_pct(self,price):
        return (price-self.entry)/self.entry if self.side=="long" else (self.entry-price)/self.entry

    def age(self): return time.time()-self.opened_at

@dataclass
class TradeRecord:
    symbol:str; side:str; mode:str
    pnl_usdt:float; reason:str
    closed_at:float=field(default_factory=time.time)
    flow_score:float=0.0   # score do FlowEngine no momento da entrada

    @property
    def won(self): return self.pnl_usdt>0

    @property
    def hour(self):
        """Hora do fechamento (0-23) para estatísticas por horário"""
        return _brt_hour(self.closed_at)

    def age_hours(self): return (time.time()-self.closed_at)/3600

@dataclass
class Metrics:
    total:int=0; wins:int=0; losses:int=0; pnl:float=0.0
    max_dd:float=0.0; peak_bal:float=0.0; cur_dd:float=0.0
    rr_list:list=field(default_factory=list)
    history:list=field(default_factory=list)   # lista de TradeRecord

    @property
    def win_rate(self): return self.wins/self.total if self.total else 0.0
    @property
    def avg_rr(self):   return sum(self.rr_list)/len(self.rr_list) if self.rr_list else 0.0

    @property
    def last_24h(self):
        cutoff=time.time()-86400
        return [t for t in self.history if t.closed_at>=cutoff]

    @property
    def wins_24h(self):  return sum(1 for t in self.last_24h if t.won)
    @property
    def losses_24h(self):return sum(1 for t in self.last_24h if not t.won)
    @property
    def pnl_24h(self):   return sum(t.pnl_usdt for t in self.last_24h)

    def record(self,pnl,rr=0,symbol="?",side="?",mode="?",reason="?"):
        self.total+=1; self.pnl+=pnl; self.rr_list.append(rr)
        if pnl>0: self.wins+=1
        else:     self.losses+=1
        self.history.append(TradeRecord(symbol=symbol,side=side,mode=mode,
                                         pnl_usdt=pnl,reason=reason))
        # manter apenas os 200 mais recentes
        if len(self.history)>200: self.history=self.history[-200:]

    def update_dd(self,bal):
        if bal>self.peak_bal: self.peak_bal=bal
        if self.peak_bal>0:
            self.cur_dd=(self.peak_bal-bal)/self.peak_bal
            self.max_dd=max(self.max_dd,self.cur_dd)

    # ── Análises para o painel de estatísticas ────────────────────────────
    def by_symbol(self) -> dict:
        """Win rate e PnL por símbolo"""
        result = {}
        for t in self.history:
            if t.symbol not in result:
                result[t.symbol] = {"wins":0,"losses":0,"pnl":0.0}
            d = result[t.symbol]
            if t.won: d["wins"] += 1
            else:     d["losses"] += 1
            d["pnl"] += t.pnl_usdt
        # Calcular win rate e ordenar por PnL
        for sym, d in result.items():
            total = d["wins"] + d["losses"]
            d["total"]   = total
            d["wr"]      = d["wins"]/total if total else 0
        return dict(sorted(result.items(), key=lambda x: x[1]["pnl"], reverse=True))

    def by_hour(self) -> dict:
        """Win rate por hora do dia (0-23)"""
        result = {h: {"wins":0,"losses":0,"pnl":0.0} for h in range(24)}
        for t in self.history:
            d = result[t.hour]
            if t.won: d["wins"] += 1
            else:     d["losses"] += 1
            d["pnl"] += t.pnl_usdt
        for h, d in result.items():
            total = d["wins"] + d["losses"]
            d["total"] = total
            d["wr"]    = d["wins"]/total if total else 0
        return result

    def by_side(self) -> dict:
        """Win rate LONG vs SHORT"""
        r = {"long":{"wins":0,"losses":0,"pnl":0.0},
             "short":{"wins":0,"losses":0,"pnl":0.0}}
        for t in self.history:
            s = t.side.lower()
            if s not in r: continue
            if t.won: r[s]["wins"] += 1
            else:     r[s]["losses"] += 1
            r[s]["pnl"] += t.pnl_usdt
        for s,d in r.items():
            total = d["wins"]+d["losses"]
            d["total"] = total
            d["wr"] = d["wins"]/total if total else 0
        return r

    def best_streak(self) -> int:
        """Maior sequência de wins consecutivos"""
        best = cur = 0
        for t in self.history:
            if t.won: cur+=1; best=max(best,cur)
            else:     cur=0
        return best

    def worst_streak(self) -> int:
        """Maior sequência de losses consecutivos"""
        worst = cur = 0
        for t in self.history:
            if not t.won: cur+=1; worst=max(worst,cur)
            else:         cur=0
        return worst

    def expectancy(self) -> float:
        """Expectativa matemática por trade em USDT"""
        if not self.history: return 0.0
        return sum(t.pnl_usdt for t in self.history) / len(self.history)

    def profit_factor(self) -> float:
        """Gross profit / Gross loss — > 1.0 é lucrativo"""
        gross_win  = sum(t.pnl_usdt for t in self.history if t.won)
        gross_loss = abs(sum(t.pnl_usdt for t in self.history if not t.won))
        return gross_win / gross_loss if gross_loss > 0 else float("inf")

    def hourly_performance(self) -> tuple:
        """Retorna (melhor_hora, pior_hora) baseado em win rate"""
        bh = self.by_hour()
        ativas = {h:d for h,d in bh.items() if d["total"]>=2}
        if not ativas: return (None, None)
        best = max(ativas.items(), key=lambda x: x[1]["wr"])
        worst= min(ativas.items(), key=lambda x: x[1]["wr"])
        return best, worst

# =========================================================================
# BRIDGE CLIENT
# =========================================================================
class Bridge:
    def __init__(self):
        self.url=f"http://127.0.0.1:5000"
        self.h={"X-API-Key":os.getenv("BRIDGE_API_KEY","tmidas-secret-key-2024"),
                "Content-Type":"application/json"}
        self.timeout=12

    def _g(self,path,params=None):
        try:
            r=requests.get(f"{self.url}{path}",headers=self.h,params=params,timeout=self.timeout)
            return r.json() if r.status_code==200 else None
        except: return None

    def _p(self,path,body):
        try:
            r=requests.post(f"{self.url}{path}",headers=self.h,json=body,timeout=self.timeout)
            return r.json() if r.status_code==200 else None
        except: return None

    def health(self):
        try:
            r=requests.get(f"{self.url}/health",timeout=3)
            return r.status_code==200 and r.json().get("ok",False)
        except: return False

    _pos_mode: str = ""  # "one_way_mode" ou "hedge_mode"

    def get_pos_mode(self) -> str:
        """Detecta o modo de posição da conta (one_way ou hedge)"""
        if self._pos_mode:
            return self._pos_mode
        try:
            d = self._g("/futures/pos-mode", {"productType": "USDT-FUTURES"})
            if d and d.get("ok"):
                mode = d.get("data", {}).get("posMode", "hedge_mode")
                Bridge._pos_mode = mode
                return mode
        except: pass
        Bridge._pos_mode = "one_way_mode"  # default seguro — sua conta está assim
        return "one_way_mode"

    def balance(self):
        d=self._g("/futures/balance",{"productType":"USDT-FUTURES"})
        if d and d.get("ok"):
            data=d.get("data",{})
            if isinstance(data,list):
                return sum(float(a.get("equity",0)) for a in data if a.get("marginCoin")=="USDT")
            return float(data.get("total",0))
        return None

    def positions(self):
        d=self._g("/futures/positions",{"productType":"USDT-FUTURES"})
        return d.get("data",[]) if d and d.get("ok") else []

    def positions_ou_none(self):
        """Lista de posicoes, ou None se a consulta falhou (diferente de lista vazia)."""
        d=self._g("/futures/positions",{"productType":"USDT-FUTURES"})
        return (d.get("data") or []) if d and d.get("ok") else None

    def candles(self,sym,period="5m",limit=150):
        d=self._g("/futures/candles",{"symbol":sym,"period":period,"limit":limit,"productType":"USDT-FUTURES"})
        return parse_candles(d.get("data",[])) if d and d.get("ok") else []

    def ticker(self,sym):
        d=self._g("/futures/ticker",{"symbol":sym,"productType":"USDT-FUTURES"})
        if d and d.get("ok"):
            t=d.get("data",{})
            if isinstance(t,list): t=t[0] if t else {}
            t.setdefault("last",t.get("lastPr","0"))
            t.setdefault("bid", t.get("bidPr","0"))
            t.setdefault("ask", t.get("askPr","0"))
            return t
        return {}

    def set_leverage(self,sym,lev,margin_coin="USDT"):
        return self._p("/futures/leverage",{"symbol":sym,"leverage":lev,"marginMode":"crossed","marginCoin":margin_coin,"productType":"USDT-FUTURES"})

    def place_order(self,sym,side,qty,order_type="market"):
        pp, vp, min_size = self.get_precision(sym)
        qty_f = float(qty)
        if qty_f <= 0:
            log.error("place_order %s: qty inválido (%s)", sym, qty)
            return {"ok": False, "error": "qty inválido"}
        # Garantir qty >= minTradeNum após arredondamento
        qty_rounded = round(qty_f, vp)
        if qty_rounded < min_size:
            qty_rounded = min_size
            log.info("place_order %s: qty ajustada para min_size=%.{vp}f → %.{vp}f".format(vp=vp)
                     .replace("{vp}", str(vp)), sym, min_size, qty_rounded)
        qty_fmt = f"{qty_rounded:.{vp}f}"
        body={"symbol":sym,"side":side,"orderType":order_type,"size":qty_fmt,
              "marginMode":"crossed","marginCoin":"USDT","reduceOnly":"NO","productType":"USDT-FUTURES"}
        return self._p("/futures/order",body) or {}

    def place_oco(self, sym, side, tp_price, sl_price, qty):
        """
        OCO: TP + SL via place-pos-tpsl com fallback para tpsl-order separados.
        Detecta posMode, normaliza preços e size, valida antes de enviar.
        """
        # ── Precisão do contrato ──────────────────────────────────────────
        pp, vp, _ = self.get_precision(sym)

        def _fmt(p):
            """Normaliza preço para pricePlace do contrato"""
            if p is None or p <= 0:
                return None
            return f"{float(p):.{pp}f}"

        def _fmtq(q):
            """Normaliza size para volumePlace do contrato"""
            if q is None or q <= 0:
                return None
            return f"{float(q):.{vp}f}"

        # ── Validação prévia ──────────────────────────────────────────────
        tp_fmt = _fmt(tp_price)
        sl_fmt = _fmt(sl_price)
        qty_fmt = _fmtq(qty)

        if tp_fmt is None and sl_fmt is None:
            log.error("place_oco %s: tp e sl ambos inválidos (tp=%s sl=%s)",
                      sym, tp_price, sl_price)
            return {"tp": None, "sl": None, "error": "tp e sl inválidos"}

        if qty_fmt is None:
            log.error("place_oco %s: qty inválido (%s)", sym, qty)
            return {"tp": None, "sl": None, "error": "qty inválido"}

        # ── Modo de posição ───────────────────────────────────────────────
        pos_mode  = self.get_pos_mode()
        # Normalizar para 'long'/'short' — Bitget rejeita 'buy'/'sell' no TPSL
        hold_side = side.lower()
        hold_side = hold_side.replace("buy","long").replace("sell","short")
        if hold_side not in ("long","short"):
            hold_side = "long"

        # ── Fluxo robusto: por padrão usa tpsl-order separados ────────────
        # place-pos-tpsl tem comportamento inconsistente em algumas contas Bitget.
        use_pos_tpsl = os.getenv("BITGET_USE_POS_TPSL", "0") == "1"
        if use_pos_tpsl:
            pos_body = {
                "symbol":      sym,
                "marginCoin":  "USDT",
                "productType": "USDT-FUTURES",
                "holdSide":    hold_side,
            }
            if tp_fmt:
                pos_body["tp_price"] = tp_fmt
            if sl_fmt:
                pos_body["sl_price"] = sl_fmt

            log.info("OCO SEND %s: pos_mode=%s tp=%s sl=%s qty=%s",
                     sym, pos_mode, tp_fmt, sl_fmt, qty_fmt)

            r = self._p("/futures/pos-tpsl", pos_body)
            if r and r.get("ok"):
                return {"tp": r, "sl": r, "method": "pos-tpsl"}

            log.warning("OCO pos-tpsl falhou para %s — tentando separados", sym)

        # ── TPSL separados (default) ──────────────────────────────────────
        tpsl_base = {
            "symbol":       sym,
            "marginCoin":   "USDT",
            "triggerType":  "mark_price",
            "executePrice": "0",
            "size":         qty_fmt,
            "productType":  "USDT-FUTURES",
            "posMode":      pos_mode,   # conector usa para decidir holdSide
        }
        # Sempre enviar holdSide; o conector mapeia long/short -> buy/sell em one_way_mode
        tpsl_base["holdSide"] = hold_side

        tp_r = None
        sl_r = None

        if tp_fmt:
            tp_r = self._p("/futures/tpsl", {**tpsl_base,
                "planType":     "profit_plan",
                "triggerPrice": tp_fmt,
                "volumePlace":  str(vp),
                "pricePlace":   str(pp),
            })

        if sl_fmt:
            sl_r = self._p("/futures/tpsl", {**tpsl_base,
                "planType":     "loss_plan",
                "triggerPrice": sl_fmt,
                "volumePlace":  str(vp),
                "pricePlace":   str(pp),
            })

        return {"tp": tp_r, "sl": sl_r, "method": "tpsl-order"}

    def close_position(self,sym,side,qty):
        cls="sell" if side=="long" else "buy"
        body={"symbol":sym,"side":cls,"orderType":"market","quantity":qty,
              "marginMode":"crossed","marginCoin":"USDT","reduceOnly":"YES","productType":"USDT-FUTURES"}
        return self._p("/futures/order",body) or {}

    def orderbook(self,sym,limit=20):
        """Order book para FlowEngine"""
        d=self._g("/futures/orderbook",{"symbol":sym,"limit":str(limit),"productType":"USDT-FUTURES"})
        return d.get("data",{}) if d and d.get("ok") else {}

    def recent_fills(self,sym,limit=100):
        """Trades recentes para calculo de delta"""
        d=self._g("/futures/fills",{"symbol":sym,"limit":str(limit),"productType":"USDT-FUTURES"})
        return d.get("data",[]) if d and d.get("ok") else []

    # Cache de precisão dos contratos — evita chamar a API a cada trade
    _precision_cache: dict = {}

    def get_precision(self, sym: str) -> tuple:
        """
        Retorna (price_places, size_places, min_size) para o símbolo.
        Inclui minTradeNum para garantir qty >= mínimo da exchange.
        Padrão: (2, 3, 0.01)
        """
        if sym in self._precision_cache:
            return self._precision_cache[sym]
        try:
            d = self._g("/futures/contracts", {"symbol": sym, "productType": "USDT-FUTURES"})
            if d and d.get("ok"):
                data = d.get("data", [])
                if isinstance(data, list) and data:
                    # Buscar o contrato correto pelo symbol — data[0] pode ser outro par
                    sym_upper = sym.upper()
                    c = next(
                        (x for x in data
                         if str(x.get("symbol","")).upper() == sym_upper),
                        data[0]  # fallback se não encontrar
                    )
                elif isinstance(data, dict):
                    c = data
                else:
                    c = {}
                pp       = int(c.get("pricePlace",   2))
                vp       = int(c.get("volumePlace",  3))
                min_size = float(c.get("minTradeNum", 0.001))
                self._precision_cache[sym] = (pp, vp, min_size)
                return pp, vp, min_size
        except: pass
        # Defaults seguros — BTC:0.01, altcoins:0.1, memecoins:1
        return (2, 3, 0.001)

    def get_min_size(self, sym: str) -> float:
        """Atalho para obter minTradeNum do par"""
        return self.get_precision(sym)[2]

    def fmt_price(self, sym: str, price: float) -> str:
        """Formata preço com precisão correta para o par"""
        pp, _, _2 = self.get_precision(sym)
        return f"{price:.{pp}f}"

    def fmt_size(self, sym: str, size: float) -> str:
        """Formata quantidade com precisão correta para o par"""
        _, vp, _2 = self.get_precision(sym)
        return f"{size:.{vp}f}"


# =========================================================================
# FLOW ENGINE v4 — ANALISE DE MICROESTRUTURA E FLUXO INSTITUCIONAL
# =========================================================================
class FlowEngine:
    """
    Analisa fluxo de ordens, pressao de book e agressao real do mercado.
    Substitui score simples de indicadores por score de fluxo ponderado.

    Fontes de dados (REST, sem WebSocket):
    - Order Book: imbalance bid/ask nos 10 niveis
    - Recent Trades: delta compra vs venda (agressao real)
    - Candles: absorcao, volatilidade, momentum
    - Multi-asset: correlacao BTC como lider de mercado
    """

    def __init__(self, bridge: "Bridge"):
        self.bridge = bridge
        self._delta_history: dict = {}   # {sym: [delta1, delta2, ...]}
        self._btc_flow: float    = 0.0   # flow do BTC (lider)

    # ── ORDER BOOK IMBALANCE ───────────────────────────────────────────────
    def _orderbook_imbalance(self, sym: str) -> float:
        """
        Razao entre pressao compradora e vendedora.
        Tenta orderbook completo; fallback usa bid/ask do ticker.
        """
        try:
            # Tenta endpoint de orderbook
            d = self.bridge._g("/futures/orderbook",
                               {"symbol": sym, "limit": "20",
                                "productType": "USDT-FUTURES"})
            if d and d.get("ok"):
                data = d.get("data", {})
                # Formato v2: {bids: [[price, size], ...], asks: [...]}
                bids = data.get("bids", [])[:10]
                asks = data.get("asks", [])[:10]
                if bids and asks:
                    bid_vol = sum(float(b[1]) if len(b)>1 else float(b[0]) for b in bids)
                    ask_vol = sum(float(a[1]) if len(a)>1 else float(a[0]) for a in asks)
                    if ask_vol > 0:
                        return bid_vol / ask_vol
        except: pass

        try:
            # Fallback: usa ticker bid/ask size se disponivel
            t = self.bridge.ticker(sym)
            if t:
                bid_sz = float(t.get("bidSz", t.get("bidSize", 0)) or 0)
                ask_sz = float(t.get("askSz", t.get("askSize", 0)) or 0)
                if bid_sz > 0 and ask_sz > 0:
                    return bid_sz / ask_sz
        except: pass

        return 1.0  # neutro se nao conseguir dados

    # ── DELTA (AGRESSAO REAL) ──────────────────────────────────────────────
    def _calc_delta(self, sym: str) -> tuple:
        """
        Delta = volume comprador - volume vendedor nos trades recentes.
        Tenta /futures/fills; fallback usa change do ticker como proxy.
        """
        delta = 0.0
        try:
            # Endpoint de trades recentes (pode ser fills ou trades)
            for endpoint in ["/futures/fills", "/futures/trades"]:
                d = self.bridge._g(endpoint,
                                   {"symbol": sym, "limit": "100",
                                    "productType": "USDT-FUTURES"})
                if d and d.get("ok") and d.get("data"):
                    trades = d["data"]
                    buy_vol  = sum(
                        float(t.get("size", t.get("quantity", t.get("amount", 0))) or 0)
                        for t in trades
                        if str(t.get("side","")).lower() in ("buy","buyer","b")
                    )
                    sell_vol = sum(
                        float(t.get("size", t.get("quantity", t.get("amount", 0))) or 0)
                        for t in trades
                        if str(t.get("side","")).lower() in ("sell","seller","s")
                    )
                    delta = buy_vol - sell_vol
                    break
        except: pass

        # Momentum do delta
        try:
            hist = self._delta_history.get(sym, [])
            hist.append(delta)
            if len(hist) > 5: hist = hist[-5:]
            self._delta_history[sym] = hist
            momentum = delta - (hist[-2] if len(hist) >= 2 else 0)
        except:
            momentum = 0.0

        return delta, momentum

    # ── ABSORCAO INSTITUCIONAL ─────────────────────────────────────────────
    def _detect_absorption(self, candles: list, avg_vol: float) -> bool:
        """
        Candle com volume muito acima da media mas corpo pequeno =
        institucional absorvendo o lado contrario, prestes a mover.
        """
        if len(candles) < 3 or avg_vol <= 0: return False
        last = candles[-1]
        body   = abs(last["c"] - last["o"])
        wick   = last["h"] - last["l"]
        if wick == 0: return False
        body_pct  = body / wick         # corpo pequeno = < 30% do wick
        vol_spike = last["v"] > avg_vol * 2.0
        return vol_spike and body_pct < 0.30

    # ── SPOOFING SIMPLIFICADO ──────────────────────────────────────────────
    def _detect_spoofing(self, imbalance: float) -> bool:
        """
        Imbalance extremo (>3.0 ou <0.33) pode indicar ordem fantasma.
        Versao simplificada sem WebSocket.
        """
        return imbalance > 3.0 or imbalance < 0.33

    # ── KILL SWITCH ────────────────────────────────────────────────────────
    @staticmethod
    def check_kill_switch(metrics: "Metrics") -> tuple:
        """
        Retorna (pausar: bool, motivo: str)
        - 3 losses seguidos → pausa 30min
        - win_rate ultima hora < 30% → reduzir risco
        """
        hist = metrics.history
        if len(hist) >= 3:
            recent = hist[-3:]
            if all(not t.won for t in recent):
                return True, "3 losses seguidos — pausando 30min"
        # Win rate ultima hora
        cutoff = time.time() - 3600
        last_hour = [t for t in hist if t.closed_at >= cutoff]
        if len(last_hour) >= 4:
            wr = sum(1 for t in last_hour if t.won) / len(last_hour)
            if wr < 0.30:
                return True, f"Win rate 1h={wr*100:.0f}% < 30% — pausando"
        return False, ""

    # ── BTC FLOW LEADER ────────────────────────────────────────────────────
    def update_btc_flow(self):
        """Atualiza o flow do BTC para usar como filtro em altcoins"""
        delta, _ = self._calc_delta("BTCUSDT")
        imb      = self._orderbook_imbalance("BTCUSDT")
        # flow positivo: delta > 0 e imbalance > 1
        self._btc_flow = (1.0 if delta > 0 and imb > 1.0 else
                         -1.0 if delta < 0 and imb < 1.0 else 0.0)

    # ── FLOW SCORE PRINCIPAL ───────────────────────────────────────────────
    def score(self, sym: str, candles: list, ind: dict,
              side: str, strategy: str) -> dict:
        """
        Calcula Flow Score (0-10) combinando:
        - Estrutura tecnica (EMA, ADX)        peso 3.0
        - Fluxo real (imbalance, delta)       peso 4.0
        - Absorcao                            peso 2.0
        - Multi-asset BTC flow                peso 1.5
        - Penalidade spoofing                -3.0

        Retorna dict com score, confianca, tp/sl ajustados por ATR.
        """
        # ── Coleta de dados de fluxo ──────────────────────────────────────
        imbalance        = self._orderbook_imbalance(sym)
        delta, momentum  = self._calc_delta(sym)
        atr              = ind.get("atr", 0)
        avg_vol          = sum(c["v"] for c in candles[-20:]) / 20 if len(candles) >= 20 else 0
        absorption       = self._detect_absorption(candles, avg_vol)
        spoofing         = self._detect_spoofing(imbalance)

        score = 0.0

        # ── ESTRUTURA (indicadores tecnicos) ──────────────────────────────
        if side == "long":
            if ind.get("trend_up"):  score += 1.5
            if ind.get("adx", 0) > 25: score += 1.5
        else:
            if ind.get("trend_dn"):  score += 1.5
            if ind.get("adx", 0) > 25: score += 1.5

        # ── FLUXO REAL ────────────────────────────────────────────────────
        if side == "long":
            if imbalance > 1.2:  score += 2.0    # mais bids que asks
            if delta > 0:        score += 2.0    # compradores agressivos
            if momentum > 0:     score += 1.5    # acelerando
        else:
            if imbalance < 0.8:  score += 2.0
            if delta < 0:        score += 2.0
            if momentum < 0:     score += 1.5

        # ── ABSORCAO INSTITUCIONAL ─────────────────────────────────────────
        if absorption:           score += 2.0

        # ── BTC FLOW LEADER (altcoins seguem BTC) ─────────────────────────
        if sym != "BTCUSDT":
            if side == "long"  and self._btc_flow > 0: score += 1.5
            if side == "short" and self._btc_flow < 0: score += 1.5

        # ── PENALIDADE SPOOFING ────────────────────────────────────────────
        if spoofing:             score -= 3.0

        score = max(0.0, min(10.0, score))

        # ── CONFIANCA E POSITION SIZING DINAMICO ──────────────────────────
        confidence = score / 10.0

        # ── TP/SL DINAMICO POR ATR ─────────────────────────────────────────
        if atr > 0:
            tp_mult = 1.5 + confidence          # 1.5x a 2.5x ATR
            sl_mult = 1.2
            tp_atr  = atr * tp_mult
            sl_atr  = atr * sl_mult
        else:
            tp_atr = sl_atr = 0.0

        return {
            "score":      round(score, 2),
            "confidence": round(confidence, 3),
            "imbalance":  round(imbalance, 3),
            "delta":      round(delta, 2),
            "momentum":   round(momentum, 2),
            "absorption": absorption,
            "spoofing":   spoofing,
            "btc_flow":   self._btc_flow,
            "tp_atr":     round(tp_atr, 6),
            "sl_atr":     round(sl_atr, 6),
        }

# =========================================================================
# MOTOR DE ESTRATEGIA
# =========================================================================
class Engine:
    def __init__(self,mode="BOTH",symbols=None,log_cb=None):
        self.mode=mode.upper()
        # Sempre escaneia todos os pares — ignora lista parcial
        self.symbols = SYMBOLS
        self._opportunity_cache: list = []  # ranking de oportunidades
        self.bridge=Bridge()
        self.flow=FlowEngine(self.bridge)       # FLOW ENGINE v4
        self.log=log_cb or (lambda m,l="INFO": log.info(m))
        self.running=False
        self.trades:Dict[str,Trade]={}
        self.cooldowns:Dict[str,float]={}
        self.daily_date=date.today()
        self.daily_count=0; self.daily_loss=0.0; self.start_bal=0.0
        self.metrics=Metrics()
        self._kill_pause_until=0.0             # timestamp fim de pausa

    def start(self):
        if self.running: return
        self.running=True
        threading.Thread(target=self._loop,daemon=True,name="TMIDAS_Engine").start()
        self.log(f"◈ Motor {self.mode} | {len(self.symbols)} pares | FULL MARKET SCAN","ACT")

    def stop(self):
        self.running=False
        self.log("■ Motor parado","WARN")

    def _loop(self):
        # Aguardar bridge inicial — tenta indefinidamente enquanto motor ativo
        self.log("Aguardando bridge...","INFO")
        while self.running:
            if self.bridge.health(): break
            time.sleep(3)
        if not self.running: return

        self.start_bal=self.bridge.balance() or 0
        self.metrics.peak_bal=self.start_bal
        self.log(f"💰 Saldo: {self.start_bal:.2f} USDT","OK")
        self._ler_posicoes_iniciais()
        self._set_leverage()
        last_sc=last_sw=0.0
        _bridge_was_offline=False
        while self.running:
            try:
                now=time.time()

                # Reconexão automática se bridge cair durante operação
                if not self.bridge.health():
                    if not _bridge_was_offline:
                        self.log("⚠️ Bridge offline — aguardando reconexão...","WARN")
                        _bridge_was_offline=True
                    time.sleep(10); continue
                if _bridge_was_offline:
                    self.log("✅ Bridge reconectada — retomando motor","OK")
                    _bridge_was_offline=False
                    self.start_bal=self.bridge.balance() or self.start_bal

                self._reset_daily(); self._manage()

                # Kill switch — verificar pausa
                if now < self._kill_pause_until:
                    remaining = self._kill_pause_until - now
                    self.log(f"KILL SWITCH ativo — aguardando {remaining:.0f}s","WARN")
                    time.sleep(min(remaining, 30)); continue

                # Kill switch — checar condicoes
                pause, motivo = FlowEngine.check_kill_switch(self.metrics)
                if pause:
                    self._kill_pause_until = now + 1800  # 30 min
                    self.log(f"KILL SWITCH: {motivo}","ERR"); continue

                # Atualizar BTC flow (lider de mercado)
                try: self.flow.update_btc_flow()
                except: pass

                if self.mode in ("SCALP","BOTH") and now-last_sc>=20:
                    self._scan("scalp"); last_sc=now
                if self.mode in ("SWING","BOTH") and now-last_sw>=60:
                    self._scan("swing"); last_sw=now
                time.sleep(5)
            except Exception as e:
                self.log(f"❌ Loop: {e}","ERR"); time.sleep(10)

    def _pares_ocupados(self):
        """Pares com posicao aberta na Bitget (do bot ou manual). None = leitura falhou."""
        pos=self.bridge.positions_ou_none()
        if pos is None: return None
        return {p.get("symbol"):p for p in pos if float(p.get("total") or 0)>0}

    def _ler_posicoes_iniciais(self):
        ocup=self._pares_ocupados()
        if ocup is None:
            self.log("Posicoes nao lidas — nenhuma entrada ate a leitura voltar","ERR"); return
        if not ocup:
            self.log("Nenhuma posicao aberta na conta","INFO"); return
        lista=", ".join(f"{s} {p.get('holdSide','?')}" for s,p in ocup.items())
        self.log(f"{len(ocup)} posicoes ja abertas, pares bloqueados: {lista}","WARN")

    def _set_leverage(self):
        """Configura alavancagem em todos os pares — em background para nao travar"""
        lev=SC_LEV if self.mode=="SCALP" else SW_LEV if self.mode=="SWING" else max(SC_LEV,SW_LEV)
        ok=0; fail=0
        ocup=self._pares_ocupados()
        if ocup is None:
            self.log("Alavancagem nao configurada: posicoes nao lidas","WARN"); return
        for sym in self.symbols:
            if sym in ocup: continue  # nao altera par com posicao aberta
            try:
                r=self.bridge.set_leverage(sym,lev)
                if r and r.get("ok"): ok+=1
                else: fail+=1
            except: fail+=1
            time.sleep(0.1)  # throttle
        self.log(f"Alavancagem {lev}x configurada: {ok} OK / {fail} falhas","OK" if fail==0 else "WARN")

    def _reset_daily(self):
        today=date.today()
        if today!=self.daily_date:
            self.daily_date=today; self.daily_count=0; self.daily_loss=0.0
            self.start_bal=self.bridge.balance() or self.start_bal
            self.log(f"Novo dia — saldo:{self.start_bal:.2f} USDT","INFO")

    def _scan(self, strategy):
        """
        Scan inteligente de todos os 66 pares:
        1. Pre-filtra por volume e cooldown (rapido, sem API pesada)
        2. Calcula indicadores em paralelo para candidatos
        3. Rankeia por Flow Score e entra apenas nos TOP
        """
        if self.daily_count >= MAX_DAILY or len(self.trades) >= MAX_OPEN: return
        bal = self.bridge.balance()
        if not bal or bal < MIN_BALANCE: return
        if self.start_bal > 0:
            loss_pct = (self.start_bal - bal) / self.start_bal
            if loss_pct >= MAX_DAILY_LOSS:
                self.log(f"Protecao drawdown {loss_pct*100:.1f}%","WARN"); return
        self.metrics.update_dd(bal)

        # Quantas vagas segundo a fase de capital atual
        _, phase_max, phase_lbl = get_capital_phase(bal)
        vagas = phase_max - len(self.trades)
        if vagas <= 0: return

        self.log(
            f"[SCAN {strategy.upper()}] {len(self.symbols)} pares | "
            f"saldo:{bal:.2f}U | pos:{len(self.trades)}/{phase_max} | vagas:{vagas} | {phase_lbl}","INFO")

        ocupados = self._pares_ocupados()
        if ocupados is None:
            self.log("Posicoes nao lidas — sem novas entradas neste ciclo","WARN"); return

        # ── FASE 1: Pre-filtro rapido (sem API pesada) ────────────────────
        candidatos = []
        cd_needed = SC_COOL if strategy == "scalp" else SW_COOL
        for sym in self.symbols:
            if sym in self.trades or sym in ocupados: continue
            cd_left = time.time() - self.cooldowns.get(f"{sym}_{strategy}", 0)
            if cd_left < cd_needed: continue
            candidatos.append(sym)

        if not candidatos:
            self.log(f"[{strategy.upper()}] Todos em cooldown","INFO"); return

        self.log(f"[{strategy.upper()}] {len(candidatos)} candidatos para analise","INFO")

        # ── FASE 2: Analise e ranking por Flow Score ──────────────────────
        resultados = []
        analisados = 0
        for sym in candidatos:
            if not self.running: break
            analisados += 1
            # Log de progresso a cada 10 pares
            if analisados % 10 == 0:
                self.log(
                    f"[{strategy.upper()}] Analisando... {analisados}/{len(candidatos)} "
                    f"| {len(resultados)} oportunidades ate agora","INFO")
            try:
                resultado = self._avaliar_oportunidade(sym, strategy, bal)
                if resultado:
                    resultados.append(resultado)
                    self.log(
                        f"[{strategy.upper()}] OPORT {sym} "
                        f"Score:{resultado['score']:.1f} "
                        f"Imb:{resultado['imbalance']:.2f} "
                        f"Delta:{resultado['delta']:.0f} "
                        f"Abs:{'S' if resultado['absorption'] else 'N'} "
                        f"{resultado['side'].upper()}","ACT")
                else:
                    log.debug("[%s] %s descartado pelos filtros", strategy.upper(), sym)
                time.sleep(0.3)  # throttle gentil
            except Exception as e:
                log.debug("Scan %s/%s: %s", sym, strategy, e)
                time.sleep(0.1)

        self.log(
            f"[{strategy.upper()}] Scan completo: {analisados} analisados "
            f"| {len(resultados)} oportunidades encontradas","INFO")

        # ── FASE 3: Rankear e entrar nos TOP ─────────────────────────────
        if not resultados:
            self.log(f"[{strategy.upper()}] Nenhuma oportunidade (score >= 6.0) encontrada","INFO")
            return

        # Ordenar por score decrescente
        resultados.sort(key=lambda x: x["score"], reverse=True)
        self._opportunity_cache = resultados  # para exibicao na GUI

        self.log(
            f"[{strategy.upper()}] {len(resultados)} oportunidades | "
            f"Top: {resultados[0]['sym']} Score:{resultados[0]['score']:.1f}","ACT")

        # Entrar nos top N (limitado pelas vagas)
        entradas = 0
        for r in resultados:
            if entradas >= vagas: break
            if len(self.trades) >= MAX_OPEN: break
            if r["sym"] in self.trades: continue
            try:
                self._abrir_da_oportunidade(r, bal, strategy)
                entradas += 1
            except Exception as e:
                self.log(f"Erro ao abrir {r['sym']}: {e}","WARN")

    def _avaliar_oportunidade(self, sym: str, strategy: str, balance: float) -> dict:
        """
        Avalia um par rapidamente.
        Retorna dict com score se for oportunidade (>= 6.0) ou None.
        Fase 1 (rapida): candles + indicadores — sem chamar FlowEngine ainda
        Fase 2 (pesada): FlowEngine so se passar nos filtros basicos
        """
        if strategy == "scalp":
            period=SC_PERIOD; emf=SC_EMA_F; ems=SC_EMA_S
            rsi_b=SC_RSI_B; rsi_s=SC_RSI_S; tp_p=SC_TP; sl_p=SC_SL; lev=SC_LEV
        else:
            period=SW_PERIOD; emf=SW_EMA_F; ems=SW_EMA_S
            rsi_b=SW_RSI_B; rsi_s=SW_RSI_S; tp_p=SW_TP; sl_p=SW_SL; lev=SW_LEV

        # ── FASE 1: Candles + indicadores (rapido) ────────────────────────
        candles = self.bridge.candles(sym, period, 80)  # menos candles = mais rapido
        if not candles or len(candles) < ems + 5: return None

        ind = analyze(candles, emf, ems)
        if not ind: return None

        # Filtros estruturais — descarte rapido
        if ind["ranging"]:   return None
        if ind["atr_pct"] < MIN_ATR_PCT: return None
        if ind["adx"] < 18:  return None

        # Direcao candidata — descarte rapido
        long_tech = sum([ind["trend_up"], ind["rsi"]<rsi_b,
                         ind["bull_engulf"] or ind["bull_pin"], ind["cross_up"]])
        short_tech= sum([ind["trend_dn"], ind["rsi"]>rsi_s,
                         ind["bear_engulf"] or ind["bear_pin"], ind["cross_dn"]])
        if long_tech == 0 and short_tech == 0: return None
        side = "long" if long_tech >= short_tech else "short"

        # ── FASE 2: Ticker + spread (so se passou fase 1) ─────────────────
        t = self.bridge.ticker(sym)
        if not t: return None
        bid  = float(t.get("bid","0") or 0)
        ask  = float(t.get("ask","0") or 0)
        last = float(t.get("last","0") or 0)
        vol24= float(t.get("usdtVol","0") or t.get("quoteVolume","0") or 0)
        if last <= 0: return None
        if 0 < vol24 < MIN_VOL24H: return None

        sn = calc_spread_net(bid, ask, tp_p, sl_p, vol24)
        if not sn.viable: return None

        # ── FASE 3: Flow Score (pesado, so para candidatos reais) ──────────
        try:
            flow = self.flow.score(sym, candles, ind, side, strategy)
        except Exception as e:
            log.debug("FlowEngine %s: %s", sym, e)
            # Se FlowEngine falhar, usar score baseado em indicadores
            tech_score = (long_tech if side=="long" else short_tech)
            flow = {
                "score": tech_score * 1.5,  # mapear 0-4 para 0-6
                "confidence": tech_score / 4.0,
                "imbalance": 1.0, "delta": 0.0,
                "absorption": False, "spoofing": False,
                "btc_flow": 0.0,
                "tp_atr": 0.0, "sl_atr": 0.0,
            }

        if flow["score"] < 6.0: return None
        if flow["spoofing"]:    return None

        return {
            "sym":        sym,
            "side":       side,
            "score":      flow["score"],
            "confidence": flow["confidence"],
            "imbalance":  flow["imbalance"],
            "delta":      flow["delta"],
            "absorption": flow["absorption"],
            "last":       last,
            "ind":        ind,
            "flow":       flow,
            "candles":    candles,
            "tp_p":       tp_p,
            "sl_p":       sl_p,
            "lev":        lev,
            "sn":         sn,
        }

    def _abrir_da_oportunidade(self, r: dict, balance: float, strategy: str):
        """Abre posicao a partir de uma oportunidade rankeada"""
        sym  = r["sym"]; side = r["side"]
        flow = r["flow"]; ind  = r["ind"]
        last = r["last"]; lev  = r["lev"]
        tp_p = r["tp_p"]; sl_p = r["sl_p"]
        confidence = flow["confidence"]

        # Position sizing por fase de capital + confiança do FlowScore
        phase_risk, phase_max_open, phase_label = get_capital_phase(balance)
        risk_usdt = balance * phase_risk * confidence
        # Verificar se já atingimos o max_open da fase
        if len(self.trades) >= phase_max_open:
            self.log(f"Max posições da {phase_label}: {phase_max_open}","INFO")
            return

        # TP/SL dinamico por ATR
        atr = ind.get("atr", 0)
        if atr > 0 and flow["tp_atr"] > 0:
            tp = (last + flow["tp_atr"]) if side=="long" else (last - flow["tp_atr"])
            sl = (last - flow["sl_atr"]) if side=="long" else (last + flow["sl_atr"])
            sl_dist = flow["sl_atr"]
        else:
            tp = last*(1+tp_p) if side=="long" else last*(1-tp_p)
            sl = last*(1-sl_p) if side=="long" else last*(1+sl_p)
            sl_dist = sl_p * last

        if sl_dist <= 0: return

        # Precisão real do contrato — volumePlace e minTradeNum da Bitget
        pp_c, vp_c, min_sz = self.bridge.get_precision(sym)
        qty = round(risk_usdt / sl_dist, vp_c)

        # Garantir qty >= minTradeNum (45111: less than minimum)
        if qty < min_sz:
            qty = min_sz
            self.log(f"{sym}: qty ajustada para min={min_sz}","INFO")

        # Verificar notional mínimo após ajuste por min_size
        if qty * last < MIN_USDT:
            # Aumentar qty para atingir notional mínimo
            qty_min_notional = math.ceil((MIN_USDT / last) * (10**vp_c)) / (10**vp_c)
            if qty_min_notional > qty:
                qty = qty_min_notional
                self.log(f"{sym}: qty ajustada para notional min ({qty*last:.2f}U)","INFO")
        if qty * last < MIN_USDT:
            self.log(f"{sym}: notional insuf ({qty*last:.2f}U)","WARN"); return

        phase_risk2, _, phase_label2 = get_capital_phase(balance)
        self.log(
            f"TOP OPORTUNIDADE [{strategy.upper()}] {sym} {side.upper()} "
            f"Score:{flow['score']:.1f}/10 Conf:{confidence*100:.0f}% "
            f"Risco:{phase_risk2*100:.1f}% [{phase_label2}]","ACT")

        self._open(sym, side, qty, last, tp, sl, strategy, lev, confidence)
        self.cooldowns[f"{sym}_{strategy}"] = time.time()

    def _eval_legacy(self,sym,strategy,balance):  # mantido por compatibilidade
        if strategy=="scalp":
            period=SC_PERIOD; emf=SC_EMA_F; ems=SC_EMA_S
            rsi_b=SC_RSI_B; rsi_s=SC_RSI_S; tp_p=SC_TP; sl_p=SC_SL; lev=SC_LEV
        else:
            period=SW_PERIOD; emf=SW_EMA_F; ems=SW_EMA_S
            rsi_b=SW_RSI_B; rsi_s=SW_RSI_S; tp_p=SW_TP; sl_p=SW_SL; lev=SW_LEV

        candles=self.bridge.candles(sym,period,200)
        if len(candles)<ems+10: return
        ind=analyze(candles,emf,ems)
        if not ind: return

        # ── Filtros estruturais (pre-flow) ────────────────────────────────
        if ind["ranging"]:
            self.log(f"[{strategy.upper()}] {sym} ranging — lateral, skip","INFO"); return
        if ind["atr_pct"]<MIN_ATR_PCT:
            self.log(f"[{strategy.upper()}] {sym} ATR={ind['atr_pct']*100:.3f}% baixo, skip","INFO"); return
        if ind["adx"]<18:
            self.log(f"[{strategy.upper()}] {sym} ADX={ind['adx']:.1f} fraco, skip","INFO"); return

        # ── Ticker e spread net ───────────────────────────────────────────
        t=self.bridge.ticker(sym)
        if not t: return
        bid=float(t.get("bid","0") or 0); ask=float(t.get("ask","0") or 0)
        last=float(t.get("last","0") or 0)
        vol24=float(t.get("usdtVol","0") or t.get("quoteVolume","0") or 0)
        if last<=0: return
        if 0<vol24<MIN_VOL24H: return

        sn=calc_spread_net(bid,ask,tp_p,sl_p,vol24)
        if not sn.viable:
            self.log(f"[{strategy.upper()}] {sym} SpreadNet: {sn.reason}","WARN"); return

        # ── Direcao candidata (indicadores tecnicos) ───────────────────────
        long_tech=sum([ind["trend_up"],ind["rsi"]<rsi_b,
                       ind["sk"]<25 and ind["sd"]<25,
                       ind["bull_engulf"] or ind["bull_pin"],
                       ind["cross_up"]])
        short_tech=sum([ind["trend_dn"],ind["rsi"]>rsi_s,
                        ind["sk"]>75 and ind["sd"]>75,
                        ind["bear_engulf"] or ind["bear_pin"],
                        ind["cross_dn"]])

        # Precisa de pelo menos 1 sinal tecnico para calcular o flow
        if long_tech==0 and short_tech==0: return
        side="long" if long_tech>=short_tech else "short"

        # ── FLOW SCORE (cerebro v4) ────────────────────────────────────────
        flow=self.flow.score(sym,candles,ind,side,strategy)
        fs=flow["score"]

        # Threshold: 6.0 de 10 para entrar
        if fs<6.0:
            self.log(
                f"[FLOW] {sym} {side.upper()} Score:{fs:.1f}/10 "
                f"Imb:{flow['imbalance']:.2f} Delta:{flow['delta']:.0f} "
                f"Abs:{'S' if flow['absorption'] else 'N'} "
                f"BTC:{'↑' if flow['btc_flow']>0 else '↓' if flow['btc_flow']<0 else '-'} "
                f"— score insuf","INFO"
            ); return

        if flow["spoofing"]:
            self.log(f"[FLOW] {sym} SPOOFING detectado — skip","WARN"); return

        self.log(
            f"[FLOW] {sym} {side.upper()} Score:{fs:.1f}/10 "
            f"Conf:{flow['confidence']*100:.0f}% "
            f"Imb:{flow['imbalance']:.2f} Delta:{flow['delta']:.0f} "
            f"Abs:{'SIM' if flow['absorption'] else 'NAO'} "
            f"BTC:{'BULL' if flow['btc_flow']>0 else 'BEAR' if flow['btc_flow']<0 else 'NEU'} "
            f"R:R:{sn.rr:.2f}","ACT"
        )

        # ── POSITION SIZING POR CONFIANCA ─────────────────────────────────
        confidence=flow["confidence"]
        risk_usdt=max(balance*RISK_PCT*confidence, MIN_USDT)

        # ── TP/SL DINAMICO POR ATR ─────────────────────────────────────────
        atr=ind.get("atr",0)
        if atr>0 and flow["tp_atr"]>0:
            tp=(last+flow["tp_atr"]) if side=="long" else (last-flow["tp_atr"])
            sl=(last-flow["sl_atr"]) if side=="long" else (last+flow["sl_atr"])
            sl_dist=flow["sl_atr"]
        else:
            tp=last*(1+tp_p) if side=="long" else last*(1-tp_p)
            sl=last*(1-sl_p) if side=="long" else last*(1+sl_p)
            sl_dist=sl_p*last

        if sl_dist<=0: return
        # Precisão real do contrato
        pp_e, vp_e, min_sz_e = self.bridge.get_precision(sym)
        qty = round(risk_usdt / sl_dist, vp_e)
        if qty < min_sz_e:
            qty = min_sz_e
        if qty <= 0:
            self.log(f"{sym}: qty={qty} invalido","WARN"); return
        if qty*last<MIN_USDT:
            self.log(f"{sym}: notional insuficiente ({qty*last:.2f}U)","WARN"); return

        self._open(sym,side,qty,last,tp,sl,strategy,lev,confidence)
        self.cooldowns[f"{sym}_{strategy}"]=time.time()

    def _open(self,sym,side,qty,price,tp,sl,mode,lev,confidence=1.0):
        rr_real=abs(tp-price)/abs(price-sl) if abs(price-sl)>0 else 0
        # Precisao adaptativa para o log
        def _fp(p):
            if p>=100:     return f"{p:.2f}"
            elif p>=1:     return f"{p:.4f}"
            elif p>=0.01:  return f"{p:.6f}"
            elif p>=0.0001:return f"{p:.8f}"
            else:          return f"{p:.10f}"
        # Qty adaptativo — inteiros para memecoins
        qty_fmt = f"{qty:.0f}" if qty >= 100 else f"{qty:.4f}"
        self.log(
            f"ABRINDO {mode.upper()} {sym} {side.upper()} "
            f"Qty:{qty_fmt} E:{_fp(price)} "
            f"TP:{_fp(tp)} SL:{_fp(sl)} "
            f"R:R:{rr_real:.2f} Conf:{confidence*100:.0f}%","OK")
        self.bridge.set_leverage(sym,lev)
        order_side="buy" if side=="long" else "sell"
        result=self.bridge.place_order(sym,order_side,qty)
        if not result.get("ok"):
            self.log(f"Ordem rejeitada {sym}: {result.get('error','?')}","ERR"); return

        # OCO — stop de seguranca obrigatorio
        oco=self.bridge.place_oco(sym,side,tp,sl,qty)
        tp_ok=bool(oco.get("tp",{}) and oco["tp"].get("ok"))
        sl_ok=bool(oco.get("sl",{}) and oco["sl"].get("ok"))
        # Log do erro real para debug
        if not tp_ok:
            tp_err=oco.get("tp",{}).get("error","?") if oco.get("tp") else "sem resposta"
            self.log(f"TP falhou {sym}: {tp_err}","WARN")
        if not sl_ok:
            sl_err=oco.get("sl",{}).get("error","?") if oco.get("sl") else "sem resposta"
            self.log(f"SL falhou {sym}: {sl_err} — segunda tentativa...","WARN")
            time.sleep(1)
            oco2=self.bridge.place_oco(sym,side,tp,sl,qty)
            sl_ok=bool(oco2.get("sl",{}) and oco2["sl"].get("ok"))
            if not sl_ok:
                sl_err2=oco2.get("sl",{}).get("error","?") if oco2.get("sl") else "sem resposta"
                self.log(f"STOP LOSS FALHOU 2x {sym}: {sl_err2} — fechando!","ERR")
                self.bridge.close_position(sym,side,qty); return

        self.log(f"OCO {sym}: TP={'OK' if tp_ok else 'WARN'} SL={'OK' if sl_ok else 'WARN'}","OK")
        self.trades[sym]=Trade(symbol=sym,side=side,mode=mode,entry=price,qty=qty,
                                tp=tp,sl=sl,leverage=lev,trail_peak=price)
        self.daily_count+=1
        self.log(f"Posicoes:{len(self.trades)}/{MAX_OPEN} Hoje:{self.daily_count}/{MAX_DAILY}","INFO")

    def _manage(self):
        if not self.trades: return
        lista=self.bridge.positions_ou_none()
        if lista is None:
            self.log("Posicoes nao lidas — trades mantidos","WARN"); return
        positions={p.get("symbol"):p for p in lista}
        for sym,trade in list(self.trades.items()):
            try: self._manage_one(sym,trade,positions)
            except Exception as e: self.log(f"Manage {sym}: {e}","WARN")

    def _manage_one(self,sym,trade,positions):
        pos=positions.get(sym)
        if not pos or float(pos.get("total",0))==0:
            pnl=float(pos.get("achievedProfits",0)) if pos else 0
            self.metrics.record(pnl,symbol=sym,side=trade.side,
                                  mode=trade.mode,reason="exchange_tpsl")
            self.log(f"{'LUCRO' if pnl>=0 else 'PERDA'} {sym}: {pnl:+.4f} USDT WR:{self.metrics.win_rate*100:.0f}%",
                     "OK" if pnl>=0 else "ERR")
            if pnl<0: self.daily_loss+=abs(pnl)
            del self.trades[sym]; return

        ticker=self.bridge.ticker(sym)
        price=float(ticker.get("last",pos.get("markPrice",trade.entry)) or trade.entry)
        pnl_pct=trade.pnl_pct(price)
        trade.peak_pnl=max(trade.peak_pnl,pnl_pct)

        # BREAKEVEN
        if not trade.breakeven and pnl_pct>=BREAKEVEN:
            bump=trade.entry*0.0001
            new_sl=trade.entry+bump if trade.side=="long" else trade.entry-bump
            trade.sl=new_sl; trade.breakeven=True
            self.log(f"BREAKEVEN {sym} SL:{new_sl:.4f}","INFO")

        # TRAILING STOP DINAMICO PROGRESSIVO
        if pnl_pct>=TRAIL_ACT:
            if not trade.trail_active:
                trade.trail_active=True; trade.trail_peak=price
                self.log(f"TRAILING ativo {sym} pico:{price:.4f}","INFO")
            progress=pnl_pct/TRAIL_ACT
            step=TRAIL_STEP*min(progress,3.0)  # progressivo: ate 3x o step
            if trade.side=="long":
                if price>trade.trail_peak:
                    trade.trail_peak=price; new_sl=price*(1-step)
                    if new_sl>trade.sl:
                        trade.sl=new_sl
                        self.log(f"Trail {sym} SL:{new_sl:.4f} (+{pnl_pct*100:.2f}%)","INFO")
                if price<=trade.sl:
                    self.log(f"TRAILING STOP {sym}@{price:.4f}","WARN")
                    self._close(sym,trade,"trailing",price); return
            else:
                if price<trade.trail_peak or trade.trail_peak==0:
                    trade.trail_peak=price; new_sl=price*(1+step)
                    if new_sl<trade.sl:
                        trade.sl=new_sl
                        self.log(f"Trail {sym} SL:{new_sl:.4f} (+{pnl_pct*100:.2f}%)","INFO")
                if price>=trade.sl:
                    self.log(f"TRAILING STOP {sym}@{price:.4f}","WARN")
                    self._close(sym,trade,"trailing",price); return

        # SL e TP manuais (backup se OCO falhou)
        if trade.side=="long":
            if price<=trade.sl and not trade.trail_active:
                self.log(f"STOP LOSS {sym}@{price:.4f}","ERR")
                self._close(sym,trade,"stop_loss",price); return
            if price>=trade.tp:
                self.log(f"TAKE PROFIT {sym}@{price:.4f}","OK")
                self._close(sym,trade,"take_profit",price); return
        else:
            if price>=trade.sl and not trade.trail_active:
                self.log(f"STOP LOSS {sym}@{price:.4f}","ERR")
                self._close(sym,trade,"stop_loss",price); return
            if price<=trade.tp:
                self.log(f"TAKE PROFIT {sym}@{price:.4f}","OK")
                self._close(sym,trade,"take_profit",price); return

        # Timeout
        max_age=300 if trade.mode=="scalp" else 86400
        if trade.age()>max_age and pnl_pct<0:
            self.log(f"TIMEOUT {sym} ({trade.mode})","WARN")
            self._close(sym,trade,"timeout",price)

    def _close(self,sym,trade,reason,price):
        pnl_pct=trade.pnl_pct(price)
        pnl_usdt=pnl_pct*trade.entry*trade.qty*trade.leverage
        self.log(f"Fechando {sym} [{reason}] PnL:{pnl_usdt:+.4f}","WARN")
        r=self.bridge.close_position(sym,trade.side,trade.qty)
        if r.get("ok"): self.log(f"{sym} fechado","OK")
        else: self.log(f"FALHA ao fechar {sym} — VERIFIQUE MANUALMENTE!","ERR")
        self.metrics.record(pnl_usdt,symbol=sym,side=trade.side,
                             mode=trade.mode,reason=reason)
        if pnl_usdt<0: self.daily_loss+=abs(pnl_usdt)
        if sym in self.trades: del self.trades[sym]

    def status(self):
        bal=self.bridge.balance()
        return {"running":self.running,"mode":self.mode,"active":len(self.trades),
                "daily":self.daily_count,"balance":bal,"daily_loss":self.daily_loss,
                "win_rate":self.metrics.win_rate,"total_pnl":self.metrics.pnl,
                "max_dd":self.metrics.max_dd,"avg_rr":self.metrics.avg_rr,
                "trades":{s:{"side":t.side,"mode":t.mode,"entry":t.entry,
                              "tp":t.tp,"sl":t.sl,"trail":t.trail_active,
                              "be":t.breakeven,"age_min":round(t.age()/60,1),
                              "peak_pnl":round(t.peak_pnl*100,2)}
                           for s,t in self.trades.items()}}

_ENGINE:Optional[Engine]=None
def get_engine(): return _ENGINE
def start_engine(mode,symbols,cb):
    global _ENGINE
    if _ENGINE and _ENGINE.running: _ENGINE.stop(); time.sleep(1)
    _ENGINE=Engine(mode=mode,symbols=symbols,log_cb=cb)
    _ENGINE.start(); return _ENGINE
def stop_engine():
    global _ENGINE
    if _ENGINE: _ENGINE.stop(); _ENGINE=None

# =========================================================================
# GRAFICO DE CANDLES
# =========================================================================
# ── Formatador de preço adaptativo ───────────────────────────────────────────
def _fmt_p(p):
    if p<=0:       return ""
    if p>=1000:    return f"{p:,.2f}"
    if p>=1:       return f"{p:,.4f}"
    if p>=0.01:    return f"{p:.6f}"
    if p>=0.0001:  return f"{p:.8f}"
    return         f"{p:.10f}"

def draw_candles(ax_c,ax_v,raw_data,symbol,period,bid=0.0,ask=0.0):
    ax_c.clear(); ax_v.clear()

    if not raw_data or len(raw_data)<5:
        ax_c.text(0.5,0.5,"SEM DADOS\nVerifique bridge",ha="center",va="center",
                  color=C["text2"],fontsize=12,transform=ax_c.transAxes)
        ax_c.set_facecolor(C["bg2"]); ax_v.set_facecolor(C["bg2"]); return

    try:
        data=[]
        for row in raw_data[-80:]:
            if isinstance(row,dict):
                data.append((row["ts"]/1000,row["o"],row["h"],row["l"],row["c"],row["v"]))
            else:
                data.append((int(row[0])/1000,float(row[1]),float(row[2]),
                              float(row[3]),float(row[4]),float(row[5])))
        if not data: raise ValueError("empty")
    except Exception as e:
        ax_c.text(0.5,0.5,f"Erro:\n{e}",ha="center",va="center",
                  color=C["red"],fontsize=10,transform=ax_c.transAxes); return

    xs     = list(range(len(data)))
    opens  = [d[1] for d in data]
    highs  = [d[2] for d in data]
    lows   = [d[3] for d in data]
    closes = [d[4] for d in data]
    vols   = [d[5] for d in data]
    n      = len(data)
    w      = 0.6

    # ── CANDLES ───────────────────────────────────────────────────────────────
    avg_vol = sum(vols)/len(vols) if vols else 1
    for i,(x,o,h,l,c,v) in enumerate(zip(xs,opens,highs,lows,closes,vols)):
        up  = c >= o
        col = C["candle_up"] if up else C["candle_dn"]
        blo = min(o,c); bhi = max(o,c)
        bh  = max(bhi-blo,(h-l)*0.002)
        # Candle com volume alto: borda destacada
        edge = 0.6 if v > avg_vol*1.5 else 0
        ax_c.bar(x,bh,bottom=blo,width=w,color=col,alpha=0.88,linewidth=edge,edgecolor=col)
        ax_c.plot([x,x],[l,blo], color=col,linewidth=0.8,alpha=0.7)
        ax_c.plot([x,x],[bhi,h], color=col,linewidth=0.8,alpha=0.7)
        # Volume colorido com destaque em spike
        valpha = 0.65 if v > avg_vol*1.5 else 0.35
        ax_v.bar(x,v,width=w,color=col,alpha=valpha,linewidth=0)

    # ── EMAs ─────────────────────────────────────────────────────────────────
    def ema(vals,n):
        k,r=2/(n+1),[]
        for i,v in enumerate(vals): r.append(v if i==0 else v*k+r[-1]*(1-k))
        return r
    ema9  = ema(closes,9)
    ema21 = ema(closes,21)
    ema50 = ema(closes,50)
    ax_c.plot(xs,ema9, color=C["gold2"], linewidth=1.4,alpha=0.95,label="EMA9",  zorder=3)
    ax_c.plot(xs,ema21,color=C["purple"],linewidth=1.4,alpha=0.95,label="EMA21", zorder=3)
    ax_c.plot(xs,ema50,color=C["teal"],  linewidth=1.0,alpha=0.75,label="EMA50",
              linestyle="--",zorder=2)

    # ── CRUZAMENTOS DE EMA — pontos de entrada ────────────────────────────────
    for i in range(1,n):
        # Golden cross: EMA9 cruza acima EMA21
        if ema9[i-1]<=ema21[i-1] and ema9[i]>ema21[i]:
            ax_c.scatter(i,lows[i]*0.9995,marker="^",color=C["green"],
                         s=60,zorder=5,alpha=0.95)
            ax_c.annotate("BUY",(i,lows[i]*0.9992),
                          fontsize=6,color=C["green"],ha="center",va="top",
                          fontweight="bold")
        # Death cross: EMA9 cruza abaixo EMA21
        if ema9[i-1]>=ema21[i-1] and ema9[i]<ema21[i]:
            ax_c.scatter(i,highs[i]*1.0005,marker="v",color=C["red"],
                         s=60,zorder=5,alpha=0.95)
            ax_c.annotate("SELL",(i,highs[i]*1.001),
                          fontsize=6,color=C["red"],ha="center",va="bottom",
                          fontweight="bold")

    # ── BOLLINGER BANDS (±2σ) — contexto de volatilidade ─────────────────────
    if n >= 20:
        bb_mid = [sum(closes[max(0,i-19):i+1])/min(i+1,20) for i in range(n)]
        bb_std = []
        for i in range(n):
            sl2  = closes[max(0,i-19):i+1]
            m    = sum(sl2)/len(sl2)
            std  = (sum((x-m)**2 for x in sl2)/len(sl2))**0.5
            bb_std.append(std)
        bb_up = [bb_mid[i]+2*bb_std[i] for i in range(n)]
        bb_dn = [bb_mid[i]-2*bb_std[i] for i in range(n)]
        ax_c.plot(xs,bb_up,color=C["text2"],linewidth=0.7,alpha=0.4,linestyle=":")
        ax_c.plot(xs,bb_dn,color=C["text2"],linewidth=0.7,alpha=0.4,linestyle=":")
        ax_c.fill_between(xs,bb_dn,bb_up,alpha=0.04,color=C["text2"])

    # ── SPREAD NO GRÁFICO — banda bid/ask ao vivo ─────────────────────────────
    last_c = closes[-1]
    if bid>0 and ask>0 and abs(ask-bid)<last_c*0.02:
        # Banda verde translúcida entre bid e ask
        ax_c.axhspan(bid,ask,alpha=0.15,color=C["teal"],zorder=1)
        # Linhas bid e ask
        ax_c.axhline(bid,color=C["teal"],linewidth=0.8,linestyle="-",alpha=0.7)
        ax_c.axhline(ask,color=C["orange"],linewidth=0.8,linestyle="-",alpha=0.7)
        # Labels bid/ask no lado direito
        spread_pct = (ask-bid)/bid*100 if bid>0 else 0
        ax_c.text(n+0.3,bid, f" BID {_fmt_p(bid)}",
                  color=C["teal"],  fontsize=6.5,va="center",alpha=0.9)
        ax_c.text(n+0.3,ask, f" ASK {_fmt_p(ask)}  SPR {spread_pct:.3f}%",
                  color=C["orange"],fontsize=6.5,va="center",alpha=0.9)

    # ── POSIÇÃO ATIVA — entry, TP, SL com zona de risco/retorno ──────────────
    eng = get_engine()
    if eng and symbol in eng.trades:
        t = eng.trades[symbol]

        # Zona TP (verde translúcido)
        if t.side=="long":
            ax_c.axhspan(t.entry,t.tp,alpha=0.07,color=C["green"],zorder=1)
            ax_c.axhspan(t.sl,t.entry,alpha=0.07,color=C["red"],  zorder=1)
        else:
            ax_c.axhspan(t.tp,t.entry,alpha=0.07,color=C["green"],zorder=1)
            ax_c.axhspan(t.entry,t.sl,alpha=0.07,color=C["red"],  zorder=1)

        # Linhas horizontais
        ax_c.axhline(t.entry,color=C["blue"], linewidth=1.2,linestyle="-.", alpha=0.95,zorder=4)
        ax_c.axhline(t.tp,   color=C["green"],linewidth=1.0,linestyle="--", alpha=0.9, zorder=4)
        ax_c.axhline(t.sl,   color=C["red"],  linewidth=1.0,linestyle="--", alpha=0.9, zorder=4)

        # Labels com fundo colorido (estilo MetaTrader)
        def _tag(y, txt, col, side="right"):
            xpos = n-0.5 if side=="right" else 0.5
            ax_c.annotate(txt,(xpos,y),
                fontsize=7,color=C["bg"],fontweight="bold",va="center",ha="left",
                bbox=dict(boxstyle="round,pad=0.2",fc=col,ec=col,alpha=0.85),zorder=6)

        pnl_pct = (last_c-t.entry)/t.entry*100 if t.side=="long" else (t.entry-last_c)/t.entry*100
        pnl_col = C["green"] if pnl_pct>=0 else C["red"]

        _tag(t.tp,  f" TP  {_fmt_p(t.tp)} ",   C["green"])
        _tag(t.sl,  f" SL  {_fmt_p(t.sl)} ",   C["red"])
        _tag(t.entry,f" ENTRY {_fmt_p(t.entry)}  {pnl_pct:+.2f}% ", pnl_col)

        # Marcador de trailing stop ativo
        if t.trail_active:
            ax_c.text(1,t.sl,f" ~ TRAIL",color=C["orange"],fontsize=6,va="center",
                      fontweight="bold",alpha=0.9)

        # Ponto de entrada no candle correto (aproximado)
        entry_x = max(0, n-20)  # entrada recente
        ax_c.scatter(entry_x,t.entry,
                     marker="D",color=C["blue"],s=40,zorder=6,alpha=0.9)

    # ── PREÇO ATUAL ───────────────────────────────────────────────────────────
    ax_c.axhline(last_c,color=C["blue"],linewidth=0.9,linestyle="--",alpha=0.6)
    ax_c.text(n-0.5,last_c,f" {_fmt_p(last_c)} ◄",
              color=C["blue"],fontsize=8.5,va="center",fontweight="bold",zorder=5)

    # ── VOLUME — média como referência ────────────────────────────────────────
    ax_v.axhline(avg_vol,color=C["text2"],linewidth=0.6,linestyle="--",alpha=0.5)

    # ── LEGEND ───────────────────────────────────────────────────────────────
    ax_c.legend(loc="upper left",fontsize=7,framealpha=0.25,
                labelcolor=C["text"],facecolor=C["bg3"],
                ncol=3,borderpad=0.3,handlelength=1.5)

    # ── FORMATAÇÃO DOS EIXOS ─────────────────────────────────────────────────
    ax_c.set_facecolor(C["bg2"]); ax_v.set_facecolor(C["bg2"])
    ax_c.grid(True,alpha=0.25,color=C["grid"],linewidth=0.5)
    ax_v.grid(True,alpha=0.15,color=C["grid"],linewidth=0.5)
    pad = max((max(highs)-min(lows))*0.05,last_c*0.001)
    ax_c.set_xlim(-1,n+3)          # espaço extra para labels
    ax_v.set_xlim(-1,n+3)
    ax_c.set_ylim(min(lows)-pad, max(highs)+pad)

    # Título com variação
    chg = ((closes[-1]-opens[0])/opens[0])*100 if opens[0] else 0
    col_t = C["green"] if chg>=0 else C["red"]
    sign  = "▲" if chg>=0 else "▼"
    spr_txt = f"  •  SPR {(ask-bid)/bid*100:.3f}%" if bid>0 and ask>0 else ""
    ax_c.set_title(f"{symbol}  {period}   {sign} {abs(chg):.2f}%{spr_txt}",
                   color=col_t,fontsize=11,fontweight="bold",loc="left",pad=6)

    # Eixo X — timestamps
    step   = max(1,n//8)
    ticks  = xs[::step]
    labels = [_brt_str("%H:%M", data[i][0]) for i in ticks]
    ax_v.set_xticks(ticks); ax_v.set_xticklabels(labels,fontsize=7,color=C["text2"])
    ax_c.set_xticks([])

    # Eixo Y — preço à direita, formato adaptativo
    ax_c.yaxis.set_label_position("right"); ax_c.yaxis.tick_right()
    ax_v.yaxis.set_label_position("right"); ax_v.yaxis.tick_right()
    ax_c.tick_params(labelsize=8); ax_v.tick_params(labelsize=7)
    ax_c.yaxis.set_major_formatter(
        mticker.FuncFormatter(lambda val,_: _fmt_p(val) if val>0 else ""))

# =========================================================================
# INTERFACE GRAFICA
# =========================================================================
class TMIDASPro:
    def __init__(self):
        self.bridge=Bridge(); self.auto_active=False; self.bridge_proc=None
        self._log_queue=[]; self._log_lock=threading.Lock()
        self._build_window(); self._start_bg_threads()

    def _build_window(self):
        self.root=tk.Tk()
        self.cur_symbol=tk.StringVar(self.root,value="BTCUSDT")
        self.cur_period=tk.StringVar(self.root,value="5m")
        self.engine_mode=tk.StringVar(self.root,value="BOTH")
        self.root.title("MIDAS PRO  v4.0  |  Flow Intelligence System")
        self.root.geometry("1540x920"); self.root.minsize(1200,750)
        self.root.configure(bg=C["bg"])
        self.root.protocol("WM_DELETE_WINDOW",self._on_close)
        self._build_topbar(); self._build_body(); self._build_statusbar()

    def _btn(self,parent,text,cmd,accent=False,danger=False,small=False,**kw):
        sz=8 if small else 10
        fg=C["bg"] if accent else (C["red"] if danger else C["text"])
        bg=C["gold"] if accent else (C["bg2"] if danger else C["bg3"])
        b=tk.Button(parent,text=text,command=cmd,bg=bg,fg=fg,
                    activebackground=C["gold3"],activeforeground=C["text"],
                    font=("Courier New",sz,"bold"),relief="flat",bd=0,cursor="hand2",
                    padx=12 if not small else 8,pady=6 if not small else 4,**kw)
        b.bind("<Enter>",lambda e,b=b,ob=bg:b.config(bg=C["gold3"] if accent else C["border"]))
        b.bind("<Leave>",lambda e,b=b,ob=bg:b.config(bg=ob))
        return b

    def _build_topbar(self):
        tk.Frame(self.root,bg=C["gold2"],height=3).pack(fill="x",side="top")
        bar=tk.Frame(self.root,bg=C["bg2"],height=76)
        bar.pack(fill="x",side="top"); bar.pack_propagate(False)
        logo_loaded=False
        if _PIL_OK:
            try:
                ip=os.path.join(os.path.dirname(os.path.abspath(__file__)),"logo.jpg")
                if os.path.exists(ip):
                    img=Image.open(ip); lb=tk.Frame(bar,bg="#000000",width=72,height=72)
                    lb.pack(side="left",padx=(10,0),pady=2); lb.pack_propagate(False)
                    img=img.resize((68,68),Image.LANCZOS); self._logo_img=ImageTk.PhotoImage(img)
                    tk.Label(lb,image=self._logo_img,bg="#000000",bd=0).place(relx=0.5,rely=0.5,anchor="center")
                    logo_loaded=True
            except: pass
        if not logo_loaded:
            tk.Label(bar,text="◈",bg=C["bg2"],fg=C["gold2"],font=("Courier New",30,"bold")).pack(side="left",padx=14)
        tk.Frame(bar,bg=C["gold3"],width=2).pack(side="left",fill="y",padx=(10,14),pady=8)
        tf=tk.Frame(bar,bg=C["bg2"]); tf.pack(side="left",pady=0)
        tr=tk.Frame(tf,bg=C["bg2"]); tr.pack(anchor="w")
        tk.Label(tr,text="MIDAS",bg=C["bg2"],fg=C["gold2"],font=("Courier New",22,"bold")).pack(side="left")
        tk.Label(tr,text=" PRO",bg=C["bg2"],fg=C["text3"],font=("Courier New",22,"bold")).pack(side="left")
        tk.Label(tf,text="BITGET FUTURES  •  FLOW ENGINE v4  •  IMBALANCE  •  DELTA  •  ABSORCAO  •  KILL SWITCH",
                 bg=C["bg2"],fg=C["text2"],font=("Courier New",7)).pack(anchor="w")
        right=tk.Frame(bar,bg=C["bg2"]); right.pack(side="right",padx=16)
        self.lbl_bridge=tk.Label(right,text="BRIDGE OFF",bg=C["bg2"],fg=C["red"],font=("Courier New",9,"bold"))
        self.lbl_bridge.pack(side="left",padx=8)
        tk.Frame(right,bg=C["border2"],width=1).pack(side="left",fill="y",pady=12,padx=3)
        self.lbl_balance=tk.Label(right,text="$ ──────",bg=C["bg2"],fg=C["gold2"],font=("Courier New",15,"bold"))
        self.lbl_balance.pack(side="left",padx=8)
        tk.Frame(right,bg=C["border2"],width=1).pack(side="left",fill="y",pady=12,padx=3)
        self.lbl_motor_top=tk.Label(right,text="MOTOR OFF",bg=C["bg2"],fg=C["text2"],font=("Courier New",9,"bold"))
        self.lbl_motor_top.pack(side="left",padx=8)
        tk.Frame(right,bg=C["border2"],width=1).pack(side="left",fill="y",pady=12,padx=3)
        self.lbl_wr=tk.Label(right,text="WR:─",bg=C["bg2"],fg=C["text2"],font=("Courier New",9,"bold"))
        self.lbl_wr.pack(side="left",padx=8)
        tk.Frame(self.root,bg=C["gold3"],height=1).pack(fill="x",side="top")

    def _build_body(self):
        body=tk.Frame(self.root,bg=C["bg"]); body.pack(fill="both",expand=True,padx=8,pady=(4,0))
        left=tk.Frame(body,bg=C["bg"],width=400); left.pack(side="left",fill="y",padx=(0,6)); left.pack_propagate(False)
        right=tk.Frame(body,bg=C["bg"]); right.pack(side="left",fill="both",expand=True)
        self._build_controls(left)
        self._build_logs(left); self._build_chart(right)

    def _card_title(self,card,text):
        tk.Frame(card,bg=C["gold3"],height=1).pack(fill="x")
        h=tk.Frame(card,bg=C["bg2"]); h.pack(fill="x")
        tk.Label(h,text=f"  {text}",bg=C["bg2"],fg=C["teal"],font=("Courier New",9,"bold"),pady=7).pack(side="left")
        tk.Frame(card,bg=C["gold3"],height=1).pack(fill="x")

    # ── helper: mini separador dourado ─────────────────────────────────────────
    def _sep(self,parent,pady=4):
        tk.Frame(parent,bg=C["gold3"],height=1).pack(fill="x",pady=pady)

    def _build_controls(self,parent):
        """Painel esquerdo — fontes legíveis, layout claro"""

        F_TITLE = ("Courier New",9,"bold")   # títulos de seção
        F_LABEL = ("Courier New",9)          # labels normais
        F_VALUE = ("Courier New",11,"bold")  # valores KPI
        F_BTN   = ("Courier New",10,"bold")  # botões
        F_SMALL = ("Courier New",8)          # texto secundário

        # ══ BOTAO INICIAR ════════════════════════════════════════════════════
        launch_frame=tk.Frame(parent,bg=C["bg"]); launch_frame.pack(fill="x",pady=(0,6))
        self.btn_launch=tk.Button(launch_frame,
            text="▶  INICIAR SISTEMA",
            command=self._launch_all,
            bg=C["gold"],fg=C["bg"],
            activebackground=C["gold2"],activeforeground=C["bg"],
            font=("Courier New",12,"bold"),
            relief="flat",bd=0,cursor="hand2",pady=12)
        self.btn_launch.pack(fill="x")
        self.btn_launch.bind("<Enter>",lambda e:self.btn_launch.config(bg=C["gold2"]))
        self.btn_launch.bind("<Leave>",lambda e:self.btn_launch.config(bg=C["gold"]))

        # ── Botões de análise ────────────────────────────────────────────
        btn_row = tk.Frame(parent, bg=C["bg"]); btn_row.pack(fill="x", pady=(0,3))
        tk.Button(btn_row,
            text="📊 RELATÓRIO",
            command=self._open_relatorio,
            bg=C["bg3"], fg=C["teal"],
            font=("Courier New",9,"bold"),
            relief="flat", bd=0, cursor="hand2", pady=6
        ).pack(side="left", fill="x", expand=True, padx=(0,2))
        tk.Button(btn_row,
            text="📉 DRAWDOWN",
            command=self._open_drawdown,
            bg=C["bg3"], fg=C["orange"],
            font=("Courier New",9,"bold"),
            relief="flat", bd=0, cursor="hand2", pady=6
        ).pack(side="left", fill="x", expand=True, padx=(2,2))
        tk.Button(btn_row,
            text="💱 MESA OTC",
            command=self._open_mesa,
            bg=C["bg3"], fg=C["gold2"],
            font=("Courier New",9,"bold"),
            relief="flat", bd=0, cursor="hand2", pady=6
        ).pack(side="left", fill="x", expand=True, padx=(2,0))

        # ══ MOTOR ════════════════════════════════════════════════════════════
        mcard=tk.Frame(parent,bg=C["bg3"]); mcard.pack(fill="x",pady=(0,5))
        self._card_title(mcard,"◈ MOTOR AUTÔNOMO — FULL SCAN")
        mi=tk.Frame(mcard,bg=C["bg3"]); mi.pack(fill="x",padx=10,pady=8)

        # Modo SCALP / SWING / AMBOS
        mr=tk.Frame(mi,bg=C["bg3"]); mr.pack(fill="x",pady=(0,6))
        for mode,lbl,col in [("SCALP","SCALP",C["orange"]),
                               ("SWING","SWING",C["purple"]),
                               ("BOTH", "AMBOS",C["green"])]:
            rb=tk.Radiobutton(mr,text=lbl,variable=self.engine_mode,value=mode,
                              bg=C["bg3"],fg=col,selectcolor=C["bg2"],
                              activebackground=C["bg3"],activeforeground=col,
                              font=("Courier New",10,"bold"),indicatoron=0,
                              relief="flat",bd=0,cursor="hand2",padx=10,pady=5)
            rb.pack(side="left",padx=(0,3))

        # Pares
        self.var_symbols=tk.StringVar(self.root,value=f"TODOS — {len(SYMBOLS)} pares")
        tk.Entry(mi,textvariable=self.var_symbols,bg=C["bg2"],fg=C["teal"],
                 font=("Courier New",9),relief="flat",bd=3,
                 insertbackground=C["teal"],state="readonly").pack(fill="x",pady=(0,6))

        # Parâmetros em grid 2x2 — fonte legível
        pf=tk.Frame(mi,bg=C["bg3"]); pf.pack(fill="x",pady=(0,6))
        def _pr(lbl,val,r,c):
            tk.Label(pf,text=lbl,bg=C["bg3"],fg=C["text2"],
                     font=F_LABEL).grid(row=r,column=c*2,sticky="w",padx=(0,4),pady=3)
            v=tk.StringVar(value=val)
            tk.Entry(pf,textvariable=v,bg=C["bg2"],fg=C["gold"],
                     font=("Courier New",10),relief="flat",bd=2,width=6,
                     insertbackground=C["gold"]).grid(row=r,column=c*2+1,sticky="ew",padx=(0,8),pady=3)
            return v
        self.var_risk=_pr("Risco %","0.5",0,0); self.var_lev=_pr("Alavan.",  "3",0,1)
        self.var_min =_pr("Min USD","10",  1,0); self.var_maxdd=_pr("Max DD %","5",1,1)
        pf.columnconfigure(1,weight=1); pf.columnconfigure(3,weight=1)

        # Status do motor
        self.lbl_motor=tk.Label(mi,text="● INATIVO",bg=C["bg3"],
                                 fg=C["text2"],font=("Courier New",10,"bold"))
        self.lbl_motor.pack(anchor="w",pady=(4,4))

        # Botões LIGAR / DESLIGAR
        br=tk.Frame(mi,bg=C["bg3"]); br.pack(fill="x",pady=(0,2))
        self.btn_eng_start=self._btn(br,"⚡ LIGAR",self._start_engine,accent=True)
        self.btn_eng_start.pack(side="left",fill="x",expand=True,padx=(0,4))
        self.btn_eng_stop=self._btn(br,"■ DESLIGAR",self._stop_engine,danger=True)
        self.btn_eng_stop.pack(side="left",fill="x",expand=True)

        # Monitor + refresh + stop
        ql=tk.Frame(parent,bg=C["bg"]); ql.pack(fill="x",pady=(0,6))
        self.btn_auto=self._btn(ql,"⚡ MONITOR",self._toggle_auto)
        self.btn_auto.pack(side="left",fill="x",expand=True,padx=(0,3))
        self._btn(ql,"↻",self._refresh_balance).pack(side="left",padx=(0,3))
        self._btn(ql,"■ STOP",self._stop_all,danger=True).pack(side="left",fill="x",expand=True)

        # ══ DASHBOARD 24H ════════════════════════════════════════════════════
        dcard=tk.Frame(parent,bg=C["bg3"]); dcard.pack(fill="x",pady=(0,5))
        self._card_title(dcard,"◈ BALANÇO 24 HORAS")
        di=tk.Frame(dcard,bg=C["bg3"]); di.pack(fill="x",padx=10,pady=8)

        # KPIs — 3 caixas lado a lado
        krow=tk.Frame(di,bg=C["bg3"]); krow.pack(fill="x",pady=(0,6))
        def _kpi(parent,label,var_name):
            f=tk.Frame(parent,bg=C["bg2"]); f.pack(side="left",fill="x",expand=True,padx=2)
            tk.Label(f,text=label,bg=C["bg2"],fg=C["text2"],
                     font=F_SMALL).pack(anchor="w",padx=6,pady=(5,0))
            lbl=tk.Label(f,text="─",bg=C["bg2"],fg=C["gold2"],font=F_VALUE)
            lbl.pack(anchor="w",padx=6,pady=(0,5))
            setattr(self,var_name,lbl)

        _kpi(krow,"TRADES 24H","lbl_trades_24h")
        _kpi(krow,"WIN RATE",  "lbl_wr_24h")
        _kpi(krow,"PnL 24H",   "lbl_pnl_24h")

        # Fase de capital
        fase_row=tk.Frame(di,bg=C["bg2"]); fase_row.pack(fill="x",pady=(0,5))
        tk.Label(fase_row,text=" FASE:",bg=C["bg2"],fg=C["text2"],
                 font=F_LABEL).pack(side="left",padx=(6,0),pady=4)
        self.lbl_fase=tk.Label(fase_row,text="─",bg=C["bg2"],fg=C["gold2"],
                                font=("Courier New",9,"bold"))
        self.lbl_fase.pack(side="left",padx=4,pady=4)
        self.lbl_fase_risk=tk.Label(fase_row,text="",bg=C["bg2"],fg=C["teal"],
                                     font=F_SMALL)
        self.lbl_fase_risk.pack(side="right",padx=6,pady=4)

        # Barra wins/losses
        brow=tk.Frame(di,bg=C["bg3"]); brow.pack(fill="x",pady=(0,4))
        tk.Label(brow,text="W",bg=C["bg3"],fg=C["green"],
                 font=("Courier New",9,"bold")).pack(side="left",padx=(0,3))
        self.bar_frame=tk.Frame(brow,bg=C["bg2"],height=14)
        self.bar_frame.pack(side="left",fill="x",expand=True)
        tk.Label(brow,text="L",bg=C["bg3"],fg=C["red"],
                 font=("Courier New",9,"bold")).pack(side="left",padx=(3,0))
        self.bar_win =tk.Frame(self.bar_frame,bg=C["green"],height=14)
        self.bar_loss=tk.Frame(self.bar_frame,bg=C["red"],  height=14)

        # Wins / Losses / DD / R:R
        wlrow=tk.Frame(di,bg=C["bg3"]); wlrow.pack(fill="x",pady=(2,0))
        self.lbl_wins  =tk.Label(wlrow,text="Wins: ─",bg=C["bg3"],fg=C["green"],
                                  font=("Courier New",10,"bold"))
        self.lbl_wins.pack(side="left")
        self.lbl_losses=tk.Label(wlrow,text="Losses: ─",bg=C["bg3"],fg=C["red"],
                                  font=("Courier New",10,"bold"))
        self.lbl_losses.pack(side="right")

        m2=tk.Frame(di,bg=C["bg3"]); m2.pack(fill="x",pady=(3,0))
        self.lbl_dd=tk.Label(m2,text="MaxDD: ─",bg=C["bg3"],fg=C["text2"],font=("Courier New",9))
        self.lbl_dd.pack(side="left")
        self.lbl_rr=tk.Label(m2,text="R:R: ─",bg=C["bg3"],fg=C["text2"],font=("Courier New",9))
        self.lbl_rr.pack(side="right")

        # ══ POSIÇÕES ABERTAS ═════════════════════════════════════════════════
        pcard=tk.Frame(parent,bg=C["bg3"]); pcard.pack(fill="x",pady=(0,5))
        self._card_title(pcard,"POSIÇÕES ABERTAS")
        self.pos_frame=tk.Frame(pcard,bg=C["bg3"])
        self.pos_frame.pack(fill="x",padx=10,pady=(5,8))
        tk.Label(self.pos_frame,text="Sem posições abertas",
                 bg=C["bg3"],fg=C["text2"],font=F_LABEL).pack(pady=6)

        # ══ HISTÓRICO ════════════════════════════════════════════════════════
        hcard=tk.Frame(parent,bg=C["bg3"]); hcard.pack(fill="x",pady=(0,5))
        self._card_title(hcard,"HISTÓRICO — ÚLTIMAS OPERAÇÕES")
        self.hist_frame=tk.Frame(hcard,bg=C["bg3"])
        self.hist_frame.pack(fill="x",padx=10,pady=(5,8))
        tk.Label(self.hist_frame,text="Sem histórico ainda",
                 bg=C["bg3"],fg=C["text2"],font=F_LABEL).pack(pady=6)

    def _build_engine_panel(self,parent): pass  # integrado em _build_controls

    def _build_positions(self,parent): pass  # integrado em _build_controls

    def _build_logs(self,parent):
        card=tk.Frame(parent,bg=C["bg3"]); card.pack(fill="both",expand=True)
        self._card_title(card,"LOG DO SISTEMA")
        self.log_text=tk.Text(card,bg=C["bg"],fg=C["text2"],font=("Courier New",9),
                               relief="flat",bd=0,padx=8,pady=6,
                               insertbackground=C["gold"],selectbackground=C["border"],
                               wrap="word",state="disabled")
        self.log_text.pack(fill="both",expand=True,padx=2,pady=(0,2))
        self.log_text.tag_config("OK",  foreground=C["green"])
        self.log_text.tag_config("ERR", foreground=C["red"])
        self.log_text.tag_config("WARN",foreground=C["orange"])
        self.log_text.tag_config("INFO",foreground=C["blue"])
        self.log_text.tag_config("ACT", foreground=C["gold2"])

    def _build_chart(self,parent):
        """Coluna direita: barra superior + gráfico + scanner/boleta abaixo"""

        # ── Barra superior: par, período, ticker, spread ──────────────────────
        ctrl=tk.Frame(parent,bg=C["bg2"],height=40)
        ctrl.pack(fill="x"); ctrl.pack_propagate(False)

        tk.Label(ctrl,text="PAR:",bg=C["bg2"],fg=C["text2"],
                 font=("Courier New",9)).pack(side="left",padx=(10,3))

        # Filtro de grupo de criptos
        self._sym_group = tk.StringVar(self.root,value="Bluechips")
        grp_menu = tk.OptionMenu(ctrl, self._sym_group, *list(SYMBOL_GROUPS.keys()),
                                  command=self._on_group_change)
        grp_menu.config(bg=C["bg3"],fg=C["text2"],relief="flat",bd=0,
                        font=("Courier New",8),highlightthickness=0,
                        indicatoron=0,padx=5,pady=3)
        grp_menu["menu"].config(bg=C["bg3"],fg=C["text"],
                                activebackground=C["border"],font=("Courier New",8))
        grp_menu.pack(side="left",padx=(0,4))

        # Seletor do par filtrado
        self.cur_symbol=tk.StringVar(self.root,value="BTCUSDT")
        self._filtered_syms = list(SYMBOL_GROUPS["Bluechips"])
        self._sym_menu_btn = tk.OptionMenu(ctrl, self.cur_symbol,
                                            *self._filtered_syms,
                                            command=lambda _:self._refresh_chart())
        self._sym_menu_btn.config(bg=C["bg3"],fg=C["gold"],activebackground=C["border"],
                                   activeforeground=C["text"],relief="flat",bd=0,
                                   font=("Courier New",9,"bold"),highlightthickness=0,
                                   indicatoron=0,padx=8,pady=3)
        self._sym_menu_btn["menu"].config(bg=C["bg3"],fg=C["text"],
                                           activebackground=C["border"],font=("Courier New",9))
        self._sym_menu_btn.pack(side="left")

        tk.Label(ctrl,text="TF:",bg=C["bg2"],fg=C["text2"],
                 font=("Courier New",9)).pack(side="left",padx=(12,3))
        for p in ["1m","5m","15m","1h","4h"]:
            b=tk.Button(ctrl,text=p,bg=C["bg3"],fg=C["text2"],
                        activebackground=C["border"],activeforeground=C["text"],
                        font=("Courier New",8,"bold"),relief="flat",bd=0,
                        padx=7,pady=3,cursor="hand2",command=lambda p=p:self._set_period(p))
            b.pack(side="left",padx=1)
            if p=="5m": b.config(bg=C["gold"],fg=C["bg"])
            setattr(self,f"_pbtn_{p}",b)

        self._btn(ctrl,"↻",self._refresh_chart,small=True).pack(side="right",padx=8)
        self.lbl_spread=tk.Label(ctrl,text="SPREAD:─",bg=C["bg2"],fg=C["text2"],
                                  font=("Courier New",7))
        self.lbl_spread.pack(side="right",padx=6)
        self.lbl_ticker=tk.Label(ctrl,text="── ── ──",bg=C["bg2"],fg=C["blue"],
                                  font=("Courier New",10,"bold"))
        self.lbl_ticker.pack(side="right",padx=8)

        # ── Gráfico matplotlib (ocupa todo o espaço central) ─────────────────
        self.fig=Figure(figsize=(9,5),dpi=100,facecolor=C["bg2"])
        gs=gridspec.GridSpec(2,1,figure=self.fig,height_ratios=[4,1],hspace=0.04)
        self.ax_c=self.fig.add_subplot(gs[0])
        self.ax_v=self.fig.add_subplot(gs[1])
        self.ax_c.text(0.5,0.5,"Aguardando dados...",ha="center",va="center",
                       color=C["text2"],fontsize=14,transform=self.ax_c.transAxes)
        self.ax_c.set_facecolor(C["bg2"]); self.ax_v.set_facecolor(C["bg2"])
        self.canvas=FigureCanvasTkAgg(self.fig,master=parent)
        self.canvas.draw()
        self.canvas.get_tk_widget().pack(fill="both",expand=True,padx=4,pady=(2,0))

        # ── Painel inferior: SCANNER | BOLETA (com toggle) ────────────────────
        self._bottom_expanded = True
        self._bottom_panel = tk.Frame(parent,bg=C["bg2"])
        self._bottom_panel.pack(fill="x",padx=4,pady=(0,4))
        self._build_bottom_panel(self._bottom_panel)

    def _on_group_change(self, group):
        """Atualiza o seletor de par conforme o grupo escolhido"""
        syms = SYMBOL_GROUPS.get(group) or SYMBOLS
        self._filtered_syms = syms
        menu = self._sym_menu_btn["menu"]
        menu.delete(0,"end")
        for s in syms:
            menu.add_command(label=s,
                command=lambda v=s: (self.cur_symbol.set(v), self._refresh_chart()))
        if self.cur_symbol.get() not in syms:
            self.cur_symbol.set(syms[0])
        self._refresh_chart()

    def _build_bottom_panel(self, parent):
        """Painel inferior com duas abas: Scanner de Oportunidades | Boleta Manual"""

        # ── Header com toggle e abas ──────────────────────────────────────────
        hdr = tk.Frame(parent, bg=C["border2"], height=26)
        hdr.pack(fill="x"); hdr.pack_propagate(False)

        # Abas
        self._bottom_tab = tk.StringVar(value="scanner")
        for tab, label in [("scanner","🔍 SCANNER"), ("boleta","⚡ BOLETA"), ("stats","📊 STATS")]:
            t = tab
            lb = label
            b = tk.Button(hdr, text=lb,
                          command=lambda t=t: self._switch_bottom_tab(t),
                          bg=C["gold"] if tab=="scanner" else C["border2"],
                          fg=C["bg"]   if tab=="scanner" else C["text2"],
                          font=("Courier New",8,"bold"),
                          relief="flat", bd=0, cursor="hand2", padx=10, pady=4)
            b.pack(side="left")
            setattr(self, f"_tab_btn_{tab}", b)

        # Botão toggle minimizar/maximizar — canto direito
        self._toggle_bottom_btn = tk.Button(hdr,
            text="▼ RECOLHER",
            command=self._toggle_bottom,
            bg=C["border2"], fg=C["text2"],
            font=("Courier New",7,"bold"),
            relief="flat", bd=0, cursor="hand2", padx=8, pady=4)
        self._toggle_bottom_btn.pack(side="right")

        # ── Corpo do painel (altura fixa 180px) ───────────────────────────────
        self._bottom_body = tk.Frame(parent, bg=C["bg2"], height=180)
        self._bottom_body.pack(fill="x"); self._bottom_body.pack_propagate(False)

        # ── ABA: SCANNER ──────────────────────────────────────────────────────
        self._scanner_frame = tk.Frame(self._bottom_body, bg=C["bg2"])
        self._scanner_frame.pack(fill="both", expand=True)
        self._build_scanner_tab(self._scanner_frame)

        # ── ABA: BOLETA ───────────────────────────────────────────────────────
        self._boleta_frame = tk.Frame(self._bottom_body, bg=C["bg2"])
        self._stats_frame  = tk.Frame(self._bottom_body, bg=C["bg2"])
        # Não empacotados ainda — troca de aba faz isso

    def _refresh_stats_tab(self):
        """Renderiza painel de estatísticas completo"""
        for w in self._stats_frame.winfo_children(): w.destroy()

        eng = get_engine()
        m   = eng.metrics if eng else None
        hist = m.history if m else []

        # ── Sem dados ─────────────────────────────────────────────────────
        if not hist:
            tk.Label(self._stats_frame,
                     text="Nenhum trade registrado ainda.\nAguardando o bot operar para gerar estatísticas.",
                     bg=C["bg2"], fg=C["text2"],
                     font=("Courier New",9), justify="center").pack(expand=True)
            tk.Button(self._stats_frame, text="↻ ATUALIZAR",
                      command=self._refresh_stats_tab,
                      bg=C["gold3"], fg=C["gold2"],
                      font=("Courier New",8,"bold"),
                      relief="flat", bd=0, cursor="hand2",
                      padx=8, pady=3).pack(pady=8)
            return

        # ── Layout: 3 colunas ──────────────────────────────────────────────
        main = tk.Frame(self._stats_frame, bg=C["bg2"])
        main.pack(fill="both", expand=True, padx=6, pady=4)

        col1 = tk.Frame(main, bg=C["bg2"]); col1.pack(side="left", fill="both", expand=True, padx=(0,4))
        col2 = tk.Frame(main, bg=C["bg2"]); col2.pack(side="left", fill="both", expand=True, padx=(0,4))
        col3 = tk.Frame(main, bg=C["bg2"]); col3.pack(side="left", fill="both", expand=True)

        def _section(parent, title):
            tk.Label(parent, text=title, bg=C["bg2"], fg=C["gold2"],
                     font=("Courier New",7,"bold")).pack(anchor="w", pady=(4,1))
            tk.Frame(parent, bg=C["gold3"], height=1).pack(fill="x")

        def _stat(parent, label, value, col=None):
            row = tk.Frame(parent, bg=C["bg2"]); row.pack(fill="x", pady=1)
            tk.Label(row, text=label, bg=C["bg2"], fg=C["text2"],
                     font=("Courier New",7), width=16, anchor="w").pack(side="left")
            vc = col or C["text"]
            tk.Label(row, text=str(value), bg=C["bg2"], fg=vc,
                     font=("Courier New",8,"bold")).pack(side="left")

        # ── COLUNA 1: Métricas gerais ──────────────────────────────────────
        _section(col1, "◈ PERFORMANCE GERAL")
        total = len(hist)
        wins  = sum(1 for t in hist if t.won)
        wr    = wins/total*100
        pnl   = sum(t.pnl_usdt for t in hist)
        exp   = m.expectancy()
        pf    = m.profit_factor()
        best_s= m.best_streak()
        worst_s=m.worst_streak()

        wr_col = C["green"] if wr>=55 else (C["orange"] if wr>=45 else C["red"])
        pf_col = C["green"] if pf>=1.5 else (C["orange"] if pf>=1.0 else C["red"])
        pnl_col= C["green"] if pnl>=0 else C["red"]
        exp_col= C["green"] if exp>=0 else C["red"]

        _stat(col1, "Total trades:", total)
        _stat(col1, "Win rate:", f"{wr:.1f}%", wr_col)
        _stat(col1, "Wins / Losses:", f"{wins} / {total-wins}")
        _stat(col1, "PnL total:", f"{pnl:+.4f} U", pnl_col)
        _stat(col1, "Expectativa:", f"{exp:+.4f} U/trade", exp_col)
        _stat(col1, "Profit factor:", f"{pf:.2f}", pf_col)
        _stat(col1, "Max win streak:", best_s, C["green"])
        _stat(col1, "Max loss streak:", worst_s, C["red"])
        _stat(col1, "Max drawdown:", f"{m.max_dd*100:.1f}%",
              C["red"] if m.max_dd>0.05 else C["orange"])

        # Veredicto lucratividade
        if total >= 10:
            if wr >= 55 and pf >= 1.3:
                verdict = "✅ LUCRATIVO"; vc = C["green"]
            elif wr >= 50 and pf >= 1.0:
                verdict = "⚠️ NEUTRO"; vc = C["orange"]
            else:
                verdict = "❌ DEFICITÁRIO"; vc = C["red"]
            tk.Frame(col1, bg=C["border"], height=1).pack(fill="x", pady=3)
            tk.Label(col1, text=verdict, bg=C["bg2"], fg=vc,
                     font=("Courier New",9,"bold")).pack(anchor="w")
            needed = max(0, (55-wr)/100 * total) if wr < 55 else 0
            if needed > 0:
                tk.Label(col1, text=f"Precisa +{needed:.0f} wins p/ 55%",
                         bg=C["bg2"], fg=C["text2"],
                         font=("Courier New",7)).pack(anchor="w")
        else:
            tk.Label(col1, text=f"Aguardando {10-total} trades p/ veredicto",
                     bg=C["bg2"], fg=C["text2"],
                     font=("Courier New",7)).pack(anchor="w", pady=4)

        # ── COLUNA 2: Por símbolo ──────────────────────────────────────────
        _section(col2, "◈ TOP PARES")
        by_sym = m.by_symbol()
        shown  = 0
        for sym, d in by_sym.items():
            if shown >= 6: break
            wr_s = d["wr"]*100
            col_s = C["green"] if wr_s>=55 else (C["orange"] if wr_s>=45 else C["red"])
            pnl_s = C["green"] if d["pnl"]>=0 else C["red"]
            row = tk.Frame(col2, bg=C["bg2"]); row.pack(fill="x", pady=1)
            tk.Label(row, text=f"{sym:<14}", bg=C["bg2"], fg=C["text"],
                     font=("Courier New",7,"bold")).pack(side="left")
            tk.Label(row, text=f"WR:{wr_s:.0f}%", bg=C["bg2"], fg=col_s,
                     font=("Courier New",7,"bold")).pack(side="left", padx=2)
            pnl_txt = f"{d['pnl']:+.3f}U"
            tk.Label(row, text=pnl_txt, bg=C["bg2"], fg=pnl_s,
                     font=("Courier New",7)).pack(side="right")
            shown += 1

        # LONG vs SHORT
        _section(col2, "◈ LONG vs SHORT")
        by_side = m.by_side()
        for s, d in by_side.items():
            if d["total"] == 0: continue
            sc = C["green"] if s=="long" else C["red"]
            wr_s = d["wr"]*100
            wc = C["green"] if wr_s>=55 else (C["orange"] if wr_s>=45 else C["red"])
            row = tk.Frame(col2, bg=C["bg2"]); row.pack(fill="x", pady=1)
            tk.Label(row, text=s.upper(), bg=C["bg2"], fg=sc,
                     font=("Courier New",8,"bold"), width=6).pack(side="left")
            tk.Label(row, text=f"{d['total']} trades", bg=C["bg2"], fg=C["text2"],
                     font=("Courier New",7)).pack(side="left", padx=4)
            tk.Label(row, text=f"WR:{wr_s:.0f}%", bg=C["bg2"], fg=wc,
                     font=("Courier New",7,"bold")).pack(side="left")
            tk.Label(row, text=f"{d['pnl']:+.3f}U", bg=C["bg2"],
                     fg=C["green"] if d["pnl"]>=0 else C["red"],
                     font=("Courier New",7)).pack(side="right")

        # ── COLUNA 3: Por horário ──────────────────────────────────────────
        _section(col3, "◈ MELHOR HORÁRIO")
        best_h, worst_h = m.hourly_performance()
        by_hour = m.by_hour()

        # Mostrar horas com trades
        horas_ativas = [(h,d) for h,d in by_hour.items() if d["total"]>0]
        horas_ativas.sort(key=lambda x: x[1]["wr"], reverse=True)

        if horas_ativas:
            for h, d in horas_ativas[:6]:
                wr_h = d["wr"]*100
                hc = C["green"] if wr_h>=60 else (C["orange"] if wr_h>=45 else C["red"])
                row = tk.Frame(col3, bg=C["bg2"]); row.pack(fill="x", pady=1)
                tk.Label(row, text=f"{h:02d}:00", bg=C["bg2"], fg=C["text2"],
                         font=("Courier New",8,"bold"), width=6).pack(side="left")
                tk.Label(row, text=f"{d['total']}t", bg=C["bg2"], fg=C["text2"],
                         font=("Courier New",7), width=3).pack(side="left")
                tk.Label(row, text=f"WR:{wr_h:.0f}%", bg=C["bg2"], fg=hc,
                         font=("Courier New",7,"bold")).pack(side="left", padx=2)
                tk.Label(row, text=f"{d['pnl']:+.3f}U", bg=C["bg2"],
                         fg=C["green"] if d["pnl"]>=0 else C["red"],
                         font=("Courier New",7)).pack(side="right")
        else:
            tk.Label(col3, text="Aguardando trades...", bg=C["bg2"],
                     fg=C["text2"], font=("Courier New",7)).pack(anchor="w", pady=4)

        # Recomendação de horário
        if best_h and worst_h:
            bh_num, bh_data = best_h
            wh_num, wh_data = worst_h
            _section(col3, "◈ RECOMENDAÇÃO")
            tk.Label(col3,
                     text=f"✅ Melhor: {bh_num:02d}h  WR:{bh_data['wr']*100:.0f}%",
                     bg=C["bg2"], fg=C["green"],
                     font=("Courier New",7,"bold")).pack(anchor="w")
            tk.Label(col3,
                     text=f"❌ Evitar: {wh_num:02d}h  WR:{wh_data['wr']*100:.0f}%",
                     bg=C["bg2"], fg=C["red"],
                     font=("Courier New",7,"bold")).pack(anchor="w")

        # Botão atualizar
        tk.Button(self._stats_frame, text="↻ ATUALIZAR",
                  command=self._refresh_stats_tab,
                  bg=C["gold3"], fg=C["gold2"],
                  font=("Courier New",7,"bold"),
                  relief="flat", bd=0, cursor="hand2",
                  padx=6, pady=2).pack(side="right", padx=6, pady=2)

    def _switch_bottom_tab(self, tab):
        self._bottom_tab.set(tab)
        # Esconder todos
        for f in [self._scanner_frame, self._boleta_frame, self._stats_frame]:
            f.pack_forget()
        # Reset cores
        for t2 in ["scanner","boleta","stats"]:
            btn = getattr(self, f"_tab_btn_{t2}", None)
            if btn: btn.config(bg=C["border2"], fg=C["text2"])
        # Mostrar aba selecionada
        active_btn = getattr(self, f"_tab_btn_{tab}", None)
        if active_btn: active_btn.config(bg=C["gold"], fg=C["bg"])
        if tab == "scanner":
            self._scanner_frame.pack(fill="both", expand=True)
        elif tab == "boleta":
            self._build_boleta_tab(self._boleta_frame)
            self._boleta_frame.pack(fill="both", expand=True)
        elif tab == "stats":
            self._refresh_stats_tab()
            self._stats_frame.pack(fill="both", expand=True)

    def _toggle_bottom(self):
        if self._bottom_expanded:
            self._bottom_body.pack_forget()
            self._toggle_bottom_btn.config(text="▲ EXPANDIR")
            self._bottom_expanded = False
        else:
            self._bottom_body.pack(fill="x")
            self._toggle_bottom_btn.config(text="▼ RECOLHER")
            self._bottom_expanded = True

    # ── ABA SCANNER ───────────────────────────────────────────────────────────
    def _build_scanner_tab(self, parent):
        """Scanner de oportunidades ativo — varre todos os pares em tempo real"""
        top = tk.Frame(parent, bg=C["bg2"]); top.pack(fill="x", padx=8, pady=(6,4))

        tk.Label(top, text="SCANNER DE OPORTUNIDADES", bg=C["bg2"],
                 fg=C["gold2"], font=("Courier New",8,"bold")).pack(side="left")

        self.lbl_scan_status = tk.Label(top, text="● INATIVO",
                                         bg=C["bg2"], fg=C["text2"],
                                         font=("Courier New",8,"bold"))
        self.lbl_scan_status.pack(side="left", padx=10)

        # Controles do scanner
        ctrl = tk.Frame(top, bg=C["bg2"]); ctrl.pack(side="right")
        self._scan_running = False

        self.btn_scan_start = tk.Button(ctrl, text="▶ INICIAR SCAN",
            command=self._toggle_scanner,
            bg=C["teal"], fg=C["bg"],
            font=("Courier New",8,"bold"),
            relief="flat", bd=0, cursor="hand2", padx=8, pady=3)
        self.btn_scan_start.pack(side="left", padx=(0,4))

        # Filtro de timeframe
        tk.Label(ctrl, text="TF:", bg=C["bg2"], fg=C["text2"],
                 font=("Courier New",8)).pack(side="left")
        self._scan_tf = tk.StringVar(value="5m")
        for tf in ["1m","5m","15m","1h"]:
            b=tk.Radiobutton(ctrl, text=tf, variable=self._scan_tf, value=tf,
                              bg=C["bg2"], fg=C["text2"],
                              selectcolor=C["bg3"], activebackground=C["bg2"],
                              font=("Courier New",7), indicatoron=0,
                              relief="flat", bd=0, padx=4, pady=2, cursor="hand2")
            b.pack(side="left", padx=1)

        # Tabela de resultados
        tbl_frame = tk.Frame(parent, bg=C["bg2"]); tbl_frame.pack(fill="both", expand=True, padx=8, pady=(0,6))

        # Cabeçalho da tabela
        cols = [("PAR",100),("SINAL",60),("RSI",50),("ADX",50),
                ("SCORE",60),("R:R",50),("SPREAD",70),("AÇÃO",70)]
        hdr_row = tk.Frame(tbl_frame, bg=C["border"])
        hdr_row.pack(fill="x")
        for col, w in cols:
            tk.Label(hdr_row, text=col, bg=C["border"], fg=C["text2"],
                     font=("Courier New",7,"bold"), width=w//7,
                     anchor="w").pack(side="left", padx=2)

        # Scroll para resultados
        self._scan_canvas = tk.Canvas(tbl_frame, bg=C["bg2"],
                                       height=110, highlightthickness=0)
        sb = tk.Scrollbar(tbl_frame, orient="vertical",
                          command=self._scan_canvas.yview,
                          bg=C["bg2"], width=8)
        self._scan_canvas.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y")
        self._scan_canvas.pack(side="left", fill="both", expand=True)
        self._scan_inner = tk.Frame(self._scan_canvas, bg=C["bg2"])
        self._scan_canvas.create_window((0,0), window=self._scan_inner, anchor="nw")
        self._scan_inner.bind("<Configure>",
            lambda e: self._scan_canvas.configure(
                scrollregion=self._scan_canvas.bbox("all")))

        self._scan_results = []  # lista de dict com resultados

    def _toggle_scanner(self):
        if self._scan_running:
            self._scan_running = False
            self.btn_scan_start.config(text="▶ INICIAR SCAN", bg=C["teal"])
            self.lbl_scan_status.config(text="● PARADO", fg=C["text2"])
        else:
            self._scan_running = True
            self.btn_scan_start.config(text="■ PARAR SCAN", bg=C["orange"])
            self.lbl_scan_status.config(text="● VARRENDO...", fg=C["green"])
            threading.Thread(target=self._scanner_loop, daemon=True).start()

    def _scanner_loop(self):
        """Loop principal do scanner — varre todos os pares do grupo ativo"""
        while self._scan_running:
            group = self._sym_group.get()
            syms  = SYMBOL_GROUPS.get(group) or SYMBOLS
            tf    = self._scan_tf.get()
            results = []
            for sym in syms:
                if not self._scan_running: break
                try:
                    result = self._scan_symbol(sym, tf)
                    if result:
                        results.append(result)
                except: pass
                time.sleep(0.3)  # throttle
            # Ordenar por score
            results.sort(key=lambda x: x["score"], reverse=True)
            self._scan_results = results
            self.root.after(0, lambda r=results: self._render_scan_results(r))
            if self._scan_running:
                self.lbl_scan_status.config(
                    text=f"● {len(results)} sinais | {_brt_str('%H:%M:%S')} BRT")
                time.sleep(10)

    def _scan_symbol(self, sym, tf):
        """Analisa um par e retorna dict com os indicadores se houver sinal"""
        candles = self.bridge.candles(sym, tf, 100)
        if len(candles) < 30: return None

        cl = [c["c"] for c in candles] if isinstance(candles[0],dict) else [float(r[4]) for r in candles]
        if not cl: return None

        # Indicadores rápidos
        def ema(v,n):
            k,r=2/(n+1),[]
            for i,x in enumerate(v): r.append(x if i==0 else x*k+r[-1]*(1-k))
            return r
        def rsi(v,n=14):
            if len(v)<n+2: return 50
            g,l=[],[]
            for i in range(1,len(v)): d=v[i]-v[i-1]; g.append(max(d,0)); l.append(max(-d,0))
            ag=sum(g[:n])/n; al=sum(l[:n])/n
            for i in range(n,len(g)): ag=(ag*(n-1)+g[i])/n; al=(al*(n-1)+l[i])/n
            return 100 if al==0 else 100-(100/(1+ag/al))

        ef=ema(cl,9); es=ema(cl,21)
        rsi_v=rsi(cl)
        trend_up=ef[-1]>es[-1]; trend_dn=ef[-1]<es[-1]
        cross_up=ef[-2]<=es[-2] and ef[-1]>es[-1]
        cross_dn=ef[-2]>=es[-2] and ef[-1]<es[-1]

        # Score de sinal LONG
        long_score = sum([trend_up, rsi_v<35, cross_up])
        # Score de sinal SHORT
        short_score = sum([trend_dn, rsi_v>65, cross_dn])

        best = max(long_score, short_score)
        if best < 1: return None

        direction = "LONG" if long_score>=short_score else "SHORT"

        # Ticker para spread
        ticker = self.bridge.ticker(sym)
        bid=float(ticker.get("bid","0") or 0)
        ask=float(ticker.get("ask","0") or 0)
        spread = (ask-bid)/(ask+bid)*2*100 if (ask+bid)>0 else 0

        # ADX simplificado — usa desvio de tendência
        adx_approx = abs(ef[-1]-es[-1])/es[-1]*1000 if es[-1] else 0

        # R:R estimado
        rr = 2.0 if best>=2 else 1.5 if best>=1 else 0

        return {
            "sym":sym, "direction":direction,
            "rsi":round(rsi_v,1), "adx":round(adx_approx,1),
            "score":best, "rr":rr,
            "spread":round(spread,3),
            "price":round(cl[-1],4),
        }

    def _render_scan_results(self, results):
        """Renderiza resultados do scanner na tabela"""
        for w in self._scan_inner.winfo_children(): w.destroy()
        if not results:
            tk.Label(self._scan_inner, text="Nenhum sinal encontrado no momento",
                     bg=C["bg2"], fg=C["text2"],
                     font=("Courier New",8)).pack(pady=8)
            return
        for res in results[:15]:  # máx 15 linhas
            d     = res["direction"]
            col   = C["green"] if d=="LONG" else C["red"]
            score = res["score"]
            star  = "●●●" if score>=3 else ("●●" if score>=2 else "●")

            row = tk.Frame(self._scan_inner, bg=C["bg2"],
                           cursor="hand2")
            row.pack(fill="x", pady=1)
            row.bind("<Button-1>", lambda e, s=res["sym"]:
                (self.cur_symbol.set(s), self._refresh_chart()))

            tk.Frame(row, bg=col, width=3).pack(side="left", fill="y")
            tk.Label(row, text=f" {res['sym']:<14}", bg=C["bg2"],
                     fg=C["text"], font=("Courier New",9,"bold"), width=14).pack(side="left")
            tk.Label(row, text=f"{d:<6}", bg=C["bg2"],
                     fg=col, font=("Courier New",8,"bold"), width=6).pack(side="left")
            tk.Label(row, text=f"{res['rsi']:>5}", bg=C["bg2"],
                     fg=C["text2"], font=("Courier New",8), width=5).pack(side="left")
            tk.Label(row, text=f"{res['adx']:>5}", bg=C["bg2"],
                     fg=C["text2"], font=("Courier New",8), width=5).pack(side="left")
            tk.Label(row, text=f"{star:<4}", bg=C["bg2"],
                     fg=col, font=("Courier New",9,"bold"), width=4).pack(side="left")
            tk.Label(row, text=f"{res['rr']:>4}", bg=C["bg2"],
                     fg=C["text2"], font=("Courier New",8), width=4).pack(side="left")
            # Botão "VER" — carrega o par no gráfico e muda para boleta
            tk.Button(row, text="VER",
                      command=lambda s=res["sym"]: (
                          self.cur_symbol.set(s),
                          self._refresh_chart(),
                          self._switch_bottom_tab("boleta")),
                      bg=C["gold3"], fg=C["gold2"],
                      font=("Courier New",7,"bold"),
                      relief="flat", bd=0, cursor="hand2",
                      padx=4, pady=1).pack(side="right", padx=4)

    # ── ABA BOLETA ────────────────────────────────────────────────────────────
    def _build_boleta_tab(self, parent):
        """Boleta manual — versão profissional com validações completas"""
        if parent.winfo_children(): return

        self._bol_direction  = "buy"
        self._bol_enviando   = False   # proteção contra duplo clique

        main = tk.Frame(parent, bg=C["bg2"])
        main.pack(fill="both", expand=True, padx=6, pady=4)

        # ── COLUNA ESQUERDA: status + preço + notional ────────────────────
        left = tk.Frame(main, bg=C["bg2"])
        left.pack(side="left", fill="y", padx=(0,10))

        # Par
        sym_row = tk.Frame(left, bg=C["bg2"]); sym_row.pack(anchor="w")
        tk.Label(sym_row, text="PAR:", bg=C["bg2"], fg=C["text2"],
                 font=("Courier New",9)).pack(side="left")
        self.bol_sym = tk.Label(sym_row, text=self.cur_symbol.get(),
                                bg=C["bg2"], fg=C["gold2"],
                                font=("Courier New",12,"bold"))
        self.bol_sym.pack(side="left", padx=4)

        # Limpar status ao trocar par
        def _on_sym_change(*a):
            if hasattr(self,"bol_sym"):
                self.bol_sym.config(text=self.cur_symbol.get())
            if hasattr(self,"bol_status"):
                self.bol_status.config(text="Pronto", fg=C["text2"])
            if hasattr(self,"bol_entry"):
                self._bol_fill_price()
        self.cur_symbol.trace_add("write", _on_sym_change)

        # Preço ao vivo — grande e legível
        self.bol_price = tk.Label(left, text="──────",
                                  bg=C["bg2"], fg=C["blue"],
                                  font=("Courier New",15,"bold"))
        self.bol_price.pack(anchor="w", pady=(3,0))

        # Notional + margem
        self.bol_notional = tk.Label(left, text="Notional: ─",
                                     bg=C["bg2"], fg=C["text2"],
                                     font=("Courier New",8))
        self.bol_notional.pack(anchor="w", pady=(2,0))

        # Indicador de direção — destaque visual
        self._bol_dir_lbl = tk.Label(left, text="● LONG",
                                      bg=C["green"], fg=C["bg"],
                                      font=("Courier New",10,"bold"),
                                      padx=8, pady=3)
        self._bol_dir_lbl.pack(anchor="w", pady=(6,4), fill="x")

        # Status com histórico do último resultado
        self.bol_status = tk.Label(left, text="Pronto",
                                   bg=C["bg2"], fg=C["text2"],
                                   font=("Courier New",8,"bold"),
                                   wraplength=160, justify="left")
        self.bol_status.pack(anchor="w", pady=(4,0))

        # ── COLUNA CENTRAL: campos de entrada ────────────────────────────
        mid = tk.Frame(main, bg=C["bg2"])
        mid.pack(side="left", fill="y", padx=(0,8))

        def fld(lbl, val, row, fg=C["text"]):
            fr = tk.Frame(mid, bg=C["bg2"]); fr.pack(fill="x", pady=2)
            tk.Label(fr, text=f"{lbl:<8}", bg=C["bg2"], fg=C["text2"],
                     font=("Courier New",9), width=8, anchor="w").pack(side="left")
            v = tk.StringVar(value=val)
            e = tk.Entry(fr, textvariable=v, bg=C["bg3"], fg=fg,
                         font=("Courier New",11,"bold"), relief="flat", bd=3,
                         insertbackground=fg, width=12)
            e.pack(side="left", padx=(4,0))
            return v

        self.bol_qty   = fld("Qtd",     "0.001", 0)
        self.bol_entry = fld("Entrada", "0.0",   1, C["gold"])
        self.bol_tp    = fld("TP",      "0.0",   2, C["green"])
        self.bol_sl    = fld("SL",      "0.0",   3, C["red"])
        self.bol_lev   = fld("Alav x",  "3",     4, C["orange"])

        # Atualizar notional ao mudar qty ou entry
        for v in (self.bol_qty, self.bol_entry):
            v.trace_add("write", lambda *a: self._bol_update_notional())

        # ── COLUNA AUTO TP/SL ─────────────────────────────────────────────
        auto = tk.Frame(main, bg=C["bg2"])
        auto.pack(side="left", fill="y", padx=(0,8))

        tk.Label(auto, text="Auto", bg=C["bg2"], fg=C["text2"],
                 font=("Courier New",8,"bold")).pack(pady=(0,4))

        def _auto_field(label, var_val, fg):
            tk.Label(auto, text=label, bg=C["bg2"], fg=fg,
                     font=("Courier New",8,"bold")).pack()
            v = tk.StringVar(value=var_val)
            tk.Entry(auto, textvariable=v, bg=C["bg3"], fg=fg,
                     font=("Courier New",10,"bold"), relief="flat", bd=2,
                     width=5, insertbackground=fg).pack(pady=(0,4))
            return v

        self.bol_tp_pct = _auto_field("TP %", "0.6", C["green"])
        self.bol_sl_pct = _auto_field("SL %", "0.3", C["red"])

        tk.Button(auto, text="CALC",
                  command=lambda: self._bol_calc_tpsl(self._bol_direction),
                  bg=C["gold3"], fg=C["gold2"],
                  font=("Courier New",9,"bold"), relief="flat",
                  bd=0, cursor="hand2", pady=3).pack(fill="x", pady=(0,3))

        tk.Button(auto, text="↻ PREÇO",
                  command=self._bol_fill_price,
                  bg=C["bg3"], fg=C["teal"],
                  font=("Courier New",8,"bold"), relief="flat",
                  bd=0, cursor="hand2", pady=3).pack(fill="x")

        # R:R calculado ao vivo
        self.lbl_bol_rr = tk.Label(auto, text="R:R ─",
                                    bg=C["bg2"], fg=C["text2"],
                                    font=("Courier New",8,"bold"))
        self.lbl_bol_rr.pack(pady=(6,0))

        for v in (self.bol_entry, self.bol_tp, self.bol_sl):
            v.trace_add("write", lambda *a: self._bol_update_rr())

        # ── COLUNA DIREITA: botões de ação ────────────────────────────────
        bf = tk.Frame(main, bg=C["bg2"])
        bf.pack(side="left", fill="y")

        def _select_dir(direction):
            self._bol_direction = direction
            if direction == "buy":
                self._bol_dir_lbl.config(text="● LONG",  bg=C["green"], fg=C["bg"])
                self.btn_buy.config( bg=C["green"], fg=C["bg"],   relief="sunken")
                self.btn_sell.config(bg=C["bg3"],   fg=C["text2"],relief="flat")
            else:
                self._bol_dir_lbl.config(text="● SHORT", bg=C["red"],   fg=C["bg"])
                self.btn_sell.config(bg=C["red"],   fg=C["bg"],   relief="sunken")
                self.btn_buy.config( bg=C["bg3"],   fg=C["text2"],relief="flat")
            self._bol_calc_tpsl(direction)

        self.btn_buy = tk.Button(bf,
            text="▲ LONG",
            command=lambda: _select_dir("buy"),
            bg=C["green"], fg=C["bg"],
            activebackground="#00FF8C", activeforeground=C["bg"],
            font=("Courier New",10,"bold"),
            relief="sunken", bd=0, cursor="hand2", width=8, pady=8)
        self.btn_buy.pack(pady=(0,4))

        self.btn_sell = tk.Button(bf,
            text="▼ SHORT",
            command=lambda: _select_dir("sell"),
            bg=C["bg3"], fg=C["text2"],
            activebackground="#FF6B6B", activeforeground=C["bg"],
            font=("Courier New",10,"bold"),
            relief="flat", bd=0, cursor="hand2", width=8, pady=8)
        self.btn_sell.pack(pady=(0,6))

        # Separador
        tk.Frame(bf, bg=C["border2"], height=1).pack(fill="x", pady=(0,6))

        self.btn_enviar = tk.Button(bf,
            text="⚡ ENVIAR",
            command=lambda: self._bol_execute(self._bol_direction),
            bg=C["gold"], fg=C["bg"],
            activebackground=C["gold2"], activeforeground=C["bg"],
            font=("Courier New",11,"bold"),
            relief="flat", bd=0, cursor="hand2", width=8, pady=10)
        self.btn_enviar.pack(pady=(0,4))

        tk.Button(bf,
            text="■ FECHAR",
            command=self._bol_close_position,
            bg=C["bg3"], fg=C["orange"],
            font=("Courier New",9,"bold"),
            relief="flat", bd=0, cursor="hand2", width=8, pady=6).pack()

        # Iniciar preço ao vivo
        self._bol_update_price()


        # ── BOLETA — LÓGICA ───────────────────────────────────────────────────────
    def _bol_update_price(self):
        def _do():
            sym = self.cur_symbol.get()
            t = self.bridge.ticker(sym)
            if t and hasattr(self, "bol_price"):
                price = float(t.get("last","0") or 0)
                if price > 0:
                    # Precisao adaptativa por magnitude
                    if price >= 100:      disp = f"{price:,.2f}"
                    elif price >= 1:      disp = f"{price:,.4f}"
                    elif price >= 0.01:   disp = f"{price:.6f}"
                    elif price >= 0.0001: disp = f"{price:.8f}"
                    else:                 disp = f"{price:.10f}"

                    # Calcular qty minima sugerida para 12 USDT de notional
                    raw_qty = 12.0 / price
                    if price >= 1000:   qty_min = round(raw_qty, 5)
                    elif price >= 100:  qty_min = round(raw_qty, 4)
                    elif price >= 10:   qty_min = round(raw_qty, 3)
                    elif price >= 1:    qty_min = round(raw_qty, 2)
                    elif price >= 0.01: qty_min = round(raw_qty, 1)
                    else:               qty_min = int(raw_qty) + 1

                    # Verificar se qty atual gera notional suficiente
                    try:
                        qty_atual = float(self.bol_qty.get() if hasattr(self,"bol_qty") else 0)
                        notional_atual = qty_atual * price
                        qty_insuf = notional_atual < 9.0  # abaixo de 9 USDT
                    except:
                        qty_insuf = True

                    entry_empty = hasattr(self,"bol_entry") and self.bol_entry.get() in ("0.0","0","")

                    self.root.after(0, lambda d=disp, p=price, e=entry_empty,
                                           q=str(qty_min), qi=qty_insuf: (
                        self.bol_price.config(text=d.replace(",",""))
                        if hasattr(self,"bol_price") else None,
                        self.bol_entry.set(d.replace(",",""))
                        if e and hasattr(self,"bol_entry") else None,
                        self.bol_qty.set(q)
                        if (e or qi) and hasattr(self,"bol_qty") else None,
                        self._bol_calc_tpsl() if e or qi else None
                    ))
        threading.Thread(target=_do, daemon=True).start()
        self.root.after(3000, self._bol_update_price)

    def _bol_fill_price(self):
        def _do():
            t = self.bridge.ticker(self.cur_symbol.get())
            if t:
                p = float(t.get("last","0") or 0)
                if p > 0:
                    # Precisao adaptativa por preco
                    if p >= 100:      fmt = f"{p:.2f}"
                    elif p >= 1:      fmt = f"{p:.4f}"
                    elif p >= 0.01:   fmt = f"{p:.6f}"
                    elif p >= 0.0001: fmt = f"{p:.8f}"
                    else:             fmt = f"{p:.10f}"

                    # Qty minima para atingir 10 USDT de notional
                    # com precisao adaptativa por faixa de preco
                    min_notional = 12.0  # 20% acima do minimo para segurança
                    raw_qty = min_notional / p
                    if p >= 1000:   qty = round(raw_qty, 5)   # BTC: 0.00015
                    elif p >= 100:  qty = round(raw_qty, 4)   # ETH: 0.0054
                    elif p >= 10:   qty = round(raw_qty, 3)   # SOL: 0.462
                    elif p >= 1:    qty = round(raw_qty, 2)   # altcoins
                    elif p >= 0.01: qty = round(raw_qty, 1)   # low-caps
                    else:           qty = int(raw_qty) + 1    # memecoins: inteiro

                    # Garantir notional >= 10
                    if qty * p < 10:
                        if p >= 0.01: qty = round(qty * 1.1, max(2, len(str(qty).split(".")[-1])))
                        else:         qty = int(10/p) + 1

                    qty_str = str(qty)
                    self.root.after(0, lambda f=fmt, q=qty_str: (
                        self.bol_entry.set(f),
                        self.bol_qty.set(q),
                        self._bol_calc_tpsl(getattr(self,"_bol_direction","buy"))))
        threading.Thread(target=_do, daemon=True).start()

    def _bol_calc_tpsl(self, direction=None):
        """Calcula TP e SL respeitando a direção (LONG ou SHORT)"""
        try:
            entry = float(self.bol_entry.get())
            tp_p  = float(self.bol_tp_pct.get())/100
            sl_p  = float(self.bol_sl_pct.get())/100
            if entry <= 0: return
            # Direção atual
            d = direction or getattr(self, "_bol_direction", "buy")
            # Precisao adaptativa
            if entry >= 100:      fmt = "{:.2f}"
            elif entry >= 1:      fmt = "{:.4f}"
            elif entry >= 0.01:   fmt = "{:.6f}"
            elif entry >= 0.0001: fmt = "{:.8f}"
            else:                 fmt = "{:.10f}"
            if d == "buy":   # LONG: TP acima, SL abaixo
                self.bol_tp.set(fmt.format(entry*(1+tp_p)))
                self.bol_sl.set(fmt.format(entry*(1-sl_p)))
            else:            # SHORT: TP abaixo, SL acima
                self.bol_tp.set(fmt.format(entry*(1-tp_p)))
                self.bol_sl.set(fmt.format(entry*(1+sl_p)))
            self._bol_update_notional()
        except: pass

    def _bol_update_rr(self):
        """Atualiza indicador de R:R ao vivo"""
        try:
            entry = float(self.bol_entry.get())
            tp    = float(self.bol_tp.get())
            sl    = float(self.bol_sl.get())
            if entry > 0 and tp > 0 and sl > 0 and abs(entry - sl) > 0:
                rr = abs(tp - entry) / abs(entry - sl)
                col = C["green"] if rr >= 1.5 else (C["orange"] if rr >= 1.0 else C["red"])
                if hasattr(self, "lbl_bol_rr"):
                    self.lbl_bol_rr.config(text=f"R:R {rr:.1f}", fg=col)
        except: pass

    def _bol_update_notional(self):

        try:
            qty   = float(self.bol_qty.get())
            entry = float(self.bol_entry.get())
            lev   = float(self.bol_lev.get())
            n = qty*entry; m = n/lev if lev else n
            if hasattr(self,"bol_notional"):
                # Sugerir qty minimo se notional < 10
                aviso = " ⚠️ min 10U" if n < 10 and n > 0 else ""
                self.bol_notional.config(
                    text=f"Notional:{n:.2f}U  Margem:{m:.2f}U{aviso}",
                    fg=C["red"] if n < 10 and n > 0 else C["text2"])
        except: pass

    def _bol_execute(self, side):
        """Executa ordem manual com validações completas"""
        # Proteção contra duplo clique
        if self._bol_enviando:
            return
        self._bol_enviando = True

        if not self.bridge.health():
            self.bol_status.config(text="❌ Bridge offline", fg=C["red"])
            self._bol_enviando = False; return

        try:
            sym   = self.cur_symbol.get()
            qty   = float(self.bol_qty.get())
            entry = float(self.bol_entry.get())
            tp    = float(self.bol_tp.get())
            sl    = float(self.bol_sl.get())
            lev   = int(float(self.bol_lev.get()))
        except Exception as e:
            self.bol_status.config(text=f"❌ Campos inválidos: {e}", fg=C["red"])
            self._bol_enviando = False; return

        # Validações
        if qty <= 0:
            self.bol_status.config(text="❌ Qtd inválida", fg=C["red"])
            self._bol_enviando = False; return
        if entry <= 0:
            self.bol_status.config(text="❌ Entrada inválida", fg=C["red"])
            self._bol_enviando = False; return
        if qty * entry < 10:
            self.bol_status.config(text=f"❌ Mínimo 10 USDT (atual: {qty*entry:.2f})", fg=C["red"])
            self._bol_enviando = False; return
        if tp <= 0 or sl <= 0:
            self.bol_status.config(text="❌ TP e SL obrigatórios", fg=C["red"])
            self._bol_enviando = False; return

        tol = entry * 0.0001
        if side == "buy" and (tp <= entry + tol or sl >= entry - tol):
            self.bol_status.config(text="❌ LONG: TP > Entrada > SL", fg=C["red"])
            self._bol_enviando = False; return
        if side == "sell" and (tp >= entry - tol or sl <= entry + tol):
            self.bol_status.config(text="❌ SHORT: TP < Entrada < SL", fg=C["red"])
            self._bol_enviando = False; return

        pos_side = "long" if side == "buy" else "short"

        # UI feedback
        self.bol_status.config(text="⏳ Enviando...", fg=C["yellow"])
        self.btn_enviar.config(state="disabled", text="⏳ ...")
        self.btn_buy.config(state="disabled")
        self.btn_sell.config(state="disabled")

        def _re_enable(msg, col):
            self.btn_enviar.config(state="normal", text="⚡ ENVIAR")
            self.btn_buy.config(state="normal")
            self.btn_sell.config(state="normal")
            self.bol_status.config(text=msg, fg=col)
            self._bol_enviando = False

        def _do():
            try:
                # 1. Verificar saldo disponível
                bal = self.bridge.balance() or 0
                margem_necessaria = (qty * entry) / lev
                if margem_necessaria > bal * 0.95:
                    self.root.after(0, lambda: _re_enable(
                        f"❌ Saldo insuficiente ({bal:.2f}U)", C["red"])); return

                # 2. Uma posição por par: se já existe (do bot ou manual), não abre
                positions = self.bridge.positions_ou_none()
                if positions is None:
                    self.root.after(0, lambda: _re_enable(
                        "❌ Posições não lidas — ordem não enviada", C["red"])); return
                if any(p.get("symbol") == sym and float(p.get("total") or 0) > 0 for p in positions):
                    self.root.after(0, lambda: _re_enable(
                        f"❌ {sym} já tem posição aberta", C["red"])); return

                # 3. Configurar alavancagem
                self.bridge.set_leverage(sym, lev)

                # 4. Capturar preço atual no momento do envio
                ticker = self.bridge.ticker(sym)
                price_now = float(ticker.get("last", entry) or entry) if ticker else entry
                slippage_pct = abs(price_now - entry) / entry * 100

                # 5. Enviar ordem de mercado
                r = self.bridge.place_order(sym, side, qty)
                if not r.get("ok"):
                    err = r.get("error", r.get("msg", "Erro desconhecido"))
                    self.root.after(0, lambda: _re_enable(f"❌ Ordem: {err}", C["red"]))
                    return

                oid = r.get("data", {}).get("orderId", "")
                self.log(f"BOLETA {side.upper()} {sym} Qty:{qty} @{price_now:.4f} #{oid}", "OK")

                # 6. OCO — TP e SL
                import time as _t; _t.sleep(0.5)  # aguardar posição ser aberta
                oco = self.bridge.place_oco(sym, pos_side, tp, sl, qty)
                tp_ok = bool(oco.get("tp", {}) and oco["tp"].get("ok"))
                sl_ok = bool(oco.get("sl", {}) and oco["sl"].get("ok"))

                # Log erros específicos
                if not tp_ok:
                    tp_err = oco.get("tp", {}).get("error", "?") if oco.get("tp") else "sem resp"
                    self.log(f"TP falhou {sym}: {tp_err}", "WARN")
                if not sl_ok:
                    sl_err = oco.get("sl", {}).get("error", "?") if oco.get("sl") else "sem resp"
                    self.log(f"SL falhou {sym}: {sl_err} — retry...", "WARN")
                    _t.sleep(1)
                    oco2  = self.bridge.place_oco(sym, pos_side, tp, sl, qty)
                    sl_ok = bool(oco2.get("sl", {}) and oco2["sl"].get("ok"))
                    if not sl_ok:
                        sl_err2 = oco2.get("sl", {}).get("error", "?") if oco2.get("sl") else "sem resp"
                        self.log(f"STOP LOSS FALHOU 2x {sym}: {sl_err2} — FECHANDO!", "ERR")
                        self.bridge.close_position(sym, pos_side, qty)
                        self.root.after(0, lambda: _re_enable(
                            "❌ SL falhou 2x — posição fechada por segurança", C["red"]))
                        return

                # 7. Resultado final com slippage
                rr = abs(tp - entry) / abs(entry - sl) if abs(entry - sl) > 0 else 0
                sli_txt = f" Slip:{slippage_pct:.2f}%" if slippage_pct > 0.05 else ""
                icon = "✅" if (tp_ok and sl_ok) else "⚠️"
                tp_icon = "✅" if tp_ok else "❌"
                sl_icon = "✅" if sl_ok else "❌"
                msg = (f"{icon} {side.upper()} {sym} @{price_now:.4f}\n"
                       f"TP:{tp_icon}  SL:{sl_icon}  R:R:{rr:.1f}{sli_txt}")
                col = C["green"] if (tp_ok and sl_ok) else C["orange"]

                self.root.after(0, lambda m=msg, c=col: (
                    _re_enable(m, c),
                    self._refresh_positions()))
                self.log(msg.replace("\n", " "), "OK")

            except Exception as e:
                self.root.after(0, lambda: _re_enable(f"❌ Erro: {e}", C["red"]))

        threading.Thread(target=_do, daemon=True).start()

    def _bol_close_position(self):
        sym = self.cur_symbol.get()
        if not self.bridge.health():
            self.bol_status.config(text="Bridge offline",fg=C["red"]); return
        self.bol_status.config(text=f"Fechando {sym}...",fg=C["yellow"])
        def _do():
            positions = self.bridge.positions()
            pos = next((p for p in positions if p.get("symbol")==sym), None)
            if not pos:
                self.root.after(0, lambda: self.bol_status.config(
                    text=f"Sem posicao em {sym}",fg=C["orange"])); return
            qty = float(pos.get("total",0))
            r = self.bridge.close_position(sym, pos.get("holdSide","long"), qty)
            pnl = float(pos.get("unrealizedPL",0))
            pnl_s = f"+{pnl:.4f}" if pnl>=0 else f"{pnl:.4f}"
            if r.get("ok"):
                col = C["green"] if pnl>=0 else C["red"]
                self.root.after(0, lambda: (
                    self.bol_status.config(text=f"Fechado | PnL:{pnl_s}U",fg=col),
                    self._refresh_positions()))
                self.log(f"BOLETA fechou {sym} PnL:{pnl_s}","OK")
            else:
                self.root.after(0, lambda: self.bol_status.config(
                    text=f"Falha: {r.get('error','?')}",fg=C["red"]))
        threading.Thread(target=_do, daemon=True).start()

    def _build_statusbar(self):
        bar=tk.Frame(self.root,bg=C["bg2"],height=24); bar.pack(fill="x",side="bottom"); bar.pack_propagate(False)
        self.lbl_status=tk.Label(bar,text="  Sistema pronto. Inicie o sistema completo.",bg=C["bg2"],fg=C["text2"],font=("Courier New",8))
        self.lbl_status.pack(side="left")
        self.lbl_time=tk.Label(bar,text="",bg=C["bg2"],fg=C["text2"],font=("Courier New",8))
        self.lbl_time.pack(side="right",padx=12)

    # =========================================================================
    # LOGICA
    # =========================================================================
    def log(self,msg,level="INFO"):
        ts=_brt_str("%H:%M:%S"); line=f"[{ts}] {msg}\n"
        with self._log_lock: self._log_queue.append((line,level))
        log.info(msg)

    def _flush_logs(self):
        with self._log_lock:
            items=list(self._log_queue); self._log_queue.clear()
        if items:
            self.log_text.config(state="normal")
            for line,tag in items: self.log_text.insert("end",line,tag)
            self.log_text.see("end"); self.log_text.config(state="disabled")

    def _set_status(self,msg): self.lbl_status.config(text=f"  {msg}")

    # ─────────────────────────────────────────────────────────────────────────
    # JANELA RELATÓRIO
    # ─────────────────────────────────────────────────────────────────────────
    def _open_relatorio(self):
        """Abre janela de relatório completo com filtro por período"""
        win = tk.Toplevel(self.root)
        win.title("📊 Relatório de Operações")
        win.configure(bg=C["bg"])
        win.geometry("860x620")
        win.resizable(True, True)

        # ── Cabeçalho ──
        tk.Label(win, text="📊  RELATÓRIO DE OPERAÇÕES",
                 bg=C["bg"], fg=C["gold2"],
                 font=("Courier New",13,"bold")).pack(pady=(12,0))

        # ── Filtros ──
        fbar = tk.Frame(win, bg=C["bg2"]); fbar.pack(fill="x", padx=10, pady=8)
        tk.Label(fbar, text="Período:", bg=C["bg2"], fg=C["text2"],
                 font=("Courier New",9)).pack(side="left", padx=4)
        period_var = tk.StringVar(value="Tudo")
        for label in ("Hoje","7 dias","30 dias","Tudo"):
            tk.Radiobutton(fbar, text=label, variable=period_var, value=label,
                          bg=C["bg2"], fg=C["text"], selectcolor=C["bg3"],
                          activebackground=C["bg2"], activeforeground=C["gold"],
                          font=("Courier New",9)).pack(side="left", padx=6)

        side_var = tk.StringVar(value="Todos")
        tk.Label(fbar, text="  Lado:", bg=C["bg2"], fg=C["text2"],
                 font=("Courier New",9)).pack(side="left", padx=4)
        for label in ("Todos","LONG","SHORT"):
            tk.Radiobutton(fbar, text=label, variable=side_var, value=label,
                          bg=C["bg2"], fg=C["text"], selectcolor=C["bg3"],
                          activebackground=C["bg2"], activeforeground=C["gold"],
                          font=("Courier New",9)).pack(side="left", padx=4)

        # ── Tabela ──
        cols = ("Data","Par","Lado","Entrada","Saída","PnL(U)","R:R","Resultado")
        frame_t = tk.Frame(win, bg=C["bg"]); frame_t.pack(fill="both", expand=True, padx=10)
        import tkinter.ttk as ttk
        style = ttk.Style()
        style.theme_use("default")
        style.configure("Rel.Treeview",
            background=C["bg2"], foreground=C["text"],
            rowheight=22, fieldbackground=C["bg2"],
            font=("Courier New",9))
        style.configure("Rel.Treeview.Heading",
            background=C["bg3"], foreground=C["gold2"],
            font=("Courier New",9,"bold"), relief="flat")
        style.map("Rel.Treeview", background=[("selected", C["bg3"])],
                  foreground=[("selected", C["gold"])])

        tree = ttk.Treeview(frame_t, columns=cols, show="headings",
                            style="Rel.Treeview", height=18)
        widths = (120,90,60,80,80,80,60,80)
        for col, w in zip(cols, widths):
            tree.heading(col, text=col)
            tree.column(col, width=w, anchor="center")
        tree.tag_configure("win",  foreground=C["green"])
        tree.tag_configure("loss", foreground=C["red"])

        vsb = ttk.Scrollbar(frame_t, orient="vertical", command=tree.yview)
        tree.configure(yscrollcommand=vsb.set)
        tree.pack(side="left", fill="both", expand=True)
        vsb.pack(side="right", fill="y")

        # ── Rodapé com totais ──
        footer = tk.Frame(win, bg=C["bg3"]); footer.pack(fill="x", padx=10, pady=(4,8))
        self._rel_footer = footer
        self._rel_tree   = tree

        def _render(*_):
            for row in tree.get_children(): tree.delete(row)
            hist = list(self.metrics.history)
            now  = time.time()
            period = period_var.get()
            side_f  = side_var.get()
            if period == "Hoje":
                hist = [t for t in hist if now - t.ts < 86400]
            elif period == "7 dias":
                hist = [t for t in hist if now - t.ts < 7*86400]
            elif period == "30 dias":
                hist = [t for t in hist if now - t.ts < 30*86400]
            if side_f != "Todos":
                hist = [t for t in hist if t.side.upper() == side_f]

            total_pnl = 0.0
            wins = losses = 0
            for t in reversed(hist):
                data  = self._brt_fmt(t.ts)
                pnl_s = f"{t.pnl_usdt:+.4f}"
                rr_s  = f"{abs(t.pnl_usdt/max(0.0001,abs(t.risk_usdt))):.2f}" if hasattr(t,'risk_usdt') else "─"
                res   = "✅ WIN" if t.won else "❌ LOSS"
                tag   = "win" if t.won else "loss"
                tree.insert("", "end",
                    values=(data, t.symbol, t.side.upper(),
                            f"{t.entry:.4f}", f"{t.exit:.4f}",
                            pnl_s, rr_s, res),
                    tags=(tag,))
                total_pnl += t.pnl_usdt
                if t.won: wins += 1
                else: losses += 1

            for w in footer.winfo_children(): w.destroy()
            wr = wins/(wins+losses)*100 if (wins+losses) > 0 else 0
            col_pnl = C["green"] if total_pnl >= 0 else C["red"]
            tk.Label(footer,
                text=f"  Total: {wins+losses} ops  |  Win Rate: {wr:.1f}%  |  "
                     f"Wins: {wins}  Losses: {losses}  |  PnL Total: {total_pnl:+.4f} USDT  ",
                bg=C["bg3"], fg=col_pnl,
                font=("Courier New",9,"bold")).pack(side="left", padx=6, pady=4)

        period_var.trace_add("write", _render)
        side_var.trace_add("write", _render)
        _render()

    # ─────────────────────────────────────────────────────────────────────────
    # JANELA DRAWDOWN
    # ─────────────────────────────────────────────────────────────────────────
    def _open_drawdown(self):
        """Abre janela de análise de drawdown com gráfico de equity"""
        win = tk.Toplevel(self.root)
        win.title("📉 Análise de Drawdown")
        win.configure(bg=C["bg"])
        win.geometry("820x560")
        win.resizable(True, True)

        tk.Label(win, text="📉  ANÁLISE DE DRAWDOWN & EQUITY",
                 bg=C["bg"], fg=C["gold2"],
                 font=("Courier New",13,"bold")).pack(pady=(12,4))

        hist = list(self.metrics.history)

        # ── Métricas de Drawdown ──────────────────────────────────────────
        mf = tk.Frame(win, bg=C["bg2"]); mf.pack(fill="x", padx=14, pady=6)
        m  = self.metrics

        def _metric(fr, label, val, col=None):
            col = col or C["text"]
            r = tk.Frame(fr, bg=C["bg2"]); r.pack(side="left", padx=14)
            tk.Label(r, text=label, bg=C["bg2"], fg=C["text2"],
                     font=("Courier New",8)).pack(anchor="w")
            tk.Label(r, text=val,   bg=C["bg2"], fg=col,
                     font=("Courier New",12,"bold")).pack(anchor="w")

        max_dd   = getattr(m, '_max_dd', 0.0)
        curr_dd  = getattr(m, '_curr_dd', 0.0)
        peak     = getattr(m, '_peak', 0.0)
        hist_pnl = sum(t.pnl_usdt for t in hist)
        total_tr = len(hist)

        dd_col  = C["green"] if max_dd < 5 else (C["orange"] if max_dd < 15 else C["red"])
        pnl_col = C["green"] if hist_pnl >= 0 else C["red"]

        _metric(mf, "Max Drawdown",    f"{max_dd:.2f}%",    dd_col)
        _metric(mf, "DD Atual",        f"{curr_dd:.2f}%",   C["orange"] if curr_dd > 3 else C["text"])
        _metric(mf, "Peak Balance",    f"{peak:.2f} U",      C["teal"])
        _metric(mf, "PnL Total",       f"{hist_pnl:+.4f} U", pnl_col)
        _metric(mf, "Total Trades",    str(total_tr))

        # ── Gráfico equity curve ─────────────────────────────────────────
        try:
            import matplotlib
            matplotlib.use("TkAgg")
            from matplotlib.figure import Figure
            from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg
            import numpy as np

            fig = Figure(figsize=(8, 3.8), facecolor=C["bg"])
            ax  = fig.add_subplot(111, facecolor=C["bg2"])
            ax.tick_params(colors=C["text2"], labelsize=7)
            for spine in ax.spines.values():
                spine.set_color(C["border2"])

            if hist:
                equity = []
                bal = peak if peak > 0 else 100.0
                for t in hist:
                    bal += t.pnl_usdt
                    equity.append(bal)

                xs = list(range(len(equity)))
                ys = equity
                # Colorir segmentos: verde se subindo, vermelho se descendo
                for i in range(1, len(xs)):
                    col_l = C["green"] if ys[i] >= ys[i-1] else C["red"]
                    ax.plot([xs[i-1], xs[i]], [ys[i-1], ys[i]],
                            color=col_l, linewidth=1.5)

                # Linha de peak
                ax.axhline(y=max(equity), color=C["gold"], linewidth=0.8,
                           linestyle="--", alpha=0.5, label="Pico")
                ax.fill_between(xs, ys, min(ys), alpha=0.05, color=C["teal"])
                ax.set_xlabel("Operações", color=C["text2"], fontsize=8)
                ax.set_ylabel("Balance (USDT)", color=C["text2"], fontsize=8)
                ax.set_title("Curva de Equity", color=C["gold2"],
                             fontsize=9, fontweight="bold")
                ax.grid(True, color=C["border2"], linewidth=0.4, alpha=0.6)
            else:
                ax.text(0.5, 0.5, "Sem histórico ainda",
                        transform=ax.transAxes, ha="center",
                        color=C["text2"], fontsize=11)

            fig.tight_layout(pad=1.2)
            canvas = FigureCanvasTkAgg(fig, master=win)
            canvas.draw()
            canvas.get_tk_widget().pack(fill="both", expand=True, padx=10, pady=(4,10))

        except ImportError:
            # Fallback sem matplotlib
            tf = tk.Frame(win, bg=C["bg2"]); tf.pack(fill="both", expand=True, padx=10, pady=8)
            tk.Label(tf,
                text="Instale matplotlib para ver o gráfico de equity:\npip install matplotlib",
                bg=C["bg2"], fg=C["text2"], font=("Courier New",10)).pack(expand=True)

    # ═══════════════════════════════════════════════════════════════════════
    # MESA OTC — JANELA COMPLETA (Bitget Spot + XGate PIX)
    # ═══════════════════════════════════════════════════════════════════════

    def _open_mesa(self):
        """Abre a janela da Mesa OTC com suporte a Bitget Spot e XGate"""
        win = tk.Toplevel(self.root)
        win.title("💱 Mesa OTC — Bitget + XGate")
        win.configure(bg=C["bg"])
        win.geometry("820x660")
        win.resizable(True, True)

        # ── Header ──────────────────────────────────────────────────────
        hdr = tk.Frame(win, bg=C["bg3"], pady=10)
        hdr.pack(fill="x")
        tk.Label(hdr, text="💱  MESA OTC",
                 bg=C["bg3"], fg=C["gold2"],
                 font=("Courier New",14,"bold")).pack(side="left", padx=16)

        # Seletor de provedor
        self._mesa_provider = tk.StringVar(value="bitget")
        prov_frame = tk.Frame(hdr, bg=C["bg3"]); prov_frame.pack(side="left", padx=20)
        for val, label, col in [("bitget","● Bitget Spot", C["teal"]),
                                 ("xgate", "● XGate PIX",  C["gold"])]:
            tk.Radiobutton(prov_frame, text=label,
                          variable=self._mesa_provider, value=val,
                          bg=C["bg3"], fg=col,
                          selectcolor=C["bg2"],
                          activebackground=C["bg3"],
                          font=("Courier New",9,"bold"),
                          command=lambda: self._mesa_on_provider_change(nb)
                          ).pack(side="left", padx=8)

        self._mesa_lbl_cot = tk.Label(hdr, text="cotação: ─",
                 bg=C["bg3"], fg=C["teal"],
                 font=("Courier New",9,"bold"))
        self._mesa_lbl_cot.pack(side="right", padx=16)

        # ── Saldos ──────────────────────────────────────────────────────
        self._mesa_sal_frame = tk.Frame(win, bg=C["bg2"])
        self._mesa_sal_frame.pack(fill="x", padx=10, pady=(6,0))
        tk.Label(self._mesa_sal_frame, text="SALDOS",
                 bg=C["bg2"], fg=C["text2"],
                 font=("Courier New",8,"bold")).pack(anchor="w", padx=6, pady=(4,2))
        self._mesa_cards = tk.Frame(self._mesa_sal_frame, bg=C["bg2"])
        self._mesa_cards.pack(fill="x", padx=6, pady=(0,4))

        # ── Notebook abas ────────────────────────────────────────────────
        import tkinter.ttk as ttk
        style = ttk.Style()
        style.theme_use("default")
        style.configure("Mesa.TNotebook",
            background=C["bg"], borderwidth=0)
        style.configure("Mesa.TNotebook.Tab",
            background=C["bg3"], foreground=C["text2"],
            font=("Courier New",9,"bold"), padding=(14,6))
        style.map("Mesa.TNotebook.Tab",
            background=[("selected", C["gold3"] if "gold3" in C else "#b8960a")],
            foreground=[("selected", C["bg"])])

        nb = ttk.Notebook(win, style="Mesa.TNotebook")
        nb.pack(fill="both", expand=True, padx=10, pady=(4,8))

        tab_conv = tk.Frame(nb, bg=C["bg"]); nb.add(tab_conv, text="⚡ Converter")
        tab_send = tk.Frame(nb, bg=C["bg"]); nb.add(tab_send, text="📤 Enviar USDT")
        tab_hist = tk.Frame(nb, bg=C["bg"]); nb.add(tab_hist, text="📋 Histórico")
        tab_cfg  = tk.Frame(nb, bg=C["bg"]); nb.add(tab_cfg,  text="⚙️ XGate Config")

        self._build_mesa_converter(tab_conv)
        self._build_mesa_enviar(tab_send)
        self._build_mesa_historico(tab_hist)
        self._build_mesa_config(tab_cfg)

        self._mesa_refresh(win)

    def _mesa_on_provider_change(self, nb):
        """Atualiza UI quando muda de provedor"""
        prov = self._mesa_provider.get()
        col  = C["teal"] if prov == "bitget" else C["gold"]
        self._mesa_lbl_cot.config(fg=col)
        self._mesa_refresh()

    def _mesa_refresh(self, win=None):
        """Atualiza saldos e cotação"""
        def _do():
            prov = self._mesa_provider.get()
            try:
                if prov == "bitget":
                    r_sal = self.bridge._g("/mesa/saldo", {})
                    r_cot = self.bridge._g("/mesa/cotacao", {})
                    saldos = r_sal.get("data", []) if r_sal and r_sal.get("ok") else []
                    cotacao = r_cot.get("last", 0) if r_cot and r_cot.get("ok") else 0
                    chg     = r_cot.get("change", 0) if r_cot else 0
                    cot_txt = f"Bitget: 1 USDT = R$ {cotacao:.4f}  ({chg:+.2%})" if cotacao > 0 else "cotação indisponível"
                else:
                    # XGate
                    r_sal = self._xgate_get("/balance")
                    r_cot = self._xgate_get("/conversion/quote", {"from":"BRL","to":"USDT","amount":"100"})
                    saldos = self._xgate_parse_saldos(r_sal)
                    cotacao_xg = self._xgate_parse_cotacao(r_cot)
                    cot_txt = f"XGate: 1 USDT = R$ {cotacao_xg:.4f}" if cotacao_xg > 0 else "XGate: configure credenciais"

                if hasattr(self, '_mesa_lbl_cot'):
                    self.root.after(0, lambda t=cot_txt: self._mesa_lbl_cot.config(text=t))
                if hasattr(self, '_mesa_cards'):
                    self.root.after(0, lambda s=saldos: self._mesa_render_saldos(s))
            except Exception as e:
                pass
        threading.Thread(target=_do, daemon=True).start()

    def _mesa_render_saldos(self, saldos):
        for w in self._mesa_cards.winfo_children(): w.destroy()
        for s in saldos:
            card = tk.Frame(self._mesa_cards, bg=C["bg3"], padx=10, pady=6)
            card.pack(side="left", padx=3)
            tk.Label(card, text=s.get("coin","?"),
                     bg=C["bg3"], fg=C["gold2"],
                     font=("Courier New",8,"bold")).pack()
            tk.Label(card, text=f"{float(s.get('available',0)):.4f}",
                     bg=C["bg3"], fg=C["text"],
                     font=("Courier New",11,"bold")).pack()

    # ── XGate helpers ────────────────────────────────────────────────────
    def _xgate_token(self):
        """Retorna JWT token da XGate (cacheia por 55min)"""
        import time as _t
        cfg = getattr(self, '_xgate_cfg', {})
        cached  = getattr(self, '_xgate_token_cache', None)
        exp     = getattr(self, '_xgate_token_exp', 0)
        if cached and _t.time() < exp:
            return cached
        email = cfg.get("email",""); pw = cfg.get("password","")
        if not email or not pw:
            return None
        try:
            import requests as _r
            resp = _r.post("https://api.xgateglobal.com/auth/token",
                           json={"email": email, "password": pw}, timeout=10)
            if resp.ok:
                tok = resp.json().get("token","")
                self._xgate_token_cache = tok
                self._xgate_token_exp   = _t.time() + 3300
                return tok
        except Exception:
            pass
        return None

    def _xgate_get(self, path, params=None):
        tok = self._xgate_token()
        if not tok: return {}
        try:
            import requests as _r
            r = _r.get(f"https://api.xgateglobal.com{path}",
                       params=params,
                       headers={"Authorization": f"Bearer {tok}"},
                       timeout=10)
            return r.json() if r.ok else {}
        except Exception:
            return {}

    def _xgate_post(self, path, body):
        tok = self._xgate_token()
        if not tok: return {}
        try:
            import requests as _r
            r = _r.post(f"https://api.xgateglobal.com{path}",
                        json=body,
                        headers={"Authorization": f"Bearer {tok}"},
                        timeout=15)
            return r.json() if r.ok else {"error": r.text}
        except Exception as e:
            return {"error": str(e)}

    def _xgate_parse_saldos(self, data):
        if not data: return []
        if isinstance(data, list):
            return [{"coin": str(s.get("currency","?")),
                     "available": s.get("balance", s.get("amount", 0))}
                    for s in data]
        return []

    def _xgate_parse_cotacao(self, data):
        if not data: return 0
        try:
            rate = data.get("rate") or data.get("price") or data.get("value") or 0
            return 1 / float(rate) if float(rate) > 0 else 0
        except Exception:
            return 0

    # ── ABA CONVERTER ────────────────────────────────────────────────────
    def _build_mesa_converter(self, parent):
        frame = tk.Frame(parent, bg=C["bg"]); frame.pack(expand=True, padx=30, pady=20)

        tk.Label(frame, text="Converter BRL → USDT",
                 bg=C["bg"], fg=C["gold2"],
                 font=("Courier New",11,"bold")).pack(pady=(0,16))

        # BRL
        r1 = tk.Frame(frame, bg=C["bg"]); r1.pack(fill="x", pady=4)
        tk.Label(r1, text="Valor BRL  R$", bg=C["bg"], fg=C["text2"],
                 font=("Courier New",9), width=16, anchor="e").pack(side="left")
        self._mesa_brl = tk.StringVar()
        tk.Entry(r1, textvariable=self._mesa_brl,
                 bg=C["bg3"], fg=C["gold"], insertbackground=C["gold"],
                 font=("Courier New",13,"bold"), relief="flat", bd=4, width=16
                 ).pack(side="left", padx=6)

        # Preview USDT
        r2 = tk.Frame(frame, bg=C["bg"]); r2.pack(fill="x", pady=4)
        tk.Label(r2, text="Receberá (est.)  $", bg=C["bg"], fg=C["text2"],
                 font=("Courier New",9), width=16, anchor="e").pack(side="left")
        self._mesa_usdt_prev = tk.Label(r2, text="─",
                 bg=C["bg"], fg=C["green"],
                 font=("Courier New",13,"bold"))
        self._mesa_usdt_prev.pack(side="left", padx=6)

        # Atualizar preview ao digitar
        def _preview(*_):
            try:
                brl = float(self._mesa_brl.get().replace(",","."))
                if brl <= 0: return
                def _do():
                    prov = self._mesa_provider.get()
                    if prov == "bitget":
                        r = self.bridge._g("/mesa/cotacao-previa", {"amount_brl": brl})
                        if r and r.get("ok"):
                            u = float(r.get("data",{}).get("toSize") or 0)
                            self.root.after(0, lambda: self._mesa_usdt_prev.config(
                                text=f"≈ {u:.4f} USDT"))
                    else:
                        r = self._xgate_get("/conversion/quote",
                                            {"from":"BRL","to":"USDT","amount": str(brl)})
                        usdt = float(r.get("toAmount") or r.get("result") or 0)
                        self.root.after(0, lambda u=usdt: self._mesa_usdt_prev.config(
                            text=f"≈ {u:.4f} USDT (XGate)"))
                threading.Thread(target=_do, daemon=True).start()
            except Exception: pass
        self._mesa_brl.trace_add("write", _preview)

        # Tipo ordem (só Bitget)
        self._mesa_tipo = tk.StringVar(value="market")
        tipo_row = tk.Frame(frame, bg=C["bg"]); tipo_row.pack(fill="x", pady=(10,4))
        tk.Label(tipo_row, text="Tipo:", bg=C["bg"], fg=C["text2"],
                 font=("Courier New",9), width=16, anchor="e").pack(side="left")
        for t, l in [("market","Mercado"),("limit","Limit")]:
            tk.Radiobutton(tipo_row, text=l, variable=self._mesa_tipo, value=t,
                          bg=C["bg"], fg=C["text"],
                          selectcolor=C["bg3"],
                          activebackground=C["bg"],
                          font=("Courier New",9)).pack(side="left", padx=8)

        self._mesa_conv_status = tk.Label(frame, text="",
                 bg=C["bg"], fg=C["text2"],
                 font=("Courier New",9,"bold"), wraplength=400)
        self._mesa_conv_status.pack(pady=8)

        btn = tk.Button(frame, text="⚡ CONVERTER AGORA",
            command=lambda: self._mesa_converter(btn),
            bg=C["gold"], fg=C["bg"],
            font=("Courier New",11,"bold"),
            relief="flat", bd=0, cursor="hand2", pady=12, padx=20)
        btn.pack(pady=(4,0))

    def _mesa_converter(self, btn):
        try: brl = float(self._mesa_brl.get().replace(",","."))
        except:
            self._mesa_conv_status.config(text="⚠️ Valor inválido", fg=C["orange"]); return
        if brl <= 0:
            self._mesa_conv_status.config(text="⚠️ Digite um valor", fg=C["orange"]); return

        btn.config(state="disabled", text="⏳ Processando...")
        self._mesa_conv_status.config(text="Enviando...", fg=C["yellow"])

        def _do():
            prov = self._mesa_provider.get()
            try:
                if prov == "bitget":
                    r = self.bridge._p("/mesa/converter", {"amount_brl": brl, "tipo": self._mesa_tipo.get()})
                    ok = r and r.get("ok")
                    oid = r.get("data",{}).get("orderId","") if ok and r else ""
                    msg = f"✅ Convertido! ID: {oid}" if ok else f"❌ {r.get('error','erro') if r else 'sem resposta'}"
                    col = C["green"] if ok else C["red"]
                else:
                    # XGate: converter BRL→USDT
                    r = self._xgate_post("/conversion/transaction", {
                        "from": "BRL", "to": "USDT", "amount": brl})
                    ok  = bool(r and not r.get("error") and (r.get("id") or r.get("transactionId")))
                    tid = r.get("id") or r.get("transactionId","") if r else ""
                    msg = f"✅ XGate convertido! ID: {tid}" if ok else f"❌ XGate: {r.get('error','erro') if r else 'configure credenciais'}"
                    col = C["green"] if ok else C["red"]
                def _ui():
                    btn.config(state="normal", text="⚡ CONVERTER AGORA")
                    self._mesa_conv_status.config(text=msg, fg=col)
                    if ok: self._mesa_refresh()
                self.root.after(0, _ui)
            except Exception as e:
                self.root.after(0, lambda: (
                    btn.config(state="normal", text="⚡ CONVERTER AGORA"),
                    self._mesa_conv_status.config(text=f"❌ {e}", fg=C["red"])))
        threading.Thread(target=_do, daemon=True).start()

    # ── ABA ENVIAR ───────────────────────────────────────────────────────
    def _build_mesa_enviar(self, parent):
        frame = tk.Frame(parent, bg=C["bg"]); frame.pack(expand=True, padx=30, pady=16)

        tk.Label(frame, text="Enviar USDT para Carteira Externa",
                 bg=C["bg"], fg=C["gold2"],
                 font=("Courier New",11,"bold")).pack(pady=(0,14))

        # Redes
        redes_f = tk.Frame(frame, bg=C["bg"]); redes_f.pack(fill="x", pady=(0,6))
        tk.Label(redes_f, text="Rede:", bg=C["bg"], fg=C["text2"],
                 font=("Courier New",9)).pack(anchor="w")
        self._mesa_chain = tk.StringVar(value="TRC20")
        chains_row = tk.Frame(redes_f, bg=C["bg"]); chains_row.pack(fill="x", pady=4)
        self._mesa_chain_btns = {}
        for chain in ["TRC20","ERC20","BEP20","POLYGON","SOL"]:
            b = tk.Radiobutton(chains_row, text=chain,
                          variable=self._mesa_chain, value=chain,
                          bg=C["bg"], fg=C["teal"],
                          selectcolor=C["bg3"],
                          activebackground=C["bg"],
                          font=("Courier New",9,"bold"),
                          command=self._mesa_load_taxa)
            b.pack(side="left", padx=6)
            self._mesa_chain_btns[chain] = b

        self._mesa_lbl_taxa = tk.Label(frame, text="Taxa: ─",
                 bg=C["bg"], fg=C["text2"], font=("Courier New",8))
        self._mesa_lbl_taxa.pack(anchor="w", pady=(0,10))

        # Endereço
        tk.Label(frame, text="Endereço:", bg=C["bg"], fg=C["text2"],
                 font=("Courier New",9)).pack(anchor="w")
        self._mesa_addr = tk.StringVar()
        tk.Entry(frame, textvariable=self._mesa_addr,
                 bg=C["bg3"], fg=C["text"], insertbackground=C["text"],
                 font=("Courier New",10), relief="flat", bd=4, width=52
                 ).pack(fill="x", pady=(2,10))

        # Valor
        val_row = tk.Frame(frame, bg=C["bg"]); val_row.pack(fill="x", pady=(0,4))
        tk.Label(val_row, text="Valor USDT:", bg=C["bg"], fg=C["text2"],
                 font=("Courier New",9), width=14, anchor="w").pack(side="left")
        self._mesa_wd_amt = tk.StringVar()
        tk.Entry(val_row, textvariable=self._mesa_wd_amt,
                 bg=C["bg3"], fg=C["green"], insertbackground=C["green"],
                 font=("Courier New",12,"bold"), relief="flat", bd=4, width=14
                 ).pack(side="left", padx=6)

        self._mesa_send_status = tk.Label(frame, text="",
                 bg=C["bg"], fg=C["text2"],
                 font=("Courier New",9,"bold"), wraplength=440)
        self._mesa_send_status.pack(pady=8)

        btn = tk.Button(frame, text="📤 ENVIAR USDT",
            command=lambda: self._mesa_enviar(btn),
            bg=C["orange"], fg=C["bg"],
            font=("Courier New",11,"bold"),
            relief="flat", bd=0, cursor="hand2", pady=10, padx=20)
        btn.pack(pady=(4,0))

        self._mesa_load_taxa()

    def _mesa_load_taxa(self):
        def _do():
            prov  = self._mesa_provider.get()
            chain = self._mesa_chain.get()
            try:
                if prov == "bitget":
                    r = self.bridge._g("/mesa/redes", {})
                    if r and r.get("ok"):
                        for rd in r.get("data",[]):
                            if rd.get("chain","").upper() == chain.upper():
                                fee = rd.get("fee",0)
                                mn  = rd.get("min_amount",0)
                                txt = f"Taxa {chain}: {fee:.2f} USDT  |  Mínimo: {mn:.2f} USDT  (Bitget)"
                                self.root.after(0, lambda t=txt:
                                    self._mesa_lbl_taxa.config(text=t))
                                return
                else:
                    r = self._xgate_get("/withdraw/company/blockchain-networks")
                    if isinstance(r, list):
                        for net in r:
                            if chain.upper() in str(net.get("name","")).upper():
                                fee = net.get("fee", net.get("withdrawFee","─"))
                                txt = f"Taxa {chain}: {fee} USDT  (XGate)"
                                self.root.after(0, lambda t=txt:
                                    self._mesa_lbl_taxa.config(text=t))
                                return
                self.root.after(0, lambda:
                    self._mesa_lbl_taxa.config(text=f"Taxa {chain}: consultar provedor"))
            except Exception: pass
        threading.Thread(target=_do, daemon=True).start()

    def _mesa_enviar(self, btn):
        addr   = self._mesa_addr.get().strip()
        chain  = self._mesa_chain.get()
        try:   amount = float(self._mesa_wd_amt.get().replace(",","."))
        except:
            self._mesa_send_status.config(text="⚠️ Valor inválido", fg=C["orange"]); return
        if not addr:
            self._mesa_send_status.config(text="⚠️ Endereço obrigatório", fg=C["orange"]); return
        if amount <= 0:
            self._mesa_send_status.config(text="⚠️ Valor deve ser > 0", fg=C["orange"]); return

        # Confirmação
        import tkinter.messagebox as mb
        msg_conf = "Enviar {:.4f} USDT\nRede: {}\nPara: {}...{}\n\nConfirmar?".format(amount, chain, addr[:14], addr[-6:])
        if not mb.askyesno("Confirmar Saque", msg_conf, parent=self.root):
            return

        btn.config(state="disabled", text="⏳ Enviando...")
        self._mesa_send_status.config(text="Processando...", fg=C["yellow"])

        def _do():
            prov = self._mesa_provider.get()
            try:
                if prov == "bitget":
                    r  = self.bridge._p("/mesa/sacar",
                                        {"address": addr, "chain": chain, "amount": amount})
                    ok = r and r.get("ok")
                    wid = r.get("data",{}).get("withdrawId","") if ok and r else ""
                    msg = f"✅ Saque iniciado! ID: {wid}" if ok else f"❌ {r.get('error','erro') if r else 'erro'}"
                    col = C["green"] if ok else C["red"]
                else:
                    # XGate: primeiro buscar blockchain networks disponíveis
                    nets = self._xgate_get("/withdraw/company/blockchain-networks")
                    blockchain = None
                    crypto     = None
                    if isinstance(nets, list) and nets:
                        for net in nets:
                            if chain.upper() in str(net.get("name","")).upper():
                                blockchain = net
                                # Buscar USDT nessa rede
                                for cr in net.get("cryptocurrencies",[]):
                                    if "USDT" in str(cr.get("cryptocurrency","")).upper():
                                        crypto = cr.get("cryptocurrency")
                                        break
                                break
                        if not blockchain:
                            blockchain = nets[0]
                            if nets[0].get("cryptocurrencies"):
                                crypto = nets[0]["cryptocurrencies"][0].get("cryptocurrency")

                    r = self._xgate_post("/withdraw/transaction/crypto/amount", {
                        "amount": amount,
                        "wallet": addr,
                        "customerId": getattr(self, '_xgate_cfg', {}).get("customerId", ""),
                        "cryptocurrency": crypto,
                        "blockchainNetwork": blockchain,
                    })
                    ok  = bool(r and not r.get("error") and (r.get("id") or r.get("transactionId")))
                    wid = r.get("id") or r.get("transactionId","") if r else ""
                    msg = f"✅ XGate saque! ID: {wid}" if ok else f"❌ XGate: {r.get('error','configure credenciais') if r else 'erro'}"
                    col = C["green"] if ok else C["red"]

                def _ui():
                    btn.config(state="normal", text="📤 ENVIAR USDT")
                    self._mesa_send_status.config(text=msg, fg=col)
                    if ok: self._mesa_refresh()
                self.root.after(0, _ui)
            except Exception as e:
                self.root.after(0, lambda: (
                    btn.config(state="normal", text="📤 ENVIAR USDT"),
                    self._mesa_send_status.config(text=f"❌ {e}", fg=C["red"])))
        threading.Thread(target=_do, daemon=True).start()

    # ── ABA HISTÓRICO ────────────────────────────────────────────────────
    def _build_mesa_historico(self, parent):
        import tkinter.ttk as ttk
        frame = tk.Frame(parent, bg=C["bg"]); frame.pack(fill="both", expand=True, padx=8, pady=8)
        top = tk.Frame(frame, bg=C["bg"]); top.pack(fill="x", pady=(0,6))
        tk.Label(top, text="Últimas operações", bg=C["bg"], fg=C["gold2"],
                 font=("Courier New",10,"bold")).pack(side="left")
        tk.Button(top, text="↻ Atualizar",
                  command=lambda: self._mesa_load_hist(tree),
                  bg=C["bg3"], fg=C["teal"],
                  font=("Courier New",8,"bold"),
                  relief="flat", bd=0, cursor="hand2", pady=3, padx=8
                  ).pack(side="right")

        cols = ("Data","Tipo","Moeda","Valor","Recebeu","Rede","Status","TXID")
        style = ttk.Style(); style.theme_use("default")
        style.configure("H.Treeview",
            background=C["bg2"], foreground=C["text"],
            rowheight=22, fieldbackground=C["bg2"],
            font=("Courier New",8))
        style.configure("H.Treeview.Heading",
            background=C["bg3"], foreground=C["gold2"],
            font=("Courier New",8,"bold"), relief="flat")
        style.map("H.Treeview",
            background=[("selected", C["bg3"])],
            foreground=[("selected", C["gold"])])

        tree = ttk.Treeview(frame, columns=cols, show="headings",
                            style="H.Treeview", height=16)
        widths = (110,80,100,90,90,80,80,150)
        for col, w in zip(cols, widths):
            tree.heading(col, text=col)
            tree.column(col, width=w, anchor="center")
        tree.tag_configure("ok",    foreground=C["green"])
        tree.tag_configure("err",   foreground=C["red"])
        tree.tag_configure("pend",  foreground=C["gold"])

        vsb = ttk.Scrollbar(frame, orient="vertical", command=tree.yview)
        tree.configure(yscrollcommand=vsb.set)
        tree.pack(side="left", fill="both", expand=True)
        vsb.pack(side="right", fill="y")
        self._mesa_load_hist(tree)

    def _mesa_load_hist(self, tree):
        def _do():
            prov = self._mesa_provider.get()
            rows = []
            try:
                if prov == "bitget":
                    r = self.bridge._g("/mesa/historico", {})
                    if r and r.get("ok"):
                        for h in r.get("data",[]):
                            ts = h.get("ts","")
                            try:
                                from datetime import datetime, timezone, timedelta
                                dt = datetime.fromtimestamp(int(ts)/1000,
                                     tz=timezone(timedelta(hours=-3)))
                                ts_fmt = dt.strftime("%d/%m %H:%M")
                            except: ts_fmt = ts[:10] if ts else "─"
                            rows.append({
                                "ts": ts_fmt, "tipo": h.get("tipo",""),
                                "moeda": h.get("moeda",""), "valor": h.get("valor",0),
                                "recebeu": h.get("recebeu","─"), "chain": h.get("chain","─"),
                                "status": h.get("status","─"), "txid": h.get("txid","─"),
                            })
                else:
                    # XGate histórico
                    r = self._xgate_get("/transactions")
                    if isinstance(r, list):
                        for h in r[:30]:
                            rows.append({
                                "ts": str(h.get("createdAt",""))[:16],
                                "tipo": h.get("type",""),
                                "moeda": h.get("currency","USDT"),
                                "valor": h.get("amount",0),
                                "recebeu": h.get("convertedAmount","─"),
                                "chain": h.get("network","─"),
                                "status": h.get("status","─"),
                                "txid": str(h.get("txHash","─"))[:20],
                            })
            except Exception: pass

            def _ui():
                for row in tree.get_children(): tree.delete(row)
                if not rows:
                    tree.insert("","end", values=("─","─","─","─","─","─","Sem dados","─"))
                    return
                for h in rows:
                    st  = str(h["status"]).lower()
                    tag = "ok" if any(x in st for x in ["success","complet","done"]) else                           "err" if any(x in st for x in ["fail","error","cancel"]) else "pend"
                    txid = str(h["txid"])
                    txid = txid[:16]+"..." if len(txid)>16 else txid
                    tree.insert("","end", values=(
                        h["ts"], h["tipo"].upper(), h["moeda"],
                        f"{float(h['valor']):.4f}" if h["valor"] else "─",
                        h["recebeu"], h["chain"], h["status"], txid
                    ), tags=(tag,))
            self.root.after(0, _ui)
        threading.Thread(target=_do, daemon=True).start()

    # ── ABA CONFIG XGATE ─────────────────────────────────────────────────
    def _build_mesa_config(self, parent):
        frame = tk.Frame(parent, bg=C["bg"]); frame.pack(expand=True, padx=40, pady=20)

        tk.Label(frame, text="⚙️  Configuração XGate",
                 bg=C["bg"], fg=C["gold2"],
                 font=("Courier New",11,"bold")).pack(pady=(0,6))
        tk.Label(frame,
                 text="Preencha suas credenciais XGate para usar o provedor PIX nativo.",
                 bg=C["bg"], fg=C["text2"],
                 font=("Courier New",9)).pack(pady=(0,16))

        # Campos
        cfg = getattr(self, '_xgate_cfg', {})
        fields = [
            ("E-mail XGate",   "email",      cfg.get("email","")),
            ("Senha XGate",    "password",   cfg.get("password","")),
            ("Customer ID",    "customerId", cfg.get("customerId","")),
        ]
        self._xgate_vars = {}
        for label, key, val in fields:
            r = tk.Frame(frame, bg=C["bg"]); r.pack(fill="x", pady=6)
            tk.Label(r, text=label, bg=C["bg"], fg=C["text2"],
                     font=("Courier New",9), width=16, anchor="e").pack(side="left")
            v = tk.StringVar(value=val)
            show = "*" if key == "password" else ""
            tk.Entry(r, textvariable=v, show=show,
                     bg=C["bg3"], fg=C["text"], insertbackground=C["text"],
                     font=("Courier New",11), relief="flat", bd=4, width=30
                     ).pack(side="left", padx=6)
            self._xgate_vars[key] = v

        # Status de conexão
        self._xgate_status_lbl = tk.Label(frame, text="",
                 bg=C["bg"], fg=C["text2"],
                 font=("Courier New",9,"bold"))
        self._xgate_status_lbl.pack(pady=8)

        btns = tk.Frame(frame, bg=C["bg"]); btns.pack(pady=(4,0))

        def _salvar():
            self._xgate_cfg = {k: v.get() for k, v in self._xgate_vars.items()}
            # Limpar cache do token
            self._xgate_token_cache = None
            self._xgate_token_exp   = 0
            self._xgate_status_lbl.config(text="Credenciais salvas. Testando...", fg=C["yellow"])
            def _test():
                tok = self._xgate_token()
                if tok:
                    self.root.after(0, lambda: self._xgate_status_lbl.config(
                        text="✅ XGate conectado com sucesso!", fg=C["green"]))
                else:
                    self.root.after(0, lambda: self._xgate_status_lbl.config(
                        text="❌ Falha na conexão. Verifique e-mail e senha.", fg=C["red"]))
            threading.Thread(target=_test, daemon=True).start()

        def _testar():
            self._xgate_status_lbl.config(text="Testando conexão XGate...", fg=C["yellow"])
            def _test():
                tok = self._xgate_token()
                if tok:
                    r = self._xgate_get("/withdraw/company/blockchain-networks")
                    redes = [n.get("name","?") for n in (r if isinstance(r,list) else [])[:5]]
                    msg = f"✅ Conectado! Redes: {', '.join(redes) if redes else 'ver documentação'}"
                    self.root.after(0, lambda: self._xgate_status_lbl.config(text=msg, fg=C["green"]))
                else:
                    self.root.after(0, lambda: self._xgate_status_lbl.config(
                        text="❌ Não conectado. Salve suas credenciais.", fg=C["red"]))
            threading.Thread(target=_test, daemon=True).start()

        tk.Button(btns, text="💾 Salvar",
            command=_salvar,
            bg=C["gold"], fg=C["bg"],
            font=("Courier New",10,"bold"),
            relief="flat", bd=0, cursor="hand2", pady=8, padx=16
            ).pack(side="left", padx=(0,8))
        tk.Button(btns, text="🔌 Testar Conexão",
            command=_testar,
            bg=C["bg3"], fg=C["teal"],
            font=("Courier New",10,"bold"),
            relief="flat", bd=0, cursor="hand2", pady=8, padx=16
            ).pack(side="left")

        # Nota informativa
        # Nota informativa
        nota = (
            "Documentacao: https://api.doc.xgateglobal.com\n"
            "API Base: https://api.xgateglobal.com\n"
            "Auth: POST /auth/token  (email + password → JWT Bearer)\n"
            "Redes: TRC20, ERC20, BEP20, Polygon\n"
            "Conversao: POST /conversion/transaction\n"
            "Saque: POST /withdraw/transaction/crypto/amount"
        )
        tk.Label(frame, text=nota,
                 bg=C["bg2"], fg=C["text2"],
                 font=("Courier New",7), justify="left",
                 padx=10, pady=8, relief="flat"
                 ).pack(fill="x", pady=(16,0))
    def _launch_all(self):
        self.log("▶ Iniciando sistema completo...","ACT")
        self.btn_launch.config(state="disabled",text="⏳ INICIANDO...")
        def _do():
            bp=os.path.join(os.path.dirname(os.path.abspath(__file__)),"mt5_bitget_bridge.py")
            if self.bridge.health():
                self.log("Bridge ja online!","OK")
            else:
                if not os.path.exists(bp):
                    self.log("mt5_bitget_bridge.py nao encontrado","ERR")
                    self.root.after(0,lambda:self.btn_launch.config(state="normal",text="▶  INICIAR SISTEMA COMPLETO")); return
                self.log("Iniciando Bridge...","INFO")
                try:
                    self.bridge_proc=subprocess.Popen(
                        [sys.executable,bp],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,
                        creationflags=subprocess.CREATE_NEW_CONSOLE if sys.platform=="win32" else 0)
                    self.log(f"Bridge PID {self.bridge_proc.pid}","OK")
                except Exception as e:
                    self.log(f"Bridge error: {e}","ERR")
                    self.root.after(0,lambda:self.btn_launch.config(state="normal",text="▶  INICIAR SISTEMA COMPLETO")); return
                for i in range(15):
                    time.sleep(1)
                    if self.bridge.health(): self.log("Bridge online!","OK"); break
                    self.log(f"Aguardando... ({i+1}/15)","INFO")
            self._refresh_balance(); self._refresh_positions(); self._refresh_chart()
            self.root.after(0,lambda:self.btn_launch.config(state="normal",text="▶  INICIAR SISTEMA COMPLETO"))
            self._set_status("Sistema operacional.")
        threading.Thread(target=_do,daemon=True).start()

    def _start_engine(self):
        if not self.bridge.health(): self.log("Bridge offline","ERR"); return
        mode=self.engine_mode.get()
        symbols=SYMBOLS  # sempre todos os 66 pares — Full Market Scan
        try:
            global RISK_PCT, MIN_USDT, MAX_DAILY_LOSS
            RISK_PCT=float(self.var_risk.get())/100
            MIN_USDT=float(self.var_min.get())
            MAX_DAILY_LOSS=float(self.var_maxdd.get())/100
        except: pass
        self.log(f"Iniciando motor {mode} | FULL MARKET SCAN — {len(symbols)} pares","ACT")
        start_engine(mode,symbols,self.log)
        self.btn_eng_start.config(state="disabled")
        self.lbl_motor.config(text=f"● {mode} ATIVO",fg=C["green"])
        self.lbl_motor_top.config(text=f"MOTOR {mode}",fg=C["green"])
        self.root.after(30000,self._update_metrics)

    def _stop_engine(self):
        stop_engine()
        self.btn_eng_start.config(state="normal")
        self.lbl_motor.config(text="● INATIVO",fg=C["text2"])
        self.lbl_motor_top.config(text="MOTOR OFF",fg=C["text2"])
        self.lbl_wr.config(text="WR:─",fg=C["text2"])
        self.log("Motor parado. Posicoes abertas NAO foram fechadas.","WARN")

    def _update_metrics(self):
        eng=get_engine()
        if eng and eng.running:
            s=eng.status()
            wr=f"{s['win_rate']*100:.0f}%"
            mode_txt=f"● {s['mode']} | {s['active']} pos | {s['daily']}/{MAX_DAILY} trades"
            self.root.after(0,lambda:self.lbl_motor.config(text=mode_txt,fg=C["green"]))
            self.root.after(0,self._update_dashboard)
            self.root.after(30000,self._update_metrics)

    def _toggle_auto(self):
        if not self.auto_active:
            if not self.bridge.health(): self.log("Bridge offline","ERR"); return
            self.auto_active=True
            self.btn_auto.config(text="⚡ MONITOR ●",bg=C["teal"],fg=C["bg"])
            self.log("Monitor ativo","OK")
            threading.Thread(target=self._auto_loop,daemon=True).start()
        else:
            self.auto_active=False
            self.btn_auto.config(text="⚡ MONITOR",bg=C["bg3"],fg=C["text"])
            self.log("Monitor parado","WARN")

    def _auto_loop(self):
        interval=int(os.environ.get("AUTO_MODE_INTERVAL","15"))
        while self.auto_active:
            self._refresh_positions(); self._refresh_balance()
            for _ in range(interval*10):
                if not self.auto_active: return
                time.sleep(0.1)

    def _stop_all(self):
        self.auto_active=False
        self.btn_auto.config(text="⚡ MONITOR",bg=C["bg3"],fg=C["text"])
        self._stop_engine()
        self.log("Tudo parado. Posicoes NAO foram fechadas.","WARN")

    def _refresh_balance(self):
        def _do():
            bal=self.bridge.balance()
            if bal is not None:
                self.root.after(0,lambda:self.lbl_balance.config(text=f"$ {bal:,.2f} USDT"))
                self.log(f"Saldo: {bal:,.2f} USDT","OK")
            else:
                self.root.after(0,lambda:self.lbl_balance.config(text="$ ERROR"))
                self.log("Falha ao obter saldo","ERR")
        threading.Thread(target=_do,daemon=True).start()

    def _refresh_positions(self):
        def _do():
            pos=self.bridge.positions()
            self.root.after(0,lambda:self._render_positions(pos))
        threading.Thread(target=_do,daemon=True).start()

    def _render_positions(self,positions):
        for w in self.pos_frame.winfo_children(): w.destroy()
        if not positions:
            tk.Label(self.pos_frame,text="Sem posicoes abertas",
                     bg=C["bg3"],fg=C["text2"],font=("Courier New",8)).pack(pady=5)
            return
        for pos in positions:
            sym=pos.get("symbol","N/A"); side=pos.get("holdSide","N/A").upper()
            pnl=float(pos.get("unrealizedPL",0)); mark=float(pos.get("markPrice",0))
            total=float(pos.get("total",0)); liq=float(pos.get("liquidationPrice",0))
            lev=pos.get("leverage","─"); cp=C["green"] if pnl>=0 else C["red"]
            cs=C["green"] if side=="LONG" else C["red"]
            eng=get_engine()
            t_icon="~" if eng and sym in eng.trades and eng.trades[sym].trail_active else ""
            be_icon="=" if eng and sym in eng.trades and eng.trades[sym].breakeven else ""

            card=tk.Frame(self.pos_frame,bg=C["bg2"]); card.pack(fill="x",pady=2)
            # Barra lateral colorida espessa
            tk.Frame(card,bg=cs,width=5).pack(side="left",fill="y")
            inner=tk.Frame(card,bg=C["bg2"]); inner.pack(side="left",fill="x",expand=True,padx=(8,6),pady=4)

            # Linha 1: símbolo + badges
            top=tk.Frame(inner,bg=C["bg2"]); top.pack(fill="x")
            tk.Label(top,text=sym,bg=C["bg2"],fg=C["text"],
                     font=("Courier New",11,"bold")).pack(side="left")
            tk.Label(top,text=f" {lev}×",bg=C["bg2"],fg=C["text2"],
                     font=("Courier New",9)).pack(side="left")
            if t_icon: tk.Label(top,text=" TRAIL",bg=C["orange"],fg=C["bg"],
                                 font=("Courier New",7,"bold"),padx=3).pack(side="left",padx=2)
            if be_icon: tk.Label(top,text=" BE",bg=C["teal"],fg=C["bg"],
                                  font=("Courier New",7,"bold"),padx=3).pack(side="left",padx=2)
            # PnL à direita
            pnl_s=f"+{pnl:.4f}" if pnl>=0 else f"{pnl:.4f}"
            tk.Label(top,text=f"{pnl_s} U",bg=C["bg2"],fg=cp,
                     font=("Courier New",12,"bold")).pack(side="right")

            # Linha 2: side + mark + liquidação
            bot=tk.Frame(inner,bg=C["bg2"]); bot.pack(fill="x")
            tk.Label(bot,text=side,bg=C["bg2"],fg=cs,
                     font=("Courier New",10,"bold")).pack(side="left")
            tk.Label(bot,text=f"  {total:.0f} @ {mark:.4f}",
                     bg=C["bg2"],fg=C["text2"],font=("Courier New",9)).pack(side="left")
            if liq>0:
                tk.Label(bot,text=f"  LIQ:{liq:.4f}",bg=C["bg2"],fg=C["red"],
                         font=("Courier New",8)).pack(side="left")

    def _render_history(self,history):
        """Renderiza historico de trades — mostra ultimas 8 operacoes"""
        for w in self.hist_frame.winfo_children(): w.destroy()
        if not history:
            tk.Label(self.hist_frame,text="Sem historico ainda",
                     bg=C["bg3"],fg=C["text2"],font=("Courier New",8)).pack(pady=5)
            return
        for rec in reversed(history[-8:]):
            won=rec.pnl_usdt>0; col=C["green"] if won else C["red"]
            icon="▲" if won else "▼"
            age_h=rec.age_hours()
            age_str=(f"{age_h*60:.0f}m" if age_h<1 else
                     f"{age_h:.1f}h"   if age_h<24 else
                     f"{age_h/24:.1f}d")

            row=tk.Frame(self.hist_frame,bg=C["bg2"]); row.pack(fill="x",pady=2)
            tk.Frame(row,bg=col,width=5).pack(side="left",fill="y")
            tk.Label(row,text=f" {icon}",bg=C["bg2"],fg=col,
                     font=("Courier New",10,"bold")).pack(side="left")
            tk.Label(row,text=f"{rec.symbol}",bg=C["bg2"],fg=C["text"],
                     font=("Courier New",10,"bold")).pack(side="left")
            tk.Label(row,text=f" {rec.side.upper()} {rec.mode}",
                     bg=C["bg2"],fg=C["text2"],font=("Courier New",8)).pack(side="left")
            pnl_s=f"+{rec.pnl_usdt:.4f}" if won else f"{rec.pnl_usdt:.4f}"
            tk.Label(row,text=pnl_s+" U",bg=C["bg2"],fg=col,
                     font=("Courier New",10,"bold")).pack(side="right",padx=6)
            tk.Label(row,text=age_str,bg=C["bg2"],fg=C["text2"],
                     font=("Courier New",8)).pack(side="right")

    def _update_dashboard(self):
        """Atualiza painel de balanco 24h"""
        eng=get_engine()
        if not eng: return
        m=eng.metrics
        h24=m.last_24h; total=len(h24)
        wins=m.wins_24h; losses=m.losses_24h
        pnl=m.pnl_24h
        wr=wins/total*100 if total else 0

        # KPIs
        self.lbl_trades_24h.config(text=str(total) if total else "─")
        wr_col=C["green"] if wr>=50 else (C["orange"] if wr>=40 else C["red"])
        self.lbl_wr_24h.config(text=f"{wr:.0f}%" if total else "─",fg=wr_col)
        pnl_col=C["green"] if pnl>=0 else C["red"]
        pnl_s=(f"+{pnl:.2f}" if pnl>=0 else f"{pnl:.2f}")+" U"
        self.lbl_pnl_24h.config(text=pnl_s if total else "─",fg=pnl_col)

        # Barra visual proporcional
        if total>0:
            w_pct=wins/total
            # Usar place para proporcional dentro do bar_frame
            bw=self.bar_frame.winfo_width() or 200
            self.bar_win.place(x=0,y=0,width=int(bw*w_pct),height=10)
            self.bar_loss.place(x=int(bw*w_pct),y=0,width=int(bw*(1-w_pct)),height=10)
        else:
            self.bar_win.place_forget(); self.bar_loss.place_forget()

        # Contadores
        self.lbl_wins.config(text=f"Wins: {wins}")
        self.lbl_losses.config(text=f"Losses: {losses}")

        # Metricas secundarias
        dd_col=C["red"] if m.max_dd>0.03 else (C["orange"] if m.max_dd>0.01 else C["text2"])
        self.lbl_dd.config(text=f"MaxDD: {m.max_dd*100:.1f}%",fg=dd_col)
        rr_col=C["green"] if m.avg_rr>=1.5 else (C["orange"] if m.avg_rr>=1.0 else C["text2"])
        self.lbl_rr.config(text=f"R:R: {m.avg_rr:.2f}",fg=rr_col)

        # Atualizar topbar WR
        self.lbl_wr.config(text=f"WR:{wr:.0f}%" if total else "WR:─",fg=wr_col)

        # Fase de capital atual
        try:
            bal = self.bridge.balance() or 0
            ph_risk, ph_max, ph_label = get_capital_phase(bal)
            prox = next(((hi, r) for lo,hi,r,mo,lb in CAPITAL_PHASES if lo<=bal<hi), None)
            if prox:
                falta = prox[0] - bal
                prox_txt = f"→ ${prox[0]:.0f} faltam ${falta:.2f}"
            else:
                prox_txt = "máximo atingido"
            self.lbl_fase.config(text=ph_label,fg=C["gold2"])
            self.lbl_fase_risk.config(
                text=f"Risco:{ph_risk*100:.1f}%  Max:{ph_max}pos  {prox_txt}",
                fg=C["teal"])
        except: pass

        # Renderizar historico
        self._render_history(m.history)

    def _set_period(self,p):
        self.cur_period.set(p)
        for per in ["1m","5m","15m","1h","4h"]:
            b=getattr(self,f"_pbtn_{per}",None)
            if b: b.config(bg=C["gold"] if per==p else C["bg3"],fg=C["bg"] if per==p else C["text2"])
        self._refresh_chart()

    def _refresh_chart(self):
        sym=self.cur_symbol.get(); per=self.cur_period.get()
        self._set_status(f"Carregando {sym} {per}...")
        def _do():
            bv=0.0; av=0.0  # inicializar antes do try
            try:
                t=self.bridge.ticker(sym)
                if t and isinstance(t,dict):
                    last=float(t.get("last",t.get("lastPr","0")) or 0)
                    bid =float(t.get("bid", t.get("bidPr","0"))  or 0)
                    ask =float(t.get("ask", t.get("askPr","0"))  or 0)
                    bv=bid; av=ask
                    lv=last
                    self.root.after(0,lambda lv=lv,bv=bv,av=av:
                        self.lbl_ticker.config(text=f"{lv:,.4f}  B:{bv:,.4f}  A:{av:,.4f}"))
                    if bid>0 and ask>0:
                        sn=calc_spread_net(bid,ask,SC_TP,SC_SL)
                        txt=f"SPREAD:{sn.raw*100:.3f}% {'OK' if sn.viable else 'RUIM'} R:R:{sn.rr:.2f}"
                        col=C["green"] if sn.viable else C["orange"]
                        self.root.after(0,lambda txt=txt,col=col:self.lbl_spread.config(text=txt,fg=col))
            except: pass
            candles=self.bridge.candles(sym,per,100)
            self.root.after(0,lambda c=candles,b=bv,a=av:self._update_chart(c,sym,per,b,a))
        threading.Thread(target=_do,daemon=True).start()

    def _update_chart(self,candles,sym,per,bid=0.0,ask=0.0):
        draw_candles(self.ax_c,self.ax_v,candles,sym,per,bid,ask)
        try:
            self.fig.tight_layout(pad=0.5)
        except Exception:
            pass
        self.canvas.draw_idle()
        spr = f"  SPR:{(ask-bid)/bid*100:.3f}%" if bid>0 and ask>0 else ""
        self._set_status(f"{sym} {per}  •  {len(candles)} candles{spr}  •  {_brt_str('%H:%M:%S')} BRT")

    def _start_bg_threads(self):
        threading.Thread(target=self._bg_bridge_watcher,daemon=True).start()
        threading.Thread(target=self._bg_chart_refresh,  daemon=True).start()
        threading.Thread(target=self._bg_pos_refresh,    daemon=True).start()
        self._tick()

    def _bg_bridge_watcher(self):
        while True:
            online=self.bridge.health()
            col=C["teal"] if online else C["red"]; lbl="BRIDGE ON" if online else "BRIDGE OFF"
            self.root.after(0,lambda c=col,l=lbl:self.lbl_bridge.config(text=l,fg=c))
            time.sleep(5)

    def _bg_chart_refresh(self):
        time.sleep(3)
        while True:
            if self.bridge.health(): self.root.after(0,self._refresh_chart)
            time.sleep(min(PERIODS.get(self.cur_period.get(),300),30))

    def _bg_pos_refresh(self):
        time.sleep(5)
        while True:
            if self.auto_active or (get_engine() and get_engine().running):
                self._refresh_positions()
                self.root.after(0,self._update_dashboard)
            time.sleep(10)

    def _tick(self):
        self.lbl_time.config(text=_brt_str("  %Y-%m-%d  %H:%M:%S  ") + " BRT")
        self._flush_logs(); self.root.after(250,self._tick)

    def _on_close(self):
        self.auto_active=False; stop_engine()
        if self.bridge_proc:
            try: self.bridge_proc.terminate()
            except: pass
        self.root.destroy()

    def run(self):
        self.log("◈ TMIDAS PRO v3.0 iniciado","ACT")
        self.log("Spread Net | OCO | Trailing Dinamico | ADX | StochRSI | Confluencia","INFO")
        self.log("▶ Clique em INICIAR SISTEMA COMPLETO para comecar","INFO")
        self.root.mainloop()

if __name__ == "__main__":
    app = TMIDASPro()
    app.run()
