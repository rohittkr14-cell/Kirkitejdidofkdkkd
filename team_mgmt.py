"""
Auction team management — all teams live in match["aucteams"] (in-memory).
Converted for Telebot & MongoDB.
"""

import html
import re
import asyncio

import solo
import core
from telebot.types import InlineKeyboardMarkup

# ── helpers ───────────────────────────────────────────────────────────────────

def _auction_match(chat_id: int) -> dict | None:
    m = core.ACTIVE_MATCHES.get(chat_id)
    return m if m and m.get("mode") == "auction" else None

def _aucteams(m: dict) -> list:
    return list(m.get("aucteams", {}).values())

def _team_by_name(m: dict, name: str) -> dict | None:
    for t in m.get("aucteams", {}).values():
        if t["team_name"].lower() == name.lower(): return t
    return None

def _team_partial(m: dict, query: str) -> dict | None:
    q = query.lower()
    for t in m.get("aucteams", {}).values():
        if t["team_name"].lower() == q: return t
    for t in m.get("aucteams", {}).values():
        if t["team_name"].lower().startswith(q): return t
    for t in m.get("aucteams", {}).values():
        if q in t["team_name"].lower(): return t
    return None

def _team_by_owner_id(m: dict, owner_id: int) -> dict | None:
    for t in m.get("aucteams", {}).values():
        if t["owner_id"] == owner_id: return t
    return None

async def _resolve_name(owner_id: int, user_cache: dict) -> str:
    if owner_id in user_cache and user_cache[owner_id]: return user_cache[owner_id]
    try:
        u = await solo.bot.get_chat(owner_id)
        name = u.first_name or "Owner"
        user_cache[owner_id] = name
        return name
    except Exception: return f"User {owner_id}"

def _m(uid: int | None, name: str) -> str:
    if uid: return f"<a href='tg://user?id={uid}'>{html.escape(name)}</a>"
    return html.escape(name)

# ── /addteam ──────────────────────────────────────────────────────────────────

@solo.bot.message_handler(commands=['addteam'])
async def addteam_cmd(message):
    solo.run_safe_track(message)
    chat_id = message.chat.id
    if message.chat.type == 'private': return
    user    = message.from_user
    m       = _auction_match(chat_id)

    if not m: return await solo.bot.reply_to(message, "❌ No active auction session.")
    if m.get("paused"): return await solo.bot.reply_to(message, "⏸ Auction is paused. Use /resumeauction first.")
    if user.id != m["auctioneer_id"]: return await solo.bot.reply_to(message, "🚫 Only the auctioneer can add teams.")
    if m["phase"] not in ("AUCTION_LIVE", "AUCTION_SETUP"): return await solo.bot.reply_to(message, "⚠️ Cannot add teams during an active bidding round.")

    args = message.text.split()[1:]
    if not args:
        return await solo.bot.reply_to(message, "⚠️ <b>Usage:</b> <code>/addteam Team_Name [@owner]</code>\n<i>Use underscore ( _ ) for spaces in the team name.</i>", parse_mode='HTML')

    owner_raw  = None
    name_parts = args[:]
    if len(args) >= 2:
        last = args[-1]
        if last.startswith("@") or (last.lstrip("+").isdigit() and len(last) > 5):
            owner_raw  = last
            name_parts = args[:-1]

    team_name = " ".join(name_parts).replace("_", " ").strip()
    if not team_name: return await solo.bot.reply_to(message, "❌ Team name cannot be empty.")
    if len(team_name) > 32: return await solo.bot.reply_to(message, "❌ Team name too long (max 32 chars).")

    owner_id   = user.id
    owner_name = user.first_name or "Auctioneer"

    if message.reply_to_message and message.reply_to_message.from_user:
        owner_id   = message.reply_to_message.from_user.id
        owner_name = message.reply_to_message.from_user.first_name or "Owner"
    elif owner_raw:
        try:
            if owner_raw.startswith('@'):
                u_info = await solo.db.user_map.find_one({"username": re.compile(f"^{owner_raw[1:]}$", re.I)})
                if u_info:
                    owner_id = u_info['id']
                    owner_name = u_info['firstName']
                else: return await solo.bot.reply_to(message, "❌ Could not find that user.")
            else:
                owner_id = int(owner_raw)
                owner_name = f"User {owner_id}"
        except Exception: return await solo.bot.reply_to(message, "❌ Could not find that user.")

    m["user_cache"][owner_id] = owner_name

    key = team_name.lower()
    if key in m["aucteams"]: return await solo.bot.reply_to(message, f"⚠️ Team <b>{html.escape(team_name)}</b> already exists.", parse_mode='HTML')

    m["aucteams"][key] = {
        "team_name":   team_name,
        "owner_id":    owner_id,
        "owner_name":  owner_name,
        "budget":      m["budget"],
        "purse":       m["budget"],
        "max_players": m["max_players"],
        "players":     [],
    }

    await solo.bot.reply_to(message, f"✨ 🎟 <b>TEAM REGISTERED SUCCESSFULLY!</b> 🎟 ✨\n\n🧩 <b>Team:</b> {html.escape(team_name)}\n👤 <b>Owner:</b> <a href='tg://user?id={owner_id}'>{html.escape(owner_name)}</a>\n💰 <b>Starting Purse:</b> {m['budget']:,} ©\n👥 <b>Max Players:</b> {m['max_players']}\n\n🏏 Ready for the auction floor!", parse_mode='HTML')

