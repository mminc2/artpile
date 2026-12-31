"""The page with everything downloaded for one creator, model, version or tag."""
import logging
import os
import threading
import webbrowser

import customtkinter as ctk

from engine import History, scan_files
from gallery import COLUMNS, File, Gallery, ViewButtons
from theme import Plain, BORDER, FIELD, FONT, LIST_COLORS, MUTED, PILL, STRONG, TEXT, TRACK, WINDOW, Bar, Busy, Choice, Order, TextBox, Tooltip, button

SHOW = {"All": None, "Images": False, "Videos": True, "Favorites": None}
FIRST = {"Name": ("Lowest number first", "Highest number first"), "Size": ("Smallest first", "Largest first"), "Dimensions": ("Smallest first", "Largest first"),
         "Date modified": ("Oldest first", "Newest first"), "Date posted": ("Oldest first", "Newest first"), "Likes": ("Fewest first", "Most first"),
         "Hearts": ("Fewest first", "Most first"), "File URL": ("A first", "Z first")}


class Browse(Plain):
    """Takes the place of the wall until back() is called, and is filled again for the next one."""

    def __init__(self, parent, bar, app, db_path, on_open, favourites, on_delete, back):
        """bar: the place for the controls, below the tabs. The window shows it and the line above it, self.head."""
        super().__init__(parent, height=80)
        self.grid_propagate(False)
        self.app, self.db_path, self.favourites = app, db_path, favourites
        self.folder, self.page, self.files, self.number, self.job = "", "", [], 0, None
        self.shows = False           # whether something is open in it
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(1, weight=1)
        font = ctk.CTkFont(FONT, 13)
        head = self.head = Plain(bar.master)  # above the controls
        bar.lift()                   # the Tab key comes there after it
        self.back = button(head, "‹  Back", back, height=32)
        self.back.pack(side="left")
        Tooltip([self.back], "Back to My Library. (Esc)")
        button(head, "Open folder", self._open_folder, height=32).pack(side="right")
        button(head, "Open on Civitai", lambda: webbrowser.open(self.page), height=32).pack(side="right", padx=(0, 8))
        self.name = ctk.CTkLabel(head, text="", font=ctk.CTkFont(STRONG, 17), text_color=TEXT)
        self.name.pack(side="left", padx=(14, 0))
        self.name_tip = Tooltip([self.name], "")
        self.count = ctk.CTkLabel(head, text="", font=font, text_color=MUTED)
        self.count.pack(side="left", padx=(12, 0))
        self.looking = Busy(head)
        self.looking.pack(side="left", padx=(16, 0))
        self.gallery = Gallery(self, lambda *result: app.messages.put(("browse_thumbnail", result)), FONT,
                               LIST_COLORS, on_open, db_path, favourites, on_delete)
        self.gallery.grid(row=1, column=0, sticky="nsew", padx=(24, 4))
        self.gallery.on_busy, self.gallery.on_sort = self.looking.say, self._show_order
        self.views = ViewButtons(bar, self.gallery.set_view, WINDOW, PILL, TRACK)
        self.kind = Choice(bar, slides=True, values=list(SHOW), command=lambda _v: self._filter())
        self.kind.set("All")
        self.search = TextBox(bar, width=240, height=32, corner_radius=7, font=font, border_width=1,
                                   border_color=BORDER, fg_color=FIELD, text_color=TEXT, placeholder_text_color=MUTED,
                                   placeholder_text="Search by model or file number")
        self.search.bind("<KeyRelease>", self._soon)
        self.order = Order(bar, [name for name, _size in COLUMNS], self.gallery.sort_by, width=132)
        bar.right = {self.order}
        bar.show(self.search, self.kind, self.order, self.views)

    def _show_order(self):
        if self.gallery.sort:
            self.order.set(self.gallery.sort, self.gallery.reverse, FIRST[self.gallery.sort])

    def open(self, title, folder, creator, page):
        self.number += 1
        number, self.folder, self.page, self.files = self.number, folder, page, []
        self.shows = True
        self.name.configure(text=title if len(title) < 36 else title[:34] + "…")
        self.name_tip.text = title if len(title) >= 36 else ""
        self.count.configure(text="")
        self.kind.set("All")
        self.focus_set()
        if self.search.get():
            self.search.delete(0, "end")
            self.search._activate_placeholder()  # customtkinter only does this when the box loses focus
        self.gallery.order_by("Name", True)  # the newest posts have the highest numbers
        self.gallery.show([], empty="Looking through the folder", loading=True)

        def work():
            files = []
            try:
                known = {}
                try:
                    h = History(self.db_path)
                    try:
                        known = h.under(folder)
                    finally:
                        h.close()
                except Exception as e:  # the files can be shown without it
                    logging.warning("History unavailable: %s", e)
                for image_id, path, size, modified in scan_files(folder):
                    key, url = known.get(image_id) or (f"{image_id}_HD", "")
                    files.append(File(path, url or f"https://civitai.com/images/{image_id}", url or "",
                                      path.lower().endswith((".mp4", ".webm")), size, modified, key=key, creator=creator))
                files.sort(key=lambda f: -int(f.key.split("_")[0]))  # newest posts first
            except Exception as e:
                logging.warning("Can't look through %s: %s", folder, e)
            self.app.messages.put(("browse_files", (number, files)))
        threading.Thread(target=work, daemon=True).start()

    def loaded(self, number, files):
        if number == self.number:  # else: another row was opened meanwhile
            self.files = files
            self._filter()

    def _soon(self, _event):
        if self.job:
            self.after_cancel(self.job)
        self.job = self.after(250, self._filter)

    def _filter(self):
        self.job = None
        words, video = self.search.get().lower().split(), SHOW[self.kind.get()]
        cut = len(self.folder)
        shown = [f for f in self.files if (video is None or f.is_video == video)
                 and (self.kind.get() != "Favorites" or self.favourites.has(f))
                 and (not words or all(w in f.path[cut:].lower() for w in words))]
        self.gallery.show(shown, empty="Nothing matches." if self.files else "There are no images or videos in this folder yet.")
        self._count()

    def _count(self):
        total, shown, picked = len(self.files), len(self.gallery.files), len(self.gallery.selected)
        self.count.configure(text=("" if shown == total else f"{shown:,} of ") + f"{total:,} file{'s' if total != 1 else ''}"
                             + (f", {picked:,} selected" if picked else ""))

    def removed(self, paths):
        """Files were deleted."""
        if self.files:
            self.files = [file for file in self.files if file.path not in paths]
            self.gallery.remove(paths)
            self._count()

    def _open_folder(self):
        if os.path.isdir(self.folder):
            os.startfile(self.folder)

    def hide(self):
        self.number += 1  # a scan that is still running is dropped
        self.files = []
        self.shows = False
        self.gallery.show([], empty="")
