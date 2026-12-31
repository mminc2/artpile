"""Colours and the small controls used across the window."""
import ctypes
import math
import os
import time
import tkinter as tk
import tkinter.font as tkfont

import customtkinter as ctk
from customtkinter.windows.widgets.core_rendering import CTkCanvas
from PIL import Image, ImageDraw, ImageTk

# Greys carry the controls. The yellow of the logo is kept for Start, progress and what is chosen first.
ACCENT, ACCENT_HOVER = "#ffd23f", "#f0bf1d"
ON_ACCENT = "#17181c"               # text on the accent, the black of the logo
BRIGHT = ("#8a6100", "#ffd23f")     # accent for thin lines, which need more contrast on dark
STOP, STOP_HOVER = "#b03a3e", "#922f33"
PANEL = ("#f3f5f7", "#232427")      # options
WINDOW = ("#ffffff", "#17181a")     # files, so the pictures sit on a clean page
FIELD = ("#ffffff", "#17181a")
FOOT = ("#e9edf0", "#0f1011")
DEEP = ("#dfe4e8", "#0b0c0d")        # behind a scroll bar
MUTED = ("#5a6570", "#a8a9ad")
TEXT = ("#171c20", "#f2f2f0")
INK = ("#36424c", "#d6d6d2")        # ticked boxes and the slider
TRACK = ("#e1e6ea", "#323337")
PILL = ("#ffffff", "#44464d")
CHOSEN = ("#d3dae0", "#44464d")      # open tab, the same grey as a chosen option on dark
LINE = ("#d3dae0", "#2f3033")
BORDER = ("#7a848d", "#77787d")      # around boxes and buttons: 3 to 1 against what is behind them
BAD = ("#b5383c", "#e8777a")         # something is wrong
GOOD, WARN = ("#2f7d55", "#5fbf8f"), ("#925607", "#e0a04a")
LIST_COLORS = {"back": WINDOW, "text": TEXT, "muted": MUTED, "line": LINE, "link": ("#7a5600", "#ffd97a"),
               "hover": ("#f1f2f3", "#232427"), "chosen": ("#fdeeb8", "#3b3520")}
MODE = "Dark"                        # or "Light", or "System" to follow Windows
STRONG = "Segoe UI Semibold"
FONT = "Segoe UI"


CTkCanvas.update_idletasks = lambda self: None  # scroll bars would lay out the whole window again on every move


def smooth_resizing(window):
    """Tk asks Windows to repaint every control completely whenever a window changes size, which makes that slow.
    Each control already draws itself again when its own size changes, so it isn't needed. Counts for all windows."""
    user = ctypes.WinDLL("user32")
    get, set_ = user.GetClassLongPtrW, user.SetClassLongPtrW
    get.argtypes, get.restype = [ctypes.c_void_p, ctypes.c_int], ctypes.c_size_t
    set_.argtypes, set_.restype = [ctypes.c_void_p, ctypes.c_int, ctypes.c_size_t], ctypes.c_size_t
    for handle in (int(window.wm_frame(), 16), window.winfo_id()):  # one of each kind of window
        set_(handle, -26, get(handle, -26) & ~3)  # GCL_STYLE without CS_HREDRAW and CS_VREDRAW


class Popup(ctk.CTkToplevel):
    """A window that is built out of sight and then shown once, complete. customtkinter's own shows itself half-built, hides
    again to colour its title bar, and once more for a window with a fixed size."""

    ICON = os.path.join(os.path.dirname(os.path.abspath(__file__)), "icon.ico")

    def __init__(self, app):
        super().__init__(app, fg_color=WINDOW)
        self.withdraw()
        self.coming = None
        if os.path.exists(self.ICON):
            self.iconbitmap(self.ICON)

    def iconbitmap(self, bitmap=None, default=None):
        if "CustomTkinter" not in str(bitmap):  # it sets its own icon a little later
            return super().iconbitmap(bitmap, default)

    def _windows_set_titlebar_color(self, mode):
        if self.winfo_ismapped():
            dark = ctypes.c_int(mode.lower() == "dark")
            for attribute in (20, 19):  # DWMWA_USE_IMMERSIVE_DARK_MODE, and its number in older versions of Windows 10
                if not ctypes.windll.dwmapi.DwmSetWindowAttribute(ctypes.c_void_p(int(self.wm_frame(), 16)), attribute,
                                                                  ctypes.byref(dark), ctypes.sizeof(dark)):
                    break

    def appear(self, focus=None, hold=False, wait=True):
        """Shows the window with the cursor in focus. hold: the other windows wait until it closes.
        wait: only once everything in it is drawn, which takes about 0.3 seconds for a large window."""
        if self.state() == "withdrawn":
            self.update_idletasks()
            self.attributes("-alpha", 0)
            self.deiconify()
            self.update_idletasks()
            self._windows_set_titlebar_color(self._get_appearance_mode())
            if wait:
                self.coming = self.after(20, self._reveal)  # comes after the drawing
            else:
                self._reveal()
        else:
            self.deiconify()
        self.lift()
        (focus or self).focus_force()
        if hold:
            self.grab_set()

    def _reveal(self):
        self.coming = None
        self.update_idletasks()
        self.attributes("-alpha", 1)

    def destroy(self):
        if self.coming:
            self.after_cancel(self.coming)
            self.coming = None
        super().destroy()


class Plain(ctk.CTkFrame):
    """A frame that only holds other controls. It has nothing to draw, so it costs nothing when the window changes size."""

    def __init__(self, parent, fg_color="transparent", **more):
        super().__init__(parent, fg_color=fg_color, corner_radius=0, **more)
        self._canvas.place_forget()
        self._draw()

    def bind(self, sequence=None, command=None, add=True):
        """customtkinter listens on the canvas, which isn't there."""
        return tk.Frame.bind(self, sequence, command, add="+")

    def _draw(self, no_color_updates=False):
        if not no_color_updates:
            color = self._bg_color if self._fg_color == "transparent" else self._fg_color
            tk.Frame.configure(self, bg=self._apply_appearance_mode(color))


