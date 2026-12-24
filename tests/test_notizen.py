"""Notizen: Zusammenführen, Papierkorb, Schnittexport, Zahl in der Szenenliste."""
import copy
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "schnittpult"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import schnitt  # noqa: E402
from mischen import daten_mischen  # noqa: E402
from test_papierkorb import Mit as _Mit, als_datei, daten, ohne_live  # noqa: E402


def notiz(i, text, **k):
    return {"id": i, "text": text, "von": "Kim", "am": "2026-01-02T10:00:00Z", "erledigt": False, **k}


STELLE = {"zitat": "Eins ä", "davor": "BILD: Hände\nOFF: ", "danach": "."}
BASIS = {"status": "geplant", "notiz": "", "clips": [], "raster": [], "notizen": [notiz("n1", "eins"), notiz("n2", "zwei", stelle=STELLE)]}


class Gleichzeitig(unittest.TestCase):
    def mische(self, m, f, b=BASIS):
        def fassung(tu):
            d = copy.deepcopy(b)
            tu(d)
            return d
        m, f = fassung(m), fassung(f)
        e, k = daten_mischen(b, m, f)
        if not k:
            self.assertEqual(daten_mischen(b, f, m), (e, []), "muss auf beiden Rechnern dasselbe ergeben")
        return e, k

    def test_beide_legen_an(self):
        e, k = self.mische(lambda d: d["notizen"].append(notiz("n3", "von mir")), lambda d: d["notizen"].append(notiz("n4", "vom anderen")))
        self.assertEqual((k, [n["id"] for n in e["notizen"]]), ([], ["n1", "n2", "n3", "n4"]))

    def test_beide_legen_die_erste_an(self):
        b = {k: v for k, v in BASIS.items() if k != "notizen"}
        e, k = self.mische(lambda d: d.update(notizen=[notiz("n3", "a")]), lambda d: d.update(notizen=[notiz("n4", "b")]), b)
        self.assertEqual((k, sorted(n["id"] for n in e["notizen"])), ([], ["n3", "n4"]))

    def test_abhaken_und_umschreiben(self):
        e, k = self.mische(lambda d: d["notizen"][0].update(erledigt=True), lambda d: d["notizen"][0].update(text="eins, genauer"))
        self.assertEqual((k, e["notizen"][0]["erledigt"], e["notizen"][0]["text"]), ([], True, "eins, genauer"))
        e, k = self.mische(lambda d: d["notizen"][0].update(erledigt=True), lambda d: d["notizen"][0].update(erledigt=True))
        self.assertEqual(k, [])

    def test_loeschen(self):
        e, k = self.mische(lambda d: d["notizen"].pop(0), lambda d: d["notizen"][1].update(erledigt=True))
        self.assertEqual((k, [(n["id"], n["erledigt"]) for n in e["notizen"]]), ([], [("n2", True)]))
        e, k = self.mische(lambda d: d["notizen"].pop(0), lambda d: d["notizen"][0].update(text="noch wichtig"))
        self.assertEqual(len(k), 1, "gelöscht gegen umgeschrieben: nachfragen")
        self.assertIn("noch wichtig", json.dumps(e, ensure_ascii=False))
        self.assertTrue(k[0]["ort"].startswith("Notiz"))

    def test_beide_schreiben_dieselbe_um(self):
        _, k = self.mische(lambda d: d["notizen"][0].update(text="so"), lambda d: d["notizen"][0].update(text="anders"))
        self.assertEqual((len(k), k[0]["beide"]), (1, True))


class ImProjekt(_Mit):
    def setUp(self):
        super().setUp()
        self.lege("szenen/S01.json", als_datei(daten("S01", notizen=[
            notiz("n1", "Schärfe prüfen"), notiz("n2", "Stimmt das?", stelle=STELLE), notiz("n3", "erledigt", erledigt=True)])))
        self.oeffnen()

    def test_loeschen_und_zurueck(self):
        alt = self.bild()
        for liste, kennung, titel in (("notizen", "n2", "Stimmt das?"), ("notiz", None, "Notiz zu S01 ü")):
            nr = self.K.teil_loeschen("S01", liste, kennung)["id"]
            d = json.loads(self.lies("szenen/S01.json"))
            self.assertEqual((d["notiz"] == "", len(d["notizen"])), (True, 3) if liste == "notiz" else (False, 2))
            self.assertEqual([(e["art"], e["titel"]) for e in self.eintraege()], [("notiz", titel)])
            self.K.wiederherstellen(nr)
            self.assertEqual(self.bild(), alt)
        with self.assertRaises(ValueError):
            self.K.teil_loeschen("S03", "notizen", "n1")

    def test_offene_gehen_in_die_marker(self):
        z = {e["id"]: e["notiz"] for e in schnitt.zeitleiste(self.P)["eintraege"]}
        self.assertEqual(z["S01"], "Notiz zu S01 ü | Schärfe prüfen | „Eins ä“ Stimmt das?")
        self.assertEqual(z["S02"], "Notiz zu S02 ü")

    def test_zahl_fuer_die_szenenliste(self):
        kurz = self.P.szenen_kurz()
        self.assertEqual((kurz["S01"]["notizen"], kurz["S02"]["notizen"]), (3, 1))
        self.assertEqual(kurz["S01"]["stellen"], [{"id": "n2", **STELLE}])
        if self.live:
            self.assertEqual(self.P.live.lage()["szenen"]["S01"]["notizen"], 3)

    def test_unsinn_stoert_nicht(self):
        for unsinn in ("x", None, [1, None, {"id": "a"}, {"text": 5, "stelle": "x"}]):
            self.lege("szenen/S01.json", als_datei(daten("S01", notizen=unsinn)))
            self.oeffnen()
            self.P.szenen_kurz()
            schnitt.zeitleiste(self.P)
            self.P.uebersicht()


ImProjektOhneLive = type("ImProjektOhneLive", (ImProjekt,), {"live": False, "__module__": __name__})
del ohne_live

if __name__ == "__main__":
    unittest.main()
