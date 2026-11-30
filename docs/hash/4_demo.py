"""Демонстрация хэш-цепочки для защиты: одна команда — весь сценарий.

    python docs/hash/4_demo.py

1) создаёт демонстрационный журнал (настоящие функции journal.log, отдельный файл demo_log.jsonl),
2) проверяет его verify.py → цел,
3) подделывает одну запись («ответил» → «отказал») → verify.py находит строку,
4) возвращает запись обратно → снова цел.
Настоящий log.jsonl не трогается.
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
import journal  # noqa: E402
import verify  # noqa: E402

DEMO = Path(__file__).with_name("demo_log.jsonl")


def run_verify(title):
    print(f"\n$ python verify.py      # {title}")
    verify.LOG_FILE = journal.LOG_FILE
    try:
        verify.main()
    except SystemExit:
        pass


def show_line(n):
    line = DEMO.read_text(encoding="utf-8").splitlines()[n - 1]
    print(f"   строка {n}: …\"action\": \"{journal.json.loads(line)['action']}\"…")


DEMO.unlink(missing_ok=True)
journal.LOG_FILE = DEMO
steps = [
    (1, "kb", "Начало диалога", "answered"), (1, "unknown", "Вопрос получен", "принято"),
    (1, "kb", "Ответ ИИ", "answered"), (1, "survey", "Подбор начат", "принято"),
    (1, "survey", "Подбор пройден", "answered"), (2, "unknown", "Вопрос получен", "принято"),
    (2, "risky", "Отказ", "refused"), (3, "lawyer", "Заявка юристу создана", "handed"),
]
for user, category, activity, action in steps:
    journal.log(user, category, activity, action)
print(f"Создан демонстрационный журнал: {len(steps)} записей с prev_hash и hash")

run_verify("1. журнал как есть")

original = DEMO.read_text(encoding="utf-8")
lines = original.splitlines()
lines[2] = lines[2].replace("ответил", "отказал")  # подделка 3-й записи
DEMO.write_text("\n".join(lines) + "\n", encoding="utf-8")
print("\n✏️  Подделываем запись 3: «ответил» → «отказал»")
show_line(3)
run_verify("2. после подделки")

DEMO.write_text(original, encoding="utf-8")
print("\n↩️  Возвращаем запись 3 как было")
run_verify("3. после возврата")
