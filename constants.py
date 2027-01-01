import os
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
