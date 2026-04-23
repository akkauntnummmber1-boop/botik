import hashlib
import html
import json
import os
import random
import sqlite3
import textwrap
import time
import urllib.parse
import urllib.request
from typing import Optional, Dict, List, Tuple

try:
    from PIL import Image, ImageDraw, ImageFont
    PILLOW_AVAILABLE = True
except Exception:
    PILLOW_AVAILABLE = False

# =========================
# НАСТРОЙКИ
# =========================

BOT_TOKEN = "8004806135:AAENuVKg7tFaYmhjWEDEcZbmUhbA9L0SBlM"
API_URL = f"https://api.telegram.org/bot{BOT_TOKEN}/"

ADMIN_ID = 6991875

DB_DIR = "data"
DB_PATH = os.path.join(DB_DIR, "bot.db")
MEDIA_DIR = os.path.join(DB_DIR, "media")
BG_PATH = os.path.join(MEDIA_DIR, "quote_bg.jpg")
FONT_PATH = os.path.join(MEDIA_DIR, "DejaVuSans.ttf")

os.makedirs(DB_DIR, exist_ok=True)
os.makedirs(MEDIA_DIR, exist_ok=True)

AUTO_ADD_INTERVAL = 300

RARITY_CHANCES = {
    "common": 70,
    "rare": 20,
    "epic": 8,
    "legendary": 2,
}

RARITY_LABELS = {
    "common": "⚪ Обычная",
    "rare": "🔵 Редкая",
    "epic": "🟣 Эпическая",
    "legendary": "🟡 Легендарная",
}

RARITY_DECOR = {
    "common": "▫",
    "rare": "🔹",
    "epic": "✨",
    "legendary": "👑",
}

USER_STATE: Dict[int, str] = {}

# =========================
# API
# =========================

def api_request(method: str, data: Optional[dict] = None) -> dict:
    url = API_URL + method

    if data is not None:
        encoded = json.dumps(data).encode("utf-8")
        request = urllib.request.Request(
            url,
            data=encoded,
            headers={"Content-Type": "application/json"},
            method="POST"
        )
    else:
        request = urllib.request.Request(url, method="GET")

    with urllib.request.urlopen(request, timeout=60) as response:
        return json.loads(response.read().decode("utf-8"))


def get_updates(offset: Optional[int] = None, timeout: int = 30) -> list:
    payload = {"timeout": timeout}
    if offset is not None:
        payload["offset"] = offset
    result = api_request("getUpdates", payload)
    return result.get("result", [])


def send_message(chat_id: int, text: str, reply_markup: Optional[dict] = None) -> None:
    payload = {
        "chat_id": chat_id,
        "text": text,
        "parse_mode": "HTML",
        "disable_web_page_preview": True
    }
    if reply_markup is not None:
        payload["reply_markup"] = reply_markup
    api_request("sendMessage", payload)


def send_photo(chat_id: int, photo_path: str, caption: Optional[str] = None, reply_markup: Optional[dict] = None) -> None:
    boundary = "----WebKitFormBoundary7MA4YWxkTrZu0gW"
    parts = []

    def add_field(name: str, value: str) -> None:
        parts.append(f"--{boundary}\r\n".encode())
        parts.append(f'Content-Disposition: form-data; name="{name}"\r\n\r\n'.encode())
        parts.append(value.encode("utf-8"))
        parts.append(b"\r\n")

    add_field("chat_id", str(chat_id))
    if caption:
        add_field("caption", caption)
        add_field("parse_mode", "HTML")
    if reply_markup:
        add_field("reply_markup", json.dumps(reply_markup, ensure_ascii=False))

    parts.append(f"--{boundary}\r\n".encode())
    parts.append(b'Content-Disposition: form-data; name="photo"; filename="quote.jpg"\r\n')
    parts.append(b"Content-Type: image/jpeg\r\n\r\n")
    with open(photo_path, "rb") as f:
        parts.append(f.read())
    parts.append(b"\r\n")
    parts.append(f"--{boundary}--\r\n".encode())

    body = b"".join(parts)

    request = urllib.request.Request(
        API_URL + "sendPhoto",
        data=body,
        headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
        method="POST"
    )
    with urllib.request.urlopen(request, timeout=120) as response:
        response.read()


