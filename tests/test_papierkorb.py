"""Papierkorb: Löschen und Wiederherstellen, Abbruch nach jedem Schritt, Aufräumen, zwei Geräte (auch mit 1.5).

Fast alles läuft zweimal: mit Live-Abgleich und ohne.
"""
import datetime
import io
import json
import os
import subprocess
import sys
import tarfile
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

BASIS = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASIS / "schnittpult"))
import abgleich  # noqa: E402
import papierkorb  # noqa: E402
import plattform  # noqa: E402
import server  # noqa: E402

ALT = "4b8e0b0"  # Schnittpult 1.5.0

TEIG = """# Teig

Vorspann außerhalb der Szenen.

::: szene S01 "Kneten"
BILD: Hände
OFF: Eins ä.
:::

::: szene S02 "Ruhen"
OFF: Zwei.
:::

Zwischentext.

::: szene S03 "Formen"
OFF: Drei.
:::
"""
OFEN = """# Ofen

::: szene S04 "Backen"
OFF: Vier.
:::
"""


def daten(sid, **k):
    return {"status": "gedreht", "notiz": f"Notiz zu {sid} ü", "clips": [
        {"id": f"c-{sid}-a", "pfad": f"material/roh/{sid}.mp4", "art": "roh", "version": None, "ein": 1.5,
         "kommentare": [{"t": 1, "text": "alt ohne Kennung"}, {"id": f"k-{sid}", "t": 2.5, "text": "zweiter"}]},
        {"id": f"c-{sid}-b", "pfad": "material/roh/gemeinsam.mp4", "art": "bearbeitet", "version": 2, "kommentare": []}],
        "raster": [{"id": f"r-{sid}-1", "clip": f"c-{sid}-a", "werte": {"musik": "leise"}},
                   {"id": f"r-{sid}-2", "clip": "", "werte": {}}], **k}


def als_datei(d):
    return json.dumps(d, ensure_ascii=False, indent=2) + "\n"


class Uhr:
    t = 1000.0

    def __call__(self):
        return self.t


class Stromausfall(BaseException):
    """Kein Exception: So läuft auch kein Aufräumen, wie bei einem Absturz."""


class Mit(unittest.TestCase):
    live = True

    def setUp(self):
        t = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(t.cleanup)
        self.t = Path(t.name).resolve()
        p = mock.patch.dict(os.environ, {n: str(self.t / n) for n in ("XDG_CONFIG_HOME", "XDG_DATA_HOME", "APPDATA", "LOCALAPPDATA", "HOME")})
        p.start()
        self.addCleanup(p.stop)
        abgleich.einstellungen_setzen(name="Kim")
        self.addCleanup(setattr, papierkorb, "SCHRITT", papierkorb.SCHRITT)
        self.uhr = Uhr()
        self.nr = 0
        self.frisch()

    def frisch(self):
        """Ein neues, volles Projekt."""
        self.nr += 1
        self.w = self.t / f"Projekt {self.nr} Ü"
        self.lege("projekt.json", '{"titel": "Test", "materialordner": ["material", "' + (self.t / "Platte").as_posix() + '"]}')
        self.lege("skript/01-teig.md", TEIG)
        self.lege("skript/02-ofen.md", OFEN)
        for s in ("S01", "S02", "S03", "S04"):
            self.lege(f"szenen/{s}.json", als_datei(daten(s)))
            self.lege(f"material/roh/{s}.mp4", f"Film {s}".encode())
        self.lege("material/roh/gemeinsam.mp4", b"Film gemeinsam")
        self.oeffnen()

    def oeffnen(self, wurzel=None):
        P = server.Projekt(wurzel or self.w)
        if self.live:
            P.live = abgleich.Abgleich(P, uhr=self.uhr)
        if not wurzel:
            self.P = P
        return P

    @property
    def K(self):
        return self.P.papierkorb

    def lege(self, rel, inhalt):
        p = self.w / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(inhalt if isinstance(inhalt, bytes) else inhalt.encode())

    def lies(self, rel):
        return (self.w / rel).read_bytes().decode()

    def bild(self):
        """Alles im Projekt außer Papierkorb und Anwesenheit."""
        return {p.relative_to(self.w).as_posix(): p.read_bytes() for p in sorted(self.w.rglob("*"))
                if p.is_file() and p.relative_to(self.w).parts[0] not in ("papierkorb", "anwesenheit", ".cache")}

    def eintraege(self):
        return self.K.liste()["eintraege"]

    def runde(self, P, sek=4, n=2):
        if P.live:
            for _ in range(n):
                P.live.pruefen()
                self.uhr.t += sek
            P.live.pruefen()

    # Alle Arten zu löschen: Name -> Aufruf, liefert die Nummer des Eintrags
    ARTEN = {
        "szene": lambda K: K.szene_loeschen("01-teig.md", "S02")["id"],
        "szene am anfang": lambda K: K.szene_loeschen("01-teig.md", "S01")["id"],
        "szene am ende": lambda K: K.szene_loeschen("01-teig.md", "S03")["id"],
        "einzige szene": lambda K: K.szene_loeschen("02-ofen.md", "S04")["id"],
        "kapitel": lambda K: K.kapitel_loeschen("01-teig.md")["id"],
        "clip": lambda K: K.teil_loeschen("S01", "clips", "c-S01-a")["id"],
        "kommentar": lambda K: K.teil_loeschen("S01", "kommentare", "k-S01", clip="c-S01-a")["id"],
        "kommentar ohne kennung": lambda K: K.teil_loeschen("S01", "kommentare", None, clip="c-S01-a", nr=0)["id"],
        "rasterzeile": lambda K: K.teil_loeschen("S01", "raster", "r-S01-1")["id"],
        "datei": lambda K: K.datei_loeschen("material/roh/S01.mp4")["id"],
    }


