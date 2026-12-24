/* Live-Abgleich in der Oberfläche. Zusammengeführt wird im Datenteil (abgleich.py), hier wird das Ergebnis so
   eingesetzt, dass Cursor, Auswahl, Scrollstand, Rückgängig, laufende Videos und offene Eingaben bleiben.
   Wird vor app.js geladen; alles hier läuft erst nach liveStarten(). */
"use strict";

const L = {
  an: false, lage: null, fehler: false, arbeit: 0,
  konflikt: null,       // offenes Kapitel: {konflikte, version}
  szeneKonflikt: null,  // offene Szene, ebenso
  weg: false,           // offenes Kapitel wurde gelöscht; true oder sein Eintrag im Papierkorb {id, von}
  szeneWeg: null,       // offene Szene wurde gelöscht und hat hier noch Ungespeichertes: ihr Eintrag im Papierkorb
  verschwunden: null,   // offene Szene, deren Text jemand anderes entfernt hat, solange sie hier ungespeichert ist
  geparkt: null, szeneGeparkt: null, komponiert: false, hinweisNr: 0, kopienSpaeter: "", getippt: -1e9,
};

// Speichern und Abgleichen einer Datei laufen nie gleichzeitig
const ketten = { kapitel: Promise.resolve(), szene: Promise.resolve() };
function reihe(art, fn) {
  const p = ketten[art].then(async () => {
    L.arbeit++;
    try { return await fn(); } finally { L.arbeit--; liveAnzeige(); }
  });
  ketten[art] = p.catch((e) => console.warn("Abgleich:", e.message));
  return ketten[art];
}

const kapitelOffen = () => !!S.akt && editor.value !== S.gespeicherterText;
const warte = (ms) => new Promise((r) => setTimeout(r, ms));
function setzen(el, html) {  // nur bei echten Änderungen, sonst gehen Klicks verloren
  if (el.sollHtml !== html) { el.innerHTML = html; el.sollHtml = html; }
}

// ------------------------------------------------------------ Speicher-Rhythmus
// Jedes Schreiben wird im Cloud-Ordner hochgeladen und oft als eigene Version aufbewahrt. Die erste Änderung nach einer
// Pause geht sofort nach der Ruhezeit raus, danach gilt der Abstand: kurz, wenn jemand dasselbe offen hat, sonst lang.
// Der Zufall verhindert, dass zwei Programme dauerhaft im Gleichtakt speichern und sich dabei überschreiben.
const RUHE = 3000, GEMEINSAM = 20000, ALLEIN = 60000, ENTWURF = 5000;
const takt = { kapitel: { seit: null, zuletzt: -1e9 }, szene: { seit: null, zuletzt: -1e9 } };
function speicherPause(art, ruhe = RUHE) {
  const jetzt = performance.now(), t = takt[art];
  if (t.seit === null) { t.seit = jetzt; t.zufall = 0.75 + Math.random() / 2; }
  const wo = art === "kapitel" ? S.akt : S.aktSzene;
  const abstand = t.zufall * (L.lage.anwesend.some((a) => a[art] === wo) ? GEMEINSAM : ALLEIN);
  return Math.max(0, Math.max(Math.min(jetzt + ruhe, t.seit + abstand), t.zuletzt + abstand) - jetzt);
}
function geschrieben(art) { takt[art] = { seit: null, zuletzt: performance.now() }; }

// Bis dahin liegt alle paar Sekunden ein Entwurf auf dem eigenen Rechner, außerhalb des geteilten Ordners
let entwurfTimer = null;
function entwurfPlanen() {
  entwurfTimer ??= setTimeout(() => {
    entwurfTimer = null;
    if (!L.an) return;
    entwurfSenden();
  }, ENTWURF);
}
// Nicht in der Reihe: Hängt dort das Speichern, wird der Entwurf erst recht gebraucht
function entwurfSenden() {
  const senden = (art, name, inhalt) => api("POST", "/api/entwurf", { art, name, inhalt }).catch((e) => console.warn("Entwurf:", e.message));
  if (kapitelOffen()) senden("kapitel", S.akt, editor.value);
  if (S.daten && (szeneOffen || szeneUnterwegs)) senden("szene", S.daten.id, S.daten);
}

// ------------------------------------------------------------ Rückgängig im Editor
// Der eingebaute Verlauf des Textfelds verträgt keine Änderungen von außen. Einträge: an Stelle a wurde „weg“ durch
// „neu“ ersetzt. Fremde Änderungen verschieben die Einträge nur, sie selbst werden nie rückgängig gemacht.
const verlauf = { text: "", zurueck: [], vor: [] };
function verlaufNeu() { verlauf.text = editor.value; verlauf.zurueck = []; verlauf.vor = []; }

function unterschied(alt, neu) {
  const n = Math.min(alt.length, neu.length);
  let v = 0, h = 0;
  while (v < n && alt[v] === neu[v]) v++;
  while (h < n - v && alt[alt.length - 1 - h] === neu[neu.length - 1 - h]) h++;
  return { a: v, weg: alt.slice(v, alt.length - h), neu: neu.slice(v, neu.length - h) };
}

function verlaufMerken(art) {
  const neu = editor.value;
  if (neu === verlauf.text) return;
  const u = { ...unterschied(verlauf.text, neu), art, zeit: performance.now() };
  const o = verlauf.zurueck[verlauf.zurueck.length - 1];
  verlauf.text = neu;
  verlauf.vor = [];
  if (o && o.art === art && u.zeit - o.zeit < 1000 && !/\n/.test(u.neu + u.weg)) {
    if (art === "insertText" && !u.weg && u.a === o.a + o.neu.length) { o.neu += u.neu; o.zeit = u.zeit; return; }
    if (art === "deleteContentBackward" && !u.neu && !o.neu && u.a + u.weg.length === o.a) {
      o.a = u.a; o.weg = u.weg + o.weg; o.zeit = u.zeit; return;
    }
  }
  verlauf.zurueck.push(u);
  if (verlauf.zurueck.length > 500) verlauf.zurueck.shift();
}

