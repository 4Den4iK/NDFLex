"""Карточки клиентов, обратившихся к юристу: ID, имя, @username, телефон.

Хранится отдельно в clients.json (в Git не попадает) и никогда не пишется в журнал событий.
Телефон берём только кнопкой «Поделиться номером» и только номер самого пользователя.
"""
import csv
import io
import json
import time
from datetime import datetime
from zoneinfo import ZoneInfo
from pathlib import Path

CLIENTS_FILE = Path(__file__).parent / "clients.json"


def msk(ts):
    """Дата по Москве — сервер может жить в другом часовом поясе."""
    return datetime.fromtimestamp(ts, ZoneInfo("Europe/Moscow")).strftime("%d.%m.%Y %H:%M")


def _load():
    if CLIENTS_FILE.exists():
        return {int(k): v for k, v in json.loads(CLIENTS_FILE.read_text(encoding="utf-8")).items()}
    return {}


clients = _load()


def save():
    CLIENTS_FILE.write_text(json.dumps(clients, ensure_ascii=False, indent=1), encoding="utf-8")


def get(user_id):
    return clients.get(user_id)


def has_phone(user_id):
    return bool(clients.get(user_id, {}).get("phone"))


def upsert(user, phone=None):
    """Создаёт или обновляет карточку клиента по объекту пользователя Telegram."""
    card = clients.setdefault(user.id, {"first_seen": time.time(), "tickets": []})
    card.update(name=user.full_name, username=user.username or "")
    if phone:
        card["phone"] = phone if phone.startswith("+") else "+" + phone
        card["consent"] = time.time()  # когда дал согласие на обработку номера
    save()
    return card


def add_ticket(user_id, number):
    card = clients.get(user_id)
    if card is not None:
        card["tickets"].append(number)
        save()


def label(user_id):
    card = clients.get(user_id) or {}
    username = f" (@{card['username']})" if card.get("username") else ""
    return f"{card.get('name', 'клиент')}{username}"


def to_csv():
    """Выгрузка для админа."""
    buffer = io.StringIO()
    writer = csv.writer(buffer, delimiter=";")
    writer.writerow(["user_id", "имя", "username", "телефон", "первое обращение", "заявки"])
    for user_id, c in clients.items():
        writer.writerow([user_id, c.get("name", ""), c.get("username", ""), c.get("phone", ""),
                         msk(c["first_seen"]),
                         ", ".join(f"#{n}" for n in c.get("tickets", []))])
    return buffer.getvalue().encode("utf-8-sig")  # BOM — чтобы Excel открыл кириллицу
