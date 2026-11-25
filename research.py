"""Опрос аудитории по ссылке t.me/<бот>?start=survey.

Нужен для этапа 1 задания: собрать реальные вопросы людей для базы знаний.
Ответы — в research.json (в Git не попадает: там юзернеймы). Для отчёта есть обезличенная выгрузка.
"""
import csv
import re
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

SHORT = {"age": "Возраст", "status": "Чем занимаются", "got": "Получали вычет или выплату",
         "paid": "За что платили за 3 года", "barrier": "Что мешает вернуть деньги",
         "questions": "Что спросили бы у бота", "lawyer": "Доверили бы юристу за комиссию",
         "fee": "Честная комиссия", "format": "Где удобнее пользоваться"}
SECTIONS = [("👥 Кто ответил", ["age", "status"]),
            ("💸 Опыт с деньгами от государства", ["got", "paid", "barrier"]),
            ("💬 Что важно людям", ["questions"]),
            ("⚖️ Юрист и формат", ["lawyer", "fee", "format"])]


def plain(text):
    """Подпись без эмодзи в начале — для статистики и Excel."""
    return re.sub(r"^[^\wЁё%]+", "", text).strip()


def answered(qid):
    """Сколько человек вообще отвечали на вопрос (на «комиссию» отвечают не все)."""
    return sum(1 for r in responses if r["answers"].get(qid))


def counts_for(qid):
    counts = {}
    for r in responses:
        value = r["answers"].get(qid)
        for key in (value if isinstance(value, list) else [value] if value else []):
            counts[key] = counts.get(key, 0) + 1
    return counts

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
        # Защита от двойного нажатия: кнопка должна относиться к вопросу, который сейчас на экране
        if steps(s["answers"])[s["step"]]["id"] != qid:
            await call.answer()
            return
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
    await bot.edit_message_text("📝 <b>Опрос НДФЛекса</b>\n▰▰▰▰▰▰▰▰▰\n\n✅ <b>Опрос пройден</b>", chat_id=user_id,
                                message_id=s["msg"])
    text = ("🎉 <b>Готово, спасибо!</b>\n\n"
            "Твои ответы помогут сделать НДФЛекс полезнее для студентов и молодых ребят.\n\n"
            "<blockquote>На этом всё — опрос закончен ✨</blockquote>\n\n"
            "<i>Если интересно — можешь заглянуть в самого бота: он подскажет, какие вычеты "
            "и выплаты положены тебе. Это уже по желанию 🙂</i>")
    kb = InlineKeyboardBuilder()
    kb.button(text="Заглянуть в бота →", callback_data="survey:start")
    try:
        await bot.send_message(user_id, text, reply_markup=kb.as_markup(), message_effect_id=CONFETTI_EFFECT)
    except Exception:
        await bot.send_message(user_id, text, reply_markup=kb.as_markup())


# ---------- для админа ----------

def label(qid, key):
    return dict(BY_ID[qid]["opts"]).get(key, key)


def bar(n, total, width=8):
    filled = round(n / total * width) if total else 0
    return "█" * filled + "░" * (width - filled)


