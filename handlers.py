"""
handlers.py — "Pixel Factory: Shattered Core".

Этот файл покрывает фундамент проекта в этом заходе: онбординг с
кинематографичным лором, выбор расы, главный хаб (zero-flood — все переходы
через edit_message_text), систему безопасности Создателя (IsCreator +
тихая тревога), Zero-Shop с оплатой через Telegram Stars, ежедневное
голосование за проект, рыбалку и крафт, channel-lock перед игровыми
действиями.

Трейды, почта, выборы Маршалов, вода/утопление, дуэли, рынок, дропы в чате
и staff-команды (/setrole, /ban, /give_*) архитектурно заложены в config.py
и database.py (таблицы/функции уже есть), но хендлеры для них — предмет
следующего захода, см. README.
"""
import html
import logging
import time
from typing import Optional

from aiogram import Router, F, Bot
from aiogram.filters import Command, CommandObject
from aiogram.types import (
    Message,
    CallbackQuery,
    LabeledPrice,
    PreCheckoutQuery,
    User,
)
from aiogram.utils.keyboard import InlineKeyboardBuilder

import config as cfg
import database as db
import economy as eco
import keyboards as kb
import ui
from security import IsCreator, log_intrusion_attempt, build_intrusion_alert_text, build_access_denied_box

logger = logging.getLogger(__name__)
router = Router(name="shattered_core")


# ---------------------------------------------------------------------------
# Вспомогательные функции
# ---------------------------------------------------------------------------
def _display_name(user: User) -> str:
    return user.username or user.full_name or str(user.id)


def _mention_html(user: User) -> str:
    name = html.escape(user.full_name or user.username or str(user.id))
    return f'<a href="tg://user?id={user.id}">{name}</a>'


async def _require_user(message: Message):
    user_id = message.from_user.id
    await db.create_user_if_not_exists(user_id, _display_name(message.from_user))
    return await db.get_user(user_id)


async def _creator_denied(event, bot: Bot, command: str) -> None:
    """Тихая тревога: логируем, шлём алерт Создателю в ЛС, интрудеру — отказ."""
    user = event.from_user
    log_intrusion_attempt(user, command)

    try:
        await bot.send_message(cfg.CREATOR_ID, build_intrusion_alert_text(user, command))
    except Exception:
        logger.error("Не удалось отправить тревогу CREATOR_ID (%s)", cfg.CREATOR_ID)

    denial_text = build_access_denied_box()
    if isinstance(event, CallbackQuery):
        await event.answer(denial_text, show_alert=True)
    else:
        await event.answer(denial_text)


def _needs_onboarding(user) -> bool:
    return not user["race"] or not user["character_name"]


# ---------------------------------------------------------------------------
# Channel-lock — проверка подписки перед игровыми действиями
# ---------------------------------------------------------------------------
async def _is_subscribed(bot: Bot, user_id: int) -> bool:
    try:
        member = await bot.get_chat_member(chat_id=cfg.CHANNEL_ID, user_id=user_id)
        return member.status not in ("left", "kicked")
    except Exception:
        # Если канал не настроен (плейсхолдер ID) или бот не админ там —
        # не блокируем игру из-за конфигурационной ошибки на деве.
        logger.warning("Не удалось проверить подписку на канал для user_id=%s", user_id)
        return True


def _channel_lock_text() -> str:
    return (
        "📢 <b>ДОСТУП ОГРАНИЧЕН!</b>\n"
        "─────────────────────────────\n"
        "Чтобы войти в сектора Расколотого Ядра и запустить свои фабрики, "
        "подпишись на наш официальный канал новостей! Там публикуются "
        "обновления, промокоды и спавны Мировых Боссов.\n"
        "─────────────────────────────"
    )


async def _enforce_channel_lock(callback: CallbackQuery, bot: Bot) -> bool:
    """Возвращает True, если доступ разрешён. Иначе сам рисует экран подписки."""
    if await _is_subscribed(bot, callback.from_user.id):
        return True
    await callback.message.edit_text(_channel_lock_text(), reply_markup=kb.channel_lock_kb())
    await callback.answer()
    return False


