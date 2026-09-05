"""
Auction Mode — core logic (in-memory teams via match["aucteams"]).
"""

import asyncio
import copy
import html
import io
import json
import time
from datetime import datetime

from config import Config
from pyrogram import Client, filters
from pyrogram.enums import ParseMode
from pyrogram.types import (
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    InputMediaPhoto,
    Message,
    CallbackQuery,
)

# 🔥 MAGIC FIX: USING SOLO.DB INSTEAD OF MISSING DATABASE FOLDER 🔥
import solo

# We will store active matches here directly
ACTIVE_MATCHES = {}

# --- INLINE DATABASE FUNCTIONS (Using solo.db) ---
async def get_session(chat_id):
    return await solo.db.auction_sessions.find_one({"chat_id": chat_id})

async def create_session(chat_id, auc_id, budget, max_pl):
    await solo.db.auction_sessions.update_one(
        {"chat_id": chat_id},
        {"$set": {"auctioneer_id": auc_id, "budget": budget, "max_players": max_pl}},
        upsert=True
    )

async def clear_session_data(chat_id):
    await solo.db.auction_sessions.delete_one({"chat_id": chat_id})

async def save_auction_snapshot(chat_id, data):
    await solo.db.auction_snapshots.update_one(
        {"chat_id": chat_id},
        {"$set": {"data": data}},
        upsert=True
    )

async def load_auction_snapshot(chat_id):
    doc = await solo.db.auction_snapshots.find_one({"chat_id": chat_id})
    return doc["data"] if doc else None

async def delete_auction_snapshot(chat_id):
    await solo.db.auction_snapshots.delete_one({"chat_id": chat_id})

async def get_file(slot_name):
    # Matches how solo.py saves media
    return await solo.db.media.find_one({"filename": slot_name})

async def _fetch_stats(uid: int) -> dict | None:
    try:
        # Fetch stats directly from solo.db
        u = await solo.db.player_stats.find_one({"user_id": uid})
        if u:
            # Prefer solo stats if available, otherwise root dict
            return u.get('solo', u)
        return None
    except Exception:
        return None

async def is_group_admin(client, chat_id, user_id):
    try:
        m = await client.get_chat_member(chat_id, user_id)
        return m.status.name in ['ADMINISTRATOR', 'OWNER']
    except Exception:
        return False
# --------------------------------------------------

CLAIM_TIMEOUT  = 120
BID_WINDOW     = 30
BID_COOLDOWN   = 8
DEFAULT_BUDGET = 120
DEFAULT_MAX_PL = 11
AUCTION_IMAGE  = "https://graph.org/file/c5a303d1aef706f864e74-0659d72cd6061dd49a.jpg"

_CLAIM_STATE: dict = {}


# ── helpers ───────────────────────────────────────────────────────────────────

def _m(uid: int | None, name: str) -> str:
    if uid:
        return f"<a href='tg://user?id={uid}'>{html.escape(name)}</a>"
    return html.escape(name)


def _auction_match(chat_id: int) -> dict | None:
    m = ACTIVE_MATCHES.get(chat_id)
    return m if m and m.get("mode") == "auction" else None


def _inc(amount: int) -> int:
    return 1


# ── in-memory team helpers ────────────────────────────────────────────────────

def _aucteams(m: dict) -> list:
    """Return list of team dicts from match state."""
    return list(m.get("aucteams", {}).values())


def _team_by_owner(m: dict, owner_id: int) -> dict | None:
    """Return team if user is the owner OR an extra bidder."""
    for t in m.get("aucteams", {}).values():
        if t["owner_id"] == owner_id:
            return t
        if owner_id in t.get("extra_bidders", []):
            return t
    return None


def _team_by_name(m: dict, name: str) -> dict | None:
    for t in m.get("aucteams", {}).values():
        if t["team_name"].lower() == name.lower():
            return t
    return None


def _add_team(m: dict, team_name: str, owner_id: int, owner_name: str) -> bool:
    key = team_name.lower()
    if key in m["aucteams"]:
        return False
    m["aucteams"][key] = {
        "team_name":    team_name,
        "owner_id":     owner_id,
        "owner_name":   owner_name,
        "budget":       m["budget"],
        "purse":        m["budget"],
        "max_players":  m["max_players"],
        "players":      [],
        "extra_bidders": [],
    }
    return True


def _remove_team(m: dict, team_name: str) -> str:
    """Returns 'ok' | 'has_players' | 'not_found'."""
    key = team_name.lower()
    t = m["aucteams"].get(key)
    if not t:
        return "not_found"
    if t["players"]:
        return "has_players"
    del m["aucteams"][key]
    return "ok"


def _sell_to_team(m: dict, team_name: str, player_id: int, player_name: str, price: int):
    t = _team_by_name(m, team_name)
    if t:
        t["purse"] -= price
        t["players"].append({"player_id": player_id, "player_name": player_name, "price": price})


# ── stats helpers ─────────────────────────────────────────────────────────────

def _form_str(recent_form: str) -> str:
    mapping = {'W': '🟢', 'L': '🔴'}
    circles = [mapping.get(c, '⬜') for c in (recent_form or '')]
    while len(circles) < 5:
        circles.append('⬜')
    return ' '.join(circles)


_RANKS = [
    ("🪵 Rookie", 0), ("🥉 Bronze", 1200), ("🥈 Silver", 2600),
    ("🥇 Gold", 4500), ("💠 Platinum", 7200), ("🔷 Diamond", 10500),
    ("🔥 Elite", 14500), ("⚔️ Warrior", 19000), ("👑 Champion", 24500),
    ("🏆 Master", 31000), ("💎 Grandmaster", 38500), ("🐉 Mythic", 47000),
    ("🌌 Legendary", 56500), ("🌀 Immortal", 67000), ("🌠 Cosmic", 79000),
    ("🔮 Ascendant", 91000), ("🌟 KING", 109000), ("🐐 GOAT", 150000),
    ("🛐 Cricket God", 293000),
]


def _tier(stats: dict) -> str:
    runs    = stats.get("total_runs", 0)
    wickets = stats.get("total_wickets", 0)
    matches = stats.get("matches", 0)
    bf      = stats.get("total_balls", 0)
    rc      = stats.get("total_runs_conceded", 0)
    bb      = stats.get("total_bowling_balls", 0)
    outs    = max(1, matches - stats.get("not_outs", 0))
    sr      = (runs / bf * 100) if bf > 0 else 0
    econ    = (rc / (bb / 6)) if bb > 0 else 10
    score   = (
        ((runs / outs) * 20 + sr * 0.6 + stats.get("fifties", 0) * 25 + stats.get("hundreds", 0) * 60) * 0.45 +
        (wickets * 18 + stats.get("hat_tricks", 0) * 120 - econ * 12) * 0.35 +
        (matches * 8) * 0.20
    )
    for i, (name, start) in enumerate(_RANKS):
        end = _RANKS[i + 1][1] if i + 1 < len(_RANKS) else start + 999999
        if start <= score < end:
            span  = end - start
            level = "I" if score < start + span / 3 else ("II" if score < start + 2 * span / 3 else "III")
            return f"{name} {level}"
    return _RANKS[0][0] + " I"


_DNA_PROFILES = {
    "Aggressive ⚔️": {"tagline": "Big swings, bigger boundaries.", "trait": "High-octane strike rate with explosive hitting.", "color": "🟠"},
    "Spin Wizard 🌀": {"tagline": "Batters can't read you. That's the point.", "trait": "Low economy, high wickets — bowling is your art.", "color": "🟣"},
    "Strategic 🧠": {"tagline": "Calculated, composed, and always one step ahead.", "trait": "High average, consistent performer.", "color": "🔵"},
    "Finisher 🏆": {"tagline": "Best when the match is on the line.", "trait": "Top win rate and Man of the Match performances.", "color": "🟡"},
    "Lucky Charm 🍀": {"tagline": "Unpredictable, chaotic, but somehow it works.", "trait": "Rising star — personality still forming.", "color": "🟢"},
}


