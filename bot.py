import asyncio
import logging
import sqlite3
import csv
import os
from datetime import datetime
from aiogram import Bot, Dispatcher, Router, F
from aiogram.types import Message, ReplyKeyboardMarkup, KeyboardButton, FSInputFile, InlineKeyboardMarkup, InlineKeyboardButton, CallbackQuery
from aiogram.filters import Command, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup

# ==========================================
# 1. SOZLAMALAR VA TOKNLAR
# ==========================================
BOT_TOKEN = "8362935619:AAF06OFR7AwOqOII621O5YtW3sX9Pr3Q6i0"
ADMIN_ID = 7327602083
DB_NAME = "ara_eco.db"

# ==========================================
# 2. MA'LUMOTLAR BAZASI (SQLite)
# ==========================================
def get_db_connection():
    conn = sqlite3.connect(DB_NAME)
    conn.row_factory = sqlite3.Row
    return conn

def init_db():
    try:
        with get_db_connection() as conn:
            cursor = conn.cursor()
            cursor.execute('''
                CREATE TABLE IF NOT EXISTS users (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    telegram_id INTEGER UNIQUE,
                    username TEXT,
                    fullname TEXT,
                    status TEXT DEFAULT 'active',
                    created_at TEXT
                )
            ''')
            cursor.execute('''
                CREATE TABLE IF NOT EXISTS settings (
                    key TEXT PRIMARY KEY,
                    value TEXT
                )
            ''')
            cursor.execute("INSERT OR IGNORE INTO settings (key, value) VALUES ('card_number', 'Hozircha karta kiritilmagan')")
            conn.commit()
    except Exception as e:
        logging.error(f"Baza yaratishda xatolik: {e}")

def update_card(card_details):
    try:
        with get_db_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("INSERT OR REPLACE INTO settings (key, value) VALUES ('card_number', ?)", (card_details,))
            conn.commit()
            return True
    except Exception as e:
        logging.error(f"Kartani yangilashda xatolik: {e}")
        return False

def get_card():
    try:
        with get_db_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT value FROM settings WHERE key = 'card_number'")
            res = cursor.fetchone()
            return res[0] if res else "Hozircha karta kiritilmagan"
    except Exception as e:
        logging.error(f"Kartani olishda xatolik: {e}")
        return "Hozircha karta kiritilmagan"

def add_user(telegram_id, username, fullname):
    try:
        with get_db_connection() as conn:
            cursor = conn.cursor()
            created_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            cursor.execute('''
                INSERT OR IGNORE INTO users (telegram_id, username, fullname, created_at)
                VALUES (?, ?, ?, ?)
            ''', (telegram_id, username, fullname, created_at))
            conn.commit()
            return True
    except Exception as e:
        logging.error(f"Foydalanuvchi qo'shishda xatolik: {e}")
        return False

def get_stats():
    try:
        with get_db_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT COUNT(*) FROM users")
            total = cursor.fetchone()[0]
            cursor.execute("SELECT COUNT(*) FROM users WHERE date(created_at) = date('now')")
            today = cursor.fetchone()[0]
            cursor.execute("SELECT COUNT(*) FROM users WHERE date(created_at) >= date('now', '-7 days')")
            week = cursor.fetchone()[0]
            cursor.execute("SELECT COUNT(*) FROM users WHERE date(created_at) >= date('now', '-30 days')")
            month = cursor.fetchone()[0]
            return {"total": total, "today": today, "week": week, "month": month}
    except Exception as e:
        logging.error(f"Statistika olishda xatolik: {e}")
        return {"total": 0, "today": 0, "week": 0, "month": 0}

def get_last_10_users():
    try:
        with get_db_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT fullname, telegram_id FROM users ORDER BY id DESC LIMIT 10")
            return cursor.fetchall()
    except Exception as e:
        logging.error(f"Oxirgi foydalanuvchilarni olishda xatolik: {e}")
        return []

def get_all_users():
    try:
        with get_db_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT * FROM users")
            return cursor.fetchall()
    except Exception as e:
        logging.error(f"Barcha foydalanuvchilarni olishda xatolik: {e}")
        return []

