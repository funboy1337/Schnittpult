"""Selbst-Aktualisierung über die GitHub-Releases. Kein Qt, keine Anmeldung, kein Token.

Ablauf: neuestes() → laden() legt das geprüfte Paket samt stand.json in den Update-Ordner → installieren()
wird erst nach dem Schließen des Fensters aufgerufen. Projekte und Einstellungen werden nie angefasst.

Die Prüfsummen stammen aus demselben Release. Sie schützen vor kaputten oder vertauschten Dateien, nicht vor
jemandem, der im Repo selbst Releases veröffentlichen darf.
"""
import hashlib
import http.client
import json
import os
import platform
import re
import shutil
import ssl
import subprocess
import sys
import tarfile
import time
import urllib.error
import urllib.request
from pathlib import Path

import plattform

REPO = "funboy1337/Schnittpult"
API = f"https://api.github.com/repos/{REPO}/releases/latest"
DOWNLOAD = f"https://github.com/{REPO}/releases/download"
ERLAUBT = ("https://",)  # nur die Tests ersetzen das durch ihren lokalen Server
SUMMEN = "SHA256SUMS"
MAX_PAKET = 1 << 30
MAX_VERSUCHE = 3
FRIST = 20


class Fehler(Exception):
    pass


# ------------------------------------------------------------ Versionen

def zahlen(text) -> tuple | None:
    """„v1.10.0“ → (1, 10, 0). Alles andere, auch Vorabversionen wie 1.3.0-beta, → None."""
    m = re.fullmatch(r"v?(\d{1,6})\.(\d{1,6})(?:\.(\d{1,6}))?", str(text), re.ASCII)
    return tuple(int(x or 0) for x in m.groups()) if m else None


def neuer(a, b) -> bool:
    a, b = zahlen(a), zahlen(b)
    return bool(a and b and a > b)


def mac_arch(maschine: str | None = None) -> str:
    """Zwei Mac-Pakete: Apple Silicon (arm64) und Intel. Unter Rosetta meldet Python x86_64, das Intel-Paket läuft dort."""
    return "arm64" if (maschine or platform.machine()) == "arm64" else "intel"


def paketname(version: str, windows=plattform.WINDOWS, mac=plattform.MAC, arch=None) -> str:
    if windows:
        return f"Schnittpult-{version}-windows-setup.exe"
    if mac:
        return f"Schnittpult-{version}-mac-{arch or mac_arch()}.dmg"
    return f"Schnittpult-{version}-linux.tar.gz"


# ------------------------------------------------------------ Netz

def _pruefe_adresse(url: str):
    if not url.startswith(ERLAUBT):
        raise Fehler("unsichere Adresse abgelehnt")


