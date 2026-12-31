"""The list of tags whose files are never downloaded."""

import customtkinter as ctk

from suggest import Suggest
from theme import Popup, Plain, BORDER, FIELD, FONT, LINE, MUTED, STRONG, TEXT, TRACK, TextBox, Tooltip, button


def split_tags(text):
    """"Anime, #furry" -> ["anime", "furry"], the way Civitai writes tags."""
    tags = (" ".join(part.replace("#", " ").lower().split()) for part in str(text).replace("\n", ",").split(","))
    return list(dict.fromkeys(tag for tag in tags if tag))


class HiddenTags(Popup):
    """Adds and removes hidden tags. changed(tags) is called after every change."""

    COLUMNS = 3

    def __init__(self, app, tags, changed, connect):
        super().__init__(app)
        self.tags, self.changed = list(tags), changed
        self.title("Exclude tags")
        self.resizable(False, False)
        self.transient(app)
        self.geometry(f"+{app.winfo_rootx() + 150}+{app.winfo_rooty() + 260}")
        ctk.CTkLabel(self, text="Exclude tags", font=ctk.CTkFont(STRONG, 15), text_color=TEXT).pack(
            anchor="w", padx=24, pady=(20, 0))
        ctk.CTkLabel(self, text="Files with these tags on Civitai are skipped when you download. Separate several with "
                     "commas.\nFiles you already have are not removed.", font=ctk.CTkFont(FONT, 12), text_color=MUTED,
                     justify="left").pack(anchor="w", padx=24, pady=(2, 12))
        row = Plain(self)
        row.pack(fill="x", padx=24)
        self.entry = TextBox(row, height=34, corner_radius=7, border_width=1, border_color=BORDER, fg_color=FIELD,
                                  text_color=TEXT, placeholder_text="Tag to exclude, for example anime",
                                  placeholder_text_color=MUTED, font=ctk.CTkFont(FONT, 13))
        self.entry.pack(side="left", fill="x", expand=True)
        button(row, "Add", self.add, height=34, width=70).pack(side="left", padx=(8, 0))
        self.list = ctk.CTkScrollableFrame(self, fg_color="transparent", height=150, width=500)
        self.list.pack(fill="x", padx=(18, 12), pady=(12, 0))
        for column in range(self.COLUMNS):
            self.list.grid_columnconfigure(column, weight=1, uniform="tags")
        button(self, "Close", self.destroy, height=34, width=80).pack(anchor="e", padx=24, pady=(12, 20))
        Suggest(self.entry, connect, lambda: ("tag",), lambda _kind: None)
        self.entry.bind("<Return>", lambda _e: self.add())
        self.bind("<Escape>", lambda _e: self.destroy())
        self._show()
        self.appear(self.entry, hold=True)

    def add(self):
        new = [tag for tag in split_tags(self.entry.get()) if tag not in self.tags]
        self.entry.delete(0, "end")
        if new:
            self._set(self.tags + new)

    def remove(self, tag):
        self.entry.focus_set()  # its button goes away
        self._set([t for t in self.tags if t != tag])

    def _set(self, tags):
        self.tags = tags
        self._show()
        self.changed(tags)

    def _show(self):
        for child in self.list.winfo_children():
            child.destroy()
        for i, tag in enumerate(self.tags):
            chip = button(self.list, f"{tag if len(tag) < 20 else tag[:18] + '…'}   ✕", lambda t=tag: self.remove(t), fg_color=TRACK,
                          border_width=0, hover_color=LINE)
            if len(tag) >= 20:
                Tooltip([chip], tag)
            chip.grid(row=i // self.COLUMNS, column=i % self.COLUMNS, sticky="ew", padx=4,
                                                         pady=4)
        if not self.tags:
            ctk.CTkLabel(self.list, text="No tags are excluded.", font=ctk.CTkFont(FONT, 13), text_color=MUTED).grid(
                row=0, column=0, columnspan=self.COLUMNS, sticky="w", padx=6, pady=4)
