"""Download engine for Artpile.

Adapted from CivitAI_Image_grabber 1.3-sqlite by Confuzu
(https://github.com/Confuzu/CivitAI_Image_grabber), licensed GPL-3.0.
Changed for Artpile in December 2026.
Folder layout, file names and the tracking database format are the same.
"""
import asyncio
import ast
import csv
import errno
import json
import logging
import os
import random
import re
import sqlite3
import ssl
import time
from collections import Counter, deque
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import quote, unquote

import certifi
import httpx
from PIL import Image

import key as own_key

IMAGES_API = "https://civitai.com/api/v1/images"
MODELS_API = "https://civitai.com/api/v1/models"
RETRY_STATUS = {408, 429, 500, 502, 503, 504}
PAGE_DELAY = 1.0          # pause between API pages, as in the original
MAX_EMPTY_PAGES = 10      # the API can hand out "next page" links forever
MAX_SEARCH_PAGES = 500
MAX_PATH = 240
PARALLEL_SEARCHES = 4

MODES = {  # mode -> (result label, folder)
    "username": ("Creator", "Username_Search"),
    "model": ("Model", "Model_ID_Search"),
    "version": ("Version", "Model_Version_ID_Search"),
    "tag": ("Tag", "Tag_Search"),
}
OLD_TAGS = "Model_Tag_Search"     # its name in the original and in earlier versions
KINDS = {  # Config.kind -> (item types to keep, word for messages)
    "both": (("image", "video"), "images or videos"),
    "image": (("image",), "images"),
    "video": (("video",), "videos"),
}
PERIODS = {"Day": 1, "Week": 7, "Month": 30, "Year": 365}  # Config.period -> days
RATINGS = {"None": 1, "Soft": 2, "Mature": 4, "X": 8}      # what Civitai calls PG, PG-13, R, and X with XXX (16)
OVERLAP = timedelta(days=7)  # "get new" looks back a little, for posts that were prepared earlier
CONTENT_TYPES = {
    "image/png": ".png", "image/jpeg": ".jpeg", "image/jpg": ".jpeg",
    "image/webp": ".webp", "video/mp4": ".mp4", "video/webm": ".webm",
}


class FatalError(Exception):
    """Stops the whole run (for example: disk full)."""


class ApiError(Exception):
    pass


class _Retry(Exception):
    def __init__(self, reason, wait=0.0):
        super().__init__(reason)
        self.wait = wait


@dataclass
class Config:
    mode: str
    targets: list
    output_dir: str
    db_path: str
    quality: str = "HD"          # HD = original file, SD = smaller version
    kind: str = "both"           # image, video or both
    metadata: bool = True        # write the text file next to each image or video
    redownload: bool = False     # fetch and overwrite files we already have
    sort: bool = True
    prompt_check: bool = True    # tag mode: tag words must be in the prompt
    concurrency: int = 5
    limit: int = 0               # first N files per entry, 0 = everything
    order: str = "Newest"        # or "Most Reactions"
    period: str = ""             # only files posted in the last Day, Week, Month or Year
    ratings: tuple = ()          # content ratings to keep: 1 PG, 2 PG-13, 4 R, 8 X, 16 XXX. Empty for all, also without one
    versions: tuple = ()         # single versions to download along with whole models
    hidden: tuple = ()           # files with any of these Civitai tags are skipped, in lower case
    min_likes: int = 0           # skip files with fewer likes
    base_models: tuple = ()      # only files made with one of these, () = all
    checks: dict = None          # "get new": creator -> {"image": time, "video": time, "from": time}
    count_ahead: bool = False    # finds out how many files there are while downloading, to show how far it is
    retries: int = 4
    timeout: int = 60


@dataclass
class Result:
    name: str
    status: str = "Waiting"
    found: int = 0
    downloaded: int = 0
    skipped: int = 0
    failed: int = 0
    taken: int = 0               # counts towards Config.limit
    total: int = 0               # how many files there are to go through, once that is known
    newest: str = ""             # when the newest file seen was posted
    begun: bool = False
    complete: bool = False       # every page was read
    gone: bool = False           # Civitai has no user with this name
    mode: str = ""               # what it is, from MODES
    ended: bool = False

    @property
    def handled(self):
        return self.downloaded + self.skipped + self.failed

    @property
    def share(self):
        """How far it is, from 0 to 1, or None while that isn't known."""
        return 1.0 if self.ended else min(.99, self.handled / max(1, self.total, self.found)) if self.total else None


@dataclass
class Transfer:
    """One of the simultaneous downloads, for the progress bars."""
    name: str = ""
    state: str = ""              # "", active, done, retry, failed or stopped
    done: int = 0
    total: int = 0               # 0 = Civitai didn't say
    started: float = 0.0
    seconds: float = 0.0


@dataclass
class Stats:
    results: list = field(default_factory=list)
    bytes: int = 0
    reasons: Counter = field(default_factory=Counter)

    def total(self, name):
        return sum(getattr(r, name) for r in self.results)


# ---------------------------------------------------------------- helpers

def ssl_context():
    """Windows' own certificates, so antivirus HTTPS scanning doesn't break us."""
    context = ssl.create_default_context()
    context.load_verify_locations(certifi.where())
    return context


def parse_targets(mode, text):
    """Turns the text box into a list. Accepts commas, new lines and pasted
    Civitai links. Raises ValueError with a readable message."""
    out = []
    for raw in re.split(r"[,\n]", text):
        t = raw.strip()
        if not t:
            continue
        if mode == "username":
            m = re.search(r"civitai\.\w+/user/([^/?#\s]+)", t)
            t = unquote(m.group(1)) if m else t
        elif mode in ("model", "version"):
            pattern = r"/models/(\d+)" if mode == "model" else r"modelVersionId=(\d+)"
            m = re.search(pattern, t)
            if m:
                t = m.group(1)
            if not re.fullmatch(r"[0-9]+", t) or int(t) == 0:
                kind = "model" if mode == "model" else "model version"
                raise ValueError(f"\"{t}\" is not a {kind} number or link.")
        else:
            t = re.sub(r"\s+", "_", t)
        if t not in out:
            out.append(t)
    if not out:
        raise ValueError("Type at least one entry first.")
    return out


def clean_name(part, max_length=100):
    part = part.replace("%20", " ").replace("%2B", "+").replace("%26", "&")
    part = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", part)
    part = re.sub(r"_+", "_", part.strip("._ "))
    # Windows silently drops trailing dots/spaces, so trim again after cutting
    part = part[:max_length].rstrip("._ ")
    if re.fullmatch(r"(?i)(con|prn|aux|nul|com\d|lpt\d)(\..*)?", part):
        part = "_" + part
    return part or "_"


def extract_meta(item):
    meta = item.get("meta")
    if not isinstance(meta, dict):
        return {}
    if isinstance(meta.get("meta"), dict) and meta["meta"]:
        return meta["meta"]
    if any(k in meta for k in ("prompt", "Model", "seed")):
        return meta
    return {}


def posted(item):
    """When a file was posted, or None."""
    try:
        time_ = datetime.fromisoformat(item["createdAt"])
        return time_ if time_.tzinfo else time_.replace(tzinfo=timezone.utc)
    except (KeyError, TypeError, ValueError):
        return None


def rating_level(item):
    """1 (PG) to 16 (XXX), or None if Civitai didn't say."""
    level = item.get("browsingLevel")
    if isinstance(level, int) and level > 0:
        return level
    return RATINGS.get(item.get("nsfwLevel"))


def reactions(item):
    """What Civitai sorts by for "most liked": likes, hearts and the rest together."""
    return sum(v for k, v in (item.get("stats") or {}).items() if k != "commentCount" and isinstance(v, int))


def likes_of(item):
    """(likes, hearts) of a file, or None if Civitai didn't say."""
    stats = item.get("stats")
    if not isinstance(stats, dict) or not isinstance(stats.get("likeCount"), int):
        return None
    return stats["likeCount"], stats.get("heartCount") or 0


META_KEYS = {"Size", "seed", "Model", "steps", "hashes", "prompt", "Version", "sampler", "cfgScale", "clipSkip",
             "resources", "Model hash", "negativePrompt", "civitaiResources", "additionalResources", "comfy",
             "Denoising strength", "Hires upscale", "Hires steps", "Hires upscaler", "width", "height", "Civitai tags",
             "Civitai Downloader resource", "Civitai Downloader resources"}


