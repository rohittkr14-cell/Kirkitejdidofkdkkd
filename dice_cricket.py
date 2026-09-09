import asyncio
import html
import time
import random
import secrets
from telebot.async_telebot import AsyncTeleBot
from telebot.types import InlineKeyboardMarkup, InlineKeyboardButton

# solo.py se zaroori functions import kar rahe hain
import solo
from solo import bot, db, pe, add_coins, deduct_coins, get_user_balance, run_safe_track

# ==========================================
# ⚙️ DICE CRICKET CONFIGURATION (VIP GROUP)
# ==========================================
ALLOWED_DICE_GROUP_ID = -1003568355190  # <-- Ise apne VIP Group ki ID se badal dena
DICE_GROUP_LINK = "https://t.me/+nihN2OcSefdiYmU9"  # <-- VIP Group ka Link

# 🔥 SUPPORTIVE BOTS CONFIGURATION 🔥
# Yahan apne 2-3 extra bots ke API Tokens daal do
SUPPORT_TOKENS = [
    "8913252498:AAFOwAfyAbvfIWtD_Wgks41PFD68D48p0k8",
    "8418635350:AAGL7tRq3f2gqxP5GHi8gQUIyjKDDc2DYp0",
    "8648102532:AAEGoW_HMVeDIfAzHQJjCQPyr5ltJo4DVbE"
]
# Create bot instances for supportive bots (jo valid tokens hain)
support_bots = [AsyncTeleBot(token) for token in SUPPORT_TOKENS if len(token) > 10]

def get_roller_bot():
    """Returns a random supportive bot, or main bot if none exist"""
    if support_bots:
        return secrets.choice(support_bots)
    return bot

dice_matches = {}

class DiceMatch:
    def __init__(self, chat_id, host_id, host_name, amount):
        self.chat_id = chat_id
        self.host_id = host_id
        self.host_name = host_name
        self.amount = amount
        self.win_condition = 3 # Default 3, updated via button
        self.status = 'mode_select'  # mode_select, lobby, playing, finished
        
        self.opponent_id = None
        self.opponent_name = None
        
        self.host_wins = 0
        self.opp_wins = 0
        self.round_num = 1
        
        self.current_turn = None # 'host' or 'opp'
        self.host_roll = None
        self.opp_roll = None
        self.first_roller = 'host'
        
        self.lobby_msg_id = None
        self.turn_msg_id = None
        self.locked = False
        
        # AFK Tracking
        self.afk_task = None
        self.warnings = {} # {user_id: warnings_count}

# ==========================================
# 1. CREATE LOBBY & MODE SELECTION
# ==========================================
@bot.message_handler(commands=['dicecricket', 'dc'])
async def cmd_dicecricket(message):
    run_safe_track(message)
    chat_id = message.chat.id
    host_id = message.from_user.id
    host_name = message.from_user.first_name

    if chat_id != ALLOWED_DICE_GROUP_ID:
        rows = [[{"text": "🎲 Join VIP Dice Group", "url": DICE_GROUP_LINK, "style": "primary"}]]
        kbd = InlineKeyboardMarkup.de_json({"inline_keyboard": rows})
        return await bot.reply_to(message, "⚠️ <b>Exclusive VIP Game!</b>\n\nThis 1v1 Dice game can ONLY be played in our Special Dice Group.\nClick below to join and play!", parse_mode='HTML', reply_markup=kbd)

    if chat_id in dice_matches:
        return await bot.reply_to(message, "⚠️ A Dice match is already running in this group! Wait for it to finish.")

    parts = message.text.split()
    if len(parts) < 2 or not parts[1].isdigit():
        return await bot.reply_to(message, "⚠️ <b>Usage:</b> <code>/dc &lt;amount&gt;</code>\nExample: <code>/dc 100</code>", parse_mode='HTML')

    amount = int(parts[1])
    if amount < 10:
        return await bot.reply_to(message, "⚠️ Minimum bet amount is <b>10 Coins</b>.", parse_mode='HTML')

    bal, _, _ = await get_user_balance(host_id)
    if bal < amount:
        return await bot.reply_to(message, f"❌ You don't have enough coins! Balance: {bal}", parse_mode='HTML')

    await deduct_coins(host_id, amount)
    match = DiceMatch(chat_id, host_id, host_name, amount)
    dice_matches[chat_id] = match

    text = f"⚙️ <b>DICE SETUP</b>\n<a href='tg://user?id={host_id}'>{html.escape(host_name)}</a>, select the winning condition for your <b>{amount} Coins</b> match:"
    
    rows = [
        [{"text": "🥇 First 1 Win", "callback_data": f"dmode:1:{chat_id}", "style": "primary"}],
        [{"text": "🥈 First 2 Wins", "callback_data": f"dmode:2:{chat_id}", "style": "primary"}],
        [{"text": "🥉 First 3 Wins", "callback_data": f"dmode:3:{chat_id}", "style": "primary"}],
        [{"text": "❌ Cancel", "callback_data": f"dice:cancel:{chat_id}", "style": "danger"}]
    ]
    kbd = InlineKeyboardMarkup.de_json({"inline_keyboard": rows})
    msg = await bot.send_message(chat_id, text, parse_mode='HTML', reply_markup=kbd)
    match.lobby_msg_id = msg.message_id

