"""Baut die Mac-Fassung. Läuft nur auf macOS, normalerweise auf GitHub, je einmal für arm64 und x86_64.

    python werkzeuge/mac/build.py ffmpeg      schnittpult/ffmpeg aus den Quellen (werkzeuge/mac/ffmpeg.sh)
    python werkzeuge/mac/build.py programm    dist/Schnittpult.app, ad hoc signiert
    python werkzeuge/mac/build.py dmg         dist/Schnittpult-<Version>-mac-<arm64|intel>.dmg

Ohne Angabe: alles nacheinander. Kein Apple-Entwicklerkonto: ad hoc signiert, nicht notarisiert (siehe README).
"""
import os
import platform
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

BASIS = Path(__file__).resolve().parent.parent.parent
HIER = Path(__file__).resolve().parent
DIST = BASIS / "dist"
APP = DIST / "Schnittpult.app"
ARCH = platform.machine()  # arm64 oder x86_64; jedes Paket wird auf seinem eigenen Rechner gebaut
# Älteste macOS-Version: die der Qt-6.12-Frameworks (minos 14.4). Die Python-Erweiterungen von PySide6/shiboken6
# tragen 26.0, obwohl das Wheel „macosx_14_0“ heißt; macOS prüft das bei Bibliotheken nicht (sie laufen auf GitHub
# unter macOS 15). Sie werden deshalb nur gemeldet. Alles andere muss mit dieser Grenze auskommen.
MINDESTENS = "14.4"
NUR_MELDEN = ("PySide6/", "shiboken6/")


def version() -> str:
    return re.search(r'^VERSION = "(.+?)"', (BASIS / "schnittpult" / "app.py").read_text("utf-8"), re.M).group(1)


def lauf(*befehl, **kw):
    print("+", " ".join(map(str, befehl)), flush=True)
    return subprocess.run([str(b) for b in befehl], check=True, **kw)


def ffmpeg():
    lauf("bash", HIER / "ffmpeg.sh")


def symbol():
    """Schnittpult.icns aus dem SVG, gezeichnet mit Qt (liegt ohnehin bei)."""
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QGuiApplication, QImage, QPainter
    from PySide6.QtSvg import QSvgRenderer
    app = QGuiApplication.instance() or QGuiApplication(["x", "-platform", "offscreen"])  # noqa: F841
    satz = BASIS / "build" / "Schnittpult.iconset"
    shutil.rmtree(satz, ignore_errors=True)
    satz.mkdir(parents=True)
    r = QSvgRenderer(str(BASIS / "schnittpult" / "schnittpult.svg"))
    for g in (16, 32, 128, 256, 512):
        for faktor, zusatz in ((1, ""), (2, "@2x")):
            bild = QImage(g * faktor, g * faktor, QImage.Format.Format_ARGB32)
            bild.fill(Qt.GlobalColor.transparent)
            with QPainter(bild) as m:
                r.render(m)
            bild.save(str(satz / f"icon_{g}x{g}{zusatz}.png"))
    lauf("iconutil", "-c", "icns", satz, "-o", BASIS / "build" / "Schnittpult.icns")


def lizenzen():
    t = (HIER / "LIZENZEN.txt").read_text("utf-8")
    quellen = (HIER / "ffmpeg.sh").read_text("utf-8")
    for platz, name in (("@FFMPEG@", "FFMPEG"), ("@VPX@", "VPX"), ("@OPUS@", "OPUS")):
        t = t.replace(platz, re.search(rf"^{name}=(\S+?);", quellen, re.M).group(1))
    (BASIS / "build" / "LIZENZEN.txt").write_text(t, "utf-8")


def programm():
    if not (BASIS / "schnittpult" / "ffmpeg" / "ffmpeg").is_file():
        sys.exit("Erst „build.py ffmpeg“ ausführen.")
    (BASIS / "build").mkdir(exist_ok=True)
    symbol()
    lizenzen()
    shutil.rmtree(APP, ignore_errors=True)
    lauf(sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean", "--distpath", DIST, "--workpath", BASIS / "build",
         HIER / "schnittpult.spec", cwd=BASIS, env={**os.environ, "SCHNITTPULT_ARCH": ARCH, "SCHNITTPULT_MINDESTENS": MINDESTENS, "MACOSX_DEPLOYMENT_TARGET": "14.0"})
    # Alles ist an seinem Platz: erst jetzt signieren. Jede spätere Änderung macht die Signatur ungültig.
    lauf("codesign", "--force", "--deep", "--sign", "-", "--timestamp=none", APP)
    pruefen()


