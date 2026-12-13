import asyncio
import json
import logging
import os
from urllib.request import Request, urlopen

logger = logging.getLogger(__name__)


def _send_heartbeat(url: str, token: str, bot: str) -> None:
    payload = json.dumps({"bot": bot}).encode("utf-8")
    request = Request(
        url,
        data=payload,
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
            "User-Agent": "AadiXBotHeartbeat/1.0",
        },
        method="POST",
    )
    with urlopen(request, timeout=4) as response:
        if response.status < 200 or response.status >= 300:
            raise RuntimeError(f"Heartbeat endpoint returned HTTP {response.status}")


async def heartbeat_loop(bot: str, interval: int = 60) -> None:
    """Report process liveness independently; failures never stop the bot."""
    url = os.getenv("STATUS_HEARTBEAT_URL", "").strip()
    token = os.getenv("STATUS_HEARTBEAT_TOKEN", "").strip()
    if not url or not token:
        logger.info("Status heartbeat is disabled (configuration missing).")
        return

    while True:
        try:
            await asyncio.to_thread(_send_heartbeat, url, token, bot)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            logger.debug("Status heartbeat failed; bot continues normally: %s", exc)
        await asyncio.sleep(interval)
