"""Plays a video inside the program with the player that is part of Windows."""
import ctypes
import os
from ctypes import wintypes

EMPTY, STOPPED, PLAYING, PAUSED = range(4)


def _method(index, name, *types):
    return ctypes.WINFUNCTYPE(ctypes.c_long, *types)(index, name)


# IMFPMediaPlayer
_play, _pause = _method(3, "Play"), _method(4, "Pause")
_state = _method(13, "GetState", ctypes.POINTER(ctypes.c_int))
_mute = _method(24, "SetMute", wintypes.BOOL)
_update = _method(32, "UpdateVideo")
_shutdown = _method(38, "Shutdown")
_release = _method(2, "Release")


class Player:
    """One video in one window. Starts by itself; OSError when Windows has no player."""

    def __init__(self, path, hwnd, muted):
        create = ctypes.WinDLL("mfplay").MFPCreateMediaPlayer
        create.argtypes = [wintypes.LPCWSTR, wintypes.BOOL, ctypes.c_int, ctypes.c_void_p, wintypes.HWND,
                           ctypes.POINTER(ctypes.c_void_p)]
        ctypes.WinDLL("ole32").CoInitializeEx(None, 2)
        self.player = ctypes.c_void_p()
        result = create(os.path.abspath(path), False, 0, None, hwnd, ctypes.byref(self.player))
        if result < 0 or not self.player:
            raise OSError(f"Player: 0x{result & 0xffffffff:08x}")
        self.mute(muted)

    def state(self):
        value = ctypes.c_int()
        return value.value if self.player and _state(self.player, ctypes.byref(value)) >= 0 else EMPTY

    def play(self):
        return _play(self.player) >= 0

    def pause(self):
        return _pause(self.player) >= 0

    def mute(self, muted):
        return _mute(self.player, muted) >= 0

    def redraw(self):
        _update(self.player)

    def close(self):
        if self.player:
            _shutdown(self.player)
            _release(self.player)
            self.player = None
