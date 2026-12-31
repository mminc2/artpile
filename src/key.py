"""The person's own Civitai API key, which is optional. It only goes to Civitai's API, never to other servers or the log."""
import base64
import ctypes
from ctypes import wintypes

HOSTS = ("civitai.com", "www.civitai.com")
now = ""  # the key in use


def sign(request):
    """For httpx: adds the key to questions for Civitai's API. Pictures and redirects to other places go without."""
    if now and request.url.scheme == "https" and request.url.host in HOSTS and request.url.path.startswith("/api/"):
        request.headers["Authorization"] = f"Bearer {now}"
    return request


def clean(text):
    """A key as it was pasted, or "" when it can't be one."""
    text = text.strip()
    return text if text.isascii() and text.isalnum() and len(text) <= 200 else ""


class _Blob(ctypes.Structure):
    _fields_ = [("size", wintypes.DWORD), ("data", ctypes.POINTER(ctypes.c_char))]


def _windows(name, data):
    """Windows encrypts for this user on this computer only."""
    crypt, kernel = ctypes.WinDLL("crypt32"), ctypes.WinDLL("kernel32")
    kernel.LocalFree.argtypes = [ctypes.c_void_p]
    out, held = _Blob(), ctypes.create_string_buffer(data, len(data))
    if not getattr(crypt, name)(ctypes.byref(_Blob(len(data), held)), None, None, None, None, 1, ctypes.byref(out)):
        return b""
    try:
        return ctypes.string_at(out.data, out.size)
    finally:
        kernel.LocalFree(out.data)


def lock(text):
    """The key as it is kept in the settings."""
    return base64.b64encode(_windows("CryptProtectData", text.encode())).decode() if text else ""


def unlock(kept):
    """The key from the settings, "" when they come from another computer."""
    try:
        return clean(_windows("CryptUnprotectData", base64.b64decode(kept, validate=True)).decode()) if kept else ""
    except (ValueError, TypeError):
        return ""
