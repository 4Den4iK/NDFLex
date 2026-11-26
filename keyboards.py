"""Кнопки бота. Цвета кнопок (style) — возможность Bot API 9.4."""
from aiogram.enums import ButtonStyle
from aiogram.types import KeyboardButton, ReplyKeyboardMarkup
from aiogram.utils.keyboard import InlineKeyboardBuilder

import knowledge

BTN_SURVEY = "🧭 Подбор"
BTN_LAWYER = "👨‍⚖️ Юрист"
BTN_HELP = "❓ Как это работает"
BTN_SHARE_PHONE = "📱 Поделиться номером"
BTN_PHONE_CANCEL = "Отмена"
# клиент с открытой заявкой
BTN_STATUS = "📄 Статус заявки"
BTN_CLOSE = "❌ Закрыть заявку"
# юрист
BTN_QUEUE = "📥 Очередь"
BTN_MY = "📋 Мои заявки"
BTN_PAUSE = "⏸ Пауза"
BTN_FINISH = "✅ Закрыть текущую"
BTN_BREAK = "☕ Перерыв"
BTN_BACK = "▶️ Вернуться на линию"
BTN_LHELP = "❓ Подсказки"


def bottom_menu():
    """Постоянное меню внизу экрана."""
    return ReplyKeyboardMarkup(
        keyboard=[[KeyboardButton(text=BTN_SURVEY), KeyboardButton(text=BTN_LAWYER)],
                  [KeyboardButton(text=BTN_HELP)]],
        resize_keyboard=True,
        is_persistent=True,
        input_field_placeholder="Задай вопрос о вычетах и выплатах…",
    )


def main_menu():
    kb = InlineKeyboardBuilder()
    kb.button(text="🧭 Подобрать, что мне положено", callback_data="survey:start", style=ButtonStyle.PRIMARY)
    kb.button(text="💡 За что вообще можно вернуть деньги", callback_data="kb:overview")
    kb.adjust(1)
    return kb.as_markup()


def result_menu(item_ids):
    kb = InlineKeyboardBuilder()
    for item_id in item_ids:
        item = knowledge.BY_ID[item_id]
        kb.button(text=f"{item['emoji']} {item['title']}", callback_data=f"kb:{item_id}")
    kb.button(text="📝 Как подать на вычет", callback_data="kb:how_to_apply")
    kb.button(text="🔄 Пройти заново", callback_data="survey:start")
    kb.adjust(1)
    return kb.as_markup()


def card_menu(back_to_result):
    kb = InlineKeyboardBuilder()
    if back_to_result:
        kb.button(text="⬅️ К моему списку", callback_data="survey:show")
    else:
        kb.button(text="🧭 Подобрать, что мне положено", callback_data="survey:start", style=ButtonStyle.PRIMARY)
    kb.button(text="👨‍⚖️ Спросить юриста", callback_data="lawyer:start")
    kb.adjust(1)
    return kb.as_markup()


def answer_menu(user_id, followups):
    """Под ответом нейросети: подсказки следующих вопросов и юрист."""
    kb = InlineKeyboardBuilder()
    for i, question in enumerate(followups):
        kb.button(text=f"💬 {question}", callback_data=f"fq:{i}")
    kb.button(text="👨‍⚖️ Спросить юриста", callback_data="lawyer:start")
    kb.adjust(1)
    return kb.as_markup()


def cancel_menu():
    kb = InlineKeyboardBuilder()
    kb.button(text="Отмена", callback_data="lawyer:cancel")
    return kb.as_markup()


def client_ticket_keyboard():
    """Нижнее меню клиента, пока открыта заявка: ничего лишнего."""
    return ReplyKeyboardMarkup(
        keyboard=[[KeyboardButton(text=BTN_STATUS), KeyboardButton(text=BTN_CLOSE)]],
        resize_keyboard=True, is_persistent=True,
        input_field_placeholder="Сообщение юристу…",
    )