def tag_names(item):
    """The tags of a file on Civitai."""
    return [str(t["name"]) for t in item.get("tags") or [] if isinstance(t, dict) and t.get("name")]


def read_meta_file(path):
    """Reads back a text file written by _write_meta (or the original script)."""
    with open(path, encoding="utf-8", errors="replace") as f:
        text = f.read()
    meta, key, blank = {}, None, text.startswith("No metadata available")
    for line in text.split("\n"):
        if blank and not line.startswith("Civitai "):
            continue
        if line.startswith(("Civitai Downloader resource: ", "Civitai Downloader resources: ")):  # written by save_resources
            key = "Civitai Downloader resources"
            row = _read_resource(line)
            meta.setdefault(key, [])
            if row:
                meta[key].append(row)
            continue
        m = re.match(r"([^:]{1,40}): ?(.*)", line)
        # Prompts can have several lines and colons, so only a known name ends one
        if m and (m[1] in META_KEYS or key not in ("prompt", "negativePrompt")):
            key = m[1]
            meta[key] = m[2]
        elif key:
            meta[key] += "\n" + line
    return meta


def _read_resource(line):
    """[kind, title, weight, page] from one line of a text file, or None."""
    parts = line.partition(": ")[2].strip().split(" | ", 3)
    if len(parts) != 4:
        return None
    kind, weight, page, title = parts
    return [kind, title, weight if weight != "-" else None, page if page.startswith("https://civitai.com/") else None]


def meta_file(path, image_id):
    """The text file next to an image or video, or None."""
    for name in (f"{image_id}_meta.txt", f"{image_id}_no_meta.txt"):
        name = os.path.join(os.path.dirname(path), name)
        if os.path.isfile(name):
            return name
    return None


def with_text_file(path):
    """A file, and its text file when no other image or video uses that."""
    folder, name = os.path.split(path)
    image_id = name.split(".")[0]
    text = meta_file(path, image_id)
    others = [e for e in ("png", "jpeg", "jpg", "webp", "gif", "mp4", "webm") if f"{image_id}.{e}" != name.lower()]
    if text and not any(os.path.isfile(os.path.join(folder, f"{image_id}.{e}")) for e in others):
        return [path, text]
    return [path]


def add_to_meta_file(path, tags, found):
    """Puts the tags and resources at the end of a text file. Everything else in it stays
    byte for byte the same: only lines that an earlier call added are written again."""
    flat = lambda value: " ".join(str(value).split())
    lines = [] if tags is None else [f"Civitai tags: {flat(tags)}"]
    lines += [f"Civitai Downloader resource: {flat(kind)} | {'-' if weight is None else flat(weight)} | {page or '-'} | {flat(title)}"
              for kind, title, weight, page in found] or ["Civitai Downloader resources: none"]
    with open(path, "r+b") as f:
        data = f.read()
        end = "\r\n" if b"\r\n" in data else "\n"
        start = len(data)
        while True:
            line_start = data.rfind(b"\n", 0, len(data[:start].rstrip(b"\r\n"))) + 1
            line = data[line_start:start]
            if not line.startswith((b"Civitai Downloader resource: ", b"Civitai Downloader resources: ")) and \
                    not (tags is not None and line.startswith(b"Civitai tags:")):
                break
            start = line_start
            if not start:
                break
        gap = "" if not start or data[:start].endswith(b"\n") else end
        f.seek(start)
        f.write((gap + end.join(lines)).encode("utf-8", "replace"))
        f.truncate()


LOOK_UP = 3  # saved resources from a lower number are looked up again


def save_resources(db_path, key, creator, path, tags, found):
    """Remembers what Civitai said about a file, in the records and in its text file.
    The tags are None to leave them as they are."""
    text_file = meta_file(path, key.split("_")[0])
    history = History(db_path)
    try:
        known, meta = history.info(key)
        if not meta and text_file:
            meta = read_meta_file(text_file)
        meta["Civitai Downloader resources"] = [list(row) for row in found]
        meta["Civitai Downloader look-up"] = LOOK_UP
        if tags is not None:
            meta["Civitai tags"] = tags
        with history.db:
            history.add_info(key, known or creator, meta)
    finally:
        history.close()
    if text_file:  # else: downloaded without metadata, so none is made now
        add_to_meta_file(text_file, tags, found)


def target_folder(mode, name):
    """Where the files of one creator, model, version or tag go, inside the download folder."""
    inner = {"model": f"model_{name}", "version": f"modelVersion_{name}"}.get(mode) or clean_name(name)
    return os.path.join(MODES[mode][1], inner)


def civitai_page(mode, name):
    """The page of a creator, model, version or tag."""
    if mode == "tag":
        name = name.replace("_", " ")
    return f"https://civitai.com/{ {'username': 'user', 'model': 'models', 'version': 'model-versions'}.get(mode, mode)}/{quote(name)}"


MEDIA_FILE = re.compile(r"(\d+)\.(png|jpe?g|webp|gif|mp4|webm)", re.IGNORECASE)


def scan_files(folder):
    """Yields (id, path, size, modified) for the images and videos under a folder."""
    try:
        entries = list(os.scandir(folder))
    except OSError:
        return
    for entry in entries:
        if entry.is_dir():
            yield from scan_files(entry.path)
            continue
        m = MEDIA_FILE.fullmatch(entry.name)
        if m:
            info = entry.stat()
            yield m[1], entry.path, info.st_size, info.st_mtime


def files_in(folder):
    """The images and videos under a folder: id -> path."""
    return {image_id: path for image_id, path, _size, _modified in scan_files(folder)}


def count_files(folder):
    """How many images and videos are under a folder. Raises OSError when it can't be read."""
    total = 0
    with os.scandir(folder) as entries:
        for entry in entries:
            total += count_files(entry.path) if entry.is_dir() else bool(MEDIA_FILE.fullmatch(entry.name))
    return total


def _changed(path, depth):
    """When something was last added to a folder or the folders inside it."""
    newest = os.stat(path).st_mtime
    with os.scandir(path) as entries:
        for entry in entries:
            if entry.is_dir():
                newest = max(newest, _changed(entry.path, depth - 1) if depth > 1 else os.stat(entry.path).st_mtime)  # entry.stat() can lag behind
    return newest


def rename_tag_folder(folder, db_path):
    """Gives the folder with tags its present name, once. True if there was one to rename."""
    old, new = os.path.join(folder, OLD_TAGS), os.path.join(folder, MODES["tag"][1])
    if not os.path.isdir(old) or os.path.exists(new):
        return False
    try:
        os.rename(old, new)
    except OSError as e:  # a file in it is open; the next look tries again
        logging.warning("Can't rename %s: %s", old, e)
        return False
    history = History(db_path)
    try:
        history.moved(old, new)
    finally:
        history.close()
    return True


def library(folder):
    """What is in a download folder: mode -> {creator, number or tag: when a
    file was last added}. Only looks at folder dates, so it stays quick."""
    found = {}
    for mode, (_label, name) in MODES.items():
        found[mode] = {}
        try:
            entries = list(os.scandir(os.path.join(folder, name)))
        except OSError:
            continue
        for entry in entries:
            target = entry.name
            if mode in ("model", "version"):
                m = re.fullmatch(r"model(?:Version)?_(\d+)", target)
                target = m and m[1]
            try:
                if target and entry.is_dir() and any(os.scandir(entry.path)):
                    found[mode][target] = _changed(entry.path, 2 if mode == "tag" else 1)
            except OSError:
                continue
    return found


