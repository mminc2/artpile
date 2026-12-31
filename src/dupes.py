"""Finds files that are stored more than once, and moves the extra copies to the Recycle Bin."""
import hashlib
import logging
import os
import threading
import time
import tkinter as tk
import tkinter.font as tkfont
from dataclasses import dataclass, field
from tkinter import messagebox

import customtkinter as ctk
from PIL import ImageTk

from engine import MODES, History, scan_files, with_text_file
from gallery import File, Loader, play_mark, size_text
from theme import Plain, BORDER, FONT, INK, LINE, MUTED, PANEL, STOP, STOP_HOVER, STRONG, TEXT, WINDOW, Choice, Spinner, Tooltip, button
from trash import recycle

SAMPLE = 65536                      # how much of the end of a file is compared
BATCH = 40                          # files moved at a time
WAYS = {"Same post saved twice": False, "Any identical files": True}


@dataclass
class Copy:
    path: str
    image_id: str
    size: int
    modified: float
    rank: tuple = field(default=(), compare=False)  # the lowest one is kept


class Gone(Exception):
    """The search was stopped."""


def find(db_path, root, everything, tell, wanted, show=lambda found: None):
    """Groups of equal files: [[Copy, Copy, ...]], the one to keep first.
    everything: also files with different numbers, which means reading the end of every file that shares its size.
    tell(done, total) reports how far that is, show([(group number, [Copy, ...])]) what was found since the last time.
    Raises Gone when wanted() turns False."""
    by_size, count = {}, 0
    for _label, name in MODES.values():
        for image_id, path, size, modified in scan_files(os.path.join(root, name)):
            count += 1
            if count % 500 == 0 and not wanted():
                raise Gone
            if size:
                by_size.setdefault(size if everything else (image_id, size), []).append(Copy(path, image_id, size, modified))
    groups = [group for group in by_size.values() if len(group) > 1]
    history = History(db_path)
    order = {name: i for i, (_label, name) in enumerate(MODES.values())}

    def rank(copy):
        """Which one to keep: a favourite, then the creator's folder, then a sorted one, then the oldest."""
        parts = os.path.relpath(copy.path, root).split(os.sep)
        return (copy.image_id not in starred, order.get(parts[0], 9), parts[-2] in ("no_metadata", "invalid_metadata"), copy.modified, copy.path)
    try:
        starred = history.favourite_ids()
        for group in groups:
            for copy in group:
                copy.rank = rank(copy)
        if everything:
            groups = _by_sample(history, groups, tell, wanted, show)
    finally:
        history.close()
    groups = [sorted(group, key=lambda copy: copy.rank) for group in groups]
    return sorted(groups, key=lambda group: -group[0].size * (len(group) - 1))


def _by_sample(history, groups, tell, wanted, show):
    files = sorted((copy for group in groups for copy in group), key=lambda c: c.path)  # by folder, which a hard disk reads fastest
    found, fresh = {}, {}

    def match(copy):
        """Puts a file with the ones that are equal to it."""
        same = found.setdefault((copy.size, known[copy.path]), [])
        same.append(copy)
        if len(same) > 1:
            fresh.setdefault(id(same), []).extend(same if len(same) == 2 else [copy])

    def report():
        show(sorted(fresh.items(), key=lambda item: -item[1][0].size))
        fresh.clear()
    known = history.samples({c.path: (c.size, c.modified) for c in files})
    rows, told = [], time.monotonic()
    done = len(known)
    tell(done, len(files))
    for copy in files:
        if copy.path in known:
            match(copy)
    report()
    read = set(known)
    try:
        for copy in files:
            if copy.path in read:
                continue
            if not wanted():
                raise Gone
            try:
                with open(copy.path, "rb") as f:
                    f.seek(max(0, copy.size - SAMPLE))
                    known[copy.path] = hashlib.blake2b(f.read(SAMPLE), digest_size=16).digest()
                rows.append((copy.path, copy.size, copy.modified, known[copy.path]))
                match(copy)
            except OSError as e:
                logging.info("Can't compare %s: %s", copy.path, e)
            done += 1
            if time.monotonic() - told > 1:
                history.save_samples(rows)
                rows, told = [], time.monotonic()
                tell(done, len(files))
                report()
    finally:
        history.save_samples(rows)
    report()
    return [group for group in found.values() if len(group) > 1]


