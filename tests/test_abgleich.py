"""Live-Abgleich: Zusammenführen, halbfertige Dateien, Konfliktkopien, Anwesenheit.
    python -m unittest discover -s tests -v
"""
import json
import os
import random
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

BASIS = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASIS / "schnittpult"))
import abgleich  # noqa: E402
import server  # noqa: E402
from mischen import abstand, daten_mischen, ohne_basis, text_mischen  # noqa: E402

A = "# Teig\n\n::: szene S01 \"Kneten\"\nBILD: Hände\nOFF: Eins.\nOFF: Zwei.\n:::\n\nEnde\n"


class Text(unittest.TestCase):
    def mische(self, b, m, f, wahl=None):
        e, k = text_mischen(b, m, f, wahl)
        if not k and not wahl:
            self.assertEqual(text_mischen(b, f, m), (e, []), "muss auf beiden Rechnern dasselbe ergeben")
        return e, k

    def test_verschiedene_stellen(self):
        e, k = self.mische(A, A.replace("Eins", "Eins a"), A.replace("Ende", "Schluss"))
        self.assertEqual((e, k), (A.replace("Eins", "Eins a").replace("Ende", "Schluss"), []))

    def test_direkt_benachbarte_zeilen(self):
        e, k = self.mische(A, A.replace("Eins.", "1"), A.replace("Zwei.", "2"))
        self.assertEqual((e, k), (A.replace("Eins.", "1").replace("Zwei.", "2"), []))

    def test_nur_eine_seite_und_gleich(self):
        self.assertEqual(self.mische(A, A, A + "x"), (A + "x", []))
        self.assertEqual(self.mische(A, A + "x", A), (A + "x", []))
        self.assertEqual(self.mische(A, A + "x", A + "x"), (A + "x", []))

    def test_beide_haengen_an(self):
        e, k = self.mische(A, A + "\nMein Absatz\n", A + "\nEtwas ganz anderes\n")
        self.assertEqual(k, [])
        self.assertIn("Mein Absatz", e)
        self.assertIn("Etwas ganz anderes", e)

    def test_weitergeschriebene_zeile_wird_nicht_verdoppelt(self):
        _, k = text_mischen(A, A + "Das Brot", A + "Das Brot ist fertig")
        self.assertEqual(len(k), 1)

    def test_gleiche_zeile_ist_ueberschneidung(self):
        m, f = A.replace("Eins.", "Meins."), A.replace("Eins.", "Deins.").replace("Ende", "Schluss")
        e, k = text_mischen(A, m, f)
        self.assertEqual([(x["ort"], x["meins"], x["fremd"]) for x in k], [("Zeile 5", "OFF: Meins.", "OFF: Deins.")])
        self.assertIn("Meins", e)
        self.assertIn("Schluss", e)
        i = k[0]["id"]
        self.assertEqual(text_mischen(A, m, f, {i: "fremd"}), (f, []))
        self.assertEqual(text_mischen(A, m, f, {i: "meins"}), (m.replace("Ende", "Schluss"), []))
        self.assertIn("OFF: Meins.\nOFF: Deins.\n", text_mischen(A, m, f, {i: "beide"})[0])

    def test_geloescht_gegen_geaendert(self):
        _, k = text_mischen(A, A.replace("OFF: Eins.\n", ""), A.replace("Eins.", "Eins!"))
        self.assertEqual((k[0]["meins"], k[0]["fremd"], k[0]["beide"]), ("", "OFF: Eins!", False))

    def test_zufall_verliert_keine_neue_zeile(self):
        z = random.Random(7)
        for lauf in range(400):
            b = [f"Zeile {i} {z.random()}" if z.random() > .3 else "" for i in range(z.randint(0, 25))]
            fassungen, neu = [], []
            for wer in "mf":
                t = list(b)
                for n in range(z.randint(0, 5)):
                    s = f"{wer}{lauf}-{n} {z.random()}"
                    art, i = z.choice("eaw"), z.randint(0, len(t))
                    if art == "e":
                        t.insert(i, s)
                    elif i < len(t):
                        t[i:i + 1] = [s] if art == "a" else []
                fassungen.append("\n".join(t))
                neu += [x for x in t if x and x not in b]
            e, k = self.mische("\n".join(b), *fassungen)
            alles = e + "\n" + "\n".join(x["meins"] + "\n" + x["fremd"] for x in k)
            for x in neu:
                self.assertEqual(e.split("\n").count(x) <= 1, True)
                self.assertIn(x, alles.split("\n"))

    def test_hilfen(self):
        self.assertLess(abstand("a\nHal", "a\nHallo"), abstand("a", "a\nHallo"))
        self.assertEqual(ohne_basis("a\nb\nc", "a\nx\nc"), "a\nc")


