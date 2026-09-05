import os
import sys
import asyncio
from aiohttp import web
from telebot.types import InlineKeyboardMarkup

# 🚨 PYDROID DNS SAFE SPOT 🚨
import dns.resolver
try:
    dns.resolver.default_resolver = dns.resolver.Resolver(configure=False)
    dns.resolver.default_resolver.nameservers = ['8.8.8.8', '8.8.4.4']
except Exception: pass

# ==========================================
# 🔥 THE MAGIC FIX 🔥
# अब हम यहाँ नया बॉट नहीं बनाएंगे! हम solo.py वाले बॉट को ही इस्तेमाल करेंगे।
# ==========================================
import solo
import team

# Auction Data Import (To check if auction is live)
try:
    from plugins.game.team import ACTIVE_MATCHES
except ImportError:
    ACTIVE_MATCHES = {}

# 🌐 FAKE PORT (WEB SERVER) - FOR PYDROID / RENDER
async def handle_web(request):
    return web.Response(text="Bot is running smoothly on Pydroid!")

async def start_web_server():
    app = web.Application()
    app.router.add_get('/', handle_web)
    runner = web.AppRunner(app)
    await runner.setup()
    port = int(os.environ.get("PORT", 8080))
    site = web.TCPSite(runner, '0.0.0.0', port)
    await site.start()

# ==========================================
# 🛑 AUCTION BLOCKER (INTERCEPTOR) 🛑
# ==========================================
# यह हैंडलर तभी चलेगा जब ऑक्शन लाइव हो और यूज़र /start या /botplay टाइप करे।
def is_auction_active(chat_id):
    m = ACTIVE_MATCHES.get(chat_id)
    if m and m.get("mode") == "auction" and not m.get("paused"):
        return True
    return False

@solo.bot.message_handler(func=lambda m: m.text and m.text.startswith(('/start', '/botplay')) and is_auction_active(m.chat.id))
async def auction_blocker_cmd(message):
    solo.run_safe_track(message)
    await solo.bot.reply_to(
        message, 
        f"{solo.pe('⚠️')} <b>Auction chal raha hai!</b>\n\nJab tak Auctioneer <code>/pauseauction</code> ya <code>/endauction</code> nahi karta, tab tak naye matches ya botplay shuru nahi kiye ja sakte.", 
        parse_mode='HTML'
    )

