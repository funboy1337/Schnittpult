/* Fett, kursiv, unterstrichen und markiert: **fett** *kursiv* ++unterstrichen++ ==markiert==
   Das Skript bleibt einfacher Text. zerlegen() liest wie textformat.py; tests/format_faelle.json prüft beide.
   Wird vor app.js geladen. */
"use strict";

const FORMATE = { b: "**", i: "*", u: "++", h: "==" };
const FORMAT_NAME = { b: "Fett", i: "Kursiv", u: "Unterstreichen", h: "Markieren (gelb)" };
const FORMAT_TASTE = { b: "B", i: "I", u: "U", h: "Umschalt+H" };
const FORMAT_HTML = { b: "strong", i: "em", u: "u", h: "mark", c: "code" };
const FORMAT_DOPPELT = { "+": "u", "=": "h" };
const wortZeichen = (z) => !!z && /[\p{L}\p{N}_]/u.test(z);

/** [{von, bis, f: Set der Formate, marke: ist ein Zeichen der Auszeichnung}], lückenlos */
function zerlegen(zeile) {
  const stuecke = [], offen = [];
  const text = (von, bis, f = []) => { if (von < bis) stuecke.push({ von, bis, f: new Set(f), marke: false }); };
  const marke = (von, bis) => stuecke.push({ von, bis, f: new Set(), marke: true });
  let pos = 0;
  for (const m of zeile.matchAll(/`[^`]+`|\*+|\++|=+/g)) {
    let von = m.index;
    const bis = von + m[0].length, z = m[0][0], n = bis - von;
    text(pos, von);
    pos = bis;
    if (z === "`") { marke(von, von + 1); text(von + 1, bis - 1, ["c"]); marke(bis - 1, bis); continue; }
    if (n > 3 || (FORMAT_DOPPELT[z] && n !== 2)) { text(von, bis); continue; }
    const davor = zeile[von - 1] || "", danach = zeile[bis] || "", frei = z === "*" && n >= 2;  // ** auch mitten im Wort
    const auf = !!danach.trim() && (frei || !wortZeichen(davor)), zu = !!davor.trim() && (frei || !wortZeichen(danach));
    while (zu && von < bis) {
      const arten = offen.map((o) => o.art);
      const art = FORMAT_DOPPELT[z] || [...arten].reverse().find((a) => a === "i" || (a === "b" && bis - von >= 2));
      const breite = FORMAT_DOPPELT[z] ? 2 : art === "i" ? 1 : 2, i = arten.lastIndexOf(art);
      if (i < 0 || offen[i].stueck.bis === von) break;
      const o = offen[i];
      offen.length = i;  // was darüber offen blieb, hat kein Gegenstück und ist gewöhnlicher Text
      o.stueck.marke = true;
      for (const s of stuecke.slice(o.an)) s.f.add(art);
      marke(von, von + breite);
      von += breite;
    }
    while (auf && von < bis) {
      const art = FORMAT_DOPPELT[z] || (bis - von >= 2 ? "b" : "i"), breite = art === "i" ? 1 : 2;
      if (offen.some((o) => o.art === art)) break;
      const s = { von, bis: von + breite, f: new Set(), marke: false };
      stuecke.push(s);
      offen.push({ art, stueck: s, an: stuecke.length });
      von += breite;
    }
    text(von, bis);
  }
  text(pos, zeile.length);
  return stuecke;
}

