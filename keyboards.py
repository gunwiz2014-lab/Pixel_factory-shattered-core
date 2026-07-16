"""
keyboards.py — inline-клавиатуры. Zero-flood: никаких reply-клавиатур с
текстовым вводом там, где можно обойтись кнопками (кроме прямо оговорённых
в ТЗ мест — ввод имени персонажа, ник получателя письма и т.п.).
"""
from aiogram.types import InlineKeyboardMarkup
from aiogram.utils.keyboard import InlineKeyboardBuilder

import config as cfg


def _add_nav_row(b: InlineKeyboardBuilder) -> None:
    b.row()
    b.button(text="⬅️ В Главное Меню", callback_data="nav:home")
    b.button(text="❌ Закрыть", callback_data="nav:close")


# ---------------------------------------------------------------------------
# Онбординг: лор → раса → имя
# ---------------------------------------------------------------------------
def lore_intro_kb(page: int, total: int) -> InlineKeyboardMarkup:
    b = InlineKeyboardBuilder()
    if page < total:
        b.button(text="📜 Читать далее", callback_data=f"onboard:lore:{page + 1}")
    else:
        b.button(text="🧬 Выбрать расу", callback_data="onboard:race_menu")
    return b.as_markup()


def lore_book_kb(page: int, total: int) -> InlineKeyboardMarkup:
    """Клавиатура для /lore — доступна в любой момент, с полной пагинацией."""
    b = InlineKeyboardBuilder()
    if page > 1:
        b.button(text="⬅️ Назад", callback_data=f"lore:page:{page - 1}")
    b.button(text=f"Стр. {page}/{total}", callback_data="lore:noop")
    if page < total:
        b.button(text="Вперёд ➡️", callback_data=f"lore:page:{page + 1}")
    b.adjust(3)
    _add_nav_row(b)
    return b.as_markup()


def race_choice_kb() -> InlineKeyboardMarkup:
    b = InlineKeyboardBuilder()
    for key, info in cfg.RACES.items():
        b.button(text=info["name"], callback_data=f"onboard:race:{key}")
    b.adjust(2)
    return b.as_markup()


# ---------------------------------------------------------------------------
# Главный хаб
# ---------------------------------------------------------------------------
def hub_kb() -> InlineKeyboardMarkup:
    b = InlineKeyboardBuilder()
    b.button(text="📊 Профиль", callback_data="prof:show")
    b.button(text="🎣 Рыбалка", callback_data="fish:menu")
    b.button(text="🔨 Крафт", callback_data="craft:menu")
    b.button(text="🎒 Инвентарь", callback_data="inv:all")
    b.button(text="🌌 Zero-Shop", callback_data="zeroshop:menu")
    b.button(text="🗳️ Голосовать", callback_data="vote:menu")
    b.button(text="📬 Почта", callback_data="mail:menu")
    b.button(text="🤝 Обмен", callback_data="trade:menu")
    b.button(text="📖 Лор", callback_data="lore:page:1")
    b.adjust(2)
    b.row()
    b.button(text="❌ Закрыть", callback_data="nav:close")
    return b.as_markup()


def inventory_categories_kb() -> InlineKeyboardMarkup:
    b = InlineKeyboardBuilder()
    b.button(text="🧱 Материалы", callback_data="inv:material")
    b.button(text="⚔️ Снаряжение", callback_data="inv:gear")
    b.button(text="🧪 Расходники", callback_data="inv:consumable")
    b.button(text="📦 Прочее", callback_data="inv:item")
    b.adjust(2)
    _add_nav_row(b)
    return b.as_markup()


# ---------------------------------------------------------------------------
# Zero-Shop
# ---------------------------------------------------------------------------
def zero_shop_kb() -> InlineKeyboardMarkup:
    b = InlineKeyboardBuilder()
    for key, item in cfg.ZERO_SHOP_ITEMS.items():
        b.button(text=f"{item['name']} — {item['cost']} 🌌", callback_data=f"zeroshop:buy:{key}")
    b.button(text="⭐ Купить Zero-коины за Stars", callback_data="zeroshop:packages")
    b.adjust(1)
    _add_nav_row(b)
    return b.as_markup()


