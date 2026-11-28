"""Отчёт по журналу (F7) и анализ процесса (неделя 3).

Можно запускать и отдельно:  python report.py  — напечатает отчёт и самые долгие переходы.
"""
import csv
import io
from collections import Counter, defaultdict
from datetime import datetime

import journal

SKIP = {"определяется"}  # служебная категория первого события, в итоги не идёт


def cases(records):
    """Группирует события по номеру обращения в хронологическом порядке."""
    grouped = defaultdict(list)
    for r in records:
        grouped[r["case_id"]].append(r)
    for events in grouped.values():
        events.sort(key=lambda r: r["timestamp"])
    return grouped


def case_category(events):
    """Категория обращения — самая «серьёзная» из встретившихся в нём."""
    order = ["рискованный запрос", "жалоба", "заявка юристу", "подбор выплат", "вопрос по базе знаний",
             "непонятно / вне темы"]
    found = {e["category"] for e in events} - SKIP
    for category in order:
        if category in found:
            return category
    return "непонятно / вне темы"


def summary(records=None):
    records = journal.read() if records is None else records
    grouped = cases(records)
    by_category = Counter(case_category(e) for e in grouped.values())
    actions = Counter(r["action"] for r in records)
    handed_cases = sum(1 for e in grouped.values() if any(r["action"] == "передал человеку" for r in e))
    return {"events": len(records), "cases": len(grouped), "by_category": by_category,
            "actions": actions, "handed_cases": handed_cases}


def transitions(records=None):
    """Средняя длительность переходов «шаг → следующий шаг» внутри обращений, по убыванию."""
    records = journal.read() if records is None else records
    durations = defaultdict(list)
    for events in cases(records).values():
        for a, b in zip(events, events[1:]):
            seconds = (datetime.fromisoformat(b["timestamp"]) - datetime.fromisoformat(a["timestamp"])).total_seconds()
            durations[(a["activity"], b["activity"])].append(seconds)
    rows = [(a, b, sum(d) / len(d), len(d)) for (a, b), d in durations.items()]
    return sorted(rows, key=lambda row: -row[2])


def human(seconds):
    if seconds < 60:
        return f"{seconds:.0f} с"
    if seconds < 3600:
        return f"{seconds / 60:.1f} мин"
    return f"{seconds / 3600:.1f} ч"


def to_csv(records=None):
    """Журнал в CSV для Excel / LibreOffice / PM4Py: case_id, activity, timestamp + категория и действие."""
    records = journal.read() if records is None else records
    buffer = io.StringIO()
    writer = csv.writer(buffer, delimiter=";")
    writer.writerow(["case_id", "activity", "timestamp", "category", "action"])
    for r in records:
        writer.writerow([r["case_id"], r["activity"], r["timestamp"], r["category"], r["action"]])
    return buffer.getvalue().encode("utf-8-sig")


def process_map(path="process_map.png", records=None):
    """Карта процесса в PM4Py (по желанию: pip install pm4py). Возвращает путь или None."""
    try:
        import pandas as pd
        import pm4py
    except ImportError:
        return None
    records = journal.read() if records is None else records
    df = pd.DataFrame(records).rename(columns={"case_id": "case:concept:name", "activity": "concept:name",
                                               "timestamp": "time:timestamp"})
    df["time:timestamp"] = pd.to_datetime(df["time:timestamp"])
    dfg, start, end = pm4py.discover_dfg(df)
    pm4py.save_vis_dfg(dfg, start, end, path)
    return path


if __name__ == "__main__":
    s = summary()
    print(f"Событий: {s['events']}, обращений: {s['cases']}, передано человеку: {s['handed_cases']}")
    for category, n in s["by_category"].most_common():
        print(f"  {category}: {n}")
    print("\nСамые долгие переходы между шагами:")
    for a, b, avg, n in transitions()[:10]:
        print(f"  {human(avg):>8}  {a} → {b}  (раз: {n})")
