import asyncio
import html
import time
import secrets
from telebot.async_telebot import AsyncTeleBot
from telebot.types import InlineKeyboardMarkup, InlineKeyboardButton

# solo.py से zaroori functions import kar rahe hain
import solo
from solo import bot, db, pe, add_coins, deduct_coins, get_user_balance, run_safe_track

# ==========================================
# ⚙️ DICE CRICKET CONFIGURATION (VIP GROUP)
# ==========================================
ALLOWED_DICE_GROUP_ID = -1003568355190   # <-- Apne VIP Group ki ID
DICE_GROUP_LINK = "https://t.me/+nihN2OcSefdiYmU9"  # <-- VIP Group ka Link
MAIN_PLAYZONE_LINK = "https://t.me/+oH7fUThgRhNiOTRl" # <-- Normal Cricket Group ka link

# 🔥 SUPPORTIVE BOTS CONFIGURATION 🔥
SUPPORT_TOKENS = [
    "8913252498:AAFOwAfyAbvfIWtD_Wgks41PFD68D48p0k8",
    "8418635350:AAGL7tRq3f2gqxP5GHi8gQUIyjKDDc2DYp0",
    "8985750095:AAGGP2rGZAIds2t8BsQ_WLfvlVDw3L5Ph1s"
]
support_bots = [AsyncTeleBot(token) for token in SUPPORT_TOKENS if len(token) > 10]

def get_roller_bot():
    if support_bots:
        return secrets.choice(support_bots)
    return bot

# Dictionary mapping match_id -> DiceMatch (For UNLIMITED concurrent matches)
dice_matches = {}

class DiceMatch:
    def __init__(self, match_id, chat_id, host_id, host_name, amount):
        self.match_id = match_id
        self.chat_id = chat_id
        self.host_id = host_id
        self.host_name = host_name
        self.amount = amount
        self.win_condition = 3 
        self.status = 'mode_select'
        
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
        self.turn_msg_id = None
        self.locked = False
        
        self.afk_task = None
        self.warnings = {}

# ==========================================
# 1. ADMIN CANCEL COMMAND (/dice_cancel)
# ==========================================
@bot.message_handler(commands=['dice_cancel'])
async def cmd_dice_cancel(message):
    run_safe_track(message)
    chat_id = message.chat.id
    uid = message.from_user.id
    
    is_admin = await solo.is_group_admin(chat_id, uid)
    if not is_admin and not solo.is_bot_admin(uid):
        return await bot.reply_to(message, "⛔ Only Group Admins can cancel dice matches.")

    if message.reply_to_message:
        target_id = message.reply_to_message.from_user.id
        target_match_id = None
        
        for m_id, m in dice_matches.items():
            if m.chat_id == chat_id and (m.host_id == target_id or m.opponent_id == target_id):
                target_match_id = m_id
                break
                
        if target_match_id:
            m = dice_matches[target_match_id]
            if m.afk_task: m.afk_task.cancel()
            
            await add_coins(m.host_id, m.amount, "Dice Cancel Refund")
            if m.status == 'playing' and m.opponent_id and str(m.opponent_id) != "BOT":
                await add_coins(m.opponent_id, m.amount, "Dice Cancel Refund")
                
            del dice_matches[target_match_id]
            await bot.reply_to(message, f"✅ Dice match for <a href='tg://user?id={target_id}'>User</a> has been cancelled and refunded.", parse_mode='HTML')
        else:
            await bot.reply_to(message, "⚠️ No active dice match found for that user.")
    else:
        matches_to_cancel = [m_id for m_id, m in dice_matches.items() if m.chat_id == chat_id]
        if not matches_to_cancel:
            return await bot.reply_to(message, "⚠️ No active dice matches running in this group.")

        for m_id in matches_to_cancel:
            m = dice_matches[m_id]
            if m.afk_task: m.afk_task.cancel()
            await add_coins(m.host_id, m.amount, "Dice Cancel Refund")
            if m.status == 'playing' and m.opponent_id and str(m.opponent_id) != "BOT":
                await add_coins(m.opponent_id, m.amount, "Dice Cancel Refund")
            del dice_matches[m_id]

        await bot.reply_to(message, f"✅ All <b>{len(matches_to_cancel)}</b> active dice match(es) in this group have been cancelled and refunded.", parse_mode='HTML')

