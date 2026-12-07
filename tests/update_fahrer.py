"""Startet ein installiertes Schnittpult gegen den Testserver und bedient es (nur für test_update.py).

    update_fahrer.py <programmordner> <adresse> neustart|beenden|unspeicherbar <ausgabe>
"""
import os
import sys
from pathlib import Path

programm, adresse, modus, aus = sys.argv[1:]
sys.argv = [str(Path(programm) / "app.py")]
sys.path.insert(0, programm)
import aktualisierung  # noqa: E402
import app  # noqa: E402
from PySide6.QtCore import QTimer  # noqa: E402

assert Path(app.__file__).parent == Path(programm)
aktualisierung.ERLAUBT = (adresse,)
aktualisierung.API, aktualisierung.DOWNLOAD = adresse + "/api", adresse + "/dl"
app.UPDATE_ERSTMALS = 1500
zeigen = app.Hauptfenster.show


def show(f):
    zeigen(f)
    uhr = QTimer(f)

    def schauen():
        if not f.updates.knopf.isVisible():
            return
        uhr.stop()
        print("Knopf:", f.updates.knopf.text(), flush=True)
        f.grab().save(aus + ".png")
        geladen()

    def geladen(da=False):  # der Knopf kann vor dem Kapitel da sein; bis dahin ist das Textfeld gesperrt
        if not da:
            return f.seite.runJavaScript("typeof S !== 'undefined' && !!S.akt", 0,
                                         lambda r: geladen(True) if r else QTimer.singleShot(50, geladen))
        # ungespeicherter Text, den der Neustart mitnehmen muss
        f.seite.runJavaScript("(()=>{const e=document.querySelector('#editor');e.value+='\\nNOCH NICHT GESPEICHERT\\n';"
                              "e.dispatchEvent(new Event('input',{bubbles:true}));return true})()", 0, weiter)

    def weiter(_):
        os.environ["SCHNITTPULT_SELBSTTEST"] = aus  # gilt erst für das neu gestartete Programm
        if modus == "unspeicherbar":
            def kaputt(*_):
                raise PermissionError(13, "gesperrt")
            app.server.plattform.ersetzen = kaputt
            app.QMessageBox.warning = staticmethod(lambda _f, titel, text: (print("Meldung:", titel, flush=True),
                                                                           QTimer.singleShot(1500, offen)))
        f.close() if modus == "beenden" else f.updates.knopf.click()

    def offen():
        print("Fenster offen:", f.isVisible(), "Neustart:", f.updates.neustart, flush=True)
        os._exit(0)
    uhr.timeout.connect(schauen)
    uhr.start(300)


app.Hauptfenster.show = show
app.main()
