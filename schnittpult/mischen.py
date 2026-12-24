"""Drei-Wege-Zusammenführung für Skripttext (zeilenweise) und Projektdaten (feldweise, Listen anhand der IDs).

Alle Funktionen sind symmetrisch: Führen zwei Rechner dieselben Fassungen mit vertauschten Rollen zusammen, kommt
auf beiden dasselbe heraus. Sonst würden sie sich gegenseitig endlos überschreiben.
Eine Überschneidung ist {"id", "ort", "meins", "fremd", "beide"}; bis zur Entscheidung steht im Ergebnis „meins“.
wahl = {id: "meins" | "fremd" | "beide"} löst sie auf.
"""
import hashlib
import json
from difflib import SequenceMatcher

FEHLT = type("Fehlt", (), {"__repr__": lambda s: "FEHLT", "__bool__": lambda s: False})()


def _kennung(*teile) -> str:
    return hashlib.sha1("\0".join(map(str, teile)).encode("utf-8", "surrogatepass")).hexdigest()[:12]


def _raender(a, b) -> tuple[int, int]:
    """Länge des gemeinsamen Anfangs und des gemeinsamen Endes."""
    n = min(len(a), len(b))
    vorn = 0
    while vorn < n and a[vorn] == b[vorn]:
        vorn += 1
    hinten = 0
    while hinten < n - vorn and a[-1 - hinten] == b[-1 - hinten]:
        hinten += 1
    return vorn, hinten


def aenderungen(alt: list, neu: list) -> list[tuple[int, int, list]]:
    """[(von, bis, neue Zeilen)] bezogen auf alt."""
    v, h = _raender(alt, neu)
    a, b = alt[v:len(alt) - h], neu[v:len(neu) - h]
    return [(v + i1, v + i2, b[j1:j2])
            for op, i1, i2, j1, j2 in SequenceMatcher(None, a, b, False).get_opcodes() if op != "equal"]


def abstand(a: str, b: str) -> int:
    """Ungefähr: Wie viele Zeichen muss man tippen und löschen, um von a nach b zu kommen?"""
    if a == b:
        return 0
    za, summe = a.split("\n"), 0
    for i1, i2, neu in aenderungen(za, b.split("\n")):
        x, y = "\n".join(za[i1:i2]), "\n".join(neu)
        v, h = _raender(x, y)
        x, y = x[v:len(x) - h], y[v:len(y) - h]
        summe += len(x) + len(y) + 1
        if x and y and len(x) * len(y) < 1_000_000:
            summe -= 2 * sum(m.size for m in SequenceMatcher(None, x, y, False).get_matching_blocks())
    return summe


# ------------------------------------------------------------ Text

def _verwandt(x: list, y: list) -> bool:
    """Ist das eine vermutlich eine weitergeschriebene Fassung des anderen? Dann nicht beides untereinander setzen."""
    a, b = sorted(("\n".join(x).strip(), "\n".join(y).strip()), key=len)
    return len(a) >= 3 and (a in b or SequenceMatcher(None, a, b, False).ratio() > 0.85)


def _steht_in(teil: list, ganzes: list) -> bool:
    return any(ganzes[i:i + len(teil)] == teil for i in range(len(ganzes) - len(teil) + 1)) if teil else False


