import asyncio
import re
import random
import html
from datetime import datetime, timezone
from telebot.types import ChatPermissions, InlineKeyboardMarkup, InlineKeyboardButton

# solo.py से bot और db को import कर रहे हैं
import solo
from solo import bot, db, pe

# माइलस्टोन मैसेज काउंट ट्रैकर
chat_message_counts = {}
MILESTONES = {1000, 5000, 10000, 15000, 20000, 25000, 30000, 35000, 40000, 45000, 50000}

# Couple of the Day Cache
COUPLE_CACHE = {}

# ==========================================
# HELPER FUNCTIONS
# ==========================================
async def is_real_admin(chat_id: int, user_id: int) -> bool:
    """Checks if a user is a REAL admin (has actual permissions like banning/deleting) or Bot Owner."""
    if user_id == solo.ROOT_ADMIN_ID or user_id in solo.DYNAMIC_ADMINS:
        return True
    try:
        member = await bot.get_chat_member(chat_id, user_id)
        if member.status == 'creator':
            return True
        if member.status == 'administrator':
            if member.can_restrict_members or member.can_delete_messages or member.can_promote_members:
                return True
        return False
    except Exception:
        return False

async def extract_mod_args(message):
    """Extracts target ID, target Name, and Reason from a moderation command."""
    target_id = None
    target_name = "User"
    reason = "Not specified"
    parts = message.text.split()
    
    if message.reply_to_message:
        target_id = message.reply_to_message.from_user.id
        target_name = message.reply_to_message.from_user.first_name
        if len(parts) > 1:
            reason = message.text.split(maxsplit=1)[1]
    else:
        if len(parts) > 1:
            target_str = parts[1].replace('@', '')
            if target_str.isdigit():
                target_id = int(target_str)
            else:
                u = await db.user_map.find_one({"username": re.compile(f"^{target_str}$", re.I)})
                if u:
                    target_id = u['id']
                    target_name = u['firstName']
                    
            if target_id and target_name == "User": 
                 u = await db.user_map.find_one({"id": target_id})
                 if u: target_name = u['firstName']
                 
            if len(parts) > 2:
                reason = message.text.split(maxsplit=2)[2]
                
    return target_id, target_name, reason

async def get_fun_target_mention(message):
    """Extracts target as an HTML Mention Link for Fun Commands."""
    if message.reply_to_message:
        user = message.reply_to_message.from_user
        return f'<a href="tg://user?id={user.id}">{html.escape(user.first_name)}</a>', user.id
        
    parts = message.text.split(maxsplit=1)
    if len(parts) > 1:
        target_str = parts[1].replace('@', '')
        if target_str.isdigit():
            u = await db.user_map.find_one({"id": int(target_str)})
            if u: return f'<a href="tg://user?id={u["id"]}">{html.escape(u["firstName"])}</a>', u["id"]
            return f'<a href="tg://user?id={target_str}">User</a>', int(target_str)
        else:
            u = await db.user_map.find_one({"username": re.compile(f"^{target_str}$", re.I)})
            if u: return f'<a href="tg://user?id={u["id"]}">{html.escape(u["firstName"])}</a>', u["id"]
            return html.escape(parts[1]), None
            
    return "Everyone in the group", None

async def send_fun_media(chat_id: int, filename: str, text: str):
    """Safely sends fun media with a proper fallback message if image fails to load."""
    has_file = False
    try:
        media_doc = await db.media.find_one({"filename": filename})
        if media_doc and "file_id" in media_doc:
            has_file = True
    except Exception: pass
    
    if not has_file:
        path = solo.get_media_path(filename)
        if path: has_file = True
        
    if not has_file:
        text += f"\n\n<i>[⚠️ Photo/Media is not loading or missing from the server right now!]</i>"
        await bot.send_message(chat_id, text, parse_mode='HTML')
    else:
        await solo.send_media_with_fallback(chat_id, filename, text)