# ==========================================
# 2. CREATE LOBBY & MODE SELECTION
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

    # 🔥 FIX: Prevent starting a new game if user is already in an active match 🔥
    for m in dice_matches.values():
        if m.status in ['mode_select', 'lobby', 'playing'] and (m.host_id == host_id or m.opponent_id == host_id):
            return await bot.reply_to(message, "⚠️ <b>You are already in an active dice match!</b>\nPlease finish or cancel your current match first.", parse_mode='HTML')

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
    
    match_id = secrets.token_hex(4)
    match = DiceMatch(match_id, chat_id, host_id, host_name, amount)
    dice_matches[match_id] = match

    text = f"⚙️ <b>DICE SETUP</b>\n<a href='tg://user?id={host_id}'>{html.escape(host_name)}</a>, select the winning condition for your <b>{amount} Coins</b> match:"
    
    rows = [
        [{"text": "First 1 Win", "callback_data": f"dmode:1:{match_id}", "style": "primary"}],
        [{"text": "First 2 Wins", "callback_data": f"dmode:2:{match_id}", "style": "primary"}],
        [{"text": "First 3 Wins", "callback_data": f"dmode:3:{match_id}", "style": "primary"}],
        [{"text": "Cancel", "callback_data": f"dice:cancel:{match_id}", "style": "danger"}]
    ]
    kbd = InlineKeyboardMarkup.de_json({"inline_keyboard": rows})
    msg = await bot.send_message(chat_id, text, parse_mode='HTML', reply_markup=kbd)
    match.lobby_msg_id = msg.message_id

@bot.callback_query_handler(func=lambda call: call.data.startswith("dmode:"))
async def cb_dice_mode(call):
    _, mode, match_id = call.data.split(":")
    match = dice_matches.get(match_id)
    
    if not match or match.status != 'mode_select':
        try: await bot.answer_callback_query(call.id, "Menu expired!", show_alert=True)
        except: pass
        return
        
    if call.from_user.id != match.host_id:
        try: await bot.answer_callback_query(call.id, "Only the Host can select the mode!", show_alert=True)
        except: pass
        return
        
    chat_id = match.chat_id
    match.win_condition = int(mode)
    match.status = 'lobby'
    
    winnings = int(match.amount * 1.88)
    text = f"🎲 <b>DICE CRICKET LOBBY</b> 🎲\n━━━━━━━━━━━━━━━\n\n"
    text += f"<b>Host:</b> <a href='tg://user?id={match.host_id}'>{html.escape(match.host_name)}</a>\n"
    text += f"<b>Bet Amount:</b> <code>{match.amount} Coins</code>\n"
    text += f"<b>Prize:</b> <code>{winnings} Coins</code> (1.88x)\n"
    text += f"<b>Format:</b> First to win <b>{match.win_condition} Round(s)</b>\n\n"
    text += f"<i>Accept the challenge below!</i>"

    rows = [
        [{"text": "Play Against Bot", "callback_data": f"dice:bot:{match_id}", "style": "primary"}],
        [{"text": "Accept Game (1v1)", "callback_data": f"dice:accept:{match_id}", "style": "success"}],
        [{"text": "Cancel Match", "callback_data": f"dice:cancel:{match_id}", "style": "danger"}]
    ]
    kbd = InlineKeyboardMarkup.de_json({"inline_keyboard": rows})
    
    try: await bot.answer_callback_query(call.id)
    except: pass
    try: await bot.edit_message_text(text, chat_id, match.lobby_msg_id, parse_mode='HTML', reply_markup=kbd)
    except: pass

# ==========================================
# 3. LOBBY ACTIONS & RACE CONDITION FIX
# ==========================================
@bot.callback_query_handler(func=lambda call: call.data.startswith("dice:"))
async def cb_dice_lobby(call):
    _, action, match_id = call.data.split(":")
    user_id = call.from_user.id
    user_name = call.from_user.first_name

    match = dice_matches.get(match_id)
    if not match or match.status not in ['mode_select', 'lobby']:
        try: await bot.answer_callback_query(call.id, "Game already ended or played!", show_alert=True)
        except: pass
        return
        
    chat_id = match.chat_id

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
        del dice_matches[match_id]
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
        await play_dice_turn(match_id)

    if action == "accept":
        if user_id == match.host_id:
            try: await bot.answer_callback_query(call.id, "You cannot play against yourself!", show_alert=True)
            except: pass
            return
            
        # 🔥 FIX: Prevent joining if opponent is already in another match 🔥
        for m in dice_matches.values():
            if m.status in ['mode_select', 'lobby', 'playing'] and (m.host_id == user_id or m.opponent_id == user_id):
                try: await bot.answer_callback_query(call.id, "⚠️ You are already in an active match!", show_alert=True)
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
        await play_dice_turn(match_id)

