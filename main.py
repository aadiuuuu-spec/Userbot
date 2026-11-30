import asyncio
import logging

from bot import create_bot_application
from shayari_store import ShayariStore
from userbot import build_userbot_client

logging.basicConfig(
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    level=logging.INFO,
)
logger = logging.getLogger(__name__)


async def run() -> None:
    ShayariStore()
    bot_app = create_bot_application()
    userbot_client = build_userbot_client()

    await bot_app.initialize()
    await bot_app.start()
    await bot_app.updater.start_polling()

    if userbot_client:
        await userbot_client.start()
        logger.info("Userbot client started.")

    logger.info("Aadi Userbot + Control Bot running.")
    try:
        while True:
            await asyncio.sleep(3600)
    finally:
        if userbot_client and userbot_client.is_connected():
            await userbot_client.disconnect()
        await bot_app.updater.stop()
        await bot_app.stop()
        await bot_app.shutdown()


if __name__ == "__main__":
    asyncio.run(run())
