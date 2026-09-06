"""
/top  — Top 10 most expensive players sold in the current auction session.
"""
import solo
import core

def _extract_top_players(match: dict):
    aucteams = match.get("aucteams", {})
    all_players = []
    for team in aucteams.values():
        team_name = team.get("team_name", "Unknown")
        for pl in team.get("players", []):
            all_players.append({
                "name":    pl.get("player_name", "?"),
                "user_id": pl.get("player_id", ""),
                "team":    team_name,
                "price":   int(pl.get("price") or 0),
            })
    top10 = sorted(all_players, key=lambda x: x["price"], reverse=True)[:10]
    for i, pl in enumerate(top10):
        pl["rank"] = i + 1
    return top10, len(all_players)

@solo.bot.message_handler(commands=['top'])
async def top_cmd(message):
    solo.run_safe_track(message)
    if message.chat.type == 'private':
        return await solo.bot.reply_to(message, "🏆 <b>/top</b> only works in a group where an auction is running.", parse_mode='HTML')

    chat_id = message.chat.id
    match   = core.ACTIVE_MATCHES.get(chat_id)

    if not match or match.get("mode") != "auction":
        return await solo.bot.reply_to(message, "🏏 <b>No live auction in this group.</b>", parse_mode='HTML')

    top10, total_sold = _extract_top_players(match)

    if not top10:
        return await solo.bot.reply_to(message, "🏏 <b>No players have been sold yet!</b>\nStart bidding with <code>/auctionstart</code>.", parse_mode='HTML')

    medal_map = {1: "🥇", 2: "🥈", 3: "🥉"}
    lines = []
    for p in top10:
        rank    = p["rank"]
        medal   = medal_map.get(rank, f"✦ {rank}.")
        uid     = p.get("user_id", "")
        name    = p["name"]
        mention = f'<a href="tg://user?id={uid}">{name}</a>' if uid else f"<b>{name}</b>"
        lines.append(
            f"{medal} {mention}\n"
            f"   └ 💰 Price: <b>{p['price']:,} cr</b>\n"
            f"   └ 🏟 Team: {p['team']}"
        )

    caption = "🏆 <b>TOP 10 BUYS</b>\n\n" + "\n\n".join(lines) + f"\n\n💼 <b>Total Sold:</b> {total_sold} player(s)"
    await solo.bot.reply_to(message, caption, parse_mode='HTML')