def _cricket_dna(stats: dict | None) -> str:
    if not stats:
        p = _DNA_PROFILES["Lucky Charm 🍀"]
        return f"{p['color']} <b>Lucky Charm 🍀</b>\n{p['tagline']}\n\n⚡️ <b>Trait:</b> {p['trait']}"

    runs          = int(stats.get("total_runs") or 0)
    wickets       = int(stats.get("total_wickets") or 0)
    balls_faced   = int(stats.get("total_balls") or 0)
    balls_bowled  = int(stats.get("total_bowling_balls") or 0)
    runs_conceded = int(stats.get("total_runs_conceded") or 0)
    matches       = max(int(stats.get("matches") or 1), 1)
    sixes         = int(stats.get("total_sixes") or 0)
    fours         = int(stats.get("total_fours") or 0)
    ducks         = int(stats.get("ducks") or 0)
    moms          = int(stats.get("motms") or 0)

    sr       = runs / balls_faced * 100 if balls_faced else 0
    avg      = runs / matches
    eco      = runs_conceded / (balls_bowled / 6) if balls_bowled else 8
    win_rate = float(stats.get("wins") or 0) / matches * 100

    scores = {
        "Aggressive ⚔️": (sr / 8) + (sixes * 1.8) + (fours * 0.5),
        "Spin Wizard 🌀": (wickets * 3.5) + max(0.0, (9 - eco) * 5),
        "Strategic 🧠":  (avg * 1.5) + max(0.0, (6 - ducks) * 4) + max(0.0, (8 - eco) * 1.5),
        "Finisher 🏆":   (win_rate * 0.9) + (moms * 9),
        "Lucky Charm 🍀": 4.0,
    }
    personality = max(scores, key=scores.get)
    p = _DNA_PROFILES[personality]
    return f"{p['color']} <b>{personality}</b>\n{p['tagline']}\n\n⚡️ <b>Trait:</b> {p['trait']}"


# ── setup panel ───────────────────────────────────────────────────────────────

def _setup_panel(chat_id: int, budget: int, max_pl: int) -> tuple[str, InlineKeyboardMarkup]:
    text = (
        "🔨 <b>𝗔𝗨𝗖𝗧𝗜𝗢𝗡 𝗦𝗘𝗧𝗨𝗣</b>\n"
        "────┈┄┄╌╌╌╌┄┄┈────\n\n"
        f"💰 <b>Budget per team:</b>  {budget} shards\n"
        f"👥 <b>Max players/team:</b>  {max_pl}\n\n"
        "Adjust below, then tap <b>✅ Confirm</b> to begin."
    )
    kb = [
        [
            InlineKeyboardButton("➖",           callback_data=f"auc_budget_down_{chat_id}"),
            InlineKeyboardButton(f"💰 {budget}", callback_data="auc_noop"),
            InlineKeyboardButton("➕",           callback_data=f"auc_budget_up_{chat_id}"),
        ],
        [
            InlineKeyboardButton("➖",           callback_data=f"auc_maxpl_down_{chat_id}"),
            InlineKeyboardButton(f"👥 {max_pl}", callback_data="auc_noop"),
            InlineKeyboardButton("➕",           callback_data=f"auc_maxpl_up_{chat_id}"),
        ],
        [InlineKeyboardButton("✅ Confirm & Start", callback_data=f"auc_confirm_{chat_id}")],
        [InlineKeyboardButton("✖ Cancel",           callback_data=f"auc_setup_cancel_{chat_id}")],
    ]
    return text, InlineKeyboardMarkup(kb)


# ── mode_auction callback ─────────────────────────────────────────────────────

@Client.on_callback_query(filters.regex("^mode_auction$"))
async def mode_auction_cb(client: Client, query: CallbackQuery):
    chat_id = query.message.chat.id

    if ACTIVE_MATCHES.get(chat_id) or solo.has_game(chat_id):
        return await query.answer("⚠️ A game is already running here!", show_alert=True)

    session = await get_session(chat_id)
    if session and chat_id not in ACTIVE_MATCHES:
        await clear_session_data(chat_id)
        session = None
    if session:
        return await query.answer("⚠️ Auction already running here!", show_alert=True)

    btn = InlineKeyboardMarkup([
        [InlineKeyboardButton("🔨 I am the Auctioneer", callback_data=f"auc_claim_{chat_id}")],
        [InlineKeyboardButton("✖ Cancel",               callback_data=f"auc_claim_cancel_{chat_id}")],
    ])
    body = (
        "🔨 <b>𝗔𝗨𝗖𝗧𝗜𝗢𝗡 𝗠𝗢𝗗𝗘</b>\n"
        "────┈┄┄╌╌╌╌┄┄┈────\n\n"
        "The <b>Auctioneer</b> controls the auction.\n"
        "Claim the role within <b>2 minutes</b>.\n\n"
        "👇 <i>Only group admins can claim.</i>"
    )
    try:
        await query.message.edit_media(
            media=InputMediaPhoto(media=AUCTION_IMAGE, caption=body, parse_mode=ParseMode.HTML),
            reply_markup=btn,
        )
        msg = query.message
    except Exception:
        try:
            await query.message.edit_caption(caption=body, parse_mode=ParseMode.HTML, reply_markup=btn)
            msg = query.message
        except Exception:
            msg = await client.send_message(chat_id, body, parse_mode=ParseMode.HTML, reply_markup=btn)

    task = asyncio.create_task(_claim_timeout(client, chat_id, msg))
    _CLAIM_STATE[chat_id] = {"message": msg, "task": task}
    await query.answer()


async def _claim_timeout(client, chat_id, msg):
    await asyncio.sleep(CLAIM_TIMEOUT)
    if chat_id not in _CLAIM_STATE:
        return
    _CLAIM_STATE.pop(chat_id, None)
    try:
        await msg.edit_text(
            "⏰ <b>No auctioneer claimed.</b> Auction setup cancelled.",
            parse_mode=ParseMode.HTML,
        )
    except Exception:
        pass


@Client.on_callback_query(filters.regex(r"^auc_claim_cancel_(-?\d+)$"))
async def auc_claim_cancel(client, query):
    chat_id = int(query.matches[0].group(1))
    if not await is_group_admin(client, chat_id, query.from_user.id):
        return await query.answer("Admins only!", show_alert=True)
    state = _CLAIM_STATE.pop(chat_id, None)
    if state:
        state["task"].cancel()
    try:
        await query.message.edit_text("✖ Auction setup cancelled.", parse_mode=ParseMode.HTML)
    except Exception:
        pass
    await query.answer("Cancelled.")


@Client.on_callback_query(filters.regex(r"^auc_claim_(-?\d+)$"))
async def auc_claim_cb(client, query):
    chat_id = int(query.matches[0].group(1))
    user    = query.from_user

    if not await is_group_admin(client, chat_id, user.id):
        return await query.answer("Only group admins can be the auctioneer!", show_alert=True)

    state = _CLAIM_STATE.pop(chat_id, None)
    if not state:
        return await query.answer("Claim window expired.", show_alert=True)
    state["task"].cancel()

    ACTIVE_MATCHES[chat_id] = {
        "mode":            "auction",
        "phase":           "AUCTION_SETUP",
        "chat_id":         chat_id,
        "auctioneer_id":   user.id,
        "auctioneer_name": user.first_name or "Auctioneer",
        "budget":          DEFAULT_BUDGET,
        "max_players":     DEFAULT_MAX_PL,
        "current":         None,
        "paused":          False,
        "unsold":          [],
        "aucteams":        {},
        "user_cache":      {user.id: user.first_name or "Auctioneer"},
    }

    text, markup = _setup_panel(chat_id, DEFAULT_BUDGET, DEFAULT_MAX_PL)
    try:
        await query.message.edit_text(text, parse_mode=ParseMode.HTML, reply_markup=markup)
    except Exception:
        await client.send_message(chat_id, text, parse_mode=ParseMode.HTML, reply_markup=markup)
    await query.answer(f"✅ {user.first_name} is now the Auctioneer!")


# ── setup panel adjustments ───────────────────────────────────────────────────

@Client.on_callback_query(filters.regex("^auc_noop$"))
async def auc_noop(client, query):
    await query.answer()


@Client.on_callback_query(filters.regex(r"^auc_budget_(up|down)_(-?\d+)$"))
async def auc_budget_cb(client, query):
    d, chat_id = query.matches[0].group(1), int(query.matches[0].group(2))
    m = _auction_match(chat_id)
    if not m or query.from_user.id != m["auctioneer_id"]:
        return await query.answer("Auctioneer only!", show_alert=True)
    m["budget"] = max(10, m["budget"] + (10 if d == "up" else -10))
    text, kb = _setup_panel(chat_id, m["budget"], m["max_players"])
    try:
        await query.message.edit_text(text, parse_mode=ParseMode.HTML, reply_markup=kb)
    except Exception:
        pass
    await query.answer(f"Budget: {m['budget']}")


