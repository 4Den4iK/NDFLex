"""Опрос аудитории по ссылке t.me/<бот>?start=survey.

Нужен для этапа 1 задания: собрать реальные вопросы людей для базы знаний.
Ответы — в research.json (в Git не попадает: там юзернеймы). Для отчёта есть обезличенная выгрузка.
"""
import csv
import io
import json
import time
from datetime import datetime
from zoneinfo import ZoneInfo
from html import escape
from pathlib import Path

from aiogram import Bot, F, Router
from aiogram.types import CallbackQuery, Message
from aiogram.utils.keyboard import InlineKeyboardBuilder

router = Router()
FILE = Path(__file__).parent / "research.json"
CONFETTI_EFFECT = "5046509860389126442"  # анимация 🎉 при отправке сообщения

QUESTIONS = [
    {"id": "age", "type": "one", "q": "Сколько тебе лет?",
     "opts": [("14_17", "14–17"), ("18_22", "18–22"), ("23_27", "23–27"), ("28_35", "28–35"), ("36", "36+")], "rows": [3, 2]},
    {"id": "status", "type": "one", "q": "Чем ты сейчас занимаешься?",
     "opts": [("study", "🎓 Учусь"), ("work", "💼 Работаю"), ("both", "🎓💼 Учусь и работаю"),
              ("self", "🧾 Самозанятый / фриланс"), ("other", "🌀 Другое")]},
    {"id": "got", "type": "one", "q": "Ты когда-нибудь получал налоговый вычет или выплату от государства?",
     "opts": [("deduction", "✅ Да, вычет"), ("payment", "✅ Да, выплату"),
              ("heard", "🤔 Нет, но слышал, что можно"), ("never", "🙈 Нет и не знал")]},
    {"id": "paid", "type": "multi", "q": "За что ты сам платил за последние 3 года?",
     "opts": [("edu", "🎓 Учёба, вуз, колледж"), ("courses", "💻 Онлайн-курсы, автошкола"),
              ("med", "🩺 Врачи, стоматолог"), ("drugs", "💊 Лекарства"), ("sport", "🏋️ Спорт, фитнес"),
              ("home", "🏠 Жильё, ипотека"), ("none", "🤷 Ничего из этого")]},
    {"id": "barrier", "type": "multi", "q": "Что мешает вернуть деньги от государства?",
     "opts": [("what", "❓ Не знаю, что мне положено"), ("how", "🧩 Не знаю, как оформить"),
              ("hard", "⏳ Долго и сложно"), ("docs", "📄 Нет документов или чеков"),
              ("fear", "😬 Боюсь ошибиться"), ("trust", "🙄 Не верю, что дадут"),
              ("nothing", "😎 Ничего, я уже всё получаю")]},
    {"id": "questions", "type": "multi", "custom": True,
     "q": "Что бы ты спросил у такого бота в первую очередь?",
     "opts": [("how_much", "💰 Сколько денег я могу вернуть?"), ("docs", "📄 Какие документы и чеки нужны?"),
              ("how", "📝 Как оформить без ошибок?"), ("wait", "⏳ Сколько ждать деньги?"),
              ("years", "🗓 За какие годы ещё можно вернуть?"), ("refused", "❌ Что делать, если отказали?"),
              ("parents", "👨‍👩‍👧 Могут ли родители вернуть за меня?"), ("family", "👪 Какие выплаты молодым семьям?")]},
    {"id": "lawyer", "type": "one",
     "q": "Доверил бы оформление юристу, если он берёт комиссию только с суммы, которую тебе вернут?",
     "opts": [("yes", "👍 Да"), ("maybe", "🤔 Возможно"), ("no", "👎 Нет, сделаю сам")], "rows": [2, 1]},
    {"id": "fee", "type": "one", "q": "Какая комиссия кажется честной?",
     "opts": [("5", "5%"), ("10", "10%"), ("15", "15%"), ("20", "20% и больше")], "rows": [2, 2],
     "only_if": ("lawyer", ("yes", "maybe"))},
    {"id": "format", "type": "one", "q": "Где тебе удобнее пользоваться таким сервисом?",
     "opts": [("tg", "💬 Telegram-бот"), ("app", "📱 Приложение"), ("site", "🌐 Сайт"), ("any", "🤷 Без разницы")], "rows": [2, 2]},
]
BY_ID = {q["id"]: q for q in QUESTIONS}

sessions = {}        # user_id → {"answers": {}, "step": int, "msg": message_id}
waiting_text = set() # ждём текстовый ответ


