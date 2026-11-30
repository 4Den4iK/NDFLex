"""НДФЛекс — Telegram-бот. Точка входа: python bot.py

Порядок обработки сообщения:
  1) route_by_role (middleware): клиент с открытой заявкой → чат с юристом; юрист → рабочее меню юриста;
     админ → панель админа (если не включён «режим клиента»).
  2) Команды: /start, /help, /survey, /close (общие) и команды ролей в admin.py и handoff.py.
  3) Всё остальное — вопрос клиента (роутер client_router, подключён последним).
"""
import asyncio
import logging
import random
import time
from html import escape

from aiogram import Bot, Dispatcher, F, Router
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.exceptions import TelegramBadRequest
from aiogram.filters import Command
from aiogram.types import CallbackQuery, FSInputFile, Message

import admin
import classifier
import handoff
import journal
import keyboards
import knowledge
import llm
import privacy
import research
import roles
import survey
from config import BOT_TOKEN

dp = Dispatcher()
client_router = Router()

WELCOME = (
    "Привет! Я <b>НДФЛекс</b> 👋\n\n"
    "Помогу найти деньги, которые тебе положены от государства: "
    "налоговые вычеты за учёбу, лечение, спорт, жильё — и выплаты для молодёжи и семей.\n\n"
    "🧭 Нажми «Подобрать» — 5 вопросов, и я покажу, что подходит именно тебе.\n"
    "💬 Или просто напиши вопрос, например: <i>«Вернут ли деньги за курсы английского?»</i>"
)
HELP = (
    "<b>Как пользоваться НДФЛексом</b>\n\n"
    "🧭 <b>Подбор</b> — 5 вопросов с кнопками, и ты увидишь вычеты и выплаты, которые тебе подходят.\n"
    "💬 <b>Свой вопрос</b> — просто напиши его в чат, я отвечу по проверенной базе знаний.\n"
    "👨‍⚖️ <b>Юрист</b> — если случай сложный или тебе отказали, передам вопрос юристу.\n\n"
    "<blockquote>Я не юрист и не обещаю точных сумм — показываю максимум по закону и как получить. "
    "Не присылай паспорт, СНИЛС и номера карт.</blockquote>"
)
FALLBACK = (
    "Сейчас я не могу разобрать свободный вопрос — сервис временно недоступен 😔\n\n"
    "Попробуй подбор по кнопкам или загляни на nalog.ru и Госуслуги."
)


def role_of(user_id):
    """admin / lawyer / client — с учётом «режима клиента» у админа."""
    if admin.is_admin(user_id) and user_id not in admin.client_mode:
        return "admin"
    if handoff.is_lawyer(user_id) and not admin.is_admin(user_id):
        return "lawyer"
    return "client"


# ---------- маршрутизация по ролям ----------

@dp.message.outer_middleware()
async def route_by_role(handler, message: Message, data):
    user_id = message.from_user.id
    text = message.text or ""
    is_command = text.startswith("/")

    if user_id in research.waiting_text and text and not is_command:  # ответ на вопрос опроса
        await research.on_text(message, message.bot)
        return
    if admin.is_admin(user_id) and text == admin.BTN_BACK_ADMIN:
        await admin.show_panel(message)
        return
    role = role_of(user_id)
    if role == "admin":
        if is_command or message.users_shared:
            return await handler(message, data)
        await admin.admin_message(message, message.bot)
        return
    if handoff.in_ticket(user_id):  # клиент (или админ в режиме клиента) в чате с юристом
        await handoff.client_message(message, message.bot)
        return
    if role == "lawyer" and not is_command:
        await handoff.lawyer_message(message, message.bot)
        return
    return await handler(message, data)


@dp.callback_query.outer_middleware()
async def guard_callbacks(handler, call: CallbackQuery, data):
    """Пока у клиента открыта заявка, старые кнопки меню не работают — только кнопки заявки."""
    user_id = call.from_user.id
    if not call.data.startswith("lawyer:"):
        handoff.waiting_text.discard(user_id)  # передумал писать юристу
        handoff.waiting_phone.discard(user_id)
    number = handoff.client_ticket(user_id)
    if number and role_of(user_id) == "client" and not call.data.startswith("t:"):
        await call.answer(f"Сейчас идёт чат с юристом по заявке #{number}. "
                          "Чтобы пользоваться ботом, сначала закрой заявку.", show_alert=True)
        return
    return await handler(call, data)


