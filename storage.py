import os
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
