import os
import random
import secrets
import asyncio
import html
import io
import json
import re
import sys
import matplotlib.pyplot as plt
import numpy as np
from datetime import datetime, timezone
from dataclasses import dataclass, field
from typing import Optional, List, Dict
from telebot.types import InlineKeyboardMarkup, InlineKeyboardButton

import solo
from solo import (
    bot, db, pe, random_run_file, random_out_file, run_caption, out_caption,
    add_coins, deduct_coins, get_user_balance, fetch_pfp, HAS_PIL,
    is_owner, is_bot_admin, is_group_admin, ROOT_ADMIN_ID, DYNAMIC_ADMINS
)

if HAS_PIL:
    from PIL import Image, ImageDraw, ImageFont

# Safety fallback for funny commentary
FUNNY_COMMS = {
    0: ['गोटे मुँह में आ गए थे! बच गया...', 'डॉट बॉल! बॉलर ने पूरी तरह चकमा दे दिया।', 'खाता नहीं खुल रहा, बॉलर भारी पड़ रहा है!'],
    1: ['हल्के हाथ से खेला और चतुराई से सिंगल निकाला।', 'स्ट्राइक रोटेट कर रहे हैं, स्मार्ट प्ले।', 'एक रन चुरा लिया!'],
    2: ['तेज़ दौड़! फील्डर देखते रह गए और दो रन निकाल लिए।', 'क्या रनिंग है भाई, चीता फेल!', 'गैप में धकेला और आसानी से दो रन पूरे किए।'],
    3: ['बेहतरीन प्लेसमेंट, तीन रन भाग कर पूरे किए!', 'फिटनेस का बेहतरीन प्रदर्शन, 3 रन मिले।'],
    4: ['FOUR! फील्डर के पास कोई मौका नहीं, शानदार चौका!', 'बाप रे बाप! क्या चाबुक शॉट था, चार रन।', 'बॉलर की गलती और सीधा बाउंड्री के पार!'],
    5: ['पाँच रन! फील्डिंग साइड पूरी तरह घबरा गई है।', 'ओवरथ्रो का पूरा फायदा, फ्री के 5 रन मिले!'],
    6: ['SIX! गेंद सीधा चाँद पर! बॉलर रो रहा है।', 'आसमान को चूमता हुआ लाजवाब छक्का!', 'स्टेडियम के बाहर! क्या ताक़त है इस शॉट में!']
}

# Pending Team Names dictionary to track DMs for custom names
PENDING_TEAM_NAMES = {}

# ==========================================
# 1. STATE & DATA STRUCTURES
# ==========================================
@dataclass
class TeamPlayer:
    id: int
    first_name: str
    username: str
    team: str
    join_order: int = 1
    runs: int = 0
    balls_faced: int = 0
    wickets: int = 0
    balls_bowled: int = 0
    runs_conceded: int = 0
    fours: int = 0
    sixes: int = 0
    is_out: bool = False
    is_retired: bool = False
    consecutive_wickets: int = 0
    hat_trick_count: int = 0
    consecutive_afk: int = 0
    overs_bowled_history: list = field(default_factory=list)

@dataclass
class TeamMatch:
    chat_id: int
    host_id: int
    host_name: str
    status: str = 'lobby_A'  
    overs: int = None
    team_a: list = field(default_factory=list)
    team_b: list = field(default_factory=list)
    player_history_cache: dict = field(default_factory=dict)
    team_a_name: str = "Team A"
    team_b_name: str = "Team B"
    captain_a: int = None
    captain_b: int = None
    batting_team: str = "A"
    bowling_team: str = "B"
    current_innings: int = 1
    striker: TeamPlayer = None
    non_striker: TeamPlayer = None
    current_bowler: TeamPlayer = None
    previous_bowler: TeamPlayer = None
    current_over: int = 0
    current_ball: int = 0
    innings1_score: int = 0
    innings1_wickets: int = 0
    innings2_score: int = 0
    innings2_wickets: int = 0
    target: int = 0
    pending_delivery: int = None
    free_hit: bool = False
    spam_free_active: bool = False
    commentary_enabled: bool = False
    bowler_history: dict = field(default_factory=dict)
    
    afk_timer_task: asyncio.Task = None
    match_afk_task: asyncio.Task = None
    joining_task: asyncio.Task = None
    spam_timer_task: asyncio.Task = None
    
    lobby_msg_id: int = None
    caps_msg_id: int = None
    toss_winner: str = None
    last_member_list_time: float = 0.0
    over_history: list = field(default_factory=list)
    current_over_history: list = field(default_factory=list)
    innings1_history: list = field(default_factory=list)
    innings2_history: list = field(default_factory=list)
    current_over_runs_tracker: int = 0
    current_over_wickets_tracker: int = 0
    partnership_runs: int = 0
    partnership_balls: int = 0

    host_vote_msg_id: int = None
    host_votes_A: set = field(default_factory=set)
    host_votes_B: set = field(default_factory=set)
    is_processing_shot: bool = False
    
    bets: dict = field(default_factory=dict)
    
    bowler_dm_msg_id: int = None
    active_join_requests: dict = field(default_factory=dict)

team_matches: Dict[int, TeamMatch] = {}

def is_any_game_active(chat_id: int) -> bool:
    if chat_id in team_matches: 
        return True
    try:
        if hasattr(solo, 'games') and chat_id in solo.games: 
            return True
        if hasattr(solo, 'tours') and chat_id in solo.tours: 
            return True
    except Exception: 
        pass
    return False

def get_team_match(chat_id: int) -> Optional[TeamMatch]: 
    return team_matches.get(chat_id)

def get_player(match: TeamMatch, user_id: int) -> Optional[TeamPlayer]:
    for p in match.team_a + match.team_b:
        if p.id == user_id: 
            return p
    return None

def display_name(p: TeamPlayer) -> str: 
    if p.username:
        return f"@{p.username}"
    return p.first_name

def mention_user(p: TeamPlayer) -> str: 
    return f'<a href="tg://user?id={p.id}">{html.escape(p.first_name)}</a>'

def get_host_mention(match: TeamMatch) -> str:
    return f'<a href="tg://user?id={match.host_id}">{html.escape(match.host_name)}</a>'

def get_batting_cap_mention(match: TeamMatch) -> str:
    cap_id = match.captain_a if match.batting_team == "A" else match.captain_b
    p = get_player(match, cap_id) if cap_id else None
    return mention_user(p) if p else get_host_mention(match)

def get_bowling_cap_mention(match: TeamMatch) -> str:
    cap_id = match.captain_a if match.bowling_team == "A" else match.captain_b
    p = get_player(match, cap_id) if cap_id else None
    return mention_user(p) if p else get_host_mention(match)

def overs_format(balls: int) -> str: 
    return f"{balls // 6}.{balls % 6}"

def get_crr(score: int, balls: int) -> str: 
    if balls == 0:
        return "0.00"
    return f"{(score / balls) * 6:.2f}"

def get_sr(runs: int, balls: int) -> str: 
    if balls == 0:
        return "0.0"
    return f"{(runs / balls) * 100:.1f}"

def get_eco(runs: int, balls: int) -> str: 
    if balls == 0:
        return "0.0"
    return f"{(runs / balls) * 6:.1f}"

def get_player_status_str(p: TeamPlayer, is_batting_team: bool, match: TeamMatch) -> str:
    cap_str = " [🧢]" if p.id in [match.captain_a, match.captain_b] else ""
    if is_batting_team:
        if p.is_out: 
            status = "❌ (Out)"
        elif match.striker and p.id == match.striker.id: 
            status = "🏏 (Strike)"
        elif match.non_striker and p.id == match.non_striker.id: 
            status = "🏏 (Non-Strike)"
        else: 
            status = "✅ (Available)"
        return f"{cap_str} {status}"
    else:
        if p.balls_bowled > 0: 
            return f"{cap_str} ({overs_format(p.balls_bowled)} Ov)"
        return f"{cap_str}"

def generate_score_header(team_a_name, team_a_score, team_a_overs, team_b_name, team_b_score, team_b_overs):
    return (f"🏏 <b>{html.escape(team_a_name)}:</b> {team_a_score} ({team_a_overs} Ov)\n"
            f"🏏 <b>{html.escape(team_b_name)}:</b> {team_b_score} ({team_b_overs} Ov)")

# ==========================================
# 2. JSON SERIALIZATION LOGIC
# ==========================================
def serialize_team_match(match: TeamMatch) -> dict:
    def serialize_player(p: TeamPlayer) -> dict:
        return {
            "id": p.id, "first_name": p.first_name, "username": p.username, "team": p.team,
            "join_order": p.join_order, "runs": p.runs, "balls_faced": p.balls_faced,
            "wickets": p.wickets, "balls_bowled": p.balls_bowled, "runs_conceded": p.runs_conceded,
            "fours": p.fours, "sixes": p.sixes, "is_out": p.is_out, "is_retired": p.is_retired,
            "consecutive_wickets": p.consecutive_wickets, "hat_trick_count": p.hat_trick_count,
            "consecutive_afk": p.consecutive_afk, "overs_bowled_history": p.overs_bowled_history
        }
    
    return {
        "chat_id": match.chat_id, "host_id": match.host_id, "host_name": match.host_name, 
        "status": match.status, "overs": match.overs,
        "team_a": [serialize_player(p) for p in match.team_a],
        "team_b": [serialize_player(p) for p in match.team_b],
        "player_history_cache": {str(k): serialize_player(v) for k, v in match.player_history_cache.items()},
        "team_a_name": match.team_a_name, "team_b_name": match.team_b_name,
        "captain_a": match.captain_a, "captain_b": match.captain_b,
        "batting_team": match.batting_team, "bowling_team": match.bowling_team,
        "current_innings": match.current_innings,
        "striker_id": match.striker.id if match.striker else None,
        "non_striker_id": match.non_striker.id if match.non_striker else None,
        "current_bowler_id": match.current_bowler.id if match.current_bowler else None,
        "previous_bowler_id": match.previous_bowler.id if match.previous_bowler else None,
        "current_over": match.current_over, "current_ball": match.current_ball,
        "innings1_score": match.innings1_score, "innings1_wickets": match.innings1_wickets,
        "innings2_score": match.innings2_score, "innings2_wickets": match.innings2_wickets,
        "target": match.target, "pending_delivery": match.pending_delivery,
        "free_hit": getattr(match, 'free_hit', False), "spam_free_active": match.spam_free_active,
        "commentary_enabled": match.commentary_enabled,
        "bowler_history": {str(k): v for k, v in match.bowler_history.items()},
        "toss_winner": getattr(match, 'toss_winner', None),
        "over_history": getattr(match, 'over_history', []), 
        "current_over_history": getattr(match, 'current_over_history', []),
        "partnership_runs": getattr(match, 'partnership_runs', 0), 
        "partnership_balls": getattr(match, 'partnership_balls', 0),
        "bets": getattr(match, 'bets', {})
    }

def deserialize_team_match(data: dict) -> TeamMatch:
    def deserialize_player(d: dict) -> TeamPlayer:
        p = TeamPlayer(id=d["id"], first_name=d["first_name"], username=d["username"], team=d["team"])
        p.join_order = d.get("join_order", 1)
        p.runs = d.get("runs", 0)
        p.balls_faced = d.get("balls_faced", 0)
        p.wickets = d.get("wickets", 0)
        p.balls_bowled = d.get("balls_bowled", 0)
        p.runs_conceded = d.get("runs_conceded", 0)
        p.fours = d.get("fours", 0)
        p.sixes = d.get("sixes", 0)
        p.is_out = d.get("is_out", False)
        p.is_retired = d.get("is_retired", False)
        p.consecutive_wickets = d.get("consecutive_wickets", 0)
        p.hat_trick_count = d.get("hat_trick_count", 0)
        p.consecutive_afk = d.get("consecutive_afk", 0)
        p.overs_bowled_history = d.get("overs_bowled_history", [])
        return p

    m = TeamMatch(chat_id=data["chat_id"], host_id=data["host_id"], host_name=data["host_name"])
    m.status = data.get("status", "active")
    m.overs = data.get("overs")
    m.team_a_name = data.get("team_a_name", "Team A")
    m.team_b_name = data.get("team_b_name", "Team B")
    m.captain_a = data.get("captain_a")
    m.captain_b = data.get("captain_b")
    m.batting_team = data.get("batting_team", "A")
    m.bowling_team = data.get("bowling_team", "B")
    m.current_innings = data.get("current_innings", 1)
    
    if "player_history_cache" in data:
        m.player_history_cache = {int(k): deserialize_player(v) for k, v in data["player_history_cache"].items()}
    else:
        m.player_history_cache = {}
        for p_d in data.get("team_a", []) + data.get("team_b", []):
            m.player_history_cache[p_d["id"]] = deserialize_player(p_d)
            
    m.team_a = [m.player_history_cache[p["id"]] for p in data.get("team_a", []) if p["id"] in m.player_history_cache]
    m.team_b = [m.player_history_cache[p["id"]] for p in data.get("team_b", []) if p["id"] in m.player_history_cache]
    
    def find_p(uid):
        if not uid: return None
        return m.player_history_cache.get(uid)

    m.striker = find_p(data.get("striker_id"))
    m.non_striker = find_p(data.get("non_striker_id"))
    m.current_bowler = find_p(data.get("current_bowler_id"))
    m.previous_bowler = find_p(data.get("previous_bowler_id"))
    
    m.current_over = data.get("current_over", 0)
    m.current_ball = data.get("current_ball", 0)
    m.innings1_score = data.get("innings1_score", 0)
    m.innings1_wickets = data.get("innings1_wickets", 0)
    m.innings2_score = data.get("innings2_score", 0)
    m.innings2_wickets = data.get("innings2_wickets", 0)
    m.target = data.get("target", 0)
    m.pending_delivery = data.get("pending_delivery")
    m.free_hit = data.get("free_hit", False)
    m.spam_free_active = data.get("spam_free_active", False)
    m.commentary_enabled = data.get("commentary_enabled", False)
    
    m.bowler_history = {int(k): v for k, v in data.get("bowler_history", {}).items()}
    m.toss_winner = data.get("toss_winner")
    m.over_history = data.get("over_history", [])
    m.current_over_history = data.get("current_over_history", [])
    m.partnership_runs = data.get("partnership_runs", 0)
    m.partnership_balls = data.get("partnership_balls", 0)
    m.bets = data.get("bets", {})
    
    return m

# ==========================================
# 3. CORE HELPER FUNCTIONS & IMAGES
# ==========================================
async def send_team_media(chat_id: int, filename: str, caption: str, reply_markup=None):
    msg = None
    try:
        db_media = await db.media.find_one({"filename": filename})
        if db_media and "file_id" in db_media:
            file_id = db_media["file_id"]
            if filename.endswith(('.png', '.jpg', '.jpeg')): 
                msg = await bot.send_photo(chat_id, file_id, caption=caption, parse_mode='HTML', reply_markup=reply_markup)
            else: 
                msg = await bot.send_video(chat_id, file_id, caption=caption, parse_mode='HTML', reply_markup=reply_markup)
            return msg
    except Exception: 
        pass

    path = solo.get_media_path(filename)
    if path:
        try:
            with open(path, 'rb') as f:
                if filename.endswith(('.png', '.jpg', '.jpeg')): 
                    msg = await bot.send_photo(chat_id, f, caption=caption, parse_mode='HTML', reply_markup=reply_markup)
                else: 
                    msg = await bot.send_video(chat_id, f, caption=caption, parse_mode='HTML', reply_markup=reply_markup)
            if msg:
                if filename.endswith(('.png', '.jpg', '.jpeg')):
                    file_id = msg.photo[-1].file_id
                else:
                    file_id = msg.video.file_id
                await db.media.update_one({"filename": filename}, {"$set": {"file_id": file_id}}, upsert=True)
            return msg
        except Exception: 
            pass
        
    try: 
        msg = await bot.send_message(chat_id, caption, parse_mode='HTML', reply_markup=reply_markup)
    except Exception: 
        pass
    return msg

# 🔥 SAVING TEAM STATS INTO DATABASE 🔥
async def save_team_stats(match: TeamMatch, winner_team: str, motm_id: int):
    for p in match.team_a + match.team_b:
        u_doc = await db.player_stats.find_one({"user_id": p.id})
        if not u_doc: 
            u_doc = {"user_id": p.id, "coins": 0, "username": p.username, "first_name": p.first_name, "active_theme": "default", "unlocked_themes": ["default"]}
        
        team_stats = u_doc.get("team", {
            "matches": 0, "motms": 0, "wins": 0, "losses": 0, "form": [],
            "highest_score": 0, "total_runs": 0, "total_balls": 0, "total_fours": 0, "total_sixes": 0,
            "ducks": 0, "fifties": 0, "hundreds": 0, "total_wickets": 0, "total_bowling_balls": 0,
            "total_runs_conceded": 0
        })
        
        team_stats["matches"] += 1
        
        if p.team == winner_team:
            team_stats["wins"] += 1
            team_stats["form"] = (['W'] + team_stats.get("form", []))[:5]
        elif winner_team in ["A", "B"]:
            team_stats["losses"] += 1
            team_stats["form"] = (['L'] + team_stats.get("form", []))[:5]
            
        if p.id == motm_id: 
            team_stats["motms"] += 1
            
        team_stats["highest_score"] = max(team_stats.get("highest_score", 0), p.runs)
        team_stats["total_runs"] += p.runs
        team_stats["total_balls"] += p.balls_faced
        team_stats["total_fours"] += p.fours
        team_stats["total_sixes"] += p.sixes
        
        if p.runs == 0 and p.balls_faced > 0: 
            team_stats["ducks"] += 1
            
        if 50 <= p.runs < 100: 
            team_stats["fifties"] += 1
            
        if p.runs >= 100: 
            team_stats["hundreds"] += 1
            
        team_stats["total_wickets"] += p.wickets
        team_stats["total_bowling_balls"] += p.balls_bowled
        team_stats["total_runs_conceded"] += p.runs_conceded
        
        u_doc["team"] = team_stats
        
        try:
            await db.player_stats.update_one({"user_id": p.id}, {"$set": u_doc}, upsert=True)
        except Exception as e:
            print(f"Error saving team stats: {e}")

async def generate_over_by_over_graph(match) -> io.BytesIO:
    """Generates an Over-by-Over analytical bar chart with Stars League branding."""
    try:
        team_a_name = match.team_a_name
        team_b_name = match.team_b_name
        
        hist1 = getattr(match, 'innings1_history', [])
        hist2 = getattr(match, 'innings2_history', [])
        
        max_overs = max(len(hist1), len(hist2))
        if max_overs == 0: 
            return None

        x = np.arange(1, max_overs + 1)
        runs1 = [over['runs'] for over in hist1] + [0] * (max_overs - len(hist1))
        runs2 = [over['runs'] for over in hist2] + [0] * (max_overs - len(hist2))
        wkts1 = [over['wickets'] for over in hist1] + [0] * (max_overs - len(hist1))
        wkts2 = [over['wickets'] for over in hist2] + [0] * (max_overs - len(hist2))

        # Setup Dark Theme Figure
        fig, ax = plt.subplots(figsize=(10, 5), facecolor='#080D11')
        ax.set_facecolor('#080D11')

        width = 0.35
        # Plot Bars (Team A = Cyan, Team B = Red/Orange)
        bars1 = ax.bar(x - width/2, runs1, width, label=team_a_name, color='#00C3FF', alpha=0.85)
        bars2 = ax.bar(x + width/2, runs2, width, label=team_b_name, color='#FF3B30', alpha=0.85)

        # Plot Trend Lines
        if len(hist1) > 0:
            ax.plot(x[:len(hist1)], runs1[:len(hist1)], color='#00FFFF', marker='o', linewidth=2, markersize=5)
        if len(hist2) > 0:
            ax.plot(x[:len(hist2)], runs2[:len(hist2)], color='#FF7F50', marker='o', linewidth=2, markersize=5)

        # Annotations (Runs Text & 'W' for Wickets)
        def add_labels(bars, wkts, limit):
            for i, bar in enumerate(bars):
                if i < limit:
                    height = bar.get_height()
                    ax.text(bar.get_x() + bar.get_width()/2, height + 0.5, str(int(height)), ha='center', va='bottom', color='white', fontweight='bold', fontsize=10)
                    if wkts[i] > 0:
                        w_text = f"{wkts[i]}W" if wkts[i] > 1 else "W"
                        ax.text(bar.get_x() + bar.get_width()/2, max(height/2, 2), w_text, ha='center', va='center', color='white', backgroundcolor='#D32F2F', fontweight='bold', fontsize=9, bbox=dict(boxstyle="circle,pad=0.2", fc="#D32F2F", ec="white", lw=1))

        add_labels(bars1, wkts1, len(hist1))
        add_labels(bars2, wkts2, len(hist2))

        # Styling
        ax.set_ylabel('RUNS / OVER', color='#4A5568', fontweight='bold')
        ax.set_xticks(x)
        ax.tick_params(axis='x', colors='#A0AEC0')
        ax.tick_params(axis='y', colors='#4A5568')
        
        ax.spines['top'].set_visible(False)
        ax.spines['right'].set_visible(False)
        ax.spines['bottom'].set_color('#2D3748')
        ax.spines['left'].set_color('#2D3748')
        
        ax.legend(facecolor='#080D11', edgecolor='#2D3748', labelcolor='white', loc='upper right')

        # 🔥 BRANDING: STARS LEAGUE 🔥
        fig.text(0.04, 0.93, '♦ STARS LEAGUE', color='#FF3B30', fontweight='bold', fontsize=11)
        fig.text(0.04, 0.85, 'OVER BY OVER', color='white', fontweight='heavy', fontsize=22)
        fig.text(0.95, 0.03, 'STARS LEAGUE LIVE ANALYTICS', color='#4A5568', fontsize=9, ha='right', fontweight='bold')

        plt.subplots_adjust(top=0.80, bottom=0.12)
        plt.tight_layout()
        
        buf = io.BytesIO()
        plt.savefig(buf, format='png', dpi=150, bbox_inches='tight', facecolor=fig.get_facecolor())
        buf.seek(0)
        plt.close(fig)
        return buf
    except Exception as e:
        print(f"Graph Error: {e}")
        return None
        