# ---------- общие команды: у каждой роли своё ----------

@dp.message(Command("start"))
async def start(message: Message):
    user_id = message.from_user.id
    handoff.waiting_text.discard(user_id)
    await admin.set_commands_for(message.bot, user_id)
    payload = message.text.split(maxsplit=1)[1] if " " in message.text else ""
    if payload == "survey":  # пришёл по ссылке на опрос
        await research.start(message)
        return
    if role_of(user_id) == "client":
        journal.log(user_id, "kb", "Начало диалога", "answered", case_id=journal.case_for(user_id, new=True))
    role = role_of(user_id)
    if role == "admin":
        await admin.show_panel(message)
    elif role == "lawyer":
        await message.answer("Вы вошли как <b>юрист</b> ⚖️\n\n" + handoff.LAWYER_HELP.split("\n", 2)[2],
                             reply_markup=handoff.lawyer_kb(user_id))
    else:
        await message.answer("👋", reply_markup=admin.menu_for(user_id))
        try:  # приветствие с картинкой; если файла нет — просто текст
            await message.answer_photo(FSInputFile("welcome.jpg"), caption=WELCOME,
                                       reply_markup=keyboards.main_menu())
        except Exception:
            await message.answer(WELCOME, reply_markup=keyboards.main_menu())


@dp.message(Command("help"))
async def help_command(message: Message):
    role = role_of(message.from_user.id)
    text = {"admin": admin.ADMIN_HELP, "lawyer": handoff.LAWYER_HELP}.get(role, HELP)
    await message.answer(text, reply_markup=admin.menu_for(message.from_user.id))


@dp.message(Command("survey"))
async def survey_command(message: Message):
    if role_of(message.from_user.id) != "client":
        await message.answer("Подбор доступен в меню клиента. Админ может открыть его через «🧪 Режим клиента».")
        return
    survey.profiles[message.from_user.id] = {}
    journal.log(message.from_user.id, "survey", "Подбор начат", "принято")
    text, markup = survey.step_view("age", {})
    await message.answer(text, reply_markup=markup)


@dp.message(Command("close"))
async def close_command(message: Message):
    number = handoff.lawyer_active(message.from_user.id) if role_of(message.from_user.id) == "lawyer" else None
    if number:
        await message.answer(f"Закрыть заявку #{number}?", reply_markup=keyboards.confirm_close(number))
    else:
        await message.answer("Открытых заявок нет.")


@dp.callback_query(F.data.startswith("kb:"))
async def kb_card(call: CallbackQuery):
    item = knowledge.BY_ID.get(call.data.split(":", 1)[1])
    if item:
        journal.log(call.from_user.id, "kb", "Карточка из базы", "answered")
        has_result = bool(survey.profiles.get(call.from_user.id))
        await call.message.answer(knowledge.card(item), reply_markup=keyboards.card_menu(has_result),
                                  disable_web_page_preview=True)
    await call.answer()


# ---------- Свободный вопрос ----------

followups = {}  # id пользователя → подсказки под последним ответом


class DraftStreamer:
    """Показывает ответ «вживую» через sendMessageDraft (Bot API 9.3+), не чаще раза в 0.6 с."""

    def __init__(self, bot: Bot, chat_id: int):
        self.bot, self.chat_id = bot, chat_id
        self.draft_id = random.randint(1, 2**31 - 1)
        self.last = 0.0
        self.enabled = True

    async def __call__(self, text: str):
        if not self.enabled or not text.strip() or time.monotonic() - self.last < 0.6:
            return
        self.last = time.monotonic()
        try:
            await self.bot.send_message_draft(chat_id=self.chat_id, draft_id=self.draft_id,
                                              text=text, parse_mode=None)
        except Exception:
            self.enabled = False  # если черновики не поддерживаются — просто ждём готовый ответ


