import asyncio
import logging
import sqlite3
import random
from datetime import datetime, date
from contextlib import closing
from enum import Enum
from typing import Tuple, Optional
from aiogram import Bot, Dispatcher, types, F
from aiogram.filters import Command, CommandStart
from aiogram.types import (
    InlineKeyboardMarkup, 
    InlineKeyboardButton,
    ReplyKeyboardMarkup,
    KeyboardButton,
    ReplyKeyboardRemove
)
from aiogram.enums import ParseMode
from aiogram.fsm.state import State, StatesGroup
from aiogram.fsm.context import FSMContext
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.client.default import DefaultBotProperties

# ================= CONFIG =================
BOT_TOKEN = "8548793841:AAHYanSb22GH1kf8V_1V7a2506KQq58_gMJ4"  # هذا التوكن الخاص بك
ADMIN_ID = 1557685494  # ID الخاص بك كمالك للبوت
DB_NAME = "game_bot.db"
BOT_COMMISSION_RATE = 0.10  # 10% عمولة للبوت
MIN_BET = 5  # الحد الأدنى للرهان
MIN_WITHDRAWAL = 100  # الحد الأدنى للسحب

logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)

# ================= ENUMS =================
class GameType(Enum):
    TIC_TAC_TOE = "تيك تاك تو"
    ROCK_PAPER_SCISSORS = "حجر ورقة مقص"

class TransactionType(Enum):
    DEPOSIT = "deposit"
    WITHDRAWAL = "withdrawal"
    BET = "bet"
    WIN = "win"
    LOSS = "loss"
    COMMISSION = "commission"
    BONUS = "bonus"

# ================= STATES =================
class GameStates(StatesGroup):
    waiting_for_bet = State()
    waiting_for_opponent = State()
    playing_tic_tac_toe = State()
    playing_rps = State()
    waiting_withdrawal = State()

class AdminStates(StatesGroup):
    waiting_user_id = State()
    waiting_amount = State()
    waiting_operation = State()

