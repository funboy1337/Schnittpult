"""Kapitel umsortieren und umbenennen, Szenen und Clips verschieben.

Dateinamen und Kennungen bleiben, wie sie sind: Andere haben die Dateien vielleicht gerade offen.
Beim Verschieben zwischen zwei Dateien wird erst am Ziel eingefügt, dann an der Quelle entfernt. Bricht es dazwischen
ab, ist etwas doppelt, aber nie verloren.
"""
import json

import papierkorb
import plattform


class Ordnen:
    def __init__(self, projekt):
        self.P = projekt

    def _bereit(self, p, version=None):
        self.P.papierkorb.bereit(p, version)

    def _text_schreiben(self, p, text):
        v = self.P.schreiben(p, text, self.P.version(p))
        papierkorb.SCHRITT(p.name)
        return v

    # ---- Kapitel
    def kapitel_verschieben(self, datei, richtung) -> dict:
        """richtung: -1 nach oben, 1 nach unten. Die Reihenfolge steht als Liste von Dateinamen in projekt.json."""
        P = self.P
        with P.lock:
            folge = [k["datei"] for k in P.kapitel_liste()]
            name = P.kapitel_pfad(datei).name
            if name not in folge:
                raise ValueError("Dieses Kapitel gibt es nicht mehr.")
            i = folge.index(name)
            j = i + (1 if richtung > 0 else -1)
            if not 0 <= j < len(folge):
                raise ValueError("Weiter geht es in dieser Richtung nicht.")
            k = P.konfig()
            # Gelöschte Kapitel behalten ihren Platz, falls sie aus dem Papierkorb zurückkommen
            alt = [n for n in k.get("kapitelfolge") or [] if isinstance(n, str)] if isinstance(k.get("kapitelfolge"), list) else []
            folge[i], folge[j] = folge[j], folge[i]
            for n, fehlt in enumerate(alt):
                if fehlt not in folge:
                    vor = next((a for a in reversed(alt[:n]) if a in folge), None)
                    folge.insert(folge.index(vor) + 1 if vor else 0, fehlt)
            k["kapitelfolge"] = folge
            if P.gibt_es(P.datei):
                self._bereit(P.datei)
            self._text_schreiben(P.datei, json.dumps(k, ensure_ascii=False, indent=2) + "\n")
            return {"kapitel": P.kapitel_liste()}

    def kapitel_umbenennen(self, datei, titel, version=None) -> dict:
        """Ändert die Überschrift im Text, nicht den Dateinamen."""
        P, titel = self.P, " ".join(str(titel).split())
        if not titel:
            raise ValueError("Der Titel darf nicht leer sein.")
        with P.lock:
            f = P.kapitel_pfad(datei)
            self._bereit(f, version)
            z = P.lesen(f).split("\n")
            i = next((i for i, x in enumerate(z) if x.startswith("# ")), None)
            if i is None:
                z = [f"# {titel}", "", *z]
            else:
                z[i] = f"# {titel}"
            text = "\n".join(z)
            return {"kapitel": f.name, "text": text, "version": self._text_schreiben(f, text)}

    # ---- Szenen
    def szene_verschieben(self, von, sid, nach, nr=0, version=None, stelle=None) -> dict:
        """In ein anderes Kapitel, ans Ende oder (beim Rückgängigmachen) an die alte Stelle."""
        P = self.P
        with P.lock:
            f, g = P.kapitel_pfad(von), P.kapitel_pfad(nach)
            if f == g:
                raise ValueError("Die Szene ist schon in diesem Kapitel.")
            self._bereit(f, version)
            self._bereit(g)
            text, ziel = P.lesen(f), P.lesen(g)
            szenen, dort = P.szenen_parsen(text), P.szenen_parsen(ziel)
            stellen = [i for i, s in enumerate(szenen) if s["id"] == sid]
            if not 0 <= nr < len(stellen):
                raise ValueError(f"Die Szene {sid} steht nicht mehr in diesem Kapitel.")
            if any(s["id"].lower() == sid.lower() for s in dort):
                raise ValueError(f"In diesem Kapitel gibt es schon eine Szene {sid}.")
            rest, block, alt = papierkorb.ausschneiden(text, szenen, stellen[nr])
            self._text_schreiben(g, papierkorb.zuruecksetzen(ziel, papierkorb.geschlossen(block), stelle, dort))
            v = self._text_schreiben(f, rest)
            return {"kapitel": f.name, "text": rest, "version": v, "stelle": alt, "nach": g.name}

    # ---- Clips
    def clip_verschieben(self, von, clip, nach, version=None, stelle=None) -> dict:
        """Samt Kommentaren, In/Out und den Zeilen im Quellraster, die zu diesem Clip gehören (Quelle, Rechte)."""
        P = self.P
        with P.lock:
            p, q = P.szene_pfad(von), P.szene_pfad(nach)
            if von.lower() == nach.lower():
                raise ValueError("Der Clip ist schon in dieser Szene.")
            if nach.lower() not in P.papierkorb.orte():
                raise ValueError(f"Die Szene {nach} gibt es nicht mehr.")
            self._bereit(p, version)
            a = json.loads(P.lesen(p))
            b = {"status": "geplant", "notiz": "", "clips": [], "raster": []}
            if P.gibt_es(q):
                self._bereit(q)
                b = json.loads(P.lesen(q))
            nr = next((i for i, c in enumerate(a.get("clips") or []) if c.get("id") == clip), None)
            if nr is None:
                raise ValueError("Den Clip gibt es nicht mehr.")
            zeilen = [(i, r) for i, r in enumerate(a.get("raster") or []) if r.get("clip") == clip]
            stelle = stelle or {}
            dorthin = b.setdefault("clips", [])
            if all(c.get("id") != clip for c in dorthin):
                dorthin.insert(min(stelle.get("nr", len(dorthin)), len(dorthin)), a["clips"][nr])
            raster = b.setdefault("raster", [])
            for n, (_, r) in enumerate(zeilen):
                if all(x.get("id") != r.get("id") for x in raster):
                    orte = stelle.get("raster") or []
                    raster.insert(min(orte[n], len(raster)) if n < len(orte) else len(raster), r)
            self._text_schreiben(q, papierkorb.als_json(b))
            del a["clips"][nr]
            a["raster"] = [r for r in a.get("raster") or [] if r.get("clip") != clip]
            self._text_schreiben(p, papierkorb.als_json(a))
            return {"szene": von, "nach": nach, "stelle": {"nr": nr, "raster": [i for i, _ in zeilen]}}
