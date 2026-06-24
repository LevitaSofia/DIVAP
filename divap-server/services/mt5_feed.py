"""
Feed de dados via MetaTrader 5 (Banco Genial / B3).

MT5 Python API é síncrona → rodamos em thread pool para não bloquear asyncio.
O MT5 precisa estar ABERTO e logado antes de iniciar o servidor.
A conexão é feita UMA VEZ na inicialização e compartilhada por todos os símbolos.
"""
import asyncio
import logging
from datetime import datetime
from functools import partial

import pandas as pd

import config
from core.divap import DIVAPAnalyzer
from services.database import save_signal
from services.telegram_alert import send_telegram

logger = logging.getLogger("divap")

latest_signals: dict = {}
last_seen:      dict = {}
stream_status:  dict = {}

_TF_MAP:      dict = {}
_mt5_ready:   bool = False   # True depois que initialize() funcionou


# ── Setup inicial ──────────────────────────────────────────────────────────────

def _load_tf_map():
    global _TF_MAP
    try:
        import MetaTrader5 as mt5
        _TF_MAP = {
            "1m":  mt5.TIMEFRAME_M1,
            "5m":  mt5.TIMEFRAME_M5,
            "15m": mt5.TIMEFRAME_M15,
            "30m": mt5.TIMEFRAME_M30,
            "1h":  mt5.TIMEFRAME_H1,
            "4h":  mt5.TIMEFRAME_H4,
            "1d":  mt5.TIMEFRAME_D1,
            "1w":  mt5.TIMEFRAME_W1,
        }
    except ImportError:
        logger.error("MetaTrader5 não instalado — rode: pip install MetaTrader5")


def _mt5_initialize_once() -> bool:
    """
    Inicializa o terminal MT5 UMA vez.
    Deve ser chamado antes de iniciar os monitors.
    """
    global _mt5_ready
    import MetaTrader5 as mt5

    login_raw = config.MT5_LOGIN
    login_val = int(login_raw) if str(login_raw).isdigit() else login_raw

    ok = mt5.initialize(
        login=login_val,
        password=config.MT5_PASSWORD,
        server=config.MT5_SERVER,
    ) if login_val and login_val != 0 else mt5.initialize()

    if not ok:
        code, msg = mt5.last_error()
        logger.error(
            f"MT5 initialize falhou — código {code}: {msg}\n"
            f"  Verifique: 1) MetaTrader 5 está ABERTO?  "
            f"2) Login={login_val}  3) Servidor={config.MT5_SERVER}"
        )
        _mt5_ready = False
        return False

    info = mt5.account_info()
    if info:
        logger.info(
            f"MT5 conectado — conta {info.login} | {info.server} | "
            f"saldo {info.balance:.2f} {info.currency}"
        )
    else:
        logger.info("MT5 initialize OK (sem info de conta — pode ser demo sem login)")

    _mt5_ready = True
    return True


# ── Funções síncronas (rodam em thread executor) ───────────────────────────────

def _fetch_candles_sync(symbol: str, tf_str: str, limit: int) -> pd.DataFrame:
    import MetaTrader5 as mt5

    tf = _TF_MAP.get(tf_str)
    if tf is None:
        raise ValueError(f"Timeframe '{tf_str}' não suportado. Disponíveis: {list(_TF_MAP)}")

    rates = mt5.copy_rates_from_pos(symbol, tf, 0, limit)
    if rates is None or len(rates) == 0:
        code, msg = mt5.last_error()
        raise RuntimeError(f"Sem dados para {symbol} {tf_str} — erro MT5 {code}: {msg}")

    df = pd.DataFrame(rates)
    df["time"] = pd.to_datetime(df["time"], unit="s")
    df = df[["time", "open", "high", "low", "close", "tick_volume"]].copy()
    df = df.rename(columns={"tick_volume": "volume"})
    df.set_index("time", inplace=True)
    for col in ("open", "high", "low", "close", "volume"):
        df[col] = df[col].astype(float)
    return df


def _last_bar_time_sync(symbol: str, tf_str: str) -> datetime | None:
    import MetaTrader5 as mt5

    tf = _TF_MAP.get(tf_str)
    if tf is None:
        return None
    rates = mt5.copy_rates_from_pos(symbol, tf, 1, 1)
    if rates is None or len(rates) == 0:
        return None
    return pd.to_datetime(rates[0]["time"], unit="s").to_pydatetime()


# ── Startup único ──────────────────────────────────────────────────────────────

async def mt5_startup() -> bool:
    """Chama _mt5_initialize_once em thread pool. Retorna True se conectou."""
    _load_tf_map()
    loop = asyncio.get_event_loop()
    return await loop.run_in_executor(None, _mt5_initialize_once)


# ── Loop de monitoramento por símbolo ─────────────────────────────────────────

async def monitor_mt5_symbol(symbol: str, tf_str: str):
    """
    Polling loop: aguarda novo candle fechado e roda o DIVAP.
    Pressupõe que mt5_startup() já foi chamado com sucesso.
    """
    key      = f"MT5:{symbol}_{tf_str}"
    analyzer = DIVAPAnalyzer(config.DIVAP)
    loop     = asyncio.get_event_loop()

    if not _mt5_ready:
        stream_status[key] = "error"
        return

    stream_status[key] = "ok"
    logger.info(f"MT5 monitor: {symbol} {tf_str}")

    last_bar_time: datetime | None = None

    while True:
        try:
            bar_time = await loop.run_in_executor(
                None, partial(_last_bar_time_sync, symbol, tf_str)
            )

            if bar_time is None or bar_time == last_bar_time:
                await asyncio.sleep(config.MT5_POLL_SEC)
                continue

            last_bar_time = bar_time
            logger.debug(f"MT5 candle fechado: {symbol} {tf_str} @ {bar_time}")

            df = await loop.run_in_executor(
                None, partial(_fetch_candles_sync, symbol, tf_str, config.CANDLES_LIMIT)
            )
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
                last_seen[key] = sig_key
                await asyncio.sleep(config.MT5_POLL_SEC)
                continue

            last_seen[key] = sig_key
            sig_dict = latest.to_dict()
            sig_dict["source"] = "MT5/B3"

            rec_id = save_signal(sig_dict)
            sig_dict["db_id"] = rec_id

            latest_signals.setdefault(key, []).insert(0, sig_dict)
            latest_signals[key] = latest_signals[key][:20]

            logger.info(f"SINAL MT5 [{symbol} {tf_str}]: {latest.side} @ {latest.entrada}")
            await send_telegram(config.TELEGRAM_TOKEN, config.TELEGRAM_CHAT_ID, latest.telegram_msg())

        except asyncio.CancelledError:
            break
        except Exception as exc:
            stream_status[key] = "error"
            logger.error(f"MT5 erro {symbol} {tf_str}: {exc}")
            await asyncio.sleep(30)

        await asyncio.sleep(config.MT5_POLL_SEC)
