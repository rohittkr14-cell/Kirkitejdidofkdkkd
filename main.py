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

import solo
import team
import core
import team_mgmt
import top
import group_manager

# 🔥 NEW: Dice Cricket module import kar liya! 🔥
import dice_cricket

# 🌐 FAKE PORT (WEB SERVER) - FOR PYDROID / RENDER
async def handle_web(request):
    return web.Response(text="Bot is running smoothly on Pydroid with Fake Port!")

async def start_web_server():
    app = web.Application()
    app.router.add_get('/', handle_web)
    runner = web.AppRunner(app)
    await runner.setup()
    port = int(os.environ.get("PORT", 8080))
    site = web.TCPSite(runner, '0.0.0.0', port)
    await site.start()

# ==========================================
# 🛑 UNIVERSAL MATCH BLOCKER (INTERCEPTOR) 🛑
# ==========================================
def get_active_game_name(chat_id):
    """Checks all modules to see if ANY mode is currently running."""
    if solo.has_game(chat_id): 
        return "Solo Match"
    if chat_id in solo.tours: 
        return "Tour Match"
    if team.get_team_match(chat_id): 
        return "Team Match"
    
    # 🔥 FIX: Dice Cricket ko bhi check karega! 🔥
    try:
        if chat_id in dice_cricket.dice_matches:
            return "Dice Cricket Match"
    except Exception:
        pass

    try:
        m = core.ACTIVE_MATCHES.get(chat_id)
        if m and m.get("mode") == "auction" and not m.get("paused"):
            return "Auction"
    except Exception:
        pass
    return None

def universal_check(chat_id):
    """Returns True if any game/auction is active."""
    return get_active_game_name(chat_id) is not None

# 🔴 MASTER OVERRIDE: Monkey-patch to make all files aware of all modes!
solo.is_other_game_active = universal_check
team.is_any_game_active = universal_check

# ==========================================
# START COMMAND (SOLO + TEAM + AUCTION MENU ROUTER)
# ==========================================
@solo.bot.message_handler(commands=['start'])
async def start_cmd(message):
    solo.run_safe_track(message)

    # 1. DM Bowling Run-up Check
    if message.text.startswith('/start bowl_'):
        try:
            chat_id = int(message.text.split('_')[1])
            
            game = solo.get_game(chat_id)
            if game and game.status == 'playing':
                bl = solo.get_bowler(game)
                if bl and bl.id == message.from_user.id:
                    bt = solo.get_batter(game)
                    await solo.send_bowling_dm(bl.id, chat_id, bt.first_name if bt else "Batter")
                    return await solo.bot.reply_to(message, f"{solo.pe('✅')} Click 'Start Run-up' to bowl!")
            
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

    # 3. Group Chat Checks (Unified Check!)
    # 🔥 VIP DICE GROUP CHECK 🔥
    if message.chat.id == dice_cricket.ALLOWED_DICE_GROUP_ID:
        rows = [[{"text": "✨ Stars Playzone", "url": dice_cricket.MAIN_PLAYZONE_LINK, "style": "primary"}]]
        kbd = InlineKeyboardMarkup.de_json({"inline_keyboard": rows})
        return await solo.bot.reply_to(message, "⚠️ <b>Exclusive Dice Arena!</b>\n\nOnly Dice Cricket is allowed in this group. To play Solo, Team, or Auction matches, please join our Main Playzone!", parse_mode='HTML', reply_markup=kbd)

    active = get_active_game_name(message.chat.id)
    if active:
        return await solo.bot.reply_to(message, f"{solo.pe('⚠️')} <b>A {active} is already running in this group!</b>\nEnd or pause it first to play other matches.", parse_mode='HTML')

    # 4. Group Chat Menu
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


import time

# ==========================================
# 🔴 BUTTON CLICK INTERCEPTOR (ANTI-SPAM & RACE CONDITION FIX) 🔴
# ==========================================
processing_clicks = {}

def is_menu_click_invalid(call):
    if call.data in ["mode_auction"] or call.data.startswith("solo:") or call.data.startswith("team_init:"):
        chat_id = call.message.chat.id
        
        # 🔥 VIP DICE GROUP CHECK 🔥
        if chat_id == dice_cricket.ALLOWED_DICE_GROUP_ID:
            return True
            
        # 1. Agar koi game pehle se active hai, toh block karo
        if universal_check(chat_id):
            return True
            
        # 2. Race Condition Fix: Ek baar me ek hi click process hoga (3 sec cooldown)
        now = time.time()
        last_click_time = processing_clicks.get(chat_id, 0)
        if now - last_click_time < 3:
            return True
            
        # 3. Agar safe hai, toh lock lagao aur normal handler ko chalne do
        processing_clicks[chat_id] = now
        return False
        
    return False

@solo.bot.callback_query_handler(func=is_menu_click_invalid)
async def menu_button_interceptor(call):
    chat_id = call.message.chat.id
    
    # 🔥 VIP DICE GROUP CHECK 🔥
    if chat_id == dice_cricket.ALLOWED_DICE_GROUP_ID:
        try: await solo.bot.answer_callback_query(call.id, "Only Dice Cricket is allowed here! Join Main Playzone to play this.", show_alert=True)
        except: pass
        return

    active = get_active_game_name(chat_id)
    if active:
        # Agar game start ho chuka hai, toh error do aur menu uda do
        try: await solo.bot.answer_callback_query(call.id, f"⚠️ A {active} is already running here!", show_alert=True)
        except: pass
        try: await solo.bot.delete_message(chat_id, call.message.message_id)
        except: pass
    else:
        # Agar kisi aur ne abhi just click kiya hai (Race condition)
        try: await solo.bot.answer_callback_query(call.id, "⚠️ Processing... please wait!", show_alert=True)
        except: pass

# Move interceptor to the highest priority (index 0) so it fires before solo.py / team.py handlers!
try:
    interceptor = solo.bot.callback_query_handlers.pop()
    solo.bot.callback_query_handlers.insert(0, interceptor)
except Exception: 
    pass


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
            await solo.bot.polling(non_stop=True, request_timeout=90)
        except Exception as e:
            await asyncio.sleep(2)

if __name__ == "__main__":
    if os.name == 'nt':
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    asyncio.run(main_loop())