function verlaufVerschieben(stapel, jetzt, danach, f) {  // f = {a, b, n}: [a, b) wurde durch n Zeichen ersetzt
  f = { ...f };
  for (let i = stapel.length - 1; i >= 0; i--) {
    if (stapel[i].loeschung) continue;  // steht für eine gelöschte Szene, hat selbst keinen Text
    const e = stapel[i], ende = e.a + e[jetzt].length, d = e[danach].length - e[jetzt].length;
    if (f.b <= e.a) e.a += f.n - (f.b - f.a);
    else if (f.a >= ende) { f.a += d; f.b += d; }
    else {  // jemand hat genau diese Stelle geändert: nicht mehr einzeln umkehrbar
      const von = Math.min(e.a, f.a), bis = Math.max(ende, f.b), n = bis - von + f.n - (f.b - f.a);
      f = { a: von, b: bis + d, n };
      stapel.splice(i, 1);
    }
  }
}

function verlaufSchritt(zurueck) {
  if (editor.readOnly) return;
  const von = zurueck ? verlauf.zurueck : verlauf.vor, nach = zurueck ? verlauf.vor : verlauf.zurueck;
  const e = von.pop();
  if (!e) return;
  if (e.loeschung) {  // die Szene kommt mit ihren Daten aus dem Papierkorb zurück, oder wieder hinein
    const n = von.length;
    return (zurueck ? loeschungZurueck(e.loeschung, e.sid) : szeneLoeschen(e.sid, null, true)).then(() => {
      if (zurueck && von === verlauf.zurueck && von.length === n && PK.liste.eintraege.some((x) => x.id === e.loeschung)) von.push(e);  // hat nicht geklappt
    });
  }
  const vorher = new Set(S.szenen.map((s) => s.id));
  const [da, soll] = zurueck ? [e.neu, e.weg] : [e.weg, e.neu];
  if (editor.value.slice(e.a, e.a + da.length) !== da) return verlaufNeu();
  editor.setRangeText(soll, e.a, e.a + da.length, "end");
  nach.push({ ...e, zeit: 0 });
  verlauf.text = editor.value;
  editorGeaendert();
  zeileZeigen(editor.selectionStart);
  // Von Hand herausgelöschter Text ist wieder da, die Daten dazu wurden inzwischen aber in den Papierkorb gelegt
  const ohne = szenenParsen(editor.value).filter((s) => !vorher.has(s.id) && !S.status[s.id]).map((s) => s.id);
  for (const sid of ohne) if (PK.liste.eintraege.some((x) => x.art === "daten" && x.szenen.includes(sid))) datenZurueck(sid);
}

function rueckgaengig(wiederholen) {
  const feld = document.activeElement;
  if (!wiederholen && PK.letzte && $("#dialog").open === false) return PK.letzte();
  if (feld === editor) return verlaufSchritt(!wiederholen);
  // Der eingebaute Verlauf gilt für alle Felder zusammen und würde sonst in den Editor springen
  verlauf.anderesFeld = true;
  try { document.execCommand(wiederholen ? "redo" : "undo"); } finally { verlauf.anderesFeld = false; }
  if (document.activeElement === editor) feld.focus({ preventScroll: true });
}

// ------------------------------------------------------------ Fremden Text einsetzen
function yVon(pos) {  // Höhe einer Textstelle im Editor, gemessen an der deckungsgleichen Ebene dahinter
  const w = document.createTreeWalker(hintergrund, NodeFilter.SHOW_TEXT);
  let k;
  while ((k = w.nextNode())) {
    if (pos < k.length) {
      const r = document.createRange();
      r.setStart(k, pos); r.setEnd(k, pos + 1);
      const b = r.getClientRects()[0] || r.getBoundingClientRect();
      return b.top - hintergrund.getBoundingClientRect().top + hintergrund.scrollTop;
    }
    pos -= k.length;
  }
  return hintergrund.scrollHeight;
}

function zeileZeigen(pos) {
  hintergrundZeichnen();
  const y = yVon(pos);
  if (y < editor.scrollTop + 10 || y > editor.scrollTop + editor.clientHeight - 40) editor.scrollTop = Math.max(0, y - editor.clientHeight / 2);
}

function ankerSuchen() {
  const y0 = editor.scrollTop;
  if (document.activeElement === editor) {
    const y = yVon(editor.selectionStart);
    if (y >= y0 && y < y0 + editor.clientHeight) return { pos: editor.selectionStart, cursor: true, y };
  }
  const anfaenge = [0];
  for (let i = editor.value.indexOf("\n"); i >= 0; i = editor.value.indexOf("\n", i + 1)) anfaenge.push(i + 1);
  let l = 0, r = anfaenge.length - 1;
  while (l < r) { const m = (l + r) >> 1; if (yVon(anfaenge[m]) >= y0) r = m; else l = m + 1; }
  return { pos: anfaenge[l], y: yVon(anfaenge[l]) };
}

