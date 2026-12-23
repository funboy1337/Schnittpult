"""Echtes Programmfenster mit gebremstem oder kaputtem Datenteil (nur für test_beenden.py).

    beenden_fahrer.py <programmordner> <fall> <projekt> <zweites projekt>

Ausgabe: eine JSON-Zeile je Beobachtung, {"was": …, "wert": …}.
"""
import json
import os
import signal
import sys
import threading
import time
from pathlib import Path

programm, fall, projekt, zweites = sys.argv[1:]
sys.argv = [str(Path(programm) / "app.py"), projekt]
sys.path.insert(0, programm)
import app  # noqa: E402
try:
    import einfuegen  # noqa: E402  ab 1.4.0
except ImportError:
    einfuegen = None
server = app.server
from PySide6.QtCore import QTimer, QUrl, Qt  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication, QMessageBox  # noqa: E402

plattform, Handler = app.server.plattform, app.server.Handler
app.FRAGE_NACH = 12_000 if fall == "langsam" else 3_000
bremse = {}  # Anfang der Adresse -> Sekunden
ersetzen, do_get = plattform.ersetzen, Handler.do_GET
schreiben = {"art": "normal"}


def get(h):
    time.sleep(next((s for p, s in bremse.items() if h.path.startswith(p)), 0))
    return do_get(h)


def ersetzen_gestoert(quelle, ziel, *a, **k):
    if Path(projekt) in Path(ziel).parents and Path(ziel).parent.name in ("skript", "szenen"):
        if schreiben["art"] == "kaputt" and schreiben.get("nur", b"") in Path(quelle).read_bytes():
            Path(quelle).unlink()
            raise PermissionError(13, "gesperrt")
        if schreiben["art"] == "haengt":
            threading.Event().wait()
        time.sleep(schreiben.get("sekunden", 0))
    return ersetzen(quelle, ziel, *a, **k)


Handler.do_GET, plattform.ersetzen = get, ersetzen_gestoert
halten = {"an": False}  # die nächste Lage-Antwort nach einem Einfüge-Auftrag fertig berechnet zurückhalten
antwort, do_put = Handler.antwort, Handler.do_PUT


def antwort_gehalten(h, code, daten, *a, **k):
    if halten["an"] and h.command == "GET" and h.path.startswith("/api/einfuegen"):
        halten["an"] = False
        time.sleep(1.5)
    return antwort(h, code, daten, *a, **k)


def put(h):
    do_put(h)
    if fall == "ueberholt" and h.path.startswith("/api/einfuegen") and h.path == "/api/einfuegen":
        halten["an"] = True


Handler.antwort, Handler.do_PUT, Handler.do_POST = antwort_gehalten, put, put


def melde(was, wert=True):
    print(json.dumps({"was": was, "wert": wert}), flush=True)


def box():
    return next((w for w in QApplication.topLevelWidgets() if isinstance(w, QMessageBox) and w.isVisible()), None)


def klick(text):
    b = box()
    knopf = next((k for k in b.buttons() if k.text().replace("&", "").startswith(text)), None) if b else None
    melde("klick " + text, bool(knopf))
    if knopf:
        knopf.click()


