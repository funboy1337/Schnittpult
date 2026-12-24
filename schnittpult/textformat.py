"""Fett, kursiv, unterstrichen und markiert im Skripttext: **fett** *kursiv* ++unterstrichen++ ==markiert==

Dasselbe Verfahren wie in static/format.js. tests/format_faelle.json prüft, dass beide gleich lesen.
"""
import html
import re

MARKE = re.compile(r"`[^`]+`|\*+|\++|=+")
DOPPELT = {"+": "u", "=": "h"}
HTML = {"b": "strong", "i": "em", "u": "u", "h": "mark", "c": "code"}


def _wort(z: str) -> bool:
    return z.isalnum() or z == "_"


def zerlegen(zeile: str) -> list[tuple[int, int, frozenset, bool]]:
    """[(von, bis, Formate, ist Zeichen der Auszeichnung)], lückenlos"""
    stuecke: list[dict] = []   # {von, bis, f, marke}
    offen: list[dict] = []     # {art, stueck, an}: an = Nummer des ersten Stücks darin

    def text(von, bis, f=()):
        if von < bis:
            stuecke.append({"von": von, "bis": bis, "f": set(f), "marke": False})

    def schliessen(art, von, bis):
        while offen[-1]["art"] != art:
            offen.pop()  # ohne Gegenstück: bleibt gewöhnlicher Text
        o = offen.pop()
        o["stueck"]["marke"] = True
        for s in stuecke[o["an"]:]:
            s["f"].add(art)
        stuecke.append({"von": von, "bis": bis, "f": set(), "marke": True})

    pos = 0
    for m in MARKE.finditer(zeile):
        von, bis = m.span()
        text(pos, von)
        pos = bis
        z = m[0][0]
        if z == "`":
            stuecke.append({"von": von, "bis": von + 1, "f": set(), "marke": True})
            text(von + 1, bis - 1, "c")
            stuecke.append({"von": bis - 1, "bis": bis, "f": set(), "marke": True})
            continue
        n = bis - von
        if n > 3 or (z in DOPPELT and n != 2):
            text(von, bis)
            continue
        davor, danach = zeile[von - 1:von], zeile[bis:bis + 1]
        frei = z == "*" and n >= 2  # ** darf auch mitten im Wort stehen
        auf = bool(danach.strip()) and (frei or not (davor and _wort(davor)))
        zu = bool(davor.strip()) and (frei or not (danach and _wort(danach)))
        while zu and von < bis:
            arten = [o["art"] for o in offen]
            if z in DOPPELT:
                art, breite = DOPPELT[z], 2
            else:
                art = next((a for a in reversed(arten) if a == "i" or a == "b" and bis - von >= 2), None)
                breite = 1 if art == "i" else 2
            if art not in arten or offen[max(i for i, a in enumerate(arten) if a == art)]["stueck"]["bis"] == von:
                break
            schliessen(art, von, von + breite)
            von += breite
        while auf and von < bis:
            if z in DOPPELT:
                art, breite = DOPPELT[z], 2
            else:
                art, breite = ("b", 2) if bis - von >= 2 else ("i", 1)
            if any(o["art"] == art for o in offen):
                break
            s = {"von": von, "bis": von + breite, "f": set(), "marke": False}
            stuecke.append(s)
            offen.append({"art": art, "stueck": s, "an": len(stuecke)})
            von += breite
        text(von, bis)
    text(pos, len(zeile))
    return [(s["von"], s["bis"], frozenset(s["f"]), s["marke"]) for s in stuecke]


def ohne(zeile: str) -> str:
    """Der Text ohne die Zeichen der Auszeichnung"""
    return "".join(zeile[v:b] for v, b, _, marke in zerlegen(zeile) if not marke)


def als_html(zeile: str) -> str:
    aus, stapel = [], []
    for v, b, f, marke in zerlegen(zeile):
        if marke:
            continue
        while stapel and any(a not in f for a in stapel):
            aus.append(f"</{HTML[stapel.pop()]}>")
        for a in "bihuc":
            if a in f and a not in stapel:
                aus.append(f"<{HTML[a]}>")
                stapel.append(a)
        aus.append(html.escape(zeile[v:b], quote=False))
    aus += [f"</{HTML[a]}>" for a in reversed(stapel)]
    return "".join(aus)
