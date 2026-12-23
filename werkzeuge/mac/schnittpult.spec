# PyInstaller-Bauplan für macOS (App-Paket). Aufruf über werkzeuge/mac/build.py
import os
import re
from pathlib import Path

BASIS = Path(SPECPATH).parent.parent
Q = BASIS / "schnittpult"
VERSION = re.search(r'^VERSION = "(.+?)"', (Q / "app.py").read_text("utf-8"), re.M).group(1)
ARCH = os.environ["SCHNITTPULT_ARCH"]  # arm64 oder x86_64: zwei getrennte Pakete
MINDESTENS = os.environ["SCHNITTPULT_MINDESTENS"]  # aus build.py

a = Analysis(
    [str(Q / "app.py")],
    pathex=[str(Q)],
    # ffmpeg/ffprobe als Programme, damit sie nach Contents/Frameworks/ffmpeg kommen und mitsigniert werden.
    # Der Ordner muss neben plattform.py liegen (plattform.programm_finden).
    binaries=[(str(Q / "ffmpeg" / "ffmpeg"), "ffmpeg"), (str(Q / "ffmpeg" / "ffprobe"), "ffmpeg")],
    datas=[
        (str(Q / "static"), "static"),
        (str(Q / "schnittpult.svg"), "."),
        (str(BASIS / "README.md"), "."),
        (str(BASIS / "beispielprojekt"), "beispielprojekt"),
        (str(Q / "ffmpeg" / "LICENSE.txt"), "ffmpeg"),
        (str(BASIS / "build" / "LIZENZEN.txt"), "."),
    ],
    hiddenimports=["selbsttest", "certifi"],
    excludes=["tkinter"],
)
a.datas = [d for d in a.datas if ".cache" not in Path(d[0]).parts]
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, exclude_binaries=True, name="Schnittpult", console=False, upx=False,
          target_arch=ARCH, argv_emulation=False)
coll = COLLECT(exe, a.binaries, a.datas, name="Schnittpult", upx=False)
GRUND = "Das Schnittpult öffnet Ihre Projekte, Videos und Tonaufnahmen nur, wenn Sie sie selbst auswählen."
app = BUNDLE(
    coll,
    name="Schnittpult.app",
    icon=str(BASIS / "build" / "Schnittpult.icns"),
    bundle_identifier="io.github.funboy1337.schnittpult",
    version=VERSION,
    info_plist={
        "CFBundleName": "Schnittpult",
        "CFBundleDisplayName": "Schnittpult",
        "CFBundleShortVersionString": VERSION,
        "CFBundleVersion": VERSION,
        "LSMinimumSystemVersion": MINDESTENS,
        "NSHighResolutionCapable": True,
        "LSApplicationCategoryType": "public.app-category.video",
        "CFBundleDevelopmentRegion": "de",
        "NSDocumentsFolderUsageDescription": GRUND,
        "NSDesktopFolderUsageDescription": GRUND,
        "NSDownloadsFolderUsageDescription": GRUND,
        "NSNetworkVolumesUsageDescription": GRUND + " Das gilt auch für Netzlaufwerke.",
        "NSRemovableVolumesUsageDescription": GRUND + " Das gilt auch für USB-Sticks und externe Festplatten.",
        "NSFileProviderDomainUsageDescription": GRUND + " Das gilt auch für Cloud-Ordner wie iCloud Drive.",
    },
)
