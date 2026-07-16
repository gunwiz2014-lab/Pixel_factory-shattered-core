"""
database.py — единая точка доступа к SQLite для "Pixel Factory: Shattered Core".
WAL + synchronous=NORMAL для устойчивости к рестартам контейнера.

Схема БД не была дописана в исходном ТЗ (документ обрывался на заголовке
"XIII. COMPLETE DATABASE") — спроектирована самостоятельно, исходя из всех
описанных механик (трейд, почта, выборы, вода, роли, Zero-Shop).
"""
import time
import json
import logging
from contextlib import asynccontextmanager
from typing import Optional, Any

import aiosqlite

from config import DB_PATH

logger = logging.getLogger(__name__)


@asynccontextmanager
async def _connect():
    conn = await aiosqlite.connect(DB_PATH)
    conn.row_factory = aiosqlite.Row
    try:
        await conn.execute("PRAGMA journal_mode=WAL;")
        await conn.execute("PRAGMA synchronous=NORMAL;")
        await conn.execute("PRAGMA foreign_keys=ON;")
        yield conn
    finally:
        await conn.close()


# ---------------------------------------------------------------------------
# Схема
# ---------------------------------------------------------------------------
SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    user_id INTEGER PRIMARY KEY,
    username TEXT,
    character_name TEXT,
    race TEXT,
    role TEXT NOT NULL DEFAULT 'player',
    faction TEXT,
    is_banned INTEGER NOT NULL DEFAULT 0,
    muted_until INTEGER NOT NULL DEFAULT 0,
    level INTEGER NOT NULL DEFAULT 1,
    xp INTEGER NOT NULL DEFAULT 0,
    gold INTEGER NOT NULL DEFAULT 0,
    cookies INTEGER NOT NULL DEFAULT 0,
    nanocoins INTEGER NOT NULL DEFAULT 0,
    zero_coins INTEGER NOT NULL DEFAULT 0,
    energy REAL NOT NULL DEFAULT 100,
    max_hp INTEGER NOT NULL DEFAULT 100,
    hp INTEGER NOT NULL DEFAULT 100,
    is_underwater INTEGER NOT NULL DEFAULT 0,
    oxygen INTEGER NOT NULL DEFAULT 100,
    diving_depth INTEGER NOT NULL DEFAULT 0,
    votes_count INTEGER NOT NULL DEFAULT 0,
    last_vote_time INTEGER NOT NULL DEFAULT 0,
    last_mine INTEGER NOT NULL DEFAULT 0,
    last_travel INTEGER NOT NULL DEFAULT 0,
    last_fish INTEGER NOT NULL DEFAULT 0,
    last_chat_reward INTEGER NOT NULL DEFAULT 0,
    onboarding_stage TEXT NOT NULL DEFAULT 'lore_1',
    state TEXT,
    state_data TEXT,
    cooldown_reset_used_at INTEGER NOT NULL DEFAULT 0,
    created_at INTEGER NOT NULL,
    last_update INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS inventories (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    item_id TEXT NOT NULL,
    item_type TEXT NOT NULL,
    quantity INTEGER NOT NULL DEFAULT 0,
    is_equipped INTEGER NOT NULL DEFAULT 0,
    gear_slot TEXT,
    level INTEGER NOT NULL DEFAULT 0,
    UNIQUE(user_id, item_id, item_type)
);

