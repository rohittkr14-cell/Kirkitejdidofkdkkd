import asyncio
import re
from telebot.types import ChatPermissions

# चूँकि तुम इसे अपने मौजूदा प्रोजेक्ट में अटैच कर रहे हो,
# हम सीधे solo.py से bot और db को import कर रहे हैं।
import solo
from solo import bot, db, pe

# माइलस्टोन मैसेज काउंट ट्रैकर
chat_message_counts = {}
MILESTONES = {1000, 5000, 10000, 15000, 20000, 25000, 30000, 35000, 40000, 45000, 50000}

# ==========================================
# HELPER FUNCTIONS
# ==========================================
async def is_real_admin(chat_id: int, user_id: int) -> bool:
    """
    Checks if a user is a REAL admin (has actual permissions like banning/deleting) or Bot Owner.
    Restricted Admins (0 permissions) will return False here.
    """
    if user_id == solo.ROOT_ADMIN_ID or user_id in solo.DYNAMIC_ADMINS:
        return True
    try:
        member = await bot.get_chat_member(chat_id, user_id)
        if member.status == 'creator':
            return True
        if member.status == 'administrator':
            # A real admin should have at least one significant permission
            if member.can_restrict_members or member.can_delete_messages or member.can_promote_members:
                return True
        return False
    except Exception:
        return False

async def get_target_user_id(message) -> int:
    """Extracts User ID from Reply, User ID, or @username using the database."""
    if message.reply_to_message:
        return message.reply_to_message.from_user.id
    
    parts = message.text.split()
    if len(parts) > 1:
        target = parts[1].replace('@', '')
        if target.isdigit():
            return int(target)
        else:
            # Username दिया है, तो डेटाबेस में ढूँढेंगे (क्योकि API डायरेक्ट username से ID नहीं देता)
            try:
                u = await db.user_map.find_one({"username": re.compile(f"^{target}$", re.I)})
                if u:
                    return u['id']
            except Exception:
                pass
    return None

# ==========================================
# RESTRICTED ADMIN COMMANDS
# ==========================================
@bot.message_handler(commands=['restricted'])
async def make_restricted_admin(message):
    solo.run_safe_track(message)
    if not await is_real_admin(message.chat.id, message.from_user.id):
        return await bot.reply_to(message, f"{pe('⛔')} You must be a real admin to use this command.")

    target_id = await get_target_user_id(message)
    if not target_id:
        return await bot.reply_to(message, f"{pe('⚠️')} Please reply to a user or provide their User ID / @username.")

    try:
        # Promotes but grants ZERO extra group permissions. 
        # Only gives the Admin title so they can bypass basic chat restrictions.
        await bot.promote_chat_member(
            message.chat.id, 
            target_id,
            can_manage_chat=True,       # Required to give the 'Admin' title
            can_change_info=False,
            can_delete_messages=False,
            can_invite_users=False,
            can_restrict_members=False,
            can_pin_messages=False,
            can_promote_members=False,
            can_manage_video_chats=False
        )
        await bot.reply_to(message, f"{pe('✅')} User is now a <b>Restricted Admin</b>. They have the title but zero group permissions.", parse_mode='HTML')
    except Exception as e:
        await bot.reply_to(message, f"{pe('❌')} Failed to set restricted admin. Ensure I have full admin rights.\nError: <code>{e}</code>", parse_mode='HTML')

@bot.message_handler(commands=['set_restricted'])
async def remove_restricted_admin(message):
    solo.run_safe_track(message)
    if not await is_real_admin(message.chat.id, message.from_user.id):
        return await bot.reply_to(message, f"{pe('⛔')} You must be a real admin to use this command.")

    target_id = await get_target_user_id(message)
    if not target_id:
        return await bot.reply_to(message, f"{pe('⚠️')} Please reply to a user or provide their User ID / @username.")

    try:
        # Demotes them completely back to a normal user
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
        await bot.reply_to(message, f"{pe('✅')} User has been removed from Restricted Admin and is now a normal member.")
    except Exception as e:
        await bot.reply_to(message, f"{pe('❌')} Failed to demote user. Error: <code>{e}</code>", parse_mode='HTML')

# ==========================================
# MODERATION COMMANDS (BAN, UNBAN, MUTE, UNMUTE, KICK, DEL, PROMOTE)
# ==========================================
@bot.message_handler(commands=['ban'])
async def ban_user(message):
    solo.run_safe_track(message)
    if not await is_real_admin(message.chat.id, message.from_user.id): return
    target_id = await get_target_user_id(message)
    if not target_id: return await bot.reply_to(message, f"{pe('⚠️')} Provide a user to ban (Reply, ID, or @username).")

    try:
        await bot.ban_chat_member(message.chat.id, target_id)
        await bot.reply_to(message, f"🚫 User has been <b>banned</b> from the group.", parse_mode='HTML')
    except Exception as e:
        await bot.reply_to(message, f"{pe('❌')} Failed to ban user. Check my permissions.")

