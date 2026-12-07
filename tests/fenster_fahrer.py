"""Programmfenster, das Befehle von stdin annimmt (JSON je Zeile). Gehört zu zwei_fenster.py, nicht zum Programm."""
import json
import sys
import threading
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "schnittpult"))
import app  # noqa: E402
from PySide6.QtCore import QObject, Signal, Qt  # noqa: E402
from PySide6.QtGui import QAction  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402


class Fahrer(QObject):
    befehl = Signal(str)

    def __init__(self, f):
        super().__init__(f)
        self.f = f
        self.befehl.connect(self.tun)
        threading.Thread(target=self.lesen, daemon=True).start()

    def lesen(self):
        for z in sys.stdin:
            self.befehl.emit(z)

    def antwort(self, wert=None):
        print("@" + json.dumps(wert), flush=True)

    def tun(self, zeile):
        b = json.loads(zeile)
        ziel = self.f.ansicht.focusProxy() or self.f.ansicht
        if "js" in b:
            self.f.js_warten(f"(async()=>{{{b['js']}}})()", lambda ok, w: self.antwort({"ok": ok, "w": w}), b.get("frist", 15))
        elif "tippen" in b:
            self.f.ansicht.setFocus()
            QTest.keyClicks(ziel, b["tippen"])
            self.antwort()
        elif "taste" in b:
            QTest.keyClick(ziel, Qt.Key[b["taste"]], Qt.KeyboardModifier[b.get("mit", "NoModifier")])
            self.antwort()
        elif "menue" in b:
            self.f.findChild(QAction, b["menue"]).trigger()
            self.antwort()
        elif "bild" in b:
            self.antwort(self.f.grab().save(b["bild"]))
        elif "zu" in b:
            self.antwort()
            self.f.close()


class Fenster(app.Hauptfenster):
    def __init__(self):
        super().__init__()
        self.fahrer = Fahrer(self)


app.Hauptfenster = Fenster
app.main()