def szene(**k):
    return {"status": "geplant", "notiz": "", "clips": [], "raster": [], **k}


def clip(i, **k):
    return {"id": i, "pfad": f"material/{i}.mp4", "art": "roh", "kommentare": [], **k}


class Daten(unittest.TestCase):
    def test_felder_und_ids(self):
        b = szene(clips=[clip("c1"), clip("c2")], raster=[{"id": "r1", "clip": "c1", "werte": {"musik": "a", "atmo": "b"}}])
        m = json.loads(json.dumps(b))
        f = json.loads(json.dumps(b))
        m["status"] = "gedreht"
        m["clips"][0]["ein"] = 1.5
        m["clips"][0]["kommentare"].append({"t": 1, "text": "von mir"})
        m["raster"][0]["werte"]["musik"] = "neu"
        m["clips"].append(clip("c9"))
        f["notiz"] = "Notiz"
        f["clips"][0]["aus"] = 4
        f["clips"][0]["kommentare"].append({"id": "k1", "t": 2, "text": "von dir"})
        f["raster"][0]["werte"]["atmo"] = "neu"
        f["clips"] = [f["clips"][0], clip("c5")]  # c2 entfernt, c5 neu
        e, k = daten_mischen(b, m, f)
        self.assertEqual(k, [])
        self.assertEqual((e["status"], e["notiz"], [c["id"] for c in e["clips"]]), ("gedreht", "Notiz", ["c1", "c5", "c9"]))
        self.assertEqual((e["clips"][0]["ein"], e["clips"][0]["aus"]), (1.5, 4))
        self.assertEqual({x["text"] for x in e["clips"][0]["kommentare"]}, {"von mir", "von dir"})
        self.assertEqual(e["raster"][0]["werte"], {"musik": "neu", "atmo": "neu"})
        self.assertEqual(daten_mischen(b, f, m)[0], e)

    def test_ueberschneidung(self):
        b, m, f = szene(notiz="a"), szene(notiz="b", status="gedreht"), szene(notiz="c", status="fertig")
        e, k = daten_mischen(b, m, f)
        self.assertEqual({x["ort"]: (x["meins"], x["fremd"], x["beide"]) for x in k},
                         {"Notiz": ("b", "c", True), "Status": ("gedreht", "fertig", False)})
        self.assertEqual(daten_mischen(b, m, f, {x["id"]: "beide" if x["beide"] else "fremd" for x in k}),
                         (szene(notiz="b\nc", status="fertig"), []))

    def test_clip_entfernt_und_bearbeitet(self):
        b = szene(clips=[clip("c1")], raster=[{"id": "r1", "clip": "c1", "werte": {}}])
        m = szene(raster=[{"id": "r1", "clip": "", "werte": {}}])
        f = szene(clips=[clip("c1", ein=3)], raster=[{"id": "r1", "clip": "c1", "werte": {}}])
        e, k = daten_mischen(b, m, f)
        self.assertEqual((len(k), len(e["clips"])), (1, 1))  # bis zur Entscheidung bleibt der Clip
        self.assertEqual(daten_mischen(b, m, f, {k[0]["id"]: "meins"}), (szene(raster=m["raster"]), []))

    def test_kommentar_geloescht(self):
        x, y = {"t": 1, "text": "x"}, {"t": 2, "text": "y"}
        e, _ = daten_mischen(szene(clips=[clip("c", kommentare=[x, y])]), szene(clips=[clip("c", kommentare=[y])]),
                             szene(clips=[clip("c", kommentare=[x, y], ein=1)]))
        self.assertEqual(e["clips"], [clip("c", kommentare=[y], ein=1)])


class Uhr:
    t = 1000.0

    def __call__(self):
        return self.t


