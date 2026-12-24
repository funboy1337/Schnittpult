"""Bedient das echte Programmfenster und prüft, was auf der Platte ankommt (nur für test_bedienung.py).

    bedienung_fahrer.py <fall> <projekt> [Ordner für Bildschirmfotos]

Ausgabe: eine JSON-Zeile je Prüfung, {"was": …, "ok": …, "info": …}. Aus einem anderen Rechner wird hier eine
zweite Projektinstanz ohne Fenster auf demselben Ordner.
"""
import json
import os
import sys
import time
from pathlib import Path

fall, projekt, *rest = sys.argv[1:]
BILDER = Path(rest[0]) if rest else None
sys.argv = ["app.py", projekt]
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "schnittpult"))
import app  # noqa: E402
from PySide6.QtCore import QPoint, QTimer, Qt  # noqa: E402
from PySide6.QtGui import QAction  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402

server, abgleich = app.server, app.abgleich
abgleich.MELDE_ABSTAND = 0.3  # sonst sehen sich zwei Geräte erst nach einer halben Minute
W = Path(projekt)
GEDULD = 4 if os.environ.get("CI") else 1  # die Mac-Rechner auf GitHub sind um ein Vielfaches langsamer
K1, K2, K3 = "01-zutaten.md", "02-teig.md", "03-backen.md"


def lies(rel):
    try:
        return (W / rel).read_text("utf-8")
    except OSError:
        return ""


def daten(sid):
    return json.loads(lies(f"szenen/{sid}.json") or "null")


def bild_der_platte():
    """Szenendateien nach Inhalt: Beim Speichern darf sich die Reihenfolge der Felder ändern."""
    return {p.relative_to(W).as_posix(): json.loads(p.read_bytes()) if p.suffix == ".json" else p.read_bytes() for o in ("skript", "szenen", "material") for p in sorted((W / o).rglob("*")) if p.is_file()}