# ==========================================
# RESTRICTED ADMIN COMMANDS
# ==========================================
@bot.message_handler(commands=['restricted'])
async def make_restricted_admin(message):
    solo.run_safe_track(message)
    if not await is_real_admin(message.chat.id, message.from_user.id):
        return await bot.reply_to(message, f"{pe('⛔')} You must be a real admin to use this command.")

    target_id, target_name, _ = await extract_mod_args(message)
    if not target_id:
        return await bot.reply_to(message, f"{pe('⚠️')} Please reply to a user or provide their User ID / @username.")

    try:
        await bot.promote_chat_member(
            message.chat.id, 
            target_id,
            can_manage_chat=True,
            can_change_info=False,
            can_delete_messages=False,
            can_invite_users=False,
            can_restrict_members=False,
            can_pin_messages=False,
            can_promote_members=False,
            can_manage_video_chats=False
        )
        await bot.reply_to(message, f"{pe('✅')} <b>{html.escape(target_name)}</b> is now a <b>Restricted Admin</b>. They have the title but zero group permissions.", parse_mode='HTML')
    except Exception as e:
        await bot.reply_to(message, f"{pe('❌')} Failed to set restricted admin. Ensure I have full admin rights.\nError: <code>{e}</code>", parse_mode='HTML')

@bot.message_handler(commands=['set_restricted'])
async def remove_restricted_admin(message):
    solo.run_safe_track(message)
    if not await is_real_admin(message.chat.id, message.from_user.id):
        return await bot.reply_to(message, f"{pe('⛔')} You must be a real admin to use this command.")

    target_id, target_name, _ = await extract_mod_args(message)
    if not target_id:
        return await bot.reply_to(message, f"{pe('⚠️')} Please reply to a user or provide their User ID / @username.")

    try:
        await bot.promote_chat_member(
            message.chat.id, 
            target_id,
            can_manage_chat=False,
            can_change_info=False,
            can_delete_messages=False,
            can_invite_users=False,
            can_restrict_members=False,
            can_pin_messages=False,
            can_promote_members=False,
            can_manage_video_chats=False
        )
        await bot.reply_to(message, f"{pe('✅')} <b>{html.escape(target_name)}</b> has been removed from Restricted Admin and is now a normal member.", parse_mode='HTML')
    except Exception as e:
        await bot.reply_to(message, f"{pe('❌')} Failed to demote user. Error: <code>{e}</code>", parse_mode='HTML')

# ==========================================
# ADVANCED MODERATION COMMANDS
# ==========================================
@bot.message_handler(commands=['mute'])
async def mute_user(message):
    solo.run_safe_track(message)
    if not await is_real_admin(message.chat.id, message.from_user.id): return
    target_id, target_name, reason = await extract_mod_args(message)
    
    if not target_id: 
        return await bot.reply_to(message, f"{pe('⚠️')} Usage: <code>/mute [username/reply] [reason]</code>", parse_mode='HTML')

    try:
        await bot.restrict_chat_member(message.chat.id, target_id, ChatPermissions(can_send_messages=False))
        
        text = f"🔇 <b>{html.escape(message.from_user.first_name)}</b> has muted <b>{html.escape(target_name)}</b>!\n\n📄 <b>Reason:</b> <i>{html.escape(reason)}</i>"
        rows = [[{"text": "🔊 Unmute", "callback_data": f"mod:unmute:{target_id}", "style": "success"}]]
        kbd = InlineKeyboardMarkup.de_json({"inline_keyboard": rows})
        
        await bot.reply_to(message, text, parse_mode='HTML', reply_markup=kbd)
    except Exception as e:
        await bot.reply_to(message, f"{pe('❌')} Failed to mute user. Ensure I have admin rights.")

@bot.message_handler(commands=['unmute'])
async def unmute_user(message):
    solo.run_safe_track(message)
    if not await is_real_admin(message.chat.id, message.from_user.id): return
    target_id, target_name, _ = await extract_mod_args(message)
    
    if not target_id: 
        return await bot.reply_to(message, f"{pe('⚠️')} Usage: <code>/unmute [username/reply]</code>", parse_mode='HTML')

    try:
        await bot.restrict_chat_member(message.chat.id, target_id, ChatPermissions(
            can_send_messages=True, can_send_audios=True, can_send_documents=True,
            can_send_photos=True, can_send_videos=True, can_send_video_notes=True,
            can_send_voice_notes=True, can_send_polls=True, can_send_other_messages=True,
            can_add_web_page_previews=True
        ))
        await bot.reply_to(message, f"🔊 <b>{html.escape(target_name)}</b> has been successfully <b>unmuted</b> by <b>{html.escape(message.from_user.first_name)}</b>.", parse_mode='HTML')
    except Exception as e:
        await bot.reply_to(message, f"{pe('❌')} Failed to unmute user.")

