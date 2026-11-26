"""Журнал событий (F5): каждая строка log.jsonl — одно событие.

Поля:
  timestamp — время события по Москве (ISO 8601)
  case_id   — номер обращения: случайный код, НЕ id пользователя (персональных данных в журнале нет)
  category  — категория обращения (см. CATEGORIES)
  activity  — шаг процесса (см. ACTIVITIES) — нужен для анализа процесса и карты в PM4Py
  action    — что сделал агент: ответил / передал человеку / отказал / запасной ответ

Хэш-цепочка (F6) добавляется в функцию write() — поля prev_hash и hash.
"""
import json
import secrets
import time
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

LOG_FILE = Path(__file__).parent / "log.jsonl"
MSK = ZoneInfo("Europe/Moscow")
CASE_TIMEOUT = 30 * 60  # 30 минут тишины — следующее сообщение считается новым обращением

CATEGORIES = {
    "kb": "вопрос по базе знаний",
    "survey": "подбор выплат",
    "lawyer": "заявка юристу",
    "complaint": "жалоба",
    "risky": "рискованный запрос",
    "offtopic": "непонятно / вне темы",
    "unknown": "определяется",  # вопрос только пришёл, категорию ещё определяем
}
ACTIONS = {"answered": "ответил", "handed": "передал человеку", "refused": "отказал",
           "fallback": "запасной ответ", "offered": "предложил юриста"}

_cases = {}  # user_id → (case_id, время последнего события) — только в памяти, в журнал не пишется


def case_for(user_id, new=False):
    """Номер обращения для пользователя. Новый — по /start или после 30 минут тишины."""
    now = time.time()
    current = _cases.get(user_id)
    if new or not current or now - current[1] > CASE_TIMEOUT:
        current = ("C-" + secrets.token_hex(3), now)
    _cases[user_id] = (current[0], now)
    return current[0]


def write(record):
    """Дописывает одну запись в журнал. Здесь же будет хэш-цепочка (F6)."""
    with LOG_FILE.open("a", encoding="utf-8") as f:
        f.write(json.dumps(record, ensure_ascii=False) + "\n")


def log(user_id, category, activity, action, case_id=None):
    """Главная функция: записать событие. Персональных данных сюда не передаём."""
    record = {
        "timestamp": datetime.now(MSK).isoformat(timespec="seconds"),
        "case_id": case_id or case_for(user_id),
        "category": CATEGORIES.get(category, category),
        "activity": activity,
        "action": ACTIONS.get(action, action),
    }
    try:
        write(record)
    except Exception:
        pass  # журнал не должен ронять бота
    return record


def read():
    if not LOG_FILE.exists():
        return []
    return [json.loads(line) for line in LOG_FILE.read_text(encoding="utf-8").splitlines() if line.strip()]
