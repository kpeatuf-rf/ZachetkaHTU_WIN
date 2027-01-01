import time
import webbrowser
import tkinter as tk
from constants import (
    BG_MAIN, BG_PANEL, BG_CARD, BG_CARD_UNREAD, BG_CARD_HOVER,
    BORDER_CARD, BORDER_UNREAD, TEXT_PRIMARY, TEXT_MUTED
)


class VirtualCanvasList(tk.Frame):
    def __init__(self, master, mode="tasks", aliases_getter=None, **kwargs):
        super().__init__(master, bg=BG_MAIN, **kwargs)
        self.mode = mode
        self.aliases_getter = aliases_getter or (lambda: {})
        self.items = []
        self.card_boxes = []
        self.hover_idx = -1
        self.total_height = 0
        self.last_width = 0

        self.canvas = tk.Canvas(self, bg=BG_MAIN, highlightthickness=0, bd=0, yscrollincrement=20)
        self.scrollbar = tk.Scrollbar(
            self, orient="vertical", command=self._on_scrollbar,
            bg=BG_PANEL, troughcolor=BG_MAIN, activebackground="#4b5563",
            width=12, bd=0, highlightthickness=0
        )
        self.canvas.pack(side="left", fill="both", expand=True)
        self.scrollbar.pack(side="right", fill="y", padx=(4, 0))

        self.canvas.bind("<Configure>", self._on_resize)
        self.canvas.bind("<MouseWheel>", self._on_mousewheel)
        self.canvas.bind("<Motion>", self._on_mouse_move)
        self.canvas.bind("<Leave>", self._on_mouse_leave)
        self.canvas.bind("<Button-1>", self._on_click)

    def _display_course(self, raw_course: str) -> str:
        aliases = self.aliases_getter()
        return aliases.get(raw_course, raw_course)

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
        w, h = self.canvas.winfo_width(), self.canvas.winfo_height()
        if w <= 20:
            return

        if not self.items:
            empty_texts = {
                "tasks": "Задач в этой категории нет",
                "grades": "Нет данных о дисциплинах",
                "notifications": "Новых уведомлений пока нет"
            }
            self.canvas.create_text(w // 2, 60, text=empty_texts.get(self.mode, "Пусто"), fill=TEXT_MUTED, font=("Segoe UI", 11))
            self.total_height = 120
            self.canvas.configure(scrollregion=(0, 0, w, self.total_height))
            self._update_scrollbar()
            return

        card_pad_x = 4
        card_w = w - card_pad_x * 2
        badge_w = 104 if self.mode == "tasks" else (76 if self.mode == "grades" else 115)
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
                disp_course = self._display_course(item_data["course"])
                title_lines = max(1, (len(disp_course) + chars_per_line - 1) // chars_per_line)
                card_h = max(44, 18 + title_lines * 19)
                layouts.append((y, y + card_h, item_data, disp_course))
            else:
                subj, msg = item_data.get("subject", ""), item_data.get("message", "")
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
        view_top, view_bottom = self.canvas.canvasy(0) - 150, self.canvas.canvasy(h) + 150
        badge_colors = {0: ("#7f1d1d", "#fca5a5"), 1: ("#78350f", "#fcd34d"), 2: ("#14532d", "#86efac")}
        now_ts = time.time()

        for idx, (y1, y2, item_data, extra_text) in enumerate(layouts):
            if y2 < view_top or y1 > view_bottom:
                continue
            is_hover = (idx == self.hover_idx) and bool(item_data.get("url"))
            is_unread = (self.mode == "notifications") and (not item_data.get("read", True))
            card_bg = BG_CARD_HOVER if is_hover else (BG_CARD_UNREAD if is_unread else BG_CARD)
            border_col = "#4b5563" if is_hover else (BORDER_UNREAD if is_unread else BORDER_CARD)
            self.canvas.create_rectangle(card_pad_x, y1, card_pad_x + card_w, y2, fill=card_bg, outline=border_col, width=1)

            if self.mode == "tasks":
                self.canvas.create_text(card_pad_x + 14, y1 + 10, text=item_data["title"], fill=TEXT_PRIMARY, font=("Segoe UI", 10, "bold"), anchor="nw", width=text_wrap_w)
                dl_str, dl_ts = item_data.get("deadline_str", ""), item_data.get("deadline_ts", float("inf"))
                sub_color = TEXT_MUTED
                if dl_str and item_data["priority"] == 0:
                    sub_color = "#f87171" if dl_ts < now_ts else ("#fbbf24" if (dl_ts - now_ts) < 86400 * 3 else "#93c5fd")
                self.canvas.create_text(card_pad_x + 14, y2 - 10, text=extra_text, fill=sub_color, font=("Segoe UI", 9), anchor="sw", width=text_wrap_w)
                bg_col, txt_col = badge_colors.get(item_data["priority"], ("#374151", "#e5e7eb"))
                bx2, by_mid = card_pad_x + card_w - 12, (y1 + y2) / 2
                self.canvas.create_rectangle(bx2 - badge_w, by_mid - 13, bx2, by_mid + 13, fill=bg_col, outline="")
                self.canvas.create_text(bx2 - badge_w / 2, by_mid, text=item_data["status"], fill=txt_col, font=("Segoe UI", 9, "bold"))
            elif self.mode == "grades":
                self.canvas.create_text(card_pad_x + 14, (y1 + y2) / 2, text=extra_text, fill=TEXT_PRIMARY, font=("Segoe UI", 10), anchor="w", width=text_wrap_w)
                has_grade = item_data["grade"] != "-"
                bx2, by_mid = card_pad_x + card_w - 12, (y1 + y2) / 2
                self.canvas.create_rectangle(bx2 - badge_w, by_mid - 13, bx2, by_mid + 13, fill="#1e3a8a" if has_grade else "#374151", outline="")
                self.canvas.create_text(bx2 - badge_w / 2, by_mid, text=item_data["grade"], fill="#93c5fd" if has_grade else TEXT_MUTED, font=("Segoe UI", 10, "bold"))
            else:
                if extra_text:
                    self.canvas.create_text(card_pad_x + 14, y1 + 10, text=item_data["subject"], fill=TEXT_PRIMARY, font=("Segoe UI", 10, "bold"), anchor="nw", width=text_wrap_w)
                    self.canvas.create_text(card_pad_x + 14, y2 - 10, text=extra_text, fill=TEXT_MUTED, font=("Segoe UI", 9), anchor="sw", width=text_wrap_w)
                else:
                    self.canvas.create_text(card_pad_x + 14, (y1 + y2) / 2, text=item_data["subject"], fill=TEXT_PRIMARY, font=("Segoe UI", 10, "bold" if is_unread else "normal"), anchor="w", width=text_wrap_w)
                time_str, bx2, by_mid = item_data.get("time", ""), card_pad_x + card_w - 12, (y1 + y2) / 2
                if is_unread:
                    self.canvas.create_rectangle(bx2 - 64, by_mid - 20, bx2, by_mid - 2, fill="#1e3a8a", outline="")
                    self.canvas.create_text(bx2 - 32, by_mid - 11, text="Новое", fill="#93c5fd", font=("Segoe UI", 8, "bold"))
                    if time_str:
                        self.canvas.create_text(bx2, by_mid + 11, text=time_str, fill=TEXT_MUTED, font=("Segoe UI", 8), anchor="e")
                elif time_str:
                    self.canvas.create_text(bx2, by_mid, text=time_str, fill=TEXT_MUTED, font=("Segoe UI", 8), anchor="e")

    def _format_task_subtitle(self, task: dict) -> str:
        dl_str, dl_ts = task.get("deadline_str", ""), task.get("deadline_ts", float("inf"))
        course_label = self._display_course(task["course"])
        if not dl_str:
            return course_label
        now_ts = time.time()
        if task["priority"] == 0 and dl_ts < now_ts:
            return f"ПРОСРОЧЕНО ({dl_str})  |  {course_label}"
        elif task["priority"] == 0 and (dl_ts - now_ts) < 86400 * 3:
            return f"СРОЧНО: {dl_str}  |  {course_label}"
        return f"{dl_str}  |  {course_label}"

    def _update_scrollbar(self):
        first, last = self.canvas.yview()
        self.scrollbar.set(first, last)