def zero_packages_kb() -> InlineKeyboardMarkup:
    b = InlineKeyboardBuilder()
    for key, pack in cfg.ZERO_COIN_PACKAGES.items():
        b.button(text=pack["label"], callback_data=f"zeroshop:pay:{key}")
    b.adjust(1)
    _add_nav_row(b)
    return b.as_markup()


# ---------------------------------------------------------------------------
# Голосование за проект
# ---------------------------------------------------------------------------
def vote_menu_kb(can_vote: bool) -> InlineKeyboardMarkup:
    b = InlineKeyboardBuilder()
    if can_vote:
        b.button(text="🗳️ Проголосовать за проект", callback_data="vote:cast")
    _add_nav_row(b)
    return b.as_markup()


# ---------------------------------------------------------------------------
# Рыбалка
# ---------------------------------------------------------------------------
def fishing_menu_kb() -> InlineKeyboardMarkup:
    b = InlineKeyboardBuilder()
    b.button(text="🎣 Забросить удочку", callback_data="fish:cast")
    _add_nav_row(b)
    return b.as_markup()


def fishing_qte_kb() -> InlineKeyboardMarkup:
    b = InlineKeyboardBuilder()
    b.button(text="🎣 ПОДСЕЧКА!", callback_data="fish:hook")
    return b.as_markup()


# ---------------------------------------------------------------------------
# Крафт
# ---------------------------------------------------------------------------
def craft_menu_kb() -> InlineKeyboardMarkup:
    b = InlineKeyboardBuilder()
    for key, recipe in cfg.CRAFT_RECIPES.items():
        b.button(text=f"🔨 {recipe['name']}", callback_data=f"craft:make:{key}")
    b.adjust(1)
    _add_nav_row(b)
    return b.as_markup()


# ---------------------------------------------------------------------------
# Экипировка
# ---------------------------------------------------------------------------
def equip_toggle_kb(item_type: str, item_id: str, equipped: bool) -> InlineKeyboardMarkup:
    b = InlineKeyboardBuilder()
    if equipped:
        b.button(text="❌ Снять", callback_data=f"equip:off:{item_type}:{item_id}")
    else:
        b.button(text="✅ Экипировать", callback_data=f"equip:on:{item_type}:{item_id}")
    return b.as_markup()


# ---------------------------------------------------------------------------
# Underwater survival controls
# ---------------------------------------------------------------------------
def underwater_kb(has_oxygen_tank: bool) -> InlineKeyboardMarkup:
    b = InlineKeyboardBuilder()
    b.button(text="🫧 Всплыть на поверхность", callback_data="water:surface")
    if has_oxygen_tank:
        b.button(text="🎒 Использовать Акваланг", callback_data="water:use_tank")
    b.adjust(1)
    _add_nav_row(b)
    return b.as_markup()


# ---------------------------------------------------------------------------
# Групповые дропы
# ---------------------------------------------------------------------------
def group_drop_kb(drop_id: int) -> InlineKeyboardMarkup:
    b = InlineKeyboardBuilder()
    b.button(text="🔓 Взломать замок", callback_data=f"drop:claim:{drop_id}")
    return b.as_markup()


# ---------------------------------------------------------------------------
# Подписка на канал
# ---------------------------------------------------------------------------
def channel_lock_kb() -> InlineKeyboardMarkup:
    b = InlineKeyboardBuilder()
    b.button(text="📢 Подписаться на канал", url=cfg.CHANNEL_URL)
    b.button(text="🔄 Проверить подписку", callback_data="check_subscription")
    b.adjust(1)
    return b.as_markup()
