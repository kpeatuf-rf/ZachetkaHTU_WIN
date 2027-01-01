import re
from datetime import datetime
from concurrent.futures import ThreadPoolExecutor, as_completed
import urllib3
import requests
from bs4 import BeautifulSoup
from constants import MONTHS_RU, MONTHS_SHORT

urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)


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
    month = MONTHS_RU.get(date_match.group(2).lower(), 1)
    year = int(date_match.group(3))
    hour = int(date_match.group(4)) if date_match.group(4) else 23
    minute = int(date_match.group(5)) if date_match.group(5) else 59

    try:
        dt = datetime(year, month, day, hour, minute)
        return dt.timestamp(), f"До {day} {MONTHS_SHORT[month]}, {hour:02d}:{minute:02d}"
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

        grades, tasks, notifications = [], [], []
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
                return True, grades, tasks, self._fetch_notifications(sesskey, userid)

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
                course_id, course_url = None, ""
                if link and "href" in link.attrs:
                    course_url = link["href"]
                    if "id=" in course_url:
                        course_id = course_url.split("id=")[-1].split("&")[0]

                if course_name:
                    grades.append({"id": course_id, "course": course_name, "grade": grade_val, "url": course_url})
                if course_id:
                    course_items.append((course_id, course_name))

            with ThreadPoolExecutor(max_workers=6) as executor:
                futures = {executor.submit(self._parse_course_tasks, cid, cname): cname for cid, cname in course_items}
                for fut in as_completed(futures):
                    tasks.extend(fut.result())
                notifications = executor.submit(self._fetch_notifications, sesskey, userid).result()

            tasks_to_fetch = []
            for t in tasks:
                if t["id"] in cached_deadlines:
                    t["deadline_ts"], t["deadline_str"] = cached_deadlines[t["id"]]
                elif not t["deadline_str"] and t["priority"] in (0, 1):
                    tasks_to_fetch.append(t)

            if tasks_to_fetch:
                with ThreadPoolExecutor(max_workers=8) as executor:
                    future_map = {executor.submit(self._fetch_task_deadline, t["url"]): t for t in tasks_to_fetch}
                    for fut in as_completed(future_map):
                        t_obj = future_map[fut]
                        t_obj["deadline_ts"], t_obj["deadline_str"] = fut.result()

            tasks.sort(key=lambda x: (x["priority"], x["deadline_ts"] if x["priority"] == 0 else 0.0, x["course"], x["title"]))
            return True, grades, tasks, notifications
        except Exception as e:
            print(f"Ошибка сбора данных: {e}")
            return False, grades, tasks, notifications
    def _fetch_notifications(self, sesskey: str, userid: str | None) -> list[dict]:
        results = []
        if sesskey and userid:
            try:
                ajax_url = f"{self.base_url}/lib/ajax/service.php?sesskey={sesskey}&info=message_popup_get_popup_notifications"
                payload = [{"index": 0, "methodname": "message_popup_get_popup_notifications", "args": {"useridto": int(userid), "newestfirst": True, "limit": 40, "offset": 0}}]
                resp = self.session.post(ajax_url, json=payload, verify=False, timeout=15)
                if resp.status_code == 200:
                    data = resp.json()
                    if isinstance(data, list) and data and not data[0].get("error"):
                        for item_n in data[0].get("data", {}).get("notifications", []):
                            subject = BeautifulSoup(item_n.get("subject", ""), "html.parser").get_text(" ", strip=True)
                            small_msg = BeautifulSoup(item_n.get("smallmessage", ""), "html.parser").get_text(" ", strip=True)
                            if not subject and small_msg:
                                subject, small_msg = small_msg, ""
                            if small_msg == subject:
                                small_msg = ""
                            time_pretty = item_n.get("timecreatedpretty", "")
                            if not time_pretty and item_n.get("timecreated"):
                                try:
                                    time_pretty = datetime.fromtimestamp(int(item_n["timecreated"])).strftime("%d.%m.%Y %H:%M")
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
                    if subject:
                        results.append({
                            "id": str(block.get("data-id") or f"html_{idx}_{subject[:24]}"),
                            "subject": subject,
                            "message": "",
                            "time": time_el.get_text(" ", strip=True) if time_el else "",
                            "url": link_el["href"] if link_el else page_url,
                            "read": "unread" not in block.get("class", [])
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
            return parse_deadline(main_region.get_text("\n", strip=True))
        except Exception:
            return float("inf"), ""

    def _parse_course_tasks(self, course_id: str, course_name: str) -> list[dict]:
        course_tasks = []
        try:
            resp = self.session.get(f"{self.base_url}/course/view.php?id={course_id}", verify=False, timeout=15)
            soup = BeautifulSoup(resp.text, "html.parser")
            for act in soup.select("li.activity"):
                if act.find("button", attrs={"data-action": "toggle-manual-completion"}):
                    continue
                link_tag = act.select_one(".activityname a")
                comp_info = act.select_one(".completion-info, [data-region='completion-info']")
                if not link_tag or "href" not in link_tag.attrs or not comp_info:
                    continue
                for hidden in link_tag.select(".accesshide"):
                    hidden.decompose()
                title = link_tag.get_text(" ", strip=True)
                task_url = link_tag["href"]
                text = comp_info.get_text(" ", strip=True)
                success_items = [el.get_text(strip=True) for el in comp_info.select(".text-success, .badge-success, .alert-success")]

                priority, status_label = 0, "Не сделано"
                if ("Выполнено" in text and "Надо сделать" not in text) or any("Получить оценку" in s for s in success_items):
                    priority, status_label = 2, "Сделано"
                elif any("Дать ответ" in s or "Пройти тест" in s or "Отправить" in s for s in success_items):
                    priority, status_label = 1, "Не оценено"

                dates_block = act.select_one("[data-region='activity-dates'], .activity-dates")
                dl_ts, dl_str = parse_deadline(dates_block.get_text("\n", strip=True) if dates_block else "")
                course_tasks.append({
                    "id": task_url,
                    "course": course_name,
                    "title": title,
                    "url": task_url,
                    "priority": priority,
                    "status": status_label,
                    "deadline_ts": dl_ts,
                    "deadline_str": dl_str
                })
        except Exception as e:
            print(f"Ошибка парсинга курса {course_name}: {e}")
        return course_tasks
