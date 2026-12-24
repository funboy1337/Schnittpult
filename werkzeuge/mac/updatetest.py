"""Nur für GitHub (macOS): spielt das Update so über die installierte App, wie es der Updater tut.

Mit den echten Mac-Werkzeugen (hdiutil, ditto, codesign) und dem Austauschskript aus aktualisierung.py:
1. Erfolg: ein neueres, gültig signiertes Paket ersetzt die App, keine Reste.
2. Kaputtes Paket (Datei nach dem Signieren geändert): die alte Version bleibt.
3. Ordner ohne Schreibrechte: die alte Version bleibt, und das Programm erkennt den Fall vorher.
Der Erfolgsfall läuft mit Neustart: Danach muss die neue Version laufen (sie wird wieder beendet).
"""
import os
import plistlib
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

BASIS = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(BASIS / "schnittpult"))
import aktualisierung  # noqa: E402

INSTALLIERT = Path("/Applications/Schnittpult.app")
T = Path(tempfile.mkdtemp())


def lauf(*b, **kw):
    return subprocess.run([str(x) for x in b], check=True, **kw)


def version(app: Path) -> str:
    return plistlib.loads((app / "Contents/Info.plist").read_bytes())["CFBundleShortVersionString"]


def paket(neue: str, kaputt=False) -> Path:
    """DMG mit einer Kopie der installierten App, die sich als `neue` Version ausgibt (neu ad hoc signiert)."""
    quelle = T / f"dmg-{neue}-{kaputt}"
    lauf("ditto", INSTALLIERT, quelle / "Schnittpult.app")
    app = quelle / "Schnittpult.app"
    plist = app / "Contents/Info.plist"
    d = plistlib.loads(plist.read_bytes())
    d["CFBundleShortVersionString"] = d["CFBundleVersion"] = neue
    plist.write_bytes(plistlib.dumps(d))
    lauf("codesign", "--force", "--deep", "--sign", "-", "--timestamp=none", app)
    if kaputt:
        ziel = next(p for p in (app / "Contents/Frameworks").rglob("*.dylib") if not p.is_symlink())
        with open(ziel, "ab") as f:
            f.write(b"kaputt")
    dmg = T / f"Schnittpult-{neue}{'-kaputt' if kaputt else ''}.dmg"
    for versuch in range(5):  # hdiutil meldet auf GitHub gelegentlich „Resource busy“
        try:
            lauf("hdiutil", "create", "-srcfolder", quelle, "-volname", "Schnittpult", "-format", "UDZO", "-ov", dmg)
            return dmg
        except subprocess.CalledProcessError:
            if versuch == 4:
                raise
            time.sleep(5)


def austauschen(dmg: Path, ziel: Path, neue: str, neustart=False) -> str:
    skript = T / "austauschen.sh"
    skript.write_text(aktualisierung.MAC_AUSTAUSCH, "utf-8")
    # Wie „Jetzt neu starten“: Das Programm endet erst, nachdem das Skript gestartet ist
    p = subprocess.Popen(["sleep", "3"])
    threading.Thread(target=p.wait, daemon=True).start()
    r = subprocess.run(["/bin/sh", skript, str(p.pid), dmg, ziel, "1" if neustart else "0", neue],
                       capture_output=True, text=True, timeout=600, env=aktualisierung.saubere_umgebung())
    print(r.stdout, r.stderr, sep="\n")
    return r.stdout


def pruefen(bedingung, text):
    print("OK    " if bedingung else "FEHLER", text, flush=True)
    if not bedingung:
        sys.exit(1)


alt = version(INSTALLIERT)
neben = sorted(p.name for p in INSTALLIERT.parent.glob("Schnittpult*"))

# 2. kaputtes Paket zuerst, solange die installierte App die echte ist
aus = austauschen(paket("9.9.8", kaputt=True), INSTALLIERT, "9.9.8")
pruefen("Signatur" in aus and version(INSTALLIERT) == alt, "kaputtes Paket abgelehnt, alte Version bleibt")
lauf("codesign", "--verify", "--deep", "--strict", INSTALLIERT)
pruefen(sorted(p.name for p in INSTALLIERT.parent.glob("Schnittpult*")) == neben, "keine Reste nach dem Abbruch")

# 3. ohne Schreibrechte
gesperrt = T / "gesperrt"
lauf("ditto", INSTALLIERT, gesperrt / "Schnittpult.app")
pruefen(aktualisierung.mac_hindernis(gesperrt / "Schnittpult.app") is None, "beschreibbarer Ordner wird akzeptiert")
os.chmod(gesperrt, 0o555)
pruefen("Schreibrechte" in (aktualisierung.mac_hindernis(gesperrt / "Schnittpult.app") or ""), "Programm erkennt fehlende Schreibrechte")
aus = austauschen(paket("9.9.7"), gesperrt / "Schnittpult.app", "9.9.7")
pruefen("FEHLER" in aus and version(gesperrt / "Schnittpult.app") == alt, "ohne Schreibrechte bleibt die alte Version")
os.chmod(gesperrt, 0o755)

# 1. Erfolg, zuletzt
aus = austauschen(paket("9.9.9"), INSTALLIERT, "9.9.9", neustart=True)
pruefen("FERTIG: 9.9.9" in aus and version(INSTALLIERT) == "9.9.9", "Update eingespielt")
neu = f"{INSTALLIERT}/Contents/MacOS/"
for _ in range(60):
    if subprocess.run(["pgrep", "-f", "--", neu], capture_output=True).returncode == 0:
        break
    time.sleep(1)
pruefen(subprocess.run(["pgrep", "-f", "--", neu], capture_output=True).returncode == 0, "neue Version wurde gestartet")
subprocess.run(["pkill", "-f", "--", neu])
for _ in range(30):
    if subprocess.run(["pgrep", "-f", "--", neu], capture_output=True).returncode != 0:
        break
    time.sleep(1)
lauf("codesign", "--verify", "--deep", "--strict", INSTALLIERT)
pruefen(sorted(p.name for p in INSTALLIERT.parent.glob("Schnittpult*")) == neben, "keine Reste (.alt/.neu)")
# Dass die ausgetauschte App startet, prüft danach ein zweiter Selbsttest im Workflow.
shutil.rmtree(T, ignore_errors=True)
