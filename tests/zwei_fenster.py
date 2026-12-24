"""Zwei echte Programmfenster auf zwei Projektordnern, dazwischen ein nachgeahmter Cloud-Dienst mit Verzögerung.

    python3 tests/zwei_fenster.py [Ausgabeordner]        (braucht eine grafische Sitzung, dauert etwa vier Minuten)

Der nachgeahmte Dienst ist absichtlich unfreundlich: Wer zuletzt hochlädt, überschreibt den anderen, und jede zweite
Datei kommt in zwei Hälften an. Trotzdem darf kein getippter Satz verloren gehen.
"""
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

HIER = Path(__file__).resolve().parent
VERZUG = 1.0  # Sekunden von Ordner zu Ordner


class Wolke(threading.Thread):
    def __init__(self, ordner):
        super().__init__(daemon=True)
        self.o = [{"p": p, "da": {}, "kennt": {}, "hoch": {}, "runter": {}} for p in ordner]
        self.stand, self.ankunft, self.schreiben, self.n, self.halt, self.pause = {}, [], [0, 0], 0, False, False
        for o in self.o:
            o["da"] = {r: self.h(b) for r, b in self.dateien(o["p"]).items()}

    @staticmethod
    def h(b):
        return hashlib.sha1(b).hexdigest()

    @staticmethod
    def dateien(p):
        aus = {}
        for m in ("projekt.json", "skript/*.md", "szenen/*.json", "anwesenheit/*.json", "papierkorb/*/*"):
            for f in p.glob(m):
                if not f.name.startswith("."):
                    try:
                        aus[f.relative_to(p).as_posix()] = f.read_bytes()
                    except OSError:
                        pass
        return aus

    def run(self):
        while not self.halt:
            time.sleep(0.05)
            if self.pause:
                continue
            for i, o in enumerate(self.o):
                jetzt, lokal = time.time(), self.dateien(o["p"])
                for r, b in lokal.items():
                    if self.h(b) != o["da"].get(r):
                        if jetzt >= o["hoch"].setdefault(r, jetzt + VERZUG / 2):
                            self.stand[r] = (self.stand.get(r, (0,))[0] + 1, b)
                            o["kennt"][r], o["da"][r] = self.stand[r][0], self.h(b)
                            del o["hoch"][r]
                            if r.startswith(("skript", "szenen")):
                                self.schreiben[i] += 1
                for r in [r for r in o["da"] if r not in lokal]:
                    del o["da"][r]
                    self.stand[r] = (self.stand.get(r, (0,))[0] + 1, None)
                    o["kennt"][r] = self.stand[r][0]
                for r, (v, b) in list(self.stand.items()):
                    if v > o["kennt"].get(r, 0) and r not in o["hoch"] and jetzt >= o["runter"].setdefault(r, jetzt + VERZUG / 2):
                        del o["runter"][r]
                        o["kennt"][r] = v
                        if b is None:
                            (o["p"] / r).unlink(missing_ok=True)
                            o["da"].pop(r, None)
                        elif o["da"].get(r) != self.h(b):
                            self.bringen(i, o["p"] / r, b)
                            o["da"][r] = self.h(b)

    def bringen(self, i, ziel, b):
        ziel.parent.mkdir(parents=True, exist_ok=True)
        self.n += 1
        if self.n % 2:
            with open(ziel, "wb") as f:
                f.write(b[:len(b) // 2])
                f.flush()
                time.sleep(0.1)
                f.write(b[len(b) // 2:])
        else:
            t = ziel.with_name("." + ziel.name + ".laden")
            t.write_bytes(b)
            os.replace(t, ziel)
        self.ankunft.append((i, ziel.name, time.time() * 1000))


class Fenster:
    def __init__(self, projekt, privat, name):
        umg = {**os.environ}
        umg.pop("SCHNITTPULT_SELBSTTEST", None)
        for n in ("XDG_CONFIG_HOME", "XDG_DATA_HOME", "XDG_CACHE_HOME", "APPDATA", "LOCALAPPDATA"):
            umg[n] = str(privat / n)
        k = privat / "XDG_CONFIG_HOME" / "schnittpult"
        k.mkdir(parents=True)
        if name is not None:
            (k / "live.json").write_text(json.dumps({"an": True, "name": name}), "utf-8")
        self.p = subprocess.Popen([sys.executable, str(HIER / "fenster_fahrer.py"), str(projekt)], env=umg, text=True,
                                  stdin=subprocess.PIPE, stdout=subprocess.PIPE, encoding="utf-8")

    def __call__(self, **b):
        self.p.stdin.write(json.dumps(b) + "\n")
        self.p.stdin.flush()
        for z in self.p.stdout:
            if z.startswith("@"):
                return json.loads(z[1:])
        raise RuntimeError("Fenster beendet")

    def js(self, code):
        r = self(js=code)
        if not r["ok"]:
            raise RuntimeError(f"{r['w']} in {code[:80]}")
        return r["w"]

    def bis(self, code, frist=12):
        ende = time.time() + frist
        while time.time() < ende:
            if w := self.js("return " + code):
                return w
            time.sleep(0.05)
        return None


MESSEN = """if (!window.__z) { window.__z = [];
  const s = stueckeAnwenden, p = panelAngleichen;
  stueckeAnwenden = (...a) => { s(...a); if (a[0].length) __z.push([S.akt, Date.now()]); };
  panelAngleichen = (...a) => { p(...a); if (a[0]) __z.push([S.daten.id + ".json", Date.now()]); }; }"""


def main():
    aus = Path(sys.argv[1] if len(sys.argv) > 1 else tempfile.mkdtemp(prefix="zwei-fenster-"))
    aus.mkdir(parents=True, exist_ok=True)
    arbeit = Path(tempfile.mkdtemp(prefix="sp-zwei-"))
    ordner = [arbeit / "a" / "Brot", arbeit / "b" / "Brot"]
    for o in ordner:
        shutil.copytree(HIER.parent / "beispielprojekt", o, ignore=shutil.ignore_patterns(".cache", "anwesenheit"))
    fehler = []

    def pruefe(name, ok, info=""):
        print(f"{'OK    ' if ok else 'FEHLER'} {name} {info}", flush=True)
        if not ok:
            fehler.append(name)

    wolke = Wolke(ordner)
    wolke.start()
    A, B = Fenster(ordner[0], arbeit / "pa", "Kim"), Fenster(ordner[1], arbeit / "pb", None)
    kap = "01-zutaten.md"
    try:
        for f in (A, B):
            assert f.bis("window.SP && S.daten && L.lage", 40), "Fenster lädt nicht"
            f.js(MESSEN)
        # Anzeigename: einmal fragen, nichts vorgeben
        pruefe("Namensfrage erscheint ohne Vorgabe", B.bis("$('#dialog').open && $('#dialog input[name=name]').value === ''") is True)
        B.js("const f=$('#dialog-inhalt'); f.name.value='Person A'; $('button[value=ok]', f).click()")
        pruefe("Keine Namensfrage, wenn schon beantwortet", A.js("return !$('#dialog').open"))
        for f in (A, B):
            f.js(f"await kapitelOeffnen('{kap}')")
        A.bis("L.lage.anwesend.length", 40)

        # 1) beide tippen im selben Kapitel, an verschiedenen Stellen
        ans_ende = "const s={}; const p=editor.value.indexOf(s)+s.length; editor.focus(); editor.setSelectionRange(p,p)"
        zeilen = A.js("return editor.value.split('\\n').filter(z=>/^OFF:/.test(z))")
        oben, unten = zeilen[0], zeilen[-1]
        A.js(ans_ende.format(json.dumps(oben)))
        B.js(ans_ende.format(json.dumps(unten)))
        wolke.schreiben = [0, 0]
        beginn, getippt = time.time(), ["", ""]

        def tippen(i, f, wort):  # anderthalb Minuten am Stück, damit Fremdes mitten ins Tippen kommt
            n = 0
            while time.time() - beginn < 95:
                for z in f" {wort}{n}":
                    f(tippen=z)
                    time.sleep(0.07)
                getippt[i] += f" {wort}{n}"
                n += 1
        faeden = [threading.Thread(target=tippen, args=x) for x in ((0, A, "links"), (1, B, "rechts"))]
        for x in faeden:
            x.start()
        for x in faeden:
            x.join()
        ta, tb = getippt
        wann = [f.js("return __z.length") for f in (A, B)]
        dauer = time.time() - beginn
        hoch = list(wolke.schreiben)
        pruefe("Cursor bleibt am eigenen Satz", A.js("const p=editor.selectionStart; return editor.value.slice(0,p).endsWith(%s)" % json.dumps(ta))
               and B.js("const p=editor.selectionStart; return editor.value.slice(0,p).endsWith(%s)" % json.dumps(tb)))
        pruefe("Fremder Text kam während des Tippens an", min(wann) >= 1, str(wann))
        ende = time.time() + 90  # gespeichert wird nur etwa alle 20 s, und es kann einmal hin und her gehen
        while True:
            time.sleep(5)
            da, db = A.js("return editor.value"), B.js("return editor.value")
            ruhig = not any(f.js("return kapitelOffen()") for f in (A, B)) and all((o / "skript" / kap).read_text("utf-8") == da for o in ordner)
            if da == db and ruhig or time.time() > ende:
                break
        pruefe("Beide Fenster zeigen denselben Text", da == db)
        pruefe("Kein Zeichen verloren", oben + ta in da and unten + tb in da)
        pruefe("Beide Dateien gleich", (ordner[0] / "skript" / kap).read_bytes() == (ordner[1] / "skript" / kap).read_bytes())
        pruefe("Keine Nachfrage", not A.js("return !!L.konflikt") and not B.js("return !!L.konflikt"))
        print(f"       {dauer:.0f} s getippt, Uploads Skript/Szenen: {hoch[0]} und {hoch[1]}")
        A(bild=str(aus / "1-a.png")); B(bild=str(aus / "1-b.png"))

        # 2) Rückgängig nimmt nur Eigenes zurück
        for _ in range(400):
            if not A.js("return verlauf.zurueck.length"):
                break
            A(taste="Key_Z", mit="ControlModifier")
        t = A.js("return editor.value")
        pruefe("Rückgängig: eigener Text weg, fremder bleibt", "links" not in t and unten + tb in t)
        for _ in range(400):
            if not A.js("return verlauf.vor.length"):
                break
            A(taste="Key_Y", mit="ControlModifier")
        pruefe("Wiederholen stellt ihn her", A.js("return editor.value") == da)

        # 3) Anwesenheit
        w = A.bis("$('#kapitelliste .wer')?.textContent", 45)
        pruefe("Kapitelliste zeigt den anderen", w and w.startswith("Person A "), str(w))
        w = B.bis("$('.sp-wer').textContent || $('#szenenliste .wer')?.textContent", 45)
        pruefe("Szene zeigt den anderen", w and w.startswith("Kim "), str(w))
        A(bild=str(aus / "2-anwesend.png"))

        # 4) Auswahl und Scrollstand, wenn oben etwas eingefügt wird
        wolke.pause = True
        p = ordner[1] / "skript" / kap
        B.js("editor.blur(); editor.scrollTop=0")
        time.sleep(2)
        B.js("editor.focus({preventScroll:true}); const p=editor.value.indexOf(%s); editor.setSelectionRange(p+5,p+20,'backward'); zeileZeigen(p); await warte(300);"
             "window.__y = yVon(editor.selectionStart)-editor.scrollTop" % json.dumps(unten))
        alt = p.read_text("utf-8")
        p.write_text(alt.replace("\n", "\n" + "Fremde Zeile davor\n" * 12, 1), "utf-8")
        ok = B.bis("editor.value.includes('Fremde Zeile')")
        r = B.js("await warte(300); return [editor.value.slice(editor.selectionStart,editor.selectionEnd), editor.selectionDirection, "
                 "Math.round(yVon(editor.selectionStart)-editor.scrollTop-window.__y)]")
        pruefe("Auswahl und Bildausschnitt bleiben", ok and r == [unten[5:20], "backward", 0], str(r))
        wolke.pause = False
        time.sleep(3)

        # 5) Szene: Video läuft weiter, Notiz wird gerade getippt, anderes Feld kommt von außen
        for f in (A, B):
            f.js("await kapitelOeffnen('%s','S01'); await warte(600)" % kap)
        A.js("await playerOeffnen(S.daten.clips.find(c=>!istBild(c.pfad)).id)")
        v = "$('.player video', panel)"
        A.bis(f"{v}.readyState >= 2", 60)
        A.js(f"window.__v={v}; __v.muted=true; __v.loop=true; __v.currentTime=1; await __v.play(); const n=$('.notiz',panel); n.focus(); n.setSelectionRange(n.value.length,n.value.length)")
        A(tippen=" Halber Sa")
        B.js("$('.statusleiste button:last-of-type',panel).click(); S.daten.clips.push({id:'cfremd',pfad:'material/neu.mp4',art:'bearbeitet',version:9,kommentare:[{id:'k1',t:1,text:'Fremder Kommentar'}]}); szeneGeaendert(true)")
        ok = A.bis("panel.textContent.includes('Fremder Kommentar')", 40)
        A(tippen="tz")
        r = A.js(f"return {{gleich: window.__v==={v}, laeuft: !__v.paused, zeit: __v.currentTime, notiz: $('.notiz',panel).value, fokus: document.activeElement.className, status: S.daten.status}}")
        pruefe("Video läuft weiter, Notizfeld bleibt", ok and r["gleich"] and r["laeuft"] and r["notiz"].endswith(" Halber Satz") and "notiz" in r["fokus"], str(r))
        ok = B.bis("$('.notiz',panel).value.endsWith(' Halber Satz')", 45)
        time.sleep(5)
        a, b = (json.loads((o / "szenen" / "S01.json").read_text("utf-8")) for o in ordner)
        pruefe("Szene auf beiden Seiten gleich, beides drin", ok and a == b and a["notiz"].endswith(" Halber Satz") and any(c["id"] == "cfremd" for c in a["clips"]))
        A(bild=str(aus / "3-szene.png"))
        A.js("__v.pause()")

        # 5b) Rückgängig im Notizfeld lässt den Editor in Ruhe
        B.js("editor.focus(); const p=editor.value.length; editor.setSelectionRange(p,p)")
        B(tippen="Nachsatz")
        time.sleep(1)  # das Szenenpanel folgt dem Cursor
        B.js("const n=$('.notiz',panel); n.focus(); n.setSelectionRange(0,0)")
        B(tippen="xy")
        text = B.js("return editor.value")
        for _ in range(4):
            B(menue="Rückgängig")
            time.sleep(0.2)
        r = B.js("return [editor.value, $('.notiz',panel).value, S.daten.notiz, document.activeElement.className]")
        pruefe("Rückgängig im Notizfeld trifft nur die Notiz", r[0] == text and not r[1].startswith("x") and r[1] == r[2] and "notiz" in r[3],
               str([r[0] == text, r[1][:12], r[3]]))

        # 5c) Übersicht, Lesansicht und Einstellungen
        A.js("await zeigeAnsicht('uebersicht'); await warte(400); await zeigeAnsicht('einstellungen'); $('#e-titel').value='Titel von Kim'; $('#e-titel').dispatchEvent(new Event('input',{bubbles:true}))")
        pj = ordner[0] / "projekt.json"
        k = json.loads(pj.read_text("utf-8"))
        pj.write_text(json.dumps({**k, "woerter_pro_minute": 111}, ensure_ascii=False, indent=2), "utf-8")
        A.bis("S.konfig.woerter_pro_minute === 111")
        pruefe("Begonnene Einstellungen bleiben stehen", A.js("return $('#e-titel').value") == "Titel von Kim")
        A.js("$('#e-speichern').click(); await warte(1000)")
        k = json.loads(pj.read_text("utf-8"))
        pruefe("Einstellungen zusammengeführt", (k["titel"], k["woerter_pro_minute"]) == ("Titel von Kim", 111), str((k["titel"], k["woerter_pro_minute"])))
        A.js("await zeigeAnsicht('uebersicht'); await warte(400)")
        q = ordner[0] / "szenen" / "S05.json"
        q.write_text(json.dumps({**json.loads(q.read_text("utf-8")), "raster": [{"id": f"r{i}", "clip": "", "werte": {}} for i in range(77)]}), "utf-8")
        pruefe("Übersicht frischt sich auf", A.bis("$('#ansicht-uebersicht').textContent.includes('77')"))
        A.js("await zeigeAnsicht('skript'); modusSetzen('lesen'); await warte(400)")
        z = ordner[0] / "skript" / kap
        z.write_text(z.read_text("utf-8") + "\nNur gelesen\n", "utf-8")
        pruefe("Lesansicht frischt sich auf", A.bis("lesen.textContent.includes('Nur gelesen')"))
        A.js("modusSetzen('edit'); await warte(300)")

        # 5d) Konfliktkopie
        kopie = ordner[0] / "skript" / "02-teig (conflicted copy 2026-01-02 101010).md"
        kopie.write_text((ordner[0] / "skript" / "02-teig.md").read_text("utf-8") + "\nNur in der Kopie\n", "utf-8")
        ok = A.bis("$('#leisten').textContent.includes('Konfliktkopie')")
        pruefe("Konfliktkopie gemeldet und kein Kapitel", ok and not A.js("return $('#kapitelliste').innerHTML.includes('conflicted')"))
        A.js("$('#leisten [data-leiste=kopie]').click()")
        A.bis("$('#dialog').open")
        A(bild=str(aus / "3-kopie.png"))
        A.js("$('#dialog button[value=ok]').click(); await warte(1000)")
        pruefe("Kopie zusammengeführt und aufgehoben", "Nur in der Kopie" in (ordner[0] / "skript" / "02-teig.md").read_text("utf-8")
               and (ordner[0] / "erledigte-kopien" / kopie.name).exists())
        time.sleep(4)

        # 6) Echte Überschneidung: nachfragen, beide Fassungen zeigen, nichts verlieren
        for f, w in ((A, "AAA"), (B, "BBB")):
            f.js("editor.focus(); const p=editor.value.indexOf('# ')+2; editor.setSelectionRange(p,p)")
            f(tippen=w)
        C = None
        ende = time.time() + 45
        while time.time() < ende and not C:
            C = next((f for f in (A, B) if f.js("return !!L.konflikt")), None)
        pruefe("Überschneidung wird gemeldet", C is not None)
        if C:
            C(menue="speichern")
            t = C.bis("$('#dialog').open && $('#dialog').textContent")
            C(bild=str(aus / "4-ueberschneidung.png"))
            pruefe("Dialog zeigt beide Fassungen", t and "AAA" in t and "BBB" in t)
            C.js("$$('#dialog input[value=beide]').forEach(x=>x.checked=true); $('#dialog button[value=ok]').click()")
            C.bis("!L.konflikt")
            time.sleep(6)
            for f in (A, B):  # die andere Seite kann dieselbe Frage haben, wenn beide gleichzeitig gespeichert haben
                if f.js("return !!L.konflikt"):
                    f(menue="speichern")
                    f.bis("$('#dialog').open")
                    f.js("$$('#dialog input[value=beide], #dialog input[value=fremd]').forEach(x=>x.checked=true); $('#dialog button[value=ok]').click()")
            time.sleep(8)
            da, db = A.js("return editor.value"), B.js("return editor.value")
            pruefe("Danach beide gleich, beide Fassungen drin", da == db and "AAA" in da and "BBB" in da, repr(da[:60]))
            pruefe("Eigene Fassung gesichert", any(list((arbeit / x).rglob("sicherungen/*/20*")) for x in ("pa", "pb")))

        # 7) Kapitel neu, umbenannt, gelöscht
        wolke.pause = True
        s = ordner[0] / "skript"
        (s / "09-neu.md").write_text("# Ganz neu\n\nText\n", "utf-8")
        pruefe("Neues Kapitel erscheint", A.bis("$('#kapitelliste').textContent.includes('Ganz neu')"))
        os.replace(s / kap, s / "01-umbenannt.md")
        pruefe("Umbenanntes Kapitel bleibt offen", A.bis("S.akt==='01-umbenannt.md'"))
        A.js("await kapitelOeffnen('09-neu.md')")
        (s / "09-neu.md").unlink()
        pruefe("Gelöschtes offenes Kapitel: Text bleibt, Hinweis", A.bis("L.weg && editor.value.includes('Ganz neu') && $('#leisten').textContent.includes('gelöscht')"))
        A(bild=str(aus / "5-geloescht.png"))

        # 8) Schalter aus: wie 1.2.0
        A.js("$('#leisten [data-leiste=schliessen]').click(); await warte(800); await liveSetzen({an:false})")
        n = A.js("return S.akt")
        (s / n).write_text((s / n).read_text("utf-8") + "\nvon außen\n", "utf-8")
        time.sleep(2)
        pruefe("Aus: fremde Änderung erscheint nicht", not A.js("return editor.value.includes('von außen')"))
        pruefe("Aus: Anwesenheitsdatei weg", not list((ordner[0] / "anwesenheit").glob("*.json")) or len(list((ordner[0] / "anwesenheit").glob("*.json"))) == 1)
        A.js("await liveSetzen({an:true})")
        pruefe("Wieder an: fremde Änderung kommt nach", A.bis("editor.value.includes('von außen')"))

        # Verzögerung zwischen Ankunft der Datei und Anzeige
        zeiten = []
        for i, f in enumerate((A, B)):
            for name, t in f.js("return __z"):
                an = [x for j, n, x in wolke.ankunft if j == i and n == name and x <= t]
                if an and t - an[-1] < 5000:
                    zeiten.append(t - an[-1])
        zeiten.sort()
        if zeiten:
            print(f"       Ankunft bis Anzeige: {len(zeiten)} Messungen, Median {zeiten[len(zeiten) // 2]:.0f} ms, höchstens {zeiten[-1]:.0f} ms")
        pruefe("Anzeige etwa innerhalb einer Sekunde", zeiten and zeiten[int(len(zeiten) * .9)] < 1200)

        # 9) Papierkorb, Notizen, Formatierung und Kapitelreihenfolge über die Cloud
        def stand(i):  # Szenendaten nach Inhalt, ohne die Reihenfolge der Felder
            return {p.name: json.loads(p.read_bytes()) if p.suffix == ".json" else p.read_bytes() for o in ("skript", "szenen") for p in (ordner[i] / o).glob("*.*")
                    if not p.name.startswith(".")}

        def gleich(frist=60):
            ende = time.time() + frist
            while time.time() < ende:
                try:
                    if stand(0) == stand(1):
                        return True
                except (OSError, ValueError):
                    pass
                time.sleep(0.2)
            return False
        wolke.pause = False
        pruefe("Cloud läuft wieder, beide Ordner gleich", gleich())
        for f in (A, B):
            f.js("await zeigeAnsicht('skript'); modusSetzen('edit'); await kapitelOeffnen('03-backen.md'); springeZuSzene('S06')")
        pruefe("Beide in S06", A.bis("S.daten?.id === 'S06'") and B.bis("S.daten?.id === 'S06'"))
        B.js("const p = editor.value.indexOf('BILD: ') + 6; editor.setSelectionRange(p, p + 12); await notizZurAuswahl();"
             "document.activeElement.value = 'Stimmt das?'; document.activeElement.dispatchEvent(new Event('input', {bubbles: true})); await szeneSpeichern()")
        A.js("$('[data-aktion=notiz-neu]').click(); document.activeElement.value = 'Von A'; document.activeElement.dispatchEvent(new Event('input', {bubbles: true})); await szeneSpeichern()")
        beide = "notizenVon(S.daten).map((n) => n.text).sort().join() === 'Stimmt das?,Von A'"
        pruefe("Gleichzeitig angelegte Notizen: beide bei beiden", A.bis(beide, 60) and B.bis(beide, 60))
        pruefe("Textstelle auch beim anderen unterstrichen", A.bis("!!$('#hintergrund .n-st')"))
        A.js("editor.focus(); const p = editor.value.indexOf('OFF: ') + 5; editor.setSelectionRange(p, p + 8); formatieren('h'); await kapitelSpeichern()")
        pruefe("Markierung kommt an", B.bis("!!$('#hintergrund .f-h')", 60))
        A(bild=str(aus / "6-notizen.png"))
        pruefe("Beide Ordner gleich", gleich())
        vorher = stand(0)

        A.js("szeneLoeschen('S06')")
        if A.bis("$('#dialog').open", 3):  # B hat die Szene offen
            pruefe("Warnung, dass der andere sie offen hat", "Person A hat das gerade offen" in A.js("return $('#dialog').textContent"))
            A.js("$('#dialog button[value=ok]').click()")
        pruefe("Gelöscht: verschwindet beim anderen", A.bis("!S.szenen.some((s) => s.id === 'S06')", 20) and B.bis("!S.szenen.some((s) => s.id === 'S06') && S.daten?.id !== 'S06'", 60))
        pruefe("Papierkorb zeigt sie dort, mit Namen", B.bis("PK.liste.eintraege.some((e) => e.art === 'szene' && e.szene !== '' && e.titel.length)", 60))
        pruefe("Beide Ordner gleich", gleich() and "S06.json" not in stand(1))
        B.js("await zeigeAnsicht('papierkorb')")
        pruefe("Papierkorb-Ansicht", B.bis("$('#ansicht-papierkorb').textContent.includes('Im Ofen')"))
        B(bild=str(aus / "7-papierkorb.png"))
        time.sleep(4)  # so lange gilt eine eben verschwundene Datei noch als „kommt gerade an“
        ok = B.js("window.__r = zurueckholen(PK.liste.eintraege.find((e) => e.art === 'szene').id); return !!(await Promise.race([__r, warte(8000)]))")
        pruefe("Zweites Gerät stellt wieder her", ok, B.js("return JSON.stringify([$('#toast').textContent, $('#dialog').open && $('#dialog').textContent, S.akt, editor.readOnly, kapitelOffen(), szeneOffen, $('#leisten').textContent])"))
        pruefe("Wiederhergestellt: auch beim Löschenden wieder da", A.bis("S.szenen.some((s) => s.id === 'S06')", 60))
        time.sleep(25)  # Der Löschende darf sein eigenes Löschen nicht noch einmal durchsetzen
        pruefe("Bleibt da, mit Notizen und Text", gleich() and stand(0) == vorher and stand(1) == vorher, [k for k in vorher if stand(1).get(k) != vorher[k]])

        A.js("await kapitelVerschieben('03-backen.md', -1)")
        r = "$$('#kapitelliste li').map((l) => l.dataset.datei).join()"
        soll = A.js("return " + r)
        pruefe("Kapitelreihenfolge gilt bei beiden", soll.index("03-backen.md") < soll.index("02-teig.md") and B.bis(f"{r} === {json.dumps(soll)}", 60), soll)
    finally:
        wolke.halt = True
        for f in (A, B):
            try:
                f(zu=1)
                f.p.wait(10)
            except (OSError, RuntimeError, subprocess.TimeoutExpired):
                f.p.kill()
        shutil.rmtree(arbeit, ignore_errors=True)
    print("Ergebnis:", "alles in Ordnung" if not fehler else f"{len(fehler)} Fehler: {fehler}", "· Bilder:", aus)
    sys.exit(bool(fehler))


if __name__ == "__main__":
    main()
