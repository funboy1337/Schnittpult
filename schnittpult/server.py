#!/usr/bin/env python3
"""Schnittpult – lokales Werkzeug für Skript + Filmmaterial.

Nur Python-Standardbibliothek. Start:  python3 schnittpult/server.py [PROJEKTORDNER] [--port 8765]
Läuft ausschließlich auf 127.0.0.1.
"""
import argparse
import atexit
import csv
import hashlib
import html
import io
import json
import os
import re
import subprocess
import sys
import threading
import time
import urllib.parse
import webbrowser

from http import HTTPStatus
from http.server import BaseHTTPRequestHandler
from pathlib import Path

import abgleich
import einfuegen
import ordnen
import papierkorb
import plattform
from plattform import sicher_schreiben, text_lesen

HIER = Path(__file__).resolve().parent
STATIC = (HIER / "static").resolve()  # im Mac-App-Paket ein Verweis von Contents/Frameworks nach Contents/Resources

MEDIEN_ENDUNGEN = {
    ".mp4", ".m4v", ".mov", ".webm", ".mkv", ".avi", ".mts", ".m2ts", ".mxf", ".ogv",
    ".mp3", ".wav", ".m4a", ".aac", ".ogg", ".flac", ".opus",
    ".jpg", ".jpeg", ".png", ".gif", ".webp", ".tif", ".tiff",
}
AUDIO_ENDUNGEN = {".mp3", ".wav", ".m4a", ".aac", ".ogg", ".flac", ".opus"}
BILD_ENDUNGEN = {".jpg", ".jpeg", ".png", ".gif", ".webp", ".tif", ".tiff"}

SZENE_START = re.compile(
    r'^:::\s*szene\s+([A-Za-z0-9][A-Za-z0-9_\-]*)\s*(?:"([^"]*)")?\s*(.*)$', re.IGNORECASE
)
SZENE_ENDE = re.compile(r"^:::\s*$")
DAUER_ATTR = re.compile(r"dauer\s*=\s*([0-9:.,]+)\s*(s|sek|min|m)?", re.IGNORECASE)
GESPROCHEN = re.compile(r"^\s*(?:[-*>]\s*)?\**\s*(OFF|O-TON|SPRECHER|INTERVIEW)\s*\**\s*:", re.IGNORECASE)

STANDARD_PROJEKT = {
    "titel": "Unbenanntes Projekt",
    "woerter_pro_minute": 130,
    "status": [
        {"id": "geplant", "name": "geplant", "farbe": "#8a8f98"},
        {"id": "gedreht", "name": "gedreht", "farbe": "#d9a400"},
        {"id": "rohschnitt", "name": "Rohschnitt", "farbe": "#e07b28"},
        {"id": "feinschnitt", "name": "Feinschnitt", "farbe": "#3d7fd9"},
        {"id": "fertig", "name": "fertig", "farbe": "#2e9d57"},
    ],
    "materialordner": ["material"],
    "quellraster": [],
    "rechteliste_spalten": [],
}

PROJEKT_FELDER = ("titel", "quellraster", "status", "woerter_pro_minute", "materialordner", "rechteliste_spalten",
                  "rechteliste_bedingung")


# ----------------------------------------------------------------- Hilfen

def jetzt_version(p: Path) -> str:
    try:
        st = p.stat()
        return f"{st.st_mtime_ns}-{st.st_size}"
    except FileNotFoundError:
        return ""


def dauer_parsen(wert: str, einheit: str | None) -> float | None:
    wert = wert.replace(",", ".")
    try:
        if ":" in wert:
            teile = [float(x) for x in wert.split(":")]
            s = 0.0
            for t in teile:
                s = s * 60 + t
            return s
        zahl = float(wert)
    except ValueError:
        return None
    if einheit and einheit.lower() in ("min", "m"):
        return zahl * 60
    return zahl


def zeit_format(sek: float) -> str:
    sek = int(round(sek))
    if sek >= 3600:
        return f"{sek // 3600}:{sek % 3600 // 60:02d}:{sek % 60:02d}"
    return f"{sek // 60}:{sek % 60:02d}"


PROXY_SCHLANGE = threading.Semaphore(1)
LAUFENDE: set = set()  # laufende ffmpeg-Umwandlungen, beim Beenden abbrechen


@atexit.register
def umwandlungen_abbrechen():
    for proz in list(LAUFENDE):
        proz.terminate()