# =========================
# КНОПКИ
# =========================

def private_keyboard(is_admin: bool = False) -> dict:
    rows = [
        [{"text": "🎲 Рандомная цитата"}],
        [{"text": "👤 Кабинет"}],
    ]
    if is_admin:
        rows.append([{"text": "🛠 Админ-панель"}])

    return {
        "keyboard": rows,
        "resize_keyboard": True,
        "input_field_placeholder": "Выбери действие..."
    }


def admin_keyboard() -> dict:
    return {
        "keyboard": [
            [{"text": "➕ Добавить цитату"}],
            [{"text": "⚙️ Автосохранение: вкл/выкл"}],
            [{"text": "🚫 Забанить"}, {"text": "✅ Разбанить"}],
            [{"text": "📊 Статистика"}],
            [{"text": "🔙 Назад"}]
        ],
        "resize_keyboard": True,
        "input_field_placeholder": "Команды администратора..."
    }


# =========================
# БАЗА
# =========================

def db_connect():
    return sqlite3.connect(DB_PATH)


def init_db() -> None:
    conn = db_connect()
    cur = conn.cursor()

    cur.execute("""
        CREATE TABLE IF NOT EXISTS players (
            user_id INTEGER PRIMARY KEY,
            username TEXT,
            first_name TEXT,
            opens_count INTEGER DEFAULT 0,
            common_count INTEGER DEFAULT 0,
            rare_count INTEGER DEFAULT 0,
            epic_count INTEGER DEFAULT 0,
            legendary_count INTEGER DEFAULT 0,
            banned INTEGER DEFAULT 0
        )
    """)

    cur.execute("""
        CREATE TABLE IF NOT EXISTS loot_messages (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            text TEXT NOT NULL,
            rarity TEXT NOT NULL,
            source_type TEXT DEFAULT 'manual',
            source_user_id INTEGER,
            text_hash TEXT UNIQUE,
            created_at INTEGER NOT NULL
        )
    """)

    cur.execute("""
        CREATE TABLE IF NOT EXISTS group_messages (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            chat_id INTEGER NOT NULL,
            message_id INTEGER NOT NULL,
            user_id INTEGER,
            username TEXT,
            first_name TEXT,
            text TEXT NOT NULL,
            text_hash TEXT NOT NULL UNIQUE,
            used_for_loot INTEGER DEFAULT 0,
            created_at INTEGER NOT NULL
        )
    """)

    cur.execute("""
        CREATE TABLE IF NOT EXISTS drops (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            loot_message_id INTEGER NOT NULL,
            rarity TEXT NOT NULL,
            dropped_at INTEGER NOT NULL
        )
    """)

    cur.execute("""
        CREATE TABLE IF NOT EXISTS settings (
            key TEXT PRIMARY KEY,
            value TEXT NOT NULL
        )
    """)

    cur.execute("INSERT OR IGNORE INTO settings (key, value) VALUES ('last_auto_add_ts', '0')")
    cur.execute("INSERT OR IGNORE INTO settings (key, value) VALUES ('auto_save_enabled', '1')")

    conn.commit()
    conn.close()


# =========================
# SETTINGS
# =========================

def get_setting(key: str, default: str = "0") -> str:
    conn = db_connect()
    cur = conn.cursor()
    cur.execute("SELECT value FROM settings WHERE key = ?", (key,))
    row = cur.fetchone()
    conn.close()
    return row[0] if row else default


def set_setting(key: str, value: str) -> None:
    conn = db_connect()
    cur = conn.cursor()
    cur.execute("""
        INSERT INTO settings (key, value)
        VALUES (?, ?)
        ON CONFLICT(key) DO UPDATE SET value = excluded.value
    """, (key, value))
    conn.commit()
    conn.close()


