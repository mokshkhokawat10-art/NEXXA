"""Desktop control: open and close a fixed set of applications, and open a URL.

Security model - the model is never trusted with anything executable:

* No shell, ever. Everything runs through `subprocess` with an argv list and
  `shell=False`, so there is nothing for a quoted string to break out of.
* The model may only name a **key** from `APPS` below. It cannot supply a
  path, a command line or arguments. An unknown key is refused, not guessed.
* Executables are resolved only from hardcoded candidate paths, the registry's
  `App Paths` entry for the allowlisted image name, or a hardcoded Store AUMID.
  A resolved path must exist and still carry the expected filename.
* `open_url` accepts http/https only, so `file:`, `data:`, `javascript:` and
  every custom protocol handler are refused. The URL is passed as a single
  argv item to an allowlisted browser, never to a shell.
* Closing posts WM_CLOSE to the app's own windows - what clicking the X does.
  Nothing is killed and no process is spawned, so an app with unsaved work
  keeps it and stays open, and we verify and report that honestly.

Adding an application means adding an entry here - there is deliberately no
way to reach anything that is not in this file.
"""

from __future__ import annotations

import asyncio
import ctypes
import logging
import os
import re
import subprocess
import sys
import time
from ctypes import wintypes
from dataclasses import dataclass
from urllib.parse import urlsplit, urlunsplit

from .registry import register

log = logging.getLogger(__name__)

IS_WINDOWS = sys.platform == "win32"