class Rundreise(Mit):
    def test_loeschen_und_wiederherstellen_ergibt_genau_den_alten_stand(self):
        for name, tu in self.ARTEN.items():
            with self.subTest(name):
                self.frisch()
                alt = self.bild()
                nr = tu(self.K)
                self.assertNotEqual(self.bild(), alt)
                [e] = self.eintraege()
                self.assertEqual((e["id"], e["von"], e["zustand"]), (nr, "Kim", "vollstaendig"))
                self.assertGreater(e["tage"], 29)
                self.K.wiederherstellen(nr)
                self.assertEqual(self.bild(), alt)
                self.assertEqual(self.eintraege(), [])
                with self.assertRaisesRegex(ValueError, "schon"):
                    self.K.wiederherstellen(nr)
                self.K.aufraeumen(jetzt() + datetime.timedelta(days=31))
                self.assertEqual([p.name for p in (self.w / "papierkorb").iterdir()], [], "der zurückgeholte Eintrag verschwindet später")

    def test_was_beim_loeschen_verschwindet(self):
        self.K.szene_loeschen("01-teig.md", "S02")
        text = self.lies("skript/01-teig.md")
        self.assertNotIn("S02", text)
        self.assertNotIn("\n\n\n", text)
        self.assertIn("Zwischentext.", text)
        self.assertFalse((self.w / "szenen/S02.json").exists())
        self.assertEqual(self.P.uebersicht()["verwaist"], [])
        self.K.kapitel_loeschen("01-teig.md")
        self.assertEqual([k["datei"] for k in self.P.kapitel_liste()], ["02-ofen.md"])
        self.assertEqual(sorted(p.name for p in (self.w / "szenen").iterdir()), ["S04.json"])
        self.K.teil_loeschen("S04", "clips", "c-S04-a")
        d = json.loads(self.lies("szenen/S04.json"))
        self.assertEqual([c["id"] for c in d["clips"]], ["c-S04-b"])
        self.assertEqual(d["raster"][0]["clip"], "")
        self.assertTrue((self.w / "material/roh/S04.mp4").exists(), "die Videodatei bleibt liegen")
        self.assertEqual([e["art"] for e in self.eintraege()], ["clip", "kapitel", "szene"])  # neueste zuerst

    def test_szene_ohne_daten(self):
        (self.w / "szenen/S02.json").unlink()
        self.oeffnen()
        alt = self.bild()
        self.K.wiederherstellen(self.K.szene_loeschen("01-teig.md", "S02")["id"])
        self.assertEqual(self.bild(), alt)

    def test_doppelte_kennung_daten_bleiben(self):
        self.lege("skript/02-ofen.md", OFEN + '\n::: szene S02 "Doppelt"\nOFF: x\n:::\n')
        self.oeffnen()
        nr = self.K.szene_loeschen("01-teig.md", "S02")["id"]
        self.assertTrue((self.w / "szenen/S02.json").exists(), "die andere S02 braucht sie noch")
        r = self.K.wiederherstellen(nr)
        self.assertEqual(r["ids"], {"S02": "S05"})
        self.assertIn('::: szene S05 "Ruhen"', self.lies("skript/01-teig.md"))
        self.assertEqual(json.loads(self.lies("szenen/S05.json")), daten("S02"))

    def test_zweimal_im_selben_kapitel(self):
        text = TEIG + '\n::: szene S02 "Nochmal"\nOFF: y\n:::\n'
        self.lege("skript/01-teig.md", text)
        self.oeffnen()
        self.K.szene_loeschen("01-teig.md", "S02", nr=1)
        self.assertEqual(self.lies("skript/01-teig.md"), TEIG)
        self.assertTrue((self.w / "szenen/S02.json").exists())

    def test_kapitel_nimmt_geteilte_szenendaten_nicht_mit(self):
        self.lege("skript/02-ofen.md", OFEN + '\n::: szene S02 "Doppelt"\nOFF: x\n:::\n')
        self.oeffnen()
        self.K.kapitel_loeschen("01-teig.md")
        self.assertEqual(sorted(p.name for p in (self.w / "szenen").iterdir()), ["S02.json", "S04.json"])


class Stelle(Mit):
    def zurueck(self, neuer_text, sid="S02"):
        nr = self.K.szene_loeschen("01-teig.md", sid)["id"]
        self.lege("skript/01-teig.md", neuer_text(self.lies("skript/01-teig.md")))
        self.oeffnen()
        self.K.wiederherstellen(nr)
        return self.lies("skript/01-teig.md")

    def folge(self, text):
        return [s["id"] for s in self.P.szenen_parsen(text)]

    def test_text_hat_sich_geaendert(self):
        t = self.zurueck(lambda t: t.replace("Vorspann", "Ganz\nneuer\nVorspann"))
        self.assertEqual(t, TEIG.replace("Vorspann", "Ganz\nneuer\nVorspann"))

    def test_vorgaenger_weg(self):
        def ohne_s01(t):
            a, b = t.index("::: szene S01"), t.index("Zwischentext")
            return t[:a] + t[b:]
        t = self.zurueck(ohne_s01)
        self.assertEqual(self.folge(t), ["S02", "S03"])

    def test_beide_nachbarn_weg_ans_ende(self):
        t = self.zurueck(lambda t: '# Teig\n\n::: szene S09 "Neu"\nOFF: n\n:::\nSchluss')
        self.assertEqual(self.folge(t), ["S09", "S02"])
        self.assertIn("Schluss\n\n::: szene S02", t)

    def test_nie_mitten_in_eine_szene(self):
        for sid in ("S01", "S02", "S03"):
            for aendern in (lambda t: t.replace(":::\n\n", ":::\n"), lambda t: t.rstrip("\n"), lambda t: t + "\n\n\nNachspann",
                            lambda t: t.replace("Zwischentext.\n\n", ""), lambda t: ""):
                self.frisch()
                vorher = set(self.folge(TEIG)) - {sid}
                t = self.zurueck(aendern, sid)
                sz = {s["id"]: s for s in self.P.szenen_parsen(t)}
                self.assertIn(sid, sz)
                self.assertTrue(set(sz) <= vorher | {sid})
                for s in sz.values():
                    self.assertEqual(t.split("\n")[s["ende"]].strip(), ":::", t)

    def test_kapitel_gibt_es_nicht_mehr(self):
        nr = self.K.szene_loeschen("01-teig.md", "S02")["id"]
        self.K.kapitel_loeschen("01-teig.md")
        with self.assertRaises(papierkorb.KapitelFehlt):
            self.K.wiederherstellen(nr)
        self.assertEqual(len(self.eintraege()), 2)
        self.K.wiederherstellen(nr, kapitel="02-ofen.md")
        self.assertEqual(self.folge(self.lies("skript/02-ofen.md")), ["S04", "S02"])
        self.assertEqual(json.loads(self.lies("szenen/S02.json")), daten("S02"))

    def test_kennung_wieder_vergeben(self):
        nr = self.K.szene_loeschen("02-ofen.md", "S04")["id"]
        self.lege("skript/02-ofen.md", '# Ofen\n\n::: szene S04 "Ganz neu"\nOFF: neu\n:::\n')
        self.lege("szenen/S04.json", als_datei(daten("S04", status="fertig")))
        self.oeffnen()
        r = self.K.wiederherstellen(nr)
        self.assertEqual(r["ids"], {"S04": "S05"})
        self.assertEqual(json.loads(self.lies("szenen/S04.json"))["status"], "fertig")
        self.assertEqual(json.loads(self.lies("szenen/S05.json")), daten("S04"))

    def test_kapitelname_wieder_vergeben(self):
        nr = self.K.kapitel_loeschen("02-ofen.md")["id"]
        self.lege("skript/02-ofen.md", "# Anderes\n")
        self.oeffnen()
        r = self.K.wiederherstellen(nr)
        self.assertEqual(r["kapitel"], "02-ofen-2.md")
        self.assertEqual(self.lies("skript/02-ofen-2.md"), OFEN)
        self.assertEqual(self.lies("skript/02-ofen.md"), "# Anderes\n")
        self.P.kapitel_pfad(r["kapitel"])  # ein erlaubter Name
        self.assertEqual(len(self.P.kapitel_liste()), 3, "gilt nicht als Konfliktkopie")

    def test_wiederholen_macht_nichts_doppelt(self):
        nr = self.K.szene_loeschen("01-teig.md", "S02")["id"]
        import shutil
        shutil.copytree(self.w / "papierkorb" / nr, self.t / "eintrag")
        self.K.wiederherstellen(nr)
        shutil.copytree(self.t / "eintrag", self.w / "papierkorb" / nr, dirs_exist_ok=True)  # so sieht es nach einem Absturz ganz am Ende aus
        self.assertEqual(self.K.wiederherstellen(nr)["ids"], {})
        self.assertEqual(self.lies("skript/01-teig.md"), TEIG)
        self.assertEqual(self.eintraege(), [])

    def test_andere_daten_ohne_text_werden_nicht_ueberschrieben(self):
        """Ein Gerät mit 1.5 hatte die Szene offen und legt beim Speichern ihre Datei wieder an."""
        nr = self.K.szene_loeschen("01-teig.md", "S02")["id"]
        self.lege("szenen/S02.json", als_datei(daten("S02", notiz="von 1.5 weitergeschrieben")))
        self.oeffnen()
        self.assertEqual([r["id"] for r in self.K.liste()["reste"]], ["S02"])
        r = self.K.wiederherstellen(nr)
        self.assertEqual(json.loads(self.lies("szenen/S02.json")), daten("S02"))
        [e] = self.eintraege()
        self.assertEqual((e["art"], r["beiseite"]), ("daten", ["S02"]))
        self.assertIn("von 1.5 weitergeschrieben", next((self.w / "papierkorb" / e["id"]).glob("daten_*")).read_text("utf-8"))