# ================= DATABASE =================
def get_db_connection():
    """الحصول على اتصال بقاعدة البيانات"""
    conn = sqlite3.connect(DB_NAME, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    return conn

def init_db():
    """تهيئة قاعدة البيانات"""
    with closing(get_db_connection()) as conn:
        cursor = conn.cursor()
        
        # جدول المستخدمين
        cursor.execute("""
        CREATE TABLE IF NOT EXISTS users (
            user_id INTEGER PRIMARY KEY,
            username TEXT,
            first_name TEXT,
            balance INTEGER DEFAULT 0,
            total_wins INTEGER DEFAULT 0,
            total_losses INTEGER DEFAULT 0,
            total_bets INTEGER DEFAULT 0,
            total_deposits INTEGER DEFAULT 0,
            total_withdrawals INTEGER DEFAULT 0,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            last_active TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
        """)
        
        # جدول الحركات المالية
        cursor.execute("""
        CREATE TABLE IF NOT EXISTS transactions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER,
            amount INTEGER,
            type TEXT,
            description TEXT,
            status TEXT DEFAULT 'completed',
            reference_id TEXT,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (user_id) REFERENCES users (user_id)
        )
        """)
        
        # جدول المباريات
        cursor.execute("""
        CREATE TABLE IF NOT EXISTS games (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            game_id TEXT UNIQUE,
            game_type TEXT,
            player1_id INTEGER,
            player2_id INTEGER,
            bet_amount INTEGER,
            winner_id INTEGER,
            status TEXT DEFAULT 'waiting',
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            finished_at TIMESTAMP,
            FOREIGN KEY (player1_id) REFERENCES users (user_id),
            FOREIGN KEY (player2_id) REFERENCES users (user_id),
            FOREIGN KEY (winner_id) REFERENCES users (user_id)
        )
        """)
        
        # جدول السحوبات
        cursor.execute("""
        CREATE TABLE IF NOT EXISTS withdrawals (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER,
            amount INTEGER,
            status TEXT DEFAULT 'pending',
            gift_type TEXT,
            gift_details TEXT,
            processed_by INTEGER,
            processed_at TIMESTAMP,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (user_id) REFERENCES users (user_id),
            FOREIGN KEY (processed_by) REFERENCES users (user_id)
        )
        """)
        
        conn.commit()

def register_user(user: types.User):
    """تسجيل مستخدم جديد"""
    with closing(get_db_connection()) as conn:
        cursor = conn.cursor()
        cursor.execute("""
        INSERT OR IGNORE INTO users 
        (user_id, username, first_name, balance) 
        VALUES (?, ?, ?, 0)
        """, (user.id, user.username, user.first_name))
        conn.commit()

def get_user_stats(user_id: int):
    """الحصول على إحصائيات المستخدم"""
    with closing(get_db_connection()) as conn:
        cursor = conn.cursor()
        cursor.execute("""
        SELECT balance, total_wins, total_losses, total_bets,
               total_deposits, total_withdrawals
        FROM users 
        WHERE user_id = ?
        """, (user_id,))
        return cursor.fetchone()

def update_balance(
    user_id: int, 
    amount: int, 
    trans_type: str, 
    description: str = "",
    reference_id: str = None
):
    """تحديث رصيد المستخدم وتسجيل الحركة"""
    with closing(get_db_connection()) as conn:
        cursor = conn.cursor()
        
        # تحديث الرصيد
        cursor.execute(
            "UPDATE users SET balance = balance + ? WHERE user_id = ?",
            (amount, user_id)
        )
        
        # تحديث الإحصائيات بناءً على نوع الحركة
        if trans_type == TransactionType.DEPOSIT.value:
            cursor.execute(
                "UPDATE users SET total_deposits = total_deposits + ? WHERE user_id = ?",
                (amount, user_id)
            )
        elif trans_type == TransactionType.WITHDRAWAL.value:
            cursor.execute(
                "UPDATE users SET total_withdrawals = total_withdrawals + ? WHERE user_id = ?",
                (amount, user_id)
            )
        elif trans_type == TransactionType.WIN.value:
            cursor.execute(
                "UPDATE users SET total_wins = total_wins + 1 WHERE user_id = ?",
                (user_id,)
            )
        elif trans_type == TransactionType.LOSS.value:
            cursor.execute(
                "UPDATE users SET total_losses = total_losses + 1 WHERE user_id = ?",
                (user_id,)
            )
        elif trans_type == TransactionType.BET.value:
            cursor.execute(
                "UPDATE users SET total_bets = total_bets + 1 WHERE user_id = ?",
                (user_id,)
            )
        
        # تحديث وقت النشاط الأخير
        cursor.execute(
            "UPDATE users SET last_active = CURRENT_TIMESTAMP WHERE user_id = ?",
            (user_id,)
        )
        
        # تسجيل الحركة
        cursor.execute("""
        INSERT INTO transactions (user_id, amount, type, description, reference_id)
        VALUES (?, ?, ?, ?, ?)
        """, (user_id, amount, trans_type, description, reference_id))
        
        conn.commit()

# ================= BOT INITIALIZATION =================
# الطريقة الصحيحة لتهيئة البوت في aiogram 3.x
bot = Bot(
    token=BOT_TOKEN,
    default=DefaultBotProperties(parse_mode=ParseMode.HTML)
)
storage = MemoryStorage()
dp = Dispatcher(storage=storage)

# ================= KEYBOARDS =================
def get_main_keyboard():
    """لوحة المفاتيح الرئيسية"""
    keyboard = ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text="🎮 لعب لعبة"), KeyboardButton(text="💰 محفظتي")],
            [KeyboardButton(text="🎁 سحب هدايا"), KeyboardButton(text="📊 إحصائيات")],
            [KeyboardButton(text="ℹ️ المساعدة")]
        ],
        resize_keyboard=True
    )
    return keyboard

def get_games_keyboard():
    """لوحة ألعاب"""
    keyboard = InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="❌ تيك تاك تو (X O)", callback_data="game_tic_tac_toe")],
            [InlineKeyboardButton(text="✊ حجر ورقة مقص", callback_data="game_rps")],
            [InlineKeyboardButton(text="🔙 رجوع", callback_data="back_main")]
        ]
    )
    return keyboard

def get_withdrawal_keyboard():
    """لوحة سحب الهدايا"""
    keyboard = InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="🎁 هدية 100 نجمة", callback_data="withdraw_100")],
            [InlineKeyboardButton(text="🎁 هدية 500 نجمة", callback_data="withdraw_500")],
            [InlineKeyboardButton(text="🎁 هدية 1000 نجمة", callback_data="withdraw_1000")],
            [InlineKeyboardButton(text="🔙 رجوع", callback_data="back_main")]
        ]
    )
    return keyboard

