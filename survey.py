"""Подбор вычетов и выплат: 5 вопросов с кнопками в одном сообщении."""
from aiogram import F, Router
from aiogram.types import CallbackQuery
from aiogram.utils.keyboard import InlineKeyboardBuilder

import journal
import keyboards
import knowledge

router = Router()

# Ответы пользователей (в памяти): {user_id: {"age": ..., "status": set(), ...}}
profiles = {}

TOTAL_STEPS = 5

STEPS = {
    "age": {
        "question": "Сколько тебе лет?",
        "multi": False,
        "options": {"14_17": "14–17", "18_22": "18–22", "23_35": "23–35"},
    },
    "status": {
        "question": "Чем ты занимаешься?\n<i>Можно выбрать несколько</i>",
        "multi": True,
        "options": {"study_full": "🎓 Учусь очно", "study_other": "📖 Учусь заочно / на курсах",
                    "job": "💼 Работаю официально", "self": "🧾 Самозанятый", "none": "🙅 Пока не работаю"},
    },
    "paid": {
        "question": "За что ты платил за последние 3 года?\n<i>Можно выбрать несколько или пропустить</i>",
        "multi": True,
        "options": {"edu": "🎓 Учёба, курсы, автошкола", "med": "🩺 Лечение, лекарства",
                    "sport": "🏋️ Спорт, фитнес", "gto": "🏅 Сдал ГТО",
                    "home": "🏠 Квартира, ипотека", "invest": "📈 ИИС, накопления"},
    },
    "kids": {
        "question": "Есть дети?",
        "multi": False,
        "options": {"0": "Нет", "wait": "Жду ребёнка", "1": "Один", "2": "Двое и больше"},
    },
    "moscow": {
        "question": "Ты живёшь в Москве (есть московская регистрация)?",
        "multi": False,
        "options": {"yes": "Да", "no": "Нет"},
    },
}
ORDER = ["age", "status", "paid", "kids", "moscow"]


def progress(step_index):
    return "●" * (step_index + 1) + "○" * (TOTAL_STEPS - step_index - 1)


def step_view(step, profile):
    """Текст и кнопки для шага анкеты."""
    conf = STEPS[step]
    index = ORDER.index(step)
    text = f"<b>Шаг {index + 1} из {TOTAL_STEPS}</b>  {progress(index)}\n\n{conf['question']}"
    kb = InlineKeyboardBuilder()
    selected = profile.get(step, set())
    for key, label in conf["options"].items():
        if conf["multi"]:
            label = ("✅ " if key in selected else "▫️ ") + label
        kb.button(text=label, callback_data=f"sv:{step}:{key}")
    if conf["multi"]:
        kb.button(text="Дальше ➡️", callback_data=f"sv:{step}:_next")
    if conf["multi"]:
        kb.adjust(1)
    else:
        kb.adjust(3 if len(conf["options"]) <= 3 else 2)
    return text, kb.as_markup()


def next_step(step, profile):
    """Следующий шаг. Вопрос о расходах задаём только тем, кто работает официально."""
    i = ORDER.index(step) + 1
    while i < len(ORDER):
        if ORDER[i] == "paid" and "job" not in profile.get("status", set()):
            i += 1
            continue
        return ORDER[i]
    return None


@router.callback_query(F.data == "survey:start")
async def start_survey(call: CallbackQuery):
    profiles[call.from_user.id] = {}
    journal.log(call.from_user.id, "survey", "Подбор начат", "принято")
    text, markup = step_view("age", profiles[call.from_user.id])
    await call.message.answer(text, reply_markup=markup)
    await call.answer()


@router.callback_query(F.data.startswith("sv:"))
async def on_answer(call: CallbackQuery):
    _, step, value = call.data.split(":")
    profile = profiles.setdefault(call.from_user.id, {})
    conf = STEPS[step]

    if conf["multi"] and value != "_next":
        chosen = profile.setdefault(step, set())
        chosen.symmetric_difference_update({value})  # повторное нажатие снимает галочку
        text, markup = step_view(step, profile)
        await call.message.edit_text(text, reply_markup=markup)
        await call.answer()
        return

    if not conf["multi"]:
        profile[step] = value

    nxt = next_step(step, profile)
    if nxt:
        text, markup = step_view(nxt, profile)
        await call.message.edit_text(text, reply_markup=markup)
    else:
        journal.log(call.from_user.id, "survey", "Подбор пройден", "answered")
        await show_result(call, edit=True)
    await call.answer()