# ==========================================
# 4. FAST UI ROLLING, HYBRID & AFK SYSTEM
# ==========================================
async def handle_afk_timeout(match_id, target_id):
    match = dice_matches.get(match_id)
    if not match or match.status != 'playing': return
    
    chat_id = match.chat_id
    warnings = match.warnings.get(target_id, 0)
    target_name = match.host_name if target_id == match.host_id else match.opponent_name
    
    if warnings == 0:
        match.warnings[target_id] = 1
        await deduct_coins(target_id, 150)
        try: await bot.send_message(chat_id, f"⚠️ <b>AFK WARNING!</b>\n<a href='tg://user?id={target_id}'>{html.escape(target_name)}</a> failed to roll in 100 seconds!\n📉 <b>Penalty: -150 Coins</b>.\n<i>Roll the dice in the next 100s or get eliminated!</i>", parse_mode='HTML')
        except: pass
        start_dice_afk(match_id, target_id) 
    else:
        await deduct_coins(target_id, 75)
        try: await bot.send_message(chat_id, f"🚫 <b>ELIMINATED!</b>\n<a href='tg://user?id={target_id}'>{html.escape(target_name)}</a> failed again and is kicked!\n📉 <b>Penalty: -75 Coins</b>.", parse_mode='HTML')
        except: pass
        
        if target_id == match.host_id: match.opp_wins = match.win_condition
        else: match.host_wins = match.win_condition
        
        if match.turn_msg_id:
            try: await bot.edit_message_reply_markup(chat_id, match.turn_msg_id, reply_markup=None)
            except: pass
            
        await end_dice_match(match_id)

def start_dice_afk(match_id, user_id):
    match = dice_matches.get(match_id)
    if not match: return
    if match.afk_task: match.afk_task.cancel()
    
    async def _afk_timer():
        try:
            await asyncio.sleep(100)
            await handle_afk_timeout(match_id, user_id)
        except asyncio.CancelledError:
            pass
    match.afk_task = asyncio.create_task(_afk_timer())

async def play_dice_turn(match_id):
    match = dice_matches.get(match_id)
    if not match or match.status != 'playing': return
    chat_id = match.chat_id

    if match.host_wins >= match.win_condition or match.opp_wins >= match.win_condition:
        return await end_dice_match(match_id)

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

    # 🔥 BOT'S TURN WITH ROBUST FALLBACK 🔥
    if match.current_turn == 'opp' and match.opponent_id == "BOT":
        try:
            await bot.send_chat_action(chat_id, 'choose_sticker')
        except:
            pass
        await asyncio.sleep(0.1)
        
        roller_bot = get_roller_bot()
        bot_msg = None
        try:
            bot_msg = await roller_bot.send_dice(chat_id, emoji='🎲')
        except Exception:
            try:
                bot_msg = await bot.send_dice(chat_id, emoji='🎲')
            except Exception as e:
                print(f"Bot dice send error: {e}")
                bot_msg = None
                
        match.opp_roll = bot_msg.dice.value if bot_msg else secrets.choice([1, 2, 3, 4, 5, 6])
        await asyncio.sleep(1.2) # Fast optimized speed without lagging
        
        if match.host_roll is None:
            match.current_turn = 'host'
            await trigger_user_roll(match_id, match.host_id, match.host_name)
        else:
            await resolve_dice_round(match_id)
        return

    target_id = match.host_id if match.current_turn == 'host' else match.opponent_id
    target_name = match.host_name if match.current_turn == 'host' else match.opponent_name
    await trigger_user_roll(match_id, target_id, target_name)

async def trigger_user_roll(match_id, target_id, target_name):
    match = dice_matches[match_id]
    chat_id = match.chat_id
    rows = [[{"text": "🎲 Send Dice", "callback_data": f"droll:{match_id}:{target_id}", "style": "success"}]]
    kbd = InlineKeyboardMarkup.de_json({"inline_keyboard": rows})
    
    msg = await bot.send_message(chat_id, f"🔥 <b>Round {match.round_num}</b>\n\n👉 <a href='tg://user?id={target_id}'>{html.escape(target_name)}</a>, click the button OR send 🎲 manually!", parse_mode='HTML', reply_markup=kbd)
    match.turn_msg_id = msg.message_id
    start_dice_afk(match_id, target_id)

