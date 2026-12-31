"""My Library: every creator, model, version and tag in the download folder, as a wall of their pictures or as a list."""
import json
import logging
import os
import tkinter as tk
import tkinter.font as tkfont
from datetime import datetime, timezone
from time import monotonic

import customtkinter as ctk
from PIL import Image, ImageDraw, ImageTk

import covers
from engine import clean_name, target_folder
from gallery import ViewButtons
from theme import (ON_ACCENT, Popup, Plain, Order, Turning, ACCENT, ACCENT_HOVER, BRIGHT, CHECK, FIELD, FONT, INK, LINE, MUTED, PANEL, PILL, STOP, STOP_HOVER, STRONG, TEXT, TRACK, WARN,
                   WINDOW, BORDER, Choice, PlaceTip, TextBox, Tooltip, button, cut)

GAP, BELOW, ABOUT = 22, 26, 54       # the wall: the room between cards, and the height of the text under one
VIEWS = {"List": (36, 160, 58), "Wall": (170, 560, 300)}  # smallest, largest and usual height of the pictures in a line, and most width of a card
SHAPE = 1.12                        # height of a card's pictures by their width
STRIP = 172 / 58                    # the list: width of a line's pictures by their height
SORTS = ("Name", "Files", "Last downloaded", "Last checked")
# Filter -> (mode, word for one, file with the details)
KINDS = {"Creators": ("username", "Creator", "creators.json"), "Models": ("model", "Model", "models.json"),
         "Versions": ("version", "Version", "versions.json"), "Tags": ("tag", "Tag", "tags.json")}
COUNTS = "counts.json"              # how many files each folder has, and when it had them
NAMES = "names.json"                # model and version numbers -> their names on Civitai


def _iso(when):
    return when.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")


def _day(when):
    """A date in words, for in a sentence."""
    days = (datetime.now().date() - when.date()).days
    return "today" if days < 1 else "yesterday" if days == 1 else f"{days} days ago" if days < 7 else f"on {when:%x}"