@router.callback_query(F.data == "check_subscription")
async def cb_check_subscription(callback: CallbackQuery, bot: Bot) -> None:
    if await _is_subscribed(bot, callback.from_user.id):
        await callback.answer("✅ Подписка подтверждена!", show_alert=True)
        await cb_nav_home(callback)
    else:
        await callback.answer("❌ Подписка не найдена. Подпишись и попробуй снова.", show_alert=True)


# ---------------------------------------------------------------------------
# Универсальная навигация
# ---------------------------------------------------------------------------
async def _render_hub_text(user) -> str:
    lines = [
        f"Добро пожаловать, {user['character_name'] or user['username']}!",
        "",
        "Выбери, куда отправиться:",
    ]
    return ui.box("ГЛАВНЫЙ ХАБ", lines)


@router.callback_query(F.data == "nav:home")
async def cb_nav_home(callback: CallbackQuery) -> None:
    user = await db.get_user(callback.from_user.id)
    if user is None:
        await callback.answer("Сначала запусти /start", show_alert=True)
        return
    text = await _render_hub_text(user)
    await callback.message.edit_text(text, reply_markup=kb.hub_kb())
    await callback.answer()


@router.callback_query(F.data == "nav:close")
async def cb_nav_close(callback: CallbackQuery) -> None:
    try:
        await callback.message.delete()
    except Exception:
        await callback.message.edit_text("Меню закрыто.")
    await callback.answer()


@router.callback_query(F.data == "lore:noop")
async def cb_lore_noop(callback: CallbackQuery) -> None:
    await callback.answer()


# ---------------------------------------------------------------------------
# /start — кинематографичный онбординг
# ---------------------------------------------------------------------------
@router.message(Command("start"))
async def cmd_start(message: Message, command: CommandObject) -> None:
    user_id = message.from_user.id
    is_new = await db.create_user_if_not_exists(user_id, _display_name(message.from_user))
    user = await db.get_user(user_id)

    if is_new:
        await db.add_inventory_item(user_id, cfg.STARTER_CHEST_ITEM_ID, "item", 1)
        await message.answer(
            cfg.LORE_PAGES[0], reply_markup=kb.lore_intro_kb(1, len(cfg.LORE_PAGES))
        )
        return

    if _needs_onboarding(user):
        await message.answer(
            "🧬 Похоже, ты не закончил создание персонажа. Продолжим:",
            reply_markup=kb.race_choice_kb(),
        )
        return

    text = await _render_hub_text(user)
    await message.answer(text, reply_markup=kb.hub_kb())


@router.callback_query(F.data.startswith("onboard:lore:"))
async def cb_onboard_lore(callback: CallbackQuery) -> None:
    page = int(callback.data.split(":", 2)[2])
    total = len(cfg.LORE_PAGES)
    await callback.message.edit_text(
        cfg.LORE_PAGES[page - 1], reply_markup=kb.lore_intro_kb(page, total)
    )
    await callback.answer()


@router.callback_query(F.data == "onboard:race_menu")
async def cb_onboard_race_menu(callback: CallbackQuery) -> None:
    await callback.message.edit_text(
        "🧬 <b>Выбери расу</b>, которая станет твоей на всё Расколотое Ядро:",
        reply_markup=kb.race_choice_kb(),
    )
    await callback.answer()


@router.callback_query(F.data.startswith("onboard:race:"))
async def cb_onboard_race_pick(callback: CallbackQuery) -> None:
    race_key = callback.data.split(":", 2)[2]
    info = cfg.RACES.get(race_key)
    if not info:
        await callback.answer("Раса не найдена", show_alert=True)
        return

    user_id = callback.from_user.id
    await db.create_user_if_not_exists(user_id, callback.from_user.username or callback.from_user.full_name)
    await db.update_user_fields(user_id, race=race_key, state="awaiting_name")

    await callback.message.edit_text(
        f"✅ Раса выбрана: <b>{info['name']}</b>\n{info['desc']}\n\n"
        "✍️ Теперь напиши имя своего персонажа простым сообщением в чат "
        "(это единственное место в игре, где нужно печатать текст руками)."
    )
    await callback.answer()


