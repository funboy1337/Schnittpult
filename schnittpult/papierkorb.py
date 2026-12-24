"""Papierkorb: Gelöschtes liegt 30 Tage im Projektordner und lässt sich zurückholen, von jedem im Team.

    papierkorb/2026-01-31_14-05-09_3f9a1c/eintrag.json      was, von wem, wann, woher; dazu Name, Größe und Prüfsumme der Inhalte
                                          skript.md         Text der Szene oder des Kapitels
                                          daten_S04.json    Szenendatei
                                          teil.json         Clip, Kommentar, Rasterzeile oder Notiz
                                          aufnahme.mp4      Videodatei (umbenannt, nie kopiert)

Reihenfolge, damit ein Absturz an keiner Stelle etwas kostet:
    Löschen           Inhalt schreiben, eintrag.json zuletzt, zurücklesen, erst dann das Original ändern (Text vor Daten)
    Video             eintrag.json zuerst, denn das Umbenennen ist hier schon die Änderung am Original
    Wiederherstellen  Daten, dann Text, zurücklesen, zuletzt den Eintrag als zurückgeholt markieren. Noch einmal
                      ausführen schadet nicht. Der Inhalt bleibt bis zum Aufräumen liegen, siehe nachsehen()
    Endgültig         Inhalt zuerst, eintrag.json zuletzt
Dateien außerhalb des Projektordners werden nie angefasst.
"""
import datetime
import hashlib
import json
import os
import re
import secrets
from pathlib import Path

import abgleich
import einfuegen
import plattform

NACHSEHEN = 120.0  # Sekunden: Die Oberfläche kann das eigene Löschen noch vor sich haben, sie speichert höchstens alle 75 s
TAGE = 30
ORDNER = "papierkorb"
EINTRAG = "eintrag.json"
NUMMER = re.compile(r"[0-9A-Za-z][0-9A-Za-z_\-]*")
KOPFZEILE = re.compile(r"^(\s*:::\s*szene\s+)([A-Za-z0-9][A-Za-z0-9_\-]*)", re.I)
TEILE = {"clips": "clip", "raster": "raster", "kommentare": "kommentar", "notizen": "notiz", "notiz": "notiz"}


def SCHRITT(name):
    """Nach jeder Änderung auf dem Datenträger aufgerufen. Tests brechen hier ab."""


class KapitelFehlt(ValueError):
    """Das Kapitel gibt es nicht mehr, die Oberfläche fragt nach einem anderen."""


def _jetzt() -> datetime.datetime:
    return datetime.datetime.now(datetime.timezone.utc)


def _zeit(am) -> datetime.datetime | None:
    try:
        return datetime.datetime.strptime(am, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=datetime.timezone.utc)
    except (TypeError, ValueError):
        return None


def als_json(d) -> str:
    return json.dumps(d, ensure_ascii=False, indent=2) + "\n"


def _sichern(p: Path):
    """Auf den Datenträger zwingen: Danach wird das Gegenstück gelöscht."""
    with open(p, "rb+") as f:
        os.fsync(f.fileno())
    if not plattform.WINDOWS:
        try:
            o = os.open(p.parent, os.O_RDONLY)
        except OSError:
            return
        try:
            os.fsync(o)
        except OSError:  # manche Netzlaufwerke können das nicht
            pass
        finally:
            os.close(o)


def _fest_schreiben(p: Path, daten: bytes):
    plattform.sicher_schreiben(p, daten)
    _sichern(p)


def _weg(p: Path):
    """Schon verschwunden ist kein Fehler: Ein anderer Rechner räumt vielleicht gerade dasselbe auf."""
    try:
        plattform.entfernen(p)
    except FileNotFoundError:
        pass


# ------------------------------------------------------------ Szenen im Text

def _leer(zeilen, i) -> bool:
    return 0 <= i < len(zeilen) and not zeilen[i].strip()


def ausschneiden(text: str, szenen: list[dict], i: int) -> tuple[str, str, dict]:
    """(Text ohne die Szene, der herausgenommene Teil, Angaben zur Stelle)"""
    z, s = text.split("\n"), szenen[i]
    a, b = s["start"], s["ende"] + 1
    if _leer(z, b) or b >= len(z):  # sonst blieben zwei Leerzeilen hintereinander stehen
        if _leer(z, a - 1):
            a -= 1
        elif a == 0 and _leer(z, b) and b < len(z) - 1:
            b += 1
    vor, nach = szenen[i - 1] if i else None, szenen[i + 1] if i + 1 < len(szenen) else None
    rest = "\n".join(z[:a] + z[b:])
    return rest, "\n".join(z[a:b]), {
        "zeile": a, "version_danach": abgleich.version_von(rest),
        "vorgaenger": vor and vor["id"], "nachfolger": nach and nach["id"],
        "davor": z[vor["ende"] + 1 if vor else 0:a], "danach": z[b:nach["start"] if nach else len(z)]}