function stueckeAnwenden(stuecke, soll) {  // [[von, bis, neue Zeilen]] bezogen auf den Text im Editor
  if (!stuecke.length) return;
  const sichtbar = S.modus === "edit" && editor.clientHeight > 0;
  const lesenAnker = S.modus === "lesen" && $$(".szene", lesen).filter((x) => x.offsetTop <= lesen.scrollTop + 20).pop();
  const lesenAbstand = lesenAnker && lesen.scrollTop - lesenAnker.offsetTop;
  let anker = null, oben = editor.scrollTop;
  if (sichtbar) { hintergrundZeichnen(); anker = ankerSuchen(); }
  const zeilen = editor.value.split("\n"), ab = [0];
  zeilen.forEach((z, i) => ab.push(ab[i] + z.length + 1));
  let s = editor.selectionStart, e = editor.selectionEnd;
  const richtung = editor.selectionDirection;
  for (const [von, bis, neue] of [...stuecke].reverse()) {
    let a = ab[von], b, neu = neue.join("\n");
    if (von < bis && neue.length) b = ab[bis] - 1;
    else if (von < bis) { if (bis < zeilen.length) b = ab[bis]; else { a = Math.max(0, a - 1); b = editor.value.length; } }
    else if (von < zeilen.length) { b = a; neu += "\n"; }
    else { a = b = editor.value.length; neu = "\n" + neu; }
    if (von < bis && neue.length) {  // in einer geänderten Zeile nur das ersetzen, was sich unterscheidet
      const u = unterschied(editor.value.slice(a, b), neu);
      a += u.a; b = a + u.weg.length; neu = u.neu;
    }
    const mit = (p) => p > b || (p === b && (a < b || neu.endsWith("\n"))) ? p + neu.length - (b - a) : p > a ? Math.min(p, a + neu.length) : p;
    s = mit(s); e = Math.max(s, mit(e));
    if (anker) anker.pos = mit(anker.pos);
    editor.setRangeText(neu, a, b, "preserve");
    const f = { a, b, n: neu.length };
    verlaufVerschieben(verlauf.zurueck, "neu", "weg", f);
    verlaufVerschieben(verlauf.vor, "weg", "neu", f);
  }
  if (editor.value !== soll) { console.warn("Abgleich: Text neu gesetzt"); editor.value = soll; verlaufNeu(); }
  verlauf.text = editor.value;
  editor.setSelectionRange(s, e, richtung);
  textGeaendert(true);
  if (anker) {
    editor.scrollTop = Math.max(0, oben + yVon(anker.pos) - anker.y);
    hintergrund.scrollTop = editor.scrollTop;
  }
  if (lesenAnker) {
    const n = $(`.szene[data-sid="${CSS.escape(lesenAnker.dataset.sid)}"]`, lesen);
    if (n) lesen.scrollTop = n.offsetTop + lesenAbstand;
  }
  if (S.daten && !PK.arbeitet && !S.szenen.some((x) => x.id === S.daten.id)) {  // jemand hat sie gelöscht
    if (!szeneOffen) nachbarWaehlen();
    else { L.verschwunden = S.daten.id; szenePlanen(500); }  // hier hängt noch Ungespeichertes: Das Speichern fragt nach
  } else if (S.daten) panelAngleichen();
}

// ------------------------------------------------------------ Kapitel
// Nur innerhalb von reihe("kapitel", …) aufrufen. true: Der Editor steht auf dem aktuellen Stand der Datei.
async function kapitelAbgleichen(wahl) {
  for (let i = 0; i < 20; i++) {
    const datei = S.akt, text = editor.value, version = S.version;
    if (!datei || !L.an) return false;
    const r = await api("POST", "/api/abgleich", {
      art: "kapitel", name: datei, version, inhalt: text, basis: S.gespeicherterText, unveraendert: !kapitelOffen(), wahl,
    });
    if (S.akt !== datei) return false;
    if (r.aktuell) { L.weg = false; L.konflikt = null; leistenZeichnen(); return true; }
    if (r.warten) { kapitelPlanen(1000); return false; }
    if (r.weg) {
      const neu = L.lage && L.lage.umbenannt[datei];
      if (neu) {
        const k = L.lage.kapitel.find((x) => x.datei === neu);
        S.akt = neu;
        localStorage.setItem("schnittpult.kapitel", neu);
        kapitelListeZeichnen(); hierMelden();
        toast(`Dieses Kapitel heißt jetzt „${k ? k.titel : neu}“.`);
        continue;
      }
      L.weg = r.papierkorb || true; leistenZeichnen();
      return false;
    }
    // inzwischen weitergetippt, oder ein Zeichen wird gerade zusammengesetzt (´ + e): mit dem neuen Text noch einmal
    if (editor.value !== text || S.version !== version) continue;
    if (L.komponiert) { await warte(200); continue; }
    L.weg = false;
    stueckeAnwenden(r.stuecke, r.text);
    if (r.konflikte.length) {  // was sich nicht überschneidet, steht schon im Editor; gespeichert wird nach der Entscheidung
      L.konflikt = { konflikte: r.konflikte, version: r.version };
      speicherAnzeige("Überschneidung", "fehler");
      leistenZeichnen();
      return false;
    }
    L.konflikt = null;
    S.version = r.version;
    S.gespeicherterText = r.fremd;
    leistenZeichnen();
    await api("POST", "/api/uebernommen", { art: "kapitel", name: datei, version: r.version, unveraendert: r.wie_fremd });
    if (kapitelOffen()) kapitelPlanen(); else if (!szeneOffen) speicherAnzeige("gespeichert");
    return true;
  }
  kapitelPlanen(1000);
  return false;
}

async function kapitelVerlassen() {
  await kapitelSpeichern();
  if (L.an && kapitelOffen() && L.geparkt !== editor.value) {
    const text = editor.value;
    await api("POST", "/api/parken", { art: "kapitel", name: S.akt, version: S.version, inhalt: text });
    L.geparkt = text;
  }
}

// ------------------------------------------------------------ Szenen
const szenenKern = (d) => JSON.stringify(d, (k, v) => (k.startsWith("_") || k === "version" && v === d.version ? undefined : v));