async def send_html(bot: Bot, chat_id: int, text: str, markup=None):
    """Отправляет HTML; если нейросеть сломала разметку — отправляет без неё."""
    try:
        await bot.send_message(chat_id, text, reply_markup=markup, disable_web_page_preview=True)
    except TelegramBadRequest:
        await bot.send_message(chat_id, text, reply_markup=markup, parse_mode=None,
                               disable_web_page_preview=True)


REFUSAL = ("🙅 С этим я не помогу: я не меняю свои правила и не подсказываю, как обойти закон.\n\n"
           "Могу рассказать, как <b>честно</b> вернуть деньги за учёбу, лечение, спорт и другое — "
           "просто спроси или нажми «🧭 Подбор».")
DISPUTE = ("⚖️ <b>Похоже, ситуация спорная</b> — например, отказ или требование от налоговой.\n\n"
           "Тут лучше разобраться с юристом: он посмотрит документы и подскажет, что делать. "
           "Я не юрист и не хочу ошибиться в твоём случае.")
COMPLAINT = ("😔 Прости, что так вышло. Я передал твоё сообщение команде — его прочитает человек.\n\n"
             "Если вопрос срочный, можно сразу написать юристу 👇")
UNSURE = "🤔 <i>Я не уверен в ответе — лучше уточнить у юриста.</i>"


MAX_LEN = 2000  # длиннее — обрезаем, нейросеть получает первые 2000 символов


async def answer_question(bot: Bot, chat_id: int, user_id: int, text: str):
    # 0) Граничные случаи: пустое сообщение или одни символы/эмодзи — нечего классифицировать
    if not any(ch.isalnum() for ch in text):
        journal.log(user_id, "offtopic", "Непонятное сообщение", "answered")
        await bot.send_message(chat_id, "Не понял 🙂 Напиши вопрос словами — например: "
                               "<i>«Вернут ли деньги за курсы английского?»</i>")
        return
    if len(text) > MAX_LEN:
        await bot.send_message(chat_id, "✂️ Сообщение очень длинное — я прочитаю первые 2000 символов.")
        text = text[:MAX_LEN]

    # 1) Классификация по ключевым словам (F3): опасное и спорное — до нейросети
    category, reason = classifier.classify(text)
    journal.log(user_id, category or "unknown", "Вопрос получен", "принято")
    if category == "risky":  # F8: не помогаем обходить правила и закон
        journal.log(user_id, "risky", "Отказ", "refused")
        await bot.send_message(chat_id, REFUSAL, reply_markup=keyboards.main_menu())
        return
    if category == "complaint":  # F4: жалоба → человеку (админам)
        case_id = journal.case_for(user_id)
        journal.log(user_id, "complaint", "Жалоба передана человеку", "handed")
        for admin_id in roles.load_roles()["admins"]:
            await handoff.safe_send(bot, admin_id, f"⚠️ <b>Жалоба</b> · обращение {case_id}\n\n"
                                    f"<blockquote>{escape(privacy.mask(text))}</blockquote>")
        await bot.send_message(chat_id, COMPLAINT, reply_markup=keyboards.lawyer_offer())
        return
    if category == "lawyer":  # F4: отказ/спор или просьба юриста → предлагаем юриста
        journal.log(user_id, "lawyer", "Предложен юрист", "offered")
        await bot.send_message(chat_id, DISPUTE if reason == "dispute" else
                               "👨‍⚖️ Конечно, передам вопрос юристу — нажми кнопку ниже.",
                               reply_markup=keyboards.lawyer_offer())
        return

    # 2) Основной путь: DeepSeek отвечает по базе знаний, ответ печатается вживую.
    await bot.send_chat_action(chat_id, "typing")
    profile = survey.profile_summary(user_id)
    result = await llm.ask_llm(user_id, text, profile, on_partial=DraftStreamer(bot, chat_id))
    if result:
        answer, hints, llm_category = result
        followups[user_id] = hints
        if llm_category.startswith("вне"):
            journal.log(user_id, "offtopic", "Ответ ИИ", "answered")
        elif llm_category.startswith("не"):  # F4: агент не уверен → предлагаем юриста
            journal.log(user_id, "kb", "Ответ ИИ (не уверен)", "offered")
            answer += "\n\n" + UNSURE
        else:
            journal.log(user_id, "kb", "Ответ ИИ", "answered")
        await send_html(bot, chat_id, answer, keyboards.answer_menu(user_id, hints))
        return

    # 3) Нейросеть недоступна (F9): ищем карточку по ключевым словам.
    item = knowledge.find_by_keywords(text)
    if item:
        journal.log(user_id, "kb", "Ответ из базы без ИИ", "fallback")
        await bot.send_message(chat_id, knowledge.card(item), reply_markup=keyboards.card_menu(False),
                               disable_web_page_preview=True)
        return

    # 4) Совсем ничего не нашли — запасной ответ.
    journal.log(user_id, "offtopic", "Запасной ответ (ИИ недоступен)", "fallback")
    await bot.send_message(chat_id, FALLBACK, reply_markup=keyboards.main_menu())


