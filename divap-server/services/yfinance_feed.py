"""
Feed de dados via yFinance (Yahoo Finance) — B3 / ações brasileiras.

Não requer nenhum software adicional instalado.
Símbolos B3 usam sufixo .SA  ex: PETR4 → PETR4.SA
Timeframe 4h é obtido resampleando candles de 1h.
"""
import asyncio
import logging
from functools import partial

import pandas as pd
import yfinance as yf

import config
from core.divap import DIVAPAnalyzer
from services.database import save_signal
from services.telegram_alert import send_telegram

logger = logging.getLogger("divap")

latest_signals: dict = {}
last_seen:      dict = {}
stream_status:  dict = {}

# yfinance não suporta "4h" direto → busca "1h" e resampla
_YF_INTERVAL = {
    "1m": "1m", "5m": "5m", "15m": "15m", "30m": "30m",
    "1h": "1h", "4h": "1h",   # 4h = resample de 1h
    "1d": "1d", "1w": "1wk",
}
_YF_PERIOD = {
    "1m": "5d", "5m": "60d", "15m": "60d", "30m": "60d",
    "1h": "2y", "4h": "2y",
    "1d": "5y", "1w": "10y",
}


def _add_sa(symbol: str) -> str:
    """Adiciona sufixo .SA para B3. Futuros (WINFUT/WDOFUT) são tratados separado."""
    s = symbol.upper()
    # Futuros B3 — yfinance usa formato diferente
    _futuros = {"WINFUT": "WIN=F.SA", "WDOFUT": "WDO=F.SA",
                "INDFUT": "IND=F.SA", "DOLFUT": "DOL=F.SA"}
    if s in _futuros:
        return _futuros[s]
    return s if s.endswith(".SA") else s + ".SA"


def _fetch_sync(symbol: str, tf_str: str, limit: int) -> pd.DataFrame:
    yf_sym   = _add_sa(symbol)
    interval = _YF_INTERVAL.get(tf_str, "1h")
    period   = _YF_PERIOD.get(tf_str, "2y")

    ticker = yf.Ticker(yf_sym)
    df = ticker.history(period=period, interval=interval, auto_adjust=True)

    if df.empty:
        raise RuntimeError(f"Sem dados: {yf_sym} ({interval})")

    df.columns = [c.lower() for c in df.columns]
    df = df[["open", "high", "low", "close", "volume"]].copy()

    # Remove timezone para compatibilidade com o restante do código
    if hasattr(df.index, "tz") and df.index.tz is not None:
        df.index = df.index.tz_convert("America/Sao_Paulo").tz_localize(None)

    # Resample 1h → 4h
    if tf_str == "4h":
        df = df.resample("4h", origin="start_day").agg({
            "open":   "first",
            "high":   "max",
            "low":    "min",
            "close":  "last",
            "volume": "sum",
        }).dropna()

    for col in ("open", "high", "low", "close", "volume"):
        df[col] = df[col].astype(float)

    return df.iloc[-limit:]


async def monitor_yf_symbol(symbol: str, tf_str: str):
    key      = f"YF:{symbol}_{tf_str}"
    analyzer = DIVAPAnalyzer(config.DIVAP)
    loop     = asyncio.get_event_loop()
    stream_status[key] = "ok"
    logger.info(f"yFinance monitor: {symbol} {tf_str}")

    last_bar_time = None

    while True:
        try:
            df = await loop.run_in_executor(
                None, partial(_fetch_sync, symbol, tf_str, config.CANDLES_LIMIT)
            )

            if len(df) < 2:
                await asyncio.sleep(config.MT5_POLL_SEC)
                continue

            # Penúltimo candle = último candle já fechado
            bar_time = df.index[-2]

            if last_bar_time is not None and bar_time == last_bar_time:
                await asyncio.sleep(config.MT5_POLL_SEC)
                continue

            last_bar_time = bar_time
            logger.debug(f"yF candle fechado: {symbol} {tf_str} @ {bar_time}")

            df_analysis = df.iloc[:-1]   # exclui candle atual (aberto)
            signals = analyzer.analyze(df_analysis, symbol=symbol, timeframe=tf_str)

            if not signals:
                await asyncio.sleep(config.MT5_POLL_SEC)
                continue

            latest  = signals[-1]
            sig_key = f"{latest.timestamp}_{latest.side}"

            if last_seen.get(key) == sig_key:
                await asyncio.sleep(config.MT5_POLL_SEC)
                continue

            # Sinal antigo (histórico) ou já resolvido → marca como visto, não alerta
            is_fresh = latest.bar_index >= len(df_analysis) - 3
            if not is_fresh or latest.outcome != "PENDENTE":
                last_seen[key] = sig_key   # evita re-processar no próximo ciclo
                await asyncio.sleep(config.MT5_POLL_SEC)
                continue

            last_seen[key] = sig_key
            sig_dict = latest.to_dict()
            sig_dict["source"] = "yFinance/B3"

            rec_id = save_signal(sig_dict)
            sig_dict["db_id"] = rec_id

            latest_signals.setdefault(key, []).insert(0, sig_dict)
            latest_signals[key] = latest_signals[key][:20]

            logger.info(f"SINAL yF [{symbol} {tf_str}]: {latest.side} @ {latest.entrada}")
            await send_telegram(config.TELEGRAM_TOKEN, config.TELEGRAM_CHAT_ID, latest.telegram_msg())

        except asyncio.CancelledError:
            break
        except Exception as exc:
            stream_status[key] = "error"
            logger.error(f"yFinance erro {symbol} {tf_str}: {exc}")
            await asyncio.sleep(60)

        await asyncio.sleep(config.MT5_POLL_SEC)
