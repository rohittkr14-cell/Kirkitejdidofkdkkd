"""
Auction Mode — core logic (in-memory teams via match["aucteams"]).
Converted for Telebot & MongoDB.
"""

import asyncio
import copy
import html
import io
import json
import time
import re
import random
from datetime import datetime

# Import setup from your solo file
import solo
from telebot.types import InlineKeyboardMarkup, InputMediaPhoto

# In-memory match tracking for auction
ACTIVE_MATCHES = {}

CLAIM_TIMEOUT  = 120
BID_WINDOW     = 30
BID_COOLDOWN   = 8
DEFAULT_BUDGET = 120
DEFAULT_MAX_PL = 11
AUCTION_IMAGE  = "auction.jpg"  # Changed to use local file

_CLAIM_STATE: dict = {}

# ── DATABASE HELPERS (Mapped to solo.db) ──────────────────────────────────────

async def get_session(chat_id: int):
    return await solo.db.auction_sessions.find_one({"chat_id": chat_id})

async def create_session(chat_id: int, auc_id: int, budget: int, max_pl: int):
    await solo.db.auction_sessions.update_one(
        {"chat_id": chat_id},
        {"$set": {"auctioneer_id": auc_id, "budget": budget, "max_players": max_pl}},
        upsert=True
    )

async def clear_session_data(chat_id: int):
    await solo.db.auction_sessions.delete_one({"chat_id": chat_id})

async def save_auction_snapshot(chat_id: int, m: dict):
    snap = {}
    for k, v in m.items():
        if k in ("timer_task", "reclaim_task"): continue
        if k == "current" and isinstance(v, dict):
            snap[k] = {ck: cv for ck, cv in v.items() if ck != "timer_task"}
        else:
            try: snap[k] = copy.deepcopy(v)
            except Exception: pass
            
    # Extremely safe serialization before sending to Mongo
    safe_snap = json.loads(json.dumps(snap, default=str))
    await solo.db.auction_snapshots.update_one({"chat_id": chat_id}, {"$set": {"data": safe_snap}}, upsert=True)

async def load_auction_snapshot(chat_id: int):
    doc = await solo.db.auction_snapshots.find_one({"chat_id": chat_id})
    return doc.get("data") if doc else None

async def delete_auction_snapshot(chat_id: int):
    await solo.db.auction_snapshots.delete_one({"chat_id": chat_id})


# ── helpers ───────────────────────────────────────────────────────────────────

def _m(uid: int | None, name: str) -> str:
    if uid: return f"<a href='tg://user?id={uid}'>{html.escape(name)}</a>"
    return html.escape(name)

def _auction_match(chat_id: int) -> dict | None:
    m = ACTIVE_MATCHES.get(chat_id)
    return m if m and m.get("mode") == "auction" else None

def _inc(amount: int) -> int:
    return 1

# ── in-memory team helpers ────────────────────────────────────────────────────

def _aucteams(m: dict) -> list:
    return list(m.get("aucteams", {}).values())

def _team_by_owner(m: dict, owner_id: int) -> dict | None:
    for t in m.get("aucteams", {}).values():
        if t["owner_id"] == owner_id: return t
        if owner_id in t.get("extra_bidders", []): return t
    return None

def _team_by_name(m: dict, name: str) -> dict | None:
    for t in m.get("aucteams", {}).values():
        if t["team_name"].lower() == name.lower(): return t
    return None

def _sell_to_team(m: dict, team_name: str, player_id: int, player_name: str, price: int):
    t = _team_by_name(m, team_name)
    if t:
        t["purse"] -= price
        t["players"].append({"player_id": player_id, "player_name": player_name, "price": price})

# ── stats helpers ─────────────────────────────────────────────────────────────

def _form_str(recent_form: list) -> str:
    mapping = {'W': '🟢', 'L': '🔴'}
    circles = [mapping.get(c, '⬜') for c in (recent_form or [])]
    while len(circles) < 5: circles.append('⬜')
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
    outs    = max(1, matches - stats.get("ducks", 0)) 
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

async def _fetch_stats(uid: int) -> dict | None:
    return await solo.get_stats(uid, 'overall')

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
    rows = [
        [{"text": "➖", "callback_data": f"auc_budget_down_{chat_id}", "style": "danger"},
         {"text": f"💰 {budget}", "callback_data": "auc_noop", "style": "primary"},
         {"text": "➕", "callback_data": f"auc_budget_up_{chat_id}", "style": "success"}],
        [{"text": "➖", "callback_data": f"auc_maxpl_down_{chat_id}", "style": "danger"},
         {"text": f"👥 {max_pl}", "callback_data": "auc_noop", "style": "primary"},
         {"text": "➕", "callback_data": f"auc_maxpl_up_{chat_id}", "style": "success"}],
        [{"text": "✅ Confirm & Start", "callback_data": f"auc_confirm_{chat_id}", "style": "success"}],
        [{"text": "✖ Cancel", "callback_data": f"auc_setup_cancel_{chat_id}", "style": "danger"}],
    ]
    return text, InlineKeyboardMarkup.de_json({"inline_keyboard": rows})

# ── mode_auction callback ─────────────────────────────────────────────────────

@solo.bot.callback_query_handler(func=lambda call: call.data == "mode_auction")
async def mode_auction_cb(call):
    chat_id = call.message.chat.id

    if ACTIVE_MATCHES.get(chat_id) or solo.has_game(chat_id):
        return await solo.bot.answer_callback_query(call.id, "⚠️ A game is already running here!", show_alert=True)

    session = await get_session(chat_id)
    if session and chat_id not in ACTIVE_MATCHES:
        await clear_session_data(chat_id)
        session = None
    if session:
        return await solo.bot.answer_callback_query(call.id, "⚠️ Auction already running here!", show_alert=True)

    rows = [
        [{"text": "🔨 I am the Auctioneer", "callback_data": f"auc_claim_{chat_id}", "style": "primary"}],
        [{"text": "✖ Cancel", "callback_data": f"auc_claim_cancel_{chat_id}", "style": "danger"}]
    ]
    btn = InlineKeyboardMarkup.de_json({"inline_keyboard": rows})
    
    body = (
        "🔨 <b>𝗔𝗨𝗖𝗧𝗜𝗢𝗡 𝗠𝗢𝗗𝗘</b>\n"
        "────┈┄┄╌╌╌╌┄┄┈────\n\n"
        "The <b>Auctioneer</b> controls the auction.\n"
        "Claim the role within <b>2 minutes</b>.\n\n"
        "👇 <i>Only group admins can claim.</i>"
    )
    
    try:
        await solo.bot.delete_message(chat_id, call.message.message_id)
    except Exception: pass
    
    msg = await solo.send_media_with_fallback(chat_id, AUCTION_IMAGE, body, btn)
    if not msg:
        msg = await solo.bot.send_message(chat_id, body, parse_mode='HTML', reply_markup=btn)

    task = asyncio.create_task(_claim_timeout(chat_id, msg))
    _CLAIM_STATE[chat_id] = {"message": msg, "task": task}
    await solo.bot.answer_callback_query(call.id)