def client_status_menu(number, can_remind, can_reassign):
    kb = InlineKeyboardBuilder()
    if can_remind:
        kb.button(text="🔔 Напомнить юристам", callback_data=f"t:remind:{number}", style=ButtonStyle.PRIMARY)
    if can_reassign:
        kb.button(text="🔄 Попросить другого юриста", callback_data=f"t:reassign:{number}")
    kb.button(text="❌ Закрыть заявку", callback_data=f"t:close_ask:{number}", style=ButtonStyle.DANGER)
    kb.adjust(1)
    return kb.as_markup()


def confirm_close(number):
    kb = InlineKeyboardBuilder()
    kb.button(text="Да, закрыть", callback_data=f"t:close:{number}", style=ButtonStyle.DANGER)
    kb.button(text="Нет", callback_data="t:keep")
    kb.adjust(2)
    return kb.as_markup()


def lawyer_keyboard(on_break=False):
    return ReplyKeyboardMarkup(
        keyboard=[[KeyboardButton(text=BTN_QUEUE), KeyboardButton(text=BTN_MY)],
                  [KeyboardButton(text=BTN_PAUSE), KeyboardButton(text=BTN_FINISH)],
                  [KeyboardButton(text=BTN_BACK if on_break else BTN_BREAK), KeyboardButton(text=BTN_LHELP)]],
        resize_keyboard=True, is_persistent=True,
        input_field_placeholder="Сообщение клиенту по активной заявке…",
    )


def take_menu(number, active=None):
    """Если у юриста есть активная заявка — прямо на кнопке пишем, что она встанет на паузу."""
    kb = InlineKeyboardBuilder()
    text = f"⏸ Пауза #{active} и взять #{number}" if active else "✅ Взять заявку"
    kb.button(text=text, callback_data=f"take:{number}", style=ButtonStyle.SUCCESS)
    return kb.as_markup()


def rate_menu(number):
    kb = InlineKeyboardBuilder()
    kb.button(text="👍 Да", callback_data=f"t:rate:{number}:up")
    kb.button(text="👎 Нет", callback_data=f"t:rate:{number}:down")
    kb.adjust(2)
    return kb.as_markup()


def resume_menu(number):
    kb = InlineKeyboardBuilder()
    kb.button(text=f"▶️ Продолжить #{number}", callback_data=f"t:resume:{number}", style=ButtonStyle.PRIMARY)
    return kb.as_markup()


def my_tickets_menu(tickets):
    kb = InlineKeyboardBuilder()
    sizes = []
    for number, t in sorted(tickets.items()):
        row = 0
        if t["status"] == "paused":
            kb.button(text=f"▶️ #{number}", callback_data=f"t:resume:{number}")
            row += 1
        kb.button(text=f"🧠 #{number}", callback_data=f"t:summary:{number}")
        kb.button(text=f"🔒 #{number}", callback_data=f"t:close_ask:{number}")
        sizes.append(row + 2)
    kb.adjust(*sizes)
    return kb.as_markup()


def summary_menu(number):
    kb = InlineKeyboardBuilder()
    kb.button(text="🧠 Сводка", callback_data=f"t:summary:{number}")
    return kb.as_markup()


def confirm_send(number):
    kb = InlineKeyboardBuilder()
    kb.button(text="✅ Отправить", callback_data=f"t:send:{number}:yes", style=ButtonStyle.SUCCESS)
    kb.button(text="✖️ Отмена", callback_data=f"t:send:{number}:no")
    kb.adjust(2)
    return kb.as_markup()


def phone_request():
    """Штатная кнопка Telegram: отправляет номер самого пользователя."""
    return ReplyKeyboardMarkup(
        keyboard=[[KeyboardButton(text=BTN_SHARE_PHONE, request_contact=True)],
                  [KeyboardButton(text=BTN_PHONE_CANCEL)]],
        resize_keyboard=True, one_time_keyboard=True,
        input_field_placeholder="Нажми «Поделиться номером»",
    )


def lawyer_offer():
    kb = InlineKeyboardBuilder()
    kb.button(text="👨‍⚖️ Передать юристу", callback_data="lawyer:start", style=ButtonStyle.PRIMARY)
    kb.button(text="🧭 Подбор", callback_data="survey:start")
    kb.adjust(1)
    return kb.as_markup()
