import asyncio
import logging

from bot import create_bot_application
from shayari_store import ShayariStore
from status_heartbeat import heartbeat_loop
from userbot import start_all_configured_userbots, stop_all_userbots

logging.basicConfig(
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    level=logging.INFO,
)

# HTTP client INFO logs include full Telegram API URLs; keep bot tokens out of logs.
logging.getLogger("httpx").setLevel(logging.WARNING)
logging.getLogger("httpcore").setLevel(logging.WARNING)
logger = logging.getLogger(__name__)


async def run() -> None:
    _store = ShayariStore()
    _store.seed_from_pool_files(pools_dir="pools", added_by=0)
    bot_app = create_bot_application()

    await bot_app.initialize()
    await bot_app.start()
    await bot_app.updater.start_polling()

    await start_all_configured_userbots()

    logger.info("Aadi Userbot + Control Bot running.")
    heartbeat_task = asyncio.create_task(heartbeat_loop("userbot"))
    try:
        while True:
            await asyncio.sleep(3600)
    finally:
        heartbeat_task.cancel()
        await asyncio.gather(heartbeat_task, return_exceptions=True)
        await stop_all_userbots()
        await bot_app.updater.stop()
        await bot_app.stop()
        await bot_app.shutdown()


if __name__ == "__main__":
    asyncio.run(run())
