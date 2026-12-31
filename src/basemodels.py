"""Chooses which base models to download files of."""

import customtkinter as ctk

from theme import Popup, Plain, BORDER, FIELD, FONT, LINE, MUTED, STRONG, TEXT, TextBox, Tick, button, click_leaves_boxes

# Used until Civitai has answered
USUAL = ("Anima", "Chroma", "Flux.1 D", "Flux.1 Kontext", "Flux.1 Krea", "Flux.1 S", "Flux.2 D", "HiDream", "Hunyuan Video", "Illustrious",
         "Krea 2", "Krea 2 Turbo", "LTXV", "NoobAI", "Pony", "Pony V7", "Qwen", "SD 1.4", "SD 1.5", "SD 2.1", "SD 3.5", "SDXL 1.0",
         "SDXL Hyper", "SDXL Lightning", "Wan Video 2.2 I2V-A14B", "Wan Video 2.2 T2V-A14B", "ZImageTurbo", "Other")


def names_from(data):
    """The base models in Civitai's answer, or []."""
    names = data.get("BaseModel") if isinstance(data, dict) else None
    return [str(n) for n in names if n] if isinstance(names, list) else []


class BaseModels(Popup):
    """changed(names) is called after every change."""

    COLUMNS = 3

    def __init__(self, app, names, chosen, changed):
        super().__init__(app)
        self.changed, self.chosen, self.boxes = changed, list(chosen), {}
        self.title("Base models")
        self.resizable(False, False)
        self.transient(app)
        click_leaves_boxes(self)
        ctk.CTkLabel(self, text="Base models", font=ctk.CTkFont(STRONG, 15), text_color=TEXT).pack(anchor="w", padx=24, pady=(20, 0))
        ctk.CTkLabel(self, text="Only files made with a ticked base model are downloaded. Files are skipped when Civitai doesn't know "
                     "theirs.\nWith nothing ticked, everything is downloaded.", font=ctk.CTkFont(FONT, 12), text_color=MUTED,
                     justify="left").pack(anchor="w", padx=24, pady=(2, 12))
        row = Plain(self)
        row.pack(fill="x", padx=24)
        self.filter = TextBox(row, height=34, corner_radius=7, border_width=1, border_color=BORDER, fg_color=FIELD, text_color=TEXT,
                              placeholder_text="Find, for example flux", placeholder_text_color=MUTED, font=ctk.CTkFont(FONT, 13))
        self.filter.pack(side="left", fill="x", expand=True)
        self.filter.bind("<KeyRelease>", lambda _e: self._place())
        self.all = button(row, "Tick all shown", self._tick_shown, height=34, text_color_disabled=MUTED)
        self.all.pack(side="left", padx=(8, 0))
        self.list = ctk.CTkScrollableFrame(self, fg_color="transparent", height=300, width=600)
        self.list.pack(fill="x", padx=(18, 12), pady=(12, 0))
        for column in range(self.COLUMNS):
            self.list.grid_columnconfigure(column, weight=1, uniform="names")
        foot = Plain(self)
        foot.pack(fill="x", padx=24, pady=(12, 20))
        button(foot, "Close", self.close, height=34, width=80).pack(side="right")
        self.none = button(foot, "Untick all", self._untick, height=34, text_color_disabled=MUTED)
        self.none.pack(side="right", padx=(0, 8))
        self.bind("<Escape>", lambda _e: self.close())
        self.protocol("WM_DELETE_WINDOW", self.close)
        self.fill(names)
        self.open()

    def open(self):
        self.geometry(f"+{self.master.winfo_rootx() + 80}+{self.master.winfo_rooty() + 200}")
        self.appear(self.filter, hold=True)

    def close(self):
        """Only hides it, so it opens at once the next time."""
        self.grab_release()
        self.withdraw()
        if self.filter.get():
            self.filter.delete(0, "end")
            self.filter._activate_placeholder()  # customtkinter only does this when the box loses focus
            self._place()
        self.list._parent_canvas.yview_moveto(0)

    def fill(self, names):
        for name in {*names, *self.chosen} - set(self.boxes):
            box = self.boxes[name] = Tick(self.list, name, self._ticked)
            if name in self.chosen:
                box.select()
        for name in sorted(self.boxes, key=str.lower):
            self.boxes[name].lift()  # Tab goes through them in this order
        self._place()

    def _shown(self):
        words = self.filter.get().lower().split()
        return [name for name in sorted(self.boxes, key=str.lower) if all(w in name.lower() for w in words)]

    def _place(self):
        shown = self._shown()
        for name, box in self.boxes.items():
            if name not in shown:
                box.grid_remove()
        for i, name in enumerate(shown):
            self.boxes[name].grid(row=i // self.COLUMNS, column=i % self.COLUMNS, sticky="w", padx=6, pady=8)
        self.all.configure(state="normal" if self.filter.get().strip() and shown else "disabled")
        self.none.configure(state="normal" if self.chosen else "disabled")
        self.list._parent_canvas.yview_moveto(0)

    def _ticked(self):
        self.chosen = [name for name in sorted(self.boxes, key=str.lower) if self.boxes[name].get()]
        self.none.configure(state="normal" if self.chosen else "disabled")
        self.changed(self.chosen)

    def _tick_shown(self):
        for name in self._shown():
            self.boxes[name].select()
        self._ticked()

    def _untick(self):
        for box in self.boxes.values():
            box.deselect()
        self._ticked()
