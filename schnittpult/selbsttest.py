"""Selbsttest der Desktop-App im echten Fenster.

Start:  SCHNITTPULT_SELBSTTEST=/ausgabe/ordner schnittpult /pfad/zum/projekt
Tastatur-Eingaben gehen als echte Qt-Tastenereignisse ans Fenster; Menüpunkte werden über ihre QAction
ausgelöst. Exporte landen ohne Dialog im Ausgabeordner. Am Ende: ergebnis.json + Bildschirmfotos.
"""
import json
import os
import sys
import time
from pathlib import Path

from PySide6.QtCore import QPoint, QTimer, Qt
from PySide6.QtGui import QAction
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

import plattform
import schnitt
import server


def starten(f, aus: Path):
    aus.mkdir(parents=True, exist_ok=True)
    f.testziel = aus
    ergebnis = {"version": QApplication.applicationVersion(), "system": sys.platform, "ffmpeg": plattform.programm_finden("ffmpeg"), "schritte": [], "start": time.strftime("%H:%M:%S")}

    def notiere(name, ok, info=""):
        ergebnis["schritte"].append({"schritt": name, "ok": bool(ok), "info": info})
        print(f"[selbsttest] {'OK ' if ok else 'FEHLER'} {name} {info}", flush=True)

    def js_bis(code, fertig):
        """Fragt ab, bis das Ergebnis passt, höchstens 60 s: Auf langsamen Rechnern sagt ein fester Zeitpunkt nichts aus."""
        for _ in range(600):
            r = yield ("js", code)
            if fertig(r):
                break
            yield ("warte", 100)
        return r

    def ablauf():
        # 1) Laden
        for _ in range(100):
            bereit = yield ("js", "!!(window.SP && document.querySelector('#szenenpanel .id'))")
            if bereit:
                break
            yield ("warte", 100)
        notiere("Fenster lädt Projekt", bereit, f.windowTitle())
        f.activateWindow()
        f.raise_()
        yield ("warte", 600)
        yield ("bild", "1-start.png")

        # 2) Menü und Tastenkürzel
        f.findChild(QAction, "ansicht-uebersicht").trigger()
        yield ("warte", 900)
        r = yield ("js", "!document.querySelector('#ansicht-uebersicht').hidden && document.querySelectorAll('#ansicht-uebersicht .karte').length")
        notiere("Menü Ansicht → Übersicht", r, f"{r} Karten")
        yield ("bild", "2-uebersicht.png")
        QTest.keyClick(f, Qt.Key.Key_1, Qt.KeyboardModifier.ControlModifier)
        yield ("warte", 700)
        r = yield ("js", "!document.querySelector('#ansicht-skript').hidden")
        notiere("Strg+1 → Skript", r)

        # 3) Tippen + Strg+S
        yield ("js", "(()=>{const e=document.querySelector('#editor');const s='Mehr braucht es nicht.';const p=e.value.indexOf(s)+s.length;"
                     "e.focus();e.setSelectionRange(p,p);return p})()")
        f.ansicht.setFocus()
        yield ("warte", 300)
        ziel = f.ansicht.focusProxy() or f.ansicht
        QTest.keyClicks(ziel, " Selbsttest")
        yield ("warte", 200)
        QTest.keyClick(f, Qt.Key.Key_S, Qt.KeyboardModifier.ControlModifier)
        yield ("warte", 1200)
        datei = f.wurzel / "skript" / "01-zutaten.md"
        notiere("Tippen im Editor + Strg+S speichert auf Platte", "Mehr braucht es nicht. Selbsttest" in datei.read_text("utf-8"))
        for _ in range(len(" Selbsttest")):
            QTest.keyClick(ziel, Qt.Key.Key_Backspace)
        QTest.keyClick(f, Qt.Key.Key_S, Qt.KeyboardModifier.ControlModifier)
        yield ("warte", 1200)
        notiere("Rückgängig gemacht und gespeichert", "Selbsttest" not in datei.read_text("utf-8"))
        notiere("Skript mit LF gespeichert", b"\r" not in datei.read_bytes())

        # 4) Scroll-Sync
        r = yield ("js", "(()=>{const e=document.querySelector('#editor');e.blur();const d=document.querySelector('#hintergrund .sz[data-sid=S02]');"
                         "e.scrollTop=d.offsetTop-40;e.dispatchEvent(new Event('scroll'));return true})()")
        r = yield from js_bis("document.querySelector('#szenenpanel .id').textContent", lambda r: r == "S02")
        notiere("Scroll-Sync Editor → Szenenpanel", r == "S02", r)
        yield ("js", "document.querySelector('#editor').scrollTop=0;document.querySelector('#editor').dispatchEvent(new Event('scroll'))")
        yield from js_bis("document.querySelector('#szenenpanel .id').textContent", lambda r: r == "S01")

        # 5) Video abspielen und spulen
        yield ("js", "[...document.querySelectorAll('.clip')].find(k=>k.textContent.includes('S01_zutaten_v2')).querySelector('.bild').click()")
        yield ("warte", 1500)
        for _ in range(300):  # ohne H.264 in der Engine wird erst ein Proxy erzeugt
            r = yield ("js", "document.querySelector('.player video').readyState")
            if r and r >= 2:
                break
            yield ("warte", 200)
        r = yield ("js", "JSON.stringify({h264:KANN_H264, quelle:document.querySelector('.player video').currentSrc.replace(/^.*:\\d+/,'').split('?')[0]})")
        ergebnis["wiedergabe"] = json.loads(r) if r else None
        yield ("js", "(()=>{const v=document.querySelector('.player video');v.currentTime=4;v.play();return 1})()")
        r = yield from js_bis("(()=>{const v=document.querySelector('.player video');return JSON.stringify({t:v.currentTime,paused:v.paused,rs:v.readyState,w:v.videoWidth})})()",
                              lambda r: r and json.loads(r)["t"] > 4.5)
        r = json.loads(r) if r else None
        notiere("Video spielt und spult " + json.dumps(ergebnis["wiedergabe"]), r and r["t"] > 4.5 and not r["paused"] and r["w"] > 0, json.dumps(r))
        yield ("bild", "3-video.png")
        yield ("js", "document.querySelector('.player video').pause()")
        r = yield ("js", "(()=>{const b=[...document.querySelectorAll('.tc-link')].find(x=>x.dataset.t==='6.5');b.click();return 1})()")
        yield ("warte", 600)
        r = yield ("js", "document.querySelector('.player video').currentTime")
        notiere("Klick auf Kommentar-Timecode springt", r and abs(r - 6.5) < 0.2, str(r))

        # 6) Roh/Bearbeitet umschalten
        yield ("js", "[...document.querySelectorAll('.clip')].find(k=>k.textContent.includes('S01_zutaten_v1')).querySelector('button[data-art=roh]').click()")
        yield ("warte", 1300)
        d = json.loads((f.wurzel / "szenen" / "S01.json").read_text("utf-8"))
        v1 = next(c for c in d["clips"] if c["pfad"].endswith("v1.mp4"))
        notiere("Clip als Rohmaterial eingeordnet", v1["art"] == "roh")
        yield ("js", "[...document.querySelectorAll('.clip')].find(k=>k.textContent.includes('S01_zutaten_v1')).querySelector('button[data-art=bearbeitet]').click()")
        yield ("warte", 1300)

        # 7) Exporte über das Export-Menü
        for name in ("rechteliste", "quellraster", "markdown"):
            f.findChild(QAction, name).trigger()
            yield ("warte", 1200)
        f.findChild(QAction, "pdf").trigger()
        yield ("warte", 3500)
        QTest.keyClick(f, Qt.Key.Key_E, Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier)
        r = yield from js_bis("document.querySelector('#dialog').open && document.querySelectorAll('.schnitt-vorschau tbody tr').length", bool)
        notiere("Strg+Umschalt+E öffnet Schnitt-Export-Dialog", r, f"{r} Zeilen")
        yield ("bild", "4-schnittexport.png")
        yield ("js", "document.querySelector('#dialog').close('abbrechen')")
        for fmt in ("edl", "kdenlive", "fcpxml"):
            yield ("js", f"herunterladen('/export/schnitt?format={fmt}&umfang=film&quelle=fallback&fps=25')")
            yield ("warte", 1200)
        dateien = sorted(p.name for p in aus.iterdir() if p.suffix not in (".png", ".json"))
        notiere("Exportdateien geschrieben", len(dateien) >= 7, ", ".join(dateien))
        z = schnitt.zeitleiste(server.Handler.projekt, "film", "fallback", 25)
        for p in aus.iterdir():
            text = p.read_text("utf-8", errors="replace") if p.suffix not in (".pdf", ".png") else ""
            if p.suffix == ".edl":
                notiere("EDL formal gültig", not schnitt.edl_pruefen(text, 25), str(schnitt.edl_pruefen(text, 25)))
            elif p.suffix == ".fcpxml":
                notiere("FCPXML formal gültig", not schnitt.fcpxml_pruefen(text), str(schnitt.fcpxml_pruefen(text)))
            elif p.suffix == ".kdenlive":
                notiere("Kdenlive formal gültig", not schnitt.kdenlive_pruefen(text, z), str(schnitt.kdenlive_pruefen(text, z)))
            elif p.suffix == ".pdf":
                notiere("PDF erzeugt", p.read_bytes()[:5] == b"%PDF-" and p.stat().st_size > 5000, f"{p.stat().st_size} Bytes")
            elif p.name == "rechteliste.csv":
                notiere("Rechteliste-CSV", "Fremdmaterial" in text and "S01" in text)

        # 8) Datei von außerhalb ins Fenster ziehen: wird in den Projektordner kopiert und an S01 gehängt
        from PySide6.QtCore import QMimeData, QPointF, QUrl
        from PySide6.QtGui import QDragEnterEvent, QDragMoveEvent, QDropEvent
        aussen = aus / "Eingefügt Ä.mp4"
        aussen.write_bytes(b"Selbsttest " * 100_000)
        md = QMimeData()
        md.setUrls([QUrl.fromLocalFile(str(aussen))])
        arten, knopf, taste = Qt.DropAction.CopyAction | Qt.DropAction.MoveAction, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier
        kopie = True
        for ev in (QDragEnterEvent(QPoint(300, 300), arten, md, knopf, taste), QDragMoveEvent(QPoint(300, 300), arten, md, knopf, taste),
                   QDropEvent(QPointF(300, 300), arten, md, knopf, taste)):
            QApplication.sendEvent(f.ansicht.focusProxy() or f.ansicht, ev)
            kopie = kopie and ev.isAccepted() and ev.dropAction() == Qt.DropAction.CopyAction
        notiere("Einfügen: Ziehen als Kopie angenommen", kopie)
        r = yield from js_bis("document.querySelector('#dialog').open && !!document.querySelector('#dialog select[name=ordner]')", bool)
        notiere("Einfügen: Dialog erscheint", r, "" if r else (yield ("js", "JSON.stringify({dialog: document.querySelector('#dialog').open, "
                                                                     "titel: (document.querySelector('#dialog h2') || {}).textContent, toast: document.querySelector('#toast').textContent})")))
        yield ("js", "document.querySelector('#dialog button[value=ok]').click()")
        rel = "material/roh/Eingefügt Ä.mp4"
        ziel = f.wurzel / rel

        def eingetragen():
            try:
                return any(c["pfad"] == rel for c in json.loads((f.wurzel / "szenen" / "S01.json").read_text("utf-8"))["clips"])
            except (OSError, ValueError):
                return False
        # auf den Zustand warten: Server fertig und bestätigt, Seite ohne offene Aufträge (höchstens 60 s)
        for _ in range(600):
            seite = yield ("js", "JSON.stringify({lage: E.lage, gesendet: E.gesendet, kasten: !!document.querySelector('#kopieren'), "
                                 "toast: document.querySelector('#toast').textContent})")
            server_lage = server.Handler.projekt.kopierer.lage()
            if not server_lage and seite and json.loads(seite)["gesendet"] and not json.loads(seite)["lage"]:
                break
            yield ("warte", 100)
        notiere("Einfügen: Datei kopiert, Original bleibt", ziel.is_file() and ziel.read_bytes() == aussen.read_bytes() and aussen.is_file())
        notiere("Einfügen: an S01 gehängt", eingetragen(), rel if eingetragen() else f"Seite {seite} · Server {server_lage}")

        # 9) Rechtsklick, Szene löschen und zurückholen, Notiz an einer Textstelle
        skript, szene2 = f.wurzel / "skript" / "01-zutaten.md", f.wurzel / "szenen" / "S02.json"

        def platte_bis(fertig):
            for _ in range(600):
                try:
                    if fertig():
                        return True
                except (OSError, ValueError):
                    pass
                yield ("warte", 100)
            return False
        menue = "[...document.querySelectorAll('.rkmenue:last-of-type button .text')].map((x)=>x.firstChild.textContent).join('|')"

        def punkt(text):
            return f"(()=>{{const b=[...document.querySelectorAll('.rkmenue button')].find((x)=>x.querySelector('.text').firstChild.textContent==='{text}');if(!b)return false;b.click();return true}})()"
        yield ("js", "kapitelSpeichern().then(()=>szeneSpeichern())")
        yield ("warte", 1500)
        text_vorher, daten_vorher = skript.read_bytes(), json.loads(szene2.read_text("utf-8"))
        r = yield ("js", "(()=>{const r=document.querySelector('#szenenliste li[data-sid=S02]').getBoundingClientRect();return JSON.stringify([r.left+40,r.top+r.height/2])})()")
        x, y = (v * f.seite.zoomFactor() for v in json.loads(r))
        QTest.mouseClick(f.ansicht.focusProxy() or f.ansicht, Qt.MouseButton.RightButton, Qt.KeyboardModifier.NoModifier, QPoint(int(x), int(y)))
        r = yield from js_bis(menue, bool)
        notiere("Rechtsklick auf eine Szene öffnet das Menü", r and r.startswith("Umbenennen …|Status|") and r.endswith("Löschen"), r)
        yield ("bild", "5-rechtsklick.png")
        yield ("js", punkt("Löschen"))
        r = yield from platte_bis(lambda: b"szene S02" not in skript.read_bytes() and not szene2.exists())
        lage = "" if r else (yield ("js", "JSON.stringify({toast: document.querySelector('#toast').textContent, leisten: document.querySelector('#leisten').textContent, "
                                          "arbeitet: PK.arbeitet, kapitelOffen: kapitelOffen(), szeneOffen, menue: MENUE.offen.length, dialog: document.querySelector('#dialog').open})"))
        notiere("Szene gelöscht, liegt im Papierkorb", r and any((f.wurzel / "papierkorb").glob("*/eintrag.json")), lage)
        r = yield from js_bis("!PK.arbeitet && !!document.querySelector('#toast button') && document.querySelector('#toast').textContent", bool)
        yield ("bild", "6-geloescht.png")
        yield ("js", "document.querySelector('#toast button').click()")
        r2 = yield from platte_bis(lambda: skript.read_bytes() == text_vorher and json.loads(szene2.read_text("utf-8")) == daten_vorher)
        notiere("Rückgängig bringt Text und Daten zurück", r2, r)
        yield from js_bis("!PK.arbeitet", bool)

        yield ("js", "(()=>{const e=document.querySelector('#editor');const p=e.value.indexOf('Wer wiegt');e.focus();e.setSelectionRange(p,p+9);szeneAmCursor();menueZeigen(textMenue(),300,300);return 1})()")
        r = yield ("js", menue)
        notiere("Textmenü mit Auswahl", r and r.startswith("Fett|Kursiv|Unterstreichen|Markieren (gelb)|Notiz dazu …|"), r)
        yield ("js", punkt("Notiz dazu …"))
        yield from js_bis("!!document.activeElement.dataset.notizText", bool)
        f.ansicht.setFocus()
        QTest.keyClicks(f.ansicht.focusProxy() or f.ansicht, "Stimmt das?")
        yield ("warte", 300)
        yield ("js", "szeneSpeichern()")
        r = yield from platte_bis(lambda: [(n["text"], n["stelle"]["zitat"]) for n in json.loads(szene2.read_text("utf-8")).get("notizen", [])] == [("Stimmt das?", "Wer wiegt")])
        notiere("Notiz an der Textstelle gespeichert", r)
        r = yield from js_bis("[...document.querySelectorAll('#hintergrund .n-st')].map((x)=>x.textContent).join('')", bool)
        notiere("Textstelle ist unterstrichen", r == "Wer wiegt", r)
        # Fett darf die Zeilen nicht anders umbrechen als das Textfeld davor; sonst nimmt die Oberfläche nur Farbe
        r = yield ("js", "(()=>{const e=document.querySelector('#editor');const p=e.value.indexOf('Hefe ern');e.focus();e.setSelectionRange(p,p+60);formatieren('b');const h=document.querySelector('#hintergrund');"
                         "const a=JSON.stringify({fett:!!h.querySelector('.f-b'),abstand:Math.abs(e.scrollHeight-h.scrollHeight),nurFarbe:document.body.classList.contains('format-nur-farbe'),schrift:getComputedStyle(e).fontFamily.slice(0,60)});return a})()")
        d = json.loads(r or "{}")
        notiere("Fettschrift im Editor deckungsgleich", d.get("fett") and d.get("abstand", 99) <= 2, r)
        yield ("bild", "7-notiz-fett.png")
        yield ("js", "(()=>{formatieren('b');return kapitelSpeichern().then(()=>1)})()")
        r = yield from platte_bis(lambda: skript.read_bytes() == text_vorher)
        notiere("Format wieder aus: Skript wie vorher", r)

        # 10) Ungespeicherten Text tippen und sofort beenden: Strg+Q (⌘Q auf dem Mac) oder das Fenster schließen
        #    (SCHNITTPULT_SELBSTTEST_ENDE=fenster, wie das rote Knöpfchen). Ob der Text ankam, prüft werkzeuge/selbsttest.py.
        yield ("js", "(()=>{const e=document.querySelector('#editor');e.focus();e.setSelectionRange(e.value.length,e.value.length);return 1})()")
        f.ansicht.setFocus()
        yield ("warte", 300)
        ergebnis.update(ende_text="Ende-Test ungespeichert", ende_datei="skript/01-zutaten.md",
                        ende_wie=os.environ.get("SCHNITTPULT_SELBSTTEST_ENDE") or "kuerzel")
        ergebnis["ende"] = time.strftime("%H:%M:%S")
        f.selbsttest_ok = ergebnis["alle_ok"] = all(s["ok"] for s in ergebnis["schritte"])
        (aus / "ergebnis.json").write_text(json.dumps(ergebnis, ensure_ascii=False, indent=2), "utf-8")
        QTest.keyClicks(f.ansicht.focusProxy() or f.ansicht, " " + ergebnis["ende_text"])
        if ergebnis["ende_wie"] == "fenster":
            f.close()
        else:
            QTest.keyClick(f, Qt.Key.Key_Q, Qt.KeyboardModifier.ControlModifier)  # Qt meint damit auf dem Mac ⌘
        yield ("warte", 8000)
        if f.isVisible():  # das Kürzel hat nichts ausgelöst
            ergebnis["ende_offen"] = True
            f.selbsttest_ok = ergebnis["alle_ok"] = False
            (aus / "ergebnis.json").write_text(json.dumps(ergebnis, ensure_ascii=False, indent=2), "utf-8")
            f.findChild(QAction, "Beenden").trigger()

    gen = ablauf()

    def weiter(wert=None):
        try:
            befehl = gen.send(wert)
        except StopIteration:
            return
        except Exception as e:  # Testfehler sichtbar machen statt hängen
            notiere("Ausnahme im Selbsttest", False, repr(e))
            (aus / "ergebnis.json").write_text(json.dumps(ergebnis, ensure_ascii=False, indent=2), "utf-8")
            QApplication.quit()
            return
        art, arg = befehl
        if art == "warte":
            QTimer.singleShot(arg, weiter)
        elif art == "js":
            f.seite.runJavaScript(arg, 0, lambda r: QTimer.singleShot(0, lambda: weiter(r)))
        elif art == "bild":
            f.grab().save(str(aus / arg))
            QTimer.singleShot(0, weiter)

    QTimer.singleShot(1500, weiter)
    QTimer.singleShot(360000, lambda: (print("[selbsttest] Zeitlimit", file=sys.stderr), QApplication.quit()))