async def _claim_timeout(chat_id, msg):
    await asyncio.sleep(CLAIM_TIMEOUT)
    if chat_id not in _CLAIM_STATE: return
    _CLAIM_STATE.pop(chat_id, None)
    try:
        if msg.content_type == 'photo': await solo.bot.edit_message_caption("⏰ <b>No auctioneer claimed.</b> Auction setup cancelled.", chat_id=chat_id, message_id=msg.message_id, parse_mode='HTML')
        else: await solo.bot.edit_message_text("⏰ <b>No auctioneer claimed.</b> Auction setup cancelled.", chat_id=chat_id, message_id=msg.message_id, parse_mode='HTML')
    except Exception: pass

@solo.bot.callback_query_handler(func=lambda call: bool(re.match(r"^auc_claim_cancel_(-?\d+)$", call.data)))
async def auc_claim_cancel(call):
    chat_id = int(re.match(r"^auc_claim_cancel_(-?\d+)$", call.data).group(1))
    if not await solo.is_group_admin(chat_id, call.from_user.id):
        return await solo.bot.answer_callback_query(call.id, "Admins only!", show_alert=True)
    state = _CLAIM_STATE.pop(chat_id, None)
    if state: state["task"].cancel()
    try:
        if call.message.content_type == 'photo': await solo.bot.edit_message_caption("✖ Auction setup cancelled.", chat_id=chat_id, message_id=call.message.message_id, parse_mode='HTML')
        else: await solo.bot.edit_message_text("✖ Auction setup cancelled.", chat_id=chat_id, message_id=call.message.message_id, parse_mode='HTML')
    except Exception: pass
    await solo.bot.answer_callback_query(call.id, "Cancelled.")

@solo.bot.callback_query_handler(func=lambda call: bool(re.match(r"^auc_claim_(-?\d+)$", call.data)))
async def auc_claim_cb(call):
    chat_id = int(re.match(r"^auc_claim_(-?\d+)$", call.data).group(1))
    user    = call.from_user

    if not await solo.is_group_admin(chat_id, user.id):
        return await solo.bot.answer_callback_query(call.id, "Only group admins can be the auctioneer!", show_alert=True)

    state = _CLAIM_STATE.pop(chat_id, None)
    if not state:
        return await solo.bot.answer_callback_query(call.id, "Claim window expired.", show_alert=True)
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
        if call.message.content_type == 'photo': await solo.bot.edit_message_caption(caption=text, chat_id=chat_id, message_id=call.message.message_id, parse_mode='HTML', reply_markup=markup)
        else: await solo.bot.edit_message_text(text, chat_id=chat_id, message_id=call.message.message_id, parse_mode='HTML', reply_markup=markup)
    except Exception:
        await solo.bot.send_message(chat_id, text, parse_mode='HTML', reply_markup=markup)
    await solo.bot.answer_callback_query(call.id, f"✅ {user.first_name} is now the Auctioneer!")

# ── setup panel adjustments ───────────────────────────────────────────────────

@solo.bot.callback_query_handler(func=lambda call: call.data == "auc_noop")
async def auc_noop(call):
    await solo.bot.answer_callback_query(call.id)

@solo.bot.callback_query_handler(func=lambda call: bool(re.match(r"^auc_budget_(up|down)_(-?\d+)$", call.data)))
async def auc_budget_cb(call):
    match = re.match(r"^auc_budget_(up|down)_(-?\d+)$", call.data)
    d, chat_id = match.group(1), int(match.group(2))
    m = _auction_match(chat_id)
    if not m or call.from_user.id != m["auctioneer_id"]:
        return await solo.bot.answer_callback_query(call.id, "Auctioneer only!", show_alert=True)
    m["budget"] = max(10, m["budget"] + (10 if d == "up" else -10))
    text, kb = _setup_panel(chat_id, m["budget"], m["max_players"])
    try: 
        if call.message.content_type == 'photo': await solo.bot.edit_message_caption(caption=text, chat_id=chat_id, message_id=call.message.message_id, parse_mode='HTML', reply_markup=kb)
        else: await solo.bot.edit_message_text(text=text, chat_id=chat_id, message_id=call.message.message_id, parse_mode='HTML', reply_markup=kb)
    except Exception: pass
    await solo.bot.answer_callback_query(call.id, f"Budget: {m['budget']}")

@solo.bot.callback_query_handler(func=lambda call: bool(re.match(r"^auc_maxpl_(up|down)_(-?\d+)$", call.data)))
async def auc_maxpl_cb(call):
    match = re.match(r"^auc_maxpl_(up|down)_(-?\d+)$", call.data)
    d, chat_id = match.group(1), int(match.group(2))
    m = _auction_match(chat_id)
    if not m or call.from_user.id != m["auctioneer_id"]:
        return await solo.bot.answer_callback_query(call.id, "Auctioneer only!", show_alert=True)
    m["max_players"] = max(1, min(25, m["max_players"] + (1 if d == "up" else -1)))
    text, kb = _setup_panel(chat_id, m["budget"], m["max_players"])
    try: 
        if call.message.content_type == 'photo': await solo.bot.edit_message_caption(caption=text, chat_id=chat_id, message_id=call.message.message_id, parse_mode='HTML', reply_markup=kb)
        else: await solo.bot.edit_message_text(text=text, chat_id=chat_id, message_id=call.message.message_id, parse_mode='HTML', reply_markup=kb)
    except Exception: pass
    await solo.bot.answer_callback_query(call.id, f"Max players: {m['max_players']}")