class Projekt:
    def __init__(self, wurzel: Path):
        self.wurzel = wurzel.resolve()
        self.skript = self.wurzel / "skript"
        self.szenen = self.wurzel / "szenen"
        self.cache = self.wurzel / ".cache"
        self.lock = threading.RLock()
        self.live: abgleich.Abgleich | None = None  # siehe live_starten()
        self.ffmpeg = plattform.programm_finden("ffmpeg")
        self.ffprobe = plattform.programm_finden("ffprobe")
        self._proxys: dict[str, dict] = {}
        self._kopierer: einfuegen.Kopierer | None = None
        self._probe_cache: dict[str, dict] = {}
        self.papierkorb = papierkorb.Papierkorb(self)
        self.ordnen = ordnen.Ordnen(self)

    # ---- Konfiguration
    @property
    def datei(self) -> Path:
        return self.wurzel / "projekt.json"

    def konfig(self) -> dict:
        daten = dict(STANDARD_PROJEKT)
        if self.gibt_es(self.datei):
            daten.update(json.loads(self.lesen(self.datei)))
        return daten

    @property
    def kopierer(self) -> einfuegen.Kopierer:
        """Kopiert eingefügte Dateien von außerhalb in den Projektordner."""
        if not self._kopierer:
            with self.lock:
                if not self._kopierer:
                    self._kopierer = einfuegen.Kopierer(self, self.live.e.get("geraet") if self.live else None)
        return self._kopierer

    def kopiert_gerade(self) -> bool:
        return bool(self._kopierer and self._kopierer.laeuft())

    # ---- Dateien: mit Live-Abgleich gilt der geprüfte Stand, nicht eine halb angekommene Datei
    def live_starten(self) -> "Projekt":
        self.live = abgleich.Abgleich(self).starten()
        return self

    def _live_stand(self, p: Path) -> dict | None:
        return self.live.frisch(p.relative_to(self.wurzel).as_posix()) if self.live and self.live.an else None

    def gibt_es(self, p: Path) -> bool:
        return bool(self._live_stand(p)) or p.exists()

    def lesen(self, p: Path) -> str:
        s = self._live_stand(p)
        return s["text"] if s else text_lesen(p)

    def version(self, p: Path) -> str:
        return abgleich.version_von(self.lesen(p)) if self.gibt_es(p) else ""

    def schreiben(self, p: Path, text: str, grundlage: str | None = None) -> str:
        if self.live and self.live.an:
            return self.live.schreiben(p.relative_to(self.wurzel).as_posix(), text, grundlage)
        sicher_schreiben(p, text.encode("utf-8"))
        return self.version(p)

    def entfernen(self, p: Path):
        if self.live and self.live.an:
            return self.live.loeschen(p.relative_to(self.wurzel).as_posix())
        plattform.entfernen(p)

    def dateien(self, ordner: Path, endung: str) -> list[Path]:
        if self.live and self.live.an:
            with self.lock:
                rel = ordner.relative_to(self.wurzel).as_posix() + "/"
                return sorted(self.wurzel / r for r in self.live.stand if r.startswith(rel) and r not in self.live.kopien)
        return sorted(ordner.glob("*" + endung))

    def wurzeln(self) -> list[Path]:
        """Ordner, aus denen Medien ausgeliefert werden dürfen."""
        liste = [self.wurzel]
        for eintrag in self.konfig().get("materialordner", []):
            p = plattform.im_projekt(self.wurzel, eintrag)
            if p not in liste:
                liste.append(p)
        return liste

    def medium_pfad(self, rel: str) -> Path | None:
        p = plattform.im_projekt(self.wurzel, rel)
        if p.suffix.lower() not in MEDIEN_ENDUNGEN or self.papierkorb.ordner in p.parents:
            return None
        for w in self.wurzeln():
            if p == w or w in p.parents:
                return p if p.is_file() else None
        return None

    # ---- Kapitel
    def kapitel_liste(self) -> list[dict]:
        self.skript.mkdir(parents=True, exist_ok=True)
        aus = []
        for f in self.dateien(self.skript, ".md"):
            text = self.lesen(f)
            titel = f.stem
            for zeile in text.splitlines():
                if zeile.startswith("# "):
                    titel = zeile[2:].strip()
                    break
            aus.append({"datei": f.name, "titel": titel, "version": abgleich.version_von(text)})
        folge = self.konfig().get("kapitelfolge")
        platz = {plattform.nfc(n): i for i, n in enumerate(folge if isinstance(folge, list) else []) if isinstance(n, str)}
        return sorted(aus, key=lambda k: platz.get(plattform.nfc(k["datei"]), len(platz) + 1))  # die übrigen nach Dateiname

    def kapitel_pfad(self, name: str) -> Path:
        """Umlaute dürfen zerlegt (NFD, vom Mac) oder zusammengesetzt ankommen; gemeint ist die Datei auf der Platte."""
        if not re.fullmatch(r"[A-Za-z0-9äöüÄÖÜß_\-.]+\.md", plattform.nfc(name)) or name.startswith("."):
            raise ValueError("Ungültiger Dateiname")
        if not name.isascii():  # nicht exists(): macOS findet die Datei unter beiden Formen, zählen muss der echte Name
            try:
                namen = os.listdir(self.skript)
            except OSError:
                namen = []
            if name not in namen:
                name = next((n for n in namen if plattform.nfc(n) == plattform.nfc(name)), name)
        return self.skript / name

    def szenen_parsen(self, text: str) -> list[dict]:
        wpm = float(self.konfig().get("woerter_pro_minute") or 130)
        szenen, aktuell, inhalt = [], None, []
        zeilen = text.split("\n")  # wie die Oberfläche; splitlines() trennt auch an exotischen Zeichen

        def abschliessen(endzeile):
            if not aktuell:
                return
            gesprochen = [z for z in inhalt if GESPROCHEN.match(z)]
            basis = gesprochen if gesprochen else inhalt
            woerter = sum(len(re.findall(r"\w+", GESPROCHEN.sub("", z))) for z in basis)
            aktuell["woerter"] = woerter
            aktuell["ende"] = endzeile
            if aktuell.get("dauer_fest") is not None:
                aktuell["dauer"] = aktuell["dauer_fest"]
            else:
                aktuell["dauer"] = round(woerter / wpm * 60, 1)
            szenen.append(aktuell)

        for i, z in enumerate(zeilen):
            m = SZENE_START.match(z.strip())
            if m:
                abschliessen(i - 1)
                rest = m.group(3) or ""
                dm = DAUER_ATTR.search(rest)
                aktuell = {
                    "id": m.group(1),
                    "titel": m.group(2) or "",
                    "start": i,
                    "dauer_fest": dauer_parsen(dm.group(1), dm.group(2)) if dm else None,
                }
                inhalt = []
                continue
            if SZENE_ENDE.match(z.strip()) and aktuell:
                abschliessen(i)
                aktuell, inhalt = None, []
                continue
            if aktuell is not None:
                inhalt.append(z)
        abschliessen(len(zeilen) - 1)
        return szenen

    # ---- Szenen-Daten
    def szene_pfad(self, sid: str) -> Path:
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_\-]*", sid):
            raise ValueError("Ungültige Szenen-ID")
        return self.szenen / f"{sid}.json"

    def szene_laden(self, sid: str) -> dict:
        p = self.szene_pfad(sid)
        if self.gibt_es(p):
            d = json.loads(self.lesen(p))
        else:
            d = {"status": "geplant", "clips": [], "raster": [], "notiz": ""}
        d.setdefault("clips", [])
        d.setdefault("raster", [])
        d.setdefault("status", "geplant")
        d["id"] = sid
        d["version"] = self.version(p)
        return d

    def clips_ergaenzen(self, d: dict) -> dict:
        im_papierkorb = None
        for c in d["clips"]:
            mp = self.medium_pfad(c.get("pfad", ""))
            c["_vorhanden"] = bool(mp)
            if mp:
                c["_info"] = self.probe(mp)
                c["_im_projekt"] = self.wurzel in mp.parents
                continue
            if im_papierkorb is None:
                im_papierkorb = self.papierkorb.dateien()
            if nr := im_papierkorb.get(plattform.vergleichspfad(c.get("pfad", ""))):
                c["_papierkorb"] = nr
        return d

    def alle_szenen_daten(self) -> dict[str, dict]:
        aus = {}
        if self.szenen.exists():
            for f in self.dateien(self.szenen, ".json"):
                try:
                    aus[f.stem] = self.szene_laden(f.stem)
                except (ValueError, json.JSONDecodeError):
                    pass
        return aus

    # ---- Übersicht
    def uebersicht(self) -> dict:
        daten = self.alle_szenen_daten()
        kapitel, gesehen, doppelt = [], {}, []
        gesamt = 0.0
        for k in self.kapitel_liste():
            text = self.lesen(self.skript / k["datei"])
            sz = self.szenen_parsen(text)
            zaehler: dict[str, int] = {}
            liste = []
            for s in sz:
                d = daten.get(s["id"], {"status": "geplant", "clips": [], "raster": []})
                if s["id"] in gesehen:
                    doppelt.append({"id": s["id"], "kapitel": [gesehen[s["id"]], k["datei"]]})
                gesehen[s["id"]] = k["datei"]
                zaehler[d["status"]] = zaehler.get(d["status"], 0) + 1
                roh = sum(1 for c in d["clips"] if c.get("art") == "roh")
                bearb = sum(1 for c in d["clips"] if c.get("art") == "bearbeitet")
                fehlend = sum(1 for c in d["clips"] if not self.medium_pfad(c.get("pfad", "")))
                liste.append({
                    "id": s["id"], "titel": s["titel"], "status": d["status"], "dauer": s["dauer"],
                    "dauer_fest": s["dauer_fest"] is not None, "roh": roh, "bearbeitet": bearb,
                    "fehlend": fehlend, "raster": len(d["raster"]),
                })
            dauer = sum(s["dauer"] for s in sz)
            gesamt += dauer
            kapitel.append({**k, "szenen": liste, "zaehler": zaehler, "dauer": dauer})
        verwaist = sorted(set(daten) - set(gesehen))
        return {"kapitel": kapitel, "gesamtdauer": gesamt, "doppelt": doppelt, "verwaist": verwaist}

    # ---- Material
    def probe(self, p: Path) -> dict:
        schluessel = f"{p}:{jetzt_version(p)}"
        if schluessel in self._probe_cache:
            return self._probe_cache[schluessel]
        info = {}
        if plattform.nur_online(p):  # nicht herunterladen, nur um die Länge anzuzeigen
            return {"nur_online": True}
        if self.ffprobe and p.suffix.lower() not in BILD_ENDUNGEN:
            try:
                r = subprocess.run(
                    [self.ffprobe, "-v", "error", "-print_format", "json", "-show_format",
                     "-show_streams", str(p)], capture_output=True, timeout=20,
                    **plattform.prozess_optionen())
                j = json.loads(r.stdout or b"{}")
                info["dauer"] = float(j.get("format", {}).get("duration") or 0) or None
                tags = j.get("format", {}).get("tags", {}) or {}
                if tags.get("timecode"):
                    info["timecode"] = tags["timecode"]
                for st in j.get("streams", []):
                    if "timecode" not in info and (st.get("tags") or {}).get("timecode"):
                        info["timecode"] = st["tags"]["timecode"]
                    if st.get("codec_type") == "video" and "breite" not in info:
                        info["breite"], info["hoehe"] = st.get("width"), st.get("height")
                        info["codec"] = st.get("codec_name")
                        fr = st.get("avg_frame_rate") or "0/1"
                        try:
                            a, b = fr.split("/")
                            info["fps"] = round(float(a) / float(b), 3) if float(b) else None
                        except ValueError:
                            pass
                    if st.get("codec_type") == "audio" and "audio" not in info:
                        info["audio"] = st.get("codec_name")
            except (OSError, subprocess.SubprocessError, json.JSONDecodeError):
                pass
        self._probe_cache[schluessel] = info
        return info

    def vorschaubild(self, p: Path) -> Path | None:
        if plattform.nur_online(p):  # auch Fotos nicht herunterladen, nur um ein Vorschaubild zu zeigen
            return None
        if p.suffix.lower() in BILD_ENDUNGEN:
            return p
        if not self.ffmpeg or p.suffix.lower() in AUDIO_ENDUNGEN:
            return None
        h = hashlib.sha1(f"{p}:{jetzt_version(p)}".encode()).hexdigest()[:20]
        ziel = self.cache / "vorschau" / f"{h}.jpg"
        if ziel.exists():
            return ziel
        ziel.parent.mkdir(parents=True, exist_ok=True)
        dauer = self.probe(p).get("dauer") or 0
        t = min(2.0, dauer / 3) if dauer else 0
        tmp = ziel.with_suffix(".tmp.jpg")
        try:
            subprocess.run(
                [self.ffmpeg, "-v", "error", "-y", "-ss", f"{t:.2f}", "-i", str(p), "-frames:v", "1",
                 "-vf", "scale=320:-2", "-q:v", "4", str(tmp)], capture_output=True, timeout=30,
                **plattform.prozess_optionen())
            if tmp.exists():
                plattform.ersetzen(tmp, ziel)
                return ziel
        except (OSError, subprocess.SubprocessError):
            pass
        return ziel if ziel.exists() else None

    # ---- Vorschau-Proxy (nur wenn die Anzeige-Engine H.264/AAC nicht kann, siehe static/app.js)
    def proxy(self, p: Path) -> dict:
        """Startet bei Bedarf die Umwandlung nach WebM in .cache/proxy. Das Original bleibt unberührt."""
        h = hashlib.sha1(f"{p}:{jetzt_version(p)}".encode()).hexdigest()[:20]
        ziel = self.cache / "proxy" / f"{h}.webm"
        if ziel.exists():
            return {"status": "fertig", "datei": ziel}
        if not self.ffmpeg:
            return {"status": "fehler", "text": "Für die Vorschau dieses Formats fehlt ffmpeg."}
        with self.lock:
            z = self._proxys.get(h)
            if z is None or (z["status"] == "fertig"):  # fertig, aber Datei weg: Cache wurde geleert
                z = self._proxys[h] = {"status": "laeuft", "prozent": 0}
                threading.Thread(target=self._proxy_bauen, args=(p, ziel, z), daemon=True).start()
            elif z["status"] == "fehler":
                del self._proxys[h]  # nächster Klick versucht es noch einmal
        return z

    def _proxy_bauen(self, p: Path, ziel: Path, z: dict):
        tmp = ziel.with_suffix(".tmp.webm")
        ton = p.suffix.lower() in AUDIO_ENDUNGEN
        bild = ["-vn"] if ton else [
            "-map", "0:v:0", "-vf", "scale=trunc(min(1280\\,iw)/2)*2:-2", "-c:v", "libvpx", "-deadline", "realtime",
            "-cpu-used", "8", "-b:v", "2M", "-g", "50", "-pix_fmt", "yuv420p"]
        with PROXY_SCHLANGE:  # eine Umwandlung zurzeit
            try:
                ziel.parent.mkdir(parents=True, exist_ok=True)
                dauer = self.probe(p).get("dauer") or 0
                proz = subprocess.Popen(
                    [self.ffmpeg, "-v", "error", "-nostats", "-progress", "pipe:1", "-y", "-i", str(p), *bild,
                     "-map", "0:a:0?", "-c:a", "libopus", "-b:a", "96k", "-ac", "2", "-sn", "-dn", str(tmp)],
                    stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, **plattform.prozess_optionen())
                LAUFENDE.add(proz)
                with proz:
                    for zeile in proz.stdout:
                        m = re.match(rb"out_time_us=(\d+)", zeile)
                        if m and dauer:
                            z["prozent"] = min(99, int(int(m.group(1)) / 1e4 / dauer))
                ok = proz.returncode == 0
                LAUFENDE.discard(proz)
                if not ok:
                    raise OSError("ffmpeg")
                plattform.ersetzen(tmp, ziel)
                z["status"] = "fertig"
            except OSError:
                z.update(status="fehler", text="Die Vorschau konnte nicht erzeugt werden.")
                try:
                    tmp.unlink(missing_ok=True)
                except OSError:
                    pass

    def scannen(self) -> dict:
        belegt: dict[str, list[str]] = {}
        for sid, d in self.alle_szenen_daten().items():
            for c in d["clips"]:
                belegt.setdefault(plattform.vergleichspfad(c.get("pfad", "")), []).append(sid)
        neu, alle = [], 0
        for w in self.wurzeln():
            if not w.exists():
                continue
            for wurzel, ordner, dateien in os.walk(w):
                ordner[:] = [o for o in ordner if not o.startswith(".") and Path(wurzel) / o != self.papierkorb.ordner]
                for f in sorted(dateien):
                    p = Path(wurzel) / f
                    if p.suffix.lower() not in MEDIEN_ENDUNGEN or f.startswith("."):
                        continue
                    rel = plattform.projekt_pfad(p, self.wurzel)
                    if rel.startswith("skript") or rel.startswith(".cache"):
                        continue
                    alle += 1
                    if plattform.vergleichspfad(rel) in belegt:
                        continue
                    teile = Path(rel).parts
                    art = "bearbeitet" if any(t.lower() in ("bearbeitet", "schnitt", "export") for t in teile) else "roh"
                    vm = re.search(r"[_\-. ]v(\d+)", p.stem, re.IGNORECASE)
                    sm = re.match(r"([A-Za-z]+\d+[A-Za-z]?)[_\- ]", p.name)
                    neu.append({
                        "pfad": rel, "art": art, "version": int(vm.group(1)) if vm else (1 if art == "bearbeitet" else None),
                        "szene_vorschlag": sm.group(1) if sm else None,
                        "groesse": p.stat().st_size, **self.probe(p),
                    })
            # nur erste Ebene der Wurzeln doppelt vermeiden
        # Dubletten (z. B. material liegt im Projekt und ist zusätzlich Wurzel) entfernen
        eindeutig = {n["pfad"]: n for n in neu}
        return {"neu": list(eindeutig.values()), "gesamt": alle,
                "ffmpeg": bool(self.ffmpeg), "ffprobe": bool(self.ffprobe)}

    # ---- Exporte
    def quellen_csv(self, nur_rechte: bool) -> bytes:
        k = self.konfig()
        spalten = k.get("quellraster", [])
        if nur_rechte and k.get("rechteliste_spalten"):
            ids = k["rechteliste_spalten"]
            spalten = [s for s in spalten if s["id"] in ids]
        daten = self.alle_szenen_daten()
        puffer = io.StringIO()
        w = csv.writer(puffer, delimiter=";", quoting=csv.QUOTE_MINIMAL)
        w.writerow(["Kapitel", "Szene", "Szenentitel", "Clip", "Clip-Art", "Version"] + [s["name"] for s in spalten])
        for kap in self.kapitel_liste():
            text = self.lesen(self.skript / kap["datei"])
            for s in self.szenen_parsen(text):
                d = daten.get(s["id"])
                if not d:
                    continue
                clips = {c.get("id"): c for c in d["clips"]}
                for zeile in d["raster"]:
                    werte = zeile.get("werte", {})
                    if nur_rechte:
                        pruef = k.get("rechteliste_bedingung") or []
                        if pruef and not any((werte.get(x) or "").strip() for x in pruef):
                            continue
                    c = clips.get(zeile.get("clip")) or {}
                    w.writerow([kap["titel"], s["id"], s["titel"], c.get("pfad", ""), c.get("art", ""),
                                c.get("version") or ""] + [werte.get(sp["id"], "") for sp in spalten])
        return ("﻿" + puffer.getvalue()).encode("utf-8")

    def skript_md(self) -> str:
        teile = []
        for kap in self.kapitel_liste():
            teile.append(self.lesen(self.skript / kap["datei"]).rstrip())
        return "\n\n---\n\n".join(teile) + "\n"

    def skript_html(self) -> str:
        k = self.konfig()
        daten = self.alle_szenen_daten()
        status = {s["id"]: s for s in k["status"]}
        ueb = self.uebersicht()
        rumpf = []
        inhalt = []
        for kap in ueb["kapitel"]:
            text = self.lesen(self.skript / kap["datei"])
            inhalt.append(f'<li><a href="#k-{html.escape(kap["datei"])}">{html.escape(kap["titel"])}</a>'
                          f' <span class="d">{zeit_format(kap["dauer"])}</span></li>')
            rumpf.append(f'<section class="kapitel" id="k-{html.escape(kap["datei"])}">')
            rumpf.append(md_zu_html(text, daten, status, self))
            rumpf.append("</section>")
        titel = html.escape(k.get("titel", "Skript"))
        return f"""<!doctype html><html lang="de"><head><meta charset="utf-8">
<title>{titel} – Skript</title>
<style>
body{{font:11.5pt/1.55 Georgia,'DejaVu Serif',serif;max-width:46em;margin:2em auto;padding:0 1.5em;color:#111}}
h1{{font-size:1.7em;margin-top:2em}} h2{{font-size:1.3em}} h3{{font-size:1.1em}}
.titel{{text-align:center;margin:6em 0 3em}} .titel h1{{font-size:2.4em;margin:0}}
.inhalt ol{{line-height:2}} .d{{color:#666;font-size:.9em}}
.szene{{border-left:4px solid var(--f,#999);padding:.2em 0 .2em 1em;margin:1.4em 0;break-inside:avoid-page}}
.szene .kopf{{font-family:sans-serif;font-size:.85em;color:#333;display:flex;gap:.8em;align-items:baseline}}
.szene .kopf b{{font-size:1.1em}} .pill{{background:var(--f);color:#fff;border-radius:1em;padding:0 .6em}}
blockquote{{margin:.6em 0;padding-left:1em;border-left:2px solid #ccc;color:#444}}
.kapitel{{break-before:page}}
@media print{{body{{margin:0;max-width:none}} a{{color:inherit;text-decoration:none}}}}
</style></head><body>
<div class="titel"><h1>{titel}</h1><p>Skript – Stand {time.strftime('%d.%m.%Y')}<br>
geschätzte Laufzeit {zeit_format(ueb['gesamtdauer'])}</p></div>
<nav class="inhalt"><h2>Inhalt</h2><ol>{''.join(inhalt)}</ol></nav>
{''.join(rumpf)}
</body></html>"""


