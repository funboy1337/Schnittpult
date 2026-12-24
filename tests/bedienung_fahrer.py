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
from PySide6.QtCore import QTimer, Qt  # noqa: E402
from PySide6.QtGui import QAction  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402

server, abgleich = app.server, app.abgleich
abgleich.MELDE_ABSTAND = 0.3  # sonst sehen sich zwei Geräte erst nach einer halben Minute
W = Path(projekt)
K1, K2, K3 = "01-zutaten.md", "02-teig.md", "03-backen.md"


def lies(rel):
    try:
        return (W / rel).read_text("utf-8")
    except OSError:
        return ""


def daten(sid):
    return json.loads(lies(f"szenen/{sid}.json") or "null")


def bild_der_platte():
    return {p.relative_to(W).as_posix(): p.read_bytes() for o in ("skript", "szenen", "material") for p in sorted((W / o).rglob("*")) if p.is_file()}


class Ablauf:
    def __init__(self, f):
        self.f = f
        self.g = self.alles()
        self.weiter(None)

    def alles(self):
        yield from self.bis_js("typeof PK !== 'undefined' && S.akt && !!S.daten")
        yield "js", ("window.fehler = []; addEventListener('error', (e) => fehler.push(e.message));"
                     "addEventListener('unhandledrejection', (e) => fehler.push(String(e.reason && e.reason.stack || e.reason)))")
        yield from getattr(self, fall)()
        self.pruefe("keine Fehler im Skript der Seite", *(lambda x: (not x, x))((yield "js", "return fehler")))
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
        if art == "js":
            def fertig(ok, w):
                if not ok:
                    self.pruefe("JavaScript", False, f"{rest[0]} -> {w}")
                self.weiter(w if ok else None)
            self.f.js_warten(f"(async()=>{{{rest[0]}}})()", fertig, 20)
        else:
            QTimer.singleShot(int(rest[0] * 1000), lambda: self.weiter(None))

    # ---- Bausteine
    def pruefe(self, was, ok, info=""):
        print(json.dumps({"was": was, "ok": bool(ok), "info": str(info)[:3000]}), flush=True)

    def bis(self, fn, frist=15):
        ende = time.monotonic() + frist
        while not fn():
            if time.monotonic() > ende:
                return False
            yield "warte", 0.05
        return True

    def bis_js(self, code, frist=20):
        ende = time.monotonic() + frist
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
        for _ in range(6):
            B.live.pruefen()
            yield "warte", 0.3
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
        for _ in range(3):
            B.live.pruefen()
            yield "warte", 0.3
        yield from self.cursor("Mehr braucht es nicht")
        yield from self.tippen("HIER ")
        yield "js", "clearTimeout(speicherTimer)"
        B.papierkorb.kapitel_loeschen(K1)
        yield from self.erwarte("Kapitel: wer es gelöscht hat", "/Robin hat dieses Kapitel gelöscht/.test($('#leisten').textContent)")
        yield "js", "$('[data-leiste=anlegen]').click()"
        yield from self.platte("Kapitel samt Szenendaten und eigenem Text wieder da", lambda: "HIER Mehr" in lies(f"skript/{K1}") and daten("S01") and daten("S03"))
        self.pruefe("keine Szenendaten ohne Text", not app.server.Handler.projekt.papierkorb.liste()["reste"])


zeigen = app.Hauptfenster.show


def show(f):
    zeigen(f)
    f.ablauf = Ablauf(f)


app.Hauptfenster.show = show
app.main()