def generate_team_scoreboard_image(match: TeamMatch, is_final: bool = False) -> Optional[io.BytesIO]:
    if not HAS_PIL: 
        return None
    try:
        width, height = 1200, 800
        img = Image.new('RGB', (width, height), color=(13, 17, 23)) # Dark BG
        draw = ImageDraw.Draw(img)

        try:
            font_xl = ImageFont.truetype("DejaVuSansMono-Bold.ttf", 60)
            font_l = ImageFont.truetype("DejaVuSansMono-Bold.ttf", 45)
            font_m = ImageFont.truetype("DejaVuSansMono-Bold.ttf", 35)
            font_s = ImageFont.truetype("DejaVuSansMono.ttf", 25)
        except:
            font_xl = font_l = font_m = font_s = ImageFont.load_default()

        # Colors
        col_text = (240, 246, 252)
        col_gray = (139, 148, 158)
        col_blue = (47, 129, 247)
        col_red = (248, 81, 73)
        col_green = (35, 134, 54)
        col_box = (22, 27, 34)

        # Header
        draw.text((40, 30), "STARS TEAM MODE", font=font_xl, fill=col_text)

        badge_text = "FINAL" if is_final else f"INNINGS {match.current_innings}"
        draw.rounded_rectangle([(950, 30), (1160, 90)], radius=10, fill=col_green if is_final else col_blue)
        draw.text((1055, 60), badge_text, font=font_m, fill=(255,255,255), anchor="mm")

        # Team A Box
        draw.rounded_rectangle([(40, 120), (580, 280)], radius=15, fill=col_box)
        draw.text((60, 140), match.team_a_name.upper()[:15], font=font_m, fill=col_blue)
        a_score = match.innings1_score if (match.batting_team=="A" and match.current_innings==1) or (match.bowling_team=="A" and match.current_innings==2) else match.innings2_score
        a_wkts = match.innings1_wickets if (match.batting_team=="A" and match.current_innings==1) or (match.bowling_team=="A" and match.current_innings==2) else match.innings2_wickets
        a_ov = sum(p.balls_faced for p in match.team_a) if is_final else (match.current_over*6 + match.current_ball if match.batting_team=="A" else match.overs*6)
        a_ov_str = f"{a_ov//6}.{a_ov%6}"
        
        if not is_final and match.batting_team == "B" and match.current_innings == 1:
            draw.text((60, 200), "YET TO BAT", font=font_xl, fill=col_text)
        else:
            draw.text((60, 200), f"{a_score}/{a_wkts}", font=font_xl, fill=col_text)
            draw.text((60, 250), f"Overs: {a_ov_str}", font=font_s, fill=col_gray)

        # VS
        draw.ellipse([(560, 170), (640, 250)], fill=(33, 38, 45))
        draw.text((600, 210), "VS", font=font_m, fill=col_gray, anchor="mm")

        # Team B Box
        draw.rounded_rectangle([(620, 120), (1160, 280)], radius=15, fill=col_box)
        draw.text((640, 140), match.team_b_name.upper()[:15], font=font_m, fill=col_red)
        b_score = match.innings1_score if (match.batting_team=="B" and match.current_innings==1) or (match.bowling_team=="B" and match.current_innings==2) else match.innings2_score
        b_wkts = match.innings1_wickets if (match.batting_team=="B" and match.current_innings==1) or (match.bowling_team=="B" and match.current_innings==2) else match.innings2_wickets
        b_ov = sum(p.balls_faced for p in match.team_b) if is_final else (match.current_over*6 + match.current_ball if match.batting_team=="B" else match.overs*6)
        b_ov_str = f"{b_ov//6}.{b_ov%6}"

        if not is_final and match.batting_team == "A" and match.current_innings == 1:
            draw.text((640, 200), "YET TO BAT", font=font_xl, fill=col_text)
        else:
            draw.text((640, 200), f"{b_score}/{b_wkts}", font=font_xl, fill=col_text)
            draw.text((640, 250), f"Overs: {b_ov_str}", font=font_s, fill=col_gray)

        if not is_final:
            # Batters Box
            draw.rounded_rectangle([(40, 310), (580, 600)], radius=15, fill=col_box)
            draw.rounded_rectangle([(40, 310), (580, 360)], radius=15, fill=col_blue)
            draw.text((60, 320), f"BATTERS - {match.team_a_name if match.batting_team=='A' else match.team_b_name}", font=font_s, fill=(255,255,255))
            draw.text((340, 370), "R    B   4s  6s   SR", font=font_s, fill=col_gray)

            y = 420
            for batter in [match.striker, match.non_striker]:
                if batter:
                    name = batter.first_name[:10] + (" *" if batter == match.striker else "")
                    sr = f"{(batter.runs/max(1, batter.balls_faced))*100:.1f}"
                    draw.text((60, y), name, font=font_m, fill=col_text)
                    draw.text((340, y), f"{batter.runs:<4} {batter.balls_faced:<3} {batter.fours:<3} {batter.sixes:<3} {sr}", font=font_m, fill=col_text)
                    y += 60

            # Bowlers Box
            draw.rounded_rectangle([(620, 310), (1160, 600)], radius=15, fill=col_box)
            draw.rounded_rectangle([(620, 310), (1160, 360)], radius=15, fill=col_red)
            draw.text((640, 320), f"BOWLERS - {match.team_a_name if match.bowling_team=='A' else match.team_b_name}", font=font_s, fill=(255,255,255))
            draw.text((860, 370), "O      R    W    E/R", font=font_s, fill=col_gray)

            y = 420
            for bowler in [match.current_bowler, match.previous_bowler]:
                if bowler:
                    name = bowler.first_name[:10] + (" *" if bowler == match.current_bowler else "")
                    ov = f"{bowler.balls_bowled//6}.{bowler.balls_bowled%6}"
                    eco = f"{(bowler.runs_conceded/max(1, bowler.balls_bowled))*6:.1f}"
                    draw.text((640, y), name, font=font_m, fill=col_text)
                    draw.text((860, y), f"{ov:<6} {bowler.runs_conceded:<4} {bowler.wickets:<4} {eco}", font=font_m, fill=col_text)
                    y += 60

            # Bottom Strip
            draw.rounded_rectangle([(40, 630), (1160, 750)], radius=15, fill=col_box)
            draw.text((60, 650), f"CURRENT OVER ({match.current_over})", font=font_s, fill=col_gray)

            ox = 60
            for ball_str in match.current_over_history:
                draw.ellipse([(ox, 685), (ox+40, 725)], fill=(33, 38, 45))
                draw.text((ox+20, 705), ball_str, font=font_s, fill=col_text, anchor="mm")
                ox += 50

            c_score = match.innings1_score if match.current_innings==1 else match.innings2_score
            balls_done = match.current_over*6 + match.current_ball
            crr = f"{(c_score/max(1, balls_done))*6:.2f}"

            draw.line([(500, 650), (500, 730)], fill=col_gray, width=2)
            draw.text((530, 650), "CURRENT RR", font=font_s, fill=col_gray)
            draw.text((530, 680), crr, font=font_l, fill=col_blue)

            draw.line([(730, 650), (730, 730)], fill=col_gray, width=2)
            draw.text((760, 650), "TARGET", font=font_s, fill=col_gray)
            draw.text((760, 680), str(match.target) if match.current_innings==2 else "-", font=font_l, fill=col_text)

            draw.line([(930, 650), (930, 730)], fill=col_gray, width=2)
            draw.text((960, 650), "REQ RR", font=font_s, fill=col_gray)
            rrr = "-"
            if match.current_innings == 2:
                needed = max(0, match.target - c_score)
                b_left = match.overs*6 - balls_done
                rrr = f"{(needed/max(1, b_left))*6:.2f}"
            draw.text((960, 680), rrr, font=font_l, fill=col_red)
        else:
            draw.text((600, 450), "MATCH FINISHED!", font=font_xl, fill=col_green, anchor="mm")
            draw.text((600, 520), "Check text summary below for detailed stats.", font=font_m, fill=col_gray, anchor="mm")

        buf = io.BytesIO()
        img.save(buf, format='PNG')
        buf.seek(0)
        return buf
    except Exception as e:
        print(f"Team Scoreboard Image Error: {e}")
        return None
        
async def end_team_match(chat_id: int, match: TeamMatch, winner_team: str, cancel_by: str = None, skip_delete: bool = False):
    if match.status == 'finished': 
        return
        
    match.status = 'finished'
    
    if match.afk_timer_task: 
        match.afk_timer_task.cancel()
    if match.joining_task: 
        match.joining_task.cancel()
    if match.spam_timer_task: 
        match.spam_timer_task.cancel()
    if match.match_afk_task: 
        match.match_afk_task.cancel()
        
    if hasattr(match, 'bowler_dm_msg_id') and match.bowler_dm_msg_id and match.current_bowler:
        try: 
            await bot.edit_message_text(f"⚠️ <b>Match Ended. Keyboard Expired.</b>", match.current_bowler.id, match.bowler_dm_msg_id, parse_mode='HTML')
        except Exception: 
            pass
            
    winner_name = match.team_a_name if winner_team == "A" else match.team_b_name
    score1 = match.innings1_score
    score2 = match.innings2_score
    
    # 🔥 FIX: Asli overs calculate karna (balls played ke hisaab se, match overs ke hisaab se nahi)
    team_a_balls_played = sum(p.balls_faced for p in match.team_a)
    team_b_balls_played = sum(p.balls_faced for p in match.team_b)
    
    team_a_batted_first = (match.current_innings == 1 and match.batting_team == "A") or (match.current_innings == 2 and match.bowling_team == "A")
    
    if team_a_batted_first:
        team_a_str = f"{match.innings1_score}/{match.innings1_wickets}"
        team_b_str = f"{match.innings2_score}/{match.innings2_wickets}" if match.current_innings == 2 else "0/0"
        team_a_ov = overs_format(team_a_balls_played)
        team_b_ov = overs_format(team_b_balls_played)
    else:
        team_b_str = f"{match.innings1_score}/{match.innings1_wickets}"
        team_a_str = f"{match.innings2_score}/{match.innings2_wickets}" if match.current_innings == 2 else "0/0"
        team_b_ov = overs_format(team_b_balls_played)
        team_a_ov = overs_format(team_a_balls_played)
    
    if winner_team in ["cancelled", "paused"]:
        result_text = f"🏁 <b>Match {'Paused & Saved' if winner_team == 'paused' else 'Cancelled'}.</b>\n"
        if cancel_by: 
            result_text += f"{'Paused' if winner_team == 'paused' else 'Forcefully ended'} by {cancel_by}.\n\n"
        
        result_text += generate_score_header(match.team_a_name, team_a_str, "—", match.team_b_name, team_b_str, "—")
        await send_team_media(chat_id, 'win.mp4', result_text)
        
        # 🔥 WAPIS AAGAYA RESUME WALA JSON FILE BHEJNE KA LOGIC 🔥
        try:
            match_data = serialize_team_match(match)
            json_str = json.dumps(match_data, indent=4)
            file_name = f"team_match_{chat_id}.json"
            with io.BytesIO(json_str.encode('utf-8')) as f:
                f.name = file_name
                caption = "📁 <b>Match Data Saved!</b>\n\nTo continue the match, reply to this file with <code>/resume_team</code>"
                await bot.send_document(chat_id, f, caption=caption, parse_mode='HTML')
        except Exception as e:
            print(f"JSON Save Error: {e}")

        if not skip_delete: 
            team_matches.pop(chat_id, None)
        return
        
    if score1 == score2: 
        result_text = f"🤝 <b>MATCH TIED!</b>\n\n"
    else:
        if match.batting_team == winner_team:
            win_sq = match.team_a if winner_team == "A" else match.team_b
            tot_wkts = max(1, len(win_sq) - 1)
            margin = tot_wkts - match.innings2_wickets
            suffix = "wickets"
        else:
            margin = abs(score1 - score2)
            suffix = "runs"
        result_text = f"🏆 <b>MATCH RESULT</b>\n🎉 <b>{html.escape(winner_name)}</b> won by {margin} {suffix.upper()}!\n\n"
        
    result_text += generate_score_header(match.team_a_name, team_a_str, team_a_ov, match.team_b_name, team_b_str, team_b_ov) + "\n\n"

    # 🔥 FIX: Batting aur Bowling Stats ab ekdam perfect dikhenge
    result_text += f"<blockquote>🅰️ <b>{html.escape(match.team_a_name)} - Players</b>\n"
    for i, p in enumerate(match.team_a):
        result_text += f"{i+1}. {html.escape(p.first_name)}\n  🏏 Bat: {p.runs}({p.balls_faced}) | SR: {get_sr(p.runs, p.balls_faced)}\n  🎯 Bowl: {p.wickets}W - {p.runs_conceded}R ({overs_format(p.balls_bowled)} Ov)\n\n"
    result_text += "</blockquote>\n"
    
    result_text += f"<blockquote>🅱️ <b>{html.escape(match.team_b_name)} - Players</b>\n"
    for i, p in enumerate(match.team_b):
        result_text += f"{i+1}. {html.escape(p.first_name)}\n  🏏 Bat: {p.runs}({p.balls_faced}) | SR: {get_sr(p.runs, p.balls_faced)}\n  🎯 Bowl: {p.wickets}W - {p.runs_conceded}R ({overs_format(p.balls_bowled)} Ov)\n\n"
    result_text += "</blockquote>\n"

    if match.current_innings == 2:
        needed = max(0, match.target - score2)
        b_left = (match.overs*6) - team_b_balls_played if team_a_batted_first else (match.overs*6) - team_a_balls_played
        result_text += f"🎯 {html.escape(match.team_b_name if team_a_batted_first else match.team_a_name)} chasing {match.target}\nNeed: {needed} off {max(0, b_left)} | RRR: {get_eco(needed, max(1, b_left))}\n\n"

    all_players = match.team_a + match.team_b
    motm = None
    best_perf = -1
    
    for p in all_players:
        score = p.runs + (p.wickets * 30)
        if score > best_perf: 
            best_perf = score
            motm = p

    orange_cap = sorted(all_players, key=lambda x: x.runs, reverse=True)[0] if all_players else None
    wkts_list = sorted(all_players, key=lambda x: x.wickets, reverse=True)
    purple_cap = wkts_list[0] if wkts_list else None

    # 🔥 AWARDS SUMMARY 🔥
    result_text += f"🏅 <b>MATCH AWARDS</b>\n"
    if motm:
        result_text += f"🌟 <b>Player of the Match:</b> {html.escape(motm.first_name)} ({motm.runs}R, {motm.wickets}W)\n"
    if orange_cap:
        result_text += f"🏏 <b>Orange Cap:</b> {html.escape(orange_cap.first_name)} ({orange_cap.runs}R)\n"
    if purple_cap:
        result_text += f"🎯 <b>Purple Cap:</b> {html.escape(purple_cap.first_name)} ({purple_cap.wickets}W)\n\n"
        
    result_text += f"🎮 Game Host: {get_host_mention(match)}"

    # 🔥 GENERATE FINAL IMAGE AND SEND WITH LINK BUTTON 🔥
    btn_rows = [[{"text": "Stars Playzone", "url": "https://t.me/+oH7fUThgRhNiOTRl", "style": "primary"}]]
    final_kbd = InlineKeyboardMarkup.de_json({"inline_keyboard": btn_rows})
    
    img_buf = await asyncio.to_thread(generate_team_scoreboard_image, match, True)

    if img_buf:
        try:
            # Note: Caption might be too long for Telegram photo, so we send it as a text reply right after
            await bot.send_photo(chat_id, img_buf.getvalue(), caption="🏁 <b>MATCH FINISHED!</b>\nHere is your final scoreboard.", parse_mode='HTML')
            await bot.send_message(chat_id, result_text, parse_mode='HTML', reply_markup=final_kbd)
        except Exception:
            await bot.send_message(chat_id, result_text, parse_mode='HTML', reply_markup=final_kbd)
    else:
        await bot.send_message(chat_id, result_text, parse_mode='HTML', reply_markup=final_kbd)
        
    # 🔥 PLAYER OF THE MATCH SEPARATE MESSAGE WITH PFP 🔥
    if motm:
        pfp = await fetch_pfp(motm.id)
        motm_text = f"🌟 <b>PLAYER OF THE MATCH</b> 🌟\n\nWhat a spectacular performance! <b>{mention_user(motm)}</b> dominated the field and led the charge like a true champion! 🏆👏\n\n🏏 Runs: <b>{motm.runs}</b>\n🎯 Wickets: <b>{motm.wickets}</b>"
        if pfp:
            try: 
                await bot.send_photo(chat_id, pfp, caption=motm_text, parse_mode='HTML')
            except Exception: 
                await bot.send_message(chat_id, motm_text, parse_mode='HTML')
        else: 
            await bot.send_message(chat_id, motm_text, parse_mode='HTML')
            
    reward_msg = "💰 <b>Match Rewards:</b>\n"
    for p in all_players:
        is_win = (p.team == winner_team)
        earned = (p.runs * 2) + (p.wickets * 20) + (100 if is_win else 20)
        if p.id == match.host_id: 
            earned += 50
        if p.id in [match.captain_a, match.captain_b]: 
            earned += 30
        
        await solo.add_coins(p.id, earned, f"Team Match Rewards")
        reward_msg += f"• {mention_user(p)}: <b>+{earned} Coins</b>\n"
        
    await bot.send_message(chat_id, reward_msg, parse_mode='HTML')

    # 🔥 SAVING TEAM STATS TO DATABASE 🔥
    if winner_team in ["A", "B"]:
        asyncio.create_task(save_team_stats(match, winner_team, motm.id if motm else 0))

    # 🔥 BETTING PAYOUT LOGIC 🔥
    if winner_team in ['A', 'B'] and getattr(match, 'bets', None):
        for uid, bet_info in match.bets.items():
            if bet_info["team"] == winner_team:
                winnings = int(bet_info["amount"] * 1.88)
                await solo.add_coins(uid, winnings, "Won Team Match Bet")
                try: 
                    await bot.send_message(uid, f"🎉 <b>Bet Won!</b>\n\nYour team won the match! You received <b>{winnings} Coins</b> (1.88x return).", parse_mode='HTML')
                except Exception: 
                    pass
            else:
                try: 
                    await bot.send_message(uid, f"😔 <b>Bet Lost!</b>\n\nYour team lost the match. You lost your bet of {bet_info['amount']} Coins.", parse_mode='HTML')
                except Exception: 
                    pass

    if not skip_delete:
        team_matches.pop(chat_id, None)

