"""Austauschskript des Mac-Updates, unter Linux mit nachgebauten Mac-Befehlen. Das echte Update prüft der Mac-Job."""
import os
import stat
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path

BASIS = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASIS / "schnittpult"))
import aktualisierung as akt  # noqa: E402

ATTRAPPEN = {
    # „Disk-Image“ ist hier ein Ordner; attach kopiert ihn an den Einhängepunkt
    "hdiutil": """if [ "$1" = attach ]; then for a; do dmg=$a; done
  while [ "$1" != -mountpoint ]; do shift; done; [ -d "$dmg" ] || exit 1; cp -R "$dmg"/. "$2"/
else for a; do m=$a; done; rm -rf "$m"/*; fi""",
    "ditto": 'cp -R "$1" "$2"',
    "plutil": 'for a; do f=$a; done; sed -n "s/.*<string>\\(.*\\)<\\/string>.*/\\1/p" "$f" | head -1',
    "codesign": 'for a; do app=$a; done; [ ! -e "$app/Contents/KAPUTT" ]',
    "open": 'echo "$@" >> "$OFFEN"',
}


@unittest.skipIf(sys.platform == "win32", "sh")
class Austausch(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.h = Path(t.name)
        self.bin = self.h / "bin"
        self.bin.mkdir()
        for name, inhalt in ATTRAPPEN.items():
            p = self.bin / name
            p.write_text("#!/bin/sh\n" + inhalt + "\n")
            p.chmod(0o755)
        self.programme = self.h / "Programme"
        self.ziel = self.app(self.programme / "Schnittpult.app", "1.5.0")
        self.dmg = self.app(self.h / "neu.dmg" / "Schnittpult.app", "1.5.1").parent
        self.ordner = self.h / "updates"
        self.ordner.mkdir()

    def app(self, p, version):
        (p / "Contents/MacOS").mkdir(parents=True)
        (p / "Contents/Info.plist").write_text(f"<plist><dict><key>CFBundleShortVersionString</key><string>{version}</string></dict></plist>")
        (p / "Contents/MacOS/Schnittpult").write_text(version)
        return p

    def laufen(self, version="1.5.1", neustart=True, pid=None, warten=None):
        skript = self.ordner / "austauschen.sh"
        skript.write_text(akt.MAC_AUSTAUSCH)
        if pid is None:
            tot = subprocess.Popen(["true"])
            tot.wait()
            pid = tot.pid
        umgebung = {**os.environ, "PATH": f"{self.bin}:{os.environ['PATH']}", "OFFEN": str(self.h / "offen.txt"), "TMPDIR": str(self.h)}
        if warten:
            umgebung["SCHNITTPULT_WARTEZEIT"] = str(warten)
        r = subprocess.run(["/bin/sh", str(skript), str(pid), str(self.dmg), str(self.ziel), "1" if neustart else "0", version],
                           env=umgebung, capture_output=True, text=True, timeout=60)
        return r.stdout + r.stderr

    def test_wartet_auf_das_programmende_und_startet_neu(self):
        """„Jetzt neu starten“: Das Programm endet erst nach dem Start des Skripts."""
        p = subprocess.Popen(["sleep", "1.5"])
        threading.Thread(target=p.wait, daemon=True).start()  # abholen, sonst gilt er als Zombie weiter als lebendig
        self.assertIn("FERTIG: 1.5.1", self.laufen(pid=p.pid))
        self.assertEqual(self.version(), "1.5.1")
        self.assertEqual(self.geoeffnet(), [str(self.ziel)])

    def test_programm_endet_nicht(self):
        p = subprocess.Popen(["sleep", "30"])
        self.addCleanup(p.wait)
        self.addCleanup(p.kill)
        self.assertIn("noch nicht beendet", self.laufen(pid=p.pid, warten=5))
        self.assertEqual(self.version(), "1.5.0")
        self.assertEqual(self.geoeffnet(), [])
        self.assertFalse((self.dmg.parent / "austausch.pid").exists())

    def test_inzwischen_wieder_geoeffnet(self):
        """Nach „beim Beenden installieren“ startet jemand das alte Schnittpult, während das Skript noch prüft."""
        p = subprocess.Popen(["/bin/sh", "-c", "sleep 30; true", str(self.ziel / "Contents/MacOS/Schnittpult")])
        self.addCleanup(p.wait)
        self.addCleanup(p.kill)
        self.assertIn("wieder geöffnet", self.laufen())
        self.assertEqual(self.version(), "1.5.0")
        self.assertEqual(sorted(x.name for x in self.programme.iterdir()), ["Schnittpult.app"])
        self.assertEqual(self.geoeffnet(), [])  # läuft ja schon

    def test_merker_waehrend_des_austauschs(self):
        merker = self.dmg.parent / "austausch.pid"
        self.assertFalse(akt.mac_austausch_laeuft(self.dmg.parent))
        merker.write_text(str(os.getpid()))
        self.assertTrue(akt.mac_austausch_laeuft(self.dmg.parent))
        tot = subprocess.Popen(["true"])
        tot.wait()
        merker.write_text(str(tot.pid))
        self.assertFalse(akt.mac_austausch_laeuft(self.dmg.parent))
        merker.unlink()
        self.laufen()
        self.assertFalse(merker.exists())

    def version(self):
        return (self.ziel / "Contents/MacOS/Schnittpult").read_text()

    def geoeffnet(self):
        p = self.h / "offen.txt"
        return p.read_text().split() if p.exists() else []

    def test_erfolg(self):
        aus = self.laufen()
        self.assertIn("FERTIG: 1.5.1", aus)
        self.assertEqual(self.version(), "1.5.1")
        self.assertEqual(sorted(p.name for p in self.programme.iterdir()), ["Schnittpult.app"])
        self.assertEqual(self.geoeffnet(), [str(self.ziel)])
        self.assertEqual([p for p in self.h.iterdir() if p.name.startswith("schnittpult-dmg")], [])

    def test_kaputte_signatur(self):
        (self.dmg / "Schnittpult.app/Contents/KAPUTT").write_text("")
        self.assertIn("Signatur", self.laufen())
        self.assertEqual(self.version(), "1.5.0")
        self.assertEqual(sorted(p.name for p in self.programme.iterdir()), ["Schnittpult.app"])
        self.assertEqual(self.geoeffnet(), [str(self.ziel)])  # die alte Version startet wieder

    def test_falsche_version(self):
        self.assertIn("falsche Version", self.laufen(version="1.5.2", neustart=False))
        self.assertEqual(self.version(), "1.5.0")
        self.assertEqual(self.geoeffnet(), [])

    def test_kein_disk_image(self):
        self.dmg = self.h / "gibt-es-nicht.dmg"
        self.assertIn("Disk-Image", self.laufen(neustart=False))
        self.assertEqual(self.version(), "1.5.0")

    @unittest.skipIf(hasattr(os, "geteuid") and os.geteuid() == 0, "root darf alles")
    def test_ziel_schreibgeschuetzt(self):
        self.programme.chmod(stat.S_IRUSR | stat.S_IXUSR)
        self.addCleanup(self.programme.chmod, 0o755)
        self.assertIn("FEHLER", self.laufen(neustart=False))
        self.assertEqual(self.version(), "1.5.0")


class Erkennung(unittest.TestCase):
    def test_paketnamen(self):
        self.assertEqual(akt.paketname("1.5.0", windows=False, mac=True, arch="arm64"), "Schnittpult-1.5.0-mac-arm64.dmg")
        self.assertEqual(akt.paketname("1.5.0", windows=False, mac=True, arch="intel"), "Schnittpult-1.5.0-mac-intel.dmg")
        self.assertEqual(akt.paketname("1.5.0", windows=False, mac=False), "Schnittpult-1.5.0-linux.tar.gz")
        self.assertEqual(akt.paketname("1.5.0", windows=True, mac=False), "Schnittpult-1.5.0-windows-setup.exe")
        self.assertEqual((akt.mac_arch("arm64"), akt.mac_arch("x86_64")), ("arm64", "intel"))

    def test_app_paket_und_hindernisse(self):
        with tempfile.TemporaryDirectory() as t:
            app = Path(t) / "Schnittpult.app"
            (app / "Contents/MacOS").mkdir(parents=True)
            exe = app / "Contents/MacOS/Schnittpult"
            exe.write_text("")
            self.assertEqual(akt.mac_paket(exe, frozen=True), app.resolve())
            self.assertIsNone(akt.mac_paket(exe, frozen=False))
            self.assertIsNone(akt.mac_hindernis(app))
        self.assertIn("Disk-Image", akt.mac_hindernis(Path("/Volumes/Schnittpult/Schnittpult.app")))
        self.assertIn("Programme", akt.mac_hindernis(Path("/private/var/folders/x/AppTranslocation/y/d/Schnittpult.app")))


if __name__ == "__main__":
    unittest.main()