# ================= HANDLERS =================
@dp.message(CommandStart())
async def start_command(message: types.Message):
    """بدء البوت"""
    register_user(message.from_user)
    
    welcome_text = """
🎮 <b>مرحباً بك في بوت الألعاب!</b>

🌟 <b>مميزات البوت:</b>
• 🎮 لعبتين: تيك تاك تو وحجر ورقة مقص
• 💰 نظام رهان عادل
• 🎁 سحب هدايا
• 📊 إحصائيات شخصية
• 🔒 أمان عالي

💰 <b>كيفية اللعب:</b>
1. اختر لعبة من زر "🎮 لعب لعبة"
2. حدد قيمة الرهان
3. انتظر منافس أو العب مع صديق
4. الربح بعد خصم عمولة 10%

استخدم الأزرار أدناه للتنقل 👇
"""
    
    await message.answer(welcome_text, reply_markup=get_main_keyboard())

@dp.message(F.text == "🎮 لعب لعبة")
async def play_game(message: types.Message):
    """عرض قائمة الألعاب"""
    await message.answer("🎮 <b>اختر اللعبة:</b>", reply_markup=get_games_keyboard())

@dp.message(F.text == "💰 محفظتي")
async def show_wallet(message: types.Message):
    """عرض رصيد المستخدم"""
    stats = get_user_stats(message.from_user.id)
    
    if stats:
        wallet_text = f"""
💼 <b>محفظتك الشخصية</b>

💰 <b>الرصيد الحالي:</b> {stats['balance']} ⭐
🏆 <b>الفوز:</b> {stats['total_wins']}
💔 <b>الخسارة:</b> {stats['total_losses']}
🎰 <b>عدد الرهانات:</b> {stats['total_bets']}
📥 <b>إيداعات:</b> {stats['total_deposits']} ⭐
📤 <b>سحوبات:</b> {stats['total_withdrawals']} ⭐

استخدم زر "🎁 سحب هدايا" لسحب نقاطك
"""
        await message.answer(wallet_text)
    else:
        await message.answer("❌ لم يتم العثور على بياناتك!")

@dp.message(F.text == "🎁 سحب هدايا")
async def withdraw_gifts(message: types.Message):
    """سحب الهدايا"""
    stats = get_user_stats(message.from_user.id)
    
    if stats and stats['balance'] >= MIN_WITHDRAWAL:
        await message.answer(
            f"🎁 <b>سحب الهدايا</b>\n\n"
            f"💰 <b>رصيدك:</b> {stats['balance']} ⭐\n"
            f"📦 <b>الحد الأدنى للسحب:</b> {MIN_WITHDRAWAL} ⭐\n\n"
            f"اختر الهدية التي تريدها:",
            reply_markup=get_withdrawal_keyboard()
        )
    else:
        await message.answer(
            f"❌ <b>لا يمكن السحب الآن</b>\n\n"
            f"يجب أن يكون لديك على الأقل {MIN_WITHDRAWAL} ⭐ للسحب\n"
            f"💡 يمكنك زيادة رصيدك عن طريق اللعبة أو الإيداع"
        )

@dp.message(F.text == "📊 إحصائيات")
async def show_stats(message: types.Message):
    """عرض إحصائيات البوت"""
    from datetime import date
    today = date.today().isoformat()
    
    with closing(get_db_connection()) as conn:
        cursor = conn.cursor()
        
        # إجمالي اليوم
        cursor.execute("SELECT COUNT(*) as total FROM users WHERE date(last_active) = date('now')")
        daily_users = cursor.fetchone()['total']
        
        cursor.execute("SELECT SUM(balance) as total_balance FROM users")
        total_balance = cursor.fetchone()['total_balance'] or 0
        
        cursor.execute("SELECT COUNT(*) as total_games FROM games WHERE date(created_at) = date('now')")
        daily_games = cursor.fetchone()['total_games']
    
    stats_text = f"""
📊 <b>إحصائيات البوت</b>

📅 <b>التاريخ:</b> {today}
👥 <b>اللاعبين النشطين اليوم:</b> {daily_users}
🎮 <b>المباريات اليوم:</b> {daily_games}
💰 <b>إجمالي الأرصدة:</b> {total_balance} ⭐
🏦 <b>عمولة البوت:</b> {BOT_COMMISSION_RATE * 100}%

💡 <b>للعب:</b> اضغط على "🎮 لعب لعبة"
"""
    
    await message.answer(stats_text)

