"""Artpile: the window. All downloading happens in engine.py."""
import ctypes
import json
import locale
import logging
import logging.handlers
import os
import queue
import re
import sys
import threading
import time
import tkinter as tk
import tkinter.font as tkfont
import webbrowser
from ctypes import wintypes
from tkinter import filedialog, messagebox
from urllib.parse import unquote

import customtkinter as ctk

import key as own_key
import notify
from engine import LOOK_UP, KINDS as TYPES
from basemodels import USUAL, BaseModels, names_from
from browse import Browse
from dupes import Duplicates
from engine import Config, Downloader, History, civitai_page, count_files, files_in, library, parse_targets, meta_file, read_meta_file, rename_tag_folder, save_resources, target_folder, with_text_file
from favourites import Favourites
from engine import clean_name
from gallery import KEEP, RED, File, Gallery, ViewButtons, size_text
from library import Library, KINDS as library_kinds
from lookup import Filler, Finder
from details import Details, Panel
from suggest import Suggest
from models import VersionOptions, ask_civitai, parse_links
from hidden import HiddenTags, split_tags
from theme import (ON_ACCENT, Several, Bar, Busy, Flow, BAD, FOOT, GOOD, WARN, Plain, smooth_resizing, ACCENT, ACCENT_HOVER, BRIGHT, CHECK, BORDER, FIELD, FONT, INK, LINE, LIST_COLORS,
                   MODE, MUTED, PANEL, PILL, STOP, STOP_HOVER, STRONG, TEXT, TRACK, WINDOW, Choice, Spinner, Tabs, TextBox, Tooltip, arrived, arriving, click_leaves_boxes, chevron, explain, heart, star, button)
from trash import recycle

APP_DIR = os.path.dirname(os.path.abspath(sys.executable if getattr(sys, "frozen", False) else __file__))
DATA_DIR = os.path.join(APP_DIR, "data")
SETTINGS = os.path.join(DATA_DIR, "settings.json")
ICON = os.path.join(os.path.dirname(os.path.abspath(__file__)), "icon.ico")
DB_PATH = os.path.join(DATA_DIR, "tracking_database.sqlite")
LOG_PATH = os.path.join(DATA_DIR, "log.txt")

NAME = "Artpile"
KEY = ("Optional: your own key from civitai.com, so Civitai can see the questions come from your account. You can make one in your "
       "account settings there. It is saved encrypted on this PC and only sent to Civitai.")
MODES = {"Creator": "username", "Model": "model", "Tag": "tag"}
ABOUT = {"Creator": "Everything one person has posted. Separate several with commas.",
         "Model": "Everything made with a model, or only with the versions you choose.",
         "Tag": "Everything from all models that have a tag, such as anime. This can be a very large download."}
HINTS = {"Creator": "Use profile name, for example Lykon. Separate several with commas.",
         "Model": "Paste the link of a model, for example civitai.com/models/4384",
         "Tag": "Use a tag, for example anime. Separate several with commas."}
KINDS = {"Images + Videos": "both", "Images": "image", "Videos": "video"}
QUALITY = {"Original": "HD", "Standard": "SD"}
ORDERS = {"Newest": "Newest", "Most liked": "Most Reactions"}
PERIODS = {"Any time": "", "Past day": "Day", "Past week": "Week", "Past month": "Month", "Past year": "Year"}
RATINGS = {"PG": (1, "Safe for work."), "PG-13": (2, "Revealing clothing, sexualized poses, violence."),
           "R": (4, "Adult themes, partial nudity, graphic violence."), "X": (8, "Graphic nudity."),
           "XXX": (16, "Explicit sexual acts, disturbing content.")}  # as Civitai describes them
AT_ONCE = "How many files download at the same time. Lower this if many files fail."
START = "Starts the download. Files you already have are skipped."
WIDTH, HEIGHT = 1000, 640           # the least the window needs
WIDE, SMALL = 348, 300              # the panel with a file, and in a window that isn't wide
COUNTED = {"Downloaded": "Files saved in this run.", "Failed": "Files that couldn't be downloaded in this run. You can try them again afterwards.",
           "Skipped": "Files passed over in this run, because you already have them or your choices leave them out."}
LOW_SPACE, NO_SPACE = 5e9, 1e9      # warn before starting, and stop while downloading