def msk(ts):
    """Дата по Москве — сервер может жить в другом часовом поясе."""
    return datetime.fromtimestamp(ts, ZoneInfo("Europe/Moscow")).strftime("%d.%m.%Y %H:%M")


def load():
    return json.loads(FILE.read_text(encoding="utf-8")) if FILE.exists() else []


responses = load()


def save():
    FILE.write_text(json.dumps(responses, ensure_ascii=False, indent=1), encoding="utf-8")


def visible(q, answers):
    cond = q.get("only_if")
    # пока на условие не ответили, считаем вопрос видимым — так счётчик «из N» не прыгает вверх
    return not cond or cond[0] not in answers or answers[cond[0]] in cond[1]


def steps(answers):
    return [q for q in QUESTIONS if visible(q, answers)]


def view(user_id):
    s = sessions[user_id]
    qs = steps(s["answers"])
    q = qs[s["step"]]
    n, total = s["step"] + 1, len(qs)
    bar = "▰" * n + "▱" * (total - n)
    text = f"📝 <b>Опрос НДФЛекса</b> · {n} из {total}\n{bar}\n\n<b>{escape(q['q'])}</b>"
    kb = InlineKeyboardBuilder()
    if q["type"] == "multi":
        text += "\n<i>Можно выбрать несколько</i>"
        chosen = s["answers"].get(q["id"], [])
        for key, label in q["opts"]:
            kb.button(text=("✅ " if key in chosen else "▫️ ") + label, callback_data=f"rs:{q['id']}:{key}")
        if q.get("custom"):
            mine = s["answers"].get("custom")
            if mine:
                text += f"\n\n✍️ Твой вопрос: <i>{escape(mine)}</i>"
            kb.button(text="✍️ Изменить свой вопрос" if mine else "✍️ Добавить свой вопрос",
                      callback_data="rs:_custom:_")
        kb.button(text="Дальше ➡️", callback_data=f"rs:{q['id']}:_next")
    elif q["type"] == "one":
        for key, label in q["opts"]:
            kb.button(text=label, callback_data=f"rs:{q['id']}:{key}")
    else:
        text += f"\n\n<i>{escape(q['hint'])}</i>"
        waiting_text.add(user_id)
    if s["step"] > 0:
        kb.button(text="⬅️ Назад", callback_data="rs:_back:_")
    sizes = list(q.get("rows") or [1] * len(q.get("opts", [])))
    if q["type"] == "multi":
        sizes += [1, 1] if q.get("custom") else [1]
    if s["step"] > 0:
        sizes.append(1)
    kb.adjust(*sizes)
    return text, kb.as_markup()


async def start(message: Message):
    """/start survey — первая точка входа по ссылке."""
    user_id = message.from_user.id
    if any(r["user_id"] == user_id for r in responses):
        kb = InlineKeyboardBuilder()
        kb.button(text="🔄 Пройти заново", callback_data="rs:_restart:_")
        kb.button(text="🧭 Узнать, что положено мне", callback_data="survey:start")
        kb.adjust(1)
        await message.answer("Ты уже прошёл опрос — спасибо! 💙 Хочешь пройти ещё раз?", reply_markup=kb.as_markup())
        return
    await message.answer(
        "👋 Привет! Это <b>НДФЛекс</b> — бот, который помогает вернуть деньги от государства.\n\n"
        "Мы делаем его для молодёжи и хотим понять, что вам на самом деле важно. "
        "Ответь на <b>9 коротких вопросов</b> — это займёт меньше минуты, всё кнопками.\n\n"
        "<blockquote>Опрос анонимный для отчёта: в результатах учебного проекта не будет "
        "ни имён, ни юзернеймов.</blockquote>")
    await begin(message.bot, user_id)


async def begin(bot: Bot, user_id):
    sessions[user_id] = {"answers": {}, "step": 0}
    text, markup = view(user_id)
    sent = await bot.send_message(user_id, text, reply_markup=markup)
    sessions[user_id]["msg"] = sent.message_id


