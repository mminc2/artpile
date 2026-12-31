"""A file's picture, prompt, settings and resources: in the panel beside the lists, and in a large window."""
import logging
import os
import sqlite3
import threading
import time
import tkinter as tk
import tkinter.font as tkfont
import webbrowser
from collections import OrderedDict

import customtkinter as ctk
from PIL import Image, ImageDraw, ImageTk

import facts
from engine import IMAGES_API, History, likes_of, posted, rating_level
from gallery import RED, size_text
from lookup import GUESS, Finder
from notify import work_area
from player import EMPTY, PLAYING, STOPPED, Player
from theme import ON_ACCENT, ACCENT, PILL, TRACK, Flow, Popup, Plain, CHECK, FONT, MUTED, PANEL, STRONG, TEXT, Spinner, Turning, Tooltip, button, cut, heart_mark, heart_window


RATED = {1: "PG", 2: "PG-13", 4: "R", 8: "X", 16: "XXX"}


def player_icon(name):
    """Draws the picture for a player button."""
    s = 80  # drawn large, shown at 16
    image = Image.new("RGBA", (s, s))
    d = ImageDraw.Draw(image)
    color = "#dfe5e9" if ctk.get_appearance_mode() == "Dark" else "#36424c"
    if name == "Play":
        d.polygon((18, 8, 18, 72, 72, 40), fill=color)
    elif name == "Pause":
        d.rectangle((16, 10, 32, 70), fill=color)
        d.rectangle((48, 10, 64, 70), fill=color)
    else:
        d.polygon((4, 28, 18, 28, 38, 10, 38, 70, 18, 52, 4, 52), fill=color)
        if name == "Unmute":
            d.arc((26, 24, 58, 56), -50, 50, fill=color, width=7)
            d.arc((14, 10, 76, 70), -50, 50, fill=color, width=7)
        else:
            d.line((50, 28, 74, 52), fill=color, width=8)
            d.line((74, 28, 50, 52), fill=color, width=8)
    return ctk.CTkImage(image, size=(16, 16))


