"""Nur für GitHub: spielt den Installer so über die vorhandene Installation, wie es der Updater tut.

1. Eine Programmdatei ist noch in Benutzung: Der Installer muss aufgeben und die alte Version stehen lassen.
2. Alles frei: Das Update muss durchlaufen und keine Reste hinterlassen.
"""
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

BASIS = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(BASIS / "schnittpult"))
import aktualisierung  # noqa: E402

app = Path(os.environ["LOCALAPPDATA"]) / "Programs" / "Schnittpult"
t = Path(tempfile.mkdtemp())
setup = Path(shutil.copy(next((BASIS / "dist").glob("*-windows-setup.exe")), t))
befehl = aktualisierung.windows_befehl(setup, 0, False)
marke = app / "_internal" / "alte-version.txt"
marke.write_text("x")


def zustand():
    return (app / "Schnittpult.exe").exists(), marke.exists(), sorted(p.name for p in app.glob("*.alt")) + sorted(
        p.name for p in app.glob("*.weg"))


def pruefe(was, ok):
    print("OK    " if ok else "FEHLER", was, zustand(), flush=True)
    if not ok:
        print((t / "installation.log").read_text("utf-8", "replace")[-5000:])
        sys.exit(1)


with open(app / "_internal" / "README.md", "rb"):
    code = subprocess.run(befehl, timeout=300).returncode
pruefe(f"gesperrt: Installer gibt auf (Code {code}), alte Version bleibt", code != 0 and zustand() == (True, True, []))
code = subprocess.run(befehl, timeout=300).returncode
pruefe(f"frei: Update installiert (Code {code})", code == 0 and zustand() == (True, False, []))