@bot.message_handler(commands=['unban'])
async def unban_user(message):
    solo.run_safe_track(message)
    if not await is_real_admin(message.chat.id, message.from_user.id): return
    target_id = await get_target_user_id(message)
    if not target_id: return await bot.reply_to(message, f"{pe('⚠️')} Provide a user to unban (Reply, ID, or @username).")

    try:
        await bot.unban_chat_member(message.chat.id, target_id, only_if_banned=True)
        await bot.reply_to(message, f"✅ User has been <b>unbanned</b>.", parse_mode='HTML')
    except Exception as e:
        await bot.reply_to(message, f"{pe('❌')} Failed to unban user.")

@bot.message_handler(commands=['kick'])
async def kick_user(message):
    solo.run_safe_track(message)
    if not await is_real_admin(message.chat.id, message.from_user.id): return
    target_id = await get_target_user_id(message)
    if not target_id: return await bot.reply_to(message, f"{pe('⚠️')} Provide a user to kick.")

    try:
        await bot.ban_chat_member(message.chat.id, target_id)
        await bot.unban_chat_member(message.chat.id, target_id) # Unban immediately so they can rejoin later
        await bot.reply_to(message, f"🚪 User has been successfully <b>kicked</b> from the group.", parse_mode='HTML')
    except Exception as e:
        await bot.reply_to(message, f"{pe('❌')} Failed to kick user. Check my permissions.")

@bot.message_handler(commands=['mute'])
async def mute_user(message):
    solo.run_safe_track(message)
    if not await is_real_admin(message.chat.id, message.from_user.id): return
    target_id = await get_target_user_id(message)
    if not target_id: return await bot.reply_to(message, f"{pe('⚠️')} Provide a user to mute.")

    try:
        await bot.restrict_chat_member(message.chat.id, target_id, ChatPermissions(can_send_messages=False))
        await bot.reply_to(message, f"🔇 User has been <b>muted</b>.", parse_mode='HTML')
    except Exception as e:
        await bot.reply_to(message, f"{pe('❌')} Failed to mute user.")

@bot.message_handler(commands=['unmute'])
async def unmute_user(message):
    solo.run_safe_track(message)
    if not await is_real_admin(message.chat.id, message.from_user.id): return
    target_id = await get_target_user_id(message)
    if not target_id: return await bot.reply_to(message, f"{pe('⚠️')} Provide a user to unmute.")

    try:
        await bot.restrict_chat_member(message.chat.id, target_id, ChatPermissions(
            can_send_messages=True,
            can_send_audios=True,
            can_send_documents=True,
            can_send_photos=True,
            can_send_videos=True,
            can_send_video_notes=True,
            can_send_voice_notes=True,
            can_send_polls=True,
            can_send_other_messages=True,
            can_add_web_page_previews=True
        ))
        await bot.reply_to(message, f"🔊 User has been <b>unmuted</b>.", parse_mode='HTML')
    except Exception as e:
        await bot.reply_to(message, f"{pe('❌')} Failed to unmute user.")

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
    target_id = await get_target_user_id(message)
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
        await bot.reply_to(message, f"👑 User has been promoted to a <b>Full Admin</b>.", parse_mode='HTML')
    except Exception as e:
        await bot.reply_to(message, f"{pe('❌')} Failed to promote user. Check my permissions.")

# ==========================================
# MILESTONE TRACKER (CATCH-ALL)
# ==========================================
# यह फंक्शन ग्रुप में आने वाले हर मैसेज पर चलेगा (लेकिन मैच वाले कमांड्स को डिस्टर्ब नहीं करेगा)
@bot.message_handler(func=lambda message: True, content_types=['text', 'photo', 'video', 'document', 'sticker', 'animation', 'voice'])
async def handle_all_messages_for_milestones(message):
    chat_id = message.chat.id
    
    # Initialize count if group is new to the bot
    if chat_id not in chat_message_counts:
        chat_message_counts[chat_id] = 0
        
    chat_message_counts[chat_id] += 1
    current_count = chat_message_counts[chat_id]

    # Check if current message count hits a milestone
    if current_count in MILESTONES:
        congrats_msg = (
            f"🎉 <b>MILESTONE ACHIEVED!</b> 🎉\n\n"
            f"Amazing activity! This group has successfully reached <b>{current_count} messages</b>! 🚀🔥"
        )
        try:
            await bot.send_message(chat_id, congrats_msg, parse_mode='HTML')
        except Exception:
            pass