@router.message(F.text, ~F.text.startswith("/"))
async def on_plain_text(message: Message) -> None:
    """Единственная точка текстового ввода вне явных FSM-полей (имя персонажа,
    получатель письма и т.п.) — обрабатывается через users.state."""
    user = await db.get_user(message.from_user.id)
    if user is None:
        return

    state = user["state"]

    if state == "awaiting_name":
        name = message.text.strip()[:24]
        if len(name) < 2:
            await message.answer("Имя слишком короткое. Попробуй ещё раз (от 2 до 24 символов).")
            return
        await db.update_user_fields(message.from_user.id, character_name=name, state=None)
        await message.answer(
            f"🎉 Добро пожаловать, <b>{name}</b>! Твоя история в Расколотом Ядре начинается.",
            reply_markup=kb.hub_kb(),
        )
        return

    if state == "awaiting_mail_recipient":
        await _handle_mail_recipient_input(message, user)
        return

    if state == "awaiting_mail_text":
        await _handle_mail_text_input(message, user)
        return

    # Никакого активного текстового состояния — молча игнорируем, чтобы не
    # засорять чат ответами на случайные сообщения (особенно в группах).


# ---------------------------------------------------------------------------
# /lore — книга лора, доступна в любой момент
# ---------------------------------------------------------------------------
@router.message(Command("lore"))
async def cmd_lore(message: Message) -> None:
    await message.answer(cfg.LORE_PAGES[0], reply_markup=kb.lore_book_kb(1, len(cfg.LORE_PAGES)))


@router.callback_query(F.data.startswith("lore:page:"))
async def cb_lore_page(callback: CallbackQuery) -> None:
    page = int(callback.data.split(":", 2)[2])
    total = len(cfg.LORE_PAGES)
    page = max(1, min(page, total))
    await callback.message.edit_text(cfg.LORE_PAGES[page - 1], reply_markup=kb.lore_book_kb(page, total))
    await callback.answer()


# ---------------------------------------------------------------------------
# /prof — профиль
# ---------------------------------------------------------------------------
@router.message(Command("prof"))
async def cmd_prof(message: Message) -> None:
    user = await _require_user(message)
    if _needs_onboarding(user):
        await message.answer("Сначала создай персонажа: /start")
        return

    race_info = cfg.RACES.get(user["race"], {})
    equipped = await db.get_equipped_items(user["user_id"])
    slot_names = {}
    for item in equipped:
        if item["gear_slot"]:
            recipe = cfg.CRAFT_RECIPES.get(item["item_id"], {})
            slot_names[item["gear_slot"]] = recipe.get("name", item["item_id"])

    gear_line = " | ".join(
        f"{slot}: {slot_names.get(slot, '—')}" for slot in cfg.GEAR_SLOTS
    )

    needed = eco.xp_needed(user["level"])
    bar = ui.progress_bar(user["xp"], needed)
    zero_display = eco.display_zero_balance(user["user_id"], user["zero_coins"])

    lines = [
        f"{eco.role_badge(user['role'])} <b>{user['character_name']}</b> ({eco.role_name(user['role'])})",
        f"🧬 {race_info.get('name', '—')}   Уровень {user['level']} {bar} {user['xp']}/{needed}",
        "",
        f"💰 Золото: {user['gold']}   🧪 Нанокоины: {user['nanocoins']}   🌌 Zero: {zero_display}",
        f"❤️ HP: {user['hp']}/{user['max_hp']}   ⚡ Энергия: {user['energy']:.0f}",
    ]
    if user["is_underwater"]:
        lines.append(f"🌊 Глубина: {user['diving_depth']}м | 🫁 Кислород: {ui.progress_bar(user['oxygen'], 100)} {user['oxygen']}%")
    lines.append("")
    lines.append(gear_line)

    await message.answer(ui.box("ПРОФИЛЬ ПЕРСОНАЖА", lines), reply_markup=kb.hub_kb())