@Client.on_callback_query(filters.regex(r"^auc_maxpl_(up|down)_(-?\d+)$"))
async def auc_maxpl_cb(client, query):
    d, chat_id = query.matches[0].group(1), int(query.matches[0].group(2))
    m = _auction_match(chat_id)
    if not m or query.from_user.id != m["auctioneer_id"]:
        return await query.answer("Auctioneer only!", show_alert=True)
    m["max_players"] = max(1, min(25, m["max_players"] + (1 if d == "up" else -1)))
    text, kb = _setup_panel(chat_id, m["budget"], m["max_players"])
    try:
        await query.message.edit_text(text, parse_mode=ParseMode.HTML, reply_markup=kb)
    except Exception:
        pass
    await query.answer(f"Max players: {m['max_players']}")


@Client.on_callback_query(filters.regex(r"^auc_setup_cancel_(-?\d+)$"))
async def auc_setup_cancel_cb(client, query):
    chat_id = int(query.matches[0].group(1))
    m = _auction_match(chat_id)
    if not m or query.from_user.id != m["auctioneer_id"]:
        return await query.answer("Auctioneer only!", show_alert=True)
    ACTIVE_MATCHES.pop(chat_id, None)
    try:
        await query.message.edit_text("✖ Auction setup cancelled.", parse_mode=ParseMode.HTML)
    except Exception:
        pass
    await query.answer("Cancelled.")


@Client.on_callback_query(filters.regex(r"^auc_confirm_(-?\d+)$"))
async def auc_confirm_cb(client, query):
    chat_id = int(query.matches[0].group(1))
    m = _auction_match(chat_id)
    if not m or query.from_user.id != m["auctioneer_id"]:
        return await query.answer("Auctioneer only!", show_alert=True)
    if m["phase"] != "AUCTION_SETUP":
        return await query.answer("Already confirmed.", show_alert=True)

    budget, max_pl = m["budget"], m["max_players"]
    await create_session(chat_id, m["auctioneer_id"], budget, max_pl)
    m["phase"] = "AUCTION_LIVE"

    text = (
        "🔨 <b>𝗔𝗨𝗖𝗧𝗜𝗢𝗡 𝗦𝗘𝗦𝗦𝗜𝗢𝗡 𝗦𝗧𝗔𝗥𝗧𝗘𝗗!</b>\n"
        "────┈┄┄╌╌╌╌┄┄┈────\n\n"
        f"🎙️ <b>Auctioneer:</b> {_m(m['auctioneer_id'], m['auctioneer_name'])}\n"
        f"💰 <b>Budget/team:</b>  {budget} shards\n"
        f"👥 <b>Max players:</b>  {max_pl}\n\n"
        "📋 <b>𝗖𝗢𝗠𝗠𝗔𝗡𝗗𝗦</b>\n"
        "────┈┄┄╌╌╌╌┄┄┈────\n"
        "• <code>/addteam Name</code> — add a team\n"
        "• <code>/rmteam Name</code> — remove a team\n"
        "• <code>/purse</code> — view all teams & purse\n"
        "• <code>/team [name]</code> — look up a specific team\n"
        "• <code>/auctionstart @user price</code> — start bidding\n"
        "• <code>/bid amount</code> — place a bid\n"
        "• <code>/finalbid</code> — force close current round\n"
        "• <code>/pauseauction</code> — pause session\n"
        "• <code>/resumeauction</code> — resume session\n"
        "• <code>/endauction</code> — end + export report\n"
        "• <code>/changehost</code> — change auctioneer\n"
        "────┈┄┄╌╌╌╌┄┄┈────\n"
        "🏁 Ready! Add teams and start auctioning."
    )
    try:
        await query.message.edit_text(text, parse_mode=ParseMode.HTML)
    except Exception:
        await client.send_message(chat_id, text, parse_mode=ParseMode.HTML)
    await query.answer("✅ Session confirmed!")


# ── /changehost routing ───────────────────────────────────────────────────────

async def handle_auction_changehost(client, message):
    chat_id = message.chat.id
    user    = message.from_user
    m       = _auction_match(chat_id)
    if not m:
        return False

    if user.id != m["auctioneer_id"] and not await is_group_admin(client, chat_id, user.id):
        await message.reply_text("🚫 Auctioneer or admin only.")
        return True

    btn = InlineKeyboardMarkup([
        [InlineKeyboardButton("🔨 I am the Auctioneer", callback_data=f"auc_reclaim_{chat_id}")],
        [InlineKeyboardButton("✖ Cancel",               callback_data=f"auc_reclaim_cancel_{chat_id}")],
    ])
    msg = await message.reply_text(
        "🔨 <b>𝗔𝗨𝗖𝗧𝗜𝗢𝗡𝗘𝗘𝗥 𝗖𝗛𝗔𝗡𝗚𝗘</b>\n"
        "────┈┄┄╌╌╌╌┄┄┈────\n\n"
        f"{_m(user.id, user.first_name)} stepped down.\n"
        "New auctioneer — claim within <b>2 minutes</b>.\n\n"
        "👇 <i>Admins only.</i>",
        parse_mode=ParseMode.HTML,
        reply_markup=btn,
    )
    m["prev_auctioneer_id"] = m["auctioneer_id"]
    m["reclaim_task"] = asyncio.create_task(_reclaim_timeout(client, chat_id, msg, m))
    return True


async def _reclaim_timeout(client, chat_id, msg, m):
    await asyncio.sleep(CLAIM_TIMEOUT)
    if m.get("auctioneer_id") == m.get("prev_auctioneer_id"):
        m.pop("prev_auctioneer_id", None)
        try:
            await msg.edit_text("⏰ No new auctioneer claimed. Role unchanged.", parse_mode=ParseMode.HTML)
        except Exception:
            pass


@Client.on_callback_query(filters.regex(r"^auc_reclaim_(-?\d+)$"))
async def auc_reclaim_cb(client, query):
    chat_id = int(query.matches[0].group(1))
    user    = query.from_user
    m       = _auction_match(chat_id)
    if not m:
        return await query.answer("Session expired.", show_alert=True)
    if not await is_group_admin(client, chat_id, user.id):
        return await query.answer("Admins only!", show_alert=True)

    task = m.pop("reclaim_task", None)
    if task:
        task.cancel()

    m["auctioneer_id"]   = user.id
    m["auctioneer_name"] = user.first_name or "Auctioneer"
    m["user_cache"][user.id] = user.first_name or "Auctioneer"
    m.pop("prev_auctioneer_id", None)

    try:
        await query.message.edit_text(
            f"🎊 <b>{html.escape(user.first_name)}</b> is now the Auctioneer!",
            parse_mode=ParseMode.HTML,
        )
    except Exception:
        pass
    await query.answer("✅ You are now the Auctioneer!")


@Client.on_callback_query(filters.regex(r"^auc_reclaim_cancel_(-?\d+)$"))
async def auc_reclaim_cancel_cb(client, query):
    chat_id = int(query.matches[0].group(1))
    m = _auction_match(chat_id)
    if not await is_group_admin(client, chat_id, query.from_user.id):
        return await query.answer("Admins only!", show_alert=True)
    task = m.pop("reclaim_task", None) if m else None
    if task:
        task.cancel()
    try:
        await query.message.edit_text("✖ Auctioneer change cancelled.", parse_mode=ParseMode.HTML)
    except Exception:
        pass
    await query.answer("Cancelled.")


# ── /auctionstart ─────────────────────────────────────────────────────────────

