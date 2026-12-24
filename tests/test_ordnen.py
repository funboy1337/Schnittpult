"""Kapitel umsortieren und umbenennen, Szenen und Clips verschieben. Läuft mit und ohne Live-Abgleich."""
import json
import os
import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_papierkorb import OFEN, TEIG, Mit as _Mit, Stromausfall, als_datei, daten, ohne_live as _ohne_live  # noqa: E402
import papierkorb  # noqa: E402
import server  # noqa: E402


def ohne_live(k):
    return type(k.__name__ + "OhneLive", (k,), {"live": False, "__module__": __name__})


class Grund(_Mit):
    def setUp(self):
        super().setUp()
        self.lege("skript/03-schluss.md", "Ohne Überschrift\n")
        self.oeffnen()

    @property
    def O(self):
        return self.P.ordnen

    def folge(self):
        return [k["datei"][:2] for k in self.P.kapitel_liste()]

    def szenen(self, datei="01-teig.md"):
        return [s["id"] for s in self.P.szenen_parsen(self.lies(f"skript/{datei}"))]


class Kapitel(Grund):
    def test_reihenfolge(self):
        self.assertEqual(self.folge(), ["01", "02", "03"])
        self.O.kapitel_verschieben("03-schluss.md", -1)
        self.assertEqual(self.folge(), ["01", "03", "02"])
        self.O.kapitel_verschieben("01-teig.md", 1)
        self.assertEqual(self.folge(), ["03", "01", "02"])
        self.assertEqual(json.loads(self.lies("projekt.json"))["kapitelfolge"], ["03-schluss.md", "01-teig.md", "02-ofen.md"])
        self.assertEqual(sorted(p.name for p in (self.w / "skript").iterdir()), ["01-teig.md", "02-ofen.md", "03-schluss.md"])
        for datei, r in (("03-schluss.md", -1), ("02-ofen.md", 1), ("gibtsnicht.md", 1)):
            with self.assertRaises(ValueError):
                self.O.kapitel_verschieben(datei, r)
        # Neue Kapitel kommen nach Dateiname dahinter, verschwundene stören nicht
        self.lege("skript/00-vorspann.md", "# Vorspann\n")
        (self.w / "skript/01-teig.md").unlink()
        self.oeffnen()
        self.assertEqual(self.folge(), ["03", "02", "00"])

    def test_alles_nutzt_dieselbe_reihenfolge(self):
        self.O.kapitel_verschieben("02-ofen.md", -1)
        self.assertEqual([k["datei"][:2] for k in self.P.uebersicht()["kapitel"]], ["02", "01", "03"])
        self.assertLess(self.P.skript_md().index("# Ofen"), self.P.skript_md().index("# Teig"))
        self.assertLess(self.P.skript_html().index("<h1>Ofen"), self.P.skript_html().index("<h1>Teig"))
        import schnitt
        self.assertEqual([e["id"] for e in schnitt.zeitleiste(self.P)["eintraege"]], ["S04", "S01", "S02", "S03"])
        csv = self.P.quellen_csv(False).decode("utf-8-sig")
        self.assertEqual(re.findall(r"^[^;]*;(S\d\d);", csv, re.M)[0], "S04")

    def test_unsinn_in_der_datei(self):
        for unsinn in ("x", None, 5, [1, None, "../x", "02-ofen.md", "02-ofen.md"]):
            self.lege("projekt.json", json.dumps({"titel": "Test", "kapitelfolge": unsinn}))
            self.oeffnen()
            self.assertEqual(sorted(self.folge()), ["01", "02", "03"])

    def test_geloeschtes_kapitel_kommt_an_seinen_platz_zurueck(self):
        self.O.kapitel_verschieben("02-ofen.md", -1)
        nr = self.K.kapitel_loeschen("02-ofen.md")["id"]
        self.assertEqual(self.folge(), ["01", "03"])
        self.O.kapitel_verschieben("03-schluss.md", -1)
        self.K.wiederherstellen(nr)
        self.assertEqual(self.folge(), ["02", "03", "01"])

    def test_umbenennen(self):
        self.O.kapitel_umbenennen("02-ofen.md", "Der  Ofen ")
        self.assertEqual(self.lies("skript/02-ofen.md"), OFEN.replace("# Ofen", "# Der Ofen"))
        self.O.kapitel_umbenennen("03-schluss.md", "Schluss")
        self.assertEqual(self.lies("skript/03-schluss.md"), "# Schluss\n\nOhne Überschrift\n")
        self.assertEqual([k["titel"] for k in self.P.kapitel_liste()], ["Teig", "Der Ofen", "Schluss"])
        with self.assertRaises(ValueError):
            self.O.kapitel_umbenennen("02-ofen.md", " \n ")