class Teile(Mit):
    def test_wenn_die_szene_weg_ist(self):
        nr = self.K.teil_loeschen("S02", "clips", "c-S02-a")["id"]
        s = self.K.szene_loeschen("01-teig.md", "S02")["id"]
        with self.assertRaisesRegex(ValueError, "S02"):
            self.K.wiederherstellen(nr)
        self.assertFalse((self.w / "szenen/S02.json").exists())
        self.K.wiederherstellen(s)
        self.K.wiederherstellen(nr)
        self.assertEqual(json.loads(self.lies("szenen/S02.json")), daten("S02"))

    def test_kommentar_ohne_clip(self):
        nr = self.K.teil_loeschen("S02", "kommentare", "k-S02", clip="c-S02-a")["id"]
        c = self.K.teil_loeschen("S02", "clips", "c-S02-a")["id"]
        with self.assertRaisesRegex(ValueError, "Clip"):
            self.K.wiederherstellen(nr)
        self.K.wiederherstellen(c)
        self.K.wiederherstellen(nr)
        self.assertEqual(json.loads(self.lies("szenen/S02.json")), daten("S02"))

    def test_unbekanntes(self):
        with self.assertRaises(ValueError):
            self.K.teil_loeschen("S02", "clips", "gibtsnicht")
        with self.assertRaises(ValueError):
            self.K.teil_loeschen("S02", "status", "x")
        self.assertEqual(self.eintraege(), [])


class Videos(Mit):
    def test_umbenannt_nicht_kopiert_und_verweise_bleiben(self):
        vorher = (self.w / "material/roh/gemeinsam.mp4").stat().st_ino
        r = self.K.datei_loeschen("material/roh/gemeinsam.mp4")
        self.assertEqual(sorted(r["szenen"]), ["S01", "S02", "S03", "S04"])
        self.assertFalse((self.w / "material/roh/gemeinsam.mp4").exists())
        self.assertEqual(next((self.w / "papierkorb").glob("*/gemeinsam.mp4")).stat().st_ino, vorher)
        self.assertEqual(json.loads(self.lies("szenen/S01.json")), daten("S01"))
        c = self.P.clips_ergaenzen(self.P.szene_laden("S01"))["clips"][1]
        self.assertEqual((c["_vorhanden"], c["_papierkorb"]), (False, r["id"]))

    def test_platz_belegt(self):
        nr = self.K.datei_loeschen("material/roh/gemeinsam.mp4")["id"]
        self.lege("material/roh/gemeinsam.mp4", b"etwas ganz anderes")
        d = json.loads(self.lies("szenen/S01.json"))
        d["clips"].append({"id": "neu", "pfad": "material/roh/gemeinsam.mp4", "art": "roh", "kommentare": []})
        self.lege("szenen/S01.json", als_datei(d))
        self.oeffnen()
        r = self.K.wiederherstellen(nr)
        self.assertEqual(r["pfad"], "material/roh/gemeinsam (2).mp4")
        self.assertEqual((self.w / r["pfad"]).read_bytes(), b"Film gemeinsam")
        self.assertEqual((self.w / "material/roh/gemeinsam.mp4").read_bytes(), b"etwas ganz anderes")
        for s in ("S01", "S02", "S03", "S04"):
            pfade = {c["id"]: c["pfad"] for c in json.loads(self.lies(f"szenen/{s}.json"))["clips"]}
            self.assertEqual(pfade[f"c-{s}-b"], r["pfad"])
        self.assertEqual({c["id"]: c["pfad"] for c in json.loads(self.lies("szenen/S01.json"))["clips"]}["neu"],
                         "material/roh/gemeinsam.mp4")

    def test_ausserhalb_bleibt_alles_liegen(self):
        aussen = self.t / "Platte"
        aussen.mkdir()
        (aussen / "x.mp4").write_bytes(b"x")
        with self.assertRaisesRegex(ValueError, "außerhalb"):
            self.K.datei_loeschen((aussen / "x.mp4").as_posix())
        try:
            (self.w / "material/platte").symlink_to(aussen, target_is_directory=True)
        except OSError:  # Windows ohne Rechte für Verweise
            pass
        else:
            with self.assertRaisesRegex(ValueError, "außerhalb"):
                self.K.datei_loeschen("material/platte/x.mp4")
        self.assertEqual((aussen / "x.mp4").read_bytes(), b"x")
        for unsinn in ("skript/01-teig.md", "projekt.json", "../x.mp4", "material/roh/fehlt.mp4"):
            with self.assertRaises(ValueError):
                self.K.datei_loeschen(unsinn)

    def test_gesperrte_datei_bleibt(self):
        """Windows: Ein Player hält sie offen."""
        def gesperrt(*a, **k):
            raise PermissionError(13, "gesperrt")
        with mock.patch("einfuegen.os.link", gesperrt), mock.patch("einfuegen.os.rename", gesperrt), \
                mock.patch("einfuegen.time.sleep"), self.assertRaises(OSError):
            self.K.datei_loeschen("material/roh/S01.mp4")
        self.assertEqual((self.w / "material/roh/S01.mp4").read_bytes(), b"Film S01")
        self.assertEqual(self.eintraege(), [])

    def test_nicht_im_scan_nicht_beim_einfuegen_nicht_im_export(self):
        self.K.datei_loeschen("material/roh/S01.mp4")
        self.assertEqual([n["pfad"] for n in self.P.scannen()["neu"]], [])
        rel = next((self.w / "papierkorb").glob("*/S01.mp4")).relative_to(self.w).as_posix()
        self.assertIsNone(self.P.medium_pfad(rel))
        aussen = self.t / "Kamera"
        aussen.mkdir()
        (aussen / "nochmal.mp4").write_bytes(b"Film S01")
        self.assertIsNone(self.P.kopierer._doppelt(aussen / "nochmal.mp4", 8, {"abbrechen": False}))
        import schnitt
        z = schnitt.zeitleiste(self.P)
        self.assertNotIn("papierkorb", json.dumps(z))