def resources(meta):
    """The models, LoRAs and so on that a file was made with, as far as Civitai
    can look them up. Returns [(version id or None, hash or None, name, weight)]."""
    def as_list(key, kind):
        value = meta.get(key)
        if isinstance(value, str):  # read back from a text file
            try:
                value = ast.literal_eval(value)
            except (ValueError, SyntaxError, MemoryError, RecursionError):
                value = None
        return value if isinstance(value, kind) else kind()

    found = []
    for key in ("civitaiResources", "additionalResources"):
        for r in as_list(key, list):
            if isinstance(r, dict):
                m = re.search(r"civitai:\d+@(\d+)", str(r.get("name") or r.get("air") or ""))
                version = r.get("modelVersionId") or (m and m[1])
                if str(version).isdigit():
                    found.append((int(version), None, "", r.get("weight") or r.get("strength")))
    found += [(int(v), None, "", None) for v in as_list("modelVersionIds", list) if str(v).isdigit()]
    hashes = [(r.get("hash"), r.get("name"), r.get("weight")) for r in as_list("resources", list) if isinstance(r, dict)]
    weights = {name: weight for _hash, name, weight in hashes}
    for name, value in as_list("hashes", dict).items():
        name = str(name).split(":", 1)[-1]
        hashes.append((value, name, weights.get(name)))
    hashes += [(meta.get("Model hash"), meta.get("Model"), None), (meta.get("VAE hash"), meta.get("VAE"), None)]
    seen = {}
    for value, name, weight in hashes:
        value = str(value or "").strip().lower()
        if re.fullmatch(r"[0-9a-f]{8,64}", value) and (value not in seen or weight and not seen[value][3]):
            seen[value] = (None, value, str(name or ""), weight)
    return found + list(seen.values())


MODEL_FILE = re.compile(r"\.(safetensors|ckpt|gguf|sft|pt|pth)$", re.IGNORECASE)


def file_stem(value):
    """The name of a model file without its folder and ending."""
    return MODEL_FILE.sub("", re.split(r"[\\/]", str(value or "").strip())[-1])


def embedded_names(path):
    """The model and LoRA files named in the ComfyUI workflow inside a picture."""
    try:
        with Image.open(path) as image:
            nodes = json.loads(image.info.get("prompt") or "{}")
    except (OSError, ValueError, TypeError, SyntaxError, RecursionError, Image.DecompressionBombError):
        return []
    names = []

    def walk(value, key=""):
        if isinstance(value, dict):
            if value.get("on") is not False:  # else: a LoRA that was switched off
                for k, v in value.items():
                    walk(v, str(k))
        elif isinstance(value, list):
            for v in value:
                walk(v, key)
        elif isinstance(value, str) and MODEL_FILE.search(value) and not re.search("vae|clip|text|upscale", key):
            names.append(file_stem(value))
    walk(nodes)
    return list(dict.fromkeys(names))


def named_resources(meta):
    """What the file's own settings mention, by file name: [(kind, name, weight)]."""
    clean = file_stem

    def as_list(key):
        value = meta.get(key)
        if isinstance(value, str) and value.startswith("["):  # read back from a text file
            try:
                value = ast.literal_eval(value)
            except (ValueError, SyntaxError, MemoryError, RecursionError):
                value = None
        return value if isinstance(value, list) else []

    found = [("Model", clean(v), None) for v in [meta.get("Model"), *as_list("models")] if isinstance(v, str)]
    for r in as_list("additionalResources") + as_list("resources"):
        if isinstance(r, dict) and r.get("name") and "urn:air" not in str(r["name"]):
            kind = {"lora": "LoRA", "model": "Model", "checkpoint": "Model"}.get(str(r.get("type")).lower())
            if kind:
                found.append((kind, clean(r["name"]), r.get("strength", r.get("weight"))))
    seen = {}
    for kind, name, weight in found:
        if name:
            seen.setdefault((kind, name.lower()), (kind, name, weight))
    return list(seen.values())


def is_blank(meta):
    return not meta or all(str(v).strip() == "" for v in meta.values())


def detect_extension(data):
    if data.startswith(b"\x89PNG\r\n\x1a\n"): return ".png"
    if data.startswith(b"\xff\xd8\xff"): return ".jpeg"
    if data.startswith(b"RIFF") and data[8:12] == b"WEBP": return ".webp"
    if data[4:8] == b"ftyp": return ".mp4"
    if data.startswith(b"\x1a\x45\xdf\xa3"): return ".webm"
    return None


def media_url(item, quality):
    url = item["url"]
    if quality == "HD":
        return re.sub(r"width=\d+", "original=true", url)
    return url.replace("/original=true/", "/width=1024/")


# ---------------------------------------------------------------- history