class Verschieben(Grund):
    def test_szene_in_anderes_kapitel_und_zurueck(self):
        alt = self.bild()
        r = self.O.szene_verschieben("01-teig.md", "S02", "02-ofen.md")
        self.assertEqual((self.szenen(), self.szenen("02-ofen.md")), (["S01", "S03"], ["S04", "S02"]))
        self.assertEqual(json.loads(self.lies("szenen/S02.json")), daten("S02"))
        self.assertIn(':::\n\n::: szene S02 "Ruhen"\nOFF: Zwei.\n:::\n', self.lies("skript/02-ofen.md"))
        self.O.szene_verschieben("02-ofen.md", "S02", "01-teig.md", stelle=r["stelle"])
        self.assertEqual(self.bild(), alt)
        with self.assertRaises(ValueError):
            self.O.szene_verschieben("01-teig.md", "S02", "01-teig.md")
        with self.assertRaises(ValueError):
            self.O.szene_verschieben("01-teig.md", "S02", "99-nirgends.md")

    def test_clip_mit_seinen_rasterzeilen_und_zurueck(self):
        alt = self.bild()
        r = self.O.clip_verschieben("S01", "c-S01-a", "S04")
        a, b = (json.loads(self.lies(f"szenen/{s}.json")) for s in ("S01", "S04"))
        self.assertEqual([c["id"] for c in a["clips"]], ["c-S01-b"])
        self.assertEqual([x["id"] for x in a["raster"]], ["r-S01-2"])
        self.assertEqual(b["clips"][-1], daten("S01")["clips"][0])
        self.assertEqual(b["raster"][-1], daten("S01")["raster"][0])
        self.O.clip_verschieben("S04", "c-S01-a", "S01", stelle=r["stelle"])
        self.assertEqual(self.bild(), alt)
        (self.w / "szenen/S04.json").unlink()  # Szene steht im Skript, hat aber noch keine Datei
        self.oeffnen()
        self.O.clip_verschieben("S01", "c-S01-a", "S04")
        self.assertEqual(json.loads(self.lies("szenen/S04.json"))["status"], "geplant")
        for ziel in ("S01", "S99"):
            with self.assertRaises(ValueError):
                self.O.clip_verschieben("S01", "c-S01-b", ziel)

    def test_abbruch_nach_jedem_schritt(self):
        """Dazwischen darf etwas doppelt sein, aber nie fehlen."""
        self.addCleanup(setattr, papierkorb, "SCHRITT", papierkorb.SCHRITT)
        for tu in (lambda O: O.szene_verschieben("01-teig.md", "S02", "02-ofen.md"), lambda O: O.clip_verschieben("S01", "c-S01-a", "S04")):
            for n in (1, 2, 3):
                self.frisch()
                self.zaehler = 0

                def schritt(name):
                    self.zaehler += 1
                    if self.zaehler == n:
                        raise Stromausfall
                papierkorb.SCHRITT = schritt
                try:
                    tu(self.O)
                    fertig = True
                except Stromausfall:
                    fertig = False
                papierkorb.SCHRITT = lambda name: None
                self.oeffnen()
                self.assertIn("S02", self.szenen() + self.szenen("02-ofen.md"))
                da = [c["id"] for s in ("S01", "S04") for c in json.loads(self.lies(f"szenen/{s}.json"))["clips"]]
                self.assertIn("c-S01-a", da)
            self.assertTrue(fertig)
            self.assertEqual(self.zaehler, 2)

    def test_gleichzeitig_mit_dem_anderen_geraet(self):
        """Robin tippt in der Szene, während sie hier in ein anderes Kapitel kommt: Es wird nachgefragt, nichts fällt weg."""
        if not self.live:
            return
        B = self.oeffnen(self.w)
        v = B.live.stand["skript/01-teig.md"]["version"]
        B.live.hier("01-teig.md", "S02")
        self.O.szene_verschieben("01-teig.md", "S02", "02-ofen.md")
        self.runde(B)
        r = B.live.abgleichen("kapitel", "01-teig.md", v, TEIG.replace("Zwei.", "Zwei, weiter."))
        self.assertEqual(len(r["konflikte"]), 1)


KapitelOhneLive, VerschiebenOhneLive = map(ohne_live, (Kapitel, Verschieben))
del Grund

if __name__ == "__main__":
    unittest.main()