@Client.on_message(filters.command("auctionstart") & filters.group)
async def auctionstart_cmd(client: Client, message: Message):
    chat_id = message.chat.id
    user    = message.from_user
    m       = _auction_match(chat_id)

    if not m:
        return await message.reply_text("❌ No active auction session. Use /play → 🔨 Auction to start.")
    if user.id != m["auctioneer_id"]:
        return await message.reply_text("🚫 Only the auctioneer can start a player auction.")
    if m.get("paused"):
        return await message.reply_text("⏸ Auction is paused. Use /resumeauction first.")
    if m["phase"] == "AUCTION_SETUP":
        return await message.reply_text("⚠️ Finish auction setup first (tap ✅ Confirm).")
    if m["phase"] == "AUCTION_BID":
        return await message.reply_text("⚠️ Bidding already in progress. Use /finalbid to close it.")

    if not _aucteams(m):
        return await message.reply_text("⚠️ No teams yet. Use /addteam first.")

    args        = message.command[1:]
    target_user = None
    base_price  = None

    if message.reply_to_message and message.reply_to_message.from_user:
        target_user = message.reply_to_message.from_user
        if args:
            try:
                base_price = int(args[0])
            except ValueError:
                return await message.reply_text("❌ Invalid base price.")
    elif len(args) >= 2:
        try:
            target_user = await client.get_users(args[0])
        except Exception:
            return await message.reply_text("❌ Could not find that user.")
        try:
            base_price = int(args[1])
        except ValueError:
            return await message.reply_text("❌ Invalid base price.")
    else:
        return await message.reply_text(
            "⚠️ <b>Usage:</b>\n"
            "• <code>/auctionstart @user base_price</code>\n"
            "• Reply to a user: <code>/auctionstart base_price</code>",
            parse_mode=ParseMode.HTML,
        )

    if base_price is None or base_price < 1:
        return await message.reply_text("❌ Base price must be at least 1.")

    uid         = target_user.id
    player_name = target_user.first_name or "Player"
    m["user_cache"][uid] = player_name

    before = len(m.get("unsold", []))
    m["unsold"] = [p for p in m.get("unsold", []) if p.get("player_id") != uid]
    if len(m["unsold"]) < before:
        try:
            await solo.db.auction_players.update_one(
                {"chat_id": chat_id, "player_id": uid},
                {"$set": {"status": "pending"}},
            )
        except Exception:
            pass

    stats = await _fetch_stats(uid)

    if stats:
        runs    = stats.get("total_runs", 0)
        wickets = stats.get("total_wickets", 0)
        matches = stats.get("matches", 0)
        bf      = stats.get("total_balls", 0)
        bb      = stats.get("total_bowling_balls", 0)
        rc      = stats.get("total_runs_conceded", 0)
        sr      = f"{(runs / bf * 100):.1f}" if bf > 0 else "0.0"
        econ    = f"{(rc / (bb / 6)):.2f}" if bb > 0 else "—"
        avg     = f"{(runs / max(1, matches - stats.get('not_outs', 0))):.1f}"
        tier    = _tier(stats)
        form    = _form_str(stats.get("form", ""))

        stats_block = (
            f"📊 <b>𝗙𝗢𝗥𝗠:</b> {form}\n"
            f"🎖️ <b>𝗧𝗜𝗘𝗥:</b> {tier}\n\n"
            "🏏 <b>𝗕𝗔𝗧𝗧𝗜𝗡𝗚</b>\n"
            f"🏃 Runs: <b>{runs}</b>  •  Avg: {avg}  •  S/R: {sr}\n"
            f"💥 6s: {stats.get('total_sixes',0)}  •  4s: {stats.get('total_fours',0)}  •  HS: {stats.get('highest_score',0)}\n"
            f"🔥 100s: {stats.get('hundreds',0)}  •  50s: {stats.get('fifties',0)}\n\n"
            "🎯 <b>𝗕𝗢𝗪𝗟𝗜𝗡𝗚</b>\n"
            f"⚾ Wickets: <b>{wickets}</b>  •  Econ: {econ}\n"
            f"🎩 Hat-Tricks: {stats.get('hattricks',0)}\n\n"
            "🧢 <b>𝗢𝗩𝗘𝗥𝗔𝗟𝗟</b>\n"
            f"🎮 Matches: {matches}  •  🏅 MOMs: {stats.get('motms',0)}\n"
        )
    else:
        stats_block = "<i>No career stats available yet.</i>\n"

    text = (
        "🚨 <b>𝗔𝗨𝗖𝗧𝗜𝗢𝗡 𝗟𝗜𝗩𝗘!</b> 🚨\n"
        "────┈┄┄╌╌╌╌┄┄┈────\n\n"
        f"👤 <b>Player:</b> {_m(uid, player_name)}\n"
        f"🆔 <code>{uid}</code>\n\n"
        + stats_block +
        "────┈┄┄╌╌╌╌┄┄┈────\n"
        f"💰 <b>Base Price:</b>  {base_price} shards\n"
        f"⏳ Use <code>/bid &lt;amount&gt;</code> to bid!  Closes in {BID_WINDOW}s.\n\n"
        f"🔨 <b>Auctioneer:</b> {_m(m['auctioneer_id'], m['auctioneer_name'])}"
    )
    await message.reply_text(text, parse_mode=ParseMode.HTML)

    dna_text = _cricket_dna(stats if stats else None)
    await message.reply_text(
        f"🧬 <b>Cricket DNA</b>\n\n{dna_text}",
        parse_mode=ParseMode.HTML,
    )

    m["current"] = {
        "player_id":        uid,
        "player_name":      player_name,
        "base_price":       base_price,
        "current_bid":      0,
        "leading_team":     None,
        "leading_owner_id": None,
        "end_time":         time.time() + BID_WINDOW,
        "timer_task":       None,
        "bid_history":      [],
        "team_cooldowns":   {},
    }
    m["phase"] = "AUCTION_BID"
    m["current"]["timer_task"] = asyncio.create_task(_auction_countdown(client, chat_id))


# ── countdown ─────────────────────────────────────────────────────────────────

async def _auction_countdown(client: Client, chat_id: int):
    WARN_AT = {15, 10, 5, 3, 2, 1}
    try:
        while True:
            m = _auction_match(chat_id)
            if not m or m.get("phase") != "AUCTION_BID" or m.get("paused"):
                return

            cur = m.get("current")
            if not cur:
                return

            remaining = int(cur["end_time"] - time.time())
            if remaining <= 0:
                await _finalize(client, chat_id)
                return

            if remaining in WARN_AT:
                try:
                    await client.send_message(
                        chat_id,
                        f"⏳ <b>{remaining}s</b> remaining!",
                        parse_mode=ParseMode.HTML,
                    )
                except Exception:
                    pass

            await asyncio.sleep(1)
    except asyncio.CancelledError:
        pass


# ── /bid ──────────────────────────────────────────────────────────────────────

@Client.on_message(filters.command("bid") & filters.group)
async def bid_cmd(client: Client, message: Message):
    chat_id = message.chat.id
    user    = message.from_user
    m       = _auction_match(chat_id)

    if not m or m.get("phase") != "AUCTION_BID":
        return await message.reply_text("⚠️ No active bidding right now.")
    if m.get("paused"):
        return await message.reply_text("⏸ Auction is paused.")

    cur = m.get("current")
    if not cur:
        return

    team_doc = _team_by_owner(m, user.id)
    if not team_doc:
        return await message.reply_text("⚠️ You don't own a registered team in this auction.")

    team_name = team_doc["team_name"]
    purse     = team_doc["purse"]
    count     = len(team_doc.get("players", []))
    max_pl    = m["max_players"]

    if count >= max_pl:
        return await message.reply_text(
            f"🚫 <b>Squad Full!</b> {html.escape(team_name)} already has {count}/{max_pl} players.",
            parse_mode=ParseMode.HTML,
        )

    if cur["leading_team"] == team_name:
        return await message.reply_text("⚠️ Your team already has the highest bid. Wait for others.")

    args = message.command[1:]
    if not args:
        min_show = cur["base_price"] if cur["current_bid"] == 0 else cur["current_bid"] + _inc(cur["current_bid"])
        return await message.reply_text(
            f"⚠️ Usage: <code>/bid &lt;amount&gt;</code>\n"
            f"💰 Min bid: <b>{min_show}</b> shards",
            parse_mode=ParseMode.HTML,
        )

    try:
        amount = int(args[0])
    except ValueError:
        return await message.reply_text("❌ Invalid amount — use a whole number.")

    min_bid = cur["base_price"] if cur["current_bid"] == 0 else cur["current_bid"] + _inc(cur["current_bid"])

    if amount < min_bid:
        return await message.reply_text(
            f"⚠️ Minimum bid is <b>{min_bid}</b> shards (current: {cur['current_bid']})",
            parse_mode=ParseMode.HTML,
        )
    if amount > purse:
        return await message.reply_text(
            f"❌ <b>Insufficient purse!</b>\n"
            f"💰 {html.escape(team_name)} has only <b>{purse}</b> shards.",
            parse_mode=ParseMode.HTML,
        )

    elapsed = time.time() - cur["team_cooldowns"].get(team_name, 0)
    if elapsed < BID_COOLDOWN:
        return await message.reply_text(
            f"⏳ Wait <b>{int(BID_COOLDOWN - elapsed)}s</b> before bidding again.",
            parse_mode=ParseMode.HTML,
        )

    cur["current_bid"]      = amount
    cur["leading_team"]     = team_name
    cur["leading_owner_id"] = user.id
    cur["end_time"]         = time.time() + BID_WINDOW
    cur["team_cooldowns"][team_name] = time.time()
    cur["bid_history"].append({"user_id": user.id, "team": team_name, "amount": amount, "ts": time.time()})

    if cur.get("timer_task") and cur["timer_task"].done():
        cur["timer_task"] = asyncio.create_task(_auction_countdown(client, chat_id))

    bid_caption = (
        "🏆 <b>𝗡𝗲𝘄 𝗕𝗶𝗱!</b>\n\n"
        f"↳ 𝗦𝗲𝗹𝗲𝗰𝘁𝗼𝗿: {user.mention}\n"
        f"   𝗧𝗲𝗮𝗺: <b>{html.escape(team_name)}</b>\n"
        f"   𝗖𝗹𝗮𝗶𝗺: <b>{amount} ©</b>\n\n"
        f"↳ 𝗣𝗹𝗮𝘆𝗲𝗿: <b>{html.escape(cur['player_name'])}</b>"
    )
    asyncio.create_task(_send_slot_file(client, chat_id, "bid", caption=bid_caption, fallback_text=bid_caption))