def identical(one, other):
    """Compares two files completely. False as well when they turn out to be one and the same file."""
    try:
        if os.path.samefile(one, other) or os.path.getsize(one) != os.path.getsize(other):
            return False
        with open(one, "rb") as a, open(other, "rb") as b:
            while True:
                x, y = a.read(1 << 22), b.read(1 << 22)
                if x != y:
                    return False
                if not x:
                    return True
    except OSError:
        return False


def alike(one, other):
    """Compares the start, middle and end of two files. Enough for two copies of the same post, and much less to read."""
    try:
        size = os.path.getsize(one)
        if os.path.samefile(one, other) or size != os.path.getsize(other):
            return False
        with open(one, "rb") as a, open(other, "rb") as b:
            for start in sorted({0, max(0, (size - SAMPLE) // 2), max(0, size - SAMPLE)}):
                a.seek(start)
                b.seek(start)
                if a.read(SAMPLE) != b.read(SAMPLE):
                    return False
        return True
    except OSError:
        return False


def present(paths):
    """Those that are on the disk. Lists each folder once, which is much faster than asking for every file."""
    folders = {}
    for path in paths:
        folders.setdefault(os.path.dirname(path), []).append(path)
    found = set()
    for folder, inside in folders.items():
        try:
            names = {name.lower() for name in os.listdir(folder)}
        except FileNotFoundError:
            continue
        except OSError:  # can't tell, so they stay on the list
            found.update(inside)
            continue
        found.update(path for path in inside if os.path.basename(path).lower() in names)
    return found


def move(db_path, pairs, tell, wanted, bin_=recycle, full=True, went=lambda paths: None):
    """pairs: [(extra, kept)]. Moves the extras, each only after it was compared with the one that stays:
    completely, or with full=False only in a few places when both have the same number. went(paths) is told after each batch.
    Returns (paths that went, paths that stayed)."""
    pairs = sorted(pairs, key=lambda pair: pair[0].path)  # by folder, which a hard disk reads fastest
    gone, stayed = [], []
    for start in range(0, len(pairs), BATCH):
        if not wanted():
            break
        ready, before = [], len(gone)
        for extra, kept in pairs[start:start + BATCH]:
            if not wanted():
                break
            (ready.append((extra, kept)) if (alike if not full and extra.image_id == kept.image_id else identical)(extra.path, kept.path) else stayed.append(extra.path))
        if ready and wanted():
            bin_([path for extra, _kept in ready for path in with_text_file(extra.path)])
            history = History(db_path)
            try:
                for extra, kept in ready:
                    if os.path.exists(extra.path):
                        stayed.append(extra.path)
                    else:
                        history.removed(extra.image_id, extra.path, kept.path)
                        gone.append(extra.path)
            finally:
                history.close()
        went(gone[before:])
        tell(len(gone) + len(stayed), len(pairs))
    logging.info("Duplicates: %d moved to the Recycle Bin, %d stayed", len(gone), len(stayed))
    return gone, stayed


class Duplicates(Plain):
    """Takes the place of the wall until it is closed."""
    ROW, THUMB = 226, 160

    def __init__(self, parent, app, db_path, root, begin, back):
        """begin(window) says whether files may be moved now, and then keeps the program busy. back() is called after closing."""
        super().__init__(parent, height=80)
        self.grid_propagate(False)
        self.back, self.leaving = back, False
        self.app, self.db_path, self.root, self.begin = app, db_path, root, begin
        self.number, self.working, self.moving = 0, False, False
        self.full = False            # whether the list came from "Any identical files"
        self.rows = []               # [extra, group]; the first of a group is kept
        self.off = set()             # paths without a tick
        self.groups = {}             # while searching: number -> group
        self.chosen = set()          # paths that were swapped to be kept
        self.pictures, self.job = {}, None
        self.started = (0.0, 0)
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(4, weight=1)
        font = ctk.CTkFont(FONT, 13)
        head = Plain(self)
        head.grid(row=0, column=0, sticky="ew", padx=24)
        self.leave = button(head, "‹  Back", self.close, height=32)
        self.leave.pack(side="left")
        Tooltip([self.leave], "Back to My Library. (Esc)")
        ctk.CTkLabel(head, text="Find duplicates", font=ctk.CTkFont(STRONG, 17), text_color=TEXT).pack(side="left", padx=(14, 0))
        self.hint = ctk.CTkLabel(self, text="", font=font, text_color=MUTED, justify="left", wraplength=600)
        self.hint.grid(row=1, column=0, sticky="w", padx=24, pady=(8, 10))
        self.bind("<Configure>", lambda e: self.hint.configure(wraplength=min(900, int((e.width - 60) / ctk.ScalingTracker.get_window_scaling(self)))))
        bar = Plain(self)
        bar.grid(row=2, column=0, sticky="ew", padx=24, pady=(0, 8))
        self.way = Choice(bar, slides=True, values=list(WAYS), command=lambda _v: self._explain())
        self.way.set(next(iter(WAYS)))
        self.way.pack(side="left")
        self.search = button(bar, "Search", self.look, height=32, width=80)
        self.search.pack(side="left", padx=(8, 0))
        self.status = ctk.CTkLabel(bar, text="", font=font, text_color=MUTED)
        self.status.pack(side="left", padx=(12, 0))
        self.spinner = Spinner(bar)
        box = Plain(self)
        head = Plain(self, height=28)
        head.grid(row=3, column=0, sticky="ew", padx=(24, 4))
        self.titles = [ctk.CTkLabel(head, text=text, font=ctk.CTkFont(STRONG, 14), text_color=TEXT, height=20) for text in ("Keep", "Remove")]
        box.grid(row=4, column=0, sticky="nsew", padx=(24, 4))
        box.grid_columnconfigure(0, weight=1)
        box.grid_rowconfigure(0, weight=1)
        self.canvas = tk.Canvas(box, highlightthickness=0, borderwidth=0, height=40)
        self.canvas.grid(row=0, column=0, sticky="nsew")
        self.scroll = ctk.CTkScrollbar(box, command=self.canvas.yview)
        self.scroll.grid(row=0, column=1, sticky="ns")
        self.canvas.configure(yscrollcommand=self._moved)
        self.canvas.bind("<Configure>", lambda _e: self._later())
        self.canvas.bind("<MouseWheel>", self._wheel)
        self.canvas.bind("<Button-1>", self._click)
        self.canvas.bind("<Double-Button-1>", self._double_click)
        self.canvas.bind("<Motion>", lambda e: self.canvas.configure(cursor="hand2" if self._at(e)[1] else ""))
        self.at, self.keyed = 0, False  # the pair the arrow keys are on, and whether to show it
        self.canvas.configure(takefocus=1)
        for event, on in (("<<TraverseIn>>", True), ("<FocusOut>", False)):
            self.canvas.bind(event, lambda _e, on=on: self._show_line(on))
        for key, step in (("<Up>", -1), ("<Down>", 1), ("<Prior>", -3), ("<Next>", 3), ("<Home>", -10 ** 9), ("<End>", 10 ** 9)):
            self.canvas.bind(key, lambda _e, s=step: self._step(s))
        for key, part in (("<space>", "tick"), ("<s>", "swap"), ("<S>", "swap")):
            self.canvas.bind(key, lambda _e, p=part: self._do(self.at, p) if self.at < len(self.rows) and not self.moving else None)
        self.place = None
        foot = Plain(self)
        foot.grid(row=5, column=0, sticky="ew", padx=24, pady=(10, 14))
        self.every = button(foot, "Untick all", self._tick_all, height=34, text_color_disabled=MUTED)
        self.every.pack(side="left")
        self.total = ctk.CTkLabel(foot, text="", font=font, text_color=TEXT)
        self.total.pack(side="left", padx=(12, 0))
        self.go = ctk.CTkButton(foot, text="Move to Recycle Bin", height=34, corner_radius=7, fg_color=STOP, hover_color=STOP_HOVER,
                                text_color="#ffffff", text_color_disabled=MUTED, font=ctk.CTkFont(STRONG, 13), command=self._move)
        self.go.pack(side="right")
        Tooltip([self.go], "Each file under Remove is first compared with the one under Keep. Its text file goes along.")
        self.loader = Loader(lambda *picture: app.messages.put(("copy_picture", (self, picture))))
        self._explain()
        self._count()
        self.look()

    # -- searching
    def _explain(self):
        self.hint.configure(text="Compares every image and video in your library, also when they were posted separately. The first search can "
                            "take half an hour or more for a very large library. Duplicates show as they are found, and you can stop and go on later." if WAYS[self.way.get()] else
                            "Finds files you have in more than one folder, for example under a creator and under a model. Quick.")

    def look(self):
        if self.moving:
            return self._halt()
        if self.working:
            return self.stop()
        self.number += 1
        number, everything = self.number, WAYS[self.way.get()]
        self.full = everything
        self.rows, self.off, self.groups, self.chosen = [], set(), {}, set()
        self.pictures.clear()
        self.started = (time.monotonic(), None)
        self._busy(True, "Looking through your library")
        self._count()
        self._later()
        say = self.app.messages.put

        def work():
            try:
                groups = find(self.db_path, self.root, everything, lambda done, total: say(("copies_step", (self, number, done, total))),
                              lambda: self.number == number, lambda found: say(("copies_part", (self, number, found))))
            except Gone:
                return
            except Exception as e:
                logging.exception("Looking for duplicates failed")
                groups = str(e) or type(e).__name__
            say(("copies", (self, number, groups)))
        threading.Thread(target=work, daemon=True).start()

    def stop(self):
        self.number += 1
        if not self.moving:
            self._busy(False, "Stopped. These were found so far." if self.rows else "Stopped. Search again to go on.")
            self._count()

    def _halt(self):
        """Stops moving, after the files that Windows is busy with."""
        self.number += 1
        self.search.configure(state="disabled")
        self.status.configure(text="Stopping")

    def _busy(self, on, text):
        self.working = on
        self.search.configure(text="Stop" if on else "Search", state="normal")
        self.way.configure(state="disabled" if on else "normal")
        self.status.configure(text=text)
        (self.spinner.start if on else self.spinner.stop)()

    def step(self, number, done, total):
        if number != self.number:
            return
        then, first = self.started
        if first is None:
            self.started = then, first = time.monotonic(), done
        seconds = time.monotonic() - then
        left = ""
        if done > first and seconds > 5:
            minutes = (total - done) * seconds / (done - first) / 60
            left = f", about {minutes:.0f} min left" if minutes >= 1.5 else ", about a minute left"
        self.status.configure(text=f"{'Moved' if self.moving else 'Compared'} {done:,} of {total:,}{left}")

    def part(self, number, found):
        """Adds what was found so far. New ones go to the end, so nothing moves under the mouse."""
        if number != self.number or not found:
            return
        for name, copies in found:
            group = self.groups.get(name)
            if group is None:
                group = self.groups[name] = [min(copies, key=lambda copy: copy.rank)]
            for copy in copies:
                if copy is group[0]:
                    continue
                if copy.rank < group[0].rank and group[0].path not in self.chosen:  # a better one to keep
                    group.insert(0, copy)
                    self.rows.append([group[1], group])
                else:
                    group.append(copy)
                    self.rows.append([copy, group])
        self._count()
        self._later()

    def found(self, number, groups):
        if number != self.number:
            return
        if isinstance(groups, str):
            return self._busy(False, f"That didn't work: {groups}")
        if not self.groups:  # otherwise they are in the list already
            self.rows = [[copy, group] for group in groups for copy in group[1:]]
            self.canvas.yview_moveto(0)
        self._busy(False, "" if self.rows else "No duplicates found.")
        self._count()
        self._later()

    # -- choosing
    def _ticked(self):
        return [row for row in self.rows if row[0].path not in self.off]

    def _count(self):
        ticked = self._ticked()
        size = sum(copy.size for copy, _group in ticked)
        size = f"{size / 1e9:.2f} GB" if size >= 1e9 else size_text(size)
        self.total.configure(text=f"{len(ticked):,} of {len(self.rows):,} ticked to remove, {size}" if self.rows else "")
        ready = not self.working and not self.moving
        self.go.configure(state="normal" if ticked and ready else "disabled")
        self.every.configure(text="Tick all" if self.rows and not ticked else "Untick all", state="normal" if self.rows and ready else "disabled")

    def _tick_all(self):
        self.off = {copy.path for copy, _group in self.rows} if self._ticked() else set()
        self._count()
        self._later()

    def _at(self, event):
        i = int(self.canvas.canvasy(event.y) // self._px(self.ROW))
        if not 0 <= i < len(self.rows) or self.moving:
            return None, None
        left, top, right, bottom = self._swap_box(i)
        y, half, (keep, remove) = self.canvas.canvasy(event.y), self._px(self.THUMB) // 2, self._middles()
        part = ("tick" if event.x < self._px(36) else "swap" if left <= event.x < right and top <= y < bottom else
                "keep" if abs(event.x - keep) < half else "remove" if abs(event.x - remove) < half else None)
        return i, part

    def _middles(self):
        """Where the two columns are."""
        left, width = self._px(36), self.canvas.winfo_width() - self._px(36)
        return left + width // 4, left + width * 3 // 4

    def _swap_box(self, i):
        keep, remove = self._middles()
        middle, center = (keep + remove) // 2, i * self._px(self.ROW) + self._px(10) + self._px(self.THUMB) // 2
        return middle - self._px(30), center - self._px(15), middle + self._px(30), center + self._px(15)

    def _double_click(self, event):
        i, part = self._at(event)
        if part in ("tick", "swap"):
            return self._click(event)
        if part:
            path = (self.rows[i][1][0] if part == "keep" else self.rows[i][0]).path
            if os.path.isfile(path):
                os.startfile(path)
        return None

    def _show_line(self, on):
        self.keyed = on
        self._later()

    def _step(self, step):
        """The arrow keys go through the pairs."""
        self.at = max(0, min(len(self.rows) - 1, self.at + step))
        row, height = self._px(self.ROW), self.canvas.winfo_height()
        top, bottom = self.canvas.canvasy(0), self.canvas.canvasy(0) + height
        if self.at * row < top or (self.at + 1) * row > bottom:
            self.canvas.yview_moveto((self.at if self.at * row < top else max(0, self.at + 1 - height // row)) / max(1, len(self.rows)))
        self._show_line(True)

    def _click(self, event):
        i, part = self._at(event)
        if part in ("tick", "swap"):
            self._do(i, part)

    def _do(self, i, part):
        copy, group = self.rows[i]
        if part == "tick":
            self.off ^= {copy.path}
        else:  # keep the other one
            kept = group[0]
            at = group.index(copy)
            group[0], group[at] = copy, kept
            self.chosen.add(copy.path)
            self.rows[i][0] = kept
            if copy.path in self.off:
                self.off = self.off - {copy.path} | {kept.path}
        self._count()
        self._later()

    # -- moving
    def _move(self):
        pairs = [(copy, group[0]) for copy, group in self._ticked()]
        if not pairs or self.working or self.moving:
            return
        if len(pairs) == 1:
            remove, keep = (os.path.relpath(copy.path, self.root) for copy in pairs[0])
            text = (f"Move this file to the Recycle Bin?\n{remove}\n\nThis file is kept and stays where it is:\n{keep}\n\n"
                    "The program won't download the removed file again")
        else:
            text = (f"Move the {len(pairs):,} ticked files under \"Remove\" to the Recycle Bin?\n\n"
                    "The files under \"Keep\" are not touched and stay where they are.\n\nThe program won't download the removed files again")
        if not messagebox.askyesno("Move to the Recycle Bin?", text + ", unless \"Overwrite existing files\" is ticked.",
                                   parent=self) or not self.begin(self):
            return
        self.number += 1
        number, self.moving, self.started = self.number, True, (time.monotonic(), None)
        self.rows.sort(key=lambda row: row[0].path)  # the order they go in, so the list gets shorter from the top
        self.at = 0
        self.canvas.yview_moveto(0)
        self._busy(True, "Comparing and moving")
        self._count()
        self._later()
        files = {copy.path for _copy, group in self.rows for copy in group}
        hwnd, say, full = int(self.app.wm_frame(), 16), self.app.messages.put, self.full

        def work():
            try:
                answer = move(self.db_path, pairs, lambda done, total: say(("copies_step", (self, number, done, total))),
                              lambda: self.number == number, lambda paths: recycle(paths, hwnd), full,
                              lambda paths: say(("copies_went", (self, paths))))
            except Exception as e:
                logging.exception("Moving duplicates failed")
                answer = [], [str(e)]
            there = None
            if not self.leaving and os.path.isdir(self.root):
                there = present(files)
            say(("copies_moved", (self, *answer, self.number != number, there)))
        threading.Thread(target=work, daemon=True).start()

    def went(self, paths):
        """Takes files off the list while the others are still being moved."""
        self._keep_only(lambda path, paths=set(paths): path not in paths)

    def _keep_only(self, there):
        """Leaves the groups that still have more than one file."""
        for _copy, group in self.rows:
            if not all(there(copy.path) for copy in group):
                group[:] = [copy for copy in group if there(copy.path)]
        self.rows = [row for row in self.rows if any(row[0] is copy for copy in row[1][1:])]
        self.at = max(0, min(self.at, len(self.rows) - 1))
        self._count()
        self._later()

    def moved(self, _gone, stayed, stopped=False, there=None):
        """Afterwards the list shows what is left on the disk."""
        self.moving = False
        if self.leaving:
            return self.close()
        self._keep_only(lambda path: there is None or path in there)
        self.canvas.yview_moveto(0)
        freed = f"{'Stopped. ' if stopped else ''}{len(_gone):,} moved to the Recycle Bin."
        freed += f" {len(self.rows):,} left." if stopped else ""
        self._busy(False, freed + (f" {len(stayed):,} stayed, because they turned out to differ or were in use." if stayed else ""))
        self._count()
        self._later()

    def close(self):
        if self.moving:
            self.leaving = True
            return self._halt()
        self.number += 1
        self.loader.want([])
        self.destroy()
        self.back()

    # -- drawing
    def _px(self, n):
        return int(n * ctk.ScalingTracker.get_window_scaling(self))

    def _moved(self, first, last):
        if (first, last) != self.place:
            self.place = (first, last)
            self.scroll.set(first, last)
            self._later()

    def _wheel(self, event):
        if self.canvas.yview() != (0.0, 1.0):
            self.canvas.yview_scroll(-1 if event.delta > 0 else 1, "units")

    def picture(self, key, _size, image, _dimensions):
        self.pictures[key] = ImageTk.PhotoImage(image) if image else None
        self._later()

    def _later(self):
        if self.job is None:
            self.job = self.after(30, self._paint)

    @staticmethod
    def _end(text, font, width):
        """Shortens a path at the start, because its end says the most."""
        if font.measure(text) <= width:
            return text
        while text and font.measure("…" + text) > width:
            text = text[1:]
        return "…" + text

    def _paint(self):
        self.job = None
        c, px = self.canvas, self._px
        dark = ctk.get_appearance_mode() == "Dark"
        row, width, height = px(self.ROW), c.winfo_width(), c.winfo_height()
        c.configure(bg=WINDOW[dark], yscrollincrement=row, scrollregion=(0, 0, width, max(height, len(self.rows) * row)))
        c.delete("all")
        font = tkfont.Font(family=FONT, size=-px(12))
        first = int(max(0, c.canvasy(0)) // row)
        jobs, visible = [], self.rows[first:first + height // row + 2]
        thumb = px(self.THUMB)
        for i, (copy, group) in enumerate(visible, first):
            y = i * row
            center, r, x = y + px(10) + thumb // 2, px(8), px(16)
            on = copy.path not in self.off
            c.create_rectangle(x - r, center - r, x + r, center + r, fill=INK[dark] if on else WINDOW[dark], outline=MUTED[dark])
            if on:
                c.create_line(x - r * .5, center, x - r * .1, center + r * .45, x + r * .55, center - r * .45, fill=PANEL[dark], width=px(2))
            for file, middle in zip((group[0], copy), self._middles()):
                source = group[0] if self.moving else file  # a file that is about to go must not be open, and the other one looks the same
                video = source.path.lower().endswith((".mp4", ".webm"))
                if source.path not in self.pictures:
                    jobs.append((source.path, thumb, File(source.path, "", "", video, key=f"{source.image_id}_HD")))
                elif self.pictures[source.path]:
                    c.create_image(middle, center, image=self.pictures[source.path])
                    if video:
                        play_mark(c, middle, center, thumb // 9)
                else:
                    c.create_text(middle, center, text="No preview", font=font, fill=MUTED[dark])
                folder, name = os.path.split(os.path.relpath(file.path, self.root))
                room = self._middles()[1] - self._middles()[0] - px(24)
                c.create_text(middle, y + thumb + px(24), text=self._end(folder, font, room), font=font, fill=MUTED[dark])
                c.create_text(middle, y + thumb + px(42), text=f"{name}, {size_text(file.size)}", font=font, fill=TEXT[dark])
            if not self.moving:
                left, top, right, bottom = self._swap_box(i)
                c.create_rectangle(left, top, right, bottom, fill=PANEL[dark], outline=BORDER[dark])
                c.create_text((left + right) // 2, (top + bottom) // 2, text="Swap", font=font, fill=TEXT[dark])
            c.create_line(0, y + row - 1, width, y + row - 1, fill=LINE[dark])
            if self.keyed and i == self.at:
                c.create_rectangle(px(1), y + px(1), width - px(2), y + row - px(2), outline=TEXT[dark], width=px(2))
        for title, middle in zip(self.titles, self._middles()):
            title.place(x=middle / (px(100) / 100), rely=.5, anchor="center")
        if len(self.pictures) > 200:
            shown = {file.path for copy, group in visible for file in (copy, group[0])}
            self.pictures = {path: p for path, p in self.pictures.items() if path in shown}
        self.loader.want(jobs)
