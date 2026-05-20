import random
import os
import asyncio
import json
from datetime import datetime, timedelta

from telegram import Update
from telegram.ext import (
    Application,
    CommandHandler,
    ContextTypes,
    MessageHandler,
    filters,
    PollAnswerHandler,
)
import mysql.connector
from mysql.connector import Error

# ===================== SOZLAMALAR =====================
BOT_TOKEN = os.environ.get("BOT_TOKEN")
if not BOT_TOKEN:
    raise ValueError("❌ BOT_TOKEN environment variable o'rnatilmagan! fly secrets set BOT_TOKEN='...' buyrug'ini ishlating.")

ADMIN_IDS = [8159980210, 7529387516]  # Barcha adminlar ro'yxati
TIMEZONE = 5

QUIZ_FILES = {
    "falsafa": "quiz.txt",
    "fizika": "quiz1.txt",
    "ingliz": "quiz2.txt",
    "lotin": "quiz3.txt",
    "informatika": "quiz4.txt",
}

# ===================== MySQL ULANISH =====================
DB_CONFIG = {
    "host":     os.environ.get("MYSQLHOST") or os.environ.get("MYSQL_HOST", "localhost"),
    "user":     os.environ.get("MYSQLUSER") or os.environ.get("MYSQL_USER", "root"),
    "password": os.environ.get("MYSQLPASSWORD") or os.environ.get("MYSQL_ROOT_PASSWORD", ""),
    "database": os.environ.get("MYSQLDATABASE") or os.environ.get("MYSQL_DATABASE", "railway"),
    "port":     int(os.environ.get("MYSQLPORT") or os.environ.get("MYSQL_PORT", 3306)),
}

def get_connection():
    """MySQL ga ulanish qaytaradi."""
    return mysql.connector.connect(**DB_CONFIG)

def init_db():
    """Jadvallar mavjud bo'lmasa, yaratib qo'yadi."""
    conn = get_connection()
    cursor = conn.cursor()

    # Reyting jadvali (avvalgi)
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS rating (
            user_id   BIGINT       NOT NULL,
            fan       VARCHAR(50)  NOT NULL,
            name      VARCHAR(255) NOT NULL,
            correct   INT          NOT NULL DEFAULT 0,
            PRIMARY KEY (user_id, fan)
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
    """)

    # ✅ YANGI: Xato javoblar jadvali
    # Har bir foydalanuvchi, har bir fan uchun xato savollar indekslari saqlanadi
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS wrong_answers (
            user_id        BIGINT       NOT NULL,
            fan            VARCHAR(50)  NOT NULL,
            question_index INT          NOT NULL,
            PRIMARY KEY (user_id, fan, question_index)
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
    """)

    conn.commit()
    cursor.close()
    conn.close()

# ===================== XATO SAVOLLAR (MySQL) =====================

def add_wrong_answer(user_id: int, fan: str, question_index: int):
    """Foydalanuvchining xato savolini bazaga qo'shadi."""
    try:
        conn = get_connection()
        cursor = conn.cursor()
        cursor.execute("""
            INSERT IGNORE INTO wrong_answers (user_id, fan, question_index)
            VALUES (%s, %s, %s)
        """, (user_id, fan, question_index))
        conn.commit()
        cursor.close()
        conn.close()
    except Error as e:
        print(f"[add_wrong_answer xato] {e}")


def remove_wrong_answer(user_id: int, fan: str, question_index: int):
    """Foydalanuvchi to'g'ri javob berganda xato savolni bazadan o'chiradi."""
    try:
        conn = get_connection()
        cursor = conn.cursor()
        cursor.execute("""
            DELETE FROM wrong_answers
            WHERE user_id = %s AND fan = %s AND question_index = %s
        """, (user_id, fan, question_index))
        conn.commit()
        cursor.close()
        conn.close()
    except Error as e:
        print(f"[remove_wrong_answer xato] {e}")


def get_wrong_answer_indices(user_id: int, fan: str) -> list:
    """Foydalanuvchining berilgan fandagi xato savol indekslarini qaytaradi."""
    try:
        conn = get_connection()
        cursor = conn.cursor()
        cursor.execute("""
            SELECT question_index FROM wrong_answers
            WHERE user_id = %s AND fan = %s
            ORDER BY question_index
        """, (user_id, fan))
        rows = cursor.fetchall()
        cursor.close()
        conn.close()
        return [r[0] for r in rows]
    except Error as e:
        print(f"[get_wrong_answer_indices xato] {e}")
        return []