@bot.message_handler(commands=['ban'])
async def ban_user(message):
    solo.run_safe_track(message)
    if not await is_real_admin(message.chat.id, message.from_user.id): return
    target_id, target_name, reason = await extract_mod_args(message)
    
    if not target_id: 
        return await bot.reply_to(message, f"{pe('⚠️')} Usage: <code>/ban [username/reply] [reason]</code>", parse_mode='HTML')

    try:
        await bot.ban_chat_member(message.chat.id, target_id)
        
        text = f"🚫 <b>{html.escape(message.from_user.first_name)}</b> has banned <b>{html.escape(target_name)}</b>!\n\n📄 <b>Reason:</b> <i>{html.escape(reason)}</i>"
        rows = [[{"text": "🔓 Unban", "callback_data": f"mod:unban:{target_id}", "style": "success"}]]
        kbd = InlineKeyboardMarkup.de_json({"inline_keyboard": rows})
        
        await bot.reply_to(message, text, parse_mode='HTML', reply_markup=kbd)
    except Exception as e:
        await bot.reply_to(message, f"{pe('❌')} Failed to ban user. Check my permissions.")

@bot.message_handler(commands=['unban'])
async def unban_user(message):
    solo.run_safe_track(message)
    if not await is_real_admin(message.chat.id, message.from_user.id): return
    target_id, target_name, _ = await extract_mod_args(message)
    
    if not target_id: 
        return await bot.reply_to(message, f"{pe('⚠️')} Usage: <code>/unban [username/reply]</code>", parse_mode='HTML')

    try:
        await bot.unban_chat_member(message.chat.id, target_id)
        await bot.reply_to(message, f"🔓 <b>{html.escape(target_name)}</b> has been successfully <b>unbanned</b> by <b>{html.escape(message.from_user.first_name)}</b>.", parse_mode='HTML')
    except Exception as e:
        await bot.reply_to(message, f"{pe('❌')} Failed to unban user.")

@bot.message_handler(commands=['kick'])
async def kick_user(message):
    solo.run_safe_track(message)
    if not await is_real_admin(message.chat.id, message.from_user.id): return
    target_id, target_name, reason = await extract_mod_args(message)
    
    if not target_id: return await bot.reply_to(message, f"{pe('⚠️')} Provide a user to kick.")

    try:
        await bot.ban_chat_member(message.chat.id, target_id)
        await bot.unban_chat_member(message.chat.id, target_id) # Unban immediately so they can rejoin later
        await bot.reply_to(message, f"🚪 <b>{html.escape(target_name)}</b> has been successfully <b>kicked</b> from the group.\n📄 <b>Reason:</b> <i>{html.escape(reason)}</i>", parse_mode='HTML')
    except Exception as e:
        await bot.reply_to(message, f"{pe('❌')} Failed to kick user. Check my permissions.")

@bot.message_handler(commands=['del'])
async def delete_msg(message):
    solo.run_safe_track(message)
    if not await is_real_admin(message.chat.id, message.from_user.id): return
    if not message.reply_to_message:
        return await bot.reply_to(message, f"{pe('⚠️')} Reply to a message to delete it.")

    try:
        await bot.delete_message(message.chat.id, message.reply_to_message.message_id)
        await bot.delete_message(message.chat.id, message.message_id) # Command message also deleted
    except Exception as e:
        await bot.reply_to(message, f"{pe('❌')} Failed to delete message.")

@bot.message_handler(commands=['promote'])
async def promote_user(message):
    solo.run_safe_track(message)
    if not await is_real_admin(message.chat.id, message.from_user.id): return
    target_id, target_name, _ = await extract_mod_args(message)
    if not target_id: return await bot.reply_to(message, f"{pe('⚠️')} Provide a user to promote.")

    try:
        await bot.promote_chat_member(
            message.chat.id, 
            target_id,
            can_manage_chat=True,
            can_change_info=True,
            can_delete_messages=True,
            can_invite_users=True,
            can_restrict_members=True,
            can_pin_messages=True,
            can_manage_video_chats=True
        )
        await bot.reply_to(message, f"👑 <b>{html.escape(target_name)}</b> has been promoted to a <b>Full Admin</b>.", parse_mode='HTML')
    except Exception as e:
        await bot.reply_to(message, f"{pe('❌')} Failed to promote user. Check my permissions.")

