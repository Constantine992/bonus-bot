import asyncio
from aiogram import Bot, Dispatcher, F
from aiogram.filters import Command
from aiogram.types import Message, ReplyKeyboardMarkup, KeyboardButton
from apscheduler.schedulers.asyncio import AsyncIOScheduler
from datetime import datetime, timedelta
import sqlite3

# === Настройки ===
API_TOKEN = '7998782935:AAEXbRc3AX1XMwE7TwL9VYmwcL6NB4EDk40'  
BONUS_PERCENT = 10
GRACE_PERIOD = 14
VALIDITY_DAYS = 180

# === Клавиатура ===
def get_main_menu():
    return ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text="➕ Добавить покупку")],
            [KeyboardButton(text="🎁 Мои бонусы")],
            [KeyboardButton(text="❓ Помощь")]
        ],
        resize_keyboard=True,
        one_time_keyboard=False
    )

# === База данных ===
def init_db():
    conn = sqlite3.connect('bonuses.db')
    conn.execute('''
        CREATE TABLE IF NOT EXISTS bonuses (
            id INTEGER PRIMARY KEY,
            user_id INTEGER,
            purchase_amount REAL,
            purchase_date TEXT,
            bonus_amount REAL,
            issue_date TEXT,
            expire_date TEXT,
            notified_grant INTEGER DEFAULT 0,
            notified_30 INTEGER DEFAULT 0,
            notified_14 INTEGER DEFAULT 0,
            notified_7 INTEGER DEFAULT 0,
            notified_1 INTEGER DEFAULT 0
        )
    ''')
    conn.commit()
    conn.close()

def add_bonus(user_id, purchase_amount, purchase_date, bonus_amount, issue_date, expire_date):
    conn = sqlite3.connect('bonuses.db')
    conn.execute('''
        INSERT INTO bonuses 
        (user_id, purchase_amount, purchase_date, bonus_amount, issue_date, expire_date)
        VALUES (?, ?, ?, ?, ?, ?)
    ''', (user_id, purchase_amount, purchase_date, bonus_amount, issue_date, expire_date))
    conn.commit()
    conn.close()

def get_active_bonuses():
    conn = sqlite3.connect('bonuses.db')
    cursor = conn.cursor()
    cursor.execute('''
        SELECT user_id, bonus_amount, issue_date, expire_date 
        FROM bonuses 
        WHERE DATE(expire_date) >= DATE("now")
    ''')
    rows = cursor.fetchall()
    conn.close()
    return rows

def get_pending_grants():
    today = datetime.now().strftime("%d.%m.%Y")
    conn = sqlite3.connect('bonuses.db')
    cursor = conn.cursor()
    cursor.execute('''
        SELECT user_id, bonus_amount, issue_date 
        FROM bonuses 
        WHERE issue_date = ? AND notified_grant = 0
    ''', (today,))
    rows = cursor.fetchall()
    conn.close()
    return rows

def get_bonuses_for_user(user_id):
    conn = sqlite3.connect('bonuses.db')
    cursor = conn.cursor()
    cursor.execute('''
        SELECT purchase_amount, purchase_date, bonus_amount, issue_date, expire_date,
               notified_grant, notified_30, notified_14, notified_7, notified_1
        FROM bonuses 
        WHERE user_id = ? AND DATE(expire_date) >= DATE("now")
    ''', (user_id,))
    rows = cursor.fetchall()
    conn.close()
    return rows

def set_notified(user_id, expire_date, field):
    conn = sqlite3.connect('bonuses.db')
    conn.execute(f'UPDATE bonuses SET {field} = 1 WHERE user_id = ? AND expire_date = ?', (user_id, expire_date))
    conn.commit()
    conn.close()

def set_grant_notified(user_id, issue_date):
    conn = sqlite3.connect('bonuses.db')
    conn.execute('UPDATE bonuses SET notified_grant = 1 WHERE user_id = ? AND issue_date = ?', (user_id, issue_date))
    conn.commit()
    conn.close()

def get_notified_status(user_id, expire_date, field):
    conn = sqlite3.connect('bonuses.db')
    cursor = conn.cursor()
    cursor.execute(f'SELECT {field} FROM bonuses WHERE user_id = ? AND expire_date = ?', (user_id, expire_date))
    row = cursor.fetchone()
    conn.close()
    return bool(row[0]) if row else False