# ===================== REYTING (MySQL) =====================
def load_rating():
    try:
        conn = get_connection()
        cursor = conn.cursor(dictionary=True)
        cursor.execute("SELECT user_id, fan, name, correct FROM rating")
        rows = cursor.fetchall()
        cursor.close()
        conn.close()

        data = {}
        for row in rows:
            fan    = row["fan"]
            uid    = str(row["user_id"])
            name   = row["name"]
            correct = row["correct"]
            data.setdefault(fan, {})[uid] = {"name": name, "correct": correct}
        return data

    except Error as e:
        print(f"[MySQL load_rating xato] {e}")
        return {}

def save_rating(data):
    try:
        conn = get_connection()
        cursor = conn.cursor()
        for fan, users in data.items():
            for uid_str, info in users.items():
                cursor.execute("""
                    INSERT INTO rating (user_id, fan, name, correct)
                    VALUES (%s, %s, %s, %s)
                    ON DUPLICATE KEY UPDATE
                        name    = VALUES(name),
                        correct = VALUES(correct)
                """, (int(uid_str), fan, info["name"], info["correct"]))
        conn.commit()
        cursor.close()
        conn.close()

    except Error as e:
        print(f"[MySQL save_rating xato] {e}")

rating_data = {}

# ===================== VAQT =====================
def now_time():
    return (datetime.utcnow() + timedelta(hours=TIMEZONE)).strftime("%Y-%m-%d %H:%M:%S")

# ===================== ADMIN LOG =====================
async def log_user_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    logged = context.bot_data.setdefault("logged_users", set())

    if user.id in logged:
        return

    logged.add(user.id)
    username = f"@{user.username}" if user.username else "yo'q"

    text = (
        "🚀 YANGI FOYDALANUVCHI\n\n"
        f"👤 {user.full_name}\n"
        f"🔗 {username}\n"
        f"🆔 {user.id}\n"
        f"🕒 {now_time()}"
    )
    for admin_id in ADMIN_IDS:
        try:
            await context.bot.send_message(chat_id=admin_id, text=text)
        except:
            pass

async def log_quiz_start(update: Update, context: ContextTypes.DEFAULT_TYPE, quiz_name: str):
    user = update.effective_user
    username = f"@{user.username}" if user.username else "yo'q"

    text = (
        "🧠 TEST BOSHLANDI\n\n"
        f"👤 {user.full_name}\n"
        f"🔗 {username}\n"
        f"🆔 {user.id}\n"
        f"📘 {quiz_name}\n"
        f"🕒 {now_time()}"
    )
    for admin_id in ADMIN_IDS:
        try:
            await context.bot.send_message(chat_id=admin_id, text=text)
        except:
            pass

# ===================== QUIZ O'QISH =====================
def parse_quiz_txt(filename):
    quizzes = []
    if not os.path.exists(filename):
        return quizzes

    with open(filename, encoding="utf-8") as f:
        lines = [l.strip() for l in f if l.strip()]

    i = 0
    while i + 5 < len(lines):
        q = lines[i]
        opts = lines[i + 1:i + 5]
        ans = lines[i + 5]

        if ans.isdigit() and 1 <= int(ans) <= 4:
            quizzes.append((q, opts, int(ans) - 1))
            i += 6
        else:
            i += 1

    return quizzes

QUIZZES = {k: parse_quiz_txt(v) for k, v in QUIZ_FILES.items()}

# ===================== START =====================
async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await log_user_start(update, context)

    await update.message.reply_text(
        "👋 <b>Xush kelibsiz!</b>\n"
        "Qaysi fandan test ishlaysiz?\n\n"
        "📚 <b>Fanlar</b>\n"
        "┌ /fizika — Fizika testlari\n"
        "├ /informatika — Informatika testlar\n"
        "├ /ingliz — Ingliz tili testlari\n"
        "└ /lotin — Lotin tili testlari\n\n"
        "⚙️ <b>Boshqaruv</b>\n"
        "┌ N-savoldan boshlash\n"
        "├   <i>Masalan: /fizika 24</i>\n"
        "├ /fizika xatolar — Faqat xato savollar\n"
        "├ /stop — Testni to'xtatish\n"
        "└ /reyting — Natijalar jadvali\n\n"
        "💡 <i>/reyting — nechinchi o'rinda turganingizni ko'ring!</i>",
        parse_mode="HTML"
    )