@router.callback_query(F.data == "survey:show")
async def show_saved(call: CallbackQuery):
    await show_result(call, edit=False)
    await call.answer()


async def show_result(call, edit):
    profile = profiles.get(call.from_user.id)
    if not profile:
        await call.message.answer("Давай сначала пройдём подбор 🙂", reply_markup=keyboards.main_menu())
        return
    ids = pick_items(profile)
    info = [i for i in ids if knowledge.BY_ID[i]["group"] == "info"]
    deductions = [i for i in ids if knowledge.BY_ID[i]["group"] == "deduction"]
    support = [i for i in ids if knowledge.BY_ID[i]["group"] == "support"]

    lines = ["✨ <b>Вот что тебе может подойти</b>"]
    if info:
        lines.append("\n<b>ℹ️ Сначала важное</b>")
        lines += [knowledge.short_line(knowledge.BY_ID[i]) for i in info]
    if deductions:
        lines.append("\n<b>💸 Вернуть налог</b>")
        lines += [knowledge.short_line(knowledge.BY_ID[i]) for i in deductions]
    if support:
        lines.append("\n<b>🎁 Выплаты и поддержка</b>")
        lines += [knowledge.short_line(knowledge.BY_ID[i]) for i in support]
    lines.append("\n<i>Суммы — максимум по закону. Точный размер зависит от твоей ситуации.</i>")
    lines.append("Нажми на пункт, чтобы узнать подробности, или просто напиши вопрос в чат 💬")
    text = "\n".join(lines)
    markup = keyboards.result_menu(ids)
    if edit:
        await call.message.edit_text(text, reply_markup=markup, disable_web_page_preview=True)
    else:
        await call.message.answer(text, reply_markup=markup, disable_web_page_preview=True)


def pick_items(p):
    """По ответам анкеты возвращает список id записей базы знаний."""
    status = p.get("status", set())
    paid = p.get("paid", set())
    kids = p.get("kids", "0")
    ids = []

    # Вычеты — только при официальном доходе
    if "job" in status:
        mapping = {"edu": ["ded_education"], "med": ["ded_medical"], "sport": ["ded_sport"],
                   "gto": ["ded_gto"], "home": ["ded_property", "ded_mortgage"], "invest": ["ded_iis"]}
        for key, item_ids in mapping.items():
            if key in paid:
                ids += item_ids
        if kids in ("1", "2"):
            ids.append("ded_children")
        if not paid:
            ids.append("overview")  # ничего не платил — покажем, за что вообще можно вернуть
    if "study_full" in status and p.get("age") in ("14_17", "18_22"):
        ids.append("ded_parents_education")  # вычет родителям — пока ребёнку меньше 24 лет

    # Выплаты и поддержка
    if p.get("age") in ("14_17", "18_22"):
        ids.append("pushkin")
    if "study_full" in status:
        ids.append("scholarship")
    if p.get("age") != "14_17":
        ids.append("pds")
    if kids == "2" and "job" in status:
        ids.append("family_tax_payment")
    if kids in ("wait", "1", "2"):
        ids += ["unified_allowance", "matcapital"]
    if kids == "wait":
        ids.append("birth_allowance")
    if p.get("moscow") == "yes" and kids in ("wait", "1", "2"):
        ids += ["moscow_monthly", "moscow_young_family"]

    if "job" not in status:
        ids.insert(0, "who_can")  # объясним, почему вычеты не подходят
    return ids


def profile_summary(user_id):
    """Короткое описание анкеты для нейросети, чтобы она учитывала ситуацию пользователя."""
    p = profiles.get(user_id)
    if not p:
        return ""
    parts = []
    for step in ORDER:
        if step not in p:
            continue
        values = p[step] if isinstance(p[step], set) else {p[step]}
        labels = [STEPS[step]["options"][v] for v in values]
        parts.append(f"{STEPS[step]['question'].split(chr(10))[0]} — {', '.join(labels) or 'ничего'}")
    return "; ".join(parts)
