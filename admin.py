"""Админка: своё меню, управление юристами и админами, отчёт, режим клиента для проверки бота."""
import time
from html import escape

from aiogram import Bot, F, Router
from aiogram.filters import Command, CommandObject
from aiogram.types import (FSInputFile, BufferedInputFile, BotCommand, CopyTextButton, BotCommandScopeChat, BotCommandScopeDefault, CallbackQuery,
                           KeyboardButton, KeyboardButtonRequestUsers, Message, ReplyKeyboardMarkup)
from aiogram.utils.keyboard import InlineKeyboardBuilder

import clients
import handoff
import knowledge
import llm
import report
import research
import keyboards
import roles

router = Router()

BTN_TEAM = "👥 Команда"
BTN_ADD_LAWYER = "➕ Добавить юриста"
BTN_ADD_ADMIN = "➕ Добавить админа"
BTN_REPORT = "📊 Отчёт"
BTN_CLIENTS = "📇 Клиенты"
BTN_RESEARCH = "📝 Опрос"
BTN_CLIENT_MODE = "🧪 Режим клиента"
BTN_ADMIN_HELP = "❓ Помощь админа"
BTN_BACK_ADMIN = "🔙 Вернуться в админку"

REQUEST_LAWYER, REQUEST_ADMIN = 1, 2

client_mode = set()   # админы, которые сейчас смотрят бота глазами клиента

ADMIN_HELP = (
    "🛠 <b>Панель админа</b>\n\n"
    "👥 <b>Команда</b> — список юристов и админов, убрать кого-то — кнопкой ❌\n"
    "➕ <b>Добавить юриста / админа</b> — выберите человека из контактов Telegram "
    "(или отправьте команду с ID: /add_lawyer 123456789)\n"
    "📇 <b>Клиенты</b> — кто обращался к юристам: имя, @username, ID, телефон + выгрузка в Excel\n"
    "📊 <b>Отчёт</b> — обращения по категориям, сколько передано человеку, заявки, журнал в CSV\n"
    "📝 <b>Опрос</b> — ссылка на опрос аудитории, статистика ответов и выгрузка\n"
    "🧪 <b>Режим клиента</b> — посмотреть бота глазами клиента, вернуться — «🔙 Вернуться в админку»\n\n"
    "<blockquote>Новый юрист сразу получает своё меню. Если он ещё не запускал бота — "
    "попросите его нажать /start.</blockquote>"
)

CLIENT_COMMANDS = [
    BotCommand(command="start", description="Главное меню"),
    BotCommand(command="survey", description="Подобрать вычеты и выплаты"),
    BotCommand(command="help", description="Как это работает"),
]
LAWYER_COMMANDS = [
    BotCommand(command="start", description="Меню юриста"),
    BotCommand(command="queue", description="Очередь заявок"),
    BotCommand(command="my", description="Мои заявки"),
    BotCommand(command="pause", description="Пауза текущей заявки"),
    BotCommand(command="break", description="Перерыв / вернуться на линию"),
    BotCommand(command="close", description="Закрыть текущую заявку"),
    BotCommand(command="help", description="Подсказки"),
]
ADMIN_COMMANDS = [
    BotCommand(command="start", description="Панель админа"),
    BotCommand(command="team", description="Юристы и админы"),
    BotCommand(command="report", description="Отчёт"),
    BotCommand(command="clients", description="Клиенты юристов"),
    BotCommand(command="research", description="Опрос: ссылка и статистика"),
    BotCommand(command="research_excel", description="Опрос: Excel со всеми ответами"),
    BotCommand(command="research_ai", description="Опрос: сводка ИИ по вопросам"),
    BotCommand(command="add_lawyer", description="Добавить юриста по ID"),
    BotCommand(command="remove_lawyer", description="Убрать юриста по ID"),
    BotCommand(command="add_admin", description="Добавить админа по ID"),
    BotCommand(command="remove_admin", description="Убрать админа по ID"),
    BotCommand(command="client", description="Режим клиента"),
    BotCommand(command="help", description="Помощь админа"),
]


def is_admin(user_id):
    return user_id in roles.load_roles()["admins"]