@bot.callback_query_handler(func=lambda call: call.data.startswith("dmode:"))
async def cb_dice_mode(call):
    _, mode, chat_id_str = call.data.split(":")
    chat_id = int(chat_id_str)
    match = dice_matches.get(chat_id)
    
    if not match or match.status != 'mode_select':
        try: await bot.answer_callback_query(call.id, "Menu expired!", show_alert=True)
        except: pass
        return
        
    if call.from_user.id != match.host_id:
        try: await bot.answer_callback_query(call.id, "Only the Host can select the mode!", show_alert=True)
        except: pass
        return
        
    match.win_condition = int(mode)
    match.status = 'lobby'
    
    winnings = int(match.amount * 1.88)
    text = f"🎲 <b>DICE CRICKET LOBBY</b> 🎲\n━━━━━━━━━━━━━━━\n\n"
    text += f"👑 <b>Host:</b> <a href='tg://user?id={match.host_id}'>{html.escape(match.host_name)}</a>\n"
    text += f"💰 <b>Bet Amount:</b> <code>{match.amount} Coins</code>\n"
    text += f"🏆 <b>Prize:</b> <code>{winnings} Coins</code> (1.88x)\n"
    text += f"🎯 <b>Format:</b> First to win <b>{match.win_condition} Round(s)</b>\n\n"
    text += f"<i>Accept the challenge below!</i>"

    rows = [
        [{"text": "🤖 Play Against Bot", "callback_data": f"dice:bot:{chat_id}", "style": "primary"}],
        [{"text": "👥 Accept Game (1v1)", "callback_data": f"dice:accept:{chat_id}", "style": "success"}],
        [{"text": "❌ Cancel Match", "callback_data": f"dice:cancel:{chat_id}", "style": "danger"}]
    ]
    kbd = InlineKeyboardMarkup.de_json({"inline_keyboard": rows})
    
    try: await bot.answer_callback_query(call.id)
    except: pass
    try: await bot.edit_message_text(text, chat_id, match.lobby_msg_id, parse_mode='HTML', reply_markup=kbd)
    except: pass

