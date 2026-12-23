"""Updater gegen einen lokalen Testserver, dazu echte Updates in einem temporären Zielordner (Linux)."""
import hashlib
import http.server
import importlib.util
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

BASIS = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASIS / "schnittpult"))
import aktualisierung as akt  # noqa: E402
import plattform  # noqa: E402


class Testserver:
    """antworten: Pfad → (Code, Kopfzeilen, Daten). Content-Length lässt sich für Abbrüche überschreiben."""

    def __init__(self, test):
        self.antworten, self.abrufe = {}, []
        aussen = self

        class H(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                aussen.abrufe.append(self.path)
                code, kopf, daten = aussen.antworten.get(self.path, (404, {}, b"{}"))
                self.send_response(code)
                for k, v in {"Content-Length": str(len(daten)), **kopf}.items():
                    self.send_header(k, v)
                self.end_headers()
                self.wfile.write(daten)

            def log_message(self, *a):
                pass
        self.srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.adresse = f"http://127.0.0.1:{self.srv.server_port}"
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        test.addCleanup(self.srv.server_close)
        test.addCleanup(self.srv.shutdown)

    def release(self, version, daten, summe=None, **felder):
        name = akt.paketname(version)
        self.antworten["/api"] = (200, {}, json.dumps({
            "tag_name": "v" + version, "draft": False, "prerelease": False,
            "assets": [{"name": name}, {"name": akt.SUMMEN}], **felder}).encode())
        summe = summe or hashlib.sha256(daten).hexdigest()
        self.antworten[f"/dl/v{version}/{akt.SUMMEN}"] = (200, {}, f"{'0' * 64}  anderes.zip\n{summe}  {name}\n".encode())
        self.antworten[f"/dl/v{version}/{name}"] = (200, {}, daten)
        return f"/dl/v{version}/{name}"


class Versionen(unittest.TestCase):
    def test_vergleich(self):
        for a, b, erwartet in [("1.10.0", "1.9.9", True), ("1.2.1", "1.2", True), ("2.0.0", "1.99.99", True),
                               ("1.2.0", "1.2", False), ("1.2.0", "1.2.0", False), ("1.1.9", "1.2.0", False),
                               ("1.3.0-beta", "1.2.0", False), ("1.3.0rc1", "1.2.0", False), ("", "1.2.0", False),
                               ("../1.3", "1.2.0", False), ("1.3.0\n", "1.2.0", False), (None, "1.2.0", False)]:
            with self.subTest(a=a, b=b):
                self.assertIs(akt.neuer(a, b), erwartet)

    def test_version_passt_zum_release_ablauf(self):
        v = re.search(r'^VERSION = "(.+)"$', (BASIS / "schnittpult/app.py").read_text("utf-8"), re.M).group(1)
        self.assertRegex(v, r"^\d+\.\d+\.\d+$")

    def test_windows_befehl(self):
        b = akt.windows_befehl(Path("x") / "s.exe", 42, True)
        self.assertTrue({"/SILENT", "/NOCANCEL", "/SUPPRESSMSGBOXES", "/CURRENTUSER", "/WARTEPID=42", "/NEUSTART=1"} <= set(b))
        iss = (BASIS / "werkzeuge/windows/schnittpult.iss").read_text("utf-8")
        for teil in ("{param:WARTEPID|0}", "{param:NEUSTART|0}", "PrivilegesRequired=lowest", "SetupMutex=SchnittpultSetup"):
            self.assertIn(teil, iss)

    def test_umgebung_ohne_pyinstaller(self):
        with mock.patch.dict(os.environ, {"_PYI_ARCHIVE_FILE": "x", "_MEIPASS2": "x", "BLEIBT": "1"}):
            u = akt.saubere_umgebung()
        self.assertEqual(("_PYI_ARCHIVE_FILE" in u, "_MEIPASS2" in u, u["BLEIBT"]), (False, False, "1"))


class Netz(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.o = Path(t.name) / "updates"
        self.s = Testserver(self)
        p = mock.patch.multiple(akt, ERLAUBT=(self.s.adresse,), API=self.s.adresse + "/api",
                                DOWNLOAD=self.s.adresse + "/dl", FRIST=3)
        p.start()
        self.addCleanup(p.stop)

    def nichts_da(self):
        self.assertIsNone(akt.bereit(self.o, "1.2.0"))
        self.assertEqual([p.name for p in self.o.glob("*")], [])

    def test_gutes_update(self):
        pfad = self.s.release("1.10.0", b"paket" * 100000)
        s = akt.suchen(self.o, "1.9.0")
        self.assertEqual((s["version"], s["versuche"]), ("1.10.0", 0))
        self.assertEqual((self.o / s["datei"]).read_bytes(), b"paket" * 100000)
        self.assertEqual(akt.bereit(self.o, "1.9.0"), s)
        akt.suchen(self.o, "1.9.0")
        self.assertEqual(self.s.abrufe.count(pfad), 1)  # nicht noch einmal laden
        akt.aufraeumen(self.o, "1.10.0")  # nach dem Update
        self.nichts_da()

    def test_nichts_neues(self):
        self.s.release("1.2.0", b"x")
        self.assertIsNone(akt.suchen(self.o, "1.2.0"))
        self.assertIsNone(akt.suchen(self.o, "1.3.0"))
        for felder in ({"prerelease": True}, {"draft": True}, {"tag_name": "v9.0.0-beta"}, {"assets": []}):
            with self.subTest(felder):
                self.s.release("9.0.0", b"x", **felder)
                self.assertIsNone(akt.suchen(self.o, "1.2.0"))
        self.assertEqual(self.s.abrufe, ["/api"] * 6)

    def test_404_ist_kein_update(self):
        self.assertIsNone(akt.suchen(self.o, "1.2.0"))

    def test_offline_und_stoerung(self):
        for antwort in ((500, {}, b""), (403, {}, b"{}"), (200, {}, b"<html>Hotel-WLAN</html>")):
            self.s.antworten["/api"] = antwort
            with self.subTest(antwort), self.assertRaises(akt.Fehler):
                akt.suchen(self.o, "1.2.0")
        self.s.srv.shutdown()
        self.s.srv.server_close()
        with self.assertRaises(akt.Fehler):
            akt.suchen(self.o, "1.2.0")

    def test_falsche_pruefsumme(self):
        self.s.release("1.3.0", b"boese", summe="a" * 64)
        with self.assertRaisesRegex(akt.Fehler, "Prüfsumme stimmt nicht"):
            akt.suchen(self.o, "1.2.0")
        self.nichts_da()

    def test_fehlende_pruefsumme(self):
        self.s.release("1.3.0", b"x")
        self.s.antworten[f"/dl/v1.3.0/{akt.SUMMEN}"] = (200, {}, b"")
        with self.assertRaisesRegex(akt.Fehler, "Prüfsumme fehlt"):
            akt.suchen(self.o, "1.2.0")
        self.nichts_da()

    def test_abgebrochener_download(self):
        pfad = self.s.release("1.3.0", b"x" * 1000)
        self.s.antworten[pfad] = (200, {"Content-Length": "5000"}, b"x" * 1000)
        with self.assertRaises(akt.Fehler):
            akt.suchen(self.o, "1.2.0")
        self.nichts_da()

    def test_nur_https(self):
        with mock.patch.object(akt, "ERLAUBT", ("https://",)), self.assertRaisesRegex(akt.Fehler, "unsicher"):
            akt.neuestes()
        self.assertEqual(self.s.abrufe, [])
        self.s.antworten["/api"] = (302, {"Location": "http://localhost:1/x"}, b"")
        with self.assertRaisesRegex(akt.Fehler, "unsicher"):
            akt.neuestes()

    def test_feste_adresse(self):
        mock.patch.stopall()
        quelle = (BASIS / "schnittpult/aktualisierung.py").read_text("utf-8")
        self.assertIn('REPO = "funboy1337/Schnittpult"', quelle)
        self.assertIn('ERLAUBT = ("https://",)', quelle)

    def test_nachtraeglich_veraendertes_paket(self):
        self.s.release("1.3.0", b"gut")
        s = akt.suchen(self.o, "1.2.0")
        (self.o / s["datei"]).write_bytes(b"anders")
        with mock.patch("subprocess.Popen") as popen, mock.patch("subprocess.run") as run:
            self.assertFalse(akt.installieren(self.o, s, False))
        popen.assert_not_called(), run.assert_not_called()
        self.nichts_da()


@unittest.skipIf(plattform.WINDOWS or plattform.MAC, "Linux-Paket; Windows und Mac prüfen werkzeuge/*/updatetest.py")
class EchtesUpdate(unittest.TestCase):
    """Baut zwei Versionen, installiert die alte in einen Wegwerfordner und lässt sie sich selbst aktualisieren."""

    @classmethod
    def setUpClass(cls):
        cls.t = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        cls.pakete = {v: cls.bauen(v) for v in ("1.1.9", "1.1.10")}

    @classmethod
    def tearDownClass(cls):
        cls.t.cleanup()

    @classmethod
    def bauen(cls, version):
        q = Path(cls.t.name) / f"quelle-{version}"
        for o in ("schnittpult", "werkzeuge", "beispielprojekt"):
            shutil.copytree(BASIS / o, q / o, ignore=shutil.ignore_patterns(".cache", "__pycache__", "ffmpeg"))
        shutil.copy(BASIS / "README.md", q)
        a = q / "schnittpult" / "app.py"
        a.write_text(re.sub(r'^VERSION = ".+"$', f'VERSION = "{version}"', a.read_text("utf-8"), flags=re.M), "utf-8")
        subprocess.run(["bash", str(q / "werkzeuge/build.sh")], check=True, stdout=subprocess.DEVNULL)
        return q / "dist" / f"Schnittpult-{version}-linux.tar.gz"

    def setUp(self):
        self.h = Path(tempfile.mkdtemp(dir=self.t.name, prefix="Heim ü "))
        self.programm = self.h / "daten" / "schnittpult" / "programm"
        self.o = self.h / "daten" / "schnittpult" / "updates"
        self.konfig = self.h / "konfig" / "schnittpult" / "einstellungen.json"
        self.umgebung = {**os.environ, "HOME": str(self.h), "XDG_DATA_HOME": str(self.h / "daten"),
                         "XDG_CONFIG_HOME": str(self.h / "konfig"), "QT_QPA_PLATFORM": "offscreen", "SCHNITTPULT_STILL": "1"}
        self.umgebung.pop("SCHNITTPULT_SELBSTTEST", None)
        with tarfile.open(self.pakete["1.1.9"]) as t:
            t.extractall(self.h / "alt", filter="data")
        subprocess.run(["bash", str(self.h / "alt/Schnittpult-1.1.9/installieren.sh")], env=self.umgebung, check=True,
                       stdout=subprocess.DEVNULL)
        self.assertEqual(self.version(), "1.1.9")
        self.assertFalse(self.konfig.exists())
        self.projekt = self.h / "Mein Film"
        shutil.copytree(BASIS / "beispielprojekt", self.projekt, ignore=shutil.ignore_patterns(".cache"))
        self.konfig.parent.mkdir(parents=True)
        self.konfig.write_text(json.dumps({"zuletzt": [str(self.projekt)], "zoom": 1.1}), "utf-8")

    def version(self):
        return re.search(r'^VERSION = "(.+)"$', (self.programm / "app.py").read_text("utf-8"), re.M).group(1)

    def einspielen(self, daten):
        self.o.mkdir(exist_ok=True)
        name = akt.paketname("1.1.10")
        (self.o / name).write_bytes(daten)
        s = {"version": "1.1.10", "datei": name, "sha256": hashlib.sha256(daten).hexdigest(), "manuell": False, "versuche": 0}
        with mock.patch.dict(os.environ, self.umgebung):
            return akt.installieren(self.o, s, False)

    def test_einspielen_laesst_projekt_und_einstellungen_in_ruhe(self):
        def abbild():
            return {str(p): p.read_bytes() for o in (self.projekt, self.h / "konfig") for p in o.rglob("*") if p.is_file()}
        vorher = abbild()
        self.assertTrue(self.einspielen(self.pakete["1.1.10"].read_bytes()))
        self.assertEqual(self.version(), "1.1.10")
        self.assertEqual(abbild(), vorher)
        self.assertEqual(sorted(p.name for p in self.programm.parent.iterdir()), ["programm", "updates"])

    def test_fehlschlag_laesst_alte_version_stehen(self):
        def umgepackt(aendern):
            aus = io.BytesIO()
            with tarfile.open(self.pakete["1.1.10"]) as q, tarfile.open(fileobj=aus, mode="w:gz") as z:
                for m in q:
                    d = q.extractfile(m).read() if m.isfile() else None
                    d = aendern(m.name, d)
                    if d is not False:
                        m.size = len(d or b"")
                        z.addfile(m, io.BytesIO(d) if d is not None else None)
            return aus.getvalue()
        faelle = {
            "kein Archiv": b"kaputt",
            "abgeschnitten": self.pakete["1.1.10"].read_bytes()[:200000],
            "Syntaxfehler": umgepackt(lambda n, d: b"def (" if n.endswith("programm/server.py") else d),
            "Datei fehlt": umgepackt(lambda n, d: False if n.endswith("static/index.html") else d),
        }
        for name, daten in faelle.items():
            with self.subTest(name):
                self.assertFalse(self.einspielen(daten))
                self.assertEqual(self.version(), "1.1.9")
                self.assertEqual(sorted(p.name for p in self.programm.parent.iterdir()), ["programm", "updates"])

    def fahrer(self, modus):
        s = Testserver(self)
        s.release("1.1.10", self.pakete["1.1.10"].read_bytes())
        aus = self.h / "aus"
        with open(self.h / "log.txt", "w+", encoding="utf-8") as log:  # keine Pipe: das neu gestartete Programm erbt sie
            subprocess.run([sys.executable, str(BASIS / "tests/update_fahrer.py"), str(self.programm), s.adresse, modus,
                            str(aus)], env=self.umgebung, timeout=90, stdout=log, stderr=log)
            log.seek(0)
            text = log.read()
        self.assertIn("Knopf: Version 1.1.10 ist bereit", text)
        if os.environ.get("UPDATE_BILD"):
            shutil.copy(str(aus) + ".png", os.environ["UPDATE_BILD"])
        return aus, text

    def fahren(self, modus):
        aus, text = self.fahrer(modus)
        self.assertEqual(self.version(), "1.1.10", text)
        self.assertIn("NOCH NICHT GESPEICHERT", "".join(p.read_text("utf-8") for p in (self.projekt / "skript").glob("*.md")))
        e = json.loads(self.konfig.read_text("utf-8"))
        self.assertEqual((e["zuletzt"], e["zoom"]), ([str(self.projekt)], 1.1))
        return aus

    @unittest.skipUnless(importlib.util.find_spec("PySide6"), "PySide6 fehlt")
    def test_jetzt_neu_starten(self):
        aus = self.fahren("neustart")
        ende = time.monotonic() + 240  # die neu gestartete Version macht ihren Selbsttest und beendet sich
        while not (aus / "ergebnis.json").exists() and time.monotonic() < ende:
            time.sleep(0.5)
        e = json.loads((aus / "ergebnis.json").read_text("utf-8"))
        self.assertEqual((e["version"], [s for s in e["schritte"] if not s["ok"]]), ("1.1.10", []))
        time.sleep(3)

    @unittest.skipUnless(importlib.util.find_spec("PySide6"), "PySide6 fehlt")
    def test_beim_beenden(self):
        aus = self.fahren("beenden")
        time.sleep(3)
        self.assertFalse(aus.exists())  # kein ungefragter Neustart

    @unittest.skipUnless(importlib.util.find_spec("PySide6"), "PySide6 fehlt")
    def test_kein_neustart_wenn_speichern_scheitert(self):
        aus, text = self.fahrer("unspeicherbar")
        self.assertIn("Meldung: Nicht gespeichert", text)
        self.assertIn("Fenster offen: True Neustart: False", text)
        self.assertEqual((self.version(), aus.exists()), ("1.1.9", False))


if __name__ == "__main__":
    unittest.main()
