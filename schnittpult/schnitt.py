"""Schnitt-Export: Szenen in Skript-Reihenfolge als Timeline (EDL, Kdenlive, FCPXML)."""
import json
import re
import unicodedata
import uuid
import xml.etree.ElementTree as ET
from fractions import Fraction
from math import gcd

import abgleich
import plattform

FPS_ERLAUBT = (24, 25, 30, 50, 60)
QUELLEN = {
    "bearbeitet": "nur bearbeitetes Material",
    "fallback": "bearbeitet, sonst Rohmaterial",
    "roh": "nur Rohmaterial",
}
LUECKE_MIN_SEK = 3
LUECKE_STANDARD_SEK = 5


# ------------------------------------------------------------ Hilfen

def ascii_text(t: str) -> str:
    t = (t or "").replace("ä", "ae").replace("ö", "oe").replace("ü", "ue").replace("Ä", "Ae") \
        .replace("Ö", "Oe").replace("Ü", "Ue").replace("ß", "ss").replace("–", "-").replace("—", "-") \
        .replace("„", '"').replace("“", '"').replace("”", '"').replace("‚", "'").replace("‘", "'").replace("’", "'")
    t = unicodedata.normalize("NFKD", t).encode("ascii", "ignore").decode()
    return re.sub(r"\s+", " ", t).strip()


def tc(frames: int, fps: int) -> str:
    frames = max(0, int(frames))
    s, f = divmod(frames, fps)
    m, s = divmod(s, 60)
    h, m = divmod(m, 60)
    return f"{h % 24:02d}:{m:02d}:{s:02d}:{f:02d}"


def tc_lesen(text, fps: int):
    """Timecode HH:MM:SS:FF (oder ;) -> Frames. None, wenn nicht lesbar."""
    m = re.fullmatch(r"\s*(\d{1,2})[:;.](\d{2})[:;.](\d{2})[:;.](\d{2})\s*", text or "")
    if not m:
        return None
    h, mi, s, f = map(int, m.groups())
    return ((h * 60 + mi) * 60 + s) * fps + min(f, fps - 1)


def zeit(frames: int, fps: int) -> str:
    """Rationale Zeit für FCPXML, z. B. '37/25s' oder '3600s'."""
    q = Fraction(int(frames), fps)
    return f"{q.numerator}s" if q.denominator == 1 else f"{q.numerator}/{q.denominator}s"


def umbrechen(text: str, breite: int = 66):
    worte, zeile, aus = text.split(), "", []
    for w in worte:
        if len(zeile) + len(w) + 1 > breite and zeile:
            aus.append(zeile)
            zeile = w
        else:
            zeile = f"{zeile} {w}".strip()
    if zeile:
        aus.append(zeile)
    return aus


# ------------------------------------------------------------ Timeline bauen

def clip_waehlen(P, clips, quelle):
    bearb = sorted([c for c in clips if c.get("art") == "bearbeitet"], key=lambda c: -(c.get("version") or 0))
    roh = [c for c in clips if c.get("art") != "bearbeitet"]
    roh.sort(key=lambda c: 0 if (c.get("ein") not in (None, "") or c.get("aus") not in (None, "")) else 1)
    if quelle == "bearbeitet":
        kandidaten, leer = bearb, "kein bearbeitetes Material"
    elif quelle == "roh":
        kandidaten, leer = roh, "kein Rohmaterial"
    else:
        kandidaten, leer = bearb + roh, "kein Material"
    if not kandidaten:
        return None, None, leer
    for c in kandidaten:
        p = P.medium_pfad(c.get("pfad", ""))
        if p:
            return c, p, None
    return None, None, "Datei nicht gefunden: " + kandidaten[0].get("pfad", "")


