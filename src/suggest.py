"""Suggests the names of creators and tags on Civitai while someone types."""
import logging
import queue
import threading
import tkinter as tk
import tkinter.font as tkfont

import customtkinter as ctk

from theme import FONT, LINE, MUTED, PANEL, TEXT, TRACK

API = "https://civitai.com/api/v1/"
WHERE = {"creator": ("users", "username"), "tag": ("tags", "name")}
MOST = 8
WORDS = {"creator": "Creator", "tag": "Tag"}


def ask(client, kind, text):
    """Names on Civitai that look like the text, the best first."""
    page, field = WHERE[kind]
    response = client.get(API + page, params={"query": text, "limit": MOST})
    response.raise_for_status()
    names = [str(item[field]) for item in response.json().get("items") or [] if item.get(field)]
    low = text.lower()
    return sorted(dict.fromkeys(names), key=lambda n: (n.lower() != low, not n.lower().startswith(low)))[:MOST]


class Suggest:
    """A list under a text box. Create it before other bindings for Return, so picking a name comes first.
    kinds() says what can be typed in the box now: some of "creator" and "tag". picked(kind) is called for a name that was chosen."""

    def __init__(self, box, connect, kinds, picked):
        self.box, self.entry, self.connect, self.kinds, self.picked = box, box._entry, connect, kinds, picked
        self.known = {}              # (kind, text) -> names
        self.answers = queue.Queue()
        self.number, self.job, self.poll = 0, None, None
        self.list, self.names, self.lit = None, [], None
        box.bind("<KeyRelease>", self._typed)
        for key, step in (("<Down>", 1), ("<Up>", -1)):
            box.bind(key, lambda _e, s=step: self._move(s))
        box.bind("<Return>", lambda _e: self._pick(self.lit) if self.list and self.lit is not None else self.hide())
        box.bind("<Escape>", lambda _e: self.hide() or "break" if self.list else None)
        box.bind("<FocusOut>", lambda _e: self.hide())

    def _part(self):
        """The name the cursor is in, of several with commas: (start, end, text)."""
        text, at = self.entry.get(), self.entry.index("insert")
        start = text.rfind(",", 0, at) + 1
        end = text.find(",", at)
        end = len(text) if end < 0 else end
        return start, end, text[start:end].strip()

    def _typed(self, event):
        if event.keysym in ("Down", "Up", "Return", "Escape", "Tab", "Left", "Right", "Shift_L", "Shift_R", "Control_L", "Control_R"):
            return
        self.number += 1
        if self.job:
            self.box.after_cancel(self.job)
        self.job = self.box.after(250, self._look)

    def _look(self):
        self.job = None
        kind, text = tuple(self.kinds()), self._part()[2].lstrip("#")
        if not kind or len(text) < 2 or "/" in text or self.box.focus_get() is not self.entry:
            return self.hide()
        if (kind, text) in self.known:
            return self._show(self.known[kind, text], text)
        number = self.number

        def work():
            try:
                names = []
                for one in kind:
                    names += [(name, one) for name in ask(self.connect(), one, text.replace("_", " ") if one == "tag" else text)[:MOST // len(kind) + (one == kind[0] and len(kind) > 1)]]
            except Exception as e:
                logging.info("No suggestions: %s", type(e).__name__)
                names = None
            self.answers.put((number, kind, text, names))
        threading.Thread(target=work, daemon=True).start()
        if self.poll is None:
            self.poll = self.box.after(50, self._wait, 200)

    def _wait(self, left):
        self.poll = None
        try:
            number, kind, text, names = self.answers.get_nowait()
        except queue.Empty:
            if left:
                self.poll = self.box.after(50, self._wait, left - 1)
            return
        if names is not None:
            self.known[kind, text] = names
        if number == self.number and self.box.focus_get() is self.entry:
            self._show(names or [], text)
        elif number != self.number:
            self.poll = self.box.after(50, self._wait, 200)

    def _show(self, names, text):
        self.hide()
        if not names or [n.lower() for n, _kind in names] == [text.lower()]:
            return
        dark = ctk.get_appearance_mode() == "Dark"
        scale = ctk.ScalingTracker.get_window_scaling(self.box)
        window = self.box.winfo_toplevel()
        self.names, self.lit = names, None
        self.list = tk.Frame(window, bg=LINE[dark])
        inner = tk.Frame(self.list, bg=PANEL[dark])
        inner.pack(padx=1, pady=1, fill="both")
        font = tkfont.Font(family=FONT, size=-int(13 * scale))
        self.lines = []
        for i, (name, kind) in enumerate(names):
            line = tk.Label(inner, text=name, anchor="w", font=font, bg=PANEL[dark], fg=TEXT[dark], cursor="hand2",
                            padx=int(10 * scale), pady=int(4 * scale))
            line.pack(fill="x")
            word = tk.Label(line, text=WORDS[kind], font=font, bg=PANEL[dark], fg=MUTED[dark], cursor="hand2", padx=int(10 * scale))
            word.place(relx=1, rely=.5, anchor="e")
            line.word = word
            for part in (line, word):
                part.bind("<Enter>", lambda _e, i=i: self._light(i))
                part.bind("<Button-1>", lambda _e, i=i: self._pick(i))
            self.lines.append(line)
        self.list.place(x=self.box.winfo_rootx() - window.winfo_rootx(),
                        y=self.box.winfo_rooty() - window.winfo_rooty() + self.box.winfo_height() + int(2 * scale),
                        width=min(self.box.winfo_width(), int(460 * scale)))
        self.list.lift()

    def _light(self, i):
        dark = ctk.get_appearance_mode() == "Dark"
        self.lit = i
        for j, line in enumerate(self.lines):
            for part in (line, line.word):
                part.configure(bg=(TRACK if j == i else PANEL)[dark])

    def _move(self, step):
        if self.list:
            self._light((step > 0) - 1 if self.lit is None else (self.lit + step) % len(self.names))
            self.lit %= len(self.names)
            self._light(self.lit)
            return "break"
        return None

    def _pick(self, i):
        start, end, _text = self._part()
        name, kind = self.names[i]
        self.hide()
        whole = self.entry.get()
        before = whole[:start] + (" " if start else "")
        self.entry.delete(0, "end")
        self.entry.insert(0, before + name + whole[end:])
        self.entry.icursor(len(before + name))
        self.entry.focus_set()
        self.picked(kind)
        return "break"

    def hide(self):
        self.number += 1  # an answer that is still on its way comes too late
        if self.list:
            self.list.destroy()
            self.list = None
