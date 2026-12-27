import os
import re
import sys
import json
import time
import base64
import ctypes
import ctypes.wintypes
import winreg
import threading
import webbrowser
from datetime import datetime
from concurrent.futures import ThreadPoolExecutor, as_completed
import tkinter as tk
import urllib3
import requests
from bs4 import BeautifulSoup
from PIL import Image, ImageDraw
import pystray
from pystray import MenuItem as item
from winotify import Notification

urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

APP_NAME = "ZachetkaHTU"
if getattr(sys, "frozen", False):
    BASE_DIR = os.path.dirname(sys.executable)
else:
    BASE_DIR = os.path.dirname(os.path.abspath(__file__))

CACHE_FILE = os.path.join(BASE_DIR, "cache.json")
CREDS_FILE = os.path.join(BASE_DIR, "credentials.json")
CHECK_INTERVAL = 1800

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


class DATA_BLOB(ctypes.Structure):
    _fields_ = [
        ("cbData", ctypes.wintypes.DWORD),
        ("pbData", ctypes.POINTER(ctypes.c_char))
    ]


def dpapi_encrypt(plain_text: str) -> str:
    """Шифрует строку средствами встроенного Windows DPAPI (привязка к текущему пользователю ПК)."""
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
    """Расшифровывает строку, сохраненную через dpapi_encrypt."""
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
            u = data.get("username", "").strip()
            p = dpapi_decrypt(data.get("password", ""))
            return u, p
    except Exception:
        return "", ""


def clear_credentials():
    for path in (CREDS_FILE, CACHE_FILE):
        if os.path.exists(path):
            try:
                os.remove(path)
            except Exception:
                pass


def parse_deadline(raw_text: str) -> tuple[float, str]:
    if not raw_text:
        return float("inf"), ""

    deadline_match = re.search(
        r"(?:Срок сдачи|Тест закрывается|Закрывается|Сдать до|Последний срок|Выполнить до)\s*:\s*([^\n\r]+)",
        raw_text,
        re.IGNORECASE
    )
    if not deadline_match:
        return float("inf"), ""

    target_text = deadline_match.group(1)

    date_match = re.search(
        r"(\d{1,2})\s+(января|февраля|марта|апреля|мая|июня|июля|августа|сентября|октября|ноября|декабря)\s+(\d{4})(?:,?\s*(\d{1,2}):(\d{2}))?",
        target_text,
        re.IGNORECASE
    )
    if not date_match:
        return float("inf"), ""

    day = int(date_match.group(1))
    month_str = date_match.group(2).lower()
    month = MONTHS_RU.get(month_str, 1)
    year = int(date_match.group(3))
    hour = int(date_match.group(4)) if date_match.group(4) else 23
    minute = int(date_match.group(5)) if date_match.group(5) else 59

    try:
        dt = datetime(year, month, day, hour, minute)
        short_label = f"До {day} {MONTHS_SHORT[month]}, {hour:02d}:{minute:02d}"
        return dt.timestamp(), short_label
    except ValueError:
        return float("inf"), ""