def zeitleiste(P, umfang="film", quelle="fallback", fps=25) -> dict:
    if fps not in FPS_ERLAUBT:
        raise ValueError(f"Framerate {fps} wird nicht unterstützt (erlaubt: {', '.join(map(str, FPS_ERLAUBT))})")
    if quelle not in QUELLEN:
        raise ValueError("Unbekannte Materialauswahl")
    konfig = P.konfig()
    daten = P.alle_szenen_daten()
    kapitel = P.kapitel_liste()
    if umfang not in ("", "film", None):
        kapitel = [k for k in kapitel if k["datei"] == umfang]
        if not kapitel:
            raise ValueError("Kapitel nicht gefunden")
    eintraege, pos = [], 0
    for kap in kapitel:
        text = P.lesen(P.skript / kap["datei"])
        erste = True
        for s in P.szenen_parsen(text):
            d = daten.get(s["id"], {"clips": [], "raster": [], "notiz": ""})
            offen = [(f"„{' '.join(str(n['stelle'].get('zitat', '')).split())}“ " if isinstance(n.get("stelle"), dict) else "") + str(n["text"])
                     for n in abgleich.offene_notizen(d)]
            notizen = [d.get("notiz", "")] + offen + [(r.get("werte") or {}).get("notizen", "") for r in d.get("raster", [])]
            notiz = " | ".join(x.strip() for x in notizen if x and x.strip())
            e = {"kapitel": kap["titel"], "kapitel_datei": kap["datei"], "kapitelanfang": erste,
                 "id": s["id"], "titel": s["titel"], "notiz": notiz, "start": pos, "status": d.get("status", "geplant")}
            erste = False
            clip, pfad, grund = clip_waehlen(P, d.get("clips", []), quelle)
            if clip:
                info = P.probe(pfad)
                gesamt = info.get("dauer")
                ein = float(clip.get("ein") or 0)
                aus = clip.get("aus")
                aus = float(aus) if aus not in (None, "") else gesamt
                if aus is None:  # ohne ffprobe: Skriptschätzung
                    aus = ein + (s["dauer"] or LUECKE_STANDARD_SEK)
                if gesamt:
                    aus = min(aus, gesamt)
                    ein = min(ein, max(0.0, gesamt - 1 / fps))
                if aus <= ein:
                    aus = gesamt if gesamt and gesamt > ein else ein + LUECKE_STANDARD_SEK
                src_in = round(ein * fps)
                dauer = max(1, round(aus * fps) - src_in)
                clip_frames = round(gesamt * fps) if gesamt else src_in + dauer
                e.update(typ="clip", pfad=str(pfad), pfad_rel=clip.get("pfad"), name=pfad.name,
                         art=clip.get("art"), version=clip.get("version"), src_in=src_in, dauer=dauer,
                         clip_frames=max(clip_frames, src_in + dauer),
                         tc_start=tc_lesen(info.get("timecode"), fps) or 0,
                         audio=bool(info.get("audio")), video=bool(info.get("breite")) or not info,
                         breite=info.get("breite"), hoehe=info.get("hoehe"),
                         in_out=clip.get("ein") not in (None, "") or clip.get("aus") not in (None, ""))
            else:
                sek = s["dauer"] if s["dauer"] and s["dauer"] >= LUECKE_MIN_SEK else (
                    LUECKE_MIN_SEK if s["dauer"] else LUECKE_STANDARD_SEK)
                e.update(typ="luecke", dauer=round(sek * fps), grund=grund)
            pos += e["dauer"]
            eintraege.append(e)
    titel = konfig.get("titel") or "Projekt"
    if umfang not in ("", "film", None):
        titel += " – " + kapitel[0]["titel"]
    return {"titel": titel, "fps": fps, "quelle": quelle, "eintraege": eintraege, "dauer": pos}


def marker_text(e, mit_notiz=True):
    kopf = f"{e['id']} – {e['titel']}" if e["titel"] else e["id"]
    if e["typ"] == "luecke":
        kopf = f"FEHLT: {kopf} ({e['grund']})"
    return kopf + (f" | {e['notiz']}" if mit_notiz and e["notiz"] else "")


# ------------------------------------------------------------ CMX3600-EDL

