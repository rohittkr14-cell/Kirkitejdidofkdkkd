"""
Auction team management — all teams live in match["aucteams"] (in-memory).

/addteam Name [@owner]  — auctioneer registers a team
/rmteam Name             — auctioneer removes a team
/purse                   — list all teams with purse & roster
/team [teamname]         — look up a specific team; no arg = show your own team
/auctioninfo             — show session info
"""

import html
from telebot.types import Message
from core import ACTIVE_MATCHES, is_group_admin
from solo import bot, db

def _auction_match(chat_id: int) -> dict | None:
    m = ACTIVE_MATCHES.get(chat_id)
    return m if m and m.get("mode") == "auction" else None

def _aucteams(m: dict) -> list:
    return list(m.get("aucteams", {}).values())

def _team_by_name(m: dict, name: str) -> dict | None:
    for t in m.get("aucteams", {}).values():
        if t["team_name"].lower() == name.lower():
            return t
    return None

def _team_partial(m: dict, query: str) -> dict | None:
    q = query.lower()
    for t in m.get("aucteams", {}).values():
        if t["team_name"].lower() == q:
            return t
    for t in m.get("aucteams", {}).values():
        if t["team_name"].lower().startswith(q):
            return t
    for t in m.get("aucteams", {}).values():
        if q in t["team_name"].lower():
            return t
    return None

def _team_by_owner_id(m: dict, owner_id: int) -> dict | None:
    for t in m.get("aucteams", {}).values():
        if t["owner_id"] == owner_id:
            return t
    return None

async def _resolve_name(owner_id: int, user_cache: dict) -> str:
    if owner_id in user_cache and user_cache[owner_id]:
        return user_cache[owner_id]
    try:
        u = await db.user_map.find_one({"id": owner_id})
        if u and u.get("firstName"):
            name = u["firstName"]
            user_cache[owner_id] = name
            return name
    except Exception:
        pass
    return f"User {owner_id}"


@bot.message_handler(commands=['addteam'], func=lambda m: m.chat.type != 'private')
async def addteam_cmd(message: Message):
    chat_id = message.chat.id
    user    = message.from_user
    m       = _auction_match(chat_id)

    if not m:
        return await bot.reply_to(message, "❌ No active auction session.")
    if m.get("paused"):
        return await bot.reply_to(message, "⏸ Auction is paused. Use /resumeauction first.")
    if user.id != m["auctioneer_id"]:
        return await bot.reply_to(message, "🚫 Only the auctioneer can add teams.")
    if m["phase"] not in ("AUCTION_LIVE", "AUCTION_SETUP"):
        return await bot.reply_to(message, "⚠️ Cannot add teams during an active bidding round.")

    args = message.text.split()[1:]
    if not args:
        return await bot.reply_to(
            message,
            "⚠️ <b>Usage:</b> <code>/addteam Team_Name [@owner]</code>\n"
            "<i>Use underscore ( _ ) for spaces in the team name.</i>",
            parse_mode='HTML',
        )

    owner_raw  = None
    name_parts = args[:]
    if len(args) >= 2:
        last = args[-1]
        if last.startswith("@") or (last.lstrip("+").isdigit() and len(last) > 5):
            owner_raw  = last
            name_parts = args[:-1]

    team_name = " ".join(name_parts).replace("_", " ").strip()

    if not team_name:
        return await bot.reply_to(message, "❌ Team name cannot be empty.")
    if len(team_name) > 32:
        return await bot.reply_to(message, "❌ Team name too long (max 32 chars).")

    owner_id   = user.id
    owner_name = user.first_name or "Auctioneer"

    if message.reply_to_message and message.reply_to_message.from_user:
        owner_id   = message.reply_to_message.from_user.id
        owner_name = message.reply_to_message.from_user.first_name or "Owner"
    elif owner_raw:
        try:
            target_str = owner_raw.replace('@', '')
            u = await db.user_map.find_one({"username": {"$regex": f"^{target_str}$", "$options": "i"}})
            if u:
                owner_id, owner_name = u["id"], (u.get("firstName") or "Owner")
        except Exception:
            pass

    m["user_cache"][owner_id] = owner_name

    key = team_name.lower()
    if key in m["aucteams"]:
        return await bot.reply_to(
            message,
            f"⚠️ Team <b>{html.escape(team_name)}</b> already exists.",
            parse_mode='HTML',
        )

    m["aucteams"][key] = {
        "team_name":   team_name,
        "owner_id":    owner_id,
        "owner_name":  owner_name,
        "budget":      m["budget"],
        "purse":       m["budget"],
        "max_players": m["max_players"],
        "players":     [],
    }

    await bot.reply_to(
        message,
        f"✨ 🎟 <b>TEAM REGISTERED SUCCESSFULLY!</b> 🎟 ✨\n\n"
        f"🧩 <b>Team:</b> {html.escape(team_name)}\n"
        f"👤 <b>Owner:</b> <a href='tg://user?id={owner_id}'>{html.escape(owner_name)}</a>\n"
        f"💰 <b>Starting Purse:</b> {m['budget']:,} ©\n"
        f"👥 <b>Max Players:</b> {m['max_players']}\n\n"
        f"🏏 Ready for the auction floor!",
        parse_mode='HTML'
    )