def admin_keyboard():
    return ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text=BTN_TEAM), KeyboardButton(text=BTN_CLIENTS), KeyboardButton(text=BTN_REPORT)],
            [KeyboardButton(text=BTN_ADD_LAWYER, request_users=KeyboardButtonRequestUsers(
                 request_id=REQUEST_LAWYER, user_is_bot=False, max_quantity=1)),
             KeyboardButton(text=BTN_ADD_ADMIN, request_users=KeyboardButtonRequestUsers(
                 request_id=REQUEST_ADMIN, user_is_bot=False, max_quantity=1))],
            [KeyboardButton(text=BTN_RESEARCH), KeyboardButton(text=BTN_CLIENT_MODE)],
            [KeyboardButton(text=BTN_ADMIN_HELP)],
        ],
        resize_keyboard=True, is_persistent=True, input_field_placeholder="Панель админа",
    )


def client_view_keyboard():
    """Меню клиента + кнопка возврата — для админа в режиме клиента."""
    return ReplyKeyboardMarkup(
        keyboard=[[KeyboardButton(text=keyboards.BTN_SURVEY), KeyboardButton(text=keyboards.BTN_LAWYER)],
                  [KeyboardButton(text=keyboards.BTN_HELP), KeyboardButton(text=BTN_BACK_ADMIN)]],
        resize_keyboard=True, is_persistent=True, input_field_placeholder="Режим клиента: задай вопрос…",
    )


def menu_for(user_id):
    """Нижнее меню, которое положено этому человеку прямо сейчас."""
    if is_admin(user_id):
        return client_view_keyboard() if user_id in client_mode else admin_keyboard()
    if handoff.is_lawyer(user_id):
        return handoff.lawyer_kb(user_id)
    return keyboards.bottom_menu()


# ---------- команды в меню Telegram для каждой роли ----------

async def set_commands_for(bot: Bot, user_id):
    scope = BotCommandScopeChat(chat_id=user_id)
    try:
        if is_admin(user_id):
            await bot.set_my_commands(ADMIN_COMMANDS, scope=scope)
        elif handoff.is_lawyer(user_id):
            await bot.set_my_commands(LAWYER_COMMANDS, scope=scope)
        else:
            await bot.delete_my_commands(scope=scope)  # вернутся команды клиента по умолчанию
    except Exception:
        pass  # человек ещё не запускал бота


async def sync_all_commands(bot: Bot):
    await bot.set_my_commands(CLIENT_COMMANDS, scope=BotCommandScopeDefault())
    data = roles.load_roles()
    for user_id in set(data["admins"]) | set(data["lawyers"]):
        await set_commands_for(bot, user_id)


# ---------- приветствие и кнопки ----------

async def show_panel(message: Message):
    client_mode.discard(message.from_user.id)
    await set_commands_for(message.bot, message.from_user.id)
    await message.answer(ADMIN_HELP, reply_markup=admin_keyboard())


async def admin_message(message: Message, bot: Bot):
    """Текст админа в режиме админки (команды обрабатываются отдельно)."""
    text = message.text or ""
    if text == BTN_TEAM:
        await show_team(message)
    elif text == BTN_RESEARCH:
        await show_research(message, bot)
    elif text == BTN_CLIENTS:
        await show_clients(message)
    elif text == BTN_REPORT:
        await message.answer(report_text(), reply_markup=report_menu())
    elif text == BTN_CLIENT_MODE:
        await enter_client_mode(message)
    elif text == BTN_ADMIN_HELP:
        await message.answer(ADMIN_HELP, reply_markup=admin_keyboard())
    else:
        await message.answer("Это панель админа — выберите действие кнопкой ниже. "
                             "Чтобы задать вопрос как клиент, нажмите «🧪 Режим клиента».",
                             reply_markup=admin_keyboard())


async def enter_client_mode(message: Message):
    client_mode.add(message.from_user.id)
    await message.answer("🧪 <b>Режим клиента.</b> Бот ведёт себя так, как его видит обычный пользователь.\n"
                         "Вернуться — «🔙 Вернуться в админку».", reply_markup=client_view_keyboard())


@router.message(Command("client"), F.func(lambda m: is_admin(m.from_user.id)))
async def client_command(message: Message):
    await enter_client_mode(message)


@router.message(Command("team"), F.func(lambda m: is_admin(m.from_user.id)))
async def team_command(message: Message):
    await show_team(message)


@router.message(Command("research"), F.func(lambda m: is_admin(m.from_user.id)))
async def research_command(message: Message, bot: Bot):
    await show_research(message, bot)


INVITE = (
    "💸 <b>Государство может быть должно тебе денег</b>\n\n"
    "Многие студенты и молодые ребята не знают, что можно вернуть 13% за учёбу, курсы, врачей "
    "и спорт — или получить выплаты, о которых никто не рассказывал.\n\n"
    "Мы делаем <b>НДФЛекс</b> — бота, который находит такие деньги за пару минут. "
    "Помоги нам сделать его полезным: пройди короткий опрос.\n\n"
    "⏱ <b>9 вопросов · меньше минуты · всё кнопками</b>"
)