def is_auto_save_enabled() -> bool:
    return get_setting("auto_save_enabled", "1") == "1"


def toggle_auto_save() -> bool:
    new_value = "0" if is_auto_save_enabled() else "1"
    set_setting("auto_save_enabled", new_value)
    return new_value == "1"


# =========================
# HELPERS
# =========================

def normalize_text(text: str) -> str:
    return " ".join((text or "").strip().lower().split())


def make_text_hash(text: str) -> str:
    return hashlib.sha256(normalize_text(text).encode("utf-8")).hexdigest()


def safe_name(username: Optional[str], first_name: Optional[str]) -> str:
    if first_name:
        return first_name
    if username:
        return username
    return "Unknown"


def roll_rarity() -> str:
    number = random.randint(1, 100)
    current = 0
    for rarity, chance in RARITY_CHANCES.items():
        current += chance
        if number <= current:
            return rarity
    return "common"


# =========================
# PLAYERS
# =========================

def get_or_create_player(user_id: int, username: Optional[str], first_name: Optional[str]) -> Dict:
    conn = db_connect()
    cur = conn.cursor()

    cur.execute("""
        SELECT user_id, username, first_name, opens_count,
               common_count, rare_count, epic_count, legendary_count, banned
        FROM players
        WHERE user_id = ?
    """, (user_id,))
    row = cur.fetchone()

    if row is None:
        cur.execute("""
            INSERT INTO players (
                user_id, username, first_name,
                opens_count, common_count, rare_count, epic_count, legendary_count, banned
            ) VALUES (?, ?, ?, 0, 0, 0, 0, 0, 0)
        """, (user_id, username, first_name))
        conn.commit()
        cur.execute("""
            SELECT user_id, username, first_name, opens_count,
                   common_count, rare_count, epic_count, legendary_count, banned
            FROM players
            WHERE user_id = ?
        """, (user_id,))
        row = cur.fetchone()
    else:
        cur.execute("""
            UPDATE players
            SET username = ?, first_name = ?
            WHERE user_id = ?
        """, (username, first_name, user_id))
        conn.commit()
        cur.execute("""
            SELECT user_id, username, first_name, opens_count,
                   common_count, rare_count, epic_count, legendary_count, banned
            FROM players
            WHERE user_id = ?
        """, (user_id,))
        row = cur.fetchone()

    conn.close()

    return {
        "user_id": row[0],
        "username": row[1],
        "first_name": row[2],
        "opens_count": row[3],
        "common_count": row[4],
        "rare_count": row[5],
        "epic_count": row[6],
        "legendary_count": row[7],
        "banned": row[8],
    }


def is_banned(user_id: int) -> bool:
    conn = db_connect()
    cur = conn.cursor()
    cur.execute("SELECT banned FROM players WHERE user_id = ?", (user_id,))
    row = cur.fetchone()
    conn.close()
    return bool(row and row[0] == 1)


def set_ban(user_id: int, banned: int) -> None:
    conn = db_connect()
    cur = conn.cursor()
    cur.execute("""
        INSERT INTO players (
            user_id, username, first_name,
            opens_count, common_count, rare_count, epic_count, legendary_count, banned
        ) VALUES (?, NULL, NULL, 0, 0, 0, 0, 0, ?)
        ON CONFLICT(user_id) DO UPDATE SET banned = excluded.banned
    """, (user_id, banned))
    conn.commit()
    conn.close()


# =========================
# QUOTES / LOOT
# =========================

def add_loot_message(text: str, rarity: str, source_type: str = "manual", source_user_id: Optional[int] = None) -> Tuple[bool, Optional[int]]:
    text = (text or "").strip()
    if len(text) < 3:
        return False, None

    text_hash = make_text_hash(text)

    conn = db_connect()
    cur = conn.cursor()

    cur.execute("SELECT id FROM loot_messages WHERE text_hash = ?", (text_hash,))
    exists = cur.fetchone()
    if exists:
        conn.close()
        return False, exists[0]

    cur.execute("""
        INSERT INTO loot_messages (text, rarity, source_type, source_user_id, text_hash, created_at)
        VALUES (?, ?, ?, ?, ?, ?)
    """, (text, rarity, source_type, source_user_id, text_hash, int(time.time())))
    loot_id = cur.lastrowid

    conn.commit()
    conn.close()
    return True, loot_id