@bot.callback_query_handler(func=lambda call: call.data.startswith("mod:"))
async def cb_mod_actions(call):
    try: await bot.answer_callback_query(call.id)
    except: pass
    
    if not await is_real_admin(call.message.chat.id, call.from_user.id):
        try: await bot.answer_callback_query(call.id, "⛔ You are not an admin!", show_alert=True)
        except: pass
        return
        
    _, action, target_id_str = call.data.split(":")
    target_id = int(target_id_str)
    
    try:
        if action == "unmute":
            await bot.restrict_chat_member(call.message.chat.id, target_id, ChatPermissions(
                can_send_messages=True, can_send_audios=True, can_send_documents=True,
                can_send_photos=True, can_send_videos=True, can_send_video_notes=True,
                can_send_voice_notes=True, can_send_polls=True, can_send_other_messages=True,
                can_add_web_page_previews=True
            ))
            await bot.edit_message_text(f"🔊 User has been successfully <b>unmuted</b> by {html.escape(call.from_user.first_name)}.", chat_id=call.message.chat.id, message_id=call.message.message_id, parse_mode='HTML')
        elif action == "unban":
            await bot.unban_chat_member(call.message.chat.id, target_id)
            await bot.edit_message_text(f"🔓 User has been successfully <b>unbanned</b> by {html.escape(call.from_user.first_name)}.", chat_id=call.message.chat.id, message_id=call.message.message_id, parse_mode='HTML')
    except Exception as e:
        pass

# ==========================================
# FUN COMMANDS (ANIME & ROLEPLAY) ⚡
# ==========================================
@bot.message_handler(commands=['waifus'])
async def fun_waifus(message):
    solo.run_safe_track(message)
    if message.chat.type == 'private': 
        return await bot.reply_to(message, "⚠️ This command only works in groups!")
        
    target_mention, target_id = await get_fun_target_mention(message)
    
    # If no target specified, fetch own waifu (PFP)
    if not target_id:
        target_id = message.from_user.id
        target_mention = f'<a href="tg://user?id={message.from_user.id}">{html.escape(message.from_user.first_name)}</a>'
        
    text = f"🌸 <b>*WAIFU REVEAL*</b> 🌸\n\nBehold the absolute cuteness of {target_mention}! ✨\nDoesn't this waifu look completely adorable today? 💖💞"
    
    pfp_bytes = await solo.fetch_pfp(target_id)
    if pfp_bytes:
        try:
            await bot.send_photo(message.chat.id, pfp_bytes, caption=text, parse_mode='HTML')
        except Exception:
            text += "\n\n<i>[⚠️ Photo is not loading or missing!]</i>"
            await bot.send_message(message.chat.id, text, parse_mode='HTML')
    else:
        text += "\n\n<i>[⚠️ Their profile photo is hidden or not available, so it cannot be loaded!]</i>"
        await bot.send_message(message.chat.id, text, parse_mode='HTML')

@bot.message_handler(commands=['cry'])
async def fun_cry(message):
    solo.run_safe_track(message)
    if message.chat.type == 'private': 
        return await bot.reply_to(message, "⚠️ This command only works in groups!")
        
    sender = f'<a href="tg://user?id={message.from_user.id}">{html.escape(message.from_user.first_name)}</a>'
    target, _ = await get_fun_target_mention(message)
    
    if target == "Everyone in the group":
        text = f"😭 <b>*TEARS SHED*</b> 😭\n\n{sender} has completely broken down and is crying loudly...\nSomeone please bring some tissues and comfort them before they drown us all! 💔💦"
    else:
        text = f"😭 <b>*TEARS SHED*</b> 😭\n\n{sender} has completely broken down and is crying right in front of {target}...\nPlease console them! 💔💦"
        
    media = random.choice(['cry1.jpg', 'cry2.jpg'])
    await send_fun_media(message.chat.id, media, text)