# -- the keyboard. customtkinter's controls only listen to the mouse, so this teaches them the usual keys
def _ring(widget, _event=None):
    """A light line with a dark one inside it, which shows on every colour."""
    c = widget._canvas
    c.delete("focus")
    if c.focus_get() is not c:
        return
    dark = ctk.get_appearance_mode() == "Dark"
    scale = ctk.ScalingTracker.get_window_scaling(widget)
    width, height, thick = c.winfo_width(), c.winfo_height(), max(2, round(2 * scale))
    c.create_rectangle(thick + .5, thick + .5, width - thick - 1.5, height - thick - 1.5, outline=WINDOW[dark], tags="focus")
    c.create_rectangle(thick / 2, thick / 2, width - thick / 2, height - thick / 2, outline=TEXT[dark], width=thick, tags="focus")


def _reveal(widget):
    """Scrolls the list a control is in, so that it isn't out of sight."""
    parent = widget
    while parent is not None and not isinstance(parent, ctk.CTkScrollableFrame):
        parent = parent.master
    if parent is None:
        return
    view, whole = parent._parent_canvas, max(1, parent.winfo_height())
    top = widget.winfo_rooty() - parent.winfo_rooty()
    bottom, first, room = top + widget.winfo_height(), view.canvasy(0), view.winfo_height()
    if top < first:
        view.yview_moveto(max(0, top - 6) / whole)
    elif bottom > first + room:
        view.yview_moveto((bottom + 6 - room) / whole)


def _focusable(widget, keys):
    """keys: key -> what it does. A control can only be reached while it shows and works."""
    c = widget._canvas

    def allowed(_name=None):
        may = getattr(widget, "may_focus", None)
        return int(bool(c.winfo_viewable() and widget._state != "disabled" and (may is None or may())))

    def come(_event):
        _ring(widget)
        _reveal(widget)

    def press(action):
        def run(_event):
            if widget._state != "disabled":
                action()
            return "break"  # or the window would act on the same key
        return run
    widget.has_keys = True
    c.configure(takefocus=allowed)
    c.bind("<FocusIn>", come, add="+")
    c.bind("<FocusOut>", lambda _e: c.delete("focus"), add="+")
    c.bind("<Configure>", lambda _e: _ring(widget), add="+")
    for key, action in keys.items():
        c.bind(key, press(action), add="+")


def _teach(kind, keys):
    make = kind.__init__

    def init(self, *args, **more):
        make(self, *args, **more)
        _focusable(self, keys(self))
    kind.__init__ = init


def _slide(slider, step):
    low, high = slider._from_, slider._to
    one = (high - low) / (slider._number_of_steps or 20)
    value = low if step == "first" else high if step == "last" else min(high, max(low, slider.get() + step * one))
    slider.set(value)
    if slider._command is not None:
        slider._command(slider.get())


def _box_focus(box):
    """Text boxes get a bright edge while someone types in them, and a red one when what they say is wrong."""
    typing, box.wrong = [False], False

    def show(on=None):
        if on is not None:
            typing[0] = on
        box.configure(border_color=BAD if box.wrong else TEXT if typing[0] else BORDER)
    box.show_edge = show
    box._entry.bind("<FocusIn>", lambda _e: show(True), add="+")
    box._entry.bind("<FocusOut>", lambda _e: show(False), add="+")


def _hand(button):
    """The mouse pointer over a button. customtkinter sets it on the frame of the button, and Tk then takes the frame back to its
    smallest size, so every button that was switched on or off shrank for a moment, or stayed small."""
    if button._command is not None:
        for part in (button._canvas, button._text_label, button._image_label):
            if part is not None:
                part.configure(cursor="arrow" if button._state == "disabled" else "hand2")


def _teach_all():
    place = ctk.CTkButton._create_grid
    ctk.CTkButton._set_cursor = _hand
    ctk.CTkButton._create_grid = lambda self: (place(self), _hand(self))  # there is a new text or icon
    _teach(ctk.CTkButton, lambda w: {"<space>": w.invoke, "<Return>": w.invoke})
    _teach(ctk.CTkCheckBox, lambda w: {"<space>": w.toggle})
    _teach(ctk.CTkRadioButton, lambda w: {"<space>": w.invoke})
    _teach(ctk.CTkOptionMenu, lambda w: {key: w._clicked for key in ("<space>", "<Return>", "<Down>", "<Up>")})
    _teach(ctk.CTkSlider, lambda w: {"<Left>": lambda: _slide(w, -1), "<Down>": lambda: _slide(w, -1), "<Right>": lambda: _slide(w, 1),
                                     "<Up>": lambda: _slide(w, 1), "<Home>": lambda: _slide(w, "first"), "<End>": lambda: _slide(w, "last")})
    make = ctk.CTkEntry.__init__

    def init(self, *args, **more):
        make(self, *args, **more)
        _box_focus(self)
    ctk.CTkEntry.__init__ = init


_teach_all()


def _bars():
    """Scroll bars lie on a dark track, and are out of sight while there is nothing to scroll."""
    ctk.ThemeManager.theme["CTkScrollbar"]["fg_color"] = list(DEEP)
    draw = ctk.CTkScrollbar.set

    def set_(self, first, last):
        idle = float(first) <= 0 and float(last) >= 1
        if idle != self.__dict__.get("idle", False):
            self.idle = idle
            if idle:
                self.usual = self._fg_color, self._button_color, self._button_hover_color
                self._fg_color = self._button_color = self._button_hover_color = self._bg_color
            else:
                self._fg_color, self._button_color, self._button_hover_color = self.usual
        draw(self, first, last)
    ctk.CTkScrollbar.set = set_