async function szeneAbgleichen(wahl) {
  for (let i = 0; i < 20; i++) {
    const d = S.daten;
    if (!d || !L.an) return false;
    const vorher = szenenKern(d);
    const r = await api("POST", "/api/abgleich", { art: "szene", name: d.id, version: d.version, inhalt: d, unveraendert: !szeneOffen, wahl });
    if (S.daten !== d) return false;
    if (r.aktuell) { L.szeneKonflikt = null; leistenZeichnen(); return true; }
    if (r.warten) { if (szeneOffen) szenePlanen(1000); return false; }
    if (szenenKern(d) !== vorher) continue;
    if (r.weg) {
      if (szeneOffen) return true;  // Speichern legt die Datei wieder an
      const neu = await api("GET", "/api/szene/" + encodeURIComponent(d.id));
      if (S.daten === d && !szeneOffen) panelAngleichen(neu);
      return true;
    }
    const neu = { ...r.daten, id: d.id, version: r.konflikte.length ? d.version : r.version };
    panelAngleichen(neu);
    if (r.konflikte.length) {
      L.szeneKonflikt = { konflikte: r.konflikte, version: r.version };
      szeneOffen = true;
      speicherAnzeige("Überschneidung", "fehler");
      leistenZeichnen();
      return false;
    }
    L.szeneKonflikt = null;
    szeneOffen = !r.wie_fremd;
    S.status[d.id] = szeneKurz(neu);
    szenenListeZeichnen();
    if (S.modus === "edit") hintergrundZeichnen();  // Linien an Textstellen mit einer Notiz
    leistenZeichnen();
    await api("POST", "/api/uebernommen", { art: "szene", name: d.id, version: r.version, unveraendert: r.wie_fremd });
    if (szeneOffen) szenePlanen(); else if (!kapitelOffen()) speicherAnzeige("gespeichert");
    return true;
  }
  return false;
}

async function szeneVerlassen(bleibt = false) {
  await szeneSpeichern();
  if (!L.an || !szeneOffen || !S.daten) return;
  const d = S.daten, kern = szenenKern(d);
  if (L.szeneGeparkt !== kern) await api("POST", "/api/parken", { art: "szene", name: d.id, version: d.version, inhalt: d });
  L.szeneGeparkt = kern;
  if (L.szeneWeg && !bleibt) toast(`Die Szene ${d.id} wurde gelöscht. Deine letzte Änderung daran liegt unter Datei → Gesicherte Fassungen.`, true);
  if (!bleibt && S.daten === d && szenenKern(d) === kern) { szeneOffen = false; L.szeneKonflikt = L.szeneWeg = null; }
}

/** Speichert Daten einer Szene, die gerade nicht im Panel offen ist. */
async function szeneNebenbeiSpeichern(d) {
  for (let i = 0; ; i++) {
    try { return await api("PUT", "/api/szene/" + encodeURIComponent(d.id), d); } catch (e) {
      if (!L.an || e.status !== 409 || i > 5 || e.daten.weg) throw e;
      if (e.daten.warten) { await warte(700); continue; }
      const r = await api("POST", "/api/abgleich", { art: "szene", name: d.id, version: d.version, inhalt: d });
      if (r.konflikte && r.konflikte.length) throw new Error(`In ${d.id} gibt es eine Überschneidung. Bitte erst dort entscheiden.`);
      if (!r.daten) continue;
      await api("POST", "/api/uebernommen", { art: "szene", name: d.id, version: r.version, unveraendert: r.wie_fremd });
      d = { ...r.daten, id: d.id, version: r.version };
    }
  }
}

// ---- Panel ändern, ohne es neu aufzubauen
const feldSchluessel = (f) => f.classList.contains("notiz") ? "notiz" : f.dataset.notizText ? `n|${f.dataset.notizText}` : f.dataset.rasterZeile ? `r|${f.dataset.rasterZeile}|${f.dataset.spalte}`
  : f.dataset.feld && f.closest(".clip") ? `c|${f.closest(".clip").dataset.clip}|${f.dataset.feld}` : "";
const FELDER = "input, textarea, select";
const geschuetzt = (el) => el.contains(document.activeElement) || !!el.querySelector("video, audio");

function panelAngleichen(neueDaten) {
  const alsDom = () => { const t = document.createElement("div"); t.innerHTML = panelHtml(); return t; };
  const werte = new Map($$(FELDER, alsDom()).map((f) => [feldSchluessel(f), f.value]));
  const spieler = $$(".player video, .player audio", panel).map((v) => ({ id: v.dataset.clip, zeit: v.currentTime, lief: !v.paused }));
  const oben = $("#rechts").scrollTop;
  if (neueDaten) S.daten = neueDaten;
  if (!$(".sp-kopf", panel)) return panelZeichnen();
  kinderAngleichen(panel, alsDom(), werte);
  for (const p of spieler) {  // nur wenn der Clip in den anderen Abschnitt gewandert ist
    const karte = $(`.clip[data-clip="${CSS.escape(p.id)}"]`, panel);
    if (!karte) S.offenePlayer.delete(p.id);
    else if (!$(".player", karte).firstElementChild) {
      const v = playerOeffnen(p.id, p.zeit);
      if (p.lief && v.play) v.autoplay = true;
    }
  }
  $("#rechts").scrollTop = oben;
}