class Ablauf:
    def __init__(self, f):
        self.f = f
        self.g = getattr(self, fall)()
        self.weiter(None)

    def weiter(self, wert):
        try:
            art, *rest = self.g.send(wert)
        except StopIteration:
            return
        if art == "js":
            self.f.seite.runJavaScript(f"JSON.stringify({rest[0]})", 0, lambda r: self.weiter(json.loads(r) if r else None))
        elif art == "warte":
            QTimer.singleShot(int(rest[0] * 1000), lambda: self.weiter(None))
        else:  # ("bis", Funktion, Frist)
            self.bis(rest[0], time.monotonic() + rest[1])

    def bis(self, fn, ende):
        ok = fn()
        if ok or time.monotonic() > ende:
            return self.weiter(bool(ok))
        QTimer.singleShot(50, lambda: self.bis(fn, ende))

    # ---- Bausteine
    def tippen(self, text):
        self.f.ansicht.setFocus()
        QTest.keyClicks(self.f.ansicht.focusProxy() or self.f.ansicht, text)
        yield "warte", 0.3

    def geladen(self, datei="01-zutaten.md"):
        for _ in range(300):
            if (yield "js", f"typeof S !== 'undefined' && S.akt === '{datei}' && !!S.daten"):
                return
            yield "warte", 0.1
        melde("nicht geladen")

    def im_editor(self, text):
        """In den Editor tippen. Ergebnis: Hat das Textfeld die Zeichen angenommen?"""
        yield "js", "(document.querySelector('#editor').focus(), document.querySelector('#editor').setSelectionRange(0, 0), 1)"
        yield from self.tippen(text)
        return (yield "js", f"document.querySelector('#editor').value.includes('{text}')")

    def frage(self, frist=12):
        da = yield "bis", box, frist
        melde("frage", da)
        return da

    # ---- Fälle
    def beim_laden(self):
        while not (yield "js", "!!document.querySelector('#editor')"):
            yield "warte", 0.05
        melde("angenommen", (yield from self.im_editor("ZUFRUEH")))
        yield from self.geladen()
        melde("danach", (yield from self.im_editor("DANACH")))
        self.f.close()

    skript_laedt = kapitel_laedt = beim_laden

    def kapitelwechsel(self):
        yield from self.geladen()
        bremse["/api/kapitel/02"] = 1.5
        schreiben["sekunden"] = 1
        yield from self.im_editor("EINS")
        yield "js", "(kapitelOeffnen('02-teig.md'), 1)"
        for i in range(12):  # tippt während des ganzen Wechsels weiter
            t = f"W{i}X"
            nimmt = yield "js", "S.akt === '01-zutaten.md'"
            if nimmt and (yield from self.im_editor(t)):
                melde("angenommen", t)
        schreiben["sekunden"] = 0
        yield from self.geladen("02-teig.md")
        melde("danach", (yield from self.im_editor("DANACH")))
        self.f.close()

    def wechsel_scheitert(self):
        yield from self.geladen()
        schreiben["art"] = "kaputt"
        yield from self.im_editor("WICHTIG")
        yield "js", "($('#kapitelliste li[data-datei=\"02-teig.md\"]').click(), 1)"
        yield "warte", 3
        melde("kapitel", (yield "js", "[S.akt, $('#kapitelliste li.aktiv').dataset.datei]"))
        melde("text noch da", (yield "js", "document.querySelector('#editor').value.includes('WICHTIG')"))
        melde("weiter tippen", (yield from self.im_editor("NOCHWAS")))
        schreiben["art"] = "normal"
        yield "js", "($('#kapitelliste li[data-datei=\"02-teig.md\"]').click(), 1)"
        yield from self.geladen("02-teig.md")
        melde("danach", (yield from self.im_editor("DANACH")))
        self.f.close()

    def szenenwechsel(self):
        yield from self.geladen()
        schreiben["sekunden"] = 1
        yield "js", "($('.notiz', panel).focus(), 1)"
        yield from self.tippen("EINS")
        yield "js", "(szeneWaehlen('S02'), 1)"
        for i in range(12):
            yield from self.tippen(f"W{i}X")
            if (yield "js", f"S.daten.id === 'S01' && $('.notiz', panel).value.includes('W{i}X')"):
                melde("angenommen", f"W{i}X")
        schreiben["sekunden"] = 0
        yield "warte", 2
        self.f.close()

    def szene_scheitert(self, *wege):
        """Notiz lässt sich nicht speichern, dann wird auf verschiedenen Wegen gewechselt."""
        yield from self.geladen()
        schreiben["art"] = "kaputt"
        yield "js", "($('.notiz', panel).focus(), 1)"
        yield from self.tippen("WICHTIG")
        for weg in wege:
            yield "js", f"({weg}, 1)"
            yield "warte", 2
            melde("bleibt", (yield "js", "[S.daten.id, S.aktSzene, S.akt, $('.notiz', panel).value.includes('WICHTIG')]"))
        yield "js", "($('.notiz', panel).focus(), 1)"
        yield from self.tippen("NOCHWAS")
        schreiben["art"] = "normal"
        yield "js", f"({wege[0]}, 1)"
        yield "warte", 2
        melde("danach", (yield "js", "[S.daten.id, S.aktSzene, S.akt]"))
        self.f.close()

    def szene_klick(self):
        return self.szene_scheitert("$('#szenenliste li[data-sid=S02]').click()", "zeigeAnsicht('skript')",
                                    "(editor.focus(), editor.setSelectionRange(editor.value.indexOf('szene S02') + 20, "
                                    "editor.value.indexOf('szene S02') + 20), szeneAmCursor())")

    def szene_kapitel(self):
        return self.szene_scheitert("$('#kapitelliste li[data-datei=\"02-teig.md\"]').click()")

    def szene_zuordnen(self):
        (Path(projekt) / "material/roh").mkdir(parents=True, exist_ok=True)
        (Path(projekt) / "material/roh/neu.mp4").write_bytes(b"x")
        yield from self.geladen()
        schreiben["art"] = "kaputt"
        yield "js", "($('.notiz', panel).focus(), 1)"
        yield from self.tippen("WICHTIGNOCHWAS")
        yield "js", "(zeigeAnsicht('scan'), 1)"
        yield "warte", 2
        schreiben["nur"] = b"WICHTIG"  # das Speichern der Notiz scheitert weiter, das Zuordnen ginge
        melde("zuordnen", (yield "js", "(() => { const b = $('#ansicht-scan .zuordnen'); if (!b) return false; "
                                       "$('.sz-wahl', b.closest('.scan-eintrag')).value = 'S01'; b.click(); return true; })()"))
        yield "warte", 2
        melde("bleibt", (yield "js", "[S.daten && S.daten.id, S.aktSzene, S.akt, !!S.daten && S.daten.notiz.includes('WICHTIG')]"))
        schreiben["art"] = "normal"
        yield "js", "(zeigeAnsicht('skript'), 1)"
        yield "warte", 1
        yield "js", "(szeneWaehlen('S02'), 1)"
        yield "warte", 2
        melde("danach", (yield "js", "[S.daten.id, S.aktSzene, S.akt]"))
        self.f.close()

    def szene_beim_laden(self):
        yield from self.geladen()
        bremse["/api/szene/S02"] = 2
        yield "js", "(szeneWaehlen('S02'), 1)"
        yield "warte", 0.5
        schreiben["art"] = "kaputt"
        yield "js", "($('.notiz', panel).focus(), 1)"
        yield from self.tippen("WICHTIGNOCHWAS")
        yield "warte", 3
        melde("bleibt", (yield "js", "[S.daten.id, S.aktSzene, S.akt, $('.notiz', panel).value.includes('WICHTIG')]"))
        schreiben["art"] = "normal"
        bremse.clear()
        yield "js", "(szeneWaehlen('S02'), 1)"
        yield "warte", 2
        melde("danach", (yield "js", "[S.daten.id, S.aktSzene, S.akt]"))
        self.f.close()

    # ---- Dateien einfügen (1.4.0)
    def ablegen(self, pfade):
        """Wie aus dem Dateimanager ins Fenster gezogen."""
        from PySide6.QtCore import QMimeData, QPoint, QPointF
        from PySide6.QtGui import QDragEnterEvent, QDragMoveEvent, QDropEvent
        ziel = self.f.ansicht.focusProxy() or self.f.ansicht
        md = QMimeData()
        md.setUrls([QUrl.fromLocalFile(str(p)) for p in pfade])
        arten = Qt.DropAction.CopyAction | Qt.DropAction.MoveAction
        knopf, taste = Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier
        aktionen = []
        for ev in (QDragEnterEvent(QPoint(300, 300), arten, md, knopf, taste), QDragMoveEvent(QPoint(300, 300), arten, md, knopf, taste),
                   QDropEvent(QPointF(300, 300), arten, md, knopf, taste)):
            QApplication.sendEvent(ziel, ev)
            aktionen.append(ev.isAccepted() and ev.dropAction() == Qt.DropAction.CopyAction)
        melde("kopieren statt verschieben", all(aktionen))

    def einfuegen_bestaetigen(self, szene=None, ordner=None, abwarten=True):
        for _ in range(100):
            if (yield "js", "document.querySelector('#dialog').open && !!document.querySelector('#dialog select[name=szene]')"):
                break
            yield "warte", 0.05
        else:
            return melde("einfuegen-dialog", False)
        vorher = yield "js", "E.gesendet"
        setzen = "".join(f"document.querySelector('#dialog select[name={k}]').value = '{v}';" for k, v in (("szene", szene), ("ordner", ordner)) if v)
        yield "js", f"({setzen} document.querySelector('#dialog button[value=ok]').click(), 1)"
        for _ in range(100 if abwarten else 0):  # erst weiter, wenn der Server den Auftrag hat
            if (yield "js", f"E.gesendet > {vorher}"):
                break
            yield "warte", 0.05
        return True

    def aussen(self, name, stuecke=1):
        o = Path(projekt).parent / "aussen"
        o.mkdir(exist_ok=True)
        p = o / name
        with open(p, "wb") as f:
            for i in range(stuecke):
                f.write(bytes([65 + i % 26]) * einfuegen.STUECK)
        return p

    def bis_angehaengt(self, frist=40):
        for _ in range(int(frist / 0.1)):
            if not server.Handler.projekt.kopierer.lage() and (yield "js", "E.lage.length === 0 && !document.querySelector('#kopieren')"):
                return True
            yield "warte", 0.1
        melde("nicht angehaengt")

    def ziehen(self):
        yield from self.geladen()
        self.ablegen([self.aussen("drauf.mp4"), Path(projekt) / "material/roh/S01_teig_kneten.mp4"])
        yield from self.einfuegen_bestaetigen()
        yield from self.bis_angehaengt()
        melde("seite", (yield "js", "({gesendet: E.gesendet, lage: E.lage, toast: $('#toast').textContent, dialog: $('#dialog').open})"))
        melde("server", server.Handler.projekt.kopierer.lage())
        melde("clips", (yield "js", "S.daten.clips.map(c => c.pfad)"))
        self.f.close()

    def ueberholt(self):
        """Gleich nach dem Einfügen schließen, während die Lage-Abfrage danach noch unterwegs ist: Ihre alte Antwort
        kommt erst nach der Abfrage des Schließens an."""
        yield from self.geladen()
        self.ablegen([self.aussen("ueberholt.mp4")])
        yield from self.einfuegen_bestaetigen()
        self.f.close()
        da = yield "bis", lambda: box() is not None, 20
        melde("hängt mit Frage", bool(da))
        if da:
            klick("Trotzdem")

    def aussen_geaendert(self):
        """Ohne Live-Abgleich: Die Szene wurde draußen geändert. Der Clip darf trotzdem nicht verloren gehen."""
        yield from self.geladen()
        f = Path(projekt) / "szenen/S01.json"
        d = json.loads(f.read_text("utf-8"))
        d["notiz"] = "von draußen geändert"
        f.write_text(json.dumps(d, ensure_ascii=False, indent=2), "utf-8")
        yield "warte", 0.3
        self.ablegen([self.aussen("draussen.mp4")])
        yield from self.einfuegen_bestaetigen()
        yield from self.bis_angehaengt(25)
        self.f.close()

    def kopieren_frage(self, wie, antwort):
        yield from self.geladen()
        einfuegen.BREMSE = 0.25
        self.ablegen([self.aussen("lang.mp4", 14)])
        yield from self.einfuegen_bestaetigen()
        yield "bis", lambda: server.Handler.projekt.kopiert_gerade(), 10
        yield "warte", 0.5
        {"schliessen": self.f.close, "update": self.f.updates.jetzt_neu_starten,
         "wechsel": lambda: self.f.projekt_oeffnen(zweites)}[wie]()
        da = yield "bis", lambda: self.f.kopierfrage and self.f.kopierfrage.isVisible(), 5
        melde("frage", bool(da))
        if antwort == "abbrechen":
            klick("Kopieren abbrechen")
        elif antwort == "weiter":
            klick("Weiterarbeiten")
            yield "warte", 1
            melde("fenster", self.f.isVisible())
            melde("projekt", str(Handler.projekt.wurzel))
            melde("neustart", self.f.updates.neustart)
            yield from self.bis_angehaengt()
            self.f.close()
            return
        if wie == "wechsel":
            yield "bis", lambda: str(Handler.projekt.wurzel) == str(Path(zweites).resolve()), 30
            melde("projekt", str(Handler.projekt.wurzel))
            yield from self.geladen("01-zutaten.md")
            self.f.close()

    def sofort_schliessen(self):
        """Gleich nach „Einfügen“ schließen, bevor die Seite den Auftrag abgeschickt hat."""
        yield from self.geladen()
        einfuegen.BREMSE = 0.25
        self.ablegen([self.aussen("sofort.mp4", 14)])
        yield from self.einfuegen_bestaetigen(abwarten=False)
        self.f.close()
        da = yield "bis", lambda: self.f.kopierfrage and self.f.kopierfrage.isVisible(), 8
        melde("frage", bool(da))

    def klick_vor_dialogende(self):
        """„Einfügen“ geklickt, und das Schließen kommt noch vor dem close-Ereignis des Dialogs (schneller Rechner).
        Im selben JavaScript-Lauf: Klick, nur Mikroaufgaben abwarten (das close-Ereignis kann so nicht dazwischen),
        dann SP.abschliessen() wie beim Schließen. Danach muss der Server den Auftrag kennen."""
        yield from self.geladen()
        einfuegen.BREMSE = 0.25
        self.ablegen([self.aussen("knapp.mp4", 14)])
        for _ in range(100):
            if (yield "js", "document.querySelector('#dialog').open && !!document.querySelector('#dialog select[name=szene]')"):
                break
            yield "warte", 0.05
        yield "js", ("(window.__fertig = false, (async () => { const alt = E.senden;"
                     " document.querySelector('#dialog button[value=ok]').click();"
                     " for (let i = 0; i < 50; i++) await null; window.__unterwegs = E.senden !== alt;"
                     " await SP.abschliessen(); window.__fertig = true; })(), 1)")
        for _ in range(200):
            if (yield "js", "window.__fertig === true"):
                break
            yield "warte", 0.05
        melde("auftrag bekannt", bool(server.Handler.projekt.kopiert_gerade()))
        melde("sofort unterwegs", (yield "js", "window.__unterwegs === true"))
        yield "js", "(document.body.inert = false, 1)"
        yield from self.bis_angehaengt(25)
        self.f.close()

    def kopieren_schliessen_warten(self):
        return self.kopieren_frage("schliessen", "warten")

    def kopieren_schliessen_abbrechen(self):
        return self.kopieren_frage("schliessen", "abbrechen")

    def kopieren_schliessen_weiter(self):
        return self.kopieren_frage("schliessen", "weiter")

    def kopieren_update_weiter(self):
        return self.kopieren_frage("update", "weiter")

    def kopieren_update_warten(self):
        return self.kopieren_frage("update", "warten")

    def kopieren_wechsel_warten(self):
        return self.kopieren_frage("wechsel", "warten")

    def kopieren_wechsel_abbrechen(self):
        return self.kopieren_frage("wechsel", "abbrechen")

    def kopieren_unterwegs_wechseln(self):
        """Während des Kopierens Szene und Kapitel wechseln und neu laden: Der Clip landet trotzdem in S01."""
        yield from self.geladen()
        einfuegen.BREMSE = 0.25
        self.ablegen([self.aussen("unterwegs.mp4", 40)])
        yield from self.einfuegen_bestaetigen()
        yield "bis", lambda: server.Handler.projekt.kopiert_gerade(), 10
        yield "js", "(szeneWaehlen('S02'), 1)"
        yield "warte", 0.5
        yield "js", "($('#kapitelliste li[data-datei=\"02-teig.md\"]').click(), 1)"
        yield "warte", 1
        self.f.neu_laden()
        yield "warte", 1.5
        yield from self.geladen("02-teig.md")  # die Seite merkt sich das Kapitel
        melde("laeuft noch", server.Handler.projekt.kopiert_gerade())
        yield from self.bis_angehaengt()
        self.f.close()

    def kopieren_eintragen_scheitert(self):
        """Die Szene lässt sich nach dem Kopieren erst nicht speichern. Eingetragen wird, sobald es wieder geht."""
        yield from self.geladen()
        schreiben.update(art="kaputt", nur=b"material/roh/hakt.mp4")
        self.ablegen([self.aussen("hakt.mp4")])
        yield from self.einfuegen_bestaetigen()
        yield "bis", lambda: (Path(projekt) / "material/roh/hakt.mp4").exists(), 10
        yield "warte", 2
        auf_platte = "hakt.mp4" in (Path(projekt) / "szenen/S01.json").read_text("utf-8")
        melde("noch nicht eingetragen", not auf_platte and (yield "js", "E.lage.length === 1"))
        schreiben["art"] = "normal"
        yield from self.bis_angehaengt(20)
        melde("clips", (yield "js", "S.daten.clips.map(c => c.pfad)"))
        self.f.close()

    def vor_dem_laden(self):
        while not (yield "js", "!!document.querySelector('#editor')"):
            yield "warte", 0.05
        self.f.close()
        yield from self.frage(8)

    def langsam(self):
        yield from self.geladen()
        yield from self.im_editor("WICHTIG")
        schreiben["sekunden"] = 8
        self.f.close()
        yield from self.frage(20)

    def haengt(self):
        yield from self.geladen()
        yield from self.im_editor("WICHTIG")
        schreiben["art"] = "haengt"
        self.f.close()
        if (yield from self.frage()):
            klick("Trotzdem")

    def weiter_warten(self):
        yield from self.geladen()
        yield from self.im_editor("WICHTIG")
        schreiben["sekunden"] = 5
        self.f.close()
        yield from self.frage()
        klick("Weiter warten")
        yield "bis", lambda: False, 30

    def eingefroren(self):
        yield from self.geladen()
        yield from self.im_editor("WICHTIG")
        schreiben["art"] = "kaputt"
        yield "warte", 6  # so lange dauert es höchstens bis zum nächsten Entwurf
        self.f.js("for (;;) {}")
        yield "warte", 0.5
        self.f.close()
        if (yield from self.frage()):
            klick("Trotzdem")

    def abgestuerzt(self):
        yield from self.geladen()
        yield from self.im_editor("WICHTIG")
        schreiben["art"] = "kaputt"
        yield "warte", 6
        os.kill(self.f.seite.renderProcessPid(), signal.SIGKILL)
        yield "warte", 1
        self.f.close()
        if (yield from self.frage()):
            klick("Trotzdem")

    def ausloesen(self, wie):
        {"schliessen": self.f.close, "neuladen": self.f.neu_laden, "wechsel": lambda: self.f.projekt_oeffnen(zweites)}[wie]()

    def abbrechen(self, wie):
        yield from self.geladen()
        yield from self.im_editor("WICHTIG")
        schreiben["art"] = "kaputt"
        self.ausloesen(wie)
        if (yield from self.frage(8)):
            klick("Abbrechen")
        yield "warte", 1
        melde("fenster", self.f.isVisible())
        melde("text noch da", (yield "js", "document.querySelector('#editor').value.includes('WICHTIG')"))
        melde("projekt", str(Handler.projekt.wurzel))
        melde("weiter tippen", (yield from self.im_editor("NOCHWAS")))
        schreiben["art"] = "normal"
        self.f.close()

    def schliessen_abbrechen(self):
        return self.abbrechen("schliessen")

    def neuladen_abbrechen(self):
        return self.abbrechen("neuladen")

    def wechsel_abbrechen(self):
        return self.abbrechen("wechsel")

    def trotzdem(self, wie, eingefroren):
        yield from self.geladen()
        yield from self.im_editor("WICHTIG")
        schreiben["art"] = "kaputt"
        if eingefroren:
            yield "warte", 6
            self.f.js("for (;;) {}")
        self.ausloesen(wie)
        if (yield from self.frage(8)):
            klick("Trotzdem")
        yield "warte", 4
        schreiben["art"] = "normal"
        yield from self.geladen()
        melde("projekt", str(Handler.projekt.wurzel))
        melde("danach", (yield from self.im_editor("DANACH")))
        self.f.close()

    def neuladen_trotzdem(self):
        return self.trotzdem("neuladen", False)

    def wechsel_trotzdem(self):
        return self.trotzdem("wechsel", False)

    def neuladen_eingefroren(self):
        return self.trotzdem("neuladen", True)

    def wechsel_eingefroren(self):
        return self.trotzdem("wechsel", True)

    def szene_ohne_live(self):
        yield from self.geladen()
        schreiben["art"] = "kaputt"
        yield "js", "($('.notiz', panel).focus(), 1)"
        yield from self.tippen("WICHTIG")
        yield "warte", 2
        self.f.close()
        if (yield from self.frage(8)):
            klick("Abbrechen")
        schreiben["art"] = "normal"
        yield "warte", 0.5
        self.f.close()


if fall == "skript_laedt":
    bremse["/static/app.js"] = 2
elif fall == "kapitel_laedt":
    bremse["/api/kapitel/"] = 2
elif fall == "vor_dem_laden":
    bremse["/static/app.js"] = 4
zeigen = app.Hauptfenster.show


def show(f):
    zeigen(f)
    f.ablauf = Ablauf(f)


app.Hauptfenster.show = show
app.main()