def stats_text():
    if not responses:
        return "📝 <b>Опрос</b>\n\nПока никто не ответил. Перешли приглашение выше в группы и друзьям 👆"
    total = len(responses)
    last = max(r["time"] for r in responses)
    lines = [f"📝 <b>Опрос · {total} чел.</b>", f"<i>Последний ответ: {msk(last)}</i>"]
    for title, ids in SECTIONS:
        lines.append(f"\n<b>{title}</b>")
        for qid in ids:
            counts = counts_for(qid)
            if not counts:
                continue
            multi = BY_ID[qid]["type"] == "multi"
            base = answered(qid)
            note = " <i>(можно несколько)</i>" if multi else ""
            if base < total:
                note += f" <i>· ответили {base} из {total}</i>"
            lines.append(f"\n<u>{SHORT[qid]}</u>{note}")
            rows = sorted(BY_ID[qid]["opts"], key=lambda o: -counts.get(o[0], 0))
            for key, text in rows:
                n = counts.get(key, 0)
                if n:
                    lines.append(f"<code>{bar(n, base)}</code> <b>{round(n / base * 100)}%</b> · "
                                 f"{escape(plain(text))} <i>({n})</i>")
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
    """Красивый Excel: «Ответы», «Статистика» (с полосками в ячейках), «Свои вопросы»."""
    from openpyxl import Workbook
    from openpyxl.formatting.rule import DataBarRule
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side

    GREEN, MINT, LIGHT, GRAY = "1FA971", "D8F3E8", "F4FBF8", "6B7280"
    title_font = Font(bold=True, size=16, color=GREEN)
    head_font, head_fill = Font(bold=True, color="FFFFFF"), PatternFill("solid", fgColor=GREEN)
    zebra = PatternFill("solid", fgColor=LIGHT)
    border = Border(bottom=Side(style="thin", color=MINT))
    wrap = Alignment(wrap_text=True, vertical="top")
    center = Alignment(horizontal="center", vertical="center")
    total = len(responses)
    stamp = msk(time.time())

    def title(ws, text, cols):
        ws["A1"] = text
        ws["A1"].font = title_font
        ws["A2"] = f"Ответов: {total} · выгрузка {stamp}" + (" · обезличено" if anonymous else "")
        ws["A2"].font = Font(italic=True, color=GRAY)
        ws.row_dimensions[1].height = 26

    def header(ws, row, values):
        for col, value in enumerate(values, 1):
            cell = ws.cell(row=row, column=col, value=value)
            cell.font, cell.fill = head_font, head_fill
            cell.alignment = Alignment(wrap_text=True, vertical="center")
        ws.row_dimensions[row].height = 32

    wb = Workbook()

    # --- Ответы: человек в строке
    ws = wb.active
    ws.title = "Ответы"
    cols = ([] if anonymous else ["ID", "Username", "Имя"]) + ["Дата"] + [SHORT[q["id"]] for q in QUESTIONS] + ["Свой вопрос"]
    title(ws, "НДФЛекс — ответы на опрос", len(cols))
    header(ws, 4, cols)
    for i, r in enumerate(sorted(responses, key=lambda r: r["time"]), 0):
        row = [] if anonymous else [r["user_id"], "@" + r["username"] if r["username"] else "—", r["name"]]
        row.append(msk(r["time"]))
        for q in QUESTIONS:
            value = r["answers"].get(q["id"], "")
            if q["type"] == "one" and value:
                value = plain(label(q["id"], value))
            elif q["type"] == "multi":
                value = "\n".join("• " + plain(label(q["id"], v)) for v in value or [])
            row.append(value or "—")
        row.append(r["answers"].get("custom", "—"))
        ws.append(row)
        for cell in ws[ws.max_row]:
            cell.alignment, cell.border = wrap, border
            if i % 2:
                cell.fill = zebra
    widths = {"ID": 12, "Username": 18, "Имя": 20, "Дата": 17, "Свой вопрос": 40}
    for col, name in enumerate(cols, 1):
        letter = ws.cell(row=4, column=col).column_letter
        ws.column_dimensions[letter].width = widths.get(name, 30 if name in ("Что спросили бы у бота", "Что мешает вернуть деньги", "За что платили за 3 года") else 20)
    ws.freeze_panes = ws.cell(row=5, column=(4 if not anonymous else 2))
    if total:
        ws.auto_filter.ref = f"A4:{ws.cell(row=4, column=len(cols)).column_letter}{ws.max_row}"

    # --- Статистика: блоки по вопросам, полоски в ячейках
    st = wb.create_sheet("Статистика")
    title(st, "НДФЛекс — итоги опроса", 4)
    row = 4
    for section, ids in SECTIONS:
        st.cell(row=row, column=1, value=section).font = Font(bold=True, size=13, color=GREEN)
        row += 1
        for qid in ids:
            q = BY_ID[qid]
            note = " (можно несколько ответов)" if q["type"] == "multi" else ""
            header(st, row, [SHORT[qid] + note, "Человек", "Доля"])
            row += 1
            first = row
            counts = counts_for(qid)
            for key, text in sorted(q["opts"], key=lambda o: -counts.get(o[0], 0)):
                n = counts.get(key, 0)
                st.cell(row=row, column=1, value=plain(text)).border = border
                st.cell(row=row, column=2, value=n).alignment = center
                base = answered(qid)
                share = st.cell(row=row, column=3, value=(n / base) if base else 0)
                share.number_format, share.alignment = "0%", center
                row += 1
            st.conditional_formatting.add(f"C{first}:C{row - 1}",
                                          DataBarRule(start_type="num", start_value=0, end_type="num",
                                                      end_value=1, color="5CC9A0"))
            row += 1
        row += 1
    st.column_dimensions["A"].width, st.column_dimensions["B"].width, st.column_dimensions["C"].width = 48, 11, 26

    # --- Свои вопросы
    qs = wb.create_sheet("Свои вопросы")
    title(qs, "НДФЛекс — свои вопросы людей", 2)
    header(qs, 4, ["№", "Вопрос"])
    for number, question in enumerate(all_custom(), 1):
        qs.append([number, question])
        qs.cell(row=qs.max_row, column=2).alignment = wrap
        if number % 2 == 0:
            for cell in qs[qs.max_row]:
                cell.fill = zebra
    qs.column_dimensions["A"].width, qs.column_dimensions["B"].width = 6, 90

    for sheet in wb.worksheets:
        sheet.sheet_view.showGridLines = False
    buffer = io.BytesIO()
    wb.save(buffer)
    return buffer.getvalue()


def clear():
    responses.clear()
    sessions.clear()
    waiting_text.clear()
    save()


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