@solo.bot.callback_query_handler(func=lambda call: bool(re.match(r"^auc_setup_cancel_(-?\d+)$", call.data)))
async def auc_setup_cancel_cb(call):
    chat_id = int(re.match(r"^auc_setup_cancel_(-?\d+)$", call.data).group(1))
    m = _auction_match(chat_id)
    if not m or call.from_user.id != m["auctioneer_id"]:
        return await solo.bot.answer_callback_query(call.id, "Auctioneer only!", show_alert=True)
    ACTIVE_MATCHES.pop(chat_id, None)
    try: 
        if call.message.content_type == 'photo': await solo.bot.edit_message_caption("✖ Auction setup cancelled.", chat_id=chat_id, message_id=call.message.message_id, parse_mode='HTML')
        else: await solo.bot.edit_message_text("✖ Auction setup cancelled.", chat_id=chat_id, message_id=call.message.message_id, parse_mode='HTML')
    except Exception: pass
    await solo.bot.answer_callback_query(call.id, "Cancelled.")

@solo.bot.callback_query_handler(func=lambda call: bool(re.match(r"^auc_confirm_(-?\d+)$", call.data)))
async def auc_confirm_cb(call):
    chat_id = int(re.match(r"^auc_confirm_(-?\d+)$", call.data).group(1))
    m = _auction_match(chat_id)
    if not m or call.from_user.id != m["auctioneer_id"]:
        return await solo.bot.answer_callback_query(call.id, "Auctioneer only!", show_alert=True)
    if m["phase"] != "AUCTION_SETUP":
        return await solo.bot.answer_callback_query(call.id, "Already confirmed.", show_alert=True)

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
        if call.message.content_type == 'photo': await solo.bot.edit_message_caption(caption=text, chat_id=chat_id, message_id=call.message.message_id, parse_mode='HTML')
        else: await solo.bot.edit_message_text(text, chat_id=chat_id, message_id=call.message.message_id, parse_mode='HTML')
    except Exception: await solo.bot.send_message(chat_id, text, parse_mode='HTML')
    await solo.bot.answer_callback_query(call.id, "✅ Session confirmed!")

# ── /changehost routing ───────────────────────────

@solo.bot.message_handler(commands=['changehost'])
async def changehost_cmd(message):
    solo.run_safe_track(message)
    chat_id = message.chat.id
    if message.chat.type == 'private': return
    user    = message.from_user
    m       = _auction_match(chat_id)
    if not m:
        return await solo.bot.reply_to(message, "❌ No active auction session.")
        
    if user.id != m["auctioneer_id"] and not await solo.is_group_admin(chat_id, user.id):
        return await solo.bot.reply_to(message, "🚫 Auctioneer or admin only.")

    rows = [
        [{"text": "🔨 I am the Auctioneer", "callback_data": f"auc_reclaim_{chat_id}", "style": "primary"}],
        [{"text": "✖ Cancel", "callback_data": f"auc_reclaim_cancel_{chat_id}", "style": "danger"}]
    ]
    btn = InlineKeyboardMarkup.de_json({"inline_keyboard": rows})
    msg = await solo.bot.reply_to(
        message,
        "🔨 <b>𝗔𝗨𝗖𝗧𝗜𝗢𝗡𝗘𝗘𝗥 𝗖𝗛𝗔𝗡𝗚𝗘</b>\n"
        "────┈┄┄╌╌╌╌┄┄┈────\n\n"
        f"{_m(user.id, user.first_name)} stepped down.\n"
        "New auctioneer — claim within <b>2 minutes</b>.\n\n"
        "👇 <i>Admins only.</i>",
        parse_mode='HTML',
        reply_markup=btn,
    )
    m["prev_auctioneer_id"] = m["auctioneer_id"]
    m["reclaim_task"] = asyncio.create_task(_reclaim_timeout(chat_id, msg, m))

async def _reclaim_timeout(chat_id, msg, m):
    await asyncio.sleep(CLAIM_TIMEOUT)
    if m.get("auctioneer_id") == m.get("prev_auctioneer_id"):
        m.pop("prev_auctioneer_id", None)
        try:
            await solo.bot.edit_message_text("⏰ No new auctioneer claimed. Role unchanged.", chat_id=chat_id, message_id=msg.message_id, parse_mode='HTML')
        except Exception:
            pass

@solo.bot.callback_query_handler(func=lambda call: bool(re.match(r"^auc_reclaim_(-?\d+)$", call.data)))
async def auc_reclaim_cb(call):
    chat_id = int(re.match(r"^auc_reclaim_(-?\d+)$", call.data).group(1))
    user    = call.from_user
    m       = _auction_match(chat_id)
    if not m:
        return await solo.bot.answer_callback_query(call.id, "Session expired.", show_alert=True)
    if not await solo.is_group_admin(chat_id, user.id):
        return await solo.bot.answer_callback_query(call.id, "Admins only!", show_alert=True)

    task = m.pop("reclaim_task", None)
    if task:
        task.cancel()

    m["auctioneer_id"]   = user.id
    m["auctioneer_name"] = user.first_name or "Auctioneer"
    m["user_cache"][user.id] = user.first_name or "Auctioneer"
    m.pop("prev_auctioneer_id", None)

    try:
        await solo.bot.edit_message_text(
            f"🎊 <b>{html.escape(user.first_name)}</b> is now the Auctioneer!",
            chat_id=chat_id, message_id=call.message.message_id, parse_mode='HTML'
        )
    except Exception:
        pass
    await solo.bot.answer_callback_query(call.id, "✅ You are now the Auctioneer!", show_alert=True)

@solo.bot.callback_query_handler(func=lambda call: bool(re.match(r"^auc_reclaim_cancel_(-?\d+)$", call.data)))
async def auc_reclaim_cancel_cb(call):
    chat_id = int(re.match(r"^auc_reclaim_cancel_(-?\d+)$", call.data).group(1))
    m = _auction_match(chat_id)
    if not await solo.is_group_admin(chat_id, call.from_user.id):
        return await solo.bot.answer_callback_query(call.id, "Admins only!", show_alert=True)
    task = m.pop("reclaim_task", None) if m else None
    if task:
        task.cancel()
    try:
        await solo.bot.edit_message_text("✖ Auctioneer change cancelled.", chat_id=chat_id, message_id=call.message.message_id, parse_mode='HTML')
    except Exception:
        pass
    await solo.bot.answer_callback_query(call.id, "Cancelled.")