async def show_research(message: Message, bot: Bot):
    me = await bot.get_me()
    link = f"https://t.me/{me.username}?start=survey"
    invite = InlineKeyboardBuilder()
    invite.button(text="📝 Пройти опрос", url=link)
    try:  # карточка для пересылки: картинка + текст + одна кнопка
        await message.answer_photo(FSInputFile("welcome.jpg"), caption=INVITE, reply_markup=invite.as_markup())
    except Exception:
        await message.answer(INVITE, reply_markup=invite.as_markup())
    kb = InlineKeyboardBuilder()
    kb.button(text="📋 Скопировать ссылку", copy_text=CopyTextButton(text=link))
    await message.answer("👆 <b>Перешли это сообщение</b> в группы и друзьям — кнопка «Пройти опрос» "
                         "работает и в пересланном сообщении.\n\n"
                         f"Или отправь просто ссылку: {link}", reply_markup=kb.as_markup(),
                         disable_web_page_preview=True)
    await message.answer(research.stats_text(), reply_markup=research_menu())


def research_menu():
    kb = InlineKeyboardBuilder()
    kb.button(text="📊 Excel со всеми ответами", callback_data="adm:rx:full")
    kb.button(text="🧠 Сводка ИИ по вопросам людей", callback_data="adm:rx:ai")
    kb.button(text="🕶 Обезличенный Excel для сдачи", callback_data="adm:rx:anon")
    kb.button(text="🗑 Очистить все ответы", callback_data="adm:rx:clear_ask")
    kb.adjust(1)
    return kb.as_markup()


async def send_research_excel(bot: Bot, chat_id, anonymous):
    if not research.responses:
        await bot.send_message(chat_id, "Пока нет ответов.")
        return
    name = "survey_anon.xlsx" if anonymous else "survey_full.xlsx"
    caption = ("Без имён и юзернеймов — можно положить в docs/survey/ для сдачи" if anonymous
               else f"Все ответы: {len(research.responses)} чел. Листы: «Ответы», «Статистика», «Свои вопросы»")
    await bot.send_document(chat_id, BufferedInputFile(research.to_xlsx(anonymous), name), caption=caption)


async def send_research_ai(bot: Bot, chat_id):
    questions = research.all_questions()
    if not questions:
        await bot.send_message(chat_id, "Пока нет вопросов от людей — нужна хотя бы пара ответов.")
        return
    await bot.send_chat_action(chat_id, "typing")
    summary = await llm.summarize_survey(questions, [i["title"] for i in knowledge.KNOWLEDGE])
    if not summary:
        await bot.send_message(chat_id, "ИИ сейчас недоступен — попробуй чуть позже. Сами вопросы есть в Excel.")
        return
    text = f"🧠 <b>Сводка по {len(questions)} вопросам людей</b>\n<i>Сделана ИИ — проверь перед правкой базы.</i>\n\n{summary}"
    try:
        await bot.send_message(chat_id, text)
    except Exception:
        await bot.send_message(chat_id, text, parse_mode=None)


@router.callback_query(F.data.startswith("adm:rx:"), F.func(lambda c: is_admin(c.from_user.id)))
async def research_buttons(call: CallbackQuery, bot: Bot):
    action = call.data.split(":")[2]
    if action == "clear_ask":
        confirm = InlineKeyboardBuilder()
        confirm.button(text=f"Да, удалить {len(research.responses)} ответ(ов)", callback_data="adm:rx:clear")
        confirm.button(text="Нет", callback_data="adm:rx:keep")
        confirm.adjust(1)
        await call.message.answer("🗑 Удалить все ответы опроса? Это нельзя отменить. "
                                  "Если нужно — сначала скачай Excel.", reply_markup=confirm.as_markup())
        await call.answer()
        return
    if action == "clear":
        count = len(research.responses)
        research.clear()
        await call.message.edit_text(f"🗑 Удалено ответов: {count}. Опрос начинается с чистого листа.")
        await call.answer()
        return
    if action == "keep":
        await call.message.edit_text("Ок, ответы на месте.")
        await call.answer()
        return
    await call.answer("Готовлю…")
    if action == "ai":
        await send_research_ai(bot, call.from_user.id)
    else:
        await send_research_excel(bot, call.from_user.id, anonymous=(action == "anon"))