def text_mischen(basis: str, meins: str, fremd: str, wahl: dict | None = None, streng=False) -> tuple[str, list[dict]]:
    """streng: auch nachfragen, wenn beide an derselben Stelle etwas Neues haben (statt beides zu behalten)."""
    wahl = wahl or {}
    if meins == fremd or basis == fremd:
        return meins, []
    if basis == meins:
        return fremd, []
    B = basis.split("\n")
    alle = sorted([(v, b, n, 0) for v, b, n in aenderungen(B, meins.split("\n"))]
                  + [(v, b, n, 1) for v, b, n in aenderungen(B, fremd.split("\n"))], key=lambda e: (e[0], e[1], e[3]))
    gruppen: list[list] = []  # [von, bis, Änderungen]
    for e in alle:
        g = gruppen[-1] if gruppen else None
        if g and (e[0] < g[1] or (g[0] == g[1] == e[0] == e[1])):
            g[1] = max(g[1], e[1])
            g[2].append(e)
        else:
            gruppen.append([e[0], e[1], [e]])

    aus, konflikte, pos = [], [], 0
    for von, bis, liste in gruppen:
        aus += B[pos:von]
        pos = bis
        fassung = []
        for seite in (0, 1):
            z, p = [], von
            for v, b, n, s in liste:
                if s == seite:
                    z += B[p:v] + n
                    p = b
            fassung.append(z + B[p:bis])
        seiten = {e[3] for e in liste}
        m, f = fassung
        if len(seiten) == 1:
            aus += fassung[seiten.pop()]
        elif m == f:
            aus += m
        elif von == bis and not streng and not _verwandt(m, f):  # beide haben an derselben Stelle etwas Neues eingefügt
            aus += [z for block in sorted((m, f)) for z in block]
        else:
            v, h = _raender(m, f)
            mm, ff = m[v:len(m) - h], f[v:len(f) - h]
            m_alt, f_alt = _steht_in(mm, B[von:bis]), _steht_in(ff, B[von:bis])
            if m_alt != f_alt:  # der Rest des Unterschieds stammt nur von einer Seite
                aus += f if m_alt else m
                continue
            k = {"id": _kennung("text", len(konflikte), *B[von:bis], "|", *mm, "|", *ff), "ort": f"Zeile {len(aus) + v + 1}",
                 "meins": "\n".join(mm), "fremd": "\n".join(ff), "beide": bool(mm and ff)}
            w = wahl.get(k["id"])
            if w not in ("meins", "fremd", "beide"):
                konflikte.append(k)
            mitte = ff if w == "fremd" else mm + ff if w == "beide" else mm
            aus += m[:v] + mitte + m[len(m) - h:]
    return "\n".join(aus + B[pos:]), konflikte


def ohne_basis(a: str, b: str) -> str:
    """Ersatz für einen unbekannten gemeinsamen Stand: alles, was in beiden Fassungen steht. So geht nichts verloren."""
    za, zb = a.split("\n"), b.split("\n")
    return "\n".join(z for m in SequenceMatcher(None, za, zb, False).get_matching_blocks() for z in za[m.a:m.a + m.size])


# ------------------------------------------------------------ Daten

def als_text(d) -> str:
    return json.dumps(d, ensure_ascii=False, indent=2, sort_keys=True)


def _nach_schluessel(liste: list) -> dict | None:
    """Einträge anhand ihrer ID. Ältere Kommentare haben keine: Zeit und Text gelten als Kennung."""
    aus: dict = {}
    for e in liste:
        if isinstance(e, dict):
            if e.get("id"):
                s = str(e["id"])
            elif "text" in e:
                s = f"{e.get('t')}\0{e['text']}"
            else:
                return None
        elif isinstance(e, list):
            return None
        else:
            s = json.dumps(e)
        n = 0
        while (s, n) in aus:
            n += 1
        aus[(s, n)] = e
    return aus


NAMEN = {"notiz": "Notiz", "status": "Status", "clips": "Clip", "raster": "Quellraster", "kommentare": "Kommentar",
         "ein": "In", "aus": "Out", "art": "Einordnung", "version": "Version", "clip": "Clip", "werte": "",
         "quellraster": "Spalte", "titel": "Titel", "woerter_pro_minute": "Sprechtempo", "optionen": "Optionen",
         "kapitelfolge": "Reihenfolge der Kapitel", "notizen": "Notiz", "text": "Text", "erledigt": "Erledigt",
         "stelle": "Textstelle", "von": "Name", "am": "Datum"}


def _zeigen(w) -> str:
    if w is FEHLT:
        return ""
    if isinstance(w, dict):
        return w.get("text") or w.get("name") or (w.get("pfad") or "").split("/")[-1] \
            or "\n".join(f"{k}: {v}" for k, v in (w.get("werte") or w).items() if v not in ("", None, [])) or "(leer)"
    return ", ".join(map(_zeigen, w)) if isinstance(w, list) else "" if w is None else str(w)