def reset_match_timer(chat_id: int, match: TeamMatch):
    if match.match_afk_task: 
        match.match_afk_task.cancel()

    async def _idle_timer():
        try:
            for remaining in range(9, 0, -1):
                await asyncio.sleep(60)
                if match.status in ['finished', 'cancelled']: 
                    return
                try: 
                    await bot.send_message(chat_id, f"⏳ {pe('⚠️')} <b>Setup Inactivity - Warning [{10-remaining}/10]</b>\n{get_host_mention(match)}, match setup will be cancelled in <b>{remaining} minutes</b>.", parse_mode='HTML')
                except Exception: 
                    pass
            
            await asyncio.sleep(60)
            if match.status in ['finished', 'cancelled']: 
                return
            try:
                await bot.send_message(chat_id, f"{pe('🛑')} <b>MATCH ABANDONED DUE TO INACTIVITY!</b>\n\nNo action was taken. Host {get_host_mention(match)} has been penalized <b>500 Coins</b>.", parse_mode='HTML')
                await solo.deduct_coins(match.host_id, 500)
            except Exception: 
                pass
            await end_team_match(chat_id, match, "cancelled", cancel_by="System (10 Min AFK)")
        except asyncio.CancelledError: 
            pass

    match.match_afk_task = asyncio.create_task(_idle_timer())

def start_match_inactivity_timer(chat_id: int, match: TeamMatch):
    reset_match_timer(chat_id, match)

async def start_auto_toss(chat_id, match):
    reset_match_timer(chat_id, match)
    match.status = 'toss_coin'
    
    cap_a_player = get_player(match, match.captain_a)
    
    rows = [
        [
            {"text": "🪙 HEADS", "callback_data": f"coin:heads:{chat_id}", "style": "primary"},
            {"text": "🪙 TAILS", "callback_data": f"coin:tails:{chat_id}", "style": "primary"}
        ]
    ]
    kbd = InlineKeyboardMarkup.de_json({"inline_keyboard": rows})
    
    await send_team_media(chat_id, 'toss.mp4', f"🪙 <b>TOSS TIME!</b>\n━━━━━━━━━━━━━━\n\n{mention_user(cap_a_player)} (Team A Captain), call Heads or Tails:", reply_markup=kbd)

# ==========================================
# 4. CUSTOM TEAM NAMES (DM INTERCEPTOR)
# ==========================================
@bot.message_handler(func=lambda m: m.chat.type == 'private' and m.from_user.id in PENDING_TEAM_NAMES and not m.text.startswith('/'))
async def handle_team_name_dm(message):
    solo.run_safe_track(message)
    chat_id = PENDING_TEAM_NAMES[message.from_user.id]
    match = team_matches.get(chat_id)
    
    if not match or match.status in ['active', 'finished']:
        del PENDING_TEAM_NAMES[message.from_user.id]
        return await bot.reply_to(message, "⚠️ Too late! The match has already started.")
        
    new_name = message.text.strip()[:15]
    if message.from_user.id == match.captain_a:
        match.team_a_name = new_name
    elif message.from_user.id == match.captain_b:
        match.team_b_name = new_name
        
    await bot.reply_to(message, f"✅ Awesome! Your team will be known as <b>{html.escape(new_name)}</b>", parse_mode='HTML')
    del PENDING_TEAM_NAMES[message.from_user.id]

# ==========================================
# 5. INITIALIZATION & HOSTING
# ==========================================
@bot.callback_query_handler(func=lambda call: call.data.startswith("team_init:"))
async def cb_team_init(call):
    chat_id = int(call.data.split(":")[1])
    
    if is_any_game_active(chat_id):
        try: 
            await bot.answer_callback_query(call.id, "A Match is already running or host selection is already started!", show_alert=True)
        except Exception: 
            pass
        return
    
    try: 
        await bot.answer_callback_query(call.id)
    except Exception: 
        pass
        
    try: 
        await bot.delete_message(chat_id, call.message.message_id)
    except Exception: 
        pass
    
    rows = [
        [
            {"text": "🙋‍♂️ I will be hosting!", "callback_data": f"team_claim_host:{chat_id}", "style": "success"}
        ]
    ]
    kbd = InlineKeyboardMarkup.de_json({"inline_keyboard": rows})
    
    await send_team_media(chat_id, 'host.png', f"👥 <b>Team Match Initialized</b>\n\nWho will be the host for this match?", reply_markup=kbd)

@bot.callback_query_handler(func=lambda call: call.data.startswith("team_claim_host:"))
async def cb_team_claim_host(call):
    chat_id = int(call.data.split(":")[1])
    
    match = team_matches.get(chat_id)
    if match:
        if match.host_id is not None:
            try: 
                await bot.answer_callback_query(call.id, "Host is already initiated!", show_alert=True)
            except Exception: 
                pass
            return
        else:
            match.host_id = call.from_user.id
            match.host_name = call.from_user.first_name
            try: 
                await bot.answer_callback_query(call.id, "You are now the Host!", show_alert=True)
            except Exception: 
                pass
            
            try: 
                await bot.delete_message(chat_id, call.message.message_id)
            except Exception: 
                pass
                
            await bot.send_message(chat_id, f"👑 {get_host_mention(match)} is the new Host!", parse_mode='HTML')
            return
    else:
        if is_any_game_active(chat_id):
            try: 
                await bot.answer_callback_query(call.id, "Host is already initiated or game running!", show_alert=True)
            except Exception: 
                pass
            return
            
        match = TeamMatch(chat_id=chat_id, host_id=call.from_user.id, host_name=call.from_user.first_name)
        team_matches[chat_id] = match
        
        try: 
            await bot.answer_callback_query(call.id, "You are now the Host!", show_alert=True)
        except Exception: 
            pass
            
        reset_match_timer(chat_id, match)
        
        try: 
            await bot.delete_message(chat_id, call.message.message_id)
        except Exception: 
            pass
            
        match.joining_task = asyncio.create_task(start_joining_flow(chat_id))

async def start_joining_flow(chat_id: int):
    match = team_matches.get(chat_id)
    if not match: 
        return
    
    match.status = 'lobby_A'
    await update_team_lobby(chat_id, match, msg_id=None)
    
    await asyncio.sleep(30)
    if match.status != 'lobby_A': 
        return
    try: 
        await bot.send_message(chat_id, f"⏳ {pe('⚠️')} <b>30 seconds left</b> to join <b>{match.team_a_name}</b>!", parse_mode='HTML')
    except Exception: 
        pass
        
    await asyncio.sleep(20)
    if match.status != 'lobby_A': 
        return
    try: 
        await bot.send_message(chat_id, f"⏳ {pe('⚠️')} <b>10 seconds left</b> to join <b>{match.team_a_name}</b>!", parse_mode='HTML')
    except Exception: 
        pass
        
    await asyncio.sleep(10)
    if match.status != 'lobby_A': 
        return

    match.status = 'lobby_B'
    try: 
        await bot.delete_message(chat_id, match.lobby_msg_id)
    except Exception: 
        pass
        
    try: 
        await bot.send_message(chat_id, f"{pe('🛑')} <b>{match.team_a_name} Joining is now CLOSED.</b>\n\n{pe('✅')} <b>{match.team_b_name} Joining is OPEN for 60 seconds!</b>", parse_mode='HTML')
    except Exception: 
        pass
        
    await update_team_lobby(chat_id, match, msg_id=None)
    
    await asyncio.sleep(30)
    if match.status != 'lobby_B': 
        return
    try: 
        await bot.send_message(chat_id, f"⏳ {pe('⚠️')} <b>30 seconds left</b> to join <b>{match.team_b_name}</b>!", parse_mode='HTML')
    except Exception: 
        pass
        
    await asyncio.sleep(20)
    if match.status != 'lobby_B': 
        return
    try: 
        await bot.send_message(chat_id, f"⏳ {pe('⚠️')} <b>10 seconds left</b> to join <b>{match.team_b_name}</b>!", parse_mode='HTML')
    except Exception: 
        pass
        
    await asyncio.sleep(10)
    if match.status != 'lobby_B': 
        return

    match.status = 'setup'
    try: 
        await bot.delete_message(chat_id, match.lobby_msg_id)
    except Exception: 
        pass
    
    a_names = "\n".join([f"{i+1}. {mention_user(p)}" for i, p in enumerate(match.team_a)]) or "(empty)"
    b_names = "\n".join([f"{i+1}. {mention_user(p)}" for i, p in enumerate(match.team_b)]) or "(empty)"
    
    text = (f"{pe('✅')} <b>Team selection closed.</b>\n\nSquads are locked in.\nHost {get_host_mention(match)} — use <code>/set_overs</code> to continue!\n\n"
            f"🅰️ <b>{match.team_a_name}</b>\n{a_names}\n\n"
            f"🅱️ <b>{match.team_b_name}</b>\n{b_names}")
    
    try: 
        await bot.send_message(chat_id, text, parse_mode='HTML')
    except Exception: 
        pass
        
    reset_match_timer(chat_id, match)

async def update_team_lobby(chat_id: int, match: TeamMatch, msg_id: int = None):
    a_names = "\n".join([f"{i+1}. {mention_user(p)}" for i, p in enumerate(match.team_a)]) or "(empty)"
    b_names = "\n".join([f"{i+1}. {mention_user(p)}" for i, p in enumerate(match.team_b)]) or "(empty)"
    
    if match.status == 'lobby_A': 
        phase_text = f"🟢 <b>{match.team_a_name} JOINING OPEN</b> (60s)"
    elif match.status == 'lobby_B': 
        phase_text = f"🔴 <b>{match.team_b_name} JOINING OPEN</b> (60s)"
    else: 
        phase_text = f"⚙️ <b>SETUP PHASE</b> (Use /set_overs)"

    text = (
        f"👥 <b>TEAM MATCH LOBBY</b>\n━━━━━━━━━━━━━━\n\n"
        f"🏟️ Game Host: {get_host_mention(match)}\n\n"
        f"{phase_text}\n\n"
        f"🅰️ <b>{html.escape(match.team_a_name)}:</b>\n{a_names}\n\n"
        f"🅱️ <b>{html.escape(match.team_b_name)}:</b>\n{b_names}\n\n"
        f"<i>Type /join_a command to join Team A</i>\n"
        f"<i>Type /join_b command to join Team B</i>\n"
        f"<i>Type /join_team command to request joining</i>\n"
        f"<i>Type /leave_game command to leave lobby</i>"
    )
            
    rows = []
    if match.status == 'lobby_A': 
        rows.append([{"text": f"🔵 Join {match.team_a_name}", "callback_data": f"team:join:A:{chat_id}", "style": "primary"}])
    elif match.status == 'lobby_B': 
        rows.append([{"text": f"🔴 Join {match.team_b_name}", "callback_data": f"team:join:B:{chat_id}", "style": "danger"}])
        
    rows.append([{"text": "❌ Cancel Match", "callback_data": f"team:cancel:{chat_id}", "style": "danger"}])
    
    kbd = InlineKeyboardMarkup.de_json({"inline_keyboard": rows})
    
    if msg_id:
        try: 
            await bot.edit_message_caption(caption=text, chat_id=chat_id, message_id=msg_id, parse_mode='HTML', reply_markup=kbd)
        except Exception:
            try: 
                await bot.edit_message_text(text, chat_id=msg_id, parse_mode='HTML', reply_markup=kbd)
            except Exception: 
                pass
    else:
        msg = await send_team_media(chat_id, 'team.png', text, kbd)
        if msg:
            match.lobby_msg_id = msg.message_id
            try: 
                await bot.pin_chat_message(chat_id, msg.message_id, disable_notification=True)
            except Exception: 
                pass

# ==========================================
# 6. COMMANDS, JOIN, REMOVE, SHIFT, TAG & BET
# ==========================================
@bot.message_handler(commands=['join_team'])
async def cmd_join_team(message):
    solo.run_safe_track(message)
    chat_id = message.chat.id
    match = team_matches.get(chat_id)
    if not match: 
        return await bot.reply_to(message, "⚠️ No active team match lobby to join.")
        
    if match.status not in ['lobby_A', 'lobby_B', 'setup', 'caps', 'toss_ready', 'toss_coin', 'toss_choice', 'spam_free', 'active']:
        return await bot.reply_to(message, "⚠️ Team matching is not available right now.")
        
    target_id = message.from_user.id
    if get_player(match, target_id): 
        return await bot.reply_to(message, "⚠️ You are already in a team!")
        
    req_mention = f"<a href='tg://user?id={target_id}'>{html.escape(message.from_user.first_name)}</a>"
    host_mention = get_host_mention(match)
    
    text = f"📢 {host_mention}!\n\n{req_mention} wants to join the match.\nPlease assign them a team within 60 seconds."
    
    rows = [
        [{"text": f"Join {match.team_a_name}", "callback_data": f"jt:A:{target_id}:{chat_id}", "style": "primary"}],
        [{"text": f"Join {match.team_b_name}", "callback_data": f"jt:B:{target_id}:{chat_id}", "style": "primary"}],
        [{"text": "Cancel", "callback_data": f"jt:X:{target_id}:{chat_id}", "style": "danger"}]
    ]
    kbd = InlineKeyboardMarkup.de_json({"inline_keyboard": rows})
    
    msg = await bot.send_message(chat_id, text, parse_mode='HTML', reply_markup=kbd)
    
    if not hasattr(match, 'active_join_requests'):
        match.active_join_requests = {}
    match.active_join_requests[msg.message_id] = True
    
    async def expire_join(c_id, m_id, r_name):
        await asyncio.sleep(60)
        m = team_matches.get(c_id)
        if m and m_id in getattr(m, 'active_join_requests', {}):
            del m.active_join_requests[m_id]
            try:
                await bot.edit_message_text(f"⏳ The timer for joining the team has ended for {html.escape(r_name)}.", c_id, m_id, parse_mode='HTML')
            except Exception:
                pass
                
    asyncio.create_task(expire_join(chat_id, msg.message_id, message.from_user.first_name))

@bot.callback_query_handler(func=lambda call: call.data.startswith("jt:"))
async def cb_join_team_approve(call):
    parts = call.data.split(":")
    action, target_id_str, chat_id_str = parts[1], parts[2], parts[3]
    target_id = int(target_id_str)
    chat_id = int(chat_id_str)
    
    match = team_matches.get(chat_id)
    if not match: 
        try: await bot.answer_callback_query(call.id, "Lobby expired.", show_alert=True)
        except: pass
        return
        
    if call.from_user.id != match.host_id:
        try: await bot.answer_callback_query(call.id, "Only the Host can approve join requests!", show_alert=True)
        except: pass
        return
        
    msg_id = call.message.message_id
    if msg_id not in getattr(match, 'active_join_requests', {}):
        try: await bot.answer_callback_query(call.id, "This request has expired or was already processed.", show_alert=True)
        except: pass
        return
        
    del match.active_join_requests[msg_id]
    
    if action == "X":
        try:
            await bot.answer_callback_query(call.id, "Request declined.")
            await bot.edit_message_text("❌ Join request declined by Host.", chat_id, msg_id, parse_mode='HTML')
        except: pass
        return
        
    if get_player(match, target_id):
        try:
            await bot.answer_callback_query(call.id, "Player is already in a team!")
            await bot.edit_message_text("⚠️ Player is already in a team.", chat_id, msg_id, parse_mode='HTML')
        except: pass
        return

    reset_match_timer(chat_id, match)
    
    u_info = await db.user_map.find_one({"id": target_id})
    if u_info:
        p_name = u_info['firstName']
        p_uname = u_info.get('username', "")
    else:
        try:
            chat_user = await bot.get_chat(target_id)
            p_name = chat_user.first_name or f"User {target_id}"
            p_uname = chat_user.username or ""
        except Exception:
            p_name = f"User {target_id}"
            p_uname = ""
    
    if target_id in match.player_history_cache:
        player = match.player_history_cache[target_id]
        player.team = action
    else:
        player = TeamPlayer(id=target_id, username=p_uname, first_name=p_name, team=action)
        match.player_history_cache[target_id] = player
    
    team_name = match.team_a_name if action == "A" else match.team_b_name
    if action == "A": 
        match.team_a.append(player)
    else: 
        match.team_b.append(player)
        
    try:
        await bot.answer_callback_query(call.id, f"Added to {team_name}!")
        await bot.edit_message_text(f"✅ <a href='tg://user?id={target_id}'>{html.escape(p_name)}</a> was forcefully added to <b>{html.escape(team_name)}</b> by Host!", chat_id, msg_id, parse_mode='HTML')
    except: pass
    
    if match.status in ['lobby_A', 'lobby_B', 'setup']: 
        await update_team_lobby(chat_id, match, match.lobby_msg_id)

@bot.message_handler(commands=['bet'])
async def cmd_bet(message):
    solo.run_safe_track(message)
    match = team_matches.get(message.chat.id)
    if not match or match.status in ['finished', 'cancelled']:
        return await bot.reply_to(message, "⚠️ No active team match to place a bet on!")

    # 🔥 FIX: Sirf 1st Innings me bet allow karega!
    if match.current_innings == 2:
        return await bot.reply_to(message, "⚠️ <b>Betting is Closed!</b>\nYou can only place bets before or during the 1st Innings.", parse_mode='HTML')

    parts = message.text.split()
    if len(parts) != 3:
        return await bot.reply_to(message, "Usage: <code>/bet A 100</code> or <code>/bet B 500</code>", parse_mode='HTML')

    team_choice = parts[1].upper()
    if team_choice not in ['A', 'B']:
        return await bot.reply_to(message, "⚠️ Choose Team A or B.")

    try:
        amount = int(parts[2])
        if amount < 10:
            return await bot.reply_to(message, "⚠️ Minimum bet is 10 coins.")
    except ValueError:
        return await bot.reply_to(message, "⚠️ Amount must be a number.")

    user_id = message.from_user.id
    if not hasattr(match, 'bets'):
        match.bets = {}

    if user_id in match.bets:
        return await bot.reply_to(message, "⚠️ You have already placed a bet on this match!")

    success = await solo.deduct_coins(user_id, amount)
    if not success:
        return await bot.reply_to(message, f"❌ You don't have enough coins to bet {amount}.")

    match.bets[user_id] = {"team": team_choice, "amount": amount}
    team_name = match.team_a_name if team_choice == 'A' else match.team_b_name
    await bot.reply_to(message, f"✅ <b>Bet Placed!</b>\n\nYou bet <b>{amount} Coins</b> on <b>{html.escape(team_name)}</b>.\nIf they win, you will receive <b>{int(amount * 1.88)} Coins</b> (1.88x)! 🤑", parse_mode='HTML')

@bot.message_handler(commands=['tag', 'all'])
async def cmd_tag_all(message):
    solo.run_safe_track(message)
    match = team_matches.get(message.chat.id)
    if not match: 
        return await bot.reply_to(message, "⚠️ No active team match found in this group.")
    
    is_admin = await solo.is_group_admin(message.chat.id, message.from_user.id)
    uid = message.from_user.id
    is_host_or_admin = (uid == match.host_id) or is_admin or solo.is_bot_admin(uid)
    is_cap_a = (uid == match.captain_a)
    is_cap_b = (uid == match.captain_b)
    
    if not (is_host_or_admin or is_cap_a or is_cap_b):
        return await bot.reply_to(message, f"{pe('⛔')} Only Host, Captains, or Admin can tag players.")
    
    parts = message.text.split()
    all_players = match.team_a + match.team_b

    if len(parts) >= 2:
        team_choice = parts[1].upper()
        if team_choice not in ['A', 'B']:
            return await bot.reply_to(message, "⚠️ Invalid team. Use A or B. Example: `/tag a 2`")
            
        if is_cap_a and not is_host_or_admin and team_choice == 'B':
            return await bot.reply_to(message, "⚠️ You can only tag Team A players!")
        if is_cap_b and not is_host_or_admin and team_choice == 'A':
            return await bot.reply_to(message, "⚠️ You can only tag Team B players!")
            
        target_team = match.team_a if team_choice == 'A' else match.team_b

        if len(parts) >= 3:
            try:
                num = int(parts[2]) - 1
                if 0 <= num < len(target_team):
                    p = target_team[num]
                    return await bot.send_message(message.chat.id, f"📢 <b>Team {team_choice} Player {num+1}:</b>\n<a href='tg://user?id={p.id}'>{html.escape(p.first_name)}</a>", parse_mode='HTML')
                else:
                    return await bot.reply_to(message, "⚠️ Player number out of range.")
            except ValueError:
                return await bot.reply_to(message, "⚠️ Please provide a valid number. Example: `/tag a 2`", parse_mode='Markdown')
        else:
            if not target_team:
                return await bot.reply_to(message, f"⚠️ Team {team_choice} is empty.")
            mentions = " ".join([f"<a href='tg://user?id={p.id}'>{html.escape(p.first_name)}</a>" for p in target_team])
            return await bot.send_message(message.chat.id, f"📢 <b>Team {team_choice} Notification!</b>\n\n{mentions}", parse_mode='HTML')
    else:
        if not is_host_or_admin:
            return await bot.reply_to(message, "⚠️ Only Host/Admin can tag everyone. Captains must use `/tag a` or `/tag b`.")
            
        if not all_players: 
            return await bot.reply_to(message, "⚠️ No players currently in the match.")
            
        mentions = " ".join([f"<a href='tg://user?id={p.id}'>{html.escape(p.first_name)}</a>" for p in all_players])
        await bot.send_message(message.chat.id, f"📢 <b>Match Notification!</b>\n\n{mentions}", parse_mode='HTML')