class Mit(unittest.TestCase):
    """Ein Projekt mit Abgleich, dessen Uhr der Test stellt."""
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(self.tmp.cleanup)
        self.t = Path(self.tmp.name).resolve()
        umg = {n: str(self.t / n) for n in ("XDG_CONFIG_HOME", "XDG_DATA_HOME", "APPDATA", "LOCALAPPDATA", "HOME")}  # HOME: macOS
        p = mock.patch.dict(os.environ, umg)
        p.start()
        self.addCleanup(p.stop)
        self.w = self.t / "Projekt Ü"
        (self.w / "skript").mkdir(parents=True)
        (self.w / "szenen").mkdir()
        self.lege("projekt.json", '{"titel": "Test"}')
        self.lege("skript/01-teig.md", A)
        self.lege("szenen/S01.json", json.dumps(szene()))
        self.uhr = Uhr()
        self.L = self.neu()

    def neu(self):
        P = server.Projekt(self.w)
        P.live = abgleich.Abgleich(P, uhr=self.uhr)
        return P.live

    def lege(self, rel, inhalt):
        p = self.w / rel
        p.parent.mkdir(exist_ok=True)
        p.write_bytes(inhalt if isinstance(inhalt, bytes) else inhalt.encode())

    def lies(self, rel):
        return (self.w / rel).read_bytes().decode()

    def runde(self, sek=0.2, n=2):
        for _ in range(n):
            self.L.pruefen()
            self.uhr.t += sek
        self.L.pruefen()

    def v(self, rel="skript/01-teig.md"):
        return self.L.stand[rel]["version"]

    def titel(self):
        return [k["datei"] for k in self.L.lage()["kapitel"]]


class Halbfertig(Mit):
    def test_json(self):
        alt = self.v("szenen/S01.json")
        for kaputt in (b"", b'{"status": "fer', b"[]", b"\0" * 40, b'{"a": "\xc3'):
            self.lege("szenen/S01.json", kaputt)
            self.runde(5)
            self.assertEqual(self.v("szenen/S01.json"), alt)
            self.assertEqual(self.L.P.alle_szenen_daten()["S01"]["status"], "geplant")
        self.lege("szenen/S01.json", json.dumps(szene(status="fertig")))
        self.L.pruefen()
        self.assertEqual(self.L.lage()["szenen"]["S01"]["status"], "fertig")

    def test_projekt_json_kaputt_stoert_nicht(self):
        self.lege("projekt.json", "")
        self.runde()
        self.assertEqual(self.L.P.konfig()["titel"], "Test")

    def test_skript(self):
        alt = self.v()
        self.lege("skript/01-teig.md", b"")
        self.runde(20)
        self.assertEqual(self.v(), alt)
        self.lege("skript/01-teig.md", A[:40])  # abgeschnitten: wartet länger
        self.runde()
        self.assertEqual(self.v(), alt)
        self.lege("skript/01-teig.md", A + "mehr\n")
        self.runde()
        self.assertEqual(self.L.stand["skript/01-teig.md"]["text"], A + "mehr\n")
        self.lege("skript/01-teig.md", A)  # wirklich gekürzt: gilt nach kurzer Zeit
        self.runde(2)
        self.assertEqual(self.L.stand["skript/01-teig.md"]["text"], A)

    def test_waehrenddessen_nicht_ueberschreiben(self):
        v = self.v()
        self.lege("skript/01-teig.md", b"")
        self.assertEqual(self.L.darf_schreiben("skript/01-teig.md", v), "warten")
        self.assertEqual(self.L.abgleichen("kapitel", "01-teig.md", v, A + "x"), {"warten": True})
        self.uhr.t += 11
        self.assertEqual(self.L.darf_schreiben("skript/01-teig.md", v), "ok")

    def test_kurz_verschwunden(self):
        v = self.v()
        (self.w / "skript/01-teig.md").unlink()
        self.runde()
        self.assertEqual(self.titel(), ["01-teig.md"])
        self.assertEqual(self.L.darf_schreiben("skript/01-teig.md", v), "warten")
        self.lege("skript/01-teig.md", A)
        nr = self.L.nr
        self.runde()
        self.assertEqual(self.L.nr, nr)
        (self.w / "skript/01-teig.md").unlink()
        self.runde(2)
        self.assertEqual(self.titel(), [])
        self.assertEqual(self.L.abgleichen("kapitel", "01-teig.md", v, A), {"weg": True})
        self.assertEqual(self.L.darf_schreiben("skript/01-teig.md", v), "weg")

    def test_crlf_bom_und_neuer_zeitstempel_sind_keine_aenderung(self):
        nr = self.L.nr
        self.lege("skript/01-teig.md", b"\xef\xbb\xbf" + A.replace("\n", "\r\n").encode())
        self.runde()
        os.utime(self.w / "skript/01-teig.md", (1, 1))
        self.runde()
        self.assertEqual(self.L.nr, nr)
        self.assertEqual(self.L.darf_schreiben("skript/01-teig.md", self.v()), "ok")

    def test_crlf_zusammenfuehren(self):
        v = self.v()
        self.lege("skript/01-teig.md", A.replace("Ende", "Schluss").replace("\n", "\r\n"))
        self.runde()
        r = self.L.abgleichen("kapitel", "01-teig.md", v, A.replace("Eins", "1"))
        self.assertEqual((r["text"], r["konflikte"]), (A.replace("Ende", "Schluss").replace("Eins", "1"), []))

    def test_eigenes_speichern_ist_nicht_fremd(self):
        v = self.L.schreiben("skript/01-teig.md", A + "x\n", self.v())
        nr = self.L.nr
        self.runde()
        self.assertEqual((self.L.nr, self.v(), self.L.fremd_gesehen), (nr, v, {}))