def edl(z) -> str:
    fps = z["fps"]
    rec0 = 3600 * fps
    zeilen = [f"TITLE: {ascii_text(z['titel'])[:70]}", "FCM: NON-DROP FRAME", ""]
    for n, e in enumerate(z["eintraege"], 1):
        if n > 999:
            raise ValueError("Mehr als 999 Szenen – CMX3600 erlaubt höchstens 999 Ereignisse.")
        rin = rec0 + e["start"]
        rout = rin + e["dauer"]
        if e["typ"] == "clip":
            reel = "AX"
            spur = "AA/V" if e["audio"] and e["video"] else ("AA" if e["audio"] else "V")
            sin = e["tc_start"] + e["src_in"]
        else:
            reel, spur, sin = "BL", "V", 0
        sout = sin + e["dauer"]
        zeilen.append(f"{n:03d}  {reel:<8} {spur:<5} C        {tc(sin, fps)} {tc(sout, fps)} {tc(rin, fps)} {tc(rout, fps)}")
        if e["typ"] == "clip":
            zeilen.append(f"* FROM CLIP NAME: {e['name']}")
            zeilen.append(f"* SOURCE FILE: {e['pfad']}")
        if e["kapitelanfang"]:
            zeilen.append(f"* KAPITEL: {ascii_text(e['kapitel'])[:66]}")
        farbe = "RED" if e["typ"] == "luecke" else "BLUE"
        zeilen.append(f"* LOC: {tc(rin, fps)} {farbe:<7} {ascii_text(marker_text(e, False))[:60]}")
        for z_ in umbrechen(ascii_text(marker_text(e)))[:8]:
            zeilen.append(f"* COMMENT: {z_}")
        zeilen.append("")
    return "\r\n".join(zeilen) + "\r\n"


def edl_pruefen(text: str, fps: int) -> list:
    """Formale Prüfung gegen CMX3600: Ereigniszeilen, Timecodes, lückenlose Record-Zeiten."""
    fehler, letzter_out, nr_erwartet = [], None, 1
    ev = re.compile(r"^(\d{3})  (\S{1,8}) {0,7} (V|A|A2|AA|B|AA/V|A/V) *C {8}"
                    r"(\d\d:\d\d:\d\d:\d\d) (\d\d:\d\d:\d\d:\d\d) (\d\d:\d\d:\d\d:\d\d) (\d\d:\d\d:\d\d:\d\d)$")
    zeilen = text.replace("\r\n", "\n").split("\n")
    if not zeilen[0].startswith("TITLE: "):
        fehler.append("Erste Zeile ist nicht TITLE:")
    if "FCM: NON-DROP FRAME" not in zeilen[:3]:
        fehler.append("FCM-Zeile fehlt")
    for i, z in enumerate(zeilen, 1):
        if not z or z.startswith(("TITLE:", "FCM:", "* ")):
            if any(ord(c) > 127 for c in z) and not z.startswith(("* SOURCE FILE:", "* FROM CLIP NAME:")):
                fehler.append(f"Zeile {i}: Nicht-ASCII-Zeichen")
            continue
        m = ev.match(z)
        if not m:
            fehler.append(f"Zeile {i}: kein gültiges Ereignis: {z!r}")
            continue
        nr = int(m.group(1))
        if nr != nr_erwartet:
            fehler.append(f"Zeile {i}: Ereignisnummer {nr}, erwartet {nr_erwartet}")
        nr_erwartet = nr + 1
        f = [tc_lesen(m.group(k), fps) for k in (4, 5, 6, 7)]
        if None in f:
            fehler.append(f"Zeile {i}: ungültiger Timecode")
            continue
        if f[1] - f[0] != f[3] - f[2] or f[1] <= f[0]:
            fehler.append(f"Zeile {i}: Quell- und Record-Dauer passen nicht")
        if letzter_out is not None and f[2] != letzter_out:
            fehler.append(f"Zeile {i}: Record-In {m.group(6)} schließt nicht an")
        letzter_out = f[3]
    return fehler


# ------------------------------------------------------------ FCPXML 1.9

