"""Windows-Verhalten, soweit es sich ohne Windows prüfen lässt. Läuft auf beiden Systemen:
    python -m unittest discover -s tests -v
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path, PurePosixPath, PureWindowsPath
from unittest import mock

BASIS = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASIS / "schnittpult"))
import plattform  # noqa: E402
import schnitt  # noqa: E402
import server  # noqa: E402

WIN = PureWindowsPath


class Ordner(unittest.TestCase):
    def test_windows(self):
        heim = WIN(r"C:\Users\Testkonto Ü")
        env = {"APPDATA": r"D:\Profil\Roaming", "LOCALAPPDATA": r"D:\Profil\Local"}
        self.assertEqual(plattform.konfig_ordner(env, heim, True, mac=False), WIN(r"D:\Profil\Roaming\Schnittpult"))
        self.assertEqual(plattform.daten_ordner(env, heim, True, mac=False), WIN(r"D:\Profil\Local\Schnittpult"))
        self.assertEqual(plattform.konfig_ordner({}, heim, True, mac=False), heim / "AppData/Roaming/Schnittpult")
        self.assertEqual(plattform.daten_ordner({}, heim, True, mac=False), heim / "AppData/Local/Schnittpult")

    def test_linux_unveraendert(self):
        heim = PurePosixPath("/home/a")
        self.assertEqual(str(plattform.konfig_ordner({}, heim, False, mac=False)), "/home/a/.config/schnittpult")
        self.assertEqual(str(plattform.daten_ordner({}, heim, False, mac=False)), "/home/a/.local/share/schnittpult")
        self.assertEqual(str(plattform.konfig_ordner({"XDG_CONFIG_HOME": "/x"}, heim, False, mac=False)), "/x/schnittpult")


class Projektpfade(unittest.TestCase):
    def test_relativ_mit_schraegstrich(self):
        w = WIN(r"C:\Filme\Mein Projekt")
        self.assertEqual(plattform.projekt_pfad(w / r"material\roh\Grüße 1.mp4", w), "material/roh/Grüße 1.mp4")
        self.assertEqual(plattform.projekt_pfad(WIN(r"C:\Filme\Karte 2\a.mp4"), w), "../Karte 2/a.mp4")
        self.assertEqual(plattform.projekt_pfad(WIN(r"c:\filme\mein projekt\a.mp4"), w), "a.mp4")

    def test_anderes_laufwerk_bleibt_absolut(self):
        w = WIN(r"C:\Filme")
        self.assertEqual(plattform.projekt_pfad(WIN(r"E:\DCIM\a.mp4"), w), "E:/DCIM/a.mp4")
        self.assertEqual(plattform.projekt_pfad(WIN(r"\\nas\film\a.mp4"), w), "//nas/film/a.mp4")

    def test_linux(self):
        self.assertEqual(plattform.projekt_pfad(PurePosixPath("/p/m/ä b.mp4"), PurePosixPath("/p")), "m/ä b.mp4")
        self.assertEqual(plattform.schraegstriche("a\\b", False), "a\\b")

    def test_vergleich(self):
        v = plattform.vergleichspfad
        self.assertEqual(v(r"Material\Roh\.\A.mp4", True), v("material/roh/a.MP4", True))
        self.assertNotEqual(v("A.mp4", False, mac=False), v("a.mp4", False, mac=False))

    @unittest.skipIf(plattform.WINDOWS, "nur unter Linux sinnvoll")
    def test_backslash_projekt_unter_linux(self):
        with tempfile.TemporaryDirectory() as t:
            w = Path(t).resolve()
            (w / "material").mkdir()
            (w / "material" / "a.mp4").write_bytes(b"x")
            self.assertEqual(server.Projekt(w).medium_pfad("material\\a.mp4"), w / "material" / "a.mp4")


class Uri(unittest.TestCase):
    def test_formen(self):
        for pfad, uri, mlt in [
            (r"C:\Filme\Käse & Brot\a #1 100%.mp4", "file:///C:/Filme/K%C3%A4se%20%26%20Brot/a%20%231%20100%25.mp4",
             "C:/Filme/Käse & Brot/a #1 100%.mp4"),
            (r"\\nas\Film Archiv\ü.mov", "file://nas/Film%20Archiv/%C3%BC.mov", "//nas/Film Archiv/ü.mov"),
            ("\\\\?\\D:\\lang\\a.mp4", "file:///D:/lang/a.mp4", "D:/lang/a.mp4"),
            ("\\\\?\\UNC\\nas\\x\\a.mp4", "file://nas/x/a.mp4", "//nas/x/a.mp4"),
            ("/home/a/ä b.mp4", "file:///home/a/%C3%A4%20b.mp4", "/home/a/ä b.mp4"),
            ("/home/a/back\\slash.mp4", "file:///home/a/back%5Cslash.mp4", "/home/a/back\\slash.mp4"),
        ]:
            with self.subTest(pfad):
                self.assertEqual(plattform.datei_uri(pfad), uri)
                self.assertEqual(plattform.mlt_pfad(pfad), mlt)


class Exporte(unittest.TestCase):
    """Echte Timeline des Beispielprojekts, aber mit Windows-Pfaden."""

    def setUp(self):
        self.wurzel = r"C:\Users\Testkonto Ü\Filme & Mehr"
        self.z = schnitt.zeitleiste(server.Projekt(BASIS / "beispielprojekt"), "film", "fallback", 25)
        self.clips = [e for e in self.z["eintraege"] if e["typ"] == "clip"]
        self.assertGreaterEqual(len(self.clips), 4)
        for n, e in enumerate(self.clips):
            e["name"] = f"Größe {n} <neu>.mp4"
            e["pfad"] = str(WIN(self.wurzel) / "material" / e["name"])

    def test_fcpxml(self):
        text = schnitt.fcpxml(self.z)
        self.assertEqual(schnitt.fcpxml_pruefen(text), [])
        srcs = [m.get("src") for m in ET.fromstring(text.split("<!DOCTYPE fcpxml>")[1]).iter("media-rep")]
        self.assertEqual(len(srcs), len(self.clips))
        for src, e in zip(srcs, self.clips):
            u = urllib.parse.urlsplit(src)
            self.assertEqual((u.scheme, u.netloc, u.query, u.fragment), ("file", "", "", ""))
            self.assertEqual(WIN(urllib.parse.unquote(u.path)[1:]), WIN(e["pfad"]))

    def test_kdenlive(self):
        text = schnitt.kdenlive(self.z, self.wurzel)
        self.assertEqual(schnitt.kdenlive_pruefen(text, self.z), [])
        root = ET.fromstring(text.split("?>", 1)[1])
        self.assertEqual(root.get("root"), "C:/Users/Testkonto Ü/Filme & Mehr")
        res = {p.findtext("property[@name='resource']") for p in root.iter("producer")}
        for e in self.clips:
            self.assertIn(e["pfad"].replace("\\", "/"), res)

    def test_edl(self):
        text = schnitt.edl(self.z)
        self.assertEqual(schnitt.edl_pruefen(text, 25), [])
        for e in self.clips:
            self.assertIn(f"* FROM CLIP NAME: {e['name']}\r\n* SOURCE FILE: {e['pfad']}\r\n", text)


class Dateien(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.o = Path(t.name).resolve()

    def test_ersetzen_wartet_unter_windows(self):
        a, b = self.o / "a", self.o / "b"
        a.write_text("neu"), b.write_text("alt")
        echt, versuche = os.replace, []

        def gesperrt(q, z):
            versuche.append(1)
            if len(versuche) < 4:
                raise PermissionError(13, "gesperrt")
            return echt(q, z)
        with mock.patch("os.replace", gesperrt):
            plattform.ersetzen(a, b, windows=True)
        self.assertEqual((b.read_text(), len(versuche)), ("neu", 4))

    def test_hilfsprogramme_lesen_die_eingabe_nicht_mit(self):
        """ffmpeg liest sonst mit, was für das Schnittpult bestimmt ist."""
        kind = "import sys; sys.stdin.read()"
        eltern = (f"import subprocess, sys; sys.path.insert(0, {str(BASIS / 'schnittpult')!r}); import plattform; "
                  f"subprocess.run([sys.executable, '-c', {kind!r}], **plattform.prozess_optionen()); print(sys.stdin.read())")
        r = subprocess.run([sys.executable, "-c", eltern], input="für uns", capture_output=True, text=True, timeout=60,
                           encoding="utf-8", env={**os.environ, "PYTHONUTF8": "1"})
        self.assertEqual(r.stdout.strip(), "für uns", r.stderr)

    def test_ersetzen_gibt_auf_und_raeumt_auf(self):
        a, b = self.o / "a", self.o / "b"
        for windows, frist in ((True, 0.1), (False, 3)):
            a.write_text("neu"), b.write_text("alt")
            with mock.patch("os.replace", side_effect=PermissionError(13, "gesperrt")), self.assertRaises(PermissionError):
                plattform.ersetzen(a, b, windows=windows, frist=frist)
            self.assertFalse(a.exists())
            self.assertEqual(b.read_text(), "alt")

    @unittest.skipUnless(plattform.WINDOWS, "braucht echte Windows-Dateisperren")
    def test_ersetzen_bei_offener_datei(self):
        a, b = self.o / "a", self.o / "b"
        a.write_text("neu"), b.write_text("alt")
        offen = open(b)
        threading.Timer(0.5, offen.close).start()
        plattform.ersetzen(a, b)
        self.assertEqual(b.read_text(), "neu")

    def test_crlf_und_bom(self):
        server.projekt_anlegen(self.o, "Tést")
        self.assertNotIn(b"\r", (self.o / "projekt.json").read_bytes())
        self.assertNotIn(b"\r", (self.o / "skript" / "01-anfang.md").read_bytes())
        k = (self.o / "projekt.json").read_text("utf-8")
        (self.o / "projekt.json").write_bytes(b"\xef\xbb\xbf" + k.replace("\n", "\r\n").encode())
        (self.o / "skript" / "01-anfang.md").write_bytes(
            '\ufeff# Überschrift\r\n\r\n::: szene S01 "Tür" dauer=0:10\r\nOFF: Hallo.\r\n:::\r\n'.encode())
        P = server.Projekt(self.o)
        self.assertEqual(P.konfig()["titel"], "Tést")
        self.assertEqual(P.kapitel_liste()[0]["titel"], "Überschrift")
        s = P.uebersicht()["kapitel"][0]["szenen"]
        self.assertEqual([(x["id"], x["titel"], x["dauer"]) for x in s], [("S01", "Tür", 10)])
        self.assertNotIn("\r", P.skript_md())

    def test_scan_speichert_schraegstriche(self):
        shutil.copytree(BASIS / "beispielprojekt", self.o / "p", ignore=shutil.ignore_patterns(".cache"))
        neu = server.Projekt(self.o / "p").scannen()["neu"]
        self.assertEqual({n["pfad"] for n in neu},
                         {"material/roh/tag2/kamera_0007.mp4", "material/fremd/platzhalter_musik.mp3"})


class System(unittest.TestCase):
    def test_prozess_ohne_konsole(self):
        self.assertEqual(plattform.prozess_optionen(False), {"stdin": subprocess.DEVNULL})
        self.assertEqual(plattform.prozess_optionen(True)["creationflags"], 0x08000000)

    def test_mitgeliefertes_ffmpeg_zuerst(self):
        with tempfile.TemporaryDirectory() as t:
            (Path(t) / "ffmpeg.exe").write_bytes(b"")
            self.assertEqual(plattform.programm_finden("ffmpeg", Path(t), True), str(Path(t) / "ffmpeg.exe"))
            with mock.patch("shutil.which", return_value="/usr/bin/ffprobe"):
                self.assertEqual(plattform.programm_finden("ffprobe", Path(t), True), "/usr/bin/ffprobe")

    def test_mime_ohne_registry(self):
        with mock.patch("mimetypes.guess_type", return_value=("text/plain", None)):
            self.assertEqual(plattform.mimetyp("app.js", True), "text/javascript")
            self.assertEqual(plattform.mimetyp("A.MP4", True), "video/mp4")


class Http(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(t.cleanup)
        self.w = Path(t.name).resolve() / "Prüf Projekt"
        shutil.copytree(BASIS / "beispielprojekt", self.w, ignore=shutil.ignore_patterns(".cache"))
        umgebung = mock.patch.dict(os.environ, {n: t.name for n in ("XDG_CONFIG_HOME", "XDG_DATA_HOME", "APPDATA", "LOCALAPPDATA", "HOME")})
        umgebung.start()
        self.addCleanup(umgebung.stop)
        self.srv, self.port = server.starte_server(self.w)
        self.addCleanup(server.projekt_schliessen)
        self.addCleanup(self.srv.server_close)
        self.addCleanup(self.srv.shutdown)

    def ruf(self, pfad, koerper=None, **kopf):
        r = urllib.request.Request(f"http://127.0.0.1:{self.port}{pfad}", headers=kopf,
                                   data=None if koerper is None else json.dumps(koerper).encode(),
                                   method="GET" if koerper is None else "PUT")
        try:
            with urllib.request.urlopen(r, timeout=60) as a:
                return a.status, a.headers, a.read()
        except urllib.error.HTTPError as e:
            with e:
                return e.code, e.headers, e.read()

    def test_port_nur_einmal(self):
        with self.assertRaises(OSError):
            plattform.LokalerServer(("127.0.0.1", self.port), server.Handler).server_close()

    def test_static_und_range(self):
        self.assertIn("javascript", self.ruf("/static/app.js")[1]["Content-Type"])
        p = "/media?p=material/bearbeitet/S01_zutaten_v2.mp4"
        code, kopf, daten = self.ruf(p, Range="bytes=10-19")
        self.assertEqual((code, len(daten), kopf["Content-Type"]), (206, 10, "video/mp4"))

    def test_gesperrte_datei_gibt_verstaendlichen_fehler(self):
        d = json.loads(self.ruf("/api/kapitel/01-zutaten.md")[2])
        vorher = (self.w / "skript" / "01-zutaten.md").read_bytes()
        with mock.patch("plattform.ersetzen", side_effect=PermissionError(13, "gesperrt")):
            code, _, antwort = self.ruf("/api/kapitel/01-zutaten.md", {"text": "neu", "version": d["version"]})
        self.assertEqual(code, 500)
        self.assertIn("anderen Programm", json.loads(antwort)["fehler"])
        self.assertEqual((self.w / "skript" / "01-zutaten.md").read_bytes(), vorher)

    def test_proxy(self):
        if not plattform.programm_finden("ffmpeg"):
            self.skipTest("ffmpeg fehlt")
        original = self.w / "material" / "bearbeitet" / "S01_zutaten_v2.mp4"
        vorher = original.read_bytes()
        p = "?p=material/bearbeitet/S01_zutaten_v2.mp4"
        ende = time.monotonic() + 90
        while (z := json.loads(self.ruf("/api/proxy" + p)[2]))["status"] == "laeuft" and time.monotonic() < ende:
            time.sleep(0.2)
        self.assertEqual(z["status"], "fertig", z)
        code, kopf, daten = self.ruf("/proxy" + p, Range="bytes=0-3")
        self.assertEqual((code, kopf["Content-Type"], daten), (206, "video/webm", b"\x1a\x45\xdf\xa3"))
        self.assertEqual(original.read_bytes(), vorher)
        self.assertEqual(self.ruf("/api/proxy?p=../../x.mp4")[0], 404)


if __name__ == "__main__":
    unittest.main()