class Kapitel(Mit):
    def test_neu_und_umbenannt(self):
        self.lege("skript/02-ofen.md", "# Ofen\n")
        self.runde()
        self.assertEqual(self.titel(), ["01-teig.md", "02-ofen.md"])
        (self.w / "skript/01-teig.md").rename(self.w / "skript/03-teig.md")
        self.runde(2)
        self.assertEqual(self.titel(), ["02-ofen.md", "03-teig.md"])
        self.assertEqual(self.L.lage()["umbenannt"], {"01-teig.md": "03-teig.md"})

    def test_gleichzeitig_gespeichert_verliert_nichts(self):
        """Der Cloud-Client ersetzt meine gespeicherte Fassung durch eine, die sie nie gesehen hat."""
        n = "skript/01-teig.md"
        for offen in (True, False):
            with self.subTest(offen=offen):
                self.lege(n, A)
                self.L = self.neu()
                self.L.hier("01-teig.md" if offen else None, None)
                v = self.L.schreiben(n, A.replace("Eins", "Mein Satz"), self.v())
                self.lege(n, A.replace("Ende", "Schluss"))
                self.runde()
                soll = A.replace("Eins", "Mein Satz").replace("Ende", "Schluss")
                if offen:
                    r = self.L.abgleichen("kapitel", "01-teig.md", v, A.replace("Eins", "Mein Satz"))
                    self.assertEqual((r["text"], r["konflikte"], r["wie_fremd"]), (soll, [], False))
                else:
                    self.assertEqual(self.lies(n), soll)

    def test_andere_hat_meinen_absatz_verbessert(self):
        n, absatz = "skript/01-teig.md", "OFF: Der Teig ruht eine Stunde an einem warmen Ort, bis er doppelt so gros ist.\n"
        self.L.schreiben(n, A + absatz, self.v())
        self.lege(n, A + absatz.replace("gros", "groß"))
        self.runde()
        self.assertEqual(self.lies(n), A + absatz.replace("gros", "groß"))
        self.assertEqual(self.L.lage()["ueberschneidungen"], [])

    def test_viele_eigene_staende_und_spaete_fremde(self):
        """Die fremde Fassung kennt nur meinen ersten Stand; alles danach muss bleiben."""
        n, staende = "skript/01-teig.md", [A]
        for i in range(12):
            staende.append(staende[-1] + f"OFF: Mein Satz Nummer {i}.\n")
            self.L.schreiben(n, staende[-1])
        for i in (0, 1, 5, 11):
            with self.subTest(gesehen=i):
                f = {"version": f"x{i}", "text": staende[i].replace("Zwei", "Drei")}
                e, k = self.L._mischen(n, self.L.linien[n], staende[-1], f)
                self.assertEqual((e, k), (staende[-1].replace("Zwei", "Drei"), []))

    def test_entwurf_wird_nach_absturz_gerettet(self):
        self.L.entwurf("kapitel", "01-teig.md", A + "halb getippt")
        neu = abgleich.Abgleich(self.L.P, self.L.gedaechtnis.parent.parent)
        self.assertIn("nicht gespeicherten Stand", neu.lage()["hinweise"][0]["text"])
        f = next(neu.sicherungen.glob("*_nicht-gespeichert.md"))
        self.assertEqual(f.read_text("utf-8"), A + "halb getippt")
        self.assertEqual(self.lies("skript/01-teig.md"), A)
        self.L.entwurf("kapitel", "01-teig.md", A + "gespeichert")
        self.L.schreiben("skript/01-teig.md", A + "gespeichert")
        self.assertEqual(list(self.L.sicherungen.glob("offen_*")), [])

    def test_parken_und_wieder_oeffnen(self):
        n = "skript/01-teig.md"
        self.L.offen["kapitel"] = "01-teig.md"
        v0 = self.v()
        self.lege(n, A.replace("Eins", "Deins"))
        self.runde()
        self.L.parken("kapitel", "01-teig.md", v0, A.replace("Eins", "Meins"))
        self.L.hier("anderes.md", None)
        self.runde()
        self.assertEqual(self.lies(n), A.replace("Eins", "Deins"))
        self.assertEqual(len(self.L.lage()["ueberschneidungen"]), 1)
        e = self.L.eigener_stand(n)
        self.assertEqual(e["text"], A.replace("Eins", "Meins"))
        self.assertEqual(len(self.L.abgleichen("kapitel", "01-teig.md", e["version"], e["text"])["konflikte"]), 1)

    def test_geparkt_ohne_ueberschneidung_wird_nachgeholt(self):
        n, v0 = "skript/01-teig.md", self.v()
        self.lege(n, A.replace("Zwei", "Drei"))
        self.runde()
        self.L.parken("kapitel", "01-teig.md", v0, A.replace("Eins", "Meins"))
        self.runde()
        self.assertEqual(self.lies(n), A.replace("Eins", "Meins").replace("Zwei", "Drei"))

    def test_selbst_von_anderer_stelle_gespeichert(self):
        n, v0 = "skript/01-teig.md", self.v()
        self.L.schreiben(n, A + "Nachtrag\n")
        r = self.L.abgleichen("kapitel", "01-teig.md", v0, A.replace("Eins", "Meins"))
        self.assertEqual((r["text"], r["konflikte"]), (A.replace("Eins", "Meins") + "Nachtrag\n", []))
        self.assertTrue(self.L.abgleichen("kapitel", "01-teig.md", v0, A)["wie_fremd"])

    def test_fremde_loeschung_gilt_wenn_gesehen(self):
        """Hat das andere Gerät meinen Stand gemeldet, ist das Fehlen meines Absatzes eine gewollte Löschung."""
        n = "skript/01-teig.md"
        v = self.L.schreiben(n, A + "Mein Absatz\n", self.v())
        self.lege("anwesenheit/" + "a" * 16 + ".json", json.dumps({"sitzung": "1", "gesehen": {n: v}}))
        self.runde()
        self.lege(n, A.replace("Ende", "Schluss"))
        self.runde(4)
        self.assertEqual(self.lies(n), A.replace("Ende", "Schluss"))

    def test_kein_endloses_hin_und_her(self):
        """Ohne Meldung wird ein genau zurückgesetzter Stand einmal verteidigt, dann gilt er – gesichert und mit Hinweis."""
        n = "skript/01-teig.md"
        self.L.schreiben(n, A + "Mein Absatz\n", self.v())
        self.lege(n, A)
        self.runde(4)
        self.assertEqual(self.lies(n), A + "Mein Absatz\n")
        self.lege(n, A)
        self.runde(4)
        self.assertEqual(self.lies(n), A)
        self.assertEqual(len(self.L.lage()["hinweise"]), 1)
        self.assertTrue(any("Mein Absatz" in p.read_text("utf-8") for p in self.L.sicherungen.iterdir()))

    def test_ueberschneidung_wird_gesichert_und_nicht_ueberschrieben(self):
        n = "skript/01-teig.md"
        meins, fremd = A.replace("Eins", "Meins"), A.replace("Eins", "Deins")
        self.L.schreiben(n, meins, self.v())
        self.lege(n, fremd)
        self.runde()
        self.assertEqual(self.lies(n), fremd)
        self.assertEqual(self.L.lage()["ueberschneidungen"], [{"art": "kapitel", "name": "01-teig.md"}])
        self.assertIn(meins, [p.read_text("utf-8") for p in self.L.sicherungen.iterdir()])
        eigen = self.L.eigener_stand(n)
        self.assertEqual(eigen["text"], meins)
        self.L.hier("01-teig.md", None)
        r = self.L.abgleichen("kapitel", "01-teig.md", eigen["version"], meins)
        r = self.L.abgleichen("kapitel", "01-teig.md", eigen["version"], meins, {r["konflikte"][0]["id"]: "beide"})
        self.assertEqual(r["konflikte"], [])
        self.L.uebernommen("kapitel", "01-teig.md", r["version"], r["wie_fremd"])
        self.assertEqual(self.L.darf_schreiben(n, r["version"]), "ok")
        self.L.schreiben(n, r["text"], r["version"])
        self.runde()
        self.assertIn("OFF: Meins.\nOFF: Deins.\n", self.lies(n))
        self.assertEqual(self.L.lage()["ueberschneidungen"], [])

    def test_szene_geschlossen(self):
        n = "szenen/S01.json"
        self.L.schreiben(n, json.dumps(szene(status="gedreht")), self.v(n))
        self.lege(n, json.dumps(szene(notiz="fremd")))
        self.runde()
        self.assertEqual(json.loads(self.lies(n)), szene(status="gedreht", notiz="fremd"))

    def test_lesbar_fuer_1_2_0(self):
        """1.2.0 liest Szenen ohne Vorwissen und gibt unbekannte Felder unverändert zurück."""
        self.L.schreiben("szenen/S01.json", json.dumps(szene(clips=[clip("c1", kommentare=[{"id": "k1", "t": 1, "text": "x"}])])))
        d = json.loads(self.lies("szenen/S01.json"))
        self.assertEqual(set(d), {"status", "notiz", "clips", "raster"})
        self.assertEqual(sorted(p.name for p in (self.w / "skript").iterdir()), ["01-teig.md"])