class Abbruch(Mit):
    def stopp(self, n):
        self.zaehler = 0

        def schritt(name):
            self.zaehler += 1
            if self.zaehler == n:
                raise Stromausfall(name)
        papierkorb.SCHRITT = schritt

    def zurueck(self, nur_vollstaendige=True):
        """Nach dem Absturz: neu öffnen und alles zurückholen, was im Papierkorb steht."""
        papierkorb.SCHRITT = lambda name: None
        self.oeffnen()
        for e in self.eintraege():
            if e["zustand"] == "vollstaendig":
                self.K.wiederherstellen(e["id"])

    def test_beim_loeschen(self):
        for name, tu in self.ARTEN.items():
            for n in range(1, 60):
                self.frisch()
                alt = self.bild()
                self.stopp(n)
                try:
                    tu(self.K)
                except Stromausfall as e:
                    self.zurueck()
                    self.assertEqual(self.bild(), alt, f"{name}, Abbruch bei Schritt {n}: {e}")
                else:
                    break
            self.assertGreater(n, 3, name)

    def test_beim_wiederherstellen(self):
        for name, tu in self.ARTEN.items():
            for n in range(1, 60):
                self.frisch()
                alt = self.bild()
                papierkorb.SCHRITT = lambda name: None
                nr = tu(self.K)
                self.stopp(n)
                try:
                    self.K.wiederherstellen(nr)
                except Stromausfall as e:
                    self.zurueck()
                    self.assertEqual(self.bild(), alt, f"{name}, Abbruch bei Schritt {n}: {e}")
                else:
                    break
            self.assertGreater(n, 2, name)

    def test_video_mit_belegtem_platz(self):
        for n in range(1, 60):
            self.frisch()
            papierkorb.SCHRITT = lambda name: None
            nr = self.K.datei_loeschen("material/roh/gemeinsam.mp4")["id"]
            self.lege("material/roh/gemeinsam.mp4", b"anderes")
            self.stopp(n)
            try:
                self.K.wiederherstellen(nr)
                fertig = True
            except Stromausfall:
                self.zurueck()
                fertig = False
            inhalte = sorted(p.read_bytes() for p in (self.w / "material/roh").glob("gemeinsam*"))
            self.assertEqual(inhalte, [b"Film gemeinsam", b"anderes"], n)
            for s in ("S01", "S02", "S03", "S04"):
                [p] = [c["pfad"] for c in json.loads(self.lies(f"szenen/{s}.json"))["clips"] if c["id"] == f"c-{s}-b"]
                self.assertEqual((self.w / p).read_bytes(), b"Film gemeinsam", f"{s}, Schritt {n}")
            if fertig:
                break
        self.assertGreater(n, 5)

    def test_schreibfehler_original_bleibt(self):
        """Datenträger voll: Das Löschen scheitert, nichts fehlt, kein halber Eintrag bleibt."""
        for name, tu in self.ARTEN.items():
            self.frisch()
            alt = self.bild()
            with mock.patch.object(papierkorb, "_fest_schreiben", side_effect=OSError(28, "Kein Platz")), self.assertRaises(OSError):
                tu(self.K)
            self.assertEqual(self.bild(), alt, name)
            self.assertEqual(self.eintraege(), [], name)

    def test_falsch_zurueckgelesen(self):
        echt = papierkorb._fest_schreiben

        def kaputt(p, daten):
            echt(p, daten[:-3] if p.name != "eintrag.json" else daten)
        for name in ("szene", "kapitel", "clip"):
            self.frisch()
            alt = self.bild()
            with mock.patch.object(papierkorb, "_fest_schreiben", kaputt), self.assertRaises(OSError):
                self.ARTEN[name](self.K)
            self.assertEqual(self.bild(), alt, name)

    def test_endgueltig_abgebrochen(self):
        for n in range(1, 20):
            self.frisch()
            papierkorb.SCHRITT = lambda name: None
            nr = self.K.kapitel_loeschen("01-teig.md")["id"]
            self.stopp(n)
            try:
                self.K.endgueltig(nr)
                break
            except Stromausfall:
                papierkorb.SCHRITT = lambda name: None
                self.oeffnen()
                for e in self.eintraege():
                    if e["zustand"] != "vollstaendig":
                        with self.assertRaises(ValueError):
                            self.K.wiederherstellen(e["id"])
                    self.K.endgueltig(e["id"])
            self.assertEqual(self.eintraege(), [])
        self.assertGreater(n, 3)