function kennung(el) {
  const d = el.dataset, f = el.matches("tr, td") && $("[data-raster-zeile]", el);
  return el.tagName + ":" + (d.clip || d.notiz || d.status || (d.rasterZeile ? d.rasterZeile + d.spalte : "") || d.feld
    || (f ? (el.tagName === "TR" ? f.dataset.rasterZeile : f.dataset.spalte) : "") || el.id || d.aktion || d.art || el.classList[0] || "");
}
function mitKennung(eltern) {
  const m = new Map();
  for (const k of eltern.children) { let n = 0, s = kennung(k); while (m.has(s + n)) n++; m.set(s + n, k); }
  return m;
}

function kinderAngleichen(alt, neu, werte) {
  const da = mitKennung(alt), soll = mitKennung(neu);
  for (const [k, el] of da) if (!soll.has(k)) el.remove();
  let zeiger = alt.firstElementChild;
  for (const [k, n] of soll) {
    let a = da.get(k);
    if (!a) { alt.insertBefore(n, zeiger); continue; }
    if (a !== zeiger) {
      // Ein Element mit laufendem Video oder Cursor wird nicht bewegt, stattdessen weichen die davor
      if (geschuetzt(a)) while (zeiger && zeiger !== a && !geschuetzt(zeiger)) { const x = zeiger; zeiger = x.nextElementSibling; x.remove(); }
      if (a !== zeiger) alt.insertBefore(a, zeiger);
    }
    elementAngleichen(a, n, werte);
    if (a === zeiger) zeiger = a.nextElementSibling;
  }
}

function elementAngleichen(a, n, werte) {
  if (a.classList.contains("player") || a.classList.contains("kommentar-neu")) return;
  for (const x of [...a.attributes]) if (!n.hasAttribute(x.name)) a.removeAttribute(x.name);
  for (const x of n.attributes) if (a.getAttribute(x.name) !== x.value && x.name !== "value") a.setAttribute(x.name, x.value);
  if (a.matches(FELDER)) {
    const schluessel = feldSchluessel(a), wert = n.value;
    if (a.tagName === "SELECT" && a.innerHTML !== n.innerHTML) { const w = a.value; a.innerHTML = n.innerHTML; a.value = w; }
    if (werte.get(schluessel) !== wert) feldSetzen(a, wert);
    return;
  }
  if (a.querySelector(`${FELDER}, .player`)) return kinderAngleichen(a, n, werte);
  if (a.innerHTML !== n.innerHTML) a.innerHTML = n.innerHTML;
}

function feldSetzen(f, wert) {
  if (f !== document.activeElement || f.tagName === "SELECT" || f.type === "number") { f.value = wert; return; }
  const u = unterschied(f.value, wert), b = u.a + u.weg.length, d = u.neu.length - u.weg.length;
  const mit = (p) => p >= b && b > u.a || p > b ? p + d : Math.min(p, u.a + u.neu.length);
  const s = mit(f.selectionStart), e = mit(f.selectionEnd);
  f.value = wert;
  f.setSelectionRange(s, Math.max(s, e));
}

// ------------------------------------------------------------ Neue Lage
async function liveStarten() {
  editor.addEventListener("compositionstart", () => (L.komponiert = true));
  editor.addEventListener("compositionend", () => (L.komponiert = false));
  window.addEventListener("blur", () => { if (L.an) { kapitelSpeichern(); szeneSpeichern(); } });
  $("#livestatus").addEventListener("click", liveDialog);
  $("#leisten").addEventListener("click", leisteGeklickt);
  let nr = 0, erste = true;
  for (;;) {
    try {
      const um = performance.now(), l = await api("GET", "/api/live?nr=" + nr);
      L.fehler = false;
      if (l.nr === nr && performance.now() - um < 1000) await warte(1000);  // Projekt wird gerade geschlossen
      nr = l.nr;
      lageAnwenden(l);
      if (erste && l.an && l.name === null) nameFragen();
      erste = false;
      if (!nr) return;
    } catch (e) {
      L.fehler = true; liveAnzeige();
      await warte(2000);
    }
  }
}

let uebersichtTimer;
function lageAnwenden(l) {
  const alt = L.lage && L.lage.an ? L.lage : null;
  if (L.an && !l.an) { L.konflikt = L.szeneKonflikt = null; L.weg = false; }
  L.an = l.an;
  L.lage = l;
  liveAnzeige(); leistenZeichnen();
  if (!l.an) { kapitelListeZeichnen(); szenenListeZeichnen(); werZeichnen(); return; }
  const anders = (f) => !alt || JSON.stringify(alt[f]) !== JSON.stringify(l[f]);
  for (const h of l.hinweise) if (h.nr > L.hinweisNr) { L.hinweisNr = h.nr; if (alt) toast(h.text, true); }

  S.kapitel = l.kapitel;
  kapitelListeZeichnen();
  if (alt && anders("anwesend")) {  // jemand ist dazugekommen: früher speichern
    if (kapitelOffen() && !L.weg) kapitelPlanen();
    if (szeneOffen) szenePlanen();
  }
  if (anders("szenen")) {
    S.status = Object.fromEntries(Object.entries(l.szenen).map(([k, v]) => [k, { status: v.status, clips: v.clips, notizen: v.notizen, stellen: v.stellen }]));
    if (S.daten && szeneOffen) S.status[S.daten.id] = szeneKurz(S.daten);
    if (S.modus === "edit") hintergrundZeichnen(); else if (alt) lesenZeichnen();
  }
  szenenListeZeichnen();
  werZeichnen();

  const k = l.kapitel.find((x) => x.datei === S.akt);
  if (S.akt && (!k || k.version !== S.version)) reihe("kapitel", () => kapitelAbgleichen());
  if (S.daten && ((l.szenen[S.daten.id] || {}).version || "") !== S.daten.version) reihe("szene", () => szeneAbgleichen());
  if (S.projektVersion !== l.projekt) konfigNeu(l.projekt);
  if (alt && (anders("papierkorb") || anders("kapitel") || anders("szenen"))) {
    papierkorbHolen();
    if (S.daten && !szeneOffen && S.daten.clips.some((c) => c._papierkorb || c._vorhanden === false)) szeneNeuLaden(S.daten.id);
  }
  if (alt && (anders("kapitel") || anders("szenen")) && !$("#ansicht-uebersicht").hidden) {
    clearTimeout(uebersichtTimer);
    uebersichtTimer = setTimeout(() => uebersichtZeichnen(true), 150);
  }
}