class Kopien(Mit):
    def test_namen(self):
        da = {"01-teig", "S01", "03-der-konflikt"}
        for n in ("01-teig.sync-conflict-20260102-101010-ABCDEF7", "01-teig (conflicted copy 2026-01-02 101010)",
                  "01-teig (Kims in Konflikt stehende Kopie 2026-01-02)", "01-teig (SFConflict x 2026-01-02-10-10-10)",
                  "01-teig_conflict-20260102-101010", "01-teig (1)", "01-teig 2", "01-teig_Geraet_Jan-02-1010-2026_Conflict"):
            self.assertEqual(abgleich.kopie_von(n, da), "01-teig", n)
        self.assertEqual(abgleich.kopie_von("01-teig-LAPTOP-7", da, lambda o: True), "01-teig")
        for n in ("03-der-konflikt", "01-teig-ruhen", "04-konflikt-am-ofen", "S01-B", "Teil 2", "05-conflict"):
            self.assertIsNone(abgleich.kopie_von(n, da - {n}), n)

    def test_kopie_ist_kein_kapitel_und_wird_nie_geloescht(self):
        k = "skript/01-teig (conflicted copy 2026-01-02 101010).md"
        self.lege(k, A.replace("Ende", "Schluss") + "Nur in der Kopie\n")
        s = "szenen/S01-LAPTOP-7.json"
        self.lege("szenen/S01.json", json.dumps(szene(clips=[clip("c1", ein=1)])))
        self.lege(s, json.dumps(szene(clips=[clip("c1", ein=2)], notiz="aus Kopie")))
        self.runde()
        self.assertEqual(self.titel(), ["01-teig.md"])
        self.assertEqual(list(self.L.lage()["szenen"]), ["S01"])
        self.assertEqual({x["datei"]: x["original"] for x in self.L.lage()["kopien"]}, {k: "skript/01-teig.md", s: "szenen/S01.json"})
        self.runde(60)
        self.assertTrue((self.w / k).exists() and (self.w / s).exists())
        r = self.L.kopie_mischen(k)
        self.assertEqual(len(r["konflikte"]), 1)  # Ende/Schluss, gemeinsamer Stand unbekannt
        self.assertTrue((self.w / k).exists())
        inhalt = self.lies(k)
        r = self.L.kopie_mischen(k, {r["konflikte"][0]["id"]: "fremd"}, anwenden=True)
        self.assertTrue(r["erledigt"])
        self.assertIn("Schluss\nNur in der Kopie\n", self.lies("skript/01-teig.md"))
        self.assertEqual(self.lies("erledigte-kopien/" + Path(k).name), inhalt)
        r = self.L.kopie_mischen(s, anwenden=True)
        self.assertNotIn("erledigt", r)  # In-Punkt verschieden
        self.assertTrue(self.L.kopie_mischen(s, {k["id"]: "meins" for k in r["konflikte"]}, anwenden=True)["erledigt"])
        self.assertEqual(json.loads(self.lies("szenen/S01.json"))["notiz"], "aus Kopie")

    def test_gesperrte_kopie_bleibt_liegen(self):
        """Hält ein anderes Programm die Kopie offen, scheitert das Wegräumen. Gelöscht werden darf sie dabei nicht."""
        k = "skript/01-teig (conflicted copy 2026-01-02 101010).md"
        self.lege(k, A + "Nur in der Kopie\n")
        self.runde()
        inhalt, echt = self.lies(k), os.replace

        def gesperrt(q, z):
            if Path(q).name == Path(k).name:
                raise PermissionError(13, "gesperrt")
            return echt(q, z)
        wahl = {x["id"]: "fremd" for x in self.L.kopie_mischen(k)["konflikte"]}
        with mock.patch("os.replace", gesperrt), self.assertRaises(PermissionError):
            self.L.kopie_mischen(k, wahl, anwenden=True)
        self.assertTrue((self.w / k).exists(), "Konfliktkopie ist weg")
        self.assertEqual(self.lies(k), inhalt)
        self.runde()
        self.assertEqual([x["datei"] for x in self.L.lage()["kopien"]], [k])
        # Beim nächsten Versuch geht es, und nichts steht doppelt da
        r = self.L.kopie_mischen(k, anwenden=True)
        self.assertTrue(r["erledigt"], r)
        self.assertEqual(self.lies("skript/01-teig.md").count("Nur in der Kopie"), 1)
        self.assertEqual(self.lies("erledigte-kopien/" + Path(k).name), inhalt)

    def test_schon_enthalten(self):
        n = "skript/01-teig.md"
        meins = A.replace("Eins", "Mein Satz")
        self.L.schreiben(n, meins, self.v())
        self.lege(n, A.replace("Zwei.\n", "").replace("OFF: :::", ":::"))
        self.lege("skript/01-teig.sync-conflict-20260102-101010-ABCDEF7.md", meins)
        self.runde()
        self.assertIn("Mein Satz", self.lies(n))
        r = self.L.kopie_mischen("skript/01-teig.sync-conflict-20260102-101010-ABCDEF7.md")
        self.assertEqual((r["enthalten"], r["konflikte"]), (True, []))

    def test_szene_mit_aehnlichem_namen_bleibt_szene(self):
        self.lege("skript/01-teig.md", A + '::: szene S01-B "Zwei"\n:::\n')
        self.lege("szenen/S01-B.json", json.dumps(szene()))
        self.runde()
        self.assertEqual(sorted(self.L.lage()["szenen"]), ["S01", "S01-B"])