@dp.message(F.text == "ℹ️ المساعدة")
async def show_help(message: types.Message):
    """عرض التعليمات"""
    help_text = f"""
❓ <b>كيفية استخدام البوت:</b>

<b>🎮 للعب:</b>
1. اضغط على "🎮 لعب لعبة"
2. اختر اللعبة المفضلة
3. ادخل قيمة الرهان (الحد الأدنى {MIN_BET} ⭐)
4. انتظر منافس أو شارك رابط الدعوة

<b>💰 للمحفظة:</b>
• اضغط على "💰 محفظتي" لرؤية رصيدك
• اضغط على "🎁 سحب هدايا" لتحويل نقاطك إلى هدايا
• الحد الأدنى للسحب: {MIN_WITHDRAWAL} ⭐

<b>📊 للإحصائيات:</b>
• اضغط على "📊 إحصائيات" لرؤية إحصائيات البوت

<b>🎯 قوانين اللعب:</b>
• الرهان متساوي بين اللاعبين
• عمولة البوت: {int(BOT_COMMISSION_RATE * 100)}%
• النقاط قابلة للسحب كهدايا
• لا يمكن استرجاع الرهانات بعد البدء
"""
    
    await message.answer(help_text)

@dp.callback_query(F.data.startswith("game_"))
async def select_game_type(callback: types.CallbackQuery, state: FSMContext):
    """اختيار نوع اللعبة"""
    game_type = callback.data.split("_")[1]
    
    if game_type == "tic_tac_toe":
        await callback.message.answer(f"🎮 <b>لعبة تيك تاك تو</b>\n\nأرسل قيمة الرهان (الحد الأدنى {MIN_BET} ⭐):")
        await state.set_state(GameStates.waiting_for_bet)
        await state.update_data(game_type="tic_tac_toe")
    
    elif game_type == "rps":
        await callback.message.answer(f"🎮 <b>لعبة حجر ورقة مقص</b>\n\nأرسل قيمة الرهان (الحد الأدنى {MIN_BET} ⭐):")
        await state.set_state(GameStates.waiting_for_bet)
        await state.update_data(game_type="rps")
    
    elif callback.data == "back_main":
        await callback.message.answer("🔙 <b>العودة للقائمة الرئيسية</b>", reply_markup=get_main_keyboard())
    
    await callback.answer()

@dp.message(GameStates.waiting_for_bet)
async def process_bet(message: types.Message, state: FSMContext):
    """معالجة قيمة الرهان"""
    try:
        bet_amount = int(message.text)
        
        if bet_amount < MIN_BET:
            await message.answer(f"❌ الرهان أقل من الحد الأدنى ({MIN_BET} ⭐)!")
            return
        
        # التحقق من رصيد المستخدم
        stats = get_user_stats(message.from_user.id)
        if stats['balance'] < bet_amount:
            await message.answer(f"❌ رصيدك غير كافي! رصيدك: {stats['balance']} ⭐")
            await state.clear()
            return
        
        await message.answer(
            f"✅ <b>تم قبول الرهان!</b>\n\n"
            f"💰 <b>قيمة الرهان:</b> {bet_amount} ⭐\n\n"
            f"🔗 <b>شارك هذا الرابط مع صديق:</b>\n"
            f"https://t.me/share/url?url=انضم%20لللعبة%20معي%20برهان%20{bet_amount}%20نجمة\n\n"
            f"⏳ <b>سيتم إرجاع الرهان خلال 5 دقائق إذا لم ينضم أحد</b>"
        )
        
        await state.clear()
        
    except ValueError:
        await message.answer("❌ قيمة غير صحيحة! أرسل رقماً صحيحاً:")