@router.callback_query(F.data.startswith("rs:"))
async def on_button(call: CallbackQuery, bot: Bot):
    user_id = call.from_user.id
    _, qid, value = call.data.split(":")
    if qid == "_restart":
        await call.answer()
        await begin(bot, user_id)
        return
    s = sessions.get(user_id)
    if not s or call.message.message_id != s.get("msg"):
        await call.answer("Этот опрос уже неактуален — открой ссылку ещё раз", show_alert=True)
        return
    waiting_text.discard(user_id)
    if qid == "_custom":
        waiting_text.add(user_id)
        kb = InlineKeyboardBuilder()
        kb.button(text="⬅️ Вернуться к вариантам", callback_data="rs:_cancel:_")
        await call.message.edit_text("✍️ <b>Напиши свой вопрос одним сообщением</b>\n\n"
                                     "<i>Например: «Вернут ли деньги за курсы английского?»</i>",
                                     reply_markup=kb.as_markup())
        await call.answer()
        return
    if qid == "_cancel":
        await call.answer()
        await show_step(bot, user_id)
        return
    if qid == "_back":
        s["step"] = max(0, s["step"] - 1)
    else:
        q = BY_ID[qid]
        if q["type"] == "multi" and value != "_next":
            chosen = s["answers"].setdefault(qid, [])
            chosen.remove(value) if value in chosen else chosen.append(value)
            text, markup = view(user_id)
            await call.message.edit_text(text, reply_markup=markup)
            await call.answer()
            return
        if q["type"] == "multi" and not s["answers"].get(qid) and not (q.get("custom") and s["answers"].get("custom")):
            await call.answer("Выбери хотя бы один вариант 🙂", show_alert=True)
            return
        if q["type"] == "one":
            s["answers"][qid] = value
        s["step"] += 1
    await call.answer()
    await show_step(bot, user_id)


async def on_text(message: Message, bot: Bot):
    """Текстовый ответ на открытый вопрос."""
    user_id = message.from_user.id
    s = sessions.get(user_id)
    if not s:
        waiting_text.discard(user_id)
        return
    text = (message.text or "").strip()
    if len(text) < 5:
        await message.answer("Слишком коротко — напиши вопрос чуть подробнее 🙏")
        return
    waiting_text.discard(user_id)
    s["answers"]["custom"] = text[:500]  # свой вопрос; остаёмся на том же шаге
    try:
        await message.delete()  # чтобы опрос оставался одним аккуратным сообщением
    except Exception:
        pass
    await show_step(bot, user_id)


async def show_step(bot: Bot, user_id):
    s = sessions[user_id]
    if s["step"] >= len(steps(s["answers"])):
        await finish(bot, user_id)
        return
    text, markup = view(user_id)
    await bot.edit_message_text(text, chat_id=user_id, message_id=s["msg"], reply_markup=markup)


async def finish(bot: Bot, user_id):
    s = sessions.pop(user_id)
    chat = await bot.get_chat(user_id)
    responses[:] = [r for r in responses if r["user_id"] != user_id]  # повторное прохождение заменяет старое
    responses.append({"user_id": user_id, "username": chat.username or "", "name": chat.full_name,
                      "time": time.time(), "answers": s["answers"]})
    save()
    await bot.edit_message_text("📝 <b>Опрос НДФЛекса</b>\n▰▰▰▰▰▰▰▰▰\n\n✅ Пройден", chat_id=user_id,
                                message_id=s["msg"])
    kb = InlineKeyboardBuilder()
    kb.button(text="🧭 Узнать, что положено мне", callback_data="survey:start")
    text = ("🎉 <b>Спасибо!</b> Ты помог сделать НДФЛекс лучше.\n\n"
            "А теперь проверь себя: за 5 вопросов покажу, какие вычеты и выплаты положены именно тебе 👇")
    try:
        await bot.send_message(user_id, text, reply_markup=kb.as_markup(), message_effect_id=CONFETTI_EFFECT)
    except Exception:
        await bot.send_message(user_id, text, reply_markup=kb.as_markup())


# ---------- для админа ----------

def label(qid, key):
    return dict(BY_ID[qid]["opts"]).get(key, key)


def stats_text():
    if not responses:
        return "📝 Пока никто не прошёл опрос. Отправь ссылку друзьям 👇"
    total = len(responses)
    lines = [f"📝 <b>Опрос: {total} ответ(ов)</b>"]
    for q in QUESTIONS:
        if q["type"] == "text":
            continue
        counts = {}
        for r in responses:
            value = r["answers"].get(q["id"])
            for key in (value if isinstance(value, list) else [value] if value else []):
                counts[key] = counts.get(key, 0) + 1
        if not counts:
            continue
        lines.append(f"\n<b>{escape(q['q'].splitlines()[0])}</b>")
        for key, label_ in q["opts"]:
            n = counts.get(key, 0)
            if n:
                bar = "▇" * max(1, round(n / total * 10))
                lines.append(f"{bar} {escape(label_)} — {n} ({round(n / total * 100)}%)")
    return "\n".join(lines)