@bot.message_handler(commands=['rmteam'], func=lambda m: m.chat.type != 'private')
async def rmteam_cmd(message: Message):
    chat_id = message.chat.id
    user    = message.from_user
    m       = _auction_match(chat_id)

    if not m:
        return await bot.reply_to(message, "❌ No active auction session.")
    if m.get("paused"):
        return await bot.reply_to(message, "⏸ Auction is paused. Use /resumeauction first.")
    if user.id != m["auctioneer_id"]:
        return await bot.reply_to(message, "🚫 Only the auctioneer can remove teams.")

    args = message.text.split()[1:]
    if not args:
        return await bot.reply_to(
            message,
            "⚠️ <b>Usage:</b> <code>/rmteam TeamName</code>",
            parse_mode='HTML',
        )

    team_name = " ".join(args)
    t         = _team_by_name(m, team_name)

    if not t:
        return await bot.reply_to(
            message,
            f"❌ Team <b>{html.escape(team_name)}</b> not found.",
            parse_mode='HTML',
        )
    if t["players"]:
        return await bot.reply_to(
            message,
            f"❌ <b>{html.escape(t['team_name'])}</b> already has players — cannot remove.",
            parse_mode='HTML',
        )

    del m["aucteams"][t["team_name"].lower()]
    await bot.reply_to(
        message,
        f"🗑 <b>Team Removed Successfully</b>\n\n"
        f"🧩 <b>Team:</b> {html.escape(t['team_name'])}\n"
        f"👤 <b>Owner ID:</b> <code>{t['owner_id']}</code>\n\n"
        f"⚖️ Auction data remains safe.",
        parse_mode='HTML'
    )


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
            pid_part = (
                f"<a href='tg://user?id={pid}'>{pid}</a>"
                if pid else "<i>ID unknown</i>"
            )
            lines.append(
                f"<code>{i:02}.</code> <b>{pname}</b>\n"
                f"      {pid_part}  ·  <b>©{price:,}</b>"
            )
        bidders_text = "\n\n".join(lines)
    else:
        bidders_text = "<i>No players bought yet</i>"

    if owner_id:
        owner_text = f"<a href='tg://user?id={owner_id}'>{html.escape(owner_name)}</a>"
    else:
        owner_text = html.escape(owner_name)

    response = (
        f"🏏 <b>{html.escape(t['team_name'])}</b>\n\n"
        f"👑 Owner: {owner_text}\n"
        f"💰 Purse Left: <b>©{purse:,}</b>\n"
        f"💸 Total Spent: <b>©{spent:,}</b>\n"
        f"👥 Squad: <b>{squad_count} / {max_players}</b>"
    )

    if squad_count >= max_players:
        response += "  🚫 <b>Full</b>"

    response += f"\n\n{bidders_text}"

    await bot.reply_to(
        message,
        response,
        parse_mode='HTML',
        disable_web_page_preview=True
    )
    