# ── /auctionstart ─────────────────────────────────────────────────────────────

@solo.bot.message_handler(commands=['auctionstart'])
async def auctionstart_cmd(message):
    solo.run_safe_track(message)
    chat_id = message.chat.id
    if message.chat.type == 'private': return
    user    = message.from_user
    m       = _auction_match(chat_id)

    if not m: return await solo.bot.reply_to(message, "❌ No active auction session. Use /play → 🔨 Auction to start.")
    if user.id != m["auctioneer_id"]: return await solo.bot.reply_to(message, "🚫 Only the auctioneer can start a player auction.")
    if m.get("paused"): return await solo.bot.reply_to(message, "⏸ Auction is paused. Use /resumeauction first.")
    if m["phase"] == "AUCTION_SETUP": return await solo.bot.reply_to(message, "⚠️ Finish auction setup first (tap ✅ Confirm).")
    if m["phase"] == "AUCTION_BID": return await solo.bot.reply_to(message, "⚠️ Bidding already in progress. Use /finalbid to close it.")
    if not _aucteams(m): return await solo.bot.reply_to(message, "⚠️ No teams yet. Use /addteam first.")

    args = message.text.split()[1:]
    target_user = None
    base_price  = None

    if message.reply_to_message and message.reply_to_message.from_user:
        target_user = message.reply_to_message.from_user
        if args:
            try: base_price = int(args[0])
            except ValueError: return await solo.bot.reply_to(message, "❌ Invalid base price.")
    elif len(args) >= 2:
        try:
            if args[0].startswith('@'):
                u_info = await solo.db.user_map.find_one({"username": re.compile(f"^{args[0][1:]}$", re.I)})
                if u_info:
                    class MockUser:
                        id = u_info['id']
                        first_name = u_info['firstName']
                    target_user = MockUser()
            elif args[0].isdigit():
                class MockUser:
                    id = int(args[0])
                    first_name = f"User {args[0]}"
                target_user = MockUser()
        except Exception:
            return await solo.bot.reply_to(message, "❌ Could not find that user.")
        try: base_price = int(args[1])
        except ValueError: return await solo.bot.reply_to(message, "❌ Invalid base price.")
    else:
        return await solo.bot.reply_to(message, "⚠️ <b>Usage:</b>\n• <code>/auctionstart @user base_price</code>\n• Reply to a user: <code>/auctionstart base_price</code>", parse_mode='HTML')

    if not target_user: return await solo.bot.reply_to(message, "❌ User not found.")
    if base_price is None or base_price < 1: return await solo.bot.reply_to(message, "❌ Base price must be at least 1.")

    uid         = target_user.id
    player_name = target_user.first_name or "Player"
    m["user_cache"][uid] = player_name

    before = len(m.get("unsold", []))
    m["unsold"] = [p for p in m.get("unsold", []) if p.get("player_id") != uid]
    if len(m["unsold"]) < before:
        try:
            await solo.db.auction_players.update_one({"chat_id": chat_id, "player_id": uid}, {"$set": {"status": "pending"}})
        except Exception: pass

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
        avg     = f"{(runs / max(1, matches - stats.get('ducks', 0))):.1f}"
        tier    = _tier(stats)
        form    = _form_str(stats.get("form", []))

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
    await solo.bot.reply_to(message, text, parse_mode='HTML')

    dna_text = _cricket_dna(stats if stats else None)
    await solo.bot.reply_to(message, f"🧬 <b>Cricket DNA</b>\n\n{dna_text}", parse_mode='HTML')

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
    m["current"]["timer_task"] = asyncio.create_task(_auction_countdown(chat_id))

async def _auction_countdown(chat_id: int):
    WARN_AT = {15, 10, 5, 3, 2, 1}
    try:
        while True:
            m = _auction_match(chat_id)
            if not m or m.get("phase") != "AUCTION_BID" or m.get("paused"): return
            cur = m.get("current")
            if not cur: return

            remaining = int(cur["end_time"] - time.time())
            if remaining <= 0:
                await _finalize(chat_id)
                return

            if remaining in WARN_AT:
                try: await solo.bot.send_message(chat_id, f"⏳ <b>{remaining}s</b> remaining!", parse_mode='HTML')
                except Exception: pass
            await asyncio.sleep(1)
    except asyncio.CancelledError: pass

# ── /bid ──────────────────────────────────────────────────────────────────────

