"""Настройки проекта: читаем значения из файла .env."""
import os

from dotenv import load_dotenv

load_dotenv()

BOT_TOKEN = os.getenv("BOT_TOKEN")
DEEPSEEK_API_KEY = os.getenv("DEEPSEEK_API_KEY")
DEEPSEEK_BASE_URL = os.getenv("DEEPSEEK_BASE_URL", "https://api.deepseek.com")
DEEPSEEK_MODEL = os.getenv("DEEPSEEK_MODEL", "deepseek-v4-flash")


def ids_from_env(name):
    """Превращает строку '111,222' из .env в список чисел [111, 222]."""
    raw = os.getenv(name, "")
    return [int(x) for x in raw.split(",") if x.strip()]
