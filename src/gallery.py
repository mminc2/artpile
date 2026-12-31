"""Files as thumbnails or as a detailed list."""
import io
import logging
import os
import re
import subprocess
import threading
import time
import tkinter as tk
import tkinter.font as tkfont
import webbrowser
from collections import OrderedDict
from dataclasses import dataclass

import customtkinter as ctk
import httpx
from PIL import Image, ImageDraw, ImageOps, ImageTk

import facts
import key as own_key
from theme import BRIGHT, INK, TEXT, TRACK, PlaceTip, Tooltip, Turning, heart_mark
from frames import video_frame
from engine import IMAGES_API, likes_of, media_url, posted, ssl_context

KEEP = 2000                     # newest files kept in the list
PICTURES = 200                  # thumbnails kept in memory, fewer when they are large
VIEWS = {                       # view -> smallest, largest and usual thumbnail size
    "details": (30, 320, 30),
    "thumbnails": (56, 400, 200),
}
OLD_VIEWS = {"small": 56, "medium": 100, "large": 200}  # names in the settings of earlier versions
LOADED = (64, 128, 256, 512, 1024)  # sizes that are read from the disk, everything between is made from the next one
COLUMNS = (("Name", 104), ("Size", 66), ("Dimensions", 128), ("Date modified", 100), ("Date posted", 128), ("Likes", 92), ("Hearts", 66),
           ("File URL", 0))
RED = "#ff5d6c"
GAP = 6                         # between thumbnails
RATIO = .7                      # width by height of a file that wasn't measured yet
TEXTS = ("Name", "File URL")     # sorted from A first, the others from the newest or largest


@dataclass
class File:
    path: str
    url: str                     # where the file was downloaded from
    source: str                  # address given by Civitai, used for video stills
    is_video: bool
    size: int = 0
    modified: float = 0.0
    width: int = 0
    height: int = 0
    key: str = ""                # in the download history
    creator: str = ""
    posted: float | None = None  # when, on Civitai. 0 = Civitai doesn't have it, None = not looked up yet
    likes: tuple | None = None   # (likes, hearts). () = Civitai doesn't have it, None = not looked up yet
    measured: bool = False       # whether the dimensions were looked at, also when they can't be read

    @classmethod
    def from_item(cls, path, item, quality):
        file = cls._make(path, item["url"], quality, item.get("type") == "video", f"{item['id']}_{quality}")
        when = posted(item)
        file.posted = when.timestamp() if when else None
        file.likes = likes_of(item)
        return file

    @classmethod
    def from_row(cls, row):
        key, path, url, quality = row
        file = cls._make(path, url or "", quality, path.lower().endswith((".mp4", ".webm")), key)
        if not url or "civitai.com/images/" in url:  # its address isn't known, but its page is
            file.url, file.source = f"https://civitai.com/images/{key.split('_')[0]}", ""
        return file

    @classmethod
    def _make(cls, path, source, quality, is_video, key):
        file = cls(path, media_url({"url": source}, quality), source, is_video, key=key)
        try:
            info = os.stat(path)
            file.size, file.modified = info.st_size, info.st_mtime
        except OSError:
            pass
        return file


def size_text(n):
    return f"{n / 1e6:.1f} MB" if n >= 1e6 else f"{n / 1e3:.0f} KB"


def video_dimensions(path):
    """Reads width and height from an .mp4 header. Returns (0, 0) if unknown."""
    with open(path, "rb") as f:
        end = os.fstat(f.fileno()).st_size
        start = 0
        while start + 8 <= end:
            f.seek(start)
            head = f.read(16)
            length, kind = int.from_bytes(head[:4], "big"), head[4:8]
            if length == 1:
                length = int.from_bytes(head[8:16], "big")
            elif length == 0:
                length = end - start
            if length < 8:
                break
            if kind == b"moov":
                f.seek(start)
                moov = f.read(min(length, 20_000_000))
                at = moov.find(b"tkhd")
                while at >= 4:
                    box = moov[at - 4:at - 4 + int.from_bytes(moov[at - 4:at], "big")]
                    if len(box) >= 84:
                        width, height = (int.from_bytes(part, "big") >> 16 for part in (box[-8:-4], box[-4:]))
                        if width and height:  # sound tracks have none
                            return width, height
                    at = moov.find(b"tkhd", at + 4)
                break
            start += length
    return 0, 0


class Loader:
    """Makes thumbnails on background threads, only for files in view."""

    def __init__(self, deliver, threads=2):
        self.deliver = deliver
        self.wanted = []
        self.busy = set()
        self.ready = threading.Condition()
        self.client = None
        self.stills = OrderedDict()  # (path, width) -> JPEG, so changing view doesn't download again
        for _ in range(threads):
            threading.Thread(target=self._work, daemon=True).start()

    def want(self, jobs):
        """jobs: list of (file key, thumbnail size, File)"""
        with self.ready:
            self.wanted = [job for job in jobs if job[:2] not in self.busy]
            if self.wanted:
                self.ready.notify_all()

    def _connect(self):
        with self.ready:
            if self.client is None:
                self.client = httpx.Client(timeout=30, follow_redirects=True, verify=ssl_context(),
                                           headers={"User-Agent": "Artpile/1.0"}, auth=own_key.sign)

    def connection(self):
        self._connect()
        return self.client

    def picture(self, file, size):
        """One larger picture, for the details window. Call from a background thread."""
        self._connect()
        image, dimensions = self._open(io.BytesIO(self._still(file, 1600)) if file.is_video else file.path, size)
        if not file.width:
            file.width, file.height = video_dimensions(file.path) if file.is_video else dimensions
        return image

    def _work(self):
        while True:
            with self.ready:
                while not self.wanted:
                    self.ready.wait()
                job = self.wanted.pop(0)
                self.busy.add(job[:2])
            self._connect()
            key, size, file = job
            image, dimensions = None, (0, 0)
            try:
                if file.is_video:
                    try:
                        dimensions = video_dimensions(file.path)
                    except OSError:
                        pass
                    image, _ = self._open(io.BytesIO(self._still(file)), size)
                else:
                    image, dimensions = self._open(file.path, size)
            except Exception as e:
                logging.info("No preview for %s: %s", os.path.basename(file.path), e)
            self.deliver(key, size, image, dimensions)
            with self.ready:
                self.busy.discard(job[:2])

    @staticmethod
    def _open(source, size):
        with Image.open(source) as image:
            width, height = image.size
            if image.getexif().get(0x0112, 1) >= 5:  # photo stored on its side
                width, height = height, width
            image.draft("RGB", (size * 2, size * 2))  # much faster for large JPEGs
            image.thumbnail((size * 2, size * 2), Image.Resampling.BILINEAR)
            image = ImageOps.exif_transpose(image)
            image.thumbnail((size, size), Image.Resampling.LANCZOS)
            return image.convert("RGBA"), (width, height)

    def _still(self, file, width=450):
        key = (file.path, width)
        with self.ready:
            if key in self.stills:
                return self.stills[key]
        try:
            image = video_frame(file.path, width)
        except OSError as e:
            logging.info("Asking Civitai for a preview of %s: %s", os.path.basename(file.path), e)
            image = self._online_still(file, width)
        out = io.BytesIO()
        image.save(out, "JPEG", quality=88)
        with self.ready:
            self.stills[key] = out.getvalue()
            while len(self.stills) > 300:
                self.stills.popitem(last=False)
        return out.getvalue()

    def _online_still(self, file, width):
        if not file.source:  # not downloaded by this program, so Civitai has to say where the video is
            items = self.client.get(f"{IMAGES_API}?imageId={file.key.split('_')[0]}&nsfw=X").json().get("items")
            if not items:
                raise ValueError("no longer on Civitai")
            file.source = items[0]["url"]
        address = re.sub(r"/(original=true|width=\d+)[^/]*/", f"/anim=false,transcode=true,width={width}/", file.source)
        response = self.client.get(address)
        response.raise_for_status()
        if not response.headers.get("content-type", "").startswith("image/"):
            raise ValueError("no still frame")
        with Image.open(io.BytesIO(response.content)) as image:
            image.thumbnail((width, width))
            return image.convert("RGB")