@bot.message_handler(commands=['shift'])
async def cmd_shift_player(message):
    solo.run_safe_track(message)
    match = team_matches.get(message.chat.id)
    if not match or match.status in ['finished', 'cancelled']: 
        return
        
    if message.from_user.id != match.host_id: 
        return await bot.reply_to(message, f"{pe('⛔')} Only the host can shift players.")
    
    target_id = None
    target_username = ""
    target_first_name = ""

    if message.reply_to_message:
        target_user = message.reply_to_message.from_user
        if target_user.is_bot: 
            return await bot.reply_to(message, "⚠️ Bots cannot play the game.")
        target_id = target_user.id
    else:
        parts = message.text.split()
        if len(parts) < 2:
            return await bot.reply_to(message, f"{pe('⚠️')} Reply to a user's message or provide username/ID to shift them.")
        target_str = parts[1].replace('@', '')
        if target_str.isdigit():
            target_id = int(target_str)
        else:
            import re
            u = await solo.db.user_map.find_one({"username": re.compile(f"^{target_str}$", re.I)})
            if u:
                target_id = u["id"]
            else:
                return await bot.reply_to(message, f"{pe('❌')} User not found in database.")

    if not target_id:
        return await bot.reply_to(message, f"{pe('❌')} User not found.")

    p = get_player(match, target_id)
    if not p:
        return await bot.reply_to(message, f"{pe('⚠️')} User is not in any team.")
        
    reset_match_timer(message.chat.id, match)
    
    if p.team == "A":
        match.team_a.remove(p)
        p.team = "B"
        match.team_b.append(p)
    else:
        match.team_b.remove(p)
        p.team = "A"
        match.team_a.append(p)
    
    await bot.reply_to(message, f"{pe('🔄')} <b>{html.escape(p.first_name)}</b> has been shifted to <b>Team {p.team}</b> by Host!", parse_mode='HTML')
    if match.status in ['lobby_A', 'lobby_B', 'setup']: 
        await update_team_lobby(message.chat.id, match, match.lobby_msg_id)

@bot.message_handler(commands=['penalty'])
async def cmd_penalty(message):
    solo.run_safe_track(message)
    match = team_matches.get(message.chat.id)
    if not match or match.status in ['finished', 'cancelled']: 
        return
        
    if message.from_user.id != match.host_id: 
        return await bot.reply_to(message, f"{pe('⛔')} Only the host can give penalty.")
    
    parts = message.text.split()
    if len(parts) < 3:
        return await bot.reply_to(message, "Usage: `/penalty A 5` (Deducts 5 runs from Team A) or `/penalty @username 100` (Deducts 100 coins)", parse_mode='Markdown')
    
    target = parts[1].upper()
    try:
        amount = int(parts[2])
    except ValueError:
        return await bot.reply_to(message, "⚠️ Amount must be a valid number.")

    if target in ['A', 'B']:
        if match.current_innings == 1:
            if (target == "A" and match.batting_team == "A") or (target == "B" and match.batting_team == "B"):
                match.innings1_score -= amount
            else:
                match.innings2_score -= amount
        else:
            if (target == "A" and match.batting_team == "A") or (target == "B" and match.batting_team == "B"):
                match.innings2_score -= amount
            else:
                match.innings1_score -= amount
        return await bot.reply_to(message, f"🚨 <b>Penalty Applied!</b> {amount} runs deducted from Team {target}.", parse_mode='HTML')
    
    target_str = parts[1].replace('@', '')
    target_id = None
    if target_str.isdigit():
        target_id = int(target_str)
    else:
        import re
        u = await solo.db.user_map.find_one({"username": re.compile(f"^{target_str}$", re.I)})
        if u: 
            target_id = u["id"]
        
    if target_id:
        await solo.deduct_coins(target_id, amount)
        await bot.reply_to(message, f"🚨 <b>Penalty Applied!</b> {amount} coins deducted from player.", parse_mode='HTML')
    else:
        await bot.reply_to(message, f"{pe('❌')} User or Team not found.")

@bot.callback_query_handler(func=lambda call: call.data.startswith("team:cancel:"))
async def cb_team_cancel(call):
    chat_id = int(call.data.split(":")[2])
    match = team_matches.get(chat_id)
    
    if not match:
        try: await bot.delete_message(chat_id, call.message.message_id)
        except Exception: pass
        return 
        
    if call.from_user.id != match.host_id:
        try: await bot.answer_callback_query(call.id, "⛔ Only the Host can cancel the lobby during the joining phase!", show_alert=True)
        except Exception: pass
        return

    try: 
        await bot.answer_callback_query(call.id)
    except Exception: 
        pass
        
    ender_name = f"<a href='tg://user?id={call.from_user.id}'>{html.escape(call.from_user.first_name)}</a>"
    await end_team_match(chat_id, match, "cancelled", cancel_by=ender_name)

@bot.callback_query_handler(func=lambda call: call.data.startswith("team:join:"))
async def cb_team_join(call):
    parts = call.data.split(":")
    team_choice = parts[2]
    chat_id = int(parts[3])
    
    match = team_matches.get(chat_id)
    
    if not match: 
        try: await bot.answer_callback_query(call.id, "Lobby expired.", show_alert=True)
        except: pass
        return
    
    if team_choice == "A" and match.status != 'lobby_A': 
        try: await bot.answer_callback_query(call.id, f"⚠️ Join Team A is closed right now!", show_alert=True)
        except: pass
        return
        
    if team_choice == "B" and match.status != 'lobby_B': 
        try: await bot.answer_callback_query(call.id, f"⚠️ Join Team B is closed right now!", show_alert=True)
        except: pass
        return
        
    uid = call.from_user.id
    if get_player(match, uid): 
        try: await bot.answer_callback_query(call.id, f"You have already joined a team! Use /leave_game first.", show_alert=True)
        except: pass
        return
        
    if uid in match.player_history_cache:
        player = match.player_history_cache[uid]
        player.team = team_choice
    else:
        join_order = len(match.team_a) + len(match.team_b) + 1
        player = TeamPlayer(id=uid, username=call.from_user.username or "", first_name=call.from_user.first_name, team=team_choice, join_order=join_order)
        match.player_history_cache[uid] = player
    
    if team_choice == "A": 
        match.team_a.append(player)
    else: 
        match.team_b.append(player)

    try: 
        await bot.answer_callback_query(call.id, f"Joined Team {team_choice}!", show_alert=True)
    except Exception: 
        pass
        
    reset_match_timer(chat_id, match) 
    await update_team_lobby(chat_id, match, match.lobby_msg_id)

@bot.message_handler(commands=['create_teams'])
async def cmd_create_teams(message):
    solo.run_safe_track(message)
    if message.chat.type == 'private': 
        return
        
    chat_id = message.chat.id
    
    if is_any_game_active(chat_id):
        return await bot.reply_to(message, f"{pe('⚠️')} A Game (Team/Solo/Tour/Botplay) is already running in this group! Use /match_end or /cancel first.")
            
    match = TeamMatch(chat_id=chat_id, host_id=message.from_user.id, host_name=message.from_user.first_name)
    team_matches[chat_id] = match
    reset_match_timer(chat_id, match)
    match.joining_task = asyncio.create_task(start_joining_flow(chat_id))

@bot.message_handler(commands=['recreate_teams'])
async def cmd_recreate_teams(message):
    solo.run_safe_track(message)
    chat_id = message.chat.id
    match = team_matches.get(chat_id)
    
    if not match: 
        return await bot.reply_to(message, "⚠️ No active match found!")
        
    if message.from_user.id != match.host_id: 
        return await bot.reply_to(message, f"{pe('⛔')} Only the host can reopen joining.")
    
    if match.joining_task: 
        match.joining_task.cancel()
        
    reset_match_timer(chat_id, match)
    
    await bot.reply_to(message, f"{pe('🔄')} Team joining has been reopened for extra time!")
    match.joining_task = asyncio.create_task(start_joining_flow(chat_id))

@bot.message_handler(commands=['join_a', 'join_b', 'join_A', 'join_B'])
async def cmd_join_team_cmd(message):
    solo.run_safe_track(message)
    match = team_matches.get(message.chat.id)
    if not match: 
        return
        
    command = message.text.split('@')[0].lower() 
    team_choice = "A" if "_a" in command else "B" 
    
    if team_choice == "A" and match.status != 'lobby_A': 
        return await bot.reply_to(message, f"⚠️ Join Team A is closed right now!")
    if team_choice == "B" and match.status != 'lobby_B': 
        return await bot.reply_to(message, f"⚠️ Join Team B is closed right now!")
        
    uid = message.from_user.id
    if get_player(match, uid): 
        return await bot.reply_to(message, "⚠️ You are already in a team! Use /leave_game first.")
    
    reset_match_timer(message.chat.id, match)
    
    if uid in match.player_history_cache:
        player = match.player_history_cache[uid]
        player.team = team_choice
    else:
        player = TeamPlayer(id=uid, username=message.from_user.username or "", first_name=message.from_user.first_name, team=team_choice)
        match.player_history_cache[uid] = player
        
    if team_choice == "A": 
        match.team_a.append(player)
    else: 
        match.team_b.append(player)
    
    await bot.reply_to(message, f"{pe('✅')} <b>{html.escape(message.from_user.first_name)}</b> joined <b>Team {team_choice}</b>!", parse_mode='HTML')
    await update_team_lobby(message.chat.id, match, match.lobby_msg_id)

@bot.message_handler(commands=['add_a', 'add_b', 'add_A', 'add_B'])
async def cmd_force_add_player(message):
    solo.run_safe_track(message)
    match = team_matches.get(message.chat.id)
    if not match or match.status in ['finished', 'cancelled']: 
        return
        
    if message.from_user.id != match.host_id: 
        return await bot.reply_to(message, f"{pe('⛔')} Only the host can forcefully add players.")
    
    command = message.text.split()[0].split('@')[0].lower() 
    team_choice = "A" if "_a" in command else "B" 

    target_id = None
    target_username = ""
    target_first_name = ""

    if message.reply_to_message:
        target_user = message.reply_to_message.from_user
        if target_user.is_bot: 
            return await bot.reply_to(message, "⚠️ Bots cannot play the game.")
        target_id = target_user.id
        target_username = target_user.username or ""
        target_first_name = target_user.first_name
    else:
        parts = message.text.split()
        if len(parts) < 2:
            return await bot.reply_to(message, f"{pe('⚠️')} Reply to a user's message or provide username/ID to add them.")
            
        target_str = parts[1].replace('@', '')
        if target_str.isdigit():
            target_id = int(target_str)
            u = await solo.db.user_map.find_one({"id": target_id})
            if u:
                target_username = u.get("username", "")
                target_first_name = u.get("firstName", str(target_id))
            else:
                try:
                    chat_user = await bot.get_chat(target_id)
                    target_username = chat_user.username or ""
                    target_first_name = chat_user.first_name or f"User {target_id}"
                except Exception:
                    target_username = ""
                    target_first_name = f"User {target_id}"
        else:
            import re
            u = await solo.db.user_map.find_one({"username": re.compile(f"^{target_str}$", re.I)})
            if u:
                target_id = u["id"]
                target_username = u.get("username", target_str)
                target_first_name = u.get("firstName", target_str)
            else:
                return await bot.reply_to(message, f"{pe('❌')} User not found in database.")

    if not target_id:
        return await bot.reply_to(message, f"{pe('❌')} User not found.")

    if get_player(match, target_id): 
        return await bot.reply_to(message, f"{pe('⚠️')} User is already in a team.")
        
    reset_match_timer(message.chat.id, match)
    
    if target_id in match.player_history_cache:
        player = match.player_history_cache[target_id]
        player.team = team_choice
    else:
        player = TeamPlayer(id=target_id, username=target_username, first_name=target_first_name, team=team_choice)
        match.player_history_cache[target_id] = player
    
    if team_choice == "A": 
        match.team_a.append(player)
    else: 
        match.team_b.append(player)
    
    await bot.reply_to(message, f"{pe('✅')} <a href='tg://user?id={target_id}'><b>{html.escape(target_first_name)}</b></a> forcefully added to <b>Team {team_choice}</b> by Host!", parse_mode='HTML')
    if match.status in ['lobby_A', 'lobby_B', 'setup']: 
        await update_team_lobby(message.chat.id, match, match.lobby_msg_id)

@bot.message_handler(commands=['remove', 'leave_game'])
async def cmd_remove_player(message):
    solo.run_safe_track(message)
    match = team_matches.get(message.chat.id)
    if not match or match.status in ['finished', 'cancelled']: 
        return
    
    parts = message.text.split()
    command = parts[0].split('@')[0].lower()
    
    # 🔥 FIX: Agar koi bhi (Host ya Player) /leave_game type kare toh sidha nikal jaye
    if command == '/leave_game':
        if match.status not in ['lobby_A', 'lobby_B', 'setup']:
            return await bot.reply_to(message, "⚠️ You cannot leave the team after the match has started!")

        p = get_player(match, message.from_user.id)
        if p:
            if p.team == "A": 
                match.team_a.remove(p)
            else: 
                match.team_b.remove(p)
                
            await bot.reply_to(message, f"{pe('✅')} You left the team.")
            if match.status in ['lobby_A', 'lobby_B', 'setup']: 
                await update_team_lobby(message.chat.id, match, match.lobby_msg_id)
        else:
            await bot.reply_to(message, "⚠️ You are not in any team.")
        return
    
    # 🔥 BAAKI PURANA ORIGINAL LOGIC 🔥
    if message.from_user.id == match.host_id:
        target_id = None
        p_to_remove = None

        if message.reply_to_message:
            target_id = message.reply_to_message.from_user.id
            p_to_remove = get_player(match, target_id)
        elif len(parts) >= 3 and parts[1].upper() in ['A', 'B']:
            team_letter = parts[1].upper()
            try:
                num = int(parts[2]) - 1
                team_list = match.team_a if team_letter == 'A' else match.team_b
                if 0 <= num < len(team_list):
                    p_to_remove = team_list[num]
            except ValueError:
                pass
        elif len(parts) == 2:
            target_str = parts[1].replace('@', '')
            if target_str.isdigit():
                p_to_remove = get_player(match, int(target_str))
            else:
                for p in match.team_a + match.team_b:
                    if p.username and p.username.lower() == target_str.lower():
                        p_to_remove = p
                        break
        
        if p_to_remove:
            if p_to_remove.team == "A": 
                match.team_a.remove(p_to_remove)
            else: 
                match.team_b.remove(p_to_remove)
                
            await bot.reply_to(message, f"{pe('✅')} Player <b>{html.escape(p_to_remove.first_name)}</b> removed by Host.", parse_mode='HTML')
            if match.status in ['lobby_A', 'lobby_B', 'setup']: 
                await update_team_lobby(message.chat.id, match, match.lobby_msg_id)
                
            # 🔥 FIX 2: मिड-मैच रिमूवल लॉजिक (Mid-Match Removal Logic)
            if match.status == 'active':
                if match.striker and match.striker.id == p_to_remove.id:
                    match.striker = None
                if match.non_striker and match.non_striker.id == p_to_remove.id:
                    match.non_striker = None
                    
                batting_players = match.team_a if match.batting_team == "A" else match.team_b
                if p_to_remove.team == match.batting_team:
                    total_wickets_needed = max(1, len(batting_players) - 1)
                    current_wkts = match.innings1_wickets if match.current_innings == 1 else match.innings2_wickets
                    
                    # अगर विकेट गिरने के बाद रिमूव किया और आल-आउट हो गए, तो तुरंत इनिंग्स ब्रेक करो!
                    if current_wkts >= total_wickets_needed and not (match.striker and match.non_striker):
                        await bot.send_message(message.chat.id, f"🚨 <b>ALL OUT!</b>\nBatting team has no more players left due to player removal.", parse_mode='HTML')
                        if match.current_innings == 1:
                            asyncio.create_task(start_innings_break(message.chat.id, match))
                        else:
                            asyncio.create_task(end_team_match(message.chat.id, match, match.bowling_team))
                        return
                        
                # अगर विकेट खाली है लेकिन टीम आल-आउट नहीं हुई है, तो नए बैट्समैन के लिए प्रॉम्प्ट करो
                if p_to_remove.team == match.batting_team and not (match.striker and match.non_striker) and (match.current_ball != 0 or match.current_over != 0):
                    asyncio.create_task(continue_after_wicket(message.chat.id, match))
                    
        elif len(parts) > 1 and not message.reply_to_message:
            return await bot.reply_to(message, "Usage: `/remove a 4`, `/remove @username`, `/remove ID` or reply to a player.", parse_mode='Markdown')
    else:
        if match.status not in ['lobby_A', 'lobby_B', 'setup']:
            return await bot.reply_to(message, "⚠️ You cannot leave the team after the match has started! Only the Host can remove players now.")

        p = get_player(match, message.from_user.id)
        if p:
            if p.team == "A": 
                match.team_a.remove(p)
            else: 
                match.team_b.remove(p)
                
            await bot.reply_to(message, f"{pe('✅')} You left the team.")
            if match.status in ['lobby_A', 'lobby_B', 'setup']: 
                await update_team_lobby(message.chat.id, match, match.lobby_msg_id)

@bot.message_handler(commands=['members_list'])
async def cmd_members_list(message):
    solo.run_safe_track(message)
    match = team_matches.get(message.chat.id)
    if not match: 
        return await bot.reply_to(message, "No active team match.")
    
    now = datetime.now().timestamp()
    if message.from_user.id != match.host_id:
        if now - match.last_member_list_time < 180:
            rem = int(180 - (now - match.last_member_list_time))
            return await bot.reply_to(message, f"⏳ Please wait {rem}s before using this command again.")
            
    match.last_member_list_time = now
    
    bat_team_name = match.team_a_name if match.batting_team == 'A' else match.team_b_name
    bowl_team_name = match.team_b_name if match.batting_team == 'A' else match.team_a_name
    
    text = f"⚙️ Overs — {match.overs if match.overs else 'None'}   |   Innings — {match.current_innings}{'st' if match.current_innings==1 else 'nd'}\n"
    if match.status == 'active': 
        text += f"🏏 Batting — {bat_team_name}\n🎯 Bowling — {bowl_team_name}\n\n"
    else: 
        text += f"🏏 Batting — None\n🎯 Bowling — None\n\n"

    text += f"  🅰️ {match.team_a_name}\n"
    is_a_batting = match.batting_team == 'A'
    for i, p in enumerate(match.team_a):
        text += f"     {i+1}. {mention_user(p)}{get_player_status_str(p, is_a_batting, match)}\n"

    text += f"\n  🅱️ {match.team_b_name}\n"
    is_b_batting = match.batting_team == 'B'
    for i, p in enumerate(match.team_b):
        text += f"     {i+1}. {mention_user(p)}{get_player_status_str(p, is_b_batting, match)}\n"

    text += f"\n🎮 Game Host — {get_host_mention(match)}"
    
    rows = [
        [{"text": "🔄 Refresh", "callback_data": f"team_mem_ref:{message.chat.id}", "style": "primary"}]
    ]
    kbd = InlineKeyboardMarkup.de_json({"inline_keyboard": rows})
    
    msg = await bot.reply_to(message, text, parse_mode='HTML', reply_markup=kbd)
    try: 
        await bot.pin_chat_message(message.chat.id, msg.message_id, disable_notification=True)
    except Exception: 
        pass

