"""The few user32 calls Qt has no API for."""

from __future__ import annotations

import ctypes
import uuid
from collections.abc import Callable
from ctypes import wintypes
from typing import SupportsInt

from PyQt6.QtCore import QAbstractNativeEventFilter

from subglass.contracts.models import HealthCallback, PipelineHealthEvent, ignore_health

GWL_EXSTYLE = -20
WS_EX_TRANSPARENT = 0x00000020
WS_EX_TOOLWINDOW = 0x00000080
WS_EX_LAYERED = 0x00080000
WS_EX_NOACTIVATE = 0x08000000
HWND_TOPMOST = -1
SWP_NOSIZE, SWP_NOMOVE, SWP_NOACTIVATE, SWP_FRAMECHANGED = 0x0001, 0x0002, 0x0010, 0x0020
WM_HOTKEY = 0x0312
_MODIFIERS = {"alt": 0x1, "ctrl": 0x2, "shift": 0x4, "win": 0x8}
_MOD_NOREPEAT = 0x4000
_DPI_PER_MONITOR_AWARE_V2 = -4
_ERROR_ALREADY_EXISTS = 183
WDA_NONE, WDA_EXCLUDEFROMCAPTURE = 0x00, 0x11

kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
user32 = ctypes.WinDLL("user32", use_last_error=True)
shell32 = ctypes.WinDLL("shell32")
user32.GetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int]
user32.GetWindowLongPtrW.restype = ctypes.c_ssize_t
user32.SetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_ssize_t]
user32.SetWindowLongPtrW.restype = ctypes.c_ssize_t
user32.SetWindowPos.argtypes = [wintypes.HWND, wintypes.HWND, *[ctypes.c_int] * 4, wintypes.UINT]
user32.RegisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int, wintypes.UINT, wintypes.UINT]
user32.SetWindowDisplayAffinity.argtypes = [wintypes.HWND, wintypes.DWORD]
user32.GetWindowDisplayAffinity.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
user32.SetProcessDpiAwarenessContext.argtypes = [ctypes.c_void_p]
shell32.SHGetPropertyStoreForWindow.argtypes = [wintypes.HWND, ctypes.c_char_p, ctypes.c_void_p]
shell32.SHGetPropertyStoreForWindow.restype = ctypes.HRESULT


_APP_ID = "SubGlass.Desktop"
_OPEN_PANEL = "SubGlass.open-controls"
kernel32.CreateEventW.restype = wintypes.HANDLE
kernel32.SetEvent.argtypes = [wintypes.HANDLE]
kernel32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
_panel_event = kernel32.CreateEventW(None, False, False, _OPEN_PANEL)


def request_panel() -> None:
    """Ask the SubGlass that already runs to show its panel."""
    kernel32.SetEvent(_panel_event)


def panel_requested() -> bool:
    """Has somebody started SubGlass again? The answer is True only once."""
    return bool(_panel_event and kernel32.WaitForSingleObject(_panel_event, 0) == 0)


def is_first_instance(name: str = "SubGlass.single-instance") -> bool:
    """Claim `name` until this process exits. False when another program already holds it."""
    kernel32.CreateMutexW(None, False, name)
    return ctypes.get_last_error() != _ERROR_ALREADY_EXISTS


def set_application_identity() -> None:
    """Without it the taskbar files the window under Python."""
    shell32.SetCurrentProcessExplicitAppUserModelID(_APP_ID)


class _PropertyKey(ctypes.Structure):
    """The name of one property that the Windows shell keeps for a window."""

    _fields_ = [("group", ctypes.c_char * 16), ("number", wintypes.DWORD)]


class _TextVariant(ctypes.Structure):
    """A PROPVARIANT that holds text."""

    _fields_ = [
        ("kind", ctypes.c_uint64),
        ("text", ctypes.c_wchar_p),
        ("unused", ctypes.c_void_p),
    ]


_VT_LPWSTR = 31
_APP_USER_MODEL = uuid.UUID("9F4C2855-9F79-4B39-A8D0-E1D42DE1D5F3").bytes_le
_IID_PROPERTY_STORE = uuid.UUID("886D8EEB-8CF2-4446-8D02-CDBA1DBDCF99").bytes_le
_property = ctypes.WINFUNCTYPE(
    ctypes.HRESULT, ctypes.POINTER(_PropertyKey), ctypes.POINTER(_TextVariant)
)
_get_property, _set_property = _property(5, "GetValue"), _property(6, "SetValue")
_release = ctypes.WINFUNCTYPE(ctypes.c_ulong)(2, "Release")


def set_taskbar_identity(hwnd: int, command: str, icon: str) -> None:
    """Pinning this window must pin SubGlass, not the bare pythonw.exe that runs it."""
    store = ctypes.c_void_p()
    shell32.SHGetPropertyStoreForWindow(hwnd, _IID_PROPERTY_STORE, ctypes.byref(store))
    # The numbers mean relaunch command, icon and name; the identity has to come last.
    for number, text in ((2, command), (3, icon), (4, "SubGlass"), (5, _APP_ID)):
        key = _PropertyKey(_APP_USER_MODEL, number)
        _set_property(store, ctypes.byref(key), ctypes.byref(_TextVariant(_VT_LPWSTR, text)))
    _release(store)