# ==========================================
# 2. LOBBY ACTIONS & RACE CONDITION FIX
# ==========================================
@bot.callback_query_handler(func=lambda call: call.data.startswith("dice:"))
async def cb_dice_lobby(call):
    _, action, chat_id_str = call.data.split(":")
    chat_id = int(chat_id_str)
    user_id = call.from_user.id
    user_name = call.from_user.first_name

    match = dice_matches.get(chat_id)
    if not match or match.status not in ['mode_select', 'lobby']:
        try: await bot.answer_callback_query(call.id, "Game already ended or played!", show_alert=True)
        except: pass
        return

    if match.locked:
        try: await bot.answer_callback_query(call.id, "⚠️ Action already processed!", show_alert=True)
        except: pass
        return

    if action == "cancel":
        if user_id != match.host_id:
            try: await bot.answer_callback_query(call.id, "Only the Host can cancel!", show_alert=True)
            except: pass
            return
            
        match.locked = True
        await add_coins(match.host_id, match.amount, "Dice Refund")
        del dice_matches[chat_id]
        try: await bot.answer_callback_query(call.id, "Match Cancelled and Refunded!")
        except: pass
        try: await bot.edit_message_text("❌ <b>Dice Match Cancelled by Host.</b>", chat_id, call.message.message_id, parse_mode='HTML')
        except: pass
        return

    if action == "bot":
        if user_id != match.host_id:
            try: await bot.answer_callback_query(call.id, "Only the Host can start match against Bot!", show_alert=True)
            except: pass
            return
            
        match.locked = True
        match.opponent_id = "BOT"
        match.opponent_name = "Bot"
        match.status = 'playing'
        
        try: await bot.answer_callback_query(call.id, "Starting Match against Bot!")
        except: pass
        try: await bot.delete_message(chat_id, call.message.message_id)
        except: pass
        
        await bot.send_message(chat_id, f"⚔️ <b>MATCH STARTED!</b>\n<a href='tg://user?id={match.host_id}'>{html.escape(match.host_name)}</a> <b>VS</b> 🤖 <b>Bot</b>", parse_mode='HTML')
        await play_dice_turn(chat_id)

    if action == "accept":
        if user_id == match.host_id:
            try: await bot.answer_callback_query(call.id, "You cannot play against yourself!", show_alert=True)
            except: pass
            return
            
        match.locked = True
        bal, _, _ = await get_user_balance(user_id)
        if bal < match.amount:
            match.locked = False 
            try: await bot.answer_callback_query(call.id, f"Not enough coins! You need {match.amount}.", show_alert=True)
            except: pass
            return
            
        await deduct_coins(user_id, match.amount)
        match.opponent_id = user_id
        match.opponent_name = user_name
        match.status = 'playing'
        
        try: await bot.answer_callback_query(call.id, "Match Accepted! Let's Go!")
        except: pass
        try: await bot.delete_message(chat_id, call.message.message_id)
        except: pass
        
        await bot.send_message(chat_id, f"⚔️ <b>MATCH STARTED!</b>\n<a href='tg://user?id={match.host_id}'>{html.escape(match.host_name)}</a> <b>VS</b> <a href='tg://user?id={match.opponent_id}'>{html.escape(match.opponent_name)}</a>", parse_mode='HTML')
        await play_dice_turn(chat_id)

# ==========================================
# 3. FAST UI ROLLING & AFK SYSTEM
# ==========================================
async def handle_afk_timeout(chat_id, target_id):
    match = dice_matches.get(chat_id)
    if not match or match.status != 'playing': return
    
    warnings = match.warnings.get(target_id, 0)
    target_name = match.host_name if target_id == match.host_id else match.opponent_name
    
    if warnings == 0:
        match.warnings[target_id] = 1
        await deduct_coins(target_id, 150)
        try: await bot.send_message(chat_id, f"⚠️ <b>AFK WARNING!</b>\n<a href='tg://user?id={target_id}'>{html.escape(target_name)}</a> failed to roll in 100 seconds!\n📉 <b>Penalty: -150 Coins</b>.\n<i>Roll the dice in the next 100s or get eliminated!</i>", parse_mode='HTML')
        except: pass
        start_dice_afk(chat_id, target_id) # Restart timer
    else:
        await deduct_coins(target_id, 75)
        try: await bot.send_message(chat_id, f"🚫 <b>ELIMINATED!</b>\n<a href='tg://user?id={target_id}'>{html.escape(target_name)}</a> failed again and is kicked!\n📉 <b>Penalty: -75 Coins</b>.", parse_mode='HTML')
        except: pass
        
        # Give win to the other player
        if target_id == match.host_id: match.opp_wins = match.win_condition
        else: match.host_wins = match.win_condition
        
        # Dead the old button
        if match.turn_msg_id:
            try: await bot.edit_message_reply_markup(chat_id, match.turn_msg_id, reply_markup=None)
            except: pass
            
        await end_dice_match(chat_id)

def start_dice_afk(chat_id, user_id):
    match = dice_matches.get(chat_id)
    if not match: return
    if match.afk_task: match.afk_task.cancel()
    
    async def _afk_timer():
        try:
            await asyncio.sleep(100)
            await handle_afk_timeout(chat_id, user_id)
        except asyncio.CancelledError:
            pass
    match.afk_task = asyncio.create_task(_afk_timer())

