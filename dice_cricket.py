import asyncio
import html
import time
import random
import secrets
from telebot.types import InlineKeyboardMarkup, InlineKeyboardButton

# solo.py se zaroori functions import kar rahe hain
import solo
from solo import bot, db, pe, add_coins, deduct_coins, get_user_balance, run_safe_track

# ==========================================
# ⚙️ DICE CRICKET CONFIGURATION (SPECIAL GROUP)
# ==========================================
# 🔥 Yahan apne us special group ki ID aur Link daal do jahan game khelna allowed hai 🔥
ALLOWED_DICE_GROUP_ID = -1003568355190  # <-- Ise apne Group ki ID se badal dena (Minus sign '-' zaroori hai)
DICE_GROUP_LINK = "https://t.me/+IeFONiQcSMFhYzll"  # <-- Ise apne Group ke private/public link se badal dena

# Active matches track karne ke liye
dice_matches = {}

class DiceMatch:
    def __init__(self, chat_id, host_id, host_name, amount):
        self.chat_id = chat_id
        self.host_id = host_id
        self.host_name = host_name
        self.amount = amount
        self.status = 'lobby'  # lobby, playing, finished
        self.opponent_id = None
        self.opponent_name = None
        
        self.host_wins = 0
        self.opp_wins = 0
        self.round_num = 1
        
        self.current_turn = None
        self.host_roll = None
        self.opp_roll = None
        self.first_roller = 'host'
        
        self.lobby_msg_id = None
        self.locked = False  # Race condition rokne ke liye

# ==========================================
# 1. COMMAND TO CREATE LOBBY (/dicecricket)
# ==========================================
@bot.message_handler(commands=['dicecricket', 'dc'])
async def cmd_dicecricket(message):
    solo.run_safe_track(message)
    chat_id = message.chat.id
    host_id = message.from_user.id
    host_name = message.from_user.first_name

    # 🔥 GROUP RESTRICTION LOGIC: Agar dusre group me chalaya toh ye message aayega 🔥
    if chat_id != ALLOWED_DICE_GROUP_ID:
        rows = [[{"text": "🎲 Join Special Dice Group", "url": DICE_GROUP_LINK, "style": "primary"}]]
        kbd = InlineKeyboardMarkup.de_json({"inline_keyboard": rows})
        return await bot.reply_to(message, "⚠️ <b>Exclusive VIP Game!</b>\n\nThis 1v1 Dice Cricket game can ONLY be played in our Special Dice Group.\nClick the button below to join the arena and play!", parse_mode='HTML', reply_markup=kbd)

    if chat_id in dice_matches:
        return await bot.reply_to(message, "⚠️ A Dice Cricket match is already running in this group!")

    parts = message.text.split()
    if len(parts) < 2 or not parts[1].isdigit():
        return await bot.reply_to(message, "⚠️ <b>Usage:</b> <code>/dc &lt;amount&gt;</code>\nExample: <code>/dc 100</code>", parse_mode='HTML')

    amount = int(parts[1])
    if amount < 10:
        return await bot.reply_to(message, "⚠️ Minimum bet amount is <b>10 Coins</b>.", parse_mode='HTML')

    # Balance check and deduct for Host
    bal, _, _ = await get_user_balance(host_id)
    if bal < amount:
        return await bot.reply_to(message, f"❌ You don't have enough coins! Balance: {bal}", parse_mode='HTML')

    await deduct_coins(host_id, amount)

    match = DiceMatch(chat_id, host_id, host_name, amount)
    dice_matches[chat_id] = match

    winnings = int(amount * 1.88)
    text = f"🎲 <b>DICE CRICKET CHALLENGE</b> 🎲\n━━━━━━━━━━━━━━━\n\n"
    text += f"👑 <b>Host:</b> <a href='tg://user?id={host_id}'>{html.escape(host_name)}</a>\n"
    text += f"💰 <b>Bet Amount:</b> <code>{amount} Coins</code>\n"
    text += f"🏆 <b>Winning Prize:</b> <code>{winnings} Coins</code> (1.88x)\n\n"
    text += f"<i>Rule: Best of 3 Wins! First to win 3 rounds takes the prize!</i>"

    rows = [
        [{"text": "🤖 Play Against Bot", "callback_data": f"dice:bot:{chat_id}", "style": "primary"}],
        [{"text": "👥 Accept Game (1v1)", "callback_data": f"dice:accept:{chat_id}", "style": "success"}],
        [{"text": "❌ Cancel Match", "callback_data": f"dice:cancel:{chat_id}", "style": "danger"}]
    ]
    kbd = InlineKeyboardMarkup.de_json({"inline_keyboard": rows})
    
    msg = await bot.send_message(chat_id, text, parse_mode='HTML', reply_markup=kbd)
    match.lobby_msg_id = msg.message_id

