import os
from dotenv import load_dotenv

load_dotenv()

BINANCE_API_KEY = os.getenv("BINANCE_API_KEY", "")
BINANCE_SECRET  = os.getenv("BINANCE_SECRET", "")

TELEGRAM_TOKEN   = os.getenv("TELEGRAM_TOKEN", "")
TELEGRAM_CHAT_ID = os.getenv("TELEGRAM_CHAT_ID", "")

# ── Binance (crypto) ──────────────────────────────────────────────────────────
SYMBOLS    = [s.strip() for s in os.getenv("SYMBOLS",    "BTCUSDT,ETHUSDT").split(",")]
TIMEFRAMES = [t.strip() for t in os.getenv("TIMEFRAMES", "1h,4h").split(",")]

# ── yFinance / B3 (sem MT5 — Yahoo Finance pública) ──────────────────────────
YF_ENABLED     = os.getenv("YF_ENABLED", "false").lower() == "true"
YF_SYMBOLS     = [s.strip() for s in os.getenv("YF_SYMBOLS",     "PETR4,VALE3").split(",")]
YF_TIMEFRAMES  = [t.strip() for t in os.getenv("YF_TIMEFRAMES",  "1h,4h").split(",")]

# ── MetaTrader 5 / B3 (ações) ─────────────────────────────────────────────────
MT5_ENABLED    = os.getenv("MT5_ENABLED", "false").lower() == "true"
_mt5_login_raw = os.getenv("MT5_LOGIN", "0")
MT5_LOGIN      = int(_mt5_login_raw) if _mt5_login_raw.isdigit() else _mt5_login_raw
MT5_PASSWORD   = os.getenv("MT5_PASSWORD", "")
MT5_SERVER     = os.getenv("MT5_SERVER",   "")            # ex: "Genial-Real"
MT5_SYMBOLS    = [s.strip() for s in os.getenv("MT5_SYMBOLS",    "PETR4,VALE3,ITUB4").split(",")]
MT5_TIMEFRAMES = [t.strip() for t in os.getenv("MT5_TIMEFRAMES", "1h,4h").split(",")]
MT5_POLL_SEC   = int(os.getenv("MT5_POLL_SEC", "60"))     # intervalo de polling (segundos)

DIVAP = {
    "rsi_period":      int(os.getenv("RSI_PERIOD",      "14")),
    "pivo_esquerda":   int(os.getenv("PIVO_ESQUERDA",   "5")),
    "pivo_direita":    int(os.getenv("PIVO_DIREITA",    "5")),
    "ema_period":      int(os.getenv("EMA_PERIOD",      "21")),
    "volume_period":   int(os.getenv("VOLUME_PERIOD",   "20")),
    "volume_mult":     float(os.getenv("VOLUME_MULT",   "1.0")),
    "fib_tol":         float(os.getenv("FIB_TOL",       "0.006")),
    "rr":              float(os.getenv("RR",             "2.0")),
    "buffer_stop_pct": float(os.getenv("BUFFER_STOP_PCT","0.001")),
    "exigir_volume":   os.getenv("EXIGIR_VOLUME",  "false").lower() == "true",
    "exigir_fib":      os.getenv("EXIGIR_FIB",     "false").lower() == "true",
    "exigir_padrao":   os.getenv("EXIGIR_PADRAO",  "false").lower() == "true",
    "exigir_ema":      os.getenv("EXIGIR_EMA",     "true").lower()  == "true",
}

CANDLES_LIMIT = 500
