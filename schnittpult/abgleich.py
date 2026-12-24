"""Live-Abgleich: Änderungen anderer erscheinen im geöffneten Schnittpult, allein über die Projektdateien.

Es gibt keinen Server und keinen offenen Port. Ein Cloud-Client (oder Syncthing, Netzlaufwerk …) bringt die Dateien auf
den Rechner, hier werden sie nur beobachtet, geprüft und zusammengeführt.

Welche Basis hat eine fremde Fassung?
    Der zuletzt gespeicherte eigene Stand ist nicht unbedingt der letzte gemeinsame: Speichern zwei Leute kurz
    nacheinander, gewinnt im Cloud-Ordner eine Fassung, die den Text der anderen nie gesehen hat. Deshalb merkt sich
    eine „Linie“ pro Datei den letzten gemeinsamen Stand und alle eigenen danach. Basis ist der gemeinsame Stand, außer
    die fremde Fassung enthält nachweislich das meiste von einem eigenen; dann hat der andere ihn gekannt. Im Zweifel
    also der ältere: Das führt höchstens zu einer Nachfrage, der jüngere könnte eigenen Text verlieren.
    Meldet ein anderes Gerät, dass es einen eigenen Stand gesehen hat, gilt der als gemeinsam.
"""
import hashlib
import json
import os
import re
import secrets
import threading
import time
from pathlib import Path

import mischen
import plattform

TAKT = 0.5            # Sekunden zwischen zwei Kontrollen (zusätzlich zur Dateiüberwachung in app.py)
RUHE = 0.15           # so lange muss eine fremde Skriptdatei unverändert sein
VERDACHT = 3.0        # … wenn sie wie abgeschnitten aussieht; ebenso lange darf eine Datei verschwunden sein
AUFGEBEN = 10.0       # so lange wird auf eine kaputte Datei gewartet, bevor man sie überschreiben darf
VOLLKONTROLLE = 30.0  # alles neu lesen, auch wenn Zeit und Größe gleich geblieben sind
MELDE_ABSTAND = 30.0  # höchstens so oft wird die eigene Anwesenheitsdatei geschrieben
SCHREIBT = 90.0       # so lange nach der letzten Meldung heißt es „schreibt hier“
ANWESEND = 600.0      # … und so lange „ist hier“
WARTEN = 20.0         # längste Dauer einer Abfrage ohne Neuigkeiten

GERAET = re.compile(r"[0-9a-f]{16}\.json")


def version_von(text: str) -> str:
    """Aus dem Inhalt, nicht aus dem Datum: Cloud-Clients ändern Zeitstempel auch ohne neue Inhalte."""
    return hashlib.sha1(text.encode("utf-8", "surrogatepass")).hexdigest()[:20]


def entziffern(roh: bytes) -> str:
    """Wie plattform.text_lesen: mit oder ohne BOM, CRLF wird zu LF."""
    return roh.decode("utf-8-sig").replace("\r\n", "\n").replace("\r", "\n")


# ------------------------------------------------------------ Einstellungen dieses Geräts

def konfig_datei() -> Path:
    return plattform.konfig_ordner() / "live.json"


def einstellungen() -> dict:
    try:
        e = json.loads(konfig_datei().read_text("utf-8"))
    except (OSError, ValueError):
        e = {}
    e = e if isinstance(e, dict) else {}
    name = e.get("name")
    if name is None and os.environ.get("SCHNITTPULT_SELBSTTEST"):
        name = ""  # dort darf kein Dialog warten
    return {"an": e.get("an", True) is not False, "name": name, "geraet": e.get("geraet")}


def einstellungen_setzen(**neu) -> dict:
    e = {**einstellungen(), **neu}
    if isinstance(e["name"], str):
        e["name"] = " ".join(e["name"].split())[:40]
    e["geraet"] = e["geraet"] or secrets.token_hex(8)
    p = konfig_datei()
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(e, ensure_ascii=False, indent=2), "utf-8")
    return e


# ------------------------------------------------------------ Konfliktkopien

KOPIE_SICHER = [
    re.compile(r"^(.+?)\.sync-conflict-\d{8}-\d{6}(?:-\w+)?$"),                    # Syncthing
    re.compile(r"^(.+?)[ _]?[(\[][^()\[\]]*(?:conflict|konflikt)[^()\[\]]*[)\]]$", re.I),  # Nextcloud, Dropbox, Seafile …
    re.compile(r"^(.+?)_conflict-\d{8}-\d{6}$", re.I),                            # ältere ownCloud-Clients
]
KOPIE_MIT_ORIGINAL = [
    re.compile(r"^(.+?) ?\(\d+\)$"),         # Google Drive: „Name (1)“
    re.compile(r"^(.+?) \d+$"),              # iCloud: „Name 2“
    re.compile(r"^(.+?)_.+_Conflict$", re.I),  # Synology Drive
]


def kopie_von(stamm: str, staemme, gleicher_inhalt=lambda original: False) -> str | None:
    """Name (ohne Endung) der Datei, von der diese eine Konfliktkopie ist, sonst None.

    OneDrive hängt nur „-RECHNERNAME“ an, das kann auch ein gewollter Name sein. Darum entscheidet dort
    gleicher_inhalt(original): Szenen- und Clip-IDs gibt es in einem Projekt nur einmal.
    """
    for m in KOPIE_SICHER:
        if t := m.match(stamm):
            return t[1]
    for m in KOPIE_MIT_ORIGINAL:
        if (t := m.match(stamm)) and t[1] in staemme:
            return t[1]
    for o in sorted(staemme, key=len, reverse=True):
        if stamm.startswith(o + "-") and re.search("[A-Z]", stamm[len(o):]) and gleicher_inhalt(o):
            return o
    return None