class _Umleitung(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        _pruefe_adresse(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _oeffnen(url: str):
    _pruefe_adresse(url)
    ctx = ssl.create_default_context()
    try:  # liegt der Windows-Fassung bei: dort fehlen Python oft Wurzelzertifikate, die Windows erst bei Bedarf lädt
        import certifi
        ctx.load_verify_locations(certifi.where())
    except ImportError:
        pass
    auf = urllib.request.build_opener(urllib.request.HTTPSHandler(context=ctx), _Umleitung())
    return auf.open(urllib.request.Request(url, headers={"User-Agent": "Schnittpult"}), timeout=FRIST)


def _klein(url: str) -> bytes:
    with _oeffnen(url) as a:
        daten = a.read((1 << 20) + 1)
    if len(daten) > 1 << 20:
        raise Fehler("Antwort zu groß")
    return daten


NETZFEHLER = (OSError, http.client.HTTPException, ValueError)  # URLError, SSL und Zeitüberschreitung sind OSError


def neuestes(windows=plattform.WINDOWS) -> str | None:
    """Version des neuesten vollständigen Releases oder None. 404 heißt: keines da oder Repo nicht öffentlich."""
    try:
        d = json.loads(_klein(API))
    except urllib.error.HTTPError as e:
        e.close()
        if e.code == 404:
            return None
        raise Fehler(f"GitHub antwortet mit {e.code}") from e
    except NETZFEHLER as e:
        raise Fehler("keine Verbindung zu GitHub") from e
    if not isinstance(d, dict) or d.get("draft") or d.get("prerelease"):
        return None
    marke = str(d.get("tag_name"))
    if not marke.startswith("v") or not zahlen(marke):
        return None
    namen = {a.get("name") for a in d.get("assets") or [] if isinstance(a, dict)}
    return marke[1:] if {paketname(marke[1:], windows), SUMMEN} <= namen else None


def summe(datei: Path) -> str:
    with open(datei, "rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def laden(version: str, ordner: Path, manuell=False, windows=plattform.WINDOWS) -> dict:
    """Lädt das Paket und übernimmt es nur, wenn Länge und Prüfsumme stimmen."""
    name = paketname(version, windows)
    teil = ordner / f"{name}.{os.getpid()}.part"
    try:
        ordner.mkdir(parents=True, exist_ok=True)
        text = _klein(f"{DOWNLOAD}/v{version}/{SUMMEN}").decode("utf-8")
        treffer = [m.group(1).lower() for z in text.splitlines()
                   if (m := re.fullmatch(r"([0-9a-fA-F]{64}) [ *](.+)", z.strip())) and m.group(2) == name]
        if len(treffer) != 1:
            raise Fehler("Prüfsumme fehlt")
        with _oeffnen(f"{DOWNLOAD}/v{version}/{name}") as a, open(teil, "wb") as f:
            erwartet, da = a.headers.get("Content-Length"), 0
            while block := a.read(1 << 18):
                da += len(block)
                if da > MAX_PAKET:
                    raise Fehler("Paket zu groß")
                f.write(block)
        if erwartet is not None and da != int(erwartet):
            raise Fehler("Download abgebrochen")
        if summe(teil) != treffer[0]:
            raise Fehler("Prüfsumme stimmt nicht")
        plattform.ersetzen(teil, ordner / name)
        stand = {"version": version, "datei": name, "sha256": treffer[0], "manuell": manuell, "versuche": 0}
        stand_schreiben(ordner, stand)
        return stand
    except NETZFEHLER as e:
        raise Fehler("Download nicht möglich") from e
    finally:
        _weg(teil)


# ------------------------------------------------------------ Update-Ordner

def _weg(p: Path):
    try:
        shutil.rmtree(p) if p.is_dir() else p.unlink(missing_ok=True)
    except OSError:
        pass


def stand_schreiben(ordner: Path, stand: dict):
    tmp = ordner / f"stand.{os.getpid()}.tmp"
    tmp.write_text(json.dumps(stand), "utf-8")
    plattform.ersetzen(tmp, ordner / "stand.json")


def bereit(ordner: Path, aktuell: str, windows=plattform.WINDOWS) -> dict | None:
    """Das fertig geladene Update, falls es neuer als die laufende Version ist (ohne Prüfung der Datei)."""
    try:
        s = json.loads((ordner / "stand.json").read_text("utf-8"))
        ok = (neuer(s["version"], aktuell) and s["datei"] == paketname(s["version"], windows)
              and isinstance(s["versuche"], int) and isinstance(s["sha256"], str) and (ordner / s["datei"]).is_file())
        return s if ok else None
    except (OSError, ValueError, KeyError, TypeError):
        return None


def aufraeumen(ordner: Path, aktuell: str):
    """Beim Start: eingespielte Pakete und liegengebliebene Teildownloads löschen."""
    s = bereit(ordner, aktuell)
    behalten = {"stand.json", s["datei"]} if s else set()
    for p in ordner.glob("*") if ordner.is_dir() else ():
        try:
            frisch = p.suffix in (".part", ".tmp") and time.time() - p.stat().st_mtime < 86400
        except OSError:
            continue
        if p.name not in behalten and p.suffix != ".log" and not frisch:
            _weg(p)


def suchen(ordner: Path, aktuell: str, manuell=False) -> dict | None:
    """Sucht und lädt. None: nichts Neues. Wirft Fehler."""
    version = neuestes()
    da = bereit(ordner, aktuell)
    if not version or not neuer(version, aktuell):
        return None
    if da and da["version"] == version:
        if manuell:
            da.update(manuell=True, versuche=0)
            try:
                stand_schreiben(ordner, da)
            except OSError as e:
                raise Fehler("Update-Ordner nicht beschreibbar") from e
        return da
    return laden(version, ordner, manuell)


# ------------------------------------------------------------ Einspielen

def mac_paket(programm: Path | None = None, frozen=None) -> Path | None:
    """macOS: das laufende Schnittpult.app, oder None außerhalb eines App-Pakets."""
    frozen = getattr(sys, "frozen", False) if frozen is None else frozen
    if not frozen:
        return None
    teile = Path(programm or sys.executable).resolve().parents  # …/Schnittpult.app/Contents/MacOS/Schnittpult
    return teile[2] if len(teile) > 2 and teile[2].suffix == ".app" else None


def mac_hindernis(paket: Path) -> str | None:
    """Warum sich dieses App-Paket nicht selbst austauschen kann, oder None."""
    s = paket.as_posix()
    if s.startswith("/Volumes/"):
        return "Das Schnittpult läuft direkt aus dem Disk-Image. Bitte in den Ordner „Programme“ ziehen und von dort starten."
    if "/AppTranslocation/" in s:
        return ("macOS führt das Schnittpult aus einem geschützten Zwischenordner aus. Bitte im Finder in den Ordner "
                "„Programme“ ziehen und von dort starten.")
    if not (os.access(paket.parent, os.W_OK) and os.access(paket, os.W_OK)):
        return f"Keine Schreibrechte für {paket.parent}. Updates bitte von Hand installieren."
    return None


def programmordner() -> Path | None:
    """Ordner der Installation, oder None, wenn das Programm aus dem Quellordner o. Ä. läuft."""
    if plattform.MAC:
        p = mac_paket()
        return p if p and not mac_hindernis(p) else None
    if plattform.WINDOWS:
        o = Path(sys.executable).resolve().parent
        return o if getattr(sys, "frozen", False) and (o / "unins000.exe").exists() else None
    o = plattform.daten_ordner() / "programm"
    return o if o.is_dir() and o.resolve() == plattform.HIER else None


def windows_befehl(setup: Path, pid: int, neustart: bool) -> list[str]:
    """WARTEPID und NEUSTART wertet schnittpult.iss aus. /SILENT zeigt nur den Fortschritt, damit niemand mittendrin startet."""
    return [str(setup), "/SILENT", "/NOCANCEL", "/SUPPRESSMSGBOXES", "/NORESTART", "/CURRENTUSER", f"/WARTEPID={pid}",
            f"/NEUSTART={int(neustart)}", f"/LOG={setup.parent / 'installation.log'}"]


def saubere_umgebung() -> dict:
    """Ohne die Merker von PyInstaller, sonst hielte sich das neu gestartete Programm für einen Unterprozess."""
    u = {k: v for k, v in os.environ.items() if not k.upper().startswith(("_PYI", "_MEI"))}
    if plattform.WINDOWS:
        u["PYINSTALLER_RESET_ENVIRONMENT"] = "1"
    return u


def installieren(ordner: Path, stand: dict, neustart: bool) -> bool:
    """Erst aufrufen, wenn das Fenster zu und alles gespeichert ist. Windows: läuft nach dem Programmende weiter."""
    paket = ordner / stand["datei"]
    try:
        if summe(paket) != stand["sha256"]:
            _weg(ordner / "stand.json")
            _weg(paket)
            return False
        stand_schreiben(ordner, {**stand, "versuche": stand["versuche"] + 1})
        if plattform.MAC:
            return mac_einspielen(paket, programmordner(), stand["version"], neustart, ordner)
        if plattform.WINDOWS:
            import ctypes
            ctypes.windll.kernel32.SetDllDirectoryW(None)  # PyInstaller-Einstellung nicht an den Installer vererben
            subprocess.Popen(windows_befehl(paket, os.getpid(), neustart), cwd=ordner, env=saubere_umgebung(), close_fds=True)
            return True
        return _linux_einspielen(paket, ordner / "entpackt")
    except Exception:  # auch EOFError/zlib.error bei kaputten Archiven: Ein Update darf das Beenden nie stören
        return False


MAC_AUSTAUSCH = r"""#!/bin/sh
# Schnittpult-Update für macOS. Läuft nach dem Programmende: pid dmg ziel neustart version
pid=$1; dmg=$2; ziel=$3; neustart=$4; version=$5
# Solange diese Datei mit einer lebenden Nummer da ist, startet das Schnittpult nicht (setup_laeuft)
merker="$(dirname "$dmg")/austausch.pid"
echo $$ > "$merker"
trap 'rm -f "$merker"' EXIT
alt="$ziel.alt"; neu="$ziel.neu"
mnt=$(mktemp -d "${TMPDIR:-/tmp}/schnittpult-dmg.XXXXXX") || exit 1
starten() { if [ "$neustart" = 1 ]; then open "$ziel"; fi; }
abbruch() {
  echo "FEHLER: $1"
  hdiutil detach -quiet "$mnt" >/dev/null 2>&1; rmdir "$mnt" 2>/dev/null; rm -rf "$neu"
  starten; exit 1
}
laeuft_noch() {  # läuft ein Schnittpult aus diesem App-Paket? Dann nichts darunter austauschen
  pgrep -f -- "$ziel/Contents/MacOS/" >/dev/null 2>&1
}
i=0
while kill -0 "$pid" 2>/dev/null; do
  i=$((i+1))
  if [ $i -ge "${SCHNITTPULT_WARTEZEIT:-600}" ]; then echo "FEHLER: das Programm ist nach 60 Sekunden noch nicht beendet"; rmdir "$mnt"; exit 1; fi
  sleep 0.1
done
n=0
until hdiutil attach -nobrowse -readonly -noautoopen -quiet -mountpoint "$mnt" "$dmg"; do
  n=$((n+1)); [ $n -ge 5 ] && abbruch "Disk-Image lässt sich nicht öffnen"; sleep 2
done
rm -rf "$neu"
ditto "$mnt/Schnittpult.app" "$neu" || abbruch "Kopieren aus dem Disk-Image fehlgeschlagen"
n=0
until hdiutil detach -quiet "$mnt"; do n=$((n+1)); [ $n -ge 5 ] && break; sleep 1; done
rmdir "$mnt" 2>/dev/null
[ "$(plutil -extract CFBundleShortVersionString raw "$neu/Contents/Info.plist")" = "$version" ] || abbruch "falsche Version im Paket"
codesign --verify --deep --strict "$neu" || abbruch "Signatur ungültig"
rm -rf "$alt"
if laeuft_noch; then neustart=0; abbruch "das Schnittpult wurde inzwischen wieder geöffnet, Update beim nächsten Beenden"; fi
mv "$ziel" "$alt" || abbruch "altes Programm lässt sich nicht verschieben (Rechte oder App-Verwaltung)"
if ! mv "$neu" "$ziel"; then mv "$alt" "$ziel"; abbruch "neues Programm lässt sich nicht einsetzen"; fi
rm -rf "$alt"
echo "FERTIG: $version"
starten
"""


def mac_einspielen(paket: Path, ziel: Path | None, version: str, neustart: bool, ordner: Path) -> bool:
    """Startet das Austauschskript, das auf das Programmende wartet. Scheitert etwas, bleibt die alte Version."""
    if not ziel:
        return False
    skript = ordner / "austauschen.sh"
    skript.write_text(MAC_AUSTAUSCH, "utf-8")
    with open(ordner / "installation.log", "ab") as log:
        subprocess.Popen(["/bin/sh", str(skript), str(os.getpid()), str(paket), str(ziel), "1" if neustart else "0", version],
                         stdin=subprocess.DEVNULL, stdout=log, stderr=log, start_new_session=True, close_fds=True,
                         env=saubere_umgebung())
    return True


def mac_oeffnen(ziel: Path):
    subprocess.Popen(["open", "-n", str(ziel)], stdin=subprocess.DEVNULL, start_new_session=True, env=saubere_umgebung())


def _linux_einspielen(paket: Path, ziel: Path) -> bool:
    _weg(ziel)
    try:
        with tarfile.open(paket) as t:
            t.extractall(ziel, filter="data")
        skripte = list(ziel.glob("Schnittpult-*/installieren.sh"))
        if len(skripte) != 1:
            return False
        with open(paket.parent / "installation.log", "wb") as log:
            return subprocess.run(["bash", str(skripte[0])], env=dict(os.environ, SCHNITTPULT_STILL="1"), timeout=120,
                                  stdin=subprocess.DEVNULL, stdout=log, stderr=log).returncode == 0
    finally:
        _weg(ziel)


def linux_neustart(programm: Path):
    subprocess.Popen([str(programm / "schnittpult-start")], cwd=Path.home(), start_new_session=True,
                     stdin=subprocess.DEVNULL)


def mac_austausch_laeuft(ordner: Path) -> bool:
    try:
        pid = int((ordner / "austausch.pid").read_text().strip())
        os.kill(pid, 0)
        return True
    except (OSError, ValueError):
        return False


def setup_laeuft() -> bool:
    """Wird gerade installiert? Dann darf das Programm nicht halb ausgetauscht starten."""
    if plattform.MAC:
        return mac_austausch_laeuft(plattform.daten_ordner() / "updates")
    if not plattform.WINDOWS:
        return False
    import ctypes
    k = ctypes.WinDLL("kernel32")
    k.OpenMutexW.restype = ctypes.c_void_p
    griff = k.OpenMutexW(0x00100000, False, "SchnittpultSetup")
    if griff:
        k.CloseHandle(ctypes.c_void_p(griff))
    return bool(griff)
