import os
import re
import random
import secrets
import asyncio
import traceback
import io
import html
import pickle
import base64
import urllib.parse
import sys
from datetime import datetime, timedelta, timezone
from typing import List, Dict, Optional
from dataclasses import dataclass, field
from dotenv import load_dotenv

from telebot.async_telebot import AsyncTeleBot
from telebot.types import InlineKeyboardMarkup, InlineKeyboardButton, BotCommand, InputMediaPhoto

from motor.motor_asyncio import AsyncIOMotorClient

try:
    from PIL import Image, ImageDraw, ImageFont
    HAS_PIL = True
except ImportError:
    HAS_PIL = False

# ==========================================
# 1. SETUP & CONFIGURATION
# ==========================================
load_dotenv()
BOT_TOKEN = "8647892164:AAGxw9ygozWtmOHxK8vGPI7ZyDgpq0b4jDQ"

bot = AsyncTeleBot(BOT_TOKEN, parse_mode='HTML') 
bot_username = ""
BOT_ID = 0  

ROOT_ADMIN_ID = 7691071175
DYNAMIC_ADMINS = set() 

LOG_CHANNEL_ID = -1004357149492   
SCORE_CHANNEL_ID = -1004444723491 

DB_USER = urllib.parse.quote_plus("Cricket_231")
DB_PASS = urllib.parse.quote_plus("Rohit1616@")
MONGO_URI = f"mongodb+srv://{DB_USER}:{DB_PASS}@zolmdho.mongodb.net/?retryWrites=true&w=majority&appName=Cluster0"

mongo_client = AsyncIOMotorClient(MONGO_URI, serverSelectionTimeoutMS=5000)
db = mongo_client.premium_cricket_db

os.makedirs('media', exist_ok=True)
GLOBAL_COMMENTARY = False
GLOBAL_COMMENTARY_LANG = 'en'  # Nayi line

MEDIA_PATH_CACHE = {}
FILE_ID_CACHE = {}
KNOWN_CHATS_CACHE = set()

def get_media_path(filename: str) -> Optional[str]:
    if filename in MEDIA_PATH_CACHE: 
        return MEDIA_PATH_CACHE[filename]
        
    paths_to_check = [
        os.path.join(os.getcwd(), filename),
        os.path.join(os.getcwd(), 'media', filename),
        f"/storage/emulated/0/{filename}",
        f"/storage/emulated/0/media/{filename}",
        f"/storage/emulated/0/Download/{filename}"
    ]
    for p in paths_to_check:
        if os.path.exists(p):
            MEDIA_PATH_CACHE[filename] = p
            return p
    return None

PREMIUM_EMOJIS = {
    "🚫": "5039671744172917707", "🔁": "6030657343744644592", "🔄": "6030657343744644592",
    "⏳": "6194961953308283021", "⏱": "5382194935057372936", "⏱️": "5382194935057372936",
    "☠️": "5042167377869932162", "🔓": "6138966635014263327", "🔒": "6138875036246742091",
    "🤖": "6030400221232501136", "🤝": "4976940882071651344", "🛑": "5404756935134159738",
    "🏀": "5935847413859225147", "0️⃣": "5305749482170758709", "🎁": "5460860009862668155",
    "🛒": "5143290574673019778", "💼": "5967389567781703494", "📢": "6138918432596301845",
    "📭": "5352896944496728039", "🖋": "5839380580080293813", "📝": "5839380580080293813",
    "💸": "6278057926829542921", "👑": "5805553606635559688", "🔵": "5915622077854913640",
    "😔": "6255726523546868863", "⚠️": "5039665997506675838", "👎": "5121063440311386962",
    "🌎": "5224450179368767019", "👤": "5902335789798265487", "😎": "5235684778727974441",
    "🧬": "5438365861679213990", "📈": "5884366771913233289", "📊": "5028746137645876535",
    "🎮": "5042290883949495533", "🏆": "5938413566624272793", "🎖️": "5893376775781617954",
    "🏏": "5134492845268272173", "🏃": "5377589458805741988", "⚡️": "5085022089103016925",
    "💥": "5465250797879057135", "⭐️": "5053473385355412667", "🎯": "6032949275732742941",
    "🪙": "5145750530076706012", "✅": "4976940882071651344", "🧸": "5206502842478638898", 
    "❤️": "5406926593698312391"
}
THUMBS_UP_EMOJIS = ['<tg-emoji emoji-id="5073456536743838369">👍</tg-emoji>']

def pe(emoji_char: str) -> str:
    eid = PREMIUM_EMOJIS.get(emoji_char)
    if eid: 
        return f'<tg-emoji emoji-id="{eid}">{emoji_char}</tg-emoji>'
    return emoji_char

async def _send_log_task(text: str):
    if not str(LOG_CHANNEL_ID).startswith("-100"): 
        return
    try: 
        await bot.send_message(LOG_CHANNEL_ID, f"📝 <b>BOT LOG:</b>\n{text}", parse_mode='HTML')
    except Exception as e: 
        print(f"Log Error: {e}")

def send_log(text: str): 
    try: 
        loop = asyncio.get_running_loop()
        loop.create_task(_send_log_task(text))
    except Exception: 
        pass

# ==========================================
# 2. PERMISSIONS & MONGODB FUNCTIONS
# ==========================================
def is_owner(user_id: int) -> bool: 
    return user_id == ROOT_ADMIN_ID

def is_bot_admin(user_id: int) -> bool: 
    return user_id == ROOT_ADMIN_ID or user_id in DYNAMIC_ADMINS

async def is_group_admin(chat_id: int, user_id: int) -> bool:
    try:
        m = await bot.get_chat_member(chat_id, user_id)
        return m.status in ['administrator', 'creator']
    except Exception: 
        return False

async def check_owner_access(message) -> bool:
    if is_owner(message.from_user.id): 
        return True
    try: 
        await bot.reply_to(message, f"{pe('❌')} <b>Only Owner can use this command.</b>")
    except Exception: 
        pass
    return False

async def check_bot_admin_access(message) -> bool:
    if is_bot_admin(message.from_user.id): 
        return True
    try: 
        await bot.reply_to(message, f"{pe('❌')} <b>You have no access.</b>")
    except Exception: 
        pass
    return False

async def get_group_link(chat_id: int) -> Optional[str]:
    try:
        chat = await bot.get_chat(chat_id)
        if chat.username: 
            return f"https://t.me/{chat.username}"
        return await bot.export_chat_invite_link(chat_id)
    except Exception: 
        return None

async def init_db():
    try:
        admins = await db.bot_admins.find().to_list(length=None)
        for adm in admins: 
            DYNAMIC_ADMINS.add(adm["user_id"])
    except Exception as e: 
        print(f"MongoDB Init Error: {e}")

async def track_chat(chat_id: int, chat_type: str):
    try: 
        await db.known_chats.update_one({"chat_id": chat_id}, {"$set": {"chat_id": chat_id, "chat_type": chat_type}}, upsert=True)
    except Exception: 
        pass

def run_safe_track(message):
    async def _track():
        try:
            if message.from_user and message.from_user.username:
                await db.user_map.update_one(
                    {"id": message.from_user.id}, 
                    {"$set": {"firstName": message.from_user.first_name, "username": message.from_user.username}}, 
                    upsert=True
                )
            chat_id = message.chat.id
            if chat_id not in KNOWN_CHATS_CACHE:
                KNOWN_CHATS_CACHE.add(chat_id)
                await track_chat(chat_id, message.chat.type)
            if message.text and message.text.startswith('/'):
                send_log(f"Command <code>{html.escape(message.text)}</code> used by <a href='tg://user?id={message.from_user.id}'>{html.escape(message.from_user.first_name)}</a> in Chat <code>{chat_id}</code>")
        except Exception: 
            pass
    asyncio.create_task(_track())

async def add_bot_admin(user_id: int) -> bool:
    if await db.bot_admins.find_one({"user_id": user_id}): 
        return False
    await db.bot_admins.insert_one({"user_id": user_id})
    DYNAMIC_ADMINS.add(user_id)
    return True

async def remove_bot_admin(user_id: int) -> bool:
    res = await db.bot_admins.delete_one({"user_id": user_id})
    if res.deleted_count > 0: 
        if user_id in DYNAMIC_ADMINS: 
            DYNAMIC_ADMINS.remove(user_id)
        return True
    return False

# ==========================================
# 3. STATS & SAVED DATA
# ==========================================
async def get_stats(user_id: int, view_type: str) -> Optional[dict]:
    u = await db.player_stats.find_one({"user_id": user_id})
    if not u: 
        return None

    if "matches" in u and "solo" not in u:
        u["solo"] = {k: v for k, v in u.items() if k not in ["_id", "user_id", "coins", "teddy_count", "heart_count", "username", "first_name", "booster_expiry", "active_theme", "unlocked_themes"]}

    if view_type in ['solo', 'tour', 'team']:
        stats = u.get(view_type, {})
    else:
        stats = {}
        solo_s = u.get('solo', {})
        tour_s = u.get('tour', {})
        team_s = u.get('team', {})
        for key in ["matches", "motms", "wins", "losses", "total_runs", "total_balls", "total_fours", "total_sixes", "ducks", "fifties", "hundreds", "total_wickets", "total_bowling_balls", "total_runs_conceded"]:
            stats[key] = solo_s.get(key, 0) + tour_s.get(key, 0) + team_s.get(key, 0)
        stats["highest_score"] = max(solo_s.get("highest_score", 0), tour_s.get("highest_score", 0), team_s.get("highest_score", 0))
        stats["form"] = solo_s.get("form", [])

    stats['user_id'] = u.get('user_id')
    stats['username'] = u.get('username')
    stats['first_name'] = u.get('first_name')
    stats['active_theme'] = u.get('active_theme', 'default')
    return stats

async def update_stats_mongo(summary: dict, game_type: str):
    try:
        for p in summary['players']:
            u_doc = await db.player_stats.find_one({"user_id": p['id']})
            if not u_doc: 
                u_doc = {"user_id": p['id'], "coins": 0, "teddy_count": 0, "heart_count": 0, "username": "", "first_name": "", "active_theme": "default", "unlocked_themes": ["default"]}

            if "matches" in u_doc and "solo" not in u_doc:
                u_doc["solo"] = {k: v for k, v in u_doc.items() if k not in ["_id", "user_id", "coins", "teddy_count", "heart_count", "username", "first_name", "booster_expiry", "active_theme", "unlocked_themes"]}

            u_doc['username'] = p['username'] or u_doc.get('username', '')
            u_doc['first_name'] = p['first_name'] or u_doc.get('first_name', '')

            mode_stats = u_doc.get(game_type, {
                "matches": 0, "motms": 0, "wins": 0, "losses": 0, "form": [],
                "highest_score": 0, "total_runs": 0, "total_balls": 0, "total_fours": 0, "total_sixes": 0,
                "ducks": 0, "fifties": 0, "hundreds": 0, "total_wickets": 0, "total_bowling_balls": 0,
                "total_runs_conceded": 0
            })

            mode_stats["matches"] += 1
            won = (p['id'] == summary['winnerId'])
            if won: 
                mode_stats["wins"] += 1
                mode_stats["form"] = (['W'] + mode_stats.get("form", []))[:5]
            else: 
                mode_stats["losses"] += 1
                mode_stats["form"] = (['L'] + mode_stats.get("form", []))[:5]

            if p['id'] == summary['motmId']: 
                mode_stats["motms"] += 1
            mode_stats["highest_score"] = max(mode_stats.get("highest_score", 0), p['runs'])
            mode_stats["total_runs"] += p['runs']
            mode_stats["total_balls"] += p['balls']
            mode_stats["total_fours"] += p['fours']
            mode_stats["total_sixes"] += p['sixes']
            
            if p['runs'] == 0 and p['balls'] > 0: 
                mode_stats["ducks"] += 1
            if 50 <= p['runs'] < 100: 
                mode_stats["fifties"] += 1
            if p['runs'] >= 100: 
                mode_stats["hundreds"] += 1
                
            mode_stats["total_wickets"] += p['wickets']
            mode_stats["total_bowling_balls"] += p.get('bowling_balls', 0)
            mode_stats["total_runs_conceded"] += p.get('bowling_runs', 0)

            u_doc[game_type] = mode_stats

            earned = p.get('coins_earned', 0)
            if earned > 0:
                expiry = u_doc.get("booster_expiry")
                if expiry and expiry.replace(tzinfo=timezone.utc) > datetime.now(timezone.utc):
                    earned *= 2
                u_doc["coins"] = u_doc.get("coins", 0) + earned
                await db.coin_history.insert_one({"user_id": p['id'], "amount": earned, "reason": f"Match Earnings ({game_type})", "created_at": datetime.now(timezone.utc)})

            await db.player_stats.update_one({"user_id": p['id']}, {"$set": u_doc}, upsert=True)
    except Exception as e:
        print(f"Stats Error: {e}")

async def get_user_balance(user_id: int):
    u = await db.player_stats.find_one({"user_id": user_id})
    if not u: 
        return 0, 0, 0
    return u.get("coins", 0), u.get("teddy_count", 0), u.get("heart_count", 0)

async def add_coins(user_id: int, amount: int, reason: str):
    await db.player_stats.update_one({"user_id": user_id}, {"$inc": {"coins": amount}}, upsert=True)
    await db.coin_history.insert_one({"user_id": user_id, "amount": amount, "reason": reason, "created_at": datetime.now(timezone.utc)})

async def deduct_coins(user_id: int, amount: int) -> bool:
    u = await db.player_stats.find_one({"user_id": user_id})
    if not u or u.get("coins", 0) < amount: 
        return False
    await db.player_stats.update_one({"user_id": user_id}, {"$inc": {"coins": -amount}})
    await db.coin_history.insert_one({"user_id": user_id, "amount": -amount, "reason": "Shop Purchase / Penalty", "created_at": datetime.now(timezone.utc)})
    return True

async def process_admin_buy(user_id: int, item: str, action: str) -> bool:
    if action == 'app':
        if item == 'booster':
            await db.player_stats.update_one({"user_id": user_id}, {"$set": {"booster_expiry": datetime.now(timezone.utc) + timedelta(days=1)}})
            await db.coin_history.insert_one({"user_id": user_id, "amount": 0, "reason": "Purchase Approved: 2x Coin Booster", "created_at": datetime.now(timezone.utc)})
        elif item.endswith('_theme'):
            theme_name = item.replace('_theme', '')
            await db.player_stats.update_one({"user_id": user_id}, {"$addToSet": {"unlocked_themes": theme_name}})
            await db.player_stats.update_one({"user_id": user_id}, {"$set": {"active_theme": theme_name}})
            await db.coin_history.insert_one({"user_id": user_id, "amount": 0, "reason": f"Purchase Approved: {theme_name.capitalize()} Theme", "created_at": datetime.now(timezone.utc)})
        else:
            field = "teddy_count" if item == 'teddy' else "heart_count"
            await db.player_stats.update_one({"user_id": user_id}, {"$inc": {field: 1}})
            await db.coin_history.insert_one({"user_id": user_id, "amount": 0, "reason": f"Purchase Approved: {item}", "created_at": datetime.now(timezone.utc)})
    elif action == 'rej':
        refund = 3000 if item == 'booster' else (10000 if item.endswith('_theme') else GIFT_CONFIG['amount'])
        await db.player_stats.update_one({"user_id": user_id}, {"$inc": {"coins": refund}})
        await db.coin_history.insert_one({"user_id": user_id, "amount": refund, "reason": f"Refund: {item} Rejected", "created_at": datetime.now(timezone.utc)})
    return True

async def pause_and_save(chat_id: int, obj, is_tour=False) -> str:
    code = ("TR-" if is_tour else "GM-") + "".join(random.choices("ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789", k=6))
    if not is_tour:
        t1 = getattr(obj, 'lobby_timer_task', None)
        t2 = getattr(obj, 'bowler_timer_task', None)
        t3 = getattr(obj, 'batter_timer_task', None)
        obj.lobby_timer_task = None
        obj.bowler_timer_task = None
        obj.batter_timer_task = None
        
    pickled = base64.b64encode(pickle.dumps(obj)).decode('utf-8')
    
    if not is_tour:
        obj.lobby_timer_task = t1
        obj.bowler_timer_task = t2
        obj.batter_timer_task = t3

    await db.saved_sessions.delete_many({"chat_id": chat_id})
    await db.saved_sessions.insert_one({
        "chat_id": chat_id, "session_type": 'tour' if is_tour else 'game',
        "state_data": pickled, "resume_code": code, "created_at": datetime.now(timezone.utc)
    })
    return code

async def load_and_resume(code: str, session_type: str):
    row = await db.saved_sessions.find_one({"resume_code": code, "session_type": session_type})
    if not row: 
        return None
    obj = pickle.loads(base64.b64decode(row["state_data"]))
    await db.saved_sessions.delete_one({"_id": row["_id"]})
    return obj

# ==========================================
# 4. GAME TYPES & STATE MANAGEMENT
# ==========================================
@dataclass
class Player:
    id: int
    username: str
    first_name: str
    runs: int = 0
    balls: int = 0
    fours: int = 0
    sixes: int = 0
    is_out: bool = False
    is_eliminated: bool = False
    history: List[str] = field(default_factory=list) 

@dataclass
class Game:
    chat_id: int
    status: str
    host_id: int
    is_special: bool
    created_at: datetime
    players: List[Player] = field(default_factory=list)
    batting_order: List[int] = field(default_factory=list)
    current_batter_idx: int = 0
    pending_bat: Optional[int] = None
    pending_bowl: Optional[int] = None
    awaiting_bat: bool = False
    lobby_message_id: Optional[int] = None
    group_link: Optional[str] = None
    over_balls: Optional[int] = None
    current_over_zeros: int = 0
    commentary_enabled: bool = True
    commentary_lang: str = 'en'
    bowler_list: List[int] = field(default_factory=list)
    bowler_idx: int = 0
    current_over_balls: int = 0
    wickets_by_bowler: Dict[int, int] = field(default_factory=dict)
    bowling_balls: Dict[int, int] = field(default_factory=dict)
    bowling_runs: Dict[int, int] = field(default_factory=dict)
    milestones_sent: Dict[str, bool] = field(default_factory=dict)

    bowler_timeout_count: Dict[int, int] = field(default_factory=dict)
    batter_timeout_count: Dict[int, int] = field(default_factory=dict)
    bowler_history: Dict[int, List[int]] = field(default_factory=dict)
    pending_bowl_msg_id: Optional[int] = None
    free_hit: bool = False

    is_tour_match: bool = False
    tour_group_name: str = ""
    is_bot_match: bool = False
    lobby_timer_task: Optional[asyncio.Task] = None
    bowler_timer_task: Optional[asyncio.Task] = None
    batter_timer_task: Optional[asyncio.Task] = None
    is_processing_shot: bool = False 
    spam_free: bool = False

@dataclass
class Tour:
    chat_id: int
    status: str = 'open'
    name: str = "Stars Special Tour"
    groups: Dict[str, List[Player]] = field(default_factory=dict)
    points: Dict[int, int] = field(default_factory=dict)
    runs: Dict[int, int] = field(default_factory=dict)
    wickets: Dict[int, int] = field(default_factory=dict)

@dataclass
class AIGame:
    user_id: int
    diff: str = 'normal'
    state: str = 'diff'
    msg_id: int = 0
    user_toss: str = ''
    innings: int = 1
    user_batting: bool = True
    u_runs: int = 0
    u_balls: int = 0
    ai_runs: int = 0
    ai_balls: int = 0
    target: int = -1
    history: List[str] = field(default_factory=list)
    last_update: datetime = field(default_factory=lambda: datetime.now(timezone.utc))

games: Dict[int, Game] = {}
tours: Dict[int, Tour] = {}
ban_map: Dict[int, datetime] = {}
ai_games: Dict[int, AIGame] = {}
BAN_DURATION = timedelta(minutes=5) 

def is_other_game_active(chat_id: int) -> bool:
    if chat_id in games or chat_id in tours: 
        return True
    try:
        team_mod = sys.modules.get('team')
        if team_mod and chat_id in team_mod.team_matches: 
            return True
    except Exception: 
        pass
    return False

def is_user_in_any_group(tour: Tour, user_id: int) -> Optional[str]:
    for g_name, players in tour.groups.items():
        for p in players:
            if p.id == user_id: 
                return g_name
    return None

GIFT_CONFIG = {"status": "on", "amount": 10000}
WAITING_FOR_GIFT_AMOUNT = set()
WAITING_FOR_ADS = set()
TOUR_SETUP_STATE = {}

def get_game(chat_id: int) -> Optional[Game]: 
    return games.get(chat_id)

def set_game(chat_id: int, game: Game): 
    games[chat_id] = game

def delete_game(chat_id: int):
    game = games.get(chat_id)
    if game:
        if getattr(game, 'lobby_message_id', None):
            try: 
                asyncio.create_task(bot.unpin_chat_message(chat_id, game.lobby_message_id))
            except Exception: 
                pass
        if getattr(game, 'lobby_timer_task', None): 
            game.lobby_timer_task.cancel()
        if getattr(game, 'bowler_timer_task', None): 
            game.bowler_timer_task.cancel()
        if getattr(game, 'batter_timer_task', None): 
            game.batter_timer_task.cancel()
    games.pop(chat_id, None)

def has_game(chat_id: int) -> bool: 
    return chat_id in games

def is_banned(user_id: int) -> bool:
    until = ban_map.get(user_id)
    if not until: 
        return False
    if datetime.now(timezone.utc) >= until: 
        del ban_map[user_id]
        return False
    return True

def ban_user(user_id: int) -> datetime:
    until = datetime.now(timezone.utc) + BAN_DURATION
    ban_map[user_id] = until
    return until

def get_active_game_for_bowler(user_id: int) -> Optional[Game]:
    for g in games.values():
        if g.status == 'playing':
            bl = get_bowler(g)
            if bl and bl.id == user_id:
                return g
    return None

# ==========================================
# 5. MEDIA STRINGS & HINDI COMMENTARY
# ==========================================
RUN_FILES = {
    0: ['zero.mp4', 'zero2.mp4', 'zero3.mp4'], 1: ['one.mp4', 'one2.mp4', 'one3.mp4'], 
    2: ['two.mp4', 'two2.mp4', 'two3.mp4'], 3: ['three.mp4', 'three2.mp4', 'three3.mp4'], 
    4: ['four.mp4', 'four2.mp4', 'four3.mp4'], 5: ['five.mp4', 'five2.mp4', 'five3.mp4'], 
    6: ['six.mp4', 'six2.mp4', 'six3.mp4']
}
OUT_FILES = ['out.mp4', 'out2.mp4', 'out3.mp4']

def random_run_file(runs: int) -> str: 
    return secrets.choice(RUN_FILES.get(runs, ['one.mp4']))
def random_out_file() -> str: 
    return secrets.choice(OUT_FILES)

RUN_CAPTIONS = {
    0: ['Solid defense! A well-respected dot ball.', 'No run! Pressure building up on the batter.'],
    1: ['Quick single! Excellent strike rotation.', 'Pushed into the gap for a single.'],
    2: ['Pushed for two! Great running between the wickets.', 'Excellent fielding, but they comfortably get two!'],
    3: ['Brilliant placement! Three runs added to the total.', 'Running hard! They convert ones into threes!'],
    4: ['FOUR! Smashed away to the boundary line!', 'What a shot! Finds the gap flawlessly for a boundary.'],
    5: ['Five runs! The fielding side is in absolute chaos!', 'Incredible running and overthrows! 5 runs total!'],
    6: ['SIX! Massive strike, into the stands!', 'Out of the park! Pure power and timing for a maximum!'],
}
OUT_CAPTIONS = ['OUT! The bowler strikes, absolute beauty of a delivery!', 'WICKET! The stumps are rattled, batter has to walk back!']

COMMENTARY = {
    'en': {
        0: ['Batter shows patience, perfectly defends.', 'A dot ball! The batter looked clueless.', 'No run! Bowler is dominating.'],
        1: ['Finds the gap and takes a quick single.', 'Good rotation of strike.', 'Tapped and run. 1 run.'],
        2: ['Excellent call, they scramble for a double.', 'Good placement allows two easily.', 'Fielders chasing shadows! 2 runs.'],
        3: ['Splendid shot, chased down for three.', 'Great athleticism shown for those three runs.'],
        4: ['Pierces the field! A magnificent boundary.', 'Smacked! That went like a tracer bullet for four!', 'Bowler punished for bad line! FOUR!'],
        5: ['Absolute disaster in the field, five runs.', 'Pressure tactic works, 5 runs added!'],
        6: ['Stand and deliver! Miles up in the air.', 'Out of the galaxy! That ball needs a passport!', 'BOMBASTIC SIX! Bowler is in tears.']
    },
    'hi': {
        0: ['गोटे मुँह में आ गए थे! बच गया... शानदार डिफेंस।', 'डॉट बॉल! बॉलर ने पूरी तरह चकमा दे दिया।', 'खाता नहीं खुल रहा, बॉलर भारी पड़ रहा है!'],
        1: ['हल्के हाथ से खेला और चतुराई से सिंगल निकाला।', 'स्ट्राइक रोटेट कर रहे हैं, स्मार्ट प्ले।', 'एक रन चुरा लिया!'],
        2: ['तेज़ दौड़! फील्डर देखते रह गए और दो रन निकाल लिए।', 'क्या रनिंग है भाई, चीता फेल!', 'गैप में धकेला और आसानी से दो रन पूरे किए।'],
        3: ['बेहतरीन प्लेसमेंट, तीन रन भाग कर पूरे किए!', 'फिटनेस का बेहतरीन प्रदर्शन, 3 रन मिले।'],
        4: ['FOUR! फील्डर के पास कोई मौका नहीं, शानदार चौका!', 'बाप रे बाप! क्या चाबुक शॉट था, चार रन।', 'बॉलर की गलती और सीधा बाउंड्री के पार!'],
        5: ['पाँच रन! फील्डिंग साइड पूरी तरह घबरा गई है।', 'ओवरथ्रो का पूरा फायदा, फ्री के 5 रन मिले!'],
        6: ['SIX! गेंद सीधा चाँद पर! बॉलर रो रहा है।', 'आसमान को चूमता हुआ लाजवाब छक्का!', 'स्टेडियम के बाहर! क्या ताक़त है इस शॉट में!']
    }
}

def run_caption(r: int) -> str: 
    return secrets.choice(RUN_CAPTIONS.get(r, [f"{r} Runs!"]))
    
def out_caption() -> str: 
    return secrets.choice(OUT_CAPTIONS)

def ball_commentary(runs: int, lang: str) -> str: 
    return secrets.choice(COMMENTARY.get(lang, COMMENTARY['en']).get(runs, [f"{runs} runs!"]))
    
def out_commentary(lang: str) -> str: 
    if lang == 'hi': 
        return "गिल्ली उड़ गई! बॉलर ने पूरी तरह चकमा दे दिया। OUT!"
    return "The bowler completely bamboozled the batter! WICKET!"

async def fetch_pfp(user_id: int) -> Optional[bytes]:
    try:
        photos = await bot.get_user_profile_photos(user_id, limit=1)
        if photos.total_count > 0:
            file_info = await bot.get_file(photos.photos[0][-1].file_id)
            downloaded_file = await bot.download_file(file_info.file_path)
            return downloaded_file
    except Exception as e: 
        print(f"PFP Fetch Error: {e}")
    return None

# ==========================================
# 6. DATA FORMATTERS & SCORECARDS
# ==========================================
def display_name(p: Player) -> str: 
    return f"@{p.username}" if p.username else p.first_name
    
def mention_user(p: Player) -> str: 
    return f'<a href="tg://user?id={p.id}">{html.escape(display_name(p))}</a>'

def get_player(game: Game, user_id: int) -> Optional[Player]: 
    return next((p for p in game.players if p.id == user_id), None)
    
def get_batter(game: Game) -> Optional[Player]:
    if game.current_batter_idx < len(game.batting_order): 
        return get_player(game, game.batting_order[game.current_batter_idx])
    return None
    
def get_bowler(game: Game) -> Optional[Player]:
    if not game.bowler_list: 
        return None
    return get_player(game, game.bowler_list[game.bowler_idx % len(game.bowler_list)])
    
def build_bowler_list(game: Game) -> List[int]:
    if game.current_batter_idx >= len(game.batting_order): 
        return []
    batter_id = game.batting_order[game.current_batter_idx]
    
    others = []
    # 🔥 FIX: Bowling order is strictly BOTTOM to TOP (sequence wise)
    for uid in reversed(game.batting_order):
        if uid == batter_id:
            continue
        p = get_player(game, uid)
        
        # 🔥 YAHAN FIX KIYA HAI: is_out hata diya, taaki out hua player bhi bowling kar sake!
        if p and not getattr(p, 'is_eliminated', False):
            others.append(uid)
            
    return others