@router.callback_query(F.data == "prof:show")
async def cb_prof_show(callback: CallbackQuery) -> None:
    user = await db.get_user(callback.from_user.id)
    if user is None or _needs_onboarding(user):
        await callback.answer("Сначала создай персонажа: /start", show_alert=True)
        return

    race_info = cfg.RACES.get(user["race"], {})
    equipped = await db.get_equipped_items(user["user_id"])
    slot_names = {}
    for item in equipped:
        if item["gear_slot"]:
            recipe = cfg.CRAFT_RECIPES.get(item["item_id"], {})
            slot_names[item["gear_slot"]] = recipe.get("name", item["item_id"])
    gear_line = " | ".join(f"{slot}: {slot_names.get(slot, '—')}" for slot in cfg.GEAR_SLOTS)

    needed = eco.xp_needed(user["level"])
    bar = ui.progress_bar(user["xp"], needed)
    zero_display = eco.display_zero_balance(user["user_id"], user["zero_coins"])

    lines = [
        f"{eco.role_badge(user['role'])} <b>{user['character_name']}</b> ({eco.role_name(user['role'])})",
        f"🧬 {race_info.get('name', '—')}   Уровень {user['level']} {bar} {user['xp']}/{needed}",
        "",
        f"💰 Золото: {user['gold']}   🧪 Нанокоины: {user['nanocoins']}   🌌 Zero: {zero_display}",
        f"❤️ HP: {user['hp']}/{user['max_hp']}   ⚡ Энергия: {user['energy']:.0f}",
        "",
        gear_line,
    ]
    await callback.message.edit_text(ui.box("ПРОФИЛЬ ПЕРСОНАЖА", lines), reply_markup=kb.hub_kb())
    await callback.answer()


# ---------------------------------------------------------------------------
# Инвентарь / экипировка
# ---------------------------------------------------------------------------
@router.callback_query(F.data == "inv:all")
async def cb_inv_all(callback: CallbackQuery) -> None:
    await callback.message.edit_text("🎒 Выбери категорию:", reply_markup=kb.inventory_categories_kb())
    await callback.answer()


@router.callback_query(F.data.startswith("inv:"))
async def cb_inv_category(callback: CallbackQuery) -> None:
    item_type = callback.data.split(":", 1)[1]
    if item_type == "all":
        return  # обработано выше

    items = await db.get_inventory(callback.from_user.id, item_type)
    if not items:
        await callback.message.edit_text("Пусто здесь.", reply_markup=kb.inventory_categories_kb())
        await callback.answer()
        return

    lines = [f"🎒 <b>{item_type}</b>\n"]
    builder = InlineKeyboardBuilder()
    for item in items:
        recipe = cfg.CRAFT_RECIPES.get(item["item_id"], {})
        name = recipe.get("name") or cfg.MATERIALS.get(item["item_id"], {}).get("name") or item["item_id"]
        mark = " ✅" if item["is_equipped"] else ""
        lines.append(f"• {name} x{item['quantity']}{mark}")
        if item_type == "gear" and recipe.get("slot"):
            if item["is_equipped"]:
                builder.button(text=f"❌ Снять {name}", callback_data=f"equip:off:gear:{item['item_id']}")
            else:
                builder.button(text=f"✅ Экип. {name}", callback_data=f"equip:on:gear:{item['item_id']}")
    builder.button(text="⬅️ Назад", callback_data="inv:all")
    builder.adjust(1)
    await callback.message.edit_text("\n".join(lines), reply_markup=builder.as_markup())
    await callback.answer()


@router.callback_query(F.data.startswith("equip:"))
async def cb_equip_toggle(callback: CallbackQuery) -> None:
    _, action, item_type, item_id = callback.data.split(":", 3)
    user_id = callback.from_user.id
    recipe = cfg.CRAFT_RECIPES.get(item_id, {})
    slot = recipe.get("slot")

    owned = await db.get_inventory_item(user_id, item_id, item_type)
    if not owned:
        await callback.answer("У тебя нет такого предмета.", show_alert=True)
        return

    await db.set_equipped(user_id, item_id, item_type, action == "on", slot)
    await callback.answer(f"{'✅ Экипировано' if action == 'on' else '❌ Снято'}: {recipe.get('name', item_id)}")


# ---------------------------------------------------------------------------
# Крафт
# ---------------------------------------------------------------------------
@router.callback_query(F.data == "craft:menu")
async def cb_craft_menu(callback: CallbackQuery, bot: Bot) -> None:
    if not await _enforce_channel_lock(callback, bot):
        return
    await callback.message.edit_text("🔨 <b>Кузница</b>\nВыбери, что скрафтить:", reply_markup=kb.craft_menu_kb())
    await callback.answer()


@router.callback_query(F.data.startswith("craft:make:"))
async def cb_craft_make(callback: CallbackQuery) -> None:
    recipe_key = callback.data.split(":", 2)[2]
    user_id = callback.from_user.id

    can, reason = await eco.can_craft(user_id, recipe_key)
    if not can:
        await callback.answer(f"❌ {reason}", show_alert=True)
        return

    await eco.perform_craft(user_id, recipe_key)
    name = cfg.CRAFT_RECIPES[recipe_key]["name"]
    await callback.answer(f"✅ Скрафчено: {name}!", show_alert=True)


