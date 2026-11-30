"""ШАГ 1. Понять, что такое SHA-256. Запусти:  python docs/hash/1_sha256_demo.py

Здесь нет хэш-цепочки — только показано, как работает сама функция SHA-256.
"""
import hashlib
import json

print("=== 1. Одинаковый текст → одинаковый хэш ===")
for _ in range(2):
    print(hashlib.sha256("привет".encode("utf-8")).hexdigest())

print("\n=== 2. Одна буква другая → хэш совсем другой ===")
print("привет ->", hashlib.sha256("привет".encode("utf-8")).hexdigest())
print("привеТ ->", hashlib.sha256("привеТ".encode("utf-8")).hexdigest())

print("\n=== 3. Длина хэша всегда 64 символа ===")
print(len(hashlib.sha256("а".encode("utf-8")).hexdigest()),
      len(hashlib.sha256(("очень длинный текст " * 1000).encode("utf-8")).hexdigest()))

print("\n=== 4. Почему нужен sort_keys=True ===")
a = {"action": "ответил", "category": "жалоба"}
b = {"category": "жалоба", "action": "ответил"}  # те же данные, другой порядок ключей
print("без sort_keys:", json.dumps(a, ensure_ascii=False), "|", json.dumps(b, ensure_ascii=False))
print("  хэши равны?", hashlib.sha256(json.dumps(a).encode()).hexdigest() == hashlib.sha256(json.dumps(b).encode()).hexdigest())
print("с sort_keys:  ", json.dumps(a, sort_keys=True, ensure_ascii=False), "|", json.dumps(b, sort_keys=True, ensure_ascii=False))
print("  хэши равны?", hashlib.sha256(json.dumps(a, sort_keys=True).encode()).hexdigest()
      == hashlib.sha256(json.dumps(b, sort_keys=True).encode()).hexdigest())

print("\n=== 5. Нулевой хэш для самой первой записи ===")
print("0" * 64)
