"""Alle Unterschiede zwischen Linux und Windows an einer Stelle.

Die Pfad-Funktionen arbeiten auch mit PureWindowsPath bzw. Windows-Pfaden als Text, damit sie sich
unter Linux testen lassen (siehe tests/test_windows.py).
"""
import mimetypes
import ntpath
import os
import posixpath
import re
import shutil
import socket
import subprocess
import sys
import time
import urllib.parse
from http.server import ThreadingHTTPServer
from pathlib import Path, PureWindowsPath

WINDOWS = sys.platform == "win32"
HIER = Path(__file__).resolve().parent


# ------------------------------------------------------------ Ordner des Programms

def konfig_ordner(umgebung=os.environ, heim=None, windows=WINDOWS):
    """Einstellungen: ~/.config/schnittpult bzw. %APPDATA%\\Schnittpult"""
    heim = heim or Path.home()
    if windows:
        return type(heim)(umgebung.get("APPDATA") or heim / "AppData" / "Roaming") / "Schnittpult"
    return type(heim)(umgebung.get("XDG_CONFIG_HOME") or heim / ".config") / "schnittpult"


def daten_ordner(umgebung=os.environ, heim=None, windows=WINDOWS):
    """Webprofil: ~/.local/share/schnittpult bzw. %LOCALAPPDATA%\\Schnittpult"""
    heim = heim or Path.home()
    if windows:
        return type(heim)(umgebung.get("LOCALAPPDATA") or heim / "AppData" / "Local") / "Schnittpult"
    return type(heim)(umgebung.get("XDG_DATA_HOME") or heim / ".local" / "share") / "schnittpult"


# ------------------------------------------------------------ Pfade in Projektdateien

def projekt_pfad(p, wurzel) -> str:
    """Pfad, wie er in Projektdateien steht: relativ zum Projektordner, immer mit „/“.

    Ausnahme unter Windows: Liegt die Datei auf einem anderen Laufwerk, gibt es keinen relativen Pfad.
    Dann wird der volle Pfad gespeichert (D:/Material/…).
    """
    if not isinstance(p, PureWindowsPath):
        return posixpath.relpath(str(p), str(wurzel))
    try:
        return ntpath.relpath(str(p), str(wurzel)).replace("\\", "/")
    except ValueError:
        return p.as_posix()


def schraegstriche(pfad: str, windows=WINDOWS) -> str:
    """Von Hand eingetragene Windows-Pfade vereinheitlichen. Unter Linux ist „\\“ ein erlaubtes Zeichen."""
    return pfad.replace("\\", "/") if windows else pfad


def im_projekt(wurzel: Path, eintrag: str, windows=WINDOWS) -> Path:
    """Gespeicherten Pfad auflösen; unter Linux auch, wenn er noch mit „\\“ gespeichert wurde."""
    p = wurzel / eintrag
    if not windows and "\\" in eintrag and not p.exists():
        p = wurzel / eintrag.replace("\\", "/")
    return p.resolve()


def vergleichspfad(pfad: str, windows=WINDOWS) -> str:
    """Zum Vergleichen zweier gespeicherter Pfade (Windows unterscheidet Groß/klein nicht)."""
    return posixpath.normpath(pfad.replace("\\", "/")).lower() if windows else os.path.normpath(pfad)


# ------------------------------------------------------------ Pfade in Exportdateien

def ist_windows_pfad(pfad: str) -> bool:
    return bool(re.match(r"[A-Za-z]:[\\/]|\\\\", pfad))


def _ohne_praefix(pfad: str) -> str:
    """Lange-Pfade-Schreibweise \\\\?\\C:\\… bzw. \\\\?\\UNC\\server\\… auf die übliche Form bringen."""
    if pfad.startswith("\\\\?\\UNC\\"):
        return "\\\\" + pfad[8:]
    return pfad[4:] if pfad.startswith("\\\\?\\") else pfad