# ==========================================
# START COMMAND (SOLO + TEAM + AUCTION MENU ROUTER)
# ==========================================
# यहाँ हम solo.bot का इस्तेमाल कर रहे हैं!
@solo.bot.message_handler(commands=['start'])
async def start_cmd(message):
    solo.run_safe_track(message)

    # 1. DM बॉलिंग रन-अप चेक (Solo और Team दोनों के लिए)
    if message.text.startswith('/start bowl_'):
        try:
            chat_id = int(message.text.split('_')[1])
            
            # Check Solo Match
            game = solo.get_game(chat_id)
            if game and game.status == 'playing':
                bl = solo.get_bowler(game)
                if bl and bl.id == message.from_user.id:
                    bt = solo.get_batter(game)
                    await solo.send_bowling_dm(bl.id, chat_id, bt.first_name if bt else "Batter")
                    return await solo.bot.reply_to(message, f"{solo.pe('✅')} Click 'Start Run-up' to bowl!")
            
            # Check Team Match
            t_match = team.get_team_match(chat_id)
            if t_match and t_match.status == 'active':
                if t_match.current_bowler and t_match.current_bowler.id == message.from_user.id:
                    await team.send_team_bowling_dm(message.from_user.id, chat_id, t_match.striker.first_name if t_match.striker else "Batter")
                    return await solo.bot.reply_to(message, f"{solo.pe('✅')} Click 'Start Run-up' to bowl!")
        except Exception: pass

    # 2. Private Chat Menu (DM)
    if message.chat.type == 'private':
        if solo.is_banned(message.from_user.id): 
            return await solo.bot.reply_to(message, f"{solo.pe('🚫')} You are banned from playing for 5 minutes.", parse_mode='HTML')
        
        add_url = f"https://t.me/{solo.bot_username}?startgroup=true"
        rows = [
            [{"text": 'Add Bot to Group', "url": add_url, "style": "success"}],
            [{"text": 'Stars Cricket Playzone', "url": 'https://t.me/starscricketplayzone', "style": "primary"}],
            [{"text": 'Help & Guide', "callback_data": 'help_menu', "style": "primary"}]
        ]
        kbd = InlineKeyboardMarkup.de_json({"inline_keyboard": rows})
        text = f"{solo.pe('🏏')} <b>Welcome to Stars League Cricket Bot!</b>\n\nI am an advanced hand-cricket bot featuring Solo modes, Team Matches, Custom Over Limits, and huge Special Tours.\n\nTap the buttons below to begin or learn how to play!"
        await solo.send_media_with_fallback(message.chat.id, 'welcome.png', text, kbd)
        return

    # 3. Group Chat Checks (क्लैश रोकने के लिए)
    if message.chat.id in solo.tours:
        return await solo.bot.reply_to(message, f"{solo.pe('⚠️')} <b>A Tour is already running in this group!</b>\nEnd or pause it first to play normal matches.", parse_mode='HTML')
    if solo.has_game(message.chat.id): 
        return await solo.bot.reply_to(message, f"{solo.pe('⚠️')} A Solo game is already running! Use /cancel to end it first.")
    if team.get_team_match(message.chat.id):
        return await solo.bot.reply_to(message, f"{solo.pe('⚠️')} A Team match is already running! Use /match_end to end it first.")

    # 4. Group Chat Menu (Solo vs Team vs Auction)
    rows = [
        [{"text": '🏏 Solo Match', "callback_data": f"solo:{message.chat.id}", "style": "primary"},
         {"text": '👥 Team Match', "callback_data": f"team_init:{message.chat.id}", "style": "success"}],
        [{"text": '🔨 Auction Mode', "callback_data": "mode_auction", "style": "primary"}],
        [{"text": '❌ Cancel', "callback_data": f"cancel_req:{message.chat.id}", "style": "danger"}]
    ]
    kbd = InlineKeyboardMarkup.de_json({"inline_keyboard": rows})
    text = (f"{solo.pe('🏏')} <b>Stars League Cricket Bot</b>\n\n"
            f"• <b>Solo Match:</b> Free-for-all hand cricket.\n"
            f"• <b>Team Match:</b> 2 Teams, Captains, DRS & more!\n"
            f"• <b>Auction Mode:</b> Host an IPL style player bidding.\n\n"
            f"Select a mode below:")
    
    await solo.send_media_with_fallback(message.chat.id, 'welcome.png', text, kbd)

# 🔥 IMPORT MOVED HERE 🔥 (स्टार्ट कमांड के नीचे ताकि वो ब्लॉक न हो)
import group_manager

# ==========================================
# MAIN LOOP (LAUNCHER)
# ==========================================
async def main_loop():
    try:
        me = await solo.bot.get_me()
        solo.bot_username = me.username
        solo.BOT_ID = me.id
        print(f"✅ Stars League Bot successfully launched as @{solo.bot_username}")
    except Exception as e: 
        print(f"Bot info fetch failed: {e}")

    await solo.init_db()
    await solo.set_bot_commands()
    await start_web_server()

    print("⚡ Bot is now polling on Telegram... All systems GO! 🚀")
    while True:
        try:
            # यहाँ हम solo.py वाले असली बॉट को पोल (run) कर रहे हैं
            await solo.bot.polling(non_stop=True, request_timeout=90)
        except Exception as e:
            await asyncio.sleep(2)

if __name__ == "__main__":
    if os.name == 'nt':
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    asyncio.run(main_loop())