@bot.callback_query_handler(func=lambda call: call.data.startswith("team_mem_ref:"))
async def cb_team_mem_ref(call):
    try: 
        await bot.answer_callback_query(call.id)
    except Exception: 
        pass
        
    chat_id = int(call.data.split(":")[1])
    match = team_matches.get(chat_id)
    
    if not match or match.status in ['finished', 'cancelled']: 
        try: 
            await bot.answer_callback_query(call.id, "Match has ended or expired.", show_alert=True)
            await bot.edit_message_text("⚠️ This match has ended. The member list is no longer available.", chat_id, call.message.message_id)
        except Exception: 
            pass
        return
    
    bat_team_name = match.team_a_name if match.batting_team == 'A' else match.team_b_name
    bowl_team_name = match.team_b_name if match.batting_team == 'A' else match.team_a_name
    
    text = f"⚙️ Overs — {match.overs if match.overs else 'None'}   |   Innings — {match.current_innings}{'st' if match.current_innings==1 else 'nd'}\n"
    if match.status == 'active': 
        text += f"🏏 Batting — {bat_team_name}\n🎯 Bowling — {bowl_team_name}\n\n"
    else: 
        text += f"🏏 Batting — None\n🎯 Bowling — None\n\n"

    text += f"  🅰️ {match.team_a_name}\n"
    is_a_batting = match.batting_team == 'A'
    for i, p in enumerate(match.team_a):
        text += f"     {i+1}. {mention_user(p)}{get_player_status_str(p, is_a_batting, match)}\n"

    text += f"\n  🅱️ {match.team_b_name}\n"
    is_b_batting = match.batting_team == 'B'
    for i, p in enumerate(match.team_b):
        text += f"     {i+1}. {mention_user(p)}{get_player_status_str(p, is_b_batting, match)}\n"

    text += f"\n🎮 Game Host — {get_host_mention(match)}"
    
    rows = [
        [{"text": "🔄 Refresh", "callback_data": f"team_mem_ref:{chat_id}", "style": "primary"}]
    ]
    kbd = InlineKeyboardMarkup.de_json({"inline_keyboard": rows})
    
    try:
        await bot.edit_message_text(text, chat_id, call.message.message_id, parse_mode='HTML', reply_markup=kbd)
        try: 
            await bot.answer_callback_query(call.id, "List Refreshed!", show_alert=True)
        except Exception: 
            pass
    except Exception: 
        try: 
            await bot.answer_callback_query(call.id, "List is up to date!", show_alert=True)
        except Exception: 
            pass

# ==========================================
# 7. CHANGE HOST (VOTING LOGIC)
# ==========================================
@bot.message_handler(commands=['team_host'])
async def team_host_cmd(message):
    solo.run_safe_track(message)
    match = team_matches.get(message.chat.id)
    if match: 
        await bot.reply_to(message, f"👑 Team Match Host: {get_host_mention(match)}", parse_mode='HTML')

@bot.message_handler(commands=['change_cap', 'changecap'])
async def cmd_change_cap(message):
    solo.run_safe_track(message)
    match = team_matches.get(message.chat.id)
    if not match: 
        return
    
    parts = message.text.split()
    target_id = None
    
    if message.reply_to_message:
        target_id = message.reply_to_message.from_user.id
    elif len(parts) >= 2:
        target_str = parts[1].replace('@', '')
        if target_str.isdigit():
            target_id = int(target_str)
        else:
            import re
            u = await solo.db.user_map.find_one({"username": re.compile(f"^{target_str}$", re.I)})
            if u: 
                target_id = u["id"]

    if not target_id:
        return await bot.reply_to(message, f"{pe('⚠️')} Reply to a teammate or use `/changecap @username`.", parse_mode='Markdown')

    p = get_player(match, target_id)
    if not p:
        return await bot.reply_to(message, f"{pe('⚠️')} User is not in any team.")
        
    target_team = p.team
    cap_id = match.captain_a if target_team == "A" else match.captain_b
    
    if message.from_user.id not in [match.host_id, cap_id]: 
        return await bot.reply_to(message, f"⛔ Only the Host or current Captain {target_team} can do this.")
    
    if target_team == "A": 
        match.captain_a = p.id
    else: 
        match.captain_b = p.id
        
    await bot.reply_to(message, f"👑 {mention_user(p)} is now the Captain of Team {target_team}!")

@bot.message_handler(commands=['change_host'])
async def cmd_change_host(message):
    solo.run_safe_track(message)
    match = team_matches.get(message.chat.id)
    if not match or match.status in ['finished', 'cancelled']: 
        return
    
    if message.from_user.id == match.host_id:
        if not message.reply_to_message: 
            return await bot.reply_to(message, f"{pe('⚠️')} Reply to a user's message to transfer Host.")
            
        new_host = message.reply_to_message.from_user
        match.host_id = new_host.id
        match.host_name = new_host.first_name
        reset_match_timer(message.chat.id, match)
        return await bot.reply_to(message, f"👑 Host transferred to {get_host_mention(match)}!", parse_mode='HTML')
        
    if match.host_vote_msg_id: 
        return await bot.reply_to(message, "⚠️ A host vote is already in progress!")
    
    match.host_votes_A = set()
    match.host_votes_B = set()
    
    rows = [
        [
            {"text": "Vote Team A (0/2)", "callback_data": f"hvote:A:{match.chat_id}", "style": "primary"},
            {"text": "Vote Team B (0/2)", "callback_data": f"hvote:B:{match.chat_id}", "style": "primary"}
        ],
        [
            {"text": "❌ Cancel (Host)", "callback_data": f"hvote:cancel:{match.chat_id}", "style": "danger"}
        ]
    ]
    kbd = InlineKeyboardMarkup.de_json({"inline_keyboard": rows})
    
    msg = await bot.send_message(message.chat.id, "🗳️ <b>Vote to Change Host!</b>\nNeed 2 votes from both teams to reset the host.", parse_mode='HTML', reply_markup=kbd)
    match.host_vote_msg_id = msg.message_id

@bot.callback_query_handler(func=lambda call: call.data.startswith("hvote:"))
async def cb_hvote(call):
    _, action, chat_id_str = call.data.split(":")
    chat_id = int(chat_id_str)
    match = team_matches.get(chat_id)
    
    if not match or not match.host_vote_msg_id: 
        try: await bot.answer_callback_query(call.id)
        except: pass
        return
    
    if action == "cancel":
        if call.from_user.id != match.host_id: 
            try: await bot.answer_callback_query(call.id, "Only Host can cancel voting!", show_alert=True)
            except: pass
            return
            
        match.host_vote_msg_id = None
        match.host_votes_A.clear()
        match.host_votes_B.clear()
        
        try: await bot.answer_callback_query(call.id)
        except: pass

        try: 
            await bot.edit_message_text("❌ Host voting cancelled by Host.", chat_id, call.message.message_id)
        except Exception: 
            pass
        return
        
    player = get_player(match, call.from_user.id)
    if not player or player.team != action: 
        try: await bot.answer_callback_query(call.id, f"You must be in Team {action} to vote here!", show_alert=True)
        except: pass
        return
        
    if action == "A": 
        match.host_votes_A.add(call.from_user.id)
    else: 
        match.host_votes_B.add(call.from_user.id)
        
    try: 
        await bot.answer_callback_query(call.id, "Vote counted!", show_alert=True)
    except Exception: 
        pass
    
    if len(match.host_votes_A) >= 2 and len(match.host_votes_B) >= 2:
        match.host_vote_msg_id = None
        try: 
            await bot.delete_message(chat_id, call.message.message_id)
        except Exception: 
            pass
        
        match.host_id = None
        match.host_name = "None"
        
        rows = [
            [{"text": "🙋‍♂️ I will be hosting!", "callback_data": f"team_claim_host:{chat_id}", "style": "success"}]
        ]
        kbd = InlineKeyboardMarkup.de_json({"inline_keyboard": rows})
        
        await bot.send_message(chat_id, f"✅ <b>Voting Successful!</b>\nHost has been reset. Who will be the new host?", parse_mode='HTML', reply_markup=kbd)
    else:
        rows = [
            [
                {"text": f"Vote Team A ({len(match.host_votes_A)}/2)", "callback_data": f"hvote:A:{chat_id}", "style": "primary"},
                {"text": f"Vote Team B ({len(match.host_votes_B)}/2)", "callback_data": f"hvote:B:{chat_id}", "style": "primary"}
            ],
            [
                {"text": "❌ Cancel (Host)", "callback_data": f"hvote:cancel:{chat_id}", "style": "danger"}
            ]
        ]
        kbd = InlineKeyboardMarkup.de_json({"inline_keyboard": rows})
        
        try: 
            await bot.edit_message_reply_markup(chat_id, call.message.message_id, reply_markup=kbd)
        except Exception: 
            pass

# ==========================================
# CHANGE OVERS (MID-MATCH VOTING LOGIC)
# ==========================================
@bot.message_handler(commands=['change_over', 'changeovers'])
async def cmd_change_over(message):
    solo.run_safe_track(message)
    match = team_matches.get(message.chat.id)
    if not match or match.status in ['finished', 'cancelled']: 
        return await bot.reply_to(message, "⚠️ No active team match found.")
        
    if message.from_user.id != match.host_id:
        return await bot.reply_to(message, f"{pe('⛔')} Only the Host can initiate an over change vote.")
        
    if getattr(match, 'over_vote_msg_id', None):
        return await bot.reply_to(message, "⚠️ An over change vote is already in progress!")
        
    match.over_votes_A = set()
    match.over_votes_B = set()
    
    rows = [
        [
            {"text": "Vote Team A (0/2)", "callback_data": f"covote:A:{match.chat_id}", "style": "primary"},
            {"text": "Vote Team B (0/2)", "callback_data": f"covote:B:{match.chat_id}", "style": "primary"}
        ],
        [
            {"text": "❌ Cancel Voting", "callback_data": f"covote:cancel:{match.chat_id}", "style": "danger"}
        ]
    ]
    kbd = InlineKeyboardMarkup.de_json({"inline_keyboard": rows})
    
    msg = await bot.send_message(message.chat.id, "🗳️ <b>Vote to Change Overs!</b>\nNeed 2 votes from both teams to change the match overs.\n⏳ <i>Voting expires in 90 seconds.</i>", parse_mode='HTML', reply_markup=kbd)
    match.over_vote_msg_id = msg.message_id
    
    # 90 Sec Auto-Dead Timer
    async def expire_vote(c_id, m_id):
        await asyncio.sleep(90)
        m = team_matches.get(c_id)
        if m and getattr(m, 'over_vote_msg_id', None) == m_id:
            m.over_vote_msg_id = None
            m.over_votes_A.clear()
            m.over_votes_B.clear()
            try:
                await bot.edit_message_text("⏳ Over change voting expired (90s).", c_id, m_id)
            except Exception: 
                pass
                
    asyncio.create_task(expire_vote(match.chat_id, msg.message_id))

@bot.callback_query_handler(func=lambda call: call.data.startswith("covote:"))
async def cb_covote(call):
    _, action, chat_id_str = call.data.split(":")
    chat_id = int(chat_id_str)
    match = team_matches.get(chat_id)
    
    if not match or not getattr(match, 'over_vote_msg_id', None):
        try: await bot.answer_callback_query(call.id, "Voting expired or invalid.", show_alert=True)
        except Exception: pass
        return
        
    if action == "cancel":
        if call.from_user.id != match.host_id:
            try: await bot.answer_callback_query(call.id, "Only Host can cancel voting!", show_alert=True)
            except Exception: pass
            return
        match.over_vote_msg_id = None
        try: await bot.edit_message_text("❌ Over change voting cancelled by Host.", chat_id, call.message.message_id)
        except Exception: pass
        return
        
    player = get_player(match, call.from_user.id)
    if not player or player.team != action:
        try: await bot.answer_callback_query(call.id, f"You must be in Team {action} to vote here!", show_alert=True)
        except Exception: pass
        return
        
    if action == "A":
        match.over_votes_A.add(call.from_user.id)
    else:
        match.over_votes_B.add(call.from_user.id)
        
    try: await bot.answer_callback_query(call.id, "Vote counted!")
    except Exception: pass
    
    # Voting Complete Check
    if len(match.over_votes_A) >= 2 and len(match.over_votes_B) >= 2:
        match.over_vote_msg_id = None
        try: await bot.delete_message(chat_id, call.message.message_id)
        except Exception: pass
        
        # OVERS BUTTONS DIKHAO
        rows = []
        for i in range(1, 21, 3):
            row = []
            for j in range(i, min(i+3, 21)): 
                row.append({"text": f"{j} OVERS", "callback_data": f"cmovers:{chat_id}:{j}", "style": "primary"})
            rows.append(row)
            
        kbd = InlineKeyboardMarkup.de_json({"inline_keyboard": rows})
        await bot.send_message(chat_id, "✅ <b>Voting Successful!</b>\nHost, please select the new number of overs:", parse_mode='HTML', reply_markup=kbd)
    else:
        rows = [
            [
                {"text": f"Vote Team A ({len(match.over_votes_A)}/2)", "callback_data": f"covote:A:{chat_id}", "style": "primary"},
                {"text": f"Vote Team B ({len(match.over_votes_B)}/2)", "callback_data": f"covote:B:{chat_id}", "style": "primary"}
            ],
            [
                {"text": "❌ Cancel Voting", "callback_data": f"covote:cancel:{chat_id}", "style": "danger"}
            ]
        ]
        kbd = InlineKeyboardMarkup.de_json({"inline_keyboard": rows})
        try: await bot.edit_message_reply_markup(chat_id, call.message.message_id, reply_markup=kbd)
        except Exception: pass

@bot.callback_query_handler(func=lambda call: call.data.startswith("cmovers:"))
async def cb_cmovers(call):
    _, chat_id_str, num_str = call.data.split(":")
    chat_id = int(chat_id_str)
    num = int(num_str)
    match = team_matches.get(chat_id)
    
    if not match or call.from_user.id != match.host_id:
        try: await bot.answer_callback_query(call.id, "Not authorized or match expired.", show_alert=True)
        except Exception: pass
        return
        
    match.overs = num
    try: await bot.delete_message(chat_id, call.message.message_id)
    except Exception: pass
    
    await bot.send_message(chat_id, f"✅ <b>Match Overs Updated!</b>\nThe match is now set to <b>{num} Overs</b>.", parse_mode='HTML')
    try: await bot.answer_callback_query(call.id, f"Overs changed to {num}!", show_alert=True)
    except Exception: pass

# ==========================================
# 8. SETUP: OVERS, CAPS, TOSS
# ==========================================
@bot.message_handler(commands=['set_overs'])
async def cmd_set_overs(message):
    solo.run_safe_track(message)
    match = team_matches.get(message.chat.id)
    if not match: 
        return
        
    if message.from_user.id != match.host_id: 
        return await bot.reply_to(message, f"{pe('⛔')} Only Host can set overs.")
        
    if match.status != 'setup': 
        return await bot.reply_to(message, f"{pe('⚠️')} You can only set overs during the Setup Phase (after joining closes).")
    
    reset_match_timer(message.chat.id, match)
    
    rows = []
    for i in range(1, 21, 3):
        row = []
        for j in range(i, min(i+3, 21)): 
            row.append({"text": f"{j} OVERS", "callback_data": f"tovers:{message.chat.id}:{j}", "style": "primary"})
        rows.append(row)
        
    kbd = InlineKeyboardMarkup.de_json({"inline_keyboard": rows})
    
    await bot.send_message(message.chat.id, "⚙️ <b>Select number of overs:</b>", parse_mode='HTML', reply_markup=kbd)

@bot.callback_query_handler(func=lambda call: call.data.startswith("tovers:"))
async def cb_tovers(call):
    _, chat_id_str, num_str = call.data.split(":")
    chat_id = int(chat_id_str)
    num = int(num_str)
    match = team_matches.get(chat_id)
    
    if not match or match.status != 'setup' or call.from_user.id != match.host_id: 
        try: await bot.answer_callback_query(call.id)
        except: pass
        return
    
    reset_match_timer(chat_id, match)
    match.overs = num
    match.status = 'caps'

    try: 
        await bot.answer_callback_query(call.id)
    except Exception: 
        pass
    
    try: 
        await bot.delete_message(chat_id, call.message.message_id)
    except Exception: 
        pass
        
    await bot.send_message(chat_id, f"{pe('✅')} <b>{num} Overs locked in!</b>", parse_mode='HTML')
    
    rows = [
        [{"text": "🛡️ I'M TEAM A CAPTAIN!", "callback_data": f"tcap:A:{chat_id}", "style": "primary"}],
        [{"text": "🛡️ I'M TEAM B CAPTAIN!", "callback_data": f"tcap:B:{chat_id}", "style": "danger"}]
    ]
    kbd = InlineKeyboardMarkup.de_json({"inline_keyboard": rows})
    
    msg = await bot.send_message(chat_id, f"👑 <b>Captain Selection</b>\n\n🅰️ <b>Team A</b> — captain not selected\n🅱️ <b>Team B</b> — captain not selected\n\n⚡ <i>Only team players can tap!</i>", parse_mode='HTML', reply_markup=kbd)
    match.caps_msg_id = msg.message_id

@bot.message_handler(commands=['choose_caps'])
async def cmd_choose_caps(message):
    solo.run_safe_track(message)
    match = team_matches.get(message.chat.id)
    if not match or match.status in ['active', 'finished', 'toss_ready', 'toss_coin', 'toss_choice']: 
        return
        
    if match.status == 'setup': 
        return await bot.reply_to(message, "⚠️ Please `/set_overs` first.", parse_mode='HTML')
        
    if message.from_user.id != match.host_id: 
        return await bot.reply_to(message, f"{pe('⛔')} Only Host can command this.")
    
    match.status = 'caps'
    
    rows = [
        [{"text": "🛡️ I'M TEAM A CAPTAIN!", "callback_data": f"tcap:A:{message.chat.id}", "style": "primary"}],
        [{"text": "🛡️ I'M TEAM B CAPTAIN!", "callback_data": f"tcap:B:{message.chat.id}", "style": "danger"}]
    ]
    kbd = InlineKeyboardMarkup.de_json({"inline_keyboard": rows})
    
    msg = await bot.send_message(message.chat.id, f"👑 <b>Captain Selection</b>\n\n🅰️ <b>Team A</b> — captain not selected\n🅱️ <b>Team B</b> — captain not selected\n\n⚡ <i>Only team players can tap!</i>", parse_mode='HTML', reply_markup=kbd)
    match.caps_msg_id = msg.message_id

@bot.callback_query_handler(func=lambda call: call.data.startswith("tcap:"))
async def cb_tcap(call):
    _, team_choice, chat_id = call.data.split(":")
    chat_id = int(chat_id)
    match = team_matches.get(chat_id)
    
    if not match or match.status != 'caps': 
        try: await bot.answer_callback_query(call.id)
        except: pass
        return
    
    player = get_player(match, call.from_user.id)
    if not player or player.team != team_choice:
        try: await bot.answer_callback_query(call.id, f"You are not in Team {team_choice}!", show_alert=True)
        except: pass
        return
        
    if team_choice == 'A':
        if match.captain_a: 
            try: await bot.answer_callback_query(call.id, "Captain A is already selected!", show_alert=True)
            except: pass
            return
        match.captain_a = player.id
    else:
        if match.captain_b: 
            try: await bot.answer_callback_query(call.id, "Captain B is already selected!", show_alert=True)
            except: pass
            return
        match.captain_b = player.id

    reset_match_timer(chat_id, match)

    try: 
        await bot.answer_callback_query(call.id, "Captaincy claimed!", show_alert=True)
    except Exception: 
        pass
    
    cap_a_name = mention_user(get_player(match, match.captain_a)) if match.captain_a else "captain not selected"
    cap_b_name = mention_user(get_player(match, match.captain_b)) if match.captain_b else "captain not selected"
    
    text = f"👑 <b>Captain Selection</b>\n\n🅰️ <b>Team A</b> — {cap_a_name}\n🅱️ <b>Team B</b> — {cap_b_name}\n\n⚡ <i>Only team players can tap!</i>"
    
    if match.captain_a and match.captain_b:
        match.status = 'toss_ready'
        try: 
            await bot.edit_message_text(text, chat_id, match.caps_msg_id, parse_mode='HTML')
        except Exception: 
            pass
        
        PENDING_TEAM_NAMES[match.captain_a] = chat_id
        PENDING_TEAM_NAMES[match.captain_b] = chat_id
        
        try:
            await bot.send_message(match.captain_a, "👑 You are the captain of Team A!\nSend me a custom name for your team (Max 15 chars). Just type it here:")
        except Exception: 
            pass
            
        try:
            await bot.send_message(match.captain_b, "👑 You are the captain of Team B!\nSend me a custom name for your team (Max 15 chars). Just type it here:")
        except Exception: 
            pass
        
        await bot.send_message(chat_id, "⚙️ Both Captains Selected! Starting the coin toss automatically...", parse_mode='HTML')
        await asyncio.sleep(1)
        await start_auto_toss(chat_id, match)
    else:
        rows = [
            [{"text": "🛡️ I'M TEAM A CAPTAIN!", "callback_data": f"tcap:A:{chat_id}", "style": "primary"}],
            [{"text": "🛡️ I'M TEAM B CAPTAIN!", "callback_data": f"tcap:B:{chat_id}", "style": "danger"}]
        ]
        kbd = InlineKeyboardMarkup.de_json({"inline_keyboard": rows})
        
        try: 
            await bot.edit_message_text(text, chat_id, match.caps_msg_id, parse_mode='HTML', reply_markup=kbd)
        except Exception: 
            pass

