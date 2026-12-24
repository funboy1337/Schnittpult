# Schnittpult – Skript und Material nebeneinander

Ein kleines Werkzeug für Filmprojekte. Links steht das Skript, rechts das Material zu der Szene, in der gerade der Cursor steht – so ähnlich wie ein Markdown-Editor mit Vorschau.

Alles liegt als normale Dateien in einem Ordner. Den Ordner kann man über Git, Nextcloud, Syncthing oder einen USB-Stick teilen. Videos, die schon im Projekt oder in einem eingetragenen Materialordner liegen, werden nur über ihren Pfad verknüpft. Dateien von woanders kopiert das Schnittpult beim Einfügen in den Projektordner, damit alle sie bekommen (siehe „Dateien einfügen“).

---

## 1. Installieren und Starten

Das Schnittpult ist ein **eigenes Programm mit eigenem Fenster**, wie andere Programme auch. Es braucht keinen Browser und kein Terminal.

Es läuft unter **Linux** (CachyOS/Arch), **Windows 10/11** und **macOS 14.4 (Sonoma) oder neuer**. Projektordner lassen sich zwischen allen dreien austauschen, auch mit Umlauten in Dateinamen.

### Linux: einmalig einrichten

1. **Fehlende Bausteine installieren.** Dafür einmal ein Terminal öffnen (Konsole), diese Zeile einfügen und Enter drücken. Danach nach dem Passwort fragen lassen:

   ```bash
   sudo pacman -S --needed python pyside6 qt6-webengine ffmpeg
   ```

   Fehlt davon etwas, zeigt das Schnittpult beim Start ein Fenster mit genau dieser Zeile.
2. **Installieren:** Im Dateimanager (Dolphin) den heruntergeladenen Ordner `Schnittpult` öffnen, auf `installieren.sh` rechtsklicken und **„Ausführen“** wählen. Falls Dolphin fragt, „Ausführen“ bestätigen. Nach ein paar Sekunden erscheint die Meldung „Schnittpult ist installiert“.

Danach steht **Schnittpult** im Anwendungsmenü unter *Multimedia* bzw. bei der Suche nach „Schnittpult“, mit eigenem Symbol (Filmklappe). Man kann es wie jedes Programm an die Taskleiste anheften.

- Installiert wird nur für den eigenen Benutzer, nach `~/.local/share/schnittpult/`. Es braucht dafür keine Administratorrechte.
- **Entfernen:** `~/.local/share/schnittpult/programm/deinstallieren.sh` ausführen, genauso per Rechtsklick → Ausführen. Die Projektordner bleiben dabei unangetastet.
- **Weitergeben:** `bash werkzeuge/build.sh` erzeugt `dist/Schnittpult-1.5.0-linux.tar.gz`. Die Datei entpacken und darin `installieren.sh` ausführen. Ein AppImage gibt es bisher nicht, siehe Abschnitt 7.

### Windows: installieren

Python, ffmpeg oder ein Terminal braucht man hier nicht, alles Nötige ist im Installer enthalten.

