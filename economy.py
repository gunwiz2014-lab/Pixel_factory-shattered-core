"""
economy.py — игровая математика, отдельно от handlers.py ради читаемости.
"""
import time
from typing import Optional

import aiosqlite

import config as cfg
import database as db

# ---------------------------------------------------------------------------
# Уровни
# ---------------------------------------------------------------------------
XP_BASE = 100
XP_EXPONENT = 1.7


def xp_needed(level: int) -> int:
    return round(XP_BASE * (level ** XP_EXPONENT))


def apply_xp(level: int, xp: int, gained_xp: int, role: str) -> tuple[int, int, int]:
    """Учитывает фанатский XP-бонус. Возвращает (level, xp, levelups)."""
    if role == "fan":
        gained_xp = round(gained_xp * (1 + cfg.FAN_XP_BONUS))

    xp += gained_xp
    levelups = 0
    needed = xp_needed(level)
    while xp >= needed:
        xp -= needed
        level += 1
        levelups += 1
        needed = xp_needed(level)
    return level, xp, levelups


# ---------------------------------------------------------------------------
# Создатель / роли
# ---------------------------------------------------------------------------
def is_creator(user_id: int) -> bool:
    return user_id == cfg.CREATOR_ID


def role_badge(role: str) -> str:
    info = cfg.ROLES.get(role, cfg.ROLES["player"])
    return info["badge"]


def role_name(role: str) -> str:
    info = cfg.ROLES.get(role, cfg.ROLES["player"])
    return info["name"]


def role_rank(role: str) -> int:
    return cfg.ROLES.get(role, cfg.ROLES["player"])["rank"]


def can_manage_role(actor_role: str, actor_id: int, target_role: str, target_id: int) -> bool:
    """Проверка иерархии: нельзя управлять теми, чей ранг >= твоего,
    Создателя нельзя трогать вообще (кроме случая, когда актёр сам Создатель)."""
    if is_creator(actor_id):
        return True
    if is_creator(target_id):
        return False
    return role_rank(actor_role) > role_rank(target_role)


# ---------------------------------------------------------------------------
# Вода / кислород
# ---------------------------------------------------------------------------
def oxygen_drain_for_action(race: Optional[str], has_abyss_essence: bool) -> int:
    if has_abyss_essence:
        return 0
    race_info = cfg.RACES.get(race, {})
    if race_info.get("breathes_underwater"):
        return 0
    mult = race_info.get("oxygen_drain_mult", 1.0)
    return round(cfg.OXYGEN_DRAIN_PER_ACTION * mult)


def underwater_combat_multiplier(race: Optional[str]) -> float:
    return cfg.RACES.get(race, {}).get("underwater_combat_mult", 1.0)


def calc_drowning_damage(max_hp: int) -> int:
    return max(1, round(max_hp * cfg.DROWNING_TRUE_DAMAGE_PERCENT))


def calc_drowning_cash_loss(gold: int) -> int:
    return round(gold * cfg.DROWNING_CASH_LOSS_PERCENT)


# ---------------------------------------------------------------------------
# Zero-Shop / Zero-coins
# ---------------------------------------------------------------------------
def zero_shop_price(user_id: int, item_key: str) -> int:
    """Для Создателя всё стоит 0 — бесконечные Zero-coins."""
    if is_creator(user_id):
        return 0
    return cfg.ZERO_SHOP_ITEMS[item_key]["cost"]


def display_zero_balance(user_id: int, zero_coins: int) -> str:
    if is_creator(user_id):
        return "♾ Бесконечно"
    return str(zero_coins)


# ---------------------------------------------------------------------------
# Голосование за проект (не выборы Маршала)
# ---------------------------------------------------------------------------
def vote_cooldown_remaining(last_vote_time: int) -> int:
    remaining = last_vote_time + cfg.DAILY_VOTE_COOLDOWN_SECONDS - int(time.time())
    return max(0, remaining)


# ---------------------------------------------------------------------------
# Выборы Маршалов
# ---------------------------------------------------------------------------
def election_phase(election: aiosqlite.Row) -> str:
    now = int(time.time())
    if now < election["nomination_ends_at"]:
        return "nomination"
    if now < election["voting_ends_at"]:
        return "voting"
    return "finished"


def vote_weight(has_faction_booster: bool) -> int:
    return 1 + (cfg.FACTION_BOOSTER_BONUS_VOTES if has_faction_booster else 0)


def determine_election_winner(candidates: list[aiosqlite.Row]) -> Optional[aiosqlite.Row]:
    if not candidates:
        return None
    best = max(candidates, key=lambda row: row["votes"])
    return best if best["votes"] > 0 else None


# ---------------------------------------------------------------------------
# Крафт
# ---------------------------------------------------------------------------
async def can_craft(user_id: int, recipe_key: str) -> tuple[bool, str]:
    recipe = cfg.CRAFT_RECIPES.get(recipe_key)
    if not recipe:
        return False, "Рецепт не найден."

    for item_type, item_id, needed_qty in recipe["requires"]:
        item = await db.get_inventory_item(user_id, item_id, item_type)
        if item is None or item["quantity"] < needed_qty:
            name = cfg.MATERIALS.get(item_id, {}).get("name", item_id)
            return False, f"Не хватает: {name} (нужно x{needed_qty})."

    user = await db.get_user(user_id)
    if user["gold"] < recipe["gold_cost"]:
        return False, f"Нужно {recipe['gold_cost']} золота."

    return True, ""


async def perform_craft(user_id: int, recipe_key: str) -> None:
    recipe = cfg.CRAFT_RECIPES[recipe_key]
    for item_type, item_id, needed_qty in recipe["requires"]:
        await db.remove_inventory_item(user_id, item_id, item_type, needed_qty)

    if recipe["gold_cost"]:
        await db.increment_user_fields(user_id, gold=-recipe["gold_cost"])

    await db.add_inventory_item(user_id, recipe_key, "gear" if recipe["slot"] else "consumable", 1)


# ---------------------------------------------------------------------------
# Рыбалка
# ---------------------------------------------------------------------------
import random


def roll_fish_rarity() -> str:
    roll = random.random()
    cumulative = 0.0
    for rarity, chance in cfg.FISH_ODDS.items():
        cumulative += chance
        if roll <= cumulative:
            return rarity
    return "common"


def roll_fish_loot(rarity: str) -> str:
    return random.choice(cfg.FISH_LOOT_TABLE[rarity])


# ---------------------------------------------------------------------------
# Дуэли / бой (упрощённая симуляция)
# ---------------------------------------------------------------------------
def simulate_duel(power_a: int, power_b: int) -> tuple[bool, list[str]]:
    """Возвращает (a_wins, лог_фраз_по_фазам) — три фазы драматичного текстового боя."""
    log = []
    hp_a, hp_b = 100.0, 100.0
    phases = ["Разведка", "Обмен ударами", "Финальный рывок"]
    for phase in phases:
        dmg_to_b = power_a * random.uniform(0.15, 0.30)
        dmg_to_a = power_b * random.uniform(0.15, 0.30)
        hp_b -= dmg_to_b
        hp_a -= dmg_to_a
        log.append(
            f"⚔️ <b>{phase}</b>: наносит {dmg_to_b:.0f} vs {dmg_to_a:.0f} урона"
        )
        if hp_a <= 0 or hp_b <= 0:
            break
    a_wins = hp_a >= hp_b
    return a_wins, log


def duel_payout(wager: int) -> int:
    tax = round(wager * 2 * 0.05)
    return wager * 2 - tax