class KtuMoodleParser:
    def __init__(self):
        self.base_url = "https://lms." + "ktuniver.ru"
        self.session = requests.Session()
        self.session.headers.update({
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
        })

    def login(self, username: str, password: str) -> bool:
        if not username or not password:
            return False
        login_url = f"{self.base_url}/login/index.php"
        try:
            self.session.cookies.clear()
            resp = self.session.get(login_url, verify=False, timeout=15)
            resp.raise_for_status()
            soup = BeautifulSoup(resp.text, "html.parser")
            token_input = soup.find("input", {"name": "logintoken"})
            logintoken = token_input["value"] if token_input else ""

            payload = {
                "anchor": "",
                "logintoken": logintoken,
                "username": username,
                "password": password
            }
            auth_resp = self.session.post(login_url, data=payload, verify=False, timeout=15)
            return "login/logout.php" in auth_resp.text or "usermenu" in auth_resp.text
        except Exception as e:
            print(f"Ошибка авторизации: {e}")
            return False

    def fetch_all(self, username: str, password: str, cached_tasks: list[dict] | None = None) -> tuple[bool, list[dict], list[dict], list[dict]]:
        if not self.login(username, password):
            return False, [], [], []

        cached_deadlines = {}
        if cached_tasks:
            for ct in cached_tasks:
                if ct.get("deadline_str"):
                    cached_deadlines[ct["id"]] = (ct.get("deadline_ts", float("inf")), ct["deadline_str"])

        grades = []
        tasks = []
        notifications = []

        try:
            overview_url = f"{self.base_url}/grade/report/overview/index.php"
            resp = self.session.get(overview_url, verify=False, timeout=15)
            html_text = resp.text
            soup = BeautifulSoup(html_text, "html.parser")

            sesskey_match = re.search(r'"sesskey"\s*:\s*"([^"]+)"', html_text)
            sesskey = sesskey_match.group(1) if sesskey_match else ""

            userid = None
            notif_container = soup.select_one("#nav-notification-popover-container, [data-region='popover-region-notifications']")
            if notif_container and notif_container.has_attr("data-userid"):
                userid = notif_container["data-userid"]
            if not userid:
                uid_match = re.search(r'"userId"\s*:\s*(\d+)', html_text)
                if uid_match:
                    userid = uid_match.group(1)

            table = soup.find("table", {"id": "overview-grade"})
            if not table:
                notifications = self._fetch_notifications(sesskey, userid)
                return True, grades, tasks, notifications

            course_items = []
            for row in table.find("tbody").find_all("tr"):
                if "emptyrow" in row.get("class", []):
                    continue
                cols = row.find_all(["th", "td"])
                if len(cols) < 2:
                    continue

                link = cols[0].find("a")
                course_name = cols[0].get_text(strip=True)
                grade_val = cols[1].get_text(strip=True) or "-"

                course_id = None
                course_url = ""
                if link and "href" in link.attrs:
                    course_url = link["href"]
                    if "id=" in course_url:
                        course_id = course_url.split("id=")[-1].split("&")[0]

                if course_name:
                    grades.append({
                        "id": course_id,
                        "course": course_name,
                        "grade": grade_val,
                        "url": course_url
                    })

                if course_id:
                    course_items.append((course_id, course_name))

            with ThreadPoolExecutor(max_workers=6) as executor:
                futures = {
                    executor.submit(self._parse_course_tasks, cid, cname): cname
                    for cid, cname in course_items
                }
                for fut in as_completed(futures):
                    tasks.extend(fut.result())

                notif_future = executor.submit(self._fetch_notifications, sesskey, userid)
                notifications = notif_future.result()

            tasks_to_fetch = []
            for t in tasks:
                if t["id"] in cached_deadlines:
                    t["deadline_ts"], t["deadline_str"] = cached_deadlines[t["id"]]
                elif not t["deadline_str"] and t["priority"] in (0, 1):
                    tasks_to_fetch.append(t)

            if tasks_to_fetch:
                with ThreadPoolExecutor(max_workers=8) as executor:
                    future_map = {
                        executor.submit(self._fetch_task_deadline, t["url"]): t
                        for t in tasks_to_fetch
                    }
                    for fut in as_completed(future_map):
                        task_obj = future_map[fut]
                        dl_ts, dl_str = fut.result()
                        task_obj["deadline_ts"] = dl_ts
                        task_obj["deadline_str"] = dl_str

            tasks.sort(key=lambda x: (
                x["priority"],
                x["deadline_ts"] if x["priority"] == 0 else 0.0,
                x["course"],
                x["title"]
            ))
            return True, grades, tasks, notifications

        except Exception as e:
            print(f"Ошибка сбора данных: {e}")
            return False, grades, tasks, notifications

    def _fetch_notifications(self, sesskey: str, userid: str | None) -> list[dict]:
        results = []

        if sesskey and userid:
            try:
                ajax_url = f"{self.base_url}/lib/ajax/service.php?sesskey={sesskey}&info=message_popup_get_popup_notifications"
                payload = [{
                    "index": 0,
                    "methodname": "message_popup_get_popup_notifications",
                    "args": {
                        "useridto": int(userid),
                        "newestfirst": True,
                        "limit": 40,
                        "offset": 0
                    }
                }]
                resp = self.session.post(ajax_url, json=payload, verify=False, timeout=15)
                if resp.status_code == 200:
                    data = resp.json()
                    if isinstance(data, list) and data and not data[0].get("error"):
                        raw_list = data[0].get("data", {}).get("notifications", [])
                        for item_n in raw_list:
                            subject = BeautifulSoup(item_n.get("subject", ""), "html.parser").get_text(" ", strip=True)
                            small_msg = BeautifulSoup(item_n.get("smallmessage", ""), "html.parser").get_text(" ", strip=True)
                            if not subject and small_msg:
                                subject = small_msg
                                small_msg = ""
                            if small_msg == subject:
                                small_msg = ""

                            time_pretty = item_n.get("timecreatedpretty", "")
                            if not time_pretty and item_n.get("timecreated"):
                                try:
                                    dt = datetime.fromtimestamp(int(item_n["timecreated"]))
                                    time_pretty = dt.strftime("%d.%m.%Y %H:%M")
                                except Exception:
                                    pass

                            results.append({
                                "id": str(item_n.get("id", "")),
                                "subject": subject or "Уведомление СДО",
                                "message": small_msg,
                                "time": time_pretty,
                                "url": item_n.get("contexturl") or f"{self.base_url}/message/output/popup/notifications.php",
                                "read": bool(item_n.get("read", True))
                            })
                        return results
            except Exception as e:
                print(f"AJAX уведомлений не сработал: {e}")

        try:
            page_url = f"{self.base_url}/message/output/popup/notifications.php"
            resp = self.session.get(page_url, verify=False, timeout=15)
            if resp.status_code == 200:
                soup = BeautifulSoup(resp.text, "html.parser")
                for idx, block in enumerate(soup.select(".content-item-container")):
                    body_el = block.select_one(".content-item-body, .notification-message")
                    time_el = block.select_one(".timestamp")
                    link_el = block.select_one("a[href]")

                    subject = body_el.get_text(" ", strip=True) if body_el else block.get_text(" ", strip=True)
                    time_str = time_el.get_text(" ", strip=True) if time_el else ""
                    url = link_el["href"] if link_el else page_url
                    is_unread = "unread" in block.get("class", [])
                    notif_id = block.get("data-id") or f"html_{idx}_{subject[:24]}"

                    if subject:
                        results.append({
                            "id": str(notif_id),
                            "subject": subject,
                            "message": "",
                            "time": time_str,
                            "url": url,
                            "read": not is_unread
                        })
        except Exception as e:
            print(f"Ошибка загрузки страницы уведомлений: {e}")

        return results

    def _fetch_task_deadline(self, task_url: str) -> tuple[float, str]:
        try:
            resp = self.session.get(task_url, verify=False, timeout=12)
            if resp.status_code != 200:
                return float("inf"), ""
            soup = BeautifulSoup(resp.text, "html.parser")
            main_region = soup.select_one("#region-main, [role='main']") or soup
            page_text = main_region.get_text("\n", strip=True)
            return parse_deadline(page_text)
        except Exception:
            return float("inf"), ""

    def _parse_course_tasks(self, course_id: str, course_name: str) -> list[dict]:
        course_tasks = []
        try:
            url = f"{self.base_url}/course/view.php?id={course_id}"
            resp = self.session.get(url, verify=False, timeout=15)
            soup = BeautifulSoup(resp.text, "html.parser")

            for act in soup.select("li.activity"):
                if act.find("button", attrs={"data-action": "toggle-manual-completion"}):
                    continue

                link_tag = act.select_one(".activityname a")
                if not link_tag or "href" not in link_tag.attrs:
                    continue

                comp_info = act.select_one(".completion-info, [data-region='completion-info']")
                if not comp_info:
                    continue

                for hidden in link_tag.select(".accesshide"):
                    hidden.decompose()

                title = link_tag.get_text(" ", strip=True)
                task_url = link_tag["href"]
                text = comp_info.get_text(" ", strip=True)
                success_items = [
                    el.get_text(strip=True)
                    for el in comp_info.select(".text-success, .badge-success, .alert-success")
                ]

                priority = 0
                status_label = "Не сделано"

                if "Выполнено" in text and "Надо сделать" not in text:
                    priority = 2
                    status_label = "Сделано"
                elif any("Получить оценку" in s for s in success_items):
                    priority = 2
                    status_label = "Сделано"
                elif any("Дать ответ" in s or "Пройти тест" in s or "Отправить" in s for s in success_items):
                    priority = 1
                    status_label = "Не оценено"

                dates_block = act.select_one("[data-region='activity-dates'], .activity-dates")
                dates_text = dates_block.get_text("\n", strip=True) if dates_block else ""
                deadline_ts, deadline_str = parse_deadline(dates_text)

                course_tasks.append({
                    "id": task_url,
                    "course": course_name,
                    "title": title,
                    "url": task_url,
                    "priority": priority,
                    "status": status_label,
                    "deadline_ts": deadline_ts,
                    "deadline_str": deadline_str
                })
        except Exception as e:
            print(f"Ошибка парсинга курса {course_name}: {e}")

        return course_tasks


