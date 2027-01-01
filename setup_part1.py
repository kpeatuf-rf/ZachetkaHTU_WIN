import os

FILES_PART1 = {
    "constants.py": '''import os
import sys

APP_NAME = "ZachetkaHTU"
APP_VERSION = "1.1.0-dev"

if getattr(sys, "frozen", False):
    BASE_DIR = os.path.dirname(sys.executable)
else:
    BASE_DIR = os.path.dirname(os.path.abspath(__file__))

CACHE_FILE = os.path.join(BASE_DIR, "cache.json")
CREDS_FILE = os.path.join(BASE_DIR, "credentials.json")
SETTINGS_FILE = os.path.join(BASE_DIR, "settings.json")

DEFAULT_CHECK_INTERVAL = 1800
ARCHIVE_CHECK_INTERVAL = 86400

MONTHS_RU = {
    "января": 1, "февраля": 2, "марта": 3, "апреля": 4,
    "мая": 5, "июня": 6, "июля": 7, "августа": 8,
    "сентября": 9, "октября": 10, "ноября": 11, "декабря": 12
}

MONTHS_SHORT = {
    1: "янв", 2: "фев", 3: "мар", 4: "апр",
    5: "мая", 6: "июн", 7: "июл", 8: "авг",
    9: "сен", 10: "окт", 11: "ноя", 12: "дек"
}

BG_MAIN = "#161920"
BG_PANEL = "#1e222b"
BG_INPUT = "#252a34"
BG_CARD = "#212631"
BG_CARD_UNREAD = "#242c3d"
BG_CARD_HOVER = "#2a3140"
BORDER_CARD = "#303746"
BORDER_UNREAD = "#3b82f6"
TEXT_PRIMARY = "#f3f4f6"
TEXT_MUTED = "#9ca3af"
ACCENT_BLUE = "#2563eb"
ACCENT_BLUE_HOVER = "#1d4ed8"
''',

    "storage.py": '''import os
import json
import base64
import ctypes
import ctypes.wintypes
from constants import CACHE_FILE, CREDS_FILE, SETTINGS_FILE, DEFAULT_CHECK_INTERVAL


class DATA_BLOB(ctypes.Structure):
    _fields_ = [
        ("cbData", ctypes.wintypes.DWORD),
        ("pbData", ctypes.POINTER(ctypes.c_char))
    ]


def dpapi_encrypt(plain_text: str) -> str:
    try:
        raw_bytes = plain_text.encode("utf-8")
        blob_in = DATA_BLOB(len(raw_bytes), ctypes.create_string_buffer(raw_bytes, len(raw_bytes)))
        blob_out = DATA_BLOB()
        if ctypes.windll.crypt32.CryptProtectData(
            ctypes.byref(blob_in), None, None, None, None, 0, ctypes.byref(blob_out)
        ):
            encrypted = ctypes.string_at(blob_out.pbData, blob_out.cbData)
            ctypes.windll.kernel32.LocalFree(blob_out.pbData)
            return "dpapi:" + base64.b64encode(encrypted).decode("ascii")
    except Exception:
        pass
    return "b64:" + base64.b64encode(plain_text.encode("utf-8")).decode("ascii")


def dpapi_decrypt(cipher_text: str) -> str:
    try:
        if cipher_text.startswith("dpapi:"):
            enc_bytes = base64.b64decode(cipher_text[6:])
            blob_in = DATA_BLOB(len(enc_bytes), ctypes.create_string_buffer(enc_bytes, len(enc_bytes)))
            blob_out = DATA_BLOB()
            if ctypes.windll.crypt32.CryptUnprotectData(
                ctypes.byref(blob_in), None, None, None, None, 0, ctypes.byref(blob_out)
            ):
                decrypted = ctypes.string_at(blob_out.pbData, blob_out.cbData)
                ctypes.windll.kernel32.LocalFree(blob_out.pbData)
                return decrypted.decode("utf-8")
        elif cipher_text.startswith("b64:"):
            return base64.b64decode(cipher_text[4:]).decode("utf-8")
    except Exception:
        pass
    return ""


def save_credentials(username: str, password: str):
    payload = {
        "username": username.strip(),
        "password": dpapi_encrypt(password)
    }
    with open(CREDS_FILE, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)


def load_credentials() -> tuple[str, str]:
    if not os.path.exists(CREDS_FILE):
        return "", ""
    try:
        with open(CREDS_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
            return data.get("username", "").strip(), dpapi_decrypt(data.get("password", ""))
    except Exception:
        return "", ""


def clear_credentials():
    for path in (CREDS_FILE, CACHE_FILE):
        if os.path.exists(path):
            try:
                os.remove(path)
            except Exception:
                pass


def load_settings() -> dict:
    defaults = {
        "aliases": {},
        "archived_courses": [],
        "check_interval": DEFAULT_CHECK_INTERVAL,
        "last_archive_check": 0.0,
        "notified_deadlines": {}
    }
    if not os.path.exists(SETTINGS_FILE):
        return defaults
    try:
        with open(SETTINGS_FILE, "r", encoding="utf-8") as f:
            loaded = json.load(f)
            if isinstance(loaded, dict):
                defaults.update(loaded)
    except Exception:
        pass
    return defaults


def save_settings(settings: dict):
    try:
        with open(SETTINGS_FILE, "w", encoding="utf-8") as f:
            json.dump(settings, f, ensure_ascii=False, indent=2)
    except Exception as e:
        print(f"Ошибка сохранения настроек: {e}")


def load_cache() -> tuple[list[dict], list[dict], list[dict]]:
    if not os.path.exists(CACHE_FILE):
        return [], [], []
    try:
        with open(CACHE_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
            grades = data.get("grades", [])
            raw_tasks = data.get("tasks", [])
            for t in raw_tasks:
                if t.get("deadline_ts") is None:
                    t["deadline_ts"] = float("inf")
            notifications = data.get("notifications", [])
            return grades, raw_tasks, notifications
    except Exception:
        return [], [], []


def save_cache(grades: list[dict], tasks: list[dict], notifications: list[dict]):
    try:
        serializable_tasks = []
        for t in tasks:
            item_copy = dict(t)
            if item_copy.get("deadline_ts") == float("inf"):
                item_copy["deadline_ts"] = None
            serializable_tasks.append(item_copy)

        with open(CACHE_FILE, "w", encoding="utf-8") as f:
            json.dump({
                "grades": grades,
                "tasks": serializable_tasks,
                "notifications": notifications
            }, f, ensure_ascii=False, indent=2)
    except Exception as e:
        print(f"Ошибка сохранения кэша: {e}")
''',

    ".aider.rules.md": '''<!-- SCRIPT_CONFIG
FILES: zachetka_htu.py, constants.py, storage.py, parser.py, ui_list.py
TEST_CMD: python -m compileall -q .
-->

# Правила для Qwen 2.5 Coder (ZachetkaHTU_WIN v1.1.0)
- Стек: Python 3.12, стандартный `tkinter`, `requests`, `beautifulsoup4`, `pystray`, `winotify`.
- Никаких сторонних GUI-библиотек (PyQt, CustomTkinter запрещены).
- Строгая модульность: каждый файл не более 300 строк.
- Все настройки хранить в `settings.json` через `load_settings()` / `save_settings()` из `storage.py`.
''',

    "TODO.md": '''# План разработки ZachetkaHTU_WIN v1.1.0

- [x] Шаг 1: Вынести константы (`constants.py`) и слой хранения + `settings.json` (`storage.py`)
- [x] Шаг 2: Вынести парсер Moodle (`parser.py`), список карточек (`ui_list.py`) и главный модуль (`zachetka_htu.py`)
- [ ] Шаг 3: В `ui_list.py` и `zachetka_htu.py` добавить сворачиваемые группы дисциплин во вкладке «Задачи» (по умолчанию свёрнуты, справа счётчик невыполненных задач)
- [ ] Шаг 4: Добавить контекстное меню по правой кнопке мыши на дисциплине: «Задать псевдоним» (сохраняется в `settings.json["aliases"]`) и «В архив» (`settings.json["archived_courses"]`)
- [ ] Шаг 5: Добавить кнопку «Архив» в шапке окна, модальное окно архивных дисциплин с кнопкой возврата и автопроверку архива раз в 24 часа (`last_archive_check`) с авто-разархивированием при появлении новых задач/оценок
- [ ] Шаг 6: Добавить настройку интервала фоновой проверки (15, 30, 60 минут) и напоминания о дедлайнах (за 24 часа и за 3 часа до сдачи с фиксацией в `notified_deadlines`)
- [ ] Шаг 7: Добавить тихую проверку обновлений через GitHub Releases (`kpeatuf-rf/ZachetkaHTU_WIN`) при старте приложения
'''
}

for fname, content in FILES_PART1.items():
    with open(fname, "w", encoding="utf-8") as f:
        f.write(content)
    print(f"OK: {fname}")
