"""ШАГ 5. Проверка твоей хэш-цепочки. Запусти, когда напишешь journal.write() и verify.py:

    python docs/hash/3_test_hash_chain.py

Тест сам ничего не реализует — он только проверяет, что твой код работает правильно.
Журнал создаётся во временной папке, настоящий log.jsonl не трогается.
"""
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
import journal  # noqa: E402

tmp = Path(tempfile.mkdtemp()) / "log.jsonl"
journal.LOG_FILE = tmp
ok_count, total = 0, 0


def check(condition, text):
    global ok_count, total
    total += 1
    ok_count += bool(condition)
    print(("✅ " if condition else "❌ ") + text)


def run_verify():
    code = (f"import journal; from pathlib import Path; journal.LOG_FILE = Path({str(tmp)!r}); "
            "import verify; verify.LOG_FILE = journal.LOG_FILE; verify.main()")
    result = subprocess.run([sys.executable, "-c", code], cwd=ROOT, capture_output=True, text=True)
    return result.returncode, result.stdout + result.stderr


for i in range(5):
    journal.log(100 + i, "kb", f"Шаг {i}", "answered")
records = [json.loads(line) for line in tmp.read_text(encoding="utf-8").splitlines() if line.strip()]

check(all("prev_hash" in r and "hash" in r for r in records), "в каждой записи есть prev_hash и hash")
check(all(len(r.get("hash", "")) == 64 for r in records), "hash — 64 символа (SHA-256)")
check(records and records[0].get("prev_hash") == "0" * 64, "у первой записи prev_hash = 64 нуля")
check(all(records[i].get("prev_hash") == records[i - 1].get("hash", "-") for i in range(1, len(records))),
      "prev_hash каждой записи = hash предыдущей")
check(len({r.get("hash") for r in records} - {None}) == len(records), "все хэши разные")

if not (ROOT / "verify.py").exists():
    print("❌ verify.py ещё не создан — скопируй заготовку и допиши")
else:
    code, out = run_verify()
    check(code == 0, "verify.py: целый журнал → код выхода 0")
    lines = tmp.read_text(encoding="utf-8").splitlines()
    broken = lines[:]
    broken[2] = broken[2].replace("ответил", "отказал")  # подделываем 3-ю запись
    tmp.write_text("\n".join(broken) + "\n", encoding="utf-8")
    code, out = run_verify()
    check(code != 0 and "3" in out, "verify.py: изменили 3-ю запись → нашёл ошибку в строке 3")
    tmp.write_text("\n".join(lines[:1] + lines[2:]) + "\n", encoding="utf-8")  # удалили 2-ю запись
    code, out = run_verify()
    check(code != 0, "verify.py: удалили запись из середины → нашёл разрыв")

print(f"\nИтого: {ok_count} из {total}")
