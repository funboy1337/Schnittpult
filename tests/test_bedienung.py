"""Bedienung im echten Programmfenster (offscreen): Papierkorb, Menüs, Formatierung, Notizen.

BILDER=/ein/ordner legt Bildschirmfotos ab.
"""
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

BASIS = Path(__file__).resolve().parent.parent


@unittest.skipUnless(importlib.util.find_spec("PySide6"), "PySide6 fehlt")
class Bedienung(unittest.TestCase):
    def fahren(self, fall, live=True, frist=300):
        t = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(t.cleanup)
        h = Path(t.name).resolve()
        shutil.copytree(BASIS / "beispielprojekt", h / "Projekt", ignore=shutil.ignore_patterns(".cache"))
        umg = {**os.environ, "PYTHONUTF8": "1",
               **{n: str(h) for n in ("HOME", "USERPROFILE", "XDG_DATA_HOME", "XDG_CONFIG_HOME", "APPDATA", "LOCALAPPDATA")}}
        umg.pop("SCHNITTPULT_SELBSTTEST", None)
        if sys.platform != "darwin":  # siehe test_beenden.py
            umg["QT_QPA_PLATFORM"] = "offscreen"
        subprocess.run([sys.executable, "-c", "import sys; sys.path.insert(0, sys.argv[1]); import abgleich; "
                        "abgleich.einstellungen_setzen(an=sys.argv[2] == 'an', name='Kim')", str(BASIS / "schnittpult"),
                        "an" if live else "aus"], env=umg, check=True)
        with open(h / "log.txt", "w+", encoding="utf-8") as log:
            p = subprocess.Popen([sys.executable, str(BASIS / "tests/bedienung_fahrer.py"), fall, str(h / "Projekt"),
                                  *([os.environ["BILDER"]] if os.environ.get("BILDER") else [])], env=umg, stdout=log, stderr=log)
            try:
                code = p.wait(frist * (4 if os.environ.get("CI") else 1))
            except subprocess.TimeoutExpired:
                p.kill()
                p.wait()
                code = "nicht beendet"
            log.seek(0)
            text = log.read()
        gesehen = [json.loads(z) for z in text.splitlines() if z.startswith('{"was"')]
        schlecht = [f"{g['was']}: {g['info']}" for g in gesehen if not g["ok"]]
        self.assertEqual(schlecht, [], "\n".join(schlecht) + f"\n({len(gesehen)} Prüfungen)")
        self.assertEqual(code, 0, text[-4000:])
        self.assertGreater(len(gesehen), 3, text[-4000:])

    def test_papierkorb(self):
        self.fahren("papierkorb")

    def test_papierkorb_ohne_live(self):
        self.fahren("papierkorb_ohne_live", live=False)

    def test_neue_szene_erbt_nichts(self):
        self.fahren("neue_szene")

    def test_cursor_nach_rueckgaengig(self):
        self.fahren("cursor_nach_rueckgaengig")

    def test_kapitel_weg_vor_der_antwort(self):
        self.fahren("kapitel_weg_vor_der_antwort")

    def test_zweites_geraet(self):
        self.fahren("zweites_geraet")

    def test_formatierung(self):
        self.fahren("formatierung")

    def test_notizen(self):
        self.fahren("notizen")

    def test_notizen_ohne_live(self):
        self.fahren("notizen_ohne_live", live=False)

    def test_notizen_geraete(self):
        self.fahren("notizen_geraete")

    def test_menues(self):
        self.fahren("menues")

    def test_menues_ohne_live(self):
        self.fahren("menues_ohne_live", live=False)


if __name__ == "__main__":
    unittest.main()