# ── /rmteam ───────────────────────────────────────────────────────────────────

@solo.bot.message_handler(commands=['rmteam'])
async def rmteam_cmd(message):
    solo.run_safe_track(message)
    chat_id = message.chat.id
    if message.chat.type == 'private': return
    user    = message.from_user
    m       = _auction_match(chat_id)

    if not m: return await solo.bot.reply_to(message, "❌ No active auction session.")
    if m.get("paused"): return await solo.bot.reply_to(message, "⏸ Auction is paused. Use /resumeauction first.")
    if user.id != m["auctioneer_id"]: return await solo.bot.reply_to(message, "🚫 Only the auctioneer can remove teams.")

    args = message.text.split()[1:]
    if not args: return await solo.bot.reply_to(message, "⚠️ <b>Usage:</b> <code>/rmteam TeamName</code>", parse_mode='HTML')

    team_name = " ".join(args)
    t         = _team_by_name(m, team_name)

    if not t: return await solo.bot.reply_to(message, f"❌ Team <b>{html.escape(team_name)}</b> not found.", parse_mode='HTML')
    if t["players"]: return await solo.bot.reply_to(message, f"❌ <b>{html.escape(t['team_name'])}</b> already has players — cannot remove.", parse_mode='HTML')

    del m["aucteams"][t["team_name"].lower()]
    await solo.bot.reply_to(message, f"🗑 <b>Team Removed Successfully</b>\n\n🧩 <b>Team:</b> {html.escape(t['team_name'])}\n👤 <b>Owner ID:</b> <code>{t['owner_id']}</code>\n\n⚖️ Auction data remains safe.", parse_mode='HTML')


async def _send_team_card(message, t: dict, m: dict):
    user_cache  = m.get("user_cache", {})
    owner_id    = t["owner_id"]
    owner_name  = await _resolve_name(owner_id, user_cache)

    budget      = t["budget"]
    purse       = t.get("purse", budget)
    players     = t.get("players", [])
    max_players = t.get("max_players", m["max_players"])
    spent       = budget - purse

    squad_count = len(players)

    if players:
        lines = []
        for i, p in enumerate(players, 1):
            pname = html.escape(p.get("player_name", "Player"))
            pid   = p.get("player_id") or 0
            price = p.get("price", 0)
            pid_part = f"<a href='tg://user?id={pid}'>{pid}</a>" if pid else "<i>ID unknown</i>"
            lines.append(f"<code>{i:02}.</code> <b>{pname}</b>\n      {pid_part}  ·  <b>©{price:,}</b>")
        bidders_text = "\n\n".join(lines)
    else:
        bidders_text = "<i>No players bought yet</i>"

    if owner_id: owner_text = f"<a href='tg://user?id={owner_id}'>{html.escape(owner_name)}</a>"
    else: owner_text = html.escape(owner_name)

    response = (
        f"🏏 <b>{html.escape(t['team_name'])}</b>\n\n"
        f"👑 Owner: {owner_text}\n"
        f"💰 Purse Left: <b>©{purse:,}</b>\n"
        f"💸 Total Spent: <b>©{spent:,}</b>\n"
        f"👥 Squad: <b>{squad_count} / {max_players}</b>"
    )

    if squad_count >= max_players: response += "  🚫 <b>Full</b>"
    response += f"\n\n{bidders_text}"

    await solo.bot.reply_to(message, response, parse_mode='HTML', disable_web_page_preview=True)