# ── /finalbid ─────────────────────────────────────────────────────────────────

@Client.on_message(filters.command("finalbid") & filters.group)
async def finalbid_cmd(client: Client, message: Message):
    chat_id = message.chat.id
    m       = _auction_match(chat_id)

    if not m:
        return await message.reply_text("❌ No active auction session.")
    if m.get("paused"):
        return await message.reply_text("⏸ Auction is paused. Use /resumeauction first.")
    if message.from_user.id != m["auctioneer_id"]:
        return await message.reply_text("🚫 Auctioneer only.")
    if m.get("phase") != "AUCTION_BID":
        return await message.reply_text("⚠️ No active bidding round.")

    cur = m.get("current")
    if cur:
        task = cur.get("timer_task")
        if task and not task.done():
            task.cancel()

    await _finalize(client, chat_id)


# ── /pauseauction ─────────────────────────────────────────────────────────────

@Client.on_message(filters.command("pauseauction") & filters.group)
async def pauseauction_cmd(client: Client, message: Message):
    chat_id = message.chat.id
    user    = message.from_user
    m       = _auction_match(chat_id)

    if not m:
        return await message.reply_text("❌ No active auction session.")
    if user.id != m["auctioneer_id"] and not await is_group_admin(client, chat_id, user.id):
        return await message.reply_text("🚫 Auctioneer or admin only.")
    if m.get("paused"):
        return await message.reply_text("⏸ Auction is already paused.")

    m["paused"] = True
    cur = m.get("current")
    if cur:
        task = cur.get("timer_task")
        if task and not task.done():
            task.cancel()
        cur["time_remaining"] = max(0, int(cur["end_time"] - time.time()))

    clean_m = {}
    for k, v in m.items():
        if k in ("client", "timer_task", "reclaim_task"):
            continue
        if k == "current" and isinstance(v, dict):
            clean_m[k] = {ck: cv for ck, cv in v.items() if ck not in ("timer_task", "reclaim_task")}
        else:
            try:
                json.dumps(v, default=str)
                clean_m[k] = copy.deepcopy(v)
            except Exception:
                clean_m[k] = str(v) 

    await save_auction_snapshot(chat_id, clean_m)

    teams = _aucteams(m)
    total_sold  = sum(len(t.get("players", [])) for t in teams)
    total_spent = sum(t["budget"] - t.get("purse", t["budget"]) for t in teams)
    backup_sent = False

    if teams:
        try:
            backup_buf = await asyncio.to_thread(_build_excel, m, teams)
            backup_buf.name = "auction_backup.xlsx"
            await client.send_document(
                chat_id,
                document=backup_buf,
                caption=(
                    "📦 <b>𝗔𝗨𝗖𝗧𝗜𝗢𝗡 𝗣𝗔𝗨𝗦𝗘 𝗕𝗔𝗖𝗞𝗨𝗣</b>\n"
                    "────┈┄┄╌╌╌╌┄┄┈────\n\n"
                    f"🏳️ <b>Teams:</b>        {len(teams)}\n"
                    f"🧑 <b>Players Sold:</b> {total_sold}\n"
                    f"💰 <b>Total Spent:</b>  {total_spent} shards\n\n"
                    "✅ State saved to DB — auction survives a bot restart.\n"
                    "Use <code>/resumeauction</code> to continue."
                ),
                parse_mode=ParseMode.HTML,
            )
            backup_sent = True
        except Exception as e:
            print(f"[pauseauction] backup Excel error: {e}")

    try:
        json_buf = await asyncio.to_thread(_build_json_backup, m)
        json_buf.name = f"auction_state_{chat_id}.json"
        await client.send_document(
            chat_id,
            document=json_buf,
            caption=(
                "🗂 <b>JSON State Backup</b>\n"
                f"Chat: <code>{chat_id}</code>  ·  "
                f"Sold: {total_sold}  ·  Spent: {total_spent} ©\n\n"
                "📌 Reply to this file with <code>/aucrestore</code> (in DM) to restore."
            ),
            parse_mode=ParseMode.HTML,
        )
    except Exception as e:
        print(f"[pauseauction] JSON backup error: {e}")

    if not backup_sent:
        await message.reply_text(
            "⏸ <b>𝗔𝗨𝗖𝗧𝗜𝗢𝗡 𝗣𝗔𝗨𝗦𝗘𝗗</b>\n"
            "────┈┄┄╌╌╌╌┄┄┈────\n\n"
            "All bidding is on hold. State saved to DB.\n"
            "Use <code>/resumeauction</code> to continue.",
            parse_mode=ParseMode.HTML,
        )


# ── /resumeauction ────────────────────────────────────────────────────────────

@Client.on_message(filters.command("resumeauction") & filters.group)
async def resumeauction_cmd(client: Client, message: Message):
    chat_id = message.chat.id
    user    = message.from_user
    m       = _auction_match(chat_id)

    if not m:
        return await message.reply_text("❌ No active auction session.")
    if user.id != m["auctioneer_id"] and not await is_group_admin(client, chat_id, user.id):
        return await message.reply_text("🚫 Auctioneer or admin only.")
    if not m.get("paused"):
        return await message.reply_text("▶️ Auction is not paused.")

    if solo.has_game(chat_id) or (chat_id in solo.tours):
        return await message.reply_text(
            "🚫 <b>A game is already live in this group.</b>\n"
            "You can't resume the auction while a match is in progress — "
            "end the current game first with <code>/cancel</code>.",
            parse_mode=ParseMode.HTML,
        )

    m["paused"] = False
    cur = m.get("current")
    if cur and m.get("phase") == "AUCTION_BID":
        remaining = cur.get("time_remaining", BID_WINDOW)
        cur["end_time"]   = time.time() + remaining
        cur["timer_task"] = asyncio.create_task(_auction_countdown(client, chat_id))

    await message.reply_text(
        "▶️ <b>𝗔𝗨𝗖𝗧𝗜𝗢𝗡 𝗥𝗘𝗦𝗨𝗠𝗘𝗗</b>\n"
        "────┈┄┄╌╌╌╌┄┄┈────\n\n"
        "Bidding is back on!\n"
        + (f"⏳ <b>{cur.get('time_remaining', BID_WINDOW)}s</b> remaining for current player." if cur else ""),
        parse_mode=ParseMode.HTML,
    )


# ── /endauction ─────────────────────────────────────────────────────────────