def play_mark(canvas, x, y, r):
    """The sign on the picture of a video."""
    canvas.create_oval(x - r, y - r, x + r, y + r, fill="#17181a", outline="#ffffff")
    canvas.create_polygon(x - r * .3, y - r * .5, x - r * .3, y + r * .5, x + r * .55, y, fill="#ffffff")


def view_icon(view, color, dark_color):
    """Draws the picture for a view button."""
    def picture(color):
        return _draw_icon(view, color)

    return ctk.CTkImage(picture(color), picture(dark_color), size=(20, 20))


def _draw_icon(view, color):
    s = 80  # drawn large, shown at 20
    image = Image.new("RGBA", (s, s))
    d = ImageDraw.Draw(image)
    if view == "details":
        for y in (14, 32, 50, 68):
            d.rectangle((6, y - 4, 16, y + 4), fill=color)
            d.rectangle((24, y - 4, 74, y + 4), fill=color)
    elif view == "wall":  # one large picture with three small ones beside it
        d.rounded_rectangle((3, 10, 49, 70), 5, fill=color)
        for y in (10, 32, 54):
            d.rounded_rectangle((56, y, 77, y + 16), 4, fill=color)
    else:
        r = 38
        w = max(5, r // 5)
        d.rectangle((40 - r, 40 - int(r * .8), 40 + r, 40 + int(r * .8)), outline=color, width=w)
        d.polygon((40 - r + w, 40 + int(r * .8) - w, 40 - r // 5, 40 - r // 4, 40 + r - w, 40 + int(r * .8) - w),
                  fill=color)
    return image


class ViewButtons(ctk.CTkFrame):
    """A slider for the thumbnail size, and buttons for the list and the thumbnails. Each has its own size.
    command(view, size) is called after every change. views: like VIEWS. icons: view -> its picture and tooltip."""

    ICONS = {"details": ("details", "Show as a list"), "thumbnails": ("thumbnails", "Show as thumbnails")}

    def __init__(self, parent, command, back, selected, hover, views=VIEWS, icons=ICONS):
        super().__init__(parent, fg_color=back, corner_radius=6)
        self.command, self.back, self.selected = command, back, selected
        self.views, self.usual = views, list(views)[-1]
        self.view, self.sizes = self.usual, {view: usual for view, (_low, _high, usual) in views.items()}
        self.slider = ctk.CTkSlider(self, from_=0, to=1, width=120, height=16, fg_color=TRACK, progress_color=INK, button_color=INK,
                                    button_hover_color=TEXT, command=self._resized)
        self.slider.grid(row=0, column=0, padx=(0, 10))
        Tooltip([self.slider], "Thumbnail size")
        self.buttons = {}
        for i, view in enumerate(views):
            button = ctk.CTkButton(self, text="", width=34, height=24, corner_radius=5, fg_color=back,
                                   hover_color=hover, image=view_icon(icons[view][0], "#36424c", "#c9ced4"),
                                   command=lambda v=view: self.choose(v))
            button.grid(row=0, column=i + 1, padx=(3 if i == 0 else 1, 3 if i == len(views) - 1 else 1), pady=2)
            self.buttons[view] = button
            Tooltip([button], icons[view][1])

    def choose(self, view):
        for name, button in self.buttons.items():
            button.configure(fg_color=self.selected if name == view else self.back)
        self.view = view
        low, high, _usual = self.views[view]
        self.slider.set((self.sizes[view] - low) / (high - low))
        self.command(view, self.sizes[view])

    def _resized(self, value):
        low, high, _usual = self.views[self.view]
        self.sizes[self.view] = round(low + (high - low) * value)
        self.command(self.view, self.sizes[self.view])

    def state(self):
        """What to save in the settings."""
        return {"view": self.view, **self.sizes}

    def restore(self, saved):
        """Takes what state() gave, or the name of a view from an earlier version."""
        if isinstance(saved, str):
            saved = {"view": "thumbnails", "thumbnails": OLD_VIEWS[saved]} if saved in OLD_VIEWS else {"view": saved}
        saved = saved if isinstance(saved, dict) else {}
        for view, (low, high, _usual) in self.views.items():
            if type(saved.get(view)) is int:
                self.sizes[view] = max(low, min(saved[view], high))
        self.choose(saved["view"] if saved.get("view") in tuple(self.views) else self.usual)


class Gallery(ctk.CTkFrame):
    def __init__(self, parent, deliver, font, colors, on_open, db_path, favourites, on_delete):
        """on_open(file, gallery) is called when a file is double-clicked, on_delete(files, gallery) to delete the selected ones.
        deliver(...) is called on a background thread and must bring its
        arguments back to the window's thread, which then calls receive()."""
        super().__init__(parent, fg_color=colors["back"], corner_radius=6, height=80)
        self.grid_propagate(False)
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(1, weight=1)
        self.family, self.colors, self.on_open = font, colors, on_open
        self.note = self.empty = ""
        self.loading = False         # whether the files of the list are still being looked for
        self.header = tk.Canvas(self, highlightthickness=0, borderwidth=0, height=26)
        self.header.grid(row=0, column=0, sticky="ew", padx=(0, 6), pady=(4, 0))
        self.canvas = tk.Canvas(self, highlightthickness=0, borderwidth=0, height=40)
        self.canvas.grid(row=1, column=0, sticky="nsew", padx=(0, 6), pady=(2, 0))
        self.scroll = ctk.CTkScrollbar(self, height=40, command=self.canvas.yview)
        self.scroll.grid(row=1, column=1, sticky="ns", pady=4)
        self.sideways = ctk.CTkScrollbar(self, orientation="horizontal", command=self.canvas.xview)  # only while columns don't fit
        self.canvas.configure(yscrollcommand=self._moved, xscrollcommand=self._moved_sideways, xscrollincrement=1)
        self.header.configure(xscrollincrement=1)
        self.canvas.bind("<Configure>", lambda _e: self._later())
        self.canvas.bind("<MouseWheel>", self._wheel)
        self.canvas.bind("<Shift-MouseWheel>", self._wheel_sideways)
        self.canvas.bind("<Button-1>", self._click)
        self.canvas.bind("<Double-Button-1>", self._double_click)
        self.canvas.bind("<Delete>", lambda _e: self.delete_selected())
        self.canvas.bind("<Return>", lambda _e: self._open_selected())
        for name in ("<Control-a>", "<Control-A>"):
            self.canvas.bind(name, lambda _e: self.select(self._order()))
        self.canvas.bind("<Button-3>", self._menu)
        self.canvas.bind("<Motion>", self._hover)
        self.canvas.bind("<Leave>", self._left)
        self.header.bind("<Button-1>", self._click_title)
        self.header.bind("<Motion>", self._hover_title)
        self.header.bind("<Leave>", self._hover_title)
        self.menu = tk.Menu(self, tearoff=False)
        # The keyboard: arrow keys go through the files, with Shift they select a range
        self.at, self.keyed = None, False  # key of the file the arrow keys are on, and whether to show that
        self.canvas.configure(takefocus=lambda _n=None: int(bool(self.files and self.canvas.winfo_viewable())))
        self.canvas.bind("<<TraverseIn>>", lambda _e: self._show_at(True))
        for event in ("<FocusIn>", "<FocusOut>"):
            self.canvas.bind(event, lambda _e: self._later())
        for name, step in (("Left", -1), ("Right", 1), ("Up", "up"), ("Down", "down"), ("Prior", "page up"), ("Next", "page down"),
                           ("Home", "first"), ("End", "last")):
            self.canvas.bind(f"<{name}>", lambda _e, s=step: self._step(s, False))
            self.canvas.bind(f"<Shift-{name}>", lambda _e, s=step: self._step(s, True))
        self.canvas.bind("<space>", lambda _e: self.at in self.files and self.select(self.selected ^ {self.at}))
        for name in ("<f>", "<F>"):
            self.canvas.bind(name, lambda _e: self._favourite())
        for name in ("<App>", "<Shift-F10>"):
            self.canvas.bind(name, self._menu_here)
        self.title_at = None         # the column title the arrow keys are on
        self.header.configure(takefocus=lambda _n=None: int(bool(self.files and self.header.winfo_viewable())))
        for event, on in (("<FocusIn>", True), ("<FocusOut>", False)):
            self.header.bind(event, lambda _e, on=on: self._step_title(0 if on else None))
        for name, step in (("<Left>", -1), ("<Right>", 1)):
            self.header.bind(name, lambda _e, s=step: self._step_title(s))
        for name in ("<Return>", "<space>"):
            self.header.bind(name, lambda _e: self.sort_by(self.title_at))
        self.short = {}              # (key, part) -> the whole text of what didn't fit
        self.tip = PlaceTip(self.canvas)
        self.deliver, self.db_path = deliver, db_path
        self.favourites = favourites
        favourites.watchers.append(self._later)
        self.on_delete = on_delete
        self.on_select = lambda _count: None
        self.selected = set()        # keys
        self.anchor = None           # where a range with Shift starts
        self.loader = Loader(lambda *picture: deliver("thumbnail", *picture))
        self.sort, self.reverse = None, False  # a column title, or None for the order the files came in
        self.sorted = None           # the keys in the order of the list, or None when that has to be worked out
        self.lit_title = None        # the column title under the mouse
        self.asking = {}             # column -> number of the background work that fills it
        self.asked = 0
        self.progress = {}           # column -> [answers, questions]
        self.begun = {}              # column -> when that began
        self.on_busy = lambda _text: None  # told what is being looked up while the thumbnails show, which have no column titles
        self.turning, self.turning_title = Turning(self.canvas), Turning(self.header)
        self.on_sort = lambda: None
        self.files = OrderedDict()   # key -> File, oldest first
        self.waiting = []            # arrived while the person was scrolled down
        self.pictures = {}           # key -> PhotoImage in the size of now, or None if there is no preview
        self.made = {}               # key -> (picture, the size it was loaded for)
        self.kept = []               # pictures still on the screen until the next drawing
        self.hold = self.hold_job = None  # position in the list that stays at the top while the size changes
        self.tile_h = 1              # height of a line in the list, as last drawn
        self.rows, self.row_of, self.laid = [], {}, None  # the thumbnails: [(y, height, [(key, x, width)])], key -> row
        self.shaped = 0              # goes up when the shape of a file became known
        self.next_key = 0
        self.position = self.position_x = None
        self.job = None
        self.areas = []              # (key, part, x0, y0, x1, y1) of everything clickable
        self.mouse = None            # last mouse position over the list
        self.lit = None              # key of the highlighted line
        self.over = (None, None)     # what the mouse is on: key and part
        self.marks = {}              # drawn hearts
        self.hearts = {}             # key -> place of the heart: x, y and size
        self.view, self.size = None, 0
        self.set_view("thumbnails", VIEWS["thumbnails"][2])

    # -- content
    def set_view(self, view, size):
        if (view, size) == (self.view, self.size):
            return
        if view == self.view:
            if self.hold is None:
                self.hold = self._top()
            else:
                self.after_cancel(self.hold_job)
            self.hold_job = self.after(400, self._let_go)
        self.size = size
        self.kept.append(self.pictures)
        self.pictures = {key: None for key, picture in self.pictures.items() if picture is None}
        self._later()
        if view != self.view:
            self.view = view
            self._let_go()
            if view == "details":
                self.header.grid()
            else:
                self.header.grid_remove()
            self.canvas.yview_moveto(0)
            self.canvas.xview_moveto(0)
            self._look_up()

    def _top(self):
        """The first file in sight, and how much of it is out of sight."""
        top = self.canvas.canvasy(0)
        if self.view == "details":
            order = self._order()
            place = max(0, int(top // self.tile_h))
            return (order[place], 0) if place < len(order) else None
        row = next((row for row in self.rows if row[0] + row[1] > top), None)
        return row and (row[2][0][0], top - row[0])

    def _place_of(self, key):
        """Top and height of the line or row with a file."""
        if self.view == "details":
            return self._order().index(key) * self.tile_h, self.tile_h
        self._lay()
        return self.rows[self.row_of[key]][:2]

    def _lay(self):
        """Fills the width with files in their own shape, all rows about as high as the slider says."""
        keys, width, high, gap = self._order(), self.canvas.winfo_width(), self._px(self.size), self._px(GAP)
        now = width, high, self.shaped, len(keys)
        if self.laid and self.laid[0] is keys and self.laid[1] == now:
            return
        self.laid, self.rows, self.row_of = (keys, now), [], {}
        y, row, shapes = 0, [], 0
        for i, key in enumerate(keys):
            file = self.files[key]
            shape = min(2.5, max(.4, file.width / file.height)) if file.width and file.height else RATIO
            row.append((key, shape))
            shapes += shape
            room = width - gap * (len(row) - 1)
            if shapes * high >= room or i == len(keys) - 1:
                h = max(1, min(high, round(room / shapes)))
                full, x, places = shapes * high >= room, 0, []
                for n, (k, one) in enumerate(row):
                    w = max(1, width - x if full and n == len(row) - 1 else round(one * h))
                    places.append((k, x, w))
                    self.row_of[k] = len(self.rows)
                    x += w + gap
                self.rows.append((y, h, places))
                y, row, shapes = y + h + gap, [], 0

    def _let_go(self):
        if self.hold is not None:
            self.after_cancel(self.hold_job)
        self.hold = self.hold_job = None

    def show(self, files, note="", empty="Downloaded files show here.", loading=False):
        """Replaces the list. files: newest first. note: shown below the last file."""
        self.files.clear()
        self.select(())
        self.anchor = None
        self.waiting.clear()
        self.pictures.clear()
        self.made.clear()
        self._let_go()
        self.note, self.empty, self.loading = note, empty, loading
        for file in reversed(files):
            self.files[self.next_key] = file
            self.next_key += 1
        self.sorted = None
        self.asking.clear()  # the answers would be for the old keys
        self.canvas.yview_moveto(0)
        self._later()
        self._look_up()

    # -- sorting
    def sort_by(self, name):
        """Sorts by a column, or turns the order around when it already does. None: the order the files came in."""
        self.reverse = name is not None and (not self.reverse if name == self.sort else name not in TEXTS)
        self._sorted_by(name)

    def order_by(self, name, reverse):
        self.reverse = reverse
        self._sorted_by(name)

    def _sorted_by(self, name):
        self.sort, self.sorted = name, None
        self.on_sort()
        self.canvas.yview_moveto(0)
        self._later()
        self._look_up()

    @staticmethod
    def _value(name, file):
        """What a file is sorted by. Nothing (None, 0 or "") goes to the end in both directions."""
        if name == "Name":
            text = os.path.basename(file.path).lower()
            number = re.match(r"\d+", text)
            return (int(number[0]) if number else 0, text)
        return {"Size": file.size, "Dimensions": file.width * file.height and (file.width * file.height, file.width),
                "Date modified": file.modified, "Date posted": file.posted, "File URL": file.url.lower(),
                "Likes": file.likes and (file.likes[0], file.likes[1]), "Hearts": file.likes and (file.likes[1], file.likes[0])}[name]

    def _order(self):
        """The keys of all files, in the order of the list."""
        if self.sorted is None:
            keys = list(reversed(self.files))
            if self.sort:
                values = {key: self._value(self.sort, self.files[key]) for key in keys}
                keys = (sorted((key for key in keys if values[key]), key=values.get, reverse=self.reverse)
                        + [key for key in keys if not values[key]])
            self.sorted = keys
        return self.sorted

    def _look_up(self):
        """Starts looking up what the list needs and doesn't know yet."""
        if not self.files:
            return
        if self.view != "details" or self.sort == "Dimensions":  # the thumbnails need the shapes
            self._measure()
        if self.view != "details" and self.sort not in ("Date posted", "Likes", "Hearts"):
            return
        if "Date posted" not in self.asking and (self.view == "details" or self.sort == "Date posted"):
            wanted = {}
            for key, file in self.files.items():
                if file.posted is None:
                    wanted.setdefault(file.key.split("_")[0], []).append(key)
            wanted = {image_id: keys for image_id, keys in wanted.items() if image_id.isdigit()}
            if wanted:
                def tell(found, steps, say):
                    say({key: when for image_id, when in found.items() for key in wanted.get(image_id, ())}, steps)
                self._start("Date posted", lambda say, needed: facts.post_dates(
                    self.loader.connection, self.db_path, list(wanted), lambda found, steps: tell(found, steps, say), needed), 2 * len(wanted))
        if "Date posted" not in self.asking or self.sort in ("Likes", "Hearts"):  # else after it: that brings most of them along
            self._look_up_likes()

    def _measure(self):
        if "Dimensions" in self.asking:
            return
        files = [(key, f.path, f.is_video, f.size) for key, f in self.files.items() if not f.width and not f.measured]
        if files:
            self._start("Dimensions", lambda say, needed: facts.dimensions(
                self.db_path, files, say, needed, video_dimensions), len(files))

    def _look_up_likes(self):
        if self.view != "details" and self.sort not in ("Likes", "Hearts") or "Likes" in self.asking:
            return
        wanted = {}
        for key, file in self.files.items():
            image_id = file.key.split("_")[0]
            if file.likes is None and image_id.isdigit():
                wanted.setdefault(image_id, []).append(key)
        if wanted:
            self._start("Likes", lambda say, needed: facts.likes(
                self.loader.connection, self.db_path, list(wanted),
                lambda found, steps: say({key: value for i, value in found.items() for key in wanted[i]}, steps), needed), len(wanted))

    def _start(self, name, work, total):
        self.asked += 1
        number = self.asking[name] = self.asked
        self.progress[name], self.begun[name] = [0, total], time.monotonic()
        self.after(600, self._later)  # not every short one is worth telling

        def run():
            try:
                work(lambda found, steps: self.deliver("learned", name, number, found, steps, False), lambda: self.asking.get(name) == number)
            except Exception as e:
                logging.warning("Couldn't look up %s: %s", name.lower(), e)
            self.deliver("learned", name, number, {}, 0, True)
        threading.Thread(target=run, daemon=True).start()

    def learned(self, name, number, found, steps, done):
        """Answers of a look-up arrived."""
        if self.asking.get(name) != number:
            return
        self.progress[name][0] += steps
        for key, value in found.items():
            file = self.files.get(key)
            if file and name == "Date posted":
                file.posted = value
            elif file and name == "Likes":
                file.likes = value
            elif file:
                file.width, file.height = value
                file.measured = True
                self.shaped += 1
        if done:
            del self.asking[name]
            if self.sort == name or name == "Likes" and self.sort == "Hearts":  # not earlier, or the list would keep jumping
                self.sorted = None
            if name == "Date posted":
                self._look_up_likes()
        self._later()

    def receive(self, what, *answer):
        """Something from a background thread."""
        (self.thumbnail if what == "thumbnail" else self.learned)(*answer)

    def point_at(self, file):
        """Selects one file, as if it was clicked."""
        key = next((key for key, f in self.files.items() if f.path == file.path), None)
        if key is not None:
            self.at = self.anchor = key
            self.select({key})

    def neighbour(self, file, step):
        """The file before (-1) or after (1) this one, and its place: (file or None, place, total)."""
        files = [self.files[key] for key in self._order() if key in self.files]
        place = next((i for i, f in enumerate(files) if f.path == file.path), None)
        if place is None:  # filtered out or removed meanwhile
            return None, 0, len(files)
        other = place + step
        return files[other] if 0 <= other < len(files) else None, place + 1, len(files)

    def remove(self, paths):
        """Takes files off the list, after they were deleted."""
        if self.at in self.files and self.files[self.at].path in paths:  # the arrow keys go on from the nearest one that stays
            order = self._order()
            place = order.index(self.at)
            self.at = next((key for key in order[place:] + order[:place][::-1] if self.files[key].path not in paths), None)
            if self.keyed and self.at is not None:
                self.selected, self.anchor = {self.at}, self.at
        for key in [key for key, file in self.files.items() if file.path in paths]:
            del self.files[key]
            self._forget(key)
            self.sorted = None
        self.waiting = [file for file in self.waiting if file.path not in paths]
        self.select(self.selected)
        self._later()

    def redraw(self):
        self._later()

    def beyond(self, file, step):
        """All files after (1) or before (-1) this one, the nearest first."""
        files = [self.files[key] for key in self._order() if key in self.files]
        place = next((i for i, f in enumerate(files) if f.path == file.path), None)
        return [] if place is None else files[place + 1:] if step > 0 else files[:place][::-1]

    # -- selecting
    def select(self, keys):
        self.selected = {key for key in keys if key in self.files}
        self.on_select(len(self.selected))
        self._later()

    def _show_at(self, on):
        """Shows which file the arrow keys are on."""
        self.keyed = on
        if on and self.at not in self.files:
            top = self._top()
            self.at = top and top[0]
        self._later()

    def _step(self, step, extend):
        order = self._order()
        if not order:
            return "break"
        if self.view == "details" and step in (-1, 1):  # a list goes up and down only
            if self.canvas.xview() != (0.0, 1.0):
                self.canvas.xview_scroll(self._px(60 * step), "units")
            return "break"
        c = self.canvas
        place = order.index(self.at) if self.at in self.files else None
        if place is None:
            to = 0
        elif step in ("first", "last"):
            to = 0 if step == "first" else len(order) - 1
        elif self.view == "details":
            page = max(1, c.winfo_height() // self.tile_h)
            to = place + {"up": -1, "down": 1, "page up": -page, "page down": page}.get(step, step)
        elif isinstance(step, int):
            to = place + step
        else:  # to the file that is right above or below
            self._lay()
            at = self.row_of[self.at]
            y, _high, row = self.rows[at]
            other = max(0, at - 1) if step == "up" else min(len(self.rows) - 1, at + 1)
            if step in ("page up", "page down"):
                aim = y + c.winfo_height() * (1 if step == "page down" else -1)
                other = min(range(len(self.rows)), key=lambda i: abs(self.rows[i][0] - aim))
            middle = next(x + w / 2 for key, x, w in row if key == self.at)
            to = place if other == at else order.index(min(self.rows[other][2], key=lambda t: abs(t[1] + t[2] / 2 - middle))[0])
        to = max(0, min(len(order) - 1, to))
        before, self.at, self.keyed = self.at, order[to], True
        if extend:
            if self.anchor not in self.files:
                self.anchor = before if before in self.files else self.at
            first, last = sorted((order.index(self.anchor), to))
            self.select(order[first:last + 1])
        else:
            self.anchor = self.at
            self.select({self.at})
        # Into sight. The list moves in steps, so downwards it is rounded up
        self._let_go()
        (y, high), top, height, one = self._place_of(self.at), c.canvasy(0), c.winfo_height(), max(1, int(float(c.cget("yscrollincrement"))))
        whole = float(c.cget("scrollregion").split()[3])
        if y < top or high > height:
            c.yview_moveto((y // one * one + .5) / whole)
        elif y + high > top + height:
            c.yview_moveto((-(-(y + high - height) // one) * one + .5) / whole)
        return "break"

    def _favourite(self):
        files = self.picked() or ([self.files[self.at]] if self.at in self.files else [])
        if files:
            self.favourites.set(files, any(not self.favourites.has(file) for file in files))

    def _step_title(self, step):
        """The arrow keys go through the column titles. 0: the first, None: away."""
        names = [name for name, _size in COLUMNS]
        self.title_at = None if step is None else names[0] if self.title_at is None else names[(names.index(self.title_at) + step) % len(names)]
        if self.title_at:  # into sight
            x, wide = next(x for name, x, _size in self._column_starts() if name == self.title_at), self._wide()
            left, width = self.canvas.canvasx(0), self.canvas.winfo_width()
            if not left <= x < left + width - self._px(90):
                self.canvas.xview_moveto(max(0, x - self._px(20)) / wide)
        self._later()

    def picked(self):
        """The selected files, in the order of the list."""
        return [self.files[key] for key in self._order() if key in self.selected]

    def delete_selected(self):
        if self.selected:
            self.on_delete(self.picked(), self)

    def _open_selected(self):
        if len(self.selected) == 1:
            self.on_open(self.picked()[0], self)

    def add(self, file):
        self.waiting.append(file)
        self._later()

    def thumbnail(self, key, size, image, dimensions):
        file = self.files.get(key)
        if file and dimensions[0] and (file.width, file.height) != tuple(dimensions):
            file.width, file.height = dimensions
            self.shaped += 1
        if file and (key not in self.made or self.made[key][1] < size):
            self.kept.append(self.pictures.get(key))
            self._forget(key)
            if image:
                self.made[key] = image, size
            else:
                self.pictures[key] = None
        self._later()

    def _forget(self, key):
        self.pictures.pop(key, None)
        self.made.pop(key, None)

    def _picture(self, key, thumb, box=None):
        """The picture of a file in the size of now, made from the loaded one. box: the exact width and height, otherwise the longest side is thumb."""
        old = self.pictures.get(key)
        if old and box and (old.width(), old.height()) != box:
            self.kept.append(self.pictures.pop(key))
        if key not in self.pictures and key in self.made:
            image, size = self.made[key]
            if box:
                image = ImageOps.fit(image, box, Image.Resampling.LANCZOS if image.width >= box[0] else Image.Resampling.BILINEAR)
            else:
                longest = max(image.size)
                scale = min(1, thumb / longest) if size >= thumb else thumb / size  # small for a moment, until the larger one is there
                if scale != 1:
                    image = image.resize([max(1, round(n * scale)) for n in image.size], Image.Resampling.LANCZOS, reducing_gap=2)
            self.pictures[key] = ImageTk.PhotoImage(image)
        return self.pictures.get(key)

    # -- input
    def _px(self, n):
        return int(n * ctk.ScalingTracker.get_window_scaling(self))

    def _moved(self, first, last):
        # CTkScrollbar.set() forces a redraw, which calls this again: only pass on real changes
        if (first, last) != self.position:
            self.position = (first, last)
            self.scroll.set(first, last)
            self._later()

    def _moved_sideways(self, first, last):
        if (first, last) != self.position_x:
            self.position_x = (first, last)
            self.sideways.set(first, last)
            self.header.xview_moveto(first)

    def _wheel_sideways(self, event):
        if self.canvas.xview() != (0.0, 1.0):
            self.canvas.xview_scroll(self._px(-60 if event.delta > 0 else 60), "units")

    def _wide(self):
        """How wide the list has to be for all columns. The last one takes what is left, or a fixed part when it has to be scrolled."""
        width = self.canvas.winfo_width()
        needed = self._px(self.size) + self._px(14) + sum(self._px(size) for _name, size in COLUMNS)
        return width if self.view != "details" or needed + self._px(70) <= width else needed + self._px(260)

    def _wheel(self, event):
        self._let_go()
        if self.canvas.yview() != (0.0, 1.0):
            self.canvas.yview_scroll(-1 if event.delta > 0 else 1, "units")

    def _at(self, event):
        x, y = self.canvas.canvasx(event.x), self.canvas.canvasy(event.y)
        return next(((key, part) for key, part, x0, y0, x1, y1 in self.areas
                     if x0 <= x < x1 and y0 <= y < y1 and key in self.files), (None, None))

    def _title_at(self, event):
        """The column title at a place in the header."""
        starts, at = [(name, x) for name, x, _size in self._column_starts()], self.header.canvasx(event.x)
        return next((name for name, x in reversed(starts) if at >= x - self._px(4)), None)

    def _click_title(self, event):
        name = self._title_at(event)
        if name:
            self.sort_by(name)

    def _hover_title(self, event):
        name = self._title_at(event) if event.type == tk.EventType.Motion else None
        if name != self.lit_title:
            self.lit_title = name
            self.header.configure(cursor="hand2" if name else "")
            self._later()

    def _hover(self, event):
        self.mouse = event
        self._highlight()

    def _left(self, _event):
        self.mouse = None
        self._highlight()

    def _highlight(self):
        """Colours the line under the mouse in the details view."""
        key, part = over = self._at(self.mouse) if self.mouse else (None, None)
        self.canvas.configure(cursor="hand2" if key is not None else "")
        self.tip.about(self.short.get(over, ""))
        if key != self.lit:
            dark = ctk.get_appearance_mode() == "Dark"
            for line, name in ((self.lit, "back"), (key, "hover")):
                if line is not None and line not in self.selected:
                    self.canvas.itemconfigure(f"line{line}", fill=self.colors[name][dark])
            self.lit = key
        if over != self.over:  # a heart to click on the file under the mouse
            self.over = over
            self.canvas.delete("hover")
            if key in self.hearts and not self.favourites.has(self.files[key]):
                self._draw_heart(*self.hearts[key], fill=RED if part == "heart" else "#17181a", outline="#ffffff", tags="hover")

    def _click(self, event):
        self.canvas.focus_set()
        key, part = self._at(event)
        self.keyed = False
        if part is not None:
            self.at = key
        shift, control = event.state & 0x1, event.state & 0x4
        if part == "heart" and not shift and not control:
            self.favourites.toggle(self.files[key])
        elif part == "url" and not shift and not control:
            webbrowser.open(self.files[key].url)
        elif part is None:
            if not shift and not control:
                self.select(())
        elif shift and self.anchor in self.files:
            order = self._order()
            first, last = sorted((order.index(self.anchor), order.index(key)))
            self.select((self.selected if control else set()) | set(order[first:last + 1]))
        else:
            self.anchor = key
            self.select(self.selected ^ {key} if control else {key})

    def _double_click(self, event):
        key, part = self._at(event)
        if event.state & 0x5:  # with Ctrl or Shift it is just another click
            self._click(event)
        elif part == "file":
            self.on_open(self.files[key], self)

    @staticmethod
    def open_file(file):
        if os.path.exists(file.path):
            try:
                os.startfile(file.path)
            except OSError as e:
                logging.warning("Could not open file: %s", e)

    @staticmethod
    def show_in_folder(file):
        subprocess.Popen(f'explorer /select,"{os.path.normpath(file.path)}"')

    def _copy(self, text):
        self.clipboard_clear()
        self.clipboard_append(text)

    def _menu_here(self, _event):
        """The menu of the file the arrow keys are on."""
        spot = next(((x0, y0) for key, part, x0, y0, _x1, _y1 in self.areas if key == self.at and part == "file"), None)
        if spot:
            event = tk.Event()
            event.x, event.y = (int(at - c(0)) + self._px(30) for at, c in zip(spot, (self.canvas.canvasx, self.canvas.canvasy)))
            event.y = max(1, event.y)
            event.x_root, event.y_root = self.canvas.winfo_rootx() + event.x, self.canvas.winfo_rooty() + event.y
            self._menu(event)
        return "break"

    def _menu(self, event):
        key, part = self._at(event)
        if part:
            file = self.files[key]
            dark = ctk.get_appearance_mode() == "Dark"
            color = {name: value[dark] for name, value in self.colors.items()}
            self.menu.configure(bg=color["back"], fg=color["text"], activebackground=color["line"],
                                activeforeground=color["text"], relief="flat", borderwidth=1)
            self.menu.delete(0, "end")
            self.canvas.focus_set()
            if key not in self.selected:
                self.anchor = key
                self.select({key})
            if len(self.selected) > 1:
                files = self.picked()
                missing = [f for f in files if not self.favourites.has(f)]
                self.menu.add_command(label=f"Add {len(files):,} files to favorites" if missing else f"Remove {len(files):,} files from favorites",
                                      command=lambda: self.favourites.set(files, bool(missing)))
                self.menu.add_separator()
                self.menu.add_command(label=f"Delete {len(files):,} files", command=self.delete_selected)
                self.menu.tk_popup(event.x_root, event.y_root)
                return
            self.menu.add_command(label="Details and prompt", command=lambda: self.on_open(file, self))
            self.menu.add_command(label="Open file", command=lambda: self.open_file(file))
            self.menu.add_command(label="Remove from favorites" if self.favourites.has(file) else "Add to favorites",
                                  command=lambda: self.favourites.toggle(file))
            self.menu.add_command(label="Show in folder", command=lambda: self.show_in_folder(file))
            self.menu.add_separator()
            self.menu.add_command(label="Copy file URL", command=lambda: self._copy(file.url))
            self.menu.add_command(label="Open file URL", command=lambda: webbrowser.open(file.url))
            self.menu.add_separator()
            self.menu.add_command(label="Delete", command=self.delete_selected)
            self.menu.tk_popup(event.x_root, event.y_root)

    # -- drawing
    def _later(self):
        if self.job is None:
            self.job = self.after(30, self._redraw)

    @staticmethod
    def _fit(text, font, width):
        if font.measure(text) <= width:
            return text
        while text and font.measure(text + "…") > width:
            text = text[:min(len(text) - 1, int(len(text) * width / font.measure(text + "…")) + 1)]
        return text + "…"

    def _redraw(self):
        self.job = None
        c, px = self.canvas, self._px
        dark = ctk.get_appearance_mode() == "Dark"
        color = {name: value[dark] for name, value in self.colors.items()}
        if self.waiting and c.canvasy(0) <= 0:  # don't move files under someone who is browsing
            again = {file.path for file in self.waiting}  # overwritten files move to the top
            for key in [key for key, file in self.files.items() if file.path in again]:
                del self.files[key]
                self._forget(key)
            for file in {file.path: file for file in self.waiting}.values():
                self.files[self.next_key] = file
                self.next_key += 1
            self.sorted = None
            self.waiting.clear()
            while len(self.files) > KEEP:
                self._forget(self.files.popitem(last=False)[0])
            if not self.selected <= self.files.keys():
                self.select(self.selected)
        details = self.view == "details"
        thumb, tile_h = px(self.size), px(self.size) + px(8)
        width, height = c.winfo_width(), c.winfo_height()
        keys = self._order()
        self.tile_h = tile_h
        stay = None
        if details:
            total = len(keys) * tile_h
        else:
            if self.hold is None and c.canvasy(0) > 0 and self.laid and self.laid[1] != (width, thumb, self.shaped, len(keys)):
                stay = self._top()  # the same files stay in sight when shapes become known
            self._lay()
            total = self.rows[-1][0] + self.rows[-1][1] if self.rows else 0
        wide = self._wide()
        if (wide > width) != bool(self.sideways.winfo_manager()):
            if wide > width:
                self.sideways.grid(row=2, column=0, sticky="ew", padx=4, pady=(0, 2))
            else:
                self.sideways.grid_remove()
        whole = max(total + (px(36) if self.note else 0), height)
        c.configure(bg=color["back"], yscrollincrement=max(1, tile_h // -(-tile_h // px(60)) if details else px(60)),  # tall rows in parts
                    scrollregion=(0, 0, wide, whole))
        stay = self.hold or stay
        if stay and stay[0] in self.files:
            y, high = self._place_of(stay[0])
            c.yview_moveto((y + min(stay[1], high)) / whole)
        c.delete("all")
        self.areas = []
        self.hearts, self.short = {}, {}
        font = tkfont.Font(family=self.family, size=-px(12))
        if details:
            self.underlined = tkfont.Font(family=self.family, size=-px(12), underline=True)
            self._draw_header(wide, font, color)
        if not keys:
            said = c.create_text(px(4), px(12), text=self.empty, anchor="nw", width=max(px(200), width - px(8)), justify="left",
                                 font=tkfont.Font(family=self.family, size=-px(14)), fill=color["muted"])
            if self.loading:
                _x0, y0, x1, y1 = c.bbox(said)
                self.turning.put(x1 + px(10), (y0 + y1) // 2, px(16))
        elif self.note:
            c.create_text(px(8), total + px(18), text=self.note, anchor="w", font=font, fill=color["muted"])
        top = max(0, c.canvasy(0))
        jobs, shown = [], set()

        def need(key, size):
            """Has a picture loaded when there is none in this size."""
            shown.add(key)
            load = next((n for n in LOADED if n >= size), LOADED[-1])
            if self.made[key][1] < load if key in self.made else key not in self.pictures:
                jobs.append((key, load, self.files[key]))
        if details:
            start = int(top // tile_h)
            for i, key in enumerate(keys[start:int((top + height) // tile_h) + 1], start):
                self._picture(key, thumb)
                need(key, thumb)
                self._draw_row(key, self.files[key], i * tile_h, tile_h, thumb, wide, font, color)
        else:
            for y, high, row in self.rows:
                if y + high < top:
                    continue
                if y > top + height:
                    break
                for key, x, w in row:
                    self._picture(key, thumb, (w, high))
                    need(key, max(w, high))
                    self._draw_tile(key, self.files[key], x, y, w, high, font, color)
        if max(len(self.pictures), len(self.made)) > (PICTURES if thumb <= 256 else PICTURES // 4):
            self.made = {key: m for key, m in self.made.items() if key in shown}
            self.pictures = {key: p for key, p in self.pictures.items() if key in shown}
        if self.keyed and c.focus_get() is c:
            for key, part, x0, y0, x1, y1 in self.areas:
                if key == self.at and part == "file":
                    c.create_rectangle(x0 + px(1), y0 + px(1), (wide if details else x1) - px(2), y1 - px(2), outline=color["text"], width=px(2))
        self.kept.clear()
        self.lit, self.over = None, (None, None)
        self._highlight()  # the line under a still mouse changes when the list moves
        self.loader.want(jobs)
        about = {"Dimensions": "Reading dimensions", "Date posted": "Looking up dates on Civitai", "Likes": "Looking up likes on Civitai"}
        going = next((n for n in about if n in self.asking and time.monotonic() - self.begun[n] > .5), None) if not details else None
        self.on_busy(about[going] + self._progress(going) if going else "")

    def _draw_picture(self, key, file, middle, center, thumb, font, color):
        """The picture, with the heart in its corner."""
        c, px = self.canvas, self._px
        picture = self.pictures.get(key)
        if picture:
            c.create_image(middle, center, image=picture)
            if file.is_video:
                play_mark(c, middle, center, max(px(6), thumb // 9))
        else:
            half = thumb // 2
            c.create_rectangle(middle - half, center - half, middle + half, center + half, fill=color["line"], width=0)
            if key in self.pictures and thumb >= px(56):
                c.create_text(middle, center, text="No preview", font=font, fill=color["muted"], width=thumb,
                              justify="center")
        wide, high = (picture.width(), picture.height()) if picture else (thumb, thumb)
        r = min(px(10), px(5) + thumb // 25)
        gap = r + px(2 if thumb < px(70) else 4)
        self._place_heart(key, file, middle + wide // 2 - gap, center - high // 2 + gap, r)

    def _draw_heart(self, x, y, r, fill=RED, outline="#17181a", tags=""):
        look = r, fill, outline
        if look not in self.marks:
            self.marks[look] = ImageTk.PhotoImage(heart_mark(*look))
        self.canvas.create_image(x, y, image=self.marks[look], tags=tags)

    def _place_heart(self, key, file, x, y, r):
        """The mark on a favorite. On other files it shows under the mouse."""
        self.hearts[key] = x, y, r
        reach = r + self._px(2)
        self.areas.append((key, "heart", x - reach, y - reach, x + reach, y + reach))
        if self.favourites.has(file):
            self._draw_heart(x, y, r)

    def _draw_tile(self, key, file, x, y, w, h, font, color):
        """One file in its own shape. The name shows under the mouse."""
        c, px = self.canvas, self._px
        picture = self.pictures.get(key)
        if picture:
            c.create_image(x, y, image=picture, anchor="nw")
            if file.is_video:
                play_mark(c, x + w // 2, y + h // 2, max(px(6), min(px(22), min(w, h) // 7)))
        else:
            c.create_rectangle(x, y, x + w, y + h, fill=color["line"], width=0)
            if key in self.pictures and w >= px(56):
                c.create_text(x + w // 2, y + h // 2, text="No preview", font=font, fill=color["muted"], width=w, justify="center")
        if key in self.selected:
            ring, bright = px(3), BRIGHT[ctk.get_appearance_mode() == "Dark"]
            c.create_rectangle(x + ring // 2, y + ring // 2, x + w - ring // 2 - 1, y + h - ring // 2 - 1, outline=bright, width=ring)
            c.create_rectangle(x + ring, y + ring, x + w - ring - 1, y + h - ring - 1, outline=color["back"], width=max(1, px(1)))
        r = min(px(10), px(5) + min(w, h) // 25)
        gap = r + px(5)
        self._place_heart(key, file, x + w - gap, y + gap, r)
        self.short[key, "file"] = os.path.basename(file.path)
        self.areas.append((key, "file", x, y, x + w, y + h))

    def _column_starts(self):
        x = self._px(self.size) + self._px(14)
        for name, size in COLUMNS:
            yield name, x, self._px(size)
            x += self._px(size)

    def _progress(self, name):
        if name not in self.asking:
            return ""
        done, total = self.progress[name]
        return f" {min(99, done * 100 // total)}%"

    def _draw_header(self, width, font, color):
        h = self.header
        height = self._px(24)
        h.configure(bg=color["back"], height=height, scrollregion=(0, 0, width, height))
        h.xview_moveto(self.canvas.xview()[0])
        h.delete("all")
        for name, x, _size in self._column_starts():
            arrow = (" ▼" if self.reverse else " ▲") if name == self.sort else ""
            text = h.create_text(x, height // 2, text=name + arrow + self._progress(name), anchor="w", font=font,
                                 fill=color["text" if arrow or name in (self.lit_title, self.title_at) else "muted"])
            if name in self.asking:
                self.turning_title.put(h.bbox(text)[2] + self._px(5), height // 2, self._px(13))
            if name == self.title_at:
                x0, _y0, x1, _y1 = h.bbox(text)
                h.create_rectangle(x0 - self._px(3), self._px(1), x1 + self._px(3), height - self._px(3), outline=color["text"], width=self._px(2))
        h.create_line(0, height - 1, width, height - 1, fill=color["line"])

    def _draw_row(self, key, file, y, tile_h, thumb, width, font, color):
        c, px = self.canvas, self._px
        center = y + tile_h // 2
        c.create_rectangle(0, y, width, y + tile_h, fill=color["chosen" if key in self.selected else "back"], width=0, tags=f"line{key}")
        self._draw_picture(key, file, px(4) + thumb // 2, center, thumb, font, color)
        values = {
            "Likes": f"{file.likes[0]:,}" if file.likes else "",
            "Hearts": f"{file.likes[1]:,}" if file.likes else "",
            "Name": os.path.basename(file.path),
            "Size": size_text(file.size) if file.size else "",
            "Dimensions": f"{file.width} × {file.height}" if file.width else "",
            "Date modified": time.strftime("%x %H:%M", time.localtime(file.modified)) if file.modified else "",
            "Date posted": time.strftime("%x %H:%M", time.localtime(file.posted)) if file.posted else "",
            "File URL": file.url,
        }
        url_x = width
        for name, x, size in self._column_starts():
            link = name == "File URL"
            if link:
                url_x, size = x, width - x
            fitting = self._fit(values[name], font, size - px(8))
            if fitting != values[name] and name in ("Name", "File URL"):
                self.short[key, "url" if link else "file"] = values[name]
            c.create_text(x, center, anchor="w", font=self.underlined if link else font, text=fitting,
                          fill=color["link"] if link else color["text"])
        c.create_line(0, y + tile_h - 1, width, y + tile_h - 1, fill=color["line"])
        self.areas.append((key, "file", 0, y, url_x, y + tile_h))
        self.areas.append((key, "url", url_x, y, width, y + tile_h))