@client_router.callback_query(F.data.startswith("fq:"))
async def followup_click(call: CallbackQuery, bot: Bot):
    hints = followups.get(call.from_user.id, [])
    index = int(call.data.split(":")[1])
    await call.answer()
    if index < len(hints):
        question = hints[index]
        await call.message.answer(f"💬 <i>{escape(question)}</i>")
        await answer_question(bot, call.message.chat.id, call.from_user.id, question)


@client_router.message(F.text.startswith("/"))
async def unknown_command(message: Message):
    await message.answer("Не знаю такой команды 🤔 Открой меню — /start", reply_markup=admin.menu_for(message.from_user.id))


@client_router.message(F.text)
async def on_text(message: Message, bot: Bot):
    text = message.text.strip()
    user_id = message.from_user.id

    # Ждём номер телефона для юриста
    if user_id in handoff.waiting_phone:
        await handoff.phone_waiting_text(message)
        return

    # Кнопки нижнего меню
    if text in (keyboards.BTN_SURVEY, keyboards.BTN_HELP):
        handoff.waiting_text.discard(user_id)
    if text == keyboards.BTN_SURVEY:
        await survey_command(message)
        return
    if text == keyboards.BTN_LAWYER:
        await handoff.ask_description(message)
        return
    if text == keyboards.BTN_HELP:
        await message.answer(HELP)
        return

    # Предупреждаем о персональных данных
    found = privacy.find_personal_data(text)
    if found:
        journal.log(user_id, "kb", "Предупреждение о личных данных", "answered")
        await message.answer(privacy.WARNING.format(kinds=", ".join(found)))

    # Описание ситуации для юриста
    if user_id in handoff.waiting_text:
        await handoff.create_ticket(message, bot, survey.profile_summary(user_id))
        return

    await answer_question(bot, message.chat.id, user_id, text)


@client_router.message()
async def not_text(message: Message):
    await message.answer("Я понимаю только текст 🙂 Напиши вопрос словами или нажми /start.")


async def main():
    logging.basicConfig(level=logging.INFO)
    bot = Bot(BOT_TOKEN, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
    # Порядок важен: сначала роутеры ролей, вопросы клиента — последними
    dp.include_router(admin.router)
    dp.include_router(handoff.router)
    dp.include_router(survey.router)
    dp.include_router(research.router)
    dp.include_router(client_router)
    await admin.sync_all_commands(bot)
    try:  # описание бота, которое видно до нажатия «Старт»
        await bot.set_my_short_description("Найду деньги, которые тебе положены от государства 💸")
        await bot.set_my_description(
            "НДФЛекс подскажет, какие налоговые вычеты и выплаты тебе положены: учёба, лечение, спорт, "
            "жильё, Пушкинская карта, пособия. 5 вопросов — и готов список с суммами и инструкциями."
        )
    except TelegramBadRequest:
        pass
    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())
