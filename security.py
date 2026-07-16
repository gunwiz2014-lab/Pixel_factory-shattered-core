"""
security.py — жёсткая система безопасности Создателя + антифрод-мидлварь.

Ключевой принцип: роль 'creator' НИКОГДА не проверяется через БД (колонка
users.role='creator' — это только отображаемый бейдж). Единственная проверка
прав Создателя — сравнение user_id с config.CREATOR_ID, зашитым через
переменную окружения. Это специально дублирует данные из БД, чтобы
компрометация базы (SQL-инъекция, ручное редактирование) не могла выдать
чужому аккаунту права Создателя.
"""
import logging
import time
from typing import Any, Awaitable, Callable, Dict

from aiogram import BaseMiddleware
from aiogram.filters import BaseFilter
from aiogram.types import TelegramObject, Message, CallbackQuery, User

import config as cfg

logger = logging.getLogger(__name__)

# user_id -> [timestamps последних кликов] — для троттлинга в памяти процесса.
_click_history: Dict[int, list] = {}


class IsCreator(BaseFilter):
    """Фильтр для команд, доступных только Создателю.
    При провале — не просто отклоняет апдейт, а поднимает тихую тревогу:
    логирует и уведомляет CREATOR_ID, интрудеру показывает красивый отказ.
    Сама отправка алерта происходит в хендлере-перехватчике (см. handlers.py:
    on_creator_command_denied), а не здесь, поскольку BaseFilter не имеет
    доступа к Bot для отправки сообщений в некоторых версиях aiogram."""

    async def __call__(self, event: TelegramObject) -> bool:
        user: User | None = None
        if isinstance(event, Message):
            user = event.from_user
        elif isinstance(event, CallbackQuery):
            user = event.from_user
        if user is None:
            return False
        return user.id == cfg.CREATOR_ID


class ThrottlingMiddleware(BaseMiddleware):
    """Ограничивает клики по инлайн-кнопкам до THROTTLE_MAX_CLICKS_PER_SECOND
    в секунду на пользователя — простая защита от автокликеров/спама."""

    async def __call__(
        self,
        handler: Callable[[TelegramObject, Dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: Dict[str, Any],
    ) -> Any:
        if not isinstance(event, CallbackQuery):
            return await handler(event, data)

        user_id = event.from_user.id
        now = time.monotonic()
        history = _click_history.setdefault(user_id, [])

        # Оставляем только клики за последнюю секунду.
        history[:] = [t for t in history if now - t < 1.0]

        if len(history) >= cfg.THROTTLE_MAX_CLICKS_PER_SECOND:
            await event.answer("⏳ Слишком быстро! Помедленнее.", show_alert=False)
            return None

        history.append(now)
        return await handler(event, data)


def log_intrusion_attempt(user: User, command: str) -> None:
    logger.warning(
        "🚨 ПОПЫТКА ВЗЛОМА: @%s (ID: %s) пытался выполнить команду %s",
        user.username or "без_username",
        user.id,
        command,
    )


def build_intrusion_alert_text(user: User, command: str) -> str:
    username_part = f"@{user.username}" if user.username else f"id{user.id}"
    return (
        f"🚨 <b>ПОПЫТКА ВЗЛОМА!</b>\n\n"
        f"Юзер {username_part} (ID: <code>{user.id}</code>) "
        f"пытался выполнить команду <code>{command}</code>"
    )


def build_access_denied_box() -> str:
    return (
        "╭────────────────────────────────╮\n"
        "│  ⚠️ [ОШИБКА ДОСТУПА]\n"
        "│\n"
        "│  Эта команда подвластна только\n"
        "│  Создателю.\n"
        "╰────────────────────────────────╯"
    )