1. Auf der [Release-Seite](https://github.com/funboy1337/Schnittpult/releases/latest) die Datei `Schnittpult-…-windows-setup.exe` herunterladen und doppelklicken.
2. Windows zeigt wahrscheinlich **„Der Computer wurde durch Windows geschützt“** (SmartScreen). Das liegt daran, dass das Programm nicht kostenpflichtig signiert ist. Nur wenn die Datei wirklich von dieser Release-Seite stammt: **„Weitere Informationen“ → „Trotzdem ausführen“**. Auch der Browser kann beim Herunterladen nachfragen; dort „Beibehalten“ wählen.
3. Dem Installer folgen. Er braucht keine Administratorrechte.

Danach steht **Schnittpult** im Startmenü.

- **Aktualisieren:** geht von selbst, siehe „Updates“.
- **Entfernen:** *Einstellungen → Apps → Installierte Apps* (Windows 10: *Apps & Features*) → Schnittpult → **Deinstallieren**. Projekte und Videos bleiben unangetastet. Übrig bleiben auch die Einstellungen in `%APPDATA%\Schnittpult` und `%LOCALAPPDATA%\Schnittpult`; diese Ordner kann man löschen.
- **Videos brauchen beim ersten Abspielen evtl. einen Moment:** Kann das Programmfenster MP4-Videos nicht direkt abspielen, erzeugt das Schnittpult eine kleine Vorschaufassung im Ordner `.cache` des Projekts und zeigt den Fortschritt an. Das Original wird nie verändert, und der Export verweist immer auf das Original.
- Die Lizenzen der mitgelieferten Programme (ffmpeg, Qt, Python) stehen in `LIZENZEN.txt` im Programmordner `%LOCALAPPDATA%\Programs\Schnittpult`.

### Mac: installieren

1. Auf der [Release-Seite](https://github.com/funboy1337/Schnittpult/releases/latest) das passende Disk-Image herunterladen:
   - `Schnittpult-…-mac-arm64.dmg` für Macs mit Apple-Chip (M1, M2, M3 …),
   - `Schnittpult-…-mac-intel.dmg` für ältere Macs mit Intel-Prozessor.

   Welcher Chip drinsteckt, steht unter Menü  → *Über diesen Mac*.
2. Das Disk-Image doppelklicken und **Schnittpult** auf den Ordner **Programme** ziehen. Danach das Disk-Image auswerfen.
   Bitte nicht direkt aus dem Disk-Image starten: Dort kann sich das Schnittpult nicht selbst aktualisieren.
3. **Erstes Öffnen:** Das Schnittpult ist nicht bei Apple beglaubigt (dafür bräuchte es ein kostenpflichtiges Entwicklerkonto). macOS meldet deshalb beim ersten Doppelklick, es könne nicht überprüfen, ob die App frei von Schadsoftware ist. Nur wenn die Datei wirklich von dieser Release-Seite stammt:
   1. Die Meldung mit **„Fertig“** schließen (nicht „In den Papierkorb legen“).
   2. Menü  → **Systemeinstellungen** → **Datenschutz & Sicherheit**, ganz nach unten zum Abschnitt **Sicherheit** blättern.
   3. Dort steht ein Hinweis zu „Schnittpult“: **„Dennoch öffnen“** klicken, dann das Anmeldepasswort eingeben. Der Knopf ist etwa eine Stunde nach dem Öffnungsversuch zu sehen.
   4. Noch einmal **„Öffnen“** bestätigen.

   Danach startet das Schnittpult ganz normal per Doppelklick, aus dem Launchpad oder aus dem Dock. Unter macOS 14 geht es auch kürzer: im Ordner Programme bei gedrückter **ctrl**-Taste auf Schnittpult klicken, **„Öffnen“** wählen und noch einmal **„Öffnen“** bestätigen. Gatekeeper oder andere Schutzfunktionen bitte nie abschalten, das ist nicht nötig.
4. Beim ersten Zugriff auf *Dokumente*, *Schreibtisch*, *Downloads*, einen USB-Stick oder ein Netzlaufwerk fragt macOS, ob das Schnittpult darauf zugreifen darf. Für Ordner mit Projekten oder Material **„Erlauben“** wählen. Nach einem Update kann macOS das einmal neu fragen.

- **Aktualisieren:** geht von selbst, siehe „Updates“. Dazu muss das Schnittpult im Ordner *Programme* liegen (oder einem anderen Ordner, in den man schreiben darf).
- **Entfernen:** Schnittpult aus dem Ordner *Programme* in den Papierkorb legen. Projekte und Videos bleiben unangetastet. Einstellungen und Zwischenspeicher liegen in `~/Library/Application Support/Schnittpult` und können ebenfalls gelöscht werden.
- **Cloud-Ordner** (iCloud Drive, Dropbox, OneDrive unter `~/Library/CloudStorage`): Dateien, die nur online liegen, lädt das Schnittpult beim Scannen nicht herunter. Sie erscheinen mit „☁ nur online“ und werden erst beim Abspielen geladen.
- Die Lizenzen der mitgelieferten Programme (ffmpeg, Qt, Python) stehen in `LIZENZEN.txt` im App-Paket (Rechtsklick auf Schnittpult → *Paketinhalt zeigen* → *Contents/Resources*).
- Auf dem Mac heißen die Tastenkürzel **⌘** statt **Strg**, also z. B. ⌘S zum Speichern und ⌘Q zum Beenden. *Einstellungen* und *Über Schnittpult* stehen im Menü **Schnittpult** ganz links oben.

### Starten

- Über das Anwendungsmenü bzw. Startmenü → **Schnittpult**.
- Beim ersten Start fragt ein Willkommensfenster: *Projekt öffnen …*, *Neues Projekt …* oder *Beispielprojekt*. Das Beispielprojekt wird dafür nach `Dokumente/Schnittpult-Beispiel` kopiert, dort kann man gefahrlos ausprobieren.
- Danach öffnet das Schnittpult immer das zuletzt benutzte Projekt.
- Andere Projekte öffnet man über **Datei → Projekt öffnen…** (Strg+O) oder **Datei → Zuletzt geöffnet**.

Ein Projekt ist einfach ein Ordner mit `projekt.json`, `skript/` und `szenen/`. „Neues Projekt…“ legt diesen Ordner an.

### Updates

Das installierte Schnittpult sucht beim Start und danach alle vier Stunden im Hintergrund nach einer neuen Version und lädt sie. Oben rechts erscheint dann **„Version … ist bereit – Jetzt neu starten“**.

- Ein Klick darauf speichert alles, installiert und öffnet das Schnittpult wieder. Ohne Klick wird beim nächsten Beenden installiert. Mitten in der Arbeit startet nichts neu.
- **Windows:** Während der Installation ist kurz ein Fenster mit Fortschrittsbalken zu sehen. Das Schnittpult bitte erst wieder starten, wenn es verschwunden ist.
- **Mac:** Der Hinweis erscheint in einer schmalen Leiste oben im Fenster. Das Update prüft das neue Paket (Prüfsumme, Version, Signatur), bevor es das alte ersetzt. Läuft das Schnittpult aus dem Disk-Image oder fehlen Schreibrechte, sagt *Hilfe → Nach Updates suchen …*, was zu tun ist.
- Projekte, Videos und Einstellungen fasst ein Update nicht an. Klappt es nicht, bleibt die alte Version in Betrieb. Nur wenn der Rechner genau während der Installation ausgeht, muss man den Installer eventuell noch einmal von Hand ausführen.
- Unter **Hilfe** stehen die aktuelle Version, *Nach Updates suchen …* und der Schalter *Updates automatisch installieren*.
- Ohne Internet läuft alles normal weiter. Abgefragt wird nur GitHub, ohne Anmeldung.

### Menüs und Tastenkürzel

| Menü | Wichtigste Einträge |
|---|---|
| **Datei** | Neues Projekt, Projekt öffnen… (Strg+O), Zuletzt geöffnet, Neues Kapitel (Strg+Umschalt+K), Speichern (Strg+S), Projektordner im Dateimanager zeigen, Materialordner hinzufügen…, Gesicherte Fassungen, Live-Abgleich (an/aus), Anzeigename…, Beenden (Strg+Q) |
| **Bearbeiten** | Rückgängig/Wiederholen, Ausschneiden/Kopieren/Einfügen, Neue Szene an der Cursorposition (Strg+Umschalt+N), Quellraster & Projekt (Strg+,) |
| **Ansicht** | Skript (Strg+1), Übersicht (Strg+2), Material scannen (Strg+3), Quellraster & Projekt (Strg+4), Papierkorb (Strg+5), Bearbeiten ↔ Lesen (Strg+E), Zoom (Strg+Plus/Minus/0), Vollbild (F11) |
| **Export** | Export ins Schnittprogramm… (Strg+Umschalt+E), Rechteliste (CSV), Quellraster komplett (CSV), Skript als PDF… (Strg+P), Skript als Markdown… |

Bei jedem Export fragt ein normales Speichern-Fenster nach dem Ziel. Beim Schließen wird ungespeicherter Text automatisch gesichert.

### Notlösung: im Browser (Linux)

Falls die Desktop-Bausteine fehlen, läuft dasselbe Schnittpult auch im Browser: im Terminal `./start.sh` im Ordner `Schnittpult` ausführen und **http://localhost:8765** öffnen. Beenden mit Strg+C. Weitere Optionen: `./start.sh /pfad/zum/projekt`, `--port 8766`, `--kein-browser`.

Die Testclips im Beispielprojekt sind schon da. Neu erzeugen lassen sie sich mit `bash werkzeuge/testclips.sh` (braucht ffmpeg).

---

## 2. Bedienung in Kürze

- **Kapitel** stehen links in der Seitenleiste. Mit „+ Kapitel“ legt man ein neues an. Umbenennen, verschieben und löschen: Rechtsklick darauf.
- **Rechtsklick** zeigt überall, was man mit einem Kapitel, einer Szene, einem Clip, einer Notiz oder dem Text machen kann, siehe unten.
- **✎ Bearbeiten / 👁 Lesen** schaltet zwischen Editor und lesbarer Ansicht um. Gespeichert wird automatisch (wie oft, steht unter „Zusammen arbeiten“ in Abschnitt 4), sofort mit **Strg+S**, beim Kapitelwechsel, beim Wechsel in ein anderes Programm und beim Beenden. Oben rechts steht „✓ gespeichert“ oder „● ungespeichert“.
- **Rechte Seite:** Sie zeigt immer die Szene, in der der Cursor steht. Beim Scrollen wechselt sie zu der Szene, die gerade im oberen Drittel zu sehen ist.
  - **Status:** ein Klick auf geplant → gedreht → Rohschnitt → Feinschnitt → fertig. Die Farbe erscheint auch im Skript.
  - **Notizen:** „+ Notiz“ legt eine neue an, der Haken links erledigt sie. Siehe unten.
  - **Bearbeitetes Material** (blau, mit Version v1, v2 …) und **Rohmaterial** (gelb) stehen getrennt. Ein Klick auf die Umschaltung im Clip ordnet ihn neu ein.
  - **Ein Klick aufs Vorschaubild** öffnet den Player. Spulen funktioniert normal.
  - **In/Out:** „⇤ jetzt“ bzw. „jetzt ⇥“ übernimmt die aktuelle Abspielposition. „▶ In–Out“ spielt genau diesen Ausschnitt ab.
  - **Kommentare** werden mit der aktuellen Abspielposition gespeichert. Ein Klick auf den Timecode springt zu dieser Stelle.
  - **✕ am Clip** entfernt nur die Verknüpfung, samt Kommentaren und In/Out. Die Videodatei bleibt erhalten, und über „Rückgängig“ oder den Papierkorb kommt alles zurück.
  - **Quellraster:** „+ Zeile“ legt eine Tabellenzeile an, z. B. für eine Musik, ein Archivbild oder einen Effekt. In der ersten Spalte wählt man den Clip, zu dem die Zeile gehört.
- **Übersicht:** Laufzeit, Fortschritt pro Kapitel, Szenen ohne Material, fehlende Dateien und doppelte Szenen-IDs. Ein Klick auf eine Zeile springt zur Szene.
- **Material scannen:** Zeigt alle Video-, Audio- und Bilddateien, die noch keiner Szene zugeordnet sind. Dort wählt man Szene, Roh/Bearbeitet und Version und klickt „Zuordnen“. Dasselbe geht direkt an der Szene über „+ Clip zuordnen“.
- **Dateien einfügen:** Dateien aus dem Dateimanager ins Fenster ziehen, oder an der Szene „+ Clip zuordnen“ → *Vom Computer wählen …*. Mehrere auf einmal gehen auch. Danach Szene und Einordnung wählen (Rohmaterial, Bearbeitet, Fremdmaterial), siehe unten.
- **Export-Menü:**
  - *Rechteliste (CSV):* nur die Quellraster-Zeilen mit Fremdmaterial bzw. Quelle. Gedacht für Rechteklärung und Abspann.
  - *Quellraster komplett (CSV)*.
  - *Skript als PDF:* direkt als PDF-Datei. Im Browser-Modus heißt der Eintrag „Druckansicht“; dort mit Strg+P als PDF speichern.
  - *Skript als eine Markdown-Datei*.
  - *Export ins Schnittprogramm:* siehe Abschnitt 6.

  Die CSV-Dateien nutzen Semikolons und UTF-8 und lassen sich so direkt in LibreOffice Calc oder Excel öffnen.

### Rechtsklick

Dieselben Menüs öffnen sich auch über den Knopf „⋯“, die Menütaste oder Umschalt+F10. Pfeiltasten, Enter und Esc bedienen sie.

| Rechtsklick auf | Befehle |
|---|---|
| **Kapitel** | Umbenennen, nach oben/unten, neues Kapitel, löschen |
| **Szene** | Umbenennen, Status, nach oben/unten, in ein anderes Kapitel, löschen |
| **Clip** | Abspielen, in anderem Programm öffnen, im Ordner zeigen, in andere Szene, roh/bearbeitet, aus der Szene entfernen, Datei in den Papierkorb legen |
| **Markierten Text** | Fett, kursiv, unterstreichen, gelb markieren, Notiz dazu, neue Szene daraus, ausschneiden, kopieren, einfügen |
| **Text ohne Auswahl** | Neue Szene hier, diese Szene löschen, einfügen |
| **Notiz** | Bearbeiten, erledigt, löschen |

Kapitel umbenennen ändert nur die Überschrift, der Dateiname bleibt. Die Reihenfolge nach „nach oben/unten“ steht in `projekt.json` und gilt für alle im Team.

### Notizen

Jede Szene kann beliebig viele Notizen haben. An jeder steht, von wem und von wann sie ist. Erledigte klappen weg und lassen sich wieder anzeigen. Links in der Szenenliste steht, wie viele noch offen sind.

- **Notiz zu einer Textstelle:** Text markieren, Rechtsklick, „Notiz dazu …“. Die Stelle bekommt eine gepunktete Linie, ein Klick in die Notiz holt sie ins Bild, ein Klick auf das Zitat springt dorthin. Im Skript selbst steht davon nichts.
- Wird die Stelle umgeschrieben oder kommt sie mehrfach vor, zeigt die Notiz „Textstelle geändert“. Sie selbst bleibt erhalten.
- Die eine Notiz, die eine Szene in älteren Versionen hatte, steht als erster Eintrag da. Sie hat keinen Namen und keinen Haken; ist sie erledigt, löscht man sie.
- Offene Notizen stehen auch in den Markern beim Export ins Schnittprogramm.

### Löschen und Papierkorb

Kapitel, Szenen, Clips, Notizen, Kommentare und Quellraster-Zeilen kommen beim Löschen in den **Papierkorb**. Unten erscheint eine Meldung mit „Rückgängig“; Strg+Z direkt danach geht auch. Gefragt wird vorher nur bei Kapiteln und Videodateien, oder wenn gerade jemand anderes daran arbeitet.

- **Der Papierkorb** steht links unten. Er liegt als Ordner `papierkorb` im Projekt, also sehen ihn alle im Team, und jeder kann etwas wiederherstellen.
- Eine Szene kommt an ihre alte Stelle zurück. Gibt es die nicht mehr, kommt sie ans Ende des Kapitels. Gibt es auch das Kapitel nicht mehr, wählt man eines aus.
- **Nach 30 Tagen** wird ein Eintrag automatisch gelöscht. **Videodateien nie:** Bei ihnen steht dann „kann weg“, und ihr entscheidet.
- **Eine Videodatei löschen:** Rechtsklick auf den Clip, „Datei in den Papierkorb legen …“. Vorher steht da, welche Szenen sie benutzen.
- **Szenen ohne Text:** Wer eine Szene von Hand aus dem Text herauslöscht, findet ihr Material und ihre Notizen ebenfalls im Papierkorb-Fenster und kann beides zurückholen.

---

## 3. Skript-Syntax

Ein Kapitel ist eine normale Markdown-Datei in `projekt/skript/`. Sortiert wird nach Dateiname, deshalb beginnen die Namen mit `01-`, `02-` usw. Wer Kapitel im Schnittpult verschiebt, legt die Reihenfolge selbst fest. Die erste Zeile mit `# ` ist der Kapiteltitel.

Eine **Szene** steht zwischen zwei Zeilen mit `:::`:

```markdown
::: szene S03 "Was die Hefe macht"
BILD: Einfache Grafik: Hefezellen, daneben steigen kleine Gasblasen auf.
OFF: Hefe ernährt sich von der Stärke im Mehl. Dabei entsteht Gas, das den Teig lockert.
TON: Leises Blubbern.
:::
```

- `S03` ist die **Szenen-ID**. Sie muss im ganzen Projekt eindeutig sein und darf Buchstaben, Ziffern, `-` und `_` enthalten. Über die ID hängt das Material an der Szene. **Wer die ID umbenennt, verliert die Verknüpfung**; die Übersicht meldet das dann als „Szenen-Daten ohne Szene“. Um die Verknüpfung zu retten, die Datei `szenen/ALTE-ID.json` passend umbenennen.
- Der Titel in Anführungszeichen ist optional.
- **Laufzeit:** Wenn in der Szene Zeilen mit `OFF:`, `O-TON:`, `SPRECHER:` oder `INTERVIEW:` vorkommen, zählen nur deren Wörter, sonst alle. Daraus wird bei 130 Wörtern pro Minute die Dauer geschätzt; das Tempo lässt sich einstellen. Mit einer festen Angabe gilt diese stattdessen:
  `::: szene S03 "Was die Hefe macht" dauer=0:40` (auch `dauer=40s` oder `dauer=1.5min`).
- `BILD:`, `TON:` usw. sind nur eine Konvention. Man kann schreiben, was man will.
- **Formatierung:** `**fett**` (Strg+B), `*kursiv*` (Strg+I), `++unterstrichen++` (Strg+U), `==gelb markiert==` (Strg+Umschalt+H). Derselbe Befehl nimmt sie wieder weg. Im Editor sieht man das Ergebnis sofort, die Zeichen selbst sind blass. Lesansicht und PDF zeigen sie nicht. Auf die geschätzte Laufzeit hat das keinen Einfluss.
- Sonst gilt normales Markdown: `> Zitat`, Listen mit `-`, `---` als Trennlinie.
- Der Knopf **+ Szene** fügt eine neue Szene mit der nächsten freien Nummer ein.

---

## 4. Ordnerkonvention

```
Schnittpult/
├── start.sh                ← Starten
├── schnittpult/            ← das Programm (nicht anfassen)
├── beispielprojekt/        ← zum Ausprobieren, mit künstlichen Testclips
├── werkzeuge/, tests/      ← Bauen und Prüfen des Programms
└── projekt/                ← dein Film (selbst anlegen, darf auch woanders liegen)
    ├── projekt.json        ← Titel, Status-Farben, Quellraster-Spalten
    ├── skript/             ← Kapitel als Markdown
    │   ├── 01-zutaten.md
    │   └── …
    ├── szenen/             ← pro Szene eine JSON-Datei (Status, Notizen, Clips, Quellraster)
    │   ├── S01.json
    │   └── …
    ├── material/
    │   ├── roh/            ← Kameradateien, gern nach Drehtag: roh/tag1/…
    │   ├── bearbeitet/     ← Exporte aus dem Schnittprogramm: S01_zutaten_v2.mp4
    │   └── fremd/          ← Musik, Archivbilder, fremde Clips
    ├── papierkorb/         ← Gelöschtes, 30 Tage lang (entsteht von selbst)
    ├── anwesenheit/        ← wer gerade wo arbeitet (entsteht von selbst)
    ├── erledigte-kopien/   ← zusammengeführte Konfliktkopien (kann gelöscht werden)
    └── .cache/             ← Vorschaubilder und Vorschauvideos (kann gelöscht werden)
```

**Tipps zu Dateinamen.** „Material scannen“ wertet die Namen aus und macht passende Vorschläge:

- Dateien in einem Ordner namens `bearbeitet` werden als *bearbeitet* vorgeschlagen.
- `…_v2.mp4` wird als Version 2 erkannt.
- `S03_irgendwas.mp4` schlägt Szene S03 vor.

**Großes Rohmaterial liegt woanders?** Unter *Quellraster & Projekt → Materialordner* kann man weitere Ordner eintragen, z. B. `../../Rohmaterial` oder `/pfad/zur/Festplatte/Rohmaterial`. Pfade werden relativ zum Projektordner gespeichert. Wenn alle die Festplatte am gleichen relativen Ort haben, funktioniert es bei allen. Unter Windows gilt das nur auf demselben Laufwerk: Liegt das Material auf einem anderen (z. B. `E:`), wird der volle Pfad gespeichert, und auf anderen Rechnern wird es nicht gefunden. Fehlt eine Datei, zeigt der Clip „⚠ Datei nicht gefunden“.

### Dateien einfügen

Liegt eine eingefügte Datei außerhalb des Projektordners, wird sie dorthin **kopiert**: nach `material/roh`, `material/bearbeitet` oder `material/fremd`, je nach Einordnung. Das Original bleibt, wo es ist. Das Cloud-Programm verteilt die Kopie dann an alle anderen.

- **Im Hintergrund:** Unten links zeigt ein Balken den Fortschritt, dort lässt es sich auch abbrechen. Man kann währenddessen weiterarbeiten, die Szene wechseln oder neu laden. Die Datei landet trotzdem in der Szene, die beim Einfügen gewählt war.
- **Nur verknüpft** wird, was schon im Projektordner oder in einem eingetragenen Materialordner liegt, z. B. auf einer externen Festplatte.
- **Gleicher Inhalt** liegt schon im Projekt (auch unter anderem Namen): Es wird nur verknüpft, nichts doppelt abgelegt.
- **Gleicher Name, anderer Inhalt:** Die neue Datei heißt dann z. B. `clip (2).mp4`. Überschrieben wird nie etwas.
- **Platz:** Vorher wird geprüft, ob im Projektordner genug frei ist.
- **Sicher:** Bis eine Datei vollständig ist, heißt sie `.name….part` und wird von Scan und Live-Abgleich übergangen. Nach einem Abbruch oder Absturz wird nie eine halbe Datei zum Clip. Liegengebliebene Reste räumt das Schnittpult später selbst weg.
- **Schließen, Projektwechsel oder Update während des Kopierens:** Das Schnittpult fragt. Man kann warten (dann geht es danach von selbst weiter), das Kopieren abbrechen oder weiterarbeiten.
- **Bei den anderen** erscheint der Clip, sobald die Szene ankommt. Ist die Datei selbst noch unterwegs, steht dort „Datei nicht gefunden – noch nicht synchronisiert, verschoben oder umbenannt?“. Ob eine Datei noch synchronisiert wird, lässt sich nicht zuverlässig erkennen; meist hilft etwas Geduld.

**Git:** Das Repo enthält nur das Programm und das Beispielprojekt. `projekt/` und Videodateien stehen in `.gitignore` und werden nicht hochgeladen. Den Film selbst teilt man separat, z. B. per Cloud-Ordner, Festplatte oder in einem eigenen privaten Repo.

### Zusammen arbeiten: Live-Abgleich

Mehrere Leute können dasselbe Projekt gleichzeitig geöffnet haben, unter Windows und Linux gemischt. Der Projektordner liegt dazu in einem geteilten Ordner, z. B. Nextcloud, Syncthing, Dropbox oder OneDrive. Das Schnittpult braucht keinen eigenen Server: Es beobachtet nur die Projektdateien. Wie schnell eine Änderung ankommt, bestimmt deshalb vor allem das Cloud-Programm. Ist die Datei da, erscheint sie meist in weniger als einer Sekunde.

- **Anzeige oben rechts:** „● Live“ heißt, alles läuft. Ein Klick darauf öffnet den Schalter und den Anzeigenamen. Beides steht auch im Menü **Datei**.
- **Wer arbeitet wo:** In der Kapitelliste und an der Szene steht z. B. „Kim schreibt hier“. Den Namen fragt das Schnittpult einmal ab. Er ist freiwillig und frei wählbar; ohne Namen steht dort „Jemand“.
- **Änderungen werden zusammengeführt:** Text zeilenweise, Szenendaten Feld für Feld. Der eigene Cursor, laufende Videos und begonnene Eingaben bleiben. Rückgängig nimmt nur die eigenen Änderungen zurück.
- **Überschneidung:** Haben zwei dieselbe Zeile oder dasselbe Feld geändert, erscheint eine Leiste. „Beide Fassungen ansehen“ oder Strg+S zeigt sie nebeneinander: deine nehmen, andere nehmen oder beide behalten. Bis dahin wird die Datei nicht gespeichert. Ein Absatz ist im Skript meist *eine* Zeile. Schreiben zwei im selben Absatz, kommt also eine Nachfrage.
- **Gesicherte Fassungen:** Vor jeder Überschneidung legt das Schnittpult die eigene Fassung auf dem eigenen Rechner ab, zu finden unter **Datei → Gesicherte Fassungen**. Dort liegt nach einem Absturz auch der letzte nicht gespeicherte Text, höchstens einige Sekunden alt.
- **Konfliktkopien:** Legt das Cloud-Programm eine Kopie wie `01-zutaten (conflicted copy …).md` an, wird daraus kein Kapitel. Das Schnittpult bietet an, sie zusammenzuführen, und verschiebt sie danach nach `erledigte-kopien/`. Gelöscht wird nichts.
- **Wie oft gespeichert wird:** Die erste Änderung nach einer Pause geht nach etwa 3 Sekunden in den Ordner. Wer weiterschreibt, speichert ungefähr alle 20 Sekunden, wenn jemand dasselbe Kapitel oder dieselbe Szene offen hat, sonst etwa jede Minute. So sammeln sich in der Cloud nicht unnötig viele Versionen.
- **Ausschalten:** Ohne Live-Abgleich verhält sich das Schnittpult wie Version 1.2: Es speichert 1,5 Sekunden nach dem letzten Tastendruck und fragt nur beim Speichern, welche Fassung gelten soll.

**Alle sollten 1.6 installieren, bevor ihr den Papierkorb und die neuen Notizen benutzt.** Ältere Versionen zeigen die neuen Notizen nicht an und listen gelöschte Videos wieder als neues Material auf. Verloren geht dadurch nichts. Das Update kommt wie gewohnt von selbst.

Wer noch Version 1.2 hat, kann im selben Projekt weiterarbeiten, sieht fremde Änderungen aber erst beim Neuladen. Konfliktkopien erscheinen dort wie bisher als eigene Kapitel.

Im Projekt liegt pro Gerät eine kleine Datei in `anwesenheit/`. Sie enthält den Anzeigenamen, eine zufällige Nummer und das geöffnete Kapitel, aber keinen Rechner- oder Benutzernamen. Beim Beenden wird sie entfernt.

---

## 5. Quellraster anpassen

Am einfachsten im Reiter **Quellraster & Projekt**:

- Spalten anlegen, umbenennen, sortieren (↑↓), löschen.
- **Typ**:
  - *Text*: freies Feld.
  - *Auswahl*: feste Liste, z. B. Lizenzstatus; Optionen mit Komma trennen.
  - *Vorschlag*: freies Feld mit Vorschlagsliste, z. B. Stilmittel.
- **In Rechteliste**: Die Spalte kommt in den CSV-Export „Rechteliste“.
- **Bedingung**: Eine Zeile landet nur dann in der Rechteliste, wenn mindestens eines dieser Felder ausgefüllt ist (vorgegeben: Fremdmaterial oder Quelle).
- Die **ID** einer Spalte verbindet sie mit den gespeicherten Werten. Sie sollte deshalb nicht mehr geändert werden, sobald etwas eingetragen ist. Eine gelöschte Spalte verschwindet nur aus der Anzeige; die Werte bleiben in den Dateien.

Wer lieber direkt in `projekt/projekt.json` editiert: Jede Spalte sieht so aus:

```json
{"id": "lizenz", "name": "Rechte / Lizenz", "typ": "auswahl",
 "optionen": ["ungeklärt", "angefragt", "geklärt", "gemeinfrei", "CC-Lizenz", "eigenes Material"],
 "ampel": {"rot": ["ungeklärt"], "gruen": ["geklärt", "gemeinfrei", "CC-Lizenz", "eigenes Material"]}}
```

`ampel` färbt die Auswahl rot bzw. grün und lässt sich nur in der Datei einstellen. Auch die Status-Stufen und ihre Farben (`status`) stehen dort. Nach Änderungen an der Datei die Seite neu laden.

---

## 6. Export ins Schnittprogramm

**Export → Export ins Schnittprogramm…** (Strg+Umschalt+E) baut aus dem Skript eine Rohfassung der Timeline, die man im Schnittprogramm weiterbearbeitet. Ein Knopf dafür steht auch in der Übersicht.

**So entsteht die Timeline:**

- Die Szenen stehen in der Reihenfolge des Skripts, also Kapitel für Kapitel.
- Pro Szene kommt **ein** Clip hinein: die neueste bearbeitete Version (v2 vor v1). Gibt es keine, wird das Rohmaterial genommen.
- Sind In/Out gesetzt, wird nur dieser Ausschnitt verwendet, sonst der ganze Clip.
- **Szenen ohne Material** werden zur Lücke mit der geplanten Länge und einem roten Marker „FEHLT: S07 …“. So sieht man im Schnitt sofort, was noch gedreht werden muss.
- Jede Szene bekommt einen Marker mit ID und Titel. Die offenen Notizen der Szene und die Notizen aus dem Quellraster (z. B. „Musik GEMA-frei?“) stehen im Markerkommentar. Kapitelanfänge sind als Kapitelmarker gesetzt.
- Hat eine Kamera einen Timecode in die Datei geschrieben, wird er übernommen.

**Optionen im Dialog:**

- *Umfang:* ganzer Film oder ein Kapitel.
- *Material:* nur Bearbeitetes, Bearbeitetes mit Rohmaterial als Ersatz (Standard) oder nur Rohmaterial.
- *Bildrate:* 24, 25 (Standard), 30, 50 oder 60 fps.
- *Format*, siehe Tabelle.

Unten im Dialog zeigt eine Vorschau, welcher Clip pro Szene genommen wird.

| Format | Datei | Wofür | Öffnen |
|---|---|---|---|
| **Kdenlive-Projekt** | `.kdenlive` | Kdenlive (Linux, ab Version 23.04) | Datei direkt in Kdenlive öffnen (Datei → Öffnen oder Doppelklick). Enthält eine Video- und eine Tonspur, Marker und Kapitel-Hilfslinien. |
| **FCPXML 1.9** | `.fcpxml` | DaVinci Resolve, Final Cut Pro | Resolve: *Datei → Importieren → Timeline…*, die Medien werden über die Pfade gefunden. |
| **EDL (CMX3600)** | `.edl` | fast jedes Schnittprogramm | Klassische Schnittliste. Sie kennt nur Dateinamen („Reels“); beim Import den Ordner mit dem Material angeben. Szeneninfos stehen als Kommentare darin. |

Hinweise:

- **Die Dateien enthalten absolute Pfade zu den Videos auf diesem Rechner.** Auf einem anderen Rechner den Export dort neu machen, oder im Schnittprogramm „Medien neu verknüpfen“.
- Eine EDL hat nur ein Bild- und ein Tonformat. Ton- oder Bilddateien ohne Bild bzw. Ton landen trotzdem als Ereignis darin.
- **Getestet:**
  - *Kdenlive-Projekt:* in **Kdenlive 26.08** wirklich geöffnet. Clips, rote „FEHLT“-Platzhalter, Szenenmarker und Kapitel-Hilfslinien erscheinen richtig. Kdenlive hat es auch gerendert: Länge auf den Frame genau, In-Punkte stimmen.
  - *EDL und FCPXML:* nur formal geprüft (Aufbau, Zeiten, Pfade). Kdenlive kann diese Formate nicht direkt öffnen, und in DaVinci Resolve wurde noch nicht getestet.

---

## 7. Wenn etwas nicht geht

| Problem | Lösung |
|---|---|
| Schnittpult startet nicht oder meldet „… fehlt Qt WebEngine …“ | Die Zeile aus Abschnitt 1 (`sudo pacman -S --needed python pyside6 qt6-webengine ffmpeg`) ausführen. |
| Schnittpult fehlt im Anwendungsmenü | `installieren.sh` noch einmal ausführen. Hilft das nicht, einmal ab- und wieder anmelden. |
| Fenster bleibt leer oder hängt | **Ansicht → Neu laden** (F5). Notfalls das Programm schließen und neu starten; gespeichert ist alles auf der Platte. |
| Kein AppImage | Ist bewusst noch nicht dabei: Die eingebaute Browser-Engine (Qt WebEngine) würde das Paket auf ca. 300 MB aufblähen. Die Installation über `installieren.sh` ersetzt es. |
| „Port 8765 ist belegt“ (nur Browser-Modus) | Das Schnittpult läuft schon in einem anderen Terminal, oder mit `--port 8766` starten. |
| Video zeigt nur Ton oder ist schwarz | Der Browser kann den Codec nicht abspielen, z. B. ProRes, HEVC oder manche `.MTS`-Dateien. Dann eine kleine Vorschaudatei (Proxy) erzeugen und *die* zuordnen: `ffmpeg -i ORIGINAL.MOV -vf scale=1280:-2 -c:v libx264 -crf 26 -c:a aac material/roh/…/NAME_proxy.mp4` |
| Windows: „… in einem anderen Programm geöffnet“ beim Speichern oder Exportieren | Die Datei ist z. B. in Excel offen. Dort schließen und noch einmal versuchen. |
| Beim Schließen, Neuladen oder Projektwechsel erscheint „Nicht gespeichert“ | Das Speichern dauert ungewöhnlich lange oder klappt nicht, z. B. weil ein Netzlaufwerk fehlt. „Weiter warten“ oder „Noch einmal versuchen“ ist der sichere Weg. Bei „Trotzdem …“ bleibt mit Live-Abgleich der letzte Entwurf auf dem eigenen Rechner: *Datei → Gesicherte Fassungen*. |
| Keine Vorschaubilder (Linux) | ffmpeg ist nicht installiert (siehe oben). Abspielen geht trotzdem. |
| „↻ Datei kommt an“ bleibt stehen | Das Cloud-Programm hat eine Datei noch nicht vollständig übertragen. Dort nachsehen, ob es pausiert oder einen Fehler meldet. |
| Änderungen anderer kommen nicht an | Steht oben rechts „● Live“? Dann liegt es am Cloud-Programm: Läuft es, und ist der Ordner auf beiden Rechnern fertig synchronisiert? |
| Beim Einfügen: „Nicht genug Platz im Projektordner“ | Auf dem Laufwerk mit dem Projektordner Platz schaffen, oder großes Material auf eine andere Festplatte legen und dort als Materialordner eintragen. Dann wird es nur verknüpft. |
| Ziehen ins Fenster tut nichts, Hinweis „nicht direkt auf diesem Computer“ | Dateien vom Handy oder aus dem Netz erst in einen Ordner auf dem Rechner kopieren. |
| Mac: „Schnittpult ist beschädigt und kann nicht geöffnet werden“ | Die Datei ist beim Herunterladen kaputtgegangen oder wurde verändert. Das Disk-Image noch einmal von der Release-Seite laden. |
| Mac: Hilfe → Nach Updates suchen meldet „Disk-Image“ oder „geschützter Zwischenordner“ | Schnittpult in den Ordner *Programme* ziehen und von dort starten. |
| Mac: Ordner lassen sich nicht öffnen, obwohl sie da sind | Menü  → Systemeinstellungen → Datenschutz & Sicherheit → *Dateien und Ordner*: beim Schnittpult die Ordner einschalten. |
| Etwas ist weg, das eben noch da war | Links unten im **Papierkorb** nachsehen. Dort steht auch, wer es gelöscht hat, und „Wiederherstellen“ holt es zurück. |
| Szene rechts zeigt kein Material | Prüfen, ob die ID im Skript genau stimmt (Groß-/Kleinschreibung). |

---

## 8. Für Entwickler: Bauen und Veröffentlichen

Linux, Windows und macOS nutzen denselben Code. Alle Unterschiede stehen in `schnittpult/plattform.py`.

- **Tests:** `python3 -m unittest discover -s tests`
- **Selbsttest im echten Fenster:** `python3 werkzeuge/selbsttest.py selbsttest` (arbeitet auf einer Kopie des Beispielprojekts). Mit `SCHNITTPULT_PROXY=1` davor wird der Weg über Vorschauvideos erzwungen.
- **Live-Abgleich mit zwei echten Fenstern:** `python3 tests/zwei_fenster.py` öffnet zwei Fenster auf zwei Kopien des Beispielprojekts und ahmt dazwischen einen Cloud-Dienst nach. Der Abgleich steht in `schnittpult/abgleich.py`, das Zusammenführen in `mischen.py`, die Anzeige in `static/live.js`.
- **GitHub:** Repo ist <https://github.com/funboy1337/Schnittpult>. `.github/workflows/bauen.yml` testet und baut bei jedem Push auf `main` und in Pull Requests, veröffentlicht dabei aber nichts. Die Pakete hängen 7 Tage als *Artifacts* am Lauf. Reine README-Änderungen lösen keinen Lauf aus.
- **Updater:** `schnittpult/aktualisierung.py`, das Repo steht dort als Konstante `REPO`. Jedes Paket wird gegen `SHA256SUMS` aus dem Release geprüft. Das schützt vor beschädigten Dateien; wer im Repo Releases veröffentlichen darf, kann aber allen Nutzern Programme schicken. Schreibrechte also sparsam vergeben und Zwei-Faktor-Anmeldung nutzen.

### Ein Update veröffentlichen

1. `VERSION` in `schnittpult/app.py` erhöhen, immer dreiteilig, z. B. `"1.3.1"`.
2. Committen, auf `main` pushen und warten, bis der Lauf auf GitHub grün ist.
3. Die passende Marke setzen und pushen:

   ```bash
   git tag v1.2.1 && git push origin v1.2.1
   ```

Der Workflow prüft, ob die Marke zu `VERSION` passt, und übernimmt die schon getesteten Pakete dieses Stands; fehlen sie, baut und testet er neu. Das Release wird erst sichtbar, wenn alle drei Systeme grün sind und die vier Pakete (Linux, Windows, Mac Apple-Chip, Mac Intel) samt Prüfsummen vollständig hochgeladen sind. Danach holen es sich die installierten Schnittpulte innerhalb weniger Stunden oder beim nächsten Start.

### Windows von Hand

Nur unter Windows, mit Python und Inno Setup 6: `pip install -r requirements.txt`, dann `python werkzeuge/windows/build.py`.

### Mac von Hand

Nur auf einem Mac mit macOS 14.4 oder neuer, Python 3.13 und den Xcode-Befehlszeilenwerkzeugen; zum Bauen von ffmpeg außerdem `nasm` und `pkgconf` (z. B. aus Homebrew; eingebunden wird davon nichts). Dann `pip install -r requirements.txt` und `python werkzeuge/mac/build.py`. Es entsteht ein Paket für den Prozessor des Rechners, auf dem gebaut wird.

- **Zwei Pakete statt eines Universal-Pakets:** Jedes wird auf GitHub auf einem eigenen Rechner (Apple-Chip bzw. Intel) gebaut, installiert und im echten Fenster getestet. Ein Universal-Paket bräuchte jede Bibliothek, auch ffmpeg, in beiden Fassungen und wäre doppelt so groß, ließe sich aber nur auf einem der beiden Prozessoren testen.
- **macOS 14.4** ist die Untergrenze, weil die Qt-6.12-Bibliotheken das verlangen. Der Bau prüft das bei jeder Programmdatei. Getestet wird auf GitHub unter macOS 15; ältere Versionen sind ungeprüft.
- **ffmpeg** wird aus den Quellen gebaut (`werkzeuge/mac/ffmpeg.sh`, feste Prüfsummen), nur mit LGPL-Teilen, dazu libvpx für die WebM-Vorschau und opus für deren Ton.
- **Signatur:** ad hoc, nicht notarisiert (kein Apple-Entwicklerkonto). Deshalb der Weg über *Datenschutz & Sicherheit* beim ersten Öffnen.