@dp.callback_query(F.data.startswith("withdraw_"))
async def process_withdrawal(callback: types.CallbackQuery):
    """معالجة طلب السحب"""
    try:
        amount = int(callback.data.split("_")[1])
        user_id = callback.from_user.id
        
        stats = get_user_stats(user_id)
        if not stats or stats['balance'] < amount:
            await callback.answer("❌ رصيدك غير كافي!")
            return
        
        if amount < MIN_WITHDRAWAL:
            await callback.answer(f"❌ الحد الأدنى للسحب هو {MIN_WITHDRAWAL} ⭐!")
            return
        
        # خصم المبلغ
        update_balance(
            user_id,
            -amount,
            TransactionType.WITHDRAWAL.value,
            "سحب هدية"
        )
        
        # تسجيل طلب السحب
        with closing(get_db_connection()) as conn:
            cursor = conn.cursor()
            cursor.execute("""
            INSERT INTO withdrawals (user_id, amount, gift_type, status)
            VALUES (?, ?, ?, 'pending')
            """, (user_id, amount, f"هدية {amount} نجمة"))
            conn.commit()
        
        # إرسال إشعار للأدمن
        user_info = f"@{callback.from_user.username}" if callback.from_user.username else callback.from_user.first_name
        
        await bot.send_message(
            ADMIN_ID,
            f"📤 <b>طلب سحب جديد</b>\n\n"
            f"👤 <b>المستخدم:</b> {user_info}\n"
            f"🆔 <b>المعرف:</b> {user_id}\n"
            f"💰 <b>المبلغ:</b> {amount} ⭐\n"
            f"🎁 <b>الهدية:</b> {amount} نجمة\n\n"
            f"📅 <b>الوقت:</b> {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}"
        )
        
        await callback.answer(f"✅ تم إرسال طلب سحب {amount} ⭐ للإدارة")
        await callback.message.answer(
            f"✅ <b>تم استلام طلب السحب</b>\n\n"
            f"💰 <b>المبلغ:</b> {amount} ⭐\n"
            f"🎁 <b>الهدية:</b> {amount} نجمة\n\n"
            f"📞 سيتم التواصل معك قريباً لتأكيد التسليم"
        )
        
    except Exception as e:
        logger.error(f"Error processing withdrawal: {e}")
        await callback.answer("❌ حدث خطأ في السحب!")

# ================= ADMIN HANDLERS =================
@dp.message(Command("admin"))
async def admin_panel(message: types.Message):
    """لوحة تحكم الأدمن"""
    if message.from_user.id != ADMIN_ID:
        await message.answer("❌ ليس لديك صلاحية الدخول لهذا القسم!")
        return
    
    admin_keyboard = InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="➕ إضافة نقاط", callback_data="admin_add")],
            [InlineKeyboardButton(text="➖ خصم نقاط", callback_data="admin_deduct")],
            [InlineKeyboardButton(text="📊 تقرير اليوم", callback_data="admin_daily_report")],
            [InlineKeyboardButton(text="👥 المستخدمين النشطين", callback_data="admin_active_users")],
        ]
    )
    
    await message.answer("👑 <b>لوحة تحكم الأدمن</b>", reply_markup=admin_keyboard)

@dp.callback_query(F.data.startswith("admin_"))
async def admin_actions(callback: types.CallbackQuery, state: FSMContext):
    """إجراءات الأدمن"""
    if callback.from_user.id != ADMIN_ID:
        await callback.answer("❌ ليس لديك صلاحية!")
        return
    
    action = callback.data
    
    if action == "admin_add":
        await callback.message.answer("📝 أرسل معرف المستخدم:")
        await state.set_state(AdminStates.waiting_user_id)
        await state.update_data(action="add")
    
    elif action == "admin_deduct":
        await callback.message.answer("📝 أرسل معرف المستخدم:")
        await state.set_state(AdminStates.waiting_user_id)
        await state.update_data(action="deduct")
    
    elif action == "admin_daily_report":
        from datetime import date
        today = date.today().isoformat()
        
        with closing(get_db_connection()) as conn:
            cursor = conn.cursor()
            
            # إحصائيات اليوم
            cursor.execute("""
            SELECT COUNT(*) as total_users, 
                   COALESCE(SUM(balance), 0) as total_balance,
                   COUNT(CASE WHEN date(created_at) = date('now') THEN 1 END) as new_users,
                   COALESCE(SUM(total_deposits), 0) as total_deposits,
                   COALESCE(SUM(total_withdrawals), 0) as total_withdrawals
            FROM users
            """)
            stats = cursor.fetchone()
            
            cursor.execute("""
            SELECT COUNT(*) as pending_withdrawals, 
                   COALESCE(SUM(amount), 0) as pending_amount
            FROM withdrawals 
            WHERE status = 'pending'
            """)
            withdrawals = cursor.fetchone()
        
        report = f"""
📊 <b>تقرير الأدمن اليومي</b>

📅 <b>التاريخ:</b> {today}

👥 <b>المستخدمين:</b>
• إجمالي المستخدمين: {stats['total_users']}
• مستخدمين جدد اليوم: {stats['new_users']}

💰 <b>الأموال:</b>
• إجمالي الأرصدة: {stats['total_balance']} ⭐
• إجمالي الإيداعات: {stats['total_deposits']} ⭐
• إجمالي السحوبات: {stats['total_withdrawals']} ⭐

📤 <b>طلبات السحب:</b>
• قيد الانتظار: {withdrawals['pending_withdrawals']}
• المبلغ المعلق: {withdrawals['pending_amount']} ⭐
"""
        
        await callback.message.answer(report)
    
    elif action == "admin_active_users":
        with closing(get_db_connection()) as conn:
            cursor = conn.cursor()
            cursor.execute("""
            SELECT user_id, username, first_name, balance, last_active
            FROM users 
            WHERE date(last_active) = date('now')
            ORDER BY last_active DESC
            LIMIT 20
            """)
            users = cursor.fetchall()
        
        users_text = "👥 <b>المستخدمين النشطين اليوم:</b>\n\n"
        
        for user in users:
            username = user['username'] or user['first_name']
            balance = user['balance']
            last_active = user['last_active']
            
            users_text += f"👤 {username}\n"
            users_text += f"🆔: {user['user_id']}\n"
            users_text += f"💰: {balance} ⭐\n"
            users_text += f"🕐: {last_active}\n"
            users_text += "─" * 20 + "\n"
        
        await callback.message.answer(users_text[:4000])  # حد التلجرام
    
    await callback.answer()