def get_random_loot() -> Optional[Dict]:
    conn = db_connect()
    cur = conn.cursor()

    rarity = roll_rarity()
    cur.execute("""
        SELECT id, text, rarity, source_user_id
        FROM loot_messages
        WHERE rarity = ?
        ORDER BY RANDOM()
        LIMIT 1
    """, (rarity,))
    row = cur.fetchone()

    if row is None:
        cur.execute("""
            SELECT id, text, rarity, source_user_id
            FROM loot_messages
            ORDER BY RANDOM()
            LIMIT 1
        """)
        row = cur.fetchone()

    conn.close()

    if row is None:
        return None

    return {
        "id": row[0],
        "text": row[1],
        "rarity": row[2],
        "source_user_id": row[3],
    }


def save_drop(user_id: int, loot_message_id: int, rarity: str) -> None:
    conn = db_connect()
    cur = conn.cursor()

    column = f"{rarity}_count"

    cur.execute("""
        INSERT INTO drops (user_id, loot_message_id, rarity, dropped_at)
        VALUES (?, ?, ?, ?)
    """, (user_id, loot_message_id, rarity, int(time.time())))

    cur.execute(f"""
        UPDATE players
        SET opens_count = opens_count + 1,
            {column} = {column} + 1
        WHERE user_id = ?
    """, (user_id,))

    conn.commit()
    conn.close()


# =========================
# GROUP MESSAGE STORAGE
# =========================

def save_group_message(chat_id: int, message_id: int, user_id: int, username: Optional[str], first_name: Optional[str], text: str) -> bool:
    text = (text or "").strip()
    if not text or len(text) < 4 or text.startswith("/"):
        return False

    text_hash = make_text_hash(text)

    conn = db_connect()
    cur = conn.cursor()

    cur.execute("SELECT id FROM group_messages WHERE text_hash = ?", (text_hash,))
    exists = cur.fetchone()
    if exists:
        conn.close()
        return False

    cur.execute("""
        INSERT INTO group_messages (chat_id, message_id, user_id, username, first_name, text, text_hash, used_for_loot, created_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, 0, ?)
    """, (chat_id, message_id, user_id, username, first_name, text, text_hash, int(time.time())))
    conn.commit()
    conn.close()
    return True


def pick_random_group_message_for_loot() -> Optional[Dict]:
    conn = db_connect()
    cur = conn.cursor()
    cur.execute("""
        SELECT id, chat_id, message_id, user_id, username, first_name, text
        FROM group_messages
        WHERE used_for_loot = 0
        ORDER BY RANDOM()
        LIMIT 1
    """)
    row = cur.fetchone()
    conn.close()

    if row is None:
        return None

    return {
        "id": row[0],
        "chat_id": row[1],
        "message_id": row[2],
        "user_id": row[3],
        "username": row[4],
        "first_name": row[5],
        "text": row[6],
    }


def mark_group_message_used(group_message_id: int) -> None:
    conn = db_connect()
    cur = conn.cursor()
    cur.execute("UPDATE group_messages SET used_for_loot = 1 WHERE id = ?", (group_message_id,))
    conn.commit()
    conn.close()


# =========================
# VISUALS
# =========================

def get_font(size: int):
    if PILLOW_AVAILABLE and os.path.exists(FONT_PATH):
        try:
            return ImageFont.truetype(FONT_PATH, size=size)
        except Exception:
            pass
    if PILLOW_AVAILABLE:
        try:
            return ImageFont.load_default()
        except Exception:
            return None
    return None


def wrap_text_for_width(draw, text: str, font, max_width: int) -> List[str]:
    words = text.split()
    if not words:
        return [""]

    lines = []
    current = words[0]

    for word in words[1:]:
        candidate = current + " " + word
        width = draw.textbbox((0, 0), candidate, font=font)[2]
        if width <= max_width:
            current = candidate
        else:
            lines.append(current)
            current = word
    lines.append(current)
    return lines