@router.message(Command("research_excel"), F.func(lambda m: is_admin(m.from_user.id)))
async def research_excel_command(message: Message, bot: Bot):
    await send_research_excel(bot, message.chat.id, anonymous=False)


@router.message(Command("research_ai"), F.func(lambda m: is_admin(m.from_user.id)))
async def research_ai_command(message: Message, bot: Bot):
    await send_research_ai(bot, message.chat.id)


@router.message(Command("clients"), F.func(lambda m: is_admin(m.from_user.id)))
async def clients_command(message: Message):
    await show_clients(message)


async def show_clients(message: Message):
    if not clients.clients:
        await message.answer("📇 Пока никто не обращался к юристам.")
        return
    lines = [f"📇 <b>Клиенты юристов: {len(clients.clients)}</b>", ""]
    recent = sorted(clients.clients.items(), key=lambda kv: kv[1]["first_seen"], reverse=True)[:15]
    for user_id, c in recent:
        username = f" @{escape(c['username'])}" if c.get("username") else ""
        tickets = ", ".join(f"#{n}" for n in c.get("tickets", [])) or "—"
        lines.append(f"• <b>{escape(c.get('name', ''))}</b>{username}\n"
                     f"  ID <code>{user_id}</code> · 📱 <code>{escape(c.get('phone', '—'))}</code> · заявки {tickets}")
    if len(clients.clients) > 15:
        lines.append(f"\n<i>Показаны последние 15. Полный список — в файле.</i>")
    await message.answer("\n".join(lines))
    await message.answer_document(BufferedInputFile(clients.to_csv(), filename="clients.csv"),
                                  caption="Полный список клиентов — открывается в Excel")


@router.message(Command("report"), F.func(lambda m: is_admin(m.from_user.id)))
async def report_command(message: Message):
    await message.answer(report_text(), reply_markup=report_menu())


async def show_team(message: Message):
    data = roles.load_roles()
    lines = ["👥 <b>Команда</b>", "", "<b>Юристы:</b>"]
    lines += [f"• <code>{i}</code>" + (" ☕" if handoff.on_break(i) else "") for i in data["lawyers"]] or ["• нет"]
    lines += ["", "<b>Админы:</b>"] + [f"• <code>{i}</code>" for i in data["admins"]]
    lines.append("\n<i>☕ — юрист на перерыве. Убрать человека — кнопкой ниже.</i>")
    kb = InlineKeyboardBuilder()
    for i in data["lawyers"]:
        kb.button(text=f"❌ Юрист {i}", callback_data=f"adm:rm:lawyers:{i}")
    for i in data["admins"]:
        if i != message.from_user.id:
            kb.button(text=f"❌ Админ {i}", callback_data=f"adm:rm:admins:{i}")
    kb.adjust(1)
    await message.answer("\n".join(lines), reply_markup=kb.as_markup())


def report_text():
    """Отчёт F7: обращения по категориям, сколько передано человеку, заявки юристам."""
    s = report.summary()
    lines = ["📊 <b>Отчёт НДФЛекса</b>", f"<i>Обращений: {s['cases']} · событий в журнале: {s['events']}</i>"]
    if s["cases"]:
        lines.append("\n<b>Обращения по категориям</b>")
        for category, n in s["by_category"].most_common():
            lines.append(f"<code>{research.bar(n, s['cases'])}</code> <b>{n}</b> · {category}")
        a = s["actions"]
        lines += ["\n<b>Что сделал агент</b>",
                  f"💬 Ответил: {a.get('ответил', 0)}",
                  f"👨‍⚖️ Передал человеку: {a.get('передал человеку', 0)} "
                  f"<i>(обращений: {s['handed_cases']})</i>",
                  f"🤝 Предложил юриста: {a.get('предложил юриста', 0)}",
                  f"🙅 Отказал: {a.get('отказал', 0)}",
                  f"🛟 Запасной ответ (ИИ недоступен): {a.get('запасной ответ', 0)}"]
    tickets = handoff.tickets.values()
    count = lambda status: sum(1 for t in tickets if t["status"] == status)
    up = sum(1 for t in tickets if t.get("rating") == "up")
    down = sum(1 for t in tickets if t.get("rating") == "down")
    lines += ["\n<b>Заявки юристам</b>",
              f"⏳ Ждут: {count('waiting')} · 🟢 В работе: {count('active') + count('paused')} · "
              f"🔒 Закрыто: {count('closed')}",
              f"👍 Помогли: {up} · 👎 Не помогли: {down}"]
    return "\n".join(lines)