# ---------------------------------------------------------------------------
# Рыбалка
# ---------------------------------------------------------------------------
@router.callback_query(F.data == "fish:menu")
async def cb_fish_menu(callback: CallbackQuery, bot: Bot) -> None:
    if not await _enforce_channel_lock(callback, bot):
        return
    await callback.message.edit_text(
        "🎣 <b>Неоновая рыбалка</b>\nЗабрось удочку в кафельный бассейн:",
        reply_markup=kb.fishing_menu_kb(),
    )
    await callback.answer()


@router.callback_query(F.data == "fish:cast")
async def cb_fish_cast(callback: CallbackQuery) -> None:
    await callback.message.edit_text("🎣 Удочка закинута... жди поклёвку!")
    await callback.answer()
    # Упрощённая версия задержки: сразу показываем QTE-кнопку.
    # (Полноценный async-таймер с "окном в 1.5 сек" — см. README, раздел "Дальше").
    await callback.message.edit_text(
        "🎣 <b>ПОКЛЁВКА!</b> Жми скорее!", reply_markup=kb.fishing_qte_kb()
    )


@router.callback_query(F.data == "fish:hook")
async def cb_fish_hook(callback: CallbackQuery) -> None:
    user_id = callback.from_user.id
    rarity = eco.roll_fish_rarity()
    item_id = eco.roll_fish_loot(rarity)
    await db.add_inventory_item(user_id, item_id, "material", 1)

    name = cfg.MATERIALS.get(item_id, {}).get("name", item_id)
    rarity_labels = {"common": "⚪ Обычный", "rare": "🔵 Редкий", "legendary": "🟡 ЛЕГЕНДАРНЫЙ"}
    await callback.answer(f"🎣 Поймано ({rarity_labels[rarity]}): {name}!", show_alert=True)
    await callback.message.edit_text(
        "🎣 <b>Неоновая рыбалка</b>\nЗабрось удочку ещё раз:", reply_markup=kb.fishing_menu_kb()
    )


# ---------------------------------------------------------------------------
# Голосование за проект
# ---------------------------------------------------------------------------
@router.callback_query(F.data == "vote:menu")
async def cb_vote_menu(callback: CallbackQuery) -> None:
    user = await db.get_user(callback.from_user.id)
    remaining = eco.vote_cooldown_remaining(user["last_vote_time"])
    can_vote = remaining <= 0

    lines = [
        f"Голосов подано: {user['votes_count']}",
        "",
        f"⏳ Можно голосовать снова через {remaining // 60} мин." if not can_vote else "✅ Можно голосовать прямо сейчас!",
        "",
        f"Награда: 🧪{cfg.VOTER_CHEST_NANOCOINS} + 💰{cfg.VOTER_CHEST_GOLD} + случайный ресурс",
    ]
    await callback.message.edit_text(
        ui.box("ГОЛОСОВАНИЕ ЗА ПРОЕКТ", lines), reply_markup=kb.vote_menu_kb(can_vote)
    )
    await callback.answer()


@router.callback_query(F.data == "vote:cast")
async def cb_vote_cast(callback: CallbackQuery) -> None:
    user_id = callback.from_user.id
    user = await db.get_user(user_id)
    remaining = eco.vote_cooldown_remaining(user["last_vote_time"])
    if remaining > 0:
        await callback.answer(f"⏳ Ещё рано — подожди {remaining // 60} мин.", show_alert=True)
        return

    import random
    bonus_material = random.choice(list(cfg.MATERIALS.keys()))
    await db.add_inventory_item(user_id, bonus_material, "material", 1)
    await db.update_user_fields(user_id, last_vote_time=int(time.time()))
    await db.increment_user_fields(
        user_id, votes_count=1, nanocoins=cfg.VOTER_CHEST_NANOCOINS, gold=cfg.VOTER_CHEST_GOLD
    )

    await callback.answer(
        f"🎁 Сундук Вотера получен! +{cfg.VOTER_CHEST_NANOCOINS}🧪 +{cfg.VOTER_CHEST_GOLD}💰", show_alert=True
    )
    await cb_vote_menu(callback)