# Detached, no console, no inherited handles.
_SPAWN: dict = {"close_fds": True, "stdin": subprocess.DEVNULL,
                "stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL}
if IS_WINDOWS:
    _SPAWN["creationflags"] = subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP

_WINDIR = os.environ.get("WINDIR", r"C:\Windows")
_SYSTEM32 = os.path.join(_WINDIR, "System32")
_PROGRAM_FILES = os.environ.get("ProgramFiles", r"C:\Program Files")
_PROGRAM_FILES_X86 = os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")
_LOCALAPPDATA = os.environ.get("LOCALAPPDATA", "")
_APPDATA = os.environ.get("APPDATA", "")


@dataclass(frozen=True)
class App:
    """One allowlisted application. Every field is a constant from this file."""

    label: str                              # spoken name
    exe: str                                # image name, also the App Paths key
    paths: tuple[str, ...] = ()             # candidate absolute paths
    aumid: str | None = None                # Store-app fallback
    processes: tuple[str, ...] = ()         # image names to close (defaults to `exe`)
    closer: str = "app-windows"             # or "explorer-windows"

    def close_targets(self) -> tuple[str, ...]:
        return self.processes or (self.exe,)


# ---- THE ALLOWLIST -------------------------------------------------------
# Nothing outside this mapping can be launched or closed.

APPS: dict[str, App] = {
    "chrome": App(
        label="Google Chrome", exe="chrome.exe",
        paths=(os.path.join(_PROGRAM_FILES, "Google", "Chrome", "Application", "chrome.exe"),
               os.path.join(_PROGRAM_FILES_X86, "Google", "Chrome", "Application", "chrome.exe"),
               os.path.join(_LOCALAPPDATA, "Google", "Chrome", "Application", "chrome.exe")),
    ),
    "edge": App(
        label="Microsoft Edge", exe="msedge.exe",
        paths=(os.path.join(_PROGRAM_FILES_X86, "Microsoft", "Edge", "Application", "msedge.exe"),
               os.path.join(_PROGRAM_FILES, "Microsoft", "Edge", "Application", "msedge.exe")),
    ),
    "vscode": App(
        label="Visual Studio Code", exe="Code.exe",
        paths=(os.path.join(_LOCALAPPDATA, "Programs", "Microsoft VS Code", "Code.exe"),
               os.path.join(_PROGRAM_FILES, "Microsoft VS Code", "Code.exe")),
    ),
    "calculator": App(
        label="Calculator", exe="calc.exe",
        paths=(os.path.join(_SYSTEM32, "calc.exe"),),
        aumid="Microsoft.WindowsCalculator_8wekyb3d8bbwe!App",
        processes=("CalculatorApp.exe", "Calculator.exe", "calc.exe"),
    ),
    "notepad": App(
        label="Notepad", exe="notepad.exe",
        paths=(os.path.join(_SYSTEM32, "notepad.exe"),),
        aumid="Microsoft.WindowsNotepad_8wekyb3d8bbwe!App",
        processes=("Notepad.exe",),
    ),
    "spotify": App(
        label="Spotify", exe="Spotify.exe",
        paths=(os.path.join(_APPDATA, "Spotify", "Spotify.exe"),),
        aumid="SpotifyAB.SpotifyMusic_zpdnekdrzrea0!Spotify",
    ),
    "file_explorer": App(
        label="File Explorer", exe="explorer.exe",
        paths=(os.path.join(_WINDIR, "explorer.exe"),),
        # explorer.exe is also the shell: it owns the desktop and taskbar.
        # Match on window class so only file-browser windows are ever closed.
        closer="explorer-windows",
    ),
}

#: Spoken variants the model might echo back instead of the key.
_ALIASES = {
    "google chrome": "chrome", "chrome browser": "chrome",
    "microsoft edge": "edge", "edge browser": "edge",
    "vs code": "vscode", "visual studio code": "vscode", "code": "vscode",
    "calc": "calculator", "windows calculator": "calculator",
    "note pad": "notepad",
    "spotify music": "spotify",
    "explorer": "file_explorer", "file explorer": "file_explorer",
    "windows explorer": "file_explorer", "files": "file_explorer",
}

APP_KEYS = sorted(APPS)
BROWSER_KEYS = ["chrome", "edge"]

_APP_PARAM = {
    "type": "string",
    "enum": APP_KEYS,
    "description": "Which allowlisted application: " + ", ".join(APP_KEYS),
}


def _resolve_key(raw: str | None) -> tuple[str | None, str | None]:
    """Map whatever the model said to an allowlist key, or explain the refusal."""
    name = re.sub(r"[\s_-]+", " ", str(raw or "").strip().lower())
    key = name.replace(" ", "_")
    if key in APPS:
        return key, None
    if name in _ALIASES:
        return _ALIASES[name], None
    return None, f"{raw!r} is not an allowed application. Allowed: {', '.join(APP_KEYS)}."


# ---- launching -----------------------------------------------------------

def _from_app_paths(exe: str) -> str | None:
    """The registry's canonical location for an allowlisted image name."""
    if not IS_WINDOWS:
        return None
    import winreg

    sub = r"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths" + "\\" + exe
    for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        try:
            with winreg.OpenKey(hive, sub) as key:
                path = winreg.QueryValueEx(key, None)[0]
        except OSError:
            continue
        path = os.path.expandvars(str(path)).strip('"')
        # Defence in depth: the registry must still point at the exe we asked for.
        if os.path.basename(path).lower() == exe.lower() and os.path.isfile(path):
            return path
    return None


def _resolve_exe(app: App) -> str | None:
    for path in app.paths:
        path = os.path.expandvars(path)
        if path and os.path.isfile(path):
            return path
    return _from_app_paths(app.exe)


def _launch(argv: list[str]) -> None:
    log.info("Launching %s", argv)
    subprocess.Popen(argv, **_SPAWN)  # noqa: S603 - argv list, shell=False, allowlisted


def _open_app(app: App, key: str) -> dict:
    exe = _resolve_exe(app)
    if exe:
        _launch([exe])
        return {"ok": True, "opened": app.label, "app": key, "path": exe}
    if app.aumid:
        # Store app: hand a fixed AUMID to Explorer's AppsFolder.
        _launch([os.path.join(_WINDIR, "explorer.exe"), "shell:AppsFolder" + "\\" + app.aumid])
        return {"ok": True, "opened": app.label, "app": key, "via": "store"}
    return {"ok": False, "error": app.label + " does not appear to be installed."}


# ---- closing -------------------------------------------------------------
#
# Closing posts WM_CLOSE to the app's own top-level windows - exactly what
# clicking the X does. Nothing is killed, so unsaved work still prompts, and
# no process is spawned to do it. The result is then verified by looking for
# the windows again rather than trusting a return code.

_WM_CLOSE = 0x0010
_EXPLORER_CLASSES = {"CabinetWClass", "ExploreWClass"}
# A Store app's frame belongs to ApplicationFrameHost; the app itself owns the
# CoreWindow inside it, so that child decides which process the frame is for.
_UWP_FRAME = "ApplicationFrameWindow"
_UWP_CORE = "Windows.UI.Core.CoreWindow"
_PROCESS_QUERY_LIMITED_INFORMATION = 0x1000

if IS_WINDOWS:
    _user32 = ctypes.WinDLL("user32", use_last_error=True)
    _kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    _WNDENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    _user32.EnumWindows.argtypes = [_WNDENUMPROC, wintypes.LPARAM]
    _user32.EnumChildWindows.argtypes = [wintypes.HWND, _WNDENUMPROC, wintypes.LPARAM]
    _user32.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    _user32.IsWindowVisible.argtypes = [wintypes.HWND]
    _user32.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
    _user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    _kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    _kernel32.OpenProcess.restype = wintypes.HANDLE
    _kernel32.QueryFullProcessImageNameW.argtypes = [
        wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD)]
    _kernel32.QueryFullProcessImageNameW.restype = wintypes.BOOL
    _kernel32.CloseHandle.argtypes = [wintypes.HANDLE]