const ohneFormat = (zeile) => (/[*+=`]/.test(zeile) ? zerlegen(zeile).filter((s) => !s.marke).map((s) => zeile.slice(s.von, s.bis)).join("") : zeile);

/** Für die Lesansicht */
function formatHtml(zeile) {
  const stapel = [];
  let aus = "";
  for (const s of zerlegen(zeile)) {
    if (s.marke) continue;
    while (stapel.some((a) => !s.f.has(a))) aus += `</${FORMAT_HTML[stapel.pop()]}>`;
    for (const a of "bihuc") if (s.f.has(a) && !stapel.includes(a)) { aus += `<${FORMAT_HTML[a]}>`; stapel.push(a); }
    aus += esc(zeile.slice(s.von, s.bis));
  }
  while (stapel.length) aus += `</${FORMAT_HTML[stapel.pop()]}>`;
  return aus;
}

const EBENE = new Map();
/** Für die Ebene hinter dem Textfeld: jedes Zeichen bleibt, die Auszeichnung selbst ist blass */
function formatEbene(zeile, stellen = []) {  // stellen: [[von, bis)] mit einer Notiz, sie bekommen eine gepunktete Linie
  if (stellen.length) return formatEbeneBauen(zeile, stellen);
  let html = EBENE.get(zeile);
  if (html === undefined) {  // bei jedem Tastendruck ändert sich nur eine Zeile
    if (EBENE.size > 5000) EBENE.clear();
    EBENE.set(zeile, html = /[*+=`]/.test(zeile) ? formatEbeneBauen(zeile, stellen) : esc(zeile));
  }
  return html;
}
function formatEbeneBauen(zeile, stellen) {
  const grenzen = [...new Set(stellen.flat())].sort((a, b) => a - b);
  let aus = "";
  for (const s of zerlegen(zeile)) {
    for (let von = s.von; von < s.bis;) {
      const bis = grenzen.find((g) => g > von && g < s.bis) || s.bis;
      const k = [s.marke ? "fm" : "", ...[...s.f].map((a) => "f-" + a), stellen.some(([a, b]) => von >= a && bis <= b) ? "n-st" : ""].filter(Boolean).join(" ");
      const t = esc(zeile.slice(von, bis));
      aus += k ? `<span class="${k}">${t}</span>` : t;
      von = bis;
    }
  }
  return aus;
}