# ------------------------------------------------- Mini-Markdown (Export)

def inline_md(t: str) -> str:
    t = html.escape(t, quote=False)
    t = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", t)
    t = re.sub(r"(?<![*\w])\*(?!\s)(.+?)(?<!\s)\*(?!\w)", r"<em>\1</em>", t)
    t = re.sub(r"`([^`]+)`", r"<code>\1</code>", t)
    return t


def md_zu_html(text: str, daten: dict, status: dict, projekt: Projekt) -> str:
    aus, absatz, liste = [], [], None

    def flush():
        nonlocal liste
        if absatz:
            aus.append("<p>" + "<br>".join(inline_md(z) for z in absatz) + "</p>")
            absatz.clear()
        if liste:
            aus.append(f"<{liste[0]}>" + "".join(f"<li>{inline_md(x)}</li>" for x in liste[1]) + f"</{liste[0]}>")
            liste = None

    sz_info = {s["id"]: s for s in projekt.szenen_parsen(text)}
    for z in text.splitlines():
        s = z.strip()
        m = SZENE_START.match(s)
        if m:
            flush()
            sid = m.group(1)
            d = daten.get(sid, {"status": "geplant"})
            st = status.get(d["status"], {"name": d["status"], "farbe": "#999"})
            dauer = sz_info.get(sid, {}).get("dauer", 0)
            aus.append(f'<div class="szene" style="--f:{st["farbe"]}"><div class="kopf"><b>{html.escape(sid)}</b>'
                       f'<span>{html.escape(m.group(2) or "")}</span><span class="pill">{html.escape(st["name"])}</span>'
                       f'<span class="d">≈ {zeit_format(dauer)}</span></div>')
            continue
        if SZENE_ENDE.match(s):
            flush()
            aus.append("</div>")
            continue
        if not s:
            flush()
            continue
        h = re.match(r"^(#{1,6})\s+(.*)$", s)
        if h:
            flush()
            n = len(h.group(1))
            aus.append(f"<h{n}>{inline_md(h.group(2))}</h{n}>")
            continue
        if s.startswith(">"):
            flush()
            aus.append(f"<blockquote>{inline_md(s.lstrip('>').strip())}</blockquote>")
            continue
        if re.match(r"^---+$", s):
            flush()
            aus.append("<hr>")
            continue
        lm = re.match(r"^([-*]|\d+\.)\s+(.*)$", s)
        if lm:
            if absatz:
                flush()
            art = "ol" if lm.group(1)[0].isdigit() else "ul"
            if not liste or liste[0] != art:
                flush()
                liste = (art, [])
            liste[1].append(lm.group(2))
            continue
        if liste:
            flush()
        absatz.append(s)
    flush()
    return "\n".join(aus)


