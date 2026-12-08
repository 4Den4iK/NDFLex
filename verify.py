import json
import sys

from journal import LOG_FILE, calc_hash

ZERO = "0" * 64


def main():
    if not LOG_FILE.exists():
        print("журнал пуст")
        sys.exit(0)

    expected = ZERO
    count = 0

    with LOG_FILE.open(encoding="utf-8") as f:
        for n, line in enumerate(f, start=1):
            if not line.strip():
                continue
            try:
                rec = json.loads(line)
            except json.JSONDecodeError:
                print(f"❌ Строка {n}: повреждена, это не JSON")
                sys.exit(1)

            if rec.get("prev_hash") != expected:
                print(f"❌ Строка {n}: не совпадает prev_hash — цепочка разорвана")
                sys.exit(1)

            saved = rec.pop("hash", None)
            if calc_hash(rec) != saved:
                print(f"❌ Строка {n}: запись изменена")
                sys.exit(1)

            expected = saved
            count += 1

    print(f"✅ Журнал цел, записей: {count}")
    sys.exit(0)


if __name__ == "__main__":
    main()
