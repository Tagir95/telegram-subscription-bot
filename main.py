import asyncio

from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.fsm.storage.memory import MemoryStorage

from bot.config import BOT_TOKEN
from bot.db.engine import init_db
from bot.handlers import admin as admin_handlers
from bot.handlers import admin_panel as admin_panel_handlers
from bot.handlers import user as user_handlers
from bot.scheduler import create_scheduler
from bot.utils.logger import logger


async def main() -> None:
    logger.info("Starting bot...")

    await init_db()
    logger.info("Database initialized (migrations applied).")

    bot = Bot(
        token=BOT_TOKEN,
        default=DefaultBotProperties(parse_mode=ParseMode.HTML),
    )
    storage = MemoryStorage()
    dp = Dispatcher(storage=storage)

    # Admin panel router first (has IsAdmin filter)
    dp.include_router(admin_panel_handlers.router)
    # Payment confirm/reject router
    dp.include_router(admin_handlers.router)
    # User router last
    dp.include_router(user_handlers.router)

    scheduler = create_scheduler(bot)
    scheduler.start()
    logger.info("Scheduler started (checks every 2 hours).")

    logger.info("Bot is polling...")
    try:
        await dp.start_polling(bot, allowed_updates=dp.resolve_used_update_types())
    finally:
        scheduler.shutdown(wait=False)
        await bot.session.close()
        logger.info("Bot stopped.")


if __name__ == "__main__":
    asyncio.run(main())