@bot.message_handler(commands=['toss'])
async def cmd_toss(message):
    solo.run_safe_track(message)
    match = team_matches.get(message.chat.id)
    
    if not match: 
        return
        
    if match.status in ['active', 'finished']: 
        return
        
    if match.status == 'setup': 
        return await bot.reply_to(message, "⚠️ Please `/set_overs` and select captains first.", parse_mode='HTML')
        
    if match.status == 'caps': 
        return await bot.reply_to(message, "⚠️ Both captains must be selected first!")
        
    if message.from_user.id != match.host_id: 
        return await bot.reply_to(message, "⛔ Only the host can run the toss.")
        
    await start_auto_toss(message.chat.id, match)

@bot.callback_query_handler(func=lambda call: call.data.startswith("coin:"))
async def cb_coin(call):
    _, call_choice, chat_id_str = call.data.split(":")
    chat_id = int(chat_id_str)
    match = team_matches.get(chat_id)
    
    if not match or match.status != 'toss_coin': 
        try: await bot.answer_callback_query(call.id)
        except: pass
        return
    
    if call.from_user.id != match.captain_a: 
        try: await bot.answer_callback_query(call.id, "Only Team A Captain can call the toss!", show_alert=True)
        except: pass
        return
        
    result = secrets.choice(["heads", "tails"])
    winner_team = "A" if result == call_choice else "B"
    match.toss_winner = winner_team
    match.status = 'toss_choice'

    try: 
        await bot.answer_callback_query(call.id, "Toss processed!", show_alert=True)
    except Exception: 
        pass
    
    winner_name = match.team_a_name if winner_team == "A" else match.team_b_name
    winner_cap = match.captain_a if winner_team == "A" else match.captain_b
    winner_p = get_player(match, winner_cap)
    mention_str = mention_user(winner_p) if winner_p else get_host_mention(match)
    
    rows = [
        [
            {"text": "🏏 Bat", "callback_data": f"tdcd:bat:{winner_team}:{chat_id}", "style": "success"},
            {"text": "🎯 Field", "callback_data": f"tdcd:field:{winner_team}:{chat_id}", "style": "danger"}
        ]
    ]
    kbd = InlineKeyboardMarkup.de_json({"inline_keyboard": rows})
    
    text = f"🪙 Coin shows <b>{result.upper()}</b>!\n\n🎉 <b>{html.escape(winner_name)} won the toss!</b>\n\n{mention_str}, choose Bat or Field:"
    
    try: 
        await bot.edit_message_caption(caption=text, chat_id=chat_id, message_id=call.message.message_id, parse_mode='HTML', reply_markup=kbd)
    except Exception:
        try: 
            await bot.edit_message_text(text=text, chat_id=chat_id, message_id=call.message.message_id, parse_mode='HTML', reply_markup=kbd)
        except Exception: 
            pass

@bot.callback_query_handler(func=lambda call: call.data.startswith("tdcd:"))
async def cb_toss_decision(call):
    parts = call.data.split(":")
    choice, winner, chat_id = parts[1], parts[2], int(parts[3])
    match = team_matches.get(chat_id)
    
    if not match or match.status != 'toss_choice': 
        try: await bot.answer_callback_query(call.id)
        except: pass
        return
    
    cap = match.captain_a if winner == "A" else match.captain_b
    if call.from_user.id != cap and call.from_user.id != match.host_id:
        try: await bot.answer_callback_query(call.id, "Only the winning captain or host can choose!", show_alert=True)
        except: pass
        return
    
    reset_match_timer(chat_id, match)
    match.status = 'spam_free'
    if choice == "bat": 
        match.batting_team, match.bowling_team = winner, ("B" if winner == "A" else "A")
    else: 
        match.bowling_team, match.batting_team = winner, ("B" if winner == "A" else "A")

    try: 
        await bot.answer_callback_query(call.id, "Decision Locked!", show_alert=True)
    except Exception: 
        pass
        
    try: 
        await bot.delete_message(chat_id, call.message.message_id)
    except Exception: 
        pass
        
    bat_name = match.team_a_name if match.batting_team == "A" else match.team_b_name
    
    await bot.send_message(chat_id, f"🏏 <b>{html.escape(bat_name)}</b> elected to <b>{choice.upper()}</b>.\n\n🛡️ <b>SPAM FREE MODE</b>\nHost {get_host_mention(match)}, you have 60 seconds to activate Spam Free mode by typing <code>/spam_free</code>.\n\nIf not activated, it will default to OFF.", parse_mode='HTML')
    
    async def spam_free_timeout():
        try:
            await asyncio.sleep(60)
            if match.status == 'spam_free':
                match.spam_free_active = False
                await start_match_active(chat_id, match, auto_started=True)
        except asyncio.CancelledError: 
            pass
            
    match.spam_timer_task = asyncio.create_task(spam_free_timeout())

@bot.message_handler(commands=['spam_free'])
async def cmd_spam_free(message):
    solo.run_safe_track(message)
    match = team_matches.get(message.chat.id)
    
    if not match or match.status != 'spam_free': 
        return
        
    if message.from_user.id != match.host_id: 
        return await bot.reply_to(message, f"{pe('⛔')} Only the host can activate this.")
    
    reset_match_timer(message.chat.id, match)
    
    if match.spam_timer_task: 
        match.spam_timer_task.cancel()
        
    match.spam_free_active = True
    await bot.reply_to(message, "✅ <b>Spam Free mode is activated.</b>", parse_mode='HTML')
    await start_match_active(message.chat.id, match, auto_started=False)

async def start_match_active(chat_id: int, match: TeamMatch, auto_started=False):
    reset_match_timer(chat_id, match)
    
    if auto_started: 
        try:
            await bot.send_message(chat_id, f"⏳ 60s passed. Spam Free Mode is <b>OFF</b>.", parse_mode='HTML')
        except Exception:
            pass
            
    match.status = 'active'
    bat_name = match.team_a_name if match.batting_team == "A" else match.team_b_name
    bowl_name = match.team_a_name if match.bowling_team == "A" else match.team_b_name
    
    await bot.send_message(chat_id, f"🏏 <b>Match Underway!</b>\n\nHost: {get_host_mention(match)} | Overs: <b>{match.overs}</b>\n\n<b>{html.escape(bat_name)}</b> — Batting\n<b>{html.escape(bowl_name)}</b> — Bowling\n\n👉 <b>Batting Captain</b> ({get_batting_cap_mention(match)}): use <code>/batting &lt;N&gt;</code> to choose openers.", parse_mode='HTML')

# ==========================================
# 9. BATTING / BOWLING SELECTION (STRICT MODE)
# ==========================================
@bot.message_handler(commands=['batting'])
async def cmd_batting(message):
    solo.run_safe_track(message)
    match = team_matches.get(message.chat.id)
    if not match or match.status != 'active': 
        return
    
    cap = match.captain_a if match.batting_team == "A" else match.captain_b
    if message.from_user.id != cap and message.from_user.id != match.host_id:
        return await bot.reply_to(message, f"{pe('⛔')} Only batting captain or host can choose batters.")
        
    if match.striker and not match.striker.is_out and match.non_striker and not match.non_striker.is_out:
        return await bot.reply_to(message, "⚠️ Batsmen are already at the strike!")
    
    batting_players = match.team_a if match.batting_team == "A" else match.team_b
    parts = message.text.split()
    
    if len(parts) < 2 or not parts[1].isdigit():
        p_list = "\n".join([f"{i+1}. {display_name(p)}{get_player_status_str(p, True, match)}" for i, p in enumerate(batting_players)])
        return await bot.reply_to(message, f"Select batter:\n\n{p_list}\n\nUsage: <code>/batting &lt;num&gt;</code>", parse_mode='HTML')
    
    num = int(parts[1]) - 1
    if num < 0 or num >= len(batting_players): 
        return await bot.reply_to(message, "Invalid player number.")
    
    reset_match_timer(message.chat.id, match)
    player = batting_players[num]
    
    if player.is_out or player.is_retired: 
        return await bot.reply_to(message, "That player is already out/retired.")
        
    if player.id in [getattr(match.striker, 'id', -1), getattr(match.non_striker, 'id', -1)]:
        return await bot.reply_to(message, "That player is already on the pitch!")
    
    if match.afk_timer_task: 
        match.afk_timer_task.cancel()
    
    # === Ekdam Clean Logic (No Duplicates) ===
    if not match.striker:
        match.striker = player
        if not match.non_striker:
            await bot.reply_to(message, f"{pe('✅')} <b>Striker:</b> {mention_user(player)}\n\n{get_batting_cap_mention(match)} — now send the Non-Striker number using <code>/batting &lt;N&gt;</code>", parse_mode='HTML')
        else:
            await send_team_media(message.chat.id, 'start.mp4', f"{pe('✅')} {mention_user(player)} is the new batter!")
            
            if match.current_ball >= 6:
                await advance_team_ball(message.chat.id, match)
            elif match.pending_delivery is None and match.current_bowler: 
                await prompt_team_bowler(message.chat.id, match)
            elif match.current_bowler is None:
                await bot.send_message(message.chat.id, f"👉 <b>Bowling Captain</b> ({get_bowling_cap_mention(match)}): use `/bowling <N>` to choose the next bowler.", parse_mode='HTML')

    elif not match.non_striker:
        match.non_striker = player
        await bot.reply_to(message, f"{pe('✅')} <b>Non-Striker:</b> {mention_user(player)}", parse_mode='HTML')
        
        # Check for innings start
        is_innings_start = (match.current_over == 0 and match.current_ball == 0 and 
                           (match.innings1_wickets == 0 if match.current_innings == 1 else match.innings2_wickets == 0))
        
        if is_innings_start:
            await send_team_media(message.chat.id, 'bat_start.mp4', f"🏏 The openers - {mention_user(match.striker)} and {mention_user(match.non_striker)} are walking in!\n\n👉 <b>Bowling Captain</b> ({get_bowling_cap_mention(match)}) — now select the bowler using <code>/bowling &lt;N&gt;</code>")
        else:
            await send_team_media(message.chat.id, 'start.mp4', f"{pe('✅')} {mention_user(player)} is the new batter!")
            
            if match.current_ball >= 6:
                await advance_team_ball(message.chat.id, match)
            elif match.pending_delivery is None and match.current_bowler: 
                await prompt_team_bowler(message.chat.id, match)
            elif match.current_bowler is None:
                await bot.send_message(message.chat.id, f"👉 <b>Bowling Captain</b> ({get_bowling_cap_mention(match)}): use `/bowling <N>` to choose the next bowler.", parse_mode='HTML')

    else:
        match.striker = player
        await send_team_media(message.chat.id, 'start.mp4', f"{pe('✅')} {mention_user(player)} is the new batter!")
        
        if match.current_ball >= 6:
            await advance_team_ball(message.chat.id, match)
        elif match.pending_delivery is None and match.current_bowler: 
            await prompt_team_bowler(message.chat.id, match)
        elif match.current_bowler is None:
            await bot.send_message(message.chat.id, f"👉 <b>Bowling Captain</b> ({get_bowling_cap_mention(match)}): use `/bowling <N>` to choose the next bowler.", parse_mode='HTML')

@bot.message_handler(commands=['bowling'])
async def cmd_bowling(message):
    solo.run_safe_track(message)
    match = team_matches.get(message.chat.id)
    if not match or match.status != 'active': 
        return
    
    cap = match.captain_a if match.bowling_team == "A" else match.captain_b
    if message.from_user.id != cap and message.from_user.id != match.host_id:
        return await bot.reply_to(message, f"{pe('⛔')} Only bowling captain or host can choose bowlers.")

    if not match.striker or not match.non_striker:
        return await bot.reply_to(message, f"⚠️ <b>The batsman hasn't arrived yet!</b>\nPlease ask <b>{get_batting_cap_mention(match)}</b> to send the batsman first using <code>/batting &lt;N&gt;</code>.", parse_mode='HTML')
        
    if match.current_bowler:
        return await bot.reply_to(message, "⚠️ A bowler is already bowling this over!")
    
    bowling_players = match.team_a if match.bowling_team == "A" else match.team_b
    parts = message.text.split()
    
    if len(parts) < 2 or not parts[1].isdigit():
        p_list = "\n".join([f"{i+1}. {display_name(p)}{get_player_status_str(p, False, match)}" for i, p in enumerate(bowling_players)])
        return await bot.reply_to(message, f"Select bowler:\n\n{p_list}\n\nUsage: <code>/bowling &lt;num&gt;</code>", parse_mode='HTML')
    
    num = int(parts[1]) - 1
    if num < 0 or num >= len(bowling_players): 
        return await bot.reply_to(message, "Invalid player number.")
        
    player = bowling_players[num]
    
    if match.striker and match.striker.id == player.id: 
        return await bot.reply_to(message, "Current batter cannot bowl!")
    
    reset_match_timer(message.chat.id, match)
    if match.afk_timer_task: 
        match.afk_timer_task.cancel()
        
    match.current_bowler = player
    
    is_innings_start = (match.current_over == 0 and match.current_ball == 0)
    if is_innings_start:
        await send_team_media(message.chat.id, 'bowl_start.mp4', f"🎯 {mention_user(player)} has taken the ball to bowl!")
    else:
        await bot.send_message(message.chat.id, f"🎯 {mention_user(player)} has taken the ball to bowl!", parse_mode='HTML')
        
    if match.striker and match.non_striker: 
        await prompt_team_bowler(message.chat.id, match)

# ==========================================
# 10. BOWLING DELIVERY & AFK LOGIC (DM FIX)
# ==========================================
async def prompt_team_bowler(chat_id: int, match: TeamMatch):
    if not match.striker or not match.non_striker or not match.current_bowler: 
        return
        
    bowler, batter = match.current_bowler, match.striker
    
    rows = [
        [
            {"text": "1", "callback_data": f"tbowl:{chat_id}:1", "style": "primary"}, 
            {"text": "2", "callback_data": f"tbowl:{chat_id}:2", "style": "primary"}, 
            {"text": "3", "callback_data": f"tbowl:{chat_id}:3", "style": "primary"}
        ],
        [
            {"text": "4", "callback_data": f"tbowl:{chat_id}:4", "style": "primary"}, 
            {"text": "5", "callback_data": f"tbowl:{chat_id}:5", "style": "primary"}, 
            {"text": "6", "callback_data": f"tbowl:{chat_id}:6", "style": "primary"}
        ]
    ]
    kbd = InlineKeyboardMarkup.de_json({"inline_keyboard": rows})
    
    dm_sent = False
    try: 
        msg = await bot.send_message(bowler.id, f"🎯 <b>You're bowling!</b>\n\n👤 Facing Batter: <b>{html.escape(batter.first_name)}</b>\n🎯 Over {match.current_over + 1}, Ball {match.current_ball + 1}/6\n\nChoose your delivery (or type 1-6):", parse_mode='HTML', reply_markup=kbd)
        match.bowler_dm_msg_id = msg.message_id
        dm_sent = True
    except Exception: 
        pass

    bot_info = await bot.get_me()
    bot_dm_url = f"https://t.me/{bot_info.username}"
    
    if dm_sent:
        btn_rows = [
            [{"text": "🎯 DELIVER BOWL", "url": bot_dm_url, "style": "success"}]
        ]
        btn_kbd = InlineKeyboardMarkup.de_json({"inline_keyboard": btn_rows})
        # 🔥 FIX: Wapas purana video aur text laga diya!
        await send_team_media(chat_id, 'ball.mp4', f"🎯 {mention_user(bowler)} is ready to bowl to {mention_user(batter)}!\n🎯 <b>Over {match.current_over + 1}, Ball {match.current_ball + 1}/6</b>\n\nBowler, check your secret DM panel 👇", reply_markup=btn_kbd)
    else:
        btn_rows = [
            [{"text": "🚀 Start Bot to Bowl", "url": f"{bot_dm_url}?start=bowl_{chat_id}", "style": "primary"}]
        ]
        btn_kbd = InlineKeyboardMarkup.de_json({"inline_keyboard": btn_rows})
        await bot.send_message(chat_id, f"⚠️ {mention_user(bowler)}, I cannot send you the bowling panel!\n\nPlease click the button below to start me in DM first, then you will receive the panel.", parse_mode='HTML', reply_markup=btn_kbd)

    start_team_afk_timer(chat_id, match, "bowler")

async def send_team_bowling_dm(user_id: int, chat_id: int, batter_name: str):
    match = team_matches.get(chat_id)
    if not match or match.status != 'active': 
        return False
        
    rows = [
        [
            {"text": "1", "callback_data": f"tbowl:{chat_id}:1", "style": "primary"}, 
            {"text": "2", "callback_data": f"tbowl:{chat_id}:2", "style": "primary"}, 
            {"text": "3", "callback_data": f"tbowl:{chat_id}:3", "style": "primary"}
        ],
        [
            {"text": "4", "callback_data": f"tbowl:{chat_id}:4", "style": "primary"}, 
            {"text": "5", "callback_data": f"tbowl:{chat_id}:5", "style": "primary"}, 
            {"text": "6", "callback_data": f"tbowl:{chat_id}:6", "style": "primary"}
        ]
    ]
    kbd = InlineKeyboardMarkup.de_json({"inline_keyboard": rows})
    
    try:
        msg = await bot.send_message(user_id, f"🎯 <b>You're bowling!</b>\n\n👤 Facing Batter: <b>{html.escape(batter_name)}</b>\n🎯 Over {match.current_over + 1}, Ball {match.current_ball + 1}/6\n\nChoose your delivery (or type 1-6):", parse_mode='HTML', reply_markup=kbd)
        match.bowler_dm_msg_id = msg.message_id
        return True
    except Exception:
        return False

# 🔥 NEW FIX: Type karke bowling karne ka filter (Sirf Private DM ke liye)
def is_team_bowler_typing(m):
    if m.chat.type != 'private': 
        return False
    if not m.text or not m.text.strip().isdigit(): 
        return False
    try:
        val = int(m.text.strip())
        if val < 1 or val > 6: 
            return False
    except: 
        return False
        
    for cid, match in team_matches.items():
        if match.status == 'active' and getattr(match, 'current_bowler', None) and match.current_bowler.id == m.from_user.id:
            return True
    return False