def create_default_background(path: str) -> None:
    if not PILLOW_AVAILABLE:
        return

    img = Image.new("RGB", (1080, 1080), (24, 28, 36))
    draw = ImageDraw.Draw(img)

    for i in range(1080):
        shade = int(24 + (i / 1080) * 30)
        draw.line((0, i, 1080, i), fill=(shade, shade + 6, shade + 12))

    for _ in range(40):
        x = random.randint(0, 1080)
        y = random.randint(0, 1080)
        r = random.randint(2, 6)
        color = random.choice([(70, 120, 255), (180, 90, 255), (255, 220, 110)])
        draw.ellipse((x - r, y - r, x + r, y + r), fill=color)

    img.save(path, "JPEG", quality=95)


def render_quote_image(text: str, author_name: str, rarity: str) -> Optional[str]:
    if not PILLOW_AVAILABLE:
        return None

    if not os.path.exists(BG_PATH):
        create_default_background(BG_PATH)

    try:
        base = Image.open(BG_PATH).convert("RGBA")
    except Exception:
        base = Image.new("RGBA", (1080, 1080), (24, 28, 36, 255))

    base = base.resize((1080, 1080))

    overlay = Image.new("RGBA", base.size, (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)

    panel_margin = 70
    panel_top = 180
    panel_bottom = 900
    panel_radius_rect = (panel_margin, panel_top, 1080 - panel_margin, panel_bottom)
    draw.rounded_rectangle(panel_radius_rect, radius=36, fill=(10, 10, 14, 170))

    accent_color = {
        "common": (180, 180, 190, 255),
        "rare": (90, 140, 255, 255),
        "epic": (180, 90, 255, 255),
        "legendary": (255, 210, 90, 255),
    }.get(rarity, (180, 180, 190, 255))

    draw.rounded_rectangle((panel_margin, panel_top, panel_margin + 18, panel_bottom), radius=10, fill=accent_color)

    title_font = get_font(38)
    author_font = get_font(34)
    quote_font = get_font(46)
    small_font = get_font(28)

    draw.text((130, 220), "RANDOM QUOTE", font=title_font, fill=(230, 235, 245, 255))
    draw.text((130, 275), f"{RARITY_DECOR.get(rarity, '▫')} {RARITY_LABELS.get(rarity, rarity)}", font=small_font, fill=accent_color)

    max_text_width = 1080 - 2 * 150
    lines = wrap_text_for_width(draw, text, quote_font, max_text_width)

    y = 380
    line_height = 62

    draw.text((130, y - 40), "“", font=get_font(120), fill=(255, 255, 255, 60))

    for line in lines[:9]:
        draw.text((160, y), line, font=quote_font, fill=(245, 248, 255, 255))
        y += line_height

    draw.text((130, 810), f"— {author_name}", font=author_font, fill=(210, 218, 230, 255))
    draw.text((130, 855), "Создано ботом цитат", font=small_font, fill=(180, 188, 200, 200))

    out = Image.alpha_composite(base, overlay).convert("RGB")
    file_name = f"quote_{int(time.time())}_{random.randint(1000, 9999)}.jpg"
    file_path = os.path.join(MEDIA_DIR, file_name)
    out.save(file_path, "JPEG", quality=95)
    return file_path


def send_quote_result(chat_id: int, quote_text: str, author_name: str, rarity: str, reply_markup: Optional[dict] = None) -> None:
    caption = (
        f"<b>🎲 Рандомная цитата</b>\n"
        f"<b>Редкость:</b> {RARITY_LABELS[rarity]}\n"
        f"<b>Автор:</b> {html.escape(author_name)}"
    )

    image_path = render_quote_image(quote_text, author_name, rarity)
    if image_path and os.path.exists(image_path):
        try:
            send_photo(chat_id, image_path, caption=caption, reply_markup=reply_markup)
            return
        except Exception:
            pass

    fallback = (
        f"<b>🎲 Рандомная цитата</b>\n\n"
        f"<blockquote>{html.escape(quote_text)}</blockquote>\n\n"
        f"<b>Редкость:</b> {RARITY_LABELS[rarity]}\n"
        f"<b>Автор:</b> {html.escape(author_name)}"
    )
    send_message(chat_id, fallback, reply_markup=reply_markup)


# =========================
# TEXTS
# =========================

def build_profile_text(player: Dict) -> str:
    name = html.escape(player["first_name"] or "Игрок")
    username = f"@{html.escape(player['username'])}" if player["username"] else "нет"

    return (
        f"<b>👤 Кабинет</b>\n\n"
        f"<b>Имя:</b> {name}\n"
        f"<b>Username:</b> {username}\n"
        f"<b>ID:</b> <code>{player['user_id']}</code>\n\n"
        f"<b>🎲 Открытий:</b> {player['opens_count']}\n\n"
        f"{RARITY_LABELS['common']}: {player['common_count']}\n"
        f"{RARITY_LABELS['rare']}: {player['rare_count']}\n"
        f"{RARITY_LABELS['epic']}: {player['epic_count']}\n"
        f"{RARITY_LABELS['legendary']}: {player['legendary_count']}"
    )


def build_admin_panel_text() -> str:
    status = "🟢 включено" if is_auto_save_enabled() else "🔴 выключено"
    return (
        f"<b>🛠 Админ-панель</b>\n\n"
        f"<b>Автосохранение:</b> {status}\n\n"
        f"➕ <b>Добавить цитату</b>\n"
        f"⚙️ <b>Автосохранение: вкл/выкл</b>\n"
        f"🚫 <b>Забанить</b>\n"
        f"✅ <b>Разбанить</b>\n"
        f"📊 <b>Статистика</b>"
    )


def build_auto_added_text(group_msg: Dict, rarity: str, added: bool) -> str:
    author = safe_name(group_msg.get("username"), group_msg.get("first_name"))
    username = f"@{group_msg['username']}" if group_msg.get("username") else "без username"
    if added:
        header = "🆕 Автодобавлена новая цитата"
    else:
        header = "♻️ Повтор не добавлен"

    return (
        f"<b>{header}</b>\n\n"
        f"<b>Автор:</b> {html.escape(author)} ({html.escape(username)})\n"
        f"<b>Редкость:</b> {RARITY_LABELS[rarity]}\n\n"
        f"<blockquote>{html.escape(group_msg['text'])}</blockquote>"
    )


def build_stats_text() -> str:
    conn = db_connect()
    cur = conn.cursor()

    cur.execute("SELECT COUNT(*) FROM players")
    players_count = cur.fetchone()[0]

    cur.execute("SELECT COUNT(*) FROM loot_messages")
    loot_count = cur.fetchone()[0]

    cur.execute("SELECT COUNT(*) FROM group_messages")
    group_count = cur.fetchone()[0]

    cur.execute("SELECT COUNT(*) FROM drops")
    drops_count = cur.fetchone()[0]

    cur.execute("SELECT COUNT(*) FROM players WHERE banned = 1")
    banned_count = cur.fetchone()[0]

    conn.close()

    return (
        "<b>📊 Статистика</b>\n\n"
        f"<b>Игроков:</b> {players_count}\n"
        f"<b>Цитат в пуле:</b> {loot_count}\n"
        f"<b>Сообщений группы:</b> {group_count}\n"
        f"<b>Открытий:</b> {drops_count}\n"
        f"<b>Забанено:</b> {banned_count}\n"
        f"<b>Автосохранение:</b> {'включено' if is_auto_save_enabled() else 'выключено'}"
    )


# =========================
# ADMIN
# =========================

def is_admin(user_id: int) -> bool:
    return user_id == ADMIN_ID


def handle_admin_state(user_id: int, text: str, chat_id: int) -> bool:
    state = USER_STATE.get(user_id)

    if state == "await_add_quote":
        parts = text.split("|", 1)
        if len(parts) != 2:
            send_message(
                chat_id,
                "<b>Неверный формат.</b>\n\nОтправь так:\n<code>редкость | текст</code>\n\nПример:\n<code>epic | Очень красивая цитата</code>",
                reply_markup=admin_keyboard()
            )
            return True

        rarity = parts[0].strip().lower()
        msg_text = parts[1].strip()

        if rarity not in RARITY_CHANCES:
            send_message(chat_id, "Редкость: <code>common</code>, <code>rare</code>, <code>epic</code>, <code>legendary</code>", reply_markup=admin_keyboard())
            return True

        added, _ = add_loot_message(msg_text, rarity, source_type="manual", source_user_id=user_id)
        USER_STATE.pop(user_id, None)

        if added:
            send_message(chat_id, f"<b>✅ Цитата добавлена</b>\n\n<b>Редкость:</b> {RARITY_LABELS[rarity]}\n<blockquote>{html.escape(msg_text)}</blockquote>", reply_markup=admin_keyboard())
        else:
            send_message(chat_id, "<b>⚠️ Такая цитата уже есть в базе.</b>", reply_markup=admin_keyboard())
        return True

    if state == "await_ban_user":
        try:
            target_id = int(text.strip())
            set_ban(target_id, 1)
            USER_STATE.pop(user_id, None)
            send_message(chat_id, f"🚫 Пользователь <code>{target_id}</code> забанен.", reply_markup=admin_keyboard())
        except ValueError:
            send_message(chat_id, "Отправь числовой ID.", reply_markup=admin_keyboard())
        return True

    if state == "await_unban_user":
        try:
            target_id = int(text.strip())
            set_ban(target_id, 0)
            USER_STATE.pop(user_id, None)
            send_message(chat_id, f"✅ Пользователь <code>{target_id}</code> разбанен.", reply_markup=admin_keyboard())
        except ValueError:
            send_message(chat_id, "Отправь числовой ID.", reply_markup=admin_keyboard())
        return True

    return False


# =========================
# AUTO ADD
# =========================

def auto_add_message_if_needed() -> None:
    if not is_auto_save_enabled():
        return

    now = int(time.time())
    last_ts = int(get_setting("last_auto_add_ts", "0"))

    if now - last_ts < AUTO_ADD_INTERVAL:
        return

    group_msg = pick_random_group_message_for_loot()
    set_setting("last_auto_add_ts", str(now))

    if group_msg is None:
        return

    rarity = roll_rarity()
    added, _ = add_loot_message(
        text=group_msg["text"],
        rarity=rarity,
        source_type="auto_group",
        source_user_id=group_msg["user_id"]
    )

    mark_group_message_used(group_msg["id"])

    try:
        send_message(ADMIN_ID, build_auto_added_text(group_msg, rarity, added), reply_markup=private_keyboard(is_admin=True))
    except Exception as e:
        print("Не удалось отправить админу ЛС:", e)


# =========================
# HANDLERS
# =========================

def handle_private_message(message: dict) -> None:
    chat_id = message["chat"]["id"]
    from_user = message["from"]
    user_id = from_user["id"]
    username = from_user.get("username")
    first_name = from_user.get("first_name")
    text = (message.get("text") or "").strip()

    player = get_or_create_player(user_id, username, first_name)

    if is_banned(user_id):
        send_message(chat_id, "⛔ Ты заблокирован у бота.")
        return

    if is_admin(user_id) and handle_admin_state(user_id, text, chat_id):
        return

    lower_text = text.lower()

    if lower_text == "/start":
        welcome = (
            "<b>Добро пожаловать в бот цитат</b>\n\n"
            "Нажми <b>🎲 Рандомная цитата</b>, чтобы выбить цитату.\n"
            "В <b>Кабинете</b> хранится твоя статистика."
        )
        send_message(chat_id, welcome, reply_markup=private_keyboard(is_admin=is_admin(user_id)))
        return

    if lower_text in ("👤 кабинет", "кабинет"):
        send_message(chat_id, build_profile_text(player), reply_markup=private_keyboard(is_admin=is_admin(user_id)))
        return

    if lower_text in ("🎲 рандомная цитата", "рандомная цитата", "сооб"):
        loot = get_random_loot()
        if loot is None:
            send_message(chat_id, "Пока в базе нет цитат для выбивания.", reply_markup=private_keyboard(is_admin=is_admin(user_id)))
            return

        save_drop(user_id, loot["id"], loot["rarity"])
        author_name = "Аноним"
        send_quote_result(chat_id, loot["text"], author_name, loot["rarity"], reply_markup=private_keyboard(is_admin=is_admin(user_id)))
        return

    if is_admin(user_id):
        if lower_text == "🛠 админ-панель":
            send_message(chat_id, build_admin_panel_text(), reply_markup=admin_keyboard())
            return

        if lower_text == "➕ добавить цитату":
            USER_STATE[user_id] = "await_add_quote"
            send_message(chat_id, "<b>Отправь цитату в формате:</b>\n<code>редкость | текст</code>", reply_markup=admin_keyboard())
            return

        if lower_text == "⚙️ автосохранение: вкл/выкл":
            status = toggle_auto_save()
            send_message(chat_id, f"<b>Автосохранение сообщений:</b> {'🟢 включено' if status else '🔴 выключено'}", reply_markup=admin_keyboard())
            return

        if lower_text == "🚫 забанить":
            USER_STATE[user_id] = "await_ban_user"
            send_message(chat_id, "Отправь ID пользователя для бана.", reply_markup=admin_keyboard())
            return

        if lower_text == "✅ разбанить":
            USER_STATE[user_id] = "await_unban_user"
            send_message(chat_id, "Отправь ID пользователя для разбана.", reply_markup=admin_keyboard())
            return

        if lower_text == "📊 статистика":
            send_message(chat_id, build_stats_text(), reply_markup=admin_keyboard())
            return

        if lower_text == "🔙 назад":
            USER_STATE.pop(user_id, None)
            send_message(chat_id, "Возврат в главное меню.", reply_markup=private_keyboard(is_admin=True))
            return

    send_message(
        chat_id,
        "Доступные действия:\n• <b>🎲 Рандомная цитата</b>\n• <b>👤 Кабинет</b>",
        reply_markup=private_keyboard(is_admin=is_admin(user_id))
    )


def handle_group_message(message: dict) -> None:
    from_user = message.get("from", {})
    text = message.get("text") or ""

    user_id = from_user.get("id")
    username = from_user.get("username")
    first_name = from_user.get("first_name")

    if not user_id:
        return

    get_or_create_player(user_id, username, first_name)

    if is_banned(user_id):
        return

    chat_id = message["chat"]["id"]
    message_id = message["message_id"]

    if is_auto_save_enabled():
        save_group_message(chat_id, message_id, user_id, username, first_name, text)

    lower_text = text.strip().lower()
    if lower_text in ("🎲 рандомная цитата", "рандомная цитата", "сооб"):
        loot = get_random_loot()
        if loot is None:
            send_message(chat_id, "Пока нет цитат для выбивания.")
            return

        save_drop(user_id, loot["id"], loot["rarity"])
        send_quote_result(chat_id, loot["text"], "Аноним", loot["rarity"])


def handle_message(message: dict) -> None:
    chat_type = message.get("chat", {}).get("type")
    if chat_type == "private":
        handle_private_message(message)
    elif chat_type in ("group", "supergroup"):
        handle_group_message(message)


# =========================
# MAIN
# =========================

def main() -> None:
    init_db()
    print("Бот запущен")
    offset = None

    while True:
        try:
            auto_add_message_if_needed()

            updates = get_updates(offset=offset, timeout=30)
            for update in updates:
                offset = update["update_id"] + 1
                if "message" in update:
                    handle_message(update["message"])

        except Exception as e:
            print("Ошибка:", e)
            time.sleep(3)


if __name__ == "__main__":
    main()