class Library(Plain):
    """For each entry the file keeps the time of the newest post seen,
    separately for images and videos, so "Get new" only has to look that far."""

    def __init__(self, parent, tools, folder, db_path, get_new, look_up, browse, delete, duplicates, tell, show_file, open_page, root):
        """tools: the place for the controls, below the tabs. get_new(mode, names) starts a download. look_up(mode, numbers) asks
        Civitai for names, which come back through named(). browse(mode, name, title) shows all files of an entry.
        delete(mode, names) deletes their files and reports back through deleted(). duplicates() opens the page that finds
        files stored twice. tell(entry, cover) brings a cover to the thread of the window, which calls covered().
        show_file(file, files, loader) shows a picture of a card. open_page(mode, name) goes to Civitai. root() is the Save to folder."""
        super().__init__(parent, height=80)
        self.grid_propagate(False)
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(1, weight=1)
        self.folder, self.get_new, self.look_up, self.browse, self.delete = folder, get_new, look_up, browse, delete
        self.show_file, self.open_page, self.root = show_file, open_page, root
        self.mode, self.word = "username", "Creator"
        # mode -> {name: details}; what is only in the folder is not in here
        self.details = {mode: self._load(file) for mode, _word, file in KINDS.values()}
        self.dates = {mode: {} for mode in self.details}   # mode -> {name: when a file was last added}
        self.lower = {}
        self.names = self._load(NAMES)
        self.counts = self._load_counts()   # {"folder": Save to, mode: {name: (when, files)}}
        self.scanned = False                # whether the folder has been looked at yet
        self.asked = set()
        self.picked = set()                 # the names with a tick
        self.at = None                      # the entry the arrow keys are on
        self.shown, self.busy, self.total = [], False, 0
        self.said, self.running = {}, {}    # entry -> its Result, while it is being downloaded
        self.covers, self.covered_at, self.photos, self.extra = covers.Covers(folder, db_path, tell), {}, {}, {}
        self.view, self.sort, self.reverse = "Wall", "Last downloaded", True
        self.chosen = None                  # path of the picture that is shown beside the wall
        self.areas, self.over, self.mouse, self.job, self.position = [], (None, None), None, None, None
        self.columns, self.step_y = 1, 1
        self.size, self.strip, self.high, self.row = VIEWS["Wall"][2], 172, 58, 74
        self.stay, self.resized, self.place = 0, 0, False  # the entry that stays at the top while the size changes
        f = lambda size=13: ctk.CTkFont(FONT, size)

        # What is shown, in which order, and what to do with the ticks
        bar = self.controls = tools
        self.views = ViewButtons(bar, self.set_view, WINDOW, PILL, TRACK, VIEWS,
                                 {"List": ("details", "Show as a list"), "Wall": ("wall", "Show as a wall of pictures")})
        self.count = ctk.CTkLabel(bar, text="", font=f(), text_color=MUTED, height=20)
        bar.low = {self.count}
        self.kind = Choice(bar, slides=True, values=list(KINDS), command=self.show_kind)
        self.kind.set("Creators")
        self.filter = TextBox(bar, width=240, height=32, corner_radius=7, font=f(), border_width=1, border_color=BORDER, fg_color=FIELD,
                              text_color=TEXT, placeholder_text_color=MUTED, placeholder_text="Filter by name")
        Tooltip([self.filter], "Shows only the names that contain what you type. (Ctrl+F)")
        self.filter.bind("<KeyRelease>", lambda _e: self.refresh(top=True))
        self.twice = button(bar, "Find duplicates", duplicates, height=32, text_color_disabled=MUTED)
        Tooltip([self.twice], "Finds files that are stored more than once.")
        self.order_part = Order(bar, SORTS, self.sort_by)
        self.acts = Plain(bar)              # only while something has a tick
        self.new = ctk.CTkButton(self.acts, text="Get new", width=112, height=32, corner_radius=7, fg_color=ACCENT, hover_color=ACCENT_HOVER,
                                 text_color=ON_ACCENT, text_color_disabled=MUTED, font=ctk.CTkFont(STRONG, 13), command=self._get_chosen)
        self.new.pack(side="left")
        Tooltip([self.new], "Downloads new posts from everything with a tick. (F5)")
        self.drop = button(self.acts, "Delete", lambda: self.remove(self._chosen()), height=32, text_color_disabled=MUTED)
        self.drop.pack(side="left", padx=(8, 0))
        Tooltip([self.drop], "For everything with a tick. You choose whether it only goes off the list or its files are deleted too.")
        self.every = button(self.acts, "Select all", self._pick_all, height=32)
        self.every.pack(side="left", padx=(8, 0))
        self.none = button(self.acts, "Select none", self._pick_none, height=32)
        self.none.pack(side="left", padx=(8, 0))
        Tooltip([self.none], "Takes all ticks away.")
        bar.right = {self.order_part, self.acts}  # one takes the place of the other, and nothing may move when that happens
        bar.needs = dict.fromkeys(bar.right, 446)
        self.showing = None

        self.head = tk.Canvas(self, highlightthickness=0, borderwidth=0, height=10, cursor="hand2")
        self.head.grid(row=0, column=0, sticky="ew", padx=(24, 0))
        self.head.bind("<Button-1>", self._click_title)
        self.area = c = tk.Canvas(self, highlightthickness=0, borderwidth=0, height=40, takefocus=1)
        c.grid(row=1, column=0, sticky="nsew", padx=(24, 0))
        self.bar = ctk.CTkScrollbar(self, command=c.yview, width=16)
        self.bar.grid(row=1, column=1, sticky="ns", padx=(4, 4))
        c.configure(yscrollcommand=self._moved)
        c.bind("<Configure>", lambda _e: self._fill())
        for event, act in (("<MouseWheel>", self._wheel), ("<Motion>", self._hover), ("<Leave>", self._hover), ("<Button-1>", self._click),
                           ("<Double-Button-1>", self._double_click), ("<Button-3>", self._menu)):
            c.bind(event, act)
        for event in ("<FocusIn>", "<FocusOut>"):
            c.bind(event, lambda _e: self._fill())
        c.bind("<<TraverseIn>>", lambda _e: self._come())
        for key, step in (("<Left>", -1), ("<Right>", 1), ("<Up>", "up"), ("<Down>", "down"), ("<Prior>", "page up"), ("<Next>", "page down"),
                          ("<Home>", "first"), ("<End>", "last")):
            c.bind(key, lambda _e, s=step: self._step(s))
        c.bind("<space>", lambda _e: self._on_line(self._tick))
        c.bind("<Return>", lambda _e: self._on_line(self._open))
        c.bind("<Delete>", lambda _e: self.busy or self._on_line(lambda name: self.remove([name])))
        self.menu = tk.Menu(self, tearoff=False)
        self.tip, self.turning = PlaceTip(c), Turning(c)
        self._show_order()
        self.refresh()

    # -- storage
    @property
    def saved(self):
        return self.details[self.mode]

    def _load(self, file):
        path = os.path.join(self.folder, file)
        try:
            with open(path, encoding="utf-8") as f:
                data = json.load(f)
            return {str(k): v for k, v in data.items() if isinstance(v, dict)}
        except FileNotFoundError:
            return {}
        except (OSError, ValueError, AttributeError) as e:
            logging.warning("The library list can't be read: %s", e)
            try:
                os.replace(path, path + ".bad")  # keep it, so nothing is lost
            except OSError:
                pass
            return {}

    def _store(self, mode):
        file = next(file for m, _word, file in KINDS.values() if m == mode)
        self._write(file, self.details[mode])

    def _load_counts(self):
        try:
            with open(os.path.join(self.folder, COUNTS), encoding="utf-8") as f:
                data = json.load(f)
            return {"folder": str(data["folder"]), **{mode: {name: (float(when), int(n)) for name, (when, n) in data[mode].items()}
                                                      for mode in self.details if mode in data}}
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            return {"folder": ""}  # they are just counted again

    def known_counts(self, folder):
        """What doesn't need counting again. Another Save to folder starts from nothing."""
        if self.counts["folder"] != folder:
            self.counts = {"folder": folder}
        return {mode: dict(names) for mode, names in self.counts.items() if mode != "folder"}

    def counted(self, folder, counts):
        """Numbers of files arrived."""
        if folder == self.counts["folder"]:
            for mode, names in counts.items():
                self.counts.setdefault(mode, {}).update(names)
            self._write(COUNTS, self.counts)
            self._fill()

    def _count(self, name):
        """The number of files, or None while it isn't known. With what came in since they were counted."""
        count = self._counted(name)
        more = self.extra.get((self.mode, name), 0)
        return count + more if count is not None else more or None

    def _counted(self, name):
        counts = self.counts.get(self.mode, {})
        count = counts.get(name) or counts.get(clean_name(name))
        if count is None and self._last(name):  # the folder can be spelled with other capitals
            folder = clean_name(name).lower()
            count = next((c for n, c in counts.items() if n.lower() == folder), None)
        if self._last(name):
            return count and count[1]
        return 0 if self.scanned else None

    def _write(self, file, data):
        path = os.path.join(self.folder, file)
        try:
            with open(path + ".new", "w", encoding="utf-8") as f:
                json.dump(data, f, indent=2, ensure_ascii=False)
            os.replace(path + ".new", path)
        except OSError as e:
            logging.warning("Could not save the library list: %s", e)

    def _key(self, mode, name):
        """The saved spelling of a name, or None."""
        return next((key for key in self.details[mode] if key.lower() == name.lower()), None)

    def _names(self, mode=None):
        """Everything of one kind, normally the one that shows."""
        mode = mode or self.mode
        names = {name.lower(): name for name in self.dates[mode]}
        for name, entry in self.details[mode].items():
            if entry.get("hidden"):
                names.pop(name.lower(), None)
            else:
                folder = clean_name(name)  # can be spelled differently from the entry
                if not self._key(mode, folder):
                    names.pop(folder.lower(), None)
                names[name.lower()] = name
        return list(names.values())

    def _last(self, name):
        return self.lower.get(name.lower()) or self.lower.get(clean_name(name).lower())

    def title(self, name):
        """What to show: the name on Civitai for a number, once it is known."""
        if self.mode in ("model", "version"):
            return self.names.get(self.mode, {}).get(name) or f"{self.word} {name}"
        return name

    # -- changes
    def show_found(self, found):
        if found != self.dates or not self.scanned:
            self.dates, self.scanned = found, True
            self.extra.clear()  # those are counted now
            self.refresh()

    def show_kind(self, kind):
        self.mode, self.word, _file = KINDS[kind]
        self.picked.clear()
        self.focus_set()
        if self.filter.get():
            self.filter.delete(0, "end")
            self.filter._activate_placeholder()  # customtkinter only does this when the box loses focus
        self._show_order()
        self.refresh(top=True)

    def named(self, mode, names):
        """Names arrived from Civitai."""
        self.names.setdefault(mode, {}).update(names)
        self._write(NAMES, self.names)
        self.refresh()

    def bring_back(self, mode, names):
        """What was removed returns when it is downloaded again."""
        for name in names:
            old = self._key(mode, name)
            if old and self.details[mode][old].pop("hidden", None):
                self._store(mode)
                self.refresh()

    def _who(self, names):
        return self.title(names[0]) if len(names) == 1 else f"{len(names):,} {self.word.lower()}s"

    def remove(self, names):
        if not names:
            return
        with_files = [n for n in names if self._last(n)]
        counts = [self._count(n) for n in with_files]
        choice = RemoveOptions.ask(self.winfo_toplevel(), self._who(names), len(with_files), None if None in counts else sum(counts))
        if choice == "files":
            self.delete(self.mode, names)
        elif choice == "list":
            for name in names:
                if self._last(name):  # stays hidden while its folder exists
                    self.saved.setdefault(name, {})["hidden"] = True
                else:
                    self.saved.pop(name, None)
            self._store(self.mode)
            self.refresh()

    def deleted(self, mode, names):
        """The files of these are gone."""
        for name in names:
            self.details[mode].pop(name, None)
            for known in (self.dates[mode], self.counts.get(mode, {})):
                for folder in [n for n in known if n.lower() == clean_name(name).lower()]:
                    del known[folder]
        self._store(mode)
        self.refresh()

    # -- the ticks
    def _chosen(self):
        """What has a tick, in the order of the list. A filter doesn't take ticks away."""
        return [n for n in self.shown if n in self.picked] + sorted(self.picked.difference(self.shown), key=str.lower)

    def _pick_all(self):
        self.picked.update(self.shown)
        self._show_picked()

    def _pick_none(self):
        self.picked.clear()
        self._show_picked()

    def _get_chosen(self):
        self.get_new(self.mode, self._chosen())
        if self.busy:  # else: cancelled
            self._pick_none()

    def _show_picked(self):
        n = len(self.picked)
        how_many = f" (all {n:,})" if n == self.total and n > 1 else f" ({n:,})"
        for b, text in ((self.new, "Get new"), (self.drop, "Delete")):
            b.configure(text=text + how_many, state="disabled" if self.busy else "normal")
        self.new.configure(fg_color=TRACK if self.busy else ACCENT)
        self.every.configure(state="disabled" if self.picked.issuperset(self.shown) else "normal")
        showing = bool(n), bool(self.count.cget("text"))
        if showing != self.showing:  # the buttons take the place of the order, and the count is only there with a filter
            self.showing = showing
            self.controls.show(self.filter, self.kind, self.twice, *([self.count] if showing[1] else []), self.acts if n else self.order_part, self.views)
        self._fill()

    def ask(self, names, filters):
        """What to get: "newer", "all" or "overwrite", or None if cancelled, and whether to leave the filters out this time."""
        return GetOptions.ask(self.winfo_toplevel(), self._who(names), filters)

    def get_new_now(self):
        """Get new for the ticks, or for the line the arrow keys are on. False when there is neither."""
        names = self._chosen() or ([self.at] if self.at in self.shown else [])
        if not names:
            return False
        self.get_new(self.mode, names)
        return True

    def checks(self, names, kinds):
        """How far back "newer" has to look for each entry of the open list."""
        checks = {}
        for name in names:
            entry = self.saved.get(name, {})
            checks[name] = check = {k: entry[k] for k in ("image", "video", "from") if entry.get(k)}
            for kind in kinds:
                if self._last(name) and not check.get(kind) and not check.get("from") and not self._unfinished(entry):
                    # Never checked: go by the last download. The engine looks back a week extra
                    check[kind] = _iso(datetime.fromtimestamp(self._last(name)))
        return checks

    def _known(self, mode, name):
        """The spelling in the list, or None."""
        return self._key(mode, name) or next((n for n in self.dates[mode] if n.lower() == name.lower()), None)

    @staticmethod
    def _unfinished(entry):
        """Whether the first download never finished: "open" for a run through everything, "part" for one
        with a maximum or filters. "Newer" then has to read everything."""
        return entry.get("open") or entry.get("part")

    def starting(self, mode, names, kinds, everything):
        """Called before a run. New names are added at once, so they are kept however the run ends.
        For the others this keeps the date of the last download before it: if the run is stopped halfway,
        the next "newer" has to look back to that date and not to the files of the stopped run."""
        for new in names:
            name = self._known(mode, new)
            if not name:
                has_files = any(n.lower() == clean_name(new).lower() for n in self.dates[mode])
                self.details[mode][new] = {} if has_files else {"open" if everything else "part": True}
                continue
            if not everything:
                continue
            if self.details[mode].get(name, {}).pop("part", None):
                self.details[mode][name]["open"] = True
            entry, last = self.details[mode].get(name, {}), self.dates[mode].get(name)
            if last and not entry.get("from") and not entry.get("open"):
                missing = {k: _iso(datetime.fromtimestamp(last)) for k in kinds if not entry.get(k)}
                if missing:
                    self.details[mode].setdefault(name, {}).update(missing)
        self._store(mode)
        self.refresh()

    def _drop_typo(self, mode, name):
        """Forgets a name that was only just added when Civitai has no such user."""
        entry = self.details[mode].get(name, {})
        if self._unfinished(entry) and not entry.get("checked") and name not in self.dates[mode]:
            del self.details[mode][name]
            return True
        return False

    def ended(self, mode, results):
        """Called after a run with a maximum or filters, which says nothing about how far a check got."""
        for result in results:
            name = self._known(mode, result.name)
            if name and not (result.gone and self._drop_typo(mode, name)) and result.status.startswith(("Done", "No ")):
                self.details[mode].get(name, {}).pop("part", None)
        self._store(mode)
        self.refresh()

    def checked(self, mode, results, kinds, checks=None, full=True):
        """Called after a run. Only what was read completely counts. full: False when a filter left files out,
        so the next check has to look as far back as this one did."""
        saved = self.details[mode]
        for result in results:
            name = self._known(mode, result.name)
            if name and result.gone and self._drop_typo(mode, name):
                continue
            if result.complete and result.newest:
                entry = saved.setdefault(name or result.name, {})
                for kind in kinds if full else ():
                    # Never earlier than this run looked, or the next one would fetch what this one left out
                    looked = (checks or {}).get(result.name, {}).get(kind) or ""
                    entry[kind] = max(entry.get(kind) or "", result.newest, looked)
                entry["checked"] = datetime.now().isoformat(timespec="minutes")
                entry["new"] = result.downloaded
                for old in ("problem", "stopped", "open", "part") if full else ("problem", "stopped"):
                    entry.pop(old, None)
            elif name and result.found == 0 and not result.status.startswith("Stopped") and result.status != "Working":
                saved.setdefault(name, {})["problem"] = "User no longer exists" if result.gone else result.status
            elif result.begun and (name or result.downloaded):
                entry = saved.setdefault(name or result.name, {})
                if not any(entry.get(k) for k in ("image", "video", "from")):
                    entry["open"] = True  # new and unfinished, so "newer" has to read everything
                entry["checked"] = datetime.now().isoformat(timespec="minutes")
                entry["stopped"] = True
                entry.pop("problem", None)
        self._store(mode)
        self.refresh()

    def set_busy(self, busy):
        self.busy = busy
        self._show_picked()

    # -- a download that is running
    def run(self, results):
        """What is being downloaded: Results, or nothing any more."""
        self.running = {(r.mode, self._known(r.mode, r.name) or r.name): r for r in results}
        self.said = {}
        self.refresh()

    def progress(self):
        """Called several times a second. Only draws when there is something new to see."""
        said = {entry: (r.status in ("Working", "Waiting"), int(100 * r.share) if r.share is not None else None, r.downloaded) for entry, r in self.running.items()}
        if said != self.said:
            self.said = said
            self._later()

    def arrived(self, path):
        """A file was saved."""
        for (mode, name), result in self.running.items():
            if os.path.join(target_folder(mode, name), "").lower() in path.lower():
                n = self.extra[mode, name] = self.extra.get((mode, name), 0) + 1
                cover = self.covered_at.get((mode, name))
                if n in (1, 2, 4, 8) and (cover is None or len(cover.files) <= covers.SMALL):
                    self.covered_at.pop((mode, name), None)  # someone new gets pictures as soon as there are some
                self._later()
                break

    # -- the order
    def set_view(self, view, size):
        if view == self.view and size != self.size:  # the same entries stay in sight
            if monotonic() - self.resized > 1:
                self.stay = int(max(0, self.area.canvasy(0)) // self.step_y) * self.columns
            self.resized, self.place = monotonic(), True
        elif view != self.view:
            self.area.yview_moveto(0)
        self.view, self.size = view, size
        self._later()

    def sort_by(self, name):
        # Names start at A, the rest with the newest or most
        self.reverse = not self.reverse if name == self.sort else name != "Name"
        self.sort = name
        self._show_order()
        self.refresh(top=True)

    def state(self):
        """What to save in the settings."""
        return {**self.views.state(), "sort": self.sort, "reverse": self.reverse}

    def restore(self, saved):
        saved = saved if isinstance(saved, dict) else {}
        if saved.get("sort") in SORTS:
            self.sort, self.reverse = saved["sort"], bool(saved.get("reverse"))
        self.refresh()
        self.views.restore(saved)

    def _show_order(self):
        self.order_part.set(self.sort, self.reverse, {"Name": ("A first", "Z first"), "Files": ("Fewest first", "Most first")}.get(
            self.sort, ("Oldest first", "Newest first")))

    def _status(self, name):
        entry = self.saved.get(name, {})
        if entry.get("problem"):
            return "Nothing found" if entry["problem"].startswith("No ") else entry["problem"]
        if entry.get("checked"):
            result = "stopped" if entry.get("stopped") else f"{entry.get('new', 0):,} new"
            return f"{datetime.fromisoformat(entry['checked']):%x %H:%M}, {result}"
        if self._unfinished(entry):
            return "Not finished yet"
        return "New posts only" if entry.get("from") else "Not checked yet"

    def _state(self, name):
        """The line under a name on the wall."""
        entry, count = self.saved.get(name, {}), self._count(name)
        files = "" if count is None else f"{count:,} file{'s' if count != 1 else ''}, "
        result = self.running.get((self.mode, name))
        if result:
            text = {"Working": "checking now" if not result.downloaded else "downloading", "Waiting": "waiting"}.get(result.status) or (
                "done" if result.status.startswith("Done") else "nothing found" if result.status.startswith("No ") else "stopped")
            return files + text
        if entry.get("problem"):
            return files + ("nothing found" if entry["problem"].startswith("No ") else entry["problem"][0].lower() + entry["problem"][1:])
        if entry.get("checked"):
            return files + ("stopped " if entry.get("stopped") else "checked ") + _day(datetime.fromisoformat(entry["checked"]))
        return files + ("not finished yet" if self._unfinished(entry) else "new posts only" if entry.get("from") else "not checked yet")

    def _new(self, name):
        """How many files the last check brought."""
        result = self.running.get((self.mode, name))
        entry = self.saved.get(name, {})
        return result.downloaded if result else 0 if entry.get("stopped") or entry.get("problem") else entry.get("new") or 0

    def refresh(self, top=False):
        self.lower = {name.lower(): when for name, when in self.dates[self.mode].items()}
        words, names = self.filter.get().strip().lower(), self._names()
        self.shown = sorted((n for n in names if words in n.lower() or words in self.title(n).lower()),
                            key=lambda n: self.title(n).lower(), reverse=self.reverse and self.sort == "Name")
        if self.sort != "Name":
            value = {"Last downloaded": self._last, "Files": self._count}.get(self.sort, lambda n: self.saved.get(n, {}).get("checked"))
            dated = sorted((n for n in self.shown if value(n)), key=value, reverse=self.reverse)
            self.shown = dated + [n for n in self.shown if not value(n)]  # without one: always at the end
        if self.running:  # what is being downloaded comes first
            self.shown.sort(key=lambda n: (self.mode, n) not in self.running)
        for kind, (mode, _word, _file) in KINDS.items():
            text = f"{kind} ({len(self._names(mode)):,})" if self.scanned else kind
            if self.kind._buttons_dict[kind].cget("text") != text:
                self.kind._buttons_dict[kind].configure(text=text)
        self.count.configure(text=f"{len(self.shown):,} of {len(names):,} {self.word.lower()}s" if words else "")
        self.total = len(names)
        self.picked.intersection_update(names)
        self.empty = (f"No {self.word.lower()}s match this name." if words else f"{self.word}s show here as soon as you start a download."
                      if self.scanned else "Looking through your folder")
        if self.mode in ("model", "version"):
            unknown = [n for n in names if n not in self.names.get(self.mode, {}) and (self.mode, n) not in self.asked]
            if unknown:
                self.asked.update((self.mode, n) for n in unknown)
                self.look_up(self.mode, unknown)
        if top:
            self.at = None
            self.area.yview_moveto(0)
        elif self.at not in self.shown:
            self.at = None
        self._show_picked()

    # -- the keyboard
    def _come(self):
        if self.at is None and self.shown:
            self.at = self.shown[0]
        self._fill()

    def _step(self, step):
        if self.shown:
            c, last = self.area, len(self.shown) - 1
            at, page = self.shown.index(self.at) if self.at in self.shown else None, max(1, c.winfo_height() // self.step_y) * self.columns
            to = 0 if at is None else {"first": 0, "last": last, "up": at - self.columns, "down": at + self.columns, "page up": at - page,
                                       "page down": at + page}.get(step, at + step if isinstance(step, int) else at)
            if at is None or step not in ("up", "down") or 0 <= to <= last or step == "down" and at // self.columns < last // self.columns:
                self.at = self.shown[max(0, min(last, to))]
            y, top, high, whole = self.shown.index(self.at) // self.columns * self.step_y, c.canvasy(0), c.winfo_height(), self._whole()
            if y < top:
                c.yview_moveto(y / whole)
            elif y + self.step_y > top + high:
                c.yview_moveto(min(y, y + self.step_y - high) / whole)
            self._fill()
        return "break"

    def _on_line(self, action):
        if self.at in self.shown:
            action(self.at)
        return "break"

    def _tick(self, name):
        self.picked.symmetric_difference_update([name])
        self._show_picked()

    def _open(self, name):
        self.browse(self.mode, name, self.title(name))

    # -- the mouse
    def _moved(self, first, last):
        if (first, last) != self.position:  # the scroll bar draws at once, which calls this again
            self.position = (first, last)
            self.bar.set(first, last)
            self._later()

    def _wheel(self, event):
        self.resized = 0
        if self.area.yview() != (0.0, 1.0):
            self.area.yview_scroll(-1 if event.delta > 0 else 1, "units")

    def _part_at(self, event):
        """What is at a place: (name, part). A part is "tick", "name", "get", "more", "card" or the number of a picture."""
        x, y = event.x, self.area.canvasy(event.y)
        return next(((name, part) for name, part, x0, y0, x1, y1 in self.areas if x0 <= x < x1 and y0 <= y < y1), (None, None))

    def _hover(self, event):
        self.mouse = event if event.type != tk.EventType.Leave else None
        over = self._part_at(event) if self.mouse else (None, None)
        if over != self.over:
            self.over = over
            self.area.configure(cursor="hand2" if over[1] not in (None, "card") else "")
            self.tip.about({"tick": "Select", "more": "More to do with this one"}.get(over[1], "") or (over[0] and self.short.get(over, "")) or "")
            self._draw_hover()

    def _click(self, event):
        self.area.focus_set()
        name, part = self._part_at(event)
        if name is None:
            return
        self.at = None if part != "card" else name
        if event.state & 0x4 or part == "tick":
            self._tick(name)
        elif part == "name":
            self._open(name)
        elif part == "get":
            self.get_new(self.mode, [name])
        elif part == "more":
            self._menu(event)
        elif isinstance(part, int):
            cover = self.covered_at[self.mode, name]
            self.show_file(cover.files[part], cover.files, self.covers.loader)

    def _double_click(self, event):
        name, part = self._part_at(event)
        if part == "tick":
            self._tick(name)
        elif name and part != "more" and part != "get":
            self._open(name)

    def _menu(self, event):
        name, _part = self._part_at(event)
        if name is None:
            return
        dark = ctk.get_appearance_mode() == "Dark"
        self.menu.configure(bg=PANEL[dark], fg=TEXT[dark], activebackground=TRACK[dark], activeforeground=TEXT[dark], disabledforeground=MUTED[dark],
                            relief="flat", borderwidth=1)
        self.menu.delete(0, "end")
        state = "disabled" if self.busy else "normal"
        self.menu.add_command(label="Show all files", command=lambda: self._open(name))
        self.menu.add_command(label="Get new", command=lambda: self.get_new(self.mode, [name]), state=state)
        self.menu.add_command(label="Take the tick away" if name in self.picked else "Select", command=lambda: self._tick(name))
        self.menu.add_separator()
        folder = os.path.join(self.root(), target_folder(self.mode, name))
        self.menu.add_command(label="Open folder", command=lambda: os.startfile(folder), state="normal" if os.path.isdir(folder) else "disabled")
        self.menu.add_command(label="Open on Civitai", command=lambda: self.open_page(self.mode, name))
        self.menu.add_separator()
        self.menu.add_command(label="Delete", command=lambda: self.remove([name]), state=state)
        self.menu.tk_popup(event.x_root, event.y_root)

    # -- drawing. Only what is in sight exists, so long lists stay quick
    def covered(self, entry, cover):
        """The pictures of an entry arrived."""
        self.covered_at[entry] = cover
        self.photos = {key: photo for key, photo in self.photos.items() if key[0] != entry}
        self._later()

    def choose(self, path):
        """Which file is shown beside the wall."""
        if path != self.chosen:
            self.chosen = path
            self._later()

    def forget(self, paths):
        """Files were deleted, so cards with one of them need other pictures."""
        self.covered_at = {entry: cover for entry, cover in self.covered_at.items() if not any(f.path in paths for f in cover.files)}
        self._later()

    def _later(self):
        if self.job is None:
            self.job = self.after(30, self._fill)

    def _px(self, n):
        return round(n * ctk.ScalingTracker.get_window_scaling(self))

    def _whole(self):
        return max(-(-len(self.shown) // self.columns) * self.step_y + self._px(12), self.area.winfo_height(), 1)

    def _font(self, size, strong=False):
        return tkfont.Font(family=STRONG if strong else FONT, size=-self._px(size))

    def _photo(self, name, width, height, strip):
        """The pictures of a card, ready to draw."""
        entry, px, dark = (self.mode, name), self._px, ctk.get_appearance_mode() == "Dark"
        cover, result = self.covered_at.get(entry), self.running.get(entry)
        share = None
        if result and not result.status.startswith("Done"):
            share = result.share if result.status == "Working" and result.share is not None else 0
        chosen = next((i for i, f in enumerate(cover.files) if f.path == self.chosen), None) if cover and self.chosen else None
        look = entry, width, height, strip, share if share is None else round(share * height), chosen
        if look not in self.photos:
            image = covers.draw(cover, width, height, px(3), px(5 if strip else 8), WINDOW[dark], PANEL[dark], strip, share, (BRIGHT[dark], px(3)), chosen)
            for key in [key for key in self.photos if key[0] == entry]:
                del self.photos[key]
            self.photos[look] = ImageTk.PhotoImage(image, master=self)
        return self.photos[look]

    def _fill(self):
        if self.job is not None:
            self.after_cancel(self.job)
            self.job = None
        c, px, dark = self.area, self._px, ctk.get_appearance_mode() == "Dark"
        width, height = c.winfo_width(), c.winfo_height()
        if width < 10:
            return
        wall = self.view == "Wall"
        self.columns = max(1, -(-(width + px(GAP)) // px(self.size + GAP))) if wall else 1
        self.card = (width - px(GAP) * (self.columns - 1)) // self.columns
        self.step_y = round(self.card * SHAPE) + px(ABOUT + BELOW) if wall else self._measure(width)
        c.configure(bg=WINDOW[dark], yscrollincrement=px(70) if wall else self.row, scrollregion=(0, 0, width, self._whole()))
        if self.place:
            self.place = False
            c.yview_moveto(self.stay // self.columns * self.step_y / self._whole())
        c.delete("all")
        self.areas, self.short = [], {}
        self._draw_head(width, dark)
        if not self.shown:
            said = c.create_text(0, px(12), text=self.empty, anchor="nw", font=self._font(14), fill=MUTED[dark], width=width)
            if not self.scanned:
                _x0, y0, x1, y1 = c.bbox(said)
                self.turning.put(x1 + px(10), (y0 + y1) // 2, px(16))
        top = max(0, c.canvasy(0))
        start = int(top // self.step_y) * self.columns
        visible = self.shown[start:(int((top + height) // self.step_y) + 1) * self.columns]
        self.fonts = {"name": self._font(17 if wall else 15, True), "text": self._font(13), "new": self._font(13, True), "share": self._font(22 if wall else 17, True)}
        self.spots, here = {}, c.focus_get() is c
        for i, name in enumerate(visible, start):
            x, y = i % self.columns * (self.card + px(GAP)), i // self.columns * self.step_y
            self.spots[name] = x, y
            (self._draw_card if wall else self._draw_line)(name, x, y, dark)
            if here and name == self.at:
                c.create_rectangle(x + 1, y + 1, x + (self.card if wall else width) - 2, y + self.step_y - px(BELOW - 6 if wall else 4), outline=TEXT[dark], width=px(2))
        if len(self.photos) > 3 * len(visible) + 20:
            self.photos = {key: photo for key, photo in self.photos.items() if key[0][1] in visible}
        self.over = self._part_at(self.mouse) if self.mouse else (None, None)
        self._draw_hover()
        self._want(self.shown[start:start + len(visible) + 3 * self.columns])

    def _want(self, names):
        """Asks for the pictures that are missing or old, also for the next rows."""
        root, jobs = self.root(), []
        for name in names:
            entry, last = (self.mode, name), self._last(name)
            when = last or (datetime.now().timestamp() if self.extra.get(entry) else None)
            have = self.covered_at.get(entry)
            if when and (have is None or have.when != when and entry not in self.running and last):
                jobs.append((entry, when, os.path.join(root, target_folder(*entry))))
        self.covers.want(jobs)

    def _about(self, name, x, y, right, dark, tag=""):
        """Name, new files and share of a card: (where the text ends)."""
        c, px, fonts = self.area, self._px, self.fonts
        result, new = self.running.get((self.mode, name)), self._new(name)
        share = ""
        if result and result.status == "Working":
            share = f"{result.share:.0%}" if result.share is not None else ""
        if share:
            c.create_text(right, y + px(2), text=share, anchor="ne", font=fonts["share"], fill=BRIGHT[dark])
            right -= fonts["share"].measure(share) + px(8)
        words = f"{new:,} new" if new else ""
        room = right - x - (fonts["new"].measure(words) + px(9) if words else 0)
        title = self.title(name)
        short = cut(title, fonts["name"], room)
        c.create_text(x, y, text=short, anchor="nw", font=fonts["name"], fill=TEXT[dark])
        wide = fonts["name"].measure(short)
        if words:
            c.create_text(x + wide + px(9), y + px(5 if self.view == "Wall" else 3), text=words, anchor="nw", font=fonts["new"], fill=BRIGHT[dark])
        if short != title:
            self.short[name, "name"] = title
        self.areas.append((name, "name", x, y, x + wide, y + px(24)))

    def _pictures(self, name, x, y, width, height, strip):
        self.area.create_image(x, y, image=self._photo(name, width, height, strip), anchor="nw")
        cover = self.covered_at.get((self.mode, name))
        if cover and cover.sheet:
            for i, (left, top, right, bottom) in enumerate(covers.places(len(cover.files), width, height, self._px(3), strip)):
                self.areas.append((name, i, x + left, y + top, x + right, y + bottom))

    def _draw_card(self, name, x, y, dark):
        c, px, wide = self.area, self._px, self.card
        high = round(wide * SHAPE)
        # The first that fits counts, so the smallest come first
        s = px(18)
        self.areas.append((name, "tick", x, y, x + px(38), y + px(38)))
        self.areas.append((name, "more", x + wide - px(42), y, x + wide, y + px(38)))
        self.areas.append((name, "get", x + wide - px(76), y + high + px(12), x + wide, y + high + px(44)))
        if self.busy:
            self.areas.pop()
        self._pictures(name, x, y, wide, high, False)
        if name in self.picked:
            c.create_image(x + px(10), y + px(10), image=self._mark("tick", s, True, dark), anchor="nw")
        self._about(name, x + px(2), y + high + px(8), x + wide, dark)
        c.create_text(x + px(2), y + high + px(33), text=cut(self._state(name), self.fonts["text"], wide), anchor="nw", font=self.fonts["text"], fill=MUTED[dark])
        self.areas.append((name, "card", x, y, x + wide, y + high + px(ABOUT)))

    def _spread(self, width):
        """Where the columns of the list are: name -> x of its left side."""
        px = self._px
        right = width - px(134)
        places = {"get": width - px(118), "more": width - px(36)}
        for column, room in (("Last checked", 190), ("Last downloaded", 120), ("Files", 76)):
            if column == "Last downloaded" and width < px(820):
                continue
            right -= px(room)
            places[column] = right
        return places

    def _measure(self, width):
        """Works out the pictures of a line and gives its height. A narrow list has no room for large ones."""
        px = self._px
        self.strip = max(px(90), min(round(px(self.size) * STRIP), self._spread(width)["Files"] - px(34 + 16 + 130)))
        self.high = round(self.strip / STRIP)
        self.row = max(self.high + px(16), px(44))
        return self.row

    def _draw_head(self, width, dark):
        h, px = self.head, self._px
        h.configure(bg=WINDOW[dark], height=px(26) if self.view == "List" else 1)
        h.delete("all")
        self.titles = []
        if self.view == "List":
            places = {"Name": px(34 + 16) + self.strip, **{k: x for k, x in self._spread(width).items() if k in SORTS}}
            for name, x in places.items():
                chosen = name == self.sort
                h.create_text(x, px(12), text=(self.word if name == "Name" else name) + (("  ▼" if self.reverse else "  ▲") if chosen else ""), anchor="w",
                              font=self._font(12), fill=(TEXT if chosen else MUTED)[dark])
                self.titles.append((name, x))
            h.create_line(0, px(25), width, px(25), fill=LINE[dark])

    def _click_title(self, event):
        name = next((name for name, x in sorted(self.titles, key=lambda t: -t[1]) if event.x >= x - self._px(6)), None)
        if name:
            self.sort_by(name)

    def _draw_line(self, name, x, y, dark):
        c, px, width = self.area, self._px, self.area.winfo_width()
        middle, places = y + self.row // 2, self._spread(width)
        if name in self.picked:
            c.create_rectangle(0, y, width, y + self.row - 1, fill=PANEL[dark], width=0)
        self.areas.append((name, "tick", 0, y, px(32), y + self.row))
        c.create_image(px(6), middle, image=self._mark("tick", px(18), name in self.picked, dark), anchor="w")
        if not self.busy:
            self.areas.append((name, "get", places["get"], middle - px(16), places["get"] + px(76), middle + px(16)))
            c.create_image(places["get"], middle, image=self._mark("get", px(76), False, dark), anchor="w")
            c.create_text(places["get"] + px(38), middle, text="Get new", font=self.fonts["text"], fill=TEXT[dark])
        self.areas.append((name, "more", places["more"], middle - px(16), width, middle + px(16)))
        c.create_image(places["more"], middle, image=self._mark("more", px(30), False, dark), anchor="w")
        self._pictures(name, px(34), y + (self.row - self.high) // 2, self.strip, self.high, True)
        self._about(name, px(34 + 16) + self.strip, middle - px(12), places["Files"] - px(16), dark)
        count, last = self._count(name), self._last(name)
        for column, text in (("Files", "" if count is None else f"{count:,}"), ("Last downloaded", f"{datetime.fromtimestamp(last):%x}" if last else ""),
                             ("Last checked", self._status(name) if (self.mode, name) not in self.running else self._state(name).split(", ")[-1].capitalize())):
            if column in places:
                c.create_text(places[column], middle, text=cut(text, self.fonts["text"], px(184)), anchor="w", font=self.fonts["text"], fill=MUTED[dark])
        c.create_line(0, y + self.row - 1, width, y + self.row - 1, fill=LINE[dark])
        self.areas.append((name, "card", 0, y, width, y + self.row))

    def _draw_hover(self):
        """What only shows under the mouse."""
        c, px, dark = self.area, self._px, ctk.get_appearance_mode() == "Dark"
        c.delete("hover")
        name, part = self.over
        if name not in getattr(self, "spots", {}):
            return
        x, y = self.spots[name]
        if part == "name":
            box = next(a for a in self.areas if a[:2] == (name, "name"))
            c.create_line(box[2], box[5] - px(1), box[4], box[5] - px(1), fill=TEXT[dark], tags="hover")
        get = next((a for a in self.areas if a[:2] == (name, "get")), None)
        if self.view == "Wall":
            if name not in self.picked:
                c.create_image(x + px(10), y + px(10), image=self._mark("tick", px(18), False, dark, True), anchor="nw", tags="hover")
            c.create_image(x + self.card - px(8), y + px(8), image=self._mark("more", px(30), part == "more", dark, True), anchor="ne", tags="hover")
            if get:
                c.create_rectangle(get[2] - px(8), get[3] - px(4), get[4], get[5] + px(4), fill=WINDOW[dark], width=0, tags="hover")
                c.create_image(get[2], get[3], image=self._mark("get", px(76), True, dark, part == "get"), anchor="nw", tags="hover")
        elif part == "get":
            c.create_image(get[2], get[3], image=self._mark("get", px(76), True, dark), anchor="nw", tags="hover")
        elif part == "more":
            box = next(a for a in self.areas if a[:2] == (name, "more"))
            c.create_image(box[2], (box[3] + box[5]) // 2, image=self._mark("more", px(30), True, dark), anchor="w", tags="hover")
        if get and (self.view == "Wall" or part == "get"):
            c.create_text((get[2] + get[4]) // 2, (get[3] + get[5]) // 2, text="Get new", font=self.fonts["text"], fill=ON_ACCENT, tags="hover")

    def _mark(self, what, size, on, dark, over=False):
        """The small controls on a card. over: they lie on a picture, or for a button that the mouse is on it."""
        key = what, size, on, dark, over
        marks = self.__dict__.setdefault("marks", {})
        if key in marks:
            return marks[key]
        big = 4
        if what == "tick":
            image = Image.new("RGBA", (size * big, size * big))
            d, edge, s = ImageDraw.Draw(image), (0, 0, size * big - 1, size * big - 1), size / 18 * big
            d.rounded_rectangle(edge, 4 * s, fill=INK[dark] if on else "#17181acc" if over else None, outline="#ffffff" if over else INK[dark] if on else MUTED[dark],
                                width=round(1.2 * s))
            if on:
                d.line([(x * s, y * s) for x, y in ((4.8, 9.4), (7.7, 12.2), (13.2, 6))], fill=WINDOW[1], width=round(1.9 * s), joint="curve")
        elif what == "more":
            image = Image.new("RGBA", (size * big, size * big))
            d, s = ImageDraw.Draw(image), size / 30 * big
            if over or on:
                d.ellipse((0, 0, size * big - 1, size * big - 1), fill=(PILL[1] if on else "#17181acc") if over else TRACK[dark])
            for x in (9, 15, 21):
                d.ellipse(((x - 1.7) * s, 13.3 * s, (x + 1.7) * s, 16.7 * s), fill="#ffffff" if over else TEXT[dark])
        else:
            high = self._px(32)
            image = Image.new("RGBA", (size * big, high * big))
            fill = (ACCENT_HOVER if over else ACCENT) if on else None
            ImageDraw.Draw(image).rounded_rectangle((0, 0, size * big - 1, high * big - 1), self._px(7) * big, fill=fill, outline=fill or BORDER[dark], width=big)
        width, height = image.width // big, image.height // big
        marks[key] = ImageTk.PhotoImage(image.resize((width, height), Image.Resampling.LANCZOS), master=self)
        return marks[key]


class Options(Popup):
    """A question with a few answers to pick from. ask() returns the chosen value, or None."""

    @classmethod
    def _ask(cls, app, *how):
        box = cls(app, *how)
        app.wait_window(box)
        return box.choice

    def extra(self, _more):
        """Room for something below the answers."""

    def __init__(self, app, title, question, choices, actions, more=None):
        """choices: (value, text, explanation). actions: value -> (text on the button, colour, colour under the mouse)"""
        super().__init__(app)
        self.choice = None
        self.title(title)
        self.resizable(False, False)
        self.transient(app)
        self.geometry(f"+{app.winfo_rootx() + 150}+{app.winfo_rooty() + 260}")
        ctk.CTkLabel(self, text=question, font=ctk.CTkFont(STRONG, 15), text_color=TEXT,
                     wraplength=480, justify="left").pack(anchor="w", padx=24, pady=(20, 8))
        self.value = tk.StringVar(self, next(iter(actions)))
        for value, text, about in choices:
            ctk.CTkRadioButton(self, text=text, value=value, command=self._show_action, variable=self.value, font=ctk.CTkFont(FONT, 14),
                               text_color=TEXT, fg_color=INK, hover_color=MUTED, border_color=MUTED, radiobutton_width=18,
                               radiobutton_height=18, border_width_checked=5, border_width_unchecked=1).pack(
                anchor="w", padx=24, pady=(8, 0))
            note = ctk.CTkLabel(self, text=about, font=ctk.CTkFont(FONT, 12), text_color=MUTED, height=18)
            note.pack(anchor="w", padx=(50, 24))
            note.bind("<Button-1>", lambda _e, v=value: (self.value.set(v), self._show_action()))
        self.extra(more)
        row = Plain(self)
        row.pack(anchor="e", padx=24, pady=(20, 20))
        button(row, "Cancel", self.destroy, height=34, width=80).pack(side="left", padx=(0, 8))
        self.actions = actions
        self.go = ctk.CTkButton(row, height=34, corner_radius=7, width=110, text_color="#ffffff", font=ctk.CTkFont(STRONG, 13),
                                command=self._done)
        self.go.pack(side="left")
        self._show_action()
        self.bind("<Escape>", lambda _e: self.destroy())
        self.bind("<Return>", lambda _e: self._done())
        self.appear(hold=True)

    def _show_action(self):
        text, colour, hover = self.actions[self.value.get()]
        self.go.configure(text=text, fg_color=colour, hover_color=hover, text_color=ON_ACCENT if colour == ACCENT else "#ffffff")

    def _done(self):
        self.choice = self.value.get()
        self.destroy()


class GetOptions(Options):
    """Asks what "Get new" should download."""

    CHOICES = (
        ("newer", "Newer posts only", "Posts since the last check, or since your last download. Quick."),
        ("all", "Everything, skip files I have", "Goes through all posts and fills any gaps. Slow for long lists."),
        ("overwrite", "Everything, overwrite files I have", "Downloads all posts again and replaces your files. The slowest."),
    )

    @classmethod
    def ask(cls, app, who, filters):
        """filters: the choices of the main window that count here too, in words."""
        box = cls(app, "Get new", f"What do you want to get from {who}?", cls.CHOICES,
                  {value: ("Download", ACCENT, ACCENT_HOVER) for value, _text, _about in cls.CHOICES}, filters)
        app.wait_window(box)
        return box.choice, box.without

    def extra(self, filters):
        self.without = False
        if not filters:
            return
        ctk.CTkLabel(self, text="Your choices in the main window count here too: " + ", ".join(filters) + ".", font=ctk.CTkFont(FONT, 13),
                     text_color=WARN, wraplength=460, justify="left").pack(anchor="w", padx=24, pady=(18, 0))
        box = ctk.CTkCheckBox(self, text="Leave them out this time and get everything", font=ctk.CTkFont(FONT, 13), **CHECK,
                              command=lambda: setattr(self, "without", bool(box.get())))
        box.pack(anchor="w", padx=24, pady=(8, 0))


class RemoveOptions(Options):
    """Asks whether the downloaded files should go too."""

    @classmethod
    def ask(cls, app, who, folders, files):
        """folders: how many of them have files. files: how many images and videos, or None if that isn't known yet."""
        if not folders:
            choices = (("list", "Take off the list", "There are no downloaded files."),)
        else:
            what = "The whole folder goes" if folders == 1 else f"{folders:,} whole folders go"
            count = "" if files is None else f": {files:,} {'image or video' if files == 1 else 'images and videos'}, plus text files"
            choices = (("list", "Only take off the list", "Your downloaded files stay where they are."),
                       ("files", "Take off the list and delete all downloaded files", f"{what} to the Recycle Bin{count}."))
        return cls._ask(app, "Delete", f"Delete {who}?", choices,
                        {"list": ("Take off the list", ACCENT, ACCENT_HOVER), "files": ("Delete files", STOP, STOP_HOVER)})