@solo.bot.message_handler(commands=['bid'])
async def bid_cmd(message):
    solo.run_safe_track(message)
    chat_id = message.chat.id
    if message.chat.type == 'private': return
    user    = message.from_user
    m       = _auction_match(chat_id)

    if not m or m.get("phase") != "AUCTION_BID": return await solo.bot.reply_to(message, "⚠️ No active bidding right now.")
    if m.get("paused"): return await solo.bot.reply_to(message, "⏸ Auction is paused.")

    cur = m.get("current")
    if not cur: return

    team_doc = _team_by_owner(m, user.id)
    if not team_doc: return await solo.bot.reply_to(message, "⚠️ You don't own a registered team in this auction.")

    team_name = team_doc["team_name"]
    purse     = team_doc["purse"]
    count     = len(team_doc.get("players", []))
    max_pl    = m["max_players"]

    if count >= max_pl: return await solo.bot.reply_to(message, f"🚫 <b>Squad Full!</b> {html.escape(team_name)} already has {count}/{max_pl} players.", parse_mode='HTML')
    if cur["leading_team"] == team_name: return await solo.bot.reply_to(message, "⚠️ Your team already has the highest bid. Wait for others.")

    args = message.text.split()[1:]
    if not args:
        min_show = cur["base_price"] if cur["current_bid"] == 0 else cur["current_bid"] + _inc(cur["current_bid"])
        return await solo.bot.reply_to(message, f"⚠️ Usage: <code>/bid &lt;amount&gt;</code>\n💰 Min bid: <b>{min_show}</b> shards", parse_mode='HTML')

    try: amount = int(args[0])
    except ValueError: return await solo.bot.reply_to(message, "❌ Invalid amount — use a whole number.")

    min_bid = cur["base_price"] if cur["current_bid"] == 0 else cur["current_bid"] + _inc(cur["current_bid"])

    if amount < min_bid: return await solo.bot.reply_to(message, f"⚠️ Minimum bid is <b>{min_bid}</b> shards (current: {cur['current_bid']})", parse_mode='HTML')
    if amount > purse: return await solo.bot.reply_to(message, f"❌ <b>Insufficient purse!</b>\n💰 {html.escape(team_name)} has only <b>{purse}</b> shards.", parse_mode='HTML')

    elapsed = time.time() - cur["team_cooldowns"].get(team_name, 0)
    if elapsed < BID_COOLDOWN:
        return await solo.bot.reply_to(message, f"⏳ Wait <b>{int(BID_COOLDOWN - elapsed)}s</b> before bidding again.", parse_mode='HTML')

    cur["current_bid"]      = amount
    cur["leading_team"]     = team_name
    cur["leading_owner_id"] = user.id
    cur["end_time"]         = time.time() + BID_WINDOW
    cur["team_cooldowns"][team_name] = time.time()
    cur["bid_history"].append({"user_id": user.id, "team": team_name, "amount": amount, "ts": time.time()})

    if cur.get("timer_task") and cur["timer_task"].done():
        cur["timer_task"] = asyncio.create_task(_auction_countdown(chat_id))

    bid_caption = (
        "🏆 <b>𝗡𝗲𝘄 𝗕𝗶𝗱!</b>\n\n"
        f"↳ 𝗦𝗲𝗹𝗲𝗰𝘁𝗼𝗿: <a href='tg://user?id={user.id}'>{html.escape(user.first_name)}</a>\n"
        f"   𝗧𝗲𝗮𝗺: <b>{html.escape(team_name)}</b>\n"
        f"   𝗖𝗹𝗮𝗶𝗺: <b>{amount} ©</b>\n\n"
        f"↳ 𝗣𝗹𝗮𝘆𝗲𝗿: <b>{html.escape(cur['player_name'])}</b>"
    )
    
    # ── RANDOM BID MEDIA LOGIC ──
    random_bid_slot = random.choice(["bid", "bid1", "bid2", "bid3"])
    asyncio.create_task(_send_slot_file(chat_id, random_bid_slot, caption=bid_caption, fallback_text=bid_caption))

# ── /finalbid ─────────────────────────────────────────────────────────────────

@solo.bot.message_handler(commands=['finalbid'])
async def finalbid_cmd(message):
    solo.run_safe_track(message)
    chat_id = message.chat.id
    if message.chat.type == 'private': return
    m       = _auction_match(chat_id)

    if not m: return await solo.bot.reply_to(message, "❌ No active auction session.")
    if m.get("paused"): return await solo.bot.reply_to(message, "⏸ Auction is paused. Use /resumeauction first.")
    if message.from_user.id != m["auctioneer_id"]: return await solo.bot.reply_to(message, "🚫 Auctioneer only.")
    if m.get("phase") != "AUCTION_BID": return await solo.bot.reply_to(message, "⚠️ No active bidding round.")

    cur = m.get("current")
    if cur:
        task = cur.get("timer_task")
        if task and not task.done(): task.cancel()

    await _finalize(chat_id)

# ── /pauseauction ─────────────────────────────────────────────────────────────

@solo.bot.message_handler(commands=['pauseauction'])
async def pauseauction_cmd(message):
    solo.run_safe_track(message)
    chat_id = message.chat.id
    if message.chat.type == 'private': return
    user    = message.from_user
    m       = _auction_match(chat_id)

    if not m: return await solo.bot.reply_to(message, "❌ No active auction session.")
    if user.id != m["auctioneer_id"] and not await solo.is_group_admin(chat_id, user.id): return await solo.bot.reply_to(message, "🚫 Auctioneer or admin only.")
    if m.get("paused"): return await solo.bot.reply_to(message, "⏸ Auction is already paused.")

    m["paused"] = True
    cur = m.get("current")
    if cur:
        task = cur.get("timer_task")
        if task and not task.done(): task.cancel()
        cur["time_remaining"] = max(0, int(cur["end_time"] - time.time()))

    try:
        await save_auction_snapshot(chat_id, m)
    except Exception as e:
        print(f"Failed to save snapshot: {e}")

    try:
        await solo.bot.reply_to(message, "⏸ <b>𝗔𝗨𝗖𝗧𝗜𝗢𝗡 𝗣𝗔𝗨𝗦𝗘𝗗</b>\n────┈┄┄╌╌╌╌┄┄┈────\n\nAll bidding is on hold. State saved to DB.\nUse <code>/resumeauction</code> to continue.", parse_mode='HTML')
    except Exception: pass

    teams = _aucteams(m)
    total_sold  = sum(len(t.get("players", [])) for t in teams)
    total_spent = sum(t["budget"] - t.get("purse", t["budget"]) for t in teams)

    if teams:
        try:
            backup_buf = await asyncio.to_thread(_build_excel, m, teams)
            await solo.bot.send_document(
                chat_id,
                document=("auction_backup.xlsx", backup_buf.getvalue()),
                caption=(
                    "📦 <b>𝗔𝗨𝗖𝗧𝗜𝗢𝗡 𝗣𝗔𝗨𝗦𝗘 𝗕𝗔𝗖𝗞𝗨𝗣</b>\n"
                    "────┈┄┄╌╌╌╌┄┄┈────\n\n"
                    f"🏳️ <b>Teams:</b>        {len(teams)}\n"
                    f"🧑 <b>Players Sold:</b> {total_sold}\n"
                    f"💰 <b>Total Spent:</b>  {total_spent} shards\n\n"
                    "✅ State saved to DB — auction survives a bot restart.\n"
                    "Use <code>/resumeauction</code> to continue."
                ),
                parse_mode='HTML',
            )
        except Exception as e: print(f"[pauseauction] backup Excel error: {e}")

    try:
        json_buf = await asyncio.to_thread(_build_json_backup, m)
        await solo.bot.send_document(
            chat_id,
            document=(f"auction_state_{chat_id}.json", json_buf.getvalue()),
            caption=(
                "🗂 <b>JSON State Backup</b>\n"
                f"Chat: <code>{chat_id}</code>  ·  "
                f"Sold: {total_sold}  ·  Spent: {total_spent} ©\n\n"
                "📌 Reply to this file with <code>/aucrestore</code> (in DM) to restore."
            ),
            parse_mode='HTML',
        )
    except Exception as e: print(f"[pauseauction] JSON backup error: {e}")