CREATE TABLE IF NOT EXISTS mailbox (
    mail_id INTEGER PRIMARY KEY AUTOINCREMENT,
    sender_id INTEGER NOT NULL,
    recipient_id INTEGER NOT NULL,
    gold_attached INTEGER NOT NULL DEFAULT 0,
    item_id TEXT,
    item_qty INTEGER NOT NULL DEFAULT 0,
    message_text TEXT,
    sent_at INTEGER NOT NULL,
    deliver_at INTEGER NOT NULL,
    is_read INTEGER NOT NULL DEFAULT 0,
    is_claimed INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS trades (
    trade_id INTEGER PRIMARY KEY AUTOINCREMENT,
    player_a_id INTEGER NOT NULL,
    player_b_id INTEGER NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending',
    gold_a INTEGER NOT NULL DEFAULT 0,
    gold_b INTEGER NOT NULL DEFAULT 0,
    locked_a INTEGER NOT NULL DEFAULT 0,
    locked_b INTEGER NOT NULL DEFAULT 0,
    created_at INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS trade_items (
    trade_id INTEGER NOT NULL,
    owner_id INTEGER NOT NULL,
    item_id TEXT NOT NULL,
    item_type TEXT NOT NULL,
    quantity INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (trade_id, owner_id, item_id, item_type)
);

CREATE TABLE IF NOT EXISTS market_listings (
    listing_id INTEGER PRIMARY KEY AUTOINCREMENT,
    seller_id INTEGER NOT NULL,
    item_id TEXT NOT NULL,
    item_type TEXT NOT NULL,
    quantity INTEGER NOT NULL,
    price INTEGER NOT NULL,
    currency TEXT NOT NULL DEFAULT 'gold',
    created_at INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS elections (
    election_id INTEGER PRIMARY KEY AUTOINCREMENT,
    started_at INTEGER NOT NULL,
    nomination_ends_at INTEGER NOT NULL,
    voting_ends_at INTEGER NOT NULL,
    is_active INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE IF NOT EXISTS election_candidates (
    election_id INTEGER NOT NULL,
    user_id INTEGER NOT NULL,
    faction TEXT NOT NULL,
    votes INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (election_id, user_id)
);

CREATE TABLE IF NOT EXISTS election_votes (
    election_id INTEGER NOT NULL,
    voter_id INTEGER NOT NULL,
    candidate_id INTEGER NOT NULL,
    weight INTEGER NOT NULL DEFAULT 1,
    PRIMARY KEY (election_id, voter_id)
);

CREATE TABLE IF NOT EXISTS marshals (
    faction TEXT PRIMARY KEY,
    user_id INTEGER NOT NULL,
    term_started_at INTEGER NOT NULL,
    term_ends_at INTEGER NOT NULL,
    tax_rate INTEGER NOT NULL DEFAULT 5,
    last_faction_buff_at INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS group_drops (
    drop_id INTEGER PRIMARY KEY AUTOINCREMENT,
    chat_id INTEGER NOT NULL,
    message_id INTEGER NOT NULL,
    loot_text TEXT NOT NULL,
    loot_gold INTEGER NOT NULL DEFAULT 0,
    claimed_by INTEGER,
    created_at INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS active_buffs (
    user_id INTEGER NOT NULL,
    buff_key TEXT NOT NULL,
    expires_at INTEGER NOT NULL,
    PRIMARY KEY (user_id, buff_key)
);

CREATE TABLE IF NOT EXISTS global_buffs (
    buff_key TEXT PRIMARY KEY,
    expires_at INTEGER NOT NULL
);
"""


async def init_db() -> None:
    async with _connect() as conn:
        await conn.executescript(SCHEMA)
        await conn.commit()
    logger.info("БД инициализирована (WAL): %s", DB_PATH)


# ---------------------------------------------------------------------------
# Пользователи
# ---------------------------------------------------------------------------
async def get_user(user_id: int) -> Optional[aiosqlite.Row]:
    async with _connect() as conn:
        async with conn.execute("SELECT * FROM users WHERE user_id = ?", (user_id,)) as cur:
            return await cur.fetchone()


async def create_user_if_not_exists(user_id: int, username: str) -> bool:
    existing = await get_user(user_id)
    if existing is not None:
        return False

    now = int(time.time())
    async with _connect() as conn:
        await conn.execute(
            """
            INSERT INTO users (user_id, username, created_at, last_update)
            VALUES (?, ?, ?, ?)
            """,
            (user_id, username, now, now),
        )
        await conn.commit()
    return True


async def update_user_fields(user_id: int, **fields: Any) -> None:
    if not fields:
        return
    columns = ", ".join(f"{key} = ?" for key in fields)
    values = list(fields.values()) + [user_id]
    async with _connect() as conn:
        await conn.execute(f"UPDATE users SET {columns} WHERE user_id = ?", values)
        await conn.commit()


async def increment_user_fields(user_id: int, **deltas: Any) -> None:
    if not deltas:
        return
    columns = ", ".join(f"{key} = {key} + ?" for key in deltas)
    values = list(deltas.values()) + [user_id]
    async with _connect() as conn:
        await conn.execute(f"UPDATE users SET {columns} WHERE user_id = ?", values)
        await conn.commit()


async def set_user_state(user_id: int, state: Optional[str], state_data: Optional[dict] = None) -> None:
    """Лёгкий DB-персистентный аналог FSM — переживает рестарт контейнера,
    в отличие от стандартного MemoryStorage aiogram."""
    payload = json.dumps(state_data) if state_data is not None else None
    await update_user_fields(user_id, state=state, state_data=payload)


async def get_user_state(user_id: int) -> tuple[Optional[str], dict]:
    user = await get_user(user_id)
    if user is None:
        return None, {}
    data = json.loads(user["state_data"]) if user["state_data"] else {}
    return user["state"], data


async def get_all_user_ids() -> list[int]:
    async with _connect() as conn:
        async with conn.execute("SELECT user_id FROM users") as cur:
            rows = await cur.fetchall()
            return [row["user_id"] for row in rows]


async def find_user_by_username(username: str) -> Optional[aiosqlite.Row]:
    username = username.lstrip("@")
    async with _connect() as conn:
        async with conn.execute(
            "SELECT * FROM users WHERE username = ? COLLATE NOCASE", (username,)
        ) as cur:
            return await cur.fetchone()


# ---------------------------------------------------------------------------
# Инвентарь
# ---------------------------------------------------------------------------
async def add_inventory_item(user_id: int, item_id: str, item_type: str, qty: int = 1) -> None:
    async with _connect() as conn:
        await conn.execute(
            """
            INSERT INTO inventories (user_id, item_id, item_type, quantity, is_equipped)
            VALUES (?, ?, ?, ?, 0)
            ON CONFLICT(user_id, item_id, item_type)
            DO UPDATE SET quantity = quantity + excluded.quantity
            """,
            (user_id, item_id, item_type, qty),
        )
        await conn.commit()


async def get_inventory_item(user_id: int, item_id: str, item_type: str) -> Optional[aiosqlite.Row]:
    async with _connect() as conn:
        async with conn.execute(
            "SELECT * FROM inventories WHERE user_id = ? AND item_id = ? AND item_type = ?",
            (user_id, item_id, item_type),
        ) as cur:
            return await cur.fetchone()


async def remove_inventory_item(user_id: int, item_id: str, item_type: str, qty: int = 1) -> bool:
    item = await get_inventory_item(user_id, item_id, item_type)
    if item is None or item["quantity"] < qty:
        return False

    async with _connect() as conn:
        new_qty = item["quantity"] - qty
        if new_qty <= 0:
            await conn.execute(
                "DELETE FROM inventories WHERE user_id = ? AND item_id = ? AND item_type = ?",
                (user_id, item_id, item_type),
            )
        else:
            await conn.execute(
                "UPDATE inventories SET quantity = ? WHERE user_id = ? AND item_id = ? AND item_type = ?",
                (new_qty, user_id, item_id, item_type),
            )
        await conn.commit()
    return True


async def get_inventory(user_id: int, item_type: Optional[str] = None) -> list[aiosqlite.Row]:
    async with _connect() as conn:
        if item_type:
            query = "SELECT * FROM inventories WHERE user_id = ? AND item_type = ? ORDER BY item_id"
            params = (user_id, item_type)
        else:
            query = "SELECT * FROM inventories WHERE user_id = ? ORDER BY item_type, item_id"
            params = (user_id,)
        async with conn.execute(query, params) as cur:
            return await cur.fetchall()


async def set_equipped(user_id: int, item_id: str, item_type: str, equipped: bool, gear_slot: Optional[str] = None) -> None:
    async with _connect() as conn:
        if equipped and gear_slot:
            await conn.execute(
                "UPDATE inventories SET is_equipped = 0 WHERE user_id = ? AND gear_slot = ?",
                (user_id, gear_slot),
            )
        await conn.execute(
            "UPDATE inventories SET is_equipped = ?, gear_slot = ? WHERE user_id = ? AND item_id = ? AND item_type = ?",
            (1 if equipped else 0, gear_slot, user_id, item_id, item_type),
        )
        await conn.commit()


async def get_equipped_items(user_id: int) -> list[aiosqlite.Row]:
    async with _connect() as conn:
        async with conn.execute(
            "SELECT * FROM inventories WHERE user_id = ? AND is_equipped = 1", (user_id,)
        ) as cur:
            return await cur.fetchall()


# ---------------------------------------------------------------------------
# Голубиная почта
# ---------------------------------------------------------------------------
async def send_pigeon(
    sender_id: int,
    recipient_id: int,
    gold_attached: int,
    item_id: Optional[str],
    item_qty: int,
    message_text: str,
) -> int:
    now = int(time.time())
    from config import PIGEON_TRAVEL_SECONDS

    async with _connect() as conn:
        cursor = await conn.execute(
            """
            INSERT INTO mailbox
                (sender_id, recipient_id, gold_attached, item_id, item_qty, message_text, sent_at, deliver_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (sender_id, recipient_id, gold_attached, item_id, item_qty, message_text, now, now + PIGEON_TRAVEL_SECONDS),
        )
        await conn.commit()
        return cursor.lastrowid


async def get_mailbox(recipient_id: int) -> list[aiosqlite.Row]:
    async with _connect() as conn:
        async with conn.execute(
            "SELECT * FROM mailbox WHERE recipient_id = ? AND is_claimed = 0 ORDER BY sent_at DESC",
            (recipient_id,),
        ) as cur:
            return await cur.fetchall()


async def get_mail(mail_id: int) -> Optional[aiosqlite.Row]:
    async with _connect() as conn:
        async with conn.execute("SELECT * FROM mailbox WHERE mail_id = ?", (mail_id,)) as cur:
            return await cur.fetchone()


async def mark_mail_read(mail_id: int) -> None:
    async with _connect() as conn:
        await conn.execute("UPDATE mailbox SET is_read = 1 WHERE mail_id = ?", (mail_id,))
        await conn.commit()


async def claim_mail(mail_id: int) -> None:
    async with _connect() as conn:
        await conn.execute("UPDATE mailbox SET is_claimed = 1 WHERE mail_id = ?", (mail_id,))
        await conn.commit()


async def delete_mail(mail_id: int) -> None:
    async with _connect() as conn:
        await conn.execute("DELETE FROM mailbox WHERE mail_id = ?", (mail_id,))
        await conn.commit()


# ---------------------------------------------------------------------------
# Трейды (P2P безопасный обмен)
# ---------------------------------------------------------------------------
async def create_trade(player_a_id: int, player_b_id: int) -> int:
    now = int(time.time())
    async with _connect() as conn:
        cursor = await conn.execute(
            """
            INSERT INTO trades (player_a_id, player_b_id, status, created_at)
            VALUES (?, ?, 'pending', ?)
            """,
            (player_a_id, player_b_id, now),
        )
        await conn.commit()
        return cursor.lastrowid


async def get_trade(trade_id: int) -> Optional[aiosqlite.Row]:
    async with _connect() as conn:
        async with conn.execute("SELECT * FROM trades WHERE trade_id = ?", (trade_id,)) as cur:
            return await cur.fetchone()


async def get_active_trade_for_user(user_id: int) -> Optional[aiosqlite.Row]:
    async with _connect() as conn:
        async with conn.execute(
            """
            SELECT * FROM trades
            WHERE (player_a_id = ? OR player_b_id = ?) AND status IN ('pending', 'active')
            ORDER BY created_at DESC LIMIT 1
            """,
            (user_id, user_id),
        ) as cur:
            return await cur.fetchone()


async def update_trade(trade_id: int, **fields: Any) -> None:
    if not fields:
        return
    columns = ", ".join(f"{key} = ?" for key in fields)
    values = list(fields.values()) + [trade_id]
    async with _connect() as conn:
        await conn.execute(f"UPDATE trades SET {columns} WHERE trade_id = ?", values)
        await conn.commit()


async def add_trade_item(trade_id: int, owner_id: int, item_id: str, item_type: str, quantity: int) -> None:
    async with _connect() as conn:
        await conn.execute(
            """
            INSERT INTO trade_items (trade_id, owner_id, item_id, item_type, quantity)
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(trade_id, owner_id, item_id, item_type) DO UPDATE SET quantity = excluded.quantity
            """,
            (trade_id, owner_id, item_id, item_type, quantity),
        )
        await conn.commit()


async def get_trade_items(trade_id: int, owner_id: int) -> list[aiosqlite.Row]:
    async with _connect() as conn:
        async with conn.execute(
            "SELECT * FROM trade_items WHERE trade_id = ? AND owner_id = ?", (trade_id, owner_id)
        ) as cur:
            return await cur.fetchall()


async def clear_trade_items(trade_id: int, owner_id: int) -> None:
    async with _connect() as conn:
        await conn.execute(
            "DELETE FROM trade_items WHERE trade_id = ? AND owner_id = ?", (trade_id, owner_id)
        )
        await conn.commit()


async def close_trade(trade_id: int, status: str) -> None:
    async with _connect() as conn:
        await conn.execute("UPDATE trades SET status = ? WHERE trade_id = ?", (status, trade_id))
        await conn.execute("DELETE FROM trade_items WHERE trade_id = ?", (trade_id,))
        await conn.commit()


# ---------------------------------------------------------------------------
# Рыночные листинги (P2P аукцион)
# ---------------------------------------------------------------------------
async def create_listing(seller_id: int, item_id: str, item_type: str, quantity: int, price: int, currency: str) -> int:
    now = int(time.time())
    async with _connect() as conn:
        cursor = await conn.execute(
            """
            INSERT INTO market_listings (seller_id, item_id, item_type, quantity, price, currency, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (seller_id, item_id, item_type, quantity, price, currency, now),
        )
        await conn.commit()
        return cursor.lastrowid


async def get_listings(limit: int = 10, offset: int = 0) -> list[aiosqlite.Row]:
    async with _connect() as conn:
        async with conn.execute(
            "SELECT * FROM market_listings ORDER BY created_at DESC LIMIT ? OFFSET ?", (limit, offset)
        ) as cur:
            return await cur.fetchall()


async def count_listings() -> int:
    async with _connect() as conn:
        async with conn.execute("SELECT COUNT(*) AS c FROM market_listings") as cur:
            row = await cur.fetchone()
            return row["c"]


async def get_listing(listing_id: int) -> Optional[aiosqlite.Row]:
    async with _connect() as conn:
        async with conn.execute(
            "SELECT * FROM market_listings WHERE listing_id = ?", (listing_id,)
        ) as cur:
            return await cur.fetchone()


async def delete_listing(listing_id: int) -> None:
    async with _connect() as conn:
        await conn.execute("DELETE FROM market_listings WHERE listing_id = ?", (listing_id,))
        await conn.commit()


# ---------------------------------------------------------------------------
# Выборы Маршалов
# ---------------------------------------------------------------------------
async def get_active_election() -> Optional[aiosqlite.Row]:
    async with _connect() as conn:
        async with conn.execute(
            "SELECT * FROM elections WHERE is_active = 1 ORDER BY started_at DESC LIMIT 1"
        ) as cur:
            return await cur.fetchone()


async def start_election(nomination_days: int, voting_days: int) -> int:
    now = int(time.time())
    nomination_ends = now + nomination_days * 86400
    voting_ends = nomination_ends + voting_days * 86400
    async with _connect() as conn:
        await conn.execute("UPDATE elections SET is_active = 0 WHERE is_active = 1")
        cursor = await conn.execute(
            """
            INSERT INTO elections (started_at, nomination_ends_at, voting_ends_at, is_active)
            VALUES (?, ?, ?, 1)
            """,
            (now, nomination_ends, voting_ends),
        )
        await conn.commit()
        return cursor.lastrowid


async def register_candidate(election_id: int, user_id: int, faction: str) -> None:
    async with _connect() as conn:
        await conn.execute(
            "INSERT OR IGNORE INTO election_candidates (election_id, user_id, faction, votes) VALUES (?, ?, ?, 0)",
            (election_id, user_id, faction),
        )
        await conn.commit()


async def get_candidates(election_id: int, faction: Optional[str] = None) -> list[aiosqlite.Row]:
    async with _connect() as conn:
        if faction:
            query = "SELECT * FROM election_candidates WHERE election_id = ? AND faction = ? ORDER BY votes DESC"
            params = (election_id, faction)
        else:
            query = "SELECT * FROM election_candidates WHERE election_id = ? ORDER BY votes DESC"
            params = (election_id,)
        async with conn.execute(query, params) as cur:
            return await cur.fetchall()


async def has_voted(election_id: int, voter_id: int) -> bool:
    async with _connect() as conn:
        async with conn.execute(
            "SELECT 1 FROM election_votes WHERE election_id = ? AND voter_id = ?", (election_id, voter_id)
        ) as cur:
            return (await cur.fetchone()) is not None


async def cast_election_vote(election_id: int, voter_id: int, candidate_id: int, weight: int = 1) -> None:
    async with _connect() as conn:
        await conn.execute(
            "INSERT INTO election_votes (election_id, voter_id, candidate_id, weight) VALUES (?, ?, ?, ?)",
            (election_id, voter_id, candidate_id, weight),
        )
        await conn.execute(
            "UPDATE election_candidates SET votes = votes + ? WHERE election_id = ? AND user_id = ?",
            (weight, election_id, candidate_id),
        )
        await conn.commit()


async def close_election(election_id: int) -> None:
    async with _connect() as conn:
        await conn.execute("UPDATE elections SET is_active = 0 WHERE election_id = ?", (election_id,))
        await conn.commit()


async def set_marshal(faction: str, user_id: int, term_days: int, tax_rate: int = 5) -> None:
    now = int(time.time())
    async with _connect() as conn:
        await conn.execute(
            """
            INSERT INTO marshals (faction, user_id, term_started_at, term_ends_at, tax_rate)
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(faction) DO UPDATE SET
                user_id = excluded.user_id,
                term_started_at = excluded.term_started_at,
                term_ends_at = excluded.term_ends_at,
                tax_rate = excluded.tax_rate,
                last_faction_buff_at = 0
            """,
            (faction, user_id, now, now + term_days * 86400, tax_rate),
        )
        await conn.commit()


async def get_marshal(faction: str) -> Optional[aiosqlite.Row]:
    async with _connect() as conn:
        async with conn.execute("SELECT * FROM marshals WHERE faction = ?", (faction,)) as cur:
            return await cur.fetchone()


async def update_marshal(faction: str, **fields: Any) -> None:
    if not fields:
        return
    columns = ", ".join(f"{key} = ?" for key in fields)
    values = list(fields.values()) + [faction]
    async with _connect() as conn:
        await conn.execute(f"UPDATE marshals SET {columns} WHERE faction = ?", values)
        await conn.commit()


# ---------------------------------------------------------------------------
# Групповые дропы (кликабельный лут в чате)
# ---------------------------------------------------------------------------
async def create_group_drop(chat_id: int, message_id: int, loot_text: str, loot_gold: int) -> int:
    now = int(time.time())
    async with _connect() as conn:
        cursor = await conn.execute(
            """
            INSERT INTO group_drops (chat_id, message_id, loot_text, loot_gold, created_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (chat_id, message_id, loot_text, loot_gold, now),
        )
        await conn.commit()
        return cursor.lastrowid


async def get_group_drop(drop_id: int) -> Optional[aiosqlite.Row]:
    async with _connect() as conn:
        async with conn.execute("SELECT * FROM group_drops WHERE drop_id = ?", (drop_id,)) as cur:
            return await cur.fetchone()


async def claim_group_drop(drop_id: int, user_id: int) -> bool:
    """Атомарно claim'ит дроп. Возвращает False, если уже забрали."""
    async with _connect() as conn:
        await conn.execute(
            "UPDATE group_drops SET claimed_by = ? WHERE drop_id = ? AND claimed_by IS NULL",
            (user_id, drop_id),
        )
        await conn.commit()
        async with conn.execute(
            "SELECT claimed_by FROM group_drops WHERE drop_id = ?", (drop_id,)
        ) as cur:
            row = await cur.fetchone()
            return row is not None and row["claimed_by"] == user_id


# ---------------------------------------------------------------------------
# Бафы (личные и глобальные)
# ---------------------------------------------------------------------------
async def add_active_buff(user_id: int, buff_key: str, expires_at: int) -> None:
    async with _connect() as conn:
        await conn.execute(
            """
            INSERT INTO active_buffs (user_id, buff_key, expires_at) VALUES (?, ?, ?)
            ON CONFLICT(user_id, buff_key) DO UPDATE SET expires_at = excluded.expires_at
            """,
            (user_id, buff_key, expires_at),
        )
        await conn.commit()


async def get_active_buffs(user_id: int) -> list[aiosqlite.Row]:
    now = int(time.time())
    async with _connect() as conn:
        async with conn.execute(
            "SELECT * FROM active_buffs WHERE user_id = ? AND expires_at > ?", (user_id, now)
        ) as cur:
            return await cur.fetchall()


async def set_global_buff(buff_key: str, expires_at: int) -> None:
    async with _connect() as conn:
        await conn.execute(
            """
            INSERT INTO global_buffs (buff_key, expires_at) VALUES (?, ?)
            ON CONFLICT(buff_key) DO UPDATE SET expires_at = excluded.expires_at
            """,
            (buff_key, expires_at),
        )
        await conn.commit()


async def get_active_global_buffs() -> list[aiosqlite.Row]:
    now = int(time.time())
    async with _connect() as conn:
        async with conn.execute(
            "SELECT * FROM global_buffs WHERE expires_at > ?", (now,)
        ) as cur:
            return await cur.fetchall()