# ------------------------------------------------------------------ HTTP

class Handler(BaseHTTPRequestHandler):
    projekt: Projekt = None  # wird gesetzt
    erlaubte_hosts: set = set()
    token: str | None = None  # in der Desktop-App gesetzt: nur das eigene Fenster darf zugreifen
    waehlen = None  # Desktop-App: öffnet den Dateidialog und gibt die gewählten Pfade zurück
    fenster = None  # Desktop-App: Zwischenablage, Datei mit einem anderen Programm öffnen, im Ordner zeigen
    server_version = "Schnittpult/1.0"
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):
        if os.environ.get("SCHNITTPULT_LOG"):
            super().log_message(fmt, *args)

    # -- Antworten
    def antwort(self, code, daten: bytes, typ="application/json; charset=utf-8", extra=None):
        self.send_response(code)
        self.send_header("Content-Type", typ)
        self.send_header("Content-Length", str(len(daten)))
        self.send_header("Cache-Control", "no-store")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(daten)

    def json(self, obj, code=200):
        self.antwort(code, json.dumps(obj, ensure_ascii=False).encode("utf-8"))

    def fehler(self, code, text):
        self.json({"fehler": text}, code)

    def koerper(self) -> dict:
        n = int(self.headers.get("Content-Length") or 0)
        return json.loads(self.rfile.read(n) or b"{}")

    def host_ok(self) -> bool:
        if (self.headers.get("Host") or "") not in self.erlaubte_hosts:
            return False
        if self.token:
            from http.cookies import SimpleCookie
            c = SimpleCookie(self.headers.get("Cookie") or "")
            return "sp_token" in c and c["sp_token"].value == self.token
        return True

    def herkunft_ok(self) -> bool:
        o = self.headers.get("Origin")
        if not o:
            return True
        return urllib.parse.urlparse(o).netloc in self.erlaubte_hosts

    # -- Routen
    def do_HEAD(self):
        self.do_GET()

    def do_GET(self):
        if not self.host_ok():
            return self.fehler(403, "Nur über localhost erreichbar")
        url = urllib.parse.urlparse(self.path)
        pfad = urllib.parse.unquote(url.path)
        q = urllib.parse.parse_qs(url.query)
        P = self.projekt
        try:
            if pfad == "/":
                return self.statisch("index.html")
            if pfad.startswith("/static/"):
                return self.statisch(pfad[len("/static/"):])
            if pfad == "/api/projekt":
                return self.json({"konfig": P.konfig(), "kapitel": P.kapitel_liste(),
                                  "ordner": str(P.wurzel), "ffmpeg": bool(P.ffmpeg), "version": P.version(P.datei)})
            if pfad.startswith("/api/kapitel/"):
                f = P.kapitel_pfad(pfad.split("/", 3)[3])
                if not P.gibt_es(f):
                    return self.fehler(404, "Kapitel nicht gefunden")
                text = P.lesen(f)
                if eigen := P.live and P.live.an and P.live.eigener_stand("skript/" + f.name):
                    text = eigen["text"]
                return self.json({"datei": f.name, "text": text, "version": abgleich.version_von(text),
                                  "szenen": P.szenen_parsen(text)})
            if pfad.startswith("/api/szene/"):
                sid = pfad.split("/", 3)[3]
                d = P.szene_laden(sid)
                if eigen := P.live and P.live.an and P.live.eigener_stand(f"szenen/{sid}.json"):
                    d = {**abgleich.szene_normal(json.loads(eigen["text"])), "id": sid, "version": eigen["version"]}
                elif not d["version"] and (e := P.papierkorb.geloescht(sid)):
                    d["_papierkorb"] = e
                return self.json(P.clips_ergaenzen(d))
            if pfad == "/api/papierkorb":
                return self.json(P.papierkorb.liste())
            if pfad == "/api/live":
                return self.json(P.live.warten(int(q.get("nr", ["0"])[0])) if P.live else {"nr": 0, "an": False, "name": ""})
            if pfad == "/api/szenen":
                return self.json({k: {"status": v["status"], "clips": len(v["clips"])}
                                  for k, v in P.alle_szenen_daten().items()})
            if pfad == "/api/uebersicht":
                return self.json(P.uebersicht())
            if pfad == "/api/scan":
                return self.json(P.scannen())
            if pfad == "/api/einfuegen":
                return self.json(P.kopierer.lage())
            if pfad == "/media":
                return self.medium(q.get("p", [""])[0])
            if pfad in ("/api/proxy", "/proxy"):
                mp = P.medium_pfad(q.get("p", [""])[0])
                if not mp:
                    return self.fehler(404, "Datei nicht gefunden oder außerhalb der Materialordner")
                z = dict(P.proxy(mp))
                datei = z.pop("datei", None)
                if pfad == "/api/proxy":
                    return self.json(z)
                return self.datei_senden(datei, "video/webm") if datei else self.fehler(404, "Vorschau noch nicht fertig")
            if pfad == "/vorschau":
                mp = P.medium_pfad(q.get("p", [""])[0])
                bild = P.vorschaubild(mp) if mp else None
                if not bild:
                    return self.fehler(404, "Kein Vorschaubild")
                typ = plattform.mimetyp(bild.name) or "image/jpeg"
                return self.antwort(200, bild.read_bytes(), typ, {"Cache-Control": "max-age=3600"})
            if pfad == "/export/quellen.csv":
                nur = q.get("nur", [""])[0] == "rechte"
                name = "rechteliste.csv" if nur else "quellraster.csv"
                return self.antwort(200, P.quellen_csv(nur), "text/csv; charset=utf-8",
                                    {"Content-Disposition": f'attachment; filename="{name}"'})
            if pfad in ("/api/schnitt", "/export/schnitt"):
                import schnitt
                umfang = q.get("umfang", ["film"])[0]
                quelle = q.get("quelle", ["fallback"])[0]
                fps = int(q.get("fps", ["25"])[0])
                if pfad == "/api/schnitt":
                    z = schnitt.zeitleiste(P, umfang, quelle, fps)
                    return self.json({**z, "formate": {k: v[0] for k, v in schnitt.FORMATE.items()},
                                      "quellen": schnitt.QUELLEN, "fps_liste": schnitt.FPS_ERLAUBT})
                daten, name, typ = schnitt.exportieren(P, q.get("format", ["edl"])[0], umfang, quelle, fps)
                return self.antwort(200, daten, typ, {"Content-Disposition": f'attachment; filename="{name}"'})
            if pfad == "/export/skript.md":
                return self.antwort(200, P.skript_md().encode("utf-8"), "text/markdown; charset=utf-8",
                                    {"Content-Disposition": 'attachment; filename="skript.md"'})
            if pfad == "/export/skript.html":
                return self.antwort(200, P.skript_html().encode("utf-8"), "text/html; charset=utf-8")
            return self.fehler(404, "Nicht gefunden")
        except ValueError as e:
            return self.fehler(400, str(e))
        except ConnectionError:
            pass

    def do_PUT(self):
        if not (self.host_ok() and self.herkunft_ok()):
            return self.fehler(403, "Verboten")
        pfad = urllib.parse.unquote(urllib.parse.urlparse(self.path).path)
        P = self.projekt
        try:
            body = self.koerper()
            if pfad == "/api/entwurf" and P.live and P.live.an:
                P.live.entwurf(body["art"], body.get("name"), body["inhalt"])
                return self.json({"ok": True})
            # Einfügen: kopiert im Hintergrund, nie unter der Projektsperre
            if pfad == "/api/einfuegen":
                return self.json(P.kopierer.auftrag(body.get("pfade") or [], body.get("szene", ""), body.get("ordner", "roh")))
            if pfad == "/api/einfuegen/abbrechen":
                P.kopierer.abbrechen(body.get("id"))
                return self.json(P.kopierer.lage())
            if pfad == "/api/einfuegen/angehaengt":
                P.kopierer.angehaengt(body.get("id"), body.get("indizes") or [], bool(body.get("alles")))
                return self.json({"ok": True})
            if pfad == "/api/dateien-waehlen":
                if not Handler.waehlen:
                    return self.fehler(404, "Nur im Programmfenster")
                return self.json({"pfade": Handler.waehlen(body.get("ordner", "roh"))})
            if pfad == "/api/fenster":
                befehl, ziel = body.get("befehl"), None
                if not Handler.fenster or befehl not in ("cut", "copy", "paste", "oeffnen", "ordner"):
                    return self.fehler(404, "Nur im Programmfenster")
                if befehl in ("oeffnen", "ordner") and not (ziel := P.medium_pfad(body.get("pfad") or "")):
                    return self.fehler(404, "Datei nicht gefunden oder außerhalb der Materialordner")
                Handler.fenster(befehl, ziel)
                return self.json({"ok": True})
            with P.lock:
                live = P.live if P.live and P.live.an else None
                if pfad.startswith("/api/kapitel/"):
                    f = P.kapitel_pfad(pfad.split("/", 3)[3])
                    text = body.get("text", "").replace("\r\n", "\n")
                    if body.get("neu") and P.gibt_es(f):
                        return self.fehler(409, "Es gibt schon ein Kapitel mit diesem Dateinamen.")
                    if not body.get("neu") and (nein := self.veraltet(f, body.get("version"), live)):
                        if nein == "konflikt":
                            return self.json({"fehler": "Die Datei wurde inzwischen außerhalb geändert.",
                                              "konflikt": True, "text": P.lesen(f), "version": P.version(f)}, 409)
                        return self.json({"fehler": "Die Datei kommt gerade an oder wurde gelöscht.", nein: True}, 409)
                    v = P.schreiben(f, text, body.get("version"))
                    return self.json({"ok": True, "version": v, "szenen": P.szenen_parsen(text)})
                if pfad.startswith("/api/szene/"):
                    f = P.szene_pfad(pfad.split("/", 3)[3])
                    nein = self.veraltet(f, body.get("version"), live)
                    if nein in (None, "weg") and not P.gibt_es(f) and P.papierkorb.szene_unbekannt(f.stem):
                        return self.json({"fehler": f"Die Szene {f.stem} wurde gelöscht.", "weg": True,
                                          "papierkorb": P.papierkorb.geloescht(f.stem)}, 409)
                    if nein and nein != "weg":  # fehlt nur die Datei, legt das Speichern sie wie bisher neu an
                        return self.json({"fehler": "Die Szenen-Datei wurde inzwischen außerhalb geändert.", nein: True}, 409)
                    d = {k: v for k, v in body.items() if not k.startswith("_") and k not in ("id", "version")}
                    for c in d.get("clips", []):
                        for k in [k for k in c if k.startswith("_")]:
                            del c[k]
                        if c.get("pfad"):
                            c["pfad"] = plattform.schraegstriche(c["pfad"])
                    v = P.schreiben(f, json.dumps(d, ensure_ascii=False, indent=2) + "\n", body.get("version"))
                    return self.json({"ok": True, "version": v})
                if pfad == "/api/projekt":
                    if live and body.get("version") is not None and (nein := self.veraltet(P.datei, body["version"], live)):
                        return self.json({"fehler": "Die Projekt-Einstellungen wurden inzwischen außerhalb geändert.", nein: True}, 409)
                    k = P.konfig()
                    for schluessel in PROJEKT_FELDER:
                        if schluessel in body:
                            k[schluessel] = body[schluessel]
                    k["materialordner"] = [plattform.schraegstriche(o) for o in k.get("materialordner", [])]
                    v = P.schreiben(P.datei, json.dumps(k, ensure_ascii=False, indent=2) + "\n", body.get("version"))
                    return self.json({"ok": True, "version": v})
                if pfad == "/api/szenen-id":
                    return self.json({"id": P.papierkorb.naechste_id(body.get("ids") or [])})
                if pfad == "/api/ordnen":
                    tu = {"kapitel_verschieben": ("datei", "richtung"), "kapitel_umbenennen": ("datei", "titel", "version"),
                          "szene_verschieben": ("von", "sid", "nach", "nr", "version", "stelle"),
                          "clip_verschieben": ("von", "clip", "nach", "version", "stelle")}
                    was = body.get("was")
                    if was not in tu:
                        raise ValueError("Unbekannter Befehl")
                    return self.json(getattr(P.ordnen, was)(**{k: body[k] for k in tu[was] if k in body}))
                if pfad.startswith("/api/papierkorb/"):
                    return self.json(self.papierkorb(P.papierkorb, pfad.rsplit("/", 1)[1], body))
                if pfad == "/api/live" and P.live:
                    P.live.einstellen(**{k: body[k] for k in ("an", "name") if k in body})
                    return self.json(P.live.lage())
                if live and pfad == "/api/abgleich":
                    r = live.abgleichen(body["art"], body.get("name"), body.get("version"), body["inhalt"], body.get("wahl"),
                                        body.get("unveraendert"), body.get("basis"))
                    if body["art"] == "szene" and "daten" in r:
                        P.clips_ergaenzen(r["daten"])
                    return self.json(r)
                if live and pfad == "/api/uebernommen":
                    live.uebernommen(body["art"], body.get("name"), body["version"], body.get("unveraendert"))
                    return self.json({"ok": True})
                if live and pfad == "/api/parken":
                    live.parken(body["art"], body.get("name"), body["version"], body["inhalt"])
                    return self.json({"ok": True})
                if live and pfad == "/api/hier":
                    live.hier(body.get("kapitel"), body.get("szene"), body.get("tippt"))
                    return self.json({"ok": True})
                if live and pfad == "/api/kopie":
                    return self.json(live.kopie_mischen(body["datei"], body.get("wahl"), body.get("anwenden")))
            return self.fehler(404, "Nicht gefunden")
        except papierkorb.KapitelFehlt as e:
            return self.json({"fehler": str(e), "kapitel_fehlt": True}, 409)
        except (ValueError, json.JSONDecodeError) as e:
            return self.fehler(400, str(e))
        except ConnectionError:
            pass
        except OSError as e:
            return self.fehler(500, "Speichern nicht möglich – ist die Datei gerade in einem anderen Programm "
                                    f"geöffnet oder der Ordner schreibgeschützt? ({e.strerror or e})")

    do_POST = do_PUT

    @staticmethod
    def papierkorb(K, was, b) -> dict:
        if was == "loeschen":
            art = b.get("art")
            if art == "szene":
                return K.szene_loeschen(b["kapitel"], b["szene"], int(b.get("nr") or 0), b.get("version"), b.get("szene_version"))
            if art == "kapitel":
                return K.kapitel_loeschen(b["kapitel"], b.get("version"))
            if art == "teil":
                return K.teil_loeschen(b["szene"], b["liste"], b.get("kennung"), b.get("clip"), b.get("nr"), b.get("version"))
            if art == "datei":
                return K.datei_loeschen(b["pfad"])
            if art == "rest":
                return K.rest_loeschen(b["szene"])
        elif was == "verwendung":
            return K.datei_verwendung(b["pfad"])
        elif was == "wiederherstellen":
            if b.get("rest"):
                return K.rest_zurueckholen(b["rest"], b["kapitel"])
            return K.wiederherstellen(b["id"], b.get("kapitel"))
        elif was == "daten":
            return K.daten_zurueck(b["szene"])
        elif was == "endgueltig":
            K.endgueltig(b["id"])
            return {"ok": True}
        raise ValueError("Unbekannter Befehl")

    def veraltet(self, f: Path, version, live) -> str | None:
        """None, wenn gespeichert werden darf, sonst „konflikt“, „warten“ oder „weg“."""
        if live:
            r = live.darf_schreiben(f.relative_to(self.projekt.wurzel).as_posix(), version)
            return None if r == "ok" else r
        return "konflikt" if f.exists() and version != self.projekt.version(f) else None

    # -- Dateien
    def statisch(self, name):
        p = (STATIC / name).resolve()
        if STATIC not in p.parents or not p.is_file():
            return self.fehler(404, "Nicht gefunden")
        typ = plattform.mimetyp(p.name) or "application/octet-stream"
        if typ.startswith("text/") or typ.endswith("javascript"):
            typ += "; charset=utf-8"
        self.antwort(200, p.read_bytes(), typ)

    def medium(self, rel):
        p = self.projekt.medium_pfad(rel)
        if not p:
            return self.fehler(404, "Datei nicht gefunden oder außerhalb der Materialordner")
        typ = plattform.mimetyp(p.name) or "application/octet-stream"
        if p.suffix.lower() == ".mkv":
            typ = "video/webm"  # Chromium spielt viele MKV-Dateien so ab
        if p.suffix.lower() == ".mov":
            typ = "video/mp4"
        self.datei_senden(p, typ)

    def datei_senden(self, p: Path, typ: str):
        groesse = p.stat().st_size
        start, ende, code = 0, groesse - 1, 200
        rng = self.headers.get("Range")
        if rng:
            m = re.match(r"bytes=(\d*)-(\d*)", rng)
            if m:
                if m.group(1):
                    start = int(m.group(1))
                    if m.group(2):
                        ende = min(int(m.group(2)), groesse - 1)
                elif m.group(2):
                    start = max(0, groesse - int(m.group(2)))
                if start >= groesse or start > ende:
                    self.send_response(416)
                    self.send_header("Content-Range", f"bytes */{groesse}")
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
                code = 206
        laenge = ende - start + 1
        self.send_response(code)
        self.send_header("Content-Type", typ)
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Length", str(laenge))
        if code == 206:
            self.send_header("Content-Range", f"bytes {start}-{ende}/{groesse}")
        self.end_headers()
        if self.command == "HEAD":
            return
        try:
            with open(p, "rb") as f:
                f.seek(start)
                rest = laenge
                while rest > 0:
                    block = f.read(min(1 << 20, rest))
                    if not block:
                        break
                    self.wfile.write(block)
                    rest -= len(block)
        except ConnectionError:
            pass


