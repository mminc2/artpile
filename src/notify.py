"""Small Windows helpers: a notification, the usable screen area and the free space on a drive."""
import ctypes
import os
import shutil
from ctypes import wintypes

user32, shell32 = ctypes.windll.user32, ctypes.windll.shell32
user32.LoadImageW.restype = wintypes.HANDLE
user32.LoadImageW.argtypes = [wintypes.HINSTANCE, wintypes.LPCWSTR, wintypes.UINT, ctypes.c_int, ctypes.c_int, wintypes.UINT]
user32.GetForegroundWindow.restype = wintypes.HWND
user32.DestroyIcon.argtypes = [wintypes.HICON]  # can be larger than the usual number


class _IconData(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.DWORD), ("hWnd", wintypes.HWND), ("uID", wintypes.UINT), ("uFlags", wintypes.UINT),
                ("uCallbackMessage", wintypes.UINT), ("hIcon", wintypes.HICON), ("szTip", wintypes.WCHAR * 128),
                ("dwState", wintypes.DWORD), ("dwStateMask", wintypes.DWORD), ("szInfo", wintypes.WCHAR * 256),
                ("uVersion", wintypes.UINT), ("szInfoTitle", wintypes.WCHAR * 64), ("dwInfoFlags", wintypes.DWORD),
                ("guidItem", ctypes.c_byte * 16), ("hBalloonIcon", wintypes.HICON)]


class _MonitorInfo(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.DWORD), ("rcMonitor", wintypes.RECT), ("rcWork", wintypes.RECT), ("dwFlags", wintypes.DWORD)]


user32.MonitorFromWindow.restype = wintypes.HANDLE
user32.MonitorFromWindow.argtypes = [wintypes.HWND, wintypes.DWORD]
user32.GetMonitorInfoW.argtypes = [wintypes.HANDLE, ctypes.POINTER(_MonitorInfo)]


def work_area(hwnd):
    """The screen a window is on, without the taskbar: left, top, width, height."""
    info = _MonitorInfo(cbSize=ctypes.sizeof(_MonitorInfo))
    user32.GetMonitorInfoW(user32.MonitorFromWindow(hwnd, 2), ctypes.byref(info))
    r = info.rcWork
    return r.left, r.top, r.right - r.left, r.bottom - r.top


def in_front(hwnd):
    return user32.GetForegroundWindow() == hwnd


def show(hwnd, icon_path, title, text):
    """Shows a Windows notification. Call hide() with the result later."""
    data = _IconData(cbSize=ctypes.sizeof(_IconData), hWnd=hwnd, uID=1, uFlags=0x2 | 0x4 | 0x10)
    data.hIcon = data.hBalloonIcon = user32.LoadImageW(None, icon_path, 1, 0, 0, 0x10 | 0x40)
    data.szTip, data.szInfoTitle, data.szInfo = "Artpile", title[:63], text[:255]
    data.dwInfoFlags = 0x4 | 0x20  # our own icon, large
    return data if shell32.Shell_NotifyIconW(0, ctypes.byref(data)) else None


def hide(data):
    shell32.Shell_NotifyIconW(2, ctypes.byref(data))
    if data.hIcon:
        user32.DestroyIcon(data.hIcon)


def free_space(folder):
    """Free bytes on the drive that holds the folder, or None if unknown."""
    folder = os.path.abspath(folder)
    while not os.path.isdir(folder):
        parent = os.path.dirname(folder)
        if parent == folder:
            return None
        folder = parent
    try:
        return shutil.disk_usage(folder).free
    except OSError:
        return None