def zuruecksetzen(text: str, block: str, stelle: dict, szenen: list[dict]) -> str:
    """Setzt eine Szene wieder ein: genau an die alte Stelle, sonst neben ihre alten Nachbarn, sonst ans Ende."""
    z, neu = text.split("\n"), block.split("\n")
    if stelle and stelle.get("version_danach") == abgleich.version_von(text):
        p = stelle["zeile"]
        return "\n".join(z[:p] + neu + z[p:])
    neu = block.strip("\n").split("\n")
    da = {s["id"]: i for i, s in enumerate(szenen)}
    davor, danach = (stelle or {}).get("davor") or [], (stelle or {}).get("danach") or []
    v, n = (stelle or {}).get("vorgaenger"), (stelle or {}).get("nachfolger")
    p = None
    if v in da:
        i = da[v]
        von, bis = szenen[i]["ende"] + 1, szenen[i + 1]["start"] if i + 1 < len(szenen) else len(z)
        p = von + len(davor) if len(davor) <= bis - von and z[von:von + len(davor)] == davor else von
    elif n in da:
        i = da[n]
        von, bis = szenen[i - 1]["ende"] + 1 if i else 0, szenen[i]["start"]
        p = bis - len(danach) if len(danach) <= bis - von and z[bis - len(danach):bis] == danach else bis
    elif stelle and not v and not n and not szenen and davor and z[:len(davor)] == davor:
        p = len(davor)
    if p is None:
        p = len(z)
        while p and not z[p - 1].strip():
            p -= 1
    if p and z[p - 1].strip():
        neu = ["", *neu]
    if p < len(z) and z[p].strip():
        neu = [*neu, ""]
    if p == len(z):  # die Datei endet mit einer Zeilenschaltung
        neu = [*neu, ""]
    return "\n".join(z[:p] + neu + z[p:])


def geschlossen(block: str) -> str:
    """Endet eine Szene nur, weil die nächste beginnt, fehlt ihr das „:::“. An anderer Stelle verschluckte sie sonst, was folgt."""
    z = block.strip("\n").split("\n")
    while len(z) > 1 and not z[-1].strip():
        z.pop()
    return block if z[-1].strip() == ":::" else "\n".join([*z, ":::"])


def umnummern(text: str, ids: dict) -> str:
    return "\n".join(KOPFZEILE.sub(lambda m: m[1] + ids.get(m[2], m[2]), z) for z in text.split("\n")) if ids else text


# ------------------------------------------------------------ Papierkorb

