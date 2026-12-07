# PyInstaller-Bauplan (Ordner-Variante). Aufruf über werkzeuge/windows/build.py
from pathlib import Path

BASIS = Path(SPECPATH).parent.parent
Q = BASIS / "schnittpult"

a = Analysis(
    [str(Q / "app.py")],
    pathex=[str(Q)],
    datas=[
        (str(Q / "static"), "static"),
        (str(Q / "schnittpult.ico"), "."),
        (str(Q / "schnittpult.svg"), "."),
        (str(BASIS / "README.md"), "."),
        (str(BASIS / "beispielprojekt"), "beispielprojekt"),
        # Als Daten statt als "binaries", damit PyInstaller die ffmpeg-DLLs nicht umsortiert.
        # Der Ordner muss neben plattform.py liegen (plattform.programm_finden).
        (str(Q / "ffmpeg"), "ffmpeg"),
    ],
    hiddenimports=["selbsttest", "certifi"],
    excludes=["tkinter"],
)
# Vorschaudateien aus einem geöffneten Beispielprojekt nicht ausliefern
a.datas = [d for d in a.datas if ".cache" not in Path(d[0]).parts]
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, exclude_binaries=True, name="Schnittpult", console=False, upx=False,
          icon=str(Q / "schnittpult.ico"), version=str(BASIS / "build" / "version.txt"))
COLLECT(exe, a.binaries, a.datas, name="Schnittpult", upx=False)