def mlt_pfad(pfad: str) -> str:
    """Kdenlive/MLT schreibt auch unter Windows „/“: C:/Filme/a.mp4"""
    return _ohne_praefix(pfad).replace("\\", "/") if ist_windows_pfad(pfad) else pfad


def datei_uri(pfad: str) -> str:
    """/a b.mp4 → file:///a%20b.mp4 · C:\\a b.mp4 → file:///C:/a%20b.mp4 · \\\\nas\\x → file://nas/x"""
    if not ist_windows_pfad(pfad):
        return "file://" + urllib.parse.quote(pfad)
    p = mlt_pfad(pfad)
    if p.startswith("//"):
        return "file:" + urllib.parse.quote(p)
    return "file:///" + p[:2] + urllib.parse.quote(p[2:])


# ------------------------------------------------------------ Dateien

def text_lesen(p: Path) -> str:
    """UTF-8 mit oder ohne BOM (Windows-Editor), CRLF wird zu LF."""
    return p.read_text("utf-8-sig")


def ersetzen(quelle: Path, ziel: Path, windows=WINDOWS, frist=3.0):
    """os.replace, aber unter Windows mit Geduld: Virenscanner, Cloud-Sync oder ein Player halten
    Dateien oft kurz offen, dann scheitert das Ersetzen mit PermissionError."""
    ende, pause = time.monotonic() + frist, 0.02
    while True:
        try:
            return os.replace(quelle, ziel)
        except PermissionError:
            if not windows or time.monotonic() > ende:
                Path(quelle).unlink(missing_ok=True)
                raise
            time.sleep(pause)
            pause = min(pause * 2, 0.4)


def sicher_schreiben(p: Path, daten: bytes):
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(f".{p.name}.tmp{os.getpid()}")
    tmp.write_bytes(daten)
    ersetzen(tmp, p)


# Unter Windows kommen MIME-Typen aus der Registry und sind dort oft verstellt (.js als text/plain).
MIME = {
    ".html": "text/html", ".js": "text/javascript", ".css": "text/css", ".svg": "image/svg+xml",
    ".mp4": "video/mp4", ".m4v": "video/mp4", ".webm": "video/webm", ".ogv": "video/ogg", ".avi": "video/x-msvideo",
    ".mp3": "audio/mpeg", ".wav": "audio/wav", ".m4a": "audio/mp4", ".aac": "audio/aac", ".ogg": "audio/ogg",
    ".flac": "audio/flac", ".opus": "audio/ogg", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png",
    ".gif": "image/gif", ".webp": "image/webp", ".tif": "image/tiff", ".tiff": "image/tiff",
}


def mimetyp(name: str, windows=WINDOWS) -> str | None:
    if windows and os.path.splitext(name)[1].lower() in MIME:
        return MIME[os.path.splitext(name)[1].lower()]
    return mimetypes.guess_type(name)[0]


# ------------------------------------------------------------ Programme und Server

def programm_finden(name: str, ordner: Path = HIER / "ffmpeg", windows=WINDOWS) -> str | None:
    """Erst das mitgelieferte Programm (Windows-Paket), sonst das aus dem PATH."""
    eigen = ordner / (name + (".exe" if windows else ""))
    return str(eigen) if eigen.is_file() else shutil.which(name)


def prozess_optionen(windows=WINDOWS) -> dict:
    """Ohne CREATE_NO_WINDOW blitzt unter Windows bei jedem ffmpeg-Aufruf ein Konsolenfenster auf."""
    if not windows:
        return {}
    return {"creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000), "stdin": subprocess.DEVNULL}


class LokalerServer(ThreadingHTTPServer):
    daemon_threads = True
    # SO_REUSEADDR heißt unter Windows: Zwei Programme dürfen denselben Port gleichzeitig belegen.
    allow_reuse_address = not WINDOWS

    def server_bind(self):
        if WINDOWS:
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()