def fcpxml(z) -> str:
    fps = z["fps"]
    fd = zeit(1, fps)
    t0 = 3600 * fps
    root = ET.Element("fcpxml", version="1.9")
    res = ET.SubElement(root, "resources")
    formate, assets = {}, {}

    def format_id(b, h):
        b, h = b or 1920, h or 1080
        if (b, h) not in formate:
            fid = f"r{len(formate) + len(assets) + 1}"
            formate[(b, h)] = fid
            ET.SubElement(res, "format", id=fid, frameDuration=fd, width=str(b), height=str(h),
                          name=f"FFVideoFormat{h}p{fps}" if (b, h) in ((1920, 1080), (1280, 720), (3840, 2160)) else "")
        return formate[(b, h)]

    clips = [e for e in z["eintraege"] if e["typ"] == "clip"]
    seq_fmt = format_id(clips[0]["breite"], clips[0]["hoehe"]) if clips else format_id(1920, 1080)
    for e in clips:
        if e["pfad"] in assets:
            continue
        fid = format_id(e["breite"], e["hoehe"])
        aid = f"r{len(formate) + len(assets) + 1}"
        assets[e["pfad"]] = aid
        a = ET.SubElement(res, "asset", id=aid, name=e["name"].rsplit(".", 1)[0], uid=uuid.uuid5(uuid.NAMESPACE_URL, e["pfad"]).hex.upper(),
                          start=zeit(e["tc_start"], fps), duration=zeit(e["clip_frames"], fps),
                          hasVideo="1" if e["video"] else "0", format=fid, hasAudio="1" if e["audio"] else "0")
        if e["audio"]:
            a.set("audioSources", "1")
            a.set("audioChannels", "2")
            a.set("audioRate", "48000")
        ET.SubElement(a, "media-rep", kind="original-media", src=plattform.datei_uri(e["pfad"]))
    for el in res.findall("format"):
        if not el.get("name"):
            del el.attrib["name"]
    lib = ET.SubElement(root, "library")
    event = ET.SubElement(lib, "event", name=z["titel"])
    proj = ET.SubElement(event, "project", name=z["titel"])
    seq = ET.SubElement(proj, "sequence", format=seq_fmt, duration=zeit(z["dauer"], fps), tcStart=zeit(t0, fps),
                        tcFormat="NDF", audioLayout="stereo", audioRate="48k")
    spine = ET.SubElement(seq, "spine")
    for e in z["eintraege"]:
        off = zeit(t0 + e["start"], fps)
        if e["typ"] == "clip":
            start = e["tc_start"] + e["src_in"]
            el = ET.SubElement(spine, "asset-clip", ref=assets[e["pfad"]], offset=off, name=f"{e['id']} {e['name']}",
                               start=zeit(start, fps), duration=zeit(e["dauer"], fps), tcFormat="NDF")
            if e["breite"]:
                el.set("format", format_id(e["breite"], e["hoehe"]))
        else:
            start = t0
            el = ET.SubElement(spine, "gap", name=f"FEHLT {e['id']}", offset=off, start=zeit(start, fps),
                               duration=zeit(e["dauer"], fps))
        if e["kapitelanfang"]:
            ET.SubElement(el, "chapter-marker", start=zeit(start, fps), duration=fd, value=e["kapitel"], posterOffset="0s")
        m = ET.SubElement(el, "marker", start=zeit(start, fps), duration=fd, value=marker_text(e, False))
        if e["notiz"] or e["typ"] == "luecke":
            m.set("note", e["notiz"] or e.get("grund", ""))
    ET.indent(root, "  ")
    return '<?xml version="1.0" encoding="UTF-8"?>\n<!DOCTYPE fcpxml>\n' + ET.tostring(root, encoding="unicode") + "\n"


def fcpxml_pruefen(text: str) -> list:
    fehler = []
    root = ET.fromstring(text.split("<!DOCTYPE fcpxml>", 1)[-1])
    if root.tag != "fcpxml" or root.get("version") not in ("1.9", "1.10"):
        fehler.append("Wurzel/Version falsch")
    ids = {el.get("id") for el in root.iter() if el.get("id")}
    for el in root.iter():
        for attr in ("ref", "format"):
            if el.get(attr) and el.get(attr) not in ids:
                fehler.append(f"{el.tag}: Verweis {el.get(attr)} fehlt")

    def q(t):
        return Fraction(t[:-1]) if t and t.endswith("s") else None
    seq = root.find(".//sequence")
    t = q(seq.get("tcStart"))
    for el in seq.find("spine"):
        if q(el.get("offset")) != t:
            fehler.append(f"{el.get('name')}: offset {el.get('offset')} schließt nicht an")
        t = q(el.get("offset")) + q(el.get("duration"))
        s, d = q(el.get("start")), q(el.get("duration"))
        for m in el:
            if m.tag in ("marker", "chapter-marker") and not (s <= q(m.get("start")) < s + d):
                fehler.append(f"{el.get('name')}: Marker außerhalb des Clips")
        if el.tag == "asset-clip":
            a = root.find(f".//asset[@id='{el.get('ref')}']")
            if s + d > q(a.get("start")) + q(a.get("duration")):
                fehler.append(f"{el.get('name')}: geht über das Clip-Ende hinaus")
    if t - q(seq.get("tcStart")) != q(seq.get("duration")):
        fehler.append("Sequenzdauer stimmt nicht")
    return fehler


# ------------------------------------------------------------ Kdenlive (MLT-XML)