@bot.message_handler(commands=['purse'], func=lambda m: m.chat.type != 'private')
async def purse_cmd(message: Message):
    chat_id = message.chat.id
    m = _auction_match(chat_id)

    if not m:
        return await bot.reply_to(
            message,
            "❌ No active auction session.\n"
            "Start one with /play → 🔨 Auction"
        )

    teams = _aucteams(m)
    if not teams:
        return await bot.reply_to(
            message,
            "⚠️ No teams registered yet. Use /addteam."
        )

    budget = m["budget"]
    text = "💰 **TEAM PURSES** 💰\n\n"

    for idx, team in enumerate(teams, start=1):
        purse = team.get("purse", budget)
        players_count = len(team.get("players", []))

        text += (
            f"✦ {idx}. **{html.escape(team['team_name'])}**\n"
            f"└ 🧧 Purse Left: {purse:,} ©\n"
            f"└ 👥 Players Bought: {players_count}\n\n"
        )

    await bot.reply_to(
        message,
        text,
        parse_mode='MARKDOWN'
    )
    

@bot.message_handler(commands=['team'], func=lambda m: m.chat.type != 'private')
async def team_cmd(message: Message):
    chat_id = message.chat.id
    user = message.from_user
    m = _auction_match(chat_id)

    if not m:
        return await bot.reply_to(
            message,
            "❌ No active auction session.\n"
            "Start one with /play → 🔨 Auction"
        )

    args = message.text.split()[1:]

    if not args:
        my_team = _team_by_owner_id(m, user.id)
        if my_team:
            return await _send_team_card(message, my_team, m)

        names = [
            f"✦ **{html.escape(t['team_name'])}**"
            for t in _aucteams(m)
        ]
        teams_text = "\n".join(names) if names else "_No teams yet_"

        return await bot.reply_to(
            message,
            "⚠️ You don't own any team in this auction.\n\n"
            f"🏏 **Available Teams:**\n{teams_text}\n\n"
            "📌 Usage: `/team TeamName`",
            parse_mode='MARKDOWN'
        )

    query = " ".join(args)
    found = _team_partial(m, query)

    if not found:
        names = [
            f"✦ **{html.escape(t['team_name'])}**"
            for t in _aucteams(m)
        ]
        teams_text = "\n".join(names) if names else "_None_"

        return await bot.reply_to(
            message,
            f"❌ No team found matching **{html.escape(query)}**.\n\n"
            f"🏏 **Available Teams:**\n{teams_text}",
            parse_mode='MARKDOWN'
        )

    await _send_team_card(message, found, m)


@bot.message_handler(commands=['addbidder'], func=lambda m: m.chat.type != 'private')
async def addbidder_cmd(message: Message):
    chat_id = message.chat.id
    user    = message.from_user
    m       = _auction_match(chat_id)

    if not m:
        return await bot.reply_to(message, "❌ No active auction session.")

    if not (message.reply_to_message and message.reply_to_message.from_user):
        return await bot.reply_to(
            message,
            "⚠️ Reply to the bidder's message with this command.\n"
            "Usage: reply + <code>/addbidder [TeamName]</code>",
            parse_mode='HTML',
        )

    target = message.reply_to_message.from_user
    args   = message.text.split()[1:]

    if args:
        query    = " ".join(args)
        team_doc = _team_partial(m, query)
        if not team_doc:
            return await bot.reply_to(
                message,
                f"❌ No team found matching <b>{html.escape(query)}</b>.",
                parse_mode='HTML',
            )
        is_auc   = user.id == m["auctioneer_id"]
        is_owner = team_doc["owner_id"] == user.id
        if not is_auc and not is_owner:
            return await bot.reply_to(message, "🚫 Only the auctioneer or team owner can add bidders.")
    else:
        team_doc = _team_by_owner_id(m, user.id)
        if not team_doc:
            return await bot.reply_to(
                message,
                "⚠️ You don't own a team. Specify: <code>/addbidder TeamName</code>",
                parse_mode='HTML',
            )

    if target.id == team_doc["owner_id"]:
        return await bot.reply_to(message, "ℹ️ That user is already the team captain.")
    if target.id in team_doc.get("extra_bidders", []):
        return await bot.reply_to(message, "ℹ️ That user is already an extra bidder for this team.")

    team_doc.setdefault("extra_bidders", []).append(target.id)
    target_name = html.escape(target.first_name or "User")

    await bot.reply_to(
        message,
        f"✅ <b>{target_name}</b> added as extra bidder for <b>{html.escape(team_doc['team_name'])}</b>!\n"
        "────┈┄┄╌╌╌╌┄┄┈────\n\n"
        f"👤 <b>Bidder:</b>  <a href='tg://user?id={target.id}'>{target_name}</a>\n"
        f"🏳️ <b>Team:</b>    {html.escape(team_doc['team_name'])}\n\n"
        "They can now use <code>/bid</code> on behalf of this team.",
        parse_mode='HTML',
    )


