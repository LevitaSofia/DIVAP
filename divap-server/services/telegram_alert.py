import logging
import httpx

logger = logging.getLogger("divap")


async def send_telegram(token: str, chat_id: str, text: str) -> bool:
    if not token or not chat_id:
        logger.warning("Telegram não configurado — TOKEN ou CHAT_ID ausente")
        return False
    url     = f"https://api.telegram.org/bot{token}/sendMessage"
    payload = {"chat_id": chat_id, "text": text, "parse_mode": "Markdown"}
    try:
        async with httpx.AsyncClient(timeout=10) as client:
            resp = await client.post(url, json=payload)
            resp.raise_for_status()
            logger.info(f"Telegram OK ({resp.status_code})")
            return True
    except Exception as exc:
        logger.error(f"Telegram erro: {exc}")
        return False