class Anwesenheit(Mit):
    ANDERE = "anwesenheit/" + "b" * 16 + ".json"

    def melde(self, **k):
        self.lege(self.ANDERE, json.dumps({"sitzung": "x", "name": "Kim", "kapitel": "01-teig.md", "szene": "S01", "schreibt": True, **k}))
        self.L.pruefen()

    def test_anzeigen_und_veralten_ohne_fremde_uhr(self):
        self.melde()
        os.utime(self.w / self.ANDERE, (5e9, 5e9))  # Uhr des anderen geht Jahrzehnte vor
        a = self.L.anwesend()[0]
        self.assertEqual((a["name"], a["kapitel"], a["szene"], a["schreibt"]), ("Kim", "01-teig.md", "S01", True))
        self.uhr.t += 120
        self.assertFalse(self.L.anwesend()[0]["schreibt"])
        self.uhr.t += 600
        self.assertEqual(self.L.anwesend(), [])

    def test_alte_datei_gilt_erst_nach_aenderung(self):
        self.melde()
        self.L = self.neu()
        self.assertEqual(self.L.anwesend(), [])
        self.melde(zaehler=2)
        self.assertEqual(len(self.L.anwesend()), 1)

    def eigene(self):
        return self.w / "anwesenheit" / (self.L.e["geraet"] + ".json")

    def test_schreibt_selten_und_ohne_rechnernamen(self):
        self.melde()
        self.uhr.t += 31
        self.L.pruefen()
        schreibungen, alt = 0, self.eigene().read_bytes()
        for i in range(240):  # zwei Minuten Dauertippen, ständig andere Szene
            self.L.hier("01-teig.md", f"S{i}", True)
            self.uhr.t += 0.5
            self.L.pruefen()
            if (neu := self.eigene().read_bytes()) != alt:
                schreibungen, alt = schreibungen + 1, neu
        self.assertLessEqual(schreibungen, 4)
        self.assertGreaterEqual(schreibungen, 3)
        self.uhr.t += 40
        self.L.pruefen()
        alt = self.eigene().stat().st_mtime_ns
        for _ in range(100):
            self.uhr.t += 31
            self.L.pruefen()
        self.assertEqual(self.eigene().stat().st_mtime_ns, alt)  # ohne Änderung wird nicht geschrieben
        import platform
        text = self.eigene().read_text("utf-8")
        self.assertNotIn(platform.node() or "?", text)
        self.assertRegex(self.eigene().name, r"^[0-9a-f]{16}\.json$")

    def test_antwort_fuer_neue_und_abmelden(self):
        self.uhr.t += 31
        self.L.pruefen()
        vorher = self.eigene().read_bytes()
        self.melde(sitzung="neu")
        self.uhr.t += 31
        self.L.pruefen()
        self.assertNotEqual(self.eigene().read_bytes(), vorher)
        self.L.beenden()
        self.assertFalse(self.eigene().exists())
        self.assertTrue((self.w / self.ANDERE).exists())

    def test_kaputte_dateien(self):
        for x in (b"", b"[1]", b"{", b'{"gesehen": 3, "name": 7}'):
            self.lege(self.ANDERE, x)
            self.L.pruefen()
        self.lege("anwesenheit/" + "b" * 16 + " (conflicted copy).json", "{}")
        self.L.pruefen()
        self.assertEqual(len(self.L.anwesend()), 1)