@bot.message_handler(func=is_team_bowler_typing)
async def handle_team_bowl_text(message):
    try: 
        solo.run_safe_track(message)
    except: 
        pass
    
    num = int(message.text.strip())
    active_match = None
    
    for cid, m in team_matches.items():
        if m.status == 'active' and getattr(m, 'current_bowler', None) and m.current_bowler.id == message.from_user.id:
            active_match = m
            break
            
    if not active_match:
        return
        
    match = active_match
    chat_id = match.chat_id
    delivery = num
    
    if match.pending_delivery is not None:
        if hasattr(match, 'bowler_dm_msg_id') and match.bowler_dm_msg_id:
            try: 
                await bot.edit_message_text("⚠️ Delivery already locked!", message.chat.id, match.bowler_dm_msg_id)
            except Exception: 
                pass
        return
        
    reset_match_timer(chat_id, match)
    
    # DM button ko dead karne ke liye naya keyboard
    c_id = str(chat_id).replace("-100", "")
    group_url = f"https://t.me/c/{c_id}/999999999"
    b_rows = [[{"text": "🔙 Back to Group", "url": group_url, "style": "success"}]]
    b_kbd = InlineKeyboardMarkup.de_json({"inline_keyboard": b_rows})
    
    if match.spam_free_active:
        hist = match.bowler_history.get(message.from_user.id, [])
        if len(hist) >= 2 and hist[-1] == delivery and hist[-2] == delivery:
            match.bowler_history[message.from_user.id] = hist + [-1]
            if match.current_innings == 1: 
                match.innings1_score += 1
            else: 
                match.innings2_score += 1
                
            if match.afk_timer_task: 
                match.afk_timer_task.cancel()
            
            rows = [
                [
                    {"text": "1", "callback_data": f"tbowl:{chat_id}:1", "style": "primary"}, 
                    {"text": "2", "callback_data": f"tbowl:{chat_id}:2", "style": "primary"}, 
                    {"text": "3", "callback_data": f"tbowl:{chat_id}:3", "style": "primary"}
                ],
                [
                    {"text": "4", "callback_data": f"tbowl:{chat_id}:4", "style": "primary"}, 
                    {"text": "5", "callback_data": f"tbowl:{chat_id}:5", "style": "primary"}, 
                    {"text": "6", "callback_data": f"tbowl:{chat_id}:6", "style": "primary"}
                ]
            ]
            kbd = InlineKeyboardMarkup.de_json({"inline_keyboard": rows})
            
            try: 
                if hasattr(match, 'bowler_dm_msg_id') and match.bowler_dm_msg_id:
                    await bot.edit_message_text("🚨 <b>That was a WIDE!</b>\nYou cannot bowl the same delivery 3 times in a row.\n\nChoose a different delivery:", message.chat.id, match.bowler_dm_msg_id, parse_mode='HTML', reply_markup=kbd)
            except Exception: 
                pass
            
            await send_team_media(chat_id, 'wide.mp4', f"🚨 <b>WIDE BALL!</b>\nBatting team gets 1 run free!\n(Spam Free Mode Active)")
            start_team_afk_timer(chat_id, match, "bowler")
            return
        else:
            match.bowler_history[message.from_user.id] = hist + [delivery]
            
    match.pending_delivery = delivery
    if match.afk_timer_task: 
        match.afk_timer_task.cancel()
        
    try: 
        if hasattr(match, 'bowler_dm_msg_id') and match.bowler_dm_msg_id:
            await bot.edit_message_text(f"🔒 <b>Delivery locked: {delivery}</b>\nHead back to the group.", message.chat.id, match.bowler_dm_msg_id, parse_mode='HTML', reply_markup=b_kbd)
    except Exception: 
        pass
        
    batter = match.striker
    free_txt = "🛡️ <b>NO BALL (Free Hit) Active!</b>\n\n" if match.free_hit else ""
    text = f"⚡ {mention_user(batter)} — your turn!\n_Bowler has locked in..._\n\n{free_txt}Type your shot (0–6) here in the group. 👇"
    
    await send_team_media(chat_id, 'bat.mp4', text)
    start_team_afk_timer(chat_id, match, "batter")

# 🔥 YEH HAI MAGIC TRICK JAB SOLO.PY CHORI KARE 🔥
# Yeh line is handler ko top priority par push kar degi taaki solo.py ise intercept na kar sake!
if len(bot.message_handlers) > 0:
    bot.message_handlers.insert(0, bot.message_handlers.pop())

@bot.callback_query_handler(func=lambda call: call.data.startswith("tbowl:"))
async def cb_team_bowl_pick(call):
    _, chat_id_str, num_str = call.data.split(":")
    chat_id = int(chat_id_str)
    delivery = int(num_str)
    
    match = team_matches.get(chat_id)
    
    if not match or match.status != 'active' or not match.current_bowler or match.current_bowler.id != call.from_user.id: 
        try: 
            await bot.answer_callback_query(call.id, "This keyboard is now expired.", show_alert=True)
            await bot.edit_message_text("⚠️ This keyboard is now expired.", call.message.chat.id, call.message.message_id)
        except Exception: 
            pass
        return
        
    if match.pending_delivery is not None: 
        try: 
            await bot.answer_callback_query(call.id, "This keyboard is now expired.", show_alert=True)
            await bot.edit_message_text("⚠️ This keyboard is now expired.", call.message.chat.id, call.message.message_id)
        except Exception: 
            pass
        return

    reset_match_timer(chat_id, match)

    if match.spam_free_active:
        hist = match.bowler_history.get(call.from_user.id, [])
        if len(hist) >= 2 and hist[-1] == delivery and hist[-2] == delivery:
            match.bowler_history[call.from_user.id] = hist + [-1]
            if match.current_innings == 1: 
                match.innings1_score += 1
            else: 
                match.innings2_score += 1
                
            if match.afk_timer_task: 
                match.afk_timer_task.cancel()
            
            rows = [
                [
                    {"text": "1", "callback_data": f"tbowl:{chat_id}:1", "style": "primary"}, 
                    {"text": "2", "callback_data": f"tbowl:{chat_id}:2", "style": "primary"}, 
                    {"text": "3", "callback_data": f"tbowl:{chat_id}:3", "style": "primary"}
                ],
                [
                    {"text": "4", "callback_data": f"tbowl:{chat_id}:4", "style": "primary"}, 
                    {"text": "5", "callback_data": f"tbowl:{chat_id}:5", "style": "primary"}, 
                    {"text": "6", "callback_data": f"tbowl:{chat_id}:6", "style": "primary"}
                ]
            ]
            kbd = InlineKeyboardMarkup.de_json({"inline_keyboard": rows})
            
            try: 
                await bot.edit_message_text("🚨 <b>That was a WIDE!</b>\nYou cannot bowl the same delivery 3 times in a row.\n\nChoose a different delivery:", chat_id=call.message.chat.id, message_id=call.message.message_id, parse_mode='HTML', reply_markup=kbd)
            except Exception: 
                pass
            
            await send_team_media(chat_id, 'wide.mp4', f"🚨 <b>WIDE BALL!</b>\nBatting team gets 1 run free!\n(Spam Free Mode Active)")
            start_team_afk_timer(chat_id, match, "bowler")
            try: 
                await bot.answer_callback_query(call.id, "WIDE! Choose another.", show_alert=True)
            except Exception: 
                pass
            return
        else:
            match.bowler_history[call.from_user.id] = hist + [delivery]

    match.pending_delivery = delivery
    if match.afk_timer_task: 
        match.afk_timer_task.cancel()
        
    c_id = str(chat_id).replace("-100", "")
    group_url = f"https://t.me/c/{c_id}/999999999"
    
    b_rows = [
        [{"text": "🔙 Back to Group", "url": group_url, "style": "success"}]
    ]
    b_kbd = InlineKeyboardMarkup.de_json({"inline_keyboard": b_rows})
    
    try: 
        await bot.edit_message_text(f"🔒 <b>Delivery locked: {delivery}</b>\nHead back to the group.", call.message.chat.id, call.message.message_id, parse_mode='HTML', reply_markup=b_kbd)
    except Exception: 
        pass
        
    try: 
        await bot.answer_callback_query(call.id, "Locked!", show_alert=True)
    except Exception: 
        pass
    
    batter = match.striker
    free_txt = "🛡️ <b>NO BALL (Free Hit) Active!</b>\n\n" if match.free_hit else ""
    text = f"⚡ {mention_user(batter)} — your turn!\n_Bowler has locked in..._\n\n{free_txt}Type your shot (0–6) here in the group. 👇"
    
    await send_team_media(chat_id, 'bat.mp4', text)
    start_team_afk_timer(chat_id, match, "batter")

# ==========================================
# 11. BATTING SHOT & OUT LOGIC
# ==========================================
@bot.message_handler(func=lambda m: m.chat.type != 'private' and m.text and m.text.strip().isdigit() and m.chat.id in team_matches and team_matches[m.chat.id].status == 'active' and team_matches[m.chat.id].striker and team_matches[m.chat.id].striker.id == m.from_user.id)
async def handle_team_shot(message):
    match = team_matches.get(message.chat.id)
    if getattr(match, 'is_processing_shot', False): 
        return 
        
    if not match or match.status != 'active' or match.pending_delivery is None: 
        return
        
    if not match.striker or match.striker.id != message.from_user.id: 
        return
    
    try: 
        shot = int(message.text.strip())
        if shot < 0 or shot > 6: 
            raise ValueError
    except ValueError: 
        await bot.reply_to(message, f"⚠️ <b>It's your turn, {mention_user(match.striker)}!</b>\nPlease send a valid shot number (0 to 6) to bat.", parse_mode='HTML')
        return
    
    # 🔥 HAT-TRICK BALL RULE: NO ZERO ALLOWED 🔥
    if shot == 0 and getattr(match, 'current_bowler', None) and match.current_bowler.consecutive_wickets >= 2:
        return await bot.reply_to(message, f"🚫 <b>HAT-TRICK BALL!</b>\n{pe('⚠️')} You cannot defend (0) on a hat-trick delivery!\n👉 Please play a shot between <b>1 and 6</b>.", parse_mode='HTML')

    match.is_processing_shot = True
    reset_match_timer(message.chat.id, match)
    try:
        thumb = secrets.choice(solo.THUMBS_UP_EMOJIS)
        await bot.send_message(message.chat.id, thumb, reply_to_message_id=message.message_id, parse_mode='HTML')
    except Exception: 
        pass
    
    try:
        delivery = match.pending_delivery
        match.pending_delivery = None
        if match.afk_timer_task: 
            match.afk_timer_task.cancel()
            
        batter = match.striker
        bowler = match.current_bowler
        batter.balls_faced += 1
        bowler.balls_bowled += 1
        
        batter.consecutive_afk = 0
        bowler.consecutive_afk = 0
        
        chat_id = message.chat.id
        out = (shot == delivery)
        
        if out:
            if match.free_hit:
                match.free_hit = False
                runs = 0
                match.current_over_history.append(f"<b>0</b>")
                out_vid = random_out_file()
                await send_team_media(chat_id, out_vid, f"🚨 <b>WICKET! (OUT)</b>... Wait! It's a <b>NO BALL (Free Hit)</b>!\n\n🛡️ {mention_user(batter)} is <b>SAFE!</b> (0 Runs scored)")
                
                if match.current_innings == 1: 
                    match.innings1_score += runs
                else: 
                    match.innings2_score += runs
                    
                match.current_ball += 1
                return await advance_team_ball(chat_id, match)
                
            batter.is_out = True
            bowler.wickets += 1
            bowler.consecutive_wickets += 1
            
            if match.current_innings == 1: 
                match.innings1_wickets += 1
            else: 
                match.innings2_wickets += 1
                
            match.current_over_wickets_tracker += 1   # <--- यहाँ भी ये लाइन आएगी!
            
            match.partnership_runs = 0
            match.partnership_balls = 0
            match.current_over_history.append("W")
            match.current_ball += 1
            
            comm_txt = ""
            if match.commentary_enabled:
                comm_txt = f"\n🎙️ <b>OUT!</b> <i>Bowler ne kya shikar kiya hai!</i>"
                
            if bowler.consecutive_wickets >= 3:
                bowler.hat_trick_count += 1
                await send_team_media(chat_id, 'hat.mp4', f"🔥 <b>HAT-TRICK!</b> {mention_user(bowler)} gets a hat-trick!{comm_txt}")
            else:
                await send_team_media(chat_id, random_out_file(), f"🚨 <b>WICKET! (OUT)</b>\n{out_caption()}{comm_txt}\n\n👤 {mention_user(batter)} is dismissed!\n🎯 {mention_user(bowler)} strikes! 🔥\n\nShot: {shot} | Delivery: {delivery}")
            
            await asyncio.sleep(1)
            await send_team_media(chat_id, 'batsmanout.mp4', f"😔 {mention_user(batter)} — Safar khatam, paviliyon bula raha hai!")
                
            is_duck = (batter.runs == 0)
            if is_duck: 
                await send_team_media(chat_id, 'duck.mp4', f"🦆 <b>QUACK QUACK!</b>\n\n{mention_user(batter)} is out for a DUCK! Hilarious!")
                
            match.hat_trick_ball = (bowler.consecutive_wickets >= 2)
            await advance_team_ball(chat_id, match)
            return

        match.free_hit = False
        runs = 0 if shot == 0 else shot
        match.current_over_history.append(str(runs))
        
        bowler.consecutive_wickets = 0
        match.hat_trick_ball = False
        batter.runs += runs
        bowler.runs_conceded += runs
        match.partnership_runs += runs
        match.partnership_balls += 1
        
        match.current_over_runs_tracker += runs   # <--- बस ये एक लाइन यहाँ ऐड करनी है
        
        if match.current_innings == 1: 
            match.innings1_score += runs
        else: 
            match.innings2_score += runs
            
        if runs == 4: 
            batter.fours += 1
        elif runs == 6: 
            batter.sixes += 1
            
        current_score = match.innings1_score if match.current_innings == 1 else match.innings2_score
        current_wkts = match.innings1_wickets if match.current_innings == 1 else match.innings2_wickets
        balls_done = match.current_over * 6 + match.current_ball + 1
        score_str = f"<b>{current_score}/{current_wkts}</b> ({overs_format(balls_done)} ov)"
        
        if match.current_innings == 2:
            needed = max(0, match.target - current_score)
            balls_left = (match.overs * 6) - balls_done
            score_str += f" | 🎯 Need <b>{needed}</b> off <b>{balls_left}</b>"
            
            if current_score >= match.target:
                await send_team_media(chat_id, random_run_file(runs), f"{run_caption(runs)}\n\n{score_str}")
                return await end_team_match(chat_id, match, match.batting_team)
                
        comm_txt = ""
        if match.commentary_enabled:
            comm_val = secrets.choice(FUNNY_COMMS.get(runs, ["Kamaal ka shot!"]))
            comm_txt = f"\n🎙️ <b>{runs} Runs!</b> <i>{comm_val}</i>\n"
            
        prefix = f"🛡️ <b>0 RUNS (DOT)</b>" if runs == 0 else f"🏏 <b>{runs} RUNS!</b>"
        await send_team_media(chat_id, random_run_file(runs), f"{prefix}\n{run_caption(runs)}{comm_txt}\n{mention_user(batter)}: <b>{batter.runs}</b> ({batter.balls_faced})\n{score_str}")
        
        if batter.runs >= 50 and batter.runs - runs < 50: 
            await send_team_media(chat_id, 'fifty.mp4', f"🏅 <b>HALF-CENTURY!</b> Brilliant 50 by {mention_user(batter)}!")
        elif batter.runs >= 90 and batter.runs - runs < 90: 
            await send_team_media(chat_id, '90.mp4', f"🔥 <b>Nervous 90s!</b> {mention_user(batter)} is on {batter.runs}!")
        elif batter.runs >= 100 and batter.runs - runs < 100: 
            await send_team_media(chat_id, 'hundred.mp4', f"💯 <b>CENTURY!</b> Incredible 100 by {mention_user(batter)}!")

        is_odd_run = (runs in [1, 3, 5])
        if is_odd_run:
            match.striker, match.non_striker = match.non_striker, match.striker
            if match.striker:
                try:
                    await bot.send_message(chat_id, f"🔄 <b>Strike Rotated!</b> 👉 {mention_user(match.striker)} is now on strike.", parse_mode='HTML')
                except Exception:
                    pass
            
        match.current_ball += 1
        await advance_team_ball(chat_id, match)
        
        await asyncio.sleep(0.5)
    except Exception as e:
        print(f"Shot process error: {e}")
    finally:
        match.is_processing_shot = False

# 🔥 BATSMAN REMINDER MESSAGE LOGIC 🔥
@bot.message_handler(func=lambda m: m.chat.type != 'private' and m.text and not m.text.startswith('/') and not m.text.strip().isdigit() and m.chat.id in team_matches and team_matches[m.chat.id].status == 'active' and team_matches[m.chat.id].striker and team_matches[m.chat.id].striker.id == m.from_user.id and team_matches[m.chat.id].pending_delivery is not None)
async def handle_team_shot_reminder(message):
    try:
        await bot.reply_to(message, "⚠️ <b>Your batting!</b> Please bat 0 to 6 here.", parse_mode='HTML')
    except Exception:
        pass

# ==========================================
# 12. OVER ADVANCING & INNINGS BREAK
# ==========================================
async def advance_team_ball(chat_id: int, match: TeamMatch):
    total_balls = match.overs * 6
    balls_bowled = match.current_over * 6 + match.current_ball
    batting_players = match.team_a if match.batting_team == "A" else match.team_b
    
    if match.striker and match.striker.is_out:
        match.striker = None
    if match.non_striker and match.non_striker.is_out:
        match.non_striker = None

    total_wickets_needed = max(1, len(batting_players) - 1)
    current_wkts = match.innings1_wickets if match.current_innings == 1 else match.innings2_wickets
    
    # 🔥 FIX 1: अगर 2 बैट्समैन पिच पर एक्टिव हैं, तो ALL OUT को इग्नोर करो!
    if match.striker and match.non_striker:
        all_out = False
    else:
        all_out = (current_wkts >= total_wickets_needed)
        
    overs_done = (balls_bowled >= total_balls)
    
    if all_out or overs_done:
        if match.current_innings == 1: 
            return await start_innings_break(chat_id, match)
        else: 
            return await end_team_match(chat_id, match, match.bowling_team)

    over_completed = (match.current_ball == 6)
    if over_completed:
        bat_name = match.team_a_name if match.batting_team == "A" else match.team_b_name
        bowl_name = match.team_a_name if match.bowling_team == "A" else match.team_b_name
        
        c_score = match.innings1_score if match.current_innings == 1 else match.innings2_score
        c_wkts = match.innings1_wickets if match.current_innings == 1 else match.innings2_wickets
        
        hist_str = " · ".join(match.current_over_history)
        match.over_history.append(f"Ov{match.current_over + 1}: {hist_str}")
        match.current_bowler.overs_bowled_history.append(f"Ov{match.current_over + 1}: {hist_str}")
        
        striker_txt = "—"
        if match.striker:
            striker_txt = f"{html.escape(match.striker.first_name)} • {match.striker.runs} ({match.striker.balls_faced}b)"

        non_strik = "—"
        if match.non_striker:
            non_strik = f"{html.escape(match.non_striker.first_name)} • {match.non_striker.runs} ({match.non_striker.balls_faced}b)"

        table_str = generate_score_header(match.team_a_name, f"{match.innings1_score if match.current_innings==2 else c_score}/{match.innings1_wickets if match.current_innings==2 else c_wkts}", overs_format(match.overs*6 if match.current_innings==2 else (match.current_over + 1)*6), match.team_b_name, f"{c_score}/{c_wkts}" if match.current_innings==2 else "0/0", overs_format((match.current_over + 1)*6) if match.current_innings==2 else "0.0")

        text = (f"<blockquote>"
                f"📋 <b>OVER {match.current_over + 1} SUMMARY</b>\n\n"
                f"{table_str}\n\n"
                f"📊 <b>CURRENT FLOW</b>\n"
                f"┣ <b>Batting:</b> {html.escape(bat_name)}\n"
                f"┣ <b>Partnership:</b> {match.partnership_runs} ({match.partnership_balls}b)\n"
                f"┣ <b>On Strike:</b> {html.escape(match.striker.first_name) if match.striker else '—'}\n"
                f"┗ <b>Last Over:</b> {hist_str}\n\n"
                f"🏏 <b>BATTERS</b>\n"
                f"👉 {striker_txt} {'🏏' if match.striker else ''}\n"
                f"👉 {non_strik}\n\n"
                f"🎯 <b>BOWLER</b>\n"
                f"👉 {html.escape(match.current_bowler.first_name)} • {match.current_bowler.wickets}W {match.current_bowler.runs_conceded}R ({overs_format(match.current_bowler.balls_bowled)} Ov)\n\n"
                f"🎮 Game Host: {get_host_mention(match)}\n"
                f"</blockquote>")

        # 🔥 STARS LEAGUE GRAPH LOGIC 🔥
        over_data = {'runs': match.current_over_runs_tracker, 'wickets': match.current_over_wickets_tracker}
        if match.current_innings == 1:
            match.innings1_history.append(over_data)
        else:
            match.innings2_history.append(over_data)
            
        match.current_over_runs_tracker = 0
        match.current_over_wickets_tracker = 0
        
        graph_buf = await generate_over_by_over_graph(match)
        if graph_buf:
            try:
                await bot.send_photo(chat_id, graph_buf.getvalue(), caption="📊 <b>STARS LEAGUE LIVE ANALYTICS</b>", parse_mode='HTML')
            except Exception: pass

        # --- Yahan se tumhara purana code wapas shuru ---
        match.current_over += 1
        match.current_ball = 0
        match.previous_bowler = match.current_bowler
        match.current_bowler = None
        match.current_over_history = []
        
        match.striker, match.non_striker = match.non_striker, match.striker
        
        await bot.send_message(chat_id, text, parse_mode='HTML')
        
        if match.striker:
            try:
                await bot.send_message(chat_id, f"🔄 <b>Over Complete!</b> Strike rotated to 👉 {mention_user(match.striker)}.", parse_mode='HTML')
            except Exception:
                pass

    if not match.striker or not match.non_striker:
        await continue_after_wicket(chat_id, match)
        return

    if over_completed:
        await bot.send_message(chat_id, f"🎯 Over complete! <b>Bowling Captain</b> ({get_bowling_cap_mention(match)}) — select new bowler using /bowling", parse_mode='HTML')
        start_match_inactivity_timer(chat_id, match)
        return
        
    await prompt_team_bowler(chat_id, match)

