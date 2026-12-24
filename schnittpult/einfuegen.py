"""Dateien von außerhalb in den Projektordner kopieren.

Liegt eine Datei schon im Projektordner oder in einem eingetragenen Materialordner, wird sie nur verknüpft.
Sonst wird sie nach material/roh, material/bearbeitet oder material/fremd kopiert, nie verschoben:
erst unter einem versteckten Zwischennamen, dann umbenannt. Scan und Live-Abgleich übergehen Namen mit Punkt vorn.
Ein Faden kopiert eine Datei nach der anderen. Die Oberfläche hängt fertige Dateien an ihre Szene und meldet das zurück.
"""
import errno
import itertools
import os
import re
import secrets
import shutil
import threading
import time
import unicodedata
from pathlib import Path

import plattform

ORDNER = ("roh", "bearbeitet", "fremd")
TEIL = ".part"
STUECK = 4 * 1024 * 1024
RESERVE = 50 * 1024 * 1024  # so viel soll nach dem Kopieren noch frei bleiben
VERWAIST_NACH = 10 * 60  # s ohne Fortschritt: Rest eines abgestürzten Kopierens
BREMSE = 0.0  # nur für Tests: Pause je Stück
VERBOTEN = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
RESERVIERT = {"CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(1, 10)), *(f"LPT{i}" for i in range(1, 10))}


class Abbruch(Exception):
    pass


def zielname(name: str) -> str:
    """Ein Name, den Windows, macOS und Linux gleich verstehen."""
    name = unicodedata.normalize("NFC", name)
    stamm, punkt, endung = name.rpartition(".")
    if not punkt:
        stamm, endung = name, ""
    stamm = VERBOTEN.sub("_", stamm).rstrip(" .") or "datei"
    endung = VERBOTEN.sub("_", endung).strip(" .")
    if stamm.split(".")[0].upper() in RESERVIERT:
        stamm = "_" + stamm
    return f"{stamm}.{endung}" if endung else stamm


def _schluessel(name: str) -> str:
    return unicodedata.normalize("NFC", name).casefold()


def freier_name(ordner: Path, name: str, belegt=()) -> str:
    """name, name (2), name (3) … Groß-/Kleinschreibung zählt nicht, Windows und viele Cloud-Dienste unterscheiden sie nicht."""
    da = {_schluessel(n) for n in os.listdir(ordner)} if ordner.is_dir() else set()
    da |= {_schluessel(n) for n in belegt}
    p = Path(name)
    for i in itertools.count(1):
        kandidat = name if i == 1 else f"{p.stem} ({i}){p.suffix}"
        if _schluessel(kandidat) not in da:
            return kandidat


def gleich(a: Path, b: Path, abbrechen=lambda: None) -> bool:
    with open(a, "rb") as x, open(b, "rb") as y:
        while True:
            abbrechen()
            s, t = x.read(STUECK), y.read(STUECK)
            if s != t:
                return False
            if not s:
                return True


def einsetzen(teil: Path, ordner: Path, name: str, windows=plattform.WINDOWS) -> str:
    """Benennt die fertige Teildatei um, ohne je etwas zu überschreiben. Gibt den endgültigen Namen zurück."""
    for _ in range(50):
        name = freier_name(ordner, name)
        ziel = ordner / name
        if windows:  # os.rename überschreibt unter Windows nie
            for versuch in range(20):
                try:
                    os.rename(teil, ziel)
                    return name
                except FileExistsError:
                    break
                except PermissionError:  # Virenscanner oder Cloud-Dienst hält die Datei kurz
                    if versuch == 19:
                        raise
                    time.sleep(0.1 * (versuch + 1))
            continue
        try:
            os.link(teil, ziel)  # schlägt fehl, wenn es den Namen inzwischen gibt
        except FileExistsError:
            continue
        except OSError:  # Dateisysteme ohne feste Links (FAT, manche Netzlaufwerke)
            if ziel.exists():
                continue
            os.rename(teil, ziel)
            return name
        teil.unlink()
        return name
    raise OSError(errno.EEXIST, "Kein freier Dateiname gefunden")


class Kopierer:
    def __init__(self, projekt, geraet: str | None = None):
        self.P = projekt
        self.geraet = re.sub(r"[^0-9a-zA-Z]", "", geraet or "")[:16] or secrets.token_hex(8)
        self.lock = threading.Lock()
        self.auftraege: list[dict] = []
        self.nr = itertools.count(1)
        self.wecker = threading.Event()
        self.ende = False
        self.faden: threading.Thread | None = None
        self.aufraeumen()

    # ------------------------------------------------------------ Aufträge
    def ziel_ordner(self, ordner: str) -> Path:
        if ordner not in ORDNER:
            raise ValueError("Unbekannter Zielordner")
        return self.P.wurzel / "material" / ordner

    def drin(self, p: Path) -> bool:
        return any(p == w or w in p.parents for w in self.P.wurzeln())

    def auftrag(self, pfade: list, szene: str, ordner: str) -> dict:
        self.P.szene_pfad(szene)  # prüft die ID
        zielordner = self.ziel_ordner(ordner)
        import server  # erst hier, server importiert dieses Modul
        dateien = []
        for roh in pfade:
            d = {"quelle": str(roh), "name": Path(str(roh)).name, "groesse": 0, "kopiert": 0, "zustand": "wartet",
                 "pfad": None, "neu": False, "grund": "", "angehaengt": False}
            dateien.append(d)
            p = Path(str(roh)).expanduser()
            if not p.is_absolute():
                d.update(zustand="uebersprungen", grund="Kein vollständiger Pfad")
                continue
            if p.is_dir():
                d.update(zustand="uebersprungen", grund="Ordner lassen sich nicht einfügen, bitte die Dateien darin wählen")
                continue
            if not p.is_file():
                d.update(zustand="uebersprungen", grund="Datei nicht gefunden")
                continue
            if p.suffix.lower() not in server.MEDIEN_ENDUNGEN:
                d.update(zustand="uebersprungen", grund="Kein Video-, Ton- oder Bildformat")
                continue
            p = p.resolve()
            d["quelle"] = str(p)
            d["groesse"] = p.stat().st_size
            if self.drin(p):  # Projektordner oder eingetragener Materialordner, z. B. eine externe Festplatte
                d.update(zustand="fertig", pfad=plattform.schraegstriche(plattform.projekt_pfad(p, self.P.wurzel)))
        with self.lock:
            noch = sum(x["groesse"] - x["kopiert"] for a in self.auftraege for x in a["dateien"]
                       if x["zustand"] in ("wartet", "laeuft"))
            neu = sum(d["groesse"] for d in dateien if d["zustand"] == "wartet")
            if neu:
                zielordner.mkdir(parents=True, exist_ok=True)
                frei = shutil.disk_usage(zielordner).free
                if noch + neu + RESERVE > frei:
                    raise ValueError(f"Nicht genug Platz im Projektordner: gebraucht {_mb(noch + neu)}, frei {_mb(frei)}.")
            a = {"id": next(self.nr), "szene": szene, "ordner": ordner, "dateien": dateien, "abbrechen": False}
            self.auftraege.append(a)
            if not self.faden or not self.faden.is_alive():
                self.ende = False
                self.faden = threading.Thread(target=self._laufen, daemon=True, name="einfuegen")
                self.faden.start()
        self.wecker.set()
        return self._zeigen(a)

    def _zeigen(self, a: dict) -> dict:
        return {"id": a["id"], "szene": a["szene"], "ordner": a["ordner"],
                "dateien": [dict(d) for d in a["dateien"]]}

    def lage(self) -> list[dict]:
        with self.lock:
            return [self._zeigen(a) for a in self.auftraege]

    def laeuft(self) -> bool:
        with self.lock:
            return any(d["zustand"] in ("wartet", "laeuft") for a in self.auftraege for d in a["dateien"])

    def fortschritt(self) -> tuple[int, int, int, int]:
        """(fertige Dateien, alle Dateien, kopierte Bytes, alle Bytes) der noch laufenden Aufträge"""
        with self.lock:
            ds = [d for a in self.auftraege if any(x["zustand"] in ("wartet", "laeuft") for x in a["dateien"])
                  for d in a["dateien"]]
        return (sum(d["zustand"] not in ("wartet", "laeuft") for d in ds), len(ds),
                sum(d["groesse"] if d["zustand"] == "fertig" else d["kopiert"] for d in ds), sum(d["groesse"] for d in ds))

    def abbrechen(self, nr=None):
        with self.lock:
            for a in self.auftraege:
                if nr is None or a["id"] == nr:
                    a["abbrechen"] = True
                    for d in a["dateien"]:
                        if d["zustand"] == "wartet":
                            d.update(zustand="abgebrochen", grund="Abgebrochen")
        self.wecker.set()

    def angehaengt(self, nr, indizes=(), alles=False):
        """Die Oberfläche hat fertige Dateien an ihre Szene gehängt (oder die Meldungen gezeigt)."""
        with self.lock:
            for a in list(self.auftraege):
                if a["id"] != nr:
                    continue
                for i in indizes:
                    if 0 <= i < len(a["dateien"]):
                        a["dateien"][i]["angehaengt"] = True
                if alles and not any(d["zustand"] in ("wartet", "laeuft") for d in a["dateien"]):
                    self.auftraege.remove(a)

    def beenden(self, frist=5.0):
        self.abbrechen()
        self.ende = True
        self.wecker.set()
        if self.faden and self.faden.is_alive():
            self.faden.join(frist)

    # ------------------------------------------------------------ Kopieren
    def _naechste(self):
        with self.lock:
            for a in self.auftraege:
                for d in a["dateien"]:
                    if d["zustand"] == "wartet":
                        d["zustand"] = "laeuft"
                        return a, d
        return None, None

    def _laufen(self):
        while not self.ende:
            a, d = self._naechste()
            if not a:
                self.wecker.wait(1)
                self.wecker.clear()
                continue
            try:
                ergebnis = self._kopieren(a, d)
                with self.lock:
                    d.update(ergebnis, zustand="fertig")
            except Abbruch:
                with self.lock:
                    d.update(zustand="abgebrochen", grund="Abgebrochen")
            except OSError as e:
                grund = "Kein Platz mehr auf dem Laufwerk" if e.errno == errno.ENOSPC else (e.strerror or str(e))
                with self.lock:
                    d.update(zustand="fehler", grund=grund)
            except Exception as e:  # ein Fehler darf die übrigen Dateien nicht aufhalten
                with self.lock:
                    d.update(zustand="fehler", grund=str(e))

    def _abbrechen_pruefen(self, a):
        if a["abbrechen"] or self.ende:
            raise Abbruch()

    def _doppelt(self, quelle: Path, groesse: int, a) -> Path | None:
        """Gleicher Inhalt schon im Projektordner? Externe Materialordner zählen nicht: Was nur dort liegt, hätten die anderen nicht."""
        import server
        for wurzel, ordner, dateien in os.walk(self.P.wurzel):
            ordner[:] = [o for o in ordner if not o.startswith(".") and Path(wurzel) / o != self.P.papierkorb.ordner]
            for f in dateien:
                if f.startswith(".") or Path(f).suffix.lower() not in server.MEDIEN_ENDUNGEN:
                    continue
                p = Path(wurzel) / f
                try:
                    st = p.stat()
                    if st.st_size != groesse or plattform.nur_online(p, st) or p.resolve() == quelle:
                        continue  # nur online: Vergleichen hieße herunterladen
                except OSError:
                    continue
                self._abbrechen_pruefen(a)
                if gleich(quelle, p, lambda: self._abbrechen_pruefen(a)):
                    return p
        return None

    def _kopieren(self, a, d) -> dict:
        quelle = Path(d["quelle"])
        vorher = quelle.stat()
        if self.drin(quelle):  # Materialordner wurde inzwischen eingetragen
            return {"pfad": plattform.schraegstriche(plattform.projekt_pfad(quelle, self.P.wurzel))}
        doppelt = self._doppelt(quelle, vorher.st_size, a)
        if doppelt:
            return {"pfad": plattform.schraegstriche(plattform.projekt_pfad(doppelt.resolve(), self.P.wurzel)),
                    "grund": f"Gleicher Inhalt war schon im Projekt: {doppelt.name}"}
        ordner = self.ziel_ordner(a["ordner"])
        ordner.mkdir(parents=True, exist_ok=True)
        name = zielname(quelle.name)
        teil = ordner / f".{name}.{self.geraet}-{os.getpid()}-{secrets.token_hex(3)}{TEIL}"
        try:
            with open(quelle, "rb") as q, open(teil, "xb") as z:
                while True:
                    self._abbrechen_pruefen(a)
                    stueck = q.read(STUECK)
                    if not stueck:
                        break
                    z.write(stueck)
                    with self.lock:
                        d["kopiert"] += len(stueck)
                    if BREMSE:
                        time.sleep(BREMSE)
                z.flush()
                os.fsync(z.fileno())
            nachher = quelle.stat()
            if (nachher.st_size, nachher.st_mtime_ns) != (vorher.st_size, vorher.st_mtime_ns) or teil.stat().st_size != vorher.st_size:
                raise OSError(errno.EAGAIN, "Die Datei hat sich während des Kopierens geändert. Bitte noch einmal einfügen")
            os.utime(teil, ns=(vorher.st_atime_ns, vorher.st_mtime_ns))
            self._abbrechen_pruefen(a)
            endgueltig = einsetzen(teil, ordner, name)  # ein Faden: zwei gleiche Namen kommen nacheinander
        finally:
            teil.unlink(missing_ok=True)
        rel = plattform.schraegstriche(plattform.projekt_pfad((ordner / endgueltig).resolve(), self.P.wurzel))
        hinweis = f"Unter neuem Namen gespeichert: {endgueltig}" if _schluessel(endgueltig) != _schluessel(name) else ""
        return {"pfad": rel, "neu": True, "grund": hinweis}

    # ------------------------------------------------------------ Reste
    def aufraeumen(self, jetzt=None):
        """Teildateien dieses Rechners, an denen schon lange niemand mehr schreibt. Die anderer Rechner kommen
        womöglich gerade über die Cloud an, und ein zweites Fenster kann noch kopieren."""
        jetzt = jetzt or time.time()
        for o in ORDNER:
            ordner = self.P.wurzel / "material" / o
            try:
                namen = os.listdir(ordner)
            except OSError:
                continue
            for n in namen:
                if not (n.startswith(".") and n.endswith(TEIL) and f".{self.geraet}-" in n):
                    continue
                p = ordner / n
                try:
                    if jetzt - p.stat().st_mtime > VERWAIST_NACH:
                        p.unlink()
                except OSError:
                    pass


def _mb(n: int) -> str:
    return f"{n / 1e9:.1f} GB" if n >= 1e9 else f"{n / 1e6:.0f} MB"
