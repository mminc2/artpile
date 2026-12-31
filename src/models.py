"""Links to models: what is behind them, and the window to choose between the whole model and some of its versions."""
import re
import tkinter as tk
from datetime import datetime

import customtkinter as ctk

from theme import ON_ACCENT, ACCENT, ACCENT_HOVER, FONT, INK, MUTED, STRONG, TEXT, TRACK, Plain, Popup, Tick, Tooltip, button

API = "https://civitai.com/api/v1"
HOW = "Paste the link of the model's page, for example https://civitai.com/models/4384"


def parse_links(text):
    """[(model or None, version or None)] for each link. A download link only names a version.
    Raises ValueError with a readable message."""
    links = []
    for part in re.split(r"[,\s]+", text):
        if not part:
            continue
        model = re.search(r"civitai\.\w+/models/(\d+)", part)
        version = re.search(r"[?&]modelVersionId=(\d+)", part) or re.search(
            r"civitai\.\w+/(?:api/download/models|(?:api/v1/)?model-versions)/(\d+)", part)
        if not model and not version or "civitai." not in part:
            raise ValueError(f"\"{part[:80]}\" is not a link to a model. {HOW}")
        link = (model.group(1) if model else None, version.group(1) if version else None)
        if link not in links:
            links.append(link)
    if not links:
        raise ValueError(HOW)
    return links


def ask_civitai(client, link):
    """{"id", "name", "versions": [(number, name, base model, date)]} for a link, or None if Civitai doesn't have it."""
    model, version = link

    def get(path):
        response = client.get(f"{API}/{path}")
        if response.status_code == 404:
            return None
        response.raise_for_status()
        return response.json()
    if model is None:
        model = (get(f"model-versions/{version}") or {}).get("modelId")
    data = get(f"models/{model}") if model else None
    if not data:
        return None
    versions = []
    for v in data.get("modelVersions") or []:
        try:
            when = f"{datetime.fromisoformat(str(v.get('publishedAt')).replace('Z', '+00:00')).astimezone():%x}"
        except ValueError:
            when = ""
        versions.append((str(v["id"]), str(v.get("name") or v["id"]), str(v.get("baseModel") or ""), when))
    return {"id": str(model), "name": str(data.get("name") or model), "versions": versions}


class VersionOptions(Popup):
    """Asks for the whole model or some versions. ask() returns "all", a tuple of version numbers, or None if cancelled."""

    @classmethod
    def ask(cls, app, info, chosen):
        box = cls(app, info, chosen)
        app.wait_window(box)
        return box.choice

    def __init__(self, app, info, chosen):
        super().__init__(app)
        self.choice, self.boxes, versions = None, {}, info["versions"]
        self.title("Model")
        self.resizable(False, False)
        self.transient(app)
        self.geometry(f"+{app.winfo_rootx() + 130}+{app.winfo_rooty() + 150}")
        ctk.CTkLabel(self, text=f"What do you want from {info['name'][:80]}?", font=ctk.CTkFont(STRONG, 15), text_color=TEXT,
                     wraplength=480, justify="left").pack(anchor="w", padx=24, pady=(20, 8))
        self.value = tk.StringVar(self, "all" if chosen == "all" else "some")
        look = dict(command=self._show, variable=self.value, font=ctk.CTkFont(FONT, 14), text_color=TEXT, fg_color=INK, hover_color=MUTED,
                    border_color=MUTED, radiobutton_width=18, radiobutton_height=18, border_width_checked=5, border_width_unchecked=1)
        for value, text, about in (("all", "The whole model", f"Content from all {len(versions)} versions."),
                                   ("some", "Only some versions", "Tick one or more.")):
            ctk.CTkRadioButton(self, text=text, value=value, **look).pack(anchor="w", padx=24, pady=(8, 0))
            note = ctk.CTkLabel(self, text=about, font=ctk.CTkFont(FONT, 12), text_color=MUTED, height=18)
            note.pack(anchor="w", padx=(50, 24))
            note.bind("<Button-1>", lambda _e, v=value: (self.value.set(v), self._show()))
        rows = ctk.CTkScrollableFrame(self, fg_color="transparent", width=500, height=min(300, 32 * len(versions)))
        rows.pack(fill="x", padx=(42, 12), pady=(8, 0))
        rows.grid_columnconfigure(0, weight=1)
        rows._scrollbar.configure(height=20)  # or a short list would be as tall as its usual height
        if len(versions) < 10:
            rows._scrollbar.grid_remove()
        for i, (number, name, base, when) in enumerate(versions):
            box = self.boxes[number] = Tick(rows, name if len(name) < 42 else name[:40] + "…", self._ticked)
            box.grid(row=i, column=0, sticky="w", pady=6)
            if len(name) >= 42:
                Tooltip([box], name)
            if chosen != "all" and number in chosen:
                box.select()
            for column, text in ((1, base), (2, when)):
                ctk.CTkLabel(rows, text=text, font=ctk.CTkFont(FONT, 12), text_color=MUTED, height=20).grid(
                    row=i, column=column, sticky="w", padx=(12, 4))
        foot = Plain(self)
        foot.pack(fill="x", padx=24, pady=(16, 20))
        self.go = ctk.CTkButton(foot, text="", height=34, corner_radius=7, width=140, text_color=ON_ACCENT, text_color_disabled=MUTED,
                                font=ctk.CTkFont(STRONG, 13), hover_color=ACCENT_HOVER, command=self._done)
        self.go.pack(side="right")
        button(foot, "Cancel", self.destroy, height=34, width=80).pack(side="right", padx=(0, 8))
        self.count = ctk.CTkLabel(foot, text="", font=ctk.CTkFont(FONT, 13), text_color=MUTED)
        self.count.pack(side="left")
        self._show()
        self.bind("<Escape>", lambda _e: self.destroy())
        self.bind("<Return>", lambda _e: self._done())
        self.appear(hold=True)

    def _picked(self):
        return tuple(number for number, box in self.boxes.items() if box.get())

    def _ticked(self):
        self.value.set("some")
        self._show()

    def _show(self):
        some, n = self.value.get() == "some", len(self._picked())
        ready = not some or n > 0
        self.count.configure(text=f"{n} of {len(self.boxes)} versions" if some else "")
        self.go.configure(text="Use the whole model" if not some else "Use this version" if n == 1 else "Use these versions", state="normal" if ready else "disabled", fg_color=ACCENT if ready else TRACK)

    def _done(self):
        if self.go.cget("state") == "normal":
            self.choice = "all" if self.value.get() == "all" else self._picked()
            self.destroy()