# 🔥 4.1. MANUAL USER DICE ROLL HANDLER 🔥
@bot.message_handler(content_types=['dice'])
async def handle_user_dice(message):
    if message.dice.emoji != '🎲': return
    chat_id = message.chat.id
    user_id = message.from_user.id

    target_match = None
    for m in dice_matches.values():
        if m.chat_id == chat_id and m.status == 'playing':
            if (m.current_turn == 'host' and m.host_id == user_id) or \
               (m.current_turn == 'opp' and m.opponent_id == user_id):
                target_match = m
                break

    if not target_match: return

    match = target_match
    val = message.dice.value
    match.current_turn = None 
    if match.afk_task: match.afk_task.cancel()

    if match.turn_msg_id:
        try: await bot.edit_message_reply_markup(chat_id, match.turn_msg_id, reply_markup=None)
        except: pass

    await asyncio.sleep(1.2) # Fast optimized wait for manual dice

    if user_id == match.host_id:
        match.host_roll = val
        if match.opp_roll is None: await play_dice_turn(match.match_id)
        else: await resolve_dice_round(match.match_id)
    else:
        match.opp_roll = val
        if match.host_roll is None: await play_dice_turn(match.match_id)
        else: await resolve_dice_round(match.match_id)

# 🔥 4.2. BUTTON ROLL HANDLER WITH FALLBACK 🔥
@bot.callback_query_handler(func=lambda call: call.data.startswith("droll:"))
async def cb_dice_roll(call):
    _, match_id, target_id_str = call.data.split(":")
    target_id = int(target_id_str)
    
    match = dice_matches.get(match_id)
    if not match or match.status != 'playing':
        try: await bot.answer_callback_query(call.id, "Game already ended or played!", show_alert=True)
        except: pass
        return
        
    chat_id = match.chat_id
    if call.from_user.id != target_id:
        try: await bot.answer_callback_query(call.id, "This button is not for you!", show_alert=True)
        except: pass
        return
        
    if (match.current_turn == 'host' and target_id != match.host_id) or (match.current_turn == 'opp' and target_id != match.opponent_id):
        try: await bot.answer_callback_query(call.id, "Action already played!", show_alert=True)
        except: pass
        return

    match.current_turn = None 
    if match.afk_task: match.afk_task.cancel()
    
    try: await bot.answer_callback_query(call.id, "Dice sent!")
    except: pass
    
    try: await bot.edit_message_reply_markup(chat_id, call.message.message_id, reply_markup=None)
    except: pass
    
    roller_bot = get_roller_bot()
    bot_msg = None
    
    # 🔥 FORWARD / SEND DICE FIX (Retry mechanism for high reliability) 🔥
    for attempt in range(2):
        try:
            bot_msg = await roller_bot.send_dice(chat_id, emoji='🎲')
            if bot_msg:
                break
        except Exception:
            try:
                bot_msg = await bot.send_dice(chat_id, emoji='🎲')
                if bot_msg:
                    break
            except Exception as e:
                print(f"User button roll fallback error (Attempt {attempt+1}): {e}")
                await asyncio.sleep(0.2)

    val = bot_msg.dice.value if bot_msg else secrets.choice([1, 2, 3, 4, 5, 6])
    await asyncio.sleep(1.2) # Fast optimized wait
    
    if target_id == match.host_id:
        match.host_roll = val
        if match.opp_roll is None: await play_dice_turn(match_id)
        else: await resolve_dice_round(match_id)
    else:
        match.opp_roll = val
        if match.host_roll is None: await play_dice_turn(match_id)
        else: await resolve_dice_round(match_id)

async def resolve_dice_round(match_id):
    match = dice_matches[match_id]
    chat_id = match.chat_id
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
    await asyncio.sleep(0.4) # Optimized speed
    await play_dice_turn(match_id)

# ==========================================
# 5. END MATCH, PAYOUT & RESTART
# ==========================================
async def end_dice_match(match_id):
    match = dice_matches[match_id]
    chat_id = match.chat_id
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
        
    rows = [
        [{"text": f"Restart Match ({match.amount} Coins)", "callback_data": f"drestart:{match.amount}:{chat_id}", "style": "success"}],
        [{"text": "Stars Playzone", "url": MAIN_PLAYZONE_LINK, "style": "primary"}]
    ]
    kbd = InlineKeyboardMarkup.de_json({"inline_keyboard": rows})
        
    await bot.send_message(chat_id, text, parse_mode='HTML', reply_markup=kbd)
    del dice_matches[match_id]

@bot.callback_query_handler(func=lambda call: call.data.startswith("drestart:"))
async def cb_dice_restart(call):
    _, amount_str, chat_id_str = call.data.split(":")
    chat_id = int(chat_id_str)
    amount = int(amount_str)
        
    class FakeMessage:
        def __init__(self, c_id, uid, u_name, text):
            self.chat = type('obj', (object,), {'id': c_id})
            self.from_user = type('obj', (object,), {'id': uid, 'first_name': u_name, 'username': ''})
            self.text = text
            
    fake_msg = FakeMessage(chat_id, call.from_user.id, call.from_user.first_name, f"/dc {amount}")
    
    try: await bot.answer_callback_query(call.id, "Setting up new match...")
    except: pass
    
    await cmd_dicecricket(fake_msg)