def questions_text():
    items = [r["answers"]["custom"] for r in responses if r["answers"].get("custom")]
    if not items:
        return ""
    body = "\n".join(f"{i}. {escape(t)}" for i, t in enumerate(items, 1))
    return f"✍️ <b>Свои вопросы людей:</b>\n<blockquote expandable>{body}</blockquote>"


def to_csv(anonymous):
    buffer = io.StringIO()
    writer = csv.writer(buffer, delimiter=";")
    head = ([] if anonymous else ["user_id", "username", "имя"]) + ["дата"] + \
           [q["q"].splitlines()[0] for q in QUESTIONS] + ["Свой вопрос"]
    writer.writerow(head)
    for i, r in enumerate(responses, 1):
        row = [] if anonymous else [r["user_id"], r["username"], r["name"]]
        row.append(msk(r["time"]))
        for q in QUESTIONS:
            value = r["answers"].get(q["id"], "")
            if q["type"] == "one" and value:
                value = label(q["id"], value)
            elif q["type"] == "multi":
                value = ", ".join(label(q["id"], v) for v in value or [])
            row.append(value)
        row.append(r["answers"].get("custom", ""))
        writer.writerow(row)
    return buffer.getvalue().encode("utf-8-sig")


def to_xlsx(anonymous):
    """Excel: лист «Ответы» (по человеку в строке), «Статистика» и «Вопросы людей»."""
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill

    head_font, head_fill = Font(bold=True, color="FFFFFF"), PatternFill("solid", fgColor="2BB673")
    wrap = Alignment(wrap_text=True, vertical="top")
    wb = Workbook()

    ws = wb.active
    ws.title = "Ответы"
    head = ([] if anonymous else ["user_id", "username", "Имя"]) + ["Дата"] + \
           [q["q"].splitlines()[0] for q in QUESTIONS] + ["Свой вопрос"]
    ws.append(head)
    for r in responses:
        row = [] if anonymous else [r["user_id"], "@" + r["username"] if r["username"] else "", r["name"]]
        row.append(msk(r["time"]))
        for q in QUESTIONS:
            value = r["answers"].get(q["id"], "")
            if q["type"] == "one" and value:
                value = label(q["id"], value)
            elif q["type"] == "multi":
                value = ", ".join(label(q["id"], v) for v in value or [])
            row.append(value)
        row.append(r["answers"].get("custom", ""))
        ws.append(row)
    for cell in ws[1]:
        cell.font, cell.fill, cell.alignment = head_font, head_fill, wrap
    for col in ws.columns:
        ws.column_dimensions[col[0].column_letter].width = 45 if "вопрос" in str(col[0].value).lower() else 22
        for cell in col[1:]:
            cell.alignment = wrap
    ws.freeze_panes = "A2"

    st = wb.create_sheet("Статистика")
    st.append(["Вопрос", "Ответ", "Человек", "%"])
    total = len(responses) or 1
    for q in QUESTIONS:
        if q["type"] == "text":
            continue
        for key, text in q["opts"]:
            n = sum(1 for r in responses if key == r["answers"].get(q["id"])
                    or key in (r["answers"].get(q["id"]) if isinstance(r["answers"].get(q["id"]), list) else []))
            st.append([q["q"].splitlines()[0], text, n, round(n / total * 100)])
    for cell in st[1]:
        cell.font, cell.fill = head_font, head_fill
    st.column_dimensions["A"].width, st.column_dimensions["B"].width = 60, 35

    qs = wb.create_sheet("Свои вопросы")
    qs.append(["№", "Вопрос"])
    for number, question in enumerate(all_custom(), 1):
        qs.append([number, question])
    for cell in qs[1]:
        cell.font, cell.fill = head_font, head_fill
    qs.column_dimensions["B"].width = 90

    buffer = io.BytesIO()
    wb.save(buffer)
    return buffer.getvalue()


def all_custom():
    return [r["answers"]["custom"] for r in responses if r["answers"].get("custom")]


def all_questions():
    """Для сводки ИИ: выбранные готовые вопросы (с количеством) и свои вопросы людей."""
    counts = {}
    for r in responses:
        for key in r["answers"].get("questions", []):
            counts[key] = counts.get(key, 0) + 1
    picked = [f"{label('questions', k)} — выбрали {n} чел." for k, n in counts.items()]
    return picked + [f"Свой вопрос: {q}" for q in all_custom()]
