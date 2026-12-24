#!/usr/bin/env python3
"""Startet das Schnittpult im Selbsttest, auf einer Kopie des Beispielprojekts und mit eigenen Einstellungen.

    python werkzeuge/selbsttest.py <Ausgabeordner> [Startbefehl …]      (ohne Befehl: schnittpult/app.py)

Im Ausgabeordner liegen danach ergebnis.json, Bildschirmfotos und alle Exporte.
Endet mit 0 nur, wenn jeder Schritt geklappt hat.
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

BASIS = Path(__file__).resolve().parent.parent


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    aus = Path(sys.argv[1]).resolve()
    befehl = sys.argv[2:] or [sys.executable, str(BASIS / "schnittpult" / "app.py")]
    (aus / "ergebnis.json").unlink(missing_ok=True)
    aus.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as t:
        t = Path(t).resolve()
        projekt = t / "Prüf Projekt"  # absichtlich Umlaut und Leerzeichen
        shutil.copytree(BASIS / "beispielprojekt", projekt, ignore=shutil.ignore_patterns(".cache"))
        umgebung = dict(os.environ, SCHNITTPULT_SELBSTTEST=str(aus), PYTHONUTF8="1")
        for name in (("APPDATA", "LOCALAPPDATA") if os.name == "nt" else ("XDG_CONFIG_HOME", "XDG_DATA_HOME")):
            (t / name).mkdir()
            umgebung[name] = str(t / name)
        if sys.platform == "darwin":  # Einstellungen liegen dort unter ~/Library/Application Support
            umgebung["HOME"] = str(t)
        try:
            code = subprocess.run([*befehl, str(projekt)], env=umgebung, timeout=400).returncode
        except subprocess.TimeoutExpired:
            code = "Zeitüberschreitung"
        try:
            e = json.loads((aus / "ergebnis.json").read_text("utf-8"))
            if e.get("ende_text"):  # wurde der zuletzt getippte Text vor dem Beenden noch gespeichert?
                da = e["ende_text"] in (projekt / e["ende_datei"]).read_text("utf-8")
                e["schritte"].append({"schritt": f"Beenden ({e['ende_wie']}) speichert ungespeicherten Text",
                                      "ok": da and not e.get("ende_offen"), "info": "Fenster blieb offen" if e.get("ende_offen") else ""})
                e["alle_ok"] = e.get("alle_ok") and e["schritte"][-1]["ok"]
                (aus / "ergebnis.json").write_text(json.dumps(e, ensure_ascii=False, indent=2), "utf-8")
        except (OSError, ValueError, KeyError):
            pass
    try:
        e = json.loads((aus / "ergebnis.json").read_text("utf-8"))
    except (OSError, ValueError):
        sys.exit(f"Kein Ergebnis geschrieben (Programmende: {code})")
    for s in e["schritte"]:
        print("OK    " if s["ok"] else "FEHLER", s["schritt"], s["info"])
    print("System:", e.get("system"), "| ffmpeg:", e.get("ffmpeg"), "| Wiedergabe:", e.get("wiedergabe"), "| Programmende:", code)
    sys.exit(0 if code == 0 and e.get("alle_ok") else 1)


if __name__ == "__main__":
    main()
