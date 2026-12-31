"""A still picture from a video file, made by Windows the same way as in File Explorer."""
import ctypes
import os
import uuid
from ctypes import wintypes

from PIL import Image

ole32, shell32, gdi32 = ctypes.WinDLL("ole32"), ctypes.WinDLL("shell32"), ctypes.WinDLL("gdi32")
FACTORY = uuid.UUID("bcc18b79-ba16-442f-80c4-8a59c30c463b").bytes_le  # IShellItemImageFactory
THUMBNAIL_ONLY = 0x8  # else Windows answers with the icon of the video player


class _Bitmap(ctypes.Structure):
    _fields_ = [("type", wintypes.LONG), ("width", wintypes.LONG), ("height", wintypes.LONG), ("stride", wintypes.LONG),
                ("planes", wintypes.WORD), ("depth", wintypes.WORD), ("bits", ctypes.c_void_p)]


class _Header(ctypes.Structure):
    _fields_ = [("size", wintypes.DWORD), ("width", wintypes.LONG), ("height", wintypes.LONG), ("planes", wintypes.WORD),
                ("depth", wintypes.WORD), ("compression", wintypes.DWORD), ("image", wintypes.DWORD),
                ("x", wintypes.LONG), ("y", wintypes.LONG), ("used", wintypes.DWORD), ("important", wintypes.DWORD)]


shell32.SHCreateItemFromParsingName.argtypes = [wintypes.LPCWSTR, ctypes.c_void_p, ctypes.c_char_p,
                                                ctypes.POINTER(ctypes.c_void_p)]
gdi32.GetObjectW.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p]
gdi32.CreateCompatibleDC.restype = wintypes.HDC
gdi32.CreateCompatibleDC.argtypes = [wintypes.HDC]
gdi32.DeleteDC.argtypes = [wintypes.HDC]
gdi32.DeleteObject.argtypes = [wintypes.HANDLE]
gdi32.GetDIBits.argtypes = [wintypes.HDC, wintypes.HANDLE, wintypes.UINT, wintypes.UINT, ctypes.c_void_p,
                            ctypes.c_void_p, wintypes.UINT]
_get_image = ctypes.WINFUNCTYPE(ctypes.c_long, wintypes.SIZE, ctypes.c_int, ctypes.POINTER(wintypes.HANDLE))(
    3, "GetImage")
_release = ctypes.WINFUNCTYPE(ctypes.c_ulong)(2, "Release")


def _check(result, what):
    if result < 0:
        raise OSError(f"{what}: 0x{result & 0xffffffff:08x}")


def video_frame(path, size):
    """A picture at most size pixels wide and high. OSError when Windows can't read the video."""
    started = ole32.CoInitializeEx(None, 0) >= 0
    try:
        item, bitmap = ctypes.c_void_p(), wintypes.HANDLE()
        _check(shell32.SHCreateItemFromParsingName(os.path.abspath(path), None, FACTORY, ctypes.byref(item)), "Open")
        try:
            _check(_get_image(item, wintypes.SIZE(size, size), THUMBNAIL_ONLY, ctypes.byref(bitmap)), "Thumbnail")
        finally:
            _release(item)
        try:
            return _to_image(bitmap)
        finally:
            gdi32.DeleteObject(bitmap)
    finally:
        if started:
            ole32.CoUninitialize()


def _to_image(bitmap):
    info = _Bitmap()
    if not gdi32.GetObjectW(bitmap, ctypes.sizeof(info), ctypes.byref(info)):
        raise OSError("Empty thumbnail")
    width, height = info.width, abs(info.height)
    header = _Header(size=ctypes.sizeof(_Header), width=width, height=-height, planes=1, depth=32)
    data = ctypes.create_string_buffer(width * height * 4)
    dc = gdi32.CreateCompatibleDC(None)
    try:
        if gdi32.GetDIBits(dc, bitmap, 0, height, data, ctypes.byref(header), 0) != height:
            raise OSError("Unreadable thumbnail")
    finally:
        gdi32.DeleteDC(dc)
    return Image.frombuffer("RGB", (width, height), data, "raw", "BGRX", 0, 1).copy()