@bot.message_handler(commands=['hug'])
async def fun_hug(message):
    solo.run_safe_track(message)
    if message.chat.type == 'private': 
        return await bot.reply_to(message, "⚠️ This command only works in groups!")
        
    sender = f'<a href="tg://user?id={message.from_user.id}">{html.escape(message.from_user.first_name)}</a>'
    target, _ = await get_fun_target_mention(message)
    
    text = f"🤗 <b>*WARM EMBRACE*</b> 🤗\n\n{sender} rushed over and squeezed {target} into a super tight, wholesome hug! 💕✨\n\n*Sending virtual love across the chat!* 💖"
    media = random.choice(['hug1.jpg', 'hug2.jpg'])
    await send_fun_media(message.chat.id, media, text)

@bot.message_handler(commands=['kiss'])
async def fun_kiss(message):
    solo.run_safe_track(message)
    if message.chat.type == 'private': 
        return await bot.reply_to(message, "⚠️ This command only works in groups!")
        
    sender = f'<a href="tg://user?id={message.from_user.id}">{html.escape(message.from_user.first_name)}</a>'
    target, _ = await get_fun_target_mention(message)
    
    text = f"💋 <b>*ROMANCE IN THE AIR*</b> 💋\n\nOh my! {sender} just leaned in and planted a sweet, passionate kiss on {target}! ❤️🔥\n\n*The entire chat is blushing right now!* 🫣✨"
    media = random.choice(['kiss1.jpg', 'kiss2.jpg'])
    await send_fun_media(message.chat.id, media, text)

@bot.message_handler(commands=['slap'])
async def fun_slap(message):
    solo.run_safe_track(message)
    if message.chat.type == 'private': 
        return await bot.reply_to(message, "⚠️ This command only works in groups!")
        
    sender = f'<a href="tg://user?id={message.from_user.id}">{html.escape(message.from_user.first_name)}</a>'
    target, _ = await get_fun_target_mention(message)
    
    text = f"👋 <b>*SMACK!*</b> 👋\n\nOOF! {sender} just swung a heavy hand and slapped {target} right across the face! 💥💢\n\n*That must've left a serious mark! Don't mess with them!* 🤕"
    media = random.choice(['slap1.jpg', 'slap2.jpg'])
    await send_fun_media(message.chat.id, media, text)

@bot.message_handler(commands=['kill'])
async def fun_kill(message):
    solo.run_safe_track(message)
    if message.chat.type == 'private': 
        return await bot.reply_to(message, "⚠️ This command only works in groups!")
        
    sender = f'<a href="tg://user?id={message.from_user.id}">{html.escape(message.from_user.first_name)}</a>'
    target, _ = await get_fun_target_mention(message)
    
    text = f"💀 <b>*BRUTAL FATALITY*</b> 💀\n\nAbsolutely merciless! {sender} has brutally assassinated {target}! 😱🩸\n\n*Wasted... We will (maybe) remember you.* 🪦👻"
    media = random.choice(['kill1.jpg', 'kill2.jpg'])
    await send_fun_media(message.chat.id, media, text)

@bot.message_handler(commands=['kickk'])
async def fun_kickk(message):
    solo.run_safe_track(message)
    if message.chat.type == 'private': 
        return await bot.reply_to(message, "⚠️ This command only works in groups!")
        
    sender = f'<a href="tg://user?id={message.from_user.id}">{html.escape(message.from_user.first_name)}</a>'
    target, _ = await get_fun_target_mention(message)
    
    text = f"🦵 <b>*POW! KICK TO THE MOON*</b> 🦵\n\n{sender} went full ninja and kicked {target} completely out of the atmosphere! 🚀💥\n\n*Ouch! That is going to hurt for a week!* 🤕"
    media = random.choice(['kick1.jpg', 'kick2.jpg'])
    await send_fun_media(message.chat.id, media, text)