# ===================== QUIZ =====================
async def quiz_from(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """
    /fizika          → fizika fanidan 1-savoldan boshlab test
    /fizika 24       → fizika fanidan 24-savoldan boshlab test
    /fizika xatolar  → faqat avval xato qilingan savollar
    """
    chat_id = update.effective_chat.id
    user = update.effective_user
    parts = update.message.text.split()
    command = parts[0][1:]  # /fizika → fizika

    if command not in QUIZZES or not QUIZZES[command]:
        await update.message.reply_text("❌ Savollar yo'q")
        return

    total = len(QUIZZES[command])

    # ── "xatolar" rejimi ──────────────────────────────────────────
    if len(parts) >= 2 and parts[1].lower() == "xatolar":
        wrong_indices = get_wrong_answer_indices(user.id, command)

        if not wrong_indices:
            await update.message.reply_text(
                f"✅ Siz {command.upper()} fanidan xato qilmadingiz yoki xatolar allaqachon to'g'rilandi!"
            )
            return

        context.bot_data.setdefault("games", {})
        context.bot_data["games"][chat_id] = {
            "index": 0,
            "quiz_key": command,
            "players": {},
            "active": True,
            "current_poll": None,
            # Xatolar rejimida faqat bu indekslar ishlatiladi
            "wrong_mode": True,
            "wrong_indices": wrong_indices.copy(),
            "wrong_user_id": user.id,
        }

        await update.message.reply_text(
            f"🔁 <b>{command.upper()} — XATO SAVOLLAR</b>\n"
            f"Jami {len(wrong_indices)} ta xato savol qayta beriladi.\n"
            f"To'g'ri javob berganingizda savol xatolar ro'yxatidan o'chiriladi!",
            parse_mode="HTML"
        )
        await log_quiz_start(update, context, f"{command} (xatolar rejimi, {len(wrong_indices)} savol)")
        await send_question(chat_id, context)
        return

    # ── Oddiy rejim (N-savoldan yoki boshidan) ────────────────────
    start_index = 0
    if len(parts) >= 2 and parts[1].isdigit():
        n = int(parts[1])
        if 1 <= n <= total:
            start_index = n - 1
        else:
            await update.message.reply_text(
                f"⚠️ {command} fanida {total} ta savol bor.\n"
                f"Iltimos 1 dan {total} gacha raqam kiriting."
            )
            return

    context.bot_data.setdefault("games", {})
    context.bot_data["games"][chat_id] = {
        "index": start_index,
        "quiz_key": command,
        "players": {},
        "active": True,
        "current_poll": None,
        "wrong_mode": False,
    }

    if start_index > 0:
        await update.message.reply_text(
            f"📘 {command.upper()} — {start_index + 1}-savoldan boshlanmoqda..."
        )
    await log_quiz_start(update, context, f"{command} (savol #{start_index + 1})")
    await send_question(chat_id, context)

# ===================== SAVOL YUBORISH =====================
async def send_question(chat_id, context):
    game = context.bot_data["games"].get(chat_id)
    if not game or not game["active"]:
        return

    quiz_list = QUIZZES[game["quiz_key"]]

    # ── Xatolar rejimida indekslar ro'yxatidan olamiz ─────────────
    if game.get("wrong_mode"):
        wrong_indices = game["wrong_indices"]
        if game["index"] >= len(wrong_indices):
            await finish_quiz(chat_id, context)
            return

        real_index = wrong_indices[game["index"]]
        q, opts, correct = quiz_list[real_index]
    else:
        if game["index"] >= len(quiz_list):
            await finish_quiz(chat_id, context)
            return
        real_index = game["index"]
        q, opts, correct = quiz_list[real_index]

    while True:
        try:
            mixed = list(enumerate(opts))
            random.shuffle(mixed)

            options = [o for _, o in mixed]
            correct_new = next(i for i, (idx, _) in enumerate(mixed) if idx == correct)

            msg = await context.bot.send_poll(
                chat_id=chat_id,
                question=q,
                options=options,
                type="quiz",
                correct_option_id=correct_new,
                is_anonymous=False,
            )

            game["current_poll"] = {
                "poll_id": msg.poll.id,
                "correct": correct_new,
                "answered": set(),
                "real_index": real_index,      # Asl savol indeksi (bazada ishlatiladi)
                "original_correct": correct,   # Aralashtirishdan oldingi to'g'ri javob
            }
            return

        except Exception as e:
            print(f"[send_question xato] {e}")
            game["index"] += 1
            await asyncio.sleep(0.3)

            # Xatolar rejimida keyingi xato savolga o'tamiz
            if game.get("wrong_mode"):
                wrong_indices = game["wrong_indices"]
                if game["index"] >= len(wrong_indices):
                    await finish_quiz(chat_id, context)
                    return
                real_index = wrong_indices[game["index"]]
                q, opts, correct = quiz_list[real_index]
            else:
                if game["index"] >= len(quiz_list):
                    await finish_quiz(chat_id, context)
                    return
                real_index = game["index"]
                q, opts, correct = quiz_list[real_index]

# ===================== JAVOB =====================
async def handle_poll_answer(update: Update, context: ContextTypes.DEFAULT_TYPE):
    pa = update.poll_answer
    user = pa.user

    for chat_id, game in context.bot_data.get("games", {}).items():
        if not game["active"]:
            continue

        cur = game["current_poll"]
        if pa.poll_id != cur["poll_id"]:
            continue

        if user.id in cur["answered"]:
            return

        cur["answered"].add(user.id)

        players = game["players"]
        players.setdefault(user.id, {
            "name": user.full_name,
            "answered": 0,
            "correct": 0
        })

        players[user.id]["answered"] += 1
        fan = game["quiz_key"]
        real_index = cur["real_index"]
        is_correct = pa.option_ids[0] == cur["correct"]

        if is_correct:
            players[user.id]["correct"] += 1
            # ✅ To'g'ri javob: xatolar ro'yxatidan o'chirish
            remove_wrong_answer(user.id, fan, real_index)
            # Xatolar rejimida ro'yxatdan ham olib tashlaymiz (live)
            if game.get("wrong_mode") and real_index in game.get("wrong_indices", []):
                game["wrong_indices"].remove(real_index)
        else:
            # ❌ Xato javob: bazaga qo'shamiz (allaqachon bo'lsa IGNORE qiladi)
            add_wrong_answer(user.id, fan, real_index)

        game["index"] += 1
        await send_question(chat_id, context)
        return

# ===================== FINISH =====================
async def finish_quiz(chat_id, context):
    game = context.bot_data["games"].get(chat_id)
    if not game:
        return

    game["active"] = False
    players = game["players"]
    quiz_key = game["quiz_key"]
    wrong_mode = game.get("wrong_mode", False)

    if wrong_mode:
        total_q = len(game.get("wrong_indices", [])) + sum(p["answered"] for p in players.values())
        # Aslidagi xato savollar soni
        total_q = sum(p["answered"] for p in players.values()) if players else 0
    else:
        total_q = len(QUIZZES[quiz_key])

    if not players:
        await context.bot.send_message(chat_id, "🏁 Test tugadi. Hech kim javob bermadi.")
        return

    ranked = sorted(players.values(), key=lambda p: p["correct"], reverse=True)
    medals = ["🥇", "🥈", "🥉"]

    mode_text = "XATO SAVOLLAR" if wrong_mode else quiz_key.upper()
    text = f"🏁 {mode_text} NATIJA\n\n"
    for i, p in enumerate(ranked):
        medal = medals[i] if i < 3 else f"{i + 1}."
        text += f"{medal} {p['name']} — {p['correct']}/{p['answered']}\n"

    if wrong_mode:
        # Qancha xato qolganini ko'rsatamiz
        for uid, p in players.items():
            remaining = get_wrong_answer_indices(uid, quiz_key)
            if remaining:
                text += f"\n⚠️ Hali {len(remaining)} ta xato savol qoldi. /{'_'.join([quiz_key, 'xatolar'])} deb qayta ishlang."
            else:
                text += f"\n🎉 Barcha xatolar to'g'rilandi!"
        # Telegram uchun buyruq formati
        text = text.replace(f"/{quiz_key}_xatolar", f"/{quiz_key} xatolar")

    await context.bot.send_message(chat_id, text)
    for admin_id in ADMIN_IDS:
        try:
            await context.bot.send_message(chat_id=admin_id, text=text)
        except:
            pass

    # Faqat oddiy rejimda reytingga yozamiz
    if not wrong_mode:
        current = load_rating()
        if quiz_key not in current:
            current[quiz_key] = {}

        for uid, p in players.items():
            uid_str = str(uid)
            if uid_str not in current[quiz_key]:
                current[quiz_key][uid_str] = {"name": p["name"], "correct": 0}
            current[quiz_key][uid_str]["correct"] += p["correct"]
            current[quiz_key][uid_str]["name"] = p["name"]

        save_rating(current)

        global rating_data
        rating_data = current

# ===================== REYTING =====================
async def show_rating(update: Update, context: ContextTypes.DEFAULT_TYPE):
    current = load_rating()

    if not current:
        await update.message.reply_text("Reyting yo'q")
        return

    fans = list(current.keys())

    all_users = set()
    for fan in fans:
        all_users.update(current[fan].keys())

    user_data = {}
    for uid in all_users:
        name = None
        fan_scores = {}
        total = 0
        for fan in fans:
            if uid in current[fan]:
                if name is None:
                    name = current[fan][uid]["name"]
                score = current[fan][uid]["correct"]
                fan_scores[fan] = score
                total += score
            else:
                fan_scores[fan] = None
        user_data[uid] = {"name": name or "?", "scores": fan_scores, "total": total}

    ranked = sorted(user_data.items(), key=lambda x: x[1]["total"], reverse=True)

    medals = ["🥇", "🥈", "🥉"]

    text = "🏆 UMUMIY REYTING\n\n"
    text += "O'rin Ism".ljust(12)
    for fan in fans:
        text += fan[:6].ljust(8)
    text += "Jami\n"
    text += "-" * (12 + len(fans) * 8 + 5) + "\n"

    for i, (uid, d) in enumerate(ranked):
        medal = medals[i] if i < 3 else f"{i + 1}."
        prefix = f"{medal} {d['name']}"
        row = prefix[:19].ljust(12)
        for fan in fans:
            s = d["scores"][fan]
            row += (str(s) if s is not None else "-").ljust(8)
        row += str(d["total"])
        text += row + "\n"

    await update.message.reply_text(f"<pre>{text}</pre>", parse_mode="HTML")

# ===================== ADMIN → USER SMS =====================
async def admin_send_sms(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.effective_user.id not in ADMIN_IDS:
        return

    if len(context.args) < 2:
        await update.message.reply_text("/sms USER_ID xabar")
        return

    try:
        uid = int(context.args[0])
    except:
        await update.message.reply_text("USER_ID noto'g'ri")
        return

    msg = " ".join(context.args[1:])
    try:
        await context.bot.send_message(chat_id=uid, text=f"📩 Admin:\n{msg}")
        await update.message.reply_text("✅ Yuborildi")
    except:
        await update.message.reply_text("❌ Yuborilmadi")

# ===================== STOP =====================
async def stop(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await finish_quiz(update.effective_chat.id, context)

# ===================== RUN =====================
def main():
    init_db()  # Jadvallar yaratiladi (wrong_answers ham)

    global rating_data
    rating_data = load_rating()

    app = Application.builder().token(BOT_TOKEN).build()

    app.add_handler(CommandHandler("start", start))
    for c in QUIZ_FILES:
        app.add_handler(CommandHandler(c, quiz_from))

    app.add_handler(CommandHandler("sms", admin_send_sms))
    app.add_handler(CommandHandler("stop", stop))
    app.add_handler(CommandHandler("reyting", show_rating))
    app.add_handler(PollAnswerHandler(handle_poll_answer))

    app.run_polling()

if __name__ == "__main__":
    main()