def projekt_anlegen(wurzel: Path, titel: str | None = None):
    """Legt die Ordnerstruktur für ein neues, leeres Projekt an (bestehende Dateien bleiben)."""
    for o in ("skript", "szenen", "material/roh", "material/bearbeitet", "material/fremd"):
        (wurzel / o).mkdir(parents=True, exist_ok=True)
    if not (wurzel / "projekt.json").exists():
        k = dict(STANDARD_PROJEKT)
        k["titel"] = titel or wurzel.name
        k["quellraster"] = [
            {"id": "effekte", "name": "Effekte / Filter", "typ": "text"},
            {"id": "musik", "name": "Ton: Musik", "typ": "text"},
            {"id": "atmo", "name": "Ton: Atmo", "typ": "text"},
            {"id": "off", "name": "Ton: Off-Kommentar", "typ": "text"},
            {"id": "grafik", "name": "Grafiken / Einblendungen", "typ": "text"},
            {"id": "fremdmaterial", "name": "Fremdmaterial", "typ": "text"},
            {"id": "quelle", "name": "Quelle", "typ": "text"},
            {"id": "lizenz", "name": "Rechte / Lizenz", "typ": "auswahl",
             "optionen": ["ungeklärt", "angefragt", "geklärt", "gemeinfrei", "CC-Lizenz", "eigenes Material"],
             "ampel": {"rot": ["ungeklärt"], "gruen": ["geklärt", "gemeinfrei", "CC-Lizenz", "eigenes Material"]}},
            {"id": "stilmittel", "name": "Stilmittel", "typ": "vorschlag",
             "optionen": ["Detailaufnahme", "Kontrastschnitt", "Freeze-Frame", "Zeitlupe", "Zeitraffer", "Jump Cut"]},
            {"id": "notizen", "name": "Notizen", "typ": "text"},
        ]
        k["rechteliste_spalten"] = ["fremdmaterial", "quelle", "lizenz", "musik", "notizen"]
        k["rechteliste_bedingung"] = ["fremdmaterial", "quelle"]
        (wurzel / "projekt.json").write_text(json.dumps(k, ensure_ascii=False, indent=2) + "\n", "utf-8", newline="\n")
    if not any((wurzel / "skript").glob("*.md")):
        (wurzel / "skript" / "01-anfang.md").write_text(
            '# Anfang\n\n::: szene S01 "Erste Szene"\nBILD: \nOFF: Hier geht es los.\n:::\n', "utf-8", newline="\n")