@bot.message_handler(commands=['dance'])
async def fun_dance(message):
    solo.run_safe_track(message)
    if message.chat.type == 'private': 
        return await bot.reply_to(message, "⚠️ This command only works in groups!")
        
    sender = f'<a href="tg://user?id={message.from_user.id}">{html.escape(message.from_user.first_name)}</a>'
    target, _ = await get_fun_target_mention(message)
    
    if target == "Everyone in the group":
        text = f"🕺 <b>*DANCE BATTLE!*</b> 💃\n\nLook at those moves! {sender} is vibing and dancing energetically on the floor! 🎶✨\n\n*Setting the dance floor on fire!* 🔥🎉"
    else:
        text = f"🕺 <b>*DANCE BATTLE!*</b> 💃\n\nLook at those moves! {sender} is vibing and dancing energetically with {target}! 🎶✨\n\n*Setting the dance floor on fire!* 🔥🎉"
        
    media = random.choice(['dance1.jpg', 'dance2.jpg'])
    await send_fun_media(message.chat.id, media, text)

@bot.message_handler(commands=['sex'])
async def fun_sex(message):
    solo.run_safe_track(message)
    if message.chat.type == 'private': 
        return await bot.reply_to(message, "⚠️ This command only works in groups!")
        
    sender = f'<a href="tg://user?id={message.from_user.id}">{html.escape(message.from_user.first_name)}</a>'
    target, _ = await get_fun_target_mention(message)
    
    text = f"💓 <b>*INTIMATE MOMENT*</b> 💓\n\nOh wow! {sender} and {target} just had a steamy, intimate session together! 🥀🖤🔥\n\n<i>What do you think... will they have a beautiful baby soon? 🍼👶👀</i>"
    media = random.choice(['kiss1.jpg', 'kiss2.mp4'])
    await send_fun_media(message.chat.id, media, text)

@bot.message_handler(commands=['couple'])
async def fun_couple(message):
    solo.run_safe_track(message)
    if message.chat.type == 'private': 
        return await bot.reply_to(message, "⚠️ This command only works in groups!")
        
    chat_id = message.chat.id
    today_str = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    
    if chat_id in COUPLE_CACHE and COUPLE_CACHE[chat_id]["date"] == today_str:
        u1 = COUPLE_CACHE[chat_id]["u1"]
        u2 = COUPLE_CACHE[chat_id]["u2"]
    else:
        try:
            # Fetch random players from DB history to make real couples!
            uids = await db.match_records.distinct("user_id", {"chat_id": chat_id})
            if len(uids) >= 2:
                chosen = random.sample(uids, 2)
                names = []
                for uid in chosen:
                    u = await db.user_map.find_one({"id": uid})
                    n = f'<a href="tg://user?id={uid}">{html.escape(u["firstName"])}</a>' if u else f'<a href="tg://user?id={uid}">User {uid}</a>'
                    names.append(n)
            else:
                names = [f'<a href="tg://user?id={message.from_user.id}">{html.escape(message.from_user.first_name)}</a>', "Bot 🤖"]
                
            u1, u2 = names[0], names[1]
            COUPLE_CACHE[chat_id] = {"date": today_str, "u1": u1, "u2": u2}
        except Exception:
            u1, u2 = f'<a href="tg://user?id={message.from_user.id}">{html.escape(message.from_user.first_name)}</a>', "Someone Secret 🤫"

    text = f"""🎀  𝒞❁𝓊𝓅𝓁𝑒 ❀𝒻 𝒯𝒽𝑒 𝒟𝒶𝓎  🎀
╭──────────────
┊•➢ {u1} + {u2} = 💞
╰───•➢♡"""

    media = random.choice(['couple1.jpg', 'couple2.jpg'])
    await send_fun_media(chat_id, media, text)

# ==========================================
# MILESTONE TRACKER (CATCH-ALL)
# ==========================================
@bot.message_handler(func=lambda message: True, content_types=['text', 'photo', 'video', 'document', 'sticker', 'animation', 'voice'])
async def handle_all_messages_for_milestones(message):
    chat_id = message.chat.id
    
    if chat_id not in chat_message_counts:
        chat_message_counts[chat_id] = 0
        
    chat_message_counts[chat_id] += 1
    current_count = chat_message_counts[chat_id]

    if current_count in MILESTONES:
        congrats_msg = (
            f"🎉 <b>MILESTONE ACHIEVED!</b> 🎉\n\n"
            f"Amazing activity! This group has successfully reached <b>{current_count} messages</b>! 🚀🔥"
        )
        try:
            await bot.send_message(chat_id, congrats_msg, parse_mode='HTML')
        except Exception:
            pass