# ==========================================
# 2. BUTTON CLICKS & RACE CONDITION FIX
# ==========================================
@bot.callback_query_handler(func=lambda call: call.data.startswith("dice:"))
async def cb_dice_lobby(call):
    _, action, chat_id_str = call.data.split(":")
    chat_id = int(chat_id_str)
    user_id = call.from_user.id
    user_name = call.from_user.first_name

    match = dice_matches.get(chat_id)
    if not match or match.status != 'lobby':
        try: await bot.answer_callback_query(call.id, "Lobby expired or match already started!", show_alert=True)
        except: pass
        return

    # 🔥 RACE CONDITION FIX: Ek click lete hi lock kar do
    if match.locked:
        try: await bot.answer_callback_query(call.id, "⚠️ Action already initiated! Too late.", show_alert=True)
        except: pass
        return

    if action == "cancel":
        if user_id != match.host_id:
            try: await bot.answer_callback_query(call.id, "Only the Host can cancel!", show_alert=True)
            except: pass
            return
            
        match.locked = True
        await add_coins(match.host_id, match.amount, "Dice Cricket Refund")
        del dice_matches[chat_id]
        try: await bot.answer_callback_query(call.id, "Match Cancelled and Coins Refunded!")
        except: pass
        try: await bot.edit_message_text("❌ <b>Dice Cricket Match Cancelled by Host.</b>", chat_id, call.message.message_id, parse_mode='HTML')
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
            
        match.locked = True # Lock takia aur koi accept na kar paye
        
        bal, _, _ = await get_user_balance(user_id)
        if bal < match.amount:
            match.locked = False # Unlock kar do takia koi aur try kar sake
            try: await bot.answer_callback_query(call.id, f"Not enough coins! You need {match.amount} coins.", show_alert=True)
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
# 3. GAMEPLAY & ROUND LOGIC
# ==========================================
async def play_dice_turn(chat_id):
    match = dice_matches.get(chat_id)
    if not match or match.status != 'playing': return

    if match.host_wins == 3 or match.opp_wins == 3:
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

    # 🔥 BOT'S TURN LOGIC
    if match.current_turn == 'opp' and match.opponent_id == "BOT":
        await bot.send_chat_action(chat_id, 'choose_sticker')
        await asyncio.sleep(1.5)
        bot_msg = await bot.send_dice(chat_id, emoji='🎲')
        match.opp_roll = bot_msg.dice.value
        await asyncio.sleep(3.5) # Wait for animation
        
        if match.host_roll is None:
            match.current_turn = 'host'
            await bot.send_message(chat_id, f"🤖 Bot rolled a <b>{match.opp_roll}</b>!\n\n👉 <a href='tg://user?id={match.host_id}'>{html.escape(match.host_name)}</a>, your turn! Send a 🎲.", parse_mode='HTML')
        else:
            await resolve_dice_round(chat_id)
        return

    # 👤 USER'S TURN LOGIC
    target_id = match.host_id if match.current_turn == 'host' else match.opponent_id
    target_name = match.host_name if match.current_turn == 'host' else match.opponent_name
    
    await bot.send_message(chat_id, f"🔥 <b>Round {match.round_num}</b>\n\n👉 <a href='tg://user?id={target_id}'>{html.escape(target_name)}</a>, it's your turn to roll!\nSend the 🎲 emoji in the chat.", parse_mode='HTML')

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
    await asyncio.sleep(2)
    await play_dice_turn(chat_id)

@bot.message_handler(content_types=['dice'])
async def handle_user_dice(message):
    if message.dice.emoji != '🎲': 
        return
        
    chat_id = message.chat.id
    if chat_id not in dice_matches: 
        return
        
    match = dice_matches[chat_id]
    if match.status != 'playing': 
        return
        
    user_id = message.from_user.id
    
    if match.current_turn == 'host' and user_id == match.host_id:
        match.host_roll = message.dice.value
        match.current_turn = None # Stop double rolls
        await asyncio.sleep(3.5) # Wait for Telegram animation
        
        if match.opp_roll is None:
            await play_next_turn(chat_id)
        else:
            await resolve_dice_round(chat_id)
            
    elif match.current_turn == 'opp' and user_id == match.opponent_id:
        match.opp_roll = message.dice.value
        match.current_turn = None
        await asyncio.sleep(3.5)
        
        if match.host_roll is None:
            await play_next_turn(chat_id)
        else:
            await resolve_dice_round(chat_id)

async def play_next_turn(chat_id):
    await play_dice_turn(chat_id)

# ==========================================
# 4. END MATCH & PAYOUT
# ==========================================
async def end_dice_match(chat_id):
    match = dice_matches[chat_id]
    match.status = 'finished'
    
    if match.host_wins == 3:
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
        
    await bot.send_message(chat_id, text, parse_mode='HTML')
    del dice_matches[chat_id]