class FileView:
    """What a view of one file does: its picture or video, heart, texts and resources. The controls are made by Details and Panel."""

    ROOM = 295, 380              # for the name of a resource, with and without a button beside it

    def _start(self, app, on_open, save, keep, favourites, delete):
        self.app, self.on_open, self.save, self.keep = app, on_open, save, keep
        self.favourites, self.delete = favourites, delete
        favourites.watchers.append(self._show_heart)
        self.gallery = self.file = None  # the list the file was opened from
        self.pictures = OrderedDict()  # path -> picture, so going back and forth is instant
        self.loading = set()
        self.step, self.moving, self.stepped, self.jobs = 1, False, False, []
        self.finder = Finder(lambda: self.gallery.loader.connection(), lambda: Details.closing)
        self.meta, self.refresh_job = {}, None
        self.image = self.photo = self.job = None
        self.message, self.turning = "", None
        self.marks = {}              # drawn hearts
        self.inside = self.on_heart = False  # where the mouse is
        self.heart_at = None         # where the heart is or would be: x, y and size
        self.video = self.video_job = None  # the player, while a video is open in it

    def _make_picture(self, parent, back):
        """The canvas for the picture, and what lies on it."""
        self.picture = tk.Canvas(parent, highlightthickness=0, borderwidth=0, width=100, height=100, bg=back)
        self.picture.bind("<Configure>", lambda _e: self._draw_later())
        self.screen = tk.Frame(self.picture, bg="black")
        self.spot = tk.Label(self.picture, borderwidth=0, highlightthickness=0, bg="black")  # the heart on a playing video
        for widget in (self.picture, self.screen, self.spot):
            widget.bind("<Button-1>", self._click)
            for event in ("<Enter>", "<Motion>", "<Leave>"):
                widget.bind(event, self._hover)
        self.screen.bind("<Configure>", lambda _e: self.video and self.video.redraw())

    margin = 0                       # beside the buttons for a video

    def _make_controls(self, parent):
        """The buttons for a video."""
        self.icons = {name: player_icon(name) for name in ("Play", "Pause", "Mute", "Unmute")}
        self.controls = Plain(parent)
        self.play_button = button(self.controls, "Play", self.play_or_pause, width=92, image=self.icons["Play"])
        self.play_button.pack(side="left")
        self.mute_button = button(self.controls, "", self.mute_or_unmute, width=92)
        self.mute_button.pack(side="left", padx=8)
        self.auto = ctk.CTkCheckBox(self.controls, text="Autoplay", command=self._auto_changed, **CHECK, font=ctk.CTkFont(FONT, 13))
        self.auto.pack(side="left", padx=(8, 0))
        Tooltip([self.auto], "Starts each video by itself when you open it.")
        self._show_choices()

    def _show_choices(self):
        """Mute and Autoplay, which can have been changed in the other view."""
        self._show_mute()
        if bool(self.auto.get()) != Details.autoplay:
            self.auto.select() if Details.autoplay else self.auto.deselect()

    def _tell(self, what, *how):
        """From a background thread: calls a method in the thread of the window."""
        self.app.messages.put(("view", (self, what, how)))

    def _longest(self):
        """How large pictures are loaded."""
        _left, _top, *screen = work_area(int(self.app.wm_frame(), 16))
        return max(screen)

    def _end(self):
        if self._show_heart in self.favourites.watchers:
            self.favourites.watchers.remove(self._show_heart)
        self._stop_video()

    def go(self, step):
        """To the next or previous file of the list."""
        if self.file is None:
            return
        other, _place, _total = self.gallery.neighbour(self.file, step)
        if other:
            self.step, self.moving = step, True
            self.on_open(other, self.gallery)
            self.moving = False

    def _delete(self):
        if self.file is not None:
            self.delete([self.file], self.gallery)

    def _show_heart(self):
        if self.winfo_exists() and self.file is not None:
            self._draw_heart()

    def _box(self):
        """Where the picture is on its canvas: left, top, right and bottom."""
        width, height = self.picture.winfo_width(), self.picture.winfo_height()
        if not self.image:
            return 0, 0, width, height
        fit = min(width / self.image.width, height / self.image.height)
        wide, high = round(self.image.width * fit), round(self.image.height * fit)
        left, top = (width - wide) // 2, (height - high) // 2
        return left, top, left + wide, top + high

    def _draw_heart(self):
        """The heart in the corner of the picture: always on a favorite, otherwise under the mouse."""
        self.picture.delete("heart")
        _left, top, right, _bottom = self._box()
        r = int(14 * ctk.ScalingTracker.get_window_scaling(self))
        self.heart_at = x, y, r = right - r * 2, top + r * 2, r
        on = self.file is not None and self.favourites.has(self.file)
        if not on and not self.inside:
            self.spot.place_forget()
            return
        look = (r, RED if on or self.on_heart else "#1c2227", "#1c2227" if on else "#ffffff")
        if look not in self.marks:
            self.marks[look] = ImageTk.PhotoImage(heart_mark(*look))
        if self.screen.winfo_manager():
            if not self.spot.winfo_manager():
                heart_window(self.spot, r)
            self.spot.configure(image=self.marks[look])
            self.spot.place(x=x - r - 2, y=y - r - 2)
            self.spot.lift()
        else:
            self.spot.place_forget()
            self.picture.create_image(x, y, image=self.marks[look], tags="heart")

    def _hover(self, event):
        if self.file is None or self.heart_at is None:
            return
        x, y = event.x_root - self.picture.winfo_rootx(), event.y_root - self.picture.winfo_rooty()
        left, top, right, bottom = self._box()
        inside = left <= x < right and top <= y < bottom
        heart_x, heart_y, r = self.heart_at
        on_heart = inside and abs(x - heart_x) <= r + 4 and abs(y - heart_y) <= r + 4
        if (inside, on_heart) != (self.inside, self.on_heart):
            self.inside, self.on_heart = inside, on_heart
            self.picture.configure(cursor="hand2" if on_heart or self.file.is_video else "")
            self._draw_heart()

    def _click(self, event):
        self._hover(event)
        if self.on_heart:
            self.favourites.toggle(self.file)
        else:
            self.play_or_pause()

    def show_place(self):
        """Where the file is in the list, which can have changed."""
        _other, place, total = self.gallery.neighbour(self.file, 1)
        self.place.configure(text=f"{place:,} of {total:,}" if place else "")
        self.before_button.configure(state="normal" if place > 1 else "disabled")
        self.after_button.configure(state="normal" if 0 < place < total else "disabled")

    def _show_facts(self):
        file = self.file
        size = f", {file.width} × {file.height}" if file.width else ""
        lines = [size_text(file.size) + size] + ([f"By {self.creator}"] if self.creator else [])
        if file.likes:
            lines[0] += f", {file.likes[0]:,} like{'s' if file.likes[0] != 1 else ''}, {file.likes[1]:,} heart{'s' if file.likes[1] != 1 else ''}"
        self.facts.configure(text="\n".join(lines))

    def show(self, file, creator, meta, gallery):
        self._stop_video()
        self.file, self.creator, self.gallery, self.stepped = file, creator, gallery, self.moving
        self.meta = meta
        self._show_choices()
        self._show_refresh("Refresh", False)
        if file.is_video:
            self.controls.grid(row=1, column=0, sticky="w", padx=self.margin, pady=(10, 0))
        else:
            self.controls.grid_remove()
        self.picture.configure(cursor="hand2" if file.is_video or self.on_heart else "")
        self.show_place()
        self._show_heart()
        self.name.configure(text=os.path.basename(file.path))
        self._show_facts()
        self.image, self.message = self.pictures.get(file.path), "Loading"
        ratio = self.image.width / self.image.height if self.image else file.width / file.height if file.height else None
        if ratio or not self.moving:
            self._fit_window(ratio, self.moving)
        self._draw_later()
        # With an arrow key held down only the file it stops at is filled in
        for job in self.jobs:
            self.after_cancel(job)
        self.jobs = []
        if file.likes is None:
            self.jobs.append(self.after(400, self._ask_likes, file))
        if self.moving:
            self.jobs += [self.after(90, self._load, file), self.after(120, self._show_texts, meta),
                          self.after(400, self._start_look_up, file, meta)]
            if file.is_video and Details.autoplay:
                self.jobs.append(self.after(300, self._play_by_itself))
            return
        self._show_texts(meta)
        self._load(file)
        self._start_look_up(file, meta)
        self.appear(wait=False)
        if file.is_video and Details.autoplay:
            self.jobs.append(self.after(150, self._play_by_itself))

    def _show_texts(self, meta):
        text = lambda key: str(meta.get(key) or "").strip()
        settings = [f"{k}: {v}" for k, v in meta.items()
                    if k not in Details.HIDDEN and not isinstance(v, (dict, list)) and str(v).strip() and len(str(v)) < 300]
        loras = [f"{r.get('name')} ({r.get('weight')})" if r.get("weight") else str(r.get("name"))
                 for r in meta.get("resources") or [] if isinstance(r, dict) and r.get("type") == "lora" and r.get("name")] \
            if isinstance(meta.get("resources"), list) else []
        if loras:
            settings.append("LoRAs: " + ", ".join(loras))
        self.texts = {"Prompt": text("prompt"), "Negative prompt": text("negativePrompt"), "Settings": "\n".join(settings), "Tags": text("Civitai tags")}
        # The layout other image tools read when it is pasted
        negative = f"\nNegative prompt: {self.texts['Negative prompt']}" if self.texts["Negative prompt"] else ""
        self.texts["All"] = (self.texts["Prompt"] + negative + ("\n" + ", ".join(settings) if settings else "")).strip()
        empty = {"Prompt": "The creator didn't share a prompt for this file.", "Negative prompt": "None", "Settings": "None",
                 "Tags": "Looking up on Civitai"}
        for title in self.copies:
            self._fill(title, empty.get(title))
        if "Civitai Downloader resources" in meta:
            self._show_saved()
        else:
            self._clear_links()
            self.waiting.grid(row=0, column=0, padx=4, pady=2, sticky="w")
            self.spinner.start()

    def _fill(self, title, empty):
        """Shows one of the texts, or what to say when it is empty."""
        if title in self.boxes:
            box = self.boxes[title]
            box.configure(state="normal", text_color=TEXT if self.texts[title] else MUTED)
            box.delete("1.0", "end")
            box.insert("1.0", self.texts[title] or empty)
            box.configure(state="disabled")
        self.copies[title].configure(state="normal" if self.texts[title] else "disabled",
                                     text="Copy everything" if title == "All" else "Copy")

    def _load(self, file):
        """Gets a picture ready in the background."""
        if file.path in self.pictures:
            return self._load_next()
        if file.path in self.loading:
            return None
        self.loading.add(file.path)
        loader, longest = self.gallery.loader, self._longest()

        def work():
            try:
                image = loader.picture(file, longest)
            except Exception as e:
                logging.info("No large preview for %s: %s", file.path, e)
                image = None
            self._tell("set_picture", file, image)
        threading.Thread(target=work, daemon=True).start()

    def _load_next(self):
        other, _place, _total = self.gallery.neighbour(self.file, self.step)
        if other and other.path not in self.pictures:
            self._load(other)

    def _ask_likes(self, file):
        image_id = file.key.split("_")[0]

        def work():
            found = {}
            try:
                facts.likes(self.gallery.loader.connection, self.favourites.db_path, [image_id], lambda part, _n: found.update(part),
                            lambda: not Details.closing)
            except Exception as e:
                logging.info("No likes for %s: %s", image_id, e)
            if image_id in found:
                self._tell("set_likes", file, found[image_id])
        if image_id.isdigit():
            threading.Thread(target=work, daemon=True).start()

    def set_likes(self, file, likes):
        file.likes = likes
        if self.file is file:
            self._show_facts()

    def _start_look_up(self, file, meta, again=False):
        if "Civitai Downloader resources" in meta and not again:
            return

        def work():
            try:
                found, problem, tags = self.finder.look_up(
                    file, meta, lambda: self.file is not None and self.file.path == file.path,
                    lambda tags: self._tell("set_resources", file, None, False, tags))
            except RuntimeError:
                if Details.closing:
                    return
                raise
            if found is None or Details.closing:
                return  # another file was opened meanwhile
            saved = meta.get("Civitai Downloader resources") or []
            if again and any(r[3] for r in saved) and not any(r[3] for r in found):
                found = saved  # the search can miss a model that it found before
            if not again and tags is not None and "Civitai tags" in meta:
                tags = None  # keeps the ones from the download
            if not problem and (tags is not None or not again and (found or "Civitai tags" in meta)):
                try:
                    self.keep(file, None if tags is None else ", ".join(tags), found)
                except (OSError, sqlite3.Error) as e:
                    logging.warning("Couldn't save the resources of %s: %s", file.path, e)
            self._tell("set_resources", file, found, problem, tags)
        threading.Thread(target=work, daemon=True).start()

    def refresh(self):
        """Asks Civitai again, although the answer was saved."""
        self.finder.known.clear()
        self._show_refresh("Looking up", False)
        self._start_look_up(self.file, self.meta, True)

    def _show_refresh(self, text, ready):
        if self.refresh_job:
            self.after_cancel(self.refresh_job)
            self.refresh_job = None
        self.refresh_button.configure(text=text, state="normal" if ready else "disabled")

    def _show_saved(self):
        self._fill("Tags", "None" if "Civitai tags" in self.meta else "Civitai no longer lists this file.")
        self._show_found(self.meta["Civitai Downloader resources"], False)
        self._show_refresh("Refresh", True)

    # -- resources
    def _clear_links(self):
        self.spinner.stop()
        self.waiting.grid_forget()
        for child in self.links.winfo_children():
            if child is not self.waiting:
                child.destroy()

    def _message(self, text):
        self._clear_links()
        ctk.CTkLabel(self.links, text=text, font=ctk.CTkFont(FONT, 13), text_color=MUTED, height=20).grid(
            padx=4, pady=2, sticky="w")

    def set_resources(self, file, found, problem, tags):
        if not self.file or file.path != self.file.path:
            return
        saved = "Civitai Downloader resources" in self.meta
        if saved and (problem or tags is None):  # after Refresh: what is on screen stays
            self._show_refresh("Couldn't reach Civitai" if problem else "Not on Civitai", False)
            self.refresh_job = self.after(3000, self._show_refresh, "Refresh", True)
            return
        if tags is not None and (saved or "Civitai tags" not in self.meta):
            self.texts["Tags"] = ", ".join(tags)
        if found is None and tags is None:
            return
        self._fill("Tags", "None" if tags is not None or "Civitai tags" in self.meta else "Couldn't reach Civitai. Open the file again to retry."
                   if problem else "Civitai no longer lists this file.")
        if found is None:
            return  # still looking
        self._show_found(found, problem)
        if not problem:
            self.meta = {**self.meta, "Civitai Downloader resources": found}
            if tags is not None:
                self.meta["Civitai tags"] = self.texts["Tags"]
        self._show_refresh("Refresh", True)

    def _show_found(self, found, problem):
        if not found:
            return self._message("Couldn't reach Civitai. Open the file again to retry." if problem else
                                 "Civitai doesn't list any resources for this file.")
        self._clear_links()
        for i, (kind, title, weight, page) in enumerate(found):
            try:
                strength = f", strength {float(weight):g}" if weight is not None and kind != "Model" else ""
            except (TypeError, ValueError):
                strength = ""
            text = Plain(self.links)
            text.grid(row=i, column=0, columnspan=1 if page else 2, sticky="ew", pady=2)
            font = ctk.CTkFont(FONT, 13)
            short = cut(title, font, self.ROOM[not page])
            name = ctk.CTkLabel(text, text=short, font=font, text_color=TEXT, height=18)
            name.pack(anchor="w", padx=4)
            if short != title:
                Tooltip([name], title)
            about = kind.replace(GUESS, "") + strength + (", name may not be exact" if GUESS in kind else "") + ("" if page else ", named in the file's settings")
            ctk.CTkLabel(text, text=about, font=ctk.CTkFont(FONT, 12), text_color=MUTED, height=16, wraplength=self.ROOM[not page],
                         justify="left").pack(anchor="w", padx=4)
            if page:
                button(self.links, "Open page", lambda p=page: webbrowser.open(p), height=28).grid(
                    row=i, column=1, padx=(8, 4))

    # -- the picture
    def set_picture(self, file, image):
        self.loading.discard(file.path)
        if image:
            self.pictures[file.path] = image
            while len(self.pictures) > 6:
                self.pictures.popitem(last=False)
        if self.file and file.path == self.file.path:  # else: the next one, or another file was opened meanwhile
            self.image, self.message = image, "" if image else "No preview"
            self._show_facts()
            if image:
                self._fit_window(image.width / image.height, self.stepped)
            self._draw_later()
            self._load_next()

    def _draw_later(self):
        if self.job is None:
            self.job = self.after(20, self._draw_picture)

    def _draw_picture(self):
        self.job = None
        c = self.picture
        width, height = c.winfo_width(), c.winfo_height()
        c.delete("all")
        self._place_video()
        if self.image and width > 1:
            fit = min(width / self.image.width, height / self.image.height)
            size = max(1, round(self.image.width * fit)), max(1, round(self.image.height * fit))
            self.photo = ImageTk.PhotoImage(self.image.resize(size, Image.Resampling.LANCZOS))
            c.create_image(width // 2, height // 2, image=self.photo)
        elif self.message:
            scale = ctk.ScalingTracker.get_window_scaling(self)
            said = c.create_text(width // 2, height // 2, text=self.message, fill=MUTED[ctk.get_appearance_mode() == "Dark"],
                                 font=tkfont.Font(family=FONT, size=-int(13 * scale)))
            if self.message == "Loading":
                self.turning = self.turning or Turning(c)
                self.turning.put(c.bbox(said)[2] + int(8 * scale), height // 2, int(15 * scale))
        self._draw_heart()

    # -- the video player
    def _open_file(self):
        if self.video and self.video.state() == PLAYING:
            self.play_or_pause()
        self.gallery.open_file(self.file)

    def _play_by_itself(self):
        if self.video is None:
            self.play_or_pause()

    def _auto_changed(self):
        Details.autoplay = bool(self.auto.get())
        self.save()
        if Details.autoplay:
            self._play_by_itself()

    def play_or_pause(self):
        if not self.file or not self.file.is_video:
            return
        if self.video is None:
            try:
                self.video = Player(self.file.path, self.screen.winfo_id(), Details.muted)
            except OSError as e:
                logging.warning("Could not play %s: %s", self.file.path, e)
                self._no_video()
                return
            self.started = time.time()
            self._show_play(True)
            self._watch_video()
        elif self.wanted:
            self.video.pause()
            self._show_play(False)
        else:
            self.video.play()
            self._show_play(True)

    def _watch_video(self):
        """Starts the video once it is loaded, and again when it ends."""
        state = self.video.state()
        if state == EMPTY:
            if time.time() - self.started > 10 or not os.path.exists(self.file.path):
                logging.warning("Windows can't play %s", self.file.path)
                self._stop_video()
                self._no_video()
                return
        elif state == STOPPED and self.wanted:
            self.video.mute(Details.muted)  # before the first sound
            self.video.play()
        elif state == PLAYING and not self.screen.winfo_manager():
            self.screen.place(x=0, y=0)
            self._place_video()
            self._draw_heart()
        self.video_job = self.after(60, self._watch_video)

    def _place_video(self):
        """Puts the video exactly over the still picture."""
        if not self.screen.winfo_manager():
            return
        left, top, right, bottom = self._box()
        self.screen.place(x=left, y=top, width=right - left, height=bottom - top)

    def _stop_video(self):
        if self.video_job is not None:
            self.after_cancel(self.video_job)
            self.video_job = None
        if self.video:
            self.video.close()
            self.video = None
        self.screen.place_forget()
        self._draw_heart()
        self._show_play(False)

    def _no_video(self):
        self.play_button.configure(text="Can't play")
        self.after(2500, lambda: self.winfo_exists() and not self.video and self._show_play(False))

    def _show_play(self, playing):
        self.wanted = playing
        name = "Pause" if playing else "Play"
        self.play_button.configure(text=name, image=self.icons[name])

    def mute_or_unmute(self):
        Details.muted = not Details.muted
        if self.video:
            self.video.mute(Details.muted)
        self._show_mute()
        self.save()

    def _show_mute(self):
        name = "Unmute" if Details.muted else "Mute"
        self.mute_button.configure(text=name, image=self.icons[name])

    def copy(self, title):
        self.clipboard_clear()
        self.clipboard_append(self.texts[title])
        done = self.copies[title]
        old = "Copy everything" if title == "All" else "Copy"
        done.configure(text="Copied")
        self.after(1500, lambda: done.winfo_exists() and done.configure(text=old))


class Details(FileView, Popup):
    """Prompt and settings of one file, with copy buttons."""

    TEXT_WIDTH = 440
    LEAST = 440                  # for the picture and the buttons below it
    height = None                # chosen by the person, for as long as the program runs
    muted = False                # these two are kept in the settings
    autoplay = False
    closing = False              # the program is closing: look-ups stop
    HIDDEN = {"prompt", "negativePrompt", "comfy", "hashes", "resources", "civitaiResources", "additionalResources",
              "modelVersionIds", "Civitai tags", "Civitai Downloader resources",
              "Civitai Downloader look-up"}

    def __init__(self, app, on_open, save, keep, favourites, delete):
        """on_open(file, gallery) is called for the next or previous file, save() after a player choice,
        keep(file, tags, resources) in the background to remember what Civitai said.
        delete([file], gallery) moves it to the Recycle Bin."""
        super().__init__(app)
        self._start(app, on_open, save, keep, favourites, delete)
        self.title("File details")
        self.minsize(self.TEXT_WIDTH + self.LEAST, 640)
        self.bind("<Escape>", lambda _e: self.destroy())
        self.bind("<Left>", lambda _e: self.go(-1))
        self.bind("<Right>", lambda _e: self.go(1))
        self.bind("<Delete>", lambda _e: self._delete())
        for key in ("<f>", "<F>"):
            self.bind(key, lambda _e: self.file and self.favourites.toggle(self.file))
        self.bind("<space>", lambda _e: self.play_or_pause())
        scale = ctk.ScalingTracker.get_window_scaling(self)
        self.grid_columnconfigure(0, weight=1)
        self.grid_columnconfigure(1, minsize=int((self.TEXT_WIDTH + 40) * scale))
        self.grid_rowconfigure(0, weight=1)
        font = ctk.CTkFont(FONT, 13)
        left = Plain(self)
        left.grid(row=0, column=0, sticky="nsew", padx=(20, 0), pady=20)
        left.grid_columnconfigure(0, weight=1)
        left.grid_rowconfigure(0, weight=1)  # the picture gets all the height the rest leaves
        self._make_picture(left, PANEL[ctk.get_appearance_mode() == "Dark"])
        self.picture.grid(row=0, column=0, sticky="nsew")
        self._make_controls(left)
        self.line = line = Plain(left)
        line.grid(row=2, column=0, sticky="ew", pady=(10, 0))
        self.name = ctk.CTkLabel(line, text="", font=ctk.CTkFont(STRONG, 15), text_color=TEXT)
        self.name.pack(side="left")
        self.after_button = button(line, "›", lambda: self.go(1), width=32, height=28)
        self.after_button.pack(side="right")
        self.place = ctk.CTkLabel(line, text="", font=font, text_color=MUTED)
        self.place.pack(side="right", padx=8)
        self.before_button = button(line, "‹", lambda: self.go(-1), width=32, height=28)
        self.before_button.pack(side="right")
        self.after_button.lift()  # Tab goes from left to right
        Tooltip([self.before_button, self.after_button], "You can also use the left and right arrow keys.")
        self.facts = ctk.CTkLabel(left, text="", font=font, text_color=MUTED, justify="left")
        self.facts.grid(row=3, column=0, sticky="w")
        self.row = row = Plain(left)
        row.grid(row=4, column=0, sticky="w", pady=(12, 0))
        button(row, "Open file", self._open_file).pack(side="left")
        button(row, "Show in folder", lambda: self.gallery.show_in_folder(self.file)).pack(side="left", padx=8)
        button(row, "Open on Civitai", lambda: webbrowser.open(
            f"https://civitai.com/images/{self.file.key.split('_')[0]}")).pack(side="left")
        self.delete_button = button(row, "Delete", self._delete)
        self.delete_button.pack(side="left", padx=(8, 0))
        Tooltip([self.delete_button], "Moves this file to the Recycle Bin. You can also press the Delete key.")

        right = Plain(self)
        right.grid(row=0, column=1, sticky="nsew", padx=20, pady=20)
        right.grid_columnconfigure(0, weight=1)
        self.boxes, self.copies, self.texts = {}, {}, {}
        for i, (title, weight) in enumerate((("Prompt", 3), ("Negative prompt", 2), ("Settings", 2), ("Tags", 2))):
            head = Plain(right)
            head.grid(row=i * 2, column=0, sticky="ew", pady=(0 if i == 0 else 12, 6))
            ctk.CTkLabel(head, text=title, font=ctk.CTkFont(STRONG, 14), text_color=TEXT).pack(side="left")
            self.copies[title] = button(head, "Copy", lambda t=title: self.copy(t), height=26)
            self.copies[title].pack(side="right")
            box = ctk.CTkTextbox(right, font=font, fg_color=PANEL, corner_radius=8, text_color=TEXT, wrap="word", height=40)
            box.grid(row=i * 2 + 1, column=0, sticky="nsew")
            right.grid_rowconfigure(i * 2 + 1, weight=weight)
            self.boxes[title] = box
        self.copies["All"] = button(right, "Copy everything", lambda: self.copy("All"))
        self.copies["All"].grid(row=8, column=0, sticky="e", pady=(12, 0))
        head = Plain(right)
        head.grid(row=9, column=0, sticky="ew", pady=(12, 6))
        ctk.CTkLabel(head, text="Resources", font=ctk.CTkFont(STRONG, 14), text_color=TEXT).pack(side="left")
        self.refresh_button = button(head, "Refresh", self.refresh, height=26)
        self.refresh_button.pack(side="right")
        Tooltip([self.refresh_button], "Asks Civitai for the tags and resources again. They are saved after the first time.")
        self.links = ctk.CTkScrollableFrame(right, fg_color=PANEL, corner_radius=8, height=130)
        self.links.grid(row=10, column=0, sticky="ew")
        self.links.grid_columnconfigure(0, weight=1)
        self.waiting = Plain(self.links)
        ctk.CTkLabel(self.waiting, text="Looking up on Civitai", font=font, text_color=MUTED, height=20).pack(side="left")
        self.spinner = Spinner(self.waiting)

    def _fit_window(self, ratio, widen_only=False):
        """Makes the window as wide as the picture needs to use the full height."""
        if self.state() == "zoomed":
            return
        scale = ctk.ScalingTracker.get_window_scaling(self)
        first = not self.winfo_viewable()
        window = self.app if first else self
        left, top, screen_w, screen_h = work_area(int(window.wm_frame(), 16))
        frame_w, frame_h = int(16 * scale), int(40 * scale)  # borders and title bar
        height = int(Details.height or screen_h * .92 - frame_h) if first else self.winfo_height()
        height = max(int(640 * scale), min(height, screen_h - frame_h))
        self.update_idletasks()
        below = sum(w.winfo_reqheight() for w in (self.line, self.facts, self.row)) + int(62 * scale)
        if self.file.is_video:
            below += self.controls.winfo_reqheight() + int(10 * scale)
        texts = int((self.TEXT_WIDTH + 60) * scale)
        width = texts + round((height - below) * (ratio or .7))
        width = max(int((self.TEXT_WIDTH + self.LEAST) * scale), min(width, screen_w - frame_w))
        if widen_only and width <= self.winfo_width():
            return  # stays still while going through files
        middle = left + screen_w // 2 if first else self.winfo_x() + self.winfo_width() // 2
        x = max(left, min(middle - width // 2, left + screen_w - width - frame_w))
        y = top + (screen_h - height - frame_h) // 2 if first else self.winfo_y()
        self.geometry(f"{round(width / scale)}x{round(height / scale)}+{x}+{y}")

    def destroy(self):
        self._end()
        if self.state() == "normal" and self.winfo_viewable():
            Details.height = self.winfo_height()
        super().destroy()


class Panel(FileView, Plain):
    """One file beside the lists: its picture, what is known about it, and what to do with it."""

    ROOM = 200, 290
    margin = (12, 4)
    FACTS = (("cfgScale", "CFG scale"), ("steps", "Steps"), ("sampler", "Sampler"), ("seed", "Seed"))

    def __init__(self, app, on_open, save, keep, favourites, delete, larger, open_creator, parent):
        """larger() opens the big window, open_creator(name) shows someone's files. The rest is as for Details."""
        super().__init__(parent, fg_color=PANEL)
        self._start(app, on_open, save, keep, favourites, delete)
        self.larger, self.open_creator, self.asked = larger, open_creator, set()
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(0, weight=1)
        self.grid_propagate(False)
        dark = ctk.get_appearance_mode() == "Dark"
        self.back, self.font = PANEL[dark], ctk.CTkFont(FONT, 14)
        self.hint = ctk.CTkLabel(self, text="Click a picture to see its prompt and settings here.", font=self.font, text_color=MUTED, wraplength=230)
        self.hint.grid(row=0, column=0)
        self.body = body = ctk.CTkScrollableFrame(self, fg_color=PANEL, corner_radius=0, scrollbar_button_color=PILL, scrollbar_button_hover_color=MUTED)
        body._scrollbar.configure(width=12)
        body.grid_columnconfigure(0, weight=1)
        self._make_picture(body, self.back)
        self.picture.grid(row=0, column=0, sticky="ew", padx=(10, 4), pady=(16, 0))
        self.picture.bind("<Double-Button-1>", lambda _e: self.on_heart or self.larger())
        self._make_controls(body)
        self.name = ctk.CTkLabel(body, text="", font=ctk.CTkFont(STRONG, 22), text_color=TEXT, anchor="w", justify="left", height=30)
        self.name.grid(row=2, column=0, sticky="w", padx=(10, 4), pady=(12, 4))
        self.name.bind("<Button-1>", lambda _e: self.creator and self.open_creator(self.creator))
        self.name_tip = Tooltip([self.name], "")
        self.pills = Plain(body, height=0)
        self.pills.grid(row=3, column=0, sticky="w", padx=(10, 4))
        self.base = ctk.CTkLabel(self.pills, text="", font=ctk.CTkFont(FONT, 13), height=22, corner_radius=11, fg_color=("#fdeeb8", "#3b3520"),
                                 text_color=("#7a5600", "#ffd97a"))
        self.rate = ctk.CTkLabel(self.pills, text="", font=ctk.CTkFont(FONT, 13), height=22, corner_radius=11, fg_color=TRACK, text_color=TEXT)
        Tooltip([self.base], "The base model this was made with.")
        Tooltip([self.rate], "The content rating on Civitai.")
        self.facts = Plain(body, height=0)
        self.facts.grid(row=4, column=0, sticky="ew", padx=(10, 4), pady=(10, 0))
        self.facts.grid_columnconfigure((0, 1), weight=1, uniform="facts")
        self.shown = []              # (title, value) labels
        self.boxes, self.copies, self.texts, self.heads = {}, {}, {}, {}
        for i, title in enumerate(("Prompt", "Negative prompt", "Tags")):
            head = self.heads[title] = Plain(body)
            head.grid(row=5 + i * 2, column=0, sticky="ew", padx=(10, 4), pady=(14, 2))
            ctk.CTkLabel(head, text=title, font=ctk.CTkFont(STRONG, 14), text_color=TEXT).pack(side="left")
            self.copies[title] = button(head, "Copy", lambda t=title: self.copy(t), height=26, fg_color="transparent")
            self.copies[title].pack(side="right")
            scale = ctk.ScalingTracker.get_window_scaling(self)
            box = tk.Text(body, height=1, width=10, wrap="word", bg=self.back, fg="#cdd2d8" if dark else TEXT[0], relief="flat", borderwidth=0,
                          highlightthickness=0, font=tkfont.Font(family=FONT, size=-round(14 * scale)), cursor="arrow",
                          state="disabled", selectbackground=ACCENT, selectforeground=ON_ACCENT, takefocus=0)
            box.grid(row=6 + i * 2, column=0, sticky="ew", padx=(10, 4))
            box.bind("<Configure>", lambda _e, b=box: self._tall(b))
            self.boxes[title] = box
        head = Plain(body)
        head.grid(row=11, column=0, sticky="ew", padx=(10, 4), pady=(14, 2))
        ctk.CTkLabel(head, text="Resources", font=ctk.CTkFont(STRONG, 14), text_color=TEXT).pack(side="left")
        self.refresh_button = button(head, "Refresh", self.refresh, height=26, fg_color="transparent")
        self.refresh_button.pack(side="right")
        Tooltip([self.refresh_button], "Asks Civitai for the tags and resources again. They are saved after the first time.")
        self.links = Plain(body)
        self.links.grid(row=12, column=0, sticky="ew", padx=(6, 4), pady=(0, 16))
        self.links.grid_columnconfigure(0, weight=1)
        self.waiting = Plain(self.links)
        ctk.CTkLabel(self.waiting, text="Looking up on Civitai", font=ctk.CTkFont(FONT, 13), text_color=MUTED, height=20).pack(side="left")
        self.spinner = Spinner(self.waiting)
        self.foot = foot = Flow(self, gap=8)
        copy_all = self.copies["All"] = button(foot, "Copy prompt", lambda: self.copy("All"), height=32, fg_color="transparent")
        Tooltip([copy_all], "Copies the prompt, negative prompt and settings together.")
        look = dict(height=32, fg_color="transparent")
        large = button(foot, "View large", self.larger, **look)
        Tooltip([large], "Opens the picture and everything about it in its own window. You can also double-click a picture.")
        drop = button(foot, "Delete", self._delete, **look)
        Tooltip([drop], "Moves this file to the Recycle Bin.")
        foot.show(copy_all, large, button(foot, "Show in folder", lambda: self.gallery.show_in_folder(self.file), **look),
                  button(foot, "Open on Civitai", lambda: webbrowser.open(f"https://civitai.com/images/{self.file.key.split('_')[0]}"), **look), drop)

    # -- what differs from the window
    def _longest(self):
        return int(900 * ctk.ScalingTracker.get_window_scaling(self))

    def show_place(self):
        pass

    def appear(self, **_how):
        if self.hint.winfo_manager():
            self.hint.grid_remove()
            self.body.grid(row=0, column=0, sticky="nsew", padx=(4, 0))
            self.foot.grid(row=1, column=0, sticky="ew", padx=(16, 8), pady=(10, 14))

    def show(self, file, creator, meta, gallery):
        self.body._parent_canvas.yview_moveto(0)
        self.about = None
        super().show(file, creator, meta, gallery)
        self.appear()
        self._ask_about(file)

    def clear(self):
        """Nothing is chosen any more."""
        self._stop_video()
        for job in self.jobs:
            self.after_cancel(job)
        self.jobs, self.file, self.image = [], None, None
        self.body.grid_remove()
        self.foot.grid_remove()
        self.hint.grid()

    def _fit_window(self, ratio, _widen_only=False):
        """The picture in its own shape, but no higher than about half of the window."""
        width = max(100, self.winfo_width() - int(34 * ctk.ScalingTracker.get_window_scaling(self)))
        self.picture.configure(height=round(min(width / (ratio or .7), max(200, min(self.app.winfo_height() * .46, self.winfo_height() * .62)))))

    def _click(self, event):
        self._hover(event)
        if self.on_heart:
            self.favourites.toggle(self.file)
        else:
            self.play_or_pause()

    def _show_facts(self):
        file, meta = self.file, self.meta
        name = self.creator or os.path.basename(file.path)
        self.name.configure(text=cut(name, self.name.cget("font"), 296), cursor="hand2" if self.creator else "")
        self.name_tip.text = f"Shows everything you have from {name}." if self.creator else ""
        base, rating = self.about or ("", 0)
        for label, text in ((self.base, base), (self.rate, RATED.get(rating, ""))):
            label.pack_forget()
            if text:
                label.configure(text=text)
                label.pack(side="left", padx=(0, 6))
        rows = [("Dimensions", f"{file.width} × {file.height}" if file.width else ""), ("Size", size_text(file.size) if file.size else ""),
                ("Posted", time.strftime("%d %B %Y", time.localtime(file.posted)).lstrip("0") if file.posted else ""),
                ("Likes", f"{file.likes[0]:,}" if file.likes else ""), ("Hearts", f"{file.likes[1]:,}" if file.likes else "")]
        rows += [(title, str(meta.get(key))) for key, title in self.FACTS if str(meta.get(key) or "").strip() and len(str(meta.get(key))) < 60]
        rows = [row for row in rows if row[1]]
        while len(self.shown) < len(rows):
            i = len(self.shown)
            pair = (ctk.CTkLabel(self.facts, text="", font=ctk.CTkFont(FONT, 12), text_color=MUTED, height=16, anchor="w"),
                    ctk.CTkLabel(self.facts, text="", font=self.font, text_color=TEXT, height=20, anchor="w", justify="left", wraplength=140))
            for part, label in enumerate(pair):
                label.grid(row=i // 2 * 2 + part, column=i % 2, sticky="nw", pady=(0, 8 if part else 0))
            self.shown.append(pair)
        for i, pair in enumerate(self.shown):
            for label, text in zip(pair, rows[i] if i < len(rows) else ("", "")):
                if i >= len(rows):
                    label.grid_remove()
                else:
                    label.grid()
                    if label.cget("text") != text:
                        label.configure(text=text)

    def _fill(self, title, empty):
        if title in self.boxes:
            box, text = self.boxes[title], self.texts[title]
            box.configure(state="normal")
            box.delete("1.0", "end")
            box.insert("1.0", text or empty)
            box.configure(state="disabled", fg=("#cdd2d8" if text else MUTED[1]) if ctk.get_appearance_mode() == "Dark" else (TEXT if text else MUTED)[0])
            for part in (self.heads[title], box):
                part.grid() if text or title != "Negative prompt" else part.grid_remove()
            self._tall(box)
        if title in self.copies:
            self.copies[title].configure(state="normal" if self.texts[title] else "disabled", text="Copy prompt" if title == "All" else "Copy")

    @staticmethod
    def _tall(box):
        """A text is as high as its lines, so that only the whole panel scrolls."""
        if box.winfo_width() > 20:
            lines = (box.count("1.0", "end", "update", "displaylines") or (1,))
            lines = lines[0] if isinstance(lines, tuple) else lines
            if int(box.cget("height")) != max(1, lines):
                box.configure(height=max(1, lines))

    def copy(self, title):
        super().copy(title)
        if title == "All":
            self.after(1500, lambda: self.winfo_exists() and self.copies["All"].configure(text="Copy prompt"))

    # -- likes, base model, rating and date come in one answer
    def _ask_likes(self, _file):
        pass

    def _ask_about(self, file):
        image_id, db_path = file.key.split("_")[0], self.favourites.db_path
        if not image_id.isdigit():
            return
        try:
            history = History(db_path)
            try:
                self.about = history.about(image_id)
                if file.posted is None:
                    file.posted = history.post_dates([image_id]).get(image_id)
                if file.likes is None and image_id in (known := history.likes([image_id])):
                    file.likes = known[image_id][0]
            finally:
                history.close()
        except sqlite3.Error as e:
            logging.info("Nothing known about %s: %s", image_id, e)
        self._show_facts()
        if self.about is None and image_id not in self.asked:
            self.jobs.append(self.after(400, self._ask_civitai, file, image_id))

    def _ask_civitai(self, file, image_id):
        loader = self.gallery.loader

        def work():
            try:
                response = loader.connection().get(f"{IMAGES_API}?imageId={image_id}&nsfw=X")
                response.raise_for_status()
                items = [i for i in response.json().get("items") or [] if str(i.get("id")) == image_id]
                if items:
                    history = History(self.favourites.db_path)
                    try:
                        history.save_about(items)
                        history.save_likes(items)
                        history.save_post_dates({i["id"]: posted(i).timestamp() for i in items if posted(i)})
                    finally:
                        history.close()
                self._tell("set_about", file, items[0] if items else None)
            except Exception as e:
                logging.info("Nothing from Civitai about %s: %s", image_id, e)
        self.asked.add(image_id)
        threading.Thread(target=work, daemon=True).start()

    def set_about(self, file, item):
        if item:
            when = posted(item)
            file.posted, file.likes = when.timestamp() if when else file.posted, likes_of(item) or file.likes
            if self.file is file:
                self.about = str(item.get("baseModel") or ""), rating_level(item) or 0
                self._show_facts()

    def destroy(self):
        self._end()
        super().destroy()