# === Бот ===
bot = Bot(token=API_TOKEN)
dp = Dispatcher()
scheduler = AsyncIOScheduler(timezone="Europe/Moscow")

# Хранение состояний
user_state = {}
TEMP_DATA = {}

STAGE_WAITING_AMOUNT = 'waiting_amount'
STAGE_WAITING_DATE = 'waiting_date'

# === Обработчики ===

@dp.message(Command("start"))
async def start(message: Message):
    user_state.pop(message.from_user.id, None)
    await message.answer(
        "💳 Добро пожаловать в бонус-бот!\n\n"
        "Я помогу тебе не потерять бонусы. Выбери действие:",
        reply_markup=get_main_menu()
    )

@dp.message(F.text == "❓ Помощь")
async def help_cmd(message: Message):
    await message.answer(
        "📌 Как это работает:\n"
        "1. Нажми «➕ Добавить покупку» и укажи сумму и дату.\n"
        "2. Через 14 дней получишь бонусы (10% от суммы).\n"
        "3. Бонусы действуют 180 дней.\n"
        "4. Я напомню за 30, 14, 7 и 1 день до сгорания.\n\n"
        "💡 Пример: покупка 5000 ₽ → бонус 500 ₽ через 14 дней → действует до 12.10.2024",
        reply_markup=get_main_menu()
    )

@dp.message(F.text == "➕ Добавить покупку")
async def add_bonus_start(message: Message):
    user_state[message.from_user.id] = STAGE_WAITING_AMOUNT
    await message.answer(
        "🛒 Введи сумму покупки (в рублях):",
        reply_markup=None  # Убираем клавиатуру на время ввода
    )

@dp.message(F.text == "🎁 Мои бонусы")
async def my_bonuses(message: Message):
    user_id = message.from_user.id
    bonuses = get_bonuses_for_user(user_id)
    if not bonuses:
        await message.answer("У тебя пока нет активных бонусов.", reply_markup=get_main_menu())
        return

    text = "🎁 Твои бонусы:\n\n"
    for data in bonuses:
        purchase, p_date, bonus, issue, expire, n_grant, n30, n14, n7, n1 = data
        status = "✅ Начислены" if datetime.strptime(issue, "%d.%m.%Y") <= datetime.now() else "⏳ Ожидается"
        text += (
            f"💸 Покупка: {purchase} ₽\n"
            f"📅 Дата: {p_date}\n"
            f"✨ Бонус: {bonus} ₽\n"
            f"🗓 Начислены: {issue}\n"
            f"⏳ Сгорают: {expire}\n"
            f"📊 Статус: {status}\n"
        )
        if datetime.strptime(expire, "%d.%m.%Y") < datetime.now() + timedelta(days=30):
            text += "🔔 *Срок подходит к концу!*\n"
        text += "\n"
    await message.answer(text, parse_mode="Markdown", reply_markup=get_main_menu())

@dp.message(F.text)
async def handle_text(message: Message):
    user_id = message.from_user.id
    state = user_state.get(user_id)

    if state == STAGE_WAITING_AMOUNT:
        try:
            amount = float(message.text)
            if amount <= 0:
                await message.answer("❌ Сумма должна быть больше 0.")
                return
            user_state[user_id] = STAGE_WAITING_DATE
            TEMP_DATA[user_id] = {'purchase_amount': amount}
            # Кнопка-подсказка с примером даты
            example_kb = ReplyKeyboardMarkup(
                keyboard=[[KeyboardButton(text="Пример: 01.04.2024")]],
                resize_keyboard=True,
                one_time_keyboard=True
            )
            await message.answer("📅 Введи дату покупки в формате ДД.ММ.ГГГГ:", reply_markup=example_kb)
        except ValueError:
            await message.answer("❌ Ошибка: введи число, например 2990.50")

    elif state == STAGE_WAITING_DATE:
        date_text = message.text.strip()
        if date_text == "Пример: 01.04.2024":
            await message.answer("Пожалуйста, введи реальную дату покупки.")
            return

        try:
            purchase_date = datetime.strptime(date_text, "%d.%m.%Y")
            issue_date = purchase_date + timedelta(days=GRACE_PERIOD)
            expire_date = issue_date + timedelta(days=VALIDITY_DAYS)

            purchase_amount = TEMP_DATA[user_id]['purchase_amount']
            bonus_amount = round(purchase_amount * (BONUS_PERCENT / 100), 2)

            add_bonus(
                user_id=user_id,
                purchase_amount=purchase_amount,
                purchase_date=date_text,
                bonus_amount=bonus_amount,
                issue_date=issue_date.strftime("%d.%m.%Y"),
                expire_date=expire_date.strftime("%d.%m.%Y")
            )

            TEMP_DATA.pop(user_id, None)
            user_state.pop(user_id, None)

            await message.answer(
                f"✅ Покупка на {purchase_amount} ₽ зафиксирована!\n\n"
                f"🎁 Бонусы: {bonus_amount} ₽\n"
                f"📆 Начислятся: {issue_date.strftime('%d.%m.%Y')}\n"
                f"🔥 Сгорят: {expire_date.strftime('%d.%m.%Y')}\n\n"
                f"Я пришлю уведомление о начислении и напомню перед сгоранием!",
                reply_markup=get_main_menu()
            )
        except ValueError:
            await message.answer("❌ Ошибка: неправильный формат даты. Пример: 01.04.2024")