def enable_per_monitor_dpi_v2() -> None:
    """Call before QApplication exists."""
    user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(_DPI_PER_MONITOR_AWARE_V2))


def apply_overlay_styles(hwnd: int, click_through: bool) -> None:
    """Switch modes in place; Qt's setWindowFlag would destroy the HWND."""
    style = user32.GetWindowLongPtrW(hwnd, GWL_EXSTYLE) | WS_EX_LAYERED | WS_EX_TOOLWINDOW
    pass_through = WS_EX_TRANSPARENT | WS_EX_NOACTIVATE
    style = style | pass_through if click_through else style & ~pass_through
    user32.SetWindowLongPtrW(hwnd, GWL_EXSTYLE, style)
    _set_topmost(hwnd, SWP_FRAMECHANGED)


def hide_from_capture(hwnd: int, hidden: bool) -> bool:
    """Leave the window out of screenshots and screen sharing. False when Windows refuses."""
    affinity = WDA_EXCLUDEFROMCAPTURE if hidden else WDA_NONE
    return bool(user32.SetWindowDisplayAffinity(hwnd, affinity))


def is_hidden_from_capture(hwnd: int) -> bool:
    affinity = wintypes.DWORD()
    user32.GetWindowDisplayAffinity(hwnd, ctypes.byref(affinity))
    return affinity.value != WDA_NONE


def reassert_topmost(hwnd: int) -> None:
    """Put the window above others that are always on top too."""
    _set_topmost(hwnd, 0)


def _set_topmost(hwnd: int, extra_flags: int) -> None:
    flags = SWP_NOACTIVATE | SWP_NOMOVE | SWP_NOSIZE | extra_flags
    user32.SetWindowPos(hwnd, HWND_TOPMOST, 0, 0, 0, 0, flags)


def parse_hotkey(text: str) -> tuple[int, int]:
    """`"Win+Alt+S"` -> (modifier flags, virtual key)."""
    *modifiers, key = [part.strip().lower() for part in text.split("+")]
    if len(key) != 1 or not key.isalnum() or not key.isascii():
        raise ValueError(f"Hotkey must end with a letter or digit: {text!r}")
    try:
        flags = sum(_MODIFIERS[m] for m in set(modifiers))
    except KeyError as error:
        raise ValueError(f"Unknown modifier {error} in hotkey {text!r}") from None
    return flags | _MOD_NOREPEAT, ord(key.upper())


class GlobalHotkeyManager(QAbstractNativeEventFilter):
    """Install on QApplication; hotkeys arrive as WM_HOTKEY on the UI thread."""

    def __init__(self, health_callback: HealthCallback = ignore_health) -> None:
        super().__init__()
        self._health = health_callback
        self._actions: dict[int, Callable[[], None]] = {}

    def bind(self, preferred: str, key: str, action: Callable[[], None]) -> str:
        """Choose a free chord for this session without taking another app's keys."""
        options = (preferred, f"Ctrl+Alt+Shift+{key}", f"Win+Alt+Shift+{key}")
        for chord in dict.fromkeys(options):
            if "+" in chord and self.register(chord, action, report=False):
                return chord
        self._health(
            PipelineHealthEvent(
                "overlay",
                "warning",
                "HOTKEY_CONFLICT",
                f"No global shortcut available for {key}. Controls remain in the panel.",
            )
        )
        return ""

    def register(self, hotkey: str, action: Callable[[], None], *, report: bool = True) -> bool:
        """Bind one chord. False when it makes no sense or belongs to another program."""
        hotkey_id = len(self._actions) + 1
        try:
            modifiers, key = parse_hotkey(hotkey)
            registered = bool(user32.RegisterHotKey(None, hotkey_id, modifiers, key))
        except ValueError:
            registered = False
        if registered:
            self._actions[hotkey_id] = action
        elif report:
            self._health(
                PipelineHealthEvent(
                    "overlay",
                    "warning",
                    "HOTKEY_CONFLICT",
                    f"{hotkey} is unavailable; use the tray menu instead",
                )
            )
        return registered

    def unregister_all(self) -> None:
        for hotkey_id in self._actions:
            user32.UnregisterHotKey(None, hotkey_id)
        self._actions.clear()

    def nativeEventFilter(  # type: ignore[override]  # the stub wants a voidptr, 0 is one
        self, eventType: object, message: SupportsInt | None
    ) -> tuple[bool, int]:
        if message is not None and eventType == b"windows_generic_MSG":
            msg = wintypes.MSG.from_address(int(message))
            if msg.message == WM_HOTKEY and (action := self._actions.get(msg.wParam)):
                action()
                return True, 0
        return False, 0  # PyQt 6.12 dereferences this, so None crashes the process
