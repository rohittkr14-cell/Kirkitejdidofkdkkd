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
    await bot.answer_callback_query(call.id)
    if not await is_real_admin(call.message.chat.id, call.from_user.id):
        return await bot.answer_callback_query(call.id, "⛔ You are not an admin!", show_alert=True)
        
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
def get_fun_target(message):
    if message.reply_to_message:
        return html.escape(message.reply_to_message.from_user.first_name)
    parts = message.text.split(maxsplit=1)
    if len(parts) > 1:
        return html.escape(parts[1])
    return "Everyone"

@bot.message_handler(commands=['waifus'])
async def fun_waifus(message):
    solo.run_safe_track(message)
    sender = html.escape(message.from_user.first_name)
    text = f"🌸 Here is a cute waifu for <b>{sender}</b>! ✨"
    media = random.choice(['waifu1.jpg', 'waifu2.jpg'])
    await solo.send_media_with_fallback(message.chat.id, media, text)

@bot.message_handler(commands=['cry'])
async def fun_cry(message):
    solo.run_safe_track(message)
    sender = html.escape(message.from_user.first_name)
    target = get_fun_target(message)
    if target == "Everyone": text = f"😭 <b>{sender}</b> is crying loudly... someone comfort them! 💔"
    else: text = f"😭 <b>{sender}</b> is crying in front of <b>{target}</b>... 💔"
    media = random.choice(['cry1.jpg', 'cry2.jpg'])
    await solo.send_media_with_fallback(message.chat.id, media, text)

@bot.message_handler(commands=['hug'])
async def fun_hug(message):
    solo.run_safe_track(message)
    sender = html.escape(message.from_user.first_name)
    target = get_fun_target(message)
    text = f"🤗 <b>{sender}</b> hugged <b>{target}</b> tightly! 💕"
    media = random.choice(['hug1.jpg', 'hug2.jpg'])
    await solo.send_media_with_fallback(message.chat.id, media, text)

@bot.message_handler(commands=['kiss'])
async def fun_kiss(message):
    solo.run_safe_track(message)
    sender = html.escape(message.from_user.first_name)
    target = get_fun_target(message)
    text = f"💋 <b>{sender}</b> kissed <b>{target}</b>! ❤️"
    media = random.choice(['kiss1.jpg', 'kiss2.jpg'])
    await solo.send_media_with_fallback(message.chat.id, media, text)

@bot.message_handler(commands=['slap'])
async def fun_slap(message):
    solo.run_safe_track(message)
    sender = html.escape(message.from_user.first_name)
    target = get_fun_target(message)
    text = f"👋 <b>{sender}</b> slapped <b>{target}</b>! That must've hurt! 💥"
    media = random.choice(['slap1.jpg', 'slap2.jpg'])
    await solo.send_media_with_fallback(message.chat.id, media, text)

@bot.message_handler(commands=['kill'])
async def fun_kill(message):
    solo.run_safe_track(message)
    sender = html.escape(message.from_user.first_name)
    target = get_fun_target(message)
    text = f"💀 <b>{sender}</b> has killed <b>{target}</b>! 😱"
    media = random.choice(['kill1.jpg', 'kill2.jpg'])
    await solo.send_media_with_fallback(message.chat.id, media, text)

@bot.message_handler(commands=['kickk'])
async def fun_kickk(message):
    solo.run_safe_track(message)
    sender = html.escape(message.from_user.first_name)
    target = get_fun_target(message)
    text = f"🦵 <b>{sender}</b> kicked <b>{target}</b>! Ouch! 💢"
    media = random.choice(['kick1.jpg', 'kick2.jpg'])
    await solo.send_media_with_fallback(message.chat.id, media, text)

@bot.message_handler(commands=['dance'])
async def fun_dance(message):
    solo.run_safe_track(message)
    sender = html.escape(message.from_user.first_name)
    target = get_fun_target(message)
    if target == "Everyone": text = f"🕺 <b>{sender}</b> is dancing joyfully! 🎶"
    else: text = f"🕺 <b>{sender}</b> is dancing with <b>{target}</b>! 🎶"
    media = random.choice(['dance1.jpg', 'dance2.jpg'])
    await solo.send_media_with_fallback(message.chat.id, media, text)

@bot.message_handler(commands=['sex'])
async def fun_sex(message):
    solo.run_safe_track(message)
    sender = html.escape(message.from_user.first_name)
    target = get_fun_target(message)
    text = f"💓 <b>{sender}</b> had done sex with <b>{target}</b>! 💓\n\nWhat do you think will they have a baby ?.."
    media = random.choice(['kiss1.jpg', 'kiss2.mp4'])
    await solo.send_media_with_fallback(message.chat.id, media, text)

@bot.message_handler(commands=['couple'])
async def fun_couple(message):
    solo.run_safe_track(message)
    chat_id = message.chat.id
    today_str = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    
    if chat_id in COUPLE_CACHE and COUPLE_CACHE[chat_id]["date"] == today_str:
        u1 = COUPLE_CACHE[chat_id]["u1"]
        u2 = COUPLE_CACHE[chat_id]["u2"]
    else:
        try:
            # Picking random players from the group's match history for realistic couples
            uids = await db.match_records.distinct("user_id", {"chat_id": chat_id})
            names = []
            if len(uids) >= 2:
                chosen = random.sample(uids, 2)
                for uid in chosen:
                    u = await db.user_map.find_one({"id": uid})
                    names.append(u['firstName'] if u else f"User {uid}")
            else:
                names = [message.from_user.first_name, "Bot 🤖"]
                
            u1, u2 = html.escape(names[0]), html.escape(names[1])
            COUPLE_CACHE[chat_id] = {"date": today_str, "u1": u1, "u2": u2}
        except Exception:
            u1, u2 = html.escape(message.from_user.first_name), "Someone Secret 🤫"

    text = f"""🎀  𝒞❁𝓊𝓅𝓁𝑒 ❀𝒻 𝒯𝒽𝑒 𝒟𝒶𝓎  🎀
╭──────────────
┊•➢ {u1} + {u2} = 💞
╰───•➢♡"""

    await solo.send_media_with_fallback(chat_id, 'couple.jpg', text)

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