async function konfigNeu(version) {
  const p = await api("GET", "/api/projekt");
  if (S.projektVersion === p.version) return;
  S.konfig = p.konfig;
  S.projektVersion = p.version;
  $("#projekttitel").textContent = "· " + (S.konfig.titel || "");
  document.title = "Schnittpult – " + (S.konfig.titel || "");
  textGeaendert(true);
  if (S.daten) panelAngleichen();
  const el = $("#ansicht-einstellungen");
  if (!el.hidden && !el.dataset.geaendert) { const y = el.scrollTop; einstellungenZeichnen(); el.scrollTop = y; }
  if (!$("#ansicht-uebersicht").hidden) uebersichtZeichnen(true);
}

/** Einstellungen speichern und dabei mit fremden Änderungen zusammenführen. */
async function konfigSpeichern(neu, stand) {
  let version = stand.version;
  for (let i = 0; i < 8; i++) {
    try { return await api("PUT", "/api/projekt", { ...neu, version: L.an ? version : undefined }); } catch (e) {
      if (!L.an || e.status !== 409) throw e;
      if (e.daten.warten) { await warte(700); continue; }
      const frage = { art: "projekt", version, inhalt: { ...stand.konfig, ...neu } };
      let r = await api("POST", "/api/abgleich", frage);
      if (r.konflikte && r.konflikte.length) {
        const wahl = await ueberschneidungDialog("den Projekt-Einstellungen", r.konflikte);
        if (!wahl) throw new Error("Nicht gespeichert: Überschneidung noch nicht entschieden.");
        r = await api("POST", "/api/abgleich", { ...frage, wahl });
        if (r.konflikte && r.konflikte.length) continue;
      }
      if (!r.daten) { version = L.lage.projekt; continue; }
      await api("POST", "/api/uebernommen", { art: "projekt", version: r.version, unveraendert: r.wie_fremd });
      neu = r.daten; stand = { konfig: r.daten }; version = r.version;
    }
  }
  throw new Error("Die Einstellungen ändern sich gerade dauernd. Bitte noch einmal versuchen.");
}

// ------------------------------------------------------------ Wer arbeitet wo
let hierStand = "", hierUm = -1e9;
function hierMelden(tippt = false) {
  if (!L.an) return;
  const stand = JSON.stringify([S.akt, S.aktSzene]), jetzt = performance.now();
  if (stand === hierStand && (!tippt || jetzt - hierUm < 10000)) return;
  hierStand = stand;
  if (tippt) hierUm = jetzt;
  api("POST", "/api/hier", { kapitel: S.akt, szene: S.aktSzene, tippt }).catch(() => {});
}
function werHier(feld, wert) {
  const da = L.an && L.lage ? L.lage.anwesend.filter((a) => a[feld] === wert) : [];
  return da.length ? `<span class="wer">${da.map((a) => `${esc(a.name)} ${a.schreibt ? "schreibt" : "ist"} hier`).join(", ")}</span>` : "";
}
function werZeichnen() {
  const el = $(".sp-wer", panel);
  if (el && S.daten) setzen(el, werHier("szene", S.daten.id));
}

// ------------------------------------------------------------ Statusanzeige, Schalter, Name
function liveAnzeige() {
  const b = $("#livestatus");
  if (!L.lage) return;
  const offen = L.an && (L.konflikt || L.szeneKonflikt || L.lage.ueberschneidungen.length);
  const [text, klasse, tipp] = L.fehler ? ["⚠ getrennt", "fehler", "Der Datenteil antwortet nicht."]
    : !L.an ? ["○ Live aus", "", "Änderungen anderer werden nicht angezeigt."]
    : offen ? ["⚠ Überschneidung", "fehler", "Eine Stelle wartet auf deine Entscheidung."]
    : L.lage.wartet.length ? ["↻ Datei kommt an", "", "Noch nicht vollständig: " + L.lage.wartet.join(", ")]
    : L.arbeit ? ["↻ gleicht ab", "an", "Änderungen werden zusammengeführt."]
    : [`● Live${L.lage.anwesend.length ? ` · ${L.lage.anwesend.length + 1}` : ""}`, "an",
      L.lage.anwesend.length ? "Auch hier: " + L.lage.anwesend.map((a) => a.name).join(", ") : "Änderungen anderer erscheinen automatisch."];
  if (b.textContent !== text) b.textContent = text;
  b.className = "livestatus " + klasse;
  b.title = tipp;
}

async function liveSetzen(neu) {
  try { lageAnwenden(await api("PUT", "/api/live", neu)); } catch (e) { toast(e.message, true); }
}

async function liveDialog() {
  if ($("#dialog").open) return;
  const { wert, form } = await dialog("Live-Abgleich", `
    <p><label><input type="checkbox" name="an" ${L.an ? "checked" : ""}> Änderungen anderer sofort anzeigen und zusammenführen</label></p>
    <p class="erklaerung">Das läuft allein über die Dateien im geteilten Projektordner. Wie schnell etwas ankommt, hängt vom Cloud-Programm ab.</p>
    <p><label>Anzeigename (freiwillig)<br><input type="text" name="name" maxlength="40" value="${esc((L.lage && L.lage.name) || "")}" style="width:100%"></label></p>`,
    [["abbrechen", "Abbrechen"], ["ok", "Übernehmen", "primaer"]]);
  if (wert === "ok") liveSetzen({ an: form.an.checked, name: form.name.value.trim() });
}