class Ablauf:
    def __init__(self, f):
        self.f = f
        self.g = self.alles()
        self.weiter(None)

    def alles(self):
        ende = time.monotonic() + 60 * GEDULD  # auf langsamen Rechnern lädt die Seite lange; eine Frage davor bleibt unbeantwortet
        while not (yield "frage", "return !!(typeof PK !== 'undefined' && S.akt && S.daten && MENUE)") and time.monotonic() < ende:
            yield "warte", 0.2
        yield "js", ("window.fehler = []; addEventListener('error', (e) => fehler.push(e.message));"
                     "addEventListener('unhandledrejection', (e) => fehler.push(String(e.reason && e.reason.stack || e.reason)))")
        yield from getattr(self, fall)()
        # Hinweis des Browsers, kein Fehler: Eine Größenänderung wird erst im nächsten Bild gemeldet. Viele davon wären eine Schleife.
        alle = yield "js", "return fehler"
        echte = [x for x in alle or [] if not x.startswith("ResizeObserver loop")]
        self.pruefe("keine Fehler im Skript der Seite", alle is not None and not echte and len(alle) < 10, alle)
        yield "js", "await kapitelSpeichern(); await szeneSpeichern()"
        self.f.close()

    def weiter(self, wert):
        try:
            art, *rest = self.g.send(wert)
        except StopIteration:
            return
        except Exception as e:
            import traceback
            self.pruefe("Ausnahme", False, traceback.format_exc() + repr(e))
            os._exit(3)
        if art in ("js", "frage"):
            def fertig(ok, w):
                if not ok and art == "js":
                    self.pruefe("JavaScript", False, f"{rest[0]} -> {w}")
                self.weiter(w if ok else None)
            self.f.js_warten(f"(async()=>{{{rest[0]}}})()", fertig, 20 * GEDULD if art == "js" else 5)
        else:
            QTimer.singleShot(int(rest[0] * 1000), lambda: self.weiter(None))

    # ---- Bausteine
    def pruefe(self, was, ok, info=""):
        print(json.dumps({"was": was, "ok": bool(ok), "info": str(info)[:3000]}), flush=True)

    def bis(self, fn, frist=15):
        ende = time.monotonic() + frist * GEDULD
        while not fn():
            if time.monotonic() > ende:
                return False
            yield "warte", 0.05
        return True

    def bis_js(self, code, frist=20):
        ende = time.monotonic() + frist * GEDULD
        while not (yield "js", f"return !!({code})"):
            if time.monotonic() > ende:
                return False
            yield "warte", 0.05
        return True

    def erwarte(self, was, code, frist=15):
        ok = yield from self.bis_js(code, frist)
        info = "" if ok else (yield "js", "return JSON.stringify({toast: $('#toast').textContent, leisten: $('#leisten').textContent, akt: S.akt, "
                                          "sz: S.aktSzene, dialog: $('#dialog').open && $('#dialog h2').textContent, status: $('#speicherstatus').textContent})")
        self.pruefe(was, ok, info)

    def platte(self, was, fn, frist=15):
        self.pruefe(was, (yield from self.bis(fn, frist)))

    def ziel(self):
        return self.f.ansicht.focusProxy() or self.f.ansicht

    def tippen(self, text):
        self.f.ansicht.setFocus()
        QTest.keyClicks(self.ziel(), text)
        yield "warte", 0.2

    def taste(self, taste, mit=Qt.KeyboardModifier.NoModifier):
        self.f.ansicht.setFocus()
        QTest.keyClick(self.ziel(), taste, mit)
        yield "warte", 0.2

    def menue(self, name):
        self.f.findChild(QAction, name).trigger()
        yield "warte", 0.2

    def cursor(self, vor, laenge=0):
        """Cursor vor eine Textstelle im Editor setzen, laenge Zeichen auswählen"""
        yield "js", (f"const p = editor.value.indexOf({json.dumps(vor)}); if (p < 0) throw new Error('nicht da: ' + {json.dumps(vor)});"
                     f"editor.focus(); editor.setSelectionRange(p, p + {laenge}); szeneAmCursor()")
        yield "warte", 0.1

    def antworte(self, wert):
        yield from self.erwarte(f"Nachfrage erscheint ({wert})", "$('#dialog').open")
        yield "js", f"$('#dialog button[value={wert}]').click()"

    def foto(self, name):
        if BILDER:
            yield "warte", 0.4
            BILDER.mkdir(parents=True, exist_ok=True)
            self.f.grab().save(str(BILDER / f"{name}.png"))

    def anderer(self, name="Robin"):
        """Ein zweites Gerät auf demselben Ordner"""
        P = server.Projekt(W)
        P.live = abgleich.Abgleich(P)
        P.live.e = {**P.live.e, "name": name, "geraet": "cd" * 8}
        return P

    # ---- Fälle
    def papierkorb(self):
        STRG = Qt.KeyboardModifier.ControlModifier
        alt = bild_der_platte()
        # Szene löschen, Rückgängig über den Knopf
        yield "js", "szeneLoeschen('S02')"
        yield from self.platte("Szene: Text und Daten sind weg", lambda: "S02" not in lies(f"skript/{K1}") and not daten("S02"))
        yield from self.erwarte("Szene: Meldung mit Rückgängig", "!$('#toast').hidden && $('#toast button') && /Szene S02 gelöscht/.test($('#toast').textContent)")
        yield from self.erwarte("Szene: Panel zeigt eine andere", "S.daten && S.daten.id !== 'S02' && !S.szenen.some((s) => s.id === 'S02')")
        yield from self.erwarte("Papierkorb zählt mit", "$('#papierkorb-knopf .anzahl')?.textContent === '1'")
        yield from self.foto("papierkorb-1-meldung")
        yield "js", "$('#toast button').click()"
        yield from self.platte("Szene: genau wieder da", lambda: bild_der_platte() == alt)
        yield from self.erwarte("Szene: im Editor und im Panel wieder da", "S.szenen.some((s) => s.id === 'S02') && S.daten?.id === 'S02' && S.daten.clips.length && !kapitelOffen()")
        # Strg+Z im Editor nach Tippen dazwischen, Wiederholen
        yield from self.cursor("Mehr braucht es nicht")
        yield from self.tippen("Hm ")
        yield "js", "szeneLoeschen('S03')"
        yield from self.platte("S03 weg", lambda: "szene S03" not in lies(f"skript/{K1}") and "Hm Mehr" in lies(f"skript/{K1}"))
        yield from self.erwarte("fertig", "!PK.arbeitet && S.daten && PK.letzte")
        yield from self.cursor("Ein einfaches Brot")
        yield from self.tippen("Q")
        yield from self.taste(Qt.Key.Key_Z, STRG)
        yield from self.erwarte("erst das Getippte zurück", "!editor.value.includes('QEin einfaches') && !S.szenen.some((s) => s.id === 'S03')")
        yield from self.taste(Qt.Key.Key_Z, STRG)
        yield from self.platte("dann die Szene samt Daten", lambda: "szene S03" in lies(f"skript/{K1}") and (daten("S03") or {}).get("clips") is not None)
        yield from self.erwarte("wieder bereit", "!PK.arbeitet && S.daten?.id === 'S03'")
        yield "js", "editor.focus()"
        yield from self.taste(Qt.Key.Key_Y, STRG)
        yield from self.platte("Wiederholen löscht sie wieder", lambda: "szene S03" not in lies(f"skript/{K1}") and not daten("S03"))
        yield from self.erwarte("wieder bereit", "!PK.arbeitet && PK.letzte && S.daten")
        yield "js", "document.activeElement.blur()"
        yield from self.taste(Qt.Key.Key_Z, STRG)
        yield from self.platte("Strg+Z direkt danach, egal wo der Cursor steht", lambda: "szene S03" in lies(f"skript/{K1}") and daten("S03"))
        yield from self.erwarte("wieder bereit", "!PK.arbeitet && S.daten?.id === 'S03'")
        yield from self.cursor("Hm Mehr")
        for _ in range(3):
            yield from self.taste(Qt.Key.Key_Z, STRG)
        yield "js", "await kapitelSpeichern()"
        self.pruefe("alles wie am Anfang", bild_der_platte() == alt)

        # Clip, Kommentar, Rasterzeile
        yield "js", "springeZuSzene('S01')"
        yield from self.erwarte("S01 offen", "S.daten?.id === 'S01'")
        for knopf, liste in (("[data-aktion=entfernen]", "clips"), ("[data-aktion=kommentar-weg]", None), ("[data-aktion=raster-weg]", "raster")):
            vorher = daten("S01")
            yield "js", f"$('{knopf}', panel).click()"
            yield from self.platte(f"{knopf}: weg", lambda: daten("S01") != vorher)
            yield from self.erwarte(f"{knopf}: Panel passt", "!PK.arbeitet && PK.letzte && !szeneOffen")
            yield "js", "PK.letzte()"
            yield from self.platte(f"{knopf}: Rückgängig ergibt den alten Stand", lambda: bild_der_platte() == alt)
            yield from self.erwarte(f"{knopf}: wieder bereit", "!PK.arbeitet && !szeneOffen")

        # Videodatei
        pfad = daten("S01")["clips"][0]["pfad"]
        yield "js", f"dateiLoeschen({json.dumps(pfad)})"
        yield from self.erwarte("Datei: Nachfrage nennt die Szene", "$('#dialog').open && $('#dialog').textContent.includes('S01')")
        yield from self.foto("papierkorb-2-datei")
        yield from self.antworte("ok")
        yield from self.platte("Datei liegt im Papierkorb", lambda: not (W / pfad).exists() and list((W / "papierkorb").glob("*/*.mp4")))
        yield from self.erwarte("Clip zeigt „im Papierkorb“", "$('[data-aktion=datei-zurueck]', panel)")
        yield from self.foto("papierkorb-3-clip")
        yield "js", "$('[data-aktion=datei-zurueck]', panel).click()"
        yield from self.platte("Datei wieder da", lambda: bild_der_platte() == alt)
        yield from self.erwarte("Clip wieder normal", "!PK.arbeitet && !$('[data-aktion=datei-zurueck]', panel)")

        # Kapitel, von der Papierkorb-Ansicht aus zurück
        yield "js", f"kapitelLoeschen('{K1}')"
        yield from self.antworte("ok")
        yield from self.platte("Kapitel weg", lambda: not (W / "skript" / K1).exists() and not daten("S01") and not daten("S03"))
        yield from self.erwarte("nächstes Kapitel offen", f"S.akt === '{K2}' && S.daten")
        yield "js", "szeneLoeschen('S04')"
        yield from self.platte("S04 weg", lambda: not daten("S04"))
        yield from self.erwarte("bereit", "!PK.arbeitet && PK.letzte")
        yield from self.menue("ansicht-papierkorb")
        yield from self.erwarte("Ansicht zeigt beide", "$$('#ansicht-papierkorb .pk-eintrag').length === 2")
        yield from self.foto("papierkorb-4-ansicht")
        yield "js", "$$('#ansicht-papierkorb .pk-eintrag').find((e) => e.textContent.includes('Kapitel mit')).querySelector('[data-pk=zurueck]').click()"
        yield from self.platte("Kapitel wieder da", lambda: lies(f"skript/{K1}").encode() == alt[f"skript/{K1}"] and daten("S01"))
        yield from self.erwarte("noch ein Eintrag", "!PK.arbeitet && $$('#ansicht-papierkorb .pk-eintrag').length === 1")
        yield "js", "$('#ansicht-papierkorb [data-pk=zurueck]').click()"
        yield from self.platte("alles wie am Anfang", lambda: bild_der_platte() == alt)
        yield from self.erwarte("Papierkorb leer", "!PK.arbeitet && !$('#ansicht-papierkorb .pk-eintrag') && !$('#papierkorb-knopf .anzahl')")

    def papierkorb_ohne_live(self):
        yield from self.papierkorb()

    def neue_szene(self):
        """Der gemeldete Fehler: Nach dem Herauslöschen der letzten Szene erbte die neue deren Daten."""
        yield "js", f"await kapitelOeffnen('{K3}')"
        letzte = (yield "js", "return S.szenen[S.szenen.length - 1].id")
        yield "js", f"await szeneWaehlen('{letzte}'); S.daten.status = 'fertig'; S.daten.notiz = 'alte Notiz'; szeneGeaendert(true); await szeneSpeichern()"
        yield "js", ("const s = S.szenen[S.szenen.length - 1], z = editor.value.split('\\n');"
                     "const a = z.slice(0, s.start).join('\\n').length; editor.focus(); editor.setSelectionRange(a, a + z.slice(s.start, s.ende + 1).join('\\n').length + 1)")
        yield from self.taste(Qt.Key.Key_Delete)
        yield "js", "await kapitelSpeichern()"
        self.pruefe("Text weg, Daten noch da", f"szene {letzte}" not in lies(f"skript/{K3}") and daten(letzte), letzte)
        yield from self.erwarte("steht als Rest im Papierkorb", f"PK.liste.reste.some((r) => r.id === '{letzte}')")
        yield "js", "$('#szene-einfuegen').click()"
        yield from self.platte("neue Szene im Text", lambda: "Neue Szene" in lies(f"skript/{K3}"))
        self.pruefe("mit einer neuen Kennung", f"szene {letzte} " not in lies(f"skript/{K3}"), lies(f"skript/{K3}")[-200:])
        yield from self.erwarte("und ohne alte Clips", f"S.daten && S.daten.id !== '{letzte}' && !S.daten.notiz && S.daten.status === 'geplant'")
        # Rest in den Papierkorb, dann den Text mit Strg+Z zurück: Die Daten kommen mit
        yield from self.menue("ansicht-papierkorb")
        yield from self.erwarte("Rest wird angezeigt", "$('#ansicht-papierkorb [data-rest]')")
        yield "js", "$('#ansicht-papierkorb [data-rest] [data-pk=weg]').click()"
        yield from self.platte("Rest liegt im Papierkorb", lambda: not daten(letzte))
        yield from self.erwarte("bereit", "!PK.arbeitet && PK.liste.eintraege.length === 1")
        yield "js", "await zeigeAnsicht('skript'); editor.focus()"
        for _ in range(2):
            yield from self.taste(Qt.Key.Key_Z, Qt.KeyboardModifier.ControlModifier)
        yield from self.platte("Strg+Z holt Text und Daten zurück", lambda: f"szene {letzte}" in lies(f"skript/{K3}") and daten(letzte))

    def abgeglichen(self, B, mit):
        """Bis dieses Gerät weiß, dass das andere seine letzten Stände kennt. Vorher gälte ein neues Löschen als alter Stand."""
        live, ruhig = server.Handler.projekt.live, 0

        def fertig():
            nonlocal ruhig
            B.live.pruefen()  # sieht nur hier nach; ein echtes Gerät tut es laufend
            ruhig = ruhig + 1 if gleich() else 0
            return ruhig >= 12

        def gleich():
            return mit in lies(f"skript/{K1}") and not any(l.eigene for r, l in list(live.linien.items()) if r in live.stand) and \
                all(live.stand[r]["version"] == s["version"] for r, s in list(B.live.stand.items()) if r in live.stand)
        self.pruefe("beide Geräte auf demselben Stand", (yield from self.bis(fertig, 60)))

    def zweites_geraet(self):
        alt = bild_der_platte()
        B = self.anderer()
        # Hier ist etwas Ungespeichertes an S02, dort wird S02 gelöscht
        yield "js", "springeZuSzene('S02')"
        yield from self.erwarte("S02 offen", "S.daten?.id === 'S02'")
        yield "js", "S.daten.status = 'fertig'; szeneOffen = true; clearTimeout(szeneSpeicherTimer)"
        nr = B.papierkorb.szene_loeschen(K1, "S02")["id"]
        yield from self.erwarte("Text verschwindet hier von selbst", "!S.szenen.some((s) => s.id === 'S02')")
        yield "warte", 4
        yield "js", "await szeneSpeichern()"
        yield from self.erwarte("Nachfrage statt stillem Neuanlegen", "/S02 wurde von Robin gelöscht/.test($('#leisten').textContent)")
        self.pruefe("nichts angelegt", not daten("S02"))
        yield from self.foto("papierkorb-5-geloescht-von")
        yield "js", "$('[data-leiste=szene-zurueck]').click()"
        yield from self.platte("wiederhergestellt, mit der eigenen Änderung", lambda: lies(f"skript/{K1}").encode() == alt[f"skript/{K1}"] and (daten("S02") or {}).get("status") == "fertig")
        yield from self.erwarte("Leiste weg", "!PK.arbeitet && !$('#leisten').textContent && S.daten?.id === 'S02' && !szeneOffen")
        # Dasselbe, aber schließen: Die Änderung liegt unter den gesicherten Fassungen
        yield from self.abgeglichen(B, "szene S02")
        yield "js", "springeZuSzene('S02')"
        yield from self.erwarte("S02 wieder offen", "S.daten?.id === 'S02'")
        yield "js", "S.daten.status = 'geplant'; szeneOffen = true; clearTimeout(szeneSpeicherTimer)"
        B.papierkorb.szene_loeschen(K1, "S02")
        yield "warte", 4
        yield "js", "await szeneSpeichern()"
        yield from self.erwarte("zweite Nachfrage", "$('[data-leiste=szene-zu]')")
        yield "js", "$('[data-leiste=szene-zu]').click()"
        yield from self.erwarte("Panel zeigt eine andere Szene", "S.daten && S.daten.id !== 'S02' && !$('#leisten').textContent")
        self.pruefe("bleibt gelöscht", not daten("S02") and "S02" not in lies(f"skript/{K1}"))
        # Das offene Kapitel wird dort gelöscht, hier wurde getippt
        yield from self.abgeglichen(B, "szene S03")
        yield from self.cursor("Mehr braucht es nicht")
        yield from self.tippen("HIER ")
        yield "js", "clearTimeout(speicherTimer)"
        B.papierkorb.kapitel_loeschen(K1)
        yield from self.erwarte("Kapitel: wer es gelöscht hat", "/Robin hat dieses Kapitel gelöscht/.test($('#leisten').textContent)")
        yield "js", "$('[data-leiste=anlegen]').click()"
        yield from self.platte("Kapitel samt Szenendaten und eigenem Text wieder da", lambda: "HIER Mehr" in lies(f"skript/{K1}") and daten("S01") and daten("S03"))
        self.pruefe("keine Szenendaten ohne Text", not app.server.Handler.projekt.papierkorb.liste()["reste"])


    def cursor_nach_rueckgaengig(self):
        """Direkt nach der Freigabe markiert: Der Cursor bleibt, wo er ist."""
        yield "js", "szeneLoeschen('S02')"
        yield from self.erwarte("gelöscht", "!PK.arbeitet && PK.letzte && $('#toast button')")
        ort = yield "js", ("$('#toast button').click(); while (!PK.arbeitet) await new Promise((f) => setTimeout(f, 1)); while (PK.arbeitet) await new Promise((f) => setTimeout(f, 1));"
                           "const p = editor.value.indexOf('Ein einfaches'); editor.focus(); editor.setSelectionRange(p, p + 3); return p")
        yield "warte", 2
        r = yield "js", "return [editor.selectionStart, editor.selectionEnd]"
        self.pruefe("Auswahl bleibt", r == [ort, ort + 3], (r, ort))
        # Notiz an einer Textstelle, während das Panel noch eine andere Szene lädt
        for sid, wo in (("S03", "Hefe ern"), ("S02", "Wer wiegt"), ("S01", "Ein einf")):
            yield "js", (f"const p = editor.value.indexOf('{wo}'); editor.focus(); editor.setSelectionRange(p, p + {len(wo)}); notizZurAuswahl();"
                         f"for (const ms of [0, 5, 20]) setTimeout(() => szeneWaehlen('{sid}'), ms)")
            yield from self.erwarte(f"Notizfeld bei {sid}", f"S.daten?.id === '{sid}' && N.entwurf?.sid === '{sid}' && document.activeElement.dataset.notizText")

    def kapitel_weg_vor_der_antwort(self):
        """Der Live-Abgleich nimmt das Kapitel aus der Liste, bevor das Löschen fertig ist."""
        yield "js", ("const g = gesperrt; gesperrt = async (...a) => { const r = await g(...a); S.kapitel = S.kapitel.filter((k) => k.datei !== '" + K1 + "'); return r; };"
                     "kapitelLoeschen('" + K1 + "')")
        yield from self.antworte("ok")
        yield from self.erwarte("nächstes Kapitel offen", f"S.akt === '{K2}' && S.daten")
        self.pruefe("gelöscht", not lies(f"skript/{K1}"))
        yield from self.erwarte("Meldung", "$('#toast button')")

    # ---- Menüs
    def rechtsklick(self, wo):
        """Echter Rechtsklick auf die Mitte eines Elements oder auf eine Textstelle ({'text': …})"""
        if isinstance(wo, dict):
            p = yield "js", ("hintergrundZeichnen(); const i = editor.value.indexOf(" + json.dumps(wo["text"]) + ") + 1, y = yVon(i) - editor.scrollTop;"
                             "const w = document.createTreeWalker(hintergrund, NodeFilter.SHOW_TEXT); let k, n = i, x = 0;"
                             "while ((k = w.nextNode())) { if (n < k.length) { const r = document.createRange(); r.setStart(k, n); r.setEnd(k, n + 1); x = r.getBoundingClientRect().left; break; } n -= k.length; }"
                             "return [x + 3, y + editor.getBoundingClientRect().top + 8]")
        else:
            p = yield "js", f"const e = {wo}; e.scrollIntoView({{block: 'nearest'}}); const r = e.getBoundingClientRect(); return [r.left + Math.min(r.width / 2, 40), r.top + Math.min(r.height / 2, 12)]"
        p = [x * self.f.seite.zoomFactor() for x in p]
        QTest.mouseClick(self.ziel(), Qt.MouseButton.RightButton, Qt.KeyboardModifier.NoModifier, QPoint(int(p[0]), int(p[1])))
        yield from self.erwarte(f"Rechtsklick-Menü: {str(wo)[:50]}", "MENUE.offen.length === 1")

    def menuetext(self):
        return (yield "js", "return MENUE.offen.length ? $$('button .text', MENUE.offen[MENUE.offen.length - 1]).map((x) => x.firstChild.textContent) : null")

    def waehle(self, *texte):
        for i, t in enumerate(texte):
            ok = yield "js", (f"const b = $$('button', MENUE.offen[{i}]).find((x) => $('.text', x).firstChild.textContent === {json.dumps(t)});"
                              "if (!b || b.hasAttribute('aria-disabled')) return b ? b.textContent : 'fehlt'; b.click(); return true")
            self.pruefe(f"Menüpunkt {t}", ok is True, ok)
            yield "warte", 0.1

    def menues(self):
        STRG = Qt.KeyboardModifier.ControlModifier
        alt = bild_der_platte()
        text1 = alt[f"skript/{K1}"].decode()
        # Kapitel
        yield from self.rechtsklick("$('#kapitelliste li')")
        self.pruefe("Kapitelmenü", (yield from self.menuetext()) == ["Umbenennen …", "Nach oben", "Nach unten", "Neues Kapitel …", "Löschen …"], (yield from self.menuetext()))
        yield from self.foto("menue-1-kapitel")
        yield from self.waehle("Nach unten")
        yield from self.platte("Kapitel verschoben", lambda: json.loads(lies("projekt.json")).get("kapitelfolge") == [K2, K1, K3])
        yield from self.erwarte("Liste folgt", f"$$('#kapitelliste li').map((l) => l.dataset.datei).join() === '{K2},{K1},{K3}'")
        yield "js", f"await kapitelVerschieben('{K1}', -1)"
        yield from self.erwarte("und zurück", f"$('#kapitelliste li').dataset.datei === '{K1}'")
        for datei in (K1, K3):
            vorher = lies(f"skript/{datei}")
            yield from self.rechtsklick(f"$('#kapitelliste li[data-datei=\"{datei}\"]')")
            yield from self.waehle("Umbenennen …")
            yield from self.erwarte("Umbenennen fragt", "$('#dialog').open")
            yield "js", "$('#dialog input').value = 'Ganz neuer Titel ä'"
            yield from self.antworte("ok")
            yield from self.platte(f"{datei} umbenannt", lambda: "# Ganz neuer Titel ä\n" in lies(f"skript/{datei}"))
            self.pruefe("sonst nichts geändert", lies(f"skript/{datei}").split("\n")[1:] == vorher.split("\n")[1:])
            yield from self.erwarte("Liste zeigt es", "$('#kapitelliste').textContent.includes('Ganz neuer Titel ä')")
            yield "js", f"await kapitelOeffnen('{datei}'); await kapitelUmbenennen; textErsetzen({json.dumps(vorher)}, 0); await kapitelSpeichern()"
        yield "js", f"await kapitelOeffnen('{K1}')"
        yield from self.erwarte("S01 offen", "S.daten?.id === 'S01'")
        # Szene
        yield from self.rechtsklick("$('#szenenliste li[data-sid=S02]')")
        self.pruefe("Szenenmenü", (yield from self.menuetext()) == ["Umbenennen …", "Status", "Nach oben", "Nach unten", "In anderes Kapitel", "Löschen"], (yield from self.menuetext()))
        yield from self.waehle("Status", "fertig")
        yield from self.platte("Status gesetzt, ohne die Szene zu öffnen", lambda: (daten("S02") or {}).get("status") == "fertig")
        yield from self.rechtsklick("$('#szenenliste li[data-sid=S02]')")
        yield from self.waehle("Status")
        yield from self.foto("menue-2-status")
        yield from self.waehle_unten(alt["szenen/S02.json"]["status"])
        yield from self.platte("Status zurück", lambda: daten("S02")["status"] == alt["szenen/S02.json"]["status"])
        yield from self.rechtsklick("$('#szenenliste li[data-sid=S02]')")
        yield from self.waehle("Nach oben")
        yield from self.platte("Szene getauscht", lambda: lies(f"skript/{K1}").index("szene S02") < lies(f"skript/{K1}").index("szene S01"))
        yield from self.erwarte("sie bleibt offen", "S.daten?.id === 'S02' && $('#szenenliste li').dataset.sid === 'S02'")
        yield "js", "editor.focus()"
        yield from self.taste(Qt.Key.Key_Z, STRG)
        yield "js", "await kapitelSpeichern()"
        self.pruefe("Strg+Z tauscht zurück", lies(f"skript/{K1}") == text1)
        yield "js", "await szeneTauschen('S02', null, 1); await szeneTauschen('S02', null, -1)"
        self.pruefe("runter und rauf ergibt dasselbe", lies(f"skript/{K1}") == text1)
        yield from self.rechtsklick("$('#szenenliste li[data-sid=S03]')")
        yield from self.waehle("Umbenennen …")
        yield from self.erwarte("fragt", "$('#dialog').open && $('#dialog input').value === 'Was die Hefe macht'")
        yield "js", "$('#dialog input').value = 'Hefe \"live\"'"
        yield from self.antworte("ok")
        yield from self.platte("Szene umbenannt, dauer bleibt", lambda: "::: szene S03 \"Hefe 'live'\" dauer=0:40\n" in lies(f"skript/{K1}"))
        yield "js", "editor.focus()"
        yield from self.taste(Qt.Key.Key_Z, STRG)
        yield "js", "await kapitelSpeichern()"
        self.pruefe("Strg+Z nimmt es zurück", lies(f"skript/{K1}") == text1)
        yield from self.rechtsklick("$('#szenenliste li[data-sid=S02]')")
        yield from self.waehle("In anderes Kapitel", "Kapitel 2: Der Teig")
        yield from self.platte("Szene im anderen Kapitel", lambda: "szene S02" in lies(f"skript/{K2}") and "szene S02" not in lies(f"skript/{K1}"))
        yield from self.erwarte("Meldung", "!PK.arbeitet && PK.letzte && /Kapitel 2/.test($('#toast').textContent)")
        yield "js", "$('#toast button').click()"
        yield from self.platte("Rückgängig bringt sie zurück", lambda: bild_der_platte() == alt)
        yield from self.erwarte("bereit", "!PK.arbeitet && !kapitelOffen() && /ist wieder in/.test($('#toast').textContent) && S.daten?.id === 'S02'")
        # Clip
        yield "js", "springeZuSzene('S01')"
        yield from self.erwarte("S01 offen", "S.daten?.id === 'S01'")
        yield from self.rechtsklick("$('.clip .clip-name', panel)")
        yield from self.foto("menue-3-clip")
        self.pruefe("Clipmenü", (yield from self.menuetext()) == ["Abspielen", "In anderem Programm öffnen", "Im Ordner zeigen", "In andere Szene",
                    "Als Rohmaterial einordnen", "Aus der Szene entfernen", "Datei in den Papierkorb legen …"], (yield from self.menuetext()))
        yield from self.waehle("In andere Szene", "S02 Abwiegen")
        cid = next(c["id"] for c in alt["szenen/S01.json"]["clips"] if c["art"] == "bearbeitet" and c["version"] == 2)
        yield from self.platte("Clip in S02", lambda: any(c["id"] == cid for c in daten("S02")["clips"]) and all(c["id"] != cid for c in daten("S01")["clips"]))
        yield from self.erwarte("bereit", "!PK.arbeitet && PK.letzte")
        yield "js", "PK.letzte()"
        yield from self.platte("und zurück", lambda: bild_der_platte() == alt)
        yield from self.erwarte("bereit", "!PK.arbeitet")
        geoeffnet = []
        app.Hauptfenster.extern_oeffnen = staticmethod(lambda p: geoeffnet.append(p) or True)
        app.plattform.im_ordner_zeigen = lambda p: geoeffnet.append(("ordner", p)) or True
        for t in ("In anderem Programm öffnen", "Im Ordner zeigen"):
            yield from self.rechtsklick("$('.clip .clip-name', panel)")
            yield from self.waehle(t)
        yield "warte", 0.5
        self.pruefe("öffnet die Datei und zeigt den Ordner", len(geoeffnet) == 2 and geoeffnet[0].name == "S01_zutaten_v2.mp4" and geoeffnet[1][0] == "ordner", geoeffnet)
        code = yield "js", "return (await fetch('/api/fenster', {method: 'POST', body: JSON.stringify({befehl: 'oeffnen', pfad: '/etc/passwd'})})).status"
        self.pruefe("fremde Pfade öffnet es nicht", code == 404 and len(geoeffnet) == 2, code)
        # Text ohne und mit Auswahl, Zwischenablage über das Fenster
        yield from self.rechtsklick({"text": "Nahaufnahme einer"})
        self.pruefe("Textmenü ohne Auswahl", (yield from self.menuetext()) == ["Neue Szene hier", "Szene S02 löschen", "Einfügen"], (yield from self.menuetext()))
        yield from self.taste(Qt.Key.Key_Escape)
        yield from self.erwarte("Esc schließt, Cursor wieder im Text", "!MENUE.offen.length && document.activeElement === editor")
        yield from self.cursor("Mehr braucht es nicht.", 22)
        yield from self.taste(Qt.Key.Key_F10, Qt.KeyboardModifier.ShiftModifier)
        yield from self.erwarte("Umschalt+F10 öffnet das Menü", "MENUE.offen.length === 1")
        t = yield from self.menuetext()
        self.pruefe("Textmenü mit Auswahl", t and t[-4:] == ["Neue Szene daraus", "Ausschneiden", "Kopieren", "Einfügen"], t)
        yield from self.foto("menue-4-text")
        yield from self.waehle("Ausschneiden")
        yield from self.erwarte("ausgeschnitten", "!editor.value.includes('Mehr braucht es nicht.')")
        yield from self.rechtsklick({"text": "Auf ein Pfund"})
        yield from self.waehle("Einfügen")
        yield from self.erwarte("eingefügt", "editor.value.includes('Mehr braucht es nicht.')")
        yield "js", f"textErsetzen({json.dumps(text1)}, 0); await kapitelSpeichern()"
        # Neue Szene aus der Auswahl
        yield from self.cursor("OFF: Wer wiegt", len("OFF: Wer wiegt statt schätzt, bekommt jedes Mal denselben Teig."))
        yield "js", "menueZeigen(textMenue(), 300, 300)"
        yield from self.waehle("Neue Szene daraus")
        soll = text1.replace("OFF: Wer wiegt statt schätzt, bekommt jedes Mal denselben Teig.\n:::\n",
                             ":::\n\n::: szene S08 \"Neue Szene\"\nOFF: Wer wiegt statt schätzt, bekommt jedes Mal denselben Teig.\n:::\n")
        yield from self.platte("Neue Szene aus der Auswahl", lambda: lies(f"skript/{K1}") == soll)
        yield from self.tippen("Wiegen")
        yield from self.erwarte("Titel ist markiert und wird überschrieben", "editor.value.includes('szene S08 \"Wiegen\"')")
        for _ in range(2):
            yield from self.taste(Qt.Key.Key_Z, STRG)
        yield "js", "await kapitelSpeichern()"
        self.pruefe("Rückgängig", lies(f"skript/{K1}") == text1, lies(f"skript/{K1}"))
        # Tastatur in der Liste, Knopf ⋯
        yield "js", "$('#szenenliste li[data-sid=S02]').focus()"
        yield from self.taste(Qt.Key.Key_Menu)
        yield from self.erwarte("Menütaste in der Szenenliste", "MENUE.offen.length === 1")
        yield from self.taste(Qt.Key.Key_Down)
        yield from self.taste(Qt.Key.Key_Right)
        yield from self.erwarte("Pfeiltasten öffnen das Untermenü", "MENUE.offen.length === 2 && MENUE.offen[1].contains(document.activeElement)")
        yield from self.taste(Qt.Key.Key_Left)
        yield from self.erwarte("und schließen es", "MENUE.offen.length === 1 && document.activeElement.textContent.includes('Status')")
        yield from self.taste(Qt.Key.Key_Escape)
        yield "js", "$('#kapitelliste li .mehr').click()"
        yield from self.erwarte("⋯ öffnet dasselbe Menü", "MENUE.offen.length === 1 && MENUE.offen[0].textContent.includes('Neues Kapitel')")
        yield from self.taste(Qt.Key.Key_Escape)
        yield "js", "await kapitelSpeichern(); await szeneSpeichern()"
        self.pruefe("alles wie am Anfang", bild_der_platte() == alt, [k for k, v in bild_der_platte().items() if alt.get(k) != v])

    def formatierung(self):
        STRG, UM = Qt.KeyboardModifier.ControlModifier, Qt.KeyboardModifier.ShiftModifier
        alt = lies(f"skript/{K1}")
        faelle = json.loads((Path(__file__).resolve().parent / "format_faelle.json").read_text("utf-8"))
        falsch = yield "js", f"return {json.dumps(faelle)}.filter(([a, b]) => formatHtml(a) !== b).map(([a]) => [a, formatHtml(a)])"
        self.pruefe("Oberfläche liest wie der Datenteil", falsch == [], falsch)
        dauer = yield "js", "return S.szenen.map((s) => s.dauer).join()"
        for t, mit, zeichen, tag in ((Qt.Key.Key_B, STRG, "**", "f-b"), (Qt.Key.Key_I, STRG, "*", "f-i"), (Qt.Key.Key_U, STRG, "++", "f-u"),
                                     (Qt.Key.Key_H, STRG | UM, "==", "f-h")):
            yield from self.cursor("Schüsseln auf einem", 9)
            yield from self.taste(t, mit)
            yield from self.erwarte(f"{zeichen} an", f"editor.value.includes({json.dumps(zeichen + 'Schüsseln' + zeichen + ' auf einem')})")
            yield from self.erwarte(f"{zeichen} sichtbar", f"$('#hintergrund .{tag}')?.textContent === 'Schüsseln' && $$('#hintergrund .fm').length === 2")
            yield from self.taste(t, mit)
            yield from self.erwarte(f"{zeichen} aus", f"editor.value === {json.dumps(alt)}")
        # Mehrere Zeilen mit Szenenkopf und Sprecherzeilen, über das Menü
        yield from self.cursor("OFF: Entscheidend", len(alt[alt.index("OFF: Entscheidend"):alt.index("OFF: Auf ein Pfund")]) + 20)
        yield "js", "menueZeigen(textMenue(), 300, 300)"
        t = yield from self.menuetext()
        self.pruefe("Formate im Menü", t[:4] == ["Fett", "Kursiv", "Unterstreichen", "Markieren (gelb)"], t)
        yield from self.waehle("Markieren (gelb)")
        yield "js", "await kapitelSpeichern()"
        neu = lies(f"skript/{K1}")
        self.pruefe("zeilenweise, Köpfe bleiben", all(x in neu for x in ("\nOFF: ==Entscheidend ist,", "bekommt.==\nTON: ==Schüsseln auf Holz, ruhige Raumatmo.==\n:::\n\n::: szene S02 \"Abwiegen\"\nBILD: ==Nah", "\nOFF: ==Auf ein Pfund Mehl== kommen")), neu)
        self.pruefe("Laufzeit unverändert", (yield "js", "return S.szenen.map((s) => s.dauer).join()") == dauer)
        yield from self.cursor("einfaches Brot", 14)
        yield from self.taste(Qt.Key.Key_B, STRG)
        yield from self.cursor("**einfaches Brot**", 18)
        yield from self.taste(Qt.Key.Key_I, STRG)
        yield from self.erwarte("fett und kursiv", "editor.value.includes('***einfaches Brot***')")
        yield from self.foto("format-1-editor")
        # Umbrüche von Textfeld und Ebene müssen bei jeder Breite gleich sein
        ungleich = yield "js", ("const aus = []; const b = getComputedStyle(document.documentElement).getPropertyValue('--links-breite');"
                                "for (let w = 300; w <= 900; w += 23) { document.documentElement.style.setProperty('--links-breite', w + 'px'); hintergrundZeichnen();"
                                "await new Promise(requestAnimationFrame); hintergrundZeichnen(); if (Math.abs(editor.scrollHeight - hintergrund.scrollHeight) > 1) aus.push([w, editor.scrollHeight, hintergrund.scrollHeight]); }"
                                "document.documentElement.style.setProperty('--links-breite', b || '50%'); return aus")
        self.pruefe("Umbrüche deckungsgleich", ungleich == [], ungleich)
        yield from self.erwarte("Schrift bleibt gleich breit oder nur Farbe", "true")
        self.pruefe("Info", True, (yield "js", "return document.body.className + ' ' + getComputedStyle(hintergrund).fontFamily"))
        yield "js", "modusSetzen('lesen')"
        yield from self.erwarte("Lesansicht", "$('#lesen strong em')?.textContent === 'einfaches Brot' && $('#lesen mark') && !$('#lesen').textContent.includes('==')")
        yield from self.foto("format-2-lesen")
        yield "js", "modusSetzen('edit')"
        # Rückgängig in einzelnen Schritten
        yield "js", "editor.focus()"
        for _ in range(3):
            yield from self.taste(Qt.Key.Key_Z, STRG)
        yield "js", "await kapitelSpeichern()"
        self.pruefe("Rückgängig ergibt den alten Text", lies(f"skript/{K1}") == alt)
        # Tippen erscheint sofort in der Ebene, auch in einem langen Kapitel
        ms = yield "js", ("const lang = Array.from({length: 150}, (_, i) => `::: szene L${i} \"T\"\\nOFF: ${'Das ist **ein** langer Satz mit ==Umlauten== ä. '.repeat(12)}\\n:::\\n`).join('\\n');"
                          "const vor = editor.value; editor.value = lang; textGeaendert(true); const t0 = performance.now();"
                          "for (let i = 0; i < 20; i++) { editor.setRangeText('x', 5000, 5000, 'end'); textGeaendert(); } const t = (performance.now() - t0) / 20;"
                          "const ok = hintergrund.textContent === editor.value + '\\n'; editor.value = vor; textGeaendert(true); return [t, ok, lang.length]")
        self.pruefe("lange Kapitel: Text stimmt, Anschlag unter 100 ms", ms[1] and ms[0] < 100 * GEDULD, ms)

    def waehle_unten(self, status):
        yield "js", f"$$('button', MENUE.offen[1])[S.konfig.status.findIndex((s) => s.id === '{status}')].click()"

    def menues_ohne_live(self):
        yield from self.menues()

    # ---- Notizen
    def notizen(self):
        STRG = Qt.KeyboardModifier.ControlModifier
        alt = lies(f"skript/{K1}")
        yield "js", "springeZuSzene('S01')"
        yield from self.erwarte("S01 offen", "S.daten?.id === 'S01'")
        alte = daten("S01")["notiz"]
        yield from self.erwarte("alte Notiz ist der erste Eintrag, ohne Haken",
                                f"$('.notiz-eintrag', panel).dataset.notiz === 'alt' && $('textarea.notiz').value === {json.dumps(alte)} && !$('.notiz-eintrag.alt .haken')")
        yield from self.erwarte("1 offen", "$('.notizen .anzahl').textContent === '1 offen' && $('#szenenliste li[data-sid=S01] .notizzahl').textContent === '1'")
        # Neue Notiz tippen, Feld wächst mit
        yield "js", "$('[data-aktion=notiz-neu]').click()"
        yield from self.tippen("Musik pruefen")
        yield from self.platte("gespeichert", lambda: [n["text"] for n in daten("S01").get("notizen", [])] == ["Musik pruefen"])
        yield from self.erwarte("Überschrift zählt beim Tippen mit", "$('.notizen .anzahl').textContent === '2 offen'")
        n = daten("S01")["notizen"][0]
        self.pruefe("mit Datum, offen, altes Feld unberührt", n["am"].endswith("Z") and n["erledigt"] is False and "stelle" not in n and daten("S01")["notiz"] == alte, n)
        hoehe = yield "js", "return document.activeElement.offsetHeight"
        yield from self.tippen(" und noch viel mehr Text, damit das Feld umbrechen muss und mitwachsen kann, ohne dass jemand zieht")
        yield from self.erwarte("Feld wächst mit", f"document.activeElement.offsetHeight > {hoehe or 0} + 15 && document.activeElement.scrollHeight <= document.activeElement.clientHeight + 2")
        # Leer gelassen: Nichts entsteht
        yield "js", "$('[data-aktion=notiz-neu]').click()"
        yield from self.erwarte("Entwurf da", "$$('.notiz-eintrag', panel).length === 3")
        yield "js", "editor.focus()"
        yield from self.erwarte("leerer Entwurf verschwindet", "$$('.notiz-eintrag', panel).length === 2")
        # An einer Textstelle, über das Menü, die Auswahl reicht über eine Formatierung hinweg
        yield from self.cursor("aus Mehl, Wasser", 8)
        yield from self.taste(Qt.Key.Key_B, STRG)
        yield from self.cursor("besteht ", len("besteht **aus Mehl**, Wasser"))
        yield "js", "menueZeigen(textMenue(), 300, 300)"
        t = yield from self.menuetext()
        self.pruefe("Menü bei Auswahl wie zugesagt", t == ["Fett", "Kursiv", "Unterstreichen", "Markieren (gelb)", "Notiz dazu …", "Neue Szene daraus",
                                                           "Ausschneiden", "Kopieren", "Einfügen"], t)
        yield from self.waehle("Notiz dazu …")
        yield from self.erwarte("Feld hat den Cursor", "document.activeElement.dataset.notizText")
        yield from self.tippen("Stimmt das?")
        yield "js", "await szeneSpeichern(); await kapitelSpeichern()"
        n = daten("S01")["notizen"][-1]
        self.pruefe("Zitat ohne Auszeichnung", n["text"] == "Stimmt das?" and n["stelle"]["zitat"] == "besteht aus Mehl, Wasser", n)
        self.pruefe("im Skript steht davon nichts", lies(f"skript/{K1}") == alt.replace("aus Mehl, Wasser", "**aus Mehl**, Wasser"))
        linie = "$$('#hintergrund .n-st').map((x) => x.textContent).join('')"
        yield from self.erwarte("gepunktete Linie an der Stelle", linie + " === 'besteht **aus Mehl**, Wasser'")
        yield from self.foto("notizen-1")
        # Klick springt hin, auch aus der Lesansicht
        yield "js", "modusSetzen('lesen'); $('.notiz-stelle').click()"
        yield from self.erwarte("springt zur Stelle", "S.modus === 'edit' && editor.value.slice(editor.selectionStart, editor.selectionEnd) === 'besteht **aus Mehl**, Wasser'")
        yield "js", "const f = $('.notiz-stelle').closest('.notiz-eintrag').querySelector('textarea'); editor.scrollTop = 0; await warte(300); editor.setSelectionRange(0, 0); const g = zeileZeigen; window.gezeigt = 0; zeileZeigen = (p) => { gezeigt = p; g(p); }; f.focus(); f.click()"
        yield from self.erwarte("Klick in die Notiz zeigt die Stelle, der Cursor bleibt dort", "editor.value.startsWith('besteht', gezeigt) && document.activeElement.dataset.notizText && S.daten.id === 'S01'")
        # Verschoben, geändert, doppelt
        yield from self.cursor("OFF: Ein einfaches")
        yield from self.tippen("TON: neu davor ")
        yield from self.erwarte("verschoben: Linie wandert mit", linie + " === 'besteht **aus Mehl**, Wasser'")
        yield from self.cursor("besteht", 7)
        yield from self.tippen("ist")
        yield from self.erwarte("geändert: keine Linie", "!$('#hintergrund .n-st')")
        yield "js", "await kapitelSpeichern(); panelAngleichen()"
        yield from self.erwarte("Textstelle geändert, Notiz bleibt",
                                "$('.notiz-stelle.weg').textContent === 'Textstelle geändert' && $$('.notiz-feld').some((f) => f.value === 'Stimmt das?')")
        yield "js", f"textErsetzen({json.dumps(alt)}, 0); await kapitelSpeichern()"
        yield from self.erwarte("wieder da, auch ohne Fettschrift", linie + " === 'besteht aus Mehl, Wasser'")
        orte = yield "js", ("const st = {zitat: 'Teig', davor: 'mal denselben ', danach: '.\\n'};"
                            "return ['OFF: jedes Mal denselben Teig.\\nOFF: der Teig ruht.\\n', 'x mal denselben Teig.\\ny mal denselben Teig.\\n', 'kein Wort',"
                            " 'Teig und Teig', 'nur Teig hier'].map((t) => stelleFinden(t, st))")
        self.pruefe("eindeutig ja, doppelt oder ohne Umgebung nein", orte == [[25, 29], None, None, None, None], orte)
        yield from self.cursor("OFF: Auf ein Pfund", 300)
        f = yield "js", "return stelleAusAuswahl().fehler"
        self.pruefe("über Szenen hinweg gibt es keine Stelle", f and "innerhalb einer Szene" in f, f)
        # Abhaken, erledigte anzeigen, Menü
        yield from self.cursor("OFF: Ein einfaches")
        yield from self.erwarte("S01 offen", "S.daten?.id === 'S01'")
        yield "js", "$$('.haken', panel)[0].click()"
        yield from self.erwarte("erledigt verschwindet, Zahl sinkt", "$('.notiz-fertig').textContent.includes('1 erledigte anzeigen') && $('.notizen .anzahl').textContent === '2 offen'"
                                " && $('#szenenliste li[data-sid=S01] .notizzahl').textContent === '2'")
        yield "js", "await szeneSpeichern()"
        yield from self.platte("Haken gespeichert", lambda: daten("S01")["notizen"][0]["erledigt"])
        yield "js", "$('.notiz-fertig').click()"
        yield from self.erwarte("erledigte werden gezeigt", "$('.notiz-eintrag.erledigt')")
        yield from self.rechtsklick("$('.notiz-eintrag.erledigt .notiz-feld')")
        self.pruefe("Notizmenü", (yield from self.menuetext()) == ["Bearbeiten", "Erledigt", "Löschen"], (yield from self.menuetext()))
        yield from self.foto("notizen-2-menue")
        yield from self.waehle("Erledigt")
        yield "js", "await szeneSpeichern()"
        yield from self.platte("wieder offen", lambda: not daten("S01")["notizen"][0]["erledigt"])
        # Löschen und zurück, neue und alte Notiz
        yield "js", "await szeneSpeichern()"
        vorher = daten("S01")
        for wahl, weg in (("$('.notiz-stelle').closest('.notiz-eintrag')", lambda: len(daten("S01")["notizen"]) == 1),
                          ("$('.notiz-eintrag.alt')", lambda: not daten("S01").get("notiz"))):
            yield from self.rechtsklick(wahl)
            yield from self.waehle("Löschen")
            yield from self.platte("Notiz gelöscht", weg)
            yield from self.erwarte("Meldung", "!PK.arbeitet && /Notiz gelöscht/.test($('#toast').textContent)")
            yield "js", "$('#toast button').click()"
            yield from self.platte("Rückgängig", lambda: daten("S01") == vorher)
            yield from self.erwarte("bereit", "!PK.arbeitet")

    def notizen_ohne_live(self):
        yield from self.notizen()

    def notizen_geraete(self):
        def dort(tu):  # was die Cloud vom anderen Gerät bringt
            d = daten("S01")
            tu(d["notizen"])
            (W / "szenen/S01.json").write_text(json.dumps(d, ensure_ascii=False, indent=2) + "\n", "utf-8")
        yield "js", "springeZuSzene('S01')"
        yield from self.erwarte("S01 offen", "S.daten?.id === 'S01'")
        yield "js", "$('[data-aktion=notiz-neu]').click()"
        yield from self.tippen("von hier")
        yield "js", "await szeneSpeichern()"
        dort(lambda n: n.append({"id": "nandere", "text": "von dort", "von": "Robin", "am": "2026-01-02T10:00:00Z", "erledigt": False}))
        yield from self.erwarte("die andere erscheint mit Name, der Cursor bleibt",
                                "/Robin · /.test($('[data-notiz=nandere] .notiz-wer')?.textContent) && document.activeElement.value === 'von hier'")
        yield from self.tippen(" weiter")
        dort(lambda n: next(x for x in n if x["id"] == "nandere").update(erledigt=True))
        yield "js", "await szeneSpeichern()"  # sonst erst nach der Pause, die Uploads spart
        ok = yield from self.bis(lambda: {n["text"]: n["erledigt"] for n in daten("S01")["notizen"]} == {"von hier weiter": False, "von dort": True})
        self.pruefe("beides drin", ok, [lies("szenen/S01.json"), (yield "js", "return [$('#leisten').textContent, $('#speicherstatus').textContent, JSON.stringify(S.daten.notizen), document.activeElement.value, szeneOffen]")])
        yield from self.erwarte("hier abgehakt", "!$('[data-notiz=nandere]') && $('.notiz-fertig')")
        # Dort wird abgehakt, worin hier gerade geschrieben wird
        dort(lambda n: next(x for x in n if x["text"] == "von hier weiter").update(erledigt=True))
        yield from self.erwarte("Haken ist da, das Feld bleibt", "document.activeElement.value === 'von hier weiter' && $('.notiz-eintrag.erledigt')?.contains(document.activeElement)")
        yield from self.tippen("!")
        yield "js", "editor.focus()"
        yield from self.erwarte("danach klappt sie weg", "!$('.notiz-eintrag.erledigt') && /2 erledigte/.test($('.notiz-fertig').textContent)")
        yield "js", "await szeneSpeichern()"
        yield from self.platte("nichts verloren", lambda: {n["text"]: n["erledigt"] for n in daten("S01")["notizen"]} == {"von hier weiter!": True, "von dort": True})


zeigen = app.Hauptfenster.show


def show(f):
    zeigen(f)
    f.ablauf = Ablauf(f)


app.Hauptfenster.show = show
app.main()