def search_users(query):
    try:
        with get_db_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT * FROM users WHERE telegram_id = ? OR fullname LIKE ?", (query, f"%{query}%"))
            return cursor.fetchall()
    except Exception as e:
        logging.error(f"Qidiruvda xatolik: {e}")
        return []

def delete_user_by_id(telegram_id):
    try:
        with get_db_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("DELETE FROM users WHERE telegram_id = ?", (telegram_id,))
            conn.commit()
            return cursor.rowcount > 0
    except Exception as e:
        logging.error(f"O'chirishda xatolik: {e}")
        return False

# ==========================================
# 3. STATE-LAR (HOLATLAR) VA KEYBOARDLAR
# ==========================================
class UserStates(StatesGroup):
    waiting_for_name = State()
    waiting_for_sponsor_click = State()

class AdminStates(StatesGroup):
    waiting_for_search = State()
    waiting_for_delete = State()
    waiting_for_broadcast = State()
    waiting_for_card_setup = State()

def get_sponsor_keyboard():
    return ReplyKeyboardMarkup(
        keyboard=[[KeyboardButton(text="🌳 ARA.eco ga homiylik qilish")]],
        resize_keyboard=True,
        one_time_keyboard=True
    )

def get_admin_inline_keyboard():
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="👥 Barcha foydalanuvchilar", callback_data="admin_users"),
                InlineKeyboardButton(text="🔍 Qidirish", callback_data="admin_search")
            ],
            [
                InlineKeyboardButton(text="💳 Karta sozlash", callback_data="admin_setcard"),
                InlineKeyboardButton(text="🗑 O'chirish", callback_data="admin_delete")
            ],
            [
                InlineKeyboardButton(text="📢 Xabar yuborish (Broadcast)", callback_data="admin_broadcast"),
                InlineKeyboardButton(text="📊 CSV Eksport", callback_data="admin_export")
            ]
        ]
    )

# ==========================================
# 4. ROUTERLARNI SOZLASH
# ==========================================
user_router = Router()
admin_router = Router()

@admin_router.message(lambda msg: msg.from_user.id != ADMIN_ID)
async def non_admin_access(message: Message):
    return 

@admin_router.callback_query(lambda call: call.from_user.id != ADMIN_ID)
async def non_admin_callback_access(call: CallbackQuery):
    await call.answer("Siz admin emassiz!", show_alert=True)

# ==========================================
# 5. USER INTERFEYSI (Foydalanuvchi qismi)
# ==========================================
@user_router.message(CommandStart())
async def cmd_start(message: Message, state: FSMContext):
    try:
        await message.answer("🌳 ARA.eco botiga xush kelibsiz.\n\nIsm va familiyangizni kiriting.")
        await state.set_state(UserStates.waiting_for_name)
    except Exception as e:
        logging.error(f"Startda xatolik: {e}")

@user_router.message(UserStates.waiting_for_name)
async def process_name(message: Message, state: FSMContext):
    try:
        if not message.text:
            await message.answer("Iltimos, ism va familiyangizni matn ko'rinishida yozing.")
            return
        await state.update_data(fullname=message.text)
        await message.answer("Rahmat! Endi quyidagi tugma orqali arizangizni tasdiqlang:", reply_markup=get_sponsor_keyboard())
        await state.set_state(UserStates.waiting_for_sponsor_click)
    except Exception as e:
        logging.error(f"Ism qabul qilishda xatolik: {e}")

