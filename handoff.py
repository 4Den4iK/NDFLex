"""Заявки юристу.

Статусы заявки:
  waiting — ждёт юриста (в очереди)
  active  — юрист ведёт её сейчас (у юриста может быть только одна активная)
  paused  — юрист отложил её и занимается другой (клиент этого не видит)
  closed  — закрыта

Правила:
  • У клиента одна открытая заявка. Пока она открыта, клиент «в чате с юристом»: всё, что он пишет,
    уходит в заявку, меню бота недоступно. Повторное «Юрист» показывает статус, а не создаёт дубль.
  • Через 1 час без юриста клиент может напомнить юристам, через 3 часа без ответа — попросить другого.
  • Юрист пишет в активную заявку; «Ответить» на сообщение клиента — ответ в его заявку.
    Взял новую — текущая встаёт на паузу.
  • Перерыв: новые заявки юристу не приходят; сообщения из заявок на паузе копятся и придут после
    перерыва. Приходят только сообщения клиента активной заявки.
  • Переписка сохраняется в заявке (личные данные скрыты) — по ней ИИ делает сводку для юриста.
  • Всё хранится в tickets.json — перезапуск бота ничего не теряет.
"""
import json
import time
from html import escape
from pathlib import Path

from aiogram import Bot, F, Router
from aiogram.filters import Command
from aiogram.types import CallbackQuery, Message

import clients
import journal
import keyboards
import llm
import privacy
import roles

router = Router()

TICKETS_FILE = Path(__file__).parent / "tickets.json"
REMIND_AFTER = 60 * 60          # через час без юриста можно напомнить
REASSIGN_AFTER = 3 * 60 * 60    # через 3 часа без ответа можно попросить другого юриста
CONFIRM_AFTER = 30 * 60         # если в заявке 30 минут тишина — переспросим юриста перед отправкой

# Клиент не видит паузу — для него заявка просто «у юриста»
CLIENT_STATUS = {"waiting": "⏳ ждёт юриста", "active": "🟢 юрист работает",
                 "paused": "🟢 юрист работает", "closed": "🔒 закрыта"}
LAWYER_STATUS = {"active": "🟢 активная", "paused": "⏸ на паузе"}

waiting_text = set()   # клиенты, от которых ждём описание ситуации
waiting_phone = set()  # клиенты, от которых ждём номер телефона
reply_map = {}         # (id юриста, id сообщения) → номер заявки, для «Ответить»
pending = {}           # id юриста → {"number": N, "messages": [сообщения]} — ждут подтверждения


# ---------- хранение ----------

def load():
    if TICKETS_FILE.exists():
        data = json.loads(TICKETS_FILE.read_text(encoding="utf-8"))
        return (data["next"], {int(k): v for k, v in data["tickets"].items()},
                {int(k): v for k, v in data.get("breaks", {}).items()})
    return 1, {}, {}


next_number, tickets, breaks = load()   # breaks: {id юриста: True}


def save():
    TICKETS_FILE.write_text(json.dumps({"next": next_number, "tickets": tickets, "breaks": breaks},
                                       ensure_ascii=False, indent=1), encoding="utf-8")


def client_ticket(user_id):
    for number, t in tickets.items():
        if t["client"] == user_id and t["status"] != "closed":
            return number
    return None


def in_ticket(user_id):
    return client_ticket(user_id) is not None


def lawyer_tickets(lawyer_id):
    return {n: t for n, t in tickets.items() if t["lawyer"] == lawyer_id and t["status"] in ("active", "paused")}


def lawyer_active(lawyer_id):
    for number, t in tickets.items():
        if t["lawyer"] == lawyer_id and t["status"] == "active":
            return number
    return None


def is_lawyer(user_id):
    return user_id in roles.load_roles()["lawyers"]


def on_break(lawyer_id):
    return breaks.get(lawyer_id, False)


def lawyer_kb(lawyer_id):
    return keyboards.lawyer_keyboard(on_break(lawyer_id))


