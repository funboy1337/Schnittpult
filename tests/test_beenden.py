"""Beim Laden, Schließen, Projektwechsel und Neuladen geht kein Text still verloren (echtes Fenster, offscreen).

PROGRAMM=/anderer/ordner/schnittpult prüft einen anderen Programmstand, z. B. einen ohne Korrektur.
"""
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

BASIS = Path(__file__).resolve().parent.parent
PROGRAMM = os.environ.get("PROGRAMM", str(BASIS / "schnittpult"))


@unittest.skipUnless(importlib.util.find_spec("PySide6"), "PySide6 fehlt")
@unittest.skipIf(sys.platform == "win32", "braucht XDG-Ordner und SIGKILL")
class Beenden(unittest.TestCase):
    def fahren(self, fall, live=True, frist=60):
        t = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(t.cleanup)
        self.h = Path(t.name)
        self.projekt, self.zweites = self.h / "Eins", self.h / "Zwei"
        for p in (self.projekt, self.zweites):
            shutil.copytree(BASIS / "beispielprojekt", p, ignore=shutil.ignore_patterns(".cache"))
        konfig = self.h / "konfig" / "schnittpult"
        konfig.mkdir(parents=True)
        (konfig / "live.json").write_text(json.dumps({"an": live, "name": "", "geraet": "ab" * 8}), "utf-8")
        umgebung = {**os.environ, "HOME": str(self.h), "XDG_DATA_HOME": str(self.h / "daten"), "XDG_CONFIG_HOME": str(self.h / "konfig"),
                    "QT_QPA_PLATFORM": "offscreen"}
        umgebung.pop("SCHNITTPULT_SELBSTTEST", None)
        with open(self.h / "log.txt", "w+", encoding="utf-8") as log:
            p = subprocess.Popen([sys.executable, str(BASIS / "tests/beenden_fahrer.py"), PROGRAMM, fall, str(self.projekt),
                                  str(self.zweites)], env=umgebung, stdout=log, stderr=log)
            try:
                code = p.wait(frist)
            except subprocess.TimeoutExpired:
                p.kill()
                p.wait()
                code = "nicht beendet"
            log.seek(0)
            self.log = log.read()
        self.gesehen = [(d["was"], d["wert"]) for d in (json.loads(z) for z in self.log.splitlines() if z.startswith('{"was"'))]
        self.assertEqual(code, 0, self.log)
        # Beim Beenden trennt der Browserteil auch leere Verbindungen, das meldet socketserver und ist in Ordnung
        rest = [b for b in re.split(r"^-{40}$", self.log, flags=re.M) if "\nConnectionResetError" not in b]
        self.assertNotIn("Traceback", "".join(rest))
        return dict(self.gesehen)

    def text(self, projekt=None, art="skript/*.md"):
        return "".join(p.read_text("utf-8") for p in (projekt or self.projekt).glob(art))

    def sicherungen(self):
        return "".join(p.read_text("utf-8") for p in (self.h / "daten/schnittpult/sicherungen").rglob("*") if p.is_file())

    # ---- Laden
    def test_tippen_waehrend_des_ladens(self):
        """Was das Textfeld annimmt, muss auch gespeichert werden. Vor dem Laden nimmt es deshalb nichts an."""
        for fall in ("skript_laedt", "kapitel_laedt"):
            with self.subTest(fall):
                e = self.fahren(fall)
                self.assertEqual((e["angenommen"], e["danach"]), (False, True))
                self.assertIn("DANACH", self.text())

    def test_tippen_waehrend_des_wechsels(self):
        for fall, art in (("kapitelwechsel", "skript/*.md"), ("szenenwechsel", "szenen/*.json")):
            for live in (True, False):
                with self.subTest(fall, live=live):
                    self.fahren(fall, live)
                    da = self.text(art=art)
                    angenommen = [w for was, w in self.gesehen if was == "angenommen"]
                    self.assertTrue(angenommen)
                    self.assertEqual([w for w in ["EINS", *angenommen] if w not in da], [])

    def test_kapitelwechsel_ohne_live_wenn_speichern_scheitert(self):
        """Ohne Live-Abgleich gibt es keinen Entwurf: Das Kapitel bleibt offen, bis der Text gespeichert ist."""
        e = self.fahren("wechsel_scheitert", live=False)
        self.assertEqual([e[k] for k in ("text noch da", "weiter tippen", "kapitel", "danach")], [True, True, ["01-zutaten.md"] * 2, True])
        eins, zwei = ((self.projekt / "skript" / d).read_text("utf-8") for d in ("01-zutaten.md", "02-teig.md"))
        self.assertTrue("WICHTIG" in eins and "NOCHWAS" in eins)
        self.assertIn("DANACH", zwei)

    def test_szenenwechsel_ohne_live_wenn_speichern_scheitert(self):
        """Szene angeklickt, Cursor bewegt, Ansicht oder Kapitel gewechselt, beim Laden der nächsten Szene getippt."""
        for fall, kapitel in (("szene_klick", "01-zutaten.md"), ("szene_kapitel", "02-teig.md"), ("szene_beim_laden", "01-zutaten.md"),
                              ("szene_zuordnen", "01-zutaten.md")):
            with self.subTest(fall):
                e = self.fahren(fall, live=False)
                bleibt = [w for was, w in self.gesehen if was == "bleibt"]
                self.assertTrue(bleibt and e.get("zuordnen", True))
                self.assertEqual(bleibt, [["S01", "S01", "01-zutaten.md", True]] * len(bleibt))
                self.assertEqual(e["danach"][2], kapitel)
                self.assertNotEqual(e["danach"][0], "S01")
                self.assertEqual(e["danach"][0], e["danach"][1])
                da = (self.projekt / "szenen/S01.json").read_text("utf-8")
                self.assertTrue("WICHTIG" in da and "NOCHWAS" in da, da)

    def test_schliessen_vor_dem_laden(self):
        self.assertNotIn(("frage", True), self.fahren("vor_dem_laden").items())

    # ---- Schließen
    def test_langsames_speichern_wird_abgewartet(self):
        self.assertNotIn(("frage", True), self.fahren("langsam").items())
        self.assertIn("WICHTIG", self.text())
        self.assertNotIn("WICHTIG", self.sicherungen())  # kein überholter Entwurf

    def test_nach_der_frage_weiter_warten(self):
        self.assertTrue(self.fahren("weiter_warten")["frage"])
        self.assertIn("WICHTIG", self.text())

    def test_trotzdem_schliessen_behaelt_den_entwurf(self):
        """Laufwerk hängt, Oberfläche friert ein, Oberfläche stürzt ab."""
        for fall in ("haengt", "eingefroren", "abgestuerzt"):
            with self.subTest(fall):
                e = self.fahren(fall)
                self.assertTrue(e["frage"] and e["klick Trotzdem"])
                self.assertNotIn("WICHTIG", self.text())
                self.assertIn("WICHTIG", self.sicherungen())

    def test_abbrechen(self):
        for fall in ("schliessen", "neuladen", "wechsel"):
            with self.subTest(fall):
                e = self.fahren(fall + "_abbrechen")
                self.assertEqual([e[k] for k in ("frage", "fenster", "text noch da", "weiter tippen", "projekt")],
                                 [True, True, True, True, str(self.projekt)])
                self.assertIn("WICHTIG", self.text())
                self.assertIn("NOCHWAS", self.text())

    def test_szene_ohne_live(self):
        self.assertTrue(self.fahren("szene_ohne_live", live=False)["frage"])
        self.assertIn("WICHTIG", self.text(art="szenen/*.json"))

    # ---- Projektwechsel und Neuladen
    def test_trotzdem_wechseln_oder_neu_laden(self):
        for fall in ("neuladen_trotzdem", "neuladen_eingefroren", "wechsel_trotzdem", "wechsel_eingefroren"):
            with self.subTest(fall):
                e = self.fahren(fall)
                ziel = self.zweites if "wechsel" in fall else self.projekt
                self.assertEqual([e["frage"], e["danach"], e["projekt"]], [True, True, str(ziel)])
                self.assertIn("DANACH", self.text(ziel))
                self.assertNotIn("WICHTIG", self.text(self.zweites))
                self.assertIn("WICHTIG", self.sicherungen())


if __name__ == "__main__":
    unittest.main()