def kdenlive(z, wurzel: str) -> str:
    wurzel = plattform.mlt_pfad(wurzel)
    fps = z["fps"]
    clips = [e for e in z["eintraege"] if e["typ"] == "clip"]
    b = next((e["breite"] for e in clips if e["breite"]), 1920)
    h = next((e["hoehe"] for e in clips if e["hoehe"]), 1080)
    gesamt = max(1, z["dauer"])
    mlt = ET.Element("mlt", LC_NUMERIC="C", version="7.22.0", producer="main_bin", root=wurzel)
    ET.SubElement(mlt, "profile", description=f"{b}x{h} {fps} fps", width=str(b), height=str(h), progressive="1",
                  sample_aspect_num="1", sample_aspect_den="1", display_aspect_num=str(b // gcd(b, h)), display_aspect_den=str(h // gcd(b, h)),
                  frame_rate_num=str(fps), frame_rate_den="1", colorspace="709")

    def prop(el, name, wert):
        p = ET.SubElement(el, "property", name=name)
        p.text = str(wert)

    bin_ids, eintraege_bin, naechste_id = {}, [], [3]  # 2 = Ordner „Sequenzen“

    def bin_producer(pid, laenge, eigenschaften):
        p = ET.SubElement(mlt, "producer", id=pid, **{"in": "0", "out": str(laenge - 1)})
        for k, v in eigenschaften:
            prop(p, k, v)
        return p

    # Bin-Clips
    for e in clips:
        if e["pfad"] in bin_ids:
            continue
        kid = str(naechste_id[0])
        naechste_id[0] += 1
        pid = f"producer{len(bin_ids)}"
        bin_ids[e["pfad"]] = (pid, kid, e["clip_frames"])
        bin_producer(pid, e["clip_frames"], [
            ("length", e["clip_frames"]), ("eof", "pause"), ("resource", plattform.mlt_pfad(e["pfad"])),
            ("mlt_service", "avformat-novalidate"), ("seekable", "1"),
            ("audio_index", "1" if e["audio"] and e["video"] else ("0" if e["audio"] else "-1")),
            ("video_index", "0" if e["video"] else "-1"),
            ("kdenlive:clipname", e["name"]), ("kdenlive:id", kid), ("kdenlive:folderid", "-1"),
            ("kdenlive:clip_type", "0" if e["video"] and e["audio"] else ("1" if e["audio"] else "2")),
        ])
        eintraege_bin.append((pid, e["clip_frames"]))
    # Platzhalter (rote Farbflächen) für fehlende Szenen
    slugs, slug_kids = {}, {}
    for e in z["eintraege"]:
        if e["typ"] != "luecke":
            continue
        kid = str(naechste_id[0])
        naechste_id[0] += 1
        pid = f"fehlt_{e['id']}"
        slugs[e["id"]] = pid
        slug_kids[e["id"]] = kid
        bin_producer(pid, e["dauer"], [
            ("length", e["dauer"]), ("eof", "pause"), ("resource", "0xb03a2eff"), ("mlt_service", "color"),
            ("mlt_image_format", "rgb"), ("kdenlive:clipname", f"FEHLT {e['id']} {e['titel']}"),
            ("kdenlive:id", kid), ("kdenlive:folderid", "-1"), ("kdenlive:clip_type", "2"),
        ])
        eintraege_bin.append((pid, e["dauer"]))

    # Guides: Kapitelanfänge (Kategorie 1), Szenen (0), fehlende Szenen (2)
    guides = []
    for e in z["eintraege"]:
        if e["kapitelanfang"]:
            guides.append({"comment": e["kapitel"], "pos": e["start"], "type": 1})
        guides.append({"comment": marker_text(e), "pos": e["start"] + (1 if e["kapitelanfang"] else 0),
                       "type": 2 if e["typ"] == "luecke" else 0})

    seq_uuid = "{" + str(uuid.uuid4()) + "}"
    doc_uuid = "{" + str(uuid.uuid4()) + "}"
    guides_json = json.dumps(guides, ensure_ascii=False)
    main_bin = ET.SubElement(mlt, "playlist", id="main_bin")
    for k, v in [("kdenlive:folder.-1.2", "Sequenzen"),
                 ("kdenlive:sequenceFolder", "2"),
                 ("kdenlive:docproperties.version", "1.1"),
                 ("kdenlive:docproperties.kdenliveversion", "24.12.0"),
                 ("kdenlive:docproperties.uuid", doc_uuid),
                 ("kdenlive:docproperties.opensequences", seq_uuid),
                 ("kdenlive:docproperties.activetimeline", seq_uuid),
                 ("kdenlive:docproperties.documentid", str(uuid.uuid4().int)[:13]),
                 ("kdenlive:docproperties.projectfolder", wurzel),
                 ("kdenlive:docproperties.audioChannels", "2"),
                 ("kdenlive:docproperties.guides", guides_json),
                 ("kdenlive:docproperties.profile", ""),
                 ("xml_retain", "1")]:
        prop(main_bin, k, v)
    for pid, laenge in eintraege_bin:
        ET.SubElement(main_bin, "entry", producer=pid, **{"in": "0", "out": str(laenge - 1)})

    schwarz = ET.SubElement(mlt, "producer", id="black_track", **{"in": "0", "out": str(gesamt - 1)})
    for k, v in [("length", gesamt), ("eof", "continue"), ("resource", "black"), ("aspect_ratio", "1"),
                 ("mlt_service", "color"), ("mlt_image_format", "rgba"), ("set.test_audio", "0")]:
        prop(schwarz, k, v)

    def spur(name, audio):
        pl = ET.SubElement(mlt, "playlist", id=f"playlist_{name}")
        if audio:
            prop(pl, "kdenlive:audio_track", "1")
        for e in z["eintraege"]:
            if e["typ"] == "clip":
                if audio and not e["audio"] or not audio and not e["video"]:
                    ET.SubElement(pl, "blank", length=str(e["dauer"]))
                    continue
                pid = bin_ids[e["pfad"]][0]
                ent = ET.SubElement(pl, "entry", producer=pid,
                                    **{"in": str(e["src_in"]), "out": str(e["src_in"] + e["dauer"] - 1)})
                prop(ent, "kdenlive:id", bin_ids[e["pfad"]][1])
            elif audio:
                ET.SubElement(pl, "blank", length=str(e["dauer"]))
            else:
                ent = ET.SubElement(pl, "entry", producer=slugs[e["id"]], **{"in": "0", "out": str(e["dauer"] - 1)})
                prop(ent, "kdenlive:id", slug_kids[e["id"]])
        leer = ET.SubElement(mlt, "playlist", id=f"playlist_{name}_b")
        if audio:
            prop(leer, "kdenlive:audio_track", "1")
        tr = ET.SubElement(mlt, "tractor", id=f"tractor_{name}", **{"in": "0", "out": str(gesamt - 1)})
        if audio:
            prop(tr, "kdenlive:audio_track", "1")
        prop(tr, "kdenlive:track_name", "Ton" if audio else "Bild")
        prop(tr, "kdenlive:trackheight", "67")
        prop(tr, "kdenlive:timeline_active", "1")
        ET.SubElement(tr, "track", hide="video" if audio else "audio", producer=f"playlist_{name}")
        ET.SubElement(tr, "track", hide="video" if audio else "audio", producer=f"playlist_{name}_b")
        return tr.get("id")

    a1 = spur("a1", True)
    v1 = spur("v1", False)
    # Die Sequenz (Kdenlive ab 23.04: jede Timeline ist ein Sequenz-Clip im Projektordner „Sequenzen“)
    seq = ET.SubElement(mlt, "tractor", id=seq_uuid, **{"in": "0", "out": str(gesamt - 1)})
    seq_kid = str(naechste_id[0])
    for k, v in [("kdenlive:uuid", seq_uuid), ("kdenlive:control_uuid", seq_uuid),
                 ("kdenlive:clipname", z.get("titel") or "Rohschnitt"), ("kdenlive:id", seq_kid),
                 ("kdenlive:folderid", "2"), ("kdenlive:producer_type", "17"), ("kdenlive:clip_type", "0"),
                 ("kdenlive:duration", tc(gesamt, fps)), ("kdenlive:maxduration", str(gesamt)),
                 ("kdenlive:sequenceproperties.hasAudio", "1"), ("kdenlive:sequenceproperties.hasVideo", "1"),
                 ("kdenlive:sequenceproperties.activeTrack", "2"), ("kdenlive:sequenceproperties.tracksCount", "2"),
                 ("kdenlive:sequenceproperties.documentuuid", doc_uuid),
                 ("kdenlive:sequenceproperties.guides", guides_json),
                 ("kdenlive:sequenceproperties.groups", "[]"),
                 ("kdenlive:sequenceproperties.timecodeOffset", "0")]:
        prop(seq, k, v)
    ET.SubElement(seq, "track", producer="black_track")
    ET.SubElement(seq, "track", producer=a1)
    ET.SubElement(seq, "track", producer=v1)
    for i, (spur_nr, dienst) in enumerate([(1, "mix"), (2, "qtblend")]):
        t = ET.SubElement(seq, "transition", id=f"transition{i}")
        for k, v in [("a_track", "0"), ("b_track", str(spur_nr)), ("mlt_service", dienst), ("kdenlive_id", dienst),
                     ("internal_added", "237"), ("always_active", "1")]:
            prop(t, k, v)
        if dienst == "mix":
            prop(t, "accepts_blanks", "1")
            prop(t, "sum", "1")
        else:
            prop(t, "compositing", "0")
            prop(t, "distort", "0")
            prop(t, "rotate_center", "0")
    ET.SubElement(main_bin, "entry", producer=seq_uuid, **{"in": "0", "out": str(gesamt - 1)})
    haupt = ET.SubElement(mlt, "tractor", id="projekt_tractor", global_feed="1", **{"in": "0", "out": str(gesamt - 1)})
    prop(haupt, "kdenlive:projectTractor", "1")
    ET.SubElement(haupt, "track", producer=seq_uuid, **{"in": "0", "out": str(gesamt - 1)})
    ET.indent(mlt, " ")
    return "<?xml version='1.0' encoding='utf-8'?>\n" + ET.tostring(mlt, encoding="unicode") + "\n"


def kdenlive_pruefen(text: str, z) -> list:
    fehler = []
    root = ET.fromstring(text.split("?>", 1)[1])
    ids = {el.get("id") for el in root if el.get("id")}
    for el in root.iter():
        if el.tag in ("entry", "track") and el.get("producer") not in ids:
            fehler.append(f"{el.tag}: Producer {el.get('producer')} fehlt")
    if root.get("producer") != "main_bin" or root.find("playlist[@id='main_bin']") is None:
        fehler.append("main_bin fehlt")
    for pl_id in ("playlist_v1", "playlist_a1"):
        pl = root.find(f"playlist[@id='{pl_id}']")
        laenge = 0
        for k in pl:
            if k.tag == "entry":
                laenge += int(k.get("out")) - int(k.get("in")) + 1
                prod = root.find(f"producer[@id='{k.get('producer')}']")
                if int(k.get("out")) > int(prod.get("out")):
                    fehler.append(f"{pl_id}: {k.get('producer')} out über Clip-Ende")
            elif k.tag == "blank":
                laenge += int(k.get("length"))
        if laenge != z["dauer"]:
            fehler.append(f"{pl_id}: Länge {laenge} statt {z['dauer']}")
    g = json.loads(root.find("playlist[@id='main_bin']/property[@name='kdenlive:docproperties.guides']").text)
    if not g:
        fehler.append("keine Guides")
    for p in root.iter("producer"):
        r = p.find("property[@name='resource']")
        svc = p.find("property[@name='mlt_service']").text
        if svc.startswith("avformat") and not re.match(r"/|[A-Za-z]:/", r.text):
            fehler.append(f"{p.get('id')}: Pfad nicht absolut")
    return fehler


FORMATE = {
    "edl": ("CMX3600-EDL", "edl", "text/plain; charset=utf-8"),
    "kdenlive": ("Kdenlive-Projekt", "kdenlive", "application/x-kdenlive"),
    "fcpxml": ("FCPXML 1.9 (DaVinci Resolve)", "fcpxml", "application/xml"),
}


def exportieren(P, fmt, umfang, quelle, fps):
    if fmt not in FORMATE:
        raise ValueError("Unbekanntes Format")
    z = zeitleiste(P, umfang, quelle, fps)
    if fmt == "edl":
        inhalt = edl(z)
    elif fmt == "fcpxml":
        inhalt = fcpxml(z)
    else:
        inhalt = kdenlive(z, str(P.wurzel))
    basis = re.sub(r"[^A-Za-z0-9_-]+", "-", ascii_text(z["titel"]))[:50].strip("-") or "schnitt"
    return inhalt.encode("utf-8"), f"{basis}_{quelle}_{fps}fps.{FORMATE[fmt][1]}", FORMATE[fmt][2]
