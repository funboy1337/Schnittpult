"""Alle Unterschiede zwischen Linux, Windows und macOS an einer Stelle.

Die Pfad-Funktionen arbeiten auch mit PureWindowsPath bzw. Windows-Pfaden als Text, damit sie sich
unter Linux testen lassen (siehe tests/test_windows.py). Für macOS gibt es dafür den Schalter mac=.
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
import unicodedata
import urllib.parse
from http.server import ThreadingHTTPServer
from pathlib import Path, PureWindowsPath

WINDOWS = sys.platform == "win32"
MAC = sys.platform == "darwin"
HIER = Path(__file__).resolve().parent


# ------------------------------------------------------------ Ordner des Programms

def konfig_ordner(umgebung=os.environ, heim=None, windows=WINDOWS, mac=MAC):
    """Einstellungen: ~/.config/schnittpult, %APPDATA%\\Schnittpult bzw. ~/Library/Application Support/Schnittpult"""
    heim = heim or Path.home()
    if mac:
        return heim / "Library" / "Application Support" / "Schnittpult"
    if windows:
        return type(heim)(umgebung.get("APPDATA") or heim / "AppData" / "Roaming") / "Schnittpult"
    return type(heim)(umgebung.get("XDG_CONFIG_HOME") or heim / ".config") / "schnittpult"


def daten_ordner(umgebung=os.environ, heim=None, windows=WINDOWS, mac=MAC):
    """Webprofil, Updates, Sicherungen: ~/.local/share/schnittpult, %LOCALAPPDATA%\\Schnittpult
    bzw. ~/Library/Application Support/Schnittpult (dort zusammen mit den Einstellungen)"""
    heim = heim or Path.home()
    if mac:
        return heim / "Library" / "Application Support" / "Schnittpult"
    if windows:
        return type(heim)(umgebung.get("LOCALAPPDATA") or heim / "AppData" / "Local") / "Schnittpult"
    return type(heim)(umgebung.get("XDG_DATA_HOME") or heim / ".local" / "share") / "schnittpult"


# ------------------------------------------------------------ Pfade in Projektdateien

def nfc(text: str) -> str:
    """macOS liefert Umlaute oft zerlegt (NFD: a + ¨), Windows und Linux zusammengesetzt (NFC).
    Gespeichert und verglichen wird immer NFC; Dateien auf der Platte werden nie umbenannt."""
    return unicodedata.normalize("NFC", text)


def projekt_pfad(p, wurzel) -> str:
    """Pfad, wie er in Projektdateien steht: relativ zum Projektordner, immer mit „/“, Umlaute als NFC.

    Ausnahme unter Windows: Liegt die Datei auf einem anderen Laufwerk, gibt es keinen relativen Pfad.
    Dann wird der volle Pfad gespeichert (D:/Material/…).
    """
    if not isinstance(p, PureWindowsPath):
        return nfc(posixpath.relpath(str(p), str(wurzel)))
    try:
        return nfc(ntpath.relpath(str(p), str(wurzel)).replace("\\", "/"))
    except ValueError:
        return nfc(p.as_posix())


def schraegstriche(pfad: str, windows=WINDOWS) -> str:
    """Von Hand eingetragene Windows-Pfade vereinheitlichen. Unter Linux ist „\\“ ein erlaubtes Zeichen."""
    return pfad.replace("\\", "/") if windows else pfad


def im_projekt(wurzel: Path, eintrag: str, windows=WINDOWS) -> Path:
    """Gespeicherten Pfad auflösen; unter Linux auch, wenn er noch mit „\\“ gespeichert wurde,
    und wenn der Name auf der Platte anders normalisiert ist (NFD vom Mac, NFC von Windows)."""
    p = wurzel / eintrag
    if not windows and "\\" in eintrag and not p.exists():
        p = wurzel / eintrag.replace("\\", "/")
    if not p.exists():
        p = auf_platte(p)
    return p.resolve()


def auf_platte(p: Path) -> Path:
    """Sucht jeden Teil des Pfads so, wie er wirklich auf der Platte heißt (gleiches NFC). Sonst p unverändert."""
    teile = p.parts
    if not teile:
        return p
    jetzt = Path(teile[0])
    for teil in teile[1:]:
        kandidat = jetzt / teil
        if teil in (".", "..") or kandidat.exists():
            jetzt = kandidat
            continue
        try:
            treffer = next((n for n in os.listdir(jetzt) if nfc(n) == nfc(teil)), None)
        except OSError:
            treffer = None
        if treffer is None:
            return p
        jetzt = jetzt / treffer
    return jetzt


def vergleichspfad(pfad: str, windows=WINDOWS, mac=MAC) -> str:
    """Zum Vergleichen zweier gespeicherter Pfade. Windows und macOS unterscheiden Groß/klein normalerweise nicht;
    „\\“ ist nur unter Windows ein Trennzeichen."""
    pfad = nfc(pfad)
    if windows:
        return posixpath.normpath(pfad.replace("\\", "/")).lower()
    return posixpath.normpath(pfad).lower() if mac else os.path.normpath(pfad)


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

# Nur online vorhandene Dateien (iCloud, Dropbox, OneDrive …): Lesen würde sie herunterladen
SF_DATALESS = 0x40000000  # macOS, st_flags
WIN_NUR_ONLINE = 0x00400000 | 0x00040000  # RECALL_ON_DATA_ACCESS | RECALL_ON_OPEN, st_file_attributes


def nur_online(p, st=None) -> bool:
    try:
        st = st or os.stat(p)
    except OSError:
        return False
    return bool(getattr(st, "st_flags", 0) & SF_DATALESS or getattr(st, "st_file_attributes", 0) & WIN_NUR_ONLINE)


def text_lesen(p: Path) -> str:
    """UTF-8 mit oder ohne BOM (Windows-Editor), CRLF wird zu LF."""
    return p.read_text("utf-8-sig")


def ersetzen(quelle: Path, ziel: Path, windows=WINDOWS, frist=3.0, behalten=False):
    """os.replace, aber unter Windows mit Geduld: Virenscanner, Cloud-Sync oder ein Player halten
    Dateien oft kurz offen, dann scheitert das Ersetzen mit PermissionError.
    Danach wird die Quelle gelöscht, sie ist sonst immer eine Zwischendatei. behalten: Sie ist das Original und bleibt."""
    ende, pause = time.monotonic() + frist, 0.02
    while True:
        try:
            return os.replace(quelle, ziel)
        except PermissionError:
            if not windows or time.monotonic() > ende:
                if not behalten:
                    Path(quelle).unlink(missing_ok=True)
                raise
            time.sleep(pause)
            pause = min(pause * 2, 0.4)


def entfernen(p: Path, windows=WINDOWS, frist=3.0):
    """Löschen, unter Windows mit derselben Geduld wie beim Ersetzen."""
    ende = time.monotonic() + frist
    while True:
        try:
            return os.unlink(p)
        except PermissionError:
            if not windows or time.monotonic() > ende:
                raise
            time.sleep(0.05)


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


def im_ordner_zeigen(p: Path) -> bool:
    """Öffnet den Dateimanager mit der ausgewählten Datei. False: hat nicht geklappt, dann zeigt der Aufrufer nur den Ordner."""
    try:
        if WINDOWS:  # explorer.exe meldet auch bei Erfolg 1
            subprocess.Popen(f'explorer /select,"{p}"')
            return True
        if MAC:
            return subprocess.run(["open", "-R", str(p)], timeout=10).returncode == 0
        uri = datei_uri(str(p)).replace(",", "%2C")
        return subprocess.run(["dbus-send", "--session", "--print-reply", "--reply-timeout=4000", "--dest=org.freedesktop.FileManager1",
                               "/org/freedesktop/FileManager1", "org.freedesktop.FileManager1.ShowItems", f"array:string:{uri}", "string:"],
                              capture_output=True, timeout=6).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def prozess_optionen(windows=WINDOWS) -> dict:
    """Ohne DEVNULL liest ffmpeg die Eingabe des Schnittpults mit (etwa das Terminal, aus dem es gestartet wurde).
    Ohne CREATE_NO_WINDOW blitzt unter Windows bei jedem ffmpeg-Aufruf ein Konsolenfenster auf."""
    aus = {"stdin": subprocess.DEVNULL}
    if windows:
        aus["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
    return aus


class LokalerServer(ThreadingHTTPServer):
    daemon_threads = True
    # SO_REUSEADDR heißt unter Windows: Zwei Programme dürfen denselben Port gleichzeitig belegen.
    allow_reuse_address = not WINDOWS

    def server_bind(self):
        if WINDOWS:
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()