def report_menu():
    kb = InlineKeyboardBuilder()
    kb.button(text="⏱ Самые долгие переходы", callback_data="adm:rp:slow")
    kb.button(text="📥 Журнал в CSV (для Excel и PM4Py)", callback_data="adm:rp:csv")
    kb.adjust(1)
    return kb.as_markup()


@router.callback_query(F.data.startswith("adm:rp:"), F.func(lambda c: is_admin(c.from_user.id)))
async def report_buttons(call: CallbackQuery, bot: Bot):
    action = call.data.split(":")[2]
    await call.answer()
    if action == "csv":
        await bot.send_document(call.from_user.id, BufferedInputFile(report.to_csv(), "journal.csv"),
                                caption="Журнал событий: case_id, activity, timestamp, category, action. "
                                        "Без персональных данных.")
        return
    rows = report.transitions()
    if not rows:
        await bot.send_message(call.from_user.id, "Пока мало данных для анализа переходов.")
        return
    lines = ["⏱ <b>Самые долгие переходы между шагами</b>", "<i>Среднее время внутри одного обращения</i>", ""]
    for a, b, avg, n in rows[:8]:
        lines.append(f"<b>{report.human(avg)}</b> · {escape(a)} → {escape(b)} <i>({n} раз)</i>")
    slowest = rows[0]
    lines.append(f"\n🐢 Дольше всего: <b>{escape(slowest[0])} → {escape(slowest[1])}</b>")
    await bot.send_message(call.from_user.id, "\n".join(lines))


# ---------- добавление и удаление ----------

async def change_role(bot: Bot, admin_id: int, group: str, user_id: int, add: bool):
    """Добавляет/убирает юриста или админа и сразу обновляет человеку меню и команды."""
    reply = lambda text: handoff.safe_send(bot, admin_id, text)
    if not add and group == "admins" and user_id == admin_id:
        await reply("Нельзя убрать из админов самого себя.")
        return
    changed = roles.add_id(group, user_id) if add else roles.remove_id(group, user_id)
    who = "Юрист" if group == "lawyers" else "Админ"
    if not changed:
        await reply(f"{who} {user_id} {'уже есть в списке' if add else 'не найден'}.")
        return
    await reply(f"✅ {who} <code>{user_id}</code> {'добавлен' if add else 'удалён'}.")
    if group == "lawyers" and not add:
        await handoff.release_all(bot, user_id)  # его заявки — обратно в очередь
    await set_commands_for(bot, user_id)
    if add:
        text = ADMIN_HELP if group == "admins" else "Вас добавили юристом ⚖️\n\n" + handoff.LAWYER_HELP
    else:
        text = f"Вы больше не {'юрист' if group == 'lawyers' else 'админ'} в этом боте."
    if not await handoff.safe_send(bot, user_id, text, reply_markup=menu_for(user_id)) and add:
        await reply("ℹ️ Этот человек ещё не запускал бота — пусть нажмёт /start, меню появится.")


def parse_id(command: CommandObject):
    if command.args and command.args.strip().isdigit():
        return int(command.args.strip())
    return None


@router.message(Command("add_lawyer", "remove_lawyer", "add_admin", "remove_admin"),
                F.func(lambda m: is_admin(m.from_user.id)))
async def role_commands(message: Message, command: CommandObject, bot: Bot):
    user_id = parse_id(command)
    if user_id is None:
        await message.answer(f"Укажи ID числом: /{command.command} 123456789\n"
                             "Или нажми «➕ Добавить юриста» и выбери человека из контактов.")
        return
    add = command.command.startswith("add")
    group = "lawyers" if "lawyer" in command.command else "admins"
    await change_role(bot, message.from_user.id, group, user_id, add)


@router.message(F.users_shared, F.func(lambda m: is_admin(m.from_user.id)))
async def on_user_shared(message: Message, bot: Bot):
    """Админ выбрал человека кнопкой «➕ Добавить …»."""
    group = "lawyers" if message.users_shared.request_id == REQUEST_LAWYER else "admins"
    for user_id in message.users_shared.user_ids:
        await change_role(bot, message.from_user.id, group, user_id, add=True)


@router.callback_query(F.data.startswith("adm:rm:"), F.func(lambda c: is_admin(c.from_user.id)))
async def remove_button(call: CallbackQuery, bot: Bot):
    _, _, group, user_id = call.data.split(":")
    await call.answer()
    await call.message.edit_reply_markup(reply_markup=None)
    await change_role(bot, call.from_user.id, group, int(user_id), add=False)