LAWYER_HELP = (
    "⚖️ <b>Подсказки для юриста</b>\n\n"
    "📥 <b>Очередь</b> — заявки, которые никто не взял. «Взять» — заявка станет активной.\n"
    "📋 <b>Мои заявки</b> — ваши заявки: продолжить, сводка, закрыть.\n"
    "⏸ <b>Пауза</b> — отложить текущую заявку, чтобы взять другую. Клиент этого не видит.\n"
    "✅ <b>Закрыть текущую</b> — завершить работу; клиент вернётся в меню и оценит помощь.\n"
    "☕ <b>Перерыв</b> — новые заявки не приходят; пишет только клиент активной заявки.\n"
    "🧠 <b>Сводка</b> — ИИ кратко перескажет ситуацию клиента и переписку.\n\n"
    "<blockquote>Ваши сообщения уходят клиенту активной заявки. Чтобы написать в другую заявку, "
    "нажмите «Ответить» на сообщении этого клиента. Взяли новую заявку — текущая сама встанет на паузу.</blockquote>"
)


def add_line(t, who, message):
    """Сохраняет сообщение в переписку заявки (личные данные скрываем)."""
    text = message.text or message.caption or ""
    if message.content_type != "text":
        text = f"[{message.content_type}] {text}".strip()
    t.setdefault("transcript", []).append({"who": who, "time": time.time(), "text": privacy.mask(text)[:1500]})
    t["transcript"] = t["transcript"][-200:]
    save()


def client_label(number):
    """«#3 · Иван (@ivan)» — чтобы юрист видел, кому пишет."""
    t = tickets[number]
    name = escape(t.get("client_name") or "клиент")
    return f"#{number} · {name}"


def touch(t):
    """Отмечаем, что в заявке только что было действие (диалог идёт)."""
    t["last_activity"] = time.time()