def live_score_text(game: Game) -> str:
    mode_name = "TOUR SCORECARD" if game.is_special else "SOLO SCORECARD"
    overs_txt = f"{game.over_balls} Balls/Over" if game.over_balls else "6 Balls/Over"
    if getattr(game, 'is_bot_match', False): 
        mode_name = "GROUP 1v1 vs BOT"
    if game.over_balls == 9999: 
        overs_txt = "Unlimited Overs"
    
    header = f"{pe('🏏')} <b>{mode_name}</b>\n━━━━━━━━━━━━━━\n{pe('🎯')} {overs_txt}  •  Players: {len(game.players)}\n━━━━━━━━━━━━━━\n\n"

    body = ""
    for idx, p in enumerate(game.players):
        marker = ""
        if get_batter(game) and p.id == get_batter(game).id: 
            marker = f"{pe('🏏')} "
        elif get_bowler(game) and p.id == get_bowler(game).id: 
            marker = f"{pe('🎯')} "

        host_mark = " †" if p.id == game.host_id else ""
        elim_mark = " (Eliminated)" if p.is_eliminated else ""
        sr = f"{(p.runs / max(1, p.balls)) * 100:.1f}"
        
        # 🔥 FIX: Bowling runs, balls aur economy add kar diya 🔥
        b_balls = game.bowling_balls.get(p.id, 0)
        b_runs = game.bowling_runs.get(p.id, 0)
        b_wkts = game.wickets_by_bowler.get(p.id, 0)
        eco = f"{(b_runs / max(1, b_balls)) * 6:.1f}"
        
        history_str = " • ".join(p.history) if p.history else "No balls played"
        name_display = f"{marker}{html.escape(p.first_name)}{host_mark}{elim_mark}"

        body += f"{idx+1}.  {name_display}\n"
        body += f"┣ Bat: {p.runs}({p.balls}) | SR: {sr}\n"
        body += f"┣ Bowl: {b_wkts}W | {b_runs}R | {b_balls}b | Eco: {eco}\n"
        body += f"┗ {history_str}\n\n"

    footer = "━━━━━━━━━━━━━━\n"
    curr_bat = get_batter(game)
    curr_bowl = get_bowler(game)
    bat_name = (html.escape(curr_bat.first_name) + (" †" if curr_bat.id == game.host_id else "")) if curr_bat else "—"
    bowl_name = (html.escape(curr_bowl.first_name) + (" †" if curr_bowl.id == game.host_id else "")) if curr_bowl else "—"
    footer += f"{pe('🏏')} Bat: {bat_name}\n{pe('🎯')} Bowl: {bowl_name}"

    return header + body + footer