@dp.message(AdminStates.waiting_user_id)
async def process_user_id(message: types.Message, state: FSMContext):
    """معالجة معرف المستخدم"""
    try:
        user_id = int(message.text)
        await state.update_data(user_id=user_id)
        await message.answer("💰 أرسل المبلغ:")
        await state.set_state(AdminStates.waiting_amount)
    except ValueError:
        await message.answer("❌ معرف غير صحيح! أرسل معرف صحيح:")

@dp.message(AdminStates.waiting_amount)
async def process_amount(message: types.Message, state: FSMContext):
    """معالجة المبلغ"""
    try:
        amount = int(message.text)
        if amount <= 0:
            await message.answer("❌ المبلغ يجب أن يكون أكبر من صفر!")
            return
        
        data = await state.get_data()
        user_id = data['user_id']
        action = data['action']
        
        # الحصول على معلومات المستخدم
        stats = get_user_stats(user_id)
        
        if not stats:
            await message.answer("❌ المستخدم غير موجود!")
            await state.clear()
            return
        
        if action == "add":
            update_balance(
                user_id, 
                amount, 
                TransactionType.BONUS.value,
                "إضافة من الأدمن"
            )
            await message.answer(f"✅ تم إضافة {amount} ⭐ للمستخدم {user_id}")
        
        elif action == "deduct":
            if stats['balance'] < amount:
                await message.answer(f"❌ رصيد المستخدم غير كافي! الرصيد: {stats['balance']} ⭐")
            else:
                update_balance(
                    user_id, 
                    -amount, 
                    TransactionType.WITHDRAWAL.value,
                    "خصم من الأدمن"
                )
                await message.answer(f"✅ تم خصم {amount} ⭐ من المستخدم {user_id}")
        
        # إرسال إشعار للمستخدم
        try:
            action_text = "أضاف" if action == "add" else "خصم"
            await bot.send_message(
                user_id,
                f"📢 <b>إشعار من الإدارة</b>\n\n"
                f"تم {action_text} <b>{amount} ⭐</b> من رصيدك\n"
                f"📝 <b>السبب:</b> تعديل من الأدمن"
            )
        except:
            pass
        
        await state.clear()
        
    except ValueError:
        await message.answer("❌ مبلغ غير صحيح! أرسل مبلغاً صحيحاً:")

# ================= MAIN =================
async def main():
    """الدالة الرئيسية"""
    logger.info("Starting bot...")
    
    # تهيئة قاعدة البيانات
    init_db()
    logger.info("Database initialized")
    
    # حذف الويب هوك القديم
    await bot.delete_webhook(drop_pending_updates=True)
    
    # بدء الاستقبال
    logger.info("Bot started successfully!")
    await dp.start_polling(bot)

if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        logger.info("Bot stopped by user")
    except Exception as e:
        logger.error(f"Error starting bot: {e}")