async def play_dice_turn(chat_id):
    match = dice_matches.get(chat_id)
    if not match or match.status != 'playing': return

    if match.host_wins >= match.win_condition or match.opp_wins >= match.win_condition:
        return await end_dice_match(chat_id)

    if match.host_roll is not None and match.opp_roll is not None:
        match.host_roll = None
        match.opp_roll = None
        match.round_num += 1
        match.first_roller = 'opp' if match.first_roller == 'host' else 'host'

    if match.host_roll is None and match.opp_roll is None:
        match.current_turn = match.first_roller
    elif match.host_roll is not None:
        match.current_turn = 'opp'
    elif match.opp_roll is not None:
        match.current_turn = 'host'

    # 🔥 BOT'S TURN (Fast Detection via Supportive Bots) 🔥
    if match.current_turn == 'opp' and match.opponent_id == "BOT":
        await bot.send_chat_action(chat_id, 'choose_sticker')
        await asyncio.sleep(1.0)
        
        # Supportive Bot rolls for the opponent
        roller_bot = get_roller_bot()
        bot_msg = await roller_bot.send_dice(chat_id, emoji='🎲')
        match.opp_roll = bot_msg.dice.value
        await asyncio.sleep(3.5) 
        
        if match.host_roll is None:
            match.current_turn = 'host'
            await trigger_user_roll(chat_id, match.host_id, match.host_name)
        else:
            await resolve_dice_round(chat_id)
        return

    # 🔥 USER'S TURN 🔥
    target_id = match.host_id if match.current_turn == 'host' else match.opponent_id
    target_name = match.host_name if match.current_turn == 'host' else match.opponent_name
    await trigger_user_roll(chat_id, target_id, target_name)

async def trigger_user_roll(chat_id, target_id, target_name):
    match = dice_matches[chat_id]
    rows = [[{"text": "🎲 Send Dice", "callback_data": f"droll:{chat_id}:{target_id}", "style": "success"}]]
    kbd = InlineKeyboardMarkup.de_json({"inline_keyboard": rows})
    
    msg = await bot.send_message(chat_id, f"🔥 <b>Round {match.round_num}</b>\n\n👉 <a href='tg://user?id={target_id}'>{html.escape(target_name)}</a>, click the button below to send your dice!", parse_mode='HTML', reply_markup=kbd)
    match.turn_msg_id = msg.message_id
    start_dice_afk(chat_id, target_id)

@bot.callback_query_handler(func=lambda call: call.data.startswith("droll:"))
async def cb_dice_roll(call):
    _, chat_id_str, target_id_str = call.data.split(":")
    chat_id, target_id = int(chat_id_str), int(target_id_str)
    
    match = dice_matches.get(chat_id)
    if not match or match.status != 'playing':
        try: await bot.answer_callback_query(call.id, "Game already ended or played!", show_alert=True)
        except: pass
        return
        
    if call.from_user.id != target_id:
        try: await bot.answer_callback_query(call.id, "This button is not for you!", show_alert=True)
        except: pass
        return
        
    if (match.current_turn == 'host' and target_id != match.host_id) or (match.current_turn == 'opp' and target_id != match.opponent_id):
        try: await bot.answer_callback_query(call.id, "Action already played!", show_alert=True)
        except: pass
        return

    # DEAD BUTTON ACTION
    match.current_turn = None # Stop double clicks
    if match.afk_task: match.afk_task.cancel()
    
    try: await bot.answer_callback_query(call.id, "Dice sent!")
    except: pass
    
    # Remove the button so it can't be clicked again
    try: await bot.edit_message_reply_markup(chat_id, call.message.message_id, reply_markup=None)
    except: pass
    
    # 🔥 SUPPORTIVE BOT ACTION (Fast Detection on User's Behalf) 🔥
    roller_bot = get_roller_bot()
    bot_msg = await roller_bot.send_dice(chat_id, emoji='🎲')
    val = bot_msg.dice.value
    await asyncio.sleep(3.5) # Wait for UI animation
    
    if target_id == match.host_id:
        match.host_roll = val
        if match.opp_roll is None: await play_dice_turn(chat_id)
        else: await resolve_dice_round(chat_id)
    else:
        match.opp_roll = val
        if match.host_roll is None: await play_dice_turn(chat_id)
        else: await resolve_dice_round(chat_id)