class History:
    """Same database format as the original script."""

    def __init__(self, path):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        self.db = sqlite3.connect(path, timeout=15, uri=True)
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.execute("PRAGMA synchronous=NORMAL")
        self.db.executescript("""
            CREATE TABLE IF NOT EXISTS tracked_images (
                image_key TEXT PRIMARY KEY, image_id TEXT NOT NULL, quality TEXT NOT NULL,
                path TEXT NOT NULL, download_date TEXT NOT NULL, url TEXT, checkpoint_name TEXT);
            CREATE TABLE IF NOT EXISTS image_tags (
                image_key TEXT NOT NULL, tag TEXT NOT NULL, PRIMARY KEY (image_key, tag),
                FOREIGN KEY(image_key) REFERENCES tracked_images(image_key) ON DELETE CASCADE
            ) WITHOUT ROWID;
            CREATE INDEX IF NOT EXISTS idx_image_tags_tag ON image_tags (tag);
            CREATE TABLE IF NOT EXISTS file_info (
                image_key TEXT PRIMARY KEY, creator TEXT, prompt TEXT, meta TEXT);
            CREATE TABLE IF NOT EXISTS failed_files (
                image_key TEXT PRIMARY KEY, item TEXT NOT NULL, folder TEXT NOT NULL, quality TEXT NOT NULL,
                sort INTEGER NOT NULL, metadata INTEGER NOT NULL, tag TEXT, reason TEXT);
            CREATE TABLE IF NOT EXISTS to_look_up (
                image_key TEXT PRIMARY KEY, creator TEXT NOT NULL, base TEXT, posted TEXT);
            CREATE TABLE IF NOT EXISTS post_dates (image_id INTEGER PRIMARY KEY, posted REAL NOT NULL);
            CREATE TABLE IF NOT EXISTS dimensions (
                path TEXT PRIMARY KEY, bytes INTEGER NOT NULL, width INTEGER NOT NULL, height INTEGER NOT NULL) WITHOUT ROWID;
            CREATE TABLE IF NOT EXISTS cleared (image_key TEXT PRIMARY KEY) WITHOUT ROWID;
            CREATE TABLE IF NOT EXISTS likes (
                image_id INTEGER PRIMARY KEY, likes INTEGER NOT NULL, hearts INTEGER NOT NULL, seen REAL NOT NULL);
            CREATE TABLE IF NOT EXISTS favourites (
                image_id TEXT PRIMARY KEY, image_key TEXT NOT NULL, path TEXT NOT NULL, url TEXT, creator TEXT, added REAL NOT NULL);
            CREATE TABLE IF NOT EXISTS deleted (image_id TEXT PRIMARY KEY, path TEXT NOT NULL) WITHOUT ROWID;
            CREATE TABLE IF NOT EXISTS about (image_id INTEGER PRIMARY KEY, base TEXT, rating INTEGER);
            CREATE TABLE IF NOT EXISTS samples (
                path TEXT PRIMARY KEY, bytes INTEGER NOT NULL, modified REAL NOT NULL, digest BLOB NOT NULL) WITHOUT ROWID;
        """)

    def close(self):
        self.db.close()

    def count(self):
        return self.db.execute("SELECT COUNT(*) FROM tracked_images").fetchone()[0]

    def has(self, key):
        return self.db.execute("SELECT 1 FROM tracked_images WHERE image_key=?", (key,)).fetchone() is not None

    def add(self, key, image_id, quality, path, url, checkpoint, tag):
        with self.db:
            self.db.execute(
                """INSERT INTO tracked_images VALUES (?,?,?,?,?,?,?)
                   ON CONFLICT(image_key) DO UPDATE SET path=excluded.path,
                   download_date=excluded.download_date, url=excluded.url,
                   checkpoint_name=excluded.checkpoint_name""",
                (key, image_id, quality, path, datetime.now().strftime("%Y-%m-%d - %H:%M"), url, checkpoint))
            self.db.execute("DELETE FROM cleared WHERE image_key=?", (key,))
            self.db.execute("DELETE FROM deleted WHERE image_id=?", (image_id,))
            self.db.execute("UPDATE favourites SET path=?, image_key=? WHERE image_id=?", (path, key, image_id))
            if tag:
                self.db.execute("INSERT OR IGNORE INTO image_tags VALUES (?,?)", (key, tag))

    def clear_list(self):
        """Leaves everything downloaded until now out of the list."""
        with self.db:
            self.db.execute("INSERT OR IGNORE INTO cleared SELECT image_key FROM tracked_images")

    def adopt(self, key, image_id, quality, path, item, meta):
        """Remembers a file that was already in the folder, dated when it was saved."""
        when = datetime.fromtimestamp(os.path.getmtime(path)).strftime("%Y-%m-%d - %H:%M")
        with self.db:
            self.db.execute("INSERT OR IGNORE INTO tracked_images VALUES (?,?,?,?,?,?,?)",
                            (key, image_id, quality, path, when, item["url"], str(meta.get("Model") or "").strip() or None))
            self.add_info(key, item.get("username"), meta)

    def add_tag(self, key, tag):
        with self.db:
            self.db.execute("INSERT OR IGNORE INTO image_tags VALUES (?,?)", (key, tag))

    # -- when files were posted on Civitai
    def post_dates(self, ids):
        """{id: when} for the ones that are known."""
        found = {}
        for start in range(0, len(ids), 500):
            part = ids[start:start + 500]
            found.update((str(i), when) for i, when in self.db.execute(
                f"SELECT image_id, posted FROM post_dates WHERE image_id IN ({','.join('?' * len(part))})", [int(i) for i in part]))
        return found

    def save_post_dates(self, dates):
        with self.db:
            self.db.executemany("INSERT OR REPLACE INTO post_dates VALUES (?,?)", [(int(i), when) for i, when in dates.items()])

    # -- likes and hearts, which change, so it is kept when they were seen
    def likes(self, ids):
        """{id: ((likes, hearts), when seen)} for the ones that are known."""
        found = {}
        for start in range(0, len(ids), 500):
            part = ids[start:start + 500]
            found.update((str(i), ((likes, hearts), seen)) for i, likes, hearts, seen in self.db.execute(
                f"SELECT * FROM likes WHERE image_id IN ({','.join('?' * len(part))})", [int(i) for i in part]))
        return found

    def save_likes(self, items):
        """items: as Civitai sends them."""
        rows = [(int(i["id"]), *likes_of(i), time.time()) for i in items if i.get("id") and likes_of(i)]
        with self.db:
            self.db.executemany("INSERT OR REPLACE INTO likes VALUES (?,?,?,?)", rows)

    # -- base model and content rating
    def about(self, image_id):
        """(base model or "", rating or 0), or None while that isn't known."""
        return self.db.execute("SELECT base, rating FROM about WHERE image_id=?", (int(image_id),)).fetchone()

    def save_about(self, items):
        """items: as Civitai sends them."""
        with self.db:
            self.db.executemany("INSERT OR REPLACE INTO about VALUES (?,?,?)", [
                (int(i["id"]), str(i.get("baseModel") or ""), rating_level(i) or 0) for i in items if i.get("id")])

    def keys(self, ids):
        """The remembered files among these: id -> (key, url)."""
        found = {}
        for image_id in ids:
            row = self.db.execute("SELECT image_key, url FROM tracked_images WHERE image_key IN (?,?) ORDER BY image_key", (f"{image_id}_HD", f"{image_id}_SD")).fetchone()
            if row:
                found[image_id] = row
        return found

    # -- favourites
    def favourite_ids(self):
        return {row[0] for row in self.db.execute("SELECT image_id FROM favourites")}

    def set_favourites(self, on, rows):
        """rows: [(image id, key, path, url, creator)], the first one shown first."""
        now = time.time()
        with self.db:
            if on:
                self.db.executemany("INSERT OR REPLACE INTO favourites VALUES (?,?,?,?,?,?)",
                                    [(*row, now - i / 1000) for i, row in enumerate(rows)])
            else:
                self.db.executemany("DELETE FROM favourites WHERE image_id=?", [(row[0],) for row in rows])

    def find_favourites(self, text=""):
        """Like find(), for the favourites: the last one added first."""
        rows = self.db.execute("""SELECT v.image_key, v.path, v.url, v.creator, i.checkpoint_name, f.creator, f.prompt
            FROM favourites v LEFT JOIN tracked_images i ON i.image_key=v.image_key
            LEFT JOIN file_info f ON f.image_key=v.image_key ORDER BY v.added DESC""")
        words, found = text.lower().split(), []
        for key, path, url, *about in rows:
            whole = " ".join(str(part or "") for part in (key, os.path.dirname(path), *about)).lower()
            if all(word in whole for word in words) and os.path.isfile(path):
                found.append((key, path, url, key.rpartition("_")[2]))
        return found

    # -- single files that were deleted, which shouldn't come back by themselves
    def deleted_ids(self):
        return {row[0] for row in self.db.execute("SELECT image_id FROM deleted")}

    def moved(self, old, new):
        """A folder has another name now."""
        start = os.path.join(old, "")
        with self.db:
            for table, column in (("tracked_images", "path"), ("favourites", "path"), ("deleted", "path"), ("dimensions", "path"),
                                  ("samples", "path"), ("failed_files", "folder")):
                self.db.execute(f"UPDATE OR REPLACE {table} SET {column}=? || substr({column}, ?) "
                                f"WHERE substr({column}, 1, ?)=? COLLATE NOCASE", (os.path.join(new, ""), len(start) + 1, len(start), start))

    def removed(self, image_id, path, kept=None):
        """A file went to the Recycle Bin. kept: the path of an identical file that stays."""
        with self.db:
            same = kept and os.path.basename(kept).split(".")[0] == image_id
            if same:  # the program goes on with the other copy
                self.db.execute("UPDATE OR IGNORE tracked_images SET path=? WHERE image_id=? AND path=? COLLATE NOCASE", (kept, image_id, path))
                self.db.execute("UPDATE favourites SET path=? WHERE image_id=? AND path=? COLLATE NOCASE", (kept, image_id, path))
            self.db.execute("INSERT OR REPLACE INTO deleted VALUES (?,?)", (image_id, path))
            for table in ("dimensions", "samples"):
                self.db.execute(f"DELETE FROM {table} WHERE path=?", (path,))

    # -- the end of files, to find identical ones without reading everything again
    def samples(self, files):
        """files: {path: (size, modified)}. {path: digest} for those that are known and didn't change."""
        found, paths = {}, list(files)
        for start in range(0, len(paths), 500):
            part = paths[start:start + 500]
            found.update((path, digest) for path, size, modified, digest in self.db.execute(
                f"SELECT * FROM samples WHERE path IN ({','.join('?' * len(part))})", part) if (size, modified) == files[path])
        return found

    def save_samples(self, rows):
        with self.db:
            self.db.executemany("INSERT OR REPLACE INTO samples VALUES (?,?,?,?)", rows)

    # -- dimensions, because reading them from the files takes long
    def dimensions(self, files):
        """files: {path: size in bytes}. {path: (width, height)} for those that are known and still the same size."""
        found, paths = {}, list(files)
        for start in range(0, len(paths), 500):
            part = paths[start:start + 500]
            found.update((path, (width, height)) for path, size, width, height in self.db.execute(
                f"SELECT * FROM dimensions WHERE path IN ({','.join('?' * len(part))})", part) if size == files[path])
        return found

    def save_dimensions(self, rows):
        """rows: [(path, size in bytes, width, height)]"""
        with self.db:
            self.db.executemany("INSERT OR REPLACE INTO dimensions VALUES (?,?,?,?)", rows)

    # -- details for searching and for the prompt window
    def add_info(self, key, creator, meta):
        text = json.dumps(meta, ensure_ascii=False, default=str)
        if len(text) > 100_000:  # whole ComfyUI workflows
            text = json.dumps({k: v for k, v in meta.items() if len(str(v)) < 20_000}, ensure_ascii=False, default=str)
        self.db.execute("INSERT OR REPLACE INTO file_info VALUES (?,?,?,?)",
                        (key, creator, str(meta.get("prompt") or ""), text))

    def info(self, key):
        """Returns (creator, meta) or (None, {})."""
        row = self.db.execute("SELECT creator, meta FROM file_info WHERE image_key=?", (key,)).fetchone()
        try:
            meta = json.loads(row[1]) if row else {}
        except (TypeError, ValueError):
            meta = {}
        return row[0] if row else None, meta if isinstance(meta, dict) else {}

    # -- new files whose resources still have to be looked up
    def look_up_later(self, key, item):
        if item.get("username"):
            self.db.execute("INSERT OR REPLACE INTO to_look_up VALUES (?,?,?,?)",
                            (key, item["username"], item.get("baseModel"), str(item.get("createdAt") or "")))

    def to_look_up(self):
        """[(creator, number of files)]"""
        return self.db.execute("SELECT creator, COUNT(*) FROM to_look_up GROUP BY creator ORDER BY MIN(rowid)").fetchall()

    def look_up_rows(self, creator, most):
        """[(key, path, base model, when posted, meta)], the newest first."""
        rows = self.db.execute("""SELECT q.image_key, i.path, q.base, q.posted FROM to_look_up q
            LEFT JOIN tracked_images i ON i.image_key=q.image_key WHERE q.creator=?
            ORDER BY q.posted DESC LIMIT ?""", (creator, most)).fetchall()
        return [(key, path or "", base, posted, self.info(key)[1]) for key, path, base, posted in rows]

    def looked_up(self, key):
        with self.db:
            self.db.execute("DELETE FROM to_look_up WHERE image_key=?", (key,))

    def fill_info(self):
        """Adds details for files from earlier versions, read from the text
        files next to them. Returns how many were added."""
        rows = self.db.execute("""SELECT image_key, image_id, path FROM tracked_images
            WHERE image_key NOT IN (SELECT image_key FROM file_info)""").fetchall()
        folders, added = {}, 0
        for start in range(0, len(rows), 200):
            batch = []
            for key, image_id, path in rows[start:start + 200]:
                folder = os.path.dirname(path)
                if folder not in folders:
                    try:
                        folders[folder] = set(os.listdir(folder)) if os.path.isabs(folder) else None
                    except OSError:
                        folders[folder] = None  # moved, or the drive is not connected: try again next time
                if folders[folder] is None:
                    continue
                meta, name = {}, f"{image_id}_meta.txt"
                if name in folders[folder]:
                    try:
                        meta = read_meta_file(os.path.join(folder, name))
                    except OSError:
                        pass
                m = re.search(r"Username_Search[\\/]([^\\/]+)", path)
                batch.append((key, m[1] if m else None, meta))
            with self.db:
                for entry in batch:
                    self.add_info(*entry)
            added += len(batch)
        return added

    def find(self, text="", most=2000, listed=False):
        """Newest files that still exist and match every word. Without words, the ones since the list was cleared.
        listed: only looks through what it gives without words.
        Returns ([(key, path, url, quality)], whether there are more)."""
        where, values = [], []
        among = {row[0] for row in self.find("", most)[0]} if listed and text.split() else None
        for word in text.split():
            word = "%" + re.sub(r"([%_!])", r"!\1", word) + "%"
            where.append("(i.image_id LIKE ? ESCAPE '!' OR i.checkpoint_name LIKE ? ESCAPE '!' OR "
                         "f.creator LIKE ? ESCAPE '!' OR f.prompt LIKE ? ESCAPE '!')")
            values += [word] * 4
        if not where:
            where = ["i.image_key NOT IN (SELECT image_key FROM cleared)"]
        rows = self.db.execute(f"""SELECT i.image_key, i.path, i.url, i.quality FROM tracked_images i
            LEFT JOIN file_info f ON f.image_key=i.image_key WHERE {" AND ".join(where)}
            ORDER BY i.download_date DESC, i.rowid DESC""", values)
        found, missing = [], set()
        for row in rows:
            folder = os.path.dirname(row[1])
            if folder in missing or among is not None and row[0] not in among:
                continue
            if not os.path.isfile(row[1]):
                if not os.path.isdir(folder):
                    missing.add(folder)
                continue
            if len(found) == most:
                return found, True
            found.append(row)
        return found, False

    def under(self, folder):
        """The remembered files in a folder: id -> (key, url)."""
        start = os.path.join(folder, "")
        return {image_id: (key, url) for key, image_id, url in self.db.execute(
            "SELECT image_key, image_id, url FROM tracked_images WHERE substr(path, 1, ?)=?", (len(start), start))}

    def forget_files(self, folder, ids):
        """Called after a folder was deleted, so its files can be downloaded again.
        ids are the files it had: the old script could store their paths differently."""
        start = os.path.join(folder, "")
        keys = {row[0] for row in self.db.execute(
            "SELECT image_key FROM tracked_images WHERE substr(path, 1, ?)=? COLLATE NOCASE", (len(start), start))}
        for key in (f"{image_id}_{quality}" for image_id in ids for quality in ("HD", "SD")):
            row = self.db.execute("SELECT path FROM tracked_images WHERE image_key=?", (key,)).fetchone()
            if row and not os.path.isfile(row[0]):
                keys.add(key)
        with self.db:
            for table in ("image_tags", "file_info", "to_look_up", "cleared", "tracked_images"):
                self.db.executemany(f"DELETE FROM {table} WHERE image_key=?", [(key,) for key in keys])
            for table in ("dimensions", "samples", "deleted"):
                self.db.execute(f"DELETE FROM {table} WHERE substr(path, 1, ?)=? COLLATE NOCASE", (len(start), start))
            self.db.executemany("DELETE FROM deleted WHERE image_id=?", [(image_id,) for image_id in ids])
            self.db.execute("DELETE FROM failed_files WHERE substr(folder || ?, 1, ?)=? COLLATE NOCASE", (os.sep, len(start), start))

    # -- files that failed
    def add_failed(self, key, item, folder, quality, sort, metadata, tag, reason):
        with self.db:
            self.db.execute("INSERT OR REPLACE INTO failed_files VALUES (?,?,?,?,?,?,?,?)",
                            (key, json.dumps(item, default=str), folder, quality, sort, metadata, tag, reason))

    def failed(self):
        return self.db.execute("SELECT item, folder, quality, sort, metadata, tag FROM failed_files").fetchall()

    def failed_count(self):
        return self.db.execute("SELECT COUNT(*) FROM failed_files").fetchone()[0]

    def forget_failed(self, key=None):
        with self.db:
            if key is None:
                self.db.execute("DELETE FROM failed_files")
            else:
                self.db.execute("DELETE FROM failed_files WHERE image_key=?", (key,))

    def tag_rows(self, tag):
        return self.db.execute(
            """SELECT i.path, i.url, i.checkpoint_name, o.tag FROM tracked_images i
               JOIN image_tags t ON t.image_key=i.image_key AND t.tag=?
               LEFT JOIN image_tags o ON o.image_key=i.image_key AND o.tag<>?
               ORDER BY i.image_id, o.tag""", (tag, tag)).fetchall()


