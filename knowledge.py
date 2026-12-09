"""База знаний: загрузка, поиск по ключевым словам и оформление карточек."""
import json
from html import escape
from pathlib import Path

KB_FILE = Path(__file__).parent / "knowledge.json"
KNOWLEDGE = json.loads(KB_FILE.read_text(encoding="utf-8"))
BY_ID = {item["id"]: item for item in KNOWLEDGE}


# Общие записи («что мне положено», «как подать»): отвечают, только если
# в вопросе нет слов из конкретной записи (ипотека, Пушкинская карта и т.д.).
GENERAL = {"overview", "how_to_apply"}


def find_by_keywords(text):
    """Запись, у которой больше всего ключевых слов встречается в тексте, или None."""
    text = text.lower()
    best, best_score = None, 0
    general, general_score = None, 0
    for item in KNOWLEDGE:
        score = sum(1 for kw in item["keywords"] if kw in text)
        if item["id"] in GENERAL:  # общие записи — только если конкретной не нашлось
            if score > general_score:
                general, general_score = item, score
        elif score > best_score:
            best, best_score = item, score
    return best or general


def card(item):
    """Карточка: заголовок, сумма, текст пунктами, как получить; источник — отдельной цитатой."""
    parts = [f"{item['emoji']} <b>{escape(item['title'])}</b>"]
    if item["max"]:
        parts.append(f"💰 <b>{escape(item['max'])}</b>")
    parts.append(escape(item["text"]))
    if item["how"]:
        parts.append(f"📌 <b>Как получить</b>\n{escape(item['how'])}")
    parts.append(f'<blockquote>🔗 <a href="{item["source"]}">Источник</a></blockquote>')
    return "\n\n".join(parts)


def short_line(item):
    """Одна строка для списка в результатах подбора."""
    amount = f" — {item['max']}" if item["max"] else ""
    return f"{item['emoji']} {escape(item['title'])}<b>{escape(amount)}</b>"
