#!/usr/bin/env python3
"""Schnittpult als Desktop-Programm (Qt/PySide6).

Das Fenster zeigt die Oberfläche über Qt WebEngine an; der Datenteil (server.py) läuft unsichtbar
im selben Prozess auf einem nur für dieses Fenster freigegebenen lokalen Port.
"""
import json
import os
import secrets
import shutil
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path

HIER = Path(__file__).resolve().parent
sys.path.insert(0, str(HIER))

import abgleich  # noqa: E402
import aktualisierung  # noqa: E402
import plattform  # noqa: E402
import server  # noqa: E402

from PySide6.QtCore import (QByteArray, QFileSystemWatcher, QLockFile, QMarginsF, QObject, QStandardPaths, QTimer, QUrl, Qt,  # noqa: E402
                            Signal)
from PySide6.QtGui import QAction, QDesktopServices, QIcon, QKeySequence, QPageLayout, QPageSize  # noqa: E402
from PySide6.QtNetwork import QNetworkCookie  # noqa: E402
from PySide6.QtWebEngineCore import (QWebEnginePage, QWebEngineProfile, QWebEngineScript,  # noqa: E402
                                     QWebEngineSettings)
from PySide6.QtWebEngineWidgets import QWebEngineView  # noqa: E402
from PySide6.QtWidgets import (QApplication, QFileDialog, QMainWindow, QMessageBox, QPushButton, QSizePolicy,  # noqa: E402
                               QTextBrowser, QWidget)  # noqa: E402

VERSION = "1.6.0"
KONFIG = plattform.konfig_ordner() / "einstellungen.json"
BEVORZUGTER_PORT = 47615
UPDATE_ERSTMALS = 5_000  # ms nach dem Start
UPDATE_ABSTAND = 4 * 3600 * 1000
HINWEIS_NACH, FRAGE_NACH = 1_000, 15_000  # ms, wenn das Speichern vor dem Schließen dauert
# Ohne SP ist die Seite noch nicht geladen. Bis dahin ist das Textfeld gesperrt, es kann also nichts verloren gehen.
ABSCHLIESSEN = "window.SP ? SP.abschliessen() : !document.querySelector('#editor:not([readonly])')"
WEITERARBEITEN = "window.SP && SP.weiterarbeiten()"
WA = QWebEnginePage.WebAction
NICHT_IM_KONTEXTMENUE = {
    WA.Back, WA.Forward, WA.Reload, WA.ReloadAndBypassCache, WA.Stop, WA.ViewSource, WA.SavePage,
    WA.InspectElement, WA.OpenLinkInNewWindow, WA.OpenLinkInNewTab, WA.OpenLinkInThisWindow,
    WA.OpenLinkInNewBackgroundTab, WA.DownloadLinkToDisk, WA.DownloadImageToDisk, WA.DownloadMediaToDisk,
    WA.CopyLinkToClipboard, WA.CopyImageUrlToClipboard, WA.CopyMediaUrlToClipboard, WA.CopyImageToClipboard,
}


# ------------------------------------------------------------ Einstellungen