# ── /resumeauction ────────────────────────────────────────────────────────────

@solo.bot.message_handler(commands=['resumeauction'])
async def resumeauction_cmd(message):
    solo.run_safe_track(message)
    chat_id = message.chat.id
    if message.chat.type == 'private': return
    user    = message.from_user
    m       = _auction_match(chat_id)

    if not m:
        snap = await load_auction_snapshot(chat_id)
        if snap:
            ACTIVE_MATCHES[chat_id] = snap
            m = _auction_match(chat_id)
        if not m:
            return await solo.bot.reply_to(message, "❌ No active auction session.")
            
    if user.id != m["auctioneer_id"] and not await solo.is_group_admin(chat_id, user.id): return await solo.bot.reply_to(message, "🚫 Auctioneer or admin only.")
    if not m.get("paused"): return await solo.bot.reply_to(message, "▶️ Auction is not paused.")

    if solo.has_game(chat_id):
        return await solo.bot.reply_to(message, "🚫 <b>A game is already live in this group.</b>\nYou can't resume the auction while a match is in progress.", parse_mode='HTML')

    m["paused"] = False
    cur = m.get("current")
    if cur and m.get("phase") == "AUCTION_BID":
        remaining = cur.get("time_remaining", BID_WINDOW)
        cur["end_time"]   = time.time() + remaining
        cur["timer_task"] = asyncio.create_task(_auction_countdown(chat_id))

    await solo.bot.reply_to(message, "▶️ <b>𝗔𝗨𝗖𝗧𝗜𝗢𝗡 𝗥𝗘𝗦𝗨𝗠𝗘𝗗</b>\n────┈┄┄╌╌╌╌┄┄┈────\n\nBidding is back on!\n" + (f"⏳ <b>{cur.get('time_remaining', BID_WINDOW)}s</b> remaining for current player." if cur else ""), parse_mode='HTML')

# ── /endauction ─────────────────────────────────────────────────────────────

@solo.bot.message_handler(commands=['endauction'])
async def endauction_cmd(message):
    solo.run_safe_track(message)
    chat_id = message.chat.id
    if message.chat.type == 'private': return
    user    = message.from_user
    m       = _auction_match(chat_id)

    if not m:
        stale = await get_session(chat_id)
        if not stale: return await solo.bot.reply_to(message, "❌ No active auction session.")
        snap = await load_auction_snapshot(chat_id)
        if snap:
            ACTIVE_MATCHES[chat_id] = snap
            m = _auction_match(chat_id)
            if m: await solo.bot.reply_to(message, "♻️ <b>Auction state restored from backup!</b>\nNow showing end confirmation…", parse_mode='HTML')
            else: snap = None
        if not m:
            if not await solo.is_group_admin(chat_id, user.id): return await solo.bot.reply_to(message, "🚫 Admin only to clear stale session.")
            rows = [[{"text": "🗑 Clear Stale Session", "callback_data": f"auc_stale_clear_{chat_id}", "style": "danger"},
                     {"text": "✖ Cancel", "callback_data": f"auc_end_cancel_{chat_id}", "style": "primary"}]]
            return await solo.bot.reply_to(message, "⚠️ <b>No live auction data found.</b>\n\nThere is a stale session record in the DB but no team/player data.\nClick below to clear it so a fresh auction can start.", parse_mode='HTML', reply_markup=InlineKeyboardMarkup.de_json({"inline_keyboard": rows}))

    if user.id != m["auctioneer_id"] and not await solo.is_group_admin(chat_id, user.id):
        return await solo.bot.reply_to(message, "🚫 Auctioneer or admin only.")

    teams = _aucteams(m)
    total_sold  = sum(len(t.get("players", [])) for t in teams)
    total_spent = sum(t["budget"] - t.get("purse", t["budget"]) for t in teams)

    rows = [[{"text": "✅ Yes, End & Export", "callback_data": f"auc_end_confirm_{chat_id}", "style": "success"},
             {"text": "✖ Cancel", "callback_data": f"auc_end_cancel_{chat_id}", "style": "danger"}]]
    kb = InlineKeyboardMarkup.de_json({"inline_keyboard": rows})
    await solo.bot.reply_to(message, f"⚠️ <b>End Auction?</b>\n────┈┄┄╌╌╌╌┄┄┈────\n\n🏳️ <b>Teams:</b>        {len(teams)}\n🧑 <b>Players Sold:</b> {total_sold}\n💰 <b>Total Spent:</b>  {total_spent} shards\n\nThis will generate the Excel report and <b>permanently close</b> the session.", parse_mode='HTML', reply_markup=kb)