def ist_projekt(wurzel: Path) -> bool:
    return (wurzel / "projekt.json").is_file() or (wurzel / "skript").is_dir()


def projekt_wechseln(wurzel: Path):
    projekt_schliessen(3)
    kopieren_beenden(3)
    Handler.projekt = Projekt(wurzel).live_starten()
    threading.Thread(target=Handler.projekt.papierkorb.aufraeumen, daemon=True, name="papierkorb").start()


@atexit.register
def kopieren_beenden(frist=5.0):
    """Gefragt wurde vorher (app.py). Halbe Dateien räumt der Kopierer selbst weg."""
    k = Handler.projekt and Handler.projekt._kopierer
    if k:
        k.beenden(frist)


@atexit.register
def projekt_schliessen(frist=None):
    """frist: höchstens so viele Sekunden warten. Auf einem hängenden Laufwerk käme das Fenster sonst nie zu."""
    live = Handler.projekt and Handler.projekt.live
    if not live or live.abgemeldet:
        return
    live.abgemeldet = True
    if frist is None:
        return live.beenden()
    t = threading.Thread(target=live.beenden, daemon=True)
    t.start()
    t.join(frist)


def starte_server(wurzel: Path, port: int = 0, token: str | None = None):
    """Startet den Server in einem Hintergrund-Thread. Gibt (server, port) zurück."""
    projekt_wechseln(wurzel)
    Handler.token = token
    srv = plattform.LokalerServer(("127.0.0.1", port), Handler)
    port = srv.server_address[1]
    Handler.erlaubte_hosts = {f"localhost:{port}", f"127.0.0.1:{port}"}
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, port


