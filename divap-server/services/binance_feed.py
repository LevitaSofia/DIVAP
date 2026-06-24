import asyncio
import logging
import pandas as pd
from binance import AsyncClient, BinanceSocketManager

import config
from core.divap import DIVAPAnalyzer
from services.database import save_signal
from services.telegram_alert import send_telegram

logger = logging.getLogger("divap")

# Estado em memória: últimos sinais por (symbol_timeframe)
latest_signals: dict = {}          # chave -> lista de dicts
last_seen:      dict = {}          # chave -> "timestamp_side" do último sinal emitido
stream_status:  dict = {}          # chave -> "ok" | "error" | "connecting"


async def build_df(klines: list) -> pd.DataFrame:
    df = pd.DataFrame(klines, columns=[
        "open_time", "open", "high", "low", "close", "volume",
        "close_time", "qav", "trades", "tbav", "tbqv", "ignore",
    ])
    df = df[["open_time", "open", "high", "low", "close", "volume"]].copy()
    for col in ("open", "high", "low", "close", "volume"):
        df[col] = df[col].astype(float)
    df.index = pd.to_datetime(df["open_time"], unit="ms")
    df.drop(columns=["open_time"], inplace=True)
    return df


async def run_analysis(client: AsyncClient, symbol: str, interval: str):
    """Busca candles e roda o DIVAP. Retorna último sinal novo (ou None)."""
    key      = f"{symbol}_{interval}"
    analyzer = DIVAPAnalyzer(config.DIVAP)

    klines = await client.get_klines(symbol=symbol, interval=interval, limit=config.CANDLES_LIMIT)
    df     = await build_df(klines)
    signals = analyzer.analyze(df, symbol=symbol, timeframe=interval)

    if not signals:
        return None

    latest  = signals[-1]
    sig_key = f"{latest.timestamp}_{latest.side}"

    if last_seen.get(key) == sig_key:
        return None  # já enviamos esse sinal

    # Não re-alerta se o sinal já foi resolvido (TP ou STOP atingido nos candles seguintes)
    if latest.outcome != "PENDENTE":
        return None

    last_seen[key] = sig_key
    return latest


async def monitor_symbol(symbol: str, interval: str):
    key = f"{symbol}_{interval}"
    stream_status[key] = "connecting"

    while True:
        client = None
        try:
            client = await AsyncClient.create(config.BINANCE_API_KEY, config.BINANCE_SECRET)
            bm     = BinanceSocketManager(client)
            stream_status[key] = "ok"
            logger.info(f"Stream iniciado: {symbol} {interval}")

            async with bm.kline_socket(symbol=symbol, interval=interval) as stream:
                while True:
                    msg   = await stream.recv()
                    kline = msg.get("k", {})

                    if not kline.get("x"):  # candle ainda aberto
                        continue

                    logger.debug(f"Candle fechado: {symbol} {interval}")
                    latest = await run_analysis(client, symbol, interval)

                    if latest is None:
                        continue

                    sig_dict = latest.to_dict()
                    rec_id   = save_signal(sig_dict)
                    sig_dict["db_id"] = rec_id

                    # Guarda em memória (últimos 20 por stream)
                    latest_signals.setdefault(key, []).insert(0, sig_dict)
                    latest_signals[key] = latest_signals[key][:20]

                    logger.info(f"SINAL [{symbol} {interval}]: {latest.side} @ {latest.entrada}")

                    await send_telegram(config.TELEGRAM_TOKEN, config.TELEGRAM_CHAT_ID, latest.telegram_msg())

        except asyncio.CancelledError:
            logger.info(f"Stream cancelado: {symbol} {interval}")
            break
        except Exception as exc:
            stream_status[key] = "error"
            logger.error(f"Erro no feed {symbol} {interval}: {exc}")
            await asyncio.sleep(15)
        finally:
            if client:
                try:
                    await client.close_connection()
                except Exception:
                    pass