@solo.bot.callback_query_handler(func=lambda call: bool(re.match(r"^auc_end_confirm_(-?\d+)$", call.data)))
async def auc_end_confirm_cb(call):
    chat_id = int(re.match(r"^auc_end_confirm_(-?\d+)$", call.data).group(1))
    user    = call.from_user
    m       = _auction_match(chat_id)

    if not m: return await solo.bot.answer_callback_query(call.id, "❌ Auction state not found. Already ended?", show_alert=True)
    if user.id != m["auctioneer_id"] and not await solo.is_group_admin(chat_id, user.id): return await solo.bot.answer_callback_query(call.id, "🚫 Auctioneer or admin only.", show_alert=True)

    await solo.bot.answer_callback_query(call.id, "Generating report…")
    try: await solo.bot.edit_message_reply_markup(chat_id, call.message.message_id, reply_markup=None)
    except Exception: pass

    cur = m.get("current")
    if cur:
        task = cur.get("timer_task")
        if task and not task.done(): task.cancel()

    teams = _aucteams(m)
    processing = await solo.bot.send_message(chat_id, "⏳ <b>Generating auction report…</b>", parse_mode='HTML')

    excel_buf, json_buf = await asyncio.gather(
        asyncio.to_thread(_build_excel, m, teams),
        asyncio.to_thread(_build_json_backup, m),
    )

    await clear_session_data(chat_id)
    await delete_auction_snapshot(chat_id)
    ACTIVE_MATCHES.pop(chat_id, None)

    try: await solo.bot.delete_message(chat_id, processing.message_id)
    except Exception: pass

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

    await solo.bot.send_document(chat_id, document=("auction_report.xlsx", excel_buf.getvalue()), caption=summary, parse_mode='HTML')

    try:
        await solo.bot.send_document(chat_id, document=(f"auction_final_{chat_id}.json", json_buf.getvalue()), caption="🗂 <b>Final JSON Archive</b>\n" + f"Chat: <code>{chat_id}</code>  ·  Sold: {total_sold}  ·  Spent: {total_spent} ©\n\n📌 DM the bot and reply to this file with <code>/aucrestore</code> to restore anytime.", parse_mode='HTML')
    except Exception as e: print(f"[endauction] JSON archive error: {e}")

@solo.bot.callback_query_handler(func=lambda call: bool(re.match(r"^auc_end_cancel_(-?\d+)$", call.data)))
async def auc_end_cancel_cb(call):
    await solo.bot.answer_callback_query(call.id, "Cancelled.")
    try: await solo.bot.delete_message(call.message.chat.id, call.message.message_id)
    except Exception: pass

@solo.bot.callback_query_handler(func=lambda call: bool(re.match(r"^auc_stale_clear_(-?\d+)$", call.data)))
async def auc_stale_clear_cb(call):
    chat_id = int(re.match(r"^auc_stale_clear_(-?\d+)$", call.data).group(1))
    if not await solo.is_group_admin(chat_id, call.from_user.id): return await solo.bot.answer_callback_query(call.id, "Admins only.", show_alert=True)
    await solo.bot.answer_callback_query(call.id, "Clearing…")
    await clear_session_data(chat_id)
    await delete_auction_snapshot(chat_id)
    try: await solo.bot.edit_message_text("🧹 <b>Stale session cleared.</b>\nYou can now start a fresh auction.", chat_id=chat_id, message_id=call.message.message_id, parse_mode='HTML')
    except Exception: pass

def _build_json_backup(m: dict) -> io.BytesIO:
    snap = {}
    for k, v in m.items():
        if k in ("timer_task", "reclaim_task"): continue
        if k == "current" and isinstance(v, dict):
            snap[k] = {ck: cv for ck, cv in v.items() if ck != "timer_task"}
        else:
            try: snap[k] = copy.deepcopy(v)
            except Exception: pass
    buf = io.BytesIO(json.dumps(snap, indent=2, default=str).encode())
    buf.seek(0)
    return buf

def _build_excel(m: dict, teams: list) -> io.BytesIO:
    from openpyxl import Workbook
    from openpyxl.styles import Font, Alignment, PatternFill, Border, Side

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

    from openpyxl.utils import get_column_letter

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
            ri - 2, t["team_name"], captain, owner_id,
            t.get("purse", t["budget"]), t["budget"] - t.get("purse", t["budget"]),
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
                idx, p.get("player_name", "—"), p.get("player_id", "—"),
                t["team_name"], captain, p.get("price", 0),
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
            ("Captain", captain), ("Owner ID", str(owner_id)),
            ("Budget",   f"{budget} shards"), ("Purse Left", f"{purse} shards"),
            ("Spent",    f"{spent} shards"), ("Squad",    f"{len(players)} / {max_pl}"),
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
                    pi, p.get("player_name", "—"), p.get("player_id", "—"), p.get("price", 0),
                ], 18)
        else:
            ws.merge_cells(start_row=sep_row + 2, start_column=1, end_row=sep_row + 2, end_column=4)
            c_emp = ws.cell(row=sep_row + 2, column=1, value="No players bought")
            c_emp.font = ROW_FONT; c_emp.fill = ROW2_FILL; c_emp.alignment = CENTER; c_emp.border = BORDER

    unsold = m.get("unsold", [])
    if unsold:
        ws_u = wb.create_sheet("Unsold Players")
        ws_u.sheet_view.showGridLines = False
        _title_row(ws_u, "  UNSOLD PLAYERS", 3)
        _hdr_row(ws_u, ["#", "Player Name", "Base Price (shards)"], row=2, widths=[4, 32, 18])
        for ui, up in enumerate(unsold, start=1):
            _data_row(ws_u, ui + 2, [ui, up.get("player_name", "—"), up.get("base_price", "—")], 18)

    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    return buf

async def _send_slot_file(chat_id: int, slot: str, caption: str | None = None, fallback_text: str | None = None) -> None:
    doc = await solo.db.media.find_one({"filename": slot})
    
    # 🔥 FIX 1: अगर डेटाबेस में फाइल या file_id न मिले, तो सीधा टेक्स्ट (fallback) भेज दे!
    if not doc or not doc.get("file_id"):
        if fallback_text:
            try: await solo.bot.send_message(chat_id, fallback_text, parse_mode='HTML')
            except Exception: pass
        return
        
    fid = doc.get("file_id")
    
    try: 
        # 🔥 FIX 2: पहले वीडियो (send_video) की तरह भेजने का प्रयास करे
        await solo.bot.send_video(chat_id, video=fid, caption=caption or "", parse_mode='HTML')
    except Exception:
        try:
            # अगर वीडियो की तरह न जाए, तो डॉक्यूमेंट की तरह भेजने की कोशिश करे
            await solo.bot.send_document(chat_id, document=fid, caption=caption or "", parse_mode='HTML')
        except Exception:
            # 🔥 FIX 3: अगर मीडिया भेजने में कोई भी दिक्कत आए, तो अंत में टेक्स्ट (fallback) भेज दे!
            if fallback_text:
                try: await solo.bot.send_message(chat_id, fallback_text, parse_mode='HTML')
                except Exception: pass

