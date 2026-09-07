import re
import html
import asyncio
from telebot.types import ChatPermissions

# 🔥 Import bot and other essentials from solo.py 🔥
import solo
from solo import bot, db, pe

# ==========================================
# HELPER FUNCTIONS
# ==========================================
async def is_real_admin(chat_id: int, user_id: int) -> bool:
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
