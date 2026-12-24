"""macOS-Weichen, die sich auch unter Linux prüfen lassen: Ordner, Umlaute (NFD/NFC), Groß/klein, nur online."""
import json
import sys
import tempfile
import unicodedata
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

BASIS = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASIS / "schnittpult"))
import plattform  # noqa: E402
import server  # noqa: E402

NFD = lambda t: unicodedata.normalize("NFD", t)  # noqa: E731
NFC = lambda t: unicodedata.normalize("NFC", t)  # noqa: E731


class Ordner(unittest.TestCase):
    def test_application_support(self):
        heim = Path("/Users/x")
        for f in (plattform.konfig_ordner, plattform.daten_ordner):
            self.assertEqual(f(umgebung={"XDG_CONFIG_HOME": "/falsch"}, heim=heim, windows=False, mac=True),
                             heim / "Library/Application Support/Schnittpult")


class Pfade(unittest.TestCase):
    def test_vergleich_auf_dem_mac(self):
        v = lambda p: plattform.vergleichspfad(p, windows=False, mac=True)  # noqa: E731
        self.assertEqual(v("material/Ä.MP4"), v(NFD("material/ä.mp4")))
        self.assertNotEqual(v("a\\b.mp4"), v("a/b.mp4"))  # „\\“ ist auf dem Mac ein Zeichen, kein Trenner
        linux = lambda p: plattform.vergleichspfad(p, windows=False, mac=False)  # noqa: E731
        self.assertEqual(linux(NFD("ä.mp4")), linux(NFC("ä.mp4")))
        self.assertNotEqual(linux("A.mp4"), linux("a.mp4"))

    def test_gespeichert_wird_nfc(self):
        self.assertEqual(plattform.projekt_pfad(Path("/p") / NFD("material/Übung ä.mp4"), Path("/p")), NFC("material/Übung ä.mp4"))


class ProjektVomMac(unittest.TestCase):
    """Ein Projekt, dessen Dateinamen auf dem Mac zerlegt (NFD) angelegt wurden, geöffnet unter Linux."""
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.w = Path(t.name) / "Projekt"
        server.projekt_anlegen(self.w)
        (self.w / "skript" / NFD("02-über.md")).write_text('# Über\n\n::: szene S10 "x"\n:::\n', "utf-8")
        ordner = self.w / NFD("material/roh/Drehtag Grün")
        ordner.mkdir(parents=True)
        (ordner / NFD("Ä.mp4")).write_bytes(b"x")
        (self.w / "szenen/S10.json").write_text(json.dumps({"clips": [
            {"id": "c1", "pfad": NFC("material/roh/Drehtag Grün/Ä.mp4"), "art": "roh"}]}), "utf-8")
        self.P = server.Projekt(self.w)

    def test_clip_wird_gefunden(self):
        p = self.P.medium_pfad(NFC("material/roh/Drehtag Grün/Ä.mp4"))
        self.assertIsNotNone(p)
        self.assertTrue(p.is_file())
        self.assertTrue(self.P.clips_ergaenzen(self.P.szene_laden("S10"))["clips"][0]["_vorhanden"])

    def test_scan_sieht_ihn_als_zugeordnet(self):
        self.assertEqual([n["pfad"] for n in self.P.scannen()["neu"] if "Drehtag" in n["pfad"]], [])

    def test_kapitel_in_beiden_formen(self):
        namen = [k["datei"] for k in self.P.kapitel_liste()]
        self.assertIn(NFD("02-über.md"), namen)
        for name in (NFC("02-über.md"), NFD("02-über.md")):
            p = self.P.kapitel_pfad(name)
            self.assertTrue(p.is_file(), name)
            self.assertIn("Über", self.P.lesen(p))

    def test_name_kommt_von_der_platte(self):
        """Das Dateisystem des Mac findet eine Datei unter beiden Schreibweisen. Es zählt die, die im Ordner steht."""
        with mock.patch.object(Path, "exists", return_value=True):
            for name in (NFC("02-über.md"), NFD("02-über.md")):
                self.assertEqual(self.P.kapitel_pfad(name).name, NFD("02-über.md"))


class NurOnline(unittest.TestCase):
    def test_erkennen(self):
        self.assertTrue(plattform.nur_online("x", SimpleNamespace(st_flags=plattform.SF_DATALESS)))
        self.assertTrue(plattform.nur_online("x", SimpleNamespace(st_file_attributes=0x00400000)))
        self.assertFalse(plattform.nur_online("x", SimpleNamespace(st_flags=0)))
        self.assertFalse(plattform.nur_online(Path(__file__)))

    def test_nicht_herunterladen(self):
        with tempfile.TemporaryDirectory() as t:
            w = Path(t)
            server.projekt_anlegen(w)
            p = w / "material/roh/wolke.mp4"
            p.write_bytes(b"x")
            P = server.Projekt(w)
            P.ffprobe = P.ffmpeg = "/gibt/es/nicht"
            bild = w / "material/roh/wolke.jpg"
            bild.write_bytes(b"x")
            with mock.patch("plattform.nur_online", return_value=True), mock.patch("subprocess.run") as lauf:
                self.assertEqual(P.probe(p), {"nur_online": True})
                self.assertIsNone(P.vorschaubild(p))
                self.assertIsNone(P.vorschaubild(bild))  # sonst läge das Original als Vorschau im Browser
                lauf.assert_not_called()


if __name__ == "__main__":
    unittest.main()