def _class_of(hwnd) -> str:
    buf = ctypes.create_unicode_buffer(128)
    _user32.GetClassNameW(hwnd, buf, 128)
    return buf.value


def _pid_of(hwnd) -> int:
    pid = wintypes.DWORD()
    _user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    return pid.value


def _image_of(pid: int) -> str:
    handle = _kernel32.OpenProcess(_PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not handle:
        return ""
    try:
        size = wintypes.DWORD(260)
        buf = ctypes.create_unicode_buffer(size.value)
        if _kernel32.QueryFullProcessImageNameW(handle, 0, buf, ctypes.byref(size)):
            return os.path.basename(buf.value)
    finally:
        _kernel32.CloseHandle(handle)
    return ""


def _owning_image(hwnd, cls: str) -> str:
    """The image name the window really belongs to, seeing through a UWP frame."""
    if cls != _UWP_FRAME:
        return _image_of(_pid_of(hwnd))
    inner: list[int] = []

    @_WNDENUMPROC
    def visit_child(child, _lparam):
        if _class_of(child) == _UWP_CORE:
            inner.append(_pid_of(child))
            return False
        return True

    _user32.EnumChildWindows(hwnd, visit_child, 0)
    return _image_of(inner[0]) if inner else _image_of(_pid_of(hwnd))


def _windows_for(app: App) -> list[int]:
    """Visible top-level windows belonging to this allowlisted app."""
    wanted = {name.lower() for name in app.close_targets()}
    hits: list[int] = []

    @_WNDENUMPROC
    def visit(hwnd, _lparam):
        if not _user32.IsWindowVisible(hwnd):
            return True
        cls = _class_of(hwnd)
        if cls == _UWP_CORE:
            # A Store app's inner surface. It belongs to the app process, but
            # closing it does nothing and it outlives the frame while Windows
            # keeps the app suspended - so only ever act on the frame.
            return True
        if app.closer == "explorer-windows":
            # Only file-browser windows: never Progman or Shell_TrayWnd, which
            # are the desktop and taskbar and are also owned by explorer.exe.
            if cls in _EXPLORER_CLASSES:
                hits.append(hwnd)
        elif _owning_image(hwnd, cls).lower() in wanted:
            hits.append(hwnd)
        return True

    _user32.EnumWindows(visit, 0)
    return hits


def _close_app(app: App, key: str) -> dict:
    targets = _windows_for(app)
    if not targets:
        return {"ok": False, "app": key, "error": app.label + " does not appear to be running."}

    for hwnd in targets:
        _user32.PostMessageW(hwnd, _WM_CLOSE, 0, 0)

    # Verify rather than assume: poll until the windows are actually gone.
    remaining = targets
    for _ in range(20):
        time.sleep(0.25)
        remaining = _windows_for(app)
        if not remaining:
            break
    if remaining:
        return {"ok": False, "app": key, "windows_left": len(remaining),
                "error": app.label + " did not close - it may be asking about unsaved work."}
    return {"ok": True, "closed": app.label, "app": key, "windows_closed": len(targets)}


# ---- URLs ----------------------------------------------------------------

_URL_MAX = 2048
_SCHEME_RE = re.compile(r"^[A-Za-z][A-Za-z0-9+.\-]*:")
_HTTP_RE = re.compile(r"^https?://", re.IGNORECASE)
_BANNED_CHARS = set('<>"{}|\\^`') | {"\x7f", " "}


def _clean_url(raw: str | None) -> tuple[str | None, str | None]:
    """Return a safe http(s) URL, or a reason it was refused."""
    url = str(raw or "").strip().strip("\"'")
    if not url:
        return None, "No URL was given."
    if len(url) > _URL_MAX:
        return None, "That URL is too long."
    if any(ord(ch) < 0x20 or ch in _BANNED_CHARS for ch in url):
        return None, "That URL contains characters that are not allowed."
    if url.startswith("-"):
        return None, "That does not look like a URL."

    if url.startswith("//"):
        url = "https:" + url
    elif not _HTTP_RE.match(url):
        if _SCHEME_RE.match(url):
            # Some other scheme: file:, data:, javascript:, ms-settings: ...
            return None, "Only http and https links can be opened."
        url = "https://" + url

    parts = urlsplit(url)
    if parts.scheme.lower() not in ("http", "https"):
        return None, "Only http and https links can be opened."
    if not parts.hostname or "." not in parts.hostname.strip("."):
        return None, "That URL has no valid host."
    return urlunsplit(parts), None


# ---- tools ---------------------------------------------------------------

_UNSUPPORTED = {"ok": False, "error": "Desktop control is only available on Windows."}


@register(
    "open_application",
    "Open one of the applications NEXXA is allowed to control on the user's "
    "Windows desktop. Only the listed applications can be opened; there is no "
    "way to run anything else.",
    {"type": "object", "properties": {"app": _APP_PARAM}, "required": ["app"]},
)
async def open_application(app: str | None = None) -> dict:
    if not IS_WINDOWS:
        return _UNSUPPORTED
    key, why = _resolve_key(app)
    if why:
        return {"ok": False, "error": why}
    return await asyncio.to_thread(_open_app, APPS[key], key)


@register(
    "close_application",
    "Close one of the applications NEXXA is allowed to control. This asks the "
    "application to close normally, so anything with unsaved work may prompt "
    "the user instead of closing.",
    {"type": "object", "properties": {"app": _APP_PARAM}, "required": ["app"]},
)
async def close_application(app: str | None = None) -> dict:
    if not IS_WINDOWS:
        return _UNSUPPORTED
    key, why = _resolve_key(app)
    if why:
        return {"ok": False, "error": why}
    return await asyncio.to_thread(_close_app, APPS[key], key)


@register(
    "open_url",
    "Open a web page in the user's browser. Use this for requests like 'open "
    "YouTube' or 'go to the BBC website'. Only http and https links work.",
    {
        "type": "object",
        "properties": {
            "url": {"type": "string",
                    "description": "The page to open, for example 'https://youtube.com'."},
            "browser": {"type": "string", "enum": BROWSER_KEYS,
                        "description": "Optional. Omit to use the default browser."},
        },
        "required": ["url"],
    },
)
async def open_url(url: str | None = None, browser: str | None = None) -> dict:
    if not IS_WINDOWS:
        return _UNSUPPORTED
    clean, why = _clean_url(url)
    if why:
        return {"ok": False, "error": why}

    if browser:
        key, bad = _resolve_key(browser)
        if bad or key not in BROWSER_KEYS:
            return {"ok": False, "error": "Browser must be one of: " + ", ".join(BROWSER_KEYS) + "."}
        exe = await asyncio.to_thread(_resolve_exe, APPS[key])
        if not exe:
            return {"ok": False, "error": APPS[key].label + " does not appear to be installed."}
        await asyncio.to_thread(_launch, [exe, clean])
        return {"ok": True, "opened": clean, "browser": APPS[key].label}

    # Default browser, via the shell's http(s) handler. The scheme is already
    # known-good, so this cannot reach a non-web protocol handler.
    await asyncio.to_thread(os.startfile, clean)  # noqa: S606 - validated http(s) only
    return {"ok": True, "opened": clean, "browser": "default"}
