"""Formatierung im Datenteil: Lesen, Druckansicht, Wortzählung. Das Gegenstück in der Oberfläche prüft test_bedienung.py."""
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "schnittpult"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import textformat  # noqa: E402
from test_papierkorb import TEIG, Mit as _Mit  # noqa: E402

FAELLE = json.loads((Path(__file__).resolve().parent / "format_faelle.json").read_text("utf-8"))


class Lesen(unittest.TestCase):
    def test_faelle(self):
        for roh, soll in FAELLE:
            self.assertEqual(textformat.als_html(roh), soll, roh)
            stuecke = textformat.zerlegen(roh)
            self.assertEqual("".join(roh[v:b] for v, b, _, _ in stuecke), roh, "kein Zeichen darf fehlen")


class ImProjekt(_Mit):
    def test_druckansicht_und_woerter(self):
        vorher = [(s["id"], s["woerter"]) for s in self.P.szenen_parsen(TEIG + "\n::: szene S09 \"x\"\nMehlteig ist da\n:::\n")]
        text = TEIG.replace("Eins ä.", "**Eins** ==ä==.").replace("OFF: Zwei.", "**OFF:** *Zwei*.") \
            + "\n::: szene S09 \"x\"\nMehl**teig** ++ist++ da\n:::\n"
        self.assertEqual([(s["id"], s["woerter"]) for s in self.P.szenen_parsen(text)], vorher)
        self.lege("skript/01-teig.md", text)
        self.oeffnen()
        h = self.P.skript_html()
        for x in ("OFF: <strong>Eins</strong> <mark>ä</mark>.", "<em>Zwei</em>", "<u>ist</u>"):
            self.assertIn(x, h)
        self.assertIn("**Eins**", self.P.skript_md())

    def test_titel_ohne_zeichen(self):
        self.lege("skript/02-ofen.md", "# Der **Ofen**\n")
        self.oeffnen()
        self.assertEqual(self.P.kapitel_liste()[1]["titel"], "Der Ofen")


if __name__ == "__main__":
    unittest.main()
