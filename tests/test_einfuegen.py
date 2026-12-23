"""Dateien einfügen: kopieren, verknüpfen, Namen, Platz, Abbruch und Reste nach einem Absturz."""
import errno
import json
import os
import signal
import subprocess
import sys
import tempfile
import time
import unicodedata
import unittest
from pathlib import Path
from unittest import mock

BASIS = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASIS / "schnittpult"))
import einfuegen  # noqa: E402
import server  # noqa: E402


class Grundlage(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.h = Path(t.name)
        self.wurzel = self.h / "Projekt"
        server.projekt_anlegen(self.wurzel)
        self.P = server.Projekt(self.wurzel)
        self.k = einfuegen.Kopierer(self.P, "abcdef0123456789")
        self.addCleanup(self.k.beenden)
        self.aussen = self.h / "Kamera"
        self.aussen.mkdir()
        self.addCleanup(setattr, einfuegen, "BREMSE", 0.0)

    def datei(self, name, inhalt=b"video", ordner=None):
        p = (ordner or self.aussen) / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(inhalt)
        return p

    def warten(self, frist=20):
        ende = time.monotonic() + frist
        while self.k.laeuft():
            self.assertLess(time.monotonic(), ende, "Kopieren wird nicht fertig")
            time.sleep(0.02)
        return self.k.lage()[-1]["dateien"]

    def einfuegen(self, *pfade, ordner="roh"):
        self.k.auftrag([str(p) for p in pfade], "S01", ordner)
        return self.warten()

    def teile(self):
        return [p for p in (self.wurzel / "material").rglob("*") if p.name.endswith(einfuegen.TEIL)]


class Kopieren(Grundlage):
    def test_von_aussen_wird_kopiert_nicht_verschoben(self):
        q = self.datei("clip 1.mp4", b"x" * 10_000_000)
        os.utime(q, (1_600_000_000, 1_600_000_000))
        for ordner in einfuegen.ORDNER:
            with self.subTest(ordner):
                d, = self.einfuegen(q, ordner=ordner) if ordner == "roh" else self.einfuegen(self.datei(f"{ordner}.mp4", ordner.encode() * 9), ordner=ordner)
                self.assertEqual(d["zustand"], "fertig", d)
                self.assertTrue(d["neu"])
                self.assertTrue(d["pfad"].startswith(f"material/{ordner}/"))
                self.assertEqual((self.wurzel / d["pfad"]).read_bytes(), Path(d["quelle"]).read_bytes())
                self.assertTrue(Path(d["quelle"]).exists())
        self.assertEqual((self.wurzel / "material/roh/clip 1.mp4").stat().st_mtime, 1_600_000_000)
        self.assertEqual(self.teile(), [])

    def test_im_projekt_und_im_materialordner_nur_verknuepfen(self):
        drin = self.datei("a.mp4", ordner=self.wurzel / "material/roh")
        extern = self.h / "Festplatte" / "Dreh"
        fest = self.datei("b.mov", ordner=extern)
        k = self.P.konfig()
        k["materialordner"] = ["material", "../Festplatte"]
        (self.wurzel / "projekt.json").write_text(json.dumps(k), "utf-8")
        a, b = self.einfuegen(drin, fest)
        self.assertEqual((a["zustand"], a["pfad"], a["neu"]), ("fertig", "material/roh/a.mp4", False))
        self.assertEqual((b["zustand"], b["pfad"], b["neu"]), ("fertig", "../Festplatte/Dreh/b.mov", False))
        self.assertEqual(sorted(p.name for p in (self.wurzel / "material/roh").iterdir()), ["a.mp4"])

    def test_gleicher_name_anderer_inhalt(self):
        self.datei("clip.mp4", b"alt", self.wurzel / "material/roh")
        d, = self.einfuegen(self.datei("clip.mp4", b"neu"))
        self.assertEqual(d["pfad"], "material/roh/clip (2).mp4")
        self.assertIn("neuem Namen", d["grund"])
        self.assertEqual((self.wurzel / "material/roh/clip.mp4").read_bytes(), b"alt")

    def test_nur_gross_klein_anders(self):
        """Windows, macOS und die meisten Cloud-Dienste halten clip.mp4 und CLIP.mp4 für dieselbe Datei."""
        probe = self.h / "gross_klein"
        probe.write_bytes(b"")
        if (self.h / "GROSS_KLEIN").exists():
            self.skipTest("Dateisystem unterscheidet Groß-/Kleinschreibung nicht")
        self.datei("clip.mp4", b"alt", self.wurzel / "material/roh")
        e, = self.einfuegen(self.datei("CLIP.mp4", b"noch einer"))
        self.assertEqual(e["pfad"], "material/roh/CLIP (2).mp4")
        self.assertEqual((self.wurzel / "material/roh/clip.mp4").read_bytes(), b"alt")

    def test_gleicher_inhalt_nur_verknuepfen(self):
        self.datei("vorhanden.mp4", b"gleich" * 1000, self.wurzel / "material/bearbeitet")
        d, = self.einfuegen(self.datei("anders benannt.mp4", b"gleich" * 1000))
        self.assertEqual((d["pfad"], d["neu"]), ("material/bearbeitet/vorhanden.mp4", False))
        self.assertIn("schon im Projekt", d["grund"])
        self.assertEqual(list((self.wurzel / "material/roh").iterdir()), [])

    def test_gleicher_inhalt_nur_auf_externer_platte(self):
        """Liegt derselbe Inhalt nur in einem externen Materialordner, bekämen ihn die anderen nicht: kopieren."""
        extern = self.h / "Festplatte"
        self.datei("kopie.mp4", b"extern" * 1000, extern)
        k = self.P.konfig()
        k["materialordner"] = ["material", "../Festplatte"]
        (self.wurzel / "projekt.json").write_text(json.dumps(k), "utf-8")
        d, = self.einfuegen(self.datei("download.mp4", b"extern" * 1000))
        self.assertEqual((d["pfad"], d["neu"]), ("material/roh/download.mp4", True))

    def test_doppelt_im_selben_auftrag(self):
        a, b = self.einfuegen(self.datei("eins.mp4", b"z" * 5000), self.datei("zwei.mp4", b"z" * 5000))
        self.assertEqual((a["pfad"], a["neu"]), ("material/roh/eins.mp4", True))
        self.assertEqual((b["pfad"], b["neu"]), ("material/roh/eins.mp4", False))

    def test_name_taucht_waehrend_des_kopierens_auf(self):
        einfuegen.BREMSE = 0.2
        self.k.auftrag([str(self.datei("neu.mp4", b"q" * (einfuegen.STUECK * 3)))], "S01", "roh")
        time.sleep(0.3)
        self.datei("neu.mp4", b"jemand anderes", self.wurzel / "material/roh")
        d, = self.warten()
        self.assertEqual(d["pfad"], "material/roh/neu (2).mp4")
        self.assertEqual((self.wurzel / "material/roh/neu.mp4").read_bytes(), b"jemand anderes")

    def test_uebersprungen(self):
        (self.aussen / "Ordner").mkdir()
        a, b, c, d = self.einfuegen(self.aussen / "Ordner", self.datei("text.txt"), self.aussen / "weg.mp4", "relativ.mp4")
        self.assertEqual([x["zustand"] for x in (a, b, c, d)], ["uebersprungen"] * 4)
        self.assertIn("Ordner", a["grund"])
        self.assertIn("Video", b["grund"])

    def test_zu_wenig_platz(self):
        q = self.datei("gross.mp4", b"g" * 1000)
        with mock.patch("shutil.disk_usage", return_value=mock.Mock(free=einfuegen.RESERVE)):
            with self.assertRaisesRegex(ValueError, "Nicht genug Platz"):
                self.k.auftrag([str(q)], "S01", "roh")
        self.assertEqual(self.k.lage(), [])

    def test_platz_geht_unterwegs_aus(self):
        def voll(_):
            raise OSError(errno.ENOSPC, "voll")
        with mock.patch("os.fsync", voll):
            d, = self.einfuegen(self.datei("a.mp4"))
        self.assertEqual((d["zustand"], d["grund"]), ("fehler", "Kein Platz mehr auf dem Laufwerk"))
        self.assertEqual(self.teile(), [])
        self.assertEqual(list((self.wurzel / "material/roh").iterdir()), [])

    def test_quelle_aendert_sich_waehrend_des_kopierens(self):
        einfuegen.BREMSE = 0.2
        q = self.datei("waechst.mp4", b"w" * (einfuegen.STUECK * 3))
        self.k.auftrag([str(q)], "S01", "roh")
        time.sleep(0.3)
        with open(q, "ab") as f:
            f.write(b"mehr")
        d, = self.warten()
        self.assertEqual(d["zustand"], "fehler")
        self.assertIn("geändert", d["grund"])
        self.assertEqual(list((self.wurzel / "material/roh").iterdir()), [])

    def test_abbrechen(self):
        einfuegen.BREMSE = 0.2
        self.k.auftrag([str(self.datei("lang.mp4", b"l" * (einfuegen.STUECK * 10))), str(self.datei("danach.mp4"))], "S01", "roh")
        time.sleep(0.3)
        self.assertTrue(self.k.laeuft())
        self.k.abbrechen()
        a, b = self.warten()
        self.assertEqual([a["zustand"], b["zustand"]], ["abgebrochen"] * 2)
        self.assertEqual(list((self.wurzel / "material/roh").iterdir()), [])

    def test_angehaengt(self):
        self.einfuegen(self.datei("a.mp4"))
        nr = self.k.lage()[0]["id"]
        self.k.angehaengt(nr, [0])
        self.assertTrue(self.k.lage()[0]["dateien"][0]["angehaengt"])
        self.k.angehaengt(nr, alles=True)
        self.assertEqual(self.k.lage(), [])

    def test_ohne_feste_links(self):
        with mock.patch("os.link", side_effect=PermissionError(errno.EPERM, "nein")):
            d, = self.einfuegen(self.datei("fat.mp4", b"f"))
        self.assertEqual(d["pfad"], "material/roh/fat.mp4")
        self.assertEqual(self.teile(), [])


class Namen(unittest.TestCase):
    def test_zielname(self):
        self.assertEqual(einfuegen.zielname('a:b*c?.mp4'), "a_b_c_.mp4")
        self.assertEqual(einfuegen.zielname("CON.mp4"), "_CON.mp4")
        self.assertEqual(einfuegen.zielname("com1.wav"), "_com1.wav")
        self.assertEqual(einfuegen.zielname("ende. .mp4"), "ende.mp4")
        nfd = unicodedata.normalize("NFD", "Müll.mp4")
        self.assertEqual(einfuegen.zielname(nfd), unicodedata.normalize("NFC", "Müll.mp4"))


class Reste(Grundlage):
    def test_nur_eigene_alte_teile_aufraeumen(self):
        o = self.wurzel / "material/roh"
        eigen_alt = self.datei(".a.mp4.abcdef0123456789-1-aa.part", ordner=o)
        eigen_neu = self.datei(".b.mp4.abcdef0123456789-2-bb.part", ordner=o)
        fremd_alt = self.datei(".c.mp4.ffffffffffffffff-3-cc.part", ordner=o)
        alt = time.time() - einfuegen.VERWAIST_NACH - 60
        for p in (eigen_alt, fremd_alt):
            os.utime(p, (alt, alt))
        einfuegen.Kopierer(self.P, "abcdef0123456789")
        self.assertEqual(sorted(p.name for p in o.iterdir()), sorted([eigen_neu.name, fremd_alt.name]))
        self.assertEqual(self.P.scannen()["neu"], [])  # Teildateien erscheinen nie als neues Material

    @unittest.skipIf(sys.platform == "win32", "SIGKILL")
    def test_absturz_mitten_im_kopieren(self):
        q = self.datei("gross.mp4", b"k" * (einfuegen.STUECK * 20))
        kind = subprocess.Popen([sys.executable, "-c", f"""
import sys, time
sys.path.insert(0, {str(BASIS / 'schnittpult')!r})
import einfuegen, server
from pathlib import Path
einfuegen.BREMSE = 0.3
k = einfuegen.Kopierer(server.Projekt(Path({str(self.wurzel)!r})), "abcdef0123456789")
k.auftrag([{str(q)!r}], "S01", "roh")
time.sleep(60)
"""])
        self.addCleanup(kind.kill)
        ende = time.monotonic() + 20
        while not self.teile():
            self.assertLess(time.monotonic(), ende)
            time.sleep(0.05)
        time.sleep(0.5)
        os.kill(kind.pid, signal.SIGKILL)
        kind.wait()
        teil, = self.teile()
        self.assertLess(teil.stat().st_size, q.stat().st_size)
        self.assertEqual(self.P.scannen()["neu"], [])
        neu = einfuegen.Kopierer(self.P, "abcdef0123456789")
        self.assertEqual(len(self.teile()), 1)  # könnte ein zweites Fenster sein: erst später weg
        neu.aufraeumen(jetzt=time.time() + einfuegen.VERWAIST_NACH + 1)
        self.assertEqual(self.teile(), [])
        self.assertEqual(list((self.wurzel / "material/roh").iterdir()), [])


class Schnittstelle(Grundlage):
    """Die Wege über den Server, wie die Oberfläche sie nutzt."""
    def test_api(self):
        server.Handler.projekt = self.P
        self.addCleanup(setattr, server.Handler, "projekt", None)
        import http.client
        s = server.plattform.LokalerServer(("127.0.0.1", 0), server.Handler)
        server.Handler.erlaubte_hosts = {f"127.0.0.1:{s.server_address[1]}"}
        import threading
        threading.Thread(target=s.serve_forever, daemon=True).start()
        self.addCleanup(s.server_close)
        self.addCleanup(s.shutdown)
        self.P._kopierer = self.k

        def rufen(art, pfad, body=None):
            c = http.client.HTTPConnection("127.0.0.1", s.server_address[1], timeout=10)
            kopf = {"Content-Type": "application/json", "Origin": f"http://127.0.0.1:{s.server_address[1]}"}
            c.request(art, pfad, json.dumps(body).encode() if body is not None else None, kopf)
            r = c.getresponse()
            try:
                return r.status, json.loads(r.read() or b"null")
            finally:
                c.close()
        code, a = rufen("POST", "/api/einfuegen", {"pfade": [str(self.datei("api.mp4"))], "szene": "S01", "ordner": "fremd"})
        self.assertEqual(code, 200, a)
        self.warten()
        code, lage = rufen("GET", "/api/einfuegen")
        self.assertEqual(lage[0]["dateien"][0]["pfad"], "material/fremd/api.mp4")
        self.assertEqual(rufen("POST", "/api/einfuegen", {"pfade": [], "szene": "../x", "ordner": "roh"})[0], 400)
        self.assertEqual(rufen("POST", "/api/dateien-waehlen", {})[0], 404)
        self.assertEqual(rufen("POST", "/api/einfuegen/angehaengt", {"id": a["id"], "alles": True})[0], 200)
        self.assertEqual(rufen("GET", "/api/einfuegen")[1], [])


if __name__ == "__main__":
    unittest.main()
