"""Роли пользователей: клиент, юрист, админ.

Стартовые ID берутся из .env, а все изменения, которые админ делает
в боте, сохраняются в roles.json (этот файл не попадает в Git).
"""
import json
from pathlib import Path

from config import ids_from_env

ROLES_FILE = Path(__file__).parent / "roles.json"


def load_roles():
    if ROLES_FILE.exists():
        return json.loads(ROLES_FILE.read_text(encoding="utf-8"))
    return {"admins": ids_from_env("ADMIN_IDS"), "lawyers": ids_from_env("LAWYER_IDS")}


def save_roles(roles):
    ROLES_FILE.write_text(json.dumps(roles, indent=2), encoding="utf-8")


def get_role(user_id):
    roles = load_roles()
    if user_id in roles["admins"]:
        return "admin"
    if user_id in roles["lawyers"]:
        return "lawyer"
    return "client"


def add_id(group, user_id):
    """group — 'admins' или 'lawyers'. Возвращает False, если ID уже есть."""
    roles = load_roles()
    if user_id in roles[group]:
        return False
    roles[group].append(user_id)
    save_roles(roles)
    return True


def remove_id(group, user_id):
    """Возвращает False, если такого ID нет."""
    roles = load_roles()
    if user_id not in roles[group]:
        return False
    roles[group].remove(user_id)
    save_roles(roles)
    return True