# === Фоновые задачи ===

async def check_grant_notifications():
    grants = get_pending_grants()
    for user_id, bonus_amount, issue_date in grants:
        try:
            await bot.send_message(
                user_id,
                f"🎉 Поздравляем! Твои бонусы начислены!\n\n"
                f"✅ {bonus_amount} ₽ доступны с сегодняшнего дня\n"
                f"📆 Дата начисления: {issue_date}\n"
                f"🔥 Успей использовать до сгорания!",
                reply_markup=get_main_menu()
            )
            set_grant_notified(user_id, issue_date)
        except Exception as e:
            print(f"Ошибка при отправке уведомления о начислении {user_id}: {e}")

async def check_expiry_notifications():
    today = datetime.now()
    bonuses = get_active_bonuses()

    for user_id, bonus_amount, issue_str, expire_str in bonuses:
        expire_date = datetime.strptime(expire_str, "%d.%m.%Y")
        days_left = (expire_date - today).days

        # За 30 дней
        if days_left == 30 and not get_notified_status(user_id, expire_str, 'notified_30'):
            await bot.send_message(user_id, f"📆 Через 30 дней сгорят бонусы!\n\n"
                                             f"Сумма: {bonus_amount} ₽\n"
                                             f"Дата: {expire_str}\n"
                                             f"Не забудь использовать!", reply_markup=get_main_menu())
            set_notified(user_id, expire_str, 'notified_30')

        # За 14 дней
        elif days_left == 14 and not get_notified_status(user_id, expire_str, 'notified_14'):
            await bot.send_message(user_id, f"⚠️ Осталось 14 дней!\n\n"
                                             f"Твои бонусы ({bonus_amount} ₽) сгорят {expire_str}.", reply_markup=get_main_menu())
            set_notified(user_id, expire_str, 'notified_14')

        # За 7 дней
        elif days_left == 7 and not get_notified_status(user_id, expire_str, 'notified_7'):
            await bot.send_message(user_id, f"🔥 Внимание! Осталась неделя!\n\n"
                                             f"Бонусы: {bonus_amount} ₽ исчезнут {expire_str}.", reply_markup=get_main_menu())
            set_notified(user_id, expire_str, 'notified_7')

        # За 1 день
        elif days_left == 1 and not get_notified_status(user_id, expire_str, 'notified_1'):
            await bot.send_message(user_id, f"❗️ПОСЛЕДНИЙ ШАНС!\n\n"
                                             f"Завтра сгорят бонусы: {bonus_amount} ₽\n"
                                             f"Используй сегодня!", reply_markup=get_main_menu())
            set_notified(user_id, expire_str, 'notified_1')

        # В день сгорания
        elif days_left == 0:
            await bot.send_message(user_id, f"❌ К сожалению, твои бонусы ({bonus_amount} ₽) сгорели.\n"
                                             f"В следующий раз успей потратить!", reply_markup=get_main_menu())

# === Запуск ===
async def main():
    init_db()

    scheduler.add_job(check_grant_notifications, 'cron', hour=9, minute=0)
    scheduler.add_job(check_expiry_notifications, 'cron', hour=10, minute=0)
    scheduler.start()

    print("✅ Бонус-бот запущен с интерфейсом на кнопках!")
    await dp.start_polling(bot)

if __name__ == '__main__':
    asyncio.run(main())