SZENEN_ID = re.compile(r"^\s*:::\s*szene\s+([A-Za-z0-9][A-Za-z0-9_\-]*)", re.I | re.M)


def _ids(art: str, text: str) -> set:
    if art == "kapitel":
        return set(SZENEN_ID.findall(text))
    d = json.loads(text)
    return {e.get("id") for liste in ("clips", "raster") for e in d.get(liste) or [] if isinstance(e, dict)}


def szene_normal(d: dict) -> dict:
    """Nur was in die Datei gehört, mit allen Standardfeldern."""
    aus = {"status": "geplant", "notiz": "", "clips": [], "raster": []}
    aus.update({k: v for k, v in d.items() if not k.startswith("_") and k not in ("id", "version")})
    aus["clips"] = [{k: v for k, v in c.items() if not k.startswith("_")} for c in aus["clips"]]
    return aus


def offene_notizen(d: dict) -> list[dict]:
    """Ohne das alte Feld „notiz“"""
    liste = d.get("notizen")
    return [n for n in liste if isinstance(n, dict) and not n.get("erledigt") and str(n.get("text") or "").strip()] \
        if isinstance(liste, list) else []


def szene_kurz(d: dict) -> dict:
    """Was Listen und Farben in der Oberfläche brauchen"""
    offen = offene_notizen(d)
    return {"status": d.get("status", "geplant"), "clips": len(d.get("clips") or []),
            "notizen": len(offen) + bool(str(d.get("notiz") or "").strip()),
            "stellen": [{"id": n.get("id"), **n["stelle"]} for n in offen if isinstance(n.get("stelle"), dict)]}


class Linie:
    """Letzter gemeinsamer Stand und die eigenen Stände danach (Versionen)."""
    def __init__(self, gemeinsam: str):
        self.gemeinsam, self.eigene = gemeinsam, []
        self.beantwortet: dict[str, int] = {}

    @property
    def stand(self):
        return self.eigene[-1] if self.eigene else self.gemeinsam

    def ab(self, version):
        """Die Oberfläche arbeitet auf diesem Stand weiter."""
        if version != self.gemeinsam and version not in self.eigene:
            self.gemeinsam, self.eigene = version, []
            self.beantwortet.clear()

    def gesehen(self, version):
        """Ein anderes Gerät kennt diesen eigenen Stand."""
        if version in self.eigene:
            i = self.eigene.index(version)
            self.gemeinsam, self.eigene = version, self.eigene[i + 1:]

    def gespeichert(self, version):
        if version != self.stand:
            self.eigene.append(version)
            if len(self.eigene) > 60:  # ausdünnen, aber Anfang und Ende behalten
                del self.eigene[5:-5:2]