@bot.message_handler(commands=['changebidder'], func=lambda m: m.chat.type != 'private')
async def changebidder_cmd(message: Message):
    chat_id = message.chat.id
    user    = message.from_user
    m       = _auction_match(chat_id)

    if not m:
        return await bot.reply_to(message, "❌ No active auction session.")

    if not (message.reply_to_message and message.reply_to_message.from_user):
        return await bot.reply_to(
            message,
            "⚠️ Reply to the new bidder's message with this command.\n"
            "Usage: reply + <code>/changebidder [TeamName]</code>",
            parse_mode='HTML',
        )

    target = message.reply_to_message.from_user
    args   = message.text.split()[1:]

    if args:
        query    = " ".join(args)
        team_doc = _team_partial(m, query)
        if not team_doc:
            return await bot.reply_to(
                message,
                f"❌ No team found matching <b>{html.escape(query)}</b>.",
                parse_mode='HTML',
            )
        is_auc   = user.id == m["auctioneer_id"]
        is_owner = team_doc["owner_id"] == user.id
        if not is_auc and not is_owner:
            return await bot.reply_to(message, "🚫 Only the auctioneer or team owner can change bidders.")
    else:
        team_doc = _team_by_owner_id(m, user.id)
        if not team_doc:
            return await bot.reply_to(
                message,
                "⚠️ You don't own a team. Specify: <code>/changebidder TeamName</code>",
                parse_mode='HTML',
            )

    if target.id == team_doc["owner_id"]:
        return await bot.reply_to(message, "ℹ️ That user is already the team captain.")

    old_bidders = team_doc.get("extra_bidders", [])
    team_doc["extra_bidders"] = [target.id]
    target_name = html.escape(target.first_name or "User")

    removed_note = f"\n🔄 Replaced {len(old_bidders)} previous extra bidder(s)." if old_bidders else ""

    await bot.reply_to(
        message,
        f"🔄 <b>Extra bidder updated for {html.escape(team_doc['team_name'])}</b>\n"
        "────┈┄┄╌╌╌╌┄┄┈────\n\n"
        f"👤 <b>New Bidder:</b>  <a href='tg://user?id={target.id}'>{target_name}</a>\n"
        f"🏳️ <b>Team:</b>       {html.escape(team_doc['team_name'])}"
        f"{removed_note}",
        parse_mode='HTML',
    )


@bot.message_handler(commands=['auctioninfo'], func=lambda m: m.chat.type != 'private')
async def auctioninfo_cmd(message: Message):
    chat_id = message.chat.id
    m       = _auction_match(chat_id)

    if not m:
        return await bot.reply_to(message, "❌ No active auction session here.")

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

    await bot.reply_to(
        message,
        "🔨 <b>𝗔𝗨𝗖𝗧𝗜𝗢𝗡 𝗜𝗡𝗙𝗢</b>\n"
        "────┈┄┄╌╌╌╌┄┄┈────\n\n"
        f"🎙️ <b>Auctioneer:</b>  <a href='tg://user?id={auc_id}'>{html.escape(auc_name)}</a>\n"
        f"💰 <b>Budget/team:</b>  {budget} shards\n"
        f"👥 <b>Max players:</b>  {max_pl}\n"
        f"🏳️ <b>Teams:</b>       {len(teams)}\n"
        f"📍 <b>Status:</b>       {phase_str}"
        f"{cur_block}",
        parse_mode='HTML',
    )