async def continue_after_wicket(chat_id: int, match: TeamMatch):
    batting_players = match.team_a if match.batting_team == "A" else match.team_b
    total_wickets_needed = max(1, len(batting_players) - 1)
    current_wkts = match.innings1_wickets if match.current_innings == 1 else match.innings2_wickets
    
    if current_wkts >= total_wickets_needed:
        if match.current_innings == 1: 
            return await start_innings_break(chat_id, match)
        else: 
            return await end_team_match(chat_id, match, match.bowling_team)
            
    p_list = "\n".join([f"{i+1}. {mention_user(p)}{get_player_status_str(p, True, match)}" for i, p in enumerate(batting_players)])
    await bot.send_message(chat_id, f"🏏 <b>Wicket!</b>\n\n<b>Batting Captain</b> ({get_batting_cap_mention(match)}): use <code>/batting &lt;N&gt;</code> to send in the next batter:\n\n{p_list}", parse_mode='HTML')
    reset_match_timer(chat_id, match)

async def start_innings_break(chat_id: int, match: TeamMatch):
    match.target = match.innings1_score + 1
    match.current_innings = 2
    match.batting_team, match.bowling_team = match.bowling_team, match.batting_team
    
    match.striker = None
    match.non_striker = None
    match.current_bowler = None
    match.previous_bowler = None
    match.current_over = 0
    match.current_ball = 0
    match.current_over_history = []
    
    batting_name = match.team_a_name if match.batting_team == "A" else match.team_b_name
    text = f"🏏 <b>INNINGS BREAK!</b>\n\n1st Innings: <b>{match.innings1_score}/{match.innings1_wickets}</b>\n\n🎯 <b>Target: {match.target} Runs</b>\n\n<b>{html.escape(batting_name)}</b> needs <b>{match.target}</b> runs in <b>{match.overs}</b> overs to win.\n\n👉 <b>Batting Captain</b> ({get_batting_cap_mention(match)}): <code>/batting</code> to choose openers.\n👉 <b>Bowling Captain</b> ({get_bowling_cap_mention(match)}): <code>/bowling</code> to choose opening bowler."
    
    await bot.send_message(chat_id, text, parse_mode='HTML')
    reset_match_timer(chat_id, match)

# ==========================================
# 13. AFK LOGIC (TEAM MATCH)
# ==========================================
async def _team_afk_timer(chat_id: int, role: str):
    try:
        await asyncio.sleep(40)
        match = team_matches.get(chat_id)
        if not match or match.status != 'active': 
            return
        
        target = match.current_bowler if role == "bowler" else match.striker
        if not target: 
            return
        if role == "bowler" and match.pending_delivery is not None:
            return
        if role == "batter" and match.pending_delivery is None:
            return
        
        try: 
            await bot.send_message(chat_id, f"{pe('⚠️')} {mention_user(target)} — <b>30s left!</b> Hurry up or face penalty.", parse_mode='HTML')
        except Exception: 
            pass
        
        await asyncio.sleep(20)
        match = team_matches.get(chat_id)
        if not match or match.status != 'active': 
            return
            
        target = match.current_bowler if role == "bowler" else match.striker
        if not target: 
            return
        if role == "bowler" and match.pending_delivery is not None:
            return
        if role == "batter" and match.pending_delivery is None:
            return
        
        try: 
            await bot.send_message(chat_id, f"{pe('⚠️')} {mention_user(target)} — <b>10s left!</b> Make your move!", parse_mode='HTML')
        except Exception: 
            pass
        
        await asyncio.sleep(10)
        match = team_matches.get(chat_id)
        if not match or match.status != 'active': 
            return
            
        target = match.current_bowler if role == "bowler" else match.striker
        if not target: 
            return
        if role == "bowler" and match.pending_delivery is not None:
            return
        if role == "batter" and match.pending_delivery is None:
            return
            
        await eliminate_team_player(chat_id, role)
    except asyncio.CancelledError: 
        pass
    except Exception as e: 
        print(f"Team AFK Error: {e}")

def start_team_afk_timer(chat_id: int, match: TeamMatch, role: str):
    if match.afk_timer_task: 
        match.afk_timer_task.cancel()
    match.afk_timer_task = asyncio.create_task(_team_afk_timer(chat_id, role))

async def eliminate_team_player(chat_id: int, role: str):
    match = team_matches.get(chat_id)
    if not match or match.status != 'active': 
        return
    
    target = match.current_bowler if role == "bowler" else match.striker
    if not target: 
        return
    
    target.consecutive_afk += 1
    count = target.consecutive_afk
    
    if count == 1:
        if role == "bowler":
            match.pending_delivery = None
            match.free_hit = True
            if match.current_innings == 1:
                match.innings2_score -= 6
            else:
                match.innings1_score -= 6
            await deduct_coins(target.id, 100)
            try: 
                await bot.send_message(chat_id, f"{pe('⚠️')} <b>WARNING!</b> {mention_user(target)} took too long to bowl!\n\n📉 Penalty: <b>-100 Coins & -6 Runs</b> (from Bowling Team)\n{pe('🎁')} Batting team gets a <b>NO BALL (Free Hit)</b> next ball!", parse_mode='HTML')
            except Exception: 
                pass
            await prompt_team_bowler(chat_id, match)
        else:
            target.balls_faced += 1
            if match.current_bowler: 
                match.current_bowler.balls_bowled += 1
            match.pending_delivery = None
            match.current_ball += 1
            match.current_over_history.append("0")
            if match.current_innings == 1:
                match.innings1_score -= 6
            else:
                match.innings2_score -= 6
            await deduct_coins(target.id, 100)
            try: 
                await bot.send_message(chat_id, f"{pe('⚠️')} <b>WARNING!</b> {mention_user(target)} took too long to bat!\n\n📉 Penalty: <b>-100 Coins & -6 Runs</b> (from Batting Team)!\n⏩ Ball skipped (0 runs).", parse_mode='HTML')
            except Exception: 
                pass
            await advance_team_ball(chat_id, match)
    else:
        until = solo.ban_user(target.id)
        mins = int((until - datetime.now(timezone.utc)).total_seconds() // 60)
        target.is_out = True
        target.is_retired = True
        match.pending_delivery = None
        if role == "bowler":
            if match.current_innings == 1:
                match.innings2_score -= 6
            else:
                match.innings1_score -= 6
        else:
            if match.current_innings == 1:
                match.innings1_score -= 6
            else:
                match.innings2_score -= 6
        await deduct_coins(target.id, 100)
        
        try: 
            await bot.send_message(chat_id, f"{pe('🚫')} <b>ELIMINATED!</b>\n\n{mention_user(target)} failed AGAIN and is KICKED from the match!\n📉 Penalty: <b>-100 Coins & -6 Runs</b>.\n{pe('🚫')} Banned for <b>{mins} min</b>.", parse_mode='HTML')
        except Exception: 
            pass
        
        if role == "bowler":
            if hasattr(match, 'bowler_dm_msg_id') and match.bowler_dm_msg_id:
                try: 
                    await bot.edit_message_text(f"☠️ <b>Timeout! Button Dead.</b>", target.id, match.bowler_dm_msg_id, parse_mode='HTML')
                except Exception: 
                    pass
            
            match.current_bowler = None
            await bot.send_message(chat_id, f"🎯 <b>Bowling Captain</b> ({get_bowling_cap_mention(match)}) — send in a new bowler using /bowling", parse_mode='HTML')
            start_match_inactivity_timer(chat_id, match)
        else:
            target.balls_faced += 1
            if match.current_bowler:
                match.current_bowler.balls_bowled += 1
                match.current_bowler.wickets += 1
                if match.current_innings == 1: 
                    match.innings1_wickets += 1
                else: 
                    match.innings2_wickets += 1
            
            match.current_over_wickets_tracker += 1
            
            match.current_ball += 1
            match.current_over_history.append("W")
            await advance_team_ball(chat_id, match)

# ==========================================
# MISSING COMMANDS (SCOREBOARD, END, RESUME, BET)
# ==========================================
@bot.message_handler(commands=['match_end', 'endmatch', 'endcricket'])
async def cmd_match_end(message):
    try:
        solo.run_safe_track(message)
        chat_id = message.chat.id
        match = team_matches.get(chat_id)
        if not match: 
            return await bot.reply_to(message, f"{pe('⚠️')} No active team match found in this group.")
            
        is_admin = await solo.is_group_admin(chat_id, message.from_user.id)
        if message.from_user.id != match.host_id and not is_admin and not solo.is_bot_admin(message.from_user.id):
            return await bot.reply_to(message, f"{pe('⛔')} Only Host or Admin can forcefully end the match.")
            
        rows = [
            [
                {"text": "✅ Confirm End", "callback_data": f"team_end:confirm:{chat_id}", "style": "danger"},
                {"text": "❌ Cancel", "callback_data": f"team_end:cancel:{chat_id}", "style": "primary"}
            ]
        ]
        kbd = InlineKeyboardMarkup.de_json({"inline_keyboard": rows})
        await bot.reply_to(message, "⚠️ <b>Are you sure you want to forcefully end the team match?</b>", parse_mode='HTML', reply_markup=kbd)
    except Exception as e:
        await bot.reply_to(message, f"❌ Error: {e}")

@bot.callback_query_handler(func=lambda call: call.data.startswith("team_end:"))
async def cb_team_end(call):
    _, action, chat_id_str = call.data.split(":")
    chat_id = int(chat_id_str)
    
    # 🔴 ATOMIC CHECK
    match = team_matches.get(chat_id)
    if not match: 
        try: await bot.answer_callback_query(call.id, "Match already ended or not found.", show_alert=True)
        except: pass
        try: await bot.delete_message(chat_id, call.message.message_id)
        except: pass
        return

    is_admin = await solo.is_group_admin(chat_id, call.from_user.id)
    if call.from_user.id != match.host_id and not is_admin and not solo.is_bot_admin(call.from_user.id):
        try: await bot.answer_callback_query(call.id, "⛔ Only Host or Admin can confirm.", show_alert=True)
        except: pass
        return

    if action == "cancel":
        try: await bot.answer_callback_query(call.id, "Cancelled.", show_alert=True)
        except: pass
        try: await bot.delete_message(chat_id, call.message.message_id)
        except: pass
        return

    # SAFE TO AWAIT AFTER LOCK CHECKS
    try: 
        await bot.answer_callback_query(call.id, "Match Ended.", show_alert=True)
    except Exception: 
        pass
        
    try: 
        await bot.delete_message(chat_id, call.message.message_id)
    except Exception: 
        pass
    
    ender_name = f"<a href='tg://user?id={call.from_user.id}'>{html.escape(call.from_user.first_name)}</a>"
    await end_team_match(chat_id, match, "cancelled", cancel_by=ender_name)

@bot.message_handler(commands=['resume_team'])
async def cmd_resume_team(message):
    solo.run_safe_track(message)
    chat_id = message.chat.id
    
    is_admin = await solo.is_group_admin(chat_id, message.from_user.id)
    if not is_admin and not solo.is_bot_admin(message.from_user.id):
        return await bot.reply_to(message, f"{pe('⛔')} Only Group Admins can resume a team match.")
        
    if is_any_game_active(chat_id):
        return await bot.reply_to(message, f"{pe('⚠️')} A Game (Team/Solo/Tour/Botplay) is already active in this group! Use /match_end or /cancel first.")
        
    if not message.reply_to_message or not message.reply_to_message.document:
        return await bot.reply_to(message, f"{pe('⚠️')} Please reply to a valid team match JSON file with /resume_team command.")
        
    doc = message.reply_to_message.document
    if not doc.file_name.endswith('.json'):
        return await bot.reply_to(message, f"{pe('⚠️')} The replied file must be a JSON file.")
        
    try:
        file_info = await bot.get_file(doc.file_id)
        downloaded_file = await bot.download_file(file_info.file_path)
        try:
            match_data = json.loads(downloaded_file.decode('utf-8'))
        except json.JSONDecodeError:
            return await bot.reply_to(message, f"{pe('❌')} This file is incomplete or corrupted. Cannot resume.")
        
        if "team_a" not in match_data or "team_b" not in match_data:
            return await bot.reply_to(message, f"{pe('⚠️')} Invalid team match JSON structure.")
            
        match = deserialize_team_match(match_data)
        match.chat_id = chat_id 
        
        if match.status == 'finished':
            if match.team_a and match.team_b and match.overs:
                if match.captain_a and match.captain_b:
                    match.status = 'active'
                else:
                    match.status = 'caps'
            else:
                match.status = 'setup'
                
        team_matches[chat_id] = match
        await bot.reply_to(message, f"{pe('✅')} <b>Team Match Resumed Successfully!</b>\nHost: {html.escape(match.host_name)}", parse_mode='HTML')
        
        if match.status == 'active':
            await bot.send_message(chat_id, f"▶️ <b>Match Continued From:</b>\nOver {match.current_over}, Ball {match.current_ball}", parse_mode='HTML')
            
            bat_name = match.team_a_name if match.batting_team == "A" else match.team_b_name
            bowl_name = match.team_a_name if match.bowling_team == "A" else match.team_b_name
            c_score = match.innings1_score if match.current_innings == 1 else match.innings2_score
            c_wkts = match.innings1_wickets if match.current_innings == 1 else match.innings2_wickets
            balls_done = match.current_over * 6 + match.current_ball
            
            table_str = generate_score_header(match.team_a_name, f"{match.innings1_score if match.current_innings==2 else c_score}/{match.innings1_wickets if match.current_innings==2 else c_wkts}", overs_format(match.overs*6 if match.current_innings==2 else balls_done), match.team_b_name, f"{c_score}/{c_wkts}" if match.current_innings==2 else "0/0", overs_format(balls_done) if match.current_innings==2 else "0.0")

            sb_text = f"📊 <b>LIVE SCOREBOARD</b>\n\n{table_str}\n\n"
            sb_text += f"📈 CRR: {get_crr(c_score, balls_done)}\n\n"

            if match.striker:
                sb_text += f"👉 {html.escape(match.striker.first_name)}: {match.striker.runs}({match.striker.balls_faced})*\n"
            if match.non_striker:
                sb_text += f"   {html.escape(match.non_striker.first_name)}: {match.non_striker.runs}({match.non_striker.balls_faced})\n"

            if match.current_bowler:
                sb_text += f"\n🎯 <b>{html.escape(bowl_name)}</b> Bowler:\n"
                sb_text += f"👉 {html.escape(match.current_bowler.first_name)}: {match.current_bowler.wickets}W / {match.current_bowler.runs_conceded}R ({overs_format(match.current_bowler.balls_bowled)} Ov)\n"

            if match.current_innings == 2:
                needed = max(0, match.target - c_score)
                b_left = (match.overs * 6) - balls_done
                sb_text += f"\n🎯 Target: {match.target} | Need {needed} off {b_left}\n"
            
            await bot.send_message(chat_id, sb_text, parse_mode='HTML')

            if not match.striker or not match.non_striker:
                await bot.send_message(chat_id, f"👉 <b>Batting Captain</b> ({get_batting_cap_mention(match)}): use <code>/batting &lt;N&gt;</code> to send in the batter.", parse_mode='HTML')
            elif not match.current_bowler:
                await bot.send_message(chat_id, f"👉 <b>Bowling Captain</b> ({get_bowling_cap_mention(match)}): use <code>/bowling &lt;N&gt;</code> to assign a bowler.", parse_mode='HTML')
            elif match.pending_delivery is None:
                await prompt_team_bowler(chat_id, match)
            else:
                await send_team_media(chat_id, 'bat.mp4', f"⚡ {mention_user(match.striker)} — your turn!\n_Bowler has locked in..._\n\nType your shot (0–6) here in the group. 👇")
        elif match.status in ['lobby_A', 'lobby_B']:
            match.joining_task = asyncio.create_task(start_joining_flow(chat_id))
        elif match.status == 'setup':
            await update_team_lobby(chat_id, match)
            
    except Exception as e:
        await bot.reply_to(message, f"{pe('❌')} Failed to resume match. Error: {str(e)} | Line: {sys.exc_info()[-1].tb_lineno}")

@bot.message_handler(commands=['scoreboard', 'sb'])
async def cmd_scoreboard(message):
    solo.run_safe_track(message)
    match = team_matches.get(message.chat.id)
    if not match or match.status not in ['active', 'finished']: 
        return await bot.reply_to(message, "⚠️ No active team match to show scoreboard.")

    bat_name = match.team_a_name if match.batting_team == "A" else match.team_b_name
    bowl_name = match.team_a_name if match.bowling_team == "A" else match.team_b_name
    c_score = match.innings1_score if match.current_innings == 1 else match.innings2_score
    c_wkts = match.innings1_wickets if match.current_innings == 1 else match.innings2_wickets
    balls_done = match.current_over * 6 + match.current_ball

    table_str = generate_score_header(match.team_a_name, f"{match.innings1_score if match.current_innings==2 else c_score}/{match.innings1_wickets if match.current_innings==2 else c_wkts}", overs_format(match.overs*6 if match.current_innings==2 else balls_done), match.team_b_name, f"{c_score}/{c_wkts}" if match.current_innings==2 else "0/0", overs_format(balls_done) if match.current_innings==2 else "0.0")

    text = f"📊 <b>LIVE SCOREBOARD</b>\n\n{table_str}\n\n"
    text += f"📈 CRR: {get_crr(c_score, balls_done)}\n\n"

    if match.striker:
        text += f"👉 {html.escape(match.striker.first_name)}: {match.striker.runs}({match.striker.balls_faced})*\n"
    if match.non_striker:
        text += f"   {html.escape(match.non_striker.first_name)}: {match.non_striker.runs}({match.non_striker.balls_faced})\n"

    if match.current_bowler:
        text += f"\n🎯 <b>{html.escape(bowl_name)}</b> Bowler:\n"
        text += f"👉 {html.escape(match.current_bowler.first_name)}: {match.current_bowler.wickets}W / {match.current_bowler.runs_conceded}R ({overs_format(match.current_bowler.balls_bowled)} Ov)\n"

    if match.current_innings == 2:
        needed = max(0, match.target - c_score)
        b_left = (match.overs * 6) - balls_done
        text += f"\n🎯 Target: {match.target} | Need {needed} off {b_left}\n"
    
    # 🔥 GENERATE LIVE IMAGE AND ADD LINK BUTTON 🔥
    btn_rows = [[{"text": "Stars Playzone", "url": "https://t.me/+oH7fUThgRhNiOTRl", "style": "primary"}]]
    kbd = InlineKeyboardMarkup.de_json({"inline_keyboard": btn_rows})
    
    img_buf = await asyncio.to_thread(generate_team_scoreboard_image, match, False)

    if img_buf:
        try:
            await bot.send_photo(message.chat.id, img_buf.getvalue(), caption=text, parse_mode='HTML', reply_markup=kbd)
        except Exception:
            await bot.reply_to(message, text, parse_mode='HTML', reply_markup=kbd)
    else:
        await bot.reply_to(message, text, parse_mode='HTML', reply_markup=kbd)