class Papierkorb:
    def __init__(self, projekt):
        self.P = projekt
        self.ordner = projekt.wurzel / ORDNER
        self.eigene: dict[tuple, dict] = {}  # was hier gelöscht wurde, siehe nachsehen()

    # ---- Lesen
    def _ordner(self, nr) -> Path:
        o = self.ordner / str(nr)
        if not NUMMER.fullmatch(str(nr)) or o.is_symlink() or not o.is_dir():
            raise ValueError("Diesen Eintrag gibt es nicht mehr im Papierkorb.")
        return o

    def _nummern(self) -> list[str]:
        try:
            return sorted((n for n in os.listdir(self.ordner) if NUMMER.fullmatch(n) and (self.ordner / n).is_dir()
                           and not (self.ordner / n).is_symlink()), reverse=True)
        except OSError:
            return []

    def _lesen(self, nr) -> dict | None:
        """eintrag.json, wenn sie lesbar und in sich stimmig ist."""
        try:
            e = json.loads(abgleich.entziffern((self.ordner / nr / EINTRAG).read_bytes()))
            h = e["herkunft"]
            namen = [d["name"] for d in e["dateien"]]
            if not (isinstance(e["art"], str) and isinstance(h, dict) and isinstance(e.get("titel"), str)
                    and all(isinstance(n, str) and n == Path(n).name and "\\" not in n and n not in ("", ".", "..", EINTRAG) for n in namen)
                    and all(isinstance(d["groesse"], int) for d in e["dateien"])):
                return None
            if h.get("kapitel"):
                self.P.kapitel_pfad(h["kapitel"])
            for s in h.get("szenen") or []:
                self.P.szene_pfad(s)
            e["von"] = e["von"] if isinstance(e.get("von"), str) else ""
            return e
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            return None

    def _offen(self):
        """(Nummer, Eintrag) aller lesbaren Einträge, die niemand zurückgeholt hat, neueste zuerst"""
        for nr in self._nummern():
            if (e := self._lesen(nr)) and not e.get("zurueck"):
                yield nr, e

    def _vollstaendig(self, nr, e, genau=False) -> bool:
        for d in e["dateien"]:
            p = self.ordner / nr / d["name"]
            try:
                if p.stat().st_size != d["groesse"]:
                    return False
                if genau and d.get("sha1") and hashlib.sha1(p.read_bytes()).hexdigest() != d["sha1"]:
                    return False
            except OSError:
                return False
        return True

    def _am_platz(self, e) -> bool:
        """Eine Videodatei, deren Löschen oder Wiederherstellen unterbrochen wurde, liegt noch (oder schon) im Projekt."""
        for rel in (e["herkunft"].get("neuer_pfad"), e["herkunft"].get("pfad")):
            try:
                if rel and self._im_projekt(rel).stat().st_size == e["dateien"][0]["groesse"]:
                    return True
            except (OSError, ValueError, IndexError):
                pass
        return False

    def _im_projekt(self, rel) -> Path:
        import server
        p = plattform.im_projekt(self.P.wurzel, rel)
        if self.P.wurzel not in p.parents or p.suffix.lower() not in server.MEDIEN_ENDUNGEN or self.ordner in p.parents:
            raise ValueError("Die Datei liegt außerhalb des Projektordners. Dort löscht das Schnittpult nichts.")
        return p

    def kennung(self) -> list:
        """Ändert sich, sobald im Papierkorb etwas dazukommt oder verschwindet (für den Live-Abgleich)."""
        aus = []
        for nr in self._nummern():
            zeiten = []
            for p in (self.ordner / nr, self.ordner / nr / EINTRAG):  # die Datei kann auch an Ort und Stelle geändert werden
                try:
                    zeiten.append(p.stat().st_mtime_ns)
                except OSError:
                    zeiten.append(0)
            aus.append([nr, *zeiten])
        return aus

    def liste(self) -> dict:
        jetzt, aus = _jetzt(), []
        with self.P.lock:
            for nr in self._nummern():
                e = self._lesen(nr)
                if not e:
                    aus.append({"id": nr, "art": "", "titel": nr, "von": "", "am": "", "tage": None, "zustand": "unvollstaendig",
                                "groesse": 0, "szenen": [], "kapitel": ""})
                    continue
                if e.get("zurueck"):
                    continue
                zustand = "vollstaendig" if self._vollstaendig(nr, e) else \
                    "am_platz" if e["art"] == "datei" and self._am_platz(e) else "unvollstaendig"
                am = _zeit(e.get("am"))
                h = e["herkunft"]
                aus.append({"id": nr, "art": e["art"], "titel": e["titel"], "von": e["von"], "am": e["am"] if am else "",
                            "tage": round(TAGE - (jetzt - am).total_seconds() / 86400, 2) if am and am <= jetzt + datetime.timedelta(minutes=5) else None,
                            "zustand": zustand, "groesse": sum(d["groesse"] for d in e["dateien"]),
                            "szenen": h.get("szenen") or [], "kapitel": h.get("kapitel") or "", "pfad": h.get("pfad") or ""})
            return {"eintraege": sorted(aus, key=lambda e: (e["am"], e["id"]), reverse=True), "reste": self._reste(), "aufheben": TAGE}

    def orte(self) -> dict[str, list[str]]:
        """Kennung (klein) -> Kapitel, in denen sie steht"""
        aus: dict[str, list[str]] = {}
        for k in self.P.kapitel_liste():
            for s in self.P.szenen_parsen(self.P.lesen(self.P.skript / k["datei"])):
                aus.setdefault(s["id"].lower(), []).append(k["datei"])
        return aus

    def _reste(self) -> list[dict]:
        """Szenendaten, deren Text jemand von Hand herausgelöscht hat"""
        orte = self.orte()
        return [{"id": sid, "clips": len(d["clips"]), "raster": len(d["raster"]), "notiz": str(d.get("notiz") or "")[:200],
                 "notizen": len(d.get("notizen") or []), "status": d["status"]}
                for sid, d in sorted(self.P.alle_szenen_daten().items()) if sid.lower() not in orte]

    def geloescht(self, sid) -> dict | None:
        """Der neueste Eintrag mit Daten dieser Szene"""
        for nr, e in self._offen():
            if e["art"] in ("szene", "kapitel", "daten") and any(d["name"] == f"daten_{sid}.json" for d in e["dateien"]):
                return {"id": nr, "von": e["von"], "am": e["am"], "art": e["art"], "da": self._vollstaendig(nr, e)}
        return None

    def geloeschtes_kapitel(self, datei) -> dict | None:
        for nr, e in self._offen():
            if e["art"] == "kapitel" and e["herkunft"].get("kapitel") == datei:
                return {"id": nr, "von": e["von"], "am": e["am"]}
        return None

    def dateien(self) -> dict[str, str]:
        """Verweis -> Eintrag, für Clips, deren Datei im Papierkorb liegt"""
        aus = {}
        for nr, e in reversed(list(self._offen())):
            if e["art"] == "datei" and self._vollstaendig(nr, e):
                for rel in (e["herkunft"].get("pfad"), e["herkunft"].get("neuer_pfad")):
                    if rel:
                        aus[plattform.vergleichspfad(rel)] = nr
        return aus

    def szene_unbekannt(self, sid) -> bool:
        """Gelöscht: steht in keinem Kapitel, liegt aber im Papierkorb. Dann legt Speichern sie nicht still wieder an."""
        return sid.lower() not in self.orte() and self.geloescht(sid) is not None

    def naechste_id(self, weitere=()) -> str:
        """Nie eine Kennung, die noch im Papierkorb liegt oder zu der es noch Daten gibt: Die neue Szene erbte sonst alte Clips."""
        with self.P.lock:
            ids = {*self.orte(), *map(str, weitere)}
            try:
                ids |= {Path(n).stem for n in os.listdir(self.P.szenen)}
            except OSError:
                pass
            for _, e in self._offen():
                ids |= set(e["herkunft"].get("szenen") or [])
            n = max((int(m[1]) for m in (re.match(r"S(\d{1,6})", i, re.I) for i in ids) if m), default=0)
            return f"S{n + 1:02d}"

    # ---- Prüfen
    def bereit(self, p: Path, version=None):
        """Nur in der zuletzt zusammengeführten Fassung löschen."""
        rel, live = p.relative_to(self.P.wurzel).as_posix(), self.P.live if self.P.live and self.P.live.an else None
        name = p.stem if rel.startswith("szenen/") else p.name
        if live:
            r = live.darf_schreiben(rel, self.P.version(p) if version is None else version)
            if r == "ok" and (rel in live.ueberschneidung or (version is None and live.eigener_stand(rel))):
                raise ValueError(f"In {name} gibt es eine Überschneidung. Bitte erst dort entscheiden.")
        else:
            r = "weg" if not p.exists() else "ok" if version is None or version == self.P.version(p) else "konflikt"
        if r == "warten":
            raise ValueError(f"{name} kommt gerade an. Bitte gleich noch einmal versuchen.")
        if r == "weg" or not p.exists():
            raise ValueError(f"{name} gibt es nicht mehr.")
        if r != "ok":
            raise ValueError(f"{name} wurde gerade geändert. Bitte noch einmal versuchen.")

    def _kopiert(self, sids):
        k = self.P._kopierer
        for a in k.lage() if k else []:
            if a["szene"] in sids and any(d["zustand"] in ("wartet", "laeuft") or d["zustand"] == "fertig" and not d["angehaengt"]
                                          for d in a["dateien"]):
                raise ValueError(f"Für {a['szene']} werden gerade noch Dateien eingefügt. Bitte danach noch einmal versuchen.")

    # ---- Eintrag anlegen
    def _neu(self) -> Path:
        while True:
            t = _jetzt()  # die Mikrosekunden vorn halten die Reihenfolge, auch bei mehreren in einer Sekunde
            o = self.ordner / f"{t:%Y-%m-%d_%H-%M-%S}_{t.microsecond:05x}{secrets.token_hex(2)}"
            try:
                o.mkdir(parents=True)
                return o
            except FileExistsError:
                pass

    def _kopf(self, o, art, titel, herkunft, dateien) -> dict:
        live = self.P.live
        von = (live.e if live else abgleich.einstellungen()).get("name") or ""
        return {"format": 1, "art": art, "titel": titel, "von": von, "am": f"{o.name[:10]}T{o.name[11:19].replace('-', ':')}Z",
                "dateien": dateien, "herkunft": herkunft}

    def _anlegen(self, art, titel, herkunft, inhalte: dict[str, str]) -> str:
        """Schreibt den Eintrag und liest ihn zurück. Erst wenn das klappt, darf das Original geändert werden."""
        o = self._neu()
        try:
            SCHRITT("Ordner")
            dateien = []
            for name, text in inhalte.items():
                roh = text.encode("utf-8")
                _fest_schreiben(o / name, roh)
                dateien.append({"name": name, "groesse": len(roh), "sha1": hashlib.sha1(roh).hexdigest()})
                SCHRITT(name)
            kopf = self._kopf(o, art, titel, herkunft, dateien)
            _fest_schreiben(o / EINTRAG, als_json(kopf).encode("utf-8"))
            SCHRITT(EINTRAG)
            if self._lesen(o.name) != kopf or not self._vollstaendig(o.name, kopf, genau=True):
                raise OSError("Der Papierkorb ließ sich nicht zuverlässig beschreiben. Es wurde nichts gelöscht.")
        except Exception:
            self._verwerfen(o)
            raise
        return o.name

    def _verwerfen(self, o: Path):
        """Eigener, gescheiterter Eintrag. Das Original ist noch da."""
        try:
            for p in list(o.iterdir()):
                _weg(p)
            o.rmdir()
        except OSError:
            pass

    def _daten_text(self, sid) -> str | None:
        p = self.P.szene_pfad(sid)
        return self.P.lesen(p) if self.P.gibt_es(p) else None

    # ---- Löschen
    def szene_loeschen(self, datei, sid, nr=0, version=None, szene_version=None) -> dict:
        P = self.P
        with P.lock:
            f = P.kapitel_pfad(datei)
            self.bereit(f, version)
            text = P.lesen(f)
            szenen = P.szenen_parsen(text)
            stellen = [i for i, s in enumerate(szenen) if s["id"] == sid]
            if not 0 <= nr < len(stellen):
                raise ValueError(f"Die Szene {sid} steht nicht mehr in diesem Kapitel.")
            self._kopiert({sid})
            i = stellen[nr]
            rest, block, stelle = ausschneiden(text, szenen, i)
            inhalte = {"skript.md": block}
            p = P.szene_pfad(sid)
            if (d := self._daten_text(sid)) is not None:
                self.bereit(p, szene_version)
                inhalte[f"daten_{sid}.json"] = d
            woanders = len(self.orte().get(sid.lower(), [])) > 1
            nummer = self._anlegen("szene", f"{sid} {szenen[i]['titel']}".strip(),
                                   {"kapitel": f.name, "szenen": [sid], "stelle": stelle}, inhalte)
            self.bereit(f, version)
            self._merken(("szene", sid), nummer)
            v = P.schreiben(f, rest, P.version(f))
            SCHRITT("Text")
            if d is not None and not woanders:
                self._daten_weg(sid, d)
            return {"id": nummer, "kapitel": f.name, "text": rest, "version": v, "titel": f"Szene {sid}"}

    def _daten_weg(self, sid, erwartet):
        """Entfernt die Szenendatei, aber nur, solange noch genau das darin steht, was im Papierkorb liegt."""
        p = self.P.szene_pfad(sid)
        if self.P.gibt_es(p) and self.P.lesen(p) == erwartet:
            self.P.entfernen(p)
            SCHRITT(f"Daten {sid}")

    def kapitel_loeschen(self, datei, version=None) -> dict:
        P = self.P
        with P.lock:
            f = P.kapitel_pfad(datei)
            self.bereit(f, version)
            text = P.lesen(f)
            ids = list(dict.fromkeys(s["id"] for s in P.szenen_parsen(text)))
            self._kopiert(set(ids))
            orte, inhalte, daten = self.orte(), {"skript.md": text}, {}
            for sid in ids:
                if (d := self._daten_text(sid)) is not None:
                    self.bereit(P.szene_pfad(sid))
                    inhalte[f"daten_{sid}.json"] = d
                    if set(orte.get(sid.lower(), [])) <= {f.name}:
                        daten[sid] = d
            titel = next((k["titel"] for k in P.kapitel_liste() if k["datei"] == f.name), f.stem)
            nummer = self._anlegen("kapitel", titel, {"kapitel": f.name, "szenen": ids}, inhalte)
            self.bereit(f, version)
            P.entfernen(f)
            SCHRITT("Kapitel")
            for sid, d in daten.items():
                self._daten_weg(sid, d)
            return {"id": nummer, "kapitel": f.name, "titel": f"Kapitel „{titel}“"}

    def _teil_finden(self, d, liste, kennung, clip, nr):
        if liste == "notiz":
            if not (d.get("notiz") or "").strip():
                raise ValueError("Diese Notiz gibt es nicht mehr.")
            return None, None
        if liste not in TEILE:
            raise ValueError("Das lässt sich nicht löschen.")
        if liste == "kommentare":
            d = next((c for c in d.get("clips") or [] if c.get("id") == clip), None)
            if not d:
                raise ValueError("Den Clip gibt es nicht mehr.")
        folge = d.get(liste) or []
        i = next((i for i, e in enumerate(folge) if e.get("id") == kennung), None) if kennung else nr
        if i is None or not 0 <= i < len(folge):
            raise ValueError("Das gibt es nicht mehr.")
        return folge, i

    def teil_loeschen(self, sid, liste, kennung=None, clip=None, nr=None, version=None) -> dict:
        """Clip-Zuordnung, Kommentar, Zeile im Quellraster oder Notiz. Die Videodatei bleibt, wo sie ist."""
        P = self.P
        with P.lock:
            p = P.szene_pfad(sid)
            self.bereit(p, version)
            d = json.loads(P.lesen(p))
            folge, i = self._teil_finden(d, liste, kennung, clip, nr)
            teil = {"text": d["notiz"]} if folge is None else folge[i]
            h = {"szene": sid, "liste": liste, "clip": clip, "nr": i, "szenen": []}
            if liste == "clips":
                h["raster"] = [r["id"] for r in d.get("raster") or [] if r.get("clip") == teil.get("id") and r.get("id")]
                titel = (teil.get("pfad") or "").split("/")[-1] or "Clip"
            elif liste == "raster":
                titel = next((str(w) for w in (teil.get("werte") or {}).values() if w), "") or "Leere Zeile"
            else:
                titel = str(teil.get("text") or "")
            nummer = self._anlegen(TEILE[liste], " ".join(titel.split())[:120], h, {"teil.json": als_json(teil)})
            self.bereit(p, version)
            if folge is None:
                d["notiz"] = ""
            else:
                del folge[i]
            for r in d.get("raster") or []:
                if liste == "clips" and r.get("id") in h["raster"]:
                    r["clip"] = ""
            if teil.get("id"):
                self._merken(self._schluessel_teil(h, teil), nummer)
            P.schreiben(p, als_json(d), P.version(p))
            SCHRITT("Szene")
            return {"id": nummer, "szene": sid}

    def datei_verwendung(self, pfad) -> dict:
        """Welche Szenen benutzen die Datei, und darf sie überhaupt gelöscht werden?"""
        p = self._im_projekt(pfad)
        v, clips = plattform.vergleichspfad(plattform.projekt_pfad(p, self.P.wurzel)), {}
        for sid, d in self.P.alle_szenen_daten().items():
            ids = [c.get("id") for c in d["clips"] if v in (plattform.vergleichspfad(c.get("pfad") or ""), self._aufgeloest(c.get("pfad")))]
            if ids:
                clips[sid] = ids
        return {"pfad": plattform.schraegstriche(plattform.projekt_pfad(p, self.P.wurzel)), "clips": clips}

    def _aufgeloest(self, rel):
        try:
            return plattform.vergleichspfad(plattform.projekt_pfad(self._im_projekt(rel), self.P.wurzel)) if rel else None
        except (OSError, ValueError):
            return None

    def datei_loeschen(self, pfad) -> dict:
        with self.P.lock:
            p = self._im_projekt(pfad)
            if not p.is_file():
                raise ValueError("Die Datei gibt es nicht mehr.")
            verwendung = self.datei_verwendung(pfad)
            o = self._neu()
            try:
                SCHRITT("Ordner")
                # keine Prüfsumme: Das Lesen könnte eine nur online vorhandene Aufnahme herunterladen
                kopf = self._kopf(o, "datei", p.name, {**verwendung, "szenen": []}, [{"name": p.name, "groesse": p.stat().st_size}])
                _fest_schreiben(o / EINTRAG, als_json(kopf).encode("utf-8"))
                SCHRITT(EINTRAG)
                if self._lesen(o.name) != kopf:
                    raise OSError("Der Papierkorb ließ sich nicht zuverlässig beschreiben. Es wurde nichts gelöscht.")
                einfuegen.einsetzen(p, o, p.name)
                SCHRITT("Datei")
            except Exception:
                if p.is_file():
                    self._verwerfen(o)
                raise
            return {"id": o.name, "pfad": verwendung["pfad"], "szenen": sorted(verwendung["clips"]), "titel": f"Datei „{p.name}“"}

    def rest_loeschen(self, sid) -> dict:
        """Szenendaten ohne Text"""
        with self.P.lock:
            if sid.lower() in self.orte():
                raise ValueError(f"{sid} steht noch im Skript.")
            self.bereit(self.P.szene_pfad(sid))
            d = self._daten_text(sid)
            nummer = self._daten_eintrag(sid, d)
            self._daten_weg(sid, d)
            return {"id": nummer, "titel": f"Daten von {sid}"}

    def _daten_eintrag(self, sid, d) -> str:
        return self._anlegen("daten", f"{sid} (Szenendaten ohne Text)", {"szenen": [sid]}, {f"daten_{sid}.json": d})

    # ---- Wiederherstellen
    def wiederherstellen(self, nr, kapitel=None) -> dict:
        """kapitel: Ziel, wenn es das alte nicht mehr gibt."""
        with self.P.lock:
            self._ordner(nr)
            e = self._lesen(nr)
            if e and e.get("zurueck"):
                raise ValueError("Das hat schon jemand zurückgeholt.")
            if e and e["art"] == "datei" and not self._vollstaendig(nr, e) and self._am_platz(e):
                self._zurueckgeholt(nr, e)
                return {"ids": {}, "beiseite": [], "pfad": e["herkunft"].get("neuer_pfad") or e["herkunft"]["pfad"], "art": "datei"}
            if not e or not self._vollstaendig(nr, e, genau=True):
                raise ValueError("Dieser Eintrag ist noch nicht vollständig angekommen. Bitte später noch einmal versuchen.")
            tu = {"szene": self._szene, "kapitel": self._kapitel, "datei": self._datei, "daten": self._daten}.get(e["art"])
            if not tu and e["art"] not in TEILE.values():
                raise ValueError("Diese Art von Eintrag kennt diese Version nicht. Bitte das Schnittpult aktualisieren.")
            r = {"ids": {}, "beiseite": [], "art": e["art"], **(tu or self._teil)(nr, e, kapitel)}
            self._zurueckgeholt(nr, e)
            return r

    def _zurueckgeholt(self, nr, e):
        e["zurueck"] = f"{_jetzt():%Y-%m-%dT%H:%M:%SZ}"
        _fest_schreiben(self.ordner / nr / EINTRAG, als_json(e).encode("utf-8"))
        SCHRITT("zurückgeholt")

    # ---- Ein anderes Gerät holt zurück, was dieses gelöscht hat
    # Kommt der alte Text wieder an, hält der Live-Abgleich ihn für einen verspäteten Stand aus der Cloud und wendet das
    # eigene Löschen noch einmal an. Erst die Markierung im Eintrag sagt, dass es Absicht war. Text und Markierung können
    # in jeder Reihenfolge ankommen, deshalb wird so lange nachgesehen, bis die Datei in Ruhe ist und das Teil enthält.
    @staticmethod
    def _schluessel_teil(h, teil) -> tuple:
        return "teil", h["szene"], h["liste"], h["clip"] or "", teil.get("id")

    def _schluessel(self, nr, e) -> tuple | None:
        h = e["herkunft"]
        try:
            return ("szene", h["szenen"][0]) if e["art"] == "szene" else \
                self._schluessel_teil(h, json.loads(self._inhalt(nr, "teil.json"))) if e["art"] in TEILE.values() else None
        except (OSError, ValueError, KeyError, IndexError, AttributeError):
            return None

    def _bekannt(self, k) -> dict[str, bool]:
        """Nummer -> zurückgeholt?, für alle Einträge zu diesem Teil"""
        return {nr: bool(e.get("zurueck")) for nr in self._nummern() if (e := self._lesen(nr)) and self._schluessel(nr, e) == k}

    def _merken(self, k, nr):
        if self.P.live and self.P.live.an:
            self.eigene[k] = {"da": {**self._bekannt(k), nr: False}, "aus": None}

    def nachsehen(self, geaendert: bool) -> bool:
        """Aus dem Takt des Live-Abgleichs. True, wenn etwas noch einmal zurückgeholt wurde."""
        live, getan = self.P.live, False
        for k, m in list(self.eigene.items()) if live else []:
            if geaendert:
                da = self._bekannt(k)
                # Kommt eintrag.json gerade in Stücken an, ist der Eintrag nicht weg, nur noch nicht lesbar
                da |= {nr: z for nr, z in m["da"].items() if nr not in da and (self.ordner / nr).is_dir() and not self._lesen(nr)}
                neu = [nr for nr, z in da.items() if z and not m["da"].get(nr)]
                if neu:
                    m["aus"] = max(neu)
                elif any(nr not in m["da"] for nr in da):  # inzwischen wieder gelöscht
                    m["aus"] = None
                m["da"] = da
                if not da:
                    del self.eigene[k]
                    continue
            if not m["aus"]:
                continue
            e = self._lesen(m["aus"])
            if not e:
                continue
            try:
                getan |= self._noch_einmal(k, m["aus"], e)
            except ValueError:  # Datei kommt gerade an, Clip fehlt noch: nächste Runde
                pass
        return getan

    def _noch_einmal(self, k, nr, e) -> bool:
        P, live, h = self.P, self.P.live, e["herkunft"]
        p = P.kapitel_pfad(h["kapitel"]) if k[0] == "szene" else P.szene_pfad(k[1])
        rel = p.relative_to(P.wurzel).as_posix()
        if k[0] == "szene":
            fehlt = k[1].lower() not in self.orte()
        elif rel in live.stand:
            d = json.loads(live.stand[rel]["text"])
            if k[2] == "kommentare":
                d = next((c for c in d.get("clips") or [] if c.get("id") == k[3]), {})
            fehlt = not any(x.get("id") == k[4] for x in d.get(k[2]) or [])
        else:
            fehlt = False
        if rel not in live.stand:
            del self.eigene[k]
            return False
        ruhig = live.linien[rel].stand == live.stand[rel]["version"] and rel not in live.unfertig and rel not in live.fort
        m = self.eigene[k]
        if not ruhig or fehlt:
            m["ruhe"] = None
        elif m.get("ruhe") is None:
            m["ruhe"] = live.uhr()
        elif live.uhr() - m["ruhe"] > NACHSEHEN:
            del self.eigene[k]
        if not ruhig or not fehlt or not self._vollstaendig(nr, e, genau=True):
            return False
        (self._szene if k[0] == "szene" else self._teil)(nr, e, None, nochmal=True)
        return True

    def _inhalt(self, nr, name) -> str:
        return (self.ordner / nr / name).read_bytes().decode("utf-8")

    def _daten_hin(self, sid, text) -> list[str]:
        """Szenendatei schreiben. Liegen dort andere Daten (z. B. von 1.5 neu angelegt), kommen die erst in den Papierkorb."""
        p, beiseite = self.P.szene_pfad(sid), []
        if self.P.gibt_es(p):
            self.bereit(p)
            da = self.P.lesen(p)
            if da == text:
                return []
            self._daten_eintrag(sid, da)
            beiseite = [sid]
        self._hin(p, text)
        return beiseite

    def _hin(self, p: Path, text):
        self.P.schreiben(p, text, self.P.version(p))
        _sichern(p)
        if plattform.text_lesen(p) != text:
            raise OSError("Das Wiederhergestellte ließ sich nicht zurücklesen. Der Eintrag bleibt im Papierkorb.")
        SCHRITT(p.name)

    def _neue_ids(self, ids, belegt) -> dict:
        neu, vergeben = {}, list(ids)
        for sid in ids:
            if sid.lower() in belegt:
                neu[sid] = self.naechste_id(vergeben)
                vergeben.append(neu[sid])
        return neu

    def _szene(self, nr, e, kapitel, nochmal=False) -> dict:
        P, h = self.P, e["herkunft"]
        [sid] = h["szenen"]
        block, name = self._inhalt(nr, "skript.md"), f"daten_{sid}.json"
        d = self._inhalt(nr, name) if any(x["name"] == name for x in e["dateien"]) else None
        f = P.kapitel_pfad(kapitel or h["kapitel"])
        if not P.gibt_es(f):
            raise KapitelFehlt("Das Kapitel dieser Szene gibt es nicht mehr. Bitte ein anderes wählen.")
        self.bereit(f)
        text = P.lesen(f)
        szenen, z = P.szenen_parsen(text), text.split("\n")
        schon = any(s["id"] == sid and "\n".join(z[s["start"]:s["ende"] + 1]).strip() == block.strip() for s in szenen)
        if schon and self._daten_text(sid) == d:  # schon zurückgeholt, nur der Eintrag blieb liegen
            return {"kapitel": f.name, "szene": sid, "text": text, "version": P.version(f)}
        ids = self._neue_ids([sid], self.orte())
        neu = ids.get(sid, sid)
        beiseite = self._daten_hin(neu, d) if d is not None and not (nochmal and self._daten_text(sid) is not None) else []
        stelle = h.get("stelle") if f.name == h["kapitel"] else None
        text = zuruecksetzen(text, umnummern(block, ids), stelle, szenen)
        self._hin(f, text)
        return {"ids": ids, "beiseite": beiseite, "kapitel": f.name, "szene": neu, "text": text, "version": P.version(f)}

    def _kapitel(self, nr, e, _) -> dict:
        P, h = self.P, e["herkunft"]
        text, f = self._inhalt(nr, "skript.md"), P.kapitel_pfad(h["kapitel"])
        stamm, n = f.stem, 2
        while P.gibt_es(f) and P.lesen(f) != text:
            f = P.kapitel_pfad(f"{stamm}-{n}.md")
            n += 1
        belegt = {i for i, wo in self.orte().items() if set(wo) - {f.name}}
        ids = {} if P.gibt_es(f) else self._neue_ids(h["szenen"], belegt)
        beiseite = []
        for x in e["dateien"]:
            if m := re.fullmatch(r"daten_(.+)\.json", x["name"]):
                if P.gibt_es(f) and m[1].lower() in belegt:
                    continue  # schon zurückgeholt; diese Daten gehören der gleichnamigen Szene im anderen Kapitel
                beiseite += self._daten_hin(ids.get(m[1], m[1]), self._inhalt(nr, x["name"]))
        if not P.gibt_es(f):
            self._hin(f, umnummern(text, ids))
        return {"ids": ids, "beiseite": beiseite, "kapitel": f.name}

    def _teil(self, nr, e, _, nochmal=False) -> dict:
        P, h = self.P, e["herkunft"]
        teil, p, sid, liste = json.loads(self._inhalt(nr, "teil.json")), P.szene_pfad(h["szene"]), h["szene"], h["liste"]
        if not P.gibt_es(p):
            if self.geloescht(sid) or sid.lower() not in self.orte():
                raise ValueError(f"Die Szene {sid} gibt es nicht mehr. Bitte zuerst die Szene wiederherstellen.")
            d = {"status": "geplant", "notiz": "", "clips": [], "raster": []}
        else:
            self.bereit(p)
            d = json.loads(P.lesen(p))
        if liste == "notiz":
            da = (d.get("notiz") or "")
            d["notiz"] = da if teil["text"] in da else f"{da}\n{teil['text']}" if da.strip() else teil["text"]
        else:
            ort = d
            if liste == "kommentare":
                ort = next((c for c in d.get("clips") or [] if c.get("id") == h["clip"]), None)
                if not ort:
                    raise ValueError("Den Clip zu diesem Kommentar gibt es in der Szene nicht mehr. Bitte zuerst den Clip wiederherstellen.")
            folge = ort.setdefault(liste, [])
            if teil not in folge:
                if teil.get("id") and any(x.get("id") == teil["id"] for x in folge):
                    teil["id"] += "-" + secrets.token_hex(2)
                folge.insert(min(h["nr"], len(folge)), teil)
            for r in d.get("raster") or [] if liste == "clips" else []:
                if r.get("id") in h.get("raster", []) and not r.get("clip"):
                    r["clip"] = teil["id"]
        self._hin(p, als_json(d))
        return {"szene": sid}

    def _datei(self, nr, e, _) -> dict:
        P, h = self.P, e["herkunft"]
        quelle, ziel = self.ordner / nr / e["dateien"][0]["name"], self._im_projekt(h.get("neuer_pfad") or h["pfad"])
        if ziel.exists() and os.path.samefile(quelle, ziel):  # Absturz zwischen Verlinken und Entfernen
            return {"pfad": h.get("neuer_pfad") or h["pfad"]}
        ziel.parent.mkdir(parents=True, exist_ok=True)
        name = einfuegen.freier_name(ziel.parent, ziel.name)
        if name != ziel.name:  # erst merken und die Verweise umstellen, dann umbenennen
            ziel = ziel.with_name(name)
            self._umlenken(nr, e, ziel)
        elif h.get("neuer_pfad"):
            self._verweise(h, h["neuer_pfad"])
        wirklich = einfuegen.einsetzen(quelle, ziel.parent, name)
        SCHRITT("Datei")
        if wirklich != name:  # im selben Augenblick kam eine gleichnamige Datei dazu
            self._umlenken(nr, e, ziel.with_name(wirklich))
        return {"pfad": h.get("neuer_pfad") or h["pfad"], "szenen": sorted(h.get("clips") or {})}

    def _umlenken(self, nr, e, ziel):
        h = e["herkunft"]
        alt = h.get("neuer_pfad")
        h["neuer_pfad"] = plattform.schraegstriche(plattform.projekt_pfad(ziel, self.P.wurzel))
        h["frueher"] = [*(h.get("frueher") or []), *([alt] if alt else [])]
        _fest_schreiben(self.ordner / nr / EINTRAG, als_json(e).encode("utf-8"))
        SCHRITT(EINTRAG)
        self._verweise(h, h["neuer_pfad"])

    def _verweise(self, h, neu):
        """Nur die Clips, die beim Löschen auf diese Datei zeigten. Wer inzwischen die neue Datei am alten Platz benutzt, bleibt dort."""
        alte = {plattform.vergleichspfad(x) for x in (h["pfad"], *(h.get("frueher") or []))}
        for sid, ids in (h.get("clips") or {}).items():
            p = self.P.szene_pfad(sid)
            if not self.P.gibt_es(p):
                continue
            d = json.loads(self.P.lesen(p))
            treffer = [c for c in d.get("clips") or [] if c.get("id") in ids and plattform.vergleichspfad(c.get("pfad") or "") in alte]
            if treffer:
                self.bereit(p)
                for c in treffer:
                    c["pfad"] = neu
                self._hin(p, als_json(d))

    def _daten(self, nr, e, kapitel) -> dict:
        [sid] = e["herkunft"]["szenen"]
        d, orte = self._inhalt(nr, f"daten_{sid}.json"), self.orte()
        if sid.lower() in orte and self._daten_text(sid) in (None, d):  # der Text ist wieder da
            self._daten_hin(sid, d)
            return {"szene": sid, "kapitel": orte[sid.lower()][0]}
        if not kapitel:
            raise KapitelFehlt("Zu diesen Daten gibt es keinen Text mehr. In welches Kapitel soll die Szene?")
        ids = self._neue_ids([sid], orte)
        neu = ids.get(sid, sid)
        beiseite = self._daten_hin(neu, d)
        return {"ids": ids, "beiseite": beiseite, **self.rest_zurueckholen(neu, kapitel)}

    def rest_zurueckholen(self, sid, kapitel) -> dict:
        """Szenendaten ohne Text bekommen am Ende des Kapitels wieder eine Szene."""
        P = self.P
        with P.lock:
            if sid.lower() in self.orte():
                raise ValueError(f"{sid} steht schon im Skript.")
            if self._daten_text(sid) is None:
                raise ValueError(f"Von {sid} gibt es keine Daten mehr.")
            f = P.kapitel_pfad(kapitel)
            self.bereit(f)
            text = P.lesen(f)
            text = zuruecksetzen(text, f'::: szene {sid} "Zurückgeholt"\nBILD: \nOFF: \n:::', {}, P.szenen_parsen(text))
            self._hin(f, text)
            return {"kapitel": f.name, "szene": sid, "text": text, "version": P.version(f)}

    def daten_zurueck(self, sid) -> dict:
        """Der Text einer Szene ist wieder da (Rückgängig im Textfeld), ihre Daten liegen aber noch im Papierkorb."""
        with self.P.lock:
            e = self.geloescht(sid)
            if not e or not e["da"]:
                raise ValueError(f"Von {sid} liegen keine Daten im Papierkorb.")
            if sid.lower() not in self.orte():
                raise ValueError(f"{sid} steht nicht im Skript.")
            if self._daten_text(sid) is not None:
                raise ValueError(f"{sid} hat schon wieder eigene Daten.")
            if e["art"] == "daten":
                return self.wiederherstellen(e["id"])
            self._daten_hin(sid, self._inhalt(e["id"], f"daten_{sid}.json"))
            return {"szene": sid, "ids": {}, "beiseite": []}  # der Eintrag bleibt: Sein Text kann ein anderer sein

    # ---- Endgültig löschen und aufräumen
    def _entfernen(self, nr):
        o = self.ordner / nr
        for wurzel, ordner, dateien in os.walk(o, topdown=False):
            for d in sorted(dateien):
                if Path(wurzel) != o or d != EINTRAG:
                    _weg(Path(wurzel) / d)
                    SCHRITT(f"weg {d}")
            for d in ordner:
                p = Path(wurzel) / d
                try:
                    p.unlink() if p.is_symlink() else p.rmdir()
                except OSError:
                    pass
        _weg(o / EINTRAG)
        SCHRITT(f"weg {EINTRAG}")
        try:
            o.rmdir()
        except OSError:  # schon weg, oder es kam gerade noch etwas an
            pass

    def endgueltig(self, nr):
        with self.P.lock:
            self._ordner(nr)
            self._entfernen(nr)

    def aufraeumen(self, jetzt=None):
        """Nach 30 Tagen. Videodateien nie von selbst: Verlorene Aufnahmen kann man nicht nachdrehen."""
        import server
        jetzt = jetzt or _jetzt()
        for nr in self._nummern():
            with self.P.lock:
                e = self._lesen(nr)
                am = e and _zeit(e.get("am"))
                if not am or am > jetzt or jetzt - am <= datetime.timedelta(days=TAGE):
                    continue
                try:
                    da = {p.relative_to(self.ordner / nr).as_posix() for p in (self.ordner / nr).rglob("*")}
                except OSError:
                    continue
                soll = {EINTRAG, *(d["name"] for d in e["dateien"])}
                if da != soll and not (e.get("zurueck") and da < soll) or not e.get("zurueck") and not self._vollstaendig(nr, e) \
                        or any(Path(n).suffix.lower() in server.MEDIEN_ENDUNGEN for n in da):
                    continue
                try:
                    self._entfernen(nr)
                except OSError:
                    pass