async def _dm_sold_player(chat_id: int, player_id: int, player_name: str, team_name: str, owner_id: int, owner_name: str, price: int):
    try:
        chat_title = "the auction"
        try:
            chat = await solo.bot.get_chat(chat_id)
            chat_title = chat.title or "the auction"
        except Exception: pass

        await solo.bot.send_message(
            player_id,
            "🎊 <b>𝗬𝗢𝗨'𝗩𝗘 𝗕𝗘𝗘𝗡 𝗦𝗢𝗟𝗗!</b>\n"
            "────┈┄┄╌╌╌╌┄┄┈────\n\n"
            f"You are now part of <b>{html.escape(team_name)}</b>\n"
            f"in the auction at <b>{html.escape(chat_title)}</b>.\n\n"
            f"👑 <b>Your Captain:</b> {_m(owner_id, owner_name)}\n"
            f"💰 <b>Sold for:</b> {price} shards\n\n"
            "Good luck out there! 🏏",
            parse_mode='HTML',
        )
    except Exception: pass 

async def _finalize(chat_id: int):
    m = _auction_match(chat_id)
    if not m: return
    cur = m.get("current")
    if not cur: return

    m["current"] = None
    m["phase"]   = "AUCTION_LIVE"

    pid  = cur["player_id"]
    name = cur["player_name"]
    base = cur["base_price"]

    if not cur["leading_team"]:
        m.setdefault("unsold", []).append({"player_id": pid, "player_name": name, "base_price": base})
        await solo.bot.send_message(
            chat_id,
            "❌ <b>𝗨𝗡𝗦𝗢𝗟𝗗!</b>\n\n"
            f"👤 {_m(pid, name)}\n"
            f"💸 Base: <b>{base} ©</b>  ·  No bids received\n\n"
            "📋 Use <code>/unsold</code> to view all unsold players.",
            parse_mode='HTML',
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

    asyncio.create_task(_send_slot_file(chat_id, "sold", caption=sold_caption, fallback_text=sold_caption))
    asyncio.create_task(_dm_sold_player(chat_id, pid, name, team_name, owner_id, owner_name, final_price))


@solo.bot.message_handler(commands=['unsold'])
async def unsold_cmd(message):
    solo.run_safe_track(message)
    chat_id = message.chat.id
    if message.chat.type == 'private': return
    m       = _auction_match(chat_id)

    if not m: return await solo.bot.reply_to(message, "❌ <b>𝗡𝗼 𝗔𝗰𝘁𝗶𝘃𝗲 𝗔𝘂𝗰𝘁𝗶𝗼𝗻</b>\n\n<i>Start one with /play → 🔨 Auction</i>", parse_mode='HTML')
    unsold = m.get("unsold", [])

    if not unsold: return await solo.bot.reply_to(message, "🎉 <b>𝗡𝗼 𝗨𝗻𝘀𝗼𝗹𝗱 𝗣𝗹𝗮𝘆𝗲𝗿𝘀</b>\n\n<i>Every player auctioned so far has been sold.</i>", parse_mode='HTML')

    lines = []
    for i, p in enumerate(unsold, 1):
        pid   = p.get("player_id") or 0
        pname = p.get("player_name", "Unknown")
        base  = p.get("base_price", 0)
        lines.append(f"<code>{i:02}.</code> {_m(pid, pname)}\n       Base: <b>{base} ©</b>")

    body = f"❌ <b>𝗨𝗻𝘀𝗼𝗹𝗱 𝗣𝗹𝗮𝘆𝗲𝗿𝘀</b>  <code>[{len(unsold)}]</code>\n\n" + "\n\n".join(lines) + "\n\n<i>Use /auctionstart to re-auction any of these players.</i>"
    await solo.bot.reply_to(message, body, parse_mode='HTML')


@solo.bot.message_handler(commands=['reset'])
async def reset_cmd(message):
    solo.run_safe_track(message)
    chat_id = message.chat.id
    if message.chat.type == 'private': return
    user    = message.from_user
    m       = _auction_match(chat_id)

    if not m: return await solo.bot.reply_to(message, "❌ No active auction session.")
    if user.id != m["auctioneer_id"] and not await solo.is_group_admin(chat_id, user.id): return await solo.bot.reply_to(message, "🚫 Auctioneer or admin only.")
    if m.get("phase") == "AUCTION_BID": return await solo.bot.reply_to(message, "⚠️ Cannot reset a player while bidding is in progress. Use /finalbid first.")

    target_user = None
    args = message.text.split()[1:]

    if message.reply_to_message and message.reply_to_message.from_user:
        target_user = message.reply_to_message.from_user
    elif args:
        try:
            if args[0].startswith('@'):
                u_info = await solo.db.user_map.find_one({"username": re.compile(f"^{args[0][1:]}$", re.I)})
                if u_info:
                    class MockUser:
                        id = u_info['id']
                        first_name = u_info['firstName']
                    target_user = MockUser()
            elif args[0].isdigit():
                class MockUser:
                    id = int(args[0])
                    first_name = f"User {args[0]}"
                target_user = MockUser()
        except Exception: return await solo.bot.reply_to(message, "❌ Could not find that user.")
    else:
        return await solo.bot.reply_to(message, "⚠️ <b>Usage:</b>\n• <code>/reset @username</code>\n• Reply to a player's message + <code>/reset</code>", parse_mode='HTML')

    if not target_user: return await solo.bot.reply_to(message, "❌ User not found.")
    target_id = target_user.id

    found_team = None
    found_player = None
    for t in m.get("aucteams", {}).values():
        for p in t.get("players", []):
            if p["player_id"] == target_id:
                found_team   = t
                found_player = p
                break
        if found_team: break

    if not found_team: return await solo.bot.reply_to(message, f"⚠️ {_m(target_id, target_user.first_name or 'Player')} is not in any team's squad.", parse_mode='HTML')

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

    await solo.bot.reply_to(message, f"🔄 <b>𝗣𝗹𝗮𝘆𝗲𝗿 𝗥𝗲𝘀𝗲𝘁</b>\n\n👤 {_m(target_id, pname)} removed from <b>{tname}</b>\n💰 <b>{price} ©</b> refunded  ·  New purse: <b>{new_purse} ©</b>\n\n📋 Player moved to unsold list. Use <code>/auctionstart</code> to re-auction.", parse_mode='HTML')