def ago(ts):
    minutes = int((time.time() - ts) // 60)
    if minutes < 60:
        return f"{minutes} мин назад"
    return f"{minutes // 60} ч {minutes % 60} мин назад"


async def safe_send(bot: Bot, chat_id, text, **kwargs):
    """Отправка, которая не роняет бота (например, если человек его заблокировал)."""
    try:
        return await bot.send_message(chat_id, text, **kwargs)
    except Exception:
        return None


async def safe_copy(bot: Bot, to_id, from_id, message_id):
    try:
        return await bot.copy_message(to_id, from_id, message_id)
    except Exception:
        return None


# ---------- клиент: создание заявки ----------

async def ask_description(message: Message):
    """Кнопка «Юрист». Если заявка уже есть — показываем её статус, дубль не создаём."""
    user_id = message.chat.id
    if client_ticket(user_id):
        await show_status(message.bot, user_id)
        return
    if not clients.has_phone(user_id):
        waiting_phone.add(user_id)
        await message.answer(
            "👨‍⚖️ <b>Связаться с юристом</b>\n\n"
            "Юрист консультирует лично, поэтому нам нужно знать, кому мы помогаем. "
            "Нажми кнопку ниже, чтобы поделиться своим номером телефона — вводить вручную ничего не нужно.\n\n"
            "<blockquote>Нажимая «Поделиться номером», ты соглашаешься, что номер увидит юрист, который "
            "возьмёт заявку. Номер хранится отдельно, не попадает в журнал и не передаётся третьим лицам.</blockquote>",
            reply_markup=keyboards.phone_request(),
        )
        return
    waiting_text.add(user_id)
    await message.answer(
        "👨‍⚖️ <b>Связаться с юристом</b>\n\n"
        "Опиши ситуацию одним сообщением: что случилось и какой нужен результат.\n"
        "<blockquote>Например: «Налоговая отказала в вычете за учёбу, пишут, что у школы нет лицензии. "
        "Что делать?»</blockquote>"
        "Не присылай паспорт, СНИЛС и номера карт — юрист сам скажет, если что-то понадобится.",
        reply_markup=keyboards.cancel_menu(),
    )


@router.callback_query(F.data == "lawyer:start")
async def on_lawyer_button(call: CallbackQuery):
    await call.answer()
    await ask_description(call.message)


@router.message(F.contact)
async def on_contact(message: Message):
    user_id = message.from_user.id
    if user_id not in waiting_phone:
        await message.answer("Номер нужен только для обращения к юристу. Нажми «👨‍⚖️ Юрист», если хочешь связаться.")
        return
    if message.contact.user_id != user_id:  # прислали чужой контакт
        await message.answer("Нужен именно твой номер — нажми кнопку «📱 Поделиться номером».",
                             reply_markup=keyboards.phone_request())
        return
    waiting_phone.discard(user_id)
    clients.upsert(message.from_user, message.contact.phone_number)
    await message.answer("✅ Спасибо, номер сохранён.", reply_markup=keyboards.bottom_menu())
    await ask_description(message)


async def phone_waiting_text(message: Message):
    """Клиент пишет текст, пока мы ждём номер."""
    if message.text == keyboards.BTN_PHONE_CANCEL:
        waiting_phone.discard(message.from_user.id)
        await message.answer("Ок, отменил. Если понадобится юрист — кнопка «👨‍⚖️ Юрист».",
                             reply_markup=keyboards.bottom_menu())
        return
    await message.answer("Чтобы передать вопрос юристу, нажми кнопку «📱 Поделиться номером» внизу. "
                         "Или «Отмена», чтобы вернуться.", reply_markup=keyboards.phone_request())


@router.callback_query(F.data == "lawyer:cancel")
async def on_cancel(call: CallbackQuery):
    waiting_text.discard(call.from_user.id)
    await call.message.edit_text("Ок, отменил. Если понадобится — кнопка «👨‍⚖️ Юрист» внизу.")
    await call.answer()


async def create_ticket(message: Message, bot: Bot, profile=""):
    global next_number
    user_id = message.from_user.id
    waiting_text.discard(user_id)
    if client_ticket(user_id):  # защита от двойного нажатия
        await show_status(bot, user_id)
        return None
    if not roles.load_roles()["lawyers"]:
        await message.answer("😔 Сейчас нет доступных юристов. Попробуй чуть позже.")
        return None
    if not clients.has_phone(user_id):  # на всякий случай: без номера заявку не создаём
        await ask_description(message)
        return None

    number = next_number
    next_number += 1
    now = time.time()
    user = message.from_user
    client_name = user.full_name + (f" (@{user.username})" if user.username else "")
    card = clients.upsert(message.from_user)
    clients.add_ticket(user_id, number)
    case_id = journal.case_for(user_id)
    journal.log(user_id, "lawyer", "Заявка юристу создана", "handed", case_id=case_id)
    tickets[number] = {"client": user_id, "phone": card["phone"], "case_id": case_id, "lawyer": None, "status": "waiting", "text": message.text,
                       "profile": profile, "client_name": client_name, "last_activity": now, "created": now, "reminded": now, "taken": None,
                       "last_lawyer_msg": None, "closed": None, "rating": None,
                       "queued": [], "held": [], "notices": [],
                       "transcript": [{"who": "client", "time": now, "text": privacy.mask(message.text)}]}
    save()
    notified = await notify_lawyers(bot, number)
    note = ("Как только юрист подключится, я сообщу." if notified else
            "Сейчас все юристы на перерыве — ответ может прийти чуть позже, заявка уже в очереди.")
    await message.answer(
        f"✅ <b>Заявка #{number} отправлена юристам.</b>\n\n"
        f"Теперь ты в чате с юристом: всё, что напишешь, попадёт в заявку. {note}",
        reply_markup=keyboards.client_ticket_keyboard(),
    )
    return number


def ticket_text(number, t):
    profile = f"\n\n<i>Анкета: {escape(t['profile'])}</i>" if t.get("profile") else ""
    phone = f"📱 <code>{escape(t['phone'])}</code>\n" if t.get("phone") else ""
    return f"{phone}<blockquote expandable>{escape(t['text'])}{profile}</blockquote>"


async def notify_lawyers(bot: Bot, number, exclude=None):
    """Рассылает заявку юристам, которые не на перерыве. Возвращает, сколько получили."""
    t = tickets[number]
    t["notices"] = []
    for lawyer_id in roles.load_roles()["lawyers"]:
        if lawyer_id == exclude or on_break(lawyer_id):
            continue
        sent = await safe_send(bot, lawyer_id, f"📥 <b>Новая заявка {client_label(number)}</b>\n\n{ticket_text(number, t)}",
                               reply_markup=keyboards.take_menu(number, lawyer_active(lawyer_id)))
        if sent:
            t["notices"].append([lawyer_id, sent.message_id])
    save()
    return len(t["notices"])


# ---------- клиент: статус, напоминание, смена юриста, закрытие, оценка ----------

async def show_status(bot: Bot, user_id):
    number = client_ticket(user_id)
    if not number:
        await safe_send(bot, user_id, "Открытых заявок нет.", reply_markup=keyboards.bottom_menu())
        return
    t = tickets[number]
    now = time.time()
    lines = [f"📄 <b>Заявка #{number}</b> — {CLIENT_STATUS[t['status']]}", f"Создана {ago(t['created'])}"]
    can_remind = t["status"] == "waiting" and now - t["reminded"] >= REMIND_AFTER
    last = t["last_lawyer_msg"] or t["taken"] or now
    can_reassign = t["status"] in ("active", "paused") and now - last >= REASSIGN_AFTER
    if t["status"] == "waiting" and not can_remind:
        lines.append("Напомнить юристам можно через час после отправки.")
    if t["status"] in ("active", "paused"):
        lines.append(f"Юрист последний раз писал {ago(last)}." if t["last_lawyer_msg"] else "Юрист ещё не писал.")
    lines.append("\nПока заявка открыта, все твои сообщения уходят юристу.")
    await safe_send(bot, user_id, "\n".join(lines),
                    reply_markup=keyboards.client_status_menu(number, can_remind, can_reassign))


@router.callback_query(F.data.startswith("t:remind:"))
async def remind(call: CallbackQuery, bot: Bot):
    number = int(call.data.split(":")[2])
    t = tickets.get(number)
    if not t or t["client"] != call.from_user.id or t["status"] != "waiting":
        await call.answer("Заявка уже у юриста или закрыта", show_alert=True)
        return
    if time.time() - t["reminded"] < REMIND_AFTER:
        await call.answer("Напомнить можно раз в час", show_alert=True)
        return
    t["reminded"] = time.time()
    await clear_notices(bot, number, "⚪️ Заявка #{n} отправлена повторно — смотрите новое сообщение.")
    notified = await notify_lawyers(bot, number)
    await call.answer("Напомнил юристам 🔔" if notified else "Все юристы сейчас на перерыве, заявка в очереди",
                      show_alert=True)


@router.callback_query(F.data.startswith("t:reassign:"))
async def reassign(call: CallbackQuery, bot: Bot):
    number = int(call.data.split(":")[2])
    t = tickets.get(number)
    if not t or t["client"] != call.from_user.id or t["status"] not in ("active", "paused"):
        await call.answer("Сейчас это недоступно", show_alert=True)
        return
    if time.time() - (t["last_lawyer_msg"] or t["taken"]) < REASSIGN_AFTER:
        await call.answer("Попросить другого юриста можно через 3 часа без ответа", show_alert=True)
        return
    old = t["lawyer"]
    back_to_queue(t)
    await safe_send(bot, old, f"↩️ Клиент попросил другого юриста. Заявка #{number} вернулась в очередь.")
    await notify_lawyers(bot, number, exclude=old)
    await call.answer()
    await safe_send(bot, t["client"], f"🔄 Заявка #{number} снова в очереди — её увидят другие юристы.")


def back_to_queue(t):
    t.update(status="waiting", lawyer=None, taken=None, last_lawyer_msg=None, reminded=time.time())
    t["queued"] += t["held"]  # непрочитанное получит новый юрист
    t["held"] = []
    save()


@router.callback_query(F.data.startswith("t:close_ask:"))
async def close_ask(call: CallbackQuery):
    number = int(call.data.split(":")[2])
    await call.message.answer(f"Закрыть заявку #{number}?", reply_markup=keyboards.confirm_close(number))
    await call.answer()


@router.callback_query(F.data.startswith("t:close:"))
async def close_confirmed(call: CallbackQuery, bot: Bot):
    number = int(call.data.split(":")[2])
    t = tickets.get(number)
    user_id = call.from_user.id
    await call.answer()
    if not t or t["status"] == "closed":
        await call.message.edit_text("Эта заявка уже закрыта.")
        return
    if user_id not in (t["client"], t["lawyer"]):
        await call.message.edit_text("Это не ваша заявка.")
        return
    await call.message.edit_text(f"🔒 Заявка #{number} закрыта.")
    await close_ticket(bot, number, by="client" if user_id == t["client"] else "lawyer")


@router.callback_query(F.data == "t:keep")
async def keep(call: CallbackQuery):
    await call.message.edit_text("Хорошо, заявка остаётся открытой.")
    await call.answer()


async def close_ticket(bot: Bot, number, by):
    t = tickets[number]
    t["status"] = "closed"
    t["closed"] = time.time()
    save()
    journal.log(t["client"], "lawyer", "Заявка закрыта", "answered", case_id=t.get("case_id"))
    if t["lawyer"] is None:
        await clear_notices(bot, number, "⚪️ Заявка #{n} отменена клиентом.")
    if by == "client" and t["lawyer"]:
        await safe_send(bot, t["lawyer"], f"🔒 Клиент закрыл заявку #{number}.", reply_markup=lawyer_kb(t["lawyer"]))
    if by == "lawyer":
        await safe_send(bot, t["client"], f"🔒 Юрист закрыл заявку #{number}.")
    await safe_send(bot, t["client"], "Ты снова в главном меню 🙌", reply_markup=keyboards.bottom_menu())
    if t["lawyer"]:
        await safe_send(bot, t["client"], "Юрист помог разобраться?", reply_markup=keyboards.rate_menu(number))


@router.callback_query(F.data.startswith("t:rate:"))
async def rate(call: CallbackQuery):
    _, _, number, value = call.data.split(":")
    t = tickets.get(int(number))
    if t and t["client"] == call.from_user.id and t["rating"] is None:
        t["rating"] = value
        save()
    await call.message.edit_text("Спасибо за оценку! 💙")
    await call.answer()


async def clear_notices(bot: Bot, number, text):
    """Убирает кнопку «Взять заявку» у всех юристов."""
    for chat_id, msg_id in tickets[number]["notices"]:
        try:
            await bot.edit_message_text(text.format(n=number), chat_id=chat_id, message_id=msg_id)
        except Exception:
            pass
    tickets[number]["notices"] = []
    save()


# ---------- клиент: сообщения в заявке ----------

async def client_message(message: Message, bot: Bot):
    """Любое сообщение клиента с открытой заявкой."""
    user_id = message.from_user.id
    number = client_ticket(user_id)
    t = tickets[number]
    text = message.text or ""

    if text == keyboards.BTN_STATUS:
        await show_status(bot, user_id)
        return
    if text in (keyboards.BTN_CLOSE, "/close"):
        await message.answer(f"Закрыть заявку #{number}? Переписка с юристом закончится.",
                             reply_markup=keyboards.confirm_close(number))
        return
    if text.startswith("/"):
        await message.answer(f"Сейчас ты в чате с юристом по заявке #{number}. "
                             "Чтобы вернуться к боту, закрой заявку кнопкой «❌ Закрыть заявку».",
                             reply_markup=keyboards.client_ticket_keyboard())
        return

    add_line(t, "client", message)
    touch(t)
    if t["status"] == "waiting":
        t["queued"].append(message.message_id)  # перешлём юристу, когда он возьмёт заявку
        save()
        await message.answer("⏳ Юрист ещё не подключился. Сообщение сохранено — он увидит его сразу.")
        return

    lawyer_id = t["lawyer"]
    if t["status"] == "paused" and on_break(lawyer_id):
        t["held"].append(message.message_id)  # юрист на перерыве — придёт после него
        save()
        return
    await deliver_to_lawyer(bot, number, [message.message_id])


async def deliver_to_lawyer(bot: Bot, number, message_ids):
    t = tickets[number]
    lawyer_id = t["lawyer"]
    paused = t["status"] == "paused"
    header = f"👤 <b>{client_label(number)}</b>" + (" <i>· заявка на паузе</i>" if paused else "")
    head = await safe_send(bot, lawyer_id, header, reply_markup=keyboards.resume_menu(number) if paused else None)
    if head:
        reply_map[(lawyer_id, head.message_id)] = number
    for msg_id in message_ids:
        copy = await safe_copy(bot, lawyer_id, t["client"], msg_id)
        if copy:
            reply_map[(lawyer_id, copy.message_id)] = number


# ---------- юрист ----------

@router.callback_query(F.data.startswith("take:"))
async def take(call: CallbackQuery, bot: Bot):
    number = int(call.data.split(":")[1])
    lawyer_id = call.from_user.id
    t = tickets.get(number)
    if not is_lawyer(lawyer_id):
        await call.answer("Вы больше не юрист в этом боте", show_alert=True)
        return
    # Проверка и захват без await между ними: второй юрист уже увидит, что заявка занята
    if not t or t["status"] != "waiting":
        await call.answer("Эту заявку уже взяли или закрыли", show_alert=True)
        return
    current = lawyer_active(lawyer_id)
    if current:
        tickets[current]["status"] = "paused"   # клиенту об этом не сообщаем
    t.update(status="active", lawyer=lawyer_id, taken=time.time())
    touch(t)
    save()
    journal.log(t["client"], "lawyer", "Юрист взял заявку", "handed", case_id=t.get("case_id"))
    await call.answer("Заявка ваша ✅")

    for chat_id, msg_id in t["notices"]:
        if chat_id != lawyer_id:
            try:
                await bot.edit_message_text(f"⚪️ Заявку #{number} взял другой юрист.", chat_id=chat_id,
                                            message_id=msg_id)
            except Exception:
                pass
    try:
        await call.message.edit_reply_markup(reply_markup=None)
    except Exception:
        pass
    t["notices"] = []
    paused_note = f"\n⏸ Заявка #{current} поставлена на паузу." if current else ""
    await safe_send(bot, lawyer_id, f"🟢 Заявка #{number} теперь ваша.", reply_markup=lawyer_kb(lawyer_id))
    head = await safe_send(bot, lawyer_id,
                           f"🟢 <b>Вы ведёте заявку {client_label(number)}</b>{paused_note}\n\n{ticket_text(number, t)}\n"
                           "Пишите сообщения — они уйдут клиенту.", reply_markup=keyboards.summary_menu(number))
    if head:
        reply_map[(lawyer_id, head.message_id)] = number
    if any(r["who"] == "lawyer" for r in t.get("transcript", [])):
        await send_summary(bot, lawyer_id, number, note="Заявку раньше вёл другой юрист. ")
    queued, t["queued"] = t["queued"], []
    save()
    if queued:
        await deliver_to_lawyer(bot, number, queued)
    if not await safe_send(bot, t["client"], f"👨‍⚖️ <b>Юрист подключился к заявке #{number}.</b>\nПиши сюда — он ответит."):
        await close_ticket(bot, number, by="lawyer")
        await safe_send(bot, lawyer_id, f"Клиент заблокировал бота — заявка #{number} закрыта.")


@router.callback_query(F.data.startswith("t:resume:"))
async def resume(call: CallbackQuery, bot: Bot):
    number = int(call.data.split(":")[2])
    lawyer_id = call.from_user.id
    t = tickets.get(number)
    if not t or t["lawyer"] != lawyer_id or t["status"] != "paused":
        await call.answer("Эта заявка уже активна, закрыта или не ваша", show_alert=True)
        return
    current = lawyer_active(lawyer_id)
    if current:
        tickets[current]["status"] = "paused"
    t["status"] = "active"
    touch(t)
    held, t["held"] = t["held"], []
    save()
    await call.answer(f"Продолжаем #{number}")
    note = f" Заявка #{current} — на паузе." if current else ""
    head = await safe_send(bot, lawyer_id, f"▶️ <b>Вы снова ведёте заявку {client_label(number)}.</b>{note}\n\n{ticket_text(number, t)}\n"
                           "Забыли детали? Нажмите «🧠 Сводка».", reply_markup=keyboards.summary_menu(number))
    if head:
        reply_map[(lawyer_id, head.message_id)] = number
    if held:
        await deliver_to_lawyer(bot, number, held)


async def pause_active(bot: Bot, lawyer_id):
    number = lawyer_active(lawyer_id)
    if not number:
        await safe_send(bot, lawyer_id, "Сейчас нет активной заявки.")
        return
    tickets[number]["status"] = "paused"
    save()
    await safe_send(bot, lawyer_id,
                    f"⏸ <b>Заявка #{number} на паузе.</b>\n\n"
                    "• Клиент этого не видит и может писать — сообщения придут с пометкой «на паузе».\n"
                    "• Теперь можно взять новую заявку в «📥 Очередь».\n"
                    "• Вернуться — «📋 Мои заявки» → ▶️.")


async def toggle_break(bot: Bot, lawyer_id):
    if not on_break(lawyer_id):
        breaks[lawyer_id] = True
        save()
        active = lawyer_active(lawyer_id)
        note = (f"Приходят только сообщения клиента активной заявки #{active}." if active
                else "Новые заявки и сообщения приходить не будут.")
        await safe_send(bot, lawyer_id, f"☕ <b>Вы на перерыве.</b>\n\n• {note}\n"
                        "• Сообщения из заявок на паузе сохранятся и придут, когда вернётесь.\n"
                        "• Новые заявки увидят другие юристы.\n\n"
                        "Вернуться — кнопка «▶️ Вернуться на линию».", reply_markup=lawyer_kb(lawyer_id))
        return
    breaks.pop(lawyer_id, None)
    save()
    await safe_send(bot, lawyer_id, "▶️ <b>Вы снова на линии.</b> Новые заявки снова будут приходить. "
                    "Ниже — сообщения, которые пришли за перерыв.", reply_markup=lawyer_kb(lawyer_id))
    for number, t in lawyer_tickets(lawyer_id).items():
        if t["held"]:
            held, t["held"] = t["held"], []
            save()
            await deliver_to_lawyer(bot, number, held)
    waiting = sum(1 for t in tickets.values() if t["status"] == "waiting")
    if waiting:
        await safe_send(bot, lawyer_id, f"📥 В очереди {waiting} заявк(и) — откройте «📥 Очередь».")


async def show_queue(bot: Bot, lawyer_id):
    waiting = {n: t for n, t in tickets.items() if t["status"] == "waiting"}
    if not waiting:
        await safe_send(bot, lawyer_id, "📭 Очередь пуста.")
        return
    active = lawyer_active(lawyer_id)
    hint = f" Если взять новую, заявка #{active} встанет на паузу." if active else ""
    await safe_send(bot, lawyer_id, f"📥 <b>В очереди: {len(waiting)}</b>.{hint}")
    for number, t in sorted(waiting.items()):
        await safe_send(bot, lawyer_id, f"📥 <b>Заявка {client_label(number)}</b> · {ago(t['created'])}\n\n{ticket_text(number, t)}",
                        reply_markup=keyboards.take_menu(number, active))


async def show_my(bot: Bot, lawyer_id):
    mine = lawyer_tickets(lawyer_id)
    if not mine:
        await safe_send(bot, lawyer_id, "У вас нет заявок в работе. Новые — в «📥 Очередь».")
        return
    lines = ["📋 <b>Ваши заявки</b>"]
    for number, t in sorted(mine.items()):
        unread = f" · 💬 {len(t['held'])} новых" if t["held"] else ""
        lines.append(f"{client_label(number)} — {LAWYER_STATUS[t['status']]}, взята {ago(t['taken'])}{unread}")
    lines.append("\n<i>▶️ — сделать активной, 🧠 — сводка от ИИ, 🔒 — закрыть.</i>")
    await safe_send(bot, lawyer_id, "\n".join(lines), reply_markup=keyboards.my_tickets_menu(mine))


async def lawyer_message(message: Message, bot: Bot):
    """Любое сообщение юриста, кроме команд."""
    lawyer_id = message.from_user.id
    text = message.text or ""
    if text == keyboards.BTN_QUEUE:
        await show_queue(bot, lawyer_id)
        return
    if text == keyboards.BTN_MY:
        await show_my(bot, lawyer_id)
        return
    if text in (keyboards.BTN_BREAK, keyboards.BTN_BACK):
        await toggle_break(bot, lawyer_id)
        return
    if text == keyboards.BTN_PAUSE:
        await pause_active(bot, lawyer_id)
        return
    if text == keyboards.BTN_FINISH:
        number = lawyer_active(lawyer_id)
        if not number:
            await message.answer("Сейчас нет активной заявки. Закрыть другую — в «📋 Мои заявки».")
            return
        await message.answer(f"Закрыть заявку #{number}?\n\n<i>Клиент вернётся в главное меню и сможет "
                             "оценить помощь. Открыть заявку снова будет нельзя.</i>",
                             reply_markup=keyboards.confirm_close(number))
        return
    if text == keyboards.BTN_LHELP:
        await message.answer(LAWYER_HELP)
        return

    # Куда отправить: заявка из «Ответить» (адресат явный) или активная заявка
    number, explicit = None, False
    if message.reply_to_message:
        number = reply_map.get((lawyer_id, message.reply_to_message.message_id))
        explicit = number is not None
    number = number or lawyer_active(lawyer_id)
    t = tickets.get(number) if number else None
    if not t or t["lawyer"] != lawyer_id or t["status"] == "closed":
        await message.answer("Нет активной заявки. Выберите её в «📋 Мои заявки» или возьмите новую в «📥 Очередь».",
                             reply_markup=lawyer_kb(lawyer_id))
        return

    # Уже ждём подтверждения по этой заявке — добавляем сообщение к ожидающим
    waiting = pending.get(lawyer_id)
    if waiting and waiting["number"] == number and not explicit:
        waiting["messages"].append(message)
        return
    # Долгая тишина в заявке — переспрашиваем, чтобы не написать не тому клиенту
    silent = time.time() - t.get("last_activity", 0) > CONFIRM_AFTER
    if silent and not explicit:
        pending[lawyer_id] = {"number": number, "messages": [message]}
        await message.answer(f"❓ В заявке {client_label(number)} давно не было сообщений.\n"
                             f"<b>Отправить клиенту {client_label(number)}?</b>",
                             reply_markup=keyboards.confirm_send(number))
        return
    await send_to_client(bot, lawyer_id, number, [message])


async def send_to_client(bot: Bot, lawyer_id, number, messages):
    """Копирует сообщения юриста клиенту и сохраняет их в переписку заявки."""
    t = tickets[number]
    delivered = bool(await safe_send(bot, t["client"], f"👨‍⚖️ <b>Юрист</b> · заявка #{number}"))
    for m in messages:
        if delivered and not await safe_copy(bot, t["client"], lawyer_id, m.message_id):
            delivered = False
        if delivered:
            add_line(t, "lawyer", m)
    if not delivered:
        await close_ticket(bot, number, by="lawyer")
        await safe_send(bot, lawyer_id, f"Клиент недоступен (заблокировал бота) — заявка #{number} закрыта.")
        return
    t["last_lawyer_msg"] = time.time()
    touch(t)
    save()


@router.callback_query(F.data.startswith("t:send:"))
async def confirm_send(call: CallbackQuery, bot: Bot):
    _, _, number, answer = call.data.split(":")
    number = int(number)
    lawyer_id = call.from_user.id
    waiting = pending.pop(lawyer_id, None)
    await call.answer()
    if not waiting or waiting["number"] != number:
        await call.message.edit_text("Это подтверждение уже неактуально.")
        return
    if answer == "no":
        await call.message.edit_text(f"✖️ Не отправлено. Сообщения для {client_label(number)} отменены.")
        return
    t = tickets.get(number)
    if not t or t["lawyer"] != lawyer_id or t["status"] == "closed":
        await call.message.edit_text("Заявка уже закрыта или передана — сообщение не отправлено.")
        return
    await send_to_client(bot, lawyer_id, number, waiting["messages"])
    await call.message.edit_text(f"✅ Отправлено клиенту {client_label(number)}.")


async def send_summary(bot: Bot, lawyer_id, number, note=""):
    t = tickets[number]
    await bot.send_chat_action(lawyer_id, "typing")
    summary = await llm.summarize(t.get("transcript", []), t.get("profile", ""))
    if summary:
        text = f"🧠 <b>Сводка по заявке #{number}</b>\n<i>{note}Сделана ИИ — сверяйтесь с перепиской.</i>\n\n{summary}"
    else:  # ИИ недоступен — покажем последние сообщения как есть
        last = t.get("transcript", [])[-8:]
        lines = [f"{'👤' if r['who'] == 'client' else '👨‍⚖️'} {escape(r['text'])}" for r in last]
        text = f"🧠 <b>Заявка #{number}</b> — ИИ сейчас недоступен, последние сообщения:\n\n" + "\n".join(lines)
    try:
        await bot.send_message(lawyer_id, text)
    except Exception:
        await safe_send(bot, lawyer_id, text, parse_mode=None)


@router.callback_query(F.data.startswith("t:summary:"))
async def summary_button(call: CallbackQuery, bot: Bot):
    number = int(call.data.split(":")[2])
    t = tickets.get(number)
    if not t or t["lawyer"] != call.from_user.id:
        await call.answer("Сводка доступна только юристу, который ведёт заявку", show_alert=True)
        return
    await call.answer("Готовлю сводку…")
    await send_summary(bot, call.from_user.id, number)


async def release_all(bot: Bot, lawyer_id):
    """Юриста удалили из списка — его заявки возвращаются в очередь."""
    breaks.pop(lawyer_id, None)
    for number, t in list(lawyer_tickets(lawyer_id).items()):
        back_to_queue(t)
        await notify_lawyers(bot, number)


# ---------- команды юриста (дублируют кнопки) ----------

def _lawyer(message: Message):
    return is_lawyer(message.from_user.id) and message.from_user.id not in roles.load_roles()["admins"]


@router.message(Command("queue"), F.func(_lawyer))
async def queue_command(message: Message, bot: Bot):
    await show_queue(bot, message.from_user.id)


@router.message(Command("my"), F.func(_lawyer))
async def my_command(message: Message, bot: Bot):
    await show_my(bot, message.from_user.id)


@router.message(Command("pause"), F.func(_lawyer))
async def pause_command(message: Message, bot: Bot):
    await pause_active(bot, message.from_user.id)


@router.message(Command("break"), F.func(_lawyer))
async def break_command(message: Message, bot: Bot):
    await toggle_break(bot, message.from_user.id)