# ---------------------------------------------------------------- engine

class Downloader:
    """Run with start() from a worker thread. stop() is safe from any thread.
    `stats` can be read at any time; `log(level, text)` receives messages."""

    def __init__(self, cfg, log, transport=None, saved=None):
        self.cfg = cfg
        self.log = log
        self.saved = saved       # saved(path, item, quality) is called for every finished file
        self.transport = transport
        self.stats = Stats([Result(t, mode=cfg.mode) for t in cfg.targets] + [Result(t, mode="version") for t in cfg.versions])
        self.transfers = [Transfer() for _ in range(cfg.concurrency)]
        self._free = list(range(cfg.concurrency))
        self.stopped = False
        self._loop = None
        self._task = None
        self._claimed = set()
        # Civitai filters by type itself, which saves reading unwanted pages
        self._type_param = "" if cfg.kind == "both" else f"&type={cfg.kind}"
        # Civitai always lists a model's files newest first, whatever is asked, so _run_liked() asks for each version.
        # Without a maximum everything from a tag is downloaded anyway, and asking for each version would only take longer.
        self.order = cfg.order if cfg.mode != "tag" or cfg.limit else "Newest"
        highest = next(name for name, level in RATINGS.items() if name == "X" or cfg.ratings and max(cfg.ratings) <= level)
        self._filters = f"&nsfw={highest}&sort={quote(self.order)}" + (f"&period={cfg.period}" if cfg.period else "") + "&withTags=true"
        # For models and versions Civitai ignores this, so _wanted() looks at it too
        if cfg.base_models and cfg.mode == "username":
            self._filters += "&baseModels=" + quote(",".join(cfg.base_models), safe=",")
        self._deleted = set()
        self._oldest = datetime.now(timezone.utc) - timedelta(days=PERIODS[cfg.period]) if cfg.period else None

    # -- control
    def start(self):
        """Returns 'done', 'stopped' or 'error'."""
        try:
            asyncio.run(self._main())
            return "done"
        except asyncio.CancelledError:
            outcome = "stopped"
        except BaseExceptionGroup as group:
            leaf = group
            while isinstance(leaf, BaseExceptionGroup):
                leaf = leaf.exceptions[0]
            self.log("error", str(leaf) if isinstance(leaf, FatalError) else f"{type(leaf).__name__}: {leaf}")
            outcome = "error"
        except Exception as e:
            self.log("error", str(e) if isinstance(e, FatalError) else f"{type(e).__name__}: {e}")
            outcome = "error"
        for r in self.stats.results:
            if r.status in ("Waiting", "Working"):
                r.status = "Stopped"
        return outcome

    def stop(self):
        self.stopped = True
        if self._loop and self._task:
            try:
                self._loop.call_soon_threadsafe(self._task.cancel)
            except RuntimeError:
                pass  # already finished

    async def _main(self):
        self._loop = asyncio.get_running_loop()
        self._task = asyncio.current_task()
        if self.stopped:
            raise asyncio.CancelledError
        cfg = self.cfg
        if cfg.mode != "retry":  # failed files go to the folder they were meant for
            root = os.path.join(os.path.abspath(cfg.output_dir), MODES[cfg.mode][1])
            try:
                os.makedirs(root, exist_ok=True)
            except OSError as e:
                raise FatalError(f"Can't use the download folder: {e.strerror or e}")
        self.slots = asyncio.Semaphore(cfg.concurrency)
        self.searches = asyncio.Semaphore(PARALLEL_SEARCHES)
        self.history = History(cfg.db_path)
        self._deleted = self.history.deleted_ids()
        try:
            async with httpx.AsyncClient(
                headers={"User-Agent": "Artpile/1.0"}, auth=own_key.sign, timeout=cfg.timeout,
                follow_redirects=True, verify=ssl_context(), transport=self.transport,
                limits=httpx.Limits(max_connections=cfg.concurrency + PARALLEL_SEARCHES),
            ) as self.client:
                if cfg.mode == "retry":
                    await self._run_failed(self.stats.results[0])
                elif cfg.mode == "tag":
                    for result in self.stats.results:
                        await self._run_tag(result, root)
                else:
                    async with asyncio.TaskGroup() as group:
                        for result in self.stats.results:
                            group.create_task(self._run_direct(result))
        finally:
            self.history.close()

    # -- network
    async def _with_retries(self, attempt_fn, label):
        """The original's retry never fired, because errors were caught inside
        the retried function. Here temporary failures really are retried."""
        for attempt in range(self.cfg.retries + 1):
            try:
                return await attempt_fn()
            except (httpx.TransportError, _Retry) as e:
                reason = str(e) if isinstance(e, _Retry) else f"Network problem ({type(e).__name__})"
                if attempt == self.cfg.retries:
                    raise ApiError(reason) from e
                wait = max(getattr(e, "wait", 0), random.uniform(0.5, 1) * min(30, 2 ** (attempt + 1)))
                self.log("debug", f"{label}: {reason}, trying again in {wait:.0f}s")
                await asyncio.sleep(wait)

    @staticmethod
    def _check_status(response):
        code = response.status_code
        if code in RETRY_STATUS:
            try:
                wait = min(120.0, float(response.headers.get("retry-after", 0)))
            except ValueError:
                wait = 0.0
            raise _Retry(f"HTTP {code}", wait)
        if code >= 400:
            raise ApiError(f"HTTP {code}")

    async def _get_json(self, url):
        async def attempt():
            response = await self.client.get(url)
            if response.status_code == 500 and "not found" in response.text[:500].lower():
                raise ApiError("Not found")
            self._check_status(response)
            try:
                return response.json()
            except ValueError:
                raise _Retry("Unreadable answer from Civitai")
        return await self._with_retries(attempt, "Civitai")

    # -- searches
    async def _run_direct(self, result):
        mode, name = result.mode, result.name
        param = {"username": f"username={quote(name)}", "model": f"modelId={name}",
                 "version": f"modelVersionId={name}"}[mode]
        folder = os.path.join(os.path.abspath(self.cfg.output_dir), target_folder(mode, name))
        async with self.searches:
            result.status, result.begun = "Working", True
            url = f"{IMAGES_API}?{param}{self._filters}{self._type_param}&withMeta=true&limit=100"
            if mode == "model" and self.order != "Newest":
                error = await self._run_liked(name, await self._versions(name), folder, result)
            else:
                error = await self._run_pages(url, folder, result)
            if mode == "username" and not error and result.found == 0:
                actual = await self._actual_name(folder)
                if actual and actual.lower() != name.lower():
                    self.log("info", f"{name} is called {actual} on Civitai")
                    error = await self._run_pages(url.replace(param, f"username={quote(actual)}"), folder, result)
                elif not actual:
                    result.gone = await self._is_gone(name)
        result.complete = not error and not self._full(result)
        self._finish(result, error)

    async def _is_gone(self, name):
        """Whether Civitai has no user with this name. Users without posts do exist."""
        async def attempt():
            response = await self.client.get(f"{MODELS_API}?username={quote(name)}&limit=1&nsfw=true")
            if response.status_code == 404 and "user not found" in response.text[:500].lower():
                return True
            self._check_status(response)
            return False
        try:
            return await self._with_retries(attempt, "Civitai")
        except ApiError as e:
            self.log("debug", f"Could not check whether {name} exists: {e}")
            return False

    async def _actual_name(self, folder):
        """Folder names can differ from profile names (underscores are trimmed,
        people rename themselves), so this asks who posted a file in the folder."""
        ids = sorted(await asyncio.to_thread(files_in, folder), key=int)
        for image_id in ids[-3:]:
            try:
                data = await self._get_json(f"{IMAGES_API}?imageId={image_id}&nsfw=X")
            except ApiError:
                continue
            for item in data.get("items") or []:
                if str(item.get("id")) == image_id and item.get("username"):
                    return item["username"]
        return None

    async def _run_failed(self, result):
        result.status, result.begun = "Working", True
        rows = self.history.failed()
        result.found = len(rows)
        async with asyncio.TaskGroup() as group:
            for item, folder, quality, sort, metadata, tag in rows:
                group.create_task(self._save(json.loads(item), folder, result, tag, quality, bool(sort), bool(metadata)))
        self._finish(result, None)

    async def _run_tag(self, result, root):
        tag = result.name
        result.status, result.begun = "Working", True
        folder = os.path.join(root, clean_name(tag))
        try:
            models = await self._find_models(tag.replace("_", " "))
        except ApiError as e:
            return self._finish(result, str(e))
        if not models:
            return self._finish(result, "No models use this tag")
        self.log("info", f"{tag}: {len(models)} models found, going through their files")
        errors = []
        queue = iter(models)

        async def worker():
            for model_id in queue:
                if self._full(result):
                    return
                inside = os.path.join(folder, f"model_{model_id}")
                if self.order != "Newest":
                    error = await self._run_liked(model_id, models[model_id], inside, result, tag)
                else:
                    url = f"{IMAGES_API}?modelId={model_id}{self._filters}{self._type_param}&withMeta=true&limit=100"
                    error = await self._run_pages(url, inside, result, tag)
                if error:
                    errors.append(error)

        async with asyncio.TaskGroup() as group:
            for _ in range(PARALLEL_SEARCHES):
                group.create_task(worker())
        self._write_summary(tag, folder)
        result.complete = not errors and not self._full(result)
        self._finish(result, f"{len(errors)} models could not be read ({errors[0]})" if errors else None)

    async def _find_models(self, tag):
        url = f"{MODELS_API}?tag={quote(tag)}&nsfw=true&limit=100"
        found, seen, pages = {}, set(), 0
        while url and url not in seen and pages < MAX_SEARCH_PAGES:
            seen.add(url)
            pages += 1
            data = await self._get_json(url)
            items = data.get("items") or []
            if pages == 1 and not any(
                    tag.lower() == str(t).lower() for m in items for t in m.get("tags") or []):
                return {}  # unknown tags return unrelated models
            for m in items:
                if isinstance(m.get("id"), int):
                    found[m["id"]] = self._version_ids(m)
            # Few models have videos, so look at more of them for a videos-only run
            enough = 1000 if self.cfg.kind == "video" else 100
            if self.cfg.limit and len(found) >= max(enough, self.cfg.limit):
                break  # plenty of models to fill a limited run
            self.log("debug", f"{tag}: {len(found)} models so far")
            url = (data.get("metadata") or {}).get("nextPage")
            if url:
                await asyncio.sleep(PAGE_DELAY)
        return found

    @staticmethod
    def _version_ids(model):
        return [v["id"] for v in model.get("modelVersions") or [] if isinstance(v.get("id"), int)]

    async def _versions(self, model_id):
        try:
            return self._version_ids(await self._get_json(f"{MODELS_API}/{model_id}"))
        except ApiError as e:
            self.log("debug", f"No list of versions for model {model_id}: {e}")
            return []  # its files can still be listed, newest first

    def _full(self, result):
        return self.cfg.limit and result.taken >= self.cfg.limit

    async def _run_liked(self, model_id, versions, folder, result, tag=None):
        """A model's files, most liked first. Civitai only sorts the files of a single version,
        so this reads all versions side by side and each time takes the best file any of them has left."""
        owned = {} if self.cfg.redownload else await asyncio.to_thread(files_in, folder)
        known, errors, asking = set(), [], asyncio.Semaphore(2)  # Civitai refuses many questions at once
        lists = [{"url": f"{IMAGES_API}?modelVersionId={v}{self._filters}{self._type_param}&withMeta=true&limit=100",
                  "items": deque(), "seen": set(), "empty": 0} for v in versions]

        async def more(one):
            while one["url"] and one["url"] not in one["seen"] and not one["items"] and one["empty"] < MAX_EMPTY_PAGES:
                one["seen"].add(one["url"])
                try:
                    async with asking:
                        if self._full(result):
                            return
                        data = await self._get_json(one["url"])
                        await asyncio.sleep(PAGE_DELAY)
                except ApiError as e:
                    errors.append(str(e))
                    one["url"] = None
                    return
                items = data.get("items") or []
                one["empty"] = 0 if items else one["empty"] + 1
                new = [i for i in items if i.get("id") not in known]  # a file can belong to several versions
                known.update(i.get("id") for i in new)
                self._read(new, result)
                one["items"].extend(new)
                one["url"] = (data.get("metadata") or {}).get("nextPage")

        if not tag and versions:
            self.log("info", f"{result.name}: looking for the most liked files in {len(versions)} version{'s' if len(versions) != 1 else ''}"
                             + (". This can take a minute" if len(versions) > 15 else ""))
        async with asyncio.TaskGroup() as group:
            for one in lists:
                group.create_task(more(one))
        while not self._full(result):
            async with asyncio.TaskGroup() as group:
                for _ in range(100):
                    left = [one for one in lists if one["items"]]
                    if not left or self._full(result):
                        break
                    best = max(left, key=lambda one: reactions(one["items"][0]))
                    item = best["items"].popleft()
                    if self._wanted(item, result, tag, owned):
                        result.taken += 1
                        group.create_task(self._save(item, folder, result, tag))
                    if not best["items"]:
                        await more(best)
            if not left:
                break
        if not self._full(result):  # some files don't belong to a version that still exists
            url = f"{IMAGES_API}?modelId={model_id}{self._filters}{self._type_param}&withMeta=true&limit=100"
            error = await self._run_pages(url, folder, result, tag, known, "Newest")
            if error:
                errors.append(error)
        return errors[0] if errors else None

    def _read(self, items, result):
        """Counts and remembers what a page from Civitai says."""
        result.found += len(items)
        result.newest = max([result.newest] + [str(i.get("createdAt") or "") for i in items])
        self.history.save_post_dates({i["id"]: posted(i).timestamp() for i in items if i.get("id") and posted(i)})
        self.history.save_likes(items)
        self.history.save_about(items)

    async def _count_ahead(self, url, result, order):
        """Reads the whole list without waiting for the downloads, to know how many files there are."""
        url, count, seen = re.sub(r"&with(Meta|Tags)=true", "", url).replace("limit=100", "limit=200"), 0, set()
        try:
            while url and url not in seen:
                seen.add(url)
                data = await self._get_json(url)
                items, cutoff = data.get("items") or [], self._cutoff(result, order)
                count += len(items)
                if not items or cutoff and all((posted(item) or cutoff) < cutoff for item in items):
                    break
                url = (data.get("metadata") or {}).get("nextPage")
                await asyncio.sleep(PAGE_DELAY)
            result.total = count
        except ApiError as e:
            logging.info("Couldn't count the files of %s: %s", result.name, e)

    async def _run_pages(self, url, folder, result, tag=None, known=(), order=None):
        """Walks all result pages, leaving out the files in known. Returns an error text or None."""
        counting = None
        if self.cfg.count_ahead and not tag and not known and not self.cfg.limit:
            counting = asyncio.create_task(self._count_ahead(url, result, order or self.order))
        try:
            return await self._walk(url, folder, result, tag, known, order)
        finally:
            if counting:
                counting.cancel()

    async def _walk(self, url, folder, result, tag, known, order):
        seen, empty, page, order = set(), 0, 0, order or self.order
        owned = {} if self.cfg.redownload else await asyncio.to_thread(files_in, folder)
        while url and url not in seen and not self._full(result):
            seen.add(url)
            page += 1
            try:
                data = await self._get_json(url)
            except ApiError as e:
                return str(e) if page == 1 else f"Stopped at page {page}: {e}"
            items = data.get("items") or []
            empty = 0 if items else empty + 1
            if empty >= MAX_EMPTY_PAGES:
                break
            new = [i for i in items if i.get("id") not in known]
            self._read(new, result)
            if items and not tag:
                self.log("info", f"{result.name}: page {page}, {len(items)} files")
            async with asyncio.TaskGroup() as group:
                for item in new:
                    if self._full(result):
                        break
                    if self._wanted(item, result, tag, owned):
                        result.taken += 1
                        group.create_task(self._save(item, folder, result, tag))
            url = (data.get("metadata") or {}).get("nextPage")
            cutoff = self._cutoff(result, order)
            if items and cutoff and all((posted(item) or cutoff) < cutoff for item in items):
                break  # everything after this is older still
            if items and self.cfg.min_likes and order == "Most Reactions" and all(reactions(item) < self.cfg.min_likes for item in items):
                break  # everything after this has fewer reactions still
            if url and not self._full(result):
                await asyncio.sleep(PAGE_DELAY)
        return None

    def _cutoff(self, result, order):
        """Nothing posted before this time is wanted, so reading can stop there."""
        if order != "Newest":
            return None
        limits = [self._oldest] if self._oldest else []
        if self.cfg.checks is not None:
            check = self.cfg.checks.get(result.name) or {}
            start = posted({"createdAt": check.get("from")})
            last = [posted({"createdAt": check.get(kind)}) for kind in KINDS[self.cfg.kind][0]]
            if start:
                limits.append(start)
            if all(last):  # a type that was never checked can have older files
                limits.append(min(last) - OVERLAP)
        return max(limits, default=None)

    def _too_old(self, item, result):
        """Why a file is older than asked for, or None."""
        when = posted(item)
        if when is None:
            return None
        if self._oldest and when < self._oldest:
            return "Posted before the chosen period"
        if self.cfg.checks is not None:
            check = self.cfg.checks.get(result.name) or {}
            start, last = (posted({"createdAt": check.get(k)}) for k in ("from", item.get("type", "image")))
            if start and when <= start or last and when <= last - OVERLAP:
                return "Posted before the last check"
        return None

    def _skip(self, result, reason):
        result.skipped += 1
        self.stats.reasons[reason] += 1
        return False

    def _wanted(self, item, result, tag, owned):
        image_id, url = item.get("id"), item.get("url")
        if not image_id or not url:
            return self._skip(result, "No download link from Civitai")
        if item.get("type", "image") not in KINDS[self.cfg.kind][0]:
            return self._skip(result, f"Not wanted ({item['type']})")
        old = self._too_old(item, result)
        if old:
            return self._skip(result, old)
        if self.cfg.ratings and rating_level(item) not in self.cfg.ratings:
            return self._skip(result, "Another content rating")
        if self.cfg.hidden:
            tags = {name.lower() for name in tag_names(item)}
            hidden = next((t for t in self.cfg.hidden if t in tags), None)
            if hidden:
                return self._skip(result, f"Excluded tag: {hidden}")
        if self.cfg.base_models and item.get("baseModel") not in self.cfg.base_models:
            return self._skip(result, "Other base model")
        if self.cfg.min_likes and (likes_of(item) or (0,))[0] < self.cfg.min_likes:
            return self._skip(result, f"Fewer than {self.cfg.min_likes:,} likes")
        if not self.cfg.redownload and str(image_id) in self._deleted:
            return self._skip(result, "Deleted by you")
        key = f"{image_id}_{self.cfg.quality}"
        if key in self._claimed:
            return self._skip(result, "Already handled in this run")
        if not self.cfg.redownload and self.history.has(key):
            if tag:
                self.history.add_tag(key, tag)
            return self._skip(result, "Already downloaded before")
        if tag and self.cfg.prompt_check:
            prompt = str(extract_meta(item).get("prompt") or "").lower()
            if not all(word in prompt for word in tag.lower().split("_") if word):
                return self._skip(result, "Tag not in the image's prompt")
        path = owned.get(str(image_id))
        # Another quality in the history means the file on disk isn't the one asked for
        if path and not any(self.history.has(f"{image_id}_{q}") for q in ("HD", "SD")) and self._adopt(key, path, item):
            if tag:
                self.history.add_tag(key, tag)
            return self._skip(result, "Already in the folder")
        self._claimed.add(key)
        return True

    def _adopt(self, key, path, item):
        try:
            if os.path.getsize(path) == 0:
                return False
            self.history.adopt(key, str(item["id"]), self.cfg.quality, path, item, self._full_meta(item))
            return True
        except OSError:
            return False

    @staticmethod
    def _full_meta(item):
        """The prompt and settings, with the models and tags from Civitai."""
        versions, tags = item.get("modelVersionIds"), ", ".join(tag_names(item))
        return {**extract_meta(item), **({"modelVersionIds": versions} if versions else {}),
                **({"Civitai tags": tags} if tags else {})}

    def _finish(self, result, error):
        result.ended = True
        if error:
            result.status = error
        elif result.gone:
            result.status = "Civitai has no user with this name (deleted, renamed or misspelled)"
        elif result.found == 0:
            hint = "(check the spelling, or allow more in the filters)" if self.cfg.period or self.cfg.base_models or self.cfg.ratings else "(check the spelling or number)"
            result.status = f"No {KINDS[self.cfg.kind][1]} found {hint}"
        elif result.failed:
            result.status = "Done, some files failed"
        else:
            result.status = "Done"
        level = "good" if result.status == "Done" else "warn"
        self.log(level, f"{result.name}: {result.status}. {result.downloaded} downloaded, "
                        f"{result.skipped} skipped, {result.failed} failed.")

    # -- files
    def _folder_for(self, folder, meta, sort):
        """Sorts straight away instead of moving files at the end, so a
        stopped run is sorted too. Same folder names as the original."""
        if not sort:
            return folder
        if is_blank(meta):
            return os.path.join(folder, "no_metadata")
        model = str(meta.get("Model") or "").strip()
        if not model or model == "unknown":
            return os.path.join(folder, "invalid_metadata")
        return os.path.join(folder, clean_name(model, 60))

    async def _save(self, item, base, result, tag, quality=None, sort=None, metadata=None):
        quality = quality or self.cfg.quality
        sort = self.cfg.sort if sort is None else sort
        metadata = self.cfg.metadata if metadata is None else metadata
        image_id = str(item["id"])
        key = f"{image_id}_{quality}"
        meta = extract_meta(item)
        folder = self._folder_for(base, meta, sort)
        try:
            path = await self._with_retries(lambda: self._fetch(item, folder, quality), image_id)
            if metadata:
                self._write_meta(item, meta, folder)
            self.history.add(key, image_id, quality, path,
                             item["url"], str(meta.get("Model") or "").strip() or None, tag)
            with self.history.db:
                self.history.add_info(key, item.get("username"), self._full_meta(item))
                if MODES["username"][1] in Path(folder).parts:
                    self.history.look_up_later(key, item)
            self.history.forget_failed(key)
            result.downloaded += 1
            if self.saved:
                self.saved(path, item, quality)
        except (ApiError, OSError, sqlite3.Error) as e:
            if isinstance(e, OSError) and e.errno == errno.ENOSPC:
                raise FatalError("The disk is full. Free up some space, then press Start again.")
            result.failed += 1
            for t in self.transfers:
                if t.state == "retry" and t.name.split(".")[0] == image_id:
                    t.state = "failed"
            reason = str(e) if isinstance(e, ApiError) else f"Couldn't save ({e})"
            self.stats.reasons[reason if isinstance(e, ApiError) else "Couldn't save the file"] += 1
            self.log("warn", f"File {image_id} failed: {reason}")
            try:
                if reason in ("HTTP 404", "HTTP 410"):  # no longer on Civitai, so trying again is no use
                    self.history.forget_failed(key)
                else:
                    self.history.add_failed(key, item, base, quality, sort, metadata, tag, reason)
            except sqlite3.Error:
                pass

    async def _fetch(self, item, folder, quality):
        async with self.slots:
            slot = min(self._free)
            self._free.remove(slot)
            transfer = self.transfers[slot] = Transfer(str(item["id"]), "active", started=time.monotonic())
            try:
                path = await self._transfer(item, folder, transfer, quality)
                transfer.state = "done"
                return path
            except (httpx.TransportError, _Retry):
                transfer.state = "retry"
                raise
            except asyncio.CancelledError:
                transfer.state = "stopped"
                raise
            except BaseException:
                transfer.state = "failed"
                raise
            finally:
                transfer.seconds = time.monotonic() - transfer.started
                self._free.append(slot)

    async def _transfer(self, item, folder, transfer, quality):
        async with self.client.stream("GET", media_url(item, quality)) as response:
            self._check_status(response)
            content_type = response.headers.get("content-type", "").split(";")[0].strip().lower()
            if content_type.startswith("text/") or content_type == "application/json":
                raise ApiError("Civitai sent a web page instead of the file")
            ext = CONTENT_TYPES.get(content_type)
            path = part = out = None
            expected = int(response.headers.get("content-length") or 0)
            transfer.total = expected
            try:
                async for chunk in response.aiter_bytes(65536):
                    if out is None:
                        ext = ext or detect_extension(chunk) or (".png" if quality == "HD" else ".jpeg")
                        path = os.path.join(folder, clean_name(str(item["id"])) + ext)
                        if len(path) > MAX_PATH:
                            raise ApiError("Folder path is too long, pick a shorter download folder")
                        os.makedirs(folder, exist_ok=True)
                        transfer.name = os.path.basename(path)
                        part = path + ".part"
                        out = open(part, "wb")
                    out.write(chunk)
                    self.stats.bytes += len(chunk)
                    transfer.done = response.num_bytes_downloaded
                if out is None:
                    raise _Retry("Empty file")
                if expected and response.num_bytes_downloaded < expected:
                    raise _Retry("Incomplete download")
                out.close()
                os.replace(part, path)
                return path
            finally:
                if out:
                    out.close()
                    if os.path.exists(part):
                        os.remove(part)

    @staticmethod
    def _write_meta(item, meta, folder):
        image_id = str(item["id"])
        if is_blank(meta):
            name = f"{image_id}_no_meta.txt"
            text = ("No metadata available.\n"
                    f"URL: https://civitai.com/images/{image_id}?username={item.get('username') or 'unknown_user'}")
        else:
            name = f"{image_id}_meta.txt"
            text = "\n".join(f"{k}: {'' if v is None else v}" for k, v in meta.items())
        tags = ", ".join(tag_names(item))
        if tags:
            text += f"\nCivitai tags: {tags}"
        with open(os.path.join(folder, name), "w", encoding="utf-8", errors="replace") as f:
            f.write(text)

    def _write_summary(self, tag, folder):
        rows = self.history.tag_rows(tag)
        if not rows:
            return
        path = os.path.join(folder, f"summary_{clean_name(tag)}_{datetime.now():%Y%m%d}.csv")
        try:
            os.makedirs(folder, exist_ok=True)
            with open(path, "w", newline="", encoding="utf-8-sig") as f:
                w = csv.writer(f)
                w.writerow(["Current Tag", "Previously Downloaded Tag", "Checkpoint Name", "Relative Image Path", "Download URL"])
                for img, url, checkpoint, other in rows:
                    try:
                        img = os.path.relpath(img, folder)
                    except ValueError:
                        pass  # other drive
                    w.writerow([tag, other or "", checkpoint or "Unknown", img, url or "N/A"])
        except OSError as e:
            self.log("warn", f"Couldn't write the summary file: {e}")