@solo.bot.message_handler(commands=['purse'])
async def purse_cmd(message):
    solo.run_safe_track(message)
    chat_id = message.chat.id
    if message.chat.type == 'private': return
    m = _auction_match(chat_id)

    if not m: return await solo.bot.reply_to(message, "❌ No active auction session.\nStart one with /play → 🔨 Auction")

    teams = _aucteams(m)
    if not teams: return await solo.bot.reply_to(message, "⚠️ No teams registered yet. Use /addteam.")

    budget = m["budget"]
    text = "💰 <b>TEAM PURSES</b> 💰\n\n"

    for idx, team in enumerate(teams, start=1):
        purse = team.get("purse", budget)
        players_count = len(team.get("players", []))
        text += (f"✦ {idx}. <b>{html.escape(team['team_name'])}</b>\n"
                 f"└ 🧧 Purse Left: {purse:,} ©\n"
                 f"└ 👥 Players Bought: {players_count}\n\n")

    await solo.bot.reply_to(message, text, parse_mode='HTML')
    
# ── /team [teamname]  (single team lookup) ────────────────────────────────────

@solo.bot.message_handler(commands=['team'])
async def team_cmd(message):
    solo.run_safe_track(message)
    chat_id = message.chat.id
    if message.chat.type == 'private': return
    user = message.from_user
    m = _auction_match(chat_id)

    if not m: return await solo.bot.reply_to(message, "❌ No active auction session.\nStart one with /play → 🔨 Auction")

    args = message.text.split()[1:]

    if not args:
        my_team = _team_by_owner_id(m, user.id)
        if my_team: return await _send_team_card(message, my_team, m)

        names = [f"✦ <b>{html.escape(t['team_name'])}</b>" for t in _aucteams(m)]
        teams_text = "\n".join(names) if names else "<i>No teams yet</i>"

        return await solo.bot.reply_to(message, f"⚠️ You don't own any team in this auction.\n\n🏏 <b>Available Teams:</b>\n{teams_text}\n\n📌 Usage: <code>/team TeamName</code>", parse_mode='HTML')

    query = " ".join(args)
    found = _team_partial(m, query)

    if not found:
        names = [f"✦ <b>{html.escape(t['team_name'])}</b>" for t in _aucteams(m)]
        teams_text = "\n".join(names) if names else "<i>None</i>"
        return await solo.bot.reply_to(message, f"❌ No team found matching <b>{html.escape(query)}</b>.\n\n🏏 <b>Available Teams:</b>\n{teams_text}", parse_mode='HTML')

    await _send_team_card(message, found, m)

# ── /addbidder ────────────────────────────────────────────────────────────────

@solo.bot.message_handler(commands=['addbidder'])
async def addbidder_cmd(message):
    solo.run_safe_track(message)
    chat_id = message.chat.id
    if message.chat.type == 'private': return
    user    = message.from_user
    m       = _auction_match(chat_id)

    if not m: return await solo.bot.reply_to(message, "❌ No active auction session.")
    if not (message.reply_to_message and message.reply_to_message.from_user):
        return await solo.bot.reply_to(message, "⚠️ Reply to the bidder's message with this command.\nUsage: reply + <code>/addbidder [TeamName]</code>", parse_mode='HTML')

    target = message.reply_to_message.from_user
    args   = message.text.split()[1:]

    if args:
        query    = " ".join(args)
        team_doc = _team_partial(m, query)
        if not team_doc: return await solo.bot.reply_to(message, f"❌ No team found matching <b>{html.escape(query)}</b>.", parse_mode='HTML')
        is_auc   = user.id == m["auctioneer_id"]
        is_owner = team_doc["owner_id"] == user.id
        if not is_auc and not is_owner: return await solo.bot.reply_to(message, "🚫 Only the auctioneer or team owner can add bidders.")
    else:
        team_doc = _team_by_owner_id(m, user.id)
        if not team_doc: return await solo.bot.reply_to(message, "⚠️ You don't own a team. Specify: <code>/addbidder TeamName</code>", parse_mode='HTML')

    if target.id == team_doc["owner_id"]: return await solo.bot.reply_to(message, "ℹ️ That user is already the team captain.")
    if target.id in team_doc.get("extra_bidders", []): return await solo.bot.reply_to(message, "ℹ️ That user is already an extra bidder for this team.")

    team_doc.setdefault("extra_bidders", []).append(target.id)
    target_name = html.escape(target.first_name or "User")

    await solo.bot.reply_to(message, f"✅ <b>{target_name}</b> added as extra bidder for <b>{html.escape(team_doc['team_name'])}</b>!\n────┈┄┄╌╌╌╌┄┄┈────\n\n👤 <b>Bidder:</b>  <a href='tg://user?id={target.id}'>{target_name}</a>\n🏳️ <b>Team:</b>    {html.escape(team_doc['team_name'])}\n\nThey can now use <code>/bid</code> on behalf of this team.", parse_mode='HTML')

# ── /changebidder ─────────────────────────────────────────────────────────────