class Unvollstaendig(Mit):
    def test_noch_nicht_angekommen(self):
        """Der Cloud-Dienst bringt eintrag.json vor dem Inhalt, oder umgekehrt."""
        nr = self.K.szene_loeschen("01-teig.md", "S02")["id"]
        o = self.w / "papierkorb" / nr
        ohne = self.bild()
        for weg in [p.name for p in o.iterdir()]:
            inhalt = (o / weg).read_bytes()
            for da in (None, inhalt[:5]):
                (o / weg).unlink(missing_ok=True)
                if da:
                    (o / weg).write_bytes(da)
                [e] = self.eintraege()
                self.assertEqual(e["zustand"], "unvollstaendig", weg)
                with self.assertRaises(ValueError):
                    self.K.wiederherstellen(nr)
                self.K.aufraeumen(jetzt() + datetime.timedelta(days=90))
                self.assertTrue(o.exists())
                self.assertEqual(self.bild(), ohne)
            (o / weg).write_bytes(inhalt)
        self.K.wiederherstellen(nr)
        self.assertEqual(self.lies("skript/01-teig.md"), TEIG)

    def test_unsinn_im_ordner(self):
        self.lege("papierkorb/liesmich.txt", "x")
        self.lege("papierkorb/fremd/eintrag.json", "[]")
        self.lege("papierkorb/boese/eintrag.json", json.dumps({
            "format": 1, "art": "kapitel", "titel": "x", "von": "", "am": "2026-01-01T00:00:00Z",
            "dateien": [{"name": "../../projekt.json", "groesse": 1, "sha1": ""}], "herkunft": {"kapitel": "../x.md"}}))
        self.assertEqual({e["id"]: e["zustand"] for e in self.eintraege()}, {"fremd": "unvollstaendig", "boese": "unvollstaendig"})
        for nr in ("../skript", "", ".", "..", "gibtsnicht", "liesmich.txt"):
            for tu in (self.K.wiederherstellen, self.K.endgueltig):
                with self.assertRaises(ValueError):
                    tu(nr)
        self.assertTrue((self.w / "skript/01-teig.md").exists())


def jetzt():
    return datetime.datetime.now(datetime.timezone.utc)


class Aufraeumen(Mit):
    def nach(self, tage):
        self.K.aufraeumen(jetzt() + datetime.timedelta(days=tage))
        return len(self.eintraege())

    def test_nach_30_tagen(self):
        self.K.szene_loeschen("01-teig.md", "S02")
        self.K.kapitel_loeschen("02-ofen.md")
        self.K.teil_loeschen("S01", "clips", "c-S01-a")
        self.assertEqual(self.nach(29), 3)
        self.assertEqual(self.nach(31), 0)

    def test_videos_nie(self):
        nr = self.K.datei_loeschen("material/roh/S01.mp4")["id"]
        self.assertEqual(self.nach(400), 1)
        e = json.loads(self.lies(f"papierkorb/{nr}/eintrag.json"))
        e["art"] = "szene"  # nicht die Angabe zählt, sondern was im Ordner liegt
        self.lege(f"papierkorb/{nr}/eintrag.json", json.dumps(e))
        self.assertEqual(self.nach(400), 1)
        self.assertTrue((self.w / "papierkorb" / nr / "S01.mp4").exists())

    def test_falsches_datum(self):
        nr = self.K.szene_loeschen("01-teig.md", "S02")["id"]
        e = json.loads(self.lies(f"papierkorb/{nr}/eintrag.json"))
        for am in ("", None, 5, "gestern", "2026-13-45T00:00:00Z", "2099-01-01T00:00:00Z"):
            self.lege(f"papierkorb/{nr}/eintrag.json", json.dumps({**e, "am": am}))
            self.assertEqual(self.nach(400), 1, am)
            self.K.liste()

    def test_fremde_datei_im_eintrag(self):
        nr = self.K.szene_loeschen("01-teig.md", "S02")["id"]
        self.lege(f"papierkorb/{nr}/von hand dazugelegt.txt", "x")
        self.assertEqual(self.nach(400), 1)

    def test_zwei_rechner_gleichzeitig(self):
        for _ in range(5):
            self.frisch()
            for s in ("S01", "S02", "S03"):
                self.K.szene_loeschen("01-teig.md", s)
            fehler = []

            def tu(P):
                try:
                    P.papierkorb.aufraeumen(jetzt() + datetime.timedelta(days=31))
                except BaseException as e:
                    fehler.append(e)
            f = [threading.Thread(target=tu, args=(self.oeffnen(self.w),)) for _ in range(4)]
            [x.start() for x in f]
            [x.join() for x in f]
            self.assertEqual((fehler, self.eintraege()), ([], []))


class Kennungen(Mit):
    def test_neue_szene_bekommt_keine_alte_kennung(self):
        self.assertEqual(self.K.naechste_id(), "S05")
        self.K.szene_loeschen("02-ofen.md", "S04")
        self.assertEqual(self.K.naechste_id(), "S05", "S04 liegt im Papierkorb")
        self.K.kapitel_loeschen("01-teig.md")
        self.assertEqual(self.K.naechste_id(), "S05")
        self.lege("skript/02-ofen.md", "# Ofen\n")
        self.lege("szenen/s17.json", als_datei(daten("S17")))
        self.oeffnen()
        self.assertEqual(self.K.naechste_id(), "S18", "von s17 gibt es noch Daten ohne Text")
        self.assertEqual(self.K.naechste_id(["S30", "Einleitung"]), "S31", "gerade getippt, noch nicht gespeichert")

    def test_reste(self):
        """Der Text wurde von Hand herausgelöscht."""
        self.lege("skript/02-ofen.md", "# Ofen\n")
        self.oeffnen()
        [r] = self.K.liste()["reste"]
        self.assertEqual((r["id"], r["clips"]), ("S04", 2))
        self.K.rest_zurueckholen("S04", "02-ofen.md")
        self.assertIn("::: szene S04", self.lies("skript/02-ofen.md"))
        self.assertEqual(json.loads(self.lies("szenen/S04.json")), daten("S04"))
        self.assertEqual(self.K.liste()["reste"], [])
        self.lege("skript/02-ofen.md", "# Ofen\n")
        self.oeffnen()
        nr = self.K.rest_loeschen("S04")["id"]
        self.assertFalse((self.w / "szenen/S04.json").exists())
        self.assertEqual(self.K.liste()["reste"], [])
        with self.assertRaises(ValueError):
            self.K.daten_zurueck("S04")  # ohne Text wären sie gleich wieder ein Rest
        self.lege("skript/02-ofen.md", OFEN)  # Strg+Z im Textfeld
        self.oeffnen()
        self.K.daten_zurueck("S04")
        self.assertEqual(json.loads(self.lies("szenen/S04.json")), daten("S04"))
        self.assertNotIn(nr, [e["id"] for e in self.eintraege()])
        with self.assertRaises(ValueError):
            self.K.rest_loeschen("S01")  # steht im Skript


class OhneLive(Mit):
    live = False


def ohne_live(k):
    return type(k.__name__ + "OhneLive", (k,), {"live": False, "__module__": __name__})


RundreiseOhneLive, StelleOhneLive, TeileOhneLive = map(ohne_live, (Rundreise, Stelle, Teile))
VideosOhneLive, AbbruchOhneLive, KennungenOhneLive = map(ohne_live, (Videos, Abbruch, Kennungen))
del OhneLive