# ---------------------------------------------------------------------------
# Zero-Shop и Telegram Stars
# ---------------------------------------------------------------------------
@router.message(Command("donate"))
async def cmd_donate(message: Message) -> None:
    await _require_user(message)
    await message.answer("🌌 <b>Нулевой Магазин</b>", reply_markup=kb.zero_shop_kb())


@router.callback_query(F.data == "zeroshop:menu")
async def cb_zeroshop_menu(callback: CallbackQuery) -> None:
    await callback.message.edit_text("🌌 <b>Нулевой Магазин</b>", reply_markup=kb.zero_shop_kb())
    await callback.answer()


@router.callback_query(F.data.startswith("zeroshop:buy:"))
async def cb_zeroshop_buy(callback: CallbackQuery, bot: Bot) -> None:
    item_key = callback.data.split(":", 2)[2]
    item = cfg.ZERO_SHOP_ITEMS.get(item_key)
    if not item:
        await callback.answer("Товар не найден", show_alert=True)
        return

    user_id = callback.from_user.id
    user = await db.get_user(user_id)
    price = eco.zero_shop_price(user_id, item_key)

    if price > 0 and user["zero_coins"] < price:
        await callback.answer("Не хватает Zero-коинов! Пополни через /donate.", show_alert=True)
        return

    if price > 0:
        await db.increment_user_fields(user_id, zero_coins=-price)
    await db.add_inventory_item(user_id, item_key, "perk", 1)

    await callback.answer(f"✅ Куплено: {item['name']}!", show_alert=True)

    # Глобальный анонс легендарной покупки в канал.
    username_part = f"@{callback.from_user.username}" if callback.from_user.username else callback.from_user.full_name
    broadcast_text = (
        f"🌌 [ВНИМАНИЕ] Игрок {username_part} приобрёл легендарный предмет "
        f"«{item['name']}» за Zero-коины! Ядро трепещет перед такой силой!"
    )
    try:
        await bot.send_message(cfg.CHANNEL_ID, broadcast_text)
    except Exception:
        logger.warning("Не удалось отправить анонс покупки в канал %s", cfg.CHANNEL_ID)


@router.callback_query(F.data == "zeroshop:packages")
async def cb_zeroshop_packages(callback: CallbackQuery) -> None:
    await callback.message.edit_text(
        "⭐ <b>Пополнение Zero-коинов за Telegram Stars</b>", reply_markup=kb.zero_packages_kb()
    )
    await callback.answer()


@router.callback_query(F.data.startswith("zeroshop:pay:"))
async def cb_zeroshop_pay(callback: CallbackQuery) -> None:
    package_key = callback.data.split(":", 2)[2]
    package = cfg.ZERO_COIN_PACKAGES.get(package_key)
    if not package:
        await callback.answer("Пакет не найден", show_alert=True)
        return

    await callback.message.answer_invoice(
        title=f"{package['zero_coins']} Zero-коинов 🌌",
        description="Ультра-премиум валюта Расколотого Ядра — только за Telegram Stars.",
        payload=f"zero:{package_key}",
        provider_token="",  # обязательно пустая строка для Telegram Stars
        currency="XTR",
        prices=[LabeledPrice(label="Zero-коины", amount=package["stars"])],
    )
    await callback.answer()


@router.pre_checkout_query()
async def process_pre_checkout(pre_checkout_query: PreCheckoutQuery) -> None:
    await pre_checkout_query.answer(ok=True)


@router.message(F.successful_payment)
async def process_successful_payment(message: Message) -> None:
    payment = message.successful_payment
    payload = payment.invoice_payload

    if payload.startswith("zero:"):
        package_key = payload.split(":", 1)[1]
        package = cfg.ZERO_COIN_PACKAGES.get(package_key)
        if not package:
            logger.error("Неизвестный пакет Zero-коинов: %s", package_key)
            return
        await db.increment_user_fields(message.from_user.id, zero_coins=package["zero_coins"])
        await message.answer(f"✅ Начислено {package['zero_coins']} Zero-коинов 🌌")
    else:
        logger.warning("Неизвестный payload оплаты: %s", payload)


