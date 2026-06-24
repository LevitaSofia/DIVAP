import asyncio
import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

import config
from core.divap import DIVAPAnalyzer
from services.binance_feed import (
    build_df, latest_signals as bnb_signals,
    monitor_symbol, stream_status as bnb_status,
)
from services.mt5_feed import (
    latest_signals as mt5_signals, monitor_mt5_symbol,
    stream_status as mt5_status, mt5_startup,
)
from services.yfinance_feed import (
    latest_signals as yf_signals, monitor_yf_symbol,
    stream_status as yf_status,
)
from services.database import count_signals, get_recent_signals, init_db, save_signal
from services.telegram_alert import send_telegram

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("divap")

_bg_tasks: list = []


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    logger.info("Banco inicializado")

    # ── Binance streams ──────────────────────────────────────────
    for symbol in config.SYMBOLS:
        for tf in config.TIMEFRAMES:
            t = asyncio.create_task(monitor_symbol(symbol, tf))
            _bg_tasks.append(t)
    logger.info(f"Binance: {config.SYMBOLS} × {config.TIMEFRAMES}")

    # ── MT5 / B3 streams ────────────────────────────────────────
    if config.MT5_ENABLED:
        mt5_ok = await mt5_startup()   # conecta UMA vez
        if mt5_ok:
            for symbol in config.MT5_SYMBOLS:
                for tf in config.MT5_TIMEFRAMES:
                    t = asyncio.create_task(monitor_mt5_symbol(symbol, tf))
                    _bg_tasks.append(t)
            logger.info(f"MT5/B3: {config.MT5_SYMBOLS} × {config.MT5_TIMEFRAMES}")
        else:
            logger.error("MT5 não conectou — verifique se o MetaTrader 5 está ABERTO e as credenciais no .env")
    else:
        logger.info("MT5 desabilitado (MT5_ENABLED=false no .env)")

    # ── yFinance / B3 (sem MT5) ─────────────────────────────────
    if config.YF_ENABLED:
        for symbol in config.YF_SYMBOLS:
            for tf in config.YF_TIMEFRAMES:
                t = asyncio.create_task(monitor_yf_symbol(symbol, tf))
                _bg_tasks.append(t)
        logger.info(f"yFinance/B3: {config.YF_SYMBOLS} × {config.YF_TIMEFRAMES}")
    else:
        logger.info("yFinance desabilitado (YF_ENABLED=false no .env)")

    yield

    for t in _bg_tasks:
        t.cancel()
    await asyncio.gather(*_bg_tasks, return_exceptions=True)


app = FastAPI(title="DIVAP PRO", version="2.0", lifespan=lifespan)

static_dir = Path(__file__).parent / "static"
static_dir.mkdir(exist_ok=True)
app.mount("/static", StaticFiles(directory=static_dir), name="static")


# ─────────────────────────────────────────────────────────────
# Dashboard
# ─────────────────────────────────────────────────────────────
@app.get("/", response_class=HTMLResponse)
async def dashboard():
    index = static_dir / "index.html"
    if not index.exists():
        return HTMLResponse("<h1>index.html não encontrado em static/</h1>", status_code=404)
    return HTMLResponse(index.read_text(encoding="utf-8"))


# ─────────────────────────────────────────────────────────────
# API
# ─────────────────────────────────────────────────────────────
@app.get("/api/signals")
async def api_signals(limit: int = 50):
    """Últimos N sinais do banco de dados."""
    return get_recent_signals(limit)


@app.get("/api/status")
async def api_status():
    """Status dos streams e estatísticas gerais."""
    all_status  = {**bnb_status, **mt5_status, **yf_status}
    all_signals = {**bnb_signals, **mt5_signals, **yf_signals}
    return {
        "binance":    {"symbols": config.SYMBOLS,     "timeframes": config.TIMEFRAMES},
        "mt5_b3":     {"symbols": config.MT5_SYMBOLS, "timeframes": config.MT5_TIMEFRAMES,
                       "enabled": config.MT5_ENABLED},
        "yfinance_b3": {"symbols": config.YF_SYMBOLS, "timeframes": config.YF_TIMEFRAMES,
                        "enabled": config.YF_ENABLED},
        "stream_status": all_status,
        "total_db":      count_signals(),
        "in_memory":     {k: len(v) for k, v in all_signals.items()},
    }


