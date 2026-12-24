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
        self.h = Path(t.name).resolve()  # macOS: /var ist ein Verweis auf /private/var
        self.projekt, self.zweites = self.h / "Eins", self.h / "Zwei"
        for p in (self.projekt, self.zweites):
            shutil.copytree(BASIS / "beispielprojekt", p, ignore=shutil.ignore_patterns(".cache"))
        if sys.platform == "darwin":  # Einstellungen und Daten liegen dort zusammen in ~/Library/Application Support
            konfig = self.daten = self.h / "Library" / "Application Support" / "Schnittpult"
        else:
            konfig, self.daten = self.h / "konfig" / "schnittpult", self.h / "daten" / "schnittpult"
        konfig.mkdir(parents=True)
        (konfig / "live.json").write_text(json.dumps({"an": live, "name": "", "geraet": "ab" * 8}), "utf-8")
        umgebung = {**os.environ, "HOME": str(self.h), "XDG_DATA_HOME": str(self.h / "daten"), "XDG_CONFIG_HOME": str(self.h / "konfig")}
        if sys.platform != "darwin":  # macOS: mit offscreen auf GitHub durchweg rot; dort gibt es eine echte Bildschirmsitzung
            umgebung["QT_QPA_PLATFORM"] = "offscreen"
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
        # Endet das Programm, während socketserver gerade so eine Meldung schreibt, bricht sie nach der ersten Zeile ab
        # (auf GitHub unter macOS gesehen). Nur dieser abgeschnittene letzte Block zählt nicht; jeder andere schon.
        if rest and re.search(r"Exception occurred during processing of request from .*\nTraceback \(most recent call last\):\n?\Z",
                              rest[-1]):
            rest[-1] = rest[-1][:rest[-1].rindex("Exception occurred")]
        fehler = [b for b in rest if "Traceback" in b]
        self.assertEqual(fehler, [], "\n".join(b[-3000:] for b in fehler))
        return dict(self.gesehen)

    def text(self, projekt=None, art="skript/*.md"):
        return "".join(p.read_text("utf-8") for p in (projekt or self.projekt).glob(art))

    def sicherungen(self):
        return "".join(p.read_text("utf-8") for p in (self.daten / "sicherungen").rglob("*") if p.is_file())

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

    # ---- Dateien einfügen (1.4.0)
    def clips(self, sid="S01", projekt=None):
        return [c["pfad"] for c in json.loads(((projekt or self.projekt) / f"szenen/{sid}.json").read_text("utf-8"))["clips"]]

    def teile(self):
        return [p.name for p in (self.projekt / "material").rglob("*.part")]

    def test_dateien_ins_fenster_ziehen(self):
        e = self.fahren("ziehen", live=False)
        self.assertTrue(e["kopieren statt verschieben"])
        self.assertIn("material/roh/drauf.mp4", self.clips())
        self.assertTrue((self.projekt / "material/roh/drauf.mp4").is_file())
        self.assertTrue((self.h / "aussen/drauf.mp4").is_file())  # Original bleibt
        self.assertNotIn("material/roh/S01_teig_kneten (2).mp4", self.clips())  # lag schon im Projekt: nur verknüpfen
        self.assertEqual(e["clips"].count("material/roh/S01_teig_kneten.mp4"), self.clips().count("material/roh/S01_teig_kneten.mp4"))

    def test_beenden_waehrend_des_kopierens(self):
        for fall in ("schliessen_warten", "update_warten", "wechsel_warten"):
            with self.subTest(fall):
                e = self.fahren("kopieren_" + fall)
                self.assertTrue(e["frage"])
                self.assertIn("material/roh/lang.mp4", self.clips())
                self.assertEqual(self.teile(), [])
                if "wechsel" in fall:
                    self.assertEqual(e["projekt"], str(self.zweites.resolve()))
        for fall in ("schliessen_abbrechen", "wechsel_abbrechen"):
            with self.subTest(fall):
                e = self.fahren("kopieren_" + fall)
                self.assertTrue(e["frage"])
                self.assertNotIn("material/roh/lang.mp4", self.clips())
                self.assertFalse((self.projekt / "material/roh/lang.mp4").exists())
                self.assertEqual(self.teile(), [])
        for fall in ("schliessen_weiter", "update_weiter"):
            with self.subTest(fall):
                e = self.fahren("kopieren_" + fall)
                self.assertEqual([e[k] for k in ("frage", "fenster", "projekt", "neustart")], [True, True, str(self.projekt.resolve()), False])
                self.assertIn("material/roh/lang.mp4", self.clips())

    def test_ueberholte_abfrage(self):
        e = self.fahren("ueberholt", live=False)
        self.assertFalse(e.get("hängt mit Frage"))  # ohne Frage schließt das Fenster, bevor das gemeldet wird
        self.assertIn("material/roh/ueberholt.mp4", self.clips())

    def test_szene_draussen_geaendert(self):
        self.fahren("aussen_geaendert", live=False)
        self.assertIn("material/roh/draussen.mp4", self.clips())
        self.assertEqual(json.loads((self.projekt / "szenen/S01.json").read_text("utf-8"))["notiz"], "von draußen geändert")

    def test_sofort_nach_dem_einfuegen_schliessen(self):
        e = self.fahren("sofort_schliessen")
        hinweis = f"Clips: {self.clips()}\n{self.log[-4000:]}"
        self.assertIn("material/roh/sofort.mp4", self.clips(), hinweis)  # zuerst: ging der Auftrag verloren?
        self.assertTrue(e.get("frage"), hinweis)

    def test_schliessen_vor_dem_dialogende(self):
        """Der Klick auf „Einfügen“ zählt sofort, nicht erst mit dem späteren close-Ereignis des Dialogs."""
        e = self.fahren("klick_vor_dialogende")
        self.assertTrue(e["sofort unterwegs"], "Der Auftrag wartet auf das close-Ereignis des Dialogs")
        self.assertTrue(e["auftrag bekannt"], self.log[-3000:])
        self.assertIn("material/roh/knapp.mp4", self.clips())

    def test_kopieren_waehrend_wechsel_und_neuladen(self):
        e = self.fahren("kopieren_unterwegs_wechseln", live=False)
        self.assertTrue(e["laeuft noch"])
        self.assertIn("material/roh/unterwegs.mp4", self.clips())
        for sid in ("S02", "S04"):
            if (self.projekt / f"szenen/{sid}.json").exists():
                self.assertNotIn("material/roh/unterwegs.mp4", self.clips(sid))

    def test_eintragen_scheitert_erst(self):
        for live in (False, True):
            with self.subTest(live=live):
                e = self.fahren("kopieren_eintragen_scheitert", live=live)
                self.assertTrue(e["noch nicht eingetragen"])
                self.assertIn("material/roh/hakt.mp4", e["clips"])
                self.assertIn("material/roh/hakt.mp4", self.clips())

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