# ---------------------------------------------------------------------------
# Заглушки почты (полноценные хендлеры — следующий заход, см. README)
# ---------------------------------------------------------------------------
async def _handle_mail_recipient_input(message: Message, user) -> None:
    await db.update_user_fields(message.from_user.id, state=None)
    await message.answer(
        "📬 Полноценная отправка писем появится в следующем обновлении — "
        "таблица mailbox и функции уже готовы в database.py."
    )


async def _handle_mail_text_input(message: Message, user) -> None:
    await db.update_user_fields(message.from_user.id, state=None)
    await message.answer("📬 Текст письма сохранён (демо-режим).")


@router.callback_query(F.data == "mail:menu")
async def cb_mail_menu_stub(callback: CallbackQuery) -> None:
    mails = await db.get_mailbox(callback.from_user.id)
    now = int(time.time())
    lines = ["📬 <b>Голубиная почта</b>\n"]
    if not mails:
        lines.append("Пусто. Никто пока не прислал тебе письмо.")
    for m in mails:
        if m["deliver_at"] > now:
            lines.append(f"✉️ Письмо в пути (ещё {m['deliver_at'] - now} сек.)")
        else:
            lines.append(f"📩 Новое письмо (mail_id={m['mail_id']}) — открытие через /mail_open в следующем апдейте")
    from aiogram.utils.keyboard import InlineKeyboardBuilder as _Builder
    b = _Builder()
    b.button(text="⬅️ В Главное Меню", callback_data="nav:home")
    b.button(text="❌ Закрыть", callback_data="nav:close")
    await callback.message.edit_text("\n".join(lines), reply_markup=b.as_markup())
    await callback.answer()


@router.callback_query(F.data == "trade:menu")
async def cb_trade_menu_stub(callback: CallbackQuery) -> None:
    from aiogram.utils.keyboard import InlineKeyboardBuilder as _Builder
    b = _Builder()
    b.button(text="⬅️ В Главное Меню", callback_data="nav:home")
    b.button(text="❌ Закрыть", callback_data="nav:close")
    await callback.message.edit_text(
        "🤝 <b>P2P-обмен</b>\n\nПолный интерфейс сессии обмена (с блокировкой "
        "ставок и подтверждением обеих сторон) — в следующем обновлении. "
        "Таблицы trades/trade_items уже готовы в database.py.",
        reply_markup=b.as_markup(),
    )
    await callback.answer()


# ---------------------------------------------------------------------------
# Creator-only команды — демонстрация security-системы
# ---------------------------------------------------------------------------
_GODMODE_ACTIVE: set[int] = set()  # в памяти процесса — переживёт только до рестарта


@router.message(Command("godmode"), IsCreator())
async def cmd_godmode(message: Message) -> None:
    user_id = message.from_user.id
    if user_id in _GODMODE_ACTIVE:
        _GODMODE_ACTIVE.discard(user_id)
        await message.answer("🕹 Godmode <b>выключен</b>.")
    else:
        _GODMODE_ACTIVE.add(user_id)
        await message.answer(
            "👑 Godmode <b>включён</b>: 0 энергии на действия, 0 кулдаунов, "
            "100% шанс успеха крафта/данжей."
        )


@router.message(Command("godmode"))
async def cmd_godmode_denied(message: Message, bot: Bot) -> None:
    await _creator_denied(message, bot, "/godmode")


def is_godmode_active(user_id: int) -> bool:
    return user_id in _GODMODE_ACTIVE


@router.message(Command("database_wipe"), IsCreator())
async def cmd_database_wipe(message: Message, command: CommandObject) -> None:
    if not command.args or command.args.strip() != cfg.DEV_SECRET_KEY:
        await message.answer(
            "⚠️ Неверный или отсутствующий секретный ключ.\n"
            "Использование: <code>/database_wipe SECRET_KEY</code>"
        )
        return

    await message.answer(
        "☠️ Команда подтверждена ключом. Полный вайп БД — необратимая операция, "
        "поэтому она НЕ выполняется автоматически одним нажатием: реализуй "
        "конкретный SQL по своему усмотрению в этом хендлере, когда будешь "
        "готов (сознательно не стал жёстко удалять данные без второго "
        "явного подтверждения)."
    )


@router.message(Command("database_wipe"))
async def cmd_database_wipe_denied(message: Message, bot: Bot) -> None:
    await _creator_denied(message, bot, "/database_wipe")