def generate_stats_card_image(s: dict, game_type: str, theme: str = "default", pfp_bytes: bytes = None) -> Optional[io.BytesIO]:
    if not HAS_PIL: 
        return None
    try:
        bg_path = get_media_path(f"{theme}_theme.jpg") or get_media_path(f"{theme}_theme.png")
        if not bg_path: 
            bg_path = get_media_path(f"{theme}.jpg") or get_media_path(f"{theme}.png")
        
        custom_loaded = False
        if bg_path:
            try:
                width, height = 1280, 720
                img = Image.open(bg_path).convert('RGB').resize((width, height))
                custom_loaded = True
            except Exception: 
                pass
            
        if not custom_loaded:
            width, height = 1280, 720
            bg_color = (242, 246, 250)
            line_color = (130, 170, 240)
            text_dark = (20, 30, 50)
            text_blue = (50, 130, 240)
            box_bg = (255, 255, 255)
            box_border = (180, 210, 245)
            img = Image.new('RGB', (width, height), color=bg_color)
            draw = ImageDraw.Draw(img)

            try:
                f_name = ImageFont.truetype("DejaVuSansMono-Bold.ttf", 65)
                f_title = ImageFont.truetype("DejaVuSansMono-Bold.ttf", 45)
                f_id = ImageFont.truetype("DejaVuSansMono-Bold.ttf", 35)
                f_box_val = ImageFont.truetype("DejaVuSansMono-Bold.ttf", 40)
                f_box_title = ImageFont.truetype("DejaVuSansMono-Bold.ttf", 22)
            except:
                f_name = f_title = f_id = f_box_val = f_box_title = ImageFont.load_default()

            draw.line([(0, 180), (100, 180)], fill=line_color, width=4)
            draw.line([(850, 100), (1280, 100)], fill=line_color, width=4)
            draw.line([(0, height-60), (width, height-60)], fill=line_color, width=2)

            if pfp_bytes:
                try:
                    pfp_img = Image.open(io.BytesIO(pfp_bytes)).convert("RGBA")
                    pfp_img = pfp_img.resize((200, 200))
                    mask = Image.new("L", (200, 200), 0)
                    draw_mask = ImageDraw.Draw(mask)
                    draw_mask.ellipse((0, 0, 200, 200), fill=255)
                    
                    draw.ellipse([(94, 64), (306, 276)], fill=text_blue) 
                    img.paste(pfp_img, (100, 70), mask)
                except: 
                    pass
            else:
                draw.ellipse([(94, 64), (306, 276)], fill=text_blue)
                draw.ellipse([(100, 70), (300, 270)], fill=(200, 200, 200))

            name = s.get('username') or s.get('first_name', 'Player')
            draw.text((340, 100), f"@{name}".upper()[:15], font=f_name, fill=text_dark)
            draw.text((340, 190), f"{game_type.upper()} CAREER STATS", font=f_title, fill=text_blue)
            draw.text((1200, 120), f"ID: {s.get('user_id', 'N/A')}", font=f_id, fill=text_dark, anchor="rm")

            box_w = 260; box_h = 100
            x_start = 60; padding = 30
            y1 = 350; y2 = 480

            def draw_box(col, row_y, title, val):
                x = x_start + (col * (box_w + padding))
                try: 
                    draw.rounded_rectangle([(x, row_y), (x+box_w, row_y+box_h)], radius=12, fill=box_bg, outline=box_border, width=2)
                except AttributeError: 
                    draw.rectangle([(x, row_y), (x+box_w, row_y+box_h)], fill=box_bg, outline=box_border, width=2)
                draw.text((x + box_w//2, row_y + 30), title, font=f_box_title, fill=text_dark, anchor="mm")
                draw.text((x + box_w//2, row_y + 70), str(val), font=f_box_val, fill=text_blue, anchor="mm")

            matches = s.get('matches', 0)
            runs = s.get('total_runs', 0)
            balls = s.get('total_balls', 0)
            sr = f"{(runs / max(1, balls)) * 100:.1f}"
            wkts = s.get('total_wickets', 0)
            b_balls = s.get('total_bowling_balls', 0)
            b_runs = s.get('total_runs_conceded', 0)
            eco = f"{(b_runs / max(1,b_balls)) * 6:.2f}"
            high = s.get('highest_score', 0)
            perf = runs + (wkts * 20) + (s.get('motms', 0) * 30)

            draw_box(0, y1, "TOTAL MATCHES", matches)
            draw_box(1, y1, "TOTAL RUNS", runs)
            draw_box(2, y1, "STRIKE RATE", sr)
            draw_box(3, y1, "TOTAL WICKETS", wkts)
            draw_box(0, y2, "ECONOMY", eco)
            draw_box(1, y2, "HIGHEST SCORE", high)
            draw_box(2, y2, "MOTM AWARDS", s.get('motms', 0))
            draw_box(3, y2, "RATING", perf)
            
            draw.text((1200, height-30), "Stars Solo ✨", font=f_id, fill=text_blue, anchor="rm")

            buf = io.BytesIO(); img.save(buf, format='PNG'); buf.seek(0)
            return buf

        buf = io.BytesIO(); img.save(buf, format='PNG'); buf.seek(0)
        return buf
    except Exception as e:
        print("Stats card err:", e)
        return None

def generate_scoreboard_image(game: Game) -> Optional[io.BytesIO]:
    if not HAS_PIL: 
        return None
    try:
        width = 950
        height = 500 + (len(game.players) * 180)
        img = Image.new('RGB', (width, height), color=(8, 13, 17))
        draw = ImageDraw.Draw(img)
        try:
            f_xl = ImageFont.truetype("DejaVuSansMono-Bold.ttf", 56) 
            f_l = ImageFont.truetype("DejaVuSansMono-Bold.ttf", 44)
            f_m = ImageFont.truetype("DejaVuSansMono.ttf", 36)
            f_s = ImageFont.truetype("DejaVuSansMono.ttf", 30)
        except:
            f_xl = f_l = f_m = f_s = ImageFont.load_default()

        title = f"[ ] {game.tour_group_name.upper()} FINAL SCORE [ ]" if getattr(game, 'is_special', False) else "[ ] SOLO FINAL SCORE [ ]"
        
        draw.text((width//2, 60), title, font=f_xl, fill=(88, 255, 33), anchor="mm") 
        draw.line([(50, 130), (width-50, 130)], fill=(255, 33, 170), width=4) 

        y = 170
        for p in game.players:
            sr = f"{(p.runs / max(1, p.balls)) * 100:.1f}"
            b_balls = game.bowling_balls.get(p.id, 0)
            b_wkts = game.wickets_by_bowler.get(p.id, 0)
            b_runs = game.bowling_runs.get(p.id, 0)
            eco = f"{(b_runs / max(1, b_balls)) * 6:.1f}"
            name_str = f"@{p.username}"[:18] if p.username else p.first_name[:18]
            if getattr(p, 'is_eliminated', False): 
                name_str += " (OUT)"
            if p.id == game.host_id: 
                name_str += " †"

            draw.text((50, y), name_str, font=f_l, fill=(255, 255, 255) if not getattr(p, 'is_eliminated', False) else (150,150,150))
            draw.text((width-50, y), f"{p.runs} ({p.balls})", font=f_l, fill=(255, 170, 0), anchor="rm") 
            draw.text((50, y+60), f"Bat: 4s: {p.fours} | 6s: {p.sixes} | SR: {sr}", font=f_s, fill=(200, 200, 200))
            draw.text((50, y+100), f"Bowl: {b_balls}b | {b_wkts}W | {b_runs}R | Eco: {eco}", font=f_s, fill=(200, 200, 200))
            y += 180

        draw.line([(50, y), (width-50, y)], fill=(255, 33, 170), width=4)
        y += 50
        
        total_runs = sum(p.runs for p in game.players)
        total_balls = sum(p.balls for p in game.players)
        overs_str = f"{total_balls // 6}.{total_balls % 6}"

        orange_cap = sorted(game.players, key=lambda x: x.runs, reverse=True)[0] if game.players else None
        wkts_list = sorted([(get_player(game, k), v) for k, v in game.wickets_by_bowler.items() if get_player(game, k)], key=lambda x: x[1], reverse=True)
        purple_cap = wkts_list[0] if wkts_list else None

        best_score = -1
        motm = None
        for p in game.players:
            score = p.runs + (game.wickets_by_bowler.get(p.id, 0) * 30)
            if score > best_score: 
                best_score = score
                motm = p

        mn = f"@{motm.username}"[:15] if motm and motm.username else (motm.first_name[:15] if motm else "—")
        ocn = f"@{orange_cap.username}"[:15] if orange_cap and orange_cap.username else (orange_cap.first_name[:15] if orange_cap else "—")
        pcn = f"@{purple_cap[0].username}"[:15] if purple_cap and purple_cap[0].username else (purple_cap[0].first_name[:15] if purple_cap else "—")

        draw.text((50, y), f"Man of the Match: {mn}", font=f_m, fill=(255, 215, 0))
        draw.text((50, y+55), f"Orange Cap: {ocn} ({orange_cap.runs if orange_cap else 0}R)", font=f_s, fill=(255, 170, 0))
        draw.text((50, y+95), f"Purple Cap: {pcn} ({purple_cap[1] if purple_cap else 0}W)", font=f_s, fill=(255, 33, 170))
        draw.text((50, y+160), f"Match Total: {total_runs} Runs in {overs_str} Overs", font=f_l, fill=(88, 255, 33))

        buf = io.BytesIO(); img.save(buf, format='PNG'); buf.seek(0)
        return buf
    except Exception as e: 
        print(f"Scoreboard Image Error: {e}")
        return None

def generate_leaderboard_image(title_text: str, records: list) -> Optional[io.BytesIO]:
    if not HAS_PIL: 
        return None
    try:
        width = 1150
        height = 380 + (len(records) * 110)
        if height < 400: 
            height = 400
        img = Image.new('RGB', (width, height), color=(8, 13, 17)) 
        draw = ImageDraw.Draw(img)
        try:
            f_title = ImageFont.truetype("DejaVuSansMono-Bold.ttf", 75)
            f_hdr = ImageFont.truetype("DejaVuSansMono-Bold.ttf", 42)
            f_l = ImageFont.truetype("DejaVuSansMono.ttf", 48)
        except:
            f_title = f_hdr = f_l = ImageFont.load_default()

        draw.text((50, 40), "* HIGH SCORES *", fill=(255, 33, 170), font=f_hdr) 
        draw.text((50, 100), title_text, fill=(88, 255, 33), font=f_title) 

        draw.text((50, 210), "RANK", fill=(88, 255, 33), font=f_hdr)
        draw.text((220, 210), "PLAYER", fill=(88, 255, 33), font=f_hdr)
        draw.text((680, 210), "PTS", fill=(88, 255, 33), font=f_hdr)
        draw.text((850, 210), "RUNS", fill=(88, 255, 33), font=f_hdr)
        draw.text((1020, 210), "WKTS", fill=(88, 255, 33), font=f_hdr)

        draw.line([(50, 270), (width-50, 270)], fill=(50, 70, 80), width=4)

        y = 310
        for i, r in enumerate(records):
            color = (255, 170, 0) if i < 3 else (220, 220, 220) 
            draw.text((50, y), f"{i+1:02d}", fill=color, font=f_l)
            name = str(r['name'])[:12] + ".." if len(str(r['name'])) > 12 else str(r['name'])
            draw.text((220, y), name, fill=color, font=f_l)
            draw.text((680, y), str(r['pts']), fill=color, font=f_l)
            draw.text((850, y), str(r['runs']), fill=(88, 255, 33) if i < 3 else (150, 200, 150), font=f_l)
            draw.text((1020, y), str(r['wkts']), fill=(88, 255, 33) if i < 3 else (150, 200, 150), font=f_l)
            y += 110

        draw.text((width//2, y+60), "> INSERT COIN TO CONTINUE <", fill=(255, 33, 170), anchor="mm", font=f_hdr)
        buf = io.BytesIO(); img.save(buf, format='PNG'); buf.seek(0)
        return buf
    except Exception as e: 
        print(f"LBC Image Error: {e}")
        return None

def over_length(game: Game) -> int: 
    return game.over_balls if game.over_balls else 6

def zero_limit(game: Game) -> int: 
    return 1 if over_length(game) == 3 else 2

def can_play_zero(game: Game) -> bool: 
    return game.current_over_zeros < zero_limit(game)

def zero_limit_message() -> str: 
    return f"{pe('❌')} <b>Your limit has been reached for Zero. Play 1 to 6.</b>"

# ==========================================
# 7. KEYBOARDS & LOBBY HELPERS
# ==========================================
def lobby_text(game: Game) -> str:
    names = "\n".join([f"  • {html.escape(p.first_name)}" for p in game.players]) or "  (none yet)"
    if getattr(game, 'is_special', False): 
        return f"{pe('👑')} <b>Stars Special Match Lobby</b>\n\n👥 <b>Players added ({len(game.players)}):</b>\n{names}\n\nAdmin: Use /addplayer to add players.\nUse /startmatch when ready."
    
    zl = 1 if game.over_balls == 3 else 2
    spam_status = "ON 🟢" if getattr(game, 'spam_free', False) else "OFF 🔴"
    
    return (f"{pe('🏏')} <b>Hand Cricket — Solo Lobby</b>\n\n"
            f"👥 <b>Players joined ({len(game.players)}):</b>\n{names}\n\n"
            f"🎯 Over: <b>{game.over_balls} balls</b> | Zero limit: <b>{zl}</b>\n"
            f"🛡️ Spam Free: <b>{spam_status}</b>\n\n"
            f"📝 <b>How to play:</b>\n"
            f"Type <code>/join</code> to join the match.\n"
            f"Type <code>/leave</code> to leave the match.\n\n"
            f"{pe('⏳')} Game auto-starts 60s after 1st player joins.")

def lobby_keyboard(chat_id: int, is_special=False, over_balls=None):
    if is_special:
        rows = [
            [{"text": 'Force Start', "callback_data": f"force:{chat_id}", "style": "success"}], 
            [{"text": 'Cancel Match', "callback_data": f"cancel_req:{chat_id}", "style": "danger"}]
        ]
    elif not over_balls:
        rows = [
            [{"text": '3 Balls Over', "callback_data": f"over:{chat_id}:3", "style": "primary"}, 
             {"text": '6 Balls Over', "callback_data": f"over:{chat_id}:6", "style": "success"}], 
            [{"text": 'Cancel Lobby', "callback_data": f"cancel_req:{chat_id}", "style": "danger"}]
        ]
    else:
        rows = [
            [{"text": 'Join Match', "callback_data": f"join:{chat_id}", "style": "primary"}, 
             {"text": 'Leave', "callback_data": f"leave:{chat_id}", "style": "danger"}], 
            [{"text": 'Force Start', "callback_data": f"force:{chat_id}", "style": "success"}], 
            [{"text": 'Cancel Lobby', "callback_data": f"cancel_req:{chat_id}", "style": "danger"}]
        ]
    return InlineKeyboardMarkup.de_json({"inline_keyboard": rows})

async def edit_lobby(msg_or_call_msg, game: Game, chat_id: int):
    opts = {"parse_mode": 'HTML', "reply_markup": lobby_keyboard(chat_id, getattr(game, 'is_special', False), game.over_balls)}
    text = lobby_text(game)
    try: 
        await bot.edit_message_caption(caption=text, chat_id=msg_or_call_msg.chat.id, message_id=msg_or_call_msg.message_id, **opts)
    except Exception:
        try: 
            await bot.edit_message_text(text=text, chat_id=msg_or_call_msg.chat.id, message_id=msg_or_call_msg.message_id, **opts)
        except Exception: 
            pass

def get_lbc_keyboard():
    rows = [
        [{"text": "Daily", "callback_data": "lbc:daily", "style": "primary"}, 
         {"text": "Weekly", "callback_data": "lbc:weekly", "style": "primary"}],
        [{"text": "30 Days", "callback_data": "lbc:30", "style": "primary"}, 
         {"text": "60 Days", "callback_data": "lbc:60", "style": "primary"}, 
         {"text": "90 Days", "callback_data": "lbc:90", "style": "primary"}],
        [{"text": "All Time", "callback_data": "lbc:all", "style": "success"}]
    ]
    return InlineKeyboardMarkup.de_json({"inline_keyboard": rows})

async def get_leaderboard_data(chat_id: int, tf: str):
    delta = None
    title_text = "ALL-TIME LEADERBOARD"
    if tf == 'daily': 
        delta = timedelta(days=1)
        title_text = "DAILY LEADERBOARD"
    elif tf == 'weekly': 
        delta = timedelta(weeks=1)
        title_text = "WEEKLY LEADERBOARD"
    elif tf == '30': 
        delta = timedelta(days=30)
        title_text = "30 DAYS LEADERBOARD"
    elif tf == '60': 
        delta = timedelta(days=60)
        title_text = "60 DAYS LEADERBOARD"
    elif tf == '90': 
        delta = timedelta(days=90)
        title_text = "90 DAYS LEADERBOARD"

    match_stage = {"chat_id": chat_id}
    if delta: 
        match_stage["created_at"] = {"$gte": datetime.now(timezone.utc) - delta}

    try:
        pipeline = [
            {"$match": match_stage},
            {"$group": {"_id": "$user_id", "runs": {"$sum": "$runs"}, "wkts": {"$sum": "$wickets"}, "pts": {"$sum": "$points"}}},
            {"$sort": {"pts": -1}},
            {"$limit": 10}
        ]
        cursor = db.match_records.aggregate(pipeline)
        rows = await cursor.to_list(length=10)
        if not rows: 
            return None, f"{pe('📭')} No matches played in this group for selected timeframe."

        records = []
        for r in rows:
            u_id = r["_id"]
            u = await db.user_map.find_one({"id": u_id})
            name = u["firstName"] if u else f"User {u_id}"
            records.append({'name': name, 'runs': r['runs'], 'wkts': r['wkts'], 'pts': r['pts']})

        img_buf = await asyncio.to_thread(generate_leaderboard_image, title_text, records)
        text = f"{pe('📊')} <b>{title_text}</b>"
        return img_buf, text
    except Exception as e: 
        print(f"LBC Error: {e}")
        return None, f"{pe('❌')} Error loading leaderboard."

# ==========================================
# 8. ULTRA FAST MEDIA SENDERS ⚡
# ==========================================
async def send_media_with_fallback(chat_id: int, filename: str, caption: str, reply_markup=None):
    msg = None
    try:
        media_doc = await db.media.find_one({"filename": filename})
        if media_doc and "file_id" in media_doc:
            fid = media_doc["file_id"]
            try:
                if filename.endswith(('.png', '.jpg', '.jpeg')):
                    msg = await bot.send_photo(chat_id, fid, caption=caption, parse_mode='HTML', reply_markup=reply_markup)
                else:
                    msg = await bot.send_video(chat_id, fid, caption=caption, parse_mode='HTML', reply_markup=reply_markup)
                return msg
            except Exception as e: 
                # 🔥 FIX: Yahan se delete wali line hata di gayi hai! Database safe rahega.
                print(f"Failed to send with file_id, trying local path... Error: {e}")
    except Exception: 
        pass

    path = get_media_path(filename)
    if path:
        try:
            with open(path, 'rb') as f:
                if filename.endswith(('.png', '.jpg', '.jpeg')):
                    msg = await bot.send_photo(chat_id, f, caption=caption, parse_mode='HTML', reply_markup=reply_markup)
                    await db.media.update_one({"filename": filename}, {"$set": {"file_id": msg.photo[-1].file_id}}, upsert=True)
                else:
                    msg = await bot.send_video(chat_id, f, caption=caption, parse_mode='HTML', reply_markup=reply_markup)
                    await db.media.update_one({"filename": filename}, {"$set": {"file_id": msg.video.file_id}}, upsert=True)
            return msg
        except Exception: 
            pass

    try: 
        msg = await bot.send_message(chat_id, caption, parse_mode='HTML', reply_markup=reply_markup)
    except Exception: 
        pass
    return msg

# ==========================================
# 9. AFK & TIMERS (With Penalty Fix)
# ==========================================
async def kill_pending_buttons(chat_id: int, user_id: int, msg_id: int):
    try: 
        await bot.edit_message_text(text="⚠️ <b>This keyboard is now expired.</b>", chat_id=user_id, message_id=msg_id, parse_mode='HTML')
    except Exception: 
        pass

async def apply_afk_tour_penalty(chat_id: int, user_id: int):
    if chat_id in tours:
        t = tours[chat_id]
        t.points[user_id] = t.points.get(user_id, 0) - 5
        t.runs[user_id] = max(0, t.runs.get(user_id, 0) - 4)

async def _lobby_timer_task(chat_id: int):
    try:
        await asyncio.sleep(30)
        g = get_game(chat_id)
        if not g or g.status != 'waiting': return
        try: await bot.send_message(chat_id, f"{pe('⏳')} <b>30 seconds left</b> to join the game! Hurry up.", parse_mode='HTML')
        except Exception: pass
        
        await asyncio.sleep(20)
        g = get_game(chat_id)
        if not g or g.status != 'waiting': return
        try: await bot.send_message(chat_id, f"{pe('⏳')} <b>10 seconds left</b> to join! Game starting soon.", parse_mode='HTML')
        except Exception: pass
        
        await asyncio.sleep(10)
        g = get_game(chat_id)
        if not g or g.status != 'waiting': return

        if len(g.players) < 2:
            delete_game(chat_id)
            try: await bot.send_message(chat_id, f"{pe('❌')} <b>Game Cancelled</b> — Only 1 player joined. Auto-cancelling.", parse_mode='HTML')
            except Exception: pass
        else:
            asyncio.create_task(begin_game(chat_id))
    except asyncio.CancelledError: 
        pass
    except Exception as e: 
        print(f"Lobby Timer Error: {e}")

async def _bowler_timer_task(chat_id: int):
    try:
        await asyncio.sleep(40) 
        g = get_game(chat_id)
        if not g or g.status != 'playing' or g.pending_bowl is not None: return
        bl = get_bowler(g)
        if bl: 
            try: await bot.send_message(chat_id, f"{pe('⚠️')} {mention_user(bl)} — <b>30s left!</b> Bowl NOW or face penalty.", parse_mode='HTML')
            except Exception: pass

        await asyncio.sleep(20)
        g = get_game(chat_id)
        if not g or g.status != 'playing' or g.pending_bowl is not None: return
        bl = get_bowler(g)
        if bl: 
            try: await bot.send_message(chat_id, f"{pe('⚠️')} {mention_user(bl)} — <b>10s left!</b> Hurry up!", parse_mode='HTML')
            except Exception: pass

        await asyncio.sleep(10)
        await eliminate_bowler(chat_id)
    except asyncio.CancelledError: 
        pass
    except Exception as e: 
        print(f"Bowler Timer Error: {e}")

async def _batter_timer_task(chat_id: int):
    try:
        await asyncio.sleep(40)
        g = get_game(chat_id)
        if not g or g.status != 'playing' or g.pending_bat is not None: return
        bt = get_batter(g)
        if bt: 
            try: await bot.send_message(chat_id, f"{pe('⚠️')} {mention_user(bt)} — <b>30s left!</b> Type your shot NOW or face penalty.", parse_mode='HTML')
            except Exception: pass

        await asyncio.sleep(20)
        g = get_game(chat_id)
        if not g or g.status != 'playing' or g.pending_bat is not None: return
        bt = get_batter(g)
        if bt: 
            try: await bot.send_message(chat_id, f"{pe('⚠️')} {mention_user(bt)} — <b>10s left!</b> Hurry up!", parse_mode='HTML')
            except Exception: pass

        await asyncio.sleep(10)
        await eliminate_batter(chat_id)
    except asyncio.CancelledError: 
        pass
    except Exception as e: 
        print(f"Batter Timer Error: {e}")

def clear_all_round_timers(game: Game):
    try: 
        curr = asyncio.current_task()
    except RuntimeError: 
        curr = None
        
    if getattr(game, 'bowler_timer_task', None) and getattr(game, 'bowler_timer_task', None) != curr: 
        game.bowler_timer_task.cancel()
    if getattr(game, 'batter_timer_task', None) and getattr(game, 'batter_timer_task', None) != curr: 
        game.batter_timer_task.cancel()

def start_bowler_timer(chat_id: int):
    game = get_game(chat_id)
    if not game: return
    clear_all_round_timers(game)
    game.bowler_timer_task = asyncio.create_task(_bowler_timer_task(chat_id))

def start_batter_timer(chat_id: int):
    game = get_game(chat_id)
    if not game: return
    clear_all_round_timers(game)
    game.batter_timer_task = asyncio.create_task(_batter_timer_task(chat_id))

async def eliminate_bowler(chat_id: int):
    try:
        game = get_game(chat_id)
        if not game or game.status != 'playing' or game.pending_bowl is not None: return
        bowler, batter = get_bowler(game), get_batter(game)
        if not bowler or not batter: return

        count = game.bowler_timeout_count.get(bowler.id, 0) + 1
        game.bowler_timeout_count[bowler.id] = count

        if getattr(game, 'pending_bowl_msg_id', None): 
            await kill_pending_buttons(chat_id, bowler.id, game.pending_bowl_msg_id)
        clear_all_round_timers(game)

        is_tour = getattr(game, 'is_tour_match', False) or getattr(game, 'is_special', False)
        if is_tour:
            await apply_afk_tour_penalty(chat_id, bowler.id)
            pen_text = "📉 Penalty: <b>-100 Coins</b> | <b>-5 Tour Pts</b> | <b>-4 Runs</b>"
        else:
            pen_text = "📉 Penalty: <b>-100 Coins</b>"

        if count == 1:
            game.pending_bowl = None
            game.pending_bat = None
            game.awaiting_bat = False
            setattr(game, 'free_hit', True)
            await deduct_coins(bowler.id, 100)
            try: 
                await bot.send_message(chat_id, f"{pe('⚠️')} <b>WARNING!</b> {mention_user(bowler)} you took too long to bowl!\n\n{pen_text}\n{pe('🎁')} {mention_user(batter)} gets a <b>NO BALL (Free Hit)</b> next ball!", parse_mode='HTML')
            except Exception: pass
            await start_round(chat_id)
        else:
            until = ban_user(bowler.id)
            mins = int((until - datetime.now(timezone.utc)).total_seconds() // 60)
            bowler.is_out = True
            bowler.is_eliminated = True
            game.pending_bowl = None
            game.pending_bat = None
            game.awaiting_bat = False
            
            # Reset Free Hit so the new bowler isn't penalized unfairly!
            setattr(game, 'free_hit', False)
            
            await deduct_coins(bowler.id, 100)
            try: 
                await bot.send_message(chat_id, f"{pe('🚫')} <b>ELIMINATED!</b>\n\n{mention_user(bowler)} failed to bowl AGAIN and is kicked out of the match!\n{pen_text}.\n{pe('🚫')} Banned for <b>{mins} min</b>.\n🛡️ <i>Free Hit Cancelled for incoming bowler.</i>", parse_mode='HTML')
            except Exception: pass

            game.bowler_list = build_bowler_list(game)
            if not game.bowler_list:
                await end_game(chat_id)
                return
                
            # 🔥 Nayi Line (Taki error na aaye aur agle bowler ko ball mil jaye)
            game.bowler_idx = game.bowler_idx % len(game.bowler_list)
            
            game.current_over_balls = 0
            game.current_over_zeros = 0
            nb, nbl = get_batter(game), get_bowler(game)
            if not nb or not nbl:
                await end_game(chat_id)
                return
            try: 
                await bot.send_message(chat_id, f"{pe('🔄')} <b>Bowler Eliminated! New Matchup:</b>\n\n{pe('🏏')} Batting: {mention_user(nb)}\n{pe('🎯')} Bowling: {mention_user(nbl)}", parse_mode='HTML')
            except Exception: pass
            await start_round(chat_id)
    except Exception as e: 
        print(f"Elim Bowler Error: {e}")

async def eliminate_batter(chat_id: int):
    try:
        game = get_game(chat_id)
        if not game or game.status != 'playing' or game.pending_bat is not None: return
        batter = get_batter(game)
        bowler = get_bowler(game)
        if not batter: return

        count = game.batter_timeout_count.get(batter.id, 0) + 1
        game.batter_timeout_count[batter.id] = count
        clear_all_round_timers(game)

        is_tour = getattr(game, 'is_tour_match', False) or getattr(game, 'is_special', False)
        if is_tour:
            await apply_afk_tour_penalty(chat_id, batter.id)
            pen_text = "📉 Penalty: <b>-100 Coins</b> | <b>-5 Tour Pts</b> | <b>-4 Runs</b>"
        else:
            pen_text = "📉 Penalty: <b>-100 Coins</b>"

        if count == 1:
            batter.balls += 1
            batter.history.append('0')
            if bowler: 
                game.bowling_balls[bowler.id] = game.bowling_balls.get(bowler.id, 0) + 1
            game.pending_bat = None
            game.pending_bowl = None
            game.awaiting_bat = False
            game.current_over_balls += 1

            await deduct_coins(batter.id, 100)
            try: 
                await bot.send_message(chat_id, f"{pe('⚠️')} <b>WARNING!</b> {mention_user(batter)} you took too long to bat!\n\n{pen_text}!\n⏩ Ball skipped (0 runs scored).\n\n<i>Next timeout = Elimination!</i>", parse_mode='HTML')
            except Exception: pass

            over_changed = False
            if game.current_over_balls >= over_length(game):
                over_changed = True
                game.current_over_balls = 0
                game.current_over_zeros = 0
                game.bowler_idx += 1
                nb = get_bowler(game)
                if nb:
                    try: 
                        await bot.send_message(chat_id, f"{pe('🔄')} <b>Over complete ({over_length(game)} balls)!</b> New bowler: {mention_user(nb)}", parse_mode='HTML')
                    except Exception: pass
            await start_round(chat_id)
        else:
            until = ban_user(batter.id)
            mins = int((until - datetime.now(timezone.utc)).total_seconds() // 60)
            batter.is_out = True
            batter.is_eliminated = True
            batter.balls += 1
            batter.history.append('W') 

            if bowler:
                game.wickets_by_bowler[bowler.id] = game.wickets_by_bowler.get(bowler.id, 0) + 1
                game.bowling_balls[bowler.id] = game.bowling_balls.get(bowler.id, 0) + 1

            game.pending_bat = None
            game.pending_bowl = None
            game.awaiting_bat = False
            await deduct_coins(batter.id, 100)
            try: 
                await bot.send_message(chat_id, f"{pe('🚫')} <b>ELIMINATED!</b>\n\n{mention_user(batter)} failed to bat AGAIN and is kicked out of the match!\n{pen_text}. Given OUT!\n{pe('🚫')} Banned for <b>{mins} min</b>.", parse_mode='HTML')
            except Exception: pass
            await advance_batter(chat_id)
    except Exception as e: 
        print(f"Elim Batter Error: {e}")

# ==========================================
# 10. THE GAME LOOP & DM SPAM LOCK
# ==========================================
@bot.callback_query_handler(func=lambda call: call.data.startswith("solo:"))
async def cb_solo_init(call):
    chat_id = int(call.data.split(":")[1])
    if is_other_game_active(chat_id):
        return await bot.answer_callback_query(call.id, "A Match is already running here! End it first.", show_alert=True)
    
    await bot.answer_callback_query(call.id, "Solo Match Lobby Created!")
    try: 
        await bot.delete_message(chat_id, call.message.message_id)
    except Exception: pass
    
    game = Game(chat_id=chat_id, status='waiting', host_id=call.from_user.id, is_special=False, created_at=datetime.now(timezone.utc))
    game.players.append(Player(id=call.from_user.id, username=call.from_user.username or "", first_name=call.from_user.first_name))
    set_game(chat_id, game)
    
    msg = await send_media_with_fallback(chat_id, 'host.png', lobby_text(game), reply_markup=lobby_keyboard(chat_id, False))
    if msg:
        game.lobby_message_id = msg.message_id

@bot.callback_query_handler(func=lambda call: call.data.startswith("over:"))
async def cb_over_select(call):
    try: await bot.answer_callback_query(call.id)
    except Exception: pass
        
    _, chat_id_str, balls_str = call.data.split(":")
    chat_id = int(chat_id_str)
    game = get_game(chat_id)
    
    if not game or game.status != 'waiting': 
        try: await bot.answer_callback_query(call.id, "Game not found.", show_alert=True)
        except Exception: pass
        return
        
    if call.from_user.id != game.host_id: 
        try: await bot.answer_callback_query(call.id, "Only the host can select overs!", show_alert=True)
        except Exception: pass
        return
    
    game.over_balls = int(balls_str)
    
    # 🔥 FIX: Show Spam Free buttons instead of starting timer immediately
    text = f"🎯 <b>{game.over_balls} Balls</b> selected.\n\n🛡️ Do you want to enable <b>Spam Free Mode</b>?\n<i>(If ON, bowling the same number 3 times = WIDE)</i>"
    rows = [
        [{"text": "✅ Spam Free ON", "callback_data": f"spam:on:{chat_id}", "style": "success"}],
        [{"text": "❌ Spam Free OFF", "callback_data": f"spam:off:{chat_id}", "style": "danger"}]
    ]
    kbd = InlineKeyboardMarkup.de_json({"inline_keyboard": rows})
    try: 
        await bot.edit_message_caption(caption=text, chat_id=call.message.chat.id, message_id=call.message.message_id, parse_mode='HTML', reply_markup=kbd)
    except Exception:
        try: await bot.edit_message_text(text=text, chat_id=call.message.chat.id, message_id=call.message.message_id, parse_mode='HTML', reply_markup=kbd)
        except Exception: pass

# 🔥 BUTTON CLICKS HANDLE KARNE KE LIYE YE FUNCTION BHI ZARURI HAI 🔥
@bot.callback_query_handler(func=lambda call: call.data.startswith("spam:"))
async def cb_spam_select(call):
    try: await bot.answer_callback_query(call.id)
    except Exception: pass
    
    _, mode, chat_id_str = call.data.split(":")
    chat_id = int(chat_id_str)
    game = get_game(chat_id)
    
    if not game or game.status != 'waiting': 
        return
        
    if call.from_user.id != game.host_id: 
        try: await bot.answer_callback_query(call.id, "Only the host can select this!", show_alert=True)
        except Exception: pass
        return
    
    game.spam_free = (mode == "on")
    
    # 🔥 Start the 60-second lobby timer NOW 🔥
    if not getattr(game, 'lobby_timer_task', None):
        game.lobby_timer_task = asyncio.create_task(_lobby_timer_task(chat_id))
        
    await edit_lobby(call.message, game, chat_id)
    
@bot.callback_query_handler(func=lambda call: call.data.startswith("join:"))
async def cb_join_lobby(call):
    chat_id = int(call.data.split(":")[1])
    game = get_game(chat_id)
    
    if not game or game.status != 'waiting': 
        return await bot.answer_callback_query(call.id, "Lobby expired.", show_alert=True)
    if not game.over_balls: 
        return await bot.answer_callback_query(call.id, "Host must select overs first!", show_alert=True)
    if get_player(game, call.from_user.id): 
        return await bot.answer_callback_query(call.id, "Already joined!", show_alert=True)
    if is_banned(call.from_user.id): 
        return await bot.answer_callback_query(call.id, "You are banned for 5 mins.", show_alert=True)
    
    game.players.append(Player(id=call.from_user.id, username=call.from_user.username or "", first_name=call.from_user.first_name))
    await bot.answer_callback_query(call.id, "Joined Match!")
    
    if len(game.players) == 2 and not getattr(game, 'lobby_timer_task', None):
        game.lobby_timer_task = asyncio.create_task(_lobby_timer_task(chat_id))
    await edit_lobby(call.message, game, chat_id)

@bot.message_handler(commands=['join'])
async def join_cmd(message):
    run_safe_track(message)
    chat_id = message.chat.id
    game = get_game(chat_id)
    if not game or game.status != 'waiting':
        return await bot.reply_to(message, f"{pe('⚠️')} No open lobby to join.")
    if not getattr(game, 'is_special', False) and not game.over_balls:
        return await bot.reply_to(message, f"{pe('⚠️')} Host must select overs first!")
    if get_player(game, message.from_user.id):
        return await bot.reply_to(message, f"{pe('⚠️')} You have already joined!")
    if is_banned(message.from_user.id):
        return await bot.reply_to(message, f"{pe('🚫')} You are banned for 5 mins.")

    game.players.append(Player(id=message.from_user.id, username=message.from_user.username or "", first_name=message.from_user.first_name))
    await bot.reply_to(message, f"{pe('✅')} Joined the match!")
    
    if len(game.players) == 2 and not getattr(game, 'lobby_timer_task', None) and not getattr(game, 'is_special', False):
        game.lobby_timer_task = asyncio.create_task(_lobby_timer_task(chat_id))
        
    if getattr(game, 'lobby_message_id', None):
        class MockCallMsg:
            chat = message.chat
            message_id = game.lobby_message_id
        await edit_lobby(MockCallMsg, game, chat_id)

@bot.callback_query_handler(func=lambda call: call.data.startswith("leave:"))
async def cb_leave_lobby(call):
    chat_id = int(call.data.split(":")[1])
    game = get_game(chat_id)
    
    if not game or game.status != 'waiting': 
        return await bot.answer_callback_query(call.id, "Lobby expired.", show_alert=True)
    p = get_player(game, call.from_user.id)
    if not p: 
        return await bot.answer_callback_query(call.id, "You haven't joined!", show_alert=True)
    
    game.players.remove(p)
    await bot.answer_callback_query(call.id, "Left match.")
    await edit_lobby(call.message, game, chat_id)

@bot.message_handler(commands=['startsolo'])
async def startsolo_cmd(message):
    run_safe_track(message)
    if message.chat.type == 'private': 
        return
        
    chat_id = message.chat.id
    game = get_game(chat_id)
    
    if not game or game.status != 'waiting': 
        return await bot.reply_to(message, f"{pe('⚠️')} No active solo lobby found to start.")
        
    is_normal_admin = (message.from_user.id == game.host_id) or await is_group_admin(chat_id, message.from_user.id)
    is_bot_adm = is_bot_admin(message.from_user.id)
    
    if getattr(game, 'is_special', False) and not is_bot_adm: 
        return await bot.reply_to(message, f"{pe('❌')} Only Bot Admins can force start a Special Match.")
        
    if not getattr(game, 'is_special', False) and not is_normal_admin and not is_bot_adm: 
        return await bot.reply_to(message, f"{pe('❌')} Only Host or Group Admin can force start.")
        
    if not getattr(game, 'is_special', False) and not game.over_balls: 
        return await bot.reply_to(message, f"{pe('⚠️')} Host must select overs first!")
        
    if len(game.players) < 2: 
        return await bot.reply_to(message, f"{pe('⚠️')} Need at least 2 players to start!")
    
    await bot.reply_to(message, f"{pe('✅')} <b>Match Force Started!</b>", parse_mode='HTML')
    asyncio.create_task(begin_game(chat_id))
    
@bot.message_handler(commands=['leave'])
async def leave_cmd(message):
    run_safe_track(message)
    chat_id = message.chat.id
    game = get_game(chat_id)
    if not game or game.status != 'waiting':
        return await bot.reply_to(message, f"{pe('⚠️')} No open lobby to leave.")
    p = get_player(game, message.from_user.id)
    if not p:
        return await bot.reply_to(message, f"{pe('⚠️')} You haven't joined the lobby.")
    
    game.players.remove(p)
    await bot.reply_to(message, f"{pe('✅')} Left the match.")
    
    if getattr(game, 'lobby_message_id', None):
        class MockCallMsg:
            chat = message.chat
            message_id = game.lobby_message_id
        await edit_lobby(MockCallMsg, game, chat_id)

@bot.callback_query_handler(func=lambda call: call.data.startswith("force:"))
async def cb_force_start(call):
    chat_id = int(call.data.split(":")[1])
    game = get_game(chat_id)
    
    if not game or game.status != 'waiting': 
        return await bot.answer_callback_query(call.id, "Game not found.", show_alert=True)
        
    is_normal_admin = (call.from_user.id == game.host_id) or await is_group_admin(chat_id, call.from_user.id)
    is_bot_adm = is_bot_admin(call.from_user.id)
    
    if getattr(game, 'is_special', False) and not is_bot_adm: 
        return await bot.answer_callback_query(call.id, "Only Bot Admins can force start a Special Tour Match.", show_alert=True)
    if not getattr(game, 'is_special', False) and not is_normal_admin and not is_bot_adm: 
        return await bot.answer_callback_query(call.id, "Only Host or Admin can force start.", show_alert=True)
    if not getattr(game, 'is_special', False) and not game.over_balls: 
        return await bot.answer_callback_query(call.id, "Select overs first!", show_alert=True)
    if len(game.players) < 2: 
        return await bot.answer_callback_query(call.id, "Need at least 2 players!", show_alert=True)
    
    await bot.answer_callback_query(call.id, "Starting Match!")
    asyncio.create_task(begin_game(chat_id))

@bot.message_handler(commands=['addsolo'])
async def addsolo_cmd(message):
    run_safe_track(message)
    if message.chat.type == 'private': return
    game = get_game(message.chat.id)
    if not game or game.status != 'playing':
        return await bot.reply_to(message, f"{pe('⚠️')} No active game playing to add a player.")
    
    is_normal_admin = (message.from_user.id == game.host_id) or await is_group_admin(message.chat.id, message.from_user.id)
    if getattr(game, 'is_special', False) and not is_bot_admin(message.from_user.id):
        return await bot.reply_to(message, f"{pe('❌')} Only Bot Admins can modify special matches.")
    if not getattr(game, 'is_special', False) and not is_normal_admin and not is_bot_admin(message.from_user.id):
        return await bot.reply_to(message, f"{pe('❌')} Only Host or Group Admin can add players.")

    if not message.reply_to_message:
        return await bot.reply_to(message, f"{pe('⚠️')} Please reply to the user's message you want to add.")
    
    target = message.reply_to_message.from_user
    if target.is_bot:
        return await bot.reply_to(message, f"{pe('⚠️')} Cannot add a bot.")
    if get_player(game, target.id):
        return await bot.reply_to(message, f"{pe('⚠️')} User is already in the game.")
    
    rows = [
        [{"text": "Accept", "callback_data": f"addsolo:yes:{target.id}", "style": "success"},
         {"text": "Decline", "callback_data": f"addsolo:no:{target.id}", "style": "danger"}]
    ]
    kbd = InlineKeyboardMarkup.de_json({"inline_keyboard": rows})
    await bot.reply_to(message.reply_to_message, f"{pe('⚡')} {html.escape(target.first_name)}, you have been invited to join the ongoing match. Do you accept?", parse_mode='HTML', reply_markup=kbd)

@bot.callback_query_handler(func=lambda call: call.data.startswith("addsolo:"))
async def cb_addsolo_resp(call):
    _, resp, target_str = call.data.split(":")
    target_id = int(target_str)
    if call.from_user.id != target_id:
        return await bot.answer_callback_query(call.id, "This button is not for you!", show_alert=True)
    
    chat_id = call.message.chat.id
    game = get_game(chat_id)
    if not game:
        try: await bot.delete_message(chat_id, call.message.message_id)
        except Exception: pass
        return await bot.answer_callback_query(call.id, "Game not active anymore.", show_alert=True)
        
    if resp == "no":
        try: await bot.delete_message(chat_id, call.message.message_id)
        except Exception: pass
        return await bot.answer_callback_query(call.id, "You declined.", show_alert=True)
        
    if get_player(game, target_id):
        try: await bot.delete_message(chat_id, call.message.message_id)
        except Exception: pass
        return await bot.answer_callback_query(call.id, "You are already in the game.", show_alert=True)
        
    # 🔥 YAHAN SE CHANGES KIYE HAIN 🔥
    old_bowler = get_bowler(game) # Purane bowler ka data save kiya
    
    game.players.append(Player(id=target_id, username=call.from_user.username or "", first_name=call.from_user.first_name))
    game.batting_order.append(target_id)
    
    # 🔥 Naye player ko turant bowling list me daal diya
    game.bowler_list = build_bowler_list(game)
    if old_bowler and old_bowler.id in game.bowler_list:
        game.bowler_idx = game.bowler_list.index(old_bowler.id)
        
    await bot.answer_callback_query(call.id, "Successfully joined the match!")
    try: 
        await bot.edit_message_text(f"✅ <a href='tg://user?id={target_id}'>{html.escape(call.from_user.first_name)}</a> has successfully joined the ongoing match!", chat_id, call.message.message_id, parse_mode='HTML')
    except Exception: 
        pass

@bot.message_handler(commands=['join_solo'])
async def cmd_join_solo(message):
    run_safe_track(message)
    chat_id = message.chat.id
    game = get_game(chat_id)
    
    if not game: 
        return await bot.reply_to(message, f"{pe('⚠️')} No active solo match lobby to join.")
        
    target_id = message.from_user.id
    if get_player(game, target_id): 
        return await bot.reply_to(message, f"{pe('⚠️')} You are already in the match!")
        
    if is_banned(message.from_user.id):
        return await bot.reply_to(message, f"{pe('🚫')} You are banned for 5 mins.")

    # 🔥 अगर मैच चालू हो चुका है, तो होस्ट को मेंशन करके परमिशन मांगेगा 🔥
    if game.status == 'playing':
        host_p = get_player(game, game.host_id)
        host_name = host_p.first_name if host_p else "Host"
        host_mention = f'<a href="tg://user?id={game.host_id}">{html.escape(host_name)}</a>'
        req_mention = f"<a href='tg://user?id={target_id}'>{html.escape(message.from_user.first_name)}</a>"
        
        text = f"📢 {host_mention}!\n\n{req_mention} wants to join the ongoing solo match.\nPlease accept or decline."
        
        rows = [
            [{"text": "✅ Accept", "callback_data": f"js_req:yes:{target_id}", "style": "success"},
             {"text": "❌ Decline", "callback_data": f"js_req:no:{target_id}", "style": "danger"}]
        ]
        kbd = InlineKeyboardMarkup.de_json({"inline_keyboard": rows})
        return await bot.send_message(chat_id, text, parse_mode='HTML', reply_markup=kbd)

    # 🔥 अगर मैच अभी लॉबी में ही है, तो सीधे जॉइन कर लेगा 🔥
    if game.status == 'waiting':
        if not getattr(game, 'is_special', False) and not game.over_balls:
            return await bot.reply_to(message, f"{pe('⚠️')} Host must select overs first!")
            
        game.players.append(Player(id=target_id, username=message.from_user.username or "", first_name=message.from_user.first_name))
        await bot.reply_to(message, f"{pe('✅')} Joined the match!")
        
        if getattr(game, 'lobby_message_id', None):
            class MockCallMsg:
                chat = message.chat
                message_id = game.lobby_message_id
            await edit_lobby(MockCallMsg, game, chat_id)

# ==========================================
# JOIN SOLO ACCEPT / DECLINE BUTTON LOGIC
# ==========================================
@bot.callback_query_handler(func=lambda call: call.data.startswith("js_req:"))
async def cb_join_solo_req(call):
    try: 
        await bot.answer_callback_query(call.id)
    except Exception: 
        pass

    parts = call.data.split(":")
    action, target_id_str = parts[1], parts[2]
    target_id = int(target_id_str)
    chat_id = call.message.chat.id
    
    game = get_game(chat_id)
    if not game: 
        try: 
            await bot.edit_message_text("⚠️ Match has already ended.", chat_id, call.message.message_id)
        except Exception: 
            pass
        return
        
    if call.from_user.id != game.host_id:
        try: 
            await bot.answer_callback_query(call.id, "Only the Host can approve join requests!", show_alert=True)
        except Exception: 
            pass
        return
        
    if action == "no":
        try: 
            await bot.edit_message_text("❌ Join request declined by Host.", chat_id, call.message.message_id, parse_mode='HTML')
        except Exception: 
            pass
        return
        
    if get_player(game, target_id):
        try: 
            await bot.answer_callback_query(call.id, "Player is already in the match!", show_alert=True)
        except Exception: 
            pass
        return
            
    # 🔥 YAHAN SE CHANGES KIYE HAIN 🔥
    old_bowler = get_bowler(game) # Purane bowler ka data save kiya
            
    # Player ka naam database se nikalna
    u_info = await db.user_map.find_one({"id": target_id})
    p_name = u_info['firstName'] if u_info else str(target_id)
    p_uname = u_info.get('username', '') if u_info else ""
    
    # Player ko list mein aur batting order mein add karna
    game.players.append(Player(id=target_id, username=p_uname, first_name=p_name))
    game.batting_order.append(target_id)
    
    # 🔥 Naye player ko turant bowling list me daal diya (Sequence wise)
    game.bowler_list = build_bowler_list(game)
    if old_bowler and old_bowler.id in game.bowler_list:
        game.bowler_idx = game.bowler_list.index(old_bowler.id)
    
    try: 
        await bot.edit_message_text(f"✅ <a href='tg://user?id={target_id}'>{html.escape(p_name)}</a> was added to the match by Host!", chat_id, call.message.message_id, parse_mode='HTML')
    except Exception: 
        pass
                
    asyncio.create_task(expire_join(chat_id, msg.message_id, message.from_user.first_name))

@bot.callback_query_handler(func=lambda call: call.data.startswith("js_req:"))
async def cb_join_solo_req(call):
    parts = call.data.split(":")
    action, target_id_str, chat_id_str = parts[1], parts[2], parts[3]
    target_id, chat_id = int(target_id_str), int(chat_id_str)
    
    game = get_game(chat_id)
    if not game: return await bot.answer_callback_query(call.id, "Lobby expired.", show_alert=True)
        
    if call.from_user.id != game.host_id:
        return await bot.answer_callback_query(call.id, "Only the Host can approve join requests!", show_alert=True)
        
    msg_id = call.message.message_id
    if msg_id not in getattr(game, 'active_join_requests', {}):
        return await bot.answer_callback_query(call.id, "This request has expired or was already processed.", show_alert=True)
        
    del game.active_join_requests[msg_id]
    
    if action == "no":
        await bot.answer_callback_query(call.id, "Request declined.")
        try: await bot.edit_message_text("❌ Join request declined by Host.", chat_id, msg_id, parse_mode='HTML')
        except Exception: pass
        return
        
    if get_player(game, target_id):
        return await bot.answer_callback_query(call.id, "Player is already in the match!", show_alert=True)
            
    u_info = await db.user_map.find_one({"id": target_id})
    p_name = u_info['firstName'] if u_info else str(target_id)
    game.players.append(Player(id=target_id, username=u_info.get('username', '') if u_info else "", first_name=p_name))
    
    await bot.answer_callback_query(call.id, "Player added!")
    try: await bot.edit_message_text(f"✅ <a href='tg://user?id={target_id}'>{html.escape(p_name)}</a> was added to the match by Host!", chat_id, msg_id, parse_mode='HTML')
    except Exception: pass

@bot.callback_query_handler(func=lambda call: call.data.startswith("runup:"))
async def cb_runup(call):
    chat_id = int(call.data.split(":")[1])
    game = get_game(chat_id)
    if not game or game.status != 'playing': 
        return await bot.answer_callback_query(call.id, "Game not active!", show_alert=True)
    bowler, batter = get_bowler(game), get_batter(game)
    if not bowler or bowler.id != call.from_user.id: 
        return await bot.answer_callback_query(call.id, "Not your turn!", show_alert=True)

    await bot.answer_callback_query(call.id)
    try: 
        await bot.edit_message_text(f"{pe('🏏')} <b>Bowling Started!</b>", call.message.chat.id, call.message.message_id, parse_mode='HTML')
    except Exception: 
        pass

    rows = [
        [{"text": "1", "callback_data": f"bowl:{chat_id}:1", "style": "primary"}, 
         {"text": "2", "callback_data": f"bowl:{chat_id}:2", "style": "primary"}, 
         {"text": "3", "callback_data": f"bowl:{chat_id}:3", "style": "primary"}],
        [{"text": "4", "callback_data": f"bowl:{chat_id}:4", "style": "primary"}, 
         {"text": "5", "callback_data": f"bowl:{chat_id}:5", "style": "primary"}, 
         {"text": "6", "callback_data": f"bowl:{chat_id}:6", "style": "primary"}]
    ]
    kbd = InlineKeyboardMarkup.de_json({"inline_keyboard": rows})
    msg = await bot.send_message(call.message.chat.id, f"{pe('🎯')} Choose your delivery (1–6):", parse_mode='HTML', reply_markup=kbd)
    game.pending_bowl_msg_id = msg.message_id

async def send_bowling_dm(user_id: int, chat_id: int, batter_mention: str) -> bool:
    rows = [
        [{"text": "1", "callback_data": f"bowl:{chat_id}:1", "style": "primary"}, 
         {"text": "2", "callback_data": f"bowl:{chat_id}:2", "style": "primary"}, 
         {"text": "3", "callback_data": f"bowl:{chat_id}:3", "style": "primary"}],
        [{"text": "4", "callback_data": f"bowl:{chat_id}:4", "style": "primary"}, 
         {"text": "5", "callback_data": f"bowl:{chat_id}:5", "style": "primary"}, 
         {"text": "6", "callback_data": f"bowl:{chat_id}:6", "style": "primary"}]
    ]
    kbd = InlineKeyboardMarkup.de_json({"inline_keyboard": rows})
    try:
        msg = await bot.send_message(user_id, f"{pe('🎯')} <b>You're bowling!</b>\n\n👤 Facing: <b>{batter_mention}</b>\nChoose your delivery or type 1-6 directly here:", parse_mode='HTML', reply_markup=kbd)
        game = get_game(chat_id)
        if game:
            game.pending_bowl_msg_id = msg.message_id
        return True
    except Exception: 
        return False

async def start_round(chat_id: int):
    game = get_game(chat_id)
    if not game or game.status != 'playing': return
    batter, bowler = get_batter(game), get_bowler(game)
    if not batter or not bowler: return
    game.pending_bat = None
    game.pending_bowl = None
    game.awaiting_bat = False
    clear_all_round_timers(game)

    # BOT AUTO-BOWLING LOGIC
    if getattr(game, 'is_bot_match', False) and bowler.id == BOT_ID:
        game.pending_bowl = random.randint(1, 6)
        game.awaiting_bat = True
        cap = f"⚡️ <b>{mention_user(batter)} — your turn!</b>\n_Bot has locked in its delivery..._\n\nType your shot <b>(0–6)</b> in this group. 👇"
        await send_media_with_fallback(chat_id, 'bat.mp4', cap)
        start_batter_timer(chat_id)
        return

    dm_ok = await send_bowling_dm(bowler.id, chat_id, html.escape(batter.first_name))
    bot_info = await bot.get_me()
    bot_dm_url = f"https://t.me/{bot_info.username}"

    if not dm_ok:
        btn = InlineKeyboardMarkup.de_json({"inline_keyboard": [[{"text": '🚀 Start Bot to Bowl', "url": f"{bot_dm_url}?start=bowl_{chat_id}", "style": "primary"}]]})
        await bot.send_message(chat_id, f"{pe('⚠️')} {mention_user(bowler)}, I cannot send you the bowling panel!\n\nPlease click the button below to start me in DM first, then you will receive the panel.", parse_mode='HTML', reply_markup=btn)
    else:
        dm_btn = InlineKeyboardMarkup.de_json({"inline_keyboard": [[{"text": '🎯 DELIVER BOWL', "url": bot_dm_url, "style": "success"}]]})
        cap = f"{pe('🎯')} {mention_user(bowler)} is ready to bowl to {mention_user(batter)}!\nCheck your DM to pick delivery secretly 👇"
        await send_media_with_fallback(chat_id, 'ball.mp4', cap, reply_markup=dm_btn)

    start_bowler_timer(chat_id)

# Handler for Bowler DM Text Bowling
@bot.message_handler(func=lambda m: m.chat.type == 'private' and m.text and m.text.strip().isdigit() and int(m.text.strip()) in range(1, 7))
async def handle_dm_bowling(message):
    user_id = message.from_user.id
    game = get_active_game_for_bowler(user_id)
    if not game:
        return
    # SPAM LOCK: Ignore DM inputs if currently processing previous ball
    if getattr(game, 'is_processing_shot', False) or getattr(game, 'awaiting_bat', False):
        return
    if game.pending_bowl is not None:
        return
        
    try: await bot.delete_message(message.chat.id, message.message_id)
    except: pass
    
    num = int(message.text.strip())
    await execute_bowler_delivery(game.chat_id, user_id, num, via_message=message)

async def execute_bowler_delivery(chat_id: int, user_id: int, num: int, call=None, via_message=None):
    game = get_game(chat_id)
    if not game or game.status != 'playing': 
        if call: await bot.answer_callback_query(call.id, "Game over or not active!", show_alert=True)
        return
        
    # SPAM LOCK FIX FOR BUTTONS TOO
    if getattr(game, 'is_processing_shot', False) or getattr(game, 'awaiting_bat', False):
        if call: await bot.answer_callback_query(call.id, "Please wait... processing previous ball.", show_alert=True)
        return

    bowler = get_bowler(game)
    if not bowler or bowler.id != user_id: 
        if call: await bot.answer_callback_query(call.id, "Not your turn!", show_alert=True)
        return
    if game.pending_bowl is not None: 
        if call: await bot.answer_callback_query(call.id, "Already locked!", show_alert=True)
        return

    # WIDE BALL LOGIC (Spam Free)
    if getattr(game, 'is_special', False) or getattr(game, 'is_tour_match', False) or getattr(game, 'spam_free', False):
        history = game.bowler_history.get(bowler.id, [])
        if len(history) >= 2 and history[-1] == num and history[-2] == num:
            game.bowler_history[bowler.id] = history + [-1] 
            if call: await bot.answer_callback_query(call.id, '🚨 WIDE! Spamming not allowed.', show_alert=True)
            clear_all_round_timers(game)

            batter = get_batter(game)
            if batter:
                batter.runs += 1
                batter.history.append('1')
            
            await send_media_with_fallback(chat_id, 'wide.mp4', f"🚨 <b>WIDE BALL!</b>\n1 Free run to {mention_user(batter)}.\n(Spam Free Mode Active)")
            
            # WIDE logic update the DM button too
            rows = [
                [{"text": "1", "callback_data": f"bowl:{chat_id}:1", "style": "primary"}, 
                 {"text": "2", "callback_data": f"bowl:{chat_id}:2", "style": "primary"}, 
                 {"text": "3", "callback_data": f"bowl:{chat_id}:3", "style": "primary"}],
                [{"text": "4", "callback_data": f"bowl:{chat_id}:4", "style": "primary"}, 
                 {"text": "5", "callback_data": f"bowl:{chat_id}:5", "style": "primary"}, 
                 {"text": "6", "callback_data": f"bowl:{chat_id}:6", "style": "primary"}]
            ]
            kbd = InlineKeyboardMarkup.de_json({"inline_keyboard": rows})
            if getattr(game, 'pending_bowl_msg_id', None):
                try:
                    await bot.edit_message_text("🚨 <b>That was a WIDE!</b>\nYou cannot bowl the same delivery 3 times in a row.\n\nChoose a different delivery:", user_id, game.pending_bowl_msg_id, parse_mode='HTML', reply_markup=kbd)
                except: pass
            else:
                msg = await bot.send_message(user_id, "🚨 <b>That was a WIDE!</b>\nYou cannot bowl the same delivery 3 times in a row.\n\nChoose a different delivery:", parse_mode='HTML', reply_markup=kbd)
                game.pending_bowl_msg_id = msg.message_id
            
            start_bowler_timer(chat_id)
            return
        else:
            history.append(num)
            game.bowler_history[bowler.id] = history

    game.bowler_timeout_count[bowler.id] = 0
    if getattr(game, 'bowler_timer_task', None): 
        game.bowler_timer_task.cancel()
        
    game.pending_bowl = num
    game.awaiting_bat = True
    if call: 
        await bot.answer_callback_query(call.id, f"🔒 Locked!")

    group_url = getattr(game, 'group_link', None)
    if not group_url:
        c_id = str(chat_id).replace("-100", "")
        group_url = f"https://t.me/c/{c_id}/999999999"
    b_rows = [[{"text": "🔙 Back to Game", "url": group_url, "style": "success"}]]
    b_kbd = InlineKeyboardMarkup.de_json({"inline_keyboard": b_rows})

    # Update DM UI directly instead of sending new msg
    if getattr(game, 'pending_bowl_msg_id', None):
        try:
            await bot.edit_message_text(f"🔒 <b>Delivery locked: {num}</b>\nHead back to the group.", user_id, game.pending_bowl_msg_id, parse_mode='HTML', reply_markup=b_kbd)
        except Exception:
            try: await bot.send_message(user_id, f"🔒 <b>Delivery locked: {num}</b>\nHead back to the group.", parse_mode='HTML', reply_markup=b_kbd)
            except: pass
    else:
        try: await bot.send_message(user_id, f"🔒 <b>Delivery locked: {num}</b>\nHead back to the group.", parse_mode='HTML', reply_markup=b_kbd)
        except: pass

    batter = get_batter(game)
    if getattr(game, 'is_bot_match', False) and batter and batter.id == BOT_ID:
        game.pending_bat = random.randint(1, 6)
        game.awaiting_bat = False

    if batter and batter.id != BOT_ID: 
        free_txt = "🛡️ <b>NO BALL (Free Hit) Active!</b>\n\n" if getattr(game, 'free_hit', False) else ""
        cap = f"⚡️ <b>{mention_user(batter)} — your turn!</b>\n_Bowler has locked in…_\n\n{free_txt}Type your shot <b>(0–6)</b> in this group. 👇"
        await send_media_with_fallback(chat_id, 'bat.mp4', cap)
        start_batter_timer(chat_id)

    if game.pending_bat is not None: 
        await process_shot(chat_id)

@bot.callback_query_handler(func=lambda call: re.match(r"^bowl:(-?\d+):([1-6])$", call.data))
async def cb_bowl(call):
    match = re.match(r"^bowl:(-?\d+):([1-6])$", call.data)
    chat_id, num = int(match.group(1)), int(match.group(2))
    await execute_bowler_delivery(chat_id, call.from_user.id, num, call=call)

@bot.message_handler(func=lambda m: m.chat.type != 'private' and m.text and not m.text.startswith('/') and has_game(m.chat.id) and get_game(m.chat.id).status == 'playing')
async def handle_shot(message):
    chat_id = message.chat.id
    game = get_game(chat_id)
    
    if not game or getattr(game, 'pending_bowl', None) is None: 
        return
    if getattr(game, 'is_processing_shot', False): 
        return # SPAM LOCK
    
    batter = get_batter(game)
    if not batter or batter.id != message.from_user.id: 
        return
    
    try: 
        shot = int(message.text.strip())
        if shot < 0 or shot > 6: raise ValueError
    except ValueError: 
        # 🔥 FIX: Warning if the batsman types text/invalid number instead of 0-6 🔥
        return await bot.reply_to(message, f"{pe('⚠️')} <b>It is your turn to bat!</b>\nPlease send a valid number between <b>0 and 6</b> to play your shot.", parse_mode='HTML')
    
    if shot == 0 and not can_play_zero(game):
        return await bot.reply_to(message, zero_limit_message(), parse_mode='HTML')
    
    try:
        thumb = secrets.choice(THUMBS_UP_EMOJIS)
        await bot.send_message(chat_id, thumb, reply_to_message_id=message.message_id, parse_mode='HTML')
    except Exception: pass

    game.pending_bat = shot
    await process_shot(chat_id)

async def process_shot(chat_id: int):
    game = get_game(chat_id)
    if getattr(game, 'is_processing_shot', False): 
        return 
        
    if not game or getattr(game, 'pending_bat', None) is None or getattr(game, 'pending_bowl', None) is None: 
        return
    
    game.is_processing_shot = True
    try:
        bat = game.pending_bat
        bowl = game.pending_bowl
        batter = get_batter(game)
        bowler = get_bowler(game)
        
        if not batter: 
            return

        game.pending_bat = None
        game.pending_bowl = None
        game.awaiting_bat = False
        
        if getattr(game, 'batter_timer_task', None): 
            game.batter_timer_task.cancel()

        game.batter_timeout_count[batter.id] = 0
        game.current_over_balls += 1
        if bat == 0 or bowl == 0: 
            game.current_over_zeros += 1

        over_changed = False
        if game.current_over_balls >= over_length(game): 
            over_changed = True

        if bat == bowl:
            if getattr(game, 'free_hit', False):
                setattr(game, 'free_hit', False)
                runs = 0
                batter.balls += 1
                batter.history.append('0')
                if bowler: 
                    game.bowling_balls[bowler.id] = game.bowling_balls.get(bowler.id, 0) + 1
                
                caption = f"🚨 <b>WICKET! (OUT)</b>... Wait! It's a <b>NO BALL (Free Hit)</b>!\n\n🛡️ {mention_user(batter)} is <b>SAFE!</b> (0 Runs scored)"
                await send_media_with_fallback(chat_id, random_out_file(), caption)
                
                if over_changed:
                    game.current_over_balls = 0
                    game.current_over_zeros = 0
                    game.bowler_idx += 1
                    nb = get_bowler(game)
                    if nb:
                        try: 
                            await bot.send_message(chat_id, f"{pe('🔄')} <b>Over complete ({over_length(game)} balls)!</b> New bowler: {mention_user(nb)}", parse_mode='HTML')
                        except Exception: 
                            pass

                await start_round(chat_id)
                return

            setattr(game, 'free_hit', False)
            prev_runs = batter.runs
            batter.is_out = True
            batter.balls += 1
            batter.history.append('W') 

            if bowler:
                game.wickets_by_bowler[bowler.id] = game.wickets_by_bowler.get(bowler.id, 0) + 1
                game.bowling_balls[bowler.id] = game.bowling_balls.get(bowler.id, 0) + 1

            is_duck = (prev_runs == 0)
            out_file = random_out_file()
            
            caption = f"🚨 <b>WICKET! (OUT)</b>\n{out_caption()}\n\n{mention_user(batter)} is dismissed!\n{pe('📊')} <b>{batter.runs}</b> runs off <b>{batter.balls}</b> balls"
            if GLOBAL_COMMENTARY: 
                caption += f"\n\n<i>{out_commentary(GLOBAL_COMMENTARY_LANG)}</i>"

            await send_media_with_fallback(chat_id, out_file, caption)
            
            await asyncio.sleep(1)
            await send_media_with_fallback(chat_id, 'batsmanout.mp4', f"😔 {mention_user(batter)} — Safar khatam, paviliyon bula raha hai!")
            
            if is_duck:
                await asyncio.sleep(1)
                duck_cap = f"🦆 <b>QUACK QUACK!</b>\n\n{mention_user(batter)} is out for a DUCK! Hilarious!"
                await send_media_with_fallback(chat_id, 'duck.mp4', duck_cap)

            if over_changed:
                game.current_over_balls = 0
                game.current_over_zeros = 0
                game.bowler_idx += 1

            await advance_batter(chat_id)
        else:
            setattr(game, 'free_hit', False)
            prev_runs = batter.runs
            batter.runs += bat
            batter.balls += 1
            batter.history.append(str(bat)) 

            if bat == 4: batter.fours += 1
            if bat == 6: batter.sixes += 1
            if bowler:
                game.bowling_balls[bowler.id] = game.bowling_balls.get(bowler.id, 0) + 1
                game.bowling_runs[bowler.id] = game.bowling_runs.get(bowler.id, 0) + bat

            run_file = random_run_file(bat)
            
            prefix = f"🛡️ <b>0 RUNS (DOT)</b>" if bat == 0 else f"🏏 <b>{bat} RUNS!</b>"
            caption = f"{prefix}\n{run_caption(bat)}\n\n{mention_user(batter)}: <b>{batter.runs}</b> runs off <b>{batter.balls}</b> balls"
            if GLOBAL_COMMENTARY: 
                caption += f"\n\n<i>{ball_commentary(bat, GLOBAL_COMMENTARY_LANG)}</i>"

            await send_media_with_fallback(chat_id, run_file, caption)

            for target in [50, 100]:
                if prev_runs < target and batter.runs >= target:
                    key = f"{batter.id}_{target}"
                    if not game.milestones_sent.get(key):
                        game.milestones_sent[key] = True
                        file = 'fifty.mp4' if target == 50 else 'hundred.mp4'
                        label = '🏅 FIFTY! Half-Century!' if target == 50 else '💯 CENTURY! Magnificent Hundred!'
                        asyncio.create_task(send_media_with_fallback(chat_id, file, f"{label}\n\n🎉 {mention_user(batter)} has smashed <b>{target} RUNS!</b> 🚀"))

            if over_changed:
                game.current_over_balls = 0
                game.current_over_zeros = 0
                game.bowler_idx += 1
                nb = get_bowler(game)
                if nb:
                    try: 
                        await bot.send_message(chat_id, f"{pe('🔄')} <b>Over complete ({over_length(game)} balls)!</b> New bowler: {mention_user(nb)}", parse_mode='HTML')
                    except Exception: 
                        pass
            
            # 4-OVER LIMIT FOR TOUR
            if (getattr(game, 'is_special', False) or getattr(game, 'is_tour_match', False)) and batter.balls >= 24:
                batter.is_out = True
                batter.history[-1] += ' (Ret)'
                await asyncio.sleep(1)
                await bot.send_message(chat_id, f"🔄 <b>BATSMAN RETIRED!</b>\n\n{mention_user(batter)} has completed their quota of 4 overs (24 balls)!\n{pe('📊')} Final Score: <b>{batter.runs}</b> runs.", parse_mode='HTML')
                await advance_batter(chat_id)
            else:
                await start_round(chat_id)
            
        await asyncio.sleep(0.5) 
    except Exception as e:
        print(f"Shot process error: {e}")
    finally:
        game.is_processing_shot = False

async def advance_batter(chat_id: int):
    game = get_game(chat_id)
    if not game: return
    
    designated_bowler = get_bowler(game) 
    old_bowler_id = designated_bowler.id if designated_bowler else None
    old_idx = game.bowler_idx

    game.current_batter_idx += 1
    while game.current_batter_idx < len(game.batting_order):
        next_b = get_player(game, game.batting_order[game.current_batter_idx])
        if next_b and not getattr(next_b, 'is_eliminated', False):
            break
        game.current_batter_idx += 1

    if game.current_batter_idx >= len(game.batting_order):
        await end_game(chat_id)
        return

    # 🔥 Nayi bowler list banegi (Bottom-to-Top sequence mein)
    game.bowler_list = build_bowler_list(game)

    # 🔥 MAIN LOGIC: Agar bowler ki batting aa gayi, toh uska over skip karo aur agle ko do!
    if old_bowler_id and old_bowler_id in game.bowler_list:
        # Bowler safe hai, wahi continue karega
        game.bowler_idx = game.bowler_list.index(old_bowler_id)
    else:
        # Bowler ki batting aa gayi! Toh agle bowler (Upar wale) ko ball do
        if game.bowler_list:
            game.bowler_idx = old_idx % len(game.bowler_list)
        else:
            game.bowler_idx = 0
            
        # Naya bowler naya over shuru karega
        game.current_over_balls = 0
        game.current_over_zeros = 0

    nb, nbl = get_batter(game), get_bowler(game)
    if not nb or not nbl:
        await end_game(chat_id)
        return

    await send_media_with_fallback(chat_id, 'start.mp4', f"{pe('🔄')} <b>Next Innings!</b>\n\n{pe('🏏')} Batting: {mention_user(nb)}\n{pe('🎯')} Bowling: {mention_user(nbl)}")
    await start_round(chat_id)

async def end_game(chat_id: int):
    game = get_game(chat_id)
    if not game: return

    winner = sorted(game.players, key=lambda p: p.runs, reverse=True)[0]
    best_score = -1
    motm = winner

    for p in game.players:
        score = p.runs + (game.wickets_by_bowler.get(p.id, 0) * 30)
        if score > best_score: 
            best_score = score
            motm = p

    orange_cap = sorted(game.players, key=lambda x: x.runs, reverse=True)[0] if game.players else None
    wkts_list = sorted([(get_player(game, k), v) for k, v in game.wickets_by_bowler.items() if get_player(game, k)], key=lambda x: x[1], reverse=True)
    purple_cap = wkts_list[0] if wkts_list else None

    coin_rewards = {}

    async def save_match_data():
        records = []
        for p in game.players:
            is_winner = (p.id == winner.id)
            earned = (p.runs * 2) + (game.wickets_by_bowler.get(p.id, 0) * 20) + (100 if is_winner else 0)
            coin_rewards[p.id] = earned

            pts = p.runs * 1 + game.wickets_by_bowler.get(p.id, 0) * 2
            if is_winner: pts += 12
            if motm and p.id == motm.id: pts += 5
            if orange_cap and p.id == orange_cap.id: pts += 5
            if purple_cap and purple_cap[0] and p.id == purple_cap[0].id: pts += 5

            if p.id != BOT_ID:
                records.append({
                    "chat_id": chat_id, "user_id": p.id, "runs": p.runs, 
                    "wickets": game.wickets_by_bowler.get(p.id, 0), "points": pts,
                    "created_at": datetime.now(timezone.utc)
                })

            if getattr(game, 'is_tour_match', False) and chat_id in tours:
                tour = tours[chat_id]
                tour.runs[p.id] = tour.runs.get(p.id, 0) + p.runs
                tour.wickets[p.id] = tour.wickets.get(p.id, 0) + game.wickets_by_bowler.get(p.id, 0)
                tour.points[p.id] = tour.points.get(p.id, 0) + pts

        if records:
            try: await db.match_records.insert_many(records)
            except Exception: pass
    await save_match_data()

    is_tour_or_special = getattr(game, 'is_special', False) or getattr(game, 'is_tour_match', False)
    
    img_buf = None
    txt_score = ""
    
    if is_tour_or_special:
        img_buf = await asyncio.to_thread(generate_scoreboard_image, game)
        txt_score = live_score_text(game)
    else:
        # CLEAN TEXT SCOREBOARD FOR NORMAL SOLO (NO IMAGE TO PREVENT STUCK)
        txt_score = f"<blockquote>🏏 <b>SOLO FINAL SCOREBOARD</b>\n\n"
        for idx, p in enumerate(game.players):
            elim_mark = " (OUT)" if getattr(p, 'is_eliminated', False) else ""
            sr = f"{(p.runs / max(1, p.balls)) * 100:.1f}"
            b_balls = game.bowling_balls.get(p.id, 0)
            b_runs = game.bowling_runs.get(p.id, 0)
            b_wkts = game.wickets_by_bowler.get(p.id, 0)
            eco = f"{(b_runs / max(1, b_balls)) * 6:.1f}"
            txt_score += f"{idx+1}. {mention_user(p)}{elim_mark}\n"
            txt_score += f"┣ Bat: {p.runs}({p.balls}) | SR: {sr}\n"
            txt_score += f"┗ Bowl: {b_wkts}W | {b_runs}R | {b_balls}b | Eco: {eco}\n\n"
        txt_score += f"🏆 Winner: <b>{winner.first_name}</b>\n"
        if motm: txt_score += f"🌟 MOTM: {motm.first_name}\n"
        if orange_cap: txt_score += f"🏏 Orange Cap: {orange_cap.first_name} ({orange_cap.runs}R)\n"
        if purple_cap: txt_score += f"🎯 Purple Cap: {purple_cap[0].first_name} ({purple_cap[1]}W)\n"
        txt_score += "</blockquote>\n"

    coin_msg = f"💰 <b>Coins Earned:</b>\n"
    for p in game.players:
        if p.id != BOT_ID:
            coin_msg += f"• {mention_user(p)} : {pe('🪙')} +{coin_rewards[p.id]}\n"

    delete_game(chat_id)

    db_summary = {
        'players': [{
            'id': p.id, 'username': p.username, 'first_name': p.first_name,
            'runs': p.runs, 'balls': p.balls, 'fours': p.fours, 'sixes': p.sixes,
            'bowling_balls': game.bowling_balls.get(p.id, 0),
            'bowling_runs': game.bowling_runs.get(p.id, 0),
            'wickets': game.wickets_by_bowler.get(p.id, 0),
            'coins_earned': coin_rewards[p.id]
        } for p in game.players if p.id != BOT_ID],
        'motmId': motm.id if motm else 0, 'winnerId': winner.id
    }
    asyncio.create_task(update_stats_mongo(db_summary, 'tour' if getattr(game, 'is_special', False) else 'solo'))

    # 🔥 FIX: Link Button Add Kar Diya
    btn_rows = [[{"text": "Stars Playzone", "url": "https://t.me/+oH7fUThgRhNiOTRl", "style": "primary"}]]
    final_kbd = InlineKeyboardMarkup.de_json({"inline_keyboard": btn_rows})

    full_text = txt_score + coin_msg

    if img_buf:
        try: 
            await bot.send_photo(chat_id, img_buf.getvalue(), caption=coin_msg, parse_mode='HTML', reply_markup=final_kbd)
        except Exception as e: 
            await bot.send_message(chat_id, full_text, parse_mode='HTML', reply_markup=final_kbd)
    else:
        # 🔥 FIX: Normal Solo aur Botplay ke liye soloscore.png bhejna
        await send_media_with_fallback(chat_id, 'soloscore.png', full_text, reply_markup=final_kbd)

    send_log(f"Match Ended in Chat {chat_id}. Winner: {winner.first_name}")

    try:
        channel_caption = f"{pe('🏆')} <b>Match Result</b>\nGroup ID: <code>{chat_id}</code>\nWinner: <b>{winner.first_name}</b>\n\n{txt_score}"
        if img_buf: 
            await bot.send_photo(SCORE_CHANNEL_ID, img_buf.getvalue(), caption=channel_caption, parse_mode='HTML')
        else: 
            await bot.send_message(SCORE_CHANNEL_ID, channel_caption, parse_mode='HTML')
    except Exception as e: 
        pass

async def begin_game(chat_id: int):
    game = get_game(chat_id)
    if not game or game.status != 'waiting': return
    if len(game.players) < 2:
        try: await bot.send_message(chat_id, f"{pe('❌')} Need at least 2 players to start!")
        except Exception: pass
        return

    if getattr(game, 'lobby_timer_task', None): game.lobby_timer_task.cancel()
    if getattr(game, 'lobby_message_id', None):
        try: await bot.unpin_chat_message(chat_id, game.lobby_message_id)
        except Exception: pass

    p_ids = [p.id for p in game.players]
    # 🔥 FIX: No shuffling! Sequence wise play (Top to Bottom)
    game.batting_order = p_ids.copy()
    
    game.status = 'playing'
    game.awaiting_bat = False
    game.group_link = await get_group_link(chat_id)
    game.current_over_balls = 0
    game.current_over_zeros = 0
    game.bowler_idx = 0
    game.bowler_list = build_bowler_list(game)

    order_lines = "\n".join([f"  {i+1}. {mention_user(get_player(game, id))}" for i, id in enumerate(game.batting_order)])
    mode_note = f"<i>6-ball overs · Max 4 Overs (24 Balls) limit per batsman · Auto-rotating bowlers</i> 🏟️" if getattr(game, 'is_special', False) else f"<i>{game.over_balls}-ball overs · Zero max {zero_limit(game)} per over · Batter types 0–6 in the chat!</i> 🤫"

    text = f"{pe('🏏')} <b>{'Stars Special Match' if getattr(game, 'is_special', False) else 'Solo Hand Cricket'} — Game On!</b>\n\n<b>Batting Order:</b>\n{order_lines}\n\n{mode_note}"

    await send_media_with_fallback(chat_id, 'bat_start.mp4', text)
    await start_round(chat_id)

# ==========================================
# 🎙️ COMMENTARY TOGGLE COMMAND (/cm)
# ==========================================
@bot.message_handler(commands=['cm'])
async def cm_cmd(message):
    try: run_safe_track(message)
    except: pass
        
    if not is_bot_admin(message.from_user.id): 
        return await bot.reply_to(message, f"{pe('⛔')} Only Bot Admins can toggle global commentary.", parse_mode='HTML')
        
    rows = [
        [{"text": "Hindi", "callback_data": "cm_set:hi", "style": "primary"},
         {"text": "English", "callback_data": "cm_set:en", "style": "primary"}],
        [{"text": "Turn OFF / Cancel", "callback_data": "cm_set:off", "style": "danger"}]
    ]
    kbd = InlineKeyboardMarkup.de_json({"inline_keyboard": rows})
    await bot.reply_to(message, "🎙️ <b>Commentary Settings</b>\n\nChoose the commentary language or turn it off:", parse_mode='HTML', reply_markup=kbd)

@bot.callback_query_handler(func=lambda call: call.data.startswith("cm_set:"))
async def cb_cm_set(call):
    if not is_bot_admin(call.from_user.id):
        return await bot.answer_callback_query(call.id, "Not Authorized.", show_alert=True)
        
    action = call.data.split(":")[1]
    global GLOBAL_COMMENTARY, GLOBAL_COMMENTARY_LANG
    
    if action == "off":
        GLOBAL_COMMENTARY = False
        text = "🎙️ Global Commentary is now <b>OFF</b> 🔴"
    else:
        GLOBAL_COMMENTARY = True
        GLOBAL_COMMENTARY_LANG = action
        lang_name = "Hindi" if action == "hi" else "English"
        text = f"🎙️ Global Commentary is now <b>ON ({lang_name})</b> 🟢"
        
    await bot.answer_callback_query(call.id, "Settings updated!")
    try: await bot.edit_message_text(text, call.message.chat.id, call.message.message_id, parse_mode='HTML')
    except: pass


# ==========================================
# 🏆 ADVANCED RANKINGS & LEADERBOARD SYSTEM
# ==========================================
@bot.message_handler(commands=['rankings', 'rank'])
async def rankings_cmd(message):
    try: run_safe_track(message)
    except: pass
    chat_id = message.chat.id
    user_id = message.from_user.id
    user_name = message.from_user.first_name

    try:
        pipeline = [
            {"$group": {"_id": "$user_id", "pts": {"$sum": "$points"}}},
            {"$sort": {"pts": -1}}
        ]
        cursor = db.match_records.aggregate(pipeline)
        all_records = await cursor.to_list(length=None)

        if not all_records:
            return await bot.reply_to(message, f"{pe('📭')} No rankings available yet.")

        total_users = len(all_records)
        user_rank = "N/A"
        for i, record in enumerate(all_records):
            if record["_id"] == user_id:
                user_rank = i + 1
                break

        text = f"✨ OVERALL LEADERBOARD\n\n"
        text += f"🧑‍🚀 <b><a href='tg://user?id={user_id}'>{html.escape(user_name)}</a></b> — #{user_rank}/{total_users}\n"
        text += f"━━━━━━━━━━━━━━\n\n"

        top_10 = all_records[:10]
        for i, r in enumerate(top_10):
            u_id = r["_id"]
            pts = int(r["pts"])
            u_info = await db.user_map.find_one({"id": u_id})
            name = u_info["firstName"] if u_info else f"User {u_id}"
            name_esc = html.escape(name[:15])
            name_link = f"<a href='tg://user?id={u_id}'>{name_esc}</a>"

            if i == 0: prefix = "🥇"
            elif i == 1: prefix = "🥈"
            elif i == 2: prefix = "🥉"
            else: prefix = f"{i+1}."

            text += f"{prefix} <b>{name_link}</b> — {pts} Pts\n\n"

        rows = [
            [{"text": "NEXT", "callback_data": "rank:overall:2", "style": "primary"}],
            [{"text": "MATCHES TODAY", "callback_data": "rank:today:1", "style": "primary"}],
            [{"text": "STREAK", "callback_data": "rank:streak:1", "style": "primary"}, 
             {"text": "WEALTHY", "callback_data": "rank:wealthy:1", "style": "primary"}],
            [{"text": "RUNS", "callback_data": "rank:runs:1", "style": "primary"}, 
             {"text": "WICKETS", "callback_data": "rank:wickets:1", "style": "primary"}],
            [{"text": "MATCHES", "callback_data": "rank:matches:1", "style": "primary"}, 
             {"text": "DUCKS", "callback_data": "rank:ducks:1", "style": "primary"}],
            [{"text": "100s", "callback_data": "rank:100s:1", "style": "primary"}, 
             {"text": "50s", "callback_data": "rank:50s:1", "style": "primary"}],
            [{"text": "HAT-TRICKS", "callback_data": "rank:hattricks:1", "style": "primary"}, 
             {"text": "POTM", "callback_data": "rank:potm:1", "style": "primary"}],
            [{"text": "OVERALL", "callback_data": "rank:overall:1", "style": "success"}]
        ]
        kbd = InlineKeyboardMarkup.de_json({"inline_keyboard": rows})
        await bot.send_message(chat_id, text, parse_mode='HTML', reply_markup=kbd)

    except Exception as e:
        print(f"Rankings Error: {e}")
        await bot.reply_to(message, f"❌ Error loading rankings: {e}")

@bot.callback_query_handler(func=lambda call: call.data.startswith("rank:"))
async def cb_rankings_buttons(call):
    parts = call.data.split(":")
    action = parts[1]
    page = int(parts[2]) if len(parts) > 2 else 1

    await bot.answer_callback_query(call.id, "Loading Data...")
    
    titles = {
        "overall": "✨ OVERALL LEADERBOARD", "wealthy": "⚜️ WEALTHY LEADERBOARD",
        "runs": "🏏 TOP RUN SCORERS", "wickets": "🎯 TOP WICKET TAKERS",
        "matches": "🎮 MOST MATCHES PLAYED", "ducks": "🦆 MOST DUCKS (ZEROS)",
        "100s": "💯 MOST CENTURIES", "50s": "🛡️ MOST HALF-CENTURIES",
        "hattricks": "👑 MOST HAT-TRICKS", "potm": "🌟 PLAYER OF THE MATCH AWARDS",
        "streak": "🔥 LONGEST WINNING STREAKS", "today": "🎮 MATCHES PLAYED TODAY"
    }
    
    title = titles.get(action, "LEADERBOARD")
    leaderboard_data = []
    
    try:
        if action == "overall":
            pipeline = [{"$group": {"_id": "$user_id", "pts": {"$sum": "$points"}}}, {"$sort": {"pts": -1}}]
            cursor = db.match_records.aggregate(pipeline)
            records = await cursor.to_list(length=None)
            for r in records:
                u_id = r["_id"]
                u_info = await db.user_map.find_one({"id": u_id})
                name = u_info["firstName"] if u_info else f"User {u_id}"
                leaderboard_data.append({"name": name, "val": int(r["pts"]), "id": u_id})

        elif action == "today":
            from datetime import datetime, timezone
            now = datetime.now(timezone.utc)
            start_of_today = now.replace(hour=0, minute=0, second=0, microsecond=0)
            pipeline = [
                {"$match": {"created_at": {"$gte": start_of_today}}},
                {"$group": {"_id": "$user_id", "count": {"$sum": 1}}}
            ]
            cursor = db.match_records.aggregate(pipeline)
            records = await cursor.to_list(length=None)
            for r in records:
                u_id = r["_id"]
                u_info = await db.user_map.find_one({"id": u_id})
                name = u_info["firstName"] if u_info else f"User {u_id}"
                leaderboard_data.append({"name": name, "val": r["count"], "id": u_id})
                
        else:
            users = await db.player_stats.find({}).to_list(length=None)
            for u in users:
                val = 0
                if action == "wealthy":
                    val = u.get("coins", 0)
                elif action == "streak":
                    f1 = u.get("solo", {}).get("form", [])
                    f2 = u.get("team", {}).get("form", [])
                    f3 = u.get("tour", {}).get("form", [])
                    def calc_streak(form_list):
                        c = 0
                        for res in form_list:
                            if res == 'W': c += 1
                            else: break
                        return c
                    val = max(calc_streak(f1), calc_streak(f2), calc_streak(f3))
                else:
                    s_solo = u.get("solo", {})
                    s_tour = u.get("tour", {})
                    s_team = u.get("team", {})
                    
                    if action == "runs": val = s_solo.get("total_runs", 0) + s_tour.get("total_runs", 0) + s_team.get("total_runs", 0)
                    elif action == "wickets": val = s_solo.get("total_wickets", 0) + s_tour.get("total_wickets", 0) + s_team.get("total_wickets", 0)
                    elif action == "matches": val = s_solo.get("matches", 0) + s_tour.get("matches", 0) + s_team.get("matches", 0)
                    elif action == "ducks": val = s_solo.get("ducks", 0) + s_tour.get("ducks", 0) + s_team.get("ducks", 0)
                    elif action == "100s": val = s_solo.get("hundreds", 0) + s_tour.get("hundreds", 0) + s_team.get("hundreds", 0)
                    elif action == "50s": val = s_solo.get("fifties", 0) + s_tour.get("fifties", 0) + s_team.get("fifties", 0)
                    elif action == "hattricks": val = s_solo.get("hattricks", 0) + s_tour.get("hattricks", 0) + s_team.get("hattricks", 0)
                    elif action == "potm": val = s_solo.get("motms", 0) + s_tour.get("motms", 0) + s_team.get("motms", 0)
                
                if val > 0:
                    name = u.get("first_name") or u.get("username") or f"User {u['user_id']}"
                    leaderboard_data.append({"name": name, "val": val, "id": u["user_id"]})
                    
        if not leaderboard_data:
            return await bot.answer_callback_query(call.id, f"No data found for {title}.", show_alert=True)
            
        leaderboard_data.sort(key=lambda x: x["val"], reverse=True)
        
        user_rank = "N/A"
        for i, record in enumerate(leaderboard_data):
            if record["id"] == call.from_user.id:
                user_rank = i + 1
                break
        
        total_users = len(leaderboard_data)
        per_page = 10
        total_pages = (total_users + per_page - 1) // per_page
        
        if page > total_pages: page = 1
            
        start_idx = (page - 1) * per_page
        end_idx = start_idx + per_page
        
        text = f"{title}\n\n"
        text += f"🧑‍🚀 <b><a href='tg://user?id={call.from_user.id}'>{html.escape(call.from_user.first_name)}</a></b> — #{user_rank}/{total_users}\n"
        text += f"━━━━━━━━━━━━━━\n\n"
        
        page_data = leaderboard_data[start_idx:end_idx]
        for i, r in enumerate(page_data):
            actual_rank = start_idx + i + 1
            if actual_rank == 1: prefix = "🥇"
            elif actual_rank == 2: prefix = "🥈"
            elif actual_rank == 3: prefix = "🥉"
            else: prefix = f"{actual_rank}."
            
            suffix = " Coins" if action == "wealthy" else (" Pts" if action == "overall" else (" Streak" if action == "streak" else ""))
            name_link = f"<a href='tg://user?id={r['id']}'>{html.escape(r['name'][:15])}</a>"
            text += f"{prefix} <b>{name_link}</b> — {r['val']}{suffix}\n\n"
            
        next_page = page + 1 if page < total_pages else 1
        prev_page = page - 1 if page > 1 else total_pages
        
        def btn_style(btn_action):
            return "success" if action == btn_action else "primary"

        nav_row = []
        if total_pages > 1:
            if page > 1: nav_row.append({"text": "BACK", "callback_data": f"rank:{action}:{prev_page}", "style": "primary"})
            if page < total_pages: nav_row.append({"text": "NEXT", "callback_data": f"rank:{action}:{next_page}", "style": "primary"})

        rows = []
        if nav_row: rows.append(nav_row)

        rows.extend([
            [{"text": "MATCHES TODAY", "callback_data": "rank:today:1", "style": btn_style("today")}],
            [{"text": "STREAK", "callback_data": "rank:streak:1", "style": btn_style("streak")}, 
             {"text": "WEALTHY", "callback_data": "rank:wealthy:1", "style": btn_style("wealthy")}],
            [{"text": "RUNS", "callback_data": "rank:runs:1", "style": btn_style("runs")}, 
             {"text": "WICKETS", "callback_data": "rank:wickets:1", "style": btn_style("wickets")}],
            [{"text": "MATCHES", "callback_data": "rank:matches:1", "style": btn_style("matches")}, 
             {"text": "DUCKS", "callback_data": "rank:ducks:1", "style": btn_style("ducks")}],
            [{"text": "100s", "callback_data": "rank:100s:1", "style": btn_style("100s")}, 
             {"text": "50s", "callback_data": "rank:50s:1", "style": btn_style("50s")}],
            [{"text": "HAT-TRICKS", "callback_data": "rank:hattricks:1", "style": btn_style("hattricks")}, 
             {"text": "POTM", "callback_data": "rank:potm:1", "style": btn_style("potm")}],
            [{"text": "OVERALL", "callback_data": "rank:overall:1", "style": btn_style("overall")}]
        ])
        kbd = InlineKeyboardMarkup.de_json({"inline_keyboard": rows})
        
        try: await bot.edit_message_text(text, call.message.chat.id, call.message.message_id, parse_mode='HTML', reply_markup=kbd)
        except Exception: pass
        
    except Exception as e:
        print(f"Rankings Filter Error: {e}")
        await bot.answer_callback_query(call.id, "Error loading leaderboard.", show_alert=True)
        
# ==========================================
# 11. AI GAME MODE (1v1 in DM)
# ==========================================
@bot.message_handler(commands=['playai'])
async def playai_cmd(m):
    run_safe_track(m)
    if m.chat.type != 'private': 
        return await bot.reply_to(m, f"{pe('⚠️')} <b>Please use /playai in my DM!</b>", parse_mode='HTML')

    if m.from_user.id in ai_games:
        game = ai_games[m.from_user.id]
        now = datetime.now(timezone.utc)
        if (now - game.last_update).total_seconds() < 60:
            return await bot.reply_to(m, f"{pe('⚠️')} <b>You already have an active AI match running.</b> Finish it or wait 60s for it to timeout.", parse_mode='HTML')
        else:
            del ai_games[m.from_user.id]

    ai_games[m.from_user.id] = AIGame(user_id=m.from_user.id)

    txt = (f"{pe('🤖')} <b>WELCOME TO AI MODE!</b>\n\n"
           f"Here you will play a 1v1 Hand Cricket match against the Bot.\n\n"
           f"📖 <b>Instructions:</b>\n"
           f"1. Select a difficulty level.\n"
           f"2. Win the Toss to choose Bat/Bowl.\n"
           f"3. Score runs by selecting numbers (1-6).\n"
           f"4. Unlimited overs! You play until WICKET.\n\n"
           f"Select Difficulty Level to begin:")

    rows = [
        [{"text": "🟢 Easy", "callback_data": "aip:diff:easy", "style": "success"}],
        [{"text": "🟡 Normal", "callback_data": "aip:diff:normal", "style": "primary"}],
        [{"text": "🔴 Hard", "callback_data": "aip:diff:hard", "style": "danger"}]
    ]
    kbd = InlineKeyboardMarkup.de_json({"inline_keyboard": rows})
    msg = await bot.send_message(m.chat.id, txt, parse_mode='HTML', reply_markup=kbd)
    ai_games[m.from_user.id].msg_id = msg.message_id

@bot.callback_query_handler(func=lambda call: call.data.startswith("aip:"))
async def ai_cb_handler(call):
    uid = call.from_user.id
    if uid not in ai_games: 
        return await bot.answer_callback_query(call.id, "Game not found.", show_alert=True)

    game = ai_games[uid]
    now = datetime.now(timezone.utc)

    if (now - game.last_update).total_seconds() > 60:
        del ai_games[uid]
        try: 
            await bot.edit_message_text(f"{pe('❌')} <b>Match Cancelled!</b> (60 seconds timeout)", uid, game.msg_id, parse_mode='HTML')
        except: 
            pass
        return await bot.answer_callback_query(call.id, "Match Cancelled due to inactivity!", show_alert=True)

    game.last_update = now 
    parts = call.data.split(':')
    cmd = parts[1]

    if cmd == 'diff':
        game.diff = parts[2]
        game.state = 'toss'
        rows = [[{"text": "Odd", "callback_data": "aip:toss:odd", "style": "primary"}, {"text": "Even", "callback_data": "aip:toss:even", "style": "primary"}]]
        kbd = InlineKeyboardMarkup.de_json({"inline_keyboard": rows})
        await bot.edit_message_text(f"{pe('🪙')} <b>TOSS TIME</b>\n\nCall Odd or Even:", uid, game.msg_id, parse_mode='HTML', reply_markup=kbd)
        await bot.answer_callback_query(call.id)

    elif cmd == 'toss':
        game.user_toss = parts[2]
        game.state = 'toss_num'
        rows = [
            [{"text": "1", "callback_data": "aip:num:1", "style": "primary"}, {"text": "2", "callback_data": "aip:num:2", "style": "primary"}, {"text": "3", "callback_data": "aip:num:3", "style": "primary"}],
            [{"text": "4", "callback_data": "aip:num:4", "style": "primary"}, {"text": "5", "callback_data": "aip:num:5", "style": "primary"}, {"text": "6", "callback_data": "aip:num:6", "style": "primary"}]
        ]
        kbd = InlineKeyboardMarkup.de_json({"inline_keyboard": rows})
        await bot.edit_message_text(f"{pe('🪙')} <b>TOSS TIME</b>\n\nChoose a number (1-6):", uid, game.msg_id, parse_mode='HTML', reply_markup=kbd)
        await bot.answer_callback_query(call.id)

    elif cmd == 'num':
        user_num = int(parts[2])
        bot_num = random.randint(1,6)
        total = user_num + bot_num
        is_even = (total % 2 == 0)
        user_won = (is_even and game.user_toss == 'even') or (not is_even and game.user_toss == 'odd')

        text = f"You chose: {user_num}\nBot chose: {bot_num}\nTotal: {total} ({'Even' if is_even else 'Odd'})\n\n"
        if user_won:
            text += f"🎉 <b>You won the toss!</b> Choose to Bat or Bowl:"
            rows = [[{"text": f"🏏 Bat", "callback_data": "aip:opt:bat", "style": "success"}, {"text": f"🎯 Bowl", "callback_data": "aip:opt:bowl", "style": "danger"}]]
            kbd = InlineKeyboardMarkup.de_json({"inline_keyboard": rows})
        else:
            bot_choice = secrets.choice(['bat', 'bowl'])
            text += f"{pe('🤖')} <b>Bot won the toss</b> and chose to {bot_choice} first.\n\nClick below to start."
            game.user_batting = (bot_choice == 'bowl')
            rows = [[{"text": "Start Match", "callback_data": "aip:start", "style": "success"}]]
            kbd = InlineKeyboardMarkup.de_json({"inline_keyboard": rows})
        await bot.edit_message_text(text, uid, game.msg_id, parse_mode='HTML', reply_markup=kbd)
        await bot.answer_callback_query(call.id)

    elif cmd == 'opt':
        game.user_batting = (parts[2] == 'bat')
        rows = [[{"text": "Start Match", "callback_data": "aip:start", "style": "success"}]]
        kbd = InlineKeyboardMarkup.de_json({"inline_keyboard": rows})
        await bot.edit_message_text(f"{pe('✅')} Choice locked. Ready?", uid, game.msg_id, parse_mode='HTML', reply_markup=kbd)
        await bot.answer_callback_query(call.id)

    elif cmd == 'start' or cmd == 'next':
        if game.innings == 1: 
            txt = f"{pe('🏏')} <b>Innings 1</b>\n\n{'You are BATTING' if game.user_batting else 'You are BOWLING'}\n\nChoose your number:"
        else: 
            txt = f"{pe('🏏')} <b>Innings 2</b>\n\nTarget: {game.target}\n{'You are BATTING' if game.user_batting else 'You are BOWLING'}\n\nChoose your number:"
        rows = [
            [{"text": "1", "callback_data": "aip:ball:1", "style": "primary"}, {"text": "2", "callback_data": "aip:ball:2", "style": "primary"}, {"text": "3", "callback_data": "aip:ball:3", "style": "primary"}],
            [{"text": "4", "callback_data": "aip:ball:4", "style": "primary"}, {"text": "5", "callback_data": "aip:ball:5", "style": "primary"}, {"text": "6", "callback_data": "aip:ball:6", "style": "primary"}]
        ]
        kbd = InlineKeyboardMarkup.de_json({"inline_keyboard": rows})
        await bot.edit_message_text(txt, uid, game.msg_id, parse_mode='HTML', reply_markup=kbd)
        await bot.answer_callback_query(call.id)

    elif cmd == 'ball':
        user_num = int(parts[2])
        bot_num = secrets.choice([1,2,3,4,5,6])
        if game.diff == 'hard' and game.history:
            most_freq = max(set(game.history), key=game.history.count)
            if random.random() < 0.3: 
                bot_num = int(most_freq)
        game.history.append(str(user_num))

        bat_num = user_num if game.user_batting else bot_num
        bowl_num = bot_num if game.user_batting else user_num

        out = (bat_num == bowl_num) 
        if not out:
            if game.user_batting: game.u_runs += bat_num
            else: game.ai_runs += bat_num

        if game.user_batting: game.u_balls += 1
        else: game.ai_balls += 1

        end_innings = out 
        if game.innings == 2 and ((game.user_batting and game.u_runs >= game.target) or (not game.user_batting and game.ai_runs >= game.target)):
            end_innings = True

        txt = f"You played: {user_num}\nBot played: {bot_num}\n\n"
        if out: 
            txt += f"💥 <b>WICKET!</b>\n"
        else: 
            txt += f"🏃 <b>{bat_num} Runs scored!</b>\n"
        txt += f"\n📊 Score: {game.u_runs if game.user_batting else game.ai_runs} / {game.u_balls if game.user_batting else game.ai_balls} balls"

        if end_innings:
            if game.innings == 1:
                game.target = (game.u_runs if game.user_batting else game.ai_runs) + 1
                game.innings = 2
                game.user_batting = not game.user_batting
                game.history = []
                txt += f"\n\n{pe('🛑')} <b>Innings Over!</b>\nTarget: {game.target}"
                rows = [[{"text": "Start Innings 2", "callback_data": "aip:next", "style": "success"}]]
                kbd = InlineKeyboardMarkup.de_json({"inline_keyboard": rows})
            else:
                u_won = (game.u_runs >= game.target) if game.innings==2 and game.user_batting else (game.u_runs > game.ai_runs)
                is_tie = (game.u_runs == game.ai_runs)

                if is_tie: 
                    txt += f"\n\n{pe('🤝')} <b>Match Tied!</b> (+10 Coins)"
                    await add_coins(uid, 10, "AI Match Tie")
                elif u_won: 
                    try:
                        earned = 75
                        u_data = await get_stats(uid, 'overall')
                        expiry = u_data.get("booster_expiry")
                        if expiry and expiry.replace(tzinfo=timezone.utc) > datetime.now(timezone.utc): 
                            earned *= 2
                        txt += f"\n\n🏆 <b>YOU WON!</b> (+{earned} Coins)"
                        await add_coins(uid, earned, "AI Match Win")
                    except Exception: pass
                else: 
                    txt += f"\n\n{pe('😔')} <b>BOT WON!</b> (+30 Coins)"
                    await add_coins(uid, 30, "AI Match Loss")

                txt += f"\n\nFinal Score:\nYou: {game.u_runs}\nBot: {game.ai_runs}"
                del ai_games[uid]
                await bot.edit_message_text(txt, uid, game.msg_id, parse_mode='HTML')
                return await bot.answer_callback_query(call.id)
        else:
            rows = [[{"text": "Next Ball", "callback_data": "aip:next", "style": "primary"}]]
            kbd = InlineKeyboardMarkup.de_json({"inline_keyboard": rows})
        await bot.edit_message_text(txt, uid, game.msg_id, parse_mode='HTML', reply_markup=kbd)
        await bot.answer_callback_query(call.id)

# ==========================================
# 12. GENERAL & NEW TOUR COMMANDS
# ==========================================
async def resolve_target_user_id(message, part: str) -> Optional[int]:
    if part.isdigit():
        return int(part)
    if part.startswith('@'):
        u_name = part[1:]
        u_info = await db.user_map.find_one({"username": re.compile(f"^{u_name}$", re.I)})
        if u_info:
            return u_info['id']
    if message.entities:
        for ent in message.entities:
            if ent.type == 'text_mention' and ent.user:
                return ent.user.id
    return None

@bot.message_handler(commands=['mention'])
async def mention_cmd(message):
    run_safe_track(message)
    if message.chat.type == 'private': return
    if message.chat.id not in tours:
        return await bot.reply_to(message, f"{pe('⚠️')} No active tour in this group.")
    if not await check_bot_admin_access(message): return
    
    parts = message.text.split()
    if len(parts) < 2:
        return await bot.reply_to(message, f"{pe('⚠️')} Usage: <code>/mention &lt;group_name&gt; [@user/id]</code>", parse_mode='HTML')
    
    grp_name = parts[1]
    tour = tours[message.chat.id]
    if grp_name not in tour.groups:
        return await bot.reply_to(message, f"{pe('❌')} Group {html.escape(grp_name)} not found.")
    
    players_to_dm = []
    if len(parts) >= 3:
        uid = await resolve_target_user_id(message, parts[2])
        if not uid:
            return await bot.reply_to(message, f"{pe('❌')} User not found.")
        p = next((p for p in tour.groups[grp_name] if p.id == uid), None)
        if not p:
            return await bot.reply_to(message, f"{pe('❌')} User not in Group {html.escape(grp_name)}.")
        players_to_dm.append(p)
    else:
        players_to_dm = tour.groups[grp_name]
    
    group_link = await get_group_link(message.chat.id)
    c_id = str(message.chat.id).replace("-100", "")
    if not group_link:
        group_link = f"https://t.me/c/{c_id}/999999999"
    
    rows = [[{"text": "📍 Go to Venue", "url": group_link, "style": "primary"}]]
    kbd = InlineKeyboardMarkup.de_json({"inline_keyboard": rows})
    
    sent_count = 0
    for p in players_to_dm:
        try:
            await bot.send_message(p.id, f"📢 <b>TOUR MATCH ALERT!</b>\n\nHey {html.escape(p.first_name)}, your Tour Match for <b>Group {html.escape(grp_name)}</b> is starting soon or currently active!\n\nPlease join the venue immediately using the button below.", parse_mode='HTML', reply_markup=kbd)
            sent_count += 1
            await asyncio.sleep(0.05)
        except Exception:
            pass
    
    await bot.reply_to(message, f"{pe('✅')} Successfully notified {sent_count}/{len(players_to_dm)} players in Group {html.escape(grp_name)}.", parse_mode='HTML')

@bot.message_handler(commands=['touraddruns'])
async def touraddruns_cmd(message):
    run_safe_track(message)
    if message.chat.id not in tours:
        return await bot.reply_to(message, f"{pe('⚠️')} No active tour in this group.")
    if not await check_bot_admin_access(message):
        return
    parts = message.text.split()
    if len(parts) < 3:
        return await bot.reply_to(message, f"{pe('⚠️')} Usage: <code>/touraddruns &lt;@user/id&gt; &lt;runs&gt;</code>", parse_mode='HTML')
    
    uid = await resolve_target_user_id(message, parts[1])
    if not uid:
        return await bot.reply_to(message, f"{pe('❌')} User not found.")
    try:
        val = int(parts[2])
    except ValueError:
        return await bot.reply_to(message, f"{pe('❌')} Invalid runs value.")
    
    tour = tours[message.chat.id]
    tour.runs[uid] = tour.runs.get(uid, 0) + val
    await bot.reply_to(message, f"{pe('✅')} Successfully added <b>{val} runs</b> to user <code>{uid}</code>. Total: <b>{tour.runs[uid]}</b>", parse_mode='HTML')

@bot.message_handler(commands=['touraddwickets'])
async def touraddwickets_cmd(message):
    run_safe_track(message)
    if message.chat.id not in tours:
        return await bot.reply_to(message, f"{pe('⚠️')} No active tour in this group.")
    if not await check_bot_admin_access(message):
        return
    parts = message.text.split()
    if len(parts) < 3:
        return await bot.reply_to(message, f"{pe('⚠️')} Usage: <code>/touraddwickets &lt;@user/id&gt; &lt;wickets&gt;</code>", parse_mode='HTML')
    
    uid = await resolve_target_user_id(message, parts[1])
    if not uid:
        return await bot.reply_to(message, f"{pe('❌')} User not found.")
    try:
        val = int(parts[2])
    except ValueError:
        return await bot.reply_to(message, f"{pe('❌')} Invalid wickets value.")
    
    tour = tours[message.chat.id]
    tour.wickets[uid] = tour.wickets.get(uid, 0) + val
    await bot.reply_to(message, f"{pe('✅')} Successfully added <b>{val} wickets</b> to user <code>{uid}</code>. Total: <b>{tour.wickets[uid]}</b>", parse_mode='HTML')

@bot.message_handler(commands=['touraddpoints'])
async def touraddpoints_cmd(message):
    run_safe_track(message)
    if message.chat.id not in tours:
        return await bot.reply_to(message, f"{pe('⚠️')} No active tour in this group.")
    if not await check_bot_admin_access(message):
        return
    parts = message.text.split()
    if len(parts) < 3:
        return await bot.reply_to(message, f"{pe('⚠️')} Usage: <code>/touraddpoints &lt;@user/id&gt; &lt;points&gt;</code>", parse_mode='HTML')
    
    uid = await resolve_target_user_id(message, parts[1])
    if not uid:
        return await bot.reply_to(message, f"{pe('❌')} User not found.")
    try:
        val = int(parts[2])
    except ValueError:
        return await bot.reply_to(message, f"{pe('❌')} Invalid points value.")
    
    tour = tours[message.chat.id]
    tour.points[uid] = tour.points.get(uid, 0) + val
    await bot.reply_to(message, f"{pe('✅')} Successfully added <b>{val} points</b> to user <code>{uid}</code>. Total: <b>{tour.points[uid]}</b>", parse_mode='HTML')

@bot.message_handler(commands=['removetourplayer'])
async def removetourplayer_cmd(message):
    run_safe_track(message)
    if message.chat.id not in tours:
        return await bot.reply_to(message, f"{pe('⚠️')} No active tour in this group.")
    if not await check_bot_admin_access(message):
        return
    parts = message.text.split()
    if len(parts) < 2:
        return await bot.reply_to(message, f"{pe('⚠️')} Usage: <code>/removetourplayer &lt;@user/id&gt;</code>", parse_mode='HTML')
    
    uid = await resolve_target_user_id(message, parts[1])
    if not uid:
        return await bot.reply_to(message, f"{pe('❌')} User not found.")
    
    tour = tours[message.chat.id]
    removed = False
    for g_name, players in tour.groups.items():
        found = [p for p in players if p.id == uid]
        if found:
            tour.groups[g_name].remove(found[0])
            removed = True
            break
            
    if removed:
        await bot.reply_to(message, f"{pe('✅')} Removed user <code>{uid}</code> from the tour successfully.", parse_mode='HTML')
    else:
        await bot.reply_to(message, f"{pe('⚠️')} User <code>{uid}</code> not found in any tour group.", parse_mode='HTML')

@bot.message_handler(commands=['tourcancel'])
async def tourcancel_cmd(message):
    try: 
        run_safe_track(message)
    except: 
        pass
    
    chat_id = message.chat.id
    game = get_game(chat_id)
    
    # 1. Check karo ki tour match chal raha hai ya nahi
    if not game or not getattr(game, 'is_tour_match', False):
        return await bot.reply_to(message, f"{pe('⚠️')} No active Tour Match running in this group.")
        
    # 2. Sirf Host ya Admin cancel kar sakta hai
    if not is_bot_admin(message.from_user.id) and message.from_user.id != game.host_id:
        return await bot.reply_to(message, f"{pe('⛔')} Only the Match Host or a Bot Admin can cancel this tour match.")
        
    # 3. Match cancel karke group free karo (Tour delete nahi hoga)
    delete_game(chat_id)
    await bot.reply_to(message, f"{pe('✅')} <b>Tour Match has been cancelled!</b>\nThe group is now free for the next match. Your Tour is safe.", parse_mode='HTML')
    
@bot.message_handler(commands=['botplay'])
async def botplay_cmd(message):
    run_safe_track(message)
    if message.chat.type == 'private': 
        return await bot.reply_to(message, f"{pe('⚠️')} Use this command in a group to play against the Bot!")
    chat_id = message.chat.id
    
    if is_other_game_active(chat_id): 
        return await bot.reply_to(message, f"{pe('⚠️')} A Match is already running in this group! Use /cancel or /match_end first.")
    
    game = Game(chat_id=chat_id, status='playing', host_id=BOT_ID, is_special=False, over_balls=9999, created_at=datetime.now(timezone.utc))
    game.is_bot_match = True
    
    p1 = Player(id=message.from_user.id, username=message.from_user.username or "", first_name=message.from_user.first_name)
    p2 = Player(id=BOT_ID, username=bot_username, first_name="Bot")
    game.players = [p1, p2]
    
    p_ids = [p1.id, p2.id]
    random.shuffle(p_ids)
    game.batting_order = p_ids
    game.awaiting_bat = False
    game.current_over_balls = 0
    game.current_over_zeros = 0
    game.bowler_idx = 0
    game.bowler_list = build_bowler_list(game)
    
    set_game(chat_id, game)
    
    order_lines = "\n".join([f"  {i+1}. {mention_user(get_player(game, id))}" for i, id in enumerate(game.batting_order)])
    text = f"{pe('🤖')} <b>Group 1v1 vs BOT</b>\n\n<b>Batting Order:</b>\n{order_lines}\n\n<i>Unlimited Overs · Play till Wicket!</i> ⚔️"
    
    await send_media_with_fallback(chat_id, 'bat_start.mp4', text)
    await start_round(chat_id)

@bot.message_handler(commands=['extendsolo'])
async def extendsolo_cmd(message):
    solo.run_safe_track(message)
    chat_id = message.chat.id
    
    # 1. Direct solo games dictionary se active match fetch karo
    game = solo.games.get(chat_id) if hasattr(solo, 'games') else None
    if not game:
        try:
            game = get_game(chat_id)
        except Exception:
            game = None
            
    if not game or getattr(game, 'status', None) != 'playing':
        return await bot.reply_to(message, f"{pe('⚠️')} No active solo match to extend.")
        
    user_id = message.from_user.id
    is_admin = await is_group_admin(chat_id, user_id) if 'is_group_admin' in globals() else False
    if hasattr(solo, 'is_bot_admin') and solo.is_bot_admin(user_id):
        is_admin = True
        
    if getattr(game, 'host_id', None) and user_id != game.host_id and not is_admin:
        return await bot.reply_to(message, f"{pe('⛔')} Only the Host or Admin can extend time.")
    
    # 2. Purane timers clear karo
    try:
        if hasattr(solo, 'clear_all_round_timers'):
            solo.clear_all_round_timers(game)
        else:
            clear_all_round_timers(game)
    except Exception as e:
        print(f"Clear timer error: {e}")
    
    async def _extended_timer():
        try: 
            await bot.send_message(chat_id, f"⏳ <b>Host granted +30 Seconds!</b>", parse_mode='HTML')
        except Exception: 
            pass
        await asyncio.sleep(20)
        
        if getattr(game, 'status', None) != 'playing': 
            return
        try: 
            await bot.send_message(chat_id, f"⏳ <b>10 seconds left!</b> Hurry up!", parse_mode='HTML')
        except Exception: 
            pass
        
        await asyncio.sleep(10)
        if getattr(game, 'status', None) != 'playing': 
            return
        
        try:
            if getattr(game, 'awaiting_bat', False): 
                if hasattr(solo, 'eliminate_batter'):
                    await solo.eliminate_batter(chat_id)
                else:
                    await eliminate_batter(chat_id)
            else: 
                if hasattr(solo, 'eliminate_bowler'):
                    await solo.eliminate_bowler(chat_id)
                else:
                    await eliminate_bowler(chat_id)
        except Exception as e:
            print(f"Elimination error after extend: {e}")
            
    if getattr(game, 'awaiting_bat', False):
        setattr(game, 'batter_timer_task', asyncio.create_task(_extended_timer()))
    else:
        setattr(game, 'bowler_timer_task', asyncio.create_task(_extended_timer()))
        
    await bot.reply_to(message, "✅ <b>Time Extended by 30 seconds!</b>", parse_mode='HTML')

@bot.message_handler(commands=['download'])
async def download_cmd(message):
    run_safe_track(message)
    if not is_owner(message.from_user.id): 
        return
    parts = message.text.split(maxsplit=1)
    if len(parts) < 2: 
        return await bot.reply_to(message, "Usage: `/download <filename.mp4/.png/.jpg>`", parse_mode='Markdown')
    filename = parts[1].strip()
    if not message.reply_to_message: 
        return await bot.reply_to(message, f"{pe('⚠️')} Reply to a photo or video to save/update it.")
    
    file_id = None
    if message.reply_to_message.photo:
        file_id = message.reply_to_message.photo[-1].file_id
    elif message.reply_to_message.video:
        file_id = message.reply_to_message.video.file_id
    elif message.reply_to_message.document:
        file_id = message.reply_to_message.document.file_id
        
    if not file_id: 
        return await bot.reply_to(message, f"{pe('❌')} No valid media found in the replied message.")
    
    await bot.reply_to(message, f"{pe('⏳')} Downloading and updating `{filename}`...", parse_mode='Markdown')
    try:
        file_info = await bot.get_file(file_id)
        downloaded_file = await bot.download_file(file_info.file_path)
        
        local_path = os.path.join(os.getcwd(), filename)
        with open(local_path, 'wb') as new_file:
            new_file.write(downloaded_file)
        
        MEDIA_PATH_CACHE[filename] = local_path
        await db.media.update_one({"filename": filename}, {"$set": {"file_id": file_id}}, upsert=True)
        
        await bot.reply_to(message, f"{pe('✅')} `{filename}` successfully updated in Local Storage & MongoDB!", parse_mode='Markdown')
    except Exception as e: 
        await bot.reply_to(message, f"{pe('❌')} Error saving media: {e}")

@bot.message_handler(commands=['themes'])
async def themes_cmd(message):
    run_safe_track(message)
    u = await get_stats(message.from_user.id, 'overall') or {}
    unlocked = u.get("unlocked_themes", ["default"])
    current = u.get("active_theme", "default")

    rows = []
    for t in unlocked:
        prefix = "✅ " if t == current else ""
        rows.append([{"text": f"{prefix}{t.capitalize()} Theme", "callback_data": f"equip_theme:{t}", "style": "primary"}])

    kbd = InlineKeyboardMarkup.de_json({"inline_keyboard": rows})
    await bot.reply_to(message, f"🎨 <b>Select your Stats Profile Theme:</b>\n<i>(Buy more themes from /buy)</i>", parse_mode='HTML', reply_markup=kbd)

@bot.callback_query_handler(func=lambda call: call.data.startswith("equip_theme:"))
async def cb_equip_theme(call):
    theme = call.data.split(":")[1]
    await db.player_stats.update_one({"user_id": call.from_user.id}, {"$set": {"active_theme": theme}})
    await bot.answer_callback_query(call.id, f"✅ Equipped {theme.capitalize()} Theme successfully!", show_alert=True)

@bot.message_handler(commands=['gift'])
async def gift_cmd(message):
    run_safe_track(message)
    if not is_owner(message.from_user.id): 
        return await bot.reply_to(message, f"{pe('❌')} Only Owner can edit gift.", parse_mode='HTML')
    text = f"{pe('🎁')} <b>Shop/Gift Control Panel</b>\n\nStatus: <b>{GIFT_CONFIG['status'].upper()}</b>\nPrice/Amount: <b>{GIFT_CONFIG['amount']} Coins</b>\n\nChoose an action:"
    rows = [
        [{"text": "Turn ON", "callback_data": "gift:on", "style": "success"}, 
         {"text": "Turn OFF", "callback_data": "gift:off", "style": "danger"}],
        [{"text": "Change Amount", "callback_data": "gift:amt", "style": "primary"}]
    ]
    kbd = InlineKeyboardMarkup.de_json({"inline_keyboard": rows})
    await bot.reply_to(message, text, parse_mode='HTML', reply_markup=kbd)

@bot.callback_query_handler(func=lambda call: call.data.startswith("gift:"))
async def cb_gift(call):
    if not is_owner(call.from_user.id):
        return await bot.answer_callback_query(call.id, "Not allowed.", show_alert=True)
        
    action = call.data.split(":")[1]
    if action == "on":
        GIFT_CONFIG["status"] = "on"
        await bot.answer_callback_query(call.id, "Gift Shop Turned ON", show_alert=True)
    elif action == "off":
        GIFT_CONFIG["status"] = "off"
        await bot.answer_callback_query(call.id, "Gift Shop Turned OFF", show_alert=True)
    elif action == "amt":
        WAITING_FOR_GIFT_AMOUNT.add(call.from_user.id)
        await bot.answer_callback_query(call.id, "Send the new gift amount in chat:", show_alert=True)
        return

    text = f"{pe('🎁')} <b>Shop/Gift Control Panel</b>\n\nStatus: <b>{GIFT_CONFIG['status'].upper()}</b>\nPrice/Amount: <b>{GIFT_CONFIG['amount']} Coins</b>\n\nChoose an action:"
    rows = [
        [{"text": "Turn ON", "callback_data": "gift:on", "style": "success"}, 
         {"text": "Turn OFF", "callback_data": "gift:off", "style": "danger"}],
        [{"text": "Change Amount", "callback_data": "gift:amt", "style": "primary"}]
    ]
    kbd = InlineKeyboardMarkup.de_json({"inline_keyboard": rows})
    try: 
        await bot.edit_message_text(text, chat_id=call.message.chat.id, message_id=call.message.message_id, parse_mode='HTML', reply_markup=kbd)
    except Exception: 
        pass

@bot.message_handler(func=lambda m: m.from_user.id in WAITING_FOR_GIFT_AMOUNT)
async def process_gift_amt(message):
    if not message.text.isdigit():
        return await bot.reply_to(message, "Please send a valid number.")
    GIFT_CONFIG["amount"] = int(message.text)
    WAITING_FOR_GIFT_AMOUNT.remove(message.from_user.id)
    await bot.reply_to(message, f"✅ Gift amount updated to {GIFT_CONFIG['amount']} Coins.")

@bot.callback_query_handler(func=lambda call: call.data.startswith("lbc:"))
async def cb_lbc(call):
    _, tf = call.data.split(":")
    chat_id = call.message.chat.id
    img_buf, text = await get_leaderboard_data(chat_id, tf)
    
    await bot.answer_callback_query(call.id, "Loading Leaderboard...")
    try:
        if img_buf:
            media = InputMediaPhoto(img_buf.getvalue(), caption=text, parse_mode='HTML')
            await bot.edit_message_media(media, chat_id=chat_id, message_id=call.message.message_id, reply_markup=get_lbc_keyboard())
        else:
            await bot.edit_message_caption(caption=text, chat_id=chat_id, message_id=call.message.message_id, parse_mode='HTML', reply_markup=get_lbc_keyboard())
    except Exception:
        try: 
            await bot.edit_message_text(text, chat_id=chat_id, message_id=call.message.message_id, parse_mode='HTML', reply_markup=get_lbc_keyboard())
        except Exception: 
            pass

@bot.message_handler(commands=['lbc', 'leaderboard'])
async def lbc_cmd(message):
    run_safe_track(message)
    if message.chat.type == 'private': 
        return await bot.reply_to(message, f"{pe('⚠️')} Leaderboard is only for Groups.")
    try:
        img_buf, text = await get_leaderboard_data(message.chat.id, 'all')
        if img_buf: 
            await bot.send_photo(message.chat.id, img_buf.getvalue(), caption=text, parse_mode='HTML', reply_markup=get_lbc_keyboard())
        else: 
            await bot.reply_to(message, text, parse_mode='HTML', reply_markup=get_lbc_keyboard())
    except Exception as e: 
        await bot.reply_to(message, f"{pe('❌')} Error loading Leaderboard: {e}")

@bot.message_handler(commands=['daily'])
async def daily_cmd(message):
    run_safe_track(message)
    if message.chat.type == 'private': 
        return await bot.reply_to(message, f"{pe('⚠️')} Leaderboard is only for Groups.")
    try:
        img_buf, text = await get_leaderboard_data(message.chat.id, 'daily')
        if img_buf: 
            await bot.send_photo(message.chat.id, img_buf.getvalue(), caption=text, parse_mode='HTML', reply_markup=get_lbc_keyboard())
        else: 
            await bot.reply_to(message, text, parse_mode='HTML', reply_markup=get_lbc_keyboard())
    except Exception: 
        pass

@bot.message_handler(commands=['weekly'])
async def weekly_cmd(message):
    run_safe_track(message)
    if message.chat.type == 'private': 
        return await bot.reply_to(message, f"{pe('⚠️')} Leaderboard is only for Groups.")
    try:
        img_buf, text = await get_leaderboard_data(message.chat.id, 'weekly')
        if img_buf: 
            await bot.send_photo(message.chat.id, img_buf.getvalue(), caption=text, parse_mode='HTML', reply_markup=get_lbc_keyboard())
        else: 
            await bot.reply_to(message, text, parse_mode='HTML', reply_markup=get_lbc_keyboard())
    except Exception: 
        pass

@bot.message_handler(commands=['monthly'])
async def monthly_cmd(message):
    run_safe_track(message)
    if message.chat.type == 'private': 
        return await bot.reply_to(message, f"{pe('⚠️')} Leaderboard is only for Groups.")
    try:
        img_buf, text = await get_leaderboard_data(message.chat.id, '30')
        if img_buf: 
            await bot.send_photo(message.chat.id, img_buf.getvalue(), caption=text, parse_mode='HTML', reply_markup=get_lbc_keyboard())
        else: 
            await bot.reply_to(message, text, parse_mode='HTML', reply_markup=get_lbc_keyboard())
    except Exception: 
        pass

@bot.message_handler(commands=['ping'])
async def ping_cmd(message):
    run_safe_track(message)
    await bot.reply_to(message, "🏓 Pong! Bot is running perfectly.")

@bot.message_handler(commands=['bug'])
async def bug_cmd(message):
    run_safe_track(message)
    parts = message.text.split(maxsplit=1)
    if len(parts) < 2: 
        return await bot.reply_to(message, f"{pe('⚠️')} Usage: <code>/bug &lt;message&gt;</code>", parse_mode='HTML')
    p = Player(id=message.from_user.id, username=message.from_user.username, first_name=message.from_user.first_name)
    log_text = f"🐛 <b>Bug / User Request:</b>\nUser: {mention_user(p)}\nChat ID: <code>{message.chat.id}</code>\nMessage: {html.escape(parts[1])}"
    for adm in list(DYNAMIC_ADMINS) + [ROOT_ADMIN_ID]:
        try: 
            await bot.send_message(adm, log_text, parse_mode='HTML')
        except Exception: 
            pass
    await bot.reply_to(message, f"{pe('✅')} Thanks for it. Okay.", parse_mode='HTML')

@bot.message_handler(commands=['broadcast'])
async def broadcast_cmd(message):
    run_safe_track(message)
    if not is_bot_admin(message.from_user.id): 
        return
    text = message.text.replace('/broadcast', '').strip()
    if not text: 
        return await bot.reply_to(message, f"{pe('⚠️')} Usage: <code>/broadcast &lt;your message&gt;</code>", parse_mode='HTML')
    await bot.reply_to(message, f"{pe('📢')} Broadcast initiated. This may take some time...")
    chats = await db.known_chats.find().to_list(length=None)
    success = 0
    for c in chats:
        try:
            await bot.send_message(c["chat_id"], f"{pe('📢')} <b>BROADCAST MESSAGE</b>\n\n{text}", parse_mode='HTML')
            success += 1
            await asyncio.sleep(0.05)
        except Exception: 
            pass
    await bot.reply_to(message, f"{pe('✅')} Broadcast finished. Sent successfully to {success} out of {len(chats)} chats.", parse_mode='HTML')

@bot.message_handler(commands=['ads'])
async def ads_cmd(message):
    run_safe_track(message)
    if not await check_owner_access(message): 
        return
    WAITING_FOR_ADS.add(message.from_user.id)
    await bot.reply_to(message, f"{pe('📢')} <b>Ads Mode ON!</b>\n\nPlease send the message/post you want to forward to all groups and users.", parse_mode='HTML')

@bot.message_handler(func=lambda m: m.from_user.id in WAITING_FOR_ADS)
async def process_ads(message):
    WAITING_FOR_ADS.remove(message.from_user.id)
    await bot.reply_to(message, f"{pe('⏳')} Broadcast started...")
    chats = await db.known_chats.find().to_list(length=None)
    success = 0
    for c in chats:
        try:
            await bot.forward_message(c["chat_id"], message.chat.id, message.message_id)
            success += 1
            await asyncio.sleep(0.05)
        except Exception: 
            pass
    await bot.reply_to(message, f"{pe('✅')} Ads forwarded to {success} chats.")

@bot.message_handler(commands=['qpromo'])
async def qpromo_cmd(message):
    run_safe_track(message)
    if not await check_owner_access(message): 
        return
    parts = message.text.split()
    if len(parts) != 5: 
        return await bot.reply_to(message, f"{pe('⚠️')} Usage: `/qpromo <CODE> <COINS> <USES> <HOURS>`", parse_mode='HTML')
    code, coins, uses, hours = parts[1], int(parts[2]), int(parts[3]), int(parts[4])
    exp_time = datetime.now(timezone.utc) + timedelta(hours=hours)
    try:
        await db.promo_codes.insert_one({"code": code, "coins": coins, "max_uses": uses, "used_count": 0, "expires_at": exp_time})
        await bot.reply_to(message, f"{pe('✅')} <b>Promo Code Created!</b>\nCode: <code>{code}</code>\nValue: {coins} Coins\nMax Uses: {uses}\nExpires in: {hours} hours.", parse_mode='HTML')
    except Exception as e: 
        await bot.reply_to(message, f"{pe('❌')} Error: {e}")

@bot.message_handler(commands=['coinreset'])
async def cmd_coinreset(message):
    solo.run_safe_track(message)
    if not (is_owner(message.from_user.id) or is_bot_admin(message.from_user.id)):
        return await bot.reply_to(message, "⛔ Only bot admins can use this command.")

    target_id = None
    parts = message.text.split()

    if message.reply_to_message:
        target_id = message.reply_to_message.from_user.id
    elif len(parts) >= 2:
        target_str = parts[1].replace('@', '')
        if target_str.isdigit():
            target_id = int(target_str)
        else:
            u = await db.user_map.find_one({"username": re.compile(f"^{target_str}$", re.I)})
            if u:
                target_id = u["id"]

    if not target_id:
        return await bot.reply_to(message, "⚠️ Reply to a user or provide their Username/ID. \nUsage: <code>/coinreset @username</code>", parse_mode='HTML')

    # Coins ko 0 set karne ke liye database update
    await db.player_stats.update_one({"user_id": target_id}, {"$set": {"coins": 0}}, upsert=True)
    await db.user_map.update_one({"id": target_id}, {"$set": {"coins": 0}}, upsert=True)

    await bot.reply_to(message, f"✅ Successfully reset coins to <b>0</b> for user <code>{target_id}</code>.", parse_mode='HTML')
    
@bot.message_handler(commands=['promo'])
async def promo_cmd(message):
    run_safe_track(message)
    parts = message.text.split()
    if len(parts) < 2: 
        return await bot.reply_to(message, f"{pe('⚠️')} Send a valid promo code. Ex: `/promo VIP100`", parse_mode='HTML')
    code = parts[1].strip()
    user_id = message.from_user.id
    try:
        res_redeem = await db.promo_redeems.find_one({"code": code, "user_id": user_id})
        if res_redeem: 
            return await bot.reply_to(message, f"{pe('⚠️')} You have already redeemed this promo code.")
        promo = await db.promo_codes.find_one({"code": code})
        if not promo: 
            return await bot.reply_to(message, f"{pe('❌')} Invalid Promo Code.")
        if datetime.now(timezone.utc) > promo["expires_at"].replace(tzinfo=timezone.utc): 
            return await bot.reply_to(message, f"{pe('❌')} This promo code has expired.")
        if promo["used_count"] >= promo["max_uses"]: 
            return await bot.reply_to(message, f"{pe('❌')} This promo code is fully used up.")
        await db.promo_codes.update_one({"code": code}, {"$inc": {"used_count": 1}})
        await db.promo_redeems.insert_one({"code": code, "user_id": user_id})
        await add_coins(user_id, promo["coins"], "Promo Code")
        await bot.reply_to(message, f"🎉 <b>PROMO REDEEMED!</b>\n\nYou received <b>{promo['coins']} Coins!</b> {pe('🪙')}", parse_mode='HTML')
    except Exception as e: 
        await bot.reply_to(message, f"{pe('❌')} DB Error: {e}")

@bot.message_handler(commands=['addadmin'])
async def addadmin_cmd(message):
    run_safe_track(message)
    if not await check_owner_access(message): 
        return
    parts = message.text.split()
    if len(parts) < 2 or not parts[1].isdigit(): 
        return await bot.reply_to(message, f"{pe('⚠️')} Usage: <code>/addadmin &lt;User_ID&gt;</code>", parse_mode='HTML')
    u_id = int(parts[1])
    success = await add_bot_admin(u_id)
    if success: 
        await bot.reply_to(message, f"{pe('✅')} User <code>{u_id}</code> added as Bot Admin.", parse_mode='HTML')
    else: 
        await bot.reply_to(message, f"{pe('⚠️')} User is already an Admin.", parse_mode='HTML')

@bot.message_handler(commands=['removeadmin'])
async def removeadmin_cmd(message):
    run_safe_track(message)
    if not await check_owner_access(message): 
        return
    parts = message.text.split()
    if len(parts) < 2 or not parts[1].isdigit(): 
        return await bot.reply_to(message, f"{pe('⚠️')} Usage: `/removeadmin <User_ID>`", parse_mode='HTML')
    u_id = int(parts[1])
    success = await remove_bot_admin(u_id)
    if success: 
        await bot.reply_to(message, f"{pe('✅')} User <code>{u_id}</code> removed from Admins.", parse_mode='HTML')
    else: 
        await bot.reply_to(message, f"{pe('⚠️')} User is not an admin.", parse_mode='HTML')

# ==========================================
# PAGINATED COIN HISTORY COMMAND & HANDLER
# ==========================================
@bot.message_handler(commands=['coinhistory', 'coin_history'])
async def coinhistory_cmd(message):
    solo.run_safe_track(message)
    
    # Check if admin or checking own history
    parts = message.text.split()
    target_id = message.from_user.id
    target_name = html.escape(message.from_user.first_name)
    
    if len(parts) > 2 and is_bot_admin(message.from_user.id):
        # Admin can check others if needed, or fallback to reply
        pass
    elif message.reply_to_message and is_bot_admin(message.from_user.id):
        target_id = message.reply_to_message.from_user.id
        target_name = html.escape(message.reply_to_message.from_user.first_name)

    try:
        history = await db.coin_history.find({"user_id": target_id}).sort("created_at", -1).to_list(length=100)
        if not history: 
            return await bot.reply_to(message, f"📭 No coin history found for <b>{target_name}</b>.", parse_mode='HTML')
            
        page = 0
        per_page = 5
        total_pages = (len(history) + per_page - 1) // per_page
        
        text = generate_coin_history_text(history, target_name, page, per_page)
        kbd = generate_coin_history_keyboard(target_id, page, total_pages)
        
        await bot.reply_to(message, text, parse_mode='HTML', reply_markup=kbd)
    except Exception as e:
        print(f"Coin history error: {e}")

def generate_coin_history_text(history, target_name, page, per_page):
    start = page * per_page
    end = start + per_page
    chunk = history[start:end]
    
    text = f"🪙 <b>Coin History for {target_name} (Page {page + 1}/{max(1, (len(history) + per_page - 1) // per_page)}):</b>\n━━━━━━━━━━━━━━━━━━\n"
    for h in chunk:
        sign = "+" if h.get("amount", 0) > 0 else ""
        text += f"• {sign}{h.get('amount', 0)} Coins | <i>{h.get('reason', 'N/A')}</i>\n"
    return text

def generate_coin_history_keyboard(target_id, page, total_pages):
    rows = []
    nav_row = []
    if page > 0:
        nav_row.append({"text": "⬅️ Back", "callback_data": f"coinhist:{target_id}:{page - 1}", "style": "primary"})
    if page < total_pages - 1:
        nav_row.append({"text": "Next ➡️", "callback_data": f"coinhist:{target_id}:{page + 1}", "style": "primary"})
    if nav_row:
        rows.append(nav_row)
    return InlineKeyboardMarkup.de_json({"inline_keyboard": rows})

@bot.callback_query_handler(func=lambda call: call.data.startswith("coinhist:"))
async def cb_coin_history_page(call):
    parts = call.data.split(":")
    target_id = int(parts[1])
    page = int(parts[2])
    
    try:
        history = await db.coin_history.find({"user_id": target_id}).sort("created_at", -1).to_list(length=100)
        per_page = 5
        total_pages = (len(history) + per_page - 1) // per_page
        
        # Get target name safely
        target_name = "User"
        try:
            chat_user = await bot.get_chat(target_id)
            target_name = html.escape(chat_user.first_name)
        except:
            pass
            
        text = generate_coin_history_text(history, target_name, page, per_page)
        kbd = generate_coin_history_keyboard(target_id, page, total_pages)
        
        await bot.edit_message_text(text, call.message.chat.id, call.message.message_id, parse_mode='HTML', reply_markup=kbd)
        await bot.answer_callback_query(call.id)
    except Exception as e:
        try:
            await bot.answer_callback_query(call.id, "Error loading history page.", show_alert=True)
        except:
            pass

@bot.message_handler(commands=['send'])
async def send_coins_cmd(message):
    run_safe_track(message)
    if not message.reply_to_message: 
        return await bot.reply_to(message, f"{pe('⚠️')} Reply to a user's message to send coins.")

    parts = message.text.split()
    if len(parts) < 2 or not parts[1].isdigit(): 
        return await bot.reply_to(message, f"{pe('⚠️')} Usage: `/send <amount>`", parse_mode='HTML')

    amount = int(parts[1])
    if amount < 10: 
        return await bot.reply_to(message, f"{pe('⚠️')} Minimum transfer amount is 10 coins.")

    sender_id = message.from_user.id
    receiver = message.reply_to_message.from_user

    if sender_id == receiver.id: 
        return await bot.reply_to(message, f"{pe('⚠️')} You cannot send coins to yourself.")

    sender_bal, _, _ = await get_user_balance(sender_id)
    if sender_bal < amount: 
        return await bot.reply_to(message, f"{pe('❌')} Insufficient balance! You have {sender_bal} coins.")

    tax = int(amount * 0.05)
    final_amount = amount - tax

    success = await deduct_coins(sender_id, amount)
    if success: 
        await add_coins(receiver.id, final_amount, f"Received from {message.from_user.first_name}")
        await bot.reply_to(message, f"{pe('✅')} <b>Transfer Successful!</b>\n\n{pe('💸')} Sent: {amount}\n📉 Tax (5%): {tax}\n{pe('🎁')} Received by {html.escape(receiver.first_name)}: {final_amount} Coins", parse_mode='HTML')
        send_log(f"{pe('💸')} {message.from_user.first_name} sent {amount} coins to {receiver.first_name}. (Tax: {tax})")

@bot.message_handler(commands=['host'])
async def host_cmd(message):
    run_safe_track(message)
    game = get_game(message.chat.id)
    if not game: 
        return await bot.reply_to(message, f"{pe('⚠️')} No active game in this chat.")
    host_p = get_player(game, game.host_id)
    if host_p: 
        await bot.reply_to(message, f"{pe('👑')} <b>Current Game Host:</b> {mention_user(host_p)}", parse_mode='HTML')
    else: 
        await bot.reply_to(message, f"{pe('👑')} <b>Current Game Host ID:</b> <code>{game.host_id}</code>", parse_mode='HTML')

@bot.message_handler(commands=['help'])
async def help_cmd(message):
    run_safe_track(message)
    rows = [
        [{"text": "Normal Match Guide", "callback_data": "help_guide:normal", "style": "primary"}],
        [{"text": "Special Match Guide", "callback_data": "help_guide:special", "style": "primary"}],
        [{"text": "Tour Match Guide", "callback_data": "help_guide:tour", "style": "primary"}],
        [{"text": "Team Match Guide", "callback_data": "help_guide:team", "style": "primary"}]
    ]
    kbd = InlineKeyboardMarkup.de_json({"inline_keyboard": rows})
    await bot.reply_to(message, "🛠 <b>Welcome to the Help Center!</b>\n\nChoose a guide to learn more about the commands and features:", parse_mode='HTML', reply_markup=kbd)

@bot.callback_query_handler(func=lambda call: call.data == "help_menu")
async def cb_help_menu(call):
    await bot.answer_callback_query(call.id)
    rows = [[{"text": "Normal Match Guide", "callback_data": "help_guide:normal", "style": "primary"}],
            [{"text": "Special Match Guide", "callback_data": "help_guide:special", "style": "primary"}],
            [{"text": "Tour Match Guide", "callback_data": "help_guide:tour", "style": "primary"}],
            [{"text": "Team Match Guide", "callback_data": "help_guide:team", "style": "primary"}]]
    kbd = InlineKeyboardMarkup.de_json({"inline_keyboard": rows})
    text = "🛠 <b>Welcome to the Help Center!</b>\n\nChoose a guide to learn more about the commands and features:"
    try:
        if call.message.content_type == 'photo': await bot.edit_message_caption(caption=text, chat_id=call.message.chat.id, message_id=call.message.message_id, parse_mode='HTML', reply_markup=kbd)
        else: await bot.edit_message_text(text=text, chat_id=call.message.chat.id, message_id=call.message.message_id, parse_mode='HTML', reply_markup=kbd)
    except Exception: pass

@bot.callback_query_handler(func=lambda call: call.data.startswith("help_guide:"))
async def cb_help_guide(call):
    await bot.answer_callback_query(call.id)
    guide_type = call.data.split(":")[1]
    if guide_type == 'normal':
        txt = ("📖 <b>Normal Match Guide</b>\n\n"
               "• <code>/start</code> : Initialize the bot.\n"
               "• <code>Join</code> : Anyone can join the open lobby.\n"
               "• <code>/join</code> : Use this command to join an open lobby too!\n"
               "• <code>3 Balls / 6 Balls</code> : Choose the over length.\n"
               "• <code>Zeros</code> : Only 1 Zero allowed per 3 balls, 2 per 6 balls.\n"
               "• <code>Batting</code> : Type 0 to 6 in the main group.\n"
               "• <code>Bowling</code> : Select 1 to 6 on the secret DM button or type in DM.\n"
               "• <code>Timeout</code> : 70s max to bowl/bat.\n"
               "• <code>/cancel</code> : Requests to cancel active game.\n"
               "• <code>/botplay</code> : Play Group 1v1 vs Bot (Unlimited Overs!)")
    elif guide_type == 'special':
        txt = ("🏆 <b>Special Match Guide (Admin Only)</b>\n\n"
               "• <code>/specialmatch</code> : Opens a special 6-ball match lobby.\n"
               "• <code>/addplayer @user</code> : Admin adds players manually.\n"
               "• <code>/startmatch</code> / <code>/startsolo</code> : Forces the match to begin.\n"
               "• Everyone bats against everyone in a rotating bowler format.")
    elif guide_type == 'team':
        txt = ("👥 <b>Team Match Guide</b>\n\n"
               "• <code>/create_teams</code> : Creates a new Team Match lobby.\n"
               "• <code>/join_a</code> / <code>/join_b</code> : Players join their respective teams.\n"
               "• <code>/set_overs</code> : Host sets the over limit.\n"
               "• <code>/choose_caps</code> : Players claim Captaincy.\n"
               "• <code>/toss</code> : Automated Coin Toss.\n"
               "• <code>/batting N</code> : Captain sends batter 'N'.\n"
               "• <code>/bowling N</code> : Captain assigns bowler 'N'.\n"
               "• <code>/match_end</code> : Force ends the team match.\n"
               "• <code>/resume_team</code> : Resumes from JSON backup file.")
    else:
        txt = ("🌍 <b>Tour Match Guide (Admin Only)</b>\n\n"
               "• <code>/specialtour [Name]</code> : Creates a master tour.\n"
               "• <code>/addgroup 1 @user1</code> : Adds players to Group 1.\n"
               "• <code>/tourlock</code> : Locks groups to prevent changes.\n"
               "• <code>/tourplay</code> : Gives buttons to start matches per group.\n"
               "• <code>/pt</code> : View Points Table.\n"
               "• <code>/touraddruns</code> : Add/modify player runs.\n"
               "• <code>/touraddwickets</code> : Add/modify player wickets.\n"
               "• <code>/touraddpoints</code> : Add/modify tour points.\n"
               "• <code>/removetourplayer</code> : Remove player from tour group.\n"
               "• <code>/tourcancel</code> : Completely cancel active tour.")

    rows = [[{"text": "Back to Menu", "callback_data": "help_menu", "style": "danger"}]]
    kbd = InlineKeyboardMarkup.de_json({"inline_keyboard": rows})
    try:
        if call.message.content_type == 'photo': await bot.edit_message_caption(caption=txt, chat_id=call.message.chat.id, message_id=call.message.message_id, parse_mode='HTML', reply_markup=kbd)
        else: await bot.edit_message_text(text=txt, chat_id=call.message.chat.id, message_id=call.message.message_id, parse_mode='HTML', reply_markup=kbd)
    except Exception: pass

@bot.message_handler(commands=['balance', 'bal'])
async def balance_cmd(message):
    run_safe_track(message)
    target_user = message.from_user
    if message.reply_to_message: 
        target_user = message.reply_to_message.from_user
    coins, teddy, heart = await get_user_balance(target_user.id)
    text = (f"{pe('💼')} <b>Bank of Stars League</b>\n\n"
            f"{pe('👤')} <b>Player:</b> <code>{html.escape(target_user.first_name)}</code>\n"
            f"{pe('🪙')} <b>Coins:</b> <b>{coins}</b>\n\n"
            f"🎒 <b>Inventory:</b>\n"
            f"{pe('🧸')} Teddy: <b>{teddy}</b>\n"
            f"{pe('❤️')} Heart: <b>{heart}</b>\n\n"
            f"<i>(Use /buy to shop)</i>")
    await bot.reply_to(message, text, parse_mode='HTML')

@bot.message_handler(commands=['buy'])
async def buy_cmd(message):
    run_safe_track(message)
    rows = [
        [{"text": 'Buy Teddy', "callback_data": "buy_item:teddy", "style": "primary"}],
        [{"text": 'Buy Heart', "callback_data": "buy_item:heart", "style": "primary"}],
        [{"text": '2x Coin Booster', "callback_data": "buy_item:booster", "style": "success"}],
    ]
    kbd = InlineKeyboardMarkup.de_json({"inline_keyboard": rows})
    text = f"{pe('🛒')} <b>Welcome to Stars Shop</b>\n\nSelect an item to buy. Items are bought and applied instantly if you have enough coins!"
    await bot.reply_to(message, text, parse_mode='HTML', reply_markup=kbd)

@bot.callback_query_handler(func=lambda call: call.data.startswith("buy_item:") or call.data.startswith("preview_theme:"))
async def cb_shop(call):
    parts = call.data.split(":")
    cmd = parts[0]
    item = parts[1]

    if cmd == "preview_theme":
        await bot.answer_callback_query(call.id)
        price = 10000
        text = f"🖼 <b>Theme Preview: {item.capitalize()}</b>\n\nPrice: <b>{price} Coins</b>\nDo you want to purchase it?"
        rows = [
            [{"text": "Confirm Purchase", "callback_data": f"buy_item:{item}", "style": "success"}], 
            [{"text": "Back to Shop", "callback_data": "ignore_cancel", "style": "danger"}]
        ]
        kbd = InlineKeyboardMarkup.de_json({"inline_keyboard": rows})
        try: await bot.send_message(call.message.chat.id, text, parse_mode='HTML', reply_markup=kbd)
        except: pass
        return

    price = 3000 if item == 'booster' else (10000 if item.endswith('_theme') else GIFT_CONFIG['amount'])
    
    if item == 'booster':
        u = await db.player_stats.find_one({"user_id": call.from_user.id})
        expiry = u.get("booster_expiry") if u else None
        if expiry and expiry.replace(tzinfo=timezone.utc) > datetime.now(timezone.utc):
            return await bot.answer_callback_query(call.id, "⚠️ You already have an active booster!", show_alert=True)

    if item.endswith('_theme'):
        u = await db.player_stats.find_one({"user_id": call.from_user.id})
        unlocked = u.get("unlocked_themes", ["default"]) if u else ["default"]
        if item.replace('_theme', '') in unlocked:
            return await bot.answer_callback_query(call.id, "⚠️ You already own this theme! Equip it from /themes", show_alert=True)

    success = await deduct_coins(call.from_user.id, price)
    if not success:
        return await bot.answer_callback_query(call.id, f"❌ You don't have enough coins ({price}) to buy {item}.", show_alert=True)
        
    await bot.answer_callback_query(call.id, f"✅ Purchase Request Sent!", show_alert=True)
    try: await bot.send_message(call.message.chat.id, f"✅ <b>Purchase Request Sent!</b>\n{price} Coins deducted. Awaiting Owner approval.", parse_mode='HTML')
    except: pass
    
    adm_text = f"🛍 <b>Shop Request</b>\nUser: {html.escape(call.from_user.first_name)} (<code>{call.from_user.id}</code>)\nItem: <b>{item}</b>"
    rows = [
        [{"text": "Approve", "callback_data": f"adm_shop:app:{call.from_user.id}:{item}", "style": "success"}, 
         {"text": "Reject", "callback_data": f"adm_shop:rej:{call.from_user.id}:{item}", "style": "danger"}]
    ]
    kbd = InlineKeyboardMarkup.de_json({"inline_keyboard": rows})
    try: 
        await bot.send_message(ROOT_ADMIN_ID, adm_text, parse_mode='HTML', reply_markup=kbd)
    except: 
        pass

@bot.callback_query_handler(func=lambda call: call.data.startswith("adm_shop:"))
async def cb_adm_shop(call):
    if call.from_user.id != ROOT_ADMIN_ID: 
        return await bot.answer_callback_query(call.id, "Not Authorized.", show_alert=True)
    await bot.answer_callback_query(call.id, "Processed")
    _, action, uid_str, item = call.data.split(":")
    uid = int(uid_str)
    
    await process_admin_buy(uid, item, action)
    
    status = "APPROVED ✅" if action == "app" else "REJECTED ❌ (Refunded)"
    try: 
        await bot.edit_message_text(f"🛍 <b>Shop Request Processed</b>\nUser ID: {uid}\nItem: {item}\nStatus: <b>{status}</b>", call.message.chat.id, call.message.message_id, parse_mode='HTML')
    except: 
        pass
    
    try:
        user_msg = f"🎉 Your purchase for <b>{item}</b> was Approved!" if action == "app" else f"😔 Your purchase for <b>{item}</b> was Rejected. Coins refunded."
        await bot.send_message(uid, user_msg, parse_mode='HTML')
    except: 
        pass

@bot.callback_query_handler(func=lambda call: call.data.startswith("cancel_req:"))
async def cb_cancel_lobby(call):
    chat_id = int(call.data.split(":")[1])
    game = get_game(chat_id)
    
    if not game: 
        await bot.answer_callback_query(call.id, "Already cancelled.", show_alert=True)
        try:
            if call.message.content_type == 'photo': await bot.edit_message_caption(caption=f"{pe('❌')} <b>Cancelled.</b>", chat_id=call.message.chat.id, message_id=call.message.message_id, parse_mode='HTML')
            else: await bot.edit_message_text(text=f"{pe('❌')} <b>Cancelled.</b>", chat_id=call.message.chat.id, message_id=call.message.message_id, parse_mode='HTML')
        except: pass
        return
        
    if not getattr(game, 'is_special', False):
        if call.from_user.id != game.host_id:
            return await bot.answer_callback_query(call.id, "Only the Host can cancel the lobby via button!", show_alert=True)
    else:
        if not is_bot_admin(call.from_user.id):
            return await bot.answer_callback_query(call.id, "Only Bot Admins can cancel Special Tour Matches.", show_alert=True)
            
    await bot.answer_callback_query(call.id, "Lobby Cancelled.", show_alert=True)
    delete_game(chat_id)
    try:
        if call.message.content_type == 'photo': await bot.edit_message_caption(caption=f"{pe('❌')} <b>Lobby cancelled.</b>", chat_id=call.message.chat.id, message_id=call.message.message_id, parse_mode='HTML')
        else: await bot.edit_message_text(text=f"{pe('❌')} <b>Lobby cancelled.</b>", chat_id=call.message.chat.id, message_id=call.message.message_id, parse_mode='HTML')
    except Exception: pass

@bot.message_handler(commands=['cancel'])
async def cancel_cmd(message):
    run_safe_track(message)
    if message.chat.type == 'private': 
        return
    if not has_game(message.chat.id): 
        return
    game = get_game(message.chat.id)
    is_normal_admin = (message.from_user.id == game.host_id) or await is_group_admin(message.chat.id, message.from_user.id)
    is_bot_adm = is_bot_admin(message.from_user.id)
    
    if getattr(game, 'is_special', False) and not is_bot_adm: 
        return await bot.reply_to(message, f"{pe('❌')} Only Bot Admins can cancel Special Matches.")
    if not getattr(game, 'is_special', False) and not is_normal_admin and not is_bot_adm: 
        return await bot.reply_to(message, f"{pe('❌')} Only Host or Group Admin can cancel Normal Matches.")

    rows = [
        [{"text": 'Yes, Cancel', "callback_data": f"cancel_game:{message.chat.id}", "style": "danger"}], 
        [{"text": 'Keep playing', "callback_data": "ignore_cancel", "style": "success"}]
    ]
    kbd = InlineKeyboardMarkup.de_json({"inline_keyboard": rows})
    await bot.reply_to(message, f"{pe('⚠️')} <b>Are you sure you want to permanently cancel and delete the active match?</b>", parse_mode='HTML', reply_markup=kbd)

@bot.callback_query_handler(func=lambda call: call.data.startswith("cancel_game:"))
async def cb_cancel_game(call):
    chat_id = int(call.data.split(":")[1])
    game = get_game(chat_id)
    if not game: 
        await bot.answer_callback_query(call.id, "Game not found.", show_alert=True)
        try: await bot.edit_message_text(text=f"{pe('❌')} <b>Game deleted forever.</b>", chat_id=call.message.chat.id, message_id=call.message.message_id, parse_mode='HTML')
        except Exception: pass
        return
        
    is_normal_admin = (call.from_user.id == game.host_id) or await is_group_admin(chat_id, call.from_user.id)
    is_bot_adm = is_bot_admin(call.from_user.id)
    
    if getattr(game, 'is_special', False) and not is_bot_adm: 
        return await bot.answer_callback_query(call.id, "Only Bot Admins can cancel Special Matches.", show_alert=True)
    if not getattr(game, 'is_special', False) and not is_normal_admin and not is_bot_adm: 
        return await bot.answer_callback_query(call.id, "Only Host or Admin can cancel the match.", show_alert=True)
            
    await bot.answer_callback_query(call.id, "Game Cancelled.", show_alert=True)
    delete_game(chat_id)
    try: 
        await bot.edit_message_text(text=f"{pe('❌')} <b>Game deleted forever.</b>", chat_id=call.message.chat.id, message_id=call.message.message_id, parse_mode='HTML')
    except Exception: pass

@bot.callback_query_handler(func=lambda call: call.data == "ignore_cancel")
async def cb_ignore(call):
    await bot.answer_callback_query(call.id, "Continuing...")
    try: await bot.delete_message(call.message.chat.id, call.message.message_id)
    except Exception: pass

@bot.message_handler(commands=['score'])
async def score_cmd(message):
    run_safe_track(message)
    if message.chat.type == 'private': 
        return
    game = get_game(message.chat.id)
    if not game or game.status != 'playing': 
        return
    await bot.reply_to(message, live_score_text(game), parse_mode='HTML')

# ==========================================
# /STATS COMMAND WITH MODES & NEW UI
# ==========================================
@bot.message_handler(commands=['stats'])
async def user_stats_cmd(message):
    run_safe_track(message)
    user_id = message.from_user.id
    user_name = message.from_user.first_name
    if message.reply_to_message:
        user_id = message.reply_to_message.from_user.id
        user_name = message.reply_to_message.from_user.first_name

    # 🔥 FIX: Sirf 🦋 bhejega
    wait_msg = await bot.reply_to(message, "🦋", parse_mode='HTML')

    u_data = await db.player_stats.find_one({"user_id": user_id})
    if not u_data:
        await bot.delete_message(message.chat.id, wait_msg.message_id)
        return await bot.reply_to(message, f"{pe('⚠️')} No stats found for this user.")

    s = await get_stats(user_id, 'overall') or {}
    if not s or s.get('matches', 0) == 0:
        await bot.delete_message(message.chat.id, wait_msg.message_id)
        return await bot.reply_to(message, f"{pe('⚠️')} No stats found for this user.")

    # Data Extraction
    rating = s.get('total_runs', 0) + (s.get('total_wickets', 0) * 20) + (s.get('motms', 0) * 30)
    matches = s.get('matches', 0)
    wins = s.get('wins', 0)
    losses = s.get('losses', 0)
    motms = s.get('motms', 0)
    win_rate = f"{(wins / max(1, matches)) * 100:.1f}%"
    
    runs = s.get('total_runs', 0)
    balls = s.get('total_balls', 0)
    hs = s.get('highest_score', 0)
    fifties = s.get('fifties', 0)
    centuries = s.get('hundreds', 0)
    fours = s.get('total_fours', 0)
    sixes = s.get('total_sixes', 0)
    ducks = s.get('ducks', 0)
    
    wickets = s.get('total_wickets', 0)
    balls_bowled = s.get('total_bowling_balls', 0)
    runs_conceded = s.get('total_runs_conceded', 0)
    hattricks = s.get('hattricks', 0)
    
    sr = f"{(runs / max(1, balls)) * 100:.1f}"
    overs = f"{balls_bowled // 6}.{balls_bowled % 6}"
    eco = f"{(runs_conceded / max(1, balls_bowled)) * 6:.1f}"

    text = f"""🪪 <b>PLAYER DOSSIER</b>
━━━━━━━━━━━━━━━
👤 <b>Name:</b> <code>{html.escape(user_name)}</code>
🎖 <b>Rating:</b> <code>{rating}</code>
🎮 <b>Matches:</b> <code>{matches}</code> (W: <code>{wins}</code> | L: <code>{losses}</code>)
📈 <b>Win Rate:</b> <code>{win_rate}</code>
🌟 <b>POTM Awards:</b> <code>{motms}</code>
━━━━━━━━━━━━━━━
🏏 <b>BATTING STATS</b>
├ <b>Runs:</b> <code>{runs}</code>
├ <b>Highest:</b> <code>{hs}</code>
├ <b>Strike Rate:</b> <code>{sr}</code>
├ <b>50s / 100s:</b> <code>{fifties} / {centuries}</code>
├ <b>Boundaries:</b> <code>{fours}</code> (4s) | <code>{sixes}</code> (6s)
└ <b>Ducks:</b> <code>{ducks}</code>

🎯 <b>BOWLING STATS</b>
├ <b>Wickets:</b> <code>{wickets}</code>
├ <b>Overs:</b> <code>{overs}</code>
├ <b>Economy:</b> <code>{eco}</code>
└ <b>Hat-tricks:</b> <code>{hattricks}</code>
━━━━━━━━━━━━━━━
🧧 <i>Select mode for detailed stats!</i>"""

    rows = [
        [{"text": "🧑‍💻 SOLO", "callback_data": f"stats_show:solo:{user_id}", "style": "primary"},
         {"text": "🏆 TOUR", "callback_data": f"stats_show:tour:{user_id}", "style": "primary"},
         {"text": "👥 TEAM", "callback_data": f"stats_show:team:{user_id}", "style": "success"}]
    ]
    kbd = InlineKeyboardMarkup.de_json({"inline_keyboard": rows})
    
    pfp = await fetch_pfp(user_id)
    img_buf = await asyncio.to_thread(generate_stats_card_image, s, 'overall', 'default', pfp)
    
    try: await bot.delete_message(message.chat.id, wait_msg.message_id)
    except: pass
    
    if img_buf:
        try: await bot.send_photo(message.chat.id, img_buf.getvalue(), caption=text, parse_mode='HTML', reply_markup=kbd)
        except: await bot.reply_to(message, text, parse_mode='HTML', reply_markup=kbd)
    else:
        await bot.reply_to(message, text, parse_mode='HTML', reply_markup=kbd)

@bot.callback_query_handler(func=lambda call: call.data.startswith("stats_show:"))
async def cb_stats_show(call):
    _, mode, user_id_str = call.data.split(":")
    user_id = int(user_id_str)
    if call.from_user.id != user_id:
        return await bot.answer_callback_query(call.id, "You can only view your own detailed stats!", show_alert=True)
    
    await bot.answer_callback_query(call.id)
    try: await bot.edit_message_caption(caption="🦋", chat_id=call.message.chat.id, message_id=call.message.message_id, parse_mode='HTML')
    except: pass

    s = await get_stats(user_id, mode) or {}
    
    rating = s.get('total_runs', 0) + (s.get('total_wickets', 0) * 20) + (s.get('motms', 0) * 30)
    matches = s.get('matches', 0)
    wins = s.get('wins', 0)
    losses = s.get('losses', 0)
    motms = s.get('motms', 0)
    win_rate = f"{(wins / max(1, matches)) * 100:.1f}%"
    
    runs = s.get('total_runs', 0)
    balls = s.get('total_balls', 0)
    hs = s.get('highest_score', 0)
    fifties = s.get('fifties', 0)
    centuries = s.get('hundreds', 0)
    fours = s.get('total_fours', 0)
    sixes = s.get('total_sixes', 0)
    ducks = s.get('ducks', 0)
    
    wickets = s.get('total_wickets', 0)
    balls_bowled = s.get('total_bowling_balls', 0)
    runs_conceded = s.get('total_runs_conceded', 0)
    hattricks = s.get('hattricks', 0)
    
    sr = f"{(runs / max(1, balls)) * 100:.1f}"
    overs = f"{balls_bowled // 6}.{balls_bowled % 6}"
    eco = f"{(runs_conceded / max(1, balls_bowled)) * 6:.1f}"

    title = "SOLO DETAILED STATS" if mode == "solo" else ("TOUR DETAILED STATS" if mode == "tour" else "TEAM DETAILED STATS")
    
    text = f"""🪪 <b>{title}</b>
━━━━━━━━━━━━━━━
👤 <b>Name:</b> <code>{html.escape(call.from_user.first_name)}</code>
🎖 <b>Rating:</b> <code>{rating}</code>
🎮 <b>Matches:</b> <code>{matches}</code> (W: <code>{wins}</code> | L: <code>{losses}</code>)
📈 <b>Win Rate:</b> <code>{win_rate}</code>
🌟 <b>POTM Awards:</b> <code>{motms}</code>
━━━━━━━━━━━━━━━
🏏 <b>BATTING STATS</b>
├ <b>Runs:</b> <code>{runs}</code>
├ <b>Highest:</b> <code>{hs}</code>
├ <b>Strike Rate:</b> <code>{sr}</code>
├ <b>50s / 100s:</b> <code>{fifties} / {centuries}</code>
├ <b>Boundaries:</b> <code>{fours}</code> (4s) | <code>{sixes}</code> (6s)
└ <b>Ducks:</b> <code>{ducks}</code>

🎯 <b>BOWLING STATS</b>
├ <b>Wickets:</b> <code>{wickets}</code>
├ <b>Overs:</b> <code>{overs}</code>
├ <b>Economy:</b> <code>{eco}</code>
└ <b>Hat-tricks:</b> <code>{hattricks}</code>
━━━━━━━━━━━━━━━"""
        
    rows = [
        [{"text": "📊 Total Stats", "callback_data": f"stats_back:{user_id}", "style": "primary"}]
    ]
    kbd = InlineKeyboardMarkup.de_json({"inline_keyboard": rows})
    
    pfp = await fetch_pfp(user_id)
    img_buf = await asyncio.to_thread(generate_stats_card_image, s, mode, 'default', pfp)
    
    try:
        if img_buf:
            media = InputMediaPhoto(img_buf.getvalue(), caption=text, parse_mode='HTML')
            await bot.edit_message_media(media, chat_id=call.message.chat.id, message_id=call.message.message_id, reply_markup=kbd)
        else:
            await bot.edit_message_caption(caption=text, chat_id=call.message.chat.id, message_id=call.message.message_id, parse_mode='HTML', reply_markup=kbd)
    except: pass

@bot.callback_query_handler(func=lambda call: call.data.startswith("stats_back:"))
async def cb_stats_back(call):
    user_id = int(call.data.split(":")[1])
    if call.from_user.id != user_id: 
        return await bot.answer_callback_query(call.id, "Not your profile!", show_alert=True)
    
    await bot.answer_callback_query(call.id)
    try: await bot.edit_message_caption(caption="🦋", chat_id=call.message.chat.id, message_id=call.message.message_id, parse_mode='HTML')
    except: pass

    s = await get_stats(user_id, 'overall') or {}
    
    rating = s.get('total_runs', 0) + (s.get('total_wickets', 0) * 20) + (s.get('motms', 0) * 30)
    matches = s.get('matches', 0)
    wins = s.get('wins', 0)
    losses = s.get('losses', 0)
    motms = s.get('motms', 0)
    win_rate = f"{(wins / max(1, matches)) * 100:.1f}%"
    
    runs = s.get('total_runs', 0)
    balls = s.get('total_balls', 0)
    hs = s.get('highest_score', 0)
    fifties = s.get('fifties', 0)
    centuries = s.get('hundreds', 0)
    fours = s.get('total_fours', 0)
    sixes = s.get('total_sixes', 0)
    ducks = s.get('ducks', 0)
    
    wickets = s.get('total_wickets', 0)
    balls_bowled = s.get('total_bowling_balls', 0)
    runs_conceded = s.get('total_runs_conceded', 0)
    hattricks = s.get('hattricks', 0)
    
    sr = f"{(runs / max(1, balls)) * 100:.1f}"
    overs = f"{balls_bowled // 6}.{balls_bowled % 6}"
    eco = f"{(runs_conceded / max(1, balls_bowled)) * 6:.1f}"

    text = f"""🪪 <b>PLAYER DOSSIER</b>
━━━━━━━━━━━━━━━
👤 <b>Name:</b> <code>{html.escape(call.from_user.first_name)}</code>
🎖 <b>Rating:</b> <code>{rating}</code>
🎮 <b>Total Matches:</b> <code>{matches}</code> (W: <code>{wins}</code> | L: <code>{losses}</code>)
📈 <b>Win Rate:</b> <code>{win_rate}</code>
🌟 <b>POTM Awards:</b> <code>{motms}</code>
━━━━━━━━━━━━━━━
🏏 <b>BATTING STATS</b>
├ <b>Runs:</b> <code>{runs}</code>
├ <b>Highest:</b> <code>{hs}</code>
├ <b>Strike Rate:</b> <code>{sr}</code>
├ <b>50s / 100s:</b> <code>{fifties} / {centuries}</code>
├ <b>Boundaries:</b> <code>{fours}</code> (4s) | <code>{sixes}</code> (6s)
└ <b>Ducks:</b> <code>{ducks}</code>

🎯 <b>BOWLING STATS</b>
├ <b>Wickets:</b> <code>{wickets}</code>
├ <b>Overs:</b> <code>{overs}</code>
├ <b>Economy:</b> <code>{eco}</code>
└ <b>Hat-tricks:</b> <code>{hattricks}</code>
━━━━━━━━━━━━━━━
🧧 <i>Select mode for detailed stats!</i>"""

    rows = [
        [{"text": "🧑‍💻 SOLO", "callback_data": f"stats_show:solo:{user_id}", "style": "primary"},
         {"text": "🏆 TOUR", "callback_data": f"stats_show:tour:{user_id}", "style": "primary"},
         {"text": "👥 TEAM", "callback_data": f"stats_show:team:{user_id}", "style": "success"}]
    ]
    kbd = InlineKeyboardMarkup.de_json({"inline_keyboard": rows})
    
    pfp = await fetch_pfp(user_id)
    img_buf = await asyncio.to_thread(generate_stats_card_image, s, 'overall', 'default', pfp)
    
    try:
        if img_buf:
            media = InputMediaPhoto(img_buf.getvalue(), caption=text, parse_mode='HTML')
            await bot.edit_message_media(media, chat_id=call.message.chat.id, message_id=call.message.message_id, reply_markup=kbd)
        else:
            await bot.edit_message_caption(caption=text, chat_id=call.message.chat.id, message_id=call.message.message_id, parse_mode='HTML', reply_markup=kbd)
    except: pass
    
@bot.message_handler(commands=['tourstats'])
async def tourstats_cmd(message):
    run_safe_track(message)
    
    # 🔥 1. 🦋 Waiting Message Add Kar Diya
    wait_msg = await bot.reply_to(message, "🦋", parse_mode='HTML')

    s = await get_stats(message.from_user.id, 'tour')
    if not s or s.get('matches', 0) == 0: 
        try: await bot.delete_message(message.chat.id, wait_msg.message_id)
        except: pass
        return await bot.reply_to(message, f"{pe('📭')} No tour stats yet! Play a game first.", parse_mode='HTML')

    pfp = await fetch_pfp(message.from_user.id)
    img_buf = await asyncio.to_thread(generate_stats_card_image, s, 'tour', s.get('active_theme', 'default'), pfp)
    
    # 🔥 2. Naye Stats (Wins, Losses, Boundaries) Extract Karna
    rating = s.get('total_runs', 0) + (s.get('total_wickets', 0) * 20) + (s.get('motms', 0) * 30)
    matches = s.get('matches', 0)
    wins = s.get('wins', 0)
    losses = s.get('losses', 0)
    motms = s.get('motms', 0)
    win_rate = f"{(wins / max(1, matches)) * 100:.1f}%"
    
    runs = s.get('total_runs', 0)
    balls = s.get('total_balls', 0)
    hs = s.get('highest_score', 0)
    fifties = s.get('fifties', 0)
    centuries = s.get('hundreds', 0)
    fours = s.get('total_fours', 0)
    sixes = s.get('total_sixes', 0)
    ducks = s.get('ducks', 0)
    
    wickets = s.get('total_wickets', 0)
    balls_bowled = s.get('total_bowling_balls', 0)
    runs_conceded = s.get('total_runs_conceded', 0)
    hattricks = s.get('hattricks', 0)
    
    sr = f"{(runs / max(1, balls)) * 100:.1f}"
    overs = f"{balls_bowled // 6}.{balls_bowled % 6}"
    eco = f"{(runs_conceded / max(1, balls_bowled)) * 6:.1f}"

    # 🔥 3. Naya Professional "TOUR DOSSIER" Design
    caption = f"""🪪 <b>TOUR DOSSIER</b>
━━━━━━━━━━━━━━━
👤 <b>Name:</b> <code>{html.escape(message.from_user.first_name)}</code>
🎖 <b>Rating:</b> <code>{rating}</code>
🎮 <b>Matches:</b> <code>{matches}</code> (W: <code>{wins}</code> | L: <code>{losses}</code>)
📈 <b>Win Rate:</b> <code>{win_rate}</code>
🌟 <b>POTM Awards:</b> <code>{motms}</code>
━━━━━━━━━━━━━━━
🏏 <b>BATTING STATS</b>
├ <b>Runs:</b> <code>{runs}</code>
├ <b>Highest:</b> <code>{hs}</code>
├ <b>Strike Rate:</b> <code>{sr}</code>
├ <b>50s / 100s:</b> <code>{fifties} / {centuries}</code>
├ <b>Boundaries:</b> <code>{fours}</code> (4s) | <code>{sixes}</code> (6s)
└ <b>Ducks:</b> <code>{ducks}</code>

🎯 <b>BOWLING STATS</b>
├ <b>Wickets:</b> <code>{wickets}</code>
├ <b>Overs:</b> <code>{overs}</code>
├ <b>Economy:</b> <code>{eco}</code>
└ <b>Hat-tricks:</b> <code>{hattricks}</code>
━━━━━━━━━━━━━━━"""

    # 🔥 4. Asli Image bhejte hi Waiting msg uda do
    try: await bot.delete_message(message.chat.id, wait_msg.message_id)
    except: pass

    if img_buf: 
        await bot.send_photo(message.chat.id, img_buf.getvalue(), caption=caption, parse_mode='HTML')
    else: 
        await bot.reply_to(message, caption, parse_mode='HTML')

@bot.message_handler(commands=['adminpanel'])
async def adminpanel_cmd(message):
    run_safe_track(message)
    if not await check_bot_admin_access(message): 
        return
    await bot.reply_to(message, f"{pe('👑')} <b>Admin Panel — Stars League</b>\n\n/specialmatch — Create special match\n/addplayer @u1 @u2 — Add players\n/startmatch — Force start match\n/cancel — Cancel active game\n/newtour — Setup new tour\n/endtour [name] — End specific tour\n/tourend — End active live tour in group\n/tourcancel — Cancel current tour\n/touraddruns — Add player runs\n/touraddwickets — Add player wickets\n/touraddpoints — Add tour points\n/removetourplayer — Remove player from tour group\n/removeadmin [id] — Remove bot admin\n/listtour [name] — View registrations\n/broadcast &lt;msg&gt; — Message all users\n/gift — Open Shop config panel\n/download [name] — Fast Media Upload/Update (Owner)\n\n<b>Your ID:</b> <code>{message.from_user.id}</code>", parse_mode='HTML')

@bot.message_handler(commands=['specialmatch'])
async def specialmatch_cmd(message):
    run_safe_track(message)
    if message.chat.type == 'private': 
        return
    if not await check_bot_admin_access(message): 
        return
    if is_other_game_active(message.chat.id): 
        return await bot.reply_to(message, f"{pe('⚠️')} A match is already active in this group!")
    
    game = Game(chat_id=message.chat.id, status='waiting', host_id=message.from_user.id, is_special=True, over_balls=6, created_at=datetime.now(timezone.utc))
    set_game(message.chat.id, game)
    msg = await send_media_with_fallback(message.chat.id, 'host.png', lobby_text(game), reply_markup=lobby_keyboard(message.chat.id, True))
    if msg:
        game.lobby_message_id = msg.message_id
        try: 
            await bot.pin_chat_message(message.chat.id, msg.message_id, disable_notification=True)
        except Exception: 
            pass

@bot.message_handler(commands=['addplayer'])
async def addplayer_cmd(message):
    run_safe_track(message)
    if message.chat.type == 'private' or not await check_bot_admin_access(message): 
        return
    game = get_game(message.chat.id)
    if not game or not getattr(game, 'is_special', False) or game.status != 'waiting': 
        return
        
    added, not_found, already_in = [], [], []
    if message.entities:
        for ent in message.entities:
            if ent.type == 'text_mention' and ent.user:
                u = ent.user
                if get_player(game, u.id): 
                    already_in.append(html.escape(u.first_name))
                    continue
                game.players.append(Player(id=u.id, username=u.username or "", first_name=u.first_name))
                added.append(html.escape(u.first_name))
            elif ent.type == 'mention':
                raw_name = message.text[ent.offset + 1: ent.offset + ent.length]
                info = await db.user_map.find_one({"username": re.compile(f"^{raw_name}$", re.I)})
                if not info: 
                    not_found.append(html.escape(f"@{raw_name}"))
                    continue
                if get_player(game, info['id']): 
                    already_in.append(html.escape(f"@{raw_name}"))
                    continue
                game.players.append(Player(id=info['id'], username=info['username'], first_name=info['firstName']))
                added.append(html.escape(f"@{raw_name}"))
                
    reply = ""
    if added: 
        reply += f"{pe('✅')} Added: {', '.join(added)}\n"
    if already_in: 
        reply += f"ℹ️ Already in: {', '.join(already_in)}\n"
    if not_found: 
        reply += f"{pe('❌')} Not found: {', '.join(not_found)}\n"
        
    if getattr(game, 'lobby_message_id', None):
        try: 
            await bot.edit_message_text(text=lobby_text(game), chat_id=message.chat.id, message_id=game.lobby_message_id, parse_mode='HTML', reply_markup=lobby_keyboard(message.chat.id, True))
        except Exception: 
            pass
    await bot.reply_to(message, reply.strip(), parse_mode='HTML')

@bot.message_handler(commands=['startmatch'])
async def startmatch_cmd(message):
    run_safe_track(message)
    if message.chat.type == 'private' or not await check_bot_admin_access(message): 
        return
    game = get_game(message.chat.id)
    if not game or not getattr(game, 'is_special', False): 
        return
    await begin_game(message.chat.id)

@bot.message_handler(commands=['newtour'])
async def newtour_cmd(message):
    run_safe_track(message)
    if not is_bot_admin(message.from_user.id): 
        return
    parts = message.text.split(maxsplit=1)
    if len(parts) < 2: 
        return await bot.reply_to(message, f"{pe('⚠️')} Usage: `/newtour <Tournament Name>`", parse_mode='HTML')
    tour_name = parts[1].strip()
    res = await db.open_tournaments.find_one({"name": tour_name})
    if res: 
        return await bot.reply_to(message, f"{pe('❌')} This tournament name already exists!")
    TOUR_SETUP_STATE[message.from_user.id] = {"step": 1, "name": tour_name}
    await bot.reply_to(message, f"{pe('📝')} <b>Tour Name:</b> {html.escape(tour_name)}\n\nNow, please send the <b>GC ID</b> (Group Chat ID) where this tournament will take place.", parse_mode='HTML')

@bot.message_handler(commands=['register'])
async def register_cmd(message):
    run_safe_track(message)
    if message.chat.type != 'private': 
        return await bot.reply_to(message, f"{pe('⚠️')} Please use /register in my DM.")
    open_tours = await db.open_tournaments.find().to_list(length=None)
    rules = ("📜 <b>Tournament Registration</b>\n\n"
             "• <b>Spam Policy:</b> No continuous repeating deliveries.\n"
             "• <b>Wide Ball:</b> Repeating 3 times results in WIDE (1 Free run).\n"
             "• <b>Timeout:</b> 70s max. 1st time (-6 runs), 2nd time Elimination!\n\n")
    if not open_tours: 
        return await bot.reply_to(message, rules + f"{pe('🚫')} <b>There is no any active tournament.</b>", parse_mode='HTML')
    rules += "👇 <b>Select a Tournament to Register:</b>"
    rows = []
    for t in open_tours: 
        rows.append([{"text": str(t['name']), "callback_data": f"regtour:{t['_id']}", "style": "primary"}])
    kbd = InlineKeyboardMarkup.de_json({"inline_keyboard": rows})
    await bot.send_message(message.chat.id, rules, parse_mode='HTML', reply_markup=kbd)

@bot.callback_query_handler(func=lambda call: call.data.startswith("regtour:"))
async def cb_regtour(call):
    await bot.answer_callback_query(call.id, "Registering...")
    tour_id_str = call.data.split(":")[1]
    from bson.objectid import ObjectId
    try:
        tour = await db.open_tournaments.find_one({"_id": ObjectId(tour_id_str)})
        if not tour: 
            return await bot.send_message(call.message.chat.id, "❌ Tournament not found or closed.")
        chk = await db.tour_registrations.find_one({"tour_id": ObjectId(tour_id_str), "user_id": call.from_user.id})
        if chk: 
            return await bot.send_message(call.message.chat.id, "⚠️ You are already registered for this tournament!")
        await db.tour_registrations.insert_one({"tour_id": ObjectId(tour_id_str), "user_id": call.from_user.id, "username": call.from_user.username, "first_name": call.from_user.first_name})
        await bot.send_message(call.message.chat.id, f"🎉 <b>Successfully registered for tournament:</b> {html.escape(tour['name'])}\n\n<i>Get ready for the battlefield, champion! Keep an eye on the group for matches.</i>", parse_mode='HTML')
    except Exception: 
        pass

@bot.message_handler(commands=['listtour'])
async def listtour_cmd(message):
    run_safe_track(message)
    if not is_bot_admin(message.from_user.id): 
        return
    parts = message.text.split(maxsplit=1)

    if len(parts) > 1:
        t_name = parts[1].strip()
        tour = await db.open_tournaments.find_one({"name": t_name})
        if not tour: 
            return await bot.reply_to(message, f"{pe('❌')} Tournament not found.")
    else:
        tours_list = await db.open_tournaments.find().sort("_id", -1).limit(1).to_list(1)
        if not tours_list: 
            return await bot.reply_to(message, f"{pe('❌')} No active tournaments found.")
        tour = tours_list[0]

    regs = await db.tour_registrations.find({"tour_id": tour["_id"]}).to_list(length=None)
    if not regs: 
        return await bot.reply_to(message, f"{pe('📭')} No registrations yet for <b>{html.escape(tour['name'])}</b>.", parse_mode='HTML')

    chunk_size = 5
    for i in range(0, len(regs), chunk_size):
        chunk = regs[i:i+chunk_size]
        msg = f"📋 <b>{html.escape(tour['name'])} Registration List ({i+1} to {i+len(chunk)})</b>\n\n"
        for idx, r in enumerate(chunk):
            uname = f"@{r['username']}" if r.get('username') else r['first_name']
            msg += f"{i+idx+1}. {html.escape(uname)} — ID: <code>{r['user_id']}</code>\n"
        await bot.send_message(message.chat.id, msg, parse_mode='HTML')

@bot.message_handler(commands=['endtour'])
async def endtour_cmd(message):
    run_safe_track(message)
    if not is_bot_admin(message.from_user.id): 
        return
    parts = message.text.split(maxsplit=1)
    if len(parts) < 2: 
        return await bot.reply_to(message, f"{pe('⚠️')} Usage: `/endtour <Tournament Name>`", parse_mode='HTML')
    t_name = parts[1].strip()
    res = await db.open_tournaments.delete_one({"name": t_name})
    if res.deleted_count > 0: 
        await bot.reply_to(message, f"{pe('✅')} Tournament <b>{html.escape(t_name)}</b> has been ended and removed from registrations.", parse_mode='HTML')
    else: 
        await bot.reply_to(message, f"{pe('❌')} No tournament found with name <b>{html.escape(t_name)}</b>.", parse_mode='HTML')

# ==========================================
# /PT & TOUR RANKINGS WITH PROFILE LINKS FIX
# ==========================================
async def build_overall_pt_text(tour: Tour) -> str:
    pts = sorted(tour.points.items(), key=lambda x: x[1], reverse=True)
    text = f"{pe('🏆')} <b>TOUR POINTS TABLE (OVERALL)</b>\n\n"
    if not pts:
        text += "<i>(No points recorded yet)</i>\n"
    for i, (uid, pt) in enumerate(pts):
        name = f"User {uid}"
        try:
            u = await db.user_map.find_one({"id": uid})
            if u: 
                name = u.get("firstName") or name
        except Exception: 
            pass
        name_link = f'<a href="tg://user?id={uid}">{html.escape(name)}</a>'
        text += f"{i+1}. {name_link} — <b>{pt} pts</b>\n"
    return text

async def build_group_pt_text(tour: Tour) -> str:
    text = f"{pe('🏆')} <b>TOUR POINTS TABLE (GROUP WISE)</b>\n\n"
    if not tour.groups:
        text += "<i>(No groups formed yet)</i>\n"
        return text
    
    for g_name, p_list in tour.groups.items():
        text += f"📌 <b>Group {html.escape(g_name)}:</b>\n"
        sorted_grp = sorted(p_list, key=lambda p: tour.points.get(p.id, 0), reverse=True)
        if not sorted_grp:
            text += "  <i>No players</i>\n"
        for idx, p in enumerate(sorted_grp):
            pt = tour.points.get(p.id, 0)
            name_link = f'<a href="tg://user?id={p.id}">{html.escape(p.first_name)}</a>'
            text += f"  {idx+1}. {name_link} — <b>{pt} pts</b>\n"
        text += "\n"
    return text

@bot.message_handler(commands=['pt'])
async def pt_cmd(message):
    run_safe_track(message)
    if message.chat.id not in tours: 
        return await bot.reply_to(message, f"{pe('⚠️')} No active tour in this group.")
    tour = tours[message.chat.id]
    text = await build_overall_pt_text(tour)
    rows = [
        [{"text": "Overall", "callback_data": "pt:overall", "style": "primary"}, 
         {"text": "Group Wise", "callback_data": "pt:groups", "style": "primary"}]
    ]
    kbd = InlineKeyboardMarkup.de_json({"inline_keyboard": rows})
    await bot.reply_to(message, text, parse_mode='HTML', reply_markup=kbd)

@bot.callback_query_handler(func=lambda call: call.data.startswith("pt:"))
async def cb_pt_navigation(call):
    chat_id = call.message.chat.id
    if chat_id not in tours:
        return await bot.answer_callback_query(call.id, "Tour ended or not found.", show_alert=True)
    
    await bot.answer_callback_query(call.id)
    sub = call.data.split(":")[1]
    tour = tours[chat_id]
    
    if sub == "overall":
        text = await build_overall_pt_text(tour)
    else:
        text = await build_group_pt_text(tour)
        
    rows = [
        [{"text": "Overall", "callback_data": "pt:overall", "style": "primary"}, 
         {"text": "Group Wise", "callback_data": "pt:groups", "style": "primary"}]
    ]
    kbd = InlineKeyboardMarkup.de_json({"inline_keyboard": rows})
    try:
        await bot.edit_message_text(text, chat_id=chat_id, message_id=call.message.message_id, parse_mode='HTML', reply_markup=kbd)
    except Exception:
        pass

@bot.message_handler(commands=['ogw'])
async def ogw_cmd(message):
    run_safe_track(message)
    chat_id = message.chat.id
    if chat_id not in tours:
        return await bot.reply_to(message, f"{pe('⚠️')} No active tour in this group.")
    tour = tours[chat_id]
    if not tour.runs:
        return await bot.reply_to(message, f"{pe('📭')} No runs scored yet in this tour.")

    sorted_runs = sorted(tour.runs.items(), key=lambda x: x[1], reverse=True)[:15]
    text = f"{pe('👑')} <b>TOUR ORANGE CAP (Most Runs)</b>\n\n"
    for i, (uid, runs) in enumerate(sorted_runs):
        name = f"User {uid}"
        u = await db.user_map.find_one({"id": uid})
        if u: name = u.get("firstName", name)
        name_link = f'<a href="tg://user?id={uid}">{html.escape(name)}</a>'
        text += f"{i+1}. {name_link} — <b>{runs} Runs</b>\n"
    await bot.reply_to(message, text, parse_mode='HTML')

@bot.message_handler(commands=['ogp'])
async def ogp_cmd(message):
    run_safe_track(message)
    chat_id = message.chat.id
    if chat_id not in tours:
        return await bot.reply_to(message, f"{pe('⚠️')} No active tour in this group.")
    tour = tours[chat_id]
    if not tour.wickets:
        return await bot.reply_to(message, f"{pe('📭')} No wickets taken yet in this tour.")

    sorted_wkts = sorted(tour.wickets.items(), key=lambda x: x[1], reverse=True)[:15]
    text = f"{pe('🎯')} <b>TOUR PURPLE CAP (Most Wickets)</b>\n\n"
    for i, (uid, wkts) in enumerate(sorted_wkts):
        name = f"User {uid}"
        u = await db.user_map.find_one({"id": uid})
        if u: name = u.get("firstName", name)
        name_link = f'<a href="tg://user?id={uid}">{html.escape(name)}</a>'
        text += f"{i+1}. {name_link} — <b>{wkts} Wickets</b>\n"
    await bot.reply_to(message, text, parse_mode='HTML')

@bot.message_handler(commands=['specialtour'])
async def specialtour_cmd(message):
    run_safe_track(message)
    if message.chat.type == 'private': 
        return
    if not await check_bot_admin_access(message): 
        return
    if is_other_game_active(message.chat.id): 
        return await bot.reply_to(message, f"{pe('⚠️')} A match is already active in this group!")

    parts = message.text.split(maxsplit=1)
    t_name = parts[1].strip() if len(parts) > 1 else "Stars Special Tour"
    tours[message.chat.id] = Tour(chat_id=message.chat.id, name=t_name)
    await bot.reply_to(message, f"{pe('🏆')} <b>{html.escape(t_name)} CREATED!</b>\n\nAdd players using <code>/addgroup 1 @user</code>\nWhen done, type <code>/tourlock</code>.", parse_mode='HTML')

@bot.message_handler(func=lambda m: m.text and m.text.startswith('/addgroup '))
async def addgroup_cmd(message):
    run_safe_track(message)
    if message.chat.id not in tours: 
        return
    if not await check_bot_admin_access(message): 
        return
    tour = tours[message.chat.id]
    if tour.status == 'locked': 
        return await bot.reply_to(message, f"{pe('❌')} Tour is locked! Use <code>/touropen</code> to modify groups.", parse_mode='HTML')
    
    parts = message.text.split()
    if len(parts) < 3: 
        return
    grp_name = parts[1]
    added, not_found, already_added = [], [], []
    
    for part in parts[2:]:
        if part.isdigit():
            uid = int(part)
            existing_g = is_user_in_any_group(tour, uid)
            if existing_g: 
                already_added.append(str(uid) + f"(Grp {existing_g})")
                continue
            usr_info = await db.user_map.find_one({"id": uid})
            p_name = usr_info['firstName'] if usr_info else str(uid)
            p_uname = usr_info['username'] if usr_info else ""
            if grp_name not in tour.groups: 
                tour.groups[grp_name] = []
            tour.groups[grp_name].append(Player(id=uid, username=p_uname, first_name=p_name))
            added.append(str(uid))

    if message.entities:
        for ent in message.entities:
            if ent.type == 'text_mention' and ent.user:
                u = ent.user
                existing_g = is_user_in_any_group(tour, u.id)
                if existing_g: 
                    already_added.append(html.escape(u.first_name) + f" (Grp {existing_g})")
                    continue
                if grp_name not in tour.groups: 
                    tour.groups[grp_name] = []
                tour.groups[grp_name].append(Player(id=u.id, username=u.username or "", first_name=u.first_name))
                added.append(html.escape(u.first_name))
            elif ent.type == 'mention':
                raw_name = message.text[ent.offset + 1: ent.offset + ent.length]
                info = await db.user_map.find_one({"username": re.compile(f"^{raw_name}$", re.I)})
                if not info: 
                    not_found.append(html.escape(f"@{raw_name}"))
                    continue
                existing_g = is_user_in_any_group(tour, info['id'])
                if existing_g: 
                    already_added.append(html.escape(f"@{raw_name}") + f" (Grp {existing_g})")
                    continue
                if grp_name not in tour.groups: 
                    tour.groups[grp_name] = []
                tour.groups[grp_name].append(Player(id=info['id'], username=info['username'], first_name=info['firstName']))
                added.append(html.escape(f"@{raw_name}"))

    resp = f"{pe('✅')} <b>Group {html.escape(grp_name)} Updated!</b>\nAdded: {', '.join(added) if added else 'None'}"
    if already_added: 
        resp += f"\n{pe('⚠️')} Already added in group: {', '.join(already_added)}"
    if not_found: 
        resp += f"\n{pe('❌')} Not found: {', '.join(not_found)}"
    await bot.reply_to(message, resp, parse_mode='HTML')

@bot.message_handler(commands=['tourlock', 'touropen'])
async def tour_status_cmd(message):
    run_safe_track(message)
    if message.chat.id not in tours: 
        return
    if not await check_bot_admin_access(message): 
        return
    tour = tours[message.chat.id]
    if message.text.startswith('/tourlock'):
        tour.status = 'locked'
        await bot.reply_to(message, f"{pe('🔒')} <b>Tour Locked!</b>\n\nGroups are finalized. Use <code>/tourplay</code> to start matches.", parse_mode='HTML')
    else:
        tour.status = 'open'
        await bot.reply_to(message, f"{pe('🔓')} <b>Tour Opened!</b>\n\nYou can modify groups again.", parse_mode='HTML')

@bot.message_handler(commands=['tourplay'])
async def tourplay_cmd(message):
    run_safe_track(message)
    if message.chat.id not in tours: 
        return
    if not await check_bot_admin_access(message): 
        return
    tour = tours[message.chat.id]
    if tour.status != 'locked': 
        return await bot.reply_to(message, f"{pe('❌')} Please <code>/tourlock</code> the tour first.", parse_mode='HTML')
        
    rows = []
    for grp_name in tour.groups.keys():
        rows.append([{"text": f"Start Group {grp_name}", "callback_data": f"tourstart:{grp_name}", "style": "success"}])
    rows.append([{"text": "Cancel Menu", "callback_data": "ignore_cancel", "style": "danger"}])
    kbd = InlineKeyboardMarkup.de_json({"inline_keyboard": rows})
    await bot.reply_to(message, "🏟️ <b>Tour Match Menu</b>\n\nSelect a group to start their match:", parse_mode='HTML', reply_markup=kbd)

@bot.callback_query_handler(func=lambda call: call.data.startswith("tourstart:"))
async def cb_tourstart(call):
    if not is_bot_admin(call.from_user.id): 
        return await bot.answer_callback_query(call.id, "Not Authorized.", show_alert=True)
    await bot.answer_callback_query(call.id, "Starting Match...")
    
    grp_name = call.data.split(":")[1]
    chat_id = call.message.chat.id
    if chat_id not in tours: 
        return
        
    tour = tours[chat_id]
    if has_game(chat_id): 
        try: 
            await bot.send_message(call.message.chat.id, "⚠️ A game is already running in this group!")
        except: 
            pass
        return
        
    players = tour.groups.get(grp_name, [])
    if len(players) < 2: 
        try: 
            await bot.send_message(call.message.chat.id, f"Group {grp_name} doesn't have enough players (Min 2).")
        except: 
            pass
        return
    
    game = Game(chat_id=chat_id, status='playing', host_id=call.from_user.id, is_special=True, over_balls=6, created_at=datetime.now(timezone.utc))
    game.players = [Player(id=p.id, username=p.username, first_name=p.first_name) for p in players]
    
    p_ids = [p.id for p in game.players]
    # 🔥 FIX: No shuffling! Sequence wise play (Top to Bottom)
    game.batting_order = p_ids.copy()
    
    game.awaiting_bat = False
    game.group_link = await get_group_link(chat_id)
    game.current_over_balls = 0
    game.current_over_zeros = 0
    game.bowler_idx = 0
    game.bowler_list = build_bowler_list(game)
    game.is_tour_match = True
    game.tour_group_name = grp_name
    set_game(chat_id, game)
    
    try: 
        await bot.edit_message_text(f"{pe('✅')} <b>Group {html.escape(grp_name)} match initialized!</b>", chat_id=call.message.chat.id, message_id=call.message.message_id, parse_mode='HTML')
    except Exception: 
        pass
        
    order_lines = "\n".join([f"  {i+1}. {mention_user(get_player(game, id))}" for i, id in enumerate(game.batting_order)])
    
    # 🔥 YAHAN HAI WOH LAST KI LINES JO TUM BOL RAHE THE! 🔥
    await bot.send_message(chat_id, f"{pe('🏏')} <b>Tour Match: Group {html.escape(grp_name)}!</b>\n\n<b>Batting Order:</b>\n{order_lines}\n\n<i>6-ball overs · Max 4 Overs (24 Balls) limit per batsman · Auto-rotating bowlers</i> 🏟️", parse_mode='HTML')
    await start_round(chat_id)
    
@bot.message_handler(commands=['canceltour'])
async def canceltour_cmd(message):
    try: run_safe_track(message)
    except: pass
    
    chat_id = message.chat.id
    game = get_game(chat_id)
    
    # 1. Check if a game is running and if it's a tour match
    if not game or not getattr(game, 'is_tour_match', False):
        return await bot.reply_to(message, f"{pe('⚠️')} No active Tour Match running in this group.")
        
    # 2. Only Host or Bot Admin can cancel
    if not is_bot_admin(message.from_user.id) and message.from_user.id != game.host_id:
        return await bot.reply_to(message, f"{pe('⛔')} Only the Match Host or a Bot Admin can cancel this tour match.")
        
    # 3. Stop background timers if they are running
    if getattr(game, 'lobby_timer_task', None): 
        game.lobby_timer_task.cancel()
    if getattr(game, 'round_timer_task', None): 
        game.round_timer_task.cancel()
        
    # 4. Safely clear the game from the group
    try:
        global games
        if chat_id in games:
            del games[chat_id]
    except Exception:
        try: set_game(chat_id, None)
        except: pass

    # 5. Send confirmation message
    await bot.reply_to(message, f"{pe('✅')} <b>Tour Match has been successfully cancelled!</b>\n\n<i>The group is now free for a new match.</i>", parse_mode='HTML')
    
@bot.callback_query_handler(func=lambda call: call.data == "tour_end_confirm")
async def cb_tour_end(call):
    await bot.answer_callback_query(call.id, "Tour Ended.")
    if call.message.chat.id in tours:
        del tours[call.message.chat.id]
        try: 
            await bot.edit_message_text(f"{pe('✅')} <b>Tour ended and deleted successfully.</b>", chat_id=call.message.chat.id, message_id=call.message.message_id, parse_mode='HTML')
        except: 
            pass

@bot.callback_query_handler(func=lambda call: call.data.startswith("pause:"))
async def cb_pause(call):
    chat_id = int(call.data.split(":")[1])
    game = get_game(chat_id)
    if not game: 
        return await bot.answer_callback_query(call.id, "No active game found to pause.", show_alert=True)
    await bot.answer_callback_query(call.id, "Pausing Game...")
    code = await pause_and_save(chat_id, game, False)
    delete_game(chat_id)
    try: 
        await bot.edit_message_text(f"⏸ <b>Game Paused & Saved.</b>\n\n🔑 <b>Code:</b> <code>{code}</code>\n\nUse <code>/resumematch {code}</code> to continue later.", chat_id=call.message.chat.id, message_id=call.message.message_id, parse_mode='HTML')
    except: 
        pass

@bot.callback_query_handler(func=lambda call: call.data.startswith("pause_tour:"))
async def cb_pause_tour(call):
    chat_id = int(call.data.split(":")[1])
    if chat_id not in tours: 
        return await bot.answer_callback_query(call.id, "No active tour found to pause.", show_alert=True)
    await bot.answer_callback_query(call.id, "Pausing Tour...")
    tour = tours[chat_id]
    code = await pause_and_save(chat_id, tour, True)
    del tours[chat_id]
    try: 
        await bot.edit_message_text(f"⏸ <b>Tour Paused & Saved.</b>\n\n🔑 <b>Code:</b> <code>{code}</code>\n\nUse <code>/tourcontinue {code}</code> to continue later.", chat_id=call.message.chat.id, message_id=call.message.message_id, parse_mode='HTML')
    except: 
        pass

@bot.message_handler(commands=['tourend'])
async def tourend_cmd(message):
    run_safe_track(message)
    if message.chat.id not in tours: 
        return
    if not await check_bot_admin_access(message): 
        return
    rows = [
        [{"text": "Delete Tour", "callback_data": "tour_end_confirm", "style": "danger"}],
        [{"text": "Save & Pause Tour", "callback_data": f"pause_tour:{message.chat.id}", "style": "primary"}],
        [{"text": "Keep Tour", "callback_data": "ignore_cancel", "style": "success"}]
    ]
    kbd = InlineKeyboardMarkup.de_json({"inline_keyboard": rows})
    await bot.reply_to(message, f"{pe('⚠️')} <b>Are you sure you want to end or pause the ENTIRE Tour?</b>", parse_mode='HTML', reply_markup=kbd)

@bot.message_handler(commands=['tourpause'])
async def tourpause_cmd(message):
    run_safe_track(message)
    if message.chat.id not in tours: 
        return await bot.reply_to(message, "No active tour found to pause.")
    if not await check_bot_admin_access(message): 
        return
    tour = tours[message.chat.id]
    code = await pause_and_save(message.chat.id, tour, True)
    del tours[message.chat.id]
    await bot.reply_to(message, f"⏸ <b>Tour Paused & Saved.</b>\n\n🔑 <b>Code:</b> <code>{code}</code>\n\nUse <code>/tourcontinue {code}</code> to continue later.", parse_mode='HTML')

@bot.message_handler(commands=['tourcontinue'])
async def tourcontinue_cmd(message):
    run_safe_track(message)
    if not await check_bot_admin_access(message): 
        return
    parts = message.text.split()
    if len(parts) < 2: 
        return await bot.reply_to(message, f"{pe('⚠️')} Usage: `/tourcontinue <CODE>`", parse_mode='HTML')
    code = parts[1].strip()
    if is_other_game_active(message.chat.id): 
        return await bot.reply_to(message, f"{pe('⚠️')} A match is already running here. End it first.")

    obj = await load_and_resume(code, 'tour')
    if not obj: 
        return await bot.reply_to(message, f"{pe('❌')} Invalid or expired Tour Resume Code.")
    obj.chat_id = message.chat.id
    tours[message.chat.id] = obj
    await bot.reply_to(message, "▶️ <b>Tour Resumed Successfully!</b>\n\nThe tour state is restored. Use <code>/tourplay</code> to continue group matches.", parse_mode='HTML')

# ==========================================
# 13. BOT COMMANDS REGISTRATION & START
# ==========================================
async def set_bot_commands():
    cmds = [
         BotCommand("start", "Start or Play a Match in Bot"),
        BotCommand("help", "Guides & How to Play"),
        BotCommand("startsolo", "Force start a Solo Match"),
        BotCommand("addsolo", "Add user to live match (Reply)"),
        BotCommand("join", "Join open lobby match in Group"),
        BotCommand("join_team", "Request to join a team match"),
        BotCommand("join_solo", "Request to join a solo match"),
        BotCommand("leave", "Leave open lobby match in Group"),
        BotCommand("botplay", "Play Group 1v1 vs Bot"),
        BotCommand("balance", "Check your Coins"),
        BotCommand("send", "Transfer coins to someone"),
        BotCommand("buy", "Buy Premium Items"),
        BotCommand("gift", "Open Shop Settings (Owner)"),
        BotCommand("themes", "Equip your Stats Theme"),
        BotCommand("score", "Check Live Match Score"),
        BotCommand("host", "Check current match host"),
        BotCommand("stats", "Check your Career Stats"),
        BotCommand("tourstats", "Check your Tour Stats"),
        BotCommand("lbc", "View All-Time Leaderboard"),
        BotCommand("daily", "View Daily Leaderboard"),
        BotCommand("weekly", "View Weekly Leaderboard"),
        BotCommand("monthly", "View Monthly Leaderboard"),
        BotCommand("register", "Register for Tournaments"),
        BotCommand("pt", "View Tour Points Table"),
        BotCommand("ogw", "Tour Orange Cap List"),
        BotCommand("ogp", "Tour Purple Cap List"),
        BotCommand("touraddruns", "Add runs to a tour player"),
        BotCommand("touraddwickets", "Add wickets to a tour player"),
        BotCommand("touraddpoints", "Add points to a tour player"),
        BotCommand("removetourplayer", "Remove player from tour group"),
        BotCommand("tourcancel", "Cancel current active tour"),
        BotCommand("playai", "Play 1v1 match vs Bot"),
        BotCommand("promo", "Redeem Promo Code"),
        BotCommand("cancel", "Cancel/Pause Game"),
        BotCommand("adminpanel", "Open Admin Control Panel"),
        BotCommand("download", "Fast Media Upload/Update (Owner)"),
        BotCommand("bug", "Report a Bug / Request Feature"),
        BotCommand("cm", "Toggle Global Commentary"),
        BotCommand("extendsolo", "Extend AFK Timer by 30s"),
        BotCommand("create_teams", "Open team joining (Host)"),
        BotCommand("recreate_teams", "Reset and reopen joining (Host)"),
        BotCommand("join_a", "Join Team A"),
        BotCommand("join_b", "Join Team B"),
        BotCommand("add_a", "Force add to Team A (Host)"),
        BotCommand("add_b", "Force add to Team B (Host)"),
        BotCommand("remove", "Remove a player from team (Host)"),
        BotCommand("shift", "Shift a player to other team (Host)"),
        BotCommand("tag", "Tag all active match players"),
        BotCommand("penalty", "Deduct runs or coins (Host)"),
        BotCommand("members_list", "View all team players"),
        BotCommand("set_overs", "Set match overs (Host)"),
        BotCommand("choose_caps", "Select team captains (Host)"),
        BotCommand("change_cap", "Change captain (Host)"),
        BotCommand("team_host", "Check current team match host"),
        BotCommand("change_host", "Transfer host powers/Vote"),
        BotCommand("toss", "Run the coin toss (Host)"),
        BotCommand("spam_free", "Activate Spam Free Mode (Host)"),
        BotCommand("change_over", "Change over in mid of team game (Host)"),
        BotCommand("batting", "Choose next batter (Captain)"),
        BotCommand("bowling", "Choose next bowler (Captain)"),
        BotCommand("match_end", "End Team Match (Host/Admin)"),
        BotCommand("resume_team", "Resume Team Match"),
        BotCommand("scoreboard", "Live Team Scoreboard"),
        BotCommand("bet", "Place a bet on a Team (1.88x)"),
        BotCommand("rankings", "Chevk group rankinkgs"),
        
        # 🔨 --- AUCTION COMMANDS --- 🔨
        BotCommand("addteam", "Add an auction team"),
        BotCommand("rmteam", "Remove an auction team"),
        BotCommand("purse", "View all teams & purses"),
        BotCommand("team", "Look up a specific team"),
        BotCommand("addbidder", "Add extra bidder for a team"),
        BotCommand("changebidder", "Change extra bidder"),
        BotCommand("auctioninfo", "View live auction info"),
        BotCommand("auctionstart", "Start bidding for a player"),
        BotCommand("bid", "Place a bid on active player"),
        BotCommand("finalbid", "Force close active bidding"),
        BotCommand("unsold", "View unsold players list"),
        BotCommand("reset", "Reset a sold player"),
        BotCommand("top", "Top 10 expensive players"),
        BotCommand("pauseauction", "Pause auction & Save"),
        BotCommand("resumeauction", "Resume paused auction"),
        BotCommand("endauction", "End auction & Get Report"),
        
        # 🛡️ --- ADMIN & FUN COMMANDS --- 🛡️
        BotCommand("del", "Delete a message"),
        BotCommand("restricted", "Make restricted admin"),
        BotCommand("set_restricted", "Remove restricted admin"),
        BotCommand("promote", "Promote to full admin")
    ]
    try: 
        await bot.set_my_commands(cmds)
    except Exception: 
        pass

async def main():
    global bot_username, BOT_ID
    await init_db()
    me = await bot.get_me()
    bot_username = me.username
    BOT_ID = me.id
    print(f"Logged in as @{bot_username} ({BOT_ID})")
    await set_bot_commands()
    await bot.infinity_polling(skip_pending=True)

if __name__ == '__main__':
    try:
        asyncio.run(main())
    except (KeyboardInterrupt, SystemExit):
        pass
