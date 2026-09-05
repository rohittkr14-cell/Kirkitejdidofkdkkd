"""
/top  — Top 10 most expensive players sold in the current auction session.
"""
import html
from telebot.types import Message
from core import ACTIVE_MATCHES
from solo import bot


def _extract_top_players(match: dict):
    aucteams = match.get("aucteams", {})
    all_players = []
    for team in aucteams.values():
        team_name = team.get("team_name", "Unknown")
        for pl in team.get("players", []):
            all_players.append({
                "name":    pl.get("player_name", "?"),
                "user_id": pl.get("user_id", ""),
                "team":    team_name,
                "price":   int(pl.get("price") or 0),
            })
    top10 = sorted(all_players, key=lambda x: x["price"], reverse=True)[:10]
    for i, pl in enumerate(top10):
        pl["rank"] = i + 1
    return top10, len(all_players)


@bot.message_handler(commands=['top'], func=lambda m: m.chat.type != 'private')
async def top_cmd(message: Message):
    chat_id = message.chat.id
    match   = ACTIVE_MATCHES.get(chat_id)

    if not match or match.get("mode") != "auction":
        return await bot.reply_to(
            message,
            "🏏 <b>No live auction in this group.</b>",
            parse_mode='HTML',
        )

    top10, total_sold = _extract_top_players(match)

    if not top10:
        return await bot.reply_to(
            message,
            "🏏 <b>No players have been sold yet!</b>\n"
            "Start bidding with <code>/auctionstart</code>.",
            parse_mode='HTML',
        )

    medal_map = {1: "🥇", 2: "🥈", 3: "🥉"}
    lines = []
    for p in top10:
        rank    = p["rank"]
        medal   = medal_map.get(rank, f"✦ {rank}.")
        uid     = p.get("user_id", "")
        name    = html.escape(p["name"])
        mention = f'<a href="tg://user?id={uid}">{name}</a>' if uid else f"<b>{name}</b>"
        lines.append(
            f"{medal} {mention}\n"
            f"   └ 💰 Price: <b>{p['price']:,} cr</b>\n"
            f"   └ 🏟 Team: {html.escape(p['team'])}"
        )

    caption = (
        "🏆 <b>TOP 10 BUYS</b>\n\n"
        + "\n\n".join(lines) +
        f"\n\n💼 <b>Total Sold:</b> {total_sold} player(s)"
    )

    await bot.send_message(chat_id, caption, parse_mode='HTML')


@bot.message_handler(commands=['top'], func=lambda m: m.chat.type == 'private')
async def top_dm_redirect(message: Message):
    await bot.reply_to(
        message,
        "🏆 <b>/top</b> only works in a group where an auction is running.",
        parse_mode='HTML',
    )