class Ausgeschaltet(Mit):
    def test_wie_1_2_0(self):
        self.L.einstellen(an=False)
        self.assertFalse(self.L.lage()["an"])
        self.assertEqual(list((self.w / "anwesenheit").glob("*")), [])
        P = self.L.P
        v = P.version(P.skript / "01-teig.md")
        self.lege("skript/01-teig.md", A + "fremd\n")
        self.assertNotEqual(P.version(P.skript / "01-teig.md"), v)
        self.assertEqual(P.lesen(P.skript / "01-teig.md"), A + "fremd\n")
        P.schreiben(P.skript / "01-teig.md", "eigen\n")
        self.L.einstellen(an=True)
        self.assertEqual(self.L.stand["skript/01-teig.md"]["text"], "eigen\n")
        self.assertTrue(abgleich.einstellungen()["an"])


if __name__ == "__main__":
    unittest.main()


class UmlauteVomMac(Mit):
    """Ein Kapitel, dessen Name auf dem Mac zerlegt (NFD) angelegt wurde, im Live-Abgleich unter Linux."""
    def test_nfd_kapitel(self):
        import unicodedata
        nfd, nfc = (unicodedata.normalize(f, "02-über.md") for f in ("NFD", "NFC"))
        self.lege("skript/" + nfd, A)
        self.L = self.neu()
        for anfrage in (nfc, nfd):  # die Oberfläche kann beide Formen schicken
            rel = self.L._rel("kapitel", anfrage)
            self.assertEqual(rel, "skript/" + nfd)
            r = self.L.abgleichen("kapitel", anfrage, self.v(rel), A + "mein Satz\n")
            self.assertEqual((r.get("konflikte", []), r.get("text", A + "mein Satz\n")), ([], A + "mein Satz\n"), r)
        self.L.schreiben(rel, A + "mein Satz\n", self.v(rel))
        self.assertEqual(sorted(os.listdir(self.w / "skript")), sorted(["01-teig.md", nfd]))  # keine zweite Datei
        self.assertIn("mein Satz", self.lies("skript/" + nfd))
        self.lege("skript/" + nfd, A + "mein Satz\nvon draußen\n")
        self.runde()
        self.assertTrue(self.L.stand[rel]["text"].endswith("von draußen\n"))