class _Daten:
    def __init__(self, wahl, namen, feste):
        self.feste = {"Status", "Einordnung", *feste}  # Auswahlfelder: „beide“ ergibt dort keinen Sinn
        self.wahl, self.namen, self.konflikte = wahl or {}, {**NAMEN, **(namen or {})}, []

    def mische(self, b, m, f, ort=()):
        if m == f or b == f:
            return m
        if b == m:
            return f
        if isinstance(m, dict) and isinstance(f, dict):
            b = b if isinstance(b, dict) else {}
            aus = {}
            for k in [*f, *(k for k in m if k not in f)]:
                w = self.mische(b.get(k, FEHLT), m.get(k, FEHLT), f.get(k, FEHLT), (*ort, self.namen.get(k, k)))
                if w is not FEHLT:
                    aus[k] = w
            return aus
        if isinstance(m, list) and isinstance(f, list):
            km, kf, kb = _nach_schluessel(m), _nach_schluessel(f), _nach_schluessel(b if isinstance(b, list) else [])
            if None not in (km, kf, kb):
                return self.liste(kb, km, kf, ort)
        if b is FEHLT and (m in ("", None) or f in ("", None)):  # gemeinsamer Stand unbekannt: Ausgefülltes gilt
            return f if m in ("", None) else m
        return self.konflikt(m, f, ort)

    def liste(self, b, m, f, ort):
        werte = {}
        for k in [*f, *(k for k in m if k not in f)]:
            bsp = f.get(k, m.get(k))
            name = _zeigen({x: bsp.get(x) for x in ("name", "pfad", "text")}) if isinstance(bsp, dict) else ""
            w = self.mische(b.get(k, FEHLT), m.get(k, FEHLT), f.get(k, FEHLT),
                            (*ort, name) if name and name != "(leer)" else ort)
            if w is not FEHLT:
                werte[k] = w
        # Reihenfolge: gemeinsame Einträge als Gerüst, neue hinter ihrem Vorgänger, nach ID sortiert
        gemeinsam = [k for k in m if k in f]
        andere = [k for k in f if k in m]
        vorher = [k for k in b if k in m and k in f]
        geruest = andere if gemeinsam == vorher else gemeinsam if andere == vorher else min(gemeinsam, andere)
        dahinter: dict = {}
        for seite in (m, f):
            vor = None
            for k in seite:
                if k in m and k in f:
                    vor = k
                else:
                    dahinter.setdefault(vor, []).append(k)
        folge = sorted(dahinter.get(None, []))
        for k in geruest:
            folge += [k, *sorted(dahinter.get(k, []))]
        return [werte[k] for k in folge if k in werte]

    def konflikt(self, m, f, ort):
        text = isinstance(m, str) and isinstance(f, str) and m.strip() and f.strip()
        o = " · ".join(str(x) for x in ort if x) or "Inhalt"
        k = {"id": _kennung("daten", o, _zeigen(m), _zeigen(f)), "ort": o, "meins": _zeigen(m), "fremd": _zeigen(f),
             "beide": bool(text) and ort[-1] not in self.feste}
        w = self.wahl.get(k["id"])
        if w == "fremd":
            return f
        if w == "beide" and k["beide"]:
            return m + ("\n" if "Notiz" in ort or "\n" in m + f else " / ") + f
        if w != "meins":
            self.konflikte.append(k)
            if m is FEHLT:  # noch nicht entschieden: lieber behalten als löschen
                return f
        return m


def daten_mischen(basis: dict, meins: dict, fremd: dict, wahl: dict | None = None,
                  namen: dict | None = None, feste=()) -> tuple[dict, list[dict]]:
    d = _Daten(wahl, namen, feste)
    erg = d.mische(basis, meins, fremd)
    if isinstance(erg.get("clips"), list) and isinstance(erg.get("raster"), list):
        ids = {c.get("id") for c in erg["clips"]}  # wie beim Entfernen von Hand: Rasterzeile bleibt, Verweis nicht
        erg = {**erg, "raster": [{**r, "clip": ""} if r.get("clip") and r["clip"] not in ids else r for r in erg["raster"]]}
    return erg, d.konflikte