class Abgleich:
    def __init__(self, projekt, daten: Path | None = None, uhr=time.monotonic):
        self.P, self.uhr = projekt, uhr
        self.wurzel = projekt.wurzel
        self.lock = projekt.lock
        self.neues = threading.Condition(self.lock)
        self.entwurf_lock = threading.RLock()
        kennung = hashlib.sha1(str(self.wurzel).encode("utf-8", "surrogatepass")).hexdigest()[:16]
        daten = daten or plattform.daten_ordner()
        self.gedaechtnis = daten / "verlauf" / kennung
        self.sicherungen = daten / "sicherungen" / (re.sub(r"[^\w\-]+", "_", self.wurzel.name)[:40] + "-" + kennung[:6])
        self.e = einstellungen()
        if not self.e["geraet"]:
            try:
                self.e = einstellungen_setzen()
            except OSError:
                self.e["geraet"] = secrets.token_hex(8)
        self.nr = 1
        self.stand: dict[str, dict] = {}      # rel -> {sig, version, text}: geprüft und übernommen
        self.unfertig: dict[str, dict] = {}   # rel -> {marke, seit, kaputt}
        self.fort: dict[str, float] = {}      # rel -> seit wann verschwunden
        self.geloescht: dict[str, tuple] = {}  # rel -> (wann, Text)
        self.neu_seit: dict[str, float] = {}
        self.umbenannt: dict[str, str] = {}
        self.kopien: dict[str, str] = {}      # rel der Kopie -> rel des Originals
        self.linien: dict[str, Linie] = {}
        self.ueberschneidung: dict[str, str] = {}  # nicht geöffnete Datei -> fremde Version, die auf eine Entscheidung wartet
        self.texte: dict[str, str] = {}
        self.verlauf: dict[str, list] = {}    # rel -> [[version, "f"remd | "e"igen], …]
        self.gesichert: set = set()
        self.hinweise: list[dict] = []
        self.offen = {"kapitel": None, "szene": None}
        self.getippt = -1e9
        # Anwesenheit
        self.sitzung = secrets.token_hex(4)
        self.geraete: dict[str, dict] = {}    # id -> {roh, gesehen (eigene Uhr) | None, d}
        self.kennt: list[str] = []
        self.gemeldet, self.gemeldet_um = None, -1e9
        self.zaehler = 0
        self.fremd_gesehen: dict[str, str] = {}
        self.anwesend_alt = []
        self.papierkorb: list = []            # Einträge mit Änderungszeit
        self.voll_um = -1e9
        self.wecker = threading.Event()
        self.ende = self.abgemeldet = False
        self.faden = None
        if self.e["an"]:
            self.pruefen(erstmals=True)
            self.entwuerfe_retten()

    @property
    def an(self) -> bool:
        return self.e["an"] and not self.ende

    # ------------------------------------------------------------ Überwachung
    def starten(self):
        self.faden = threading.Thread(target=self._laufen, daemon=True, name="abgleich")
        self.faden.start()
        return self

    def anstossen(self):
        """Die Dateiüberwachung hat etwas bemerkt: sofort nachsehen statt auf den Takt zu warten."""
        self.wecker.set()

    def beenden(self):
        with self.lock:
            if self.ende:
                return
            self.ende = True
            self.neues.notify_all()
            self._abmelden()
        self.wecker.set()

    def _laufen(self):
        while not self.ende:
            self.wecker.wait(RUHE / 2 if self.unfertig else TAKT)
            self.wecker.clear()
            if not self.an:
                continue
            try:
                self.pruefen()
            except Exception as e:  # ein unlesbarer Ordner (Netzlaufwerk weg …) darf die Überwachung nicht beenden
                if os.environ.get("SCHNITTPULT_LOG"):
                    print("[abgleich]", repr(e))

    def einstellen(self, **neu):
        with self.lock:
            vorher = self.an
            self.e = einstellungen_setzen(**neu)
            if self.an and not vorher:
                self.linien.clear()
                self.stand.clear()
                self.pruefen(erstmals=True)
            elif vorher and not self.an:
                self._abmelden()
            self._neu()
        self.wecker.set()
        return self.e

    def _neu(self):
        self.nr += 1
        self.neues.notify_all()

    @staticmethod
    def art(rel: str) -> str:
        return "kapitel" if rel.startswith("skript/") else "szene" if rel.startswith("szenen/") else "projekt"

    def _auflisten(self) -> dict[str, tuple]:
        aus = {}
        for ordner, endung in (("", ".json"), ("skript", ".md"), ("szenen", ".json")):
            try:
                with os.scandir(self.wurzel / ordner) as eintraege:
                    for e in eintraege:
                        if not e.name.endswith(endung) or e.name.startswith(".") or (not ordner and not e.name.startswith("projekt")):
                            continue
                        if e.is_file():
                            st = e.stat()
                            aus[f"{ordner}/{e.name}" if ordner else e.name] = (st.st_mtime_ns, st.st_size, st.st_ctime_ns)
            except FileNotFoundError:
                pass
        return aus

    def pruefen(self, erstmals=False):
        """Eine Runde: Dateien ansehen, Fertiges übernehmen, geschlossene Dateien zusammenführen."""
        with self.lock:
            jetzt = self.uhr()
            dateien = self._auflisten()
            voll = jetzt - self.voll_um > VOLLKONTROLLE
            if voll:
                self.voll_um = jetzt
            geaendert = False
            for rel, sig in dateien.items():
                self.fort.pop(rel, None)
                if voll or rel in self.unfertig or rel not in self.stand or self.stand[rel]["sig"] != sig:
                    geaendert |= self._ansehen(rel, sig, erstmals)
            for rel in [r for r in self.stand if r not in dateien]:
                if jetzt - self.fort.setdefault(rel, jetzt) >= VERDACHT:  # sonst: wird wohl gerade ersetzt
                    self.geloescht[rel] = (jetzt, self.stand.pop(rel)["text"])
                    self.neu_seit.pop(rel, None)
                    del self.fort[rel]
                    geaendert = True
                    if rel.startswith("szenen/") and self.P.papierkorb.geloescht(Path(rel).stem):
                        self.linien.pop(rel, None)  # eine spätere Szene mit derselben Kennung ist eine andere
            for rel in [r for r in self.unfertig if r not in dateien]:
                del self.unfertig[rel]
            if geaendert:
                self._kopien_suchen()
                self._umbenannt_suchen()
            geaendert |= self._geschlossene()
            geaendert |= self._geraete_lesen(erstmals)
            papierkorb = self.P.papierkorb.kennung()
            anders = papierkorb != self.papierkorb
            self.papierkorb = papierkorb
            geaendert |= self.P.papierkorb.nachsehen(anders) or anders
            self._melden()
            if geaendert and not erstmals:
                self._neu()

    def _ansehen(self, rel, sig, erstmals=False) -> bool:
        """Liest eine Datei und übernimmt sie, wenn sie vollständig wirkt. True, wenn es etwas Neues gibt."""
        jetzt = self.uhr()
        alt = self.stand.get(rel)
        text, frist, kaputt = None, None, True
        try:
            roh = (self.wurzel / rel).read_bytes()
        except OSError:  # gesperrt oder gerade ersetzt
            roh = None
        if roh is not None:
            try:
                text = entziffern(roh)
                if "\0" in text:  # vorab reservierter, noch nicht gefüllter Platz
                    raise ValueError
                if rel.endswith(".json"):
                    if not isinstance(json.loads(text), dict):
                        raise ValueError
                    frist, kaputt = 0, False
                elif roh or not alt:
                    kaputt = False
                    frist = VERDACHT if not roh or (alt and len(text) < len(alt["text"]) and alt["text"].startswith(text)) else RUHE
            except ValueError:
                pass
        if alt and not kaputt and version_von(text) == alt["version"]:
            alt["sig"] = sig
            self.unfertig.pop(rel, None)
            return False
        marke = None if roh is None else hashlib.sha1(roh).hexdigest()
        u = self.unfertig.get(rel)
        if u is None or u["kaputt"] != kaputt or (not kaputt and u["marke"] != marke):
            u = self.unfertig[rel] = {"marke": marke, "seit": jetzt, "kaputt": kaputt}
        if kaputt or (not erstmals and jetzt - u["seit"] < frist):
            return False
        del self.unfertig[rel]
        self._uebernehmen(rel, sig, text, "f")
        if not alt and not erstmals:
            self.neu_seit[rel] = jetzt
        if not erstmals:
            self.fremd_gesehen[rel] = self.stand[rel]["version"]
        return True

    def _uebernehmen(self, rel, sig, text, herkunft):
        v = version_von(text)
        self.stand[rel] = {"sig": sig, "version": v, "text": text}
        self._merken(rel, v, text, herkunft)
        if rel not in self.linien:
            self.linien[rel] = Linie(v)

    def frisch(self, rel) -> dict | None:
        """Der übernommene Stand, nach einem Blick auf die Datei (für Anfragen zwischen zwei Takten)."""
        with self.lock:
            s = self.stand.get(rel)
            try:
                st = (self.wurzel / rel).stat()
            except OSError:
                return s
            sig = (st.st_mtime_ns, st.st_size, st.st_ctime_ns)
            if not s or s["sig"] != sig:
                if self._ansehen(rel, sig):
                    self._kopien_suchen()
                    self._neu()
                    s = self.stand.get(rel)
            return s

    # ------------------------------------------------------------ Verlauf (nur auf diesem Rechner)
    def _ablage(self, rel) -> Path:
        return self.gedaechtnis / re.sub(r"[^\w\-.]+", "_", rel)

    def _merken(self, rel, version, text, herkunft):
        self.texte[version] = text
        v = self._verlauf(rel)
        if v and v[-1][0] == version:
            return
        v.append([version, herkunft])
        weg = [x for x, _ in v[:-40]]
        del v[:-40]
        o = self._ablage(rel)
        try:
            o.mkdir(parents=True, exist_ok=True)
            if not (o / version).exists():
                (o / version).write_text(text, "utf-8", newline="")
            (o / "index.json").write_text(json.dumps(v), "utf-8")
            behalten = {x for x, _ in v}
            for x in weg:
                if x not in behalten:
                    (o / x).unlink(missing_ok=True)
        except OSError:
            pass  # das Gedächtnis hilft nur, es ist nicht nötig
        for x in weg:
            if not any(x in (l.gemeinsam, *l.eigene) for l in self.linien.values()):
                self.texte.pop(x, None)

    def _verlauf(self, rel) -> list:
        if rel not in self.verlauf:
            try:
                self.verlauf[rel] = [list(x) for x in json.loads((self._ablage(rel) / "index.json").read_text("utf-8"))]
            except (OSError, ValueError, TypeError):
                self.verlauf[rel] = []
        return self.verlauf[rel]

    def _text(self, rel, version) -> str | None:
        if not version:
            return "{}" if rel.endswith(".json") else ""
        if version not in self.texte:
            try:
                t = (self._ablage(rel) / version).read_text("utf-8")
                if version_von(t) != version:
                    return None
                self.texte[version] = t
            except (OSError, ValueError):
                return None
        return self.texte[version]

    def sichern(self, rel, text, anlass="") -> None:
        """Eigene Fassung auf diesem Rechner ablegen, außerhalb des geteilten Ordners."""
        self.sicherungen.mkdir(parents=True, exist_ok=True)
        name = Path(rel)
        ziel = self.sicherungen / f"{time.strftime('%Y-%m-%d_%H-%M-%S')}_{name.stem}{anlass}{name.suffix}"
        n = 2
        while ziel.exists():
            ziel = ziel.with_name(f"{ziel.stem}_{n}{name.suffix}")
            n += 1
        ziel.write_text(text, "utf-8", newline="\n")
        for alt in sorted(p for p in self.sicherungen.iterdir() if p.name[:2] == "20")[:-300]:
            alt.unlink(missing_ok=True)

    def _entwurf(self, rel, text=None):
        """Ungespeicherter Stand eines geöffneten Kapitels oder einer Szene; None: ist erledigt."""
        p = self.sicherungen / f"offen_{Path(rel).name}"
        with self.entwurf_lock:
            if text is None:
                return p.unlink(missing_ok=True)
            self.sicherungen.mkdir(parents=True, exist_ok=True)
            plattform.sicher_schreiben(p, text.encode("utf-8"))

    def entwurf(self, art, name, inhalt):
        """Ohne self.lock: Hängt gerade ein Schreiben im Projektordner, wird der Entwurf erst recht gebraucht."""
        rel = self._rel(art, name)
        text = self._in_text(rel, inhalt)
        with self.entwurf_lock:
            s = self.stand.get(rel)
            gleich = s and self._vergleichstext(rel, s["text"]) == self._vergleichstext(rel, text)
            self._entwurf(rel, None if gleich else text)  # gleich: vom Speichern überholt

    def entwuerfe_retten(self):
        """Liegt beim Start noch ein Entwurf da, wurde das Programm nicht sauber beendet. Auch vor einem erzwungenen Neuladen."""
        for p in sorted(self.sicherungen.glob("offen_*")):
            name = p.name[len("offen_"):]
            try:
                text = p.read_text("utf-8")
                if not any(Path(rel).name == name and s["text"] == text for rel, s in list(self.stand.items())):
                    self.sichern(name, text, "_nicht-gespeichert")
                    self._hinweis(f"Von {Path(name).stem} gibt es noch einen nicht gespeicherten Stand: Datei → Gesicherte Fassungen.")
                p.unlink()
            except (OSError, ValueError):
                pass

    # ------------------------------------------------------------ Zusammenführen
    def _in_text(self, rel, inhalt) -> str:
        if rel.startswith("skript/"):
            return inhalt
        d = szene_normal(inhalt) if rel.startswith("szenen/") else inhalt
        return json.dumps(d, ensure_ascii=False, indent=2) + "\n"

    def _vergleichstext(self, rel, text) -> str:
        if text is None or rel.startswith("skript/"):
            return text
        d = json.loads(text)
        return mischen.als_text(szene_normal(d) if rel.startswith("szenen/") else d)

    def _drei_wege(self, rel, basis, meins, fremd, wahl=None) -> tuple[str, list]:
        """Texte hinein, Text heraus; Daten werden dazwischen als JSON zusammengeführt."""
        if rel.startswith("skript/"):
            return mischen.text_mischen(mischen.ohne_basis(meins, fremd) if basis is None else basis, meins, fremd, wahl,
                                        streng=basis is None)
        normal = szene_normal if rel.startswith("szenen/") else dict
        spalten = self.P.konfig().get("quellraster") or []
        erg, konflikte = mischen.daten_mischen(
            normal(json.loads(basis)) if basis is not None else {}, normal(json.loads(meins)), normal(json.loads(fremd)), wahl,
            {s["id"]: s["name"] for s in spalten if s.get("id") and s["id"] not in mischen.NAMEN},
            {s["name"] for s in spalten if s.get("typ") == "auswahl"})
        if erg == normal(json.loads(fremd)):
            return fremd, konflikte
        return json.dumps(erg, ensure_ascii=False, indent=2) + "\n", konflikte

    def _mischen(self, rel, linie: Linie, meins: str, fremd: dict, wahl=None, basis=None) -> tuple[str, list]:
        F = self._vergleichstext(rel, fremd["text"])
        kandidaten = [t for v in (linie.gemeinsam, *linie.eigene) if (t := self._text(rel, v)) is not None]
        if basis is None and kandidaten and self._text(rel, linie.gemeinsam) is not None:
            if linie.beantwortet.get(fremd["version"], 0) >= 1:
                # Dieselbe alte Fassung kommt immer wieder: Jemand hat meinen Text bewusst entfernt. Gilt, aber gesichert.
                basis = kandidaten[-1]
                if (rel, fremd["version"]) not in self.gesichert:
                    self.gesichert.add((rel, fremd["version"]))
                    self.sichern(rel, meins)
                    self._hinweis(f"Jemand hat in {Path(rel).stem} deinen letzten Text entfernt. "
                                  "Deine Fassung liegt unter Datei → Gesicherte Fassungen.")
            else:
                basis, G = kandidaten[0], self._vergleichstext(rel, kandidaten[0])
                zu_g = naechster = mischen.abstand(G, F)
                for t in kandidaten[1:]:
                    E = self._vergleichstext(rel, t)
                    d = mischen.abstand(E, F)
                    if d < naechster and d + mischen.abstand(G, E) / 2 <= zu_g:
                        basis, naechster = t, d
        erg, konflikte = self._drei_wege(rel, basis, meins, fremd["text"], wahl)
        if konflikte or wahl:
            ids = frozenset(k["id"] for k in konflikte) or version_von(meins)
            if (rel, ids) not in self.gesichert:
                self.sichern(rel, meins)
                self.gesichert.add((rel, ids))
            if konflikte:  # solange nicht entschieden ist, wird nicht gespeichert: laufend mitsichern
                self._entwurf(rel, meins)
        return erg, konflikte

    def _hinweis(self, text):
        self.hinweise = [*self.hinweise[-9:], {"nr": self.nr + 1, "text": text}]

    def _rel(self, art, name) -> str:
        p = self.P.datei if art == "projekt" else self.P.kapitel_pfad(name) if art == "kapitel" else self.P.szene_pfad(name)
        return p.relative_to(self.wurzel).as_posix()  # Name wie auf der Platte (kapitel_pfad findet auch NFD), auch als Pfad benutzt

    def abgleichen(self, art, name, version, inhalt, wahl=None, unveraendert=False, basis=None) -> dict:
        """Führt die Fassung der Oberfläche mit der Datei zusammen. Ändert nichts; übernommen wird mit uebernommen().

        unveraendert, basis: Auskunft der Oberfläche für Stände, die hier unbekannt sind (Live-Abgleich war aus).
        """
        with self.lock:
            rel = self._rel(art, name)
            f = self.frisch(rel)
            if rel in self.fort or rel in self.unfertig:
                return {"warten": True}
            if f is None or not (self.wurzel / rel).exists():
                e = art == "kapitel" and f is None and self.P.papierkorb.geloeschtes_kapitel(Path(rel).name)
                return {"aktuell": True} if not version else {"weg": True, **({"papierkorb": e} if e else {})} if f is None else {"warten": True}
            if f["version"] == version:
                self.ueberschneidung.pop(rel, None)
                return {"aktuell": True}
            linie = self.linien.setdefault(rel, Linie(version))
            linie.ab(version)
            meins = self._in_text(rel, inhalt)
            if isinstance(basis, str) and version_von(basis) == version:
                self.texte.setdefault(version, basis)
            folge = [linie.gemeinsam, *linie.eigene]
            if unveraendert and self._text(rel, version) is None:
                erg, konflikte = f["text"], []
            elif f["version"] in folge[folge.index(version) + 1:]:  # selbst gespeichert, nur nicht von dieser Ansicht aus
                erg, konflikte = self._mischen(rel, linie, meins, f, wahl, self._text(rel, version))
            else:
                erg, konflikte = self._mischen(rel, linie, meins, f, wahl)
            aus = {"version": f["version"], "konflikte": konflikte, "wie_fremd": erg == f["text"]}
            if art == "kapitel":
                aus.update(text=erg, fremd=f["text"], stuecke=mischen.aenderungen(meins.split("\n"), erg.split("\n")))
            else:
                aus["daten"] = json.loads(erg)
            return aus

    def parken(self, art, name, version, inhalt):
        """Die Oberfläche verlässt eine Datei, die sie nicht speichern konnte (Überschneidung, Datei kommt gerade an).

        Die Fassung wird ein eigener Stand, ohne ins Projekt geschrieben zu werden; _geschlossene() kümmert sich darum.
        """
        with self.lock:
            rel, text = self._rel(art, name), self._in_text(self._rel(art, name), inhalt)
            self.sichern(rel, text)
            if rel not in self.stand:
                return
            linie = self.linien.setdefault(rel, Linie(version))
            linie.ab(version)
            v = version_von(text)
            self._merken(rel, v, text, "e")
            linie.gespeichert(v)
        self.wecker.set()

    def uebernommen(self, art, name, version, unveraendert):
        """Die Oberfläche zeigt jetzt die zusammengeführte Fassung mit dieser fremden Version als Grundlage."""
        with self.lock:
            self._uebernommen(self._rel(art, name), version, unveraendert)

    def _uebernommen(self, rel, version, unveraendert):
        linie = self.linien.setdefault(rel, Linie(version))
        if unveraendert:
            linie.gemeinsam, linie.eigene = version, []
            linie.beantwortet.clear()
        elif version == linie.gemeinsam or version in linie.eigene:
            linie.beantwortet[version] = linie.beantwortet.get(version, 0) + 1
        else:
            linie.ab(version)
        self.ueberschneidung.pop(rel, None)
        self._entwurf(rel)

    def _geschlossene(self) -> bool:
        """Dateien, die gerade nicht in der Oberfläche offen sind, führt der Datenteil selbst zusammen."""
        geaendert = False
        for rel, s in list(self.stand.items()):
            linie = self.linien[rel]
            if s["version"] == linie.stand or rel in self.kopien:
                if rel in self.ueberschneidung:
                    self.ueberschneidung.pop(rel, None)
                    geaendert = True
                continue
            if rel in self._offene() or rel in self.unfertig or rel in self.fort:
                continue
            meins = self._text(rel, linie.stand)
            if not linie.eigene or meins is None:
                linie.gemeinsam, linie.eigene = s["version"], []
                continue
            if self.ueberschneidung.get(rel) == s["version"]:
                continue
            erg, konflikte = self._mischen(rel, linie, meins, s)
            if konflikte:
                self.ueberschneidung[rel] = s["version"]
                geaendert = True
                continue
            if erg != s["text"]:
                if self.darf_schreiben(rel, s["version"]) != "ok":
                    continue
                vorher = linie.gemeinsam, list(linie.eigene)
                self._uebernommen(rel, s["version"], False)
                try:
                    self.schreiben(rel, erg)
                except OSError:  # nächste Runde noch einmal
                    linie.gemeinsam, linie.eigene = vorher
                    continue
            else:
                self._uebernommen(rel, s["version"], True)
            geaendert = True
        return geaendert

    # ------------------------------------------------------------ Schreiben
    def darf_schreiben(self, rel, version) -> str:
        """„ok“, „konflikt“, „warten“ (Datei kommt gerade an) oder „weg“ (jemand hat sie gelöscht)."""
        with self.lock:
            p, jetzt = self.wurzel / rel, self.uhr()
            f = self.frisch(rel)
            if not p.exists():
                if not version:
                    return "ok"
                if f is None:
                    return "weg"
                return "warten" if jetzt - self.fort.setdefault(rel, jetzt) < VERDACHT else "weg"
            u = self.unfertig.get(rel)
            if u and u["kaputt"] and jetzt - u["seit"] >= AUFGEBEN:
                try:
                    roh = p.read_bytes()
                except OSError:
                    return "warten"
                if roh:
                    self.sicherungen.mkdir(parents=True, exist_ok=True)
                    (self.sicherungen / f"{time.strftime('%Y-%m-%d_%H-%M-%S')}_beschaedigt_{p.name}").write_bytes(roh)
                return "ok"
            if u:
                return "warten"
            return "ok" if f and f["version"] == version else "konflikt"

    def schreiben(self, rel, text, grundlage=None):
        """Eigenes Speichern: gilt sofort als bekannt und wird nicht als fremde Änderung gemeldet."""
        with self.lock:
            p = self.wurzel / rel
            plattform.sicher_schreiben(p, text.encode("utf-8"))
            st = p.stat()
            if rel not in self.linien:
                self.linien[rel] = Linie(grundlage or "")
            if grundlage is not None:
                self.linien[rel].ab(grundlage)
            self.unfertig.pop(rel, None)
            self.fort.pop(rel, None)
            neu = rel not in self.stand
            self._uebernehmen(rel, (st.st_mtime_ns, st.st_size, st.st_ctime_ns), text, "e")
            self.linien[rel].gespeichert(self.stand[rel]["version"])
            self._entwurf(rel)
            if neu:
                self._kopien_suchen()
            self._neu()
            return self.stand[rel]["version"]

    def loeschen(self, rel):
        """Eigenes Löschen (Papierkorb): gilt sofort, ohne die Wartezeit für verschwundene Dateien."""
        with self.lock:
            plattform.entfernen(self.wurzel / rel)
            for d in (self.stand, self.linien, self.unfertig, self.fort, self.ueberschneidung, self.neu_seit):
                d.pop(rel, None)
            self._entwurf(rel)
            self._kopien_suchen()
            self._neu()

    # ------------------------------------------------------------ Kopien und umbenannte Kapitel
    def _kopien_suchen(self):
        neu = {}
        for ordner, endung in (("skript/", ".md"), ("szenen/", ".json"), ("", ".json")):
            namen = {r[len(ordner):-len(endung)]: r for r in self.stand
                     if r.startswith(ordner) and r.endswith(endung) and "/" not in r[len(ordner):]}
            art = self.art(ordner or "projekt.json")
            im_skript = set()
            if art == "szene":
                for r, s in self.stand.items():
                    if r.startswith("skript/") and r not in neu:
                        im_skript |= set(SZENEN_ID.findall(s["text"]))
            for stamm, rel in namen.items():
                if stamm in im_skript or (art == "projekt" and stamm == "projekt"):
                    continue

                def gleich(o):
                    a, b = self.stand[rel]["text"], self.stand[namen[o]]["text"]
                    return a == b or bool(_ids(art, a) & _ids(art, b))
                o = kopie_von(stamm, namen.keys() - {stamm}, gleich)
                if o:
                    neu[rel] = f"{ordner}{o}{endung}"
        self.kopien = neu

    def _umbenannt_suchen(self):
        jetzt = self.uhr()
        for alt, (wann, text) in list(self.geloescht.items()):
            if alt in self.stand:  # wieder da
                del self.geloescht[alt]
                self.umbenannt.pop(alt, None)
                continue
            if not alt.startswith("skript/") or alt in self.umbenannt or jetzt - wann > 60:
                continue
            for neu, seit in self.neu_seit.items():
                if neu.startswith("skript/") and neu in self.stand and neu not in self.kopien and wann - seit < 60 \
                        and mischen.SequenceMatcher(None, text.split("\n"), self.stand[neu]["text"].split("\n"), False).ratio() > 0.7:
                    self.umbenannt[alt] = neu
                    if alt in self.linien and self.linien[alt].eigene:
                        self.linien[neu] = self.linien[alt]
                    break

    def kopie_mischen(self, rel, wahl=None, anwenden=False) -> dict:
        """Vorschau oder Ergebnis für eine Konfliktkopie. Die Kopie wird danach nur beiseitegelegt, nie gelöscht."""
        with self.lock:
            if rel not in self.kopien or rel not in self.stand:
                raise ValueError("Diese Kopie gibt es nicht mehr.")
            original = self.kopien[rel]
            k, o = self.stand[rel], self.frisch(original)
            if original in self.unfertig or original in self.fort:
                raise ValueError("Die Datei kommt gerade an. Bitte gleich noch einmal versuchen.")
            if o is None:
                erg, konflikte = k["text"], []
            else:
                # Basis nur, wenn die Kopie hier bekannt ist. Sonst zählt als gemeinsam, was in beiden steht.
                verlauf, basis = self._verlauf(original), None
                i = next((i for i, (v, _) in enumerate(verlauf) if v == k["version"]), None)
                if i is not None:
                    while i >= 0 and verlauf[i][1] == "e":
                        i -= 1
                    basis = self._text(original, verlauf[i][0]) if i >= 0 else None
                erg, konflikte = self._drei_wege(original, basis, o["text"], k["text"], wahl)
            alt, neu = ((self._vergleichstext(original, x) or "").split("\n") for x in (o["text"] if o else "{}" if original.endswith(".json") else "", erg))
            aus = {"original": original, "konflikte": konflikte, "enthalten": bool(o) and erg == o["text"],
                   "aenderungen": [{"weg": alt[a:b], "neu": n} for a, b, n in mischen.aenderungen(alt, neu)]}
            if anwenden and not konflikte:
                if not aus["enthalten"]:
                    if o:
                        self.sichern(original, o["text"])
                    if self.darf_schreiben(original, o["version"] if o else "") != "ok":
                        raise ValueError("Die Datei hat sich gerade geändert. Bitte noch einmal versuchen.")
                    self.schreiben(original, erg)
                ablage = self.wurzel / "erledigte-kopien"
                ablage.mkdir(exist_ok=True)
                q = self.wurzel / rel
                ziel, n = ablage / q.name, 2
                while ziel.exists():
                    ziel = ablage / f"{q.stem}_{n}{q.suffix}"
                    n += 1
                plattform.ersetzen(q, ziel, behalten=True)
                self.stand.pop(rel, None)
                self.linien.pop(rel, None)
                self._kopien_suchen()
                self._neu()
                aus["erledigt"] = True
            return aus

    # ------------------------------------------------------------ Wer arbeitet wo
    # Uhren verschiedener Rechner werden nie verglichen: Es zählt, wann sich eine Datei HIER zuletzt geändert hat.
    # Dateien von früher gelten erst, wenn sie sich ändern. Wer neu dazukommt, bekommt von den anderen eine Antwort,
    # weil sich deren Liste „kennt“ dadurch ändert.
    def hier(self, kapitel, szene, tippt=False):
        with self.lock:
            self.offen = {"kapitel": kapitel, "szene": szene}
            if tippt:
                self.getippt = self.uhr()
        self.wecker.set()

    def _offene(self) -> set:
        return {f"skript/{self.offen['kapitel']}", f"szenen/{self.offen['szene']}.json", "projekt.json"}

    def _geraete_lesen(self, erstmals=False) -> bool:
        jetzt, da = self.uhr(), set()
        try:
            namen = [n for n in os.listdir(self.wurzel / "anwesenheit") if GERAET.fullmatch(n) and n[:16] != self.e["geraet"]]
        except OSError:
            namen = []
        for n in namen:
            da.add(n[:16])
            g = self.geraete.setdefault(n[:16], {"roh": None, "gesehen": None, "d": {}})
            try:
                roh = (self.wurzel / "anwesenheit" / n).read_bytes()
                if roh == g["roh"] or len(roh) > 20_000:
                    continue
                d = json.loads(roh)
                if not isinstance(d, dict):
                    continue
            except (OSError, ValueError):  # halbfertig: nächste Runde
                continue
            g.update(roh=roh, d=d, gesehen=None if erstmals else jetzt)
            gesehen = d.get("gesehen")
            for rel, v in (gesehen.items() if isinstance(gesehen, dict) else ()):
                if rel in self.linien:
                    self.linien[rel].gesehen(v)
            s = str(d.get("sitzung"))
            if not erstmals and s not in self.kennt:
                self.kennt = [*self.kennt[-9:], s]
        for weg in self.geraete.keys() - da:
            del self.geraete[weg]
        neu = self.anwesend()
        geaendert, self.anwesend_alt = neu != self.anwesend_alt, neu
        return geaendert

    def anwesend(self) -> list[dict]:
        jetzt, aus = self.uhr(), []
        for i, g in sorted(self.geraete.items()):
            if g["gesehen"] is not None and jetzt - g["gesehen"] < ANWESEND:
                d = g["d"]
                aus.append({"geraet": i, "name": str(d.get("name") or "Jemand")[:40], "kapitel": d.get("kapitel"),
                            "szene": d.get("szene"), "schreibt": bool(d.get("schreibt")) and jetzt - g["gesehen"] < SCHREIBT})
        return aus

    def _melden(self):
        jetzt = self.uhr()
        if jetzt - self.gemeldet_um < MELDE_ABSTAND or self.ende:
            return
        if self.gemeldet and not self.kennt:
            return  # allein: eine Datei pro Sitzung genügt
        if self.getippt > self.gemeldet_um:
            self.zaehler += 1
        d = {"sitzung": self.sitzung, "name": self.e["name"] or "", **self.offen, "schreibt": jetzt - self.getippt < MELDE_ABSTAND,
             "zaehler": self.zaehler, "kennt": self.kennt, "gesehen": dict(list(self.fremd_gesehen.items())[-20:])}
        if d == self.gemeldet:
            return
        self.gemeldet_um = jetzt
        try:
            plattform.sicher_schreiben(self.wurzel / "anwesenheit" / f"{self.e['geraet']}.json",
                                    (json.dumps(d, ensure_ascii=False) + "\n").encode("utf-8"))
            self.gemeldet = json.loads(json.dumps(d))
        except OSError:
            pass

    def _abmelden(self):
        self.gemeldet, self.gemeldet_um = None, -1e9
        try:
            (self.wurzel / "anwesenheit" / f"{self.e['geraet']}.json").unlink(missing_ok=True)
        except OSError:
            pass

    # ------------------------------------------------------------ Für die Oberfläche
    def lage(self) -> dict:
        with self.lock:
            if not self.an:
                return {"nr": self.nr, "an": False, "name": self.e["name"]}
            jetzt = self.uhr()
            szenen = {}
            for rel, s in self.stand.items():
                if rel.startswith("szenen/") and rel not in self.kopien:
                    d = json.loads(s["text"])
                    szenen[Path(rel).stem] = {**szene_kurz(d), "version": s["version"]}
            return {
                "nr": self.nr, "an": True, "name": self.e["name"], "kapitel": self.P.kapitel_liste(), "szenen": szenen,
                "projekt": self.stand.get("projekt.json", {}).get("version", ""), "anwesend": self.anwesend(),
                "kopien": [{"datei": k, "original": o} for k, o in sorted(self.kopien.items())],
                "ueberschneidungen": [{"art": self.art(r), "name": Path(r).name if r.startswith("skript/") else Path(r).stem}
                                      for r in self.ueberschneidung],
                "umbenannt": {Path(a).name: Path(n).name for a, n in self.umbenannt.items()},
                "papierkorb": self.papierkorb,
                "wartet": sorted(r for r, u in self.unfertig.items() if jetzt - u["seit"] > 2), "hinweise": self.hinweise,
            }

    def warten(self, nr: int) -> dict:
        """Antwortet, sobald es Neues gibt, spätestens nach WARTEN Sekunden."""
        with self.lock:
            self.neues.wait_for(lambda: self.nr != nr or self.ende, WARTEN)
            return self.lage()

    def eigener_stand(self, rel) -> dict | None:
        """Ist eine fremde Fassung noch nicht mit der eigenen zusammengeführt, öffnet die Oberfläche die eigene und gleicht ab."""
        with self.lock:
            f, linie = self.frisch(rel), self.linien.get(rel)
            if not f or not linie or not linie.eigene or linie.stand == f["version"]:
                return None
            t = self._text(rel, linie.stand)
            return None if t is None else {"version": linie.stand, "text": t}