@user_router.message(UserStates.waiting_for_sponsor_click, F.text == "🌳 ARA.eco ga homiylik qilish")
async def process_sponsor(message: Message, state: FSMContext):
    try:
        user_data = await state.get_data()
        fullname = user_data.get("fullname")
        telegram_id = message.from_user.id
        username = f"@{message.from_user.username}" if message.from_user.username else "Mavjud emas"
        sana = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

        add_user(telegram_id=telegram_id, username=username, fullname=fullname)

        success_text = (
            "🎉 Tabriklaymiz!\n\n"
            "Sizning homiylik arizangiz muvaffaqiyatli qabul qilindi.\n"
            "ARA.eco daraxt ekish loyihasiga qo'shilganingiz uchun rahmat.\n"
            "Yaqin vaqt ichida administrator siz bilan bog'lanadi.\n\n"
            "💚 Har bir homiylik yangi daraxt ekilishiga yordam beradi."
        )
        await message.answer(success_text)

        card_info = get_card()
        donation_text = (
            "🌳 **ARA.eco daraxtlar uchun donat (Xayriya)**\n\n"
            "Loyiha rivojiga ixtiyoriy ravishda hissa qo'shishni istasangiz, "
            "quyidagi karta raqamiga donat qilishingiz mumkin (Hohishiy):\n\n"
            f"💳 **Karta raqam:** `{card_info}`\n\n"
            "Yuborilgan har bir mablag' yangi nihollar ekishga sarflanadi! 🌿"
        )
        await message.answer(donation_text, parse_mode="Markdown")
        await state.clear()

        admin_text = (
            f"🆕 **Yangi homiy**\n\n"
            f"👤 Ism: {fullname}\n"
            f"🆔 Telegram ID: {telegram_id}\n"
            f"📛 Username: {username}\n"
            f"📅 Sana: {sana}"
        )
        await message.bot.send_message(chat_id=ADMIN_ID, text=admin_text)
    except Exception as e:
        logging.error(f"Tasdiqlashda xatolik: {e}")

# ==========================================
# 6. ADMIN PANEL VA INLINE TUGMALAR
# ==========================================
@admin_router.message(Command("admin"))
async def admin_panel(message: Message):
    try:
        stats = get_stats()
        last_users = get_last_10_users()
        last_users_text = "".join([f"{i}. {u['fullname']} ({u['telegram_id']})\n" for i, u in enumerate(last_users, 1)])
        current_card = get_card()
        
        text = (
            f"📊 **Statistika**\n\n"
            f"👥 Qabul qilingan foydalanuvchilar soni: {stats['total']} ta\n"
            f"📅 Bugungi foydalanuvchilar: {stats['today']} ta\n"
            f"📅 Shu hafta: {stats['week']} ta\n"
            f"📅 Shu oy: {stats['month']} ta\n\n"
            f"💳 **Hozirgi karta raqam:** `{current_card}`\n\n"
            f"**Oxirgi 10 ta foydalanuvchi:**\n"
            f"{last_users_text if last_users_text else 'Hozircha foydalanuvchilar yoʻq.'}\n"
            f"Bosqarish uchun quyidagi tugmalardan foydalaning:"
        )
        await message.answer(text, parse_mode="Markdown", reply_markup=get_admin_inline_keyboard())
    except Exception as e:
        logging.error(f"Admin panel xatoligi: {e}")

# Inline Tugmalar uchun ishlovchilar (Callbacks)
@admin_router.callback_query(F.data == "admin_users")
async def callback_users(call: CallbackQuery):
    try:
        users = get_all_users()
        if not users:
            await call.message.answer("Foydalanuvchilar topilmadi.")
            await call.answer()
            return
        text = "👥 **Barcha foydalanuvchilar ro'yxati:**\n\n"
        for u in users:
            text += f"ID: {u['telegram_id']} | {u['fullname']} | {u['username']}\n"
            if len(text) > 3500:
                await call.message.answer(text)
                text = ""
        if text:
            await call.message.answer(text)
        await call.answer()
    except Exception as e:
        logging.error(f"Callback users xatolik: {e}")

@admin_router.callback_query(F.data == "admin_search")
async def callback_search(call: CallbackQuery, state: FSMContext):
    await call.message.answer("🔍 Qidirish uchun Telegram ID yoki Ism kiriting:")
    await state.set_state(AdminStates.waiting_for_search)
    await call.answer()

@admin_router.message(AdminStates.waiting_for_search)
async def process_search(message: Message, state: FSMContext):
    try:
        results = search_users(message.text)
        if not results:
            await message.answer("Hech narsa topilmadi.")
        else:
            text = "🔍 **Qidiruv natijalari:**\n\n"
            for u in results:
                text += f"🆔 ID: {u['telegram_id']}\n👤 Ism: {u['fullname']}\n📛 Username: {u['username']}\n📅 Sana: {u['created_at']}\n\n"
            await message.answer(text)
        await state.clear()
    except Exception as e:
        logging.error(f"Search xatoligi: {e}")