def main():
    ap = argparse.ArgumentParser(description="Schnittpult – Skript und Material nebeneinander")
    ap.add_argument("projekt", nargs="?", default=str(HIER.parent / "projekt"), help="Projektordner")
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--kein-browser", action="store_true", help="Browser nicht automatisch öffnen")
    a = ap.parse_args()

    wurzel = Path(a.projekt).expanduser().resolve()
    if not wurzel.exists():
        print(f"Projektordner {wurzel} gibt es nicht – lege ein leeres Projekt an.")
        projekt_anlegen(wurzel)

    projekt_wechseln(wurzel)
    Handler.erlaubte_hosts = {f"localhost:{a.port}", f"127.0.0.1:{a.port}"}
    try:
        srv = plattform.LokalerServer(("127.0.0.1", a.port), Handler)
    except OSError:
        print(f"Port {a.port} ist belegt. Läuft das Schnittpult schon? Sonst mit --port 8766 starten.")
        sys.exit(1)
    url = f"http://localhost:{a.port}/"
    print(f"Schnittpult läuft: {url}")
    print(f"Projekt: {wurzel}")
    print(f"ffmpeg: {'gefunden' if Handler.projekt.ffmpeg else 'nicht gefunden (keine Vorschaubilder)'}")
    print("Beenden mit Strg+C.")
    if not a.kein_browser:
        threading.Timer(0.8, lambda: webbrowser.open(url)).start()
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print("\nTschüss.")


if __name__ == "__main__":
    main()