class ZweiGeraete(Mit):
    """Zwei Programme auf demselben Ordner."""
    def setUp(self):
        super().setUp()
        self.A, self.B = self.P, self.oeffnen(self.w)
        self.B.live.e = {**self.B.live.e, "name": "Robin", "geraet": "b" * 16}

    def beide(self):
        self.runde(self.A)
        self.runde(self.B)
        self.runde(self.A)

    def test_eines_loescht_das_andere_tippt_im_kapitel(self):
        v = self.B.live.stand["skript/01-teig.md"]["version"]
        self.B.live.hier("01-teig.md", "S01")
        self.A.papierkorb.szene_loeschen("01-teig.md", "S02")
        self.beide()
        r = self.B.live.abgleichen("kapitel", "01-teig.md", v, TEIG.replace("Eins ä.", "Eins ä, weiter."))
        self.assertEqual(r["konflikte"], [])
        self.assertNotIn("S02", r["text"])
        self.assertIn("weiter.", r["text"])

    def test_tippen_in_der_geloeschten_szene_fragt_nach(self):
        v = self.B.live.stand["skript/01-teig.md"]["version"]
        self.B.live.hier("01-teig.md", "S02")
        self.A.papierkorb.szene_loeschen("01-teig.md", "S02")
        self.beide()
        r = self.B.live.abgleichen("kapitel", "01-teig.md", v, TEIG.replace("Zwei.", "Zwei, weiter."))
        self.assertEqual(len(r["konflikte"]), 1)
        self.assertIn("Zwei, weiter.", r["text"])

    def test_szenendaten_werden_nicht_still_wieder_angelegt(self):
        d = self.B.szene_laden("S02")
        self.A.papierkorb.szene_loeschen("01-teig.md", "S02")
        self.beide()
        self.assertEqual(self.B.papierkorb.geloescht("S02")["von"], "Kim")
        self.assertEqual(self.B.live.darf_schreiben("szenen/S02.json", d["version"]), "weg")
        self.assertIsNone(self.B.papierkorb.geloescht("S01"))

    def test_beide_loeschen_dieselbe_szene(self):
        a = self.A.papierkorb.szene_loeschen("01-teig.md", "S02")["id"]
        nachher = self.bild()
        # B hatte dieselbe Fassung und löscht, bevor etwas ankommt
        self.lege("skript/01-teig.md", TEIG)
        self.lege("szenen/S02.json", als_datei(daten("S02")))
        b = self.B.papierkorb.szene_loeschen("01-teig.md", "S02")["id"]
        self.assertEqual(self.bild(), nachher)
        self.beide()
        self.assertEqual(len(self.eintraege()), 2)
        self.A.papierkorb.wiederherstellen(a)
        self.beide()
        self.B.papierkorb.wiederherstellen(b)
        self.beide()
        self.assertEqual(self.lies("skript/01-teig.md"), TEIG)
        self.assertEqual(self.eintraege(), [])

    def test_das_andere_stellt_wieder_her(self):
        alt = self.bild()
        nr = self.A.papierkorb.kapitel_loeschen("01-teig.md")["id"]
        self.beide()
        self.assertEqual([k["datei"] for k in self.B.live.lage()["kapitel"]], ["02-ofen.md"])
        self.B.papierkorb.wiederherstellen(nr)
        self.beide()
        self.assertEqual(self.bild(), alt)
        self.assertEqual([k["datei"] for k in self.A.live.lage()["kapitel"]], ["01-teig.md", "02-ofen.md"])

    def test_zurueckholen_wird_nicht_als_alter_stand_rueckgaengig_gemacht(self):
        """Der alte Text kommt wieder an. A hat ihn selbst gelöscht und darf ihn trotzdem nicht noch einmal löschen."""
        for name in ("szene", "szene am anfang", "clip", "kommentar", "rasterzeile"):
            for reihenfolge in ("alles", "text zuerst", "eintrag zuerst", "eintrag in Hälften", "eintrag kurz weg"):
                with self.subTest(f"{name}, {reihenfolge}"):
                    self.frisch()
                    self.A, self.B = self.P, self.oeffnen(self.w)
                    alt = self.bild()
                    nr = self.ARTEN[name](self.A.papierkorb)
                    geloescht = self.bild()
                    eintrag = (self.w / "papierkorb" / nr / "eintrag.json").read_bytes()
                    self.runde(self.B)
                    self.B.papierkorb.wiederherstellen(nr)
                    neu = (self.w / "papierkorb" / nr / "eintrag.json").read_bytes()
                    if reihenfolge == "text zuerst":
                        self.lege(f"papierkorb/{nr}/eintrag.json", eintrag)
                        self.runde(self.A)
                        self.lege(f"papierkorb/{nr}/eintrag.json", neu)
                    elif reihenfolge == "eintrag in Hälften":
                        self.lege(f"papierkorb/{nr}/eintrag.json", neu[:len(neu) // 2])
                        self.runde(self.A)
                        self.assertTrue(self.A.papierkorb.eigene, "darf das Löschen nicht vergessen")
                        self.lege(f"papierkorb/{nr}/eintrag.json", neu)
                    elif reihenfolge == "eintrag kurz weg":
                        (self.w / "papierkorb" / nr / "eintrag.json").unlink()
                        self.runde(self.A)
                        self.assertTrue(self.A.papierkorb.eigene, "darf das Löschen nicht vergessen")
                        self.lege(f"papierkorb/{nr}/eintrag.json", neu)
                    elif reihenfolge == "eintrag zuerst":
                        for rel, b in geloescht.items():
                            self.lege(rel, b)
                        self.runde(self.A)
                        for rel, b in alt.items():
                            self.lege(rel, b)
                    self.beide()
                    self.beide()
                    self.assertEqual(self.bild(), alt)
                    self.runde(self.A, sek=papierkorb.NACHSEHEN + 1)
                    self.assertEqual(self.A.papierkorb.eigene, {})
                    self.A.papierkorb.wiederherstellen(self.ARTEN[name](self.A.papierkorb))  # danach geht alles wie immer
                    self.assertEqual(self.bild(), alt)

    def test_zurueckholen_waehrend_die_oberflaeche_noch_speichert(self):
        """A hat das Kapitel offen. Die Nachricht, dass B das Löschen kennt, kann zwischen jedem Schritt eintreffen."""
        rel, nur = "skript/01-teig.md", "01-teig.md"
        for bestaetigt in range(6):
            for marke in range(6):
                with self.subTest(bestaetigt=bestaetigt, marke=marke):
                    self.frisch()
                    self.A = A = self.P
                    alt = self.bild()
                    A.live.hier(nur, "S01")
                    nr = A.papierkorb.szene_loeschen(nur, "S02")["id"]
                    weg, vweg = self.lies(rel), A.live.stand[rel]["version"]
                    ansicht = {"text": weg, "version": vweg, "offen": False}
                    self.runde(A)
                    e = json.loads(self.lies(f"papierkorb/{nr}/eintrag.json"))

                    def ankunft():
                        for r, b in alt.items():
                            if r == rel or r.endswith("S02.json"):
                                self.lege(r, b)
                        A.live.pruefen()
                        self.uhr.t += 1
                        A.live.pruefen()

                    def abgleichen():
                        ansicht["r"] = A.live.abgleichen("kapitel", nur, ansicht["version"], ansicht["text"], unveraendert=not ansicht["offen"])

                    def uebernehmen():
                        r = ansicht["r"]
                        if "text" in r:
                            ansicht.update(text=r["text"], version=r["version"], offen=not r["wie_fremd"])
                            A.live.uebernommen("kapitel", nur, r["version"], r["wie_fremd"])

                    def warten():
                        for _ in range(20):
                            A.live.pruefen()
                            self.uhr.t += 1

                    def speichern():
                        if ansicht["offen"] and A.live.darf_schreiben(rel, ansicht["version"]) == "ok":
                            ansicht.update(version=A.live.schreiben(rel, ansicht["text"], ansicht["version"]), offen=False)
                    for i, schritt in enumerate((ankunft, abgleichen, uebernehmen, warten, speichern, warten)):
                        if i == bestaetigt:
                            A.live.linien[rel].gesehen(vweg)
                        if i == marke:
                            self.lege(f"papierkorb/{nr}/eintrag.json", papierkorb.als_json({**e, "zurueck": "2026-01-01T00:00:00Z"}))
                        schritt()
                    for _ in range(3):  # die Oberfläche läuft weiter
                        abgleichen()
                        uebernehmen()
                        warten()
                        speichern()
                        warten()
                    self.assertEqual(self.bild(), alt)
                    self.assertEqual(ansicht["text"], TEIG)

    def test_neuigkeit_erreicht_das_andere_geraet(self):
        nr = self.B.live.nr
        self.A.papierkorb.datei_loeschen("material/roh/S01.mp4")
        self.B.live.pruefen()
        self.assertGreater(self.B.live.nr, nr)
        self.assertEqual(len(self.B.live.lage()["papierkorb"]), 1)

    def test_datei_kommt_gerade_an(self):
        self.lege("szenen/S02.json", b'{"status": "ge')
        self.A.live.pruefen()
        alt = self.bild()
        with self.assertRaisesRegex(ValueError, "kommt gerade an"):
            self.A.papierkorb.szene_loeschen("01-teig.md", "S02")
        self.assertEqual((self.bild(), self.eintraege()), (alt, []))

    def test_veraltete_ansicht(self):
        v = self.A.live.stand["skript/01-teig.md"]["version"]
        self.lege("skript/01-teig.md", TEIG.replace("Zwei.", "Zwei, vom anderen."))
        self.uhr.t += 1
        self.A.live.pruefen()
        self.uhr.t += 1
        self.A.live.pruefen()
        with self.assertRaisesRegex(ValueError, "geändert"):
            self.A.papierkorb.szene_loeschen("01-teig.md", "S02", version=v)
        self.assertEqual(self.eintraege(), [])

    def test_wiederverwendete_kennung_erbt_nichts(self):
        """B hatte eigene Änderungen an S04. A löscht sie, später entsteht (mit 1.5) eine neue S04."""
        d = daten("S04", notiz="von B")
        self.B.live.schreiben("szenen/S04.json", als_datei(d), self.B.live.stand["szenen/S04.json"]["version"])
        self.beide()
        self.A.papierkorb.szene_loeschen("02-ofen.md", "S04")
        self.beide()
        neu = {"status": "geplant", "notiz": "", "clips": [], "raster": []}
        self.lege("szenen/S04.json", als_datei(neu))
        self.lege("skript/02-ofen.md", '# Ofen\n\n::: szene S04 "Neu"\nOFF: n\n:::\n')
        self.beide()
        self.assertEqual(json.loads(self.lies("szenen/S04.json")), neu)


class MitFassung15(Mit):
    """Das echte 1.5.0 aus dem Verlauf des Repos schreibt dazwischen."""
    FAHRER = """
import json, sys
sys.path.insert(0, sys.argv[1])
import abgleich, server
from pathlib import Path
class Uhr:
    t = 1000.0
    def __call__(self): return self.t
uhr = Uhr()
P = server.Projekt(Path(sys.argv[2])); P.live = abgleich.Abgleich(P, uhr=uhr)
for z in sys.stdin:
    b = json.loads(z)
    try:
        r = eval(b, {"P": P, "L": P.live, "json": json, "uhr": uhr})
    except Exception as e:
        r = {"fehler": repr(e)}
    print("@" + json.dumps(r), flush=True)
"""

    def setUp(self):
        super().setUp()
        alt = self.t / "alt"
        r = subprocess.run(["git", "-C", str(BASIS), "archive", ALT, "schnittpult"], capture_output=True)
        if r.returncode:
            if os.environ.get("CI"):
                self.fail("1.5.0 fehlt im Verlauf: Der Checkout braucht fetch-depth: 0. " + r.stderr.decode(errors="replace"))
            self.skipTest("kein git-Verlauf mit 1.5.0")
        with tarfile.open(fileobj=io.BytesIO(r.stdout)) as tar:
            tar.extractall(alt, filter="data")
        umg = {**os.environ, "PYTHONIOENCODING": "utf-8", "PYTHONUTF8": "1",
               **{n: str(self.t / "geraet15" / n) for n in ("XDG_CONFIG_HOME", "XDG_DATA_HOME", "APPDATA", "LOCALAPPDATA", "HOME")}}
        self.proz = subprocess.Popen([sys.executable, "-c", self.FAHRER, str(alt / "schnittpult"), str(self.w)],
                                     stdin=subprocess.PIPE, stdout=subprocess.PIPE, env=umg, encoding="utf-8")
        self.addCleanup(self.proz.wait)
        self.addCleanup(self.proz.stdout.close)
        self.addCleanup(self.proz.stdin.close)
        self.assertEqual(self.alt("P.konfig()['titel']"), "Test")

    def alt(self, ausdruck):
        self.proz.stdin.write(json.dumps(ausdruck) + "\n")
        self.proz.stdin.flush()
        for z in self.proz.stdout:
            if z.startswith("@"):
                return json.loads(z[1:])
        self.fail("1.5 antwortet nicht")

    def alt_runde(self):
        self.alt("[L.pruefen() or setattr(uhr, 't', uhr.t + 4) for _ in range(3)] and None")

    def test_15_schreibt_nach_dem_loeschen_weiter(self):
        d = json.loads(self.lies("szenen/S02.json"))
        nr = self.K.szene_loeschen("01-teig.md", "S02")["id"]
        self.alt_runde()
        self.assertEqual(self.alt("[k['datei'] for k in L.lage()['kapitel']]"), ["01-teig.md", "02-ofen.md"])
        # 1.5 hat S02 noch offen und legt die Datei beim Speichern wieder an, dazu ein Satz im Kapitel
        d["notiz"] = "in 1.5 weitergeschrieben"
        self.assertIsInstance(self.alt(f"L.schreiben('szenen/S02.json', {als_datei(d)!r}, '')"), str)
        self.alt("L.schreiben('skript/01-teig.md', L.stand['skript/01-teig.md']['text'].replace('Eins', 'Eins und'), "
                 "L.stand['skript/01-teig.md']['version']) and None")
        self.runde(self.P)
        self.assertEqual([r["id"] for r in self.K.liste()["reste"]], ["S02"])
        self.K.wiederherstellen(nr)
        self.assertEqual(self.lies("skript/01-teig.md"), TEIG.replace("Eins", "Eins und"))
        self.assertEqual(json.loads(self.lies("szenen/S02.json")), daten("S02"))
        alles = "".join(p.read_text("utf-8") for p in (self.w / "papierkorb").rglob("*") if p.is_file())
        self.assertIn("in 1.5 weitergeschrieben", alles)

    def test_15_vertraegt_papierkorb_und_kapitel_weg(self):
        nr = self.K.kapitel_loeschen("01-teig.md")["id"]
        self.K.datei_loeschen("material/roh/S04.mp4")
        self.alt_runde()
        self.assertEqual(self.alt("[k['datei'] for k in L.lage()['kapitel']]"), ["02-ofen.md"])
        self.assertEqual(self.alt("sorted(P.uebersicht()['verwaist'])"), [])
        self.assertIsInstance(self.alt("len(P.scannen()['neu'])"), int)
        self.K.wiederherstellen(nr)
        self.alt_runde()
        self.assertEqual(self.alt("L.stand['skript/01-teig.md']['text']"), TEIG)
        self.assertEqual(self.alt("P.szene_laden('S02')['notiz']"), "Notiz zu S02 ü")


class Schnittstelle(Mit):
    def setUp(self):
        super().setUp()
        server.Handler.projekt = self.P
        self.addCleanup(setattr, server.Handler, "projekt", None)
        self.s = plattform.LokalerServer(("127.0.0.1", 0), server.Handler)
        self.port = self.s.server_address[1]
        server.Handler.erlaubte_hosts = {f"127.0.0.1:{self.port}"}
        threading.Thread(target=self.s.serve_forever, daemon=True).start()
        self.addCleanup(self.s.server_close)
        self.addCleanup(self.s.shutdown)

    def rufen(self, art, pfad, body=None, origin=None):
        import http.client
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        try:
            c.request(art, pfad, json.dumps(body).encode() if body is not None else None,
                      {"Content-Type": "application/json", "Origin": origin or f"http://127.0.0.1:{self.port}"})
            r = c.getresponse()
            return r.status, json.loads(r.read() or b"null")
        finally:
            c.close()

    def test_wege(self):
        alt = self.bild()
        _, k = self.rufen("GET", "/api/kapitel/01-teig.md")
        code, r = self.rufen("POST", "/api/papierkorb/loeschen", {"art": "szene", "kapitel": "01-teig.md", "szene": "S02", "version": k["version"]})
        self.assertEqual(code, 200, r)
        self.assertNotIn("S02", r["text"])
        code, l = self.rufen("GET", "/api/papierkorb")
        self.assertEqual([e["titel"] for e in l["eintraege"]], ["S02 Ruhen"])
        code, x = self.rufen("GET", "/api/szene/S02")
        self.assertEqual(x["_papierkorb"]["id"], r["id"])
        # Wer die Szene noch offen hat, legt sie nicht still wieder an
        code, x = self.rufen("PUT", "/api/szene/S02", {**daten("S02"), "version": ""})
        self.assertEqual((code, x.get("weg")), (409, True), x)
        self.assertFalse((self.w / "szenen/S02.json").exists())
        code, x = self.rufen("POST", "/api/papierkorb/wiederherstellen", {"id": r["id"]})
        self.assertEqual((code, x["kapitel"]), (200, "01-teig.md"), x)
        self.assertEqual(self.bild(), alt)
        self.assertEqual(self.rufen("POST", "/api/papierkorb/wiederherstellen", {"id": "../../x"})[0], 400)
        self.assertEqual(self.rufen("POST", "/api/papierkorb/loeschen", {"art": "projekt"})[0], 400)
        self.assertEqual(self.rufen("POST", "/api/papierkorb/endgueltig", origin="http://boese.example")[0], 403)
        self.assertEqual(self.rufen("POST", "/api/szenen-id", {"ids": ["S40"]})[1], {"id": "S41"})

    def test_eben_erst_vom_anderen_geloescht(self):
        """Der Live-Abgleich kennt die Datei bis zum nächsten Nachsehen noch. Speichern darf sie trotzdem nicht neu anlegen."""
        v = self.rufen("GET", "/api/szene/S02")[1]["version"]
        B = self.oeffnen(self.w)
        B.live.e = {**B.live.e, "name": "Robin", "geraet": "b" * 16}
        B.papierkorb.szene_loeschen("01-teig.md", "S02")
        self.runde(self.P, sek=0.5)
        speichern = lambda: self.rufen("PUT", "/api/szene/S02", {**daten("S02", status="fertig"), "version": v})
        self.assertTrue(speichern()[1].get("warten"))
        self.uhr.t += 4
        code, r = speichern()
        self.assertEqual((code, r.get("weg"), (r.get("papierkorb") or {}).get("von")), (409, True, "Robin"), r)
        self.assertFalse((self.w / "szenen/S02.json").exists())

    def test_kapitel_fehlt_wird_gemeldet(self):
        a = self.rufen("POST", "/api/papierkorb/loeschen", {"art": "szene", "kapitel": "02-ofen.md", "szene": "S04"})[1]["id"]
        self.assertEqual(self.rufen("POST", "/api/papierkorb/loeschen", {"art": "kapitel", "kapitel": "02-ofen.md"})[0], 200)
        code, r = self.rufen("POST", "/api/papierkorb/wiederherstellen", {"id": a})
        self.assertEqual((code, r["kapitel_fehlt"]), (409, True))

    def test_neue_szene_darf_gespeichert_werden(self):
        self.lege("skript/02-ofen.md", OFEN + '\n::: szene S09 "Neu"\n:::\n')
        self.runde(self.P)
        self.assertEqual(self.rufen("PUT", "/api/szene/S09", {**daten("S09"), "version": ""})[0], 200)
        # fehlt nur die Datei (von Hand gelöscht), steht die Szene aber im Skript: wie bisher neu anlegen
        v = self.rufen("GET", "/api/szene/S01")[1]["version"]
        (self.w / "szenen/S01.json").unlink()
        self.runde(self.P)
        self.assertEqual(self.rufen("PUT", "/api/szene/S01", {**daten("S01"), "version": v})[0], 200)


if __name__ == "__main__":
    unittest.main()