async def resolve_dice_round(chat_id):
    match = dice_matches[chat_id]
    h_roll = match.host_roll
    o_roll = match.opp_roll
    
    text = f"📊 <b>ROUND {match.round_num} RESULTS</b>\n━━━━━━━━━━━━━━━\n"
    text += f"👤 {html.escape(match.host_name)}: <b>{h_roll}</b>\n"
    
    if match.opponent_id == "BOT":
        text += f"🤖 Bot: <b>{o_roll}</b>\n\n"
    else:
        text += f"👤 {html.escape(match.opponent_name)}: <b>{o_roll}</b>\n\n"
    
    if h_roll > o_roll:
        match.host_wins += 1
        text += f"🎉 <b><a href='tg://user?id={match.host_id}'>{html.escape(match.host_name)}</a> won this round!</b>"
    elif o_roll > h_roll:
        match.opp_wins += 1
        win_name = "Bot" if match.opponent_id == "BOT" else match.opponent_name
        win_id = match.host_id if match.opponent_id == "BOT" else match.opponent_id
        text += f"🎉 <b><a href='tg://user?id={win_id}'>{html.escape(win_name)}</a> won this round!</b>"
    else:
        text += f"🤝 <b>It's a TIE! No points awarded. Let's roll again.</b>"
        
    text += f"\n\n🏆 <b>SCORE:</b> {html.escape(match.host_name)} <code>[{match.host_wins} - {match.opp_wins}]</code> {html.escape(match.opponent_name)}"
    
    await bot.send_message(chat_id, text, parse_mode='HTML')
    await asyncio.sleep(1.5)
    await play_dice_turn(chat_id)

# ==========================================
# 4. END MATCH, PAYOUT & RESTART
# ==========================================
async def end_dice_match(chat_id):
    match = dice_matches[chat_id]
    match.status = 'finished'
    if match.afk_task: match.afk_task.cancel()
    
    if match.host_wins >= match.win_condition:
        winner_id = match.host_id
        winner_name = match.host_name
        loser_name = match.opponent_name
    else:
        winner_id = match.opponent_id
        winner_name = match.opponent_name
        loser_name = match.host_name
        
    winnings = int(match.amount * 1.88)
    
    if winner_id != "BOT":
        await add_coins(winner_id, winnings, "Won Dice Match")
        
    text = f"🏆 <b>DICE CRICKET MATCH FINISHED!</b> 🏆\n━━━━━━━━━━━━━━━\n\n"
    
    if winner_id == "BOT":
        text += f"🥇 <b>Winner:</b> 🤖 Bot\n"
    else:
        text += f"🥇 <b>Winner:</b> <a href='tg://user?id={winner_id}'>{html.escape(winner_name)}</a>\n"
        
    text += f"🥈 <b>Runner-up:</b> {html.escape(loser_name)}\n\n"
    text += f"📊 <b>Final Score:</b>\n"
    text += f"👤 {html.escape(match.host_name)}: <b>{match.host_wins} Wins</b>\n"
    
    if match.opponent_id == "BOT":
        text += f"🤖 Bot: <b>{match.opp_wins} Wins</b>\n\n"
    else:
        text += f"👤 {html.escape(match.opponent_name)}: <b>{match.opp_wins} Wins</b>\n\n"
    
    if winner_id != "BOT":
        text += f"💰 <b>Prize:</b> <code>{winnings} Coins</code> added to the winner's wallet! 🎉"
    else:
        text += f"🤖 The Bot takes the prize! Better luck next time."
        
    # 🔥 RESTART & PLAYZONE BUTTONS 🔥
    rows = [
        [{"text": f"🔄 Restart Match ({match.amount} Coins)", "callback_data": f"drestart:{match.amount}:{chat_id}", "style": "success"}],
        [{"text": "✨ Stars Playzone", "url": DICE_GROUP_LINK, "style": "primary"}]
    ]
    kbd = InlineKeyboardMarkup.de_json({"inline_keyboard": rows})
        
    await bot.send_message(chat_id, text, parse_mode='HTML', reply_markup=kbd)
    del dice_matches[chat_id]

@bot.callback_query_handler(func=lambda call: call.data.startswith("drestart:"))
async def cb_dice_restart(call):
    _, amount_str, chat_id_str = call.data.split(":")
    chat_id = int(chat_id_str)
    amount = int(amount_str)
    
    if chat_id in dice_matches:
        try: await bot.answer_callback_query(call.id, "A match is already setting up or running here!", show_alert=True)
        except: pass
        return
        
    class FakeMessage:
        def __init__(self, c_id, uid, u_name, text):
            self.chat = type('obj', (object,), {'id': c_id})
            self.from_user = type('obj', (object,), {'id': uid, 'first_name': u_name, 'username': ''})
            self.text = text
            
    fake_msg = FakeMessage(chat_id, call.from_user.id, call.from_user.first_name, f"/dc {amount}")
    
    try: await bot.answer_callback_query(call.id, "Setting up new match...")
    except: pass
    
    await cmd_dicecricket(fake_msg)