"""Baut die Windows-Fassung. Läuft nur unter Windows, normalerweise auf GitHub.

    python werkzeuge/windows/build.py ffmpeg      holt ffmpeg nach schnittpult/ffmpeg (Prüfsumme fest hinterlegt)
    python werkzeuge/windows/build.py programm    dist/Schnittpult/Schnittpult.exe (PyInstaller)
    python werkzeuge/windows/build.py installer   dist/Schnittpult-<Version>-windows-setup.exe (Inno Setup 6)

Ohne Angabe: alles nacheinander.
"""
import hashlib
import os
import re
import shutil
import subprocess
import sys
import urllib.request
import zipfile
from pathlib import Path, PurePosixPath

BASIS = Path(__file__).resolve().parent.parent.parent
HIER = Path(__file__).resolve().parent
ZIEL = BASIS / "schnittpult" / "ffmpeg"
# LGPL-Fassung. Monatsletzte Builds bleiben dort rund zwei Jahre liegen; danach URL und Prüfsumme erneuern.
FFMPEG_URL = ("https://github.com/FFmpeg-Builds/FFmpeg-Builds/releases/download/autobuild-2026-11-30-12-45/"
              "ffmpeg-n9.1-7-gb19b76de55-win64-lgpl-shared-9.1.zip")
FFMPEG_SHA256 = "6a8af335105d39a89a4314b03d913e5e2d37a54301ba3c88e9d4a02b04fdced7"


def version() -> str:
    return re.search(r'^VERSION = "(.+?)"', (BASIS / "schnittpult" / "app.py").read_text("utf-8"), re.M).group(1)


def entpacken(archiv: Path, ziel: Path):
    """Nur ffmpeg, ffprobe, deren DLLs und die Lizenz, ohne Unterordner."""
    shutil.rmtree(ziel, ignore_errors=True)
    ziel.mkdir(parents=True)
    with zipfile.ZipFile(archiv) as z:
        for n in z.namelist():
            p = PurePosixPath(n)
            if p.name == "LICENSE.txt" or (p.parent.name == "bin" and (
                    p.suffix == ".dll" or p.name in ("ffmpeg.exe", "ffprobe.exe"))):
                (ziel / p.name).write_bytes(z.read(n))
    fehlt = {"ffmpeg.exe", "ffprobe.exe", "LICENSE.txt"} - {p.name for p in ziel.iterdir()}
    if fehlt:
        sys.exit(f"Im ffmpeg-Archiv fehlt: {', '.join(sorted(fehlt))}")


def summe(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def ffmpeg():
    archiv = BASIS / "build" / "ffmpeg.zip"
    archiv.parent.mkdir(exist_ok=True)
    if not archiv.exists() or summe(archiv) != FFMPEG_SHA256:  # auf GitHub liegt es meist schon im Cache
        urllib.request.urlretrieve(FFMPEG_URL, archiv)
    if summe(archiv) != FFMPEG_SHA256:
        sys.exit(f"Prüfsumme von ffmpeg stimmt nicht: {summe(archiv)}")
    entpacken(archiv, ZIEL)
    subprocess.run([str(ZIEL / "ffmpeg.exe"), "-hide_banner", "-version"], check=True)


def versionsdatei() -> str:
    """Angaben für Eigenschaften → Details der Schnittpult.exe"""
    v = version()
    zahlen = tuple(([int(x) for x in v.split(".")] + [0, 0, 0])[:4])
    felder = {"CompanyName": "Schnittpult", "FileDescription": "Schnittpult", "ProductName": "Schnittpult", "FileVersion": v, "ProductVersion": v,
              "OriginalFilename": "Schnittpult.exe"}
    texte = ", ".join(f"StringStruct({k!r}, {w!r})" for k, w in felder.items())
    return (f"VSVersionInfo(ffi=FixedFileInfo(filevers={zahlen}, prodvers={zahlen}), kids=["
            f"StringFileInfo([StringTable('040704B0', [{texte}])]), "
            f"VarFileInfo([VarStruct('Translation', [0x407, 1200])])])\n")


def lizenzen() -> str:
    return (HIER / "LIZENZEN.txt").read_text("utf-8").replace("@FFMPEG_URL@", FFMPEG_URL).replace(
        "@FFMPEG_NAME@", FFMPEG_URL.rsplit("/", 1)[1].removesuffix(".zip"))


def programm():
    (BASIS / "build").mkdir(exist_ok=True)
    (BASIS / "build" / "version.txt").write_text(versionsdatei(), "utf-8")
    subprocess.run([sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean", "--distpath", str(BASIS / "dist"),
                    "--workpath", str(BASIS / "build"), str(HIER / "schnittpult.spec")], check=True, cwd=BASIS)
    # utf-8-sig und CRLF, damit auch der einfache Windows-Editor Umlaute und Zeilen richtig zeigt
    (BASIS / "dist" / "Schnittpult" / "LIZENZEN.txt").write_text(lizenzen(), "utf-8-sig", newline="\r\n")


def installer():
    kandidaten = [shutil.which("iscc")] + [
        str(Path(os.environ[v]) / "Inno Setup 6" / "ISCC.exe") for v in ("ProgramFiles(x86)", "ProgramFiles") if v in os.environ]
    iscc = next((k for k in kandidaten if k and Path(k).exists()), None)
    if not iscc:
        sys.exit("Inno Setup 6 fehlt: https://jrsoftware.org/isdl.php")
    subprocess.run([iscc, f"/DVersion={version()}", str(HIER / "schnittpult.iss")], check=True)


if __name__ == "__main__":
    schritte = {"ffmpeg": ffmpeg, "programm": programm, "installer": installer}
    if os.name != "nt":
        sys.exit("Die Windows-Fassung lässt sich nur unter Windows bauen.")
    for s in sys.argv[1:] or schritte:
        schritte[s]()