class VirtualCanvasList(tk.Frame):
    def __init__(self, master, mode="tasks", **kwargs):
        super().__init__(master, bg=BG_MAIN, **kwargs)
        self.mode = mode
        self.items = []
        self.card_boxes = []
        self.hover_idx = -1
        self.total_height = 0
        self.last_width = 0

        self.canvas = tk.Canvas(
            self,
            bg=BG_MAIN,
            highlightthickness=0,
            bd=0,
            yscrollincrement=20
        )
        self.scrollbar = tk.Scrollbar(
            self,
            orient="vertical",
            command=self._on_scrollbar,
            bg=BG_PANEL,
            troughcolor=BG_MAIN,
            activebackground="#4b5563",
            width=12,
            bd=0,
            highlightthickness=0
        )
        self.canvas.pack(side="left", fill="both", expand=True)
        self.scrollbar.pack(side="right", fill="y", padx=(4, 0))

        self.canvas.bind("<Configure>", self._on_resize)
        self.canvas.bind("<MouseWheel>", self._on_mousewheel)
        self.canvas.bind("<Motion>", self._on_mouse_move)
        self.canvas.bind("<Leave>", self._on_mouse_leave)
        self.canvas.bind("<Button-1>", self._on_click)

    def set_items(self, items: list[dict], reset_scroll: bool = True):
        self.items = items
        self.hover_idx = -1
        if reset_scroll:
            self.canvas.yview_moveto(0)
        self.redraw()

    def _on_scrollbar(self, *args):
        self.canvas.yview(*args)
        self.redraw()

    def _on_mousewheel(self, event):
        if self.total_height <= self.canvas.winfo_height():
            return "break"
        delta_units = int(-1 * (event.delta / 30))
        if delta_units == 0:
            delta_units = -1 if event.delta > 0 else 1
        self.canvas.yview_scroll(delta_units, "units")
        self.redraw()
        return "break"

    def _on_resize(self, event):
        if abs(event.width - self.last_width) > 2:
            self.last_width = event.width
        self.redraw()

    def _get_item_at_y(self, canvas_y: float) -> int:
        for idx, (y1, y2, _) in enumerate(self.card_boxes):
            if y1 <= canvas_y <= y2:
                return idx
        return -1

    def _on_mouse_move(self, event):
        cy = self.canvas.canvasy(event.y)
        idx = self._get_item_at_y(cy)
        if idx != self.hover_idx:
            self.hover_idx = idx
            url = self.card_boxes[idx][2] if idx >= 0 else ""
            self.canvas.configure(cursor="hand2" if url else "")
            self.redraw()

    def _on_mouse_leave(self, event):
        if self.hover_idx != -1:
            self.hover_idx = -1
            self.canvas.configure(cursor="")
            self.redraw()

    def _on_click(self, event):
        cy = self.canvas.canvasy(event.y)
        idx = self._get_item_at_y(cy)
        if idx >= 0:
            url = self.card_boxes[idx][2]
            if url:
                webbrowser.open(url)

    def redraw(self):
        self.canvas.delete("all")
        self.card_boxes.clear()

        w = self.canvas.winfo_width()
        h = self.canvas.winfo_height()
        if w <= 20:
            return

        if not self.items:
            empty_texts = {
                "tasks": "Задач в этой категории нет",
                "grades": "Нет данных о дисциплинах",
                "notifications": "Новых уведомлений пока нет"
            }
            self.canvas.create_text(
                w // 2, 60,
                text=empty_texts.get(self.mode, "Пусто"),
                fill=TEXT_MUTED,
                font=("Segoe UI", 11)
            )
            self.total_height = 120
            self.canvas.configure(scrollregion=(0, 0, w, self.total_height))
            self._update_scrollbar()
            return

        card_pad_x = 4
        card_w = w - card_pad_x * 2
        if self.mode == "tasks":
            badge_w = 104
        elif self.mode == "grades":
            badge_w = 76
        else:
            badge_w = 115

        text_wrap_w = max(200, card_w - badge_w - 36)
        chars_per_line = max(28, int(text_wrap_w / 7.2))

        layouts = []
        y = 4
        for item_data in self.items:
            if self.mode == "tasks":
                title_lines = max(1, (len(item_data["title"]) + chars_per_line - 1) // chars_per_line)
                sub_text = self._format_task_subtitle(item_data)
                sub_lines = max(1, (len(sub_text) + int(chars_per_line * 1.12) - 1) // int(chars_per_line * 1.12))
                card_h = 18 + title_lines * 19 + sub_lines * 16
                layouts.append((y, y + card_h, item_data, sub_text))
            elif self.mode == "grades":
                title_lines = max(1, (len(item_data["course"]) + chars_per_line - 1) // chars_per_line)
                card_h = max(44, 18 + title_lines * 19)
                layouts.append((y, y + card_h, item_data, ""))
            else:
                subj = item_data.get("subject", "")
                msg = item_data.get("message", "")
                subj_lines = max(1, (len(subj) + chars_per_line - 1) // chars_per_line)
                if msg:
                    msg_lines = max(1, (len(msg) + int(chars_per_line * 1.1) - 1) // int(chars_per_line * 1.1))
                    card_h = 20 + subj_lines * 19 + msg_lines * 16
                else:
                    card_h = max(46, 18 + subj_lines * 19)
                layouts.append((y, y + card_h, item_data, msg))

            self.card_boxes.append((y, y + card_h, item_data.get("url", "")))
            y += card_h + 6

        self.total_height = y + 4
        self.canvas.configure(scrollregion=(0, 0, w, self.total_height))
        self._update_scrollbar()

        view_top = self.canvas.canvasy(0) - 150
        view_bottom = self.canvas.canvasy(h) + 150

        badge_colors = {
            0: ("#7f1d1d", "#fca5a5"),
            1: ("#78350f", "#fcd34d"),
            2: ("#14532d", "#86efac"),
        }
        now_ts = time.time()

        for idx, (y1, y2, item_data, extra_text) in enumerate(layouts):
            if y2 < view_top or y1 > view_bottom:
                continue

            is_hover = (idx == self.hover_idx) and bool(item_data.get("url"))
            is_unread = (self.mode == "notifications") and (not item_data.get("read", True))

            if is_hover:
                card_bg = BG_CARD_HOVER
            elif is_unread:
                card_bg = BG_CARD_UNREAD
            else:
                card_bg = BG_CARD

            border_col = "#4b5563" if is_hover else (BORDER_UNREAD if is_unread else BORDER_CARD)

            self.canvas.create_rectangle(
                card_pad_x, y1, card_pad_x + card_w, y2,
                fill=card_bg,
                outline=border_col,
                width=1
            )

            if self.mode == "tasks":
                self.canvas.create_text(
                    card_pad_x + 14, y1 + 10,
                    text=item_data["title"],
                    fill=TEXT_PRIMARY,
                    font=("Segoe UI", 10, "bold"),
                    anchor="nw",
                    width=text_wrap_w
                )

                dl_str = item_data.get("deadline_str", "")
                dl_ts = item_data.get("deadline_ts", float("inf"))
                sub_color = TEXT_MUTED
                if dl_str:
                    if item_data["priority"] == 0 and dl_ts < now_ts:
                        sub_color = "#f87171"
                    elif item_data["priority"] == 0 and (dl_ts - now_ts) < 86400 * 3:
                        sub_color = "#fbbf24"
                    elif item_data["priority"] == 0:
                        sub_color = "#93c5fd"

                self.canvas.create_text(
                    card_pad_x + 14, y2 - 10,
                    text=extra_text,
                    fill=sub_color,
                    font=("Segoe UI", 9),
                    anchor="sw",
                    width=text_wrap_w
                )

                bg_col, txt_col = badge_colors.get(item_data["priority"], ("#374151", "#e5e7eb"))
                bx2 = card_pad_x + card_w - 12
                bx1 = bx2 - badge_w
                by_mid = (y1 + y2) / 2
                self.canvas.create_rectangle(bx1, by_mid - 13, bx2, by_mid + 13, fill=bg_col, outline="")
                self.canvas.create_text(
                    (bx1 + bx2) / 2, by_mid,
                    text=item_data["status"],
                    fill=txt_col,
                    font=("Segoe UI", 9, "bold")
                )

            elif self.mode == "grades":
                self.canvas.create_text(
                    card_pad_x + 14, (y1 + y2) / 2,
                    text=item_data["course"],
                    fill=TEXT_PRIMARY,
                    font=("Segoe UI", 10),
                    anchor="w",
                    width=text_wrap_w
                )

                has_grade = item_data["grade"] != "-"
                bg_col = "#1e3a8a" if has_grade else "#374151"
                txt_col = "#93c5fd" if has_grade else TEXT_MUTED
                bx2 = card_pad_x + card_w - 12
                bx1 = bx2 - badge_w
                by_mid = (y1 + y2) / 2
                self.canvas.create_rectangle(bx1, by_mid - 13, bx2, by_mid + 13, fill=bg_col, outline="")
                self.canvas.create_text(
                    (bx1 + bx2) / 2, by_mid,
                    text=item_data["grade"],
                    fill=txt_col,
                    font=("Segoe UI", 10, "bold")
                )

            else:
                if extra_text:
                    self.canvas.create_text(
                        card_pad_x + 14, y1 + 10,
                        text=item_data["subject"],
                        fill=TEXT_PRIMARY,
                        font=("Segoe UI", 10, "bold"),
                        anchor="nw",
                        width=text_wrap_w
                    )
                    self.canvas.create_text(
                        card_pad_x + 14, y2 - 10,
                        text=extra_text,
                        fill=TEXT_MUTED,
                        font=("Segoe UI", 9),
                        anchor="sw",
                        width=text_wrap_w
                    )
                else:
                    self.canvas.create_text(
                        card_pad_x + 14, (y1 + y2) / 2,
                        text=item_data["subject"],
                        fill=TEXT_PRIMARY,
                        font=("Segoe UI", 10, "bold" if is_unread else "normal"),
                        anchor="w",
                        width=text_wrap_w
                    )

                time_str = item_data.get("time", "")
                bx2 = card_pad_x + card_w - 12
                by_mid = (y1 + y2) / 2
                if is_unread:
                    self.canvas.create_rectangle(bx2 - 64, by_mid - 20, bx2, by_mid - 2, fill="#1e3a8a", outline="")
                    self.canvas.create_text(
                        bx2 - 32, by_mid - 11,
                        text="Новое",
                        fill="#93c5fd",
                        font=("Segoe UI", 8, "bold")
                    )
                    if time_str:
                        self.canvas.create_text(
                            bx2, by_mid + 11,
                            text=time_str,
                            fill=TEXT_MUTED,
                            font=("Segoe UI", 8),
                            anchor="e"
                        )
                elif time_str:
                    self.canvas.create_text(
                        bx2, by_mid,
                        text=time_str,
                        fill=TEXT_MUTED,
                        font=("Segoe UI", 8),
                        anchor="e"
                    )

    def _format_task_subtitle(self, task: dict) -> str:
        dl_str = task.get("deadline_str", "")
        dl_ts = task.get("deadline_ts", float("inf"))
        if not dl_str:
            return task["course"]

        now_ts = time.time()
        if task["priority"] == 0 and dl_ts < now_ts:
            return f"ПРОСРОЧЕНО ({dl_str})  |  {task['course']}"
        elif task["priority"] == 0 and (dl_ts - now_ts) < 86400 * 3:
            return f"СРОЧНО: {dl_str}  |  {task['course']}"
        return f"{dl_str}  |  {task['course']}"

    def _update_scrollbar(self):
        first, last = self.canvas.yview()
        self.scrollbar.set(first, last)


class ZachetkaApp(tk.Tk):
    def __init__(self):
        super().__init__()

        self.title("Зачетка ХТУ")
        self.geometry("840x640")
        self.minsize(660, 500)
        self.configure(bg=BG_MAIN)
        self.protocol("WM_DELETE_WINDOW", self.hide_window)

        self.parser = KtuMoodleParser()
        self.username, self.password = load_credentials()
        self.grades_data = []
        self.tasks_data = []
        self.notifications_data = []
        self.current_tab = "tasks"
        self.current_filter = "Все"
        self.is_loading = False
        self.show_pass_var = tk.BooleanVar(value=False)

        self.tab_buttons = {}
        self.filter_buttons = {}

        self._build_login_ui()
        self._build_main_ui()
        self._setup_tray()

        if self.username and self.password:
            self._show_main_view()
            self._load_cache()
            self.refresh_async(notify=False)
        else:
            self._show_login_view()

        threading.Thread(target=self._background_loop, daemon=True).start()

    def _build_login_ui(self):
        self.login_container = tk.Frame(self, bg=BG_MAIN)

        card = tk.Frame(
            self.login_container,
            bg=BG_PANEL,
            highlightthickness=1,
            highlightbackground=BORDER_CARD,
            padx=32,
            pady=28
        )
        card.place(relx=0.5, rely=0.48, anchor="center", width=390)

        tk.Label(
            card,
            text="Вход в Зачетку ХТУ",
            bg=BG_PANEL,
            fg=TEXT_PRIMARY,
            font=("Segoe UI", 16, "bold")
        ).pack(anchor="w", pady=(0, 4))

        tk.Label(
            card,
            text="Данные сохранятся локально в зашифрованном виде",
            bg=BG_PANEL,
            fg=TEXT_MUTED,
            font=("Segoe UI", 9)
        ).pack(anchor="w", pady=(0, 18))

        tk.Label(
            card,
            text="Логин СДО (lms.ktuniver.ru)",
            bg=BG_PANEL,
            fg=TEXT_PRIMARY,
            font=("Segoe UI", 9, "bold")
        ).pack(anchor="w", pady=(0, 4))

        self.login_entry = tk.Entry(
            card,
            bg=BG_INPUT,
            fg=TEXT_PRIMARY,
            insertbackground=TEXT_PRIMARY,
            relief="flat",
            font=("Segoe UI", 10),
            highlightthickness=1,
            highlightbackground=BORDER_CARD,
            highlightcolor=ACCENT_BLUE
        )
        self.login_entry.pack(fill="x", ipady=6, pady=(0, 12))

        tk.Label(
            card,
            text="Пароль",
            bg=BG_PANEL,
            fg=TEXT_PRIMARY,
            font=("Segoe UI", 9, "bold")
        ).pack(anchor="w", pady=(0, 4))

        self.pass_entry = tk.Entry(
            card,
            show="•",
            bg=BG_INPUT,
            fg=TEXT_PRIMARY,
            insertbackground=TEXT_PRIMARY,
            relief="flat",
            font=("Segoe UI", 10),
            highlightthickness=1,
            highlightbackground=BORDER_CARD,
            highlightcolor=ACCENT_BLUE
        )
        self.pass_entry.pack(fill="x", ipady=6, pady=(0, 8))

        self.show_pass_chk = tk.Checkbutton(
            card,
            text="Показать пароль",
            variable=self.show_pass_var,
            bg=BG_PANEL,
            fg=TEXT_MUTED,
            activebackground=BG_PANEL,
            activeforeground=TEXT_PRIMARY,
            selectcolor=BG_INPUT,
            font=("Segoe UI", 9),
            cursor="hand2",
            command=self._toggle_password_visibility
        )
        self.show_pass_chk.pack(anchor="w", pady=(0, 14))

        self.login_error_lbl = tk.Label(
            card,
            text="",
            bg=BG_PANEL,
            fg="#f87171",
            font=("Segoe UI", 9),
            wraplength=320,
            justify="left"
        )
        self.login_error_lbl.pack(anchor="w", pady=(0, 8))

        self.login_submit_btn = tk.Button(
            card,
            text="Войти и сохранить",
            bg=ACCENT_BLUE,
            fg="#ffffff",
            activebackground=ACCENT_BLUE_HOVER,
            activeforeground="#ffffff",
            relief="flat",
            bd=0,
            pady=8,
            font=("Segoe UI", 10, "bold"),
            cursor="hand2",
            command=self._on_login_submit
        )
        self.login_submit_btn.pack(fill="x")

        self.login_entry.bind("<Return>", lambda e: self.pass_entry.focus_set())
        self.pass_entry.bind("<Return>", lambda e: self._on_login_submit())

    def _toggle_password_visibility(self):
        self.pass_entry.configure(show="" if self.show_pass_var.get() else "•")

    def _on_login_submit(self):
        user = self.login_entry.get().strip()
        pwd = self.pass_entry.get()
        if not user or not pwd:
            self.login_error_lbl.configure(text="Введи логин и пароль от личного кабинета СДО.")
            return

        self.login_error_lbl.configure(text="")
        self.login_submit_btn.configure(state="disabled", text="Проверка входа...", bg="#374151")
        threading.Thread(target=self._worker_login_check, args=(user, pwd), daemon=True).start()

    def _worker_login_check(self, user: str, pwd: str):
        ok = self.parser.login(user, pwd)
        if ok:
            save_credentials(user, pwd)
            self.username = user
            self.password = pwd
            self.after(0, self._on_login_success)
        else:
            self.after(0, self._on_login_failed)

    def _on_login_success(self):
        self.login_submit_btn.configure(state="normal", text="Войти и сохранить", bg=ACCENT_BLUE)
        self.pass_entry.delete(0, tk.END)
        self._show_main_view()
        self.refresh_async(notify=False)

    def _on_login_failed(self):
        self.login_submit_btn.configure(state="normal", text="Войти и сохранить", bg=ACCENT_BLUE)
        self.login_error_lbl.configure(text="Не удалось войти. Проверь логин, пароль или подключение к интернету.")

    def _build_main_ui(self):
        self.main_container = tk.Frame(self, bg=BG_MAIN)

        header = tk.Frame(self.main_container, bg=BG_MAIN)
        header.pack(fill="x", padx=18, pady=(14, 10))

        title_lbl = tk.Label(
            header,
            text="Зачетка ХТУ",
            bg=BG_MAIN,
            fg=TEXT_PRIMARY,
            font=("Segoe UI", 16, "bold")
        )
        title_lbl.pack(side="left")

        self.logout_btn = tk.Button(
            header,
            text="Сменить аккаунт",
            bg=BG_PANEL,
            fg=TEXT_MUTED,
            activebackground="#2d3340",
            activeforeground=TEXT_PRIMARY,
            relief="flat",
            bd=0,
            padx=12,
            pady=6,
            font=("Segoe UI", 9),
            cursor="hand2",
            command=self.logout_account
        )
        self.logout_btn.pack(side="right", padx=(8, 0))

        self.refresh_btn = tk.Button(
            header,
            text="Обновить",
            bg=ACCENT_BLUE,
            fg="#ffffff",
            activebackground=ACCENT_BLUE_HOVER,
            activeforeground="#ffffff",
            relief="flat",
            bd=0,
            padx=16,
            pady=6,
            font=("Segoe UI", 9, "bold"),
            cursor="hand2",
            command=lambda: self.refresh_async(notify=False)
        )
        self.refresh_btn.pack(side="right")

        self.status_lbl = tk.Label(
            header,
            text="Загрузка...",
            bg=BG_MAIN,
            fg=TEXT_MUTED,
            font=("Segoe UI", 9)
        )
        self.status_lbl.pack(side="right", padx=12)

        tabs_bar = tk.Frame(self.main_container, bg=BG_PANEL, padx=4, pady=4)
        tabs_bar.pack(fill="x", padx=18, pady=(0, 8))

        for key, label in [("tasks", "Задачи"), ("grades", "Зачетка"), ("notifications", "Уведомления")]:
            btn = tk.Button(
                tabs_bar,
                text=label,
                relief="flat",
                bd=0,
                pady=6,
                font=("Segoe UI", 10, "bold"),
                cursor="hand2",
                command=lambda k=key: self._switch_tab(k)
            )
            btn.pack(side="left", fill="x", expand=True, padx=2)
            self.tab_buttons[key] = btn

        self.filter_bar = tk.Frame(self.main_container, bg=BG_MAIN)
        self.filter_bar.pack(fill="x", padx=18, pady=(0, 8))

        for f_name in ["Все", "Не сделано", "Не оценено", "Сделано"]:
            btn = tk.Button(
                self.filter_bar,
                text=f_name,
                relief="flat",
                bd=0,
                pady=5,
                font=("Segoe UI", 9, "bold"),
                cursor="hand2",
                command=lambda fn=f_name: self._on_filter_change(fn)
            )
            btn.pack(side="left", fill="x", expand=True, padx=2)
            self.filter_buttons[f_name] = btn

        self.content_area = tk.Frame(self.main_container, bg=BG_MAIN)
        self.content_area.pack(fill="both", expand=True, padx=18, pady=(0, 14))

        self.tasks_list = VirtualCanvasList(self.content_area, mode="tasks")
        self.grades_list = VirtualCanvasList(self.content_area, mode="grades")
        self.notifications_list = VirtualCanvasList(self.content_area, mode="notifications")

        self._update_tab_styles()
        self._update_filter_styles()
        self.tasks_list.pack(fill="both", expand=True)

    def _show_login_view(self):
        self.main_container.pack_forget()
        self.login_container.pack(fill="both", expand=True)
        self.login_entry.focus_set()

    def _show_main_view(self):
        self.login_container.pack_forget()
        self.main_container.pack(fill="both", expand=True)

    def logout_account(self, icon=None, item=None):
        def _do_logout():
            clear_credentials()
            self.username = ""
            self.password = ""
            self.grades_data = []
            self.tasks_data = []
            self.notifications_data = []
            self._render_all()
            self.login_entry.delete(0, tk.END)
            self.pass_entry.delete(0, tk.END)
            self.login_error_lbl.configure(text="")
            self._show_login_view()
            self._deiconify_window()

        self.after(0, _do_logout)

    def _switch_tab(self, tab_key: str):
        if self.current_tab == tab_key:
            return
        self.current_tab = tab_key
        self._update_tab_styles()

        self.tasks_list.pack_forget()
        self.grades_list.pack_forget()
        self.notifications_list.pack_forget()
        self.filter_bar.pack_forget()

        if tab_key == "tasks":
            self.filter_bar.pack(fill="x", padx=18, pady=(0, 8), before=self.content_area)
            self.tasks_list.pack(fill="both", expand=True)
            self.tasks_list.redraw()
        elif tab_key == "grades":
            self.grades_list.pack(fill="both", expand=True)
            self.grades_list.redraw()
        else:
            self.notifications_list.pack(fill="both", expand=True)
            self.notifications_list.redraw()

    def _update_tab_styles(self):
        unread_count = sum(1 for n in self.notifications_data if not n.get("read", True))
        notif_title = f"Уведомления ({unread_count})" if unread_count > 0 else "Уведомления"
        if "notifications" in self.tab_buttons:
            self.tab_buttons["notifications"].configure(text=notif_title)

        for key, btn in self.tab_buttons.items():
            if key == self.current_tab:
                btn.configure(bg=ACCENT_BLUE, fg="#ffffff")
            else:
                btn.configure(bg=BG_PANEL, fg=TEXT_MUTED)

    def _on_filter_change(self, value: str):
        self.current_filter = value
        self._update_filter_styles()
        self._render_tasks()

    def _update_filter_styles(self):
        for name, btn in self.filter_buttons.items():
            if name == self.current_filter:
                btn.configure(bg="#334155", fg="#ffffff")
            else:
                btn.configure(bg=BG_PANEL, fg=TEXT_MUTED)

    def _load_cache(self):
        if os.path.exists(CACHE_FILE):
            try:
                with open(CACHE_FILE, "r", encoding="utf-8") as f:
                    data = json.load(f)
                    self.grades_data = data.get("grades", [])
                    raw_tasks = data.get("tasks", [])
                    for t in raw_tasks:
                        if t.get("deadline_ts") is None:
                            t["deadline_ts"] = float("inf")
                    self.tasks_data = raw_tasks
                    self.notifications_data = data.get("notifications", [])
                    self._update_tab_styles()
                    self._render_all()
            except Exception:
                pass

    def _save_cache(self):
        try:
            serializable_tasks = []
            for t in self.tasks_data:
                item_copy = dict(t)
                if item_copy.get("deadline_ts") == float("inf"):
                    item_copy["deadline_ts"] = None
                serializable_tasks.append(item_copy)

            with open(CACHE_FILE, "w", encoding="utf-8") as f:
                json.dump({
                    "grades": self.grades_data,
                    "tasks": serializable_tasks,
                    "notifications": self.notifications_data
                }, f, ensure_ascii=False, indent=2)
        except Exception as e:
            print(f"Ошибка сохранения кэша: {e}")

    def refresh_async(self, notify: bool = True):
        if self.is_loading or not self.username or not self.password:
            return
        self.is_loading = True
        self.after(0, lambda: self.status_lbl.configure(text="Синхронизация с СДО..."))
        self.after(0, lambda: self.refresh_btn.configure(state="disabled", bg="#374151"))

        threading.Thread(target=self._worker_fetch, args=(notify,), daemon=True).start()

    def _worker_fetch(self, notify: bool):
        ok, new_grades, new_tasks, new_notifs = self.parser.fetch_all(
            self.username,
            self.password,
            cached_tasks=self.tasks_data
        )
        if ok:
            if notify and (self.grades_data or self.tasks_data or self.notifications_data):
                self._check_changes(new_grades, new_tasks, new_notifs)

            self.grades_data = new_grades
            self.tasks_data = new_tasks
            self.notifications_data = new_notifs
            self._save_cache()
            now_str = time.strftime("%H:%M")
            self.after(0, lambda: self.status_lbl.configure(text=f"Обновлено в {now_str}"))
            self.after(0, self._update_tab_styles)
            self.after(0, self._render_all)
        else:
            self.after(0, lambda: self.status_lbl.configure(text="Ошибка обновления"))

        self.is_loading = False
        self.after(0, lambda: self.refresh_btn.configure(state="normal", bg=ACCENT_BLUE))

    def _check_changes(self, new_grades: list[dict], new_tasks: list[dict], new_notifs: list[dict]):
        old_grades_map = {g["course"]: g["grade"] for g in self.grades_data}
        for g in new_grades:
            old_val = old_grades_map.get(g["course"])
            if old_val and old_val != g["grade"] and g["grade"] != "-":
                self._send_notification("Новая оценка в зачетке", f"{g['course']}: {g['grade']}")

        old_tasks_map = {t["id"]: t["status"] for t in self.tasks_data}
        for t in new_tasks:
            old_status = old_tasks_map.get(t["id"])
            if old_status and old_status != "Сделано" and t["status"] == "Сделано":
                self._send_notification("Задание проверено", f"{t['title']} ({t['course']})")

        old_notif_ids = {n["id"] for n in self.notifications_data}
        for n in new_notifs:
            if n["id"] not in old_notif_ids and not n.get("read", True):
                self._send_notification("Новое уведомление СДО", n["subject"])

    def _send_notification(self, title: str, msg: str):
        try:
            toast = Notification(app_id=APP_NAME, title=title, msg=msg, duration="short")
            toast.show()
        except Exception as e:
            print(f"Ошибка уведомления: {e}")

    def _render_all(self):
        self._render_tasks()
        self._render_grades()
        self._render_notifications()

    def _render_tasks(self):
        filtered = [
            t for t in self.tasks_data
            if self.current_filter == "Все" or t["status"] == self.current_filter
        ]
        self.tasks_list.set_items(filtered, reset_scroll=True)

    def _render_grades(self):
        self.grades_list.set_items(self.grades_data, reset_scroll=True)

    def _render_notifications(self):
        self.notifications_list.set_items(self.notifications_data, reset_scroll=True)

    def _background_loop(self):
        while True:
            time.sleep(CHECK_INTERVAL)
            if self.username and self.password:
                self.refresh_async(notify=True)

    def _create_tray_image(self):
        img = Image.new("RGB", (64, 64), color=(30, 64, 175))
        draw = ImageDraw.Draw(img)
        draw.rectangle([4, 4, 59, 59], outline=(147, 197, 253), width=3)
        draw.text((15, 22), "ХТУ", fill=(255, 255, 255))
        return img

    def _setup_tray(self):
        menu = pystray.Menu(
            item("Открыть зачетку", self.show_window, default=True),
            item("Обновить сейчас", lambda: self.refresh_async(notify=True)),
            item("Сменить аккаунт", self.logout_account),
            item("Автозапуск с Windows", self._toggle_autostart, checked=lambda item: self._is_autostart_enabled()),
            item("Выход", self.quit_app)
        )
        self.tray_icon = pystray.Icon(APP_NAME, self._create_tray_image(), "Зачетка ХТУ", menu)
        threading.Thread(target=self.tray_icon.run, daemon=True).start()

    def show_window(self, icon=None, item=None):
        self.after(0, self._deiconify_window)

    def _deiconify_window(self):
        self.deiconify()
        self.lift()
        self.focus_force()
        self.tasks_list.redraw()
        self.grades_list.redraw()
        self.notifications_list.redraw()

    def hide_window(self):
        self.withdraw()

    def quit_app(self, icon=None, item=None):
        self.tray_icon.stop()
        self.after(0, self.destroy)
        sys.exit(0)

    def _get_autostart_command(self) -> str:
        if getattr(sys, "frozen", False):
            return f'"{sys.executable}"'
        pythonw = sys.executable.replace("python.exe", "pythonw.exe")
        if not os.path.exists(pythonw):
            pythonw = sys.executable
        return f'"{pythonw}" "{os.path.abspath(__file__)}"'

    def _is_autostart_enabled(self) -> bool:
        try:
            key = winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Run", 0, winreg.KEY_READ)
            winreg.QueryValueEx(key, APP_NAME)
            winreg.CloseKey(key)
            return True
        except FileNotFoundError:
            return False

    def _toggle_autostart(self, icon=None, item=None):
        key_path = r"Software\Microsoft\Windows\CurrentVersion\Run"
        try:
            key = winreg.OpenKey(winreg.HKEY_CURRENT_USER, key_path, 0, winreg.KEY_SET_VALUE)
            if self._is_autostart_enabled():
                winreg.DeleteValue(key, APP_NAME)
            else:
                winreg.SetValueEx(key, APP_NAME, 0, winreg.REG_SZ, self._get_autostart_command())
            winreg.CloseKey(key)
        except Exception as e:
            print(f"Ошибка настройки автозапуска: {e}")


if __name__ == "__main__":
    app = ZachetkaApp()
    app.mainloop()
