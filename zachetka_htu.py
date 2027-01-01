import os
import sys
import time
import winreg
import threading
import tkinter as tk
from PIL import Image, ImageDraw
import pystray
from pystray import MenuItem as item
from winotify import Notification

from constants import (
    APP_NAME, BG_MAIN, BG_PANEL, BG_INPUT, BORDER_CARD,
    TEXT_PRIMARY, TEXT_MUTED, ACCENT_BLUE, ACCENT_BLUE_HOVER
)
from storage import (
    save_credentials, load_credentials, clear_credentials,
    load_settings, load_cache, save_cache
)
from parser import KtuMoodleParser
from ui_list import VirtualCanvasList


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
        self.settings = load_settings()
        self.grades_data, self.tasks_data, self.notifications_data = [], [], []
        self.current_tab = "tasks"
        self.current_filter = "Все"
        self.is_loading = False
        self.show_pass_var = tk.BooleanVar(value=False)
        self.tab_buttons, self.filter_buttons = {}, {}

        self._build_login_ui()
        self._build_main_ui()
        self._setup_tray()

        if self.username and self.password:
            self._show_main_view()
            self.grades_data, self.tasks_data, self.notifications_data = load_cache()
            self._update_tab_styles()
            self._render_all()
            self.refresh_async(notify=False)
        else:
            self._show_login_view()

        threading.Thread(target=self._background_loop, daemon=True).start()

    def _build_login_ui(self):
        self.login_container = tk.Frame(self, bg=BG_MAIN)
        card = tk.Frame(self.login_container, bg=BG_PANEL, highlightthickness=1, highlightbackground=BORDER_CARD, padx=32, pady=28)
        card.place(relx=0.5, rely=0.48, anchor="center", width=390)

        tk.Label(card, text="Вход в Зачетку ХТУ", bg=BG_PANEL, fg=TEXT_PRIMARY, font=("Segoe UI", 16, "bold")).pack(anchor="w", pady=(0, 4))
        tk.Label(card, text="Данные сохранятся локально в зашифрованном виде", bg=BG_PANEL, fg=TEXT_MUTED, font=("Segoe UI", 9)).pack(anchor="w", pady=(0, 18))
        tk.Label(card, text="Логин СДО (lms.ktuniver.ru)", bg=BG_PANEL, fg=TEXT_PRIMARY, font=("Segoe UI", 9, "bold")).pack(anchor="w", pady=(0, 4))

        self.login_entry = tk.Entry(card, bg=BG_INPUT, fg=TEXT_PRIMARY, insertbackground=TEXT_PRIMARY, relief="flat", font=("Segoe UI", 10), highlightthickness=1, highlightbackground=BORDER_CARD, highlightcolor=ACCENT_BLUE)
        self.login_entry.pack(fill="x", ipady=6, pady=(0, 12))

        tk.Label(card, text="Пароль", bg=BG_PANEL, fg=TEXT_PRIMARY, font=("Segoe UI", 9, "bold")).pack(anchor="w", pady=(0, 4))
        self.pass_entry = tk.Entry(card, show="•", bg=BG_INPUT, fg=TEXT_PRIMARY, insertbackground=TEXT_PRIMARY, relief="flat", font=("Segoe UI", 10), highlightthickness=1, highlightbackground=BORDER_CARD, highlightcolor=ACCENT_BLUE)
        self.pass_entry.pack(fill="x", ipady=6, pady=(0, 8))

        tk.Checkbutton(card, text="Показать пароль", variable=self.show_pass_var, bg=BG_PANEL, fg=TEXT_MUTED, activebackground=BG_PANEL, activeforeground=TEXT_PRIMARY, selectcolor=BG_INPUT, font=("Segoe UI", 9), cursor="hand2", command=self._toggle_password_visibility).pack(anchor="w", pady=(0, 14))
        self.login_error_lbl = tk.Label(card, text="", bg=BG_PANEL, fg="#f87171", font=("Segoe UI", 9), wraplength=320, justify="left")
        self.login_error_lbl.pack(anchor="w", pady=(0, 8))

        self.login_submit_btn = tk.Button(card, text="Войти и сохранить", bg=ACCENT_BLUE, fg="#ffffff", activebackground=ACCENT_BLUE_HOVER, activeforeground="#ffffff", relief="flat", bd=0, pady=8, font=("Segoe UI", 10, "bold"), cursor="hand2", command=self._on_login_submit)
        self.login_submit_btn.pack(fill="x")
        self.login_entry.bind("<Return>", lambda e: self.pass_entry.focus_set())
        self.pass_entry.bind("<Return>", lambda e: self._on_login_submit())

    def _toggle_password_visibility(self):
        self.pass_entry.configure(show="" if self.show_pass_var.get() else "•")

    def _on_login_submit(self):
        user, pwd = self.login_entry.get().strip(), self.pass_entry.get()
        if not user or not pwd:
            self.login_error_lbl.configure(text="Введи логин и пароль от личного кабинета СДО.")
            return
        self.login_error_lbl.configure(text="")
        self.login_submit_btn.configure(state="disabled", text="Проверка входа...", bg="#374151")
        threading.Thread(target=self._worker_login_check, args=(user, pwd), daemon=True).start()

    def _worker_login_check(self, user: str, pwd: str):
        if self.parser.login(user, pwd):
            save_credentials(user, pwd)
            self.username, self.password = user, pwd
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
        tk.Label(header, text="Зачетка ХТУ", bg=BG_MAIN, fg=TEXT_PRIMARY, font=("Segoe UI", 16, "bold")).pack(side="left")

        self.logout_btn = tk.Button(header, text="Сменить аккаунт", bg=BG_PANEL, fg=TEXT_MUTED, activebackground="#2d3340", activeforeground=TEXT_PRIMARY, relief="flat", bd=0, padx=12, pady=6, font=("Segoe UI", 9), cursor="hand2", command=self.logout_account)
        self.logout_btn.pack(side="right", padx=(8, 0))

        self.refresh_btn = tk.Button(header, text="Обновить", bg=ACCENT_BLUE, fg="#ffffff", activebackground=ACCENT_BLUE_HOVER, activeforeground="#ffffff", relief="flat", bd=0, padx=16, pady=6, font=("Segoe UI", 9, "bold"), cursor="hand2", command=lambda: self.refresh_async(notify=False))
        self.refresh_btn.pack(side="right")

        self.status_lbl = tk.Label(header, text="Загрузка...", bg=BG_MAIN, fg=TEXT_MUTED, font=("Segoe UI", 9))
        self.status_lbl.pack(side="right", padx=12)

        tabs_bar = tk.Frame(self.main_container, bg=BG_PANEL, padx=4, pady=4)
        tabs_bar.pack(fill="x", padx=18, pady=(0, 8))
        for key, label in [("tasks", "Задачи"), ("grades", "Зачетка"), ("notifications", "Уведомления")]:
            btn = tk.Button(tabs_bar, text=label, relief="flat", bd=0, pady=6, font=("Segoe UI", 10, "bold"), cursor="hand2", command=lambda k=key: self._switch_tab(k))
            btn.pack(side="left", fill="x", expand=True, padx=2)
            self.tab_buttons[key] = btn

        self.filter_bar = tk.Frame(self.main_container, bg=BG_MAIN)
        self.filter_bar.pack(fill="x", padx=18, pady=(0, 8))
        for f_name in ["Все", "Не сделано", "Не оценено", "Сделано"]:
            btn = tk.Button(self.filter_bar, text=f_name, relief="flat", bd=0, pady=5, font=("Segoe UI", 9, "bold"), cursor="hand2", command=lambda fn=f_name: self._on_filter_change(fn))
            btn.pack(side="left", fill="x", expand=True, padx=2)
            self.filter_buttons[f_name] = btn

        self.content_area = tk.Frame(self.main_container, bg=BG_MAIN)
        self.content_area.pack(fill="both", expand=True, padx=18, pady=(0, 14))

        aliases_fn = lambda: self.settings.get("aliases", {})
        self.tasks_list = VirtualCanvasList(self.content_area, mode="tasks", aliases_getter=aliases_fn)
        self.grades_list = VirtualCanvasList(self.content_area, mode="grades", aliases_getter=aliases_fn)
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
            self.username, self.password = "", ""
            self.grades_data, self.tasks_data, self.notifications_data = [], [], []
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
        for widget in (self.tasks_list, self.grades_list, self.notifications_list, self.filter_bar):
            widget.pack_forget()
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
        if "notifications" in self.tab_buttons:
            self.tab_buttons["notifications"].configure(text=f"Уведомления ({unread_count})" if unread_count > 0 else "Уведомления")
        for key, btn in self.tab_buttons.items():
            btn.configure(bg=ACCENT_BLUE if key == self.current_tab else BG_PANEL, fg="#ffffff" if key == self.current_tab else TEXT_MUTED)

    def _on_filter_change(self, value: str):
        self.current_filter = value
        self._update_filter_styles()
        self._render_tasks()

    def _update_filter_styles(self):
        for name, btn in self.filter_buttons.items():
            btn.configure(bg="#334155" if name == self.current_filter else BG_PANEL, fg="#ffffff" if name == self.current_filter else TEXT_MUTED)

    def refresh_async(self, notify: bool = True):
        if self.is_loading or not self.username or not self.password:
            return
        self.is_loading = True
        self.after(0, lambda: self.status_lbl.configure(text="Синхронизация с СДО..."))
        self.after(0, lambda: self.refresh_btn.configure(state="disabled", bg="#374151"))
        threading.Thread(target=self._worker_fetch, args=(notify,), daemon=True).start()

    def _worker_fetch(self, notify: bool):
        ok, new_grades, new_tasks, new_notifs = self.parser.fetch_all(self.username, self.password, cached_tasks=self.tasks_data)
        if ok:
            if notify and (self.grades_data or self.tasks_data or self.notifications_data):
                self._check_changes(new_grades, new_tasks, new_notifs)
            self.grades_data, self.tasks_data, self.notifications_data = new_grades, new_tasks, new_notifs
            save_cache(self.grades_data, self.tasks_data, self.notifications_data)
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
            Notification(app_id=APP_NAME, title=title, msg=msg, duration="short").show()
        except Exception as e:
            print(f"Ошибка уведомления: {e}")

    def _render_all(self):
        self._render_tasks()
        self._render_grades()
        self._render_notifications()

    def _render_tasks(self):
        archived = set(self.settings.get("archived_courses", []))
        filtered = [
            t for t in self.tasks_data
            if t["course"] not in archived and (self.current_filter == "Все" or t["status"] == self.current_filter)
        ]
        self.tasks_list.set_items(filtered, reset_scroll=True)

    def _render_grades(self):
        archived = set(self.settings.get("archived_courses", []))
        self.grades_list.set_items([g for g in self.grades_data if g["course"] not in archived], reset_scroll=True)

    def _render_notifications(self):
        self.notifications_list.set_items(self.notifications_data, reset_scroll=True)

    def _background_loop(self):
        while True:
            interval = int(self.settings.get("check_interval", 1800))
            time.sleep(max(60, interval))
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
        try:
            key = winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Run", 0, winreg.KEY_SET_VALUE)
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