async function nameFragen() {
  while ($("#dialog").open) await warte(500);
  const { wert, form } = await dialog("Wie sollen andere dich sehen?", `
    <p>Arbeiten mehrere am selben Projekt, zeigt das Schnittpult, wer gerade wo schreibt, zum Beispiel „Kim schreibt hier“.</p>
    <p><input type="text" name="name" maxlength="40" placeholder="Name oder Kürzel, frei wählbar" style="width:100%"></p>
    <p class="erklaerung">Freiwillig. Ohne Namen steht dort „Jemand“. Ändern lässt er sich jederzeit mit einem Klick auf „Live“ oben rechts.</p>`,
    [["ohne", "Ohne Namen"], ["ok", "Speichern", "primaer"]]);
  liveSetzen({ name: wert === "ok" ? form.name.value.trim() : "" });
}

// ------------------------------------------------------------ Leisten und Nachfragen
function leistenZeichnen() {
  const l = L.an && L.lage, z = [];
  const leiste = (text, ...knoepfe) => z.push(`<div class="leiste"><span>${text}</span>${knoepfe.map(([a, t, d]) =>
    `<button class="klein" data-leiste="${a}" ${Object.entries(d || {}).map(([k, v]) => `data-${k}="${esc(v)}"`).join(" ")}>${t}</button>`).join("")}</div>`);
  if (l) {
    if (L.weg) leiste(`${esc(L.weg.von || "Jemand")} hat dieses Kapitel gelöscht. Dein Text steht noch hier.`,
      ["anlegen", L.weg.id ? "Wiederherstellen" : "Wieder anlegen"], ["schliessen", "Schließen"]);
    if (L.konflikt) leiste(`Jemand hat dieselbe Stelle geändert wie du (${L.konflikt.konflikte.length}×). Bis du entscheidest, wird dieses Kapitel nicht gespeichert; deine Fassung ist gesichert.`, ["kapitel", "Beide Fassungen ansehen"]);
    if (L.szeneKonflikt) leiste(`Jemand hat in Szene ${esc(S.daten && S.daten.id)} dasselbe Feld geändert wie du.`, ["szene", "Beide Fassungen ansehen"]);
    for (const u of l.ueberschneidungen) {
      if ((u.art === "kapitel" && u.name === S.akt) || (u.art === "szene" && S.daten && u.name === S.daten.id)) continue;
      leiste(`Überschneidung in ${u.art === "kapitel" ? "Kapitel" : "Szene"} ${esc(u.name.replace(/\.md$/, ""))}.`, ["andere", "Beide Fassungen ansehen", u]);
    }
    const n = l.kopien.length;
    if (n && L.kopienSpaeter !== JSON.stringify(l.kopien))
      leiste(`Das Cloud-Programm hat ${n === 1 ? "eine Konfliktkopie" : n + " Konfliktkopien"} angelegt: ${l.kopien.map((k) => esc(dateiname(k.datei))).join(", ")}`,
        ["kopie", "Ansehen und zusammenführen"], ["spaeter", "Später"]);
  }
  if (L.szeneWeg && S.daten) leiste(`Die Szene ${esc(S.daten.id)} wurde von ${esc(L.szeneWeg.von || "jemandem")} gelöscht. Deine letzte Änderung daran ist noch nicht gespeichert.`,
    ["szene-zurueck", "Wiederherstellen"], ["szene-zu", "Schließen"]);
  setzen($("#leisten"), z.join(""));
}

async function leisteGeklickt(e) {
  const b = e.target.closest("button");
  if (!b || $("#dialog").open) return;
  try {
    switch (b.dataset.leiste) {
      case "anlegen":
        await reihe("kapitel", async () => {
          if (L.weg.id) {  // samt Szenendaten aus dem Papierkorb; danach kommt der eigene Text dazu
            let r;
            try { r = await api("POST", "/api/papierkorb/wiederherstellen", { id: L.weg.id }); } catch (e) { toast(e.message, true); }
            if (r) { S.akt = r.kapitel; L.weg = false; await kapitelAbgleichen(); if (S.daten && !szeneOffen) szeneNeuLaden(S.daten.id); return; }
          }
          const text = editor.value;
          const r = await api("PUT", "/api/kapitel/" + encodeURIComponent(S.akt), { text, version: "" });
          S.version = r.version; S.gespeicherterText = text; L.weg = false;
        });
        leistenZeichnen();
        return kapitelOffen() ? kapitelPlanen() : speicherAnzeige("gespeichert");
      case "schliessen": {
        await kapitelVerlassen();
        L.weg = false;
        S.akt = null; editor.value = S.gespeicherterText = ""; verlaufNeu();
        leistenZeichnen();
        if (S.kapitel[0]) return kapitelOeffnen(S.kapitel[0].datei);
        textGeaendert(true); return szeneWaehlen(null);
      }
      case "szene-zurueck": return szeneWegEntscheiden(true);
      case "szene-zu": return szeneWegEntscheiden(false);
      case "kapitel": return kapitelEntscheiden();
      case "szene": return szeneEntscheiden();
      case "andere": return geschlosseneEntscheiden(b.dataset.art, b.dataset.name);
      case "kopie": return kopieDialog(L.lage.kopien[0].datei);
      case "spaeter": L.kopienSpaeter = JSON.stringify(L.lage.kopien); return leistenZeichnen();
    }
  } catch (err) { toast(err.message, true); }
}