@Client.on_message(filters.command("endauction") & filters.group)
async def endauction_cmd(client: Client, message: Message):
    chat_id = message.chat.id
    user    = message.from_user
    m       = _auction_match(chat_id)

    if not m:
        stale = await get_session(chat_id)
        if not stale:
            return await message.reply_text("❌ No active auction session.")

        snap = await load_auction_snapshot(chat_id)
        if snap:
            ACTIVE_MATCHES[chat_id] = snap
            m = _auction_match(chat_id)
            if m:
                await message.reply_text(
                    "♻️ <b>Auction state restored from backup!</b>\n"
                    "Now showing end confirmation…",
                    parse_mode=ParseMode.HTML,
                )
            else:
                snap = None 

        if not m:
            if not await is_group_admin(client, chat_id, user.id):
                return await message.reply_text("🚫 Admin only to clear stale session.")
            kb = InlineKeyboardMarkup([[
                InlineKeyboardButton("🗑 Clear Stale Session", callback_data=f"auc_stale_clear_{chat_id}"),
                InlineKeyboardButton("✖ Cancel", callback_data=f"auc_end_cancel_{chat_id}"),
            ]])
            return await message.reply_text(
                "⚠️ <b>No live auction data found.</b>\n\n"
                "There is a stale session record in the DB but no team/player data.\n"
                "Click below to clear it so a fresh auction can start.",
                parse_mode=ParseMode.HTML,
                reply_markup=kb,
            )

    if user.id != m["auctioneer_id"] and not await is_group_admin(client, chat_id, user.id):
        return await message.reply_text("🚫 Auctioneer or admin only.")

    teams = _aucteams(m)
    total_sold  = sum(len(t.get("players", [])) for t in teams)
    total_spent = sum(t["budget"] - t.get("purse", t["budget"]) for t in teams)

    kb = InlineKeyboardMarkup([[
        InlineKeyboardButton("✅ Yes, End & Export", callback_data=f"auc_end_confirm_{chat_id}"),
        InlineKeyboardButton("✖ Cancel", callback_data=f"auc_end_cancel_{chat_id}"),
    ]])
    await message.reply_text(
        "⚠️ <b>End Auction?</b>\n"
        "────┈┄┄╌╌╌╌┄┄┈────\n\n"
        f"🏳️ <b>Teams:</b>        {len(teams)}\n"
        f"🧑 <b>Players Sold:</b> {total_sold}\n"
        f"💰 <b>Total Spent:</b>  {total_spent} shards\n\n"
        "This will generate the Excel report and <b>permanently close</b> the session.",
        parse_mode=ParseMode.HTML,
        reply_markup=kb,
    )


@Client.on_callback_query(filters.regex(r"^auc_end_confirm_(-?\d+)$"))
async def auc_end_confirm_cb(client: Client, query: CallbackQuery):
    chat_id = int(query.matches[0].group(1))
    user    = query.from_user
    m       = _auction_match(chat_id)

    if not m:
        return await query.answer("❌ Auction state not found. Already ended?", show_alert=True)
    if user.id != m["auctioneer_id"] and not await is_group_admin(client, chat_id, user.id):
        return await query.answer("🚫 Auctioneer or admin only.", show_alert=True)

    await query.answer("Generating report…")
    try:
        await query.message.edit_reply_markup(None)
    except Exception:
        pass

    cur = m.get("current")
    if cur:
        task = cur.get("timer_task")
        if task and not task.done():
            task.cancel()

    teams = _aucteams(m)

    processing = await client.send_message(
        chat_id, "⏳ <b>Generating auction report…</b>", parse_mode=ParseMode.HTML
    )

    excel_buf, json_buf = await asyncio.gather(
        asyncio.to_thread(_build_excel, m, teams),
        asyncio.to_thread(_build_json_backup, m),
    )

    await clear_session_data(chat_id)
    await delete_auction_snapshot(chat_id)
    ACTIVE_MATCHES.pop(chat_id, None)

    try:
        await processing.delete()
    except Exception:
        pass

    total_sold  = sum(len(t.get("players", [])) for t in teams)
    total_spent = sum(t["budget"] - t.get("purse", t["budget"]) for t in teams)

    summary = (
        "🏁 <b>𝗔𝗨𝗖𝗧𝗜𝗢𝗡 𝗘𝗡𝗗𝗘𝗗</b>\n"
        "────┈┄┄╌╌╌╌┄┄┈────\n\n"
        f"🏳️ <b>Teams:</b>         {len(teams)}\n"
        f"🧑 <b>Players Sold:</b>  {total_sold}\n"
        f"💰 <b>Total Spent:</b>   {total_spent} shards\n\n"
        "📊 Full report attached below."
    )

    excel_buf.name = "auction_report.xlsx"
    await client.send_document(
        chat_id,
        document=excel_buf,
        caption=summary,
        parse_mode=ParseMode.HTML,
    )

    try:
        json_buf.name = f"auction_final_{chat_id}.json"
        await client.send_document(
            chat_id,
            document=json_buf,
            caption=(
                "🗂 <b>Final JSON Archive</b>\n"
                f"Chat: <code>{chat_id}</code>  ·  "
                f"Sold: {total_sold}  ·  Spent: {total_spent} ©\n\n"
                "📌 DM the bot and reply to this file with <code>/aucrestore</code> to restore anytime."
            ),
            parse_mode=ParseMode.HTML,
        )
    except Exception as e:
        print(f"[endauction] JSON archive error: {e}")

    try:
        chat_obj = await client.get_chat(chat_id)
        group_title = chat_obj.title or "Unknown Group"
        auc_name = m.get("auctioneer_name", "Auctioneer")
        await client.send_message(
            Config.LOG_CHANNEL,
            "🏁 <b>𝗔𝗨𝗖𝗧𝗜𝗢𝗡 𝗘𝗡𝗗𝗘𝗗</b>\n"
            "────┈┄┄╌╌╌╌┄┄┈────\n\n"
            f"📛 <b>Group:</b> {html.escape(group_title)}\n"
            f"🆔 <code>{chat_id}</code>\n"
            f"🎙️ <b>Auctioneer:</b> {html.escape(auc_name)}\n"
            f"🏳️ <b>Teams:</b> {len(teams)}\n"
            f"🧑 <b>Players Sold:</b> {total_sold}\n"
            f"💰 <b>Total Spent:</b> {total_spent} shards",
            parse_mode=ParseMode.HTML,
        )
    except Exception:
        pass


@Client.on_callback_query(filters.regex(r"^auc_end_cancel_(-?\d+)$"))
async def auc_end_cancel_cb(client: Client, query: CallbackQuery):
    await query.answer("Cancelled.")
    try:
        await query.message.delete()
    except Exception:
        pass


@Client.on_callback_query(filters.regex(r"^auc_stale_clear_(-?\d+)$"))
async def auc_stale_clear_cb(client: Client, query: CallbackQuery):
    chat_id = int(query.matches[0].group(1))
    if not await is_group_admin(client, chat_id, query.from_user.id):
        return await query.answer("Admins only.", show_alert=True)
    await query.answer("Clearing…")
    await clear_session_data(chat_id)
    await delete_auction_snapshot(chat_id)
    try:
        await query.message.edit_text(
            "🧹 <b>Stale session cleared.</b>\n"
            "You can now start a fresh auction with /play → 🔨 Auction.",
            parse_mode=ParseMode.HTML,
        )
    except Exception:
        pass


def _build_json_backup(m: dict) -> io.BytesIO:
    snap = {}
    for k, v in m.items():
        if k in ("client", "timer_task", "reclaim_task"):
            continue
        if k == "current" and isinstance(v, dict):
            snap[k] = {ck: cv for ck, cv in v.items() if ck not in ("timer_task", "reclaim_task")}
        else:
            try:
                snap[k] = copy.deepcopy(v)
            except Exception:
                pass
    buf = io.BytesIO(json.dumps(snap, indent=2, default=str).encode())
    buf.seek(0)
    return buf