def pruefen():
    lauf("codesign", "--verify", "--deep", "--strict", "--verbose=2", APP)
    plist = APP / "Contents" / "Info.plist"
    v = subprocess.run(["plutil", "-extract", "CFBundleShortVersionString", "raw", plist], capture_output=True, text=True).stdout.strip()
    if v != version():
        sys.exit(f"Info.plist nennt {v!r}, erwartet {version()}")
    # Jede Mach-O-Datei: richtige Architektur, Untergrenze höchstens MINDESTENS, keine Abhängigkeit außerhalb des Pakets
    fehler, gemeldet = [], {}
    grenze = tuple(int(x) for x in MINDESTENS.split("."))
    minos = subprocess.run(["plutil", "-extract", "LSMinimumSystemVersion", "raw", plist], capture_output=True, text=True).stdout.strip()
    if minos != MINDESTENS:
        sys.exit(f"Info.plist nennt macOS {minos!r}, erwartet {MINDESTENS}")
    for p in APP.rglob("*"):
        if p.is_symlink() or not p.is_file() or not os.access(p, os.X_OK) and p.suffix not in (".dylib", ".so"):
            continue
        art = subprocess.run(["file", "-b", p], capture_output=True, text=True).stdout
        if "Mach-O" not in art:
            continue
        if ARCH not in art and "universal" not in art:
            fehler.append(f"{p}: {art.strip()}")
        aus = subprocess.run(["otool", "-l", "-arch", ARCH, p], capture_output=True, text=True).stdout
        for m in re.finditer(r"minos (\d+)\.(\d+)", aus):
            if (int(m.group(1)), int(m.group(2))) > grenze:
                rel = p.relative_to(APP / "Contents" / "Frameworks").as_posix() if "Frameworks" in p.parts else p.name
                if rel.startswith(NUR_MELDEN) and rel.endswith((".so", ".dylib")) and "/Qt/lib/" not in rel:
                    gemeldet.setdefault(f"{m.group(1)}.{m.group(2)}", []).append(p.name)
                else:
                    fehler.append(f"{p}: verlangt macOS {m.group(1)}.{m.group(2)}, erlaubt ist {MINDESTENS}")
        for zeile in subprocess.run(["otool", "-L", "-arch", ARCH, p], capture_output=True, text=True).stdout.splitlines()[1:]:
            z = zeile.strip()
            if z.startswith(("/opt/homebrew", "/usr/local", "/Users/")):
                fehler.append(f"{p}: hängt an {z}")
    for v, namen in gemeldet.items():
        print(f"Hinweis: {len(namen)} PySide-Erweiterungen tragen minos {v} (nicht durchgesetzt), z. B. {namen[:3]}")
    if fehler:
        sys.exit("Prüfung des App-Pakets:\n" + "\n".join(fehler[:40]))
    print("App-Paket geprüft:", APP, ARCH)


def dmg():
    name = f"Schnittpult-{version()}-mac-{'arm64' if ARCH == 'arm64' else 'intel'}.dmg"
    quelle = BASIS / "build" / "dmg"
    shutil.rmtree(quelle, ignore_errors=True)
    quelle.mkdir(parents=True)
    lauf("ditto", APP, quelle / "Schnittpult.app")
    (quelle / "Programme").symlink_to("/Applications")
    ziel = DIST / name
    ziel.unlink(missing_ok=True)
    for versuch in range(5):  # hdiutil meldet auf GitHub gelegentlich „Resource busy“
        try:
            lauf("hdiutil", "create", "-volname", "Schnittpult", "-srcfolder", quelle, "-fs", "HFS+", "-format", "UDZO", "-ov", ziel)
            break
        except subprocess.CalledProcessError:
            if versuch == 4:
                raise
            time.sleep(5)
    lauf("hdiutil", "verify", ziel)
    print("Fertig:", ziel)


if __name__ == "__main__":
    schritte = {"ffmpeg": ffmpeg, "programm": programm, "pruefen": pruefen, "dmg": dmg}
    if sys.platform != "darwin":
        sys.exit("Die Mac-Fassung lässt sich nur auf einem Mac bauen.")
    for s in sys.argv[1:] or ("ffmpeg", "programm", "dmg"):
        schritte[s]()