_bars()


def one_stop(buttons, current, choose):
    """Tab goes to a group of buttons once, and the arrow keys go through it."""
    names = list(buttons)

    def go(name, step):
        other = names[(names.index(name) + step) % len(names)]
        if buttons[other]._state != "disabled":
            choose(other)
            buttons[other]._canvas.focus_set()
    for name, b in buttons.items():
        b.may_focus = lambda n=name: n == (current() if current() in buttons else names[0])
        for key, step in (("<Left>", -1), ("<Right>", 1)):
            b._canvas.bind(key, lambda _e, n=name, s=step: go(n, s) or "break")


def animations_on():
    """Whether Windows is set to show animations."""
    on = ctypes.c_int(1)
    ctypes.windll.user32.SystemParametersInfoW(0x1042, 0, ctypes.byref(on), 0)  # SPI_GETCLIENTAREAANIMATION
    return bool(on.value)


class Slide(tk.Canvas):
    """Lies over a row of buttons for a moment and shows the background moving from one to another.
    track: color, corner and edge of what the buttons lie on, if anything. colors: of the background, without and with the mouse on it."""
    TIME = 0.2

    def __init__(self, row, buttons, old, new, corner, colors, track=None, start=None):
        self.row, self.buttons, self.old, self.new = row, buttons, old, new
        self.job = self.last = self.under = None
        self.gone = 0  # for how long it has been moving
        self.color, self.scaled = row._apply_appearance_mode, row._apply_widget_scaling
        self.track, self.corner = track, corner
        self.edge = round(self.scaled(track[2])) if track else 0
        super().__init__(row, highlightthickness=0, bd=0, cursor="hand2")
        self.off, self.on = (self.winfo_rgb(self.color(c)) for c in (MUTED, getattr(row, "lit", TEXT)))
        self.colors = [self.winfo_rgb(self.color(c)) for c in colors]
        self.start = start or self._place_of(old)
        self.pill = self.create_image(0, 0, anchor="nw")
        self.icons = {name: self.create_image(0, 0, anchor="nw") for name, b in buttons.items() if b._image_label is not None}
        self.texts = {name: self.create_text(0, 0, anchor="nw", font=b._apply_font_scaling(b._font)) for name, b in buttons.items()}
        self._draw(0)
        self.place(x=0, y=0, relwidth=1, relheight=1)
        self.tk.call("raise", self._w)
        self.bind("<Button-1>", self._click)

    def _place_of(self, name):
        b = self.buttons[name]
        return b.winfo_x() + self.edge, b.winfo_x() + b.winfo_width() - (self.edge or b.winfo_width() % 2)  # as customtkinter draws it

    @staticmethod
    def _mix(a, b, part):
        return "#" + "".join(f"{round((x + (y - x) * part) / 257):02x}" for x, y in zip(a, b))

    def _back(self):
        """What the background moves over, larger for smooth corners and steps."""
        size = self.row.winfo_width() * 4, self.row.winfo_height() * 4
        if self.under is None or self.under.size != size:
            behind = self.row._bg_color if self.track else self.row._detect_color_of_master(self.row.master)
            self.under = Image.new("RGB", size, self.color(behind))
            if self.track:
                ImageDraw.Draw(self.under).rounded_rectangle((0, 0, size[0] - 1, size[1] - 1), self.scaled(self.track[1]) * 4, self.color(self.track[0]))
        return self.under.copy()

    def _put(self, item, button, label):
        """An icon or text to where the button has it. A tab can get another text, and so another size, on the way."""
        left, top, right, bottom = self.bbox(item)
        self.move(item, button.winfo_x() + label.winfo_x() + (label.winfo_width() - right + left) // 2 - left,
                  button.winfo_y() + label.winfo_y() + (label.winfo_height() - bottom + top) // 2 - top)

    def _draw(self, part):
        """part: how far it is, from 0 to 1."""
        self.at = left, right = [a + (b - a) * part for a, b in zip(self.start, self._place_of(self.new))]
        picture, b = self._back(), self.buttons[self.new]
        top = b.winfo_y() + self.edge
        ImageDraw.Draw(picture).rounded_rectangle(
            (left * 4, top * 4, right * 4 - 1, (top + b.winfo_height() - (2 * self.edge or b.winfo_height() % 2)) * 4 - 1), self.corner * 4,
            self._mix(*self.colors, part if self._over(self.new) else 0))
        self.picture = ImageTk.PhotoImage(picture.reduce(4), master=self)
        self.itemconfigure(self.pill, image=self.picture)
        for name, icon in self.icons.items():
            self.itemconfigure(icon, image=self.buttons[name]._image_label.cget("image"))
            self._put(icon, self.buttons[name], self.buttons[name]._image_label)
        for name, text in self.texts.items():
            lit = part if name == self.new else 1 - part if name == self.old else 0
            self.itemconfigure(text, text=self.buttons[name].cget("text"), fill=self._mix(self.off, self.on, lit))
            self._put(text, self.buttons[name], self.buttons[name]._text_label)

    def _over(self, name):
        b, x, y = self.buttons[name], *self.winfo_pointerxy()
        return 0 <= x - b.winfo_rootx() < b.winfo_width() and 0 <= y - b.winfo_rooty() < b.winfo_height()

    def run(self):
        now = time.monotonic()
        # The first step comes after everything else a click changes. When something holds it up, it goes on from there, without a jump
        self.gone += min(now - (self.last or now), 0.03)
        self.last = now
        part = min(1, self.gone / self.TIME)
        if part == 1:
            self.row.slide_done()
            return
        self._draw(1 - (1 - part) ** 3)
        self.job = self.after(8, self.run)

    def destroy(self):
        if self.job:
            self.after_cancel(self.job)
            self.job = None
        super().destroy()

    def _click(self, event):
        for name, b in self.buttons.items():
            if 0 <= event.x - b.winfo_x() < b.winfo_width():
                b._canvas.focus_set()
                self.row.pick(name)
                break


class Sliding:
    """For a row of buttons whose background slides."""
    slide = None

    def slide_stop(self):
        """Where the background was, if it was still on its way."""
        if self.slide:
            at = self.slide.at
            self.slide_done(False)
            return at

    def slide_go(self, *how, **more):
        if self.winfo_viewable() and animations_on():
            self.slide = Slide(self, *how, **more)
            self.slide.job = self.slide.after(1, self.slide.run)

    def slide_done(self, hover=True):
        slide, self.slide = self.slide, None
        if hover:
            Tooltip.quiet = time.monotonic() + 0.1  # the mouse didn't move, so nothing new to explain
            for name, b in slide.buttons.items():
                if slide._over(name):
                    b._on_enter()
        slide.destroy()


class Choice(Sliding, ctk.CTkSegmentedButton):
    """Segmented button with a light track, where only the chosen option stands out.
    slides: the background moves to the option that is clicked. lit: the color of the chosen text."""

    def __init__(self, parent, slides=False, lit=TEXT, **more):
        self.slides, self.lit = slides, lit
        style = dict(fg_color=PANEL, unselected_color=PANEL, unselected_hover_color=TRACK, selected_color=PILL, selected_hover_color=PILL,
                     text_color=MUTED, height=32, corner_radius=7, border_width=3, font=ctk.CTkFont(FONT, 13))
        super().__init__(parent, **{**style, **more})
        one_stop(self._buttons_dict, self.get, lambda name: self.set(name, from_button_callback=True))

    def set(self, value, from_variable_callback=False, from_button_callback=False):
        old = self._current_value
        if value != old:
            start = self.slide_stop()
            if self.slides and from_button_callback and old in self._buttons_dict:
                corner = max(0, self._apply_widget_scaling(self._sb_corner_radius - self._sb_border_width) - 1.5)  # as customtkinter rounds them
                self.slide_go(self._buttons_dict, old, value, corner, (self._sb_selected_color, self._sb_selected_hover_color),
                              (self._sb_fg_color, self._sb_corner_radius, self._sb_border_width), start)
        super().set(value, from_variable_callback, from_button_callback)

    def pick(self, name):
        self.set(name, from_button_callback=True)

    def _select_button_by_value(self, value):
        super()._select_button_by_value(value)
        if value in self._buttons_dict:
            self._buttons_dict[value].configure(text_color=self.lit)

    def _unselect_button_by_value(self, value):
        super()._unselect_button_by_value(value)
        if value in self._buttons_dict:
            self._buttons_dict[value].configure(text_color=MUTED)


class Several(ctk.CTkFrame):
    """A row of options that go from low to high, where any of them can be on. A click switches one on or off, dragging over
    several switches on just those, and a double-click just that one. With none left on, all of them are."""

    def __init__(self, parent, values):
        super().__init__(parent, fg_color=PANEL, corner_radius=7)
        self.values, self.on = list(values), set(values)
        self.first = self.at = self.values[0]  # where dragging began, and where the keyboard is
        self.before, self.dragging, self._buttons_dict = set(values), False, {}
        for i, name in enumerate(self.values):
            b = self._buttons_dict[name] = ctk.CTkButton(self, text=name, width=34, height=26, corner_radius=5, font=ctk.CTkFont(FONT, 13))
            b.grid(row=0, column=i, padx=(3, 3 if i == len(self.values) - 1 else 0), pady=3)
            b.may_focus = lambda n=name: n == self.at
            for part in (b._canvas, b._text_label):
                part.configure(cursor="hand2")
            b.bind("<Button-1>", lambda _e, n=name: self._press(n))
            b.bind("<B1-Motion>", self._drag)
            b.bind("<Double-Button-1>", lambda _e, n=name: self._only(n))
            for key, act in (("<space>", self._switch), ("<Return>", self._only)):
                b._canvas.bind(key, lambda _e, n=name, act=act: self._key(n, act))
            for key, step in (("<Left>", -1), ("<Right>", 1)):
                b._canvas.bind(key, lambda _e, n=name, s=step: self._go(n, s))
        self._show()

    def get(self):
        return [name for name in self.values if name in self.on]

    def set(self, names):
        self.on = set(names) & set(self.values) or set(self.values)
        self._show()

    def words(self):
        """What is on, in a few words. "" for everything."""
        on = self.get()
        if on == self.values:
            return ""
        if len(on) == 1:
            return f"{on[0]} only"
        return f"up to {on[-1]}" if on == self.values[:len(on)] else " + ".join(on)

    def _show(self):
        for name, b in self._buttons_dict.items():
            on = name in self.on
            b.configure(fg_color=PILL if on else PANEL, hover_color=PILL if on else TRACK, text_color=TEXT if on else MUTED)

    def _switch(self, name):
        self.before = set(self.on)
        self.set(self.on ^ {name})

    def _only(self, name):
        self.set(self.values if self.before == {name} else [name])

    def _press(self, name):
        self.first, self.dragging = name, False
        self._switch(name)

    def _drag(self, event):
        inside = [b.winfo_rootx() <= event.x_root for b in self._buttons_dict.values()]
        a, b = sorted((self.values.index(self.first), max(0, sum(inside) - 1)))
        self.dragging = self.dragging or a != b
        if self.dragging:
            self.set(self.values[a:b + 1])

    def _key(self, name, act):
        if act == self._only:
            self.before = set(self.on)
        act(name)
        return "break"

    def _go(self, name, step):
        self.at = self.values[(self.values.index(name) + step) % len(self.values)]
        self._buttons_dict[self.at]._canvas.focus_set()
        return "break"


class Flow(Plain):
    """Controls next to each other, going on in a new line when there is no more room."""

    def __init__(self, parent, gap=10, below=8):
        super().__init__(parent, height=32)
        self.gap, self.below, self.parts, self.laid = gap, below, [], None
        self.right, self.needs = set(), {}  # parts that go to the right end of their line, and room to keep free for a part
        self.bind("<Configure>", lambda _e: self.lay())

    def show(self, *parts):
        """What is in it, in this order."""
        for part in self.parts:
            if part not in parts:
                part.place_forget()
        self.parts, self.laid = list(parts), None
        for part in parts:
            if part not in self.known:
                self.known.add(part)
                tk.Misc.bind(part, "<Configure>", lambda _e: self.after_idle(self.lay), add="+")
        self.lay()

    @property
    def known(self):
        return self.__dict__.setdefault("_known", set())

    def lay(self):
        if not self.winfo_exists():
            return
        scale, width, x, y, high = ctk.ScalingTracker.get_window_scaling(self), self.winfo_width(), 0, 0, 0
        places = []
        for part in self.parts:
            wide, tall = max(part.winfo_reqwidth(), round(self.needs.get(part, 0) * scale)), part.winfo_reqheight()
            if x and x + wide > width > 1:
                x, y, high = 0, y + high + round(self.below * scale), 0
            places.append((max(x, width - part.winfo_reqwidth()) if part in self.right else x, y, tall))
            x, high = x + wide + round(self.gap * scale), max(high, tall)
        tallest = {top: max(t for _x, at, t in places if at == top) for _x, top, _t in places}
        self._put([(left, top + tallest[top] - tall) for left, top, tall in places], y + high, scale)  # on one line at the bottom

    def _put(self, places, high, scale):
        if places != self.laid:
            self.laid = places
            for part, (left, top) in zip(self.parts, places):
                part.place(x=left / scale, y=top / scale)
            tk.Frame.configure(self, height=max(1, high))


class Bar(Flow):
    """The controls above a list. The first (search) is always at the left end of the top line and the last (thumbnail size and view)
    at the right end of it. What doesn't fit between them goes to the next line, and what is in self.low always does."""

    def __init__(self, parent):
        super().__init__(parent, gap=10, below=10)
        self.low = set()

    def show(self, *parts):
        super().show(*parts)
        for part in parts:
            part.lift()  # the Tab key goes through them in this order

    def lay(self):
        if not self.winfo_exists() or not self.parts:
            return
        scale, width = ctk.ScalingTracker.get_window_scaling(self), self.winfo_width()
        if width <= 1:
            return
        gap, below = round(self.gap * scale), round(self.below * scale)
        size = {p: (max(p.winfo_reqwidth(), round(self.needs.get(p, 0) * scale)), p.winfo_reqwidth(), p.winfo_reqheight()) for p in self.parts}
        first, *between, last = self.parts
        end = width - size[last][1]
        lines, x, full = [[(first, 0), (last, end)]], size[first][0] + gap, False
        end -= 2 * gap
        rest = []
        for part in between:
            wide, real, _tall = size[part]
            if part in self.low or x + wide > end or full and part not in self.right:
                rest.append(part)
                full = full or part not in self.low and part not in self.right  # they stay in order
            elif part in self.right:
                lines[0].append((part, end - real))
                end -= wide + gap
            else:
                lines[0].append((part, x))
                x += wide + gap
        x = width + 1
        for part in rest:
            wide, real, _tall = size[part]
            if x + wide > width:
                lines.append([])
                x = 0
            lines[-1].append((part, max(x, width - real) if part in self.right else x))
            x += wide + gap
        places, y = {}, 0
        for line in lines:
            high = max(size[part][2] for part, _x in line)
            places.update({part: (left, y + (high - size[part][2]) // 2) for part, left in line})
            y += high + below
        self._put([places[part] for part in self.parts], y - below, scale)


class Order(Plain):
    """Sort by, with a button that turns the order around. command(name) is called with the open choice too, to turn it around."""

    def __init__(self, parent, values, command, width=146):
        super().__init__(parent)
        font = ctk.CTkFont(FONT, 13)
        ctk.CTkLabel(self, text="Sort by", font=font, text_color=MUTED).pack(side="left", padx=(0, 8))
        self.menu = ctk.CTkOptionMenu(self, values=list(values), width=width, height=32, corner_radius=7, fg_color=PANEL, button_color=PANEL,
                                      button_hover_color=TRACK, text_color=TEXT, font=font, dropdown_font=font, dropdown_fg_color=PANEL,
                                      dropdown_text_color=TEXT, dropdown_hover_color=TRACK, command=lambda name: name != self.name and command(name))
        self.menu.pack(side="left")
        self.turn = button(self, "", lambda: command(self.name), height=32, width=34, border_width=0, fg_color="transparent", image=chevron(False))
        self.turn.pack(side="left", padx=(4, 0))
        self.tip, self.name = Tooltip([self.turn], ""), None

    def set(self, name, reverse, words):
        """words: what comes first, the usual way and the other way around."""
        self.name = name
        self.menu.set(name)
        self.turn.configure(image=chevron(not reverse))
        self.tip.text = f"{words[reverse]}. Click to turn the order around."


def explain(choice, texts):
    """A tooltip for each option of a Choice."""
    for name, text in texts.items():
        Tooltip([choice._buttons_dict[name]], text)


class Tabs(Sliding, ctk.CTkFrame):
    """Text tabs where the open one has a filled background."""

    def __init__(self, parent, values, command, icons=None):
        super().__init__(parent, fg_color="transparent")
        self.items, self.current, self.pick = {}, None, command
        self.icons = icons or {}      # name -> (picture when open, picture when not)
        self.frames, self.frame, self.moving, self.job = [], 0, None, None
        for i, name in enumerate(values):
            button = ctk.CTkButton(self, text=name, width=20, image=self.icons.get(name, (None, None))[1], height=42, corner_radius=8, font=ctk.CTkFont(STRONG, 16),
                                   command=lambda n=name: command(n))
            button.grid(row=0, column=i, padx=(0, 6))
            self.items[name] = button
        one_stop(self.items, self.get, command)

    def set(self, name):
        if name != self.current:
            start = self.slide_stop()
            if self.current:
                self.slide_go(self.items, self.current, name, self._apply_widget_scaling(8) - 1, (CHOSEN, CHOSEN), start=start)
        self.current = name
        for item, button in self.items.items():
            chosen = item == name
            button.configure(text_color=TEXT if chosen else MUTED, fg_color=CHOSEN if chosen else "transparent",
                             hover_color=CHOSEN if chosen else PANEL, image=self.icons.get(item, (None, None))[not chosen])

    def get(self):
        return self.current

    def animate(self, name, frames, on):
        """Lets the icon of a tab move, or not any more. It always finishes the round it is in. The first of frames is the icon at rest."""
        self.frames, self.moving = frames, on
        if on and self.job is None and animations_on():
            self.frame = 0
            self._move(name)

    def _move(self, name):
        self.job, b = None, self.items[name]
        if self.frame == 0 and not self.moving:
            b.configure(image=self.icons[name][name != self.current])
            return
        # Only the picture: the button would draw itself completely
        b._image_label.configure(image=self.frames[self.frame].create_scaled_photo_image(self._get_widget_scaling(), self._get_appearance_mode()))
        self.frame = (self.frame + 1) % len(self.frames)
        self.job = self.after(40, self._move, name)

    def destroy(self):
        if self.job is not None:
            self.after_cancel(self.job)
            self.job = None
        super().destroy()

    def label(self, name, text):
        if self.items[name].cget("text") != text:
            self.items[name].configure(text=text)


def arriving(color, steps=28):
    """The pictures of the arrow that drops into the tray, fades, and comes down again from above."""
    frames = []
    for i in range(steps):
        t = i / steps
        if .15 < t < .45:
            part = (t - .15) / .3
            down, seen = 24 * part ** 2, 1 - part
        elif .45 <= t < .9:
            part = 1 - (t - .45) / .45
            down, seen = -48 * part ** 2, 1 - part
        else:
            down, seen = 0, 1
        frames.append(arrived(color, down, seen))
    return frames


def arrived(color, down=0, seen=1):
    """An arrow that comes down into a tray. down: how much lower the arrow is, seen: how much of its color it has."""
    s = 144  # drawn large, shown at 18
    image = Image.new("RGBA", (s, s))
    d = ImageDraw.Draw(image)
    d.rounded_rectangle((63, 10 + down, 81, 80 + down), 8, fill=color)
    d.polygon((36, 62 + down, 108, 62 + down, 72, 102 + down), fill=color)
    if seen < 1:
        image.putalpha(image.getchannel("A").point(lambda a: round(a * seen)))
    d.line((18, 92, 18, 126, 126, 126, 126, 92), fill=color, width=17, joint="curve")
    for x, y in ((18, 92), (126, 92), (18, 126), (126, 126)):
        d.ellipse((x - 8, y - 8, x + 8, y + 8), fill=color)
    return ctk.CTkImage(image.resize((54, 54), Image.LANCZOS), size=(18, 18))


def star(color):
    s = 144  # drawn large, shown at 18
    image = Image.new("RGBA", (s, s))
    points = []
    for i in range(10):
        r, angle = (s * .5, s * .22)[i % 2], math.radians(36 * i - 90)
        points.append((s / 2 + r * math.cos(angle), s * .54 + r * math.sin(angle)))
    ImageDraw.Draw(image).polygon(points, fill=color)
    return ctk.CTkImage(image.resize((54, 54), Image.LANCZOS), size=(18, 18))


def chevron(up):
    s = 96  # drawn large, shown at 12
    pictures = []
    for color in TEXT:
        image = Image.new("RGBA", (s, s))
        ys = (.65, .35, .65) if up else (.35, .65, .35)
        ImageDraw.Draw(image).line([(s * x, s * y) for x, y in zip((.2, .5, .8), ys)], fill=color, width=12, joint="curve")
        pictures.append(image.resize((48, 48), Image.LANCZOS))
    return ctk.CTkImage(*pictures, size=(12, 12))


def heart_shape(x, y, r):
    """The points of a heart around a place."""
    points = []
    for i in range(48):
        t = 2 * math.pi * i / 48
        points += (x + r * math.sin(t) ** 3,
                   y - r * (13 * math.cos(t) - 5 * math.cos(2 * t) - 2 * math.cos(3 * t) - math.cos(4 * t) + 2.5) / 16)
    return points


def heart_window(widget, r):
    """Cuts a widget to the shape of heart_mark(r), so that it can lie on a playing video."""
    points = [round(n) for n in heart_shape(r + 2, r + 2, r + 1.3)]
    gdi, user = ctypes.WinDLL("gdi32"), ctypes.WinDLL("user32")
    gdi.CreatePolygonRgn.restype = ctypes.c_void_p
    user.SetWindowRgn.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_int]
    user.SetWindowRgn(widget.winfo_id(), gdi.CreatePolygonRgn((ctypes.c_long * len(points))(*points), len(points) // 2, 2), True)


def heart_mark(r, fill, outline):
    """A heart with an edge, to lay over a picture."""
    s = 8  # drawn larger, for smooth edges
    middle = (r + 2) * s
    image = Image.new("RGBA", (2 * middle, 2 * middle))
    draw = ImageDraw.Draw(image)
    draw.polygon(heart_shape(middle, middle, (r + 1.3) * s), fill=outline)
    draw.polygon(heart_shape(middle, middle, (r - .4) * s), fill=fill)
    return image.resize((2 * r + 4, 2 * r + 4), Image.LANCZOS)


def heart(color):
    s = 144  # drawn large, shown at 18
    image = Image.new("RGBA", (s, s))
    points = heart_shape(s / 2, s / 2, s * .44)
    ImageDraw.Draw(image).polygon(points, fill=color)
    return ctk.CTkImage(image.resize((54, 54), Image.LANCZOS), size=(18, 18))


CHECK = dict(text_color=TEXT, fg_color=INK, hover_color=MUTED, border_color=MUTED, checkmark_color=WINDOW, border_width=1,
             checkbox_width=18, checkbox_height=18, corner_radius=4)


class Tick(tk.Label):
    """Looks and works like the other checkboxes, but is made about twenty times as fast. For long lists."""

    marks = {}
    has_keys = True

    def __init__(self, parent, text, command, back=WINDOW):
        dark, scale = ctk.get_appearance_mode() == "Dark", ctk.ScalingTracker.get_widget_scaling(parent)
        back, ink = back[dark], TEXT[dark]
        super().__init__(parent, text=" " + text, font=(FONT, -round(13 * scale)), fg=ink, bg=back, compound="left", anchor="w",
                         borderwidth=0, highlightthickness=0, padx=0, pady=0, takefocus=1)
        self.command, self.ticked = command, False
        self.look = dark, round(18 * scale)
        self.under, self.keyed = False, False
        for event, name, on in (("<Enter>", "under", True), ("<Leave>", "under", False), ("<FocusIn>", "keyed", True),
                                ("<FocusOut>", "keyed", False)):
            self.bind(event, lambda _e, name=name, on=on: self._mark(name, on), add="+")
        self.bind("<FocusIn>", lambda _e: _reveal(self), add="+")
        self.bind("<Button-1>", lambda _e: self.toggle(), add="+")
        self.bind("<space>", lambda _e: self.toggle(), add="+")
        self._mark()

    def _mark(self, name=None, on=False):
        if name:
            setattr(self, name, on)
        self.configure(image=self._image())

    def _image(self):
        (dark, size), ticked = self.look, self.ticked
        key = str(self._root()), dark, size, ticked, self.under, self.keyed
        if key not in self.marks:
            s, big = size / 18, 4  # drawn larger, for smooth edges
            image = Image.new("RGBA", (size * big, size * big))
            d, edge = ImageDraw.Draw(image), (0, 0, size * big - 1, size * big - 1)
            fill = (MUTED if self.under else INK)[dark] if ticked else None
            d.rounded_rectangle(edge, 4 * s * big, fill=fill, outline=fill or MUTED[dark], width=round(max(1, s) * big))
            if ticked:
                d.line([(x * s * big, y * s * big) for x, y in ((4.8, 9.4), (7.7, 12.2), (13.2, 6))], fill=PANEL[dark],
                       width=round(1.9 * s * big), joint="curve")
            elif self.under:
                d.rounded_rectangle(edge, 4 * s * big, outline=TEXT[dark], width=round(max(1, s) * big))
            if self.keyed:
                width = round(max(2, 2 * s) * big)
                d.rectangle(edge, outline=TEXT[dark], width=width)
                d.rectangle([width, width, size * big - 1 - width, size * big - 1 - width], outline=WINDOW[dark], width=big)
            self.marks[key] = ImageTk.PhotoImage(image.resize((size, size), Image.LANCZOS), master=self)
        return self.marks[key]

    def get(self):
        return self.ticked

    def select(self):
        self._mark("ticked", True)

    def deselect(self):
        self._mark("ticked", False)

    def toggle(self):
        self._mark("ticked", not self.ticked)
        self.command()


def button(parent, text, command, **more):
    """The quiet, outlined button."""
    style = dict(fg_color=FIELD, border_width=1, border_color=BORDER, text_color=TEXT, hover_color=TRACK, height=30,
                 width=20, corner_radius=7, font=ctk.CTkFont(FONT, 13))
    return ctk.CTkButton(parent, text=text, command=command, **{**style, **more})


class TextBox(ctk.CTkEntry):
    """customtkinter puts the hint back in an empty box even while someone is typing there,
    and then it can't be removed. This one waits until they leave the box."""

    def __init__(self, *args, **more):
        self.typing = False
        super().__init__(*args, **more)

    def _entry_focus_in(self, event=None):
        self.typing = True
        super()._entry_focus_in(event)

    def _entry_focus_out(self, event=None):
        self.typing = False
        super()._entry_focus_out(event)

    def _activate_placeholder(self):
        if not self.typing:
            super()._activate_placeholder()


def click_leaves_boxes(window):
    """A click anywhere outside a text box takes the cursor out of it."""
    def clicked(event):
        try:
            inside = isinstance(window.focus_get(), tk.Entry)
        except KeyError:  # a menu that is open
            return
        try:
            ring = bool(window.focus_get().find_withtag("focus"))  # a control that was reached with Tab
        except (AttributeError, tk.TclError):
            ring = False
        if (inside or ring) and not isinstance(event.widget, tk.Entry):
            window.focus_set()
    window.bind("<Button-1>", clicked, add="+")


def cut(text, font, width):
    """Shortens a text to a width."""
    if font.measure(text) <= width:
        return text
    while text and font.measure(text + "…") > width:
        text = text[:-1]
    return text.rstrip() + "…"


class Tooltip:
    """Shows a short explanation when the mouse rests on any of the widgets."""
    quiet = 0  # until when a widget under the mouse is not a new one

    def __init__(self, widgets, text):
        self.text, self.job, self.box = text, None, None
        self.owner = self.under = widgets[0]
        for widget in widgets:
            widget.bind("<Enter>", lambda _e, w=widget: time.monotonic() < Tooltip.quiet or self._wait(w), add="+")
            widget.bind("<Leave>", self.hide, add="+")
            widget.bind("<Button-1>", self.hide, add="+")
            if getattr(widget, "has_keys", False):
                inner = getattr(widget, "_canvas", widget)
                inner.bind("<<TraverseIn>>", lambda _e, w=widget: self._wait(w), add="+")  # reached with Tab
                inner.bind("<FocusOut>", self.hide, add="+")

    def _wait(self, widget):
        self.hide()
        self.under = widget
        self.job = self.owner.after(400, self.show)

    def show(self):
        self.job = None
        if not self.text or not self.under.winfo_viewable():
            return
        dark = ctk.get_appearance_mode() == "Dark"
        scale = ctk.ScalingTracker.get_window_scaling(self.owner)
        self.box = box = tk.Toplevel(self.owner)
        box.wm_overrideredirect(True)
        box.wm_attributes("-topmost", True)
        box.configure(bg=LINE[dark])
        tk.Label(box, text=self.text, justify="left", bg=PANEL[dark], fg=TEXT[dark], wraplength=int(300 * scale),
                 font=tkfont.Font(family=FONT, size=-int(12 * scale)), padx=int(10 * scale), pady=int(8 * scale),
                 ).pack(padx=1, pady=1)
        box.update_idletasks()
        gap, high = int(8 * scale), box.winfo_reqheight()
        left, top, bottom = self._spot()
        x = min(left, box.winfo_screenwidth() - box.winfo_reqwidth() - 8) if left < box.winfo_screenwidth() else left
        y = bottom + gap
        if y + high > box.winfo_screenheight() - int(48 * scale):  # no room above the taskbar
            y = top - high - gap
        box.geometry(f"+{x}+{y}")

    def _spot(self):
        """Left, top and bottom of what it explains."""
        under = self.under
        return under.winfo_rootx(), under.winfo_rooty(), under.winfo_rooty() + under.winfo_height()

    def hide(self, _event=None):
        if self.job is not None:
            self.owner.after_cancel(self.job)
            self.job = None
        if self.box is not None:
            self.box.destroy()
            self.box = None


class PlaceTip(Tooltip):
    """A tooltip for something drawn on a canvas, next to the mouse."""

    def __init__(self, canvas):
        super().__init__([canvas], "")
        canvas.unbind("<Enter>")

    def about(self, text):
        """Shows a text at the mouse after a moment, or nothing."""
        if text != self.text:
            self.hide()
            self.text = text
            if text:
                self._wait(self.owner)

    def _spot(self):
        x, y = self.owner.winfo_pointerxy()
        return x, y - 4, y + 12


def turned_ring(dark, share, size):
    """One picture of a turning ring."""
    big = 288  # drawn large and shrunk, for smooth edges
    image = Image.new("RGBA", (big, big))
    draw = ImageDraw.Draw(image)
    box, turn = (16, 16, big - 16, big - 16), share * 360
    draw.arc(box, 0, 360, fill=TRACK[dark], width=big // 7)
    draw.arc(box, turn, turn + 100, fill=BRIGHT[dark], width=big // 7)
    return image.resize((size, size), Image.Resampling.LANCZOS)


class Turning:
    """The turning ring for on a canvas. put() draws one, and it turns until the canvas is cleared."""

    STEPS = 24

    def __init__(self, canvas):
        self.canvas, self.frames, self.look, self.step, self.job = canvas, [], None, 0, None
        canvas.bind("<Destroy>", lambda _e: self.job and canvas.after_cancel(self.job), add="+")

    def put(self, x, y, size, anchor="w"):
        look = size, ctk.get_appearance_mode() == "Dark"
        if look != self.look:
            self.look = look
            self.frames = [ImageTk.PhotoImage(turned_ring(look[1], step / self.STEPS, size), master=self.canvas) for step in range(self.STEPS)]
        self.canvas.create_image(x, y, image=self.frames[self.step], anchor=anchor, tags="turning")
        if self.job is None:
            self.job = self.canvas.after(40, self._turn)

    def _turn(self):
        self.job = None
        if self.canvas.find_withtag("turning"):
            self.step = (self.step + 1) % self.STEPS
            self.canvas.itemconfigure("turning", image=self.frames[self.step])
            self.job = self.canvas.after(40, self._turn)


class Spinner(ctk.CTkLabel):
    """A turning ring that shows only while the program is working."""

    SIZE, STEPS = 18, 24

    def __init__(self, parent):
        self.frames = [ctk.CTkImage(self._ring(0, step), self._ring(1, step), size=(self.SIZE, self.SIZE))
                       for step in range(self.STEPS)]
        super().__init__(parent, text="", image=self.frames[0], width=self.SIZE, height=self.SIZE)
        self.step, self.job = 0, None

    def _ring(self, dark, step):
        return turned_ring(dark, step / self.STEPS, self.SIZE * 3)

    def start(self):
        if self.job is None:
            self.pack(side="right", padx=(10, 0))  # on the outside, so changing text doesn't push it around
            self._turn()

    def _turn(self):
        self.configure(image=self.frames[self.step])
        self.step = (self.step + 1) % self.STEPS
        self.job = self.after(40, self._turn)

    def stop(self):
        if self.job is not None:
            self.after_cancel(self.job)
            self.job = None
            self.pack_forget()

    def destroy(self):
        if self.job is not None:
            self.after_cancel(self.job)
            self.job = None
        super().destroy()


class Busy(Plain):
    """What is being looked up, with a turning ring behind it. Empty while there is nothing."""

    def __init__(self, parent):
        super().__init__(parent)
        self.text = ctk.CTkLabel(self, text="", font=ctk.CTkFont(FONT, 13), text_color=MUTED, height=20)
        self.text.pack(side="left")
        self.spinner = Spinner(self)

    def say(self, text):
        if self.text.cget("text") != text:
            self.text.configure(text=text)
        (self.spinner.start if text else self.spinner.stop)()