@solo.bot.message_handler(commands=['changebidder'])
async def changebidder_cmd(message):
    solo.run_safe_track(message)
    chat_id = message.chat.id
    if message.chat.type == 'private': return
    user    = message.from_user
    m       = _auction_match(chat_id)

    if not m: return await solo.bot.reply_to(message, "❌ No active auction session.")
    if not (message.reply_to_message and message.reply_to_message.from_user):
        return await solo.bot.reply_to(message, "⚠️ Reply to the new bidder's message with this command.\nUsage: reply + <code>/changebidder [TeamName]</code>", parse_mode='HTML')

    target = message.reply_to_message.from_user
    args   = message.text.split()[1:]

    if args:
        query    = " ".join(args)
        team_doc = _team_partial(m, query)
        if not team_doc: return await solo.bot.reply_to(message, f"❌ No team found matching <b>{html.escape(query)}</b>.", parse_mode='HTML')
        is_auc   = user.id == m["auctioneer_id"]
        is_owner = team_doc["owner_id"] == user.id
        if not is_auc and not is_owner: return await solo.bot.reply_to(message, "🚫 Only the auctioneer or team owner can change bidders.")
    else:
        team_doc = _team_by_owner_id(m, user.id)
        if not team_doc: return await solo.bot.reply_to(message, "⚠️ You don't own a team. Specify: <code>/changebidder TeamName</code>", parse_mode='HTML')

    if target.id == team_doc["owner_id"]: return await solo.bot.reply_to(message, "ℹ️ That user is already the team captain.")

    old_bidders = team_doc.get("extra_bidders", [])
    team_doc["extra_bidders"] = [target.id]
    target_name = html.escape(target.first_name or "User")

    removed_note = f"\n🔄 Replaced {len(old_bidders)} previous extra bidder(s)." if old_bidders else ""

    await solo.bot.reply_to(message, f"🔄 <b>Extra bidder updated for {html.escape(team_doc['team_name'])}</b>\n────┈┄┄╌╌╌╌┄┄┈────\n\n👤 <b>New Bidder:</b>  <a href='tg://user?id={target.id}'>{target_name}</a>\n🏳️ <b>Team:</b>       {html.escape(team_doc['team_name'])}{removed_note}", parse_mode='HTML')

# ── /auctioninfo ──────────────────────────────────────────────────────────────

@solo.bot.message_handler(commands=['auctioninfo'])
async def auctioninfo_cmd(message):
    solo.run_safe_track(message)
    chat_id = message.chat.id
    if message.chat.type == 'private': return
    m       = _auction_match(chat_id)

    if not m:
        session = await get_session(chat_id)
        if not session: return await solo.bot.reply_to(message, "❌ No active auction session here.")
        return await solo.bot.reply_to(message, "⚠️ Session found in DB but not loaded in memory.")

    auc_id   = m["auctioneer_id"]
    auc_name = m.get("auctioneer_name", "Auctioneer")
    budget   = m["budget"]
    max_pl   = m["max_players"]
    phase    = m.get("phase", "AUCTION_LIVE")
    paused   = m.get("paused", False)
    teams    = _aucteams(m)

    phase_map = {
        "AUCTION_SETUP": "⚙️ Setting Up",
        "AUCTION_LIVE":  "✅ Live — waiting for next player",
        "AUCTION_BID":   "🔨 Bidding in progress",
    }
    phase_str = "⏸ Paused" if paused else phase_map.get(phase, phase)

    cur = m.get("current")
    cur_block = ""
    if cur and phase == "AUCTION_BID":
        leader    = html.escape(cur.get("leading_team") or "No bids yet")
        cur_block = (
            "\n────┈┄┄╌╌╌╌┄┄┈────\n"
            "🔨 <b>𝗖𝗨𝗥𝗥𝗘𝗡𝗧 𝗕𝗜𝗗𝗗𝗜𝗡𝗚</b>\n"
            f"👤 {html.escape(cur['player_name'])}\n"
            f"💸 Base: {cur['base_price']}  |  Current: {cur['current_bid']}\n"
            f"🏆 Leader: {leader}"
        )

    await solo.bot.reply_to(message, f"🔨 <b>𝗔𝗨𝗖𝗧𝗜𝗢𝗡 𝗜𝗡𝗙𝗢</b>\n────┈┄┄╌╌╌╌┄┄┈────\n\n🎙️ <b>Auctioneer:</b>  <a href='tg://user?id={auc_id}'>{html.escape(auc_name)}</a>\n💰 <b>Budget/team:</b>  {budget} shards\n👥 <b>Max players:</b>  {max_pl}\n🏳️ <b>Teams:</b>       {len(teams)}\n📍 <b>Status:</b>       {phase_str}{cur_block}", parse_mode='HTML')