async function kapitelEntscheiden() {
  const k = L.konflikt;
  if (!k || $("#dialog").open) return;
  const wahl = await ueberschneidungDialog("diesem Kapitel", k.konflikte);
  if (!wahl) return;
  await reihe("kapitel", () => kapitelAbgleichen(wahl));
  if (!L.konflikt) await kapitelSpeichern();
}

async function szeneEntscheiden() {
  const k = L.szeneKonflikt;
  if (!k || $("#dialog").open) return;
  const wahl = await ueberschneidungDialog("Szene " + S.daten.id, k.konflikte);
  if (!wahl) return;
  await reihe("szene", () => szeneAbgleichen(wahl));
  if (!L.szeneKonflikt) await szeneSpeichern();
}

async function geschlosseneEntscheiden(art, name) {
  const url = `/api/${art}/` + encodeURIComponent(name), d = await api("GET", url);
  const frage = { art, name, version: d.version, inhalt: art === "kapitel" ? d.text : d };
  let r = await api("POST", "/api/abgleich", frage);
  if (r.konflikte && r.konflikte.length) {
    const wahl = await ueberschneidungDialog(name.replace(/\.md$/, ""), r.konflikte);
    if (!wahl) return;
    r = await api("POST", "/api/abgleich", { ...frage, wahl });
  }
  if (!r.konflikte) return toast("Schon erledigt.");
  if (r.konflikte.length) return toast("Die Datei hat sich gerade noch einmal geändert. Bitte erneut ansehen.", true);
  await api("POST", "/api/uebernommen", { art, name, version: r.version, unveraendert: r.wie_fremd });
  if (!r.wie_fremd) await api("PUT", url, art === "kapitel" ? { text: r.text, version: r.version } : { ...r.daten, id: name, version: r.version });
  toast("Zusammengeführt.");
}

function fassungen(a, b) {  // Unterschied hervorheben
  const u = unterschied(a, b);
  const zeige = (t, n) => t ? esc(t.slice(0, u.a)) + (n ? `<mark>${esc(t.slice(u.a, u.a + n))}</mark>` : "") + esc(t.slice(u.a + n)) : "<i>(gelöscht oder leer)</i>";
  return [zeige(a, u.weg.length), zeige(b, u.neu.length)];
}

async function ueberschneidungDialog(wo, konflikte) {
  const { wert, form } = await dialog("Dieselbe Stelle, zwei Fassungen", `
    <p>In ${esc(wo)} habt ihr gleichzeitig dasselbe geändert. Was soll gelten?</p>
    <div class="dialog-liste">${konflikte.map((k, i) => {
      const [m, f] = fassungen(k.meins, k.fremd);
      const knopf = (w, t) => `<label><input type="radio" name="k${i}" value="${w}" required> ${t}</label>`;
      return `<div class="konflikt"><b>${esc(k.ort)}</b>
        <div class="fassungen"><div><h4>Deine Fassung</h4><pre>${m}</pre>${knopf("meins", "Deine nehmen")}</div>
        <div><h4>Andere Fassung</h4><pre>${f}</pre>${knopf("fremd", "Andere nehmen")}</div></div>
        ${k.beide ? knopf("beide", "Beide behalten (deine zuerst)") : ""}</div>`;
    }).join("")}</div>
    <p class="erklaerung">Deine Fassung ist auf diesem Rechner gesichert (Datei → Gesicherte Fassungen).</p>`,
    [["abbrechen", "Später"], ["ok", "Übernehmen", "primaer"]],
    (f) => { $('button[value="abbrechen"]', f).formNoValidate = true; });
  return wert === "ok" ? Object.fromEntries(konflikte.map((k, i) => [k.id, form[`k${i}`].value])) : null;
}

async function kopieDialog(datei) {
  const r = await api("POST", "/api/kopie", { datei });
  let wahl = {};
  if (r.konflikte.length) {
    wahl = await ueberschneidungDialog(dateiname(r.original) + " und der Kopie (als „andere Fassung“)", r.konflikte);
    if (!wahl) return;
  }
  const v = r.konflikte.length ? await api("POST", "/api/kopie", { datei, wahl }) : r;
  if (v.konflikte.length) return toast("Die Datei hat sich gerade geändert. Bitte noch einmal ansehen.", true);
  const { wert } = await dialog("Konfliktkopie zusammenführen", `
    <p><b>${esc(dateiname(datei))}</b> ist eine Kopie von <b>${esc(dateiname(r.original))}</b>.</p>
    ${v.enthalten ? "<p>Alles daraus steht schon im Original. Es ändert sich nichts, die Kopie wird nur beiseitegelegt.</p>"
      : `<p>Das ändert sich im Original:</p><div class="dialog-liste"><pre class="vorschau">${v.aenderungen.map((a) =>
        a.weg.map((z) => `<del>− ${esc(z)}</del>`).concat(a.neu.map((z) => `<ins>+ ${esc(z)}</ins>`)).join("\n")).join("\n\n")}</pre></div>`}
    <p class="erklaerung">Die Kopie wird nicht gelöscht, sondern in den Ordner <code>erledigte-kopien</code> im Projekt verschoben.</p>`,
    [["abbrechen", "Später"], ["ok", v.enthalten ? "Beiseitelegen" : "Zusammenführen", "primaer"]]);
  if (wert !== "ok") return;
  if (S.akt && r.original === "skript/" + S.akt) await kapitelSpeichern();
  if (S.daten && r.original === `szenen/${S.daten.id}.json`) await szeneSpeichern();
  const e = await api("POST", "/api/kopie", { datei, wahl, anwenden: true });
  toast(e.erledigt ? "Zusammengeführt." : "Die Datei hat sich gerade geändert. Bitte noch einmal ansehen.", !e.erledigt);
}