def _build_excel(m: dict, teams: list) -> io.BytesIO:
    from openpyxl import Workbook
    from openpyxl.styles import Font, Alignment, PatternFill, Border, Side
    from openpyxl.utils import get_column_letter

    HDR_FILL  = PatternFill("solid", fgColor="0288D1")  
    HDR2_FILL = PatternFill("solid", fgColor="0277BD")   
    ROW1_FILL = PatternFill("solid", fgColor="E3F2FD")  
    ROW2_FILL = PatternFill("solid", fgColor="FAFEFF")   
    SUM_FILL  = PatternFill("solid", fgColor="F0F8FF")   
    SEP_FILL  = PatternFill("solid", fgColor="B3E5FC")   

    HDR_FONT  = Font(bold=True, color="FFFFFF", size=11)
    META_K    = Font(bold=True, color="01579B", size=10)
    META_V    = Font(color="0D47A1", size=10)
    ROW_FONT  = Font(color="1A237E", size=10)
    TITLE_F   = Font(bold=True, color="01579B", size=15)
    TEAM_F    = Font(bold=True, color="FFFFFF", size=12)

    CENTER = Alignment(horizontal="center", vertical="center")
    LEFT   = Alignment(horizontal="left",   vertical="center", wrap_text=True)

    bdr    = Side(border_style="thin", color="B0BEC5")
    BORDER = Border(left=bdr, right=bdr, top=bdr, bottom=bdr)

    def _w(ws, row, col, val, font=None, fill=None, align=None, height=None):
        c = ws.cell(row=row, column=col, value=val)
        if font:   c.font      = font
        if fill:   c.fill      = fill
        if align:  c.alignment = align
        c.border = BORDER
        if height: ws.row_dimensions[row].height = height
        return c

    def _title_row(ws, text, ncols, row=1):
        ws.merge_cells(start_row=row, start_column=1, end_row=row, end_column=ncols)
        c = ws.cell(row=row, column=1, value=text)
        c.font      = TITLE_F
        c.fill      = HDR_FILL
        c.alignment = CENTER
        c.border    = BORDER
        ws.row_dimensions[row].height = 30

    def _hdr_row(ws, headers, row, widths=None):
        for ci, h in enumerate(headers, 1):
            _w(ws, row, ci, h, HDR_FONT, HDR2_FILL, CENTER, 22)
        if widths:
            for ci, w in enumerate(widths, 1):
                ws.column_dimensions[get_column_letter(ci)].width = w
        ws.sheet_view.showGridLines = False

    def _data_row(ws, row, values, height=18):
        fill = ROW1_FILL if row % 2 == 0 else ROW2_FILL
        for ci, val in enumerate(values, 1):
            _w(ws, row, ci, val, ROW_FONT, fill, CENTER, height)

    wb = Workbook()
    total_sold  = sum(len(t.get("players", [])) for t in teams)
    total_spent = sum(t["budget"] - t.get("purse", t["budget"]) for t in teams)

    ws1 = wb.active
    ws1.title = "Summary"
    ws1.sheet_view.showGridLines = False

    _title_row(ws1, "  AUCTION SESSION REPORT", 2)
    meta = [
        ("Auctioneer",    m.get("auctioneer_name", "—")),
        ("Budget / Team", f"{m['budget']} shards"),
        ("Max Players",   str(m["max_players"])),
        ("Total Teams",   str(len(teams))),
        ("Players Sold",  str(total_sold)),
        ("Total Spent",   f"{total_spent} shards"),
        ("Report Date",   datetime.utcnow().strftime("%Y-%m-%d %H:%M UTC")),
    ]
    for i, (k, v) in enumerate(meta, start=2):
        _w(ws1, i, 1, k, META_K, SUM_FILL, LEFT, 20)
        c2 = ws1.cell(row=i, column=2, value=v)
        c2.font = META_V; c2.fill = ROW2_FILL; c2.alignment = LEFT; c2.border = BORDER
        ws1.row_dimensions[i].height = 20

    ws1.column_dimensions["A"].width = 24
    ws1.column_dimensions["B"].width = 38

    ws2 = wb.create_sheet("Teams Overview")
    _title_row(ws2, "  ALL TEAMS — PURSE & SQUAD", 7)
    _hdr_row(ws2, ["#", "Team Name", "Captain", "Owner ID", "Purse Left", "Spent", "Squad"],
             row=2, widths=[4, 26, 24, 16, 12, 12, 8])

    for ri, t in enumerate(teams, 3):
        players = t.get("players", [])
        owner_id = t.get("owner_id", "—")
        captain  = t.get("owner_name", "—")
        _data_row(ws2, ri, [
            ri - 2,
            t["team_name"],
            captain,
            owner_id,
            t.get("purse", t["budget"]),
            t["budget"] - t.get("purse", t["budget"]),
            f"{len(players)}/{t.get('max_players', m['max_players'])}",
        ], 19)

    ws3 = wb.create_sheet("Sold Players")
    _title_row(ws3, "  ALL SOLD PLAYERS", 6)
    _hdr_row(ws3, ["#", "Player Name", "Player ID", "Team", "Captain", "Price (shards)"],
             row=2, widths=[4, 28, 16, 24, 22, 14])

    idx = 1
    for t in teams:
        captain = t.get("owner_name", "—")
        for p in t.get("players", []):
            _data_row(ws3, idx + 2, [
                idx,
                p.get("player_name", "—"),
                p.get("player_id", "—"),
                t["team_name"],
                captain,
                p.get("price", 0),
            ], 18)
            idx += 1

    for t in teams:
        tname   = t["team_name"]
        captain = t.get("owner_name", "—")
        owner_id = t.get("owner_id", "—")
        budget  = t["budget"]
        purse   = t.get("purse", budget)
        spent   = budget - purse
        players = t.get("players", [])
        max_pl  = t.get("max_players", m["max_players"])

        sheet_name = tname[:28]
        ws = wb.create_sheet(sheet_name)
        ws.sheet_view.showGridLines = False

        _title_row(ws, f"  {tname.upper()}", 4)

        info_rows = [
            ("Captain", captain),
            ("Owner ID", str(owner_id)),
            ("Budget",   f"{budget} shards"),
            ("Purse Left", f"{purse} shards"),
            ("Spent",    f"{spent} shards"),
            ("Squad",    f"{len(players)} / {max_pl}"),
        ]
        for i, (k, v) in enumerate(info_rows, start=2):
            _w(ws, i, 1, k, META_K, SUM_FILL, LEFT, 19)
            c2 = ws.cell(row=i, column=2, value=v)
            c2.font = META_V; c2.fill = ROW2_FILL; c2.alignment = LEFT; c2.border = BORDER
            ws.merge_cells(start_row=i, start_column=2, end_row=i, end_column=4)

        sep_row = 2 + len(info_rows) + 1
        ws.merge_cells(start_row=sep_row, start_column=1, end_row=sep_row, end_column=4)
        c_sep = ws.cell(row=sep_row, column=1, value="SQUAD ROSTER")
        c_sep.font = TEAM_F; c_sep.fill = SEP_FILL; c_sep.alignment = CENTER; c_sep.border = BORDER
        ws.row_dimensions[sep_row].height = 22

        _hdr_row(ws, ["#", "Player Name", "Player ID", "Price (shards)"],
                 row=sep_row + 1, widths=[4, 30, 16, 14])

        if players:
            for pi, p in enumerate(players, start=1):
                _data_row(ws, sep_row + 1 + pi, [
                    pi,
                    p.get("player_name", "—"),
                    p.get("player_id", "—"),
                    p.get("price", 0),
                ], 18)
        else:
            ws.merge_cells(
                start_row=sep_row + 2, start_column=1,
                end_row=sep_row + 2, end_column=4,
            )
            c_emp = ws.cell(row=sep_row + 2, column=1, value="No players bought")
            c_emp.font = ROW_FONT; c_emp.fill = ROW2_FILL
            c_emp.alignment = CENTER; c_emp.border = BORDER

    unsold = m.get("unsold", [])
    if unsold:
        ws_u = wb.create_sheet("Unsold Players")
        ws_u.sheet_view.showGridLines = False
        _title_row(ws_u, "  UNSOLD PLAYERS", 3)
        _hdr_row(ws_u, ["#", "Player Name", "Base Price (shards)"],
                 row=2, widths=[4, 32, 18])
        for ui, up in enumerate(unsold, start=1):
            _data_row(ws_u, ui + 2, [
                ui,
                up.get("player_name", "—"),
                up.get("base_price", "—"),
            ], 18)

    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    return buf


async def _send_slot_file(
    client: Client,
    chat_id: int,
    slot: str,
    caption: str | None = None,
    fallback_text: str | None = None,
) -> None:
    try:
        doc = await get_file(slot)
        if not doc:
            if fallback_text:
                await client.send_message(chat_id, fallback_text, parse_mode=ParseMode.HTML)
            return
        fid   = doc["file_id"]
        ftype = doc.get("file_type", "document")
        cap   = caption or ""
        if ftype == "video":
            await client.send_video(chat_id, video=fid, caption=cap, parse_mode=ParseMode.HTML)
        elif ftype == "animation":
            await client.send_animation(chat_id, animation=fid, caption=cap, parse_mode=ParseMode.HTML)
        elif ftype == "photo":
            await client.send_photo(chat_id, photo=fid, caption=cap, parse_mode=ParseMode.HTML)
        elif ftype == "audio":
            await client.send_audio(chat_id, audio=fid, caption=cap, parse_mode=ParseMode.HTML)
        elif ftype == "sticker":
            await client.send_sticker(chat_id, sticker=fid)
            if cap:
                await client.send_message(chat_id, cap, parse_mode=ParseMode.HTML)
        else:
            await client.send_document(chat_id, document=fid, caption=cap, parse_mode=ParseMode.HTML)
    except Exception:
        if fallback_text:
            try:
                await client.send_message(chat_id, fallback_text, parse_mode=ParseMode.HTML)
            except Exception:
                pass


