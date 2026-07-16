"""
main.py — точка входа. Запуск: python main.py
"""
import asyncio
import logging

from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.types import (
    BotCommand,
    BotCommandScopeAllPrivateChats,
    BotCommandScopeAllGroupChats,
)

from config import BOT_TOKEN
import database as db
from handlers import router
from security import ThrottlingMiddleware

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
)
logger = logging.getLogger(__name__)

# Команды для синего меню Telegram. Список отражает то, что реально
# реализовано в этом заходе (см. README про то, что ещё в очереди).
BOT_COMMANDS: list[BotCommand] = [
    BotCommand(command="start", description="🚀 Начать игру / открыть меню"),
    BotCommand(command="lore", description="📖 Книга лора Расколотого Ядра"),
    BotCommand(command="prof", description="📊 Профиль персонажа"),
    BotCommand(command="donate", description="🌌 Нулевой Магазин (Zero-Shop)"),
]


async def _setup_bot_commands(bot: Bot) -> None:
    await bot.set_my_commands(BOT_COMMANDS, scope=BotCommandScopeAllPrivateChats())
    await bot.set_my_commands(BOT_COMMANDS, scope=BotCommandScopeAllGroupChats())
    logger.info("Меню команд Telegram настроено (%d команд, 2 области видимости).", len(BOT_COMMANDS))


async def main() -> None:
    await db.init_db()

    bot = Bot(
        token=BOT_TOKEN,
        default=DefaultBotProperties(parse_mode=ParseMode.HTML),
    )
    dp = Dispatcher()
    dp.callback_query.middleware(ThrottlingMiddleware())
    dp.include_router(router)

    await _setup_bot_commands(bot)

    logger.info("Pixel Factory: Shattered Core запускается...")
    await bot.delete_webhook(drop_pending_updates=True)
    await dp.start_polling(bot)


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except (KeyboardInterrupt, SystemExit):
        logger.info("Бот остановлен.")