// ------------------------------------------------------------ An- und ausschalten
// Was am Zeilenanfang etwas bedeutet, bleibt davor stehen: „OFF:“, Listenpunkte, Überschriften
const ZEILENKOPF = /^\s*(?:(?:[-*]|\d+\.|>|#{1,6})\s+)?(?:\**(?:O-TON|[A-ZÄÖÜ][A-ZÄÖÜ\-]+)\**\s*:\**\s*)?/;

/** Eine Zeile als Zeichen ohne Auszeichnung mit ihren Formaten, dazu wo jedes im Original stand */
function formatLesen(zeile) {
  const zeichen = [];
  for (const s of zerlegen(zeile)) if (!s.marke) for (let i = s.von; i < s.bis; i++) zeichen.push({ z: zeile[i], f: new Set(s.f), i });
  return zeichen;
}

function formatSchreiben(zeichen) {
  // Ränder jedes Formats dürfen nicht auf Leerzeichen fallen
  for (const a of Object.keys(FORMATE)) {
    for (let i = 0; i < zeichen.length;) {
      if (!zeichen[i].f.has(a)) { i++; continue; }
      let j = i;
      while (j < zeichen.length && zeichen[j].f.has(a)) j++;
      for (let k = i; k < j && !zeichen[k].z.trim(); k++) zeichen[k].f.delete(a);
      for (let k = j - 1; k >= i && !zeichen[k].z.trim(); k--) zeichen[k].f.delete(a);
      i = j;
    }
  }
  const bisWo = (a, i) => { while (i < zeichen.length && zeichen[i].f.has(a)) i++; return i; };
  const stapel = [];
  let aus = "", code = false, luft = "";
  const orte = [];
  zeichen.forEach((c, i) => {
    const leer = !c.z.trim();
    const weg = stapel.findIndex((a) => !c.f.has(a));
    if (weg >= 0) while (stapel.length > weg) aus += FORMATE[stapel.pop()];
    if (code && !c.f.has("c")) { aus += "`"; code = false; }
    if (!leer || c.f.has("c")) {
      for (const a of Object.keys(FORMATE).filter((x) => c.f.has(x) && !stapel.includes(x)).sort((x, y) => bisWo(y, i) - bisWo(x, i))) {
        aus += FORMATE[a]; stapel.push(a);
      }
      if (c.f.has("c") && !code) { aus += "`"; code = true; }
    }
    orte.push(aus.length);
    aus += c.z;
  });
  if (code) aus += "`";
  while (stapel.length) aus += FORMATE[stapel.pop()];
  return { text: aus, orte };
}
const formatGleich = (a, b) => a.length === b.length && a.every((c, i) => c.z === b[i].z && (!c.z.trim() || (c.f.size === b[i].f.size && [...c.f].every((x) => b[i].f.has(x)))));

/** Schaltet ein Format in text[von, bis) um. Liefert {text, von, bis} oder {fehler}. */
function formatUmschalten(text, von, bis, art) {
  // Grenzt die Auswahl an ein Satzzeichen, geht es manchmal nur mit dem ganzen Stück bis zum nächsten Leerzeichen
  const r = formatVersuchen(text, von, bis, art, (z) => wortZeichen(z));
  return r.nochmal ? formatVersuchen(text, von, bis, art, (z) => !!z && !!z.trim()) : r;
}
function formatVersuchen(text, von, bis, art, gehoertZum) {
  const zeilen = text.split("\n"), teile = [];
  let ab = 0;
  zeilen.forEach((z, nr) => {
    const a = Math.max(von, ab) - ab, b = Math.min(bis, ab + z.length) - ab;
    if (a < b && !/^\s*:::/.test(z)) {
      const zeichen = formatLesen(z), kopf = ZEILENKOPF.exec(z)[0].length;
      let i = zeichen.findIndex((c) => c.i >= Math.max(a, kopf)), j = zeichen.length;
      while (j > 0 && zeichen[j - 1].i >= b) j--;
      while (i >= 0 && i < j && !zeichen[i].z.trim()) i++;
      while (j > i && !zeichen[j - 1].z.trim()) j--;
      if (i >= 0 && i < j) {  // immer ganze Wörter: Mitten im Wort wären *, ++ und == nicht eindeutig
        while (i > 0 && zeichen[i - 1].i >= kopf && gehoertZum(zeichen[i].z) && gehoertZum(zeichen[i - 1].z)) i--;
        while (j < zeichen.length && gehoertZum(zeichen[j - 1].z) && gehoertZum(zeichen[j].z)) j++;
        teile.push({ nr, zeichen, i, j });
      }
    }
    ab += z.length + 1;
  });
  if (!teile.length) return { fehler: "Bitte erst Text markieren." };
  const weg = teile.every((t) => t.zeichen.slice(t.i, t.j).every((c) => !c.z.trim() || c.f.has(art) || c.f.has("c")));
  let neuVon = null, neuBis = null;
  for (const t of teile) {
    for (const c of t.zeichen.slice(t.i, t.j)) if (weg) c.f.delete(art); else if (!c.f.has("c")) c.f.add(art);
    // Leerzeichen zwischen zwei gleich ausgezeichneten Wörtern gehören dazu
    if (!weg) for (const [k, s] of [[t.i, -1], [t.j - 1, 1]]) {
      let n = k + s;
      while (t.zeichen[n] && !t.zeichen[n].z.trim()) n += s;
      if (t.zeichen[n] && t.zeichen[n].f.has(art)) for (let x = k + s; x !== n; x += s) t.zeichen[x].f.add(art);
    }
    const r = formatSchreiben(t.zeichen);
    if (!formatGleich(formatLesen(r.text), t.zeichen)) return { nochmal: true, fehler: "Diese Formate lassen sich hier nicht verbinden." };
    t.neu = r;
    zeilen[t.nr] = r.text;
  }
  ab = 0;
  zeilen.forEach((z, nr) => {
    const t = teile.find((x) => x.nr === nr);
    if (t) { neuVon ??= ab + t.neu.orte[t.i]; neuBis = ab + t.neu.orte[t.j - 1] + 1; }
    ab += z.length + 1;
  });
  return { text: zeilen.join("\n"), von: neuVon, bis: neuBis };
}