async def _dm_sold_player(
    client: Client,
    chat_id: int,
    player_id: int,
    player_name: str,
    team_name: str,
    owner_id: int,
    owner_name: str,
    price: int,
):
    try:
        chat_title = "the auction"
        try:
            chat = await client.get_chat(chat_id)
            chat_title = chat.title or "the auction"
        except Exception:
            pass

        await client.send_message(
            player_id,
            "🎊 <b>𝗬𝗢𝗨'𝗩𝗘 𝗕𝗘𝗘𝗡 𝗦𝗢𝗟𝗗!</b>\n"
            "────┈┄┄╌╌╌╌┄┄┈────\n\n"
            f"You are now part of <b>{html.escape(team_name)}</b>\n"
            f"in the auction at <b>{html.escape(chat_title)}</b>.\n\n"
            f"👑 <b>Your Captain:</b> {_m(owner_id, owner_name)}\n"
            f"💰 <b>Sold for:</b> {price} shards\n\n"
            "Good luck out there! 🏏",
            parse_mode=ParseMode.HTML,
        )
    except Exception:
        pass  

async def _finalize(client: Client, chat_id: int):
    m = _auction_match(chat_id)
    if not m:
        return

    cur = m.get("current")
    if not cur:
        return

    m["current"] = None
    m["phase"]   = "AUCTION_LIVE"

    pid  = cur["player_id"]
    name = cur["player_name"]
    base = cur["base_price"]

    if not cur["leading_team"]:
        m.setdefault("unsold", []).append(
            {"player_id": pid, "player_name": name, "base_price": base}
        )
        await client.send_message(
            chat_id,
            "❌ <b>𝗨𝗡𝗦𝗢𝗟𝗗!</b>\n\n"
            f"👤 {_m(pid, name)}\n"
            f"💸 Base: <b>{base} ©</b>  ·  No bids received\n\n"
            "📋 Use <code>/unsold</code> to view all unsold players.",
            parse_mode=ParseMode.HTML,
        )
        return

    team_name   = cur["leading_team"]
    owner_id    = cur["leading_owner_id"]
    final_price = cur["current_bid"]

    _sell_to_team(m, team_name, pid, name, final_price)

    owner_name = m["user_cache"].get(owner_id, "Owner")

    sold_caption = (
        "💓 <b>ᴘʟᴀʏᴇʀ ꜱᴏʟᴅ!</b> 💓\n\n"
        f"➲ <b>ᴘʟᴀʏᴇʀ:</b> {_m(pid, name)}\n"
        f"➲ <b>ɪᴅ:</b> <code>{pid}</code>\n\n"
        f"💰 <b>ʙᴀꜱᴇ ᴘʀɪᴄᴇ:</b> {base} ©\n"
        f"🏷️ <b>ꜱᴏʟᴅ ᴘʀɪᴄᴇ:</b> {final_price} ©\n"
        f"👑 <b>ᴛᴇᴀᴍ:</b> {html.escape(team_name)}\n"
        f"🎙️ <b>ʙɪᴅ ʙʏ:</b> {_m(owner_id, owner_name)}\n\n"
        "🎯 Auctioneer, use <code>/auctionstart</code> for the next player."
    )

    asyncio.create_task(_send_slot_file(client, chat_id, "sold", caption=sold_caption, fallback_text=sold_caption))
    asyncio.create_task(_dm_sold_player(client, chat_id, pid, name, team_name, owner_id, owner_name, final_price))


@Client.on_message(filters.command("unsold") & filters.group)
async def unsold_cmd(client: Client, message: Message):
    chat_id = message.chat.id
    m       = _auction_match(chat_id)

    if not m:
        return await message.reply_text(
            "❌ <b>𝗡𝗼 𝗔𝗰𝘁𝗶𝘃𝗲 𝗔𝘂𝗰𝘁𝗶𝗼𝗻</b>\n\n"
            "<i>Start one with /play → 🔨 Auction</i>",
            parse_mode=ParseMode.HTML,
        )

    unsold = m.get("unsold", [])

    if not unsold:
        return await message.reply_text(
            "🎉 <b>𝗡𝗼 𝗨𝗻𝘀𝗼𝗹𝗱 𝗣𝗹𝗮𝘆𝗲𝗿𝘀</b>\n\n"
            "<i>Every player auctioned so far has been sold.</i>",
            parse_mode=ParseMode.HTML,
        )

    lines = []
    for i, p in enumerate(unsold, 1):
        pid   = p.get("player_id") or 0
        pname = p.get("player_name", "Unknown")   
        base  = p.get("base_price", 0)
        lines.append(
            f"<code>{i:02}.</code> {_m(pid, pname)}\n"
            f"       Base: <b>{base} ©</b>"
        )

    body = (
        f"❌ <b>𝗨𝗻𝘀𝗼𝗹𝗱 𝗣𝗹𝗮𝘆𝗲𝗿𝘀</b>  <code>[{len(unsold)}]</code>\n\n"
        + "\n\n".join(lines)
        + "\n\n<i>Use /auctionstart to re-auction any of these players.</i>"
    )
    await message.reply_text(body, parse_mode=ParseMode.HTML)


@Client.on_message(filters.command("reset") & filters.group)
async def reset_cmd(client: Client, message: Message):
    chat_id = message.chat.id
    user    = message.from_user
    m       = _auction_match(chat_id)

    if not m:
        return await message.reply_text("❌ No active auction session.")
    if user.id != m["auctioneer_id"] and not await is_group_admin(client, chat_id, user.id):
        return await message.reply_text("🚫 Auctioneer or admin only.")
    if m.get("phase") == "AUCTION_BID":
        return await message.reply_text("⚠️ Cannot reset a player while bidding is in progress. Use /finalbid first.")

    target_user = None
    args = message.command[1:]

    if message.reply_to_message and message.reply_to_message.from_user:
        target_user = message.reply_to_message.from_user
    elif args:
        try:
            target_user = await client.get_users(args[0])
        except Exception:
            return await message.reply_text("❌ Could not find that user.")
    else:
        return await message.reply_text(
            "⚠️ <b>Usage:</b>\n"
            "• <code>/reset @username</code>\n"
            "• Reply to a player's message + <code>/reset</code>",
            parse_mode=ParseMode.HTML,
        )

    target_id = target_user.id

    found_team = None
    found_player = None
    for t in m.get("aucteams", {}).values():
        for p in t.get("players", []):
            if p["player_id"] == target_id:
                found_team   = t
                found_player = p
                break
        if found_team:
            break

    if not found_team:
        return await message.reply_text(
            f"⚠️ {_m(target_id, target_user.first_name or 'Player')} is not in any team's squad.",
            parse_mode=ParseMode.HTML,
        )

    price = found_player["price"]
    found_team["players"] = [p for p in found_team["players"] if p["player_id"] != target_id]
    found_team["purse"]  += price

    m.setdefault("unsold", []).append({
        "player_id":   target_id,
        "player_name": found_player["player_name"],
        "base_price":  found_player.get("base_price", price),
    })

    pname     = html.escape(found_player["player_name"])
    tname     = html.escape(found_team["team_name"])
    new_purse = found_team["purse"]

    await message.reply_text(
        "🔄 <b>𝗣𝗹𝗮𝘆𝗲𝗿 𝗥𝗲𝘀𝗲𝘁</b>\n\n"
        f"👤 {_m(target_id, pname)} removed from <b>{tname}</b>\n"
        f"💰 <b>{price} ©</b> refunded  ·  New purse: <b>{new_purse} ©</b>\n\n"
        f"📋 Player moved to unsold list. Use <code>/auctionstart</code> to re-auction.",
        parse_mode=ParseMode.HTML,
    )