def einstellungen_laden() -> dict:
    try:
        return json.loads(KONFIG.read_text("utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}


def einstellungen_speichern(e: dict):
    KONFIG.parent.mkdir(parents=True, exist_ok=True)
    KONFIG.write_text(json.dumps(e, ensure_ascii=False, indent=2), "utf-8")


def beispiel_vorlage() -> Path | None:
    return next((o for o in (HIER / "beispielprojekt", HIER.parent / "beispielprojekt") if o.is_dir()), None)


class Seite(QWebEnginePage):
    def __init__(self, profil, fenster):
        super().__init__(profil, fenster)
        self.fenster = fenster
        self.abgestuerzt = False
        self.renderProcessTerminated.connect(lambda *_: setattr(self, "abgestuerzt", True))
        self.loadStarted.connect(lambda: setattr(self, "abgestuerzt", False))

    def acceptNavigationRequest(self, url, art, hauptframe):
        if url.scheme() == "file":  # z. B. eine Datei, die neben die Seite gezogen wurde
            return False
        # Fremde Links im normalen Browser öffnen, nie im Programmfenster
        if url.host() not in ("127.0.0.1", "localhost") and url.scheme() in ("http", "https"):
            QDesktopServices.openUrl(url)
            return False
        return super().acceptNavigationRequest(url, art, hauptframe)

    def createWindow(self, _typ):
        return None

    def javaScriptConsoleMessage(self, stufe, text, zeile, quelle):
        if os.environ.get("SCHNITTPULT_DEBUG") or stufe == QWebEnginePage.JavaScriptConsoleMessageLevel.ErrorMessageLevel:
            print(f"[js] {text} ({quelle}:{zeile})", file=sys.stderr)


class Aktualisierer(QObject):
    """Verbindet aktualisierung.py mit dem Fenster: sucht im Hintergrund, zeigt einen Knopf, installiert beim Beenden."""
    ergebnis = Signal(str, str)  # "bereit" | "aktuell" | "fehler", Version bzw. Grund

    def __init__(self, fenster):
        super().__init__(fenster)
        self.f = fenster
        self.ordner = plattform.daten_ordner() / "updates"
        self.programm = None if os.environ.get("SCHNITTPULT_SELBSTTEST") else aktualisierung.programmordner()
        self.laeuft = self.manuell = self.neustart = self.sitzungsende = False
        self.knopf = QPushButton(fenster.menuBar())
        self.knopf.setObjectName("update-knopf")
        self.knopf.setFlat(True)
        self.knopf.clicked.connect(self.jetzt_neu_starten)
        self.knopf.hide()
        self.ergebnis.connect(self.fertig)
        if not self.programm:
            return
        instanzen = plattform.daten_ordner() / "instanzen"
        instanzen.mkdir(parents=True, exist_ok=True)
        self.sperre = self.sperrdatei(instanzen / f"{os.getpid()}.lock")
        self.sperre.tryLock(0)
        # Beim Abmelden oder Herunterfahren nicht installieren, das könnte mittendrin abgeschossen werden
        QApplication.instance().commitDataRequest.connect(self.sitzung_endet, Qt.ConnectionType.DirectConnection)
        if not self.andere_instanz():
            aktualisierung.aufraeumen(self.ordner, VERSION)
        s = aktualisierung.bereit(self.ordner, VERSION)
        if s and (self.automatisch_an() or s.get("manuell")):
            self.hinweis(s)
        self.uhr = QTimer(self)
        self.uhr.timeout.connect(self.automatisch)
        self.uhr.start(UPDATE_ABSTAND)
        QTimer.singleShot(UPDATE_ERSTMALS, self.automatisch)

    @staticmethod
    def sperrdatei(p: Path) -> QLockFile:
        s = QLockFile(str(p))
        s.setStaleLockTime(0)  # nur Sperren beendeter Prozesse gelten als verwaist
        return s

    def andere_instanz(self) -> bool:
        for p in (plattform.daten_ordner() / "instanzen").glob("*.lock"):
            if p.stem != str(os.getpid()):
                s = self.sperrdatei(p)
                if not s.tryLock(0):
                    return True
                s.unlock()
        return False

    def sitzung_endet(self, _):
        self.sitzungsende = True

    def automatisch_an(self) -> bool:
        return self.f.e.get("auto_update", True) is not False

    def automatisch_setzen(self, an: bool):
        self.f.e["auto_update"] = bool(an)
        einstellungen_speichern(self.f.e)
        if an:
            self.automatisch()

    def automatisch(self):
        if self.automatisch_an():
            self.starten(False)

    def von_hand(self):
        if not self.programm:
            paket = aktualisierung.mac_paket() if plattform.MAC else None
            grund = (aktualisierung.mac_hindernis(paket) if paket else None) or (
                "Dieses Schnittpult läuft nicht aus einer Installation und kann sich deshalb nicht selbst aktualisieren.")
            QMessageBox.information(self.f, "Updates", f"Schnittpult {VERSION}\n\n{grund}")
            return
        self.f.js("SP.meldung('Suche nach Updates …')")
        self.starten(True)

    def starten(self, manuell: bool):
        self.manuell = self.manuell or manuell
        if self.laeuft or not self.programm:
            return
        self.laeuft = True

        def arbeit():
            try:
                s = aktualisierung.suchen(self.ordner, VERSION, manuell)
                meldung = ("bereit", s["version"]) if s else ("aktuell", "")
            except aktualisierung.Fehler as e:
                meldung = ("fehler", str(e))
            except Exception as e:  # der Updater darf das Programm nie stören
                meldung = ("fehler", type(e).__name__)
            try:
                self.ergebnis.emit(*meldung)
            except RuntimeError:  # Fenster inzwischen geschlossen
                pass
        threading.Thread(target=arbeit, daemon=True).start()

    def fertig(self, art, text):
        manuell, self.manuell, self.laeuft = self.manuell, False, False
        s = aktualisierung.bereit(self.ordner, VERSION) if art == "bereit" else None
        if s:
            if manuell and not s["manuell"]:  # von Hand gesucht, während die automatische Suche schon lief
                s["manuell"] = True
                try:
                    aktualisierung.stand_schreiben(self.ordner, s)
                except OSError:
                    pass
            self.hinweis(s)
        if not manuell:
            return
        if s:
            box = QMessageBox(QMessageBox.Icon.Information, "Updates", f"Schnittpult {text} ist geladen.", parent=self.f)
            box.setInformativeText("Es wird beim Beenden installiert, oder jetzt sofort mit einem Neustart.")
            jetzt = box.addButton("Jetzt neu starten", QMessageBox.ButtonRole.AcceptRole)
            box.addButton("Beim Beenden", QMessageBox.ButtonRole.RejectRole)
            box.exec()
            if box.clickedButton() is jetzt:
                self.jetzt_neu_starten()
        elif art == "fehler":
            QMessageBox.warning(self.f, "Updates", f"Die Suche nach Updates hat nicht geklappt ({text}).\n\n"
                                "Das Schnittpult läuft normal weiter.")
        else:
            QMessageBox.information(self.f, "Updates", f"Schnittpult {VERSION} – es gibt kein neueres Update.")

    def hinweis(self, s):
        if s["versuche"]:
            self.knopf.setText(f"Update auf {s['version']} hat nicht geklappt – noch einmal versuchen")
        else:
            self.knopf.setText(f"Version {s['version']} ist bereit – Jetzt neu starten")
        self.knopf.setToolTip("Vorher wird alles gespeichert. Sonst wird das Update beim Beenden installiert.")
        if plattform.MAC:  # die Menüleiste gehört dort dem System und zeigt keine Knöpfe
            if not hasattr(self, "leiste"):
                self.leiste = self.f.addToolBar("Update")
                self.leiste.setObjectName("update-leiste")
                self.leiste.setMovable(False)
                platz = QWidget()
                platz.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
                self.leiste.addWidget(platz)
                self.leiste.addWidget(self.knopf)
            self.knopf.show()
            self.leiste.show()
            return
        self.f.menuBar().setCornerWidget(self.knopf)
        self.knopf.show()
        self.f.menuBar().adjustSize()

    def jetzt_neu_starten(self):
        if self.andere_instanz():
            QMessageBox.information(self.f, "Updates", "Das Schnittpult ist noch in einem zweiten Fenster offen. "
                                    "Bitte erst das andere Fenster schließen.")
            return
        self.neustart = True
        self.f.close()

    def nach_dem_schliessen(self):
        """Das Fenster ist zu, alles ist gespeichert."""
        if not self.programm:
            return
        s = aktualisierung.bereit(self.ordner, VERSION)
        gewollt = s and (self.neustart or ((self.automatisch_an() or s["manuell"])
                                           and s["versuche"] < aktualisierung.MAX_VERSUCHE))
        # Liegt ein Projekt im Programmordner, würde der Austausch es mitreißen
        projekt_drin = any(self.programm in Path(p).parents for p in self.f.e.get("zuletzt", []))
        gestartet = False
        if gewollt and not self.sitzungsende and not projekt_drin and not self.andere_instanz():
            gestartet = aktualisierung.installieren(self.ordner, s, self.neustart)
        self.sperre.unlock()
        if self.neustart and not self.sitzungsende:
            if plattform.MAC:
                if not gestartet:  # sonst startet das Austauschskript, notfalls die alte Version
                    aktualisierung.mac_oeffnen(self.programm)
            elif not plattform.WINDOWS:
                aktualisierung.linux_neustart(self.programm)  # bei einem Fehlschlag ist das die alte Version
            elif not gestartet:
                subprocess.Popen([sys.executable], env=aktualisierung.saubere_umgebung())


class Waechter(QObject):
    """Meldet Änderungen im Projektordner sofort an den Live-Abgleich. Der sieht zusätzlich selbst regelmäßig nach,
    denn auf Netzlaufwerken und nach dem Ersetzen von Dateien bleibt so eine Meldung manchmal aus."""
    def __init__(self, fenster):
        super().__init__(fenster)
        self.w = None
        self.uhr = QTimer(self)
        self.uhr.setSingleShot(True)
        self.uhr.setInterval(500)
        self.uhr.timeout.connect(self.ergaenzen)

    def beobachten(self, wurzel: Path):
        self.wurzel = wurzel
        if self.w:
            self.w.deleteLater()
        self.w = QFileSystemWatcher(self)
        self.w.fileChanged.connect(self.bemerkt)
        self.w.directoryChanged.connect(self.bemerkt)
        self.ergaenzen()

    def bemerkt(self, _):
        if server.Handler.projekt and server.Handler.projekt.live:
            server.Handler.projekt.live.anstossen()
        if not self.uhr.isActive():
            self.uhr.start()

    def ergaenzen(self):
        """Ersetzte Dateien fallen aus der Überwachung, neue kommen hinzu."""
        soll = [self.wurzel, self.wurzel / "projekt.json"]
        for o, muster in (("skript", "*.md"), ("szenen", "*.json"), ("anwesenheit", "*.json"), ("papierkorb", "*")):
            soll += [self.wurzel / o, *(self.wurzel / o).glob(muster)]
        fehlt = {str(p) for p in soll if p.exists()} - set(self.w.files()) - set(self.w.directories())
        if fehlt:
            self.w.addPaths(sorted(fehlt))


class Ansicht(QWebEngineView):
    """Dateien, die ins Fenster gezogen werden. Die Seite selbst erfährt keine Pfade, deshalb fängt Qt sie vorher ab.
    Gezogener Text bleibt Sache der Seite."""
    def __init__(self, fenster):
        super().__init__(fenster)
        self.f = fenster

    @staticmethod
    def dateien(ev) -> bool:
        """Nur Ziehen mit Dateien abfangen. Text und reine Weblinks bleiben Sache der Seite."""
        md = ev.mimeData()
        return md.hasUrls() and any(u.scheme() not in ("http", "https") for u in md.urls())

    def _ziehen(self, ev, weiter):
        if not self.dateien(ev):
            return weiter(ev)
        ev.setDropAction(Qt.DropAction.CopyAction)  # nie verschieben: Die Quelle darf das Original nicht löschen
        ev.accept()

    def dragEnterEvent(self, ev):
        self._ziehen(ev, super().dragEnterEvent)

    def dragMoveEvent(self, ev):
        self._ziehen(ev, super().dragMoveEvent)

    def dropEvent(self, ev):
        if not self.dateien(ev):
            return super().dropEvent(ev)
        self._ziehen(ev, None)
        urls = ev.mimeData().urls()
        QTimer.singleShot(0, lambda: self.abgelegt(urls))

    def abgelegt(self, urls):
        lokal = [u.toLocalFile() for u in urls if u.isLocalFile()]
        if len(lokal) < len(urls):
            self.f.js("SP.meldung('Einige Dateien liegen nicht direkt auf diesem Computer (z. B. auf dem Handy oder im Netz). "
                      "Bitte erst in einen Ordner kopieren und von dort einfügen.', true)")
        if lokal and self.f.server:
            self.f.js(f"window.SP && SP.einfuegen({json.dumps(lokal)})")


class Waehler(QObject):
    """Dateidialog für „Vom Computer wählen …“. Der Server fragt aus seinem Faden, der Dialog läuft im Hauptfaden."""
    frage = Signal(object)

    def __init__(self, fenster):
        super().__init__(fenster)
        self.f = fenster
        self.frage.connect(self.zeigen)

    def __call__(self, ordner: str) -> list[str]:
        fertig, antwort = threading.Event(), {}
        self.frage.emit((fertig, antwort))
        fertig.wait()
        return antwort.get("pfade", [])

    def zeigen(self, warte):
        fertig, antwort = warte
        try:
            endungen = sorted(server.MEDIEN_ENDUNGEN)
            muster = " ".join(f"*{e} *{e.upper()}" for e in endungen)
            start = self.f.e.get("einfuegen_ordner") or str(Path.home())
            pfade, _ = QFileDialog.getOpenFileNames(self.f, "Dateien in den Projektordner einfügen", start,
                                                    f"Video, Ton und Bilder ({muster});;Alle Dateien (*)")
            if pfade:
                self.f.e["einfuegen_ordner"] = str(Path(pfade[0]).parent)
                einstellungen_speichern(self.f.e)
            antwort["pfade"] = pfade
        finally:
            fertig.set()


class Fensterbefehle(QObject):
    """Was die Seite nicht selbst darf: Zwischenablage, Dateien in anderen Programmen. Der Server ruft aus seinem Faden."""
    auftrag = Signal(str, object)

    def __init__(self, fenster):
        super().__init__(fenster)
        self.f = fenster
        self.auftrag.connect(self.tun)

    def __call__(self, befehl: str, ziel: Path | None):
        if befehl == "ordner" and plattform.im_ordner_zeigen(ziel):
            return
        self.auftrag.emit(befehl, ziel)

    def tun(self, befehl, ziel):
        if befehl in ("cut", "copy", "paste"):
            return self.f.seite.triggerAction({"cut": WA.Cut, "copy": WA.Copy, "paste": WA.Paste}[befehl])
        if not self.f.extern_oeffnen(ziel if befehl == "oeffnen" else ziel.parent):
            self.f.js("SP.meldung('Dafür ist auf diesem Computer kein Programm eingerichtet.', true)")


class Hauptfenster(QMainWindow):
    def __init__(self):
        super().__init__()
        self.e = einstellungen_laden()
        self.server = None
        self.port = None
        self.token = secrets.token_urlsafe(24)
        self.wurzel: Path | None = None
        self.schliessen_ok = False
        self.sichert = False  # erst_speichern() läuft
        self.kopierfrage = None  # Frage, ob das Kopieren abgewartet werden soll
        self.testziel: Path | None = None  # nur Selbsttest: Exporte ohne Dialog hierhin
        self.downloads = []

        self.setWindowTitle("Schnittpult")
        self.setMinimumSize(900, 560)
        if self.e.get("geometrie"):
            self.restoreGeometry(QByteArray.fromBase64(self.e["geometrie"].encode()))
        else:
            self.resize(1440, 900)

        speicher = plattform.daten_ordner() / "webprofil"
        self.profil = QWebEngineProfile("schnittpult", self)
        self.profil.setPersistentStoragePath(str(speicher))
        self.profil.setCachePath(str(speicher / "cache"))
        s = self.profil.settings()
        s.setAttribute(QWebEngineSettings.WebAttribute.PlaybackRequiresUserGesture, False)
        s.setAttribute(QWebEngineSettings.WebAttribute.FullScreenSupportEnabled, True)
        s.setAttribute(QWebEngineSettings.WebAttribute.LocalStorageEnabled, True)
        skript = QWebEngineScript()
        skript.setName("desktop")
        skript.setSourceCode("window.SP_DESKTOP = true;" + (
            "window.SP_PROXY = true;" if os.environ.get("SCHNITTPULT_PROXY") else ""))  # Proxy-Weg zum Testen erzwingen
        skript.setInjectionPoint(QWebEngineScript.InjectionPoint.DocumentCreation)
        skript.setWorldId(QWebEngineScript.ScriptWorldId.MainWorld)
        self.profil.scripts().insert(skript)
        self.profil.downloadRequested.connect(self.download)

        self.ansicht = Ansicht(self)
        self.seite = Seite(self.profil, self)
        self.ansicht.setPage(self.seite)
        self.ansicht.setZoomFactor(float(self.e.get("zoom", 1.0)))
        self.ansicht.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.ansicht.customContextMenuRequested.connect(self.kontextmenue)
        self.seite.titleChanged.connect(lambda t: self.setWindowTitle(t or "Schnittpult"))
        self.seite.fullScreenRequested.connect(self.vollbild_anfrage)
        self.setCentralWidget(self.ansicht)
        self.updates = Aktualisierer(self)
        self.waechter = Waechter(self)
        server.Handler.waehlen = Waehler(self)
        server.Handler.fenster = Fensterbefehle(self)
        self.menues_bauen()
        self.statusBar().hide()

    # ------------------------------------------------------------ Menüs
    def aktion(self, menue, text, funktion, kuerzel=None, name=None):
        a = QAction(text, self)
        if kuerzel:
            a.setShortcut(QKeySequence(kuerzel))
            a.setShortcutContext(Qt.ShortcutContext.WindowShortcut)
        a.triggered.connect(funktion)
        a.setObjectName(name or text)
        menue.addAction(a)
        return a

    def js(self, code):
        self.seite.runJavaScript(code)

    def menues_bauen(self):
        mb = self.menuBar()
        d = mb.addMenu("&Datei")
        self.aktion(d, "Neues Projekt …", self.neues_projekt)
        self.aktion(d, "Projekt öffnen …", self.projekt_oeffnen_dialog, QKeySequence.StandardKey.Open)
        self.zuletzt_menue = d.addMenu("Zuletzt geöffnet")
        self.zuletzt_menue.aboutToShow.connect(self.zuletzt_fuellen)
        d.addSeparator()
        self.aktion(d, "Neues Kapitel …", lambda: self.js("SP.neuesKapitel()"), "Ctrl+Shift+K")
        self.aktion(d, "Speichern", lambda: self.js("SP.vonHand().then(()=>SP.istUngespeichert()||SP.meldung('Gespeichert.'))"),
                    QKeySequence.StandardKey.Save, "speichern")
        d.addSeparator()
        self.aktion(d, "Projektordner im Dateimanager zeigen", self.ordner_zeigen)
        self.aktion(d, "Materialordner hinzufügen …", self.materialordner_hinzu)
        self.aktion(d, "Gesicherte Fassungen", self.sicherungen_zeigen)
        d.addSeparator()
        live = self.aktion(d, "Live-Abgleich", lambda an: self.js(f"SP.liveSetzen({json.dumps(an)})"), name="live")
        live.setCheckable(True)
        d.aboutToShow.connect(lambda: live.setChecked(abgleich.einstellungen()["an"]))
        self.aktion(d, "Anzeigename …", lambda: self.js("SP.live()"), name="anzeigename")
        d.addSeparator()
        # StandardKey.Quit ist unter Windows leer. Auf dem Mac wandert der Eintrag ins Programmmenü (⌘Q)
        self.aktion(d, "Beenden", self.close, "Ctrl+Q").setMenuRole(QAction.MenuRole.QuitRole)

        b = mb.addMenu("&Bearbeiten")
        for text, wa, k in [("Rückgängig", WA.Undo, QKeySequence.StandardKey.Undo),
                            ("Wiederholen", WA.Redo, QKeySequence.StandardKey.Redo), (None, None, None),
                            ("Ausschneiden", WA.Cut, QKeySequence.StandardKey.Cut),
                            ("Kopieren", WA.Copy, QKeySequence.StandardKey.Copy),
                            ("Einfügen", WA.Paste, QKeySequence.StandardKey.Paste),
                            ("Alles auswählen", WA.SelectAll, QKeySequence.StandardKey.SelectAll)]:
            if text is None:
                b.addSeparator()
                continue
            self.aktion(b, text, (lambda _=False, w=wa: self.verlauf(w)) if wa in (WA.Undo, WA.Redo)
                        else lambda _=False, w=wa: self.seite.triggerAction(w), k)
        b.addSeparator()
        self.aktion(b, "Neue Szene einfügen", lambda: self.js("SP.neueSzene()"), "Ctrl+Shift+N", "neue-szene")
        self.aktion(b, "Quellraster && Projekt-Einstellungen", lambda: self.js("SP.ansicht('einstellungen')"), "Ctrl+,") \
            .setMenuRole(QAction.MenuRole.PreferencesRole)

        a = mb.addMenu("&Ansicht")
        for i, (text, name) in enumerate([("Skript", "skript"), ("Übersicht", "uebersicht"),
                                          ("Material scannen", "scan"), ("Quellraster && Projekt", "einstellungen")], 1):
            self.aktion(a, text, lambda _=False, n=name: self.js(f"SP.ansicht('{n}')"), f"Ctrl+{i}", "ansicht-" + name)
        self.aktion(a, "Papierkorb", lambda: self.js("SP.papierkorb()"), "Ctrl+5", "ansicht-papierkorb")
        a.addSeparator()
        self.aktion(a, "Bearbeiten / Lesen umschalten", lambda: self.js("SP.ansicht('skript').then(()=>SP.modus())"),
                    "Ctrl+E", "modus")
        a.addSeparator()
        self.aktion(a, "Vergrößern", lambda: self.zoom(1.1), QKeySequence.StandardKey.ZoomIn)
        self.aktion(a, "Verkleinern", lambda: self.zoom(1 / 1.1), QKeySequence.StandardKey.ZoomOut)
        self.aktion(a, "Originalgröße", lambda: self.zoom(None), "Ctrl+0")
        self.aktion(a, "Vollbild", self.vollbild, QKeySequence.StandardKey.FullScreen)
        a.addSeparator()
        self.aktion(a, "Neu laden (nach Änderungen von außen)", self.neu_laden, QKeySequence.StandardKey.Refresh)

        x = mb.addMenu("E&xport")
        self.aktion(x, "Export ins Schnittprogramm (Kdenlive / DaVinci / EDL) …",
                    lambda: self.js("SP.schnittExport()"), "Ctrl+Shift+E", "schnitt")
        x.addSeparator()
        self.aktion(x, "Rechteliste (CSV) …", lambda: self.export_url("/export/quellen.csv?nur=rechte"), name="rechteliste")
        self.aktion(x, "Quellraster komplett (CSV) …", lambda: self.export_url("/export/quellen.csv"), name="quellraster")
        x.addSeparator()
        self.aktion(x, "Skript als PDF …", self.pdf_export, "Ctrl+P", "pdf")
        self.aktion(x, "Skript als Markdown …", lambda: self.export_url("/export/skript.md"), name="markdown")

        h = mb.addMenu("&Hilfe")
        self.aktion(h, "Anleitung öffnen", self.anleitung, QKeySequence.StandardKey.HelpContents)
        h.addSeparator()
        self.aktion(h, "Nach Updates suchen …", self.updates.von_hand, name="updates-suchen")
        auto = self.aktion(h, "Updates automatisch installieren", self.updates.automatisch_setzen, name="updates-auto")
        auto.setCheckable(True)
        auto.setChecked(self.updates.automatisch_an())
        h.addSeparator()
        self.aktion(h, f"Version {VERSION}", self.ueber, name="version").setEnabled(False)
        self.aktion(h, "Über Schnittpult", self.ueber).setMenuRole(QAction.MenuRole.AboutRole)

    def verlauf(self, wa):
        self.js(f"SP.rueckgaengig({json.dumps(wa == WA.Redo)})")

    def kontextmenue(self, punkt):
        menue = self.ansicht.createStandardContextMenu()
        for wa, text in ((WA.Undo, "Rückgängig"), (WA.Redo, "Wiederholen")):  # der Editor führt seinen Verlauf selbst
            a = self.seite.action(wa)
            if a in menue.actions():
                ersatz = QAction(text, menue)
                ersatz.triggered.connect(lambda _=False, w=wa: self.verlauf(w))
                menue.insertAction(a, ersatz)
                menue.removeAction(a)
        verboten = {self.seite.action(w) for w in NICHT_IM_KONTEXTMENUE}
        for a in list(menue.actions()):
            if a in verboten:
                menue.removeAction(a)
        # doppelte/führende Trenner entfernen
        vorher_trenner = True
        for a in list(menue.actions()):
            if a.isSeparator() and vorher_trenner:
                menue.removeAction(a)
            vorher_trenner = a.isSeparator()
        if menue.actions():
            menue.exec(self.ansicht.mapToGlobal(punkt))

    # ------------------------------------------------------------ Projekte
    def basis(self):
        return f"http://127.0.0.1:{self.port}"

    def projekt_oeffnen(self, pfad, nachfragen=True) -> bool:
        wurzel = Path(pfad).expanduser().resolve()
        if not wurzel.is_dir():
            QMessageBox.warning(self, "Projekt nicht gefunden", f"Den Ordner gibt es nicht (mehr):\n{wurzel}")
            self.zuletzt_entfernen(wurzel)
            return False
        if not server.ist_projekt(wurzel):
            if nachfragen and QMessageBox.question(
                    self, "Kein Schnittpult-Projekt",
                    f"Der Ordner\n{wurzel}\nist noch kein Schnittpult-Projekt.\n\nSoll hier ein neues Projekt angelegt werden? "
                    "Vorhandene Dateien bleiben unangetastet.") != QMessageBox.StandardButton.Yes:
                return False
            server.projekt_anlegen(wurzel)

        def weiter():
            if self.server is None:
                try:
                    self.server, self.port = server.starte_server(wurzel, BEVORZUGTER_PORT, self.token)
                except OSError:
                    self.server, self.port = server.starte_server(wurzel, 0, self.token)
                cookie = QNetworkCookie(QByteArray(b"sp_token"), QByteArray(self.token.encode()))
                cookie.setPath("/")
                cookie.setHttpOnly(True)
                # erst laden, wenn das Zugangs-Cookie wirklich gesetzt ist (setCookie arbeitet asynchron)
                ziel = QUrl(self.basis() + "/")
                geladen = []

                def cookie_da(c):
                    if bytes(c.name()) == b"sp_token" and not geladen:
                        geladen.append(1)
                        self.seite.setUrl(ziel)
                self.profil.cookieStore().cookieAdded.connect(cookie_da)
                self.profil.cookieStore().setCookie(cookie, QUrl(self.basis()))
                QTimer.singleShot(1500, lambda: cookie_da(cookie))  # Sicherheitsnetz
                self.wurzel = wurzel
                self.waechter.beobachten(wurzel)
                self.zuletzt_merken(wurzel)
                return
            else:
                server.projekt_wechseln(wurzel)
            self.wurzel = wurzel
            self.waechter.beobachten(wurzel)
            self.zuletzt_merken(wurzel)
            self.seite.setUrl(QUrl(self.basis() + "/"))

        if self.server is not None:
            self.erst_speichern("wechseln", weiter)
        else:
            weiter()
        return True

    def projekt_oeffnen_dialog(self):
        start = str(self.wurzel.parent if self.wurzel else Path.home())
        pfad = QFileDialog.getExistingDirectory(self, "Projektordner öffnen", start)
        if pfad:
            self.projekt_oeffnen(pfad)

    def neues_projekt(self):
        pfad = QFileDialog.getExistingDirectory(
            self, "Ordner für das neue Projekt wählen (am besten ein leerer Ordner)", str(Path.home()))
        if not pfad:
            return
        if server.ist_projekt(Path(pfad)):
            QMessageBox.information(self, "Projekt vorhanden", "In diesem Ordner gibt es schon ein Projekt – es wird geöffnet.")
        else:
            server.projekt_anlegen(Path(pfad))
        self.projekt_oeffnen(pfad, nachfragen=False)

    def zuletzt_merken(self, wurzel):
        z = [p for p in self.e.get("zuletzt", []) if Path(p) != wurzel]
        self.e["zuletzt"] = [str(wurzel)] + z[:9]
        einstellungen_speichern(self.e)

    def zuletzt_entfernen(self, wurzel):
        self.e["zuletzt"] = [p for p in self.e.get("zuletzt", []) if Path(p) != wurzel]
        einstellungen_speichern(self.e)

    def zuletzt_fuellen(self):
        m = self.zuletzt_menue
        m.clear()
        for p in self.e.get("zuletzt", []):
            titel = p
            try:
                titel = json.loads((Path(p) / "projekt.json").read_text("utf-8")).get("titel") or p
            except (OSError, json.JSONDecodeError):
                pass
            a = m.addAction(f"{titel}   —   {p}")
            a.triggered.connect(lambda _=False, pfad=p: self.projekt_oeffnen(pfad))
        if not m.actions():
            m.addAction("(noch keine)").setEnabled(False)

    @staticmethod
    def extern_oeffnen(p: Path) -> bool:
        return QDesktopServices.openUrl(QUrl.fromLocalFile(str(p)))

    def ordner_zeigen(self):
        if self.wurzel:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.wurzel)))

    def sicherungen_zeigen(self):
        if self.wurzel:
            o = server.Handler.projekt.live.sicherungen
            o.mkdir(parents=True, exist_ok=True)
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(o)))

    def materialordner_hinzu(self):
        if not self.wurzel:
            return
        pfad = QFileDialog.getExistingDirectory(self, "Ordner mit Videomaterial wählen", str(self.wurzel))
        if not pfad:
            return
        k = server.Handler.projekt.konfig()
        rel = plattform.projekt_pfad(Path(pfad).resolve(), self.wurzel)
        if rel not in k.get("materialordner", []):
            k.setdefault("materialordner", []).append(rel)
            server.Handler.projekt.schreiben(server.Handler.projekt.datei, json.dumps(k, ensure_ascii=False, indent=2) + "\n")
        self.js(f"SP.meldung({json.dumps('Materialordner hinzugefügt: ' + rel)}); SP.ansicht('scan')")

    # ------------------------------------------------------------ Exporte
    def export_ordner(self) -> Path:
        o = self.e.get("exportordner")
        if o and Path(o).is_dir():
            return Path(o)
        ziel = (self.wurzel or Path.home()) / "exporte"
        ziel.mkdir(exist_ok=True)
        return ziel

    def speicherziel(self, vorschlag: str, filter_: str) -> Path | None:
        if self.testziel:
            return self.testziel / vorschlag
        pfad, _ = QFileDialog.getSaveFileName(self, "Exportieren nach …", str(self.export_ordner() / vorschlag), filter_)
        if not pfad:
            return None
        self.e["exportordner"] = str(Path(pfad).parent)
        einstellungen_speichern(self.e)
        return Path(pfad)

    def export_url(self, pfad):
        if self.port:
            self.js("SP.speichern()")
            QTimer.singleShot(400, lambda: self.seite.download(QUrl(self.basis() + pfad)))

    def download(self, d):
        name = d.downloadFileName()
        endung = Path(name).suffix
        ziel = self.speicherziel(name, f"*{endung} ({'*' + endung});;Alle Dateien (*)")
        if not ziel:
            d.cancel()
            return
        try:
            ziel.unlink(missing_ok=True)  # Überschreiben wurde im Dialog bestätigt
        except OSError:  # Windows: z. B. CSV noch in Excel offen
            d.cancel()
            return self.js(f"SP.meldung({json.dumps(f'„{ziel.name}“ ist noch in einem anderen Programm geöffnet.')}, true)")
        d.setDownloadDirectory(str(ziel.parent))
        d.setDownloadFileName(ziel.name)
        self.downloads.append(d)
        d.isFinishedChanged.connect(lambda: self.download_fertig(d, ziel))
        d.accept()

    def download_fertig(self, d, ziel):
        ok = d.state() == d.DownloadState.DownloadCompleted
        text = f"Exportiert: {ziel}" if ok else f"Export fehlgeschlagen: {d.interruptReasonString()}"
        self.js(f"SP.meldung({json.dumps(text)}, {json.dumps(not ok)})")

    def pdf_export(self):
        if not self.port:
            return
        ziel = self.speicherziel("skript.pdf", "PDF (*.pdf)")
        if not ziel:
            return
        self.js("SP.speichern()")
        self._pdfseite = QWebEnginePage(self.profil, self)

        def geladen(ok):
            if not ok:
                return self.js("SP.meldung('PDF-Export fehlgeschlagen', true)")
            layout = QPageLayout(QPageSize(QPageSize.PageSizeId.A4), QPageLayout.Orientation.Portrait,
                                 QMarginsF(18, 16, 18, 16), QPageLayout.Unit.Millimeter)
            self._pdfseite.printToPdf(str(ziel), layout)

        def fertig(pfad, ok):
            self.js(f"SP.meldung({json.dumps(('PDF gespeichert: ' if ok else 'PDF fehlgeschlagen: ') + pfad)}, {json.dumps(not ok)})")
            self.pdf_ergebnis = (pfad, ok)
        self._pdfseite.loadFinished.connect(geladen)
        self._pdfseite.pdfPrintingFinished.connect(fertig)
        QTimer.singleShot(400, lambda: self._pdfseite.setUrl(QUrl(self.basis() + "/export/skript.html")))

    # ------------------------------------------------------------ Sonstiges
    def zoom(self, faktor):
        z = 1.0 if faktor is None else max(0.5, min(2.5, self.ansicht.zoomFactor() * faktor))
        self.ansicht.setZoomFactor(z)
        self.e["zoom"] = z
        einstellungen_speichern(self.e)

    def vollbild(self):
        self.showNormal() if self.isFullScreen() else self.showFullScreen()

    def vollbild_anfrage(self, anfrage):
        anfrage.accept()
        if anfrage.toggleOn():
            self.menuBar().hide()
            self.showFullScreen()
        else:
            self.menuBar().show()
            self.showNormal()

    def neu_laden(self):
        def laden():
            live = server.Handler.projekt.live
            if live.an:  # ein liegen gebliebener Entwurf würde sonst beim nächsten Speichern ersetzt
                live.entwuerfe_retten()
            self.seite.setUrl(QUrl(self.basis() + "/"))
        if self.server:
            self.erst_speichern("neu laden", laden)

    def anleitung(self):
        for kandidat in (HIER.parent / "README.md", HIER / "README.md"):
            if kandidat.exists():
                if plattform.WINDOWS:  # .md ist dort mit keinem Programm verknüpft
                    return self.anleitung_fenster(kandidat)
                QDesktopServices.openUrl(QUrl.fromLocalFile(str(kandidat)))
                return

    def anleitung_fenster(self, datei):
        self._anleitung = t = QTextBrowser(self)
        t.setWindowFlag(Qt.WindowType.Window)
        t.setWindowTitle("Schnittpult – Anleitung")
        t.setWindowIcon(self.windowIcon())
        t.setOpenExternalLinks(True)
        t.setMarkdown(plattform.text_lesen(datei))
        t.resize(900, 800)
        t.show()

    def ueber(self):
        QMessageBox.about(self, "Über Schnittpult",
                          f"<h3>Schnittpult {VERSION}</h3><p>Skript und Filmmaterial nebeneinander.</p>"
                          f"<p>Projekt: {self.wurzel or '–'}</p>"
                          f"<p>Einstellungen: {KONFIG}</p>")

    def js_warten(self, ausdruck, rueckruf, frist=4.0):
        """Führt einen (evtl. asynchronen) JS-Ausdruck aus und ruft rueckruf(ok, wert) auf; ohne frist wartet es unbegrenzt.

        Eine hängende Seite ruft gar nicht zurück, deshalb läuft die Frist hier und nicht in der Antwort.
        Gibt eine Funktion zurück, die das Warten beendet.
        """
        marke = "__sp_" + secrets.token_hex(4)
        start = (f"window.{marke}=null; try{{Promise.resolve(({ausdruck})).then(v=>window.{marke}={{ok:true,v:v===undefined?null:v}},"
                 f"e=>window.{marke}={{ok:false,v:String(e)}})}}catch(e){{window.{marke}={{ok:false,v:String(e)}}}}")
        ende = None if frist is None else time.monotonic() + frist
        uhr = QTimer(self)
        gefragt, vorbei = 0.0, False

        def stoppen():
            nonlocal vorbei
            if not vorbei:
                vorbei = True
                uhr.stop()
                uhr.deleteLater()

        def fertig(ok, wert):
            stoppen()
            rueckruf(ok, wert)

        def antwort(r):
            nonlocal gefragt
            gefragt = 0.0
            if vorbei:
                return
            if r == "neu":  # inzwischen wurde eine andere Seite geladen
                self.seite.runJavaScript(start)
            elif r:
                r = json.loads(r)
                fertig(r["ok"], r.get("v"))

        def pruefen():
            nonlocal gefragt
            jetzt = time.monotonic()
            if ende is not None and jetzt > ende:
                return fertig(False, "Zeitüberschreitung")
            if jetzt - gefragt > 1:  # beim Seitenwechsel gehen Antworten verloren
                gefragt = jetzt
                # als JSON-Text: PySide gibt für JavaScript-Objekte nur einen leeren Text zurück
                self.seite.runJavaScript(f"window.{marke} ? JSON.stringify(window.{marke}) : window.{marke} === null ? '' : 'neu'",
                                         0, antwort)
        self.seite.runJavaScript(start)
        uhr.timeout.connect(pruefen)
        uhr.start(50)
        return stoppen

    def erst_speichern(self, was, weiter):
        """Ruft weiter() erst auf, wenn die Oberfläche bestätigt hat, dass alles gespeichert ist, oder wenn der Mensch
        vor dem Bildschirm ausdrücklich darauf verzichtet. was: „schließen“, „wechseln“ oder „neu laden“."""
        if self.sichert:
            return
        if was != "neu laden" and self.kopieren_abwarten(was, lambda: self.erst_speichern(was, weiter)):
            return  # Neuladen braucht keine Frage, das Kopieren läuft im Server weiter
        self.sichert = True
        box, hinweis = None, False
        uhr = QTimer(self)  # dauert es, erst einen Hinweis zeigen, dann nachfragen
        uhr.setSingleShot(True)
        stoppen = lambda: None  # noqa: E731

        def aufraeumen():
            nonlocal box
            stoppen()
            uhr.stop()
            uhr.deleteLater()
            self.statusBar().hide()
            if box:
                b, box = box, None
                b.done(0)
                b.deleteLater()
            self.sichert = False

        def los():
            aufraeumen()
            try:
                weiter()
            except BaseException:
                self.js(WEITERARBEITEN)
                raise

        def bleiben():
            aufraeumen()
            self.updates.neustart = False
            self.js(WEITERARBEITEN)

        def versuchen():
            nonlocal stoppen, hinweis
            stoppen()
            hinweis = False
            self.statusBar().hide()
            if self.seite.abgestuerzt:
                return fragen("Die Oberfläche ist abgestürzt.", False)
            stoppen = self.js_warten(ABSCHLIESSEN, antwort, None)
            uhr.start(HINWEIS_NACH)

        def antwort(ok, wert):
            if ok and wert is True and was != "neu laden" and server.Handler.projekt and server.Handler.projekt.kopiert_gerade():
                aufraeumen()  # gerade erst eingefügt: doch noch fragen statt still abzubrechen
                self.js(WEITERARBEITEN)
                return self.erst_speichern(was, weiter)
            if ok and wert is True:
                return los()
            uhr.stop()
            fragen("Einige Änderungen konnten nicht gespeichert werden.", False)

        def dauert():
            nonlocal hinweis
            if not hinweis:
                hinweis = True
                self.statusBar().showMessage("Es wird noch gespeichert …")
                self.statusBar().show()
                return uhr.start(FRAGE_NACH - HINWEIS_NACH)
            fragen("Es ist noch nicht alles gespeichert. Vielleicht ist der Projektordner gerade langsam oder nicht erreichbar.", True)

        def fragen(grund, laeuft_noch):
            nonlocal box
            if self.updates.neustart:  # für ein Update nie Text riskieren
                bleiben()
                QMessageBox.warning(self, "Nicht gespeichert", "Es konnte nicht alles gespeichert werden. "
                                    "Das Schnittpult bleibt deshalb offen, das Update wartet.")
                return
            if box:
                box.hide()
                box.deleteLater()
            box = b = QMessageBox(QMessageBox.Icon.Warning, "Nicht gespeichert", grund, parent=self)
            live = server.Handler.projekt and server.Handler.projekt.live
            b.setInformativeText("Der letzte Entwurf bleibt auf diesem Rechner erhalten: Datei → Gesicherte Fassungen."
                                 if live and live.e["an"] else "Nicht gespeicherte Änderungen gehen sonst verloren.")
            nochmal = b.addButton("Weiter warten" if laeuft_noch else "Noch einmal versuchen", QMessageBox.ButtonRole.AcceptRole)
            trotzdem = b.addButton(f"Trotzdem {was}", QMessageBox.ButtonRole.DestructiveRole)
            zurueck = b.addButton("Abbrechen", QMessageBox.ButtonRole.RejectRole)
            b.setDefaultButton(nochmal)
            b.setEscapeButton(zurueck)

            def geklickt(knopf):
                nonlocal box
                if box is not b:
                    return
                if knopf is trotzdem:
                    stoppen()
                    uhr.stop()
                    self.seite_verwerfen(los)
                elif knopf is nochmal:
                    box = None
                    b.deleteLater()
                    uhr.start(FRAGE_NACH) if laeuft_noch else versuchen()
                else:
                    bleiben()
            b.buttonClicked.connect(geklickt)
            b.open()  # wartet nicht: Wird das Speichern doch noch fertig, geht es von selbst weiter
        uhr.timeout.connect(dauert)
        versuchen()

    def kopieren_abwarten(self, was, weiter) -> bool:
        """Werden noch Dateien in den Projektordner kopiert, erst fragen. True: Die Frage hat übernommen."""
        P = server.Handler.projekt
        if self.kopierfrage:
            return True
        if not (P and P.kopiert_gerade()):
            return False
        danach = ("das Update installiert" if self.updates.neustart else "das Schnittpult geschlossen") if was == "schließen" \
            else "das andere Projekt geöffnet" if was == "wechseln" else f"{was}"
        box = QMessageBox(QMessageBox.Icon.Information, "Dateien werden kopiert", "", parent=self)
        box.setInformativeText(f"Sobald alles kopiert ist, wird {danach}. Halb kopierte Dateien bleiben nicht zurück.")
        abbrechen = box.addButton("Kopieren abbrechen", QMessageBox.ButtonRole.DestructiveRole)
        zurueck = box.addButton("Weiterarbeiten", QMessageBox.ButtonRole.RejectRole)
        box.setEscapeButton(zurueck)
        box.setDefaultButton(zurueck)
        uhr = QTimer(self)
        self.kopierfrage = box

        def text():
            n, alle, b, gesamt = P.kopierer.fortschritt()
            box.setText(f"Es werden noch Dateien in den Projektordner kopiert: {n} von {alle} fertig, "
                        f"{int(b * 100 / gesamt) if gesamt else 0} %.")

        def ende(danach):
            uhr.stop()
            uhr.deleteLater()
            self.kopierfrage = None
            self.statusBar().hide()
            if box.isVisible():
                box.done(0)
            box.deleteLater()
            danach()

        def pruefen():
            if not P.kopiert_gerade():
                return ende(weiter)
            text()

        def geklickt(knopf):
            if knopf is abbrechen:
                P.kopierer.abbrechen()
                self.statusBar().showMessage("Kopieren wird abgebrochen …")
                self.statusBar().show()
            else:
                self.updates.neustart = False
                ende(lambda: None)
        box.buttonClicked.connect(geklickt)
        uhr.timeout.connect(pruefen)
        text()
        uhr.start(200)
        box.open()
        return True

    def seite_verwerfen(self, weiter):
        """Die alte Seite darf nichts mehr schreiben. Antwortet sie nicht, wird ihr Prozess beendet, sonst bliebe sie stehen."""
        ende = time.monotonic() + 5

        def warten():  # erst laden, wenn der alte Prozess wirklich weg ist
            if self.seite.abgestuerzt or time.monotonic() > ende:
                return weiter()
            QTimer.singleShot(50, warten)

        def antwort(ok, _):
            if ok:
                return weiter()
            pid = self.seite.renderProcessPid()
            if pid > 0:
                try:
                    os.kill(pid, signal.SIGTERM if plattform.WINDOWS else signal.SIGKILL)
                except OSError:
                    pass
            warten()
        if self.seite.abgestuerzt:
            return weiter()
        self.js_warten("window.SP && SP.verlassen()", antwort, 1.5)

    def closeEvent(self, ev):
        if self.schliessen_ok or self.server is None:
            self.schliessen_ok = True
            self.e["geometrie"] = bytes(self.saveGeometry().toBase64()).decode()
            einstellungen_speichern(self.e)
            ev.accept()
            return
        ev.ignore()

        def zu():
            self.schliessen_ok = True
            server.kopieren_beenden(3)
            server.projekt_schliessen(3)
            self.close()
        self.erst_speichern("schließen", zu)

    def beispiel_oeffnen(self):
        """Arbeitet auf einer Kopie in „Dokumente“, damit die Vorlage erhalten bleibt."""
        dokumente = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.DocumentsLocation)
        ziel = Path(dokumente or Path.home()) / "Schnittpult-Beispiel"
        try:
            if not ziel.exists():
                shutil.copytree(beispiel_vorlage(), ziel, ignore=shutil.ignore_patterns(".cache"))
        except OSError as e:
            QMessageBox.warning(self, "Beispielprojekt", f"Das Beispielprojekt ließ sich nicht anlegen:\n{e}")
            return
        self.projekt_oeffnen(ziel, nachfragen=False)

    def willkommen(self):
        box = QMessageBox(self)
        box.setWindowTitle("Willkommen beim Schnittpult")
        box.setIcon(QMessageBox.Icon.Information)
        box.setText("<b>Willkommen!</b><br>Welches Projekt soll geöffnet werden?")
        oeffnen = box.addButton("Projekt öffnen …", QMessageBox.ButtonRole.AcceptRole)
        neu = box.addButton("Neues Projekt …", QMessageBox.ButtonRole.ActionRole)
        beispiel = box.addButton("Beispielprojekt", QMessageBox.ButtonRole.ActionRole) if beispiel_vorlage() else None
        box.addButton("Beenden", QMessageBox.ButtonRole.RejectRole)
        box.exec()
        if box.clickedButton() is oeffnen:
            self.projekt_oeffnen_dialog()
        elif box.clickedButton() is neu:
            self.neues_projekt()
        elif beispiel and box.clickedButton() is beispiel:
            self.beispiel_oeffnen()
        if not self.wurzel:
            QTimer.singleShot(0, QApplication.quit)


def main():
    os.environ.setdefault("QTWEBENGINE_CHROMIUM_FLAGS", "--disable-logging")
    QApplication.setApplicationName("Schnittpult")
    QApplication.setOrganizationName("Schnittpult")
    QApplication.setApplicationVersion(VERSION)
    app = QApplication(sys.argv)
    app.setDesktopFileName("schnittpult")
    icon = HIER / ("schnittpult.ico" if plattform.WINDOWS else "schnittpult.svg")
    if icon.exists() and not plattform.MAC:  # auf dem Mac zeigt das Dock das Symbol aus dem App-Paket
        app.setWindowIcon(QIcon(str(icon)))
    if "--nach-update" not in sys.argv and aktualisierung.setup_laeuft():
        QMessageBox.information(None, "Schnittpult", "Das Schnittpult wird gerade aktualisiert.\n"
                                "Bitte in einer Minute noch einmal starten.")
        return
    f = Hauptfenster()
    f.show()
    argumente = [a for a in sys.argv[1:] if not a.startswith("-")]
    selbsttest = os.environ.get("SCHNITTPULT_SELBSTTEST")
    if argumente:
        f.projekt_oeffnen(argumente[0])
    else:
        letzte = next((p for p in f.e.get("zuletzt", []) if Path(p).is_dir()), None)
        if letzte:
            f.projekt_oeffnen(letzte, nachfragen=False)
        else:
            QTimer.singleShot(200, f.willkommen)
    if selbsttest:
        import selbsttest as st
        st.starten(f, Path(selbsttest))
    code = app.exec()
    if f.schliessen_ok:
        f.updates.nach_dem_schliessen()
    sys.exit(code or (selbsttest and not getattr(f, "selbsttest_ok", False)) or 0)


if __name__ == "__main__":
    main()