@admin_router.callback_query(F.data == "admin_setcard")
async def callback_setcard(call: CallbackQuery, state: FSMContext):
    await call.message.answer("💳 Yangi karta raqami va egasining ismini kiriting (Masalan: `8600123456789012 - Amirbek R.`):")
    await state.set_state(AdminStates.waiting_for_card_setup)
    await call.answer()

@admin_router.message(AdminStates.waiting_for_card_setup)
async def process_card_setup(message: Message, state: FSMContext):
    try:
        if update_card(message.text):
            await message.answer(f"✅ Karta muvaffaqiyatli o'zgartirildi!\n`{message.text}`", parse_mode="Markdown")
        else:
            await message.answer("❌ Kartani saqlashda xatolik yuz berdi.")
        await state.clear()
    except Exception as e:
        logging.error(f"Karta sozlashda xatolik: {e}")

@admin_router.callback_query(F.data == "admin_delete")
async def callback_delete(call: CallbackQuery, state: FSMContext):
    await call.message.answer("🗑 O'chirilishi kerak bo'lgan foydalanuvchining Telegram ID sini kiriting:")
    await state.set_state(AdminStates.waiting_for_delete)
    await call.answer()

@admin_router.message(AdminStates.waiting_for_delete)
async def process_delete(message: Message, state: FSMContext):
    try:
        if delete_user_by_id(message.text):
            await message.answer("Foydalanuvchi muvaffaqiyatli o'chirildi.")
        else:
            await message.answer("Foydalanuvchi topilmadi.")
        await state.clear()
    except Exception as e:
        logging.error(f"Delete xatoligi: {e}")

@admin_router.callback_query(F.data == "admin_broadcast")
async def callback_broadcast(call: CallbackQuery, state: FSMContext):
    await call.message.answer("📢 Barcha foydalanuvchilarga yuboriladigan xabarni kiriting:")
    await state.set_state(AdminStates.waiting_for_broadcast)
    await call.answer()

@admin_router.message(AdminStates.waiting_for_broadcast)
async def process_broadcast(message: Message, state: FSMContext):
    try:
        users = get_all_users()
        count = 0
        for u in users:
            try:
                await message.bot.send_message(chat_id=u['telegram_id'], text=message.text)
                count += 1
            except Exception:
                continue
        await message.answer(f"Xabar {count} ta foydalanuvchiga muvaffaqiyatli yuborildi.")
        await state.clear()
    except Exception as e:
        logging.error(f"Broadcast xatoligi: {e}")

@admin_router.callback_query(F.data == "admin_export")
async def callback_export(call: CallbackQuery):
    try:
        users = get_all_users()
        file_path = "users.csv"
        with open(file_path, mode='w', newline='', encoding='utf-8') as file:
            writer = csv.writer(file)
            writer.writerow(['ID', 'Telegram ID', 'Username', 'Fullname', 'Status', 'Created At'])
            for user in users:
                writer.writerow([user['id'], user['telegram_id'], user['username'], user['fullname'], user['status'], user['created_at']])
        
        if os.path.exists(file_path):
            await call.message.answer_document(FSInputFile(file_path), caption="📊 Barcha homiylar bazasi CSV formatda.")
            os.remove(file_path)
        await call.answer()
    except Exception as e:
        logging.error(f"Export xatoligi: {e}")

# ==========================================
# 7. BOTNI ISHGA TUSHIRISH (MAIN)
# ==========================================
async def main():
    logging.basicConfig(level=logging.INFO)
    init_db()
    
    bot = Bot(token=BOT_TOKEN)
    dp = Dispatcher()

    dp.include_router(admin_router)
    dp.include_router(user_router)

    print("ARA.eco boti muvaffaqiyatli ishga tushdi...")
    try:
        await bot.delete_webhook(drop_pending_updates=True)
        await dp.start_polling(bot)
    except Exception as e:
        print(f"Xatolik: {e}")

if __name__ == "__main__":
    asyncio.run(main())