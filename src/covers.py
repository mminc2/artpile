"""The pictures of each creator, model, version and tag on the wall. They are made once and kept, so the wall is there at once."""
import io
import json
import logging
import os
import threading
from hashlib import md5

from PIL import Image, ImageDraw, ImageEnhance, ImageOps

from engine import History, scan_files
from gallery import File, Loader

WIDE, HIGH, SIDE = 560, 620, 152     # of a stored set of pictures, and the width of the small ones on its right
SMALL = 3                            # that many of them
TRIES = 12                           # files that are tried when some can't be shown
MIDDLE = .5, .3                      # what stays in sight when a picture is cut: a little above the middle


class Cover:
    def __init__(self, when, sheet, files):
        """sheet: the large picture with the small ones below each other at its right. files: which those are."""
        self.when, self.sheet, self.files = when, sheet, files

    def part(self, i):
        """One of the pictures."""
        n = len(self.files)
        if i == 0:
            return self.sheet.crop((0, 0, WIDE - SIDE if n > 1 else WIDE, HIGH))
        return self.sheet.crop((WIDE - SIDE, HIGH * (i - 1) // (n - 1), WIDE, HIGH * i // (n - 1)))


class Covers:
    def __init__(self, folder, db_path, deliver, threads=2):
        """deliver(entry, cover) is called on a background thread. An entry is (mode, name)."""
        self.folder, self.db_path, self.deliver = os.path.join(folder, "covers"), db_path, deliver
        self.wanted, self.busy, self.ready = [], set(), threading.Condition()
        self.loader = Loader(None, threads=0)
        for _ in range(threads):
            threading.Thread(target=self._work, daemon=True).start()

    def want(self, jobs):
        """jobs: [(entry, when its folder changed, the folder)], the most wanted first. Replaces what was asked before."""
        with self.ready:
            self.wanted = [job for job in jobs if job[0] not in self.busy]
            if self.wanted:
                self.ready.notify_all()

    def _work(self):
        while True:
            with self.ready:
                while not self.wanted:
                    self.ready.wait()
                entry, when, folder = self.wanted.pop(0)
                self.busy.add(entry)
            cover = None
            try:
                cover = self._stored(entry, when, folder) or self._make(entry, when, folder)
            except Exception as e:
                logging.info("No pictures for %s: %s", entry[1], e)
            self.deliver(entry, cover or Cover(when, None, []))
            with self.ready:
                self.busy.discard(entry)

    def _path(self, folder):
        return os.path.join(self.folder, md5(os.path.normcase(folder).encode()).hexdigest()[:20])

    def _stored(self, entry, when, folder):
        try:
            with open(self._path(folder) + ".json", encoding="utf-8") as f:
                saved = json.load(f)
            if saved["when"] != when:
                return None
            with open(self._path(folder) + ".jpg", "rb") as f:
                sheet = Image.open(io.BytesIO(f.read())).convert("RGB")
            return Cover(when, sheet, [self._file(entry, *row) for row in saved["files"]])
        except (OSError, ValueError, KeyError, TypeError):
            return None

    @staticmethod
    def _file(entry, path, key, url, size, modified):
        page = f"https://civitai.com/images/{key.split('_')[0]}"
        return File(path, url or page, url or "", path.lower().endswith((".mp4", ".webm")), size, modified, key=key,
                    creator=entry[1] if entry[0] == "username" else "")

    def _make(self, entry, when, folder):
        """Takes the newest files, and videos only when there are too few pictures."""
        found = sorted(scan_files(folder), key=lambda f: (f[1].lower().endswith((".mp4", ".webm")), -int(f[0])))
        # Several tags or models can hold the same file more than once
        found = list({f[0]: f for f in reversed(found)}.values())[::-1]
        history = History(self.db_path)
        try:
            known = history.keys([f[0] for f in found[:TRIES]])
        finally:
            history.close()
        rows, pictures = [], []
        for image_id, path, size, modified in found[:TRIES]:
            key, url = known.get(image_id) or (f"{image_id}_HD", "")
            row = [path, key, url or "", size, modified]
            try:
                source = io.BytesIO(self.loader._still(self._file(entry, *row), 800)) if path.lower().endswith((".mp4", ".webm")) else path
                pictures.append(self.loader._open(source, 900 if not pictures else 420)[0].convert("RGB"))
                rows.append(row)
            except Exception as e:
                logging.info("Not on the wall, %s: %s", os.path.basename(path), e)
            if len(rows) > SMALL:
                break
        if not rows:
            return None
        sheet, n = Image.new("RGB", (WIDE, HIGH)), len(rows)
        for i, picture in enumerate(pictures):
            left, top, right, bottom = (0, 0, WIDE - SIDE if n > 1 else WIDE, HIGH) if i == 0 else (
                WIDE - SIDE, HIGH * (i - 1) // (n - 1), WIDE, HIGH * i // (n - 1))
            sheet.paste(ImageOps.fit(picture, (right - left, bottom - top), Image.Resampling.LANCZOS, centering=MIDDLE), (left, top))
        self._store(folder, when, sheet, rows)
        return Cover(when, sheet, [self._file(entry, *row) for row in rows])

    def _store(self, folder, when, sheet, rows):
        path = self._path(folder)
        try:
            os.makedirs(self.folder, exist_ok=True)
            sheet.save(path + ".jpg", "JPEG", quality=88)
            with open(path + ".json", "w", encoding="utf-8") as f:
                json.dump({"folder": folder, "when": when, "files": rows}, f, ensure_ascii=False)
        except OSError as e:
            logging.warning("Couldn't keep the pictures of %s: %s", folder, e)


# -- drawing
_masks = {}


def round_mask(width, height, radius):
    key = width, height, radius
    if key not in _masks:
        if len(_masks) > 40:
            _masks.clear()
        big = Image.new("L", (width * 4, height * 4))
        ImageDraw.Draw(big).rounded_rectangle((0, 0, width * 4 - 1, height * 4 - 1), radius * 4, fill=255)
        _masks[key] = big.resize((width, height), Image.Resampling.LANCZOS)
    return _masks[key]


def places(n, width, height, gap, strip=False):
    """Where the pictures of a card are: [(left, top, right, bottom)]. strip: next to each other, for the list."""
    if strip:
        one = (width - gap * SMALL) / (SMALL + 1)
        return [(round(i * (one + gap)), 0, round(i * (one + gap) + one), height) for i in range(n)]
    if n < 2:
        return [(0, 0, width, height)] * n
    split, one = width - round(width * .27), (height - gap * (n - 2)) / (n - 1)
    return [(0, 0, split - gap, height)] + [(split, round(i * (one + gap)), width, round(i * (one + gap) + one)) for i in range(n - 1)]


def draw(cover, width, height, gap, radius, back, empty, strip=False, share=None, line=("#ffd23f", 3), chosen=None):
    """A card's pictures as one. share: how much of it is in color, from the bottom, while the rest still has to come.
    chosen: number of the picture with a ring."""
    whole = Image.new("RGB", (width, height), back)
    spots = places(len(cover.files), width, height, gap, strip) if cover and cover.sheet else []
    if not spots:
        whole.paste(empty, (0, 0, width, height))
    for i, (left, top, right, bottom) in enumerate(spots):
        size = max(1, right - left), max(1, bottom - top)
        whole.paste(ImageOps.fit(cover.part(i), size, Image.Resampling.LANCZOS, centering=MIDDLE), (left, top))
    pen = ImageDraw.Draw(whole)
    if chosen is not None and chosen < len(spots):
        left, top, right, bottom = spots[chosen]
        pen.rectangle((left, top, right - 1, bottom - 1), outline=line[0], width=line[1])
        pen.rectangle((left + line[1], top + line[1], right - 1 - line[1], bottom - 1 - line[1]), outline=back, width=1)
    if share is not None:
        edge = round(height * (1 - share))
        if edge > 0:
            top = whole.crop((0, 0, width, edge)).convert("L").convert("RGB")
            whole.paste(ImageEnhance.Brightness(top).enhance(.42), (0, 0))
        y = min(height - line[1], edge)
        pen.rectangle((0, y, width, y + line[1] - 1), fill=line[0])
    return Image.composite(whole, Image.new("RGB", (width, height), back), round_mask(width, height, radius))