class FileList(ctk.CTkFrame):
    """A progress bar for each file being downloaded right now."""

    ROW = 28
    STATES = {"done": ("Done", GOOD), "retry": ("Trying again", WARN), "failed": ("Failed", BAD), "stopped": ("Stopped", MUTED)}

    def __init__(self, parent):
        super().__init__(parent, fg_color=WINDOW, corner_radius=6, height=80)
        self.grid_propagate(False)  # or showing the scrollbar would resize the panel, and so on
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(0, weight=1)
        self.canvas = tk.Canvas(self, highlightthickness=0, borderwidth=0, height=80)
        self.canvas.grid(row=0, column=0, sticky="nsew", padx=6, pady=6)
        self.scroll = ctk.CTkScrollbar(self, height=40, command=self.canvas.yview)
        self.canvas.configure(yscrollcommand=self._moved)
        self.canvas.bind("<Configure>", lambda _e: self._redraw())
        self.canvas.bind("<MouseWheel>", self._wheel)
        self.transfers = []
        self.overflow = False
        self.position = None

    def show(self, transfers):
        self.transfers = [t for t in transfers if t.state]
        self._redraw()

    def _moved(self, first, last):
        # CTkScrollbar.set() forces a redraw, which calls this again: only pass on real changes
        if self.overflow and (first, last) != self.position:
            self.position = (first, last)
            self.scroll.set(first, last)

    def _wheel(self, event):
        if self.overflow:
            self.canvas.yview_scroll(-1 if event.delta > 0 else 1, "units")

    def _redraw(self):
        c = self.canvas
        dark = ctk.get_appearance_mode() == "Dark"
        scale = ctk.ScalingTracker.get_window_scaling(self)
        px = lambda n: int(n * scale)
        font = tkfont.Font(family=FONT, size=-px(12))
        text, muted = TEXT[dark], MUTED[dark]
        c.configure(bg=WINDOW[dark], yscrollincrement=px(self.ROW))
        c.delete("all")
        width, row = c.winfo_width(), px(self.ROW)
        if not self.transfers:
            c.create_text(px(4), row // 2, text="Files show here while they download.", anchor="w", font=font, fill=muted)
        left, right = px(130), width - px(230)
        for i, t in enumerate(self.transfers):
            y = i * row + row // 2
            c.create_text(px(4), y, text=t.name, anchor="w", font=font, fill=text)
            share = 1.0 if t.state == "done" else min(1.0, t.done / t.total) if t.total else 0.0
            def bar(end, colour):
                c.create_line(left, y, max(left + 1, end), y, fill=colour, width=px(6), capstyle="round")
            bar(right, TRACK[dark])
            if share:
                bar(left + (right - left) * share, self.STATES["done"][1][dark] if t.state == "done" else BRIGHT[dark])
            if t.state == "active":
                rate = t.done / max(0.1, time.monotonic() - t.started)
                size = f"{size_text(t.done)} of {size_text(t.total)}" if t.total else size_text(t.done)
                c.create_text(right + px(48), y, text=f"{share:.0%}" if t.total else "", anchor="e", font=font, fill=text)
                c.create_text(width - px(4), y, text=f"{size}, {size_text(rate)}/s" if t.done else "Connecting",
                              anchor="e", font=font, fill=muted)
            else:
                label, colour = self.STATES[t.state]
                c.create_text(width - px(4), y, anchor="e", font=font, fill=colour[dark],
                              text=f"{label}, {size_text(t.done)}" if t.state == "done" else label)
        height = max(1, len(self.transfers)) * row
        c.configure(scrollregion=(0, 0, width, height))
        overflow = height > c.winfo_height()
        if overflow != self.overflow:
            self.overflow = overflow
            if overflow:
                self.position = None
                self.scroll.grid(row=0, column=1, sticky="ns", pady=4)
                self._moved(*c.yview())
            else:
                self.scroll.grid_remove()
                c.yview_moveto(0)


class Few:
    """The pictures of one card on the wall, for the views of a file, which go through a list."""
    open_file, show_in_folder = staticmethod(Gallery.open_file), staticmethod(Gallery.show_in_folder)

    def __init__(self, files, loader):
        self.files, self.loader = list(files), loader
        loader._connect()

    def _place(self, file):
        return next((i for i, f in enumerate(self.files) if f.path == file.path), None)

    def neighbour(self, file, step):
        place = self._place(file)
        if place is None:
            return None, 0, len(self.files)
        return self.files[place + step] if 0 <= place + step < len(self.files) else None, place + 1, len(self.files)

    def beyond(self, file, step):
        place = self._place(file)
        return [] if place is None else self.files[place + 1:] if step > 0 else self.files[:place][::-1]

    def remove(self, paths):
        self.files = [f for f in self.files if f.path not in paths]


class Problem(ValueError):
    """Something that has to be corrected in a box before a download can start."""

    def __init__(self, text, box):
        super().__init__(text)
        self.box = box


class App(ctk.CTk):
    def __init__(self):
        ctk.set_appearance_mode(MODE)
        super().__init__(fg_color=WINDOW)
        self.title(NAME)
        self.minsize(WIDTH, HEIGHT)
        if os.path.exists(ICON):
            self.iconbitmap(ICON)
        self.messages = queue.Queue()
        self.downloader = None
        self.moving_files = False
        self.started = 0.0
        self.last_bytes = (0.0, 0)
        self.run_kind = ""           # normal, new or retry
        self.space_checked = 0.0
        self.low_space = False
        self.toast = None
        self.details = None
        self.search_job = None
        self.search_id = 0
        self.scan_id = 0
        self.recent = []             # files saved while a search is running
        self.settings = self._load_settings()
        self.normal = None           # size and place while it isn't maximized
        self.wrong = None            # (box, its text) of the message about something that has to be corrected
        self._place(1480, 920)
        self.favourites = Favourites(DB_PATH)
        self.favourites_old = True   # the Favorites tab has to be read again
        self.favourites_id = 0
        self.deleting = 0            # files on their way to the Recycle Bin
        self.base_models, self.base_names, self.base_window = [], list(USUAL), None
        self.copies = None           # the page with duplicates, while it is open
        self.texts = {}              # Creator, Model or Tag -> what was in the box, while another one is chosen
        self.current_mode = "Creator"
        self.panel_job = None
        self.connect = lambda: self.gallery.loader.connection()
        self.models = {}             # link -> what Civitai says is behind it, None if nothing
        self.picks = {}              # link -> "all" or the chosen versions
        self.looking, self.links_job, self.start_after, self.choosing = set(), None, False, False
        self._build()
        smooth_resizing(self)
        self._apply_settings()
        self.favourites.watchers.append(self._favourites_changed)
        self._search()
        self._scan_library()
        self._shortcuts()
        for event in ("<FocusOut>", "<Return>"):
            self.folder.bind(event, lambda _e: self._scan_library(), add="+")
        threading.Thread(target=self._fill_info, daemon=True).start()
        self.filler = Filler(DB_PATH, Finder(self.gallery.loader.connection, lambda: Details.closing,
                                             lambda: self.downloader is not None or self.moving_files, (2, 10, 30)),
                             lambda *news: self.messages.put(("filling", news)))
        self.filler.start()
        self.protocol("WM_DELETE_WINDOW", self._close)
        self.after(150, self._tick)

    def _place(self, width, height):
        """Opens where it was closed, or else in the middle of the screen, never partly behind the taskbar."""
        self.bind("<Configure>", self._remember_place, add="+")
        if self._place_again(self.settings.get("window")):
            return
        area = wintypes.RECT()
        ctypes.windll.user32.SystemParametersInfoW(48, 0, ctypes.byref(area), 0)  # screen without the taskbar
        scale = ctk.ScalingTracker.get_window_scaling(self)
        room_x, room_y = area.right - area.left - 16, area.bottom - area.top - 40  # borders and title bar
        width, height = min(width, int(room_x / scale)), min(height, int(room_y / scale))
        x = area.left + max(0, (room_x - int(width * scale)) // 2)
        y = area.top + max(0, (room_y - int(height * scale)) // 2)
        self.geometry(f"{width}x{height}+{x}+{y}")

    def _place_again(self, saved):
        try:
            width, height, x, y = (int(n) for n in saved["place"])
        except (TypeError, KeyError, ValueError):
            return False
        user = ctypes.WinDLL("user32")
        user.MonitorFromPoint.argtypes, user.MonitorFromPoint.restype = [wintypes.POINT, wintypes.DWORD], wintypes.HMONITOR
        user.GetMonitorInfoW.argtypes = [wintypes.HMONITOR, ctypes.c_void_p]
        scale = ctk.ScalingTracker.get_window_scaling(self)
        screen = user.MonitorFromPoint(wintypes.POINT(x + int(width * scale) // 2, y + 20), 0)  # the title bar has to be in reach
        if not screen:
            return False  # that screen is gone
        info = (wintypes.DWORD * 10)(40)  # size, the screen, the screen without the taskbar, flags
        user.GetMonitorInfoW(screen, info)
        left, top, right, bottom = (ctypes.c_long(n).value for n in info[5:9])
        width = max(WIDTH, min(width, int((right - left - 16) / scale)))
        height = max(HEIGHT, min(height, int((bottom - top - 40) / scale)))
        x = max(left - 8, min(x, right - int(width * scale) - 8))
        y = max(top, min(y, bottom - int(height * scale) - 40))
        self.geometry(f"{width}x{height}+{x}+{y}")
        if saved.get("maximized"):
            self.after(50, lambda: self.state("zoomed"))
        return True

    def _remember_place(self, event):
        if event.widget is self and self.state() == "normal":
            self.normal = [int(n) for n in re.findall(r"-?\d+", self.geometry().replace("+-", "+ -"))]

    # ------------------------------------------------------------ layout
    def _build(self):
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(3, weight=1)
        click_leaves_boxes(self)
        self.problems = {}           # box -> where to say what is wrong with it
        self._build_top()
        self._build_options()
        self._build_pages()
        self._build_foot()
        self.bind("<Configure>", self._fit, add="+")
        self._show_tab("My Library")

    def _font(self, size=13):
        return ctk.CTkFont(FONT, size)

    def _problem(self, box, parent, **where):
        say = self.problems[box] = ctk.CTkLabel(parent, text="", font=self._font(), text_color=BAD, height=20, anchor="w", justify="left", wraplength=700)
        say.grid(**where)
        say.grid_remove()

    def _build_top(self):
        """What to download, and which files of it."""
        f = self._font
        self.head = Plain(self, fg_color=FOOT)  # the same color as the bar at the bottom
        self.head.grid(row=0, column=0, columnspan=2, sticky="ew")
        self.head.grid_columnconfigure(0, weight=1)
        self.head.grid_rowconfigure(3, minsize=round(14 * ctk.ScalingTracker.get_window_scaling(self)))
        top = Plain(self.head)
        top.grid(row=0, column=0, sticky="ew", padx=24, pady=(16, 0))
        top.grid_columnconfigure(0, weight=1)
        self.entry = TextBox(top, height=48, corner_radius=9, font=f(16), border_width=1, border_color=BORDER, fg_color=PANEL, text_color=TEXT,
                             placeholder_text=HINTS["Creator"], placeholder_text_color=MUTED)
        self.entry.grid(row=0, column=0, sticky="ew")
        self.mode = Choice(top, slides=True, values=list(MODES), command=self._press_mode, height=40, corner_radius=7, font=ctk.CTkFont(STRONG, 15),
                           bg_color=PANEL, fg_color=TRACK, unselected_color=TRACK, unselected_hover_color=PILL, selected_color=ACCENT, selected_hover_color=ACCENT, lit=ON_ACCENT)
        self.mode.set("Creator")
        self.mode.grid(row=0, column=0, sticky="w", padx=(4, 0))
        explain(self.mode, ABOUT)
        tk.Misc.bind(self.mode, "<Configure>", lambda e: self.entry._entry.grid_configure(padx=(e.width + round(18 * ctk.ScalingTracker.get_window_scaling(self)), 14)), add="+")
        Suggest(self.entry, self.connect, self._suggested, lambda _kind: self._typed())
        self.entry.bind("<<Paste>>", self._paste)
        self.entry.bind("<Return>", lambda _e: None if self.downloader or self.moving_files else self._start_or_stop())
        self.entry.bind("<KeyRelease>", self._typed, add="+")
        for paste in ("<<Paste>>", "<<Cut>>"):
            self.entry.bind(paste, lambda _e: self.after(1, self._typed), add="+")
        self.button = ctk.CTkButton(top, text="Start", width=124, height=48, corner_radius=9, font=ctk.CTkFont(STRONG, 15), fg_color=ACCENT,
                                    hover_color=ACCENT_HOVER, text_color=ON_ACCENT, text_color_disabled="#5c4d12", command=self._start_or_stop)
        self.button.grid(row=0, column=1, padx=(14, 0))
        self.start_tip = Tooltip([self.button], START)
        self._problem(self.entry, top, row=1, column=0, columnspan=2, sticky="ew", pady=(4, 0))
        self.picks_line = line = Plain(top)  # what was chosen from the model behind the link
        line.grid(row=2, column=0, columnspan=2, pady=(6, 0), sticky="ew")
        self.picks_button = button(line, "Choose versions", lambda: self._check_links("again"), height=28)
        self.picks_wait = Spinner(line)
        self.picks_text = ctk.CTkLabel(line, text="", font=f(), text_color=TEXT, anchor="w")
        self.picks_text.pack(side="left")
        self.picks_tip = Tooltip([self.picks_text], "")
        line.grid_remove()

        flow = self.filters = Flow(top, gap=18)
        flow.grid(row=3, column=0, columnspan=2, sticky="ew", pady=(12, 0))

        def group(title):
            """Controls with a small title above them."""
            box = Plain(flow)
            ctk.CTkLabel(box, text=title, font=ctk.CTkFont(STRONG, 13), text_color=MUTED, height=18).pack(anchor="w", pady=(0, 4))
            line = Plain(box)
            line.pack(anchor="w")
            return box, line
        content, row = group("Content")
        self.kind = Choice(row, slides=True, values=list(KINDS))
        self.kind.pack()
        quality, row = group("Quality")
        self.quality = Choice(row, slides=True, values=list(QUALITY))
        explain(self.quality, {"Original": "The files as they were uploaded. Best quality, but larger and slower to download.",
                               "Standard": "Smaller copies, up to 1024 pixels wide. Quicker to download and takes less space."})
        self.quality.pack()
        chosen, row = group("Filter by")
        self.rating = Several(row, RATINGS)
        explain(self.rating, {name: f"{about}\n\nClick a rating to switch it on or off. Drag across a few for a range, such as PG to R. "
                              "Double-click one for only that one, and again for all." for name, (_level, about) in RATINGS.items()})
        # Filters start fresh every time, so a forgotten one never hides files
        self.period = ctk.CTkOptionMenu(row, width=112, values=list(PERIODS), height=32, corner_radius=7, fg_color=PANEL, button_color=PANEL,
                                        button_hover_color=TRACK, text_color=TEXT, font=f(), dropdown_font=f(), dropdown_fg_color=PANEL,
                                        dropdown_text_color=TEXT, dropdown_hover_color=TRACK)
        Tooltip([self.period], "Only files posted on Civitai within this time. Starts fresh each time the program opens, like the rating and base models.")
        self.hidden_tags = []
        self.hidden_button = button(row, "Exclude tags", self._edit_hidden, height=32)
        Tooltip([self.hidden_button], "Skips files that have any of the tags you choose, such as anime. The number shows how many "
                "tags you have excluded.")
        self.base_button = button(row, "Base models", self._choose_base, height=32)
        Tooltip([self.base_button], "Only files made with the base models you tick, such as Flux or Pony. With nothing ticked, all are "
                "downloaded.")
        for i, part in enumerate((self.rating, self.period, self.hidden_button, self.base_button)):
            part.pack(side="left", padx=(10 if i else 0, 0))
        self.more_button = button(flow, "More options", lambda: self._show_more(not self.more_open), height=32, image=chevron(False), compound="right")
        Tooltip([self.more_button], "Where files are saved, how many, in which order, and more.")
        flow.show(content, quality, chosen, self.more_button)

    def _build_options(self):
        """What most downloads don't need, closed at first."""
        f = self._font
        field = dict(height=32, font=f(), border_width=1, border_color=BORDER, fg_color=FIELD, text_color=TEXT, corner_radius=7)
        self.more = more = ctk.CTkFrame(self.head, fg_color=PANEL, corner_radius=10)
        more.grid(row=1, column=0, sticky="ew", padx=24, pady=(12, 0))
        more.grid_columnconfigure(1, weight=1)
        name = ctk.CTkLabel(more, text="Save to", font=f(), text_color=TEXT)
        name.grid(row=0, column=0, padx=(16, 14), pady=(12, 4))
        Tooltip([name], "The folder your downloads go to. Each creator, model, version and tag gets its own folder inside it. "
                        "My Library shows what is in this folder.")
        self.folder = ctk.CTkEntry(more, **field)
        self.folder.grid(row=0, column=1, sticky="ew", pady=(12, 4))
        self.browse = button(more, "Browse", self._browse, height=32)
        self.browse.grid(row=0, column=2, padx=(8, 0), pady=(12, 4))
        Tooltip([self.browse], "Choose another folder to save to.")
        show = button(more, "Open", self._open_folder, height=32)
        show.grid(row=0, column=3, padx=(8, 16), pady=(12, 4))
        Tooltip([show], "Opens this folder in Windows Explorer.")
        self._problem(self.folder, more, row=1, column=1, columnspan=3, sticky="ew")

        self.numbers_row = row = Flow(more, gap=22)
        row.grid(row=2, column=0, columnspan=4, sticky="ew", padx=16, pady=(6, 4))
        part = self.limit_part = Plain(row)
        self.limit_text = ctk.CTkLabel(part, text="", font=f(), text_color=TEXT)
        self.limit_text.pack(side="left", padx=(0, 10))
        self.limit = ctk.CTkEntry(part, width=64, **field)
        self.limit.pack(side="left")
        self._word_or_number(self.limit, "All")
        self.limit_tip = Tooltip([self.limit_text, self.limit], "Set a limit on how many files to download, or type All to download everything.")
        part = self.speed_part = Plain(row)
        name = ctk.CTkLabel(part, text="Downloads at once", font=f(), text_color=TEXT)
        name.pack(side="left", padx=(0, 10))
        self.speed = ctk.CTkSlider(part, from_=1, to=30, number_of_steps=29, width=140, height=16, fg_color=TRACK,
                                   progress_color=INK, button_color=INK, button_hover_color=TEXT, command=self._speed_changed)
        self.speed.pack(side="left", pady=8)
        self.speed_text = ctk.CTkLabel(part, text="", font=f(), text_color=MUTED, width=20, anchor="w")
        self.speed_text.pack(side="left", padx=(10, 0))
        Tooltip([name, self.speed, self.speed_text], AT_ONCE)
        self.order = Choice(row, slides=True, values=list(ORDERS), fg_color=WINDOW, unselected_color=WINDOW)
        self.order.set("Newest")
        self.order_tips = [Tooltip([b], "") for b in self.order._buttons_dict.values()]
        part = self.likes_part = Plain(row)
        likes = ctk.CTkLabel(part, text="Min likes", font=f(), text_color=TEXT)
        likes.pack(side="left", padx=(0, 10))
        self.likes = ctk.CTkEntry(part, width=64, **field)
        self.likes.pack(side="left")
        self._word_or_number(self.likes, "Any")
        Tooltip([likes, self.likes], "Only downloads files with at least this many likes on Civitai, or type Any. Does not apply to Get new, "
                "because new posts have few likes yet.")
        part = self.key_part = Plain(row)
        name = ctk.CTkLabel(part, text="Civitai API key", font=f(), text_color=TEXT)
        name.pack(side="left", padx=(0, 10))
        self.key = ctk.CTkEntry(part, width=130, show="•", **field)
        self.key.pack(side="left")
        self.key.bind("<FocusOut>", lambda _e: self._key_changed())
        self.key.bind("<Return>", lambda _e: self._key_changed())
        Tooltip([name, self.key], KEY)
        for box, line in ((self.limit, 3), (self.likes, 4), (self.key, 6)):
            self._problem(box, more, row=line, column=0, columnspan=4, padx=16, pady=(0, 10 if box is self.key else 0), sticky="ew")

        self.checks_row = row = Flow(more, gap=22)
        row.grid(row=5, column=0, columnspan=4, sticky="ew", padx=16, pady=(8, 14))
        box = dict(font=f(), **CHECK)
        self.metadata = ctk.CTkCheckBox(row, text="Include metadata", **box)
        Tooltip([self.metadata], "Also saves a text file with the prompt, settings and tags next to each file.")
        self.sort = ctk.CTkCheckBox(row, text="Sort into folders by model name", **box)
        Tooltip([self.sort], "Puts files in a folder for the model each one was made with.")
        self.redownload = ctk.CTkCheckBox(row, text="Overwrite existing files", **box)
        Tooltip([self.redownload], "Downloads files again even if you already have them, also the ones you deleted. Normally those are skipped. "
                "This is off again the next time the program opens.")
        self.prompt_check = ctk.CTkCheckBox(row, text="Tag must be in the prompt", **box)
        Tooltip([self.prompt_check], "Only files whose prompt contains the tag. Without this you get everything made with models "
                "that have the tag.")

    def _build_pages(self):
        """My Library, Downloads and Favorites, with the chosen file beside them."""
        f = self._font
        field = dict(height=32, font=f(), border_width=1, border_color=BORDER, fg_color=FIELD, text_color=TEXT, corner_radius=7, placeholder_text_color=MUTED)
        self.notice = ctk.CTkLabel(self.head, text="", font=f(), text_color=WARN, height=20, anchor="w")
        self.notice.grid(row=2, column=0, sticky="ew", padx=24, pady=(8, 0))
        self.notice.grid_remove()
        self.run = run = Plain(self)
        run.grid(row=3, column=0, sticky="nsew")
        run.grid_columnconfigure(0, weight=1)
        run.grid_rowconfigure(2, weight=1)
        tk.Frame(run, height=1, bg=LINE[ctk.get_appearance_mode() == "Dark"]).grid(row=0, column=0, sticky="ew")
        tabs = self.tabs = Plain(run, height=42)
        tabs.grid(row=1, column=0, sticky="ew", padx=24, pady=12)
        self.tab = Tabs(tabs, ["Downloads", "My Library", "Favorites"], self._press_tab,
                        {"Downloads": (arrived(ACCENT),) * 2, "My Library": (star("#ffc83d"),) * 2, "Favorites": (heart(RED),) * 2})
        self.tab.grid(row=0, column=0, sticky="w")
        self.coming, self.last_coming = arriving(ACCENT), 0  # the moving icon, and when a file was last on its way
        tabs.grid_columnconfigure(0, weight=1)
        for name, about in {"Downloads": "The newest files you have downloaded, also from earlier times.",
                            "My Library": "Every creator, model, version and tag you have downloaded from. Check them for new posts here.",
                            "Favorites": "The files you gave a heart."}.items():
            Tooltip([self.tab.items[name]], f"{about} (Ctrl+{list(self.tab.items).index(name) + 1})")
        self.tools = {name: Bar(tabs) for name in (*self.tab.items, "Files")}
        finds = "Finds files by creator, model, file number or words from the prompt. (Ctrl+F)"

        def page():
            box = Plain(run, height=80)
            box.grid(row=2, column=0, sticky="nsew")
            box.grid_propagate(False)
            box.grid_columnconfigure(0, weight=1)
            box.grid_rowconfigure(1, weight=1)
            line = Plain(box)
            line.grid(row=0, column=0, sticky="w", padx=24, pady=(0, 6))
            said = ctk.CTkLabel(line, text="", font=f(), text_color=MUTED, height=20)
            said.pack(side="left", padx=(0, 16))
            box.looking = Busy(line)
            box.looking.pack(side="left")
            return box, said

        def gallery(box, message):
            made = Gallery(box, lambda *result: self.messages.put((message, result)), FONT, LIST_COLORS, self._show_details, DB_PATH, self.favourites,
                           self._delete_picked)
            made.grid(row=1, column=0, sticky="nsew", padx=(24, 4))
            made.on_busy = box.looking.say
            return made
        self.finished, self.picked = page()
        self.gallery = gallery(self.finished, "thumbnail")
        self.gallery.on_select = lambda _n: self._count_completed()
        tools = self.tools["Downloads"]
        self.views = ViewButtons(tools, lambda *view: self.gallery.set_view(*view), WINDOW, PILL, TRACK)
        clear = button(tools, "Clear list", self._clear_list, height=32)
        Tooltip([clear], "Only empties this list. No files are deleted, and they stay in My Library.")
        self.search = TextBox(tools, width=240, placeholder_text="Search this list", **field)
        Tooltip([self.search], finds.replace("files", "files in this list", 1))
        self.search.bind("<KeyRelease>", self._search_soon)
        tools.show(self.search, clear, self.views)
        self.hearts, self.heart_count = page()
        self.heart_list = gallery(self.hearts, "heart_thumbnail")
        self.heart_list.on_select = lambda _n: self._count_favourites()
        tools = self.tools["Favorites"]
        self.heart_views = ViewButtons(tools, lambda *view: self.heart_list.set_view(*view), WINDOW, PILL, TRACK)
        self.heart_search = TextBox(tools, width=240, placeholder_text="Search favorites", **field)
        Tooltip([self.heart_search], finds)
        self.heart_search.bind("<KeyRelease>", self._favourites_soon)
        tools.show(self.heart_search, self.heart_views)
        self.heart_job, self.heart_typed = None, False
        self.library = Library(run, self.tools["My Library"], DATA_DIR, DB_PATH, self._get_new, self._look_up_names, self._browse_files, self._delete_files,
                               self._find_duplicates, lambda *cover: self.messages.put(("cover", cover)), self._show_from_wall,
                               lambda mode, name: webbrowser.open(civitai_page(mode, name)), lambda: self.folder.get().strip())
        self.library.grid(row=2, column=0, sticky="nsew")
        self.browser = Browse(run, self.tools["Files"], self, DB_PATH, self._show_details, self.favourites, self._delete_picked, self._leave_browser)
        self.browser.grid(row=2, column=0, sticky="nsew")
        for made in (self.gallery, self.heart_list, self.browser.gallery):
            self._follow(made)

        self.panel_box = box = ctk.CTkFrame(self, fg_color=PANEL, corner_radius=0, width=WIDE)
        box.grid(row=3, column=1, rowspan=3, sticky="nsew")  # down to the bottom, beside the bar
        box.grid_propagate(False)
        box.grid_columnconfigure(0, weight=1)
        box.grid_rowconfigure(0, weight=1)
        self.panel = Panel(self, self._show_panel, self._save_settings, self._keep, self.favourites, self._delete_picked, self._larger, self._open_creator, box)
        self.panel.grid(row=0, column=0, sticky="nsew")

    def _follow(self, made):
        """One selected file of a list shows in the panel."""
        said = made.on_select

        def selected(n):
            said(n)
            if n == 1:
                if self.panel_job:
                    self.after_cancel(self.panel_job)
                self.panel_job = self.after(60, self._show_selected, made)
        made.on_select = selected

    def _show_selected(self, made):
        self.panel_job = None
        files = made.picked()
        if len(files) == 1 and (self.panel.file is None or self.panel.file.path != files[0].path or self.panel.gallery is not made):
            self._show_panel(files[0], made)

    def _build_foot(self):
        """What is happening, and more about it on request."""
        f = self._font
        self.activity = box = Plain(self, fg_color=FOOT, height=230)
        box.grid(row=4, column=0, sticky="ew")
        box.grid_propagate(False)
        box.grid_columnconfigure((0, 1), weight=1, uniform="activity")
        box.grid_rowconfigure(1, weight=1)
        head = Plain(box, height=32)
        head.grid(row=0, column=0, columnspan=2, sticky="ew", padx=24, pady=(12, 8))
        self.run_text = ctk.CTkLabel(head, text="", font=f(), text_color=MUTED)
        self.run_text.pack(side="left")
        look = dict(height=30, fg_color="transparent")
        self.forget = button(head, "Clear", self._forget_failed, **look)
        self.retry = button(head, "", self._retry, **look)
        Tooltip([self.retry], "Tries to download these files again.")
        Tooltip([self.forget], "Forgets the failed files, so they are no longer offered here. A later download can still pick them up.")
        self.files = FileList(box)
        self.files.grid(row=1, column=0, sticky="nsew", padx=(24, 8), pady=(0, 12))
        self.log = ctk.CTkTextbox(box, font=f(12), fg_color=WINDOW, corner_radius=6, text_color=TEXT, wrap="word", state="disabled", height=60)
        self.log.grid(row=1, column=1, sticky="nsew", padx=(8, 24), pady=(0, 12))
        dark = ctk.get_appearance_mode() == "Dark"
        for level, color in (("warn", WARN), ("error", BAD), ("good", GOOD)):
            self.log.tag_config(level, foreground=color[dark])
        box.grid_remove()
        self.foot = foot = Plain(self, fg_color=FOOT, height=50)
        foot.grid(row=5, column=0, sticky="ew")
        foot.grid_propagate(False)
        foot.grid_columnconfigure(1, weight=1)
        foot.grid_rowconfigure((0, 1), weight=1)
        foot.bind("<Configure>", lambda _e: self._fit_foot())
        note = Plain(foot)
        note.grid(row=0, column=0, padx=(24, 0), sticky="w")
        self.spinner = Spinner(note)
        self.status = ctk.CTkLabel(note, text="Ready.", font=ctk.CTkFont(STRONG, 14), text_color=TEXT)
        self.status.pack(side="left")
        self.track = tk.Canvas(foot, highlightthickness=0, borderwidth=0, height=10, bg=FOOT[dark])
        self.track.grid(row=0, column=1, sticky="ew", padx=20)
        self.track.bind("<Configure>", lambda _e: self._draw_track())
        self.share = None            # how far the download is, None when there is none, "" when that isn't known
        right = self.foot_right = Plain(foot)
        self.foot_lines = 0
        self.numbers = {}
        for name in ("Downloaded", "Skipped", "Failed"):
            self.numbers[name] = ctk.CTkLabel(right, text="", font=f(14), text_color=TEXT if name == "Downloaded" else MUTED, width=0)
            Tooltip([self.numbers[name]], COUNTED[name])
        self.rate = ctk.CTkLabel(right, text="", font=f(14), text_color=MUTED, width=74, anchor="e")
        self.history_text = ctk.CTkLabel(right, text="", font=f(), text_color=MUTED)
        self.history_text.pack(side="left")
        Tooltip([self.history_text], "How many downloads the program remembers. Those are skipped the next time.")
        self.activity_button = button(right, "Activity", lambda: self._show_activity(not self.activity.winfo_manager()), height=30, fg_color="transparent",
                                      image=chevron(True), compound="right")
        self.activity_button.pack(side="left", padx=(16, 0))
        Tooltip([self.activity_button], "The progress of each file, messages such as why a file failed, and files to try again.")
        self._fit_foot()

    def _fit_foot(self):
        """In a small window the numbers of a run go below its name and progress."""
        width = self.foot.winfo_width() / ctk.ScalingTracker.get_window_scaling(self)
        lines = 2 if 1 < width < 960 and self.numbers["Downloaded"].cget("text") else 1
        if lines != self.foot_lines:
            self.foot_lines = lines
            self.foot.configure(height=50 if lines == 1 else 84)
            self.foot.grid_rowconfigure(1, weight=lines - 1)
            if lines == 1:
                self.foot_right.grid(row=0, column=2, columnspan=1, padx=(0, 24), sticky="")
            else:
                self.foot_right.grid(row=1, column=0, columnspan=3, padx=24, sticky="e")

    def _show_activity(self, on):
        (self.activity.grid if on else self.activity.grid_remove)()
        self.activity_button.configure(image=chevron(not on))

    def _draw_track(self):
        """The line at the bottom that fills while downloading."""
        c, dark = self.track, ctk.get_appearance_mode() == "Dark"
        c.delete("all")
        if self.share is None:
            return
        width, high = c.winfo_width(), max(4, round(6 * ctk.ScalingTracker.get_window_scaling(self)))

        def line(end, color):
            c.create_line(high / 2, 5, max(high / 2 + 1, end - high / 2), 5, fill=color, width=high, capstyle="round")
        line(width, TRACK[dark])
        if self.share:
            line(width * self.share, BRIGHT[dark])

    def _fit(self, event):
        """The panel is smaller in a window that isn't wide."""
        if event.widget is self:
            wide = WIDE if self.winfo_width() / ctk.ScalingTracker.get_window_scaling(self) >= 1180 else SMALL
            if self.panel_box._desired_width != wide:
                self.panel_box.configure(width=wide)

    @staticmethod
    def _word_or_number(entry, word):
        """A box that says All until a number is typed."""
        entry.insert(0, word)
        entry.bind("<FocusIn>", lambda _e: entry.after_idle(entry.select_range, 0, "end"))
        entry.bind("<FocusOut>", lambda _e: entry.get().strip() or entry.insert(0, word))

    @staticmethod
    def _number(entry, word, name):
        text = entry.get().strip()
        if text.lower() in ("", word.lower()):
            return 0
        if not (text.isascii() and text.isdigit() and int(text) > 0):
            raise Problem(f"{name} must be a whole number, or {word}.", entry)
        return int(text)

    def _key_changed(self):
        text = self.key.get().strip()
        if own_key.clean(text) != text:
            self._complain(Problem("This doesn't look like a Civitai API key, so it isn't used. A key has only letters and numbers.", self.key), False)
        elif text != own_key.now:
            own_key.now = text
            self._save_settings()

    # ------------------------------------------------------------ settings
    def _load_settings(self):
        try:
            with open(SETTINGS, encoding="utf-8") as fh:
                data = json.load(fh)
            return data if isinstance(data, dict) else {}
        except (OSError, ValueError):
            return {}

    def _apply_settings(self):
        s = self.settings
        texts = s.get("texts") if isinstance(s.get("texts"), dict) else {}  # one for each kind
        old = s.get("mode") if s.get("mode") in MODES else "Creator"
        self.texts = {kind: self._one_line(str(text)) for kind, text in texts.items() if kind in MODES}
        if s.get("text"):  # the first V2 had one text for all
            old = s["name_kind"] if s.get("name_kind") in MODES else old
            self.texts[old] = self._one_line(str(s["text"]))
        # Folders inside the program's own folder are stored relative, so it can be moved
        self.folder.insert(0, os.path.normpath(os.path.join(APP_DIR, str(s.get("folder") or "image_downloads"))))
        quality = s.get("quality")
        if quality in ("Standard Quality", "Smaller copies"):  # names used by earlier versions
            quality = "Standard"
        self.quality.set(quality if quality in QUALITY else "Original")
        self.kind.set(s.get("kind") if s.get("kind") in KINDS else "Images + Videos")
        try:
            speed = min(30, max(1, int(s.get("speed", 5))))
        except (TypeError, ValueError):
            speed = 5
        self.speed.set(speed)
        self._speed_changed(speed)
        own_key.now = own_key.unlock(s.get("key"))
        self.key.insert(0, own_key.now)
        hidden = s.get("hidden_tags")
        self._show_hidden(split_tags(",".join(map(str, hidden))) if isinstance(hidden, list) else [])
        Details.muted, Details.autoplay = bool(s.get("muted")), bool(s.get("autoplay"))
        for name, default in (("sort", True), ("metadata", True), ("prompt_check", True)):
            if s.get(name, default):
                getattr(self, name).select()
        self.more_open = False
        self._choose_mode(old, keep=False)
        self._detect()
        self._show_more(bool(s.get("more")))
        self._check_links()
        self.heart_views.restore(s.get("favorites_view"))
        self.browser.views.restore(s.get("library_view"))
        self.library.restore(s.get("wall"))
        self.views.restore(s.get("view"))
        self._show_history()

    def _save_settings(self):
        folder = self.folder.get().strip()
        if os.path.normcase(folder).startswith(os.path.normcase(APP_DIR) + os.sep):
            folder = os.path.relpath(folder, APP_DIR)
        data = dict(texts={**self.texts, self.current_mode: self.entry.get().strip()}, mode=self.current_mode, folder=folder, quality=self.quality.get(),
                    kind=self.kind.get(), metadata=bool(self.metadata.get()), key=own_key.lock(own_key.now),
                    speed=int(self.speed.get()), sort=bool(self.sort.get()),
                    prompt_check=bool(self.prompt_check.get()),
                    view=self.views.state(), wall=self.library.state(), more=self.more_open,
                    window={"place": self.normal, "maximized": self.state() == "zoomed"} if self.normal else self.settings.get("window"),
                    hidden_tags=self.hidden_tags, muted=Details.muted, autoplay=Details.autoplay,
                    favorites_view=self.heart_views.state(),
                    library_view=self.browser.views.state())
        try:
            with open(SETTINGS, "w", encoding="utf-8") as fh:
                json.dump(data, fh, indent=2)
        except OSError as e:
            logging.warning("Could not save settings: %s", e)

    def _edit_hidden(self):
        HiddenTags(self, self.hidden_tags, self._hidden_changed, self.connect)

    def _choose_base(self):
        if self.base_window is not None and self.base_window.winfo_exists():
            self.base_window.open()
        else:
            self.base_window = BaseModels(self, self.base_names, self.base_models, self._base_changed)
        if self.base_names != list(USUAL):
            return

        def work():
            try:
                names = names_from(self.connect().get("https://civitai.com/api/v1/enums").json())
            except Exception as e:
                logging.info("No list of base models: %s", e)
                return
            if names:
                self.messages.put(("base_names", names))
        threading.Thread(target=work, daemon=True).start()

    def _base_changed(self, names):
        self.base_models = names
        self.base_button.configure(text=f"Base models ({len(names)})" if names else "Base models")

    def _hidden_changed(self, tags):
        self._show_hidden(tags)
        self._save_settings()

    def _show_hidden(self, tags):
        self.hidden_tags = tags
        self.hidden_button.configure(text=f"Exclude tags ({len(tags)})" if tags else "Exclude tags")

    # -- what is in the box: a creator, a tag or the link of a model
    def _press_mode(self, name):
        """Creator, Model or Tag was clicked. Each has its own text."""
        if name != self.current_mode:
            self.texts[self.current_mode] = self.entry.get().strip()
            if self.entry.typing:
                self.focus_set()  # or the hint would not show
            self._choose_mode(name, keep=False)
            self._check_links()

    def _choose_mode(self, name, keep):
        """keep: leaves the text that is in the box."""
        self.current_mode = name
        if self.mode.get() != name:
            self.mode.set(name)
        if not keep:
            self.entry.delete(0, "end")
            if self.texts.get(name):
                self.entry.insert(0, self.texts[name])
        self.entry.configure(placeholder_text=HINTS[name])
        self._mode_changed()

    def _detect(self):
        """A link says what it is, and #word is a tag, so the right button is chosen by itself."""
        text = self.entry.get().strip()
        if re.search(r"civitai\.\w+/(models|api|model-versions)/|modelVersionId=", text):
            mode = "Model"
        elif re.search(r"civitai\.\w+/tag/", text) or text.startswith("#"):
            mode = "Tag"
        elif re.search(r"civitai\.\w+/user/", text):
            mode = "Creator"
        else:
            return
        if mode != self.current_mode:
            self.texts[self.current_mode] = ""
            self._choose_mode(mode, keep=True)

    def _typed(self, _event=None):
        self._detect()
        self._links_soon()

    def _suggested(self):
        """Which names to suggest."""
        return {"Creator": ("creator",), "Tag": ("tag",)}.get(self.current_mode, ())

    def _targets(self):
        """What is in the box, as the engine wants it."""
        text = self.entry.get()
        if self.current_mode == "Tag":
            names = [re.sub(r"^#", "", part.strip()) for part in text.split(",")]
            links = [re.search(r"civitai\.\w+/tag/([^/?#\s]+)", name) for name in names]
            text = ",".join(unquote(link[1]) if link else name for name, link in zip(names, links))
        return parse_targets(MODES[self.current_mode], text)

    def _mode_changed(self):
        """The options that depend on what is in the box."""
        name = self.current_mode
        self.start_after = False
        self._corrected()
        self._show_picks()
        for tip, text in zip(self.order_tips, ("Starts with the newest files.", "Starts with the files that have the most likes and other "
                                               "reactions. Use it together with Max files to get only the best ones."
                                               + (" For a tag, each model's most liked files come first. Without Max files the order "
                                                  "stays the same, because everything is downloaded anyway." if name == "Tag" else ""))):
            tip.text = text
        everything = name == "Creator"  # from a creator people want everything
        self.numbers_row.show(self.limit_part, self.speed_part, *(() if everything else (self.order, self.likes_part)), self.key_part)
        self.checks_row.show(self.metadata, self.sort, self.redownload, *((self.prompt_check,) if name == "Tag" else ()))

    def _press_tab(self, name):
        if name == "My Library" and self.tab.get() == name and self._inside():
            self._back()  # a second click goes back to the wall
        else:
            self._show_tab(name)

    def _inside(self):
        """The page that takes the place of the wall now, if any."""
        return self.browser if self.browser.shows else self.copies if self.copies is not None and self.copies.winfo_exists() else None

    def _show_tab(self, name):
        self.tab.set(name)
        inside = self._inside() if name == "My Library" else None
        shown = inside or {"My Library": self.library, "Downloads": self.finished, "Favorites": self.hearts}[name]
        for box in (self.library, self.finished, self.hearts, self.browser, self.copies):
            if box is not None and box.winfo_exists():
                (box.grid if box is shown else box.grid_remove)()
        self._show_tools()
        if name == "My Library":
            self._scan_library()
        elif name == "Favorites":
            self.favourites_old = True  # files can have been moved or deleted meanwhile

    def _show_tools(self):
        """The controls of the open page, below the tabs. The duplicates have their own."""
        name = self.tab.get()
        if name == "My Library" and self._inside():
            name = "Files" if self.browser.shows else None
        for other, tools in self.tools.items():
            if other == name:
                tools.grid(row=2, column=0, sticky="ew", pady=(12, 0))
            else:
                tools.grid_remove()
        if name == "Files":
            self.browser.head.grid(row=1, column=0, sticky="ew", pady=(12, 0))
        else:
            self.browser.head.grid_remove()

    def _leave_browser(self):
        self.browser.hide()
        self._show_tab("My Library")

    def _back(self):
        """From the files of a creator or from the duplicates to what was there before."""
        if self.browser.shows:
            self._leave_browser()
        elif self._inside():
            self.copies.close()

    def _look_up_names(self, mode, numbers):
        """Background: asks Civitai what models and versions are called."""
        def work():
            client, names = self.gallery.loader.connection(), {}
            for number in numbers:
                try:
                    response = client.get(f"https://civitai.com/api/v1/{'models' if mode == 'model' else 'model-versions'}/{number}")
                    if response.status_code == 200:
                        data = response.json()
                        parts = (data.get("name"),) if mode == "model" else ((data.get("model") or {}).get("name"), data.get("name"))
                        names[number] = ", ".join(str(p) for p in parts if p)
                    elif response.status_code == 404:
                        names[number] = ""  # gone from Civitai, so the number stays
                except Exception as e:
                    logging.info("No name for %s %s: %s", mode, number, e)
                if len(names) >= 20:
                    self.messages.put(("names", (mode, names)))
                    names = {}
            if names:
                self.messages.put(("names", (mode, names)))
        threading.Thread(target=work, daemon=True).start()

    def _scan_library(self):
        """Background: lists what is in the Save to folder."""
        folder = self.folder.get().strip()
        if not os.path.isabs(folder):
            return
        self.scan_id += 1
        number, known = self.scan_id, self.library.known_counts(folder)

        def work():
            try:
                if rename_tag_folder(folder, DB_PATH):
                    self.messages.put(("renamed", None))
                found = library(folder)
            except Exception as e:
                logging.warning("Can't look through the library: %s", e)
                return
            self.messages.put(("library", (number, found)))
            # Only folders that changed since they were last counted
            counts, sent = {}, time.monotonic()
            for mode, dates in found.items():
                for name, when in dates.items():
                    if number != self.scan_id:  # a newer look has started, which does the rest
                        break
                    if known.get(mode, {}).get(name, (None,))[0] != when:
                        try:
                            counts.setdefault(mode, {})[name] = (when, count_files(os.path.join(folder, target_folder(mode, name))))
                        except OSError as e:
                            logging.info("Can't count the files of %s: %s", name, e)
                    if counts and time.monotonic() - sent > 1:
                        self.messages.put(("counts", (folder, counts)))
                        counts, sent = {}, time.monotonic()
            if counts:
                self.messages.put(("counts", (folder, counts)))
        threading.Thread(target=work, daemon=True).start()

    def _files_renamed(self):
        """The lists still have the old places of the files."""
        self._search()
        self._favourites_changed()

    @staticmethod
    def _one_line(text):
        return ", ".join(part.strip().strip(",") for part in text.splitlines() if part.strip(" ,\t"))

    def _paste(self, event):
        """A list copied with one name per line becomes comma separated."""
        try:
            text = self.clipboard_get()
        except tk.TclError:
            return None
        if "\n" not in text.strip():
            return None  # normal paste
        box = event.widget
        if box.selection_present():
            box.delete("sel.first", "sel.last")
        box.insert("insert", self._one_line(text))
        self._typed()
        return "break"

    # -- links to models
    def _links_soon(self, _event=None):
        self.start_after = False  # Start was pressed for other links
        if self.links_job:
            self.after_cancel(self.links_job)
        self.links_job = self.after(500, self._check_links, "new")

    def _links(self):
        """The links in the box, without complaints about one that is still being typed."""
        try:
            return parse_links(self.entry.get()) if self.current_mode == "Model" else []
        except ValueError:
            return []

    def _check_links(self, ask=""):
        """Finds out what is behind the links. ask: "new" asks what to download from links without a choice, "again" from all."""
        if self.links_job:
            self.after_cancel(self.links_job)
        self.links_job = None
        links = self._links()
        for link in links:
            if link not in self.models and link not in self.looking:
                self.looking.add(link)
                threading.Thread(target=self._look_behind, args=(link, ask), daemon=True).start()
        if ask and not self.choosing and all(link in self.models for link in links):
            for link in links:
                info = self.models[link]
                if not info or link in self.picks and ask != "again":
                    continue
                known, suggested = {v[0] for v in info["versions"]}, "all"
                if link[1] in known:
                    suggested = (link[1],)  # the page this link was copied from
                if len(known) < 2:
                    self.picks[link] = "all"
                    continue
                self.choosing = True
                choice = VersionOptions.ask(self, info, self.picks.get(link, suggested))
                self.choosing = False
                if choice is None:
                    self.start_after = False
                    break
                self.picks[link] = choice
        self._show_picks()

    def _look_behind(self, link, ask):
        try:
            self.messages.put(("model", (link, ask, ask_civitai(self.connect(), link), "")))
        except Exception as e:
            logging.info("Could not look up %s: %s", link, e)
            self.messages.put(("model", (link, ask, None, "Civitai can't be reached right now. Try again in a moment.")))

    def _model_found(self, link, ask, info, problem):
        self.looking.discard(link)
        if not problem:
            self.models[link] = info
        links = self._links()
        if self.start_after and link in links:
            if info is None:
                self.start_after = False
                self._show_picks(problem)
                self._complain(Problem(problem or f"Civitai has no model at {self._address(link)}.", self.entry))
            elif not self.looking.intersection(links):
                self.after(1, lambda: self.downloader or self.moving_files or self._start_or_stop())
            return
        if ask and not problem and link in links:
            self.after(1, self._check_links, ask)  # not from here, or the messages would wait for the answer
        self._show_picks(problem)

    @staticmethod
    def _address(link):
        return f"civitai.com/models/{link[0]}" if link[0] else f"model version {link[1]}"

    def _show_picks(self, problem=""):
        """The line under the box, and whether Max files counts for each model or version."""
        links, texts = self._links(), []
        for link in links:
            info, pick = self.models.get(link), self.picks.get(link)
            if link in self.looking:
                texts.append("Looking up the model")
            elif link in self.models and info is None:
                texts.append(f"Civitai has no model at {self._address(link)}")
            elif info:
                n = len(info["versions"])
                name = info["name"] if len(info["name"]) < 50 else info["name"][:48] + "…"
                if pick == "all" and n > 1:
                    name += f": the whole model, {n} versions"
                elif pick and pick != "all":
                    chosen = [v[1] for v in info["versions"] if v[0] in pick]
                    name += f": version {chosen[0]}" if len(chosen) == 1 else f": {len(chosen)} of {n} versions"
                elif n > 1:
                    name += f": nothing chosen yet, {n} versions"
                texts.append(name)
        text = problem or (texts[0] if len(texts) == 1 else f"{texts[0]}, and {len(texts) - 1} more" if texts else "")
        self.picks_text.configure(text=text if len(text) < 90 else text[:88] + "…")
        (self.picks_wait.start if self.looking.intersection(links) and not problem else self.picks_wait.stop)()
        self.picks_tip.text = "\n".join(texts) if len(texts) > 1 or len(text) >= 90 or "…" in text else ""
        if any(len((self.models.get(link) or {"versions": ()})["versions"]) > 1 for link in links):
            self.picks_button.pack(side="left", padx=(0, 12), before=self.picks_text)
        else:
            self.picks_button.pack_forget()
        if text:
            self.picks_line.grid()
        else:
            self.picks_line.grid_remove()
        picks = [self.picks.get(link, "all") for link in links]
        what = self.current_mode.lower() if self.current_mode != "Model" or "all" in picks or not picks else "version"
        self.limit_text.configure(text=f"Max files per {what}")
        self.numbers_row.lay()

    def _chosen_models(self):
        """(whole models, single versions) to download, or None when that isn't known yet."""
        links = parse_links(self.entry.get())
        self.start_after = True
        self._check_links("new")
        if any(link in self.looking for link in links):
            return None  # _model_found() carries on
        ready, self.start_after = self.start_after, False
        for link in links:
            if link in self.models and self.models[link] is None:
                raise ValueError(f"Civitai has no model at {self._address(link)}.")
        if not ready or any(link not in self.picks for link in links):
            return None
        whole = list(dict.fromkeys(self.models[link]["id"] for link in links if self.picks[link] == "all"))
        single = [v for link in links if self.picks[link] != "all" and self.models[link]["id"] not in whole for v in self.picks[link]]
        return whole, list(dict.fromkeys(single))

    def _speed_changed(self, value):
        n = int(value)
        self.speed_text.configure(text=str(n))

    def _show_history(self):
        try:
            h = History(DB_PATH)
            n, failed = h.count(), h.failed_count()
            h.close()
            self.retry.pack_forget()
            self.forget.pack_forget()
            if failed:
                self.retry.configure(text=f"Retry {failed:,} failed file{'s' if failed != 1 else ''}")
                self.forget.pack(side="right", padx=(8, 0))
                self.retry.pack(side="right")
            self.activity_button.configure(text=f"Activity ({failed:,} failed)" if failed else "Activity")
            self.history_text.configure(text=f"{n:,} files in history")
        except Exception as e:
            logging.warning("History unavailable: %s", e)
            self.history_text.configure(text="History file can't be read")

    # ------------------------------------------------------------ actions
    def _browse(self):
        path = filedialog.askdirectory(parent=self, initialdir=self.folder.get() or APP_DIR)
        if path:
            self.folder.delete(0, "end")
            self.folder.insert(0, os.path.normpath(path))
            self._scan_library()

    def _open_folder(self):
        path = self.folder.get().strip()
        if os.path.isdir(path):
            os.startfile(path)
        else:
            messagebox.showinfo("Not there yet", "The folder is created when the first download starts.", parent=self)

    def _start_or_stop(self):
        if self.downloader:
            self.downloader.stop()
            self.button.configure(state="disabled", text="Stopping")
            return
        self._corrected()
        try:
            mode = MODES[self.current_mode]
            if mode == "model":
                chosen = self._chosen_models()
                if chosen is None:
                    return
                whole, single = chosen
                cfg = self._config("model" if whole else "version", whole or single)
                cfg.versions = tuple(single) if whole else ()
            else:
                cfg = self._config(mode, self._targets())
            cfg.limit = self._number(self.limit, "All", "Max files")
            cfg.period = PERIODS[self.period.get()]
            if self.current_mode != "Creator":  # not shown there
                cfg.min_likes = self._number(self.likes, "Any", "Min likes")
                cfg.order = ORDERS[self.order.get()]
        except ValueError as e:
            self._complain(e)
            return
        self._launch(cfg, "normal")
        if self.downloader:
            for mode, names in self._parts(cfg):
                self.library.bring_back(mode, names)

    def _config(self, mode, targets):
        """The options that apply to every kind of run."""
        folder = self.folder.get().strip()
        if not os.path.isabs(folder):
            raise Problem("Choose a folder to save to.", self.folder)
        return Config(mode=mode, targets=targets, output_dir=folder, db_path=DB_PATH,
                      quality=QUALITY[self.quality.get()], kind=KINDS[self.kind.get()],
                      metadata=bool(self.metadata.get()), redownload=bool(self.redownload.get()),
                      sort=bool(self.sort.get()), prompt_check=bool(self.prompt_check.get()),
                      concurrency=int(self.speed.get()), ratings=tuple(RATINGS[name][0] for name in self.rating.get()) if self.rating.words() else (),
                      hidden=tuple(self.hidden_tags), base_models=tuple(self.base_models), count_ahead=True)

    def _get_new(self, mode, names):
        """New posts for entries in the library, or everything again."""
        if self.downloader or self.moving_files:
            return
        try:
            cfg = self._config(mode, names)
        except ValueError as e:
            self._complain(e)
            return
        choice, without = self.library.ask(names, self._filters())
        if choice is None:
            return
        if without:
            cfg.kind, cfg.ratings, cfg.hidden, cfg.base_models = "both", (), (), ()
        cfg.redownload = choice == "overwrite"
        cfg.checks = self.library.checks(names, TYPES[cfg.kind][0]) if choice == "newer" else None
        self._launch(cfg, "new")

    def _retry(self):
        if self.downloader or self.moving_files:
            return
        try:
            self._launch(self._config("retry", ["Failed files"]), "retry")
        except ValueError as e:
            self._complain(e)

    def _filters(self):
        """The choices that also count for Get new, in words."""
        found = [f"only {self.kind.get().lower()}"] if self.kind.get() != "Images + Videos" else []
        if self.rating.words():
            found.append("rating " + self.rating.words())
        for things, one in ((self.base_models, "base model"), (self.hidden_tags, "excluded tag")):
            if things:
                found.append(f"{len(things)} {one}{'s' if len(things) != 1 else ''}")
        return found

    # -- what is wrong, next to the box it is about
    def _complain(self, problem, focus=True):
        self._corrected()
        box = getattr(problem, "box", self.entry)
        self.wrong = box, box.get()
        if box in (self.limit, self.likes, self.folder, self.key):
            self._show_more(True)
        elif box is self.entry:
            self.picks_line.grid_remove()  # which can say the same
        self.problems[box].configure(text=str(problem))
        self.problems[box].grid()
        box.wrong = True
        box.show_edge()
        if focus:
            box._entry.focus_set()

    def _corrected(self):
        if self.wrong:
            box, self.wrong = self.wrong[0], None
            self.problems[box].grid_remove()
            box.wrong = False
            box.show_edge()

    # -- more options
    def _show_more(self, on):
        self.more_open = on
        self.more_button.configure(image=chevron(on))
        (self.more.grid if on else self.more.grid_remove)()
        self._summarize()

    def _summarize(self):
        """Says how many of the options that are out of sight are set, and what to look out for."""
        creator = self.current_mode == "Creator"
        likes, most = self.likes.get().strip().lower(), self.limit.get().strip().lower()
        parts = [f"max {most} files"] if most not in ("", "all") else []
        if not creator:
            parts += ["most liked first"] * (self.order.get() != "Newest") + [f"at least {likes} likes"] * (likes not in ("", "any"))
        text = "Fewer options" if self.more_open else "More options" + (f" ({len(parts)} set)" if parts else "")
        if self.more_button.cget("text") != text:
            self.more_button.configure(text=text)
            self.filters.lay()
        notice = [] if self.more_open or not parts else ["Under More options: " + ", ".join(parts) + "."]
        if self.redownload.get():
            notice.append("Overwriting is on: files you already have are downloaded again.")
        if self.downloader:
            notice = []
        notice = " ".join(notice)
        if self.notice.cget("text") != notice:
            self.notice.configure(text=notice)
            (self.notice.grid if notice else self.notice.grid_remove)()

    # -- shortcuts
    def _shortcuts(self):
        for i, name in enumerate(self.tab.items, 1):
            self.bind(f"<Control-Key-{i}>", lambda _e, n=name: self._show_tab(n))
        for key in ("<Control-f>", "<Control-F>"):
            self.bind(key, lambda _e: self._find())
        self.bind("<F5>", lambda _e: self._check_new())
        self.bind("<Escape>", lambda _e: self.tab.get() == "My Library" and self._back())

    def _find(self):
        box = {"Downloads": self.search, "My Library": self.browser.search if self.browser.shows else self.library.filter,
               "Favorites": self.heart_search}[self.tab.get()]
        if not box.winfo_viewable():
            return  # the duplicates have nothing to search in
        box._entry.focus_set()
        box._entry.select_range(0, "end")

    def _check_new(self):
        """F5: Get new for what has a tick in My Library, or else the line the arrow keys are on."""
        if self.tab.get() != "My Library" or self._inside():
            self._leave_browser()
        elif not self.downloader and not self.moving_files and not self.library.get_new_now():
            self.status.configure(text="Tick what you want to check for new posts first.")

    def _forget_failed(self):
        if self.downloader or self.moving_files:
            return
        h = History(DB_PATH)
        h.forget_failed()
        h.close()
        self._show_history()

    def _launch(self, cfg, kind):
        free = notify.free_space(cfg.output_dir)
        if free is not None and free < LOW_SPACE and not messagebox.askyesno(
                "Low on space", f"Only {free / 1e9:.1f} GB is free on {os.path.splitdrive(cfg.output_dir)[0]}. "
                f"The download stops by itself when {NO_SPACE / 1e9:.0f} GB is left.\n\nStart anyway?", parent=self):
            return
        if rename_tag_folder(cfg.output_dir, DB_PATH):
            self._files_renamed()
        self._save_settings()
        self.run_kind, self.low_space, self.space_checked = kind, False, time.monotonic()
        if kind != "retry":
            for mode, names in self._parts(cfg):
                self.library.starting(mode, names, TYPES[cfg.kind][0], kind == "new" or self._is_check(cfg))
        self.log.configure(state="normal")
        self.log.delete("1.0", "end")
        self.log.configure(state="disabled")
        self.downloader = d = Downloader(
            cfg, lambda level, text: self.messages.put((level, text)),
            saved=lambda path, item, quality: self.messages.put(("file", File.from_item(path, item, quality))))
        if kind != "retry":
            self._leave_browser()  # to the wall, where the pictures come in
            mode = d.stats.results[0].mode
            if self.library.mode != mode:
                self._show_kind(mode)
            self.library.run(d.stats.results)
        self.started = time.monotonic()
        self.last_bytes = (self.started, 0)
        self.start_tip.text = "Stops the download. Start again later to carry on where it stopped."
        self.button.configure(text="Stop", text_color="#ffffff", text_color_disabled="#f3dcdc", fg_color=STOP, hover_color=STOP_HOVER)
        self._set_busy(True)
        self.spinner.start()
        self._show_run(True)
        self.status.configure(text="Trying the failed files again" if kind == "retry" else "Asking Civitai")

        def work():
            self.messages.put(("finished", d.start()))
        threading.Thread(target=work, daemon=True).start()

    def _show_kind(self, mode):
        """My Library with creators, models, versions or tags."""
        kind = next(name for name, (m, _word, _file) in library_kinds.items() if m == mode)
        self.library.kind.set(kind)
        self.library.show_kind(kind)

    def _show_run(self, on):
        """The numbers of a run at the bottom, or how many files are remembered."""
        self.share = "" if on else None
        self._draw_track()
        for part in (*self.numbers.values(), self.rate, self.history_text, self.activity_button):
            part.pack_forget()
        for part in (*self.numbers.values(), *([self.rate] if on else [])):
            part.pack(side="left", padx=(16, 0))
        self.activity_button.pack(side="left", padx=(16, 0))
        self._fit_foot()

    def _is_check(self, cfg):
        """Whether a run goes through everything, so the library can remember how far it got."""
        plain = not (cfg.limit or cfg.period or cfg.min_likes or cfg.base_models) and cfg.order == "Newest" and not cfg.ratings
        left_out = cfg.base_models or cfg.ratings  # the next check still has to look at these files
        return cfg.mode != "retry" and not left_out and (self.run_kind == "new" or plain)

    def _record(self, stats, cfg):
        """Tells the library how a run went."""
        for mode, _names in self._parts(cfg):
            results = [r for r in stats.results if r.mode == mode]
            if self.run_kind == "new" or self._is_check(cfg):
                self.library.checked(mode, results, TYPES[cfg.kind][0], cfg.checks, self._is_check(cfg))
            elif mode != "retry":
                self.library.ended(mode, results)

    @staticmethod
    def _parts(cfg):
        """[(mode, names)]: whole models and single versions can be downloaded together."""
        return [(cfg.mode, cfg.targets)] + ([("version", list(cfg.versions))] if cfg.versions else [])

    def _set_busy(self, busy):
        state = "disabled" if busy else "normal"
        for widget in (self.retry, self.forget):
            widget.configure(state=state)
        self.library.set_busy(busy)

    # ------------------------------------------------------------ downloaded files
    def _fill_info(self):
        """Background: reads prompts of files that earlier versions downloaded."""
        try:
            h = History(DB_PATH)
            try:
                self.messages.put(("filled", h.fill_info()))
            finally:
                h.close()
        except Exception as e:
            logging.warning("Could not read earlier details: %s", e)

    def _search_soon(self, _event=None):
        if self.search_job:
            self.after_cancel(self.search_job)
        self.search_job = self.after(300, self._search)

    def _clear_list(self):
        """Empties the Downloads list. The files and what is remembered about them stay."""
        try:
            h = History(DB_PATH)
            try:
                h.clear_list()
            finally:
                h.close()
        except Exception as e:
            logging.warning("Could not clear the list: %s", e)
            messagebox.showwarning("Couldn't clear the list", "The history is in use. Try again in a moment.", parent=self)
            return
        self.focus_set()
        self.search.delete(0, "end")
        self.search._activate_placeholder()
        self.gallery.show([], empty="")
        self._search()

    def _count_completed(self):
        files, picked = len(self.gallery.files), len(self.gallery.selected)
        self.picked.configure(text=f"{files:,} file{'s' if files != 1 else ''}" + (f", {picked:,} selected" if picked else "") if files else "")

    # -- the Favorites tab
    def _favourites_changed(self):
        self.favourites_old = True

    def _favourites_soon(self, _event):
        if self.heart_job:
            self.after_cancel(self.heart_job)
        self.heart_job = self.after(300, self._search_favourites)

    def _search_favourites(self):
        self.heart_job, self.heart_typed = None, True

    def _watch_favourites(self):
        """Reads the favorites again when something changed, but not under someone who is going through them."""
        busy = self.details is not None and self.details.winfo_exists() and self.details.gallery is self.heart_list
        if self.tab.get() != "Favorites" or not self.heart_typed and (busy or not self.favourites_old):
            return
        self.favourites_old = self.heart_typed = False
        self.favourites_id += 1
        number, text = self.favourites_id, self.heart_search.get().strip()

        def work():
            try:
                h = History(DB_PATH)
                try:
                    files = [File.from_row(row) for row in h.find_favourites(text)]
                finally:
                    h.close()
                self.messages.put(("hearts", (number, text, files)))
            except Exception as e:
                logging.warning("Favorites unavailable: %s", e)
        threading.Thread(target=work, daemon=True).start()

    def _show_favourites(self, number, text, files):
        if number != self.favourites_id:
            return
        page = self.heart_list
        page.empty = f"No favorites match \"{text}\"." if text else "No favorites yet. Point at a picture and click its heart."
        new, old = [file.path for file in files], [file.path for file in reversed(page.files.values())]
        left = set(new)
        if new and new == [path for path in old if path in left]:  # nothing was added, so the list can stay where it is
            page.remove(set(old) - left)
        elif new or old:
            page.show(files, empty=page.empty)
        page.redraw()
        self._count_favourites()

    def _count_favourites(self):
        files, picked = len(self.heart_list.files), len(self.heart_list.selected)
        self.heart_count.configure(text=f"{files:,} file{'s' if files != 1 else ''}" + (f", {picked:,} selected" if picked else "") if files else "")

    def _search(self):
        self.search_job = None
        self.search_id += 1
        self.recent = []
        number, text = self.search_id, self.search.get().strip()

        def work():
            try:
                h = History(DB_PATH)
                try:
                    rows, more = h.find(text, KEEP, listed=True)
                    earlier = not rows and not text and h.count() > 0
                finally:
                    h.close()
                self.messages.put(("listing", (number, text, [File.from_row(row) for row in rows], more, earlier)))
            except Exception as e:
                logging.warning("Search failed: %s", e)
        threading.Thread(target=work, daemon=True).start()

    def _show_listing(self, number, text, files, more, earlier):
        if number != self.search_id:
            return  # something else was typed meanwhile
        note = f"These are the newest {len(files):,}. My Library has all files." if more and not text else ""
        self.gallery.show(files, note, f"No files in this list match \"{text}\"." if text else
                          "The list is empty. New downloads show here, and My Library has all files." if earlier else
                          "Downloaded files show here.")
        listed = {file.path for file in files}
        for file in self.recent:
            if file.path not in listed and not text:
                self.gallery.add(file)
        self.recent = []
        self._count_completed()

    def _keep(self, file, *found):
        save_resources(DB_PATH, file.key, file.creator, file.path, *found)

    @staticmethod
    def _known(file):
        """(creator, prompt and settings) of a file."""
        h = History(DB_PATH)
        creator, meta = h.info(file.key)
        h.close()
        if "Civitai Downloader resources" in meta and meta.get("Civitai Downloader look-up", 1) < LOOK_UP:
            del meta["Civitai Downloader resources"]
        elif "Civitai Downloader resources" not in meta:  # downloaded by the old script, or not opened before
            text_file = meta_file(file.path, file.key.split("_")[0])
            try:
                saved = read_meta_file(text_file) if text_file else {}
            except OSError:
                saved = {}
            meta = {**{k: v for k, v in saved.items() if not meta or k in ("Civitai tags", "Civitai Downloader resources")}, **meta}
        return creator or file.creator, meta

    def _show_details(self, file, gallery):
        """The large window with a file."""
        if self.details is None or not self.details.winfo_exists():
            self.details = Details(self, self._show_details, self._save_settings, self._keep, self.favourites, self._delete_picked)
        self.panel._stop_video()
        self.details.show(file, *self._known(file), gallery)

    def _show_panel(self, file, gallery):
        """A file beside the lists."""
        self.panel.show(file, *self._known(file), gallery)
        self.library.choose(file.path if isinstance(gallery, Few) else None)

    def _larger(self):
        if self.panel.file is not None:
            self._show_details(self.panel.file, self.panel.gallery)

    def _show_from_wall(self, file, files, loader):
        self._show_panel(file, Few(files, loader))

    def _open_creator(self, name):
        """Everything from the creator of the file in the panel."""
        known = self.library._known("username", name) or self.library._known("username", clean_name(name))
        if known:
            self._browse_files("username", known, known)
        else:
            webbrowser.open(civitai_page("username", name))

    def _browse_files(self, mode, name, title):
        """Shows everything downloaded for one entry of the library, in place of the wall."""
        folder = self.folder.get().strip()
        if not os.path.isabs(folder):
            return
        self.browser.open(title, os.path.join(folder, target_folder(mode, name)), name if mode == "username" else "", civitai_page(mode, name))
        self._show_tab("My Library")

    def _delete_picked(self, files, gallery):
        """Moves files to the Recycle Bin, after asking."""
        details = self.details if self.details is not None and self.details.winfo_exists() else None
        window = details if details and details.focus_get() and details.focus_get().winfo_toplevel() is details else self
        what = os.path.basename(files[0].path) if len(files) == 1 else f"these {len(files):,} files"
        its, them = ("Its text file goes", "it") if len(files) == 1 else ("Their text files go", "them")
        if not messagebox.askyesno("Delete file?" if len(files) == 1 else "Delete files?", f"Move {what} to the Recycle Bin?\n\n{its} along. "
                                   f"The program won't download {them} again, unless \"Overwrite existing files\" is ticked.", parent=window):
            return
        paths = {file.path for file in files}
        if details and details.file.path in paths:  # Windows can't move a video that is playing
            other = next((f for step in (1, -1) for f in details.gallery.beyond(details.file, step) if f.path not in paths), None)
            if other:
                self._show_details(other, details.gallery)
            else:
                details.destroy()
        if self.panel.file is not None and self.panel.file.path in paths:
            other = next((f for step in (1, -1) for f in self.panel.gallery.beyond(self.panel.file, step) if f.path not in paths), None)
            if other:
                self._show_panel(other, self.panel.gallery)
                if isinstance(self.panel.gallery, Gallery):
                    self.panel.gallery.point_at(other)
            else:
                self.panel.clear()
        self.deleting += len(files)
        hwnd = int(self.wm_frame(), 16)

        def work():
            gone, kept = [], []
            for start in range(0, len(files), 40):
                part = files[start:start + 40]
                try:
                    there = [path for file in part if os.path.exists(file.path) for path in with_text_file(file.path)]
                    if there:
                        recycle(there, hwnd)
                    h = History(DB_PATH)
                    try:
                        for file in part:
                            if not os.path.exists(file.path):
                                gone.append(file.path)
                                h.removed(file.key.split("_")[0], file.path)
                    finally:
                        h.close()
                except Exception as e:
                    logging.warning("Problem while deleting files: %s", e)
                if len(files) > 40:
                    self.messages.put(("deleting", f"Moving files to the Recycle Bin, {start + len(part):,} of {len(files):,}"))
            gone = {file.path for file in files if not os.path.exists(file.path)}
            kept = [file.path for file in files if file.path not in gone]
            logging.info("Moved to the Recycle Bin: %d files, %d stayed", len(gone), len(kept))
            self.messages.put(("files_deleted", (gone, kept)))
        threading.Thread(target=work, daemon=True).start()

    def _files_deleted(self, gone, kept):
        self.deleting -= len(gone) + len(kept)
        if not self.downloader and not self.moving_files:
            self.status.configure(text="Ready.")
        if gone:
            self._forget_paths(gone)
            self._scan_library()
        if kept:
            one = len(kept) == 1
            messagebox.showwarning("Not deleted", f"{'This file' if one else 'These files'} couldn't be moved to the Recycle Bin. "
                                   f"{'It' if one else 'They'} may be open in another program.\n\n" + "\n".join(map(os.path.basename, kept[:10]))
                                   + (f"\nand {len(kept) - 10:,} more" if len(kept) > 10 else ""), parent=self)

    def _forget_paths(self, paths):
        """Takes deleted files off the lists."""
        paths = set(paths)
        self.gallery.remove(paths)
        self.heart_list.remove(paths)
        self._count_favourites()
        self.browser.removed(paths)
        self.library.forget(paths)
        self._count_completed()
        if self.details is not None and self.details.winfo_exists():
            self.details.show_place()

    def _find_duplicates(self):
        root = self.folder.get().strip()
        if not os.path.isdir(root):
            messagebox.showinfo("Nothing there yet", "The Save to folder doesn't exist yet.", parent=self)
        else:
            if self.copies is None or not self.copies.winfo_exists():
                self.copies = Duplicates(self.run, self, DB_PATH, os.path.abspath(root), self._may_move, self._copies_closed)
                self.copies.grid(row=2, column=0, sticky="nsew")
            self._show_tab("My Library")

    def _copies_closed(self):
        self.copies = None
        if self.tab.get() == "My Library":
            self._show_tab("My Library")

    def _may_move(self, window):
        """Duplicates are only moved while nothing is being downloaded."""
        if self.downloader or self.moving_files:
            messagebox.showinfo("One moment", "Wait until the download is finished, or stop it first.", parent=window)
            return False
        self._close_files()
        self._start_work("Files are still being moved to the Recycle Bin.", "Moving extra copies to the Recycle Bin")
        return True

    def _close_files(self):
        """Nothing may be open while files are moved."""
        if self.browser.shows:
            self._leave_browser()
        if self.details is not None and self.details.winfo_exists():
            self.details.destroy()
        self.panel.clear()

    def _delete_files(self, mode, names):
        """Moves the folders of these library entries to the Recycle Bin and takes them off the list."""
        base = self.folder.get().strip()
        if self.downloader or self.moving_files or not os.path.isabs(base):
            return
        # Windows can't move files that are open
        self._close_files()
        self._start_work("Files are still being moved to the Recycle Bin.", "Moving files to the Recycle Bin")
        hwnd = int(self.wm_frame(), 16)

        def work():
            gone, kept = [], []
            for i, name in enumerate(names):
                if len(names) > 1:
                    self.messages.put(("deleting", f"Moving files to the Recycle Bin, {i + 1:,} of {len(names):,}"))
                try:
                    inner = target_folder(mode, name)
                    folder = os.path.join(os.path.abspath(base), inner)
                    if inner.count(os.sep) != 1 or os.path.basename(folder).strip(". ") == "":
                        raise ValueError(f"not a folder of the library: {inner}")
                    if os.path.isdir(folder):
                        ids = files_in(folder)
                        if not recycle(folder, hwnd):
                            kept.append(name)
                            continue
                        logging.info("Moved to the Recycle Bin: %s (%d files)", folder, len(ids))
                        gone.append(name)
                        h = History(DB_PATH)
                        try:
                            h.forget_files(folder, ids)
                        finally:
                            h.close()
                    else:
                        gone.append(name)
                except Exception as e:
                    logging.warning("Problem while deleting %s: %s", name, e)
                    if name not in gone:
                        kept.append(name)
            self.messages.put(("deleted", (mode, gone, kept)))
        threading.Thread(target=work, daemon=True).start()

    def _deleted(self, mode, gone, kept):
        self._end_work()
        self.library.deleted(mode, gone)
        self._scan_library()
        self._search()
        if kept:
            messagebox.showwarning("Not everything was deleted", "These are still in the list, because their files couldn't all be moved "
                                   "to the Recycle Bin. A file may be open in another program.\n\n"
                                   + "\n".join(kept[:10]) + (f"\nand {len(kept) - 10:,} more" if len(kept) > 10 else ""), parent=self)

    def _start_work(self, why, status):
        """Something other than a download keeps the program busy."""
        self.moving_files, self.busy_why = True, why
        self.button.configure(state="disabled")
        self._set_busy(True)
        self.status.configure(text=status)
        self.spinner.start()

    def _end_work(self):
        self.moving_files = False
        self.button.configure(state="normal")
        self._set_busy(False)
        self.status.configure(text="Ready.")
        self.spinner.stop()
        self._show_history()

    # ------------------------------------------------------------ updates
    def _write_log(self, level, text):
        self.log.configure(state="normal")
        at_end = self.log.yview()[1] > 0.98
        self.log.insert("end", text + "\n", level)
        if int(self.log.index("end").split(".")[0]) > 1000:
            self.log.delete("1.0", "200.0")
        if at_end:
            self.log.see("end")
        self.log.configure(state="disabled")

    def _tick(self):
        for _ in range(200):
            try:
                kind, text = self.messages.get_nowait()
            except queue.Empty:
                break
            if kind == "finished":
                self._finished(text)
            elif kind == "file":
                self.recent.append(text)
                self.library.arrived(text.path)
                if not self.search.get().strip():
                    self.gallery.add(text)
            elif kind == "listing":
                self._show_listing(*text)
            elif kind == "library":
                if text[0] == self.scan_id:  # else: another folder was chosen meanwhile
                    self.library.show_found(text[1])
            elif kind == "deleting":
                self.status.configure(text=text)
            elif kind == "files_deleted":
                self._files_deleted(*text)
            elif kind == "hearts":
                self._show_favourites(*text)
            elif kind == "heart_thumbnail":
                self.heart_list.receive(*text)
            elif kind in ("copies", "copies_step", "copies_part", "copies_went", "copy_picture"):
                window, *rest = text
                if window.winfo_exists():
                    {"copies": window.found, "copies_step": window.step, "copies_part": window.part, "copies_went": window.went, "copy_picture": lambda picture: window.picture(*picture)}[kind](*rest)
            elif kind == "copies_moved":
                window, gone, stayed, stopped, there = text
                self._end_work()
                if window.winfo_exists():
                    window.moved(gone, stayed, stopped, there)
                self._forget_paths(gone)
                self._scan_library()
                self._search()
            elif kind == "base_names":
                self.base_names = text
                if self.base_window.winfo_exists():
                    self.base_window.fill(text)
            elif kind == "deleted":
                self._deleted(*text)
            elif kind == "renamed":
                self._files_renamed()
            elif kind == "counts":
                self.library.counted(*text)
            elif kind == "model":
                self._model_found(*text)
            elif kind == "names":
                self.library.named(*text)
            elif kind == "view":  # an answer for one of the views of a file
                view, what, how = text
                if view.winfo_exists():
                    getattr(view, what)(*how)
            elif kind == "cover":
                self.library.covered(*text)
            elif kind == "filling":
                news, done = text
                if done and news:
                    self._write_log("info", news)
                if not self.downloader and not self.moving_files:
                    self.status.configure(text=news or "Ready.")
            elif kind == "filled":
                if text:
                    self._search()
            elif kind == "thumbnail":
                self.gallery.receive(*text)
            elif kind == "browse_thumbnail":
                self.browser.gallery.receive(*text)
            elif kind == "browse_files":
                self.browser.loaded(*text)
            else:
                logging.log({"debug": 20, "info": 20, "good": 20, "warn": 30}.get(kind, 40), text)
                if kind != "debug":
                    self._write_log(kind, text)
        if self.downloader:
            self._show_numbers()
            self._watch_space()
        self._watch_favourites()
        self._summarize()
        if self.wrong and self.wrong[0].get() != self.wrong[1]:
            self._corrected()
        self.after(150, self._tick)

    def _watch_space(self):
        now = time.monotonic()
        if now - self.space_checked < 3 or self.low_space:
            return
        self.space_checked = now
        free = notify.free_space(self.downloader.cfg.output_dir)
        if free is not None and free < NO_SPACE:
            self.low_space = True
            self._write_log("error", f"Only {free / 1e9:.1f} GB is left on the drive, so the download was stopped.")
            self._start_or_stop()

    def _show_numbers(self):
        stats = self.downloader.stats
        for name, label in self.numbers.items():
            text = f"{stats.total(name.lower()):,} {name.lower()}"
            if label.cget("text") != text:
                label.configure(text=text)
        self._fit_foot()
        for r in stats.results:
            if self.downloader.cfg.limit and not r.total and r.taken:
                r.total = self.downloader.cfg.limit + r.skipped
        self.library.progress()
        now = time.monotonic()
        if any(t.state == "active" for t in self.downloader.transfers):
            self.last_coming = now
        self.tab.animate("Downloads", self.coming, now - self.last_coming < 1.5)  # not still for every moment between two files
        if self.activity.winfo_manager():
            self.files.show(self.downloader.transfers)
        working = [r for r in stats.results if r.status == "Working"]
        if working and self.run_kind != "retry":
            who = self.library.title(working[0].name) if working[0].mode == self.library.mode else working[0].name
            who = (who if len(who) < 34 else who[:32] + "…") + (f" and {len(working) - 1} more" if len(working) > 1 else "")
            if self.status.cget("text") != who and not self.downloader.stopped:
                self.status.configure(text=who)
        shares = [r.share for r in stats.results if r.status != "Waiting"]
        share = "" if not shares or all(one is None for one in shares) else sum(one or 0 for one in shares) / len(stats.results)
        if share != self.share:
            self.share = share
            self._draw_track()
        now = time.monotonic()
        then, old = self.last_bytes
        if now - then >= 1:
            rate = (stats.bytes - old) / (now - then) / 1e6
            self.last_bytes = (now, stats.bytes)
            secs = int(now - self.started)
            self.rate.configure(text=f"{rate:.1f} MB/s")
            self.run_text.configure(text=f"{stats.total('found'):,} files found so far, {stats.bytes / 1e6:,.0f} MB, "
                                         f"running {secs // 3600}:{secs // 60 % 60:02}:{secs % 60:02}")

    def _finished(self, outcome):
        self._show_numbers()
        self.files.show(self.downloader.transfers)
        self.tab.animate("Downloads", self.coming, False)
        stats, cfg = self.downloader.stats, self.downloader.cfg
        self.downloader = None
        self.library.run([])
        self._show_run(False)
        self.spinner.stop()
        self.start_tip.text = START
        self.button.configure(text="Start", state="normal", text_color=ON_ACCENT, text_color_disabled="#5c4d12", fg_color=ACCENT, hover_color=ACCENT_HOVER)
        self._set_busy(False)
        text = {
            "done": "Finished.",
            "stopped": "Stopped. Start again to carry on.",
            "error": "Stopped because of a problem. See Activity.",
        }[outcome]
        if self.low_space:
            text = "Stopped because the drive is almost full."
        self.status.configure(text=text)
        self._record(stats, cfg)
        self._notify(outcome, text, stats)
        if outcome == "error":
            self._show_activity(True)
        for reason, n in stats.reasons.most_common(8):
            self._write_log("info", f"{n:,} × {reason}")
        logging.info("Run %s: %d downloaded, %d skipped, %d failed", outcome, stats.total("downloaded"),
                     stats.total("skipped"), stats.total("failed"))
        self.filler.wake.set()
        self._show_history()
        self._scan_library()
        if self.search.get().strip() or stats.reasons["Already in the folder"]:
            self._search()

    def _notify(self, outcome, text, stats):
        """A Windows notification, unless this window is in front or Stop was pressed."""
        hwnd = int(self.wm_frame(), 16)
        if outcome == "stopped" and not self.low_space or notify.in_front(hwnd):
            return
        self._hide_toast()
        parts = [f"{stats.total(name):,} {name}" for name in ("downloaded", "failed") if stats.total(name) or name == "downloaded"]
        title = "Download finished" if outcome == "done" else text
        self.toast = notify.show(hwnd, ICON, title, ", ".join(parts))
        self.after(20_000, self._hide_toast)

    def _hide_toast(self):
        if self.toast:
            notify.hide(self.toast)
            self.toast = None

    def _close(self):
        if self.deleting:
            messagebox.showinfo("One moment", "Files are still being moved to the Recycle Bin.", parent=self)
            return
        if self.moving_files:
            messagebox.showinfo("One moment", self.busy_why, parent=self)
            return
        if self.downloader:
            if not messagebox.askyesno("Stop downloading?", "A download is running. Stop it and close?", parent=self):
                return
            if self.downloader:
                self.downloader.stop()
                deadline = time.monotonic() + 5
                while not self._drained(deadline):
                    time.sleep(0.05)
                stats, cfg = self.downloader.stats, self.downloader.cfg
                self._record(stats, cfg)
        Details.closing = True
        self._key_changed()
        self._save_settings()
        self._hide_toast()
        self.destroy()

    def _drained(self, deadline):
        """True once the worker reported that it finished (or time is up)."""
        while True:
            try:
                kind, _ = self.messages.get_nowait()
            except queue.Empty:
                return time.monotonic() >= deadline
            if kind == "finished":
                return True


def main():
    try:
        os.makedirs(DATA_DIR, exist_ok=True)
        handler = logging.handlers.RotatingFileHandler(LOG_PATH, maxBytes=2_000_000, backupCount=1, encoding="utf-8")
    except OSError:
        root = tk.Tk()
        root.withdraw()
        messagebox.showerror(NAME, f"This program keeps its settings next to itself, but can't write "
                             f"to:\n{APP_DIR}\n\nMove it to a normal folder, such as one on your Desktop.")
        return
    logging.basicConfig(level=logging.INFO, handlers=[handler], format="%(asctime)s - %(levelname)s - %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    try:
        locale.setlocale(locale.LC_TIME, "")  # dates the way Windows shows them
    except locale.Error:
        pass
    App().mainloop()


if __name__ == "__main__":
    main()