@app.get("/api/analyze/{symbol}/{timeframe}")
async def api_analyze(symbol: str, timeframe: str):
    """
    Análise sob demanda: busca 500 candles da Binance e roda o DIVAP.
    Exemplo: /api/analyze/BTCUSDT/1h
    """
    from binance import AsyncClient
    sym = symbol.upper()
    try:
        client  = await AsyncClient.create(config.BINANCE_API_KEY, config.BINANCE_SECRET)
        klines  = await client.get_klines(symbol=sym, interval=timeframe, limit=config.CANDLES_LIMIT)
        df      = await build_df(klines)
        await client.close_connection()
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Erro Binance: {exc}")

    analyzer = DIVAPAnalyzer(config.DIVAP)
    signals  = analyzer.analyze(df, symbol=sym, timeframe=timeframe)

    return {
        "symbol":      sym,
        "timeframe":   timeframe,
        "candles":     len(df),
        "total_sinais": len(signals),
        "signals":     [s.to_dict() for s in signals],
        "last_signal": signals[-1].to_dict() if signals else None,
    }


@app.get("/api/analyze-mt5/{symbol}/{timeframe}")
async def api_analyze_mt5(symbol: str, timeframe: str):
    """
    Análise sob demanda via MT5.
    Exemplo: /api/analyze-mt5/PETR4/1h
    MT5 precisa estar aberto e configurado no .env.
    """
    if not config.MT5_ENABLED:
        raise HTTPException(status_code=400, detail="MT5_ENABLED=false no .env")
    from functools import partial
    from services.mt5_feed import _fetch_candles_sync, mt5_startup
    await mt5_startup()
    loop = asyncio.get_event_loop()
    try:
        df = await loop.run_in_executor(
            None, partial(_fetch_candles_sync, symbol.upper(), timeframe, config.CANDLES_LIMIT)
        )
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Erro MT5: {exc}")

    analyzer = DIVAPAnalyzer(config.DIVAP)
    signals  = analyzer.analyze(df, symbol=symbol.upper(), timeframe=timeframe)

    return {
        "symbol":       symbol.upper(),
        "timeframe":    timeframe,
        "source":       "MT5/B3",
        "candles":      len(df),
        "total_sinais": len(signals),
        "signals":      [s.to_dict() for s in signals],
        "last_signal":  signals[-1].to_dict() if signals else None,
    }


@app.get("/api/analyze-yf/{symbol}/{timeframe}")
async def api_analyze_yf(symbol: str, timeframe: str):
    """
    Análise sob demanda via yFinance (sem MT5).
    Exemplo: /api/analyze-yf/PETR4/1h
    """
    from functools import partial
    from services.yfinance_feed import _fetch_sync
    loop = asyncio.get_event_loop()
    try:
        df = await loop.run_in_executor(
            None, partial(_fetch_sync, symbol.upper(), timeframe, config.CANDLES_LIMIT)
        )
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Erro yFinance: {exc}")

    analyzer = DIVAPAnalyzer(config.DIVAP)
    signals  = analyzer.analyze(df, symbol=symbol.upper(), timeframe=timeframe)

    return {
        "symbol":       symbol.upper(),
        "timeframe":    timeframe,
        "source":       "yFinance/B3",
        "candles":      len(df),
        "total_sinais": len(signals),
        "signals":      [s.to_dict() for s in signals],
        "last_signal":  signals[-1].to_dict() if signals else None,
    }


@app.post("/api/test-telegram")
async def api_test_telegram():
    """Envia mensagem de teste para o Telegram configurado."""
    ok = await send_telegram(
        config.TELEGRAM_TOKEN,
        config.TELEGRAM_CHAT_ID,
        "✅ *DIVAP PRO* — Telegram conectado com sucesso!",
    )
    if ok:
        return {"status": "enviado"}
    raise HTTPException(status_code=500, detail="Falha ao enviar — verifique TOKEN e CHAT_ID no .env")
