/* Schnittpult – Frontend ohne Build-Schritt. */
"use strict";

// ------------------------------------------------------------ Zustand
const S = {
  konfig: null,
  kapitel: [],
  akt: null,            // Dateiname des offenen Kapitels
  version: "",          // Dateiversion des offenen Kapitels
  gespeicherterText: "",
  szenen: [],           // geparste Szenen des Kapitels
  status: {},           // Szenen-ID -> {status, clips}
  aktSzene: null,       // ID
  daten: null,          // Szenendaten (JSON) der aktiven Szene
  modus: "edit",
  offenePlayer: new Set(),
};

const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => [...el.querySelectorAll(s)];
const esc = (t) => String(t ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const neueId = (p = "c") => p + Date.now().toString(36) + Math.random().toString(36).slice(2, 6);

const editor = $("#editor");
const hintergrund = $("#hintergrund");
const lesen = $("#lesen");
const panel = $("#szenenpanel");

// ------------------------------------------------------------ Hilfen
let verlassen = false;  // Seite wird mit Zustimmung verworfen: nichts mehr schreiben, es könnte das nächste Projekt treffen
async function api(methode, url, koerper) {
  if (verlassen && methode !== "GET") throw new Error("Die Seite wird gerade verlassen.");
  const opt = { method: methode, headers: {} };
  if (koerper !== undefined) {
    opt.headers["Content-Type"] = "application/json";
    opt.body = JSON.stringify(koerper);
  }
  const r = await fetch(url, opt);
  let daten = null;
  try { daten = await r.json(); } catch { /* kein JSON */ }
  if (!r.ok) {
    const e = new Error((daten && daten.fehler) || `Fehler ${r.status}`);
    e.status = r.status; e.daten = daten;
    throw e;
  }
  return daten;
}

let toastTimer;
function toast(text, fehler = false) {
  const t = $("#toast");
  t.textContent = text;
  t.className = fehler ? "fehler" : "";
  t.hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => (t.hidden = true), fehler ? 6000 : 2500);
}
function toastMitKnopf(text, knopf, tu) {
  toast(text + " ·");
  const b = document.createElement("button");
  b.textContent = knopf;
  b.addEventListener("click", tu, { once: true });
  $("#toast").append(b);
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => ($("#toast").hidden = true), 10000);
}

function dialog(titel, inhaltHtml, knoepfe = [["ok", "OK", "primaer"]], vorbereiten) {
  const d = $("#dialog");
  const f = $("#dialog-inhalt");
  f.innerHTML = `<h2>${esc(titel)}</h2><div class="dialog-rumpf">${inhaltHtml}</div>
    <div class="dialog-knoepfe">${knoepfe.map(([w, t, k]) => `<button value="${w}" class="${k || ""}">${esc(t)}</button>`).join("")}</div>`;
  if (vorbereiten) vorbereiten(f);
  return new Promise((res) => {
    let fertig = false;
    const ende = (wert) => { if (!fertig) { fertig = true; res({ wert, form: f }); } };
    // Ein Klick zählt sofort. Das close-Ereignis kommt erst später; wer währenddessen schließt (Fenster zu),
    // muss schon wissen, was gewählt wurde, z. B. dass ein Einfüge-Auftrag unterwegs ist.
    f.querySelectorAll(".dialog-knoepfe button").forEach((b) => b.addEventListener("click", (ev) => {
      if (!f.checkValidity()) return;  // dann zeigt der Browser, was fehlt, und der Dialog bleibt offen
      ev.preventDefault();
      d.close(b.value);
      ende(b.value);
    }));
    // Esc. Ein verspätetes close-Ereignis, während schon der nächste Dialog offen ist, gilt nicht.
    d.onclose = () => { if (!d.open) ende(d.returnValue); };
    d.returnValue = "";
    d.showModal();
    const erstes = f.querySelector("input, select, textarea");
    if (erstes) erstes.focus();
  });
}

async function eingabe(titel, text, vorgabe = "") {
  const { wert, form } = await dialog(titel,
    `<p>${esc(text)}</p><input type="text" name="w" value="${esc(vorgabe)}" style="width:100%">`,
    [["abbrechen", "Abbrechen"], ["ok", "OK", "primaer"]]);
  return wert === "ok" ? form.w.value.trim() : null;
}

function tc(sek) {
  if (sek == null || sek === "" || isNaN(sek)) return "";
  sek = Number(sek);
  const h = Math.floor(sek / 3600), m = Math.floor((sek % 3600) / 60), s = sek % 60;
  const ss = s.toFixed(2).padStart(5, "0");
  return (h ? h + ":" + String(m).padStart(2, "0") : String(m).padStart(2, "0")) + ":" + ss;
}
function tcLesen(t) {
  t = String(t || "").trim().replace(",", ".");
  if (!t) return null;
  const teile = t.split(":").map(Number);
  if (teile.some(isNaN)) return null;
  return teile.reduce((a, b) => a * 60 + b, 0);
}
function dauerText(sek) {
  sek = Math.round(sek || 0);
  const h = Math.floor(sek / 3600), m = Math.floor((sek % 3600) / 60), s = sek % 60;
  return h ? `${h}:${String(m).padStart(2, "0")}:${String(s).padStart(2, "0")}` : `${m}:${String(s).padStart(2, "0")}`;
}
function statusInfo(id) {
  return (S.konfig.status.find((s) => s.id === id)) || { id, name: id, farbe: "#999" };
}
function farbe(sid) { return statusInfo((S.status[sid] || {}).status || "geplant").farbe; }
const endung = (p) => (p.match(/\.([^.\/]+)$/) || [, ""])[1].toLowerCase();
const istAudio = (p) => ["mp3", "wav", "m4a", "aac", "ogg", "flac", "opus"].includes(endung(p));
const istBild = (p) => ["jpg", "jpeg", "png", "gif", "webp", "tif", "tiff"].includes(endung(p));
const mediaUrl = (p) => "/media?p=" + encodeURIComponent(p);
const proxyUrl = (p) => "/proxy?p=" + encodeURIComponent(p);
const vorschauUrl = (p) => "/vorschau?p=" + encodeURIComponent(p);
const dateiname = (p) => p.split("/").pop();

// ------------------------------------------------------------ Skript-Parser (wie im Server)
const SZENE_START = /^:::\s*szene\s+([A-Za-z0-9][A-Za-z0-9_\-]*)\s*(?:"([^"]*)")?\s*(.*)$/i;
const SZENE_ENDE = /^:::\s*$/;
const GESPROCHEN = /^\s*(?:[-*>]\s*)?\**\s*(OFF|O-TON|SPRECHER|INTERVIEW)\s*\**\s*:/i;

function dauerAttr(rest) {
  const m = /dauer\s*=\s*([0-9:.,]+)\s*(s|sek|min|m)?/i.exec(rest || "");
  if (!m) return null;
  const w = m[1].replace(",", ".");
  let s = w.includes(":") ? w.split(":").map(Number).reduce((a, b) => a * 60 + b, 0) : Number(w);
  if (m[2] && /^m/i.test(m[2])) s *= 60;
  return isNaN(s) ? null : s;
}

const WOERTER = new Map();  // Zeile -> Wörter, damit beim Tippen nur die geänderte Zeile gezählt wird
function woerterDer(z) {
  let n = WOERTER.get(z);
  if (n === undefined) {
    if (WOERTER.size > 5000) WOERTER.clear();
    WOERTER.set(z, n = (ohneFormat(z.replace(GESPROCHEN, "")).match(/[\p{L}\p{N}_]+/gu) || []).length);
  }
  return n;
}
function szenenParsen(text) {
  const wpm = Number(S.konfig.woerter_pro_minute) || 130;
  const zeilen = text.split("\n");
  const aus = [];
  let akt = null, inhalt = [];
  const ab = (ende) => {
    if (!akt) return;
    const gespr = inhalt.filter((z) => GESPROCHEN.test(z));
    const basis = gespr.length ? gespr : inhalt;
    const w = basis.reduce((n, z) => n + woerterDer(z), 0);
    akt.ende = ende;
    akt.dauer = akt.dauerFest != null ? akt.dauerFest : (w / wpm) * 60;
    aus.push(akt);
  };
  zeilen.forEach((z, i) => {
    const t = z.trim();
    const m = SZENE_START.exec(t);
    if (m) {
      ab(i - 1);
      akt = { id: m[1], titel: m[2] || "", start: i, dauerFest: dauerAttr(m[3]) };
      inhalt = [];
    } else if (SZENE_ENDE.test(t) && akt) {
      ab(i); akt = null; inhalt = [];
    } else if (akt) inhalt.push(z);
  });
  ab(zeilen.length - 1);
  return aus;
}

// ------------------------------------------------------------ Mini-Markdown (Lesansicht)
const inline = formatHtml;

function markdown(text) {
  const aus = [];
  let absatz = [], liste = null;
  const flush = () => {
    if (absatz.length) {
      aus.push("<p>" + absatz.map((z) => (GESPROCHEN.test(z) ? `<span class="off">${inline(z)}</span>` : inline(z))).join("<br>") + "</p>");
      absatz = [];
    }
    if (liste) { aus.push(`<${liste.art}>` + liste.e.map((x) => `<li>${inline(x)}</li>`).join("") + `</${liste.art}>`); liste = null; }
  };
  const info = Object.fromEntries(S.szenen.map((s) => [s.id, s]));
  text.split("\n").forEach((z, i) => {
    const s = z.trim();
    const m = SZENE_START.exec(s);
    if (m) {
      flush();
      const sid = m[1], st = statusInfo((S.status[sid] || {}).status || "geplant");
      const n = (S.status[sid] || {}).clips || 0;
      aus.push(`<section class="szene" data-sid="${esc(sid)}" data-zeile="${i}" style="--f:${st.farbe}">
        <div class="szene-kopf"><b>${esc(sid)}</b><span>${esc(m[2] || "")}</span><span class="pille">${esc(st.name)}</span>
        <span>≈ ${dauerText(info[sid] ? info[sid].dauer : 0)}</span><span>🎞 ${n}</span></div>`);
      return;
    }
    if (SZENE_ENDE.test(s)) { flush(); aus.push("</section>"); return; }
    if (!s) { flush(); return; }
    const h = /^(#{1,6})\s+(.*)$/.exec(s);
    if (h) { flush(); aus.push(`<h${h[1].length}>${inline(h[2])}</h${h[1].length}>`); return; }
    if (s.startsWith(">")) { flush(); aus.push(`<blockquote>${inline(s.replace(/^>\s?/, ""))}</blockquote>`); return; }
    if (/^---+$/.test(s)) { flush(); aus.push("<hr>"); return; }
    const l = /^([-*]|\d+\.)\s+(.*)$/.exec(s);
    if (l) {
      const art = /\d/.test(l[1][0]) ? "ol" : "ul";
      if (absatz.length || (liste && liste.art !== art)) flush();
      if (!liste) liste = { art, e: [] };
      liste.e.push(l[2]);
      return;
    }
    if (liste) flush();
    absatz.push(s);
  });
  flush();
  return aus.join("\n");
}

// ------------------------------------------------------------ Start
async function start() {
  schriftPruefen();
  const p = await api("GET", "/api/projekt");
  S.konfig = p.konfig;
  S.kapitel = p.kapitel;
  S.projektVersion = p.version;
  $("#projekttitel").textContent = "· " + (S.konfig.titel || "");
  document.title = "Schnittpult – " + (S.konfig.titel || "");
  S.status = await api("GET", "/api/szenen");
  L.lage = await api("GET", "/api/live?nr=0");
  L.an = L.lage.an;
  L.hinweisNr = L.lage.nr;
  kapitelListeZeichnen();
  const merk = localStorage.getItem("schnittpult.kapitel");
  const erstes = S.kapitel.find((k) => k.datei === merk) || S.kapitel[0];
  if (erstes) await kapitelOeffnen(erstes.datei);
  const breite = localStorage.getItem("schnittpult.breite");
  if (breite) document.documentElement.style.setProperty("--links-breite", breite);
  liveStarten();
  papierkorbHolen();
  einfuegenPruefen();  // nach dem Neuladen: was der Server inzwischen kopiert hat
}

// ------------------------------------------------------------ Kapitel
const MEHR = '<button class="mehr" tabindex="-1" title="Befehle (wie Rechtsklick)" aria-label="Befehle">⋯</button>';
function kapitelListeZeichnen() {
  setzen($("#kapitelliste"), S.kapitel.map((k, i) =>
    `<li tabindex="0" data-datei="${esc(k.datei)}" class="${k.datei === S.akt ? "aktiv" : ""}" title="${esc(k.datei)}">
      <span class="nr">${i + 1}</span><span class="t">${esc(k.titel)}</span>${MEHR}${werHier("kapitel", k.datei)}</li>`).join(""));
}

$("#kapitelliste").addEventListener("click", async (e) => {
  const li = e.target.closest("li");
  if (li) { zeigeAnsicht("skript"); await kapitelOeffnen(li.dataset.datei); }
});

let oeffnenNr = 0;
async function kapitelOeffnen(datei, szeneId) {
  const nr = ++oeffnenNr;
  const anfang = () => {
    const ziel = szeneId && S.szenen.find((s) => s.id === szeneId);
    if (ziel) springeZuSzene(ziel.id);
    else if (S.szenen[0]) szeneWaehlen(S.szenen[0].id);
    else szeneWaehlen(null);
  };
  if (S.akt) await kapitelVerlassen();
  if (datei === S.akt && (L.an || kapitelOffen())) {  // ist schon offen und aktuell
    if (!szeneId) editor.scrollTop = 0;
    return anfang();
  }
  // Was ab hier getippt würde, ginge beim Einsetzen des neuen Textes verloren
  editor.readOnly = true;
  try {
    let k;
    try { k = await api("GET", "/api/kapitel/" + encodeURIComponent(datei)); } catch (e) { return toast(e.message, true); }
    if (S.akt && S.akt !== datei) await kapitelVerlassen();  // zwischen dem ersten Speichern und der Sperre getippt
    if (nr !== oeffnenNr) return;
    if (!L.an && S.akt !== datei && kapitelOffen()) {  // nicht gespeichert, und ohne Live-Abgleich gibt es keinen Entwurf
      kapitelListeZeichnen();
      toast("Speichern fehlgeschlagen. Das Kapitel bleibt offen, damit dein Text nicht verloren geht.", true);
      return false;
    }
    if (!L.an && S.akt !== datei) {  // dasselbe für die offene Szene
      await szeneSpeichern();
      if (nr !== oeffnenNr) return;
      if (szeneHalten()) { kapitelListeZeichnen(); return false; }
    }
    kapitelEinsetzen(k);
  } finally {
    if (nr === oeffnenNr) editor.readOnly = !S.akt;
  }
  anfang();
  hierMelden();
}

function kapitelEinsetzen(k) {
  clearTimeout(speicherTimer);
  S.akt = k.datei;
  S.version = k.version;
  S.gespeicherterText = k.text;
  editor.value = k.text;
  editor.scrollTop = 0;
  L.konflikt = L.geparkt = null; L.weg = false;
  verlaufNeu();
  localStorage.setItem("schnittpult.kapitel", k.datei);
  kapitelListeZeichnen();
  leistenZeichnen();
  textGeaendert(true);
  speicherAnzeige("gespeichert");
  const da = L.an && L.lage.kapitel.find((x) => x.datei === k.datei);
  if (da && da.version !== k.version) reihe("kapitel", () => kapitelAbgleichen());
}

$("#neues-kapitel").addEventListener("click", async () => {
  const titel = await eingabe("Neues Kapitel", "Wie soll das Kapitel heißen?", "");
  if (!titel) return;
  const nr = String(S.kapitel.length + 1).padStart(2, "0");
  const slug = titel.toLowerCase().replace(/ä/g, "ae").replace(/ö/g, "oe").replace(/ü/g, "ue").replace(/ß/g, "ss")
    .replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "").slice(0, 40) || "kapitel";
  const datei = `${nr}-${slug}.md`;
  try {
    await api("PUT", "/api/kapitel/" + encodeURIComponent(datei), { text: `# ${titel}\n\n`, neu: true });
  } catch (e) { return toast(e.message, true); }
  S.kapitel = (await api("GET", "/api/projekt")).kapitel;
  if ((await kapitelOeffnen(datei)) === false) return;
  toast(`Kapitel „${titel}“ angelegt (${datei})`);
});

// ------------------------------------------------------------ Editor & Hintergrund
let renderTimer, speicherTimer;

function textGeaendert(sofort = false) {
  S.szenen = szenenParsen(editor.value);
  clearTimeout(renderTimer);
  hintergrundZeichnen();  // sofort: Den Text zeigt diese Ebene, das Textfeld selbst ist durchsichtig
  const tu = () => {
    deckungPruefen();
    szenenListeZeichnen();
    if (S.modus === "lesen") lesenZeichnen();
    $("#kapitelinfo").textContent = `${S.szenen.length} Szenen · ≈ ${dauerText(S.szenen.reduce((a, s) => a + s.dauer, 0))} min`;
  };
  if (sofort) tu(); else renderTimer = setTimeout(tu, 120);
}

/** Zeichnet den Text hinter dem durchsichtigen Textfeld, Zeichen für Zeichen deckungsgleich. Bei jedem Tastendruck,
    deshalb werden nur die Blöcke (Szenen und der Text dazwischen) ersetzt, die sich geändert haben. */
function hintergrundZeichnen() {
  const zeilen = editor.value.split("\n");
  const start = new Map(S.szenen.map((s) => [s.start, s]));
  const bloecke = [], stellen = stellenZeilen(zeilen);
  let html = "", offen = null;
  const fertig = () => { if (html) bloecke.push(html + "</div>"); html = ""; offen = null; };
  zeilen.forEach((z, i) => {
    const s = start.get(i);
    if (s) {
      fertig();
      offen = s;
      html = `<div class="sz${s.id === S.aktSzene ? " aktiv" : ""}" data-sid="${esc(s.id)}" style="--f:${farbe(s.id)}"><span class="kopfzeile">${esc(z)}</span>\n`;
    } else html = (html || "<div>") + formatEbene(z, stellen.get(i)) + "\n";
    if (offen && i === offen.ende) fertig();
  });
  fertig();
  const alt = hintergrund.bloecke && hintergrund.childElementCount === hintergrund.bloecke.length ? hintergrund.bloecke : [];
  if (!alt.length) hintergrund.replaceChildren();
  const n = Math.min(alt.length, bloecke.length);
  let v = 0, h = 0;
  while (v < n && alt[v] === bloecke[v]) v++;
  while (h < n - v && alt[alt.length - 1 - h] === bloecke[bloecke.length - 1 - h]) h++;
  const weg = [...hintergrund.children].slice(v, alt.length - h), danach = hintergrund.children[alt.length - h] || null;
  weg.forEach((e) => e.remove());
  const t = document.createElement("template");
  t.innerHTML = bloecke.slice(v, bloecke.length - h).join("");
  hintergrund.insertBefore(t.content, danach);
  hintergrund.bloecke = bloecke;
  hintergrund.style.width = editor.clientWidth + "px";
  hintergrund.scrollTop = editor.scrollTop;
}

/** Brechen Textfeld und Ebene verschieden um, stünde der Cursor neben dem Text. Dann lieber nur Farbe als fette Schrift. */
function deckungPruefen() {
  if (!editor.clientHeight || Math.abs(editor.scrollHeight - hintergrund.scrollHeight) <= 2) return;
  document.body.classList.add("format-nur-farbe");
  hintergrund.scrollTop = editor.scrollTop;
}
/** Manche Schriften machen fette oder kursive Zeichen breiter. Dort wird von vornherein nur farbig ausgezeichnet. */
function schriftPruefen() {
  const p = document.createElement("div");
  p.innerHTML = ["", "f-b", "f-i", "f-b f-i"].map((k) => `<span class="${k}" style="position:absolute;visibility:hidden;white-space:pre">${"Die Größe übermäßig, 0123 iIlW".repeat(8)}</span>`).join("");
  hintergrund.append(p);
  const b = [...p.children].map((s) => s.getBoundingClientRect().width);
  p.remove();
  document.body.classList.toggle("format-nur-farbe", b.some((x) => Math.abs(x - b[0]) > 0.6));
}

function notizZahl(sid) {
  const n = (S.status[sid] || {}).notizen;
  return n ? `<span class="notizzahl" title="${n} offene ${n === 1 ? "Notiz" : "Notizen"}">${n}</span>` : "";
}
function szenenListeZeichnen() {
  setzen($("#szenenliste"), S.szenen.map((s) =>
    `<li tabindex="0" data-sid="${esc(s.id)}" data-start="${s.start}" class="${s.id === S.aktSzene ? "aktiv" : ""}" title="${esc(s.titel)}">
      <span class="punkt" style="--f:${farbe(s.id)}"></span><span class="nr">${esc(s.id)}</span><span class="t">${esc(s.titel)}</span>${notizZahl(s.id)}${MEHR}${werHier("szene", s.id)}</li>`).join("")
    || `<li class="leise" style="cursor:default;color:var(--leise)">Noch keine Szenen</li>`);
}

$("#szenenliste").addEventListener("click", (e) => {
  const li = e.target.closest("li[data-sid]");
  if (li) springeZuSzene(li.dataset.sid);
});

function kapitelPlanen(pause) {
  clearTimeout(speicherTimer);
  speicherTimer = setTimeout(kapitelSpeichern, pause ?? (L.an ? speicherPause("kapitel") : 1500));
}
function editorGeaendert() {
  textGeaendert();
  speicherAnzeige(L.konflikt ? "Überschneidung" : "ungespeichert", L.konflikt ? "fehler" : "");
  kapitelPlanen();
  if (L.an) entwurfPlanen();
  hierMelden(true);
}
editor.addEventListener("input", (e) => {
  if (/^history/.test(e.inputType || "")) {  // eingebautes Rückgängig aus einem anderen Feld darf den Editor nicht treffen
    const oben = editor.scrollTop;
    editor.value = verlauf.text;
    editor.scrollTop = oben;
    return;
  }
  verlaufMerken(e.inputType);
  editorGeaendert();
  setTimeout(szeneAmCursor, 130);
});
editor.addEventListener("beforeinput", (e) => {
  if (!/^history/.test(e.inputType)) return;
  e.preventDefault();
  if (!verlauf.anderesFeld) verlaufSchritt(e.inputType === "historyUndo");
});
document.addEventListener("keydown", (e) => {
  const t = e.key.toLowerCase();
  if (!(e.ctrlKey || e.metaKey) || e.altKey || (t !== "z" && t !== "y")) return;
  e.preventDefault();
  rueckgaengig(t === "y" || e.shiftKey);
});
editor.addEventListener("scroll", () => {
  hintergrund.scrollTop = editor.scrollTop;
  if (S.modus === "edit") szeneAmScroll();
});
["click", "keyup"].forEach((ev) => editor.addEventListener(ev, (e) => {
  if (e.type === "keyup" && !/Arrow|Page|Home|End|Enter/.test(e.key)) return;
  szeneAmCursor();
}));
new ResizeObserver(() => { hintergrund.style.width = editor.clientWidth + "px"; }).observe(editor);

function zeileAmCursor() { return editor.value.slice(0, editor.selectionStart).split("\n").length - 1; }
function szeneBeiZeile(z) {
  let treffer = null;
  for (const s of S.szenen) if (s.start <= z) treffer = s;
  return treffer && z <= treffer.ende ? treffer : null;
}

function szeneAmCursor() {
  const s = szeneBeiZeile(zeileAmCursor());
  if (s && s.id !== S.aktSzene) szeneFolgen(s.id);
}

function szeneAmScroll() {
  if (performance.now() < N.zeigt) return;
  const blk = $$(".sz", hintergrund);
  if (!blk.length) return;
  const oben = editor.scrollTop, unten = oben + editor.clientHeight;
  // Szene unter dem Cursor bevorzugen, solange sie sichtbar ist
  const cs = szeneBeiZeile(zeileAmCursor());
  if (cs && document.activeElement === editor) {
    const d = blk.find((b) => b.dataset.sid === cs.id);
    if (d && d.offsetTop < unten && d.offsetTop + d.offsetHeight > oben) {
      if (cs.id !== S.aktSzene) szeneFolgen(cs.id);
      return;
    }
  }
  const y = oben + editor.clientHeight * 0.3;
  let treffer = blk[0];
  for (const b of blk) if (b.offsetTop <= y) treffer = b;
  if (treffer.dataset.sid !== S.aktSzene) szeneFolgen(treffer.dataset.sid);
}

function springeZuSzene(sid) {
  if (!S.szenen.some((x) => x.id === sid)) return;
  szeneWaehlen(sid);
  ansichtZuSzene(sid);
}
/** Nur Cursor und Bildausschnitt, das Panel folgt danach */
function ansichtZuSzene(sid) {
  const s = S.szenen.find((x) => x.id === sid);
  if (!s) return;
  if (S.modus === "edit") {
    const pos = editor.value.split("\n").slice(0, s.start + 1).join("\n").length + 1;
    editor.focus({ preventScroll: true });
    editor.setSelectionRange(Math.min(pos, editor.value.length), Math.min(pos, editor.value.length));
    const d = $(`.sz[data-sid="${CSS.escape(sid)}"]`, hintergrund);
    if (d) editor.scrollTop = Math.max(0, d.offsetTop - 30);
  } else {
    const sec = $(`.szene[data-sid="${CSS.escape(sid)}"]`, lesen);
    if (sec) lesen.scrollTop = sec.offsetTop - 20;
  }
}

function kapitelSpeichern() {
  clearTimeout(speicherTimer);
  return kapitelOffen() || L.konflikt ? reihe("kapitel", kapitelSichern) : ketten.kapitel;
}

async function kapitelSichern() {
  for (let i = 0; i < 10; i++) {
    if (L.weg || !(kapitelOffen() || L.konflikt)) return;
    if (L.konflikt && !(await kapitelAbgleichen())) return;
    if (!kapitelOffen()) return;
    const text = editor.value, datei = S.akt;
    speicherAnzeige("speichert …");
    try {
      const r = await api("PUT", "/api/kapitel/" + encodeURIComponent(datei), { text, version: S.version });
      geschrieben("kapitel");
      if (S.akt !== datei) return;
      S.version = r.version;
      S.gespeicherterText = text;
      L.geparkt = null;
      speicherAnzeige(editor.value === text ? "gespeichert" : "ungespeichert");
      if (editor.value !== text) { kapitelPlanen(); if (L.an) entwurfPlanen(); }
      const k = S.kapitel.find((x) => x.datei === datei);
      const h = /^# (.+)$/m.exec(text);
      if (k && h && k.titel !== ohneFormat(h[1].trim())) { k.titel = ohneFormat(h[1].trim()); kapitelListeZeichnen(); }
      return;
    } catch (e) {
      if (e.status === 409 && L.an && e.daten) {
        if (await kapitelAbgleichen()) continue;
        if (!L.konflikt) speicherAnzeige("ungespeichert");
        return;
      }
      if (e.status !== 409 || !e.daten || !e.daten.konflikt) {
        speicherAnzeige("Speichern fehlgeschlagen", "fehler");
        toast("Speichern fehlgeschlagen: " + e.message, true);
        if (L.an) kapitelPlanen(5000);
        return;
      }
      speicherAnzeige("Konflikt!", "fehler");
      const { wert } = await dialog("Datei wurde woanders geändert",
        `<p>Das Kapitel <b>${esc(S.akt)}</b> wurde inzwischen außerhalb des Schnittpults geändert
         (z. B. durch eine andere Person über den geteilten Ordner).</p>
         <p>Was soll passieren?</p>`,
        [["laden", "Fremde Version laden (meine Änderungen verwerfen)"], ["meins", "Meine Version behalten", "primaer"]]);
      S.version = e.daten.version;
      if (wert === "meins") continue;
      S.gespeicherterText = e.daten.text;
      editor.value = e.daten.text;
      verlaufNeu();
      textGeaendert(true);
      speicherAnzeige("gespeichert");
      return;
    }
  }
}

function speicherAnzeige(text, klasse) {
  const el = $("#speicherstatus");
  el.textContent = text === "gespeichert" ? "✓ gespeichert" : text === "ungespeichert" ? "● ungespeichert" : text;
  el.className = "speicherstatus " + (klasse || (text === "ungespeichert" ? "ungespeichert" : ""));
}

document.addEventListener("keydown", (e) => {
  if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "s") {
    e.preventDefault();
    vonHandSpeichern();
  }
});
async function vonHandSpeichern() {
  await kapitelSpeichern(); await szeneSpeichern();
  if (L.konflikt) return kapitelEntscheiden();
  if (L.szeneKonflikt) return szeneEntscheiden();
}
window.addEventListener("beforeunload", (e) => {
  if (verlassen) return;
  if ((kapitelOffen() && L.geparkt !== editor.value) || (szeneOffen && !(S.daten && L.szeneGeparkt === szenenKern(S.daten)))) { kapitelSpeichern(); szeneSpeichern(); e.preventDefault(); }
});

$("#szene-einfuegen").addEventListener("click", async () => {
  if (editor.readOnly) return toast("Erst muss ein Kapitel geladen sein.", true);
  if (S.modus !== "edit") modusSetzen("edit");
  let id;  // vergibt der Datenteil: Er kennt auch Kennungen im Papierkorb und Daten ohne Text
  try { id = (await api("POST", "/api/szenen-id", { ids: S.szenen.map((s) => s.id) })).id; } catch (e) { return toast(e.message, true); }
  // an Zeilenanfang nach der aktuellen Szene einfügen
  const z = zeileAmCursor();
  const drin = szeneBeiZeile(z);
  const zeilen = editor.value.split("\n");
  const ziel = drin ? drin.ende + 1 : z;
  const pos = zeilen.slice(0, ziel).join("\n").length + (ziel > 0 ? 1 : 0);
  const block = `\n::: szene ${id} "Neue Szene"\nBILD: \nOFF: \n:::\n`;
  if (editor.readOnly) return;
  editor.focus();
  editor.setSelectionRange(pos, pos);
  if (!document.execCommand("insertText", false, block)) editor.setRangeText(block, pos, pos, "end");
  const cursor = pos + block.indexOf("BILD: ") + 6;
  editor.setSelectionRange(cursor, cursor);
  editor.dispatchEvent(new Event("input"));
  kapitelSpeichern();
  toast(`Szene ${id} eingefügt – Titel in Anführungszeichen anpassen.`);
});

// ------------------------------------------------------------ Lesansicht
function modusSetzen(m) {
  S.modus = m;
  $("#modus-edit").classList.toggle("aktiv", m === "edit");
  $("#modus-lesen").classList.toggle("aktiv", m === "lesen");
  $("#editor-rahmen").hidden = m !== "edit";
  lesen.hidden = m !== "lesen";
  $("#szene-einfuegen").disabled = $("#text-mehr").disabled = m !== "edit";
  if (m === "lesen") { lesenZeichnen(); kapitelSpeichern(); }
  else hintergrundZeichnen();
  if (S.aktSzene) requestAnimationFrame(() => springeZuSzene(S.aktSzene));
}
$("#modus-edit").addEventListener("click", () => modusSetzen("edit"));
$("#modus-lesen").addEventListener("click", () => modusSetzen("lesen"));

function lesenZeichnen() {
  const top = lesen.scrollTop;
  lesen.innerHTML = markdown(editor.value);
  lesen.scrollTop = top;
  $$(".szene", lesen).forEach((s) => s.classList.toggle("aktiv", s.dataset.sid === S.aktSzene));
}
lesen.addEventListener("scroll", () => {
  const sek = $$(".szene", lesen);
  if (!sek.length) return;
  const y = lesen.scrollTop + lesen.clientHeight * 0.3;
  let t = sek[0];
  for (const s of sek) if (s.offsetTop <= y) t = s;
  if (t.dataset.sid !== S.aktSzene) szeneFolgen(t.dataset.sid);
});
lesen.addEventListener("click", (e) => {
  const k = e.target.closest(".szene");
  if (k && k.dataset.sid !== S.aktSzene) szeneWaehlen(k.dataset.sid);
});
lesen.addEventListener("dblclick", (e) => {
  const k = e.target.closest(".szene");
  if (k) { S.aktSzene = k.dataset.sid; modusSetzen("edit"); }
});

// ------------------------------------------------------------ Trenner
(() => {
  const t = $("#trenner");
  let zieht = false;
  t.addEventListener("mousedown", (e) => { zieht = true; t.classList.add("zieht"); e.preventDefault(); });
  window.addEventListener("mousemove", (e) => {
    if (!zieht) return;
    const links = $("#links").getBoundingClientRect().left;
    const breite = Math.max(280, Math.min(window.innerWidth - 360, e.clientX - links));
    document.documentElement.style.setProperty("--links-breite", breite + "px");
  });
  window.addEventListener("mouseup", () => {
    if (!zieht) return;
    zieht = false; t.classList.remove("zieht");
    localStorage.setItem("schnittpult.breite", getComputedStyle(document.documentElement).getPropertyValue("--links-breite").trim());
  });
})();

// ------------------------------------------------------------ Szenenpanel
let ladeZaehler = 0, wahlZaehler = 0;
function szeneMarkieren(sid) {
  S.aktSzene = sid;
  hintergrundZeichnen();
  $$(".szene", lesen).forEach((d) => d.classList.toggle("aktiv", d.dataset.sid === sid));
  $$("#szenenliste li").forEach((li) => li.classList.toggle("aktiv", li.dataset.sid === sid));
}
/** Ohne Live-Abgleich gibt es keinen Entwurf: Was sich nicht speichern ließ, bleibt offen. */
const szeneHaengt = () => !L.an && szeneOffen && szeneGescheitert > 0 && !!S.daten;
function szeneHalten() {  // true: nicht wechseln
  if (!szeneHaengt()) return false;
  szeneMarkieren(S.daten.id);
  toast(`Speichern fehlgeschlagen. Szene ${S.daten.id} bleibt offen, damit deine Änderung nicht verloren geht.`, true);
  return true;
}
/** Cursor oder Scrollen ist in einer anderen Szene angekommen. Nach einem Fehler nicht bei jedem Schritt neu versuchen. */
function szeneFolgen(sid) {
  if (szeneOffen && S.daten && (L.szeneWeg || L.verschwunden === S.daten.id)) return;  // darüber wird gerade entschieden
  if (!szeneHaengt() || performance.now() - szeneGescheitert > 5000) szeneWaehlen(sid);
}
async function szeneWaehlen(sid) {
  if (sid === S.aktSzene && S.daten && S.daten.id === sid) return;
  const wunsch = ++wahlZaehler;
  await szeneVerlassen();
  if (wunsch !== wahlZaehler || szeneHalten()) return;
  szeneMarkieren(sid);
  hierMelden();
  S.offenePlayer.clear();
  N.entwurf = null;
  if (!sid) {
    ladeZaehler++;
    S.daten = null;
    panel.innerHTML = `<div class="leer">Dieses Kapitel hat noch keine Szenen.<br>Mit <b>+ Szene</b> eine anlegen oder tippen:<br><code>::: szene S10 "Titel"</code> … <code>:::</code></div>`;
    return;
  }
  const nr = ++ladeZaehler;
  const d = await api("GET", "/api/szene/" + encodeURIComponent(sid));
  if (nr !== ladeZaehler) return;
  while (szeneOffen && S.daten) {  // während des Ladens oder Speicherns noch etwas in der alten Szene geändert
    await szeneVerlassen();
    if (nr !== ladeZaehler || szeneHalten()) return;
  }
  S.daten = d;
  L.szeneKonflikt = L.szeneWeg = L.verschwunden = null;
  leistenZeichnen();
  panelZeichnen();
  if (L.an && ((L.lage.szenen[sid] || {}).version || "") !== d.version) reihe("szene", () => szeneAbgleichen());
}

function aktSzenenInfo() { return S.szenen.find((s) => s.id === S.aktSzene) || { id: S.aktSzene, titel: "", dauer: 0 }; }

let szeneSpeicherTimer = null, szeneOffen = false;  // szeneOffen: es gibt ungespeicherte Änderungen
let szeneUnterwegs = false, szeneGescheitert = 0;  // wird gerade geschrieben; wann das letzte Schreiben fehlschlug, sonst 0
function szenePlanen(pause) {
  clearTimeout(szeneSpeicherTimer);
  szeneSpeicherTimer = setTimeout(szeneSpeichern, pause ?? (L.an ? speicherPause("szene", 700) : 700));
}
function szeneGeaendert(neuZeichnen = false) {
  szeneOffen = true;
  szenePlanen();
  if (L.an) entwurfPlanen();
  hierMelden(true);
  speicherAnzeige(L.szeneKonflikt ? "Überschneidung" : "ungespeichert", L.szeneKonflikt ? "fehler" : "");
  if (neuZeichnen) panelZeichnen();
}
function szeneSpeichern() {
  clearTimeout(szeneSpeicherTimer);
  return szeneOffen && S.daten ? reihe("szene", szeneSichern) : ketten.szene;
}
async function szeneSichern() {
  for (let i = 0; i < 10; i++) {
    if (!szeneOffen || !S.daten || L.szeneWeg) return;
    if (L.szeneKonflikt && !(await szeneAbgleichen())) return;
    if (!szeneOffen || !S.daten) return;
    const d = S.daten;
    szeneOffen = false;
    szeneUnterwegs = true;
    szeneGescheitert = 0;
    try {
      const r = await api("PUT", "/api/szene/" + encodeURIComponent(d.id), d).finally(() => (szeneUnterwegs = false));
      geschrieben("szene");
      d.version = r.version;
      S.status[d.id] = szeneKurz(d);
      if (szeneOffen) { szenePlanen(); if (L.an) entwurfPlanen(); }
      else if (!kapitelOffen()) speicherAnzeige("gespeichert");
      return;
    } catch (e) {
      if (e.daten && e.daten.weg && S.daten === d) {  // jemand hat die Szene gelöscht: fragen statt still neu anlegen
        szeneOffen = true;
        szeneGescheitert = performance.now();
        L.szeneWeg = e.daten.papierkorb;
        speicherAnzeige("Szene gelöscht", "fehler");
        return leistenZeichnen();
      }
      if (e.status === 409 && L.an && S.daten === d) {
        szeneOffen = true;
        if (await szeneAbgleichen()) continue;
        return;
      }
      if (e.status === 409) {
        toast(`Szene ${d.id} wurde außerhalb geändert – ich lade die aktuelle Fassung neu. Deine letzte Änderung bitte prüfen.`, true);
        S.daten = await api("GET", "/api/szene/" + encodeURIComponent(d.id));
        panelZeichnen();
      } else {
        speicherAnzeige("Speichern fehlgeschlagen", "fehler");
        toast("Szene konnte nicht gespeichert werden: " + e.message, true);
        szeneOffen = true;
        szeneGescheitert = performance.now();
        if (L.an) szenePlanen(5000);
      }
      return;
    }
  }
}

function panelZeichnen() {
  // offene Player merken
  const zeiten = {};
  $$(".player video, .player audio", panel).forEach((v) => (zeiten[v.dataset.clip] = v.currentTime));
  panel.innerHTML = panelHtml();
  // Player wiederherstellen
  S.offenePlayer.forEach((cid) => playerOeffnen(cid, zeiten[cid]));
}

function panelHtml() {
  const d = S.daten, info = aktSzenenInfo();
  const st = S.konfig.status;
  const bearb = d.clips.filter((c) => c.art === "bearbeitet").sort((a, b) => (b.version || 0) - (a.version || 0));
  const roh = d.clips.filter((c) => c.art !== "bearbeitet");
  return `
    <div class="sp-kopf"><span class="id">${esc(d.id)}</span><h2>${esc(info.titel || "(ohne Titel)")}</h2>
      <span class="dauer" title="${info.dauerFest != null ? "fest angegeben (dauer=…)" : "geschätzt aus der Wortzahl"}">≈ ${dauerText(info.dauer)} min</span></div>
    <div class="sp-wer">${werHier("szene", d.id)}</div>
    ${d._papierkorb && d._papierkorb.da ? `<div class="pk-hinweis"><span>Clips und Notizen dieser Szene liegen im Papierkorb.</span><button class="klein" id="daten-zurueck">Zurückholen</button></div>` : ""}
    <div class="statusleiste">${st.map((s, i) => `${i ? '<span class="pfeil">→</span>' : ""}<button data-status="${esc(s.id)}" style="--f:${s.farbe}" class="${d.status === s.id ? "aktiv" : ""}">${esc(s.name)}</button>`).join("")}</div>
    ${notizenHtml(d)}

    <div class="abschnitt art-bearbeitet"><h3>Bearbeitetes Material <span class="anzahl">${bearb.length}</span>
      <span class="rechtsbuendig"><button class="klein" data-clip-neu="bearbeitet">+ Clip zuordnen</button></span></h3>
      ${bearb.map(clipHtml).join("") || '<div class="hinweis" style="margin:0">Noch keine Schnittfassung.</div>'}</div>

    <div class="abschnitt art-roh"><h3>Rohmaterial <span class="anzahl">${roh.length}</span>
      <span class="rechtsbuendig"><button class="klein" data-clip-neu="roh">+ Clip zuordnen</button></span></h3>
      ${roh.map(clipHtml).join("") || '<div class="hinweis" style="margin:0">Noch kein Rohmaterial zugeordnet.</div>'}</div>

    <div class="abschnitt"><h3>Quellraster <span class="anzahl">${d.raster.length}</span>
      <span class="rechtsbuendig"><button class="klein" id="raster-neu">+ Zeile</button></span></h3>
      ${rasterHtml()}</div>`;
}

function clipHtml(c) {
  const fehlt = c._vorhanden === false;
  const i = c._info || {};
  const meta = [i.nur_online ? "☁ nur online, wird beim Abspielen geladen" : null, i.dauer ? dauerText(i.dauer) + " min" : null, i.breite ? `${i.breite}×${i.hoehe}` : null, i.fps ? i.fps + " fps" : null, i.codec].filter(Boolean).join(" · ");
  const bild = fehlt || istAudio(c.pfad) ? "ohne" : "";
  const komm = (c.kommentare || []).slice().sort((a, b) => a.t - b.t);
  return `<div class="clip art-${c.art === "bearbeitet" ? "bearbeitet" : "roh"}" data-clip="${esc(c.id)}">
    <div class="clip-oben">
      <div class="bild ${bild}" data-aktion="abspielen" title="Abspielen" ${bild ? "" : `style="background-image:url('${vorschauUrl(c.pfad)}')"`}></div>
      <div class="clip-meta">
        ${MEHR}<div class="clip-name">${esc(dateiname(c.pfad))}${c.art === "bearbeitet" ? `<span class="ver">v${esc(c.version || 1)}</span>` : ""}</div>
        <div class="clip-info mono" title="${esc(c.pfad)}">${esc(c.pfad)}</div>
        ${c._papierkorb ? `<div class="clip-fehlt">🗑 Datei liegt im Papierkorb <button class="klein" data-aktion="datei-zurueck">Wiederherstellen</button></div>`
          : fehlt ? '<div class="clip-fehlt">⚠ Datei nicht gefunden – noch nicht synchronisiert, verschoben oder umbenannt?</div>' : `<div class="clip-info">${esc(meta)}</div>`}
        <div class="zeile art-wahl">
          <button data-art="roh" class="${c.art !== "bearbeitet" ? "aktiv" : ""}">Rohmaterial</button>
          <button data-art="bearbeitet" class="${c.art === "bearbeitet" ? "aktiv" : ""}">Bearbeitet</button>
          ${c.art === "bearbeitet" ? `<label>Version v</label><input type="number" min="1" class="ver-feld" data-feld="version" value="${esc(c.version || 1)}">` : ""}
          <button class="klein gefahr" data-aktion="entfernen" title="Nur die Zuordnung entfernen – die Datei bleibt erhalten" style="margin-left:auto">✕</button>
        </div>
        <div class="zeile">
          <label>In</label><input class="tc" data-feld="ein" value="${esc(tc(c.ein))}" placeholder="00:00.00">
          <button class="klein" data-aktion="setze-ein" title="Aktuelle Abspielposition als In-Punkt">⇤ jetzt</button>
          <label>Out</label><input class="tc" data-feld="aus" value="${esc(tc(c.aus))}" placeholder="—">
          <button class="klein" data-aktion="setze-aus" title="Aktuelle Abspielposition als Out-Punkt">jetzt ⇥</button>
          <button class="klein" data-aktion="in-out" title="Von In bis Out abspielen">▶ In–Out</button>
        </div>
      </div>
    </div>
    <div class="player" hidden></div>
    <div class="kommentare">
      <ul>${komm.map((k, n) => `<li><button class="tc-link" data-t="${k.t}" title="Zu dieser Stelle springen">${esc(tc(k.t))}</button><span class="text">${esc(k.text)}</span>
        <button class="link klein" data-aktion="kommentar-weg" data-i="${(c.kommentare || []).indexOf(k)}" title="Kommentar löschen">✕</button></li>`).join("")}</ul>
      <div class="kommentar-neu"><input type="text" placeholder="Kommentar zur aktuellen Abspielstelle … (Enter)" data-feld="kommentar">
        <button class="klein" data-aktion="kommentar">+ bei Position</button></div>
    </div>
  </div>`;
}

function clipVon(el) {
  const k = el.closest(".clip");
  return k && S.daten.clips.find((c) => c.id === k.dataset.clip);
}

// Qt WebEngine aus den pip-Paketen (Windows) kann je nach Bau kein H.264/AAC. Dann – und nur dann – spielt der
// Player statt des Originals eine WebM-Kopie aus .cache/proxy. Zeiten und In/Out sind dieselben.
const KANN_H264 = !window.SP_PROXY &&
  document.createElement("video").canPlayType('video/mp4; codecs="avc1.42E01E, mp4a.40.2"') !== "";
function brauchtProxy(c) {
  if (KANN_H264) return false;
  const e = endung(c.pfad);
  if (e === "mp3") return document.createElement("audio").canPlayType("audio/mpeg") === "";
  return !["webm", "ogg", "ogv", "opus", "wav", "flac"].includes(e);
}
async function proxyLaden(v, c) {
  const info = document.createElement("div");
  info.className = "proxy-info";
  v.after(info);
  try {
    while (v.isConnected) {
      const z = await api("GET", "/api/proxy?p=" + encodeURIComponent(c.pfad));
      if (z.status === "fertig") { v.src = proxyUrl(c.pfad); info.remove(); return; }
      if (z.status === "fehler") throw new Error(z.text);
      info.textContent = `Vorschau wird einmalig erzeugt … ${z.prozent} %`;
      await new Promise((r) => setTimeout(r, 400));
    }
  } catch (e) { info.textContent = e.message; toast(e.message, true); }
}

function playerOeffnen(cid, zeit) {
  const karte = $(`.clip[data-clip="${CSS.escape(cid)}"]`, panel);
  const c = S.daten.clips.find((x) => x.id === cid);
  if (!karte || !c) return null;
  const p = $(".player", karte);
  if (!p.hidden && p.firstElementChild) return p.firstElementChild;
  S.offenePlayer.add(cid);
  if (istBild(c.pfad)) p.innerHTML = `<img src="${mediaUrl(c.pfad)}" alt="">`;
  else {
    const art = istAudio(c.pfad) ? "audio" : "video";
    const quelle = brauchtProxy(c) ? "" : ` src="${mediaUrl(c.pfad)}"`;
    p.innerHTML = `<${art} controls preload="metadata" data-clip="${esc(cid)}"${quelle}></${art}>`;
    if (!quelle) proxyLaden(p.firstElementChild, c);
  }
  p.hidden = false;
  const v = p.firstElementChild;
  if (v.tagName !== "IMG") {
    v.addEventListener("error", () => toast("Diese Datei kann der Browser nicht abspielen (Codec?). Siehe README: Proxy-Dateien.", true));
    if (zeit) v.addEventListener("loadedmetadata", () => (v.currentTime = zeit), { once: true });
  }
  return v;
}

function seek(v, t, abspielen = false) {
  const tu = () => { v.currentTime = t; if (abspielen) v.play(); };
  if (v.readyState >= 1) tu(); else v.addEventListener("loadedmetadata", tu, { once: true });
}

panel.addEventListener("click", async (e) => {
  const d = S.daten;
  if (!d) return;
  const b = e.target.closest("button, .bild");
  if (!b) return;
  if (b.dataset.status) {
    d.status = b.dataset.status;
    S.status[d.id] = szeneKurz(d);
    $$(".statusleiste button", panel).forEach((x) => x.classList.toggle("aktiv", x === b));
    szeneGeaendert();
    hintergrundZeichnen(); szenenListeZeichnen(); if (S.modus === "lesen") lesenZeichnen();
    return;
  }
  if (b.dataset.clipNeu) return clipZuordnenDialog(b.dataset.clipNeu);
  if (notizKlick(b)) return;
  if (b.id === "daten-zurueck") return datenZurueck(d.id);
  if (b.id === "raster-neu") {
    d.raster.push({ id: neueId("r"), clip: "", werte: {} });
    szeneGeaendert(true);
    const zeilen = $$("table.raster tbody tr", panel);
    const letzte = zeilen[zeilen.length - 1];
    if (letzte) $("textarea, input, select", letzte.cells[1] || letzte)?.focus();
    return;
  }
  if (b.dataset.aktion === "raster-weg") {
    return teilLoeschen({ liste: "raster", kennung: b.dataset.id }, "Zeile gelöscht");
  }
  const c = clipVon(b);
  if (!c) return;
  const karte = b.closest(".clip");
  const v = () => playerOeffnen(c.id);
  if (b.dataset.art) {
    return clipArt(c, b.dataset.art);
  }
  if (b.classList.contains("tc-link")) { const p = v(); if (p) seek(p, Number(b.dataset.t)); return; }
  switch (b.dataset.aktion) {
    case "abspielen": { const p = v(); if (p && p.play) { if (p.src || p.tagName === "IMG") p.play(); else p.autoplay = true; } break; }
    case "entfernen":
      return teilLoeschen({ liste: "clips", kennung: c.id }, `„${dateiname(c.pfad)}“ aus ${d.id} entfernt`);
    case "datei-zurueck": return zurueckholen(c._papierkorb);
    case "setze-ein": case "setze-aus": {
      const p = v(); if (!p || p.currentTime == null) return;
      const feld = b.dataset.aktion === "setze-ein" ? "ein" : "aus";
      c[feld] = Math.round(p.currentTime * 100) / 100;
      $(`input[data-feld="${feld}"]`, karte).value = tc(c[feld]);
      return szeneGeaendert();
    }
    case "in-out": {
      const p = v(); if (!p || p.tagName === "IMG") return;
      seek(p, c.ein || 0, true);
      if (c.aus) {
        const stop = () => { if (p.currentTime >= c.aus) { p.pause(); p.removeEventListener("timeupdate", stop); } };
        p.addEventListener("timeupdate", stop);
      }
      break;
    }
    case "kommentar": return kommentarHinzu(c, karte);
    case "kommentar-weg":
      return teilLoeschen({ liste: "kommentare", clip: c.id, kennung: c.kommentare[b.dataset.i].id, nr: Number(b.dataset.i) }, "Kommentar gelöscht");
  }
});

function kommentarHinzu(c, karte) {
  const feld = $('input[data-feld="kommentar"]', karte);
  const text = feld.value.trim();
  if (!text) { feld.focus(); return; }
  const p = $(".player video, .player audio", karte);
  c.kommentare = c.kommentare || [];
  c.kommentare.push({ id: neueId("k"), t: p ? Math.round(p.currentTime * 100) / 100 : 0, text });
  szeneGeaendert(true);
  $(`.clip[data-clip="${CSS.escape(c.id)}"] input[data-feld="kommentar"]`, panel)?.focus();
}

panel.addEventListener("keydown", (e) => {
  if (e.key === "Enter" && e.target.dataset.feld === "kommentar") {
    e.preventDefault();
    const c = clipVon(e.target);
    if (c) kommentarHinzu(c, e.target.closest(".clip"));
  }
});

panel.addEventListener("focusout", (e) => { if (e.target.classList.contains("notiz-feld")) notizVerlassen(e.target); });
panel.addEventListener("input", (e) => {
  const d = S.daten, el = e.target;
  if (!d) return;
  if (el.classList.contains("notiz")) { d.notiz = el.value; return notizenGeaendert(false); }
  if (el.dataset.notizText) return notizGetippt(el);
  if (el.dataset.rasterZeile) {
    const r = d.raster.find((x) => x.id === el.dataset.rasterZeile);
    if (!r) return;
    if (el.dataset.spalte === "__clip") r.clip = el.value;
    else r.werte[el.dataset.spalte] = el.value;
    if (el.tagName === "SELECT") {
      const td = el.closest("td");
      td.className = td.className.replace(/lizenz-\S+/g, "") + " " + lizenzKlasse(el.dataset.spalte, el.value);
    }
    return szeneGeaendert();
  }
  const c = clipVon(el);
  if (!c) return;
  if (el.dataset.feld === "version") { c.version = Math.max(1, parseInt(el.value) || 1); $(".ver", el.closest(".clip")).textContent = "v" + c.version; return szeneGeaendert(); }
  if (el.dataset.feld === "ein" || el.dataset.feld === "aus") { c[el.dataset.feld] = tcLesen(el.value); return szeneGeaendert(); }
});

function lizenzKlasse(spalte, wert) {
  const sp = S.konfig.quellraster.find((s) => s.id === spalte);
  if (!sp || !sp.ampel) return "";
  if (sp.ampel.rot && sp.ampel.rot.includes(wert)) return "lizenz-ungeklaert";
  if (sp.ampel.gruen && sp.ampel.gruen.includes(wert)) return "lizenz-geklaert";
  return "";
}

function rasterHtml() {
  const d = S.daten, sp = S.konfig.quellraster || [];
  if (!sp.length) return `<div class="hinweis">Keine Spalten konfiguriert – unter „Quellraster &amp; Projekt“ anlegen.</div>`;
  const clipOpt = (wahl) => `<option value="">– ganze Szene –</option>` + d.clips.map((c) =>
    `<option value="${esc(c.id)}" ${wahl === c.id ? "selected" : ""}>${esc(c.art === "bearbeitet" ? `v${c.version || 1} ` : "roh ")}${esc(dateiname(c.pfad))}</option>`).join("");
  const zelle = (r, s) => {
    const w = r.werte[s.id] || "";
    const a = `data-raster-zeile="${esc(r.id)}" data-spalte="${esc(s.id)}"`;
    if (s.typ === "auswahl") {
      const opts = ["", ...(s.optionen || [])];
      if (w && !opts.includes(w)) opts.push(w);
      return `<td class="${lizenzKlasse(s.id, w)}"><select ${a}>${opts.map((o) => `<option ${o === w ? "selected" : ""}>${esc(o)}</option>`).join("")}</select></td>`;
    }
    if (s.typ === "vorschlag") return `<td><input type="text" list="dl-${esc(s.id)}" ${a} value="${esc(w)}"></td>`;
    return `<td><textarea rows="1" ${a}>${esc(w)}</textarea></td>`;
  };
  const listen = sp.filter((s) => s.typ === "vorschlag").map((s) =>
    `<datalist id="dl-${esc(s.id)}">${(s.optionen || []).map((o) => `<option value="${esc(o)}">`).join("")}</datalist>`).join("");
  return `${listen}<div class="raster-rahmen"><table class="raster">
    <thead><tr><th>Clip</th>${sp.map((s) => `<th title="${esc(s.hilfe || "")}">${esc(s.name)}</th>`).join("")}<th></th></tr></thead>
    <tbody>${d.raster.map((r) => `<tr><td><select data-raster-zeile="${esc(r.id)}" data-spalte="__clip">${clipOpt(r.clip)}</select></td>
      ${sp.map((s) => zelle(r, s)).join("")}
      <td class="aktionen"><button class="link klein gefahr" data-aktion="raster-weg" data-id="${esc(r.id)}" title="Zeile löschen">✕</button></td></tr>`).join("")
      || `<tr><td colspan="${sp.length + 2}" style="padding:8px;color:var(--leise)">Noch keine Einträge. „+ Zeile“ legt einen an – z. B. für die Musik, ein Archivbild oder einen Effekt.</td></tr>`}</tbody>
  </table></div>`;
}

async function clipZuordnenDialog(art) {
  const sid = S.daten.id;
  let scan;
  try { scan = await api("GET", "/api/scan"); } catch (e) { return toast(e.message, true); }
  const liste = scan.neu.map((n, i) => `<div class="scan-eintrag">
      <div class="bild ${istAudio(n.pfad) ? "ohne" : ""}" style="${istAudio(n.pfad) ? "" : `background-image:url('${vorschauUrl(n.pfad)}')`}"></div>
      <div class="meta"><b>${esc(dateiname(n.pfad))}</b><div class="mono" style="color:var(--leise)">${esc(n.pfad)}</div>
        <div style="color:var(--leise);font-size:12px">${n.dauer ? dauerText(n.dauer) + " min" : ""} ${n.breite ? `· ${n.breite}×${n.hoehe}` : ""}</div></div>
      <label><input type="checkbox" name="w" value="${i}"> auswählen</label></div>`).join("");
  const { wert, form } = await dialog(`Clips zu ${sid} zuordnen (${art === "roh" ? "Rohmaterial" : "bearbeitet"})`,
    `<p class="erklaerung">Gezeigt werden Dateien aus den Materialordnern, die noch keiner Szene zugeordnet sind. Sie werden nur verknüpft.
       ${window.SP_DESKTOP ? "Mit <b>Vom Computer wählen …</b> oder durch Ziehen ins Fenster kommen Dateien von außerhalb als Kopie in den Projektordner." : ""}</p>
     <div class="dialog-liste">${liste || "<p><i>Keine neuen Dateien gefunden.</i></p>"}</div>
     <p>Oder Pfad von Hand (relativ zum Projektordner; ein vollständiger Pfad außerhalb wird kopiert):<br><input type="text" name="hand" style="width:100%" placeholder="material/roh/tag1/clip_12.mp4"></p>`,
    [...(window.SP_DESKTOP ? [["computer", "Vom Computer wählen …"]] : []), ["abbrechen", "Abbrechen"], ["ok", "Zuordnen", "primaer"]]);
  if (wert === "computer") {
    let gewaehlt;
    try { gewaehlt = (await api("POST", "/api/dateien-waehlen", { ordner: art })).pfade; } catch (e) { return toast(e.message, true); }
    return einfuegenDialog(gewaehlt, art, sid);
  }
  if (wert !== "ok" || !S.daten || S.daten.id !== sid) return;
  const pfade = $$('input[name="w"]:checked', form).map((x) => scan.neu[Number(x.value)].pfad);
  const hand = form.hand.value.trim();
  if (hand && istVollerPfad(hand)) {  // von außerhalb: kopieren, oder verknüpfen, wenn sie schon in einem Materialordner liegt
    try { await api("POST", "/api/einfuegen", { pfade: [hand], szene: sid, ordner: art }); } catch (e) { return toast(e.message, true); }
    einfuegenPruefen();
  } else if (hand) pfade.push(hand);
  let ver = Math.max(0, ...S.daten.clips.filter((c) => c.art === "bearbeitet").map((c) => c.version || 0));
  for (const p of pfade) {
    const vorschlag = scan.neu.find((n) => n.pfad === p);
    S.daten.clips.push({ id: neueId(), pfad: p, art, version: art === "bearbeitet" ? (vorschlag && vorschlag.version) || ++ver : null, kommentare: [] });
  }
  if (!pfade.length) return;
  szeneGeaendert(); await szeneSpeichern();
  const frisch = await api("GET", "/api/szene/" + encodeURIComponent(sid));
  if (!szeneOffen && S.aktSzene === sid) { S.daten = frisch; panelZeichnen(); }
  toast(`${pfade.length} Clip(s) zugeordnet.`);
}

// ------------------------------------------------------------ Ansichten
$$(".tabs button").forEach((b) => b.addEventListener("click", () => zeigeAnsicht(b.dataset.ansicht)));

async function zeigeAnsicht(name) {
  await kapitelSpeichern(); await szeneSpeichern();
  $$(".tabs button").forEach((b) => b.classList.toggle("aktiv", b.dataset.ansicht === name));
  $$(".ansicht").forEach((a) => (a.hidden = a.id !== "ansicht-" + name));
  if (name === "uebersicht") uebersichtZeichnen();
  if (name === "scan") scanZeichnen();
  if (name === "einstellungen") einstellungenZeichnen();
  if (name === "papierkorb") { papierkorbZeichnen(); papierkorbHolen(); }
  if (name === "skript") {
    S.status = await api("GET", "/api/szenen");
    hintergrundZeichnen(); szenenListeZeichnen();
    if (S.aktSzene) { const s = S.aktSzene; S.aktSzene = null; szeneWaehlen(s); }
  }
}

async function oeffneSzeneAusUebersicht(datei, sid) {
  zeigeAnsicht("skript");
  if (datei !== S.akt) await kapitelOeffnen(datei, sid);
  else springeZuSzene(sid);
}

async function uebersichtZeichnen(still = false) {  // still: auffrischen, ohne dass es flackert
  const el = $("#ansicht-uebersicht");
  if (!still) el.innerHTML = "<p>Lade …</p>";
  const u = await api("GET", "/api/uebersicht");
  const st = S.konfig.status;
  const alle = u.kapitel.flatMap((k) => k.szenen.map((s) => ({ ...s, kapitel: k })));
  const zaehl = (liste) => Object.fromEntries(st.map((s) => [s.id, liste.filter((x) => x.status === s.id).length]));
  const gesamtZ = zaehl(alle);
  const balken = (z, n) => `<div class="balken">${st.map((s) => z[s.id] ? `<div style="--f:${s.farbe};width:${(z[s.id] / n) * 100}%" title="${esc(s.name)}: ${z[s.id]}"></div>` : "").join("")}</div>`;
  const ohne = alle.filter((s) => !s.roh && !s.bearbeitet);
  const fertig = gesamtZ.fertig || 0;
  const oben = el.scrollTop;
  el.innerHTML = `<h1 style="display:flex;align-items:center;gap:12px">Übersicht <button id="ueb-schnitt" class="klein">🎬 Export ins Schnittprogramm …</button></h1>
    <div class="kacheln">
      <div class="kachel"><div class="wert">${dauerText(u.gesamtdauer)}</div><div class="titel">geschätzte Laufzeit (min)</div></div>
      <div class="kachel"><div class="wert">${alle.length}</div><div class="titel">Szenen in ${u.kapitel.length} Kapiteln</div></div>
      <div class="kachel"><div class="wert">${alle.length ? Math.round((fertig / alle.length) * 100) : 0} %</div><div class="titel">fertig</div></div>
      <div class="kachel"><div class="wert ${ohne.length ? "warnung" : ""}">${ohne.length}</div><div class="titel">Szenen ohne Material</div></div>
    </div>
    ${balken(gesamtZ, alle.length || 1)}
    <div class="legende">${st.map((s) => `<span><i class="punkt" style="--f:${s.farbe}"></i>${esc(s.name)}: ${gesamtZ[s.id]}</span>`).join("")}</div>
    ${u.doppelt.length ? `<p class="warnung">⚠ Doppelte Szenen-IDs: ${u.doppelt.map((d) => `${esc(d.id)} (${d.kapitel.map(esc).join(" & ")})`).join(", ")} – IDs müssen im ganzen Projekt eindeutig sein.</p>` : ""}
    ${u.verwaist.length ? `<p class="hinweis" style="margin:8px 0">Szenen-Daten ohne Szene im Skript (ID umbenannt oder gelöscht?): ${u.verwaist.map(esc).join(", ")} – sie stehen im <a href="#" id="ueb-papierkorb">Papierkorb</a> und lassen sich zurückholen.</p>` : ""}
    ${ohne.length ? `<div class="karte"><h2>Szenen ohne Material</h2><table class="liste"><tbody>${ohne.map((s) =>
      `<tr class="klickbar" data-datei="${esc(s.kapitel.datei)}" data-sid="${esc(s.id)}"><td class="mono">${esc(s.id)}</td><td>${esc(s.titel)}</td><td>${esc(s.kapitel.titel)}</td><td><span class="pille" style="--f:${statusInfo(s.status).farbe}">${esc(statusInfo(s.status).name)}</span></td></tr>`).join("")}</tbody></table></div>` : ""}
    <div style="height:14px"></div>
    ${u.kapitel.map((k) => `<div class="karte">
      <h2>${esc(k.titel)} <span class="leise">${k.szenen.length} Szenen · ≈ ${dauerText(k.dauer)} min · ${esc(k.datei)}</span></h2>
      ${balken(zaehl(k.szenen), k.szenen.length || 1)}
      <table class="liste"><thead><tr><th>ID</th><th>Titel</th><th>Status</th><th>Dauer</th><th>Roh</th><th>Bearbeitet</th><th>Quellraster</th><th></th></tr></thead><tbody>
      ${k.szenen.map((s) => `<tr class="klickbar" data-datei="${esc(k.datei)}" data-sid="${esc(s.id)}">
        <td class="mono">${esc(s.id)}</td><td>${esc(s.titel)}</td>
        <td><span class="pille" style="--f:${statusInfo(s.status).farbe}">${esc(statusInfo(s.status).name)}</span></td>
        <td>${dauerText(s.dauer)}${s.dauer_fest ? "" : " <span title=\"geschätzt\" style=\"color:var(--leise)\">~</span>"}</td>
        <td>${s.roh || '<span class="warnung">–</span>'}</td><td>${s.bearbeitet || "–"}</td><td>${s.raster || "–"}</td>
        <td>${s.fehlend ? `<span class="warnung">⚠ ${s.fehlend} Datei(en) fehlen</span>` : ""}</td></tr>`).join("")}
      </tbody></table></div>`).join("")}`;
  if (still) el.scrollTop = oben;
}
$("#ansicht-uebersicht").addEventListener("click", (e) => {
  if (e.target.id === "ueb-schnitt") return schnittDialog();
  if (e.target.id === "ueb-papierkorb") { e.preventDefault(); return zeigeAnsicht("papierkorb"); }
  const tr = e.target.closest("tr.klickbar");
  if (tr) oeffneSzeneAusUebersicht(tr.dataset.datei, tr.dataset.sid);
});

async function scanZeichnen() {
  const el = $("#ansicht-scan");
  el.innerHTML = "<h1>Material scannen</h1><p>Durchsuche Materialordner …</p>";
  const [scan, u] = await Promise.all([api("GET", "/api/scan"), api("GET", "/api/uebersicht")]);
  const szenen = u.kapitel.flatMap((k) => k.szenen.map((s) => ({ ...s, kap: k.titel })));
  const opt = (vorschlag) => `<option value="">– Szene wählen –</option>` + szenen.map((s) =>
    `<option value="${esc(s.id)}" ${vorschlag && vorschlag.toUpperCase() === s.id.toUpperCase() ? "selected" : ""}>${esc(s.id)} · ${esc(s.titel)} (${esc(s.kap)})</option>`).join("");
  el.innerHTML = `<h1>Material scannen</h1>
    <p class="erklaerung">Durchsucht <b>${(S.konfig.materialordner || []).map(esc).join(", ")}</b> (und den Projektordner) nach Video-, Audio- und Bilddateien,
    die noch keiner Szene zugeordnet sind. ${scan.gesamt} Mediendateien gefunden, davon <b>${scan.neu.length} neu</b>.
    Dateien in einem Ordner namens <code>bearbeitet</code> werden als bearbeitet vorgeschlagen, <code>_v2</code> im Namen als Version 2,
    und ein Dateiname wie <code>S03_hefe.mp4</code> schlägt Szene S03 vor.
    ${scan.ffmpeg ? "" : "<br><b>Hinweis:</b> ffmpeg ist nicht installiert – deshalb keine Vorschaubilder und Längenangaben."}</p>
    <p><button id="scan-neu">↻ Neu scannen</button></p>
    ${scan.neu.map((n, i) => `<div class="scan-eintrag" data-i="${i}">
      <div class="bild ${istAudio(n.pfad) ? "ohne" : ""}" style="${istAudio(n.pfad) ? "" : `background-image:url('${vorschauUrl(n.pfad)}')`}"></div>
      <div class="meta"><b>${esc(dateiname(n.pfad))}</b><div class="mono" style="color:var(--leise)">${esc(n.pfad)}</div>
        <div style="color:var(--leise);font-size:12px">${[n.dauer ? dauerText(n.dauer) + " min" : "", n.breite ? `${n.breite}×${n.hoehe}` : "", n.codec || "", (n.groesse / 1e6).toFixed(1) + " MB"].filter(Boolean).join(" · ")}</div></div>
      <div class="steuer">
        <select class="sz-wahl">${opt(n.szene_vorschlag)}</select>
        <select class="art"><option value="roh" ${n.art === "roh" ? "selected" : ""}>Rohmaterial</option><option value="bearbeitet" ${n.art === "bearbeitet" ? "selected" : ""}>Bearbeitet</option></select>
        <label>v<input type="number" class="ver-feld version" min="1" value="${n.version || 1}"></label>
        <button class="primaer zuordnen">Zuordnen</button>
      </div></div>`).join("") || "<p><i>Alles zugeordnet. 🎉</i></p>"}`;
  $("#scan-neu").onclick = scanZeichnen;
  $$(".zuordnen", el).forEach((b) => b.addEventListener("click", async () => {
    const box = b.closest(".scan-eintrag");
    const n = scan.neu[Number(box.dataset.i)];
    const sid = $(".sz-wahl", box).value;
    if (!sid) return toast("Bitte erst eine Szene wählen.", true);
    const art = $(".art", box).value;
    if (S.daten && S.daten.id === sid) {  // wird danach neu geladen
      await szeneSpeichern();
      if (szeneOffen) return toast(`In ${sid} gibt es ungespeicherte Änderungen. Bitte erst dort speichern.`, true);
    }
    const d = await api("GET", "/api/szene/" + encodeURIComponent(sid));
    d.clips.push({ id: neueId(), pfad: n.pfad, art, version: art === "bearbeitet" ? Number($(".version", box).value) || 1 : null, kommentare: [] });
    d.clips.forEach((c) => Object.keys(c).filter((k) => k.startsWith("_")).forEach((k) => delete c[k]));
    try { await szeneNebenbeiSpeichern(d); }
    catch (e) { return toast(e.message, true); }
    if (S.daten && S.daten.id === sid) S.daten = null;
    box.remove();
    toast(`${dateiname(n.pfad)} → ${sid} (${art === "roh" ? "Rohmaterial" : "bearbeitet"})`);
  }));
}

function einstellungenZeichnen() {
  const el = $("#ansicht-einstellungen");
  const k = S.konfig, stand = { konfig: k, version: S.projektVersion };
  delete el.dataset.geaendert;
  el.oninput = () => { el.dataset.geaendert = "1"; };
  const sp = JSON.parse(JSON.stringify(k.quellraster || []));
  const rechte = new Set(k.rechteliste_spalten || []);
  const bed = new Set(k.rechteliste_bedingung || []);
  const zeichne = () => {
    el.innerHTML = `<h1>Quellraster &amp; Projekt</h1>
    <div class="karte"><h2>Projekt</h2>
      <p><label>Titel<br><input type="text" id="e-titel" value="${esc(k.titel)}" style="width:420px"></label></p>
      <p><label>Sprechtempo für die Laufzeitschätzung (Wörter pro Minute)<br><input type="number" id="e-wpm" value="${esc(k.woerter_pro_minute)}" style="width:90px"></label>
        <span class="hinweis">ca. 130 = ruhiger Off-Kommentar, 160 = zügig</span></p>
      <p><label>Materialordner (ein Pfad pro Zeile, relativ zum Projektordner – darf auch außerhalb liegen, z. B. <code>../../Rohmaterial</code> oder <code>/pfad/zur/Festplatte</code>)<br>
        <textarea class="feld" id="e-ordner" rows="3" style="width:420px">${esc((k.materialordner || []).join("\n"))}</textarea></label></p>
    </div>
    <div class="karte"><h2>Spalten des Quellrasters</h2>
      <p class="erklaerung">Jede Zeile hier ist eine Spalte in der Tabelle rechts neben dem Skript. <b>Typ</b>: „Text“ = freies Feld,
      „Auswahl“ = feste Liste (Optionen mit Komma trennen), „Vorschlag“ = freies Feld mit Vorschlagsliste.
      <b>In Rechteliste</b> = Spalte erscheint im CSV-Export „Rechteliste“. <b>Bedingung</b> = eine Zeile kommt nur in die Rechteliste, wenn eines dieser Felder ausgefüllt ist.
      Die <b>ID</b> ändert man besser nicht mehr, sobald Daten eingetragen sind – sie verbindet die Spalte mit den gespeicherten Werten.</p>
      <table class="liste spalten-tabelle"><thead><tr><th></th><th>Name</th><th>ID</th><th>Typ</th><th>Optionen</th><th>In Rechteliste</th><th>Bedingung</th><th></th></tr></thead>
      <tbody>${sp.map((s, i) => `<tr data-i="${i}">
        <td style="white-space:nowrap"><button class="klein" data-hoch="${i}" ${i ? "" : "disabled"}>↑</button><button class="klein" data-runter="${i}" ${i < sp.length - 1 ? "" : "disabled"}>↓</button></td>
        <td><input type="text" data-f="name" value="${esc(s.name)}"></td>
        <td><input type="text" data-f="id" value="${esc(s.id)}" style="width:110px" class="mono"></td>
        <td><select data-f="typ">${[["text", "Text"], ["auswahl", "Auswahl"], ["vorschlag", "Vorschlag"]].map(([v, t]) => `<option value="${v}" ${s.typ === v ? "selected" : ""}>${t}</option>`).join("")}</select></td>
        <td><input type="text" data-f="optionen" value="${esc((s.optionen || []).join(", "))}" ${s.typ === "text" ? "disabled" : ""}></td>
        <td style="text-align:center"><input type="checkbox" data-f="rechte" ${rechte.has(s.id) ? "checked" : ""}></td>
        <td style="text-align:center"><input type="checkbox" data-f="bed" ${bed.has(s.id) ? "checked" : ""}></td>
        <td><button class="klein gefahr" data-weg="${i}">✕</button></td></tr>`).join("")}</tbody></table>
      <p><button id="spalte-neu">+ Spalte</button></p>
    </div>
    <p><button class="primaer" id="e-speichern">Einstellungen speichern</button></p>`;
  };
  const lesenAusForm = () => {
    $$("tr[data-i]", el).forEach((tr) => {
      const s = sp[Number(tr.dataset.i)];
      const altId = s.id;
      s.name = $('[data-f="name"]', tr).value.trim();
      s.id = $('[data-f="id"]', tr).value.trim() || s.name.toLowerCase().replace(/[^a-z0-9äöüß]+/g, "_");
      s.typ = $('[data-f="typ"]', tr).value;
      s.optionen = $('[data-f="optionen"]', tr).value.split(",").map((x) => x.trim()).filter(Boolean);
      rechte.delete(altId); bed.delete(altId);
      if ($('[data-f="rechte"]', tr).checked) rechte.add(s.id);
      if ($('[data-f="bed"]', tr).checked) bed.add(s.id);
    });
  };
  zeichne();
  el.onclick = async (e) => {
    const b = e.target.closest("button");
    if (!b) return;
    if (b.id !== "e-speichern") el.dataset.geaendert = "1";
    if (b.id === "spalte-neu") { lesenAusForm(); sp.push({ id: "spalte" + (sp.length + 1), name: "Neue Spalte", typ: "text" }); zeichne(); }
    else if (b.dataset.weg) {
      lesenAusForm();
      if (!confirm(`Spalte „${sp[b.dataset.weg].name}“ entfernen? Bereits eingetragene Werte bleiben in den Szenen-Dateien erhalten, werden aber nicht mehr angezeigt.`)) return;
      sp.splice(Number(b.dataset.weg), 1); zeichne();
    } else if (b.dataset.hoch || b.dataset.runter) {
      lesenAusForm();
      const i = Number(b.dataset.hoch || b.dataset.runter), j = b.dataset.hoch ? i - 1 : i + 1;
      [sp[i], sp[j]] = [sp[j], sp[i]]; zeichne();
    } else if (b.id === "e-speichern") {
      lesenAusForm();
      const ids = sp.map((s) => s.id);
      if (new Set(ids).size !== ids.length) return toast("Zwei Spalten haben dieselbe ID.", true);
      const neu = {
        titel: $("#e-titel").value.trim(),
        woerter_pro_minute: Number($("#e-wpm").value) || 130,
        materialordner: $("#e-ordner").value.split("\n").map((x) => x.trim()).filter(Boolean),
        quellraster: sp.map((s) => { const o = { ...s }; if (o.typ === "text") delete o.optionen; return o; }),
        rechteliste_spalten: ids.filter((i) => rechte.has(i)),
        rechteliste_bedingung: ids.filter((i) => bed.has(i)),
      };
      try { await konfigSpeichern(neu, stand); } catch (err) { return toast(err.message, true); }
      const p = await api("GET", "/api/projekt");
      S.konfig = p.konfig;
      S.projektVersion = p.version;
      $("#projekttitel").textContent = "· " + S.konfig.titel;
      const oben = el.scrollTop;
      einstellungenZeichnen();
      el.scrollTop = oben;
      toast("Einstellungen gespeichert.");
    }
  };
  el.onchange = (e) => {
    if (e.target.dataset.f === "typ") { lesenAusForm(); zeichne(); }
  };
}

// ------------------------------------------------------------ Schnitt-Export
function herunterladen(url) {
  const a = document.createElement("a");
  a.href = url; a.download = ""; document.body.appendChild(a); a.click(); a.remove();
}

async function schnittDialog() {
  await kapitelSpeichern(); await szeneSpeichern();
  const kap = S.kapitel.map((k) => `<option value="${esc(k.datei)}">${esc(k.titel)}</option>`).join("");
  const vorschau = async (form) => {
    const q = new URLSearchParams({ umfang: form.umfang.value, quelle: form.quelle.value, fps: form.fps.value });
    const box = $(".schnitt-vorschau", form);
    try {
      const z = await api("GET", "/api/schnitt?" + q);
      const fehlt = z.eintraege.filter((e) => e.typ === "luecke").length;
      box.innerHTML = `<p><b>${z.eintraege.length} Szenen · ${dauerText(z.dauer / z.fps)} min</b>${fehlt ? ` · <span class="warnung">${fehlt} als Platzhalter (FEHLT)</span>` : ""}</p>
        <table class="liste"><thead><tr><th>Szene</th><th>Clip</th><th>Ausschnitt</th><th>Dauer</th></tr></thead><tbody>
        ${z.eintraege.map((e) => `<tr${e.kapitelanfang ? ' style="border-top:2px solid var(--rand)"' : ""}><td class="mono">${esc(e.id)}</td>
          <td>${e.typ === "clip" ? `${esc(e.name)} <span class="hinweis">${e.art === "bearbeitet" ? "v" + esc(e.version || 1) : "roh"}</span>` : `<span class="warnung">FEHLT – ${esc(e.grund)}</span>`}</td>
          <td class="mono">${e.typ === "clip" ? (e.in_out ? `${tc(e.src_in / z.fps)} – ${tc((e.src_in + e.dauer) / z.fps)}` : "ganzer Clip") : "–"}</td>
          <td>${dauerText(e.dauer / z.fps)}</td></tr>`).join("")}</tbody></table>`;
    } catch (e) { box.innerHTML = `<p class="warnung">${esc(e.message)}</p>`; }
  };
  const { wert, form } = await dialog("Export ins Schnittprogramm", `
    <p class="erklaerung">Legt alle Szenen in Skript-Reihenfolge als Timeline an. Pro Szene wird die neueste bearbeitete Version genommen
      (oder Rohmaterial, je nach Auswahl); gesetzte In-/Out-Punkte gelten. Szenen ohne Material werden Platzhalter mit Marker „FEHLT“.</p>
    <div class="schnitt-optionen">
      <label>Umfang<br><select name="umfang"><option value="film">Ganzer Film</option>${kap}</select></label>
      <label>Material<br><select name="quelle"><option value="fallback">bearbeitet, sonst Roh</option><option value="bearbeitet">nur bearbeitet</option><option value="roh">nur Roh</option></select></label>
      <label>Bildrate<br><select name="fps">${[24, 25, 30, 50, 60].map((f) => `<option ${f === 25 ? "selected" : ""} value="${f}">${f} fps${f === 25 ? " (PAL)" : ""}</option>`).join("")}</select></label>
      <label>Format<br><select name="format">
        <option value="kdenlive">Kdenlive-Projekt (.kdenlive)</option>
        <option value="fcpxml">DaVinci Resolve – FCPXML (.fcpxml)</option>
        <option value="edl">EDL CMX3600 (.edl) – universell</option></select></label>
    </div>
    <div class="schnitt-vorschau dialog-liste"><p>Lade Vorschau …</p></div>`,
    [["abbrechen", "Abbrechen"], ["ok", "Exportieren …", "primaer"]],
    (f) => { f.onchange = () => vorschau(f); vorschau(f); });
  if (wert !== "ok") return;
  herunterladen("/export/schnitt?" + new URLSearchParams({ format: form.format.value, umfang: form.umfang.value, quelle: form.quelle.value, fps: form.fps.value }));
}

// ------------------------------------------------------------ Dateien einfügen (Kopie in den Projektordner)
const EINORDNUNG = { roh: "Rohmaterial", bearbeitet: "Bearbeitetes Material", fremd: "Fremdmaterial (Musik, Archiv …)" };
const E = { lage: [], uhr: null, kette: Promise.resolve(), naechsterVersuch: 0, senden: Promise.resolve(), gesendet: 0, nr: 0, letzte: null };
const laufend = (d) => d.zustand === "wartet" || d.zustand === "laeuft";
const einfuegenOffen = () => E.lage.some((a) => a.dateien.some((d) => d.zustand === "fertig" && !d.angehaengt));
const istVollerPfad = (p) => /^(\/|~\/|[A-Za-z]:[\\/]|\\\\)/.test(p);

function szenenAuswahl(wahl) {
  const hier = S.szenen.map((s) => [s.id, s.titel]);
  const ids = new Set(hier.map(([id]) => id));
  const rest = Object.keys(S.status).filter((id) => !ids.has(id)).sort().map((id) => [id, ""]);
  return [...hier, ...rest].map(([id, t]) =>
    `<option value="${esc(id)}" ${id === wahl ? "selected" : ""}>${esc(id)}${t ? " – " + esc(t) : ""}</option>`).join("");
}

/** Abgelegte oder gewählte Dateien: Szene und Einordnung wählen, dann im Hintergrund kopieren. */
async function einfuegenDialog(pfade, ordner = "roh", szene = null) {
  if (!pfade.length) return;
  if ($("#dialog").open) return toast("Bitte erst das offene Fenster schließen, dann noch einmal einfügen.", true);
  const sid = szene || S.aktSzene || (S.szenen[0] && S.szenen[0].id);
  if (!sid) return toast("Dieses Kapitel hat noch keine Szene. Bitte erst eine anlegen.", true);
  const { wert, form } = await dialog(pfade.length === 1 ? "Datei einfügen" : `${pfade.length} Dateien einfügen`,
    `<div class="dialog-liste">${pfade.map((p) => `<div class="mono">${esc(p)}</div>`).join("")}</div>
     <div class="schnitt-optionen">
       <label>Szene<br><select name="szene">${szenenAuswahl(sid)}</select></label>
       <label>Einordnung<br><select name="ordner">${Object.entries(EINORDNUNG).map(([k, t]) =>
         `<option value="${k}" ${k === ordner ? "selected" : ""}>${esc(t)}</option>`).join("")}</select></label>
     </div>
     <p class="erklaerung">Dateien von außerhalb werden in den Projektordner kopiert (<code>material/…</code>), das Original bleibt, wo es ist.
       Was schon im Projekt oder in einem eingetragenen Materialordner liegt, wird nur verknüpft.</p>`,
    [["abbrechen", "Abbrechen"], ["ok", "Einfügen", "primaer"]]);
  if (wert !== "ok") return;
  const p = api("POST", "/api/einfuegen", { pfade, szene: form.szene.value, ordner: form.ordner.value });
  E.senden = p.catch(() => {});  // Schließen wartet darauf, damit der Server den Auftrag sicher kennt
  try { await p; } catch (e) { return toast(e.message, true); }
  E.gesendet++;
  einfuegenPruefen();
}

/** Holt die Lage vom Server und hängt Fertiges an. Überholt eine neuere Abfrage eine ältere, zählt nur die neuere. */
function einfuegenPruefen() {
  clearTimeout(E.uhr);
  E.letzte = einfuegenAbfragen(++E.nr);
  return E.letzte;
}
async function einfuegenAbfragen(nr) {
  let lage;
  try { lage = await api("GET", "/api/einfuegen"); }
  catch { if (nr === E.nr) E.uhr = setTimeout(einfuegenPruefen, 2000); return; }
  if (nr !== E.nr) return E.letzte;  // eine neuere Antwort ist unterwegs: auf die warten, die ältere nicht mehr anwenden
  E.lage = lage;
  kopierenZeichnen();
  E.kette = E.kette.then(einfuegenAnhaengen).catch((e) => console.warn("Einfügen:", e.message));
  await E.kette;
  if (nr === E.nr && E.lage.length) E.uhr = setTimeout(einfuegenPruefen, E.lage.some((a) => a.dateien.some(laufend)) ? 400 : 1500);
}

/** Fertige Dateien an die Szene hängen, die beim Einfügen gewählt war, und erst danach dem Server bestätigen. */
async function einfuegenAnhaengen() {
  if (performance.now() < E.naechsterVersuch) return;
  for (const a of E.lage) {
    const fertig = a.dateien.map((d, i) => [d, i]).filter(([d]) => d.zustand === "fertig" && !d.angehaengt);
    if (fertig.length) {
      if (!(await clipsAnhaengen(a.szene, a.ordner === "bearbeitet" ? "bearbeitet" : "roh", fertig.map(([d]) => d.pfad)))) {
        E.naechsterVersuch = performance.now() + 5000;
        return;
      }
      await api("POST", "/api/einfuegen/angehaengt", { id: a.id, indizes: fertig.map(([, i]) => i) });
      fertig.forEach(([d]) => (d.angehaengt = true));
    }
    if (!a.dateien.some(laufend)) {
      einfuegenMelden(a);
      await api("POST", "/api/einfuegen/angehaengt", { id: a.id, alles: true });
      a.dateien = [];
    }
  }
  E.lage = E.lage.filter((a) => a.dateien.length);
}

async function clipsAnhaengen(sid, art, pfade) {
  const dazu = (d) => {
    let ver = Math.max(0, ...d.clips.filter((c) => c.art === "bearbeitet").map((c) => c.version || 0));
    const da = new Set(d.clips.map((c) => c.pfad));
    const neu = [...new Set(pfade)].filter((p) => !da.has(p))
      .map((p) => ({ id: neueId(), pfad: p, art, version: art === "bearbeitet" ? ++ver : null, kommentare: [] }));
    d.clips.push(...neu);
    return neu.length;
  };
  try {
    if (S.daten && S.daten.id === sid) {
      if (dazu(S.daten)) szeneGeaendert(true);
      await szeneSpeichern();
      if (L.szeneWeg) return true;  // gelöscht: Die Clips hängen an der offenen Fassung, über die gleich entschieden wird
    } else {
      const d = await api("GET", "/api/szene/" + encodeURIComponent(sid));
      if (S.daten && S.daten.id === sid) return clipsAnhaengen(sid, art, pfade);  // inzwischen geöffnet
      if (dazu(d)) await szeneNebenbeiSpeichern(d);
    }
    // Erst bestätigen, was wirklich in der Datei steht: Ein Konflikt kann die Szene ohne die neuen Clips neu geladen haben
    const frisch = await api("GET", "/api/szene/" + encodeURIComponent(sid));
    const ok = pfade.every((p) => frisch.clips.some((c) => c.pfad === p));
    if (S.daten && S.daten.id === sid && !szeneOffen && !szeneUnterwegs) { S.daten = frisch; panelZeichnen(); }
    S.status[sid] = szeneKurz(frisch);
    szenenListeZeichnen();
    return ok;
  } catch (e) {
    if (e.daten && e.daten.weg) {
      toast(`Die Szene ${sid} wurde inzwischen gelöscht. Die eingefügten Dateien liegen im Materialordner, zuordnen kannst du sie über „Material scannen“.`, true);
      return true;
    }
    toast(`Szene ${sid}: Die eingefügten Dateien ließen sich noch nicht eintragen (${e.message}). Neuer Versuch gleich.`, true);
    return false;
  }
}

function einfuegenMelden(a) {
  const ok = a.dateien.filter((d) => d.zustand === "fertig");
  const probleme = a.dateien.filter((d) => d.zustand !== "fertig");
  const kopiert = ok.filter((d) => d.neu).length;
  let t = ok.length ? `${ok.length === 1 ? "1 Datei" : ok.length + " Dateien"} bei ${a.szene} eingefügt`
    + (kopiert === ok.length ? "" : ` (${kopiert} kopiert, ${ok.length - kopiert} nur verknüpft)`) : "";
  const hinweise = [...ok.filter((d) => d.grund), ...probleme].map((d) => `${d.name}: ${d.grund || "nicht eingefügt"}`);
  if (hinweise.length) t += (t ? ". " : "") + hinweise.join(" · ");
  if (t) toast(t, probleme.some((d) => d.zustand !== "abgebrochen") && probleme.length > 0);
}

function kopierenZeichnen() {
  let box = $("#kopieren");
  const alle = E.lage.filter((a) => a.dateien.some(laufend)).flatMap((a) => a.dateien);
  if (!alle.length) { if (box) box.remove(); return; }
  if (!box) {
    box = document.createElement("div");
    box.id = "kopieren";
    document.body.append(box);
    box.addEventListener("click", async (e) => {
      if (!e.target.closest("button")) return;
      try { E.lage = await api("POST", "/api/einfuegen/abbrechen", {}); } catch (x) { toast(x.message, true); }
      einfuegenPruefen();
    });
  }
  const fertig = alle.filter((d) => !laufend(d)).length;
  const gesamt = alle.reduce((s, d) => s + d.groesse, 0);
  const kopiert = alle.reduce((s, d) => s + (d.zustand === "fertig" ? d.groesse : d.kopiert), 0);
  const jetzt = alle.find((d) => d.zustand === "laeuft");
  const pz = gesamt ? Math.floor((kopiert / gesamt) * 100) : 0;
  box.innerHTML = `<div class="text">Kopiere ${jetzt ? `„${esc(jetzt.name)}“` : "…"} in den Projektordner · Datei ${Math.min(fertig + 1, alle.length)} von ${alle.length}</div>
    <div class="zeile"><progress max="100" value="${pz}"></progress><span>${pz} %</span><button class="klein">Abbrechen</button></div>`;
}

// ------------------------------------------------------------ Schnittstelle für die Desktop-App
const offenerStand = () => JSON.stringify([editor.value, S.daten && szenenKern(S.daten)]);
let abschlussNr = 0;
/** Vor dem Schließen, Projektwechsel und Neuladen. true: Alles ist gespeichert, und die Seite nimmt nichts mehr an. */
async function abschliessen() {
  const nr = ++abschlussNr;
  if (L.an) entwurfSenden();  // falls das Speichern hängt
  E.naechsterVersuch = 0;
  await E.senden;
  await einfuegenPruefen();  // fertig kopierte Dateien noch in ihre Szene eintragen
  if (nr !== abschlussNr) return false;
  let vorher;
  do {
    vorher = offenerStand();
    await SP.speichern();
    if (nr !== abschlussNr) return false;
  } while (SP.istUngespeichert() && offenerStand() !== vorher);  // währenddessen weitergetippt
  if (SP.istUngespeichert()) return false;
  document.body.inert = true;
  return true;
}

window.SP = {
  abschliessen,
  weiterarbeiten: () => { abschlussNr++; document.body.inert = false; },
  verlassen: () => { verlassen = true; },
  ansicht: (n) => zeigeAnsicht(n),
  modus: (m) => modusSetzen(m || (S.modus === "edit" ? "lesen" : "edit")),
  speichern: async () => { await kapitelVerlassen(); await szeneVerlassen(true); },  // ohne Nachfrage, z. B. beim Schließen
  vonHand: vonHandSpeichern,
  istUngespeichert: () => kapitelOffen() || szeneOffen || szeneUnterwegs || einfuegenOffen() || (L.an && L.lage.ueberschneidungen.length > 0),
  einfuegen: (pfade) => einfuegenDialog(pfade),
  rueckgaengig: (wiederholen) => rueckgaengig(wiederholen),
  live: () => liveDialog(),
  liveSetzen: (an) => liveSetzen({ an }),
  neueSzene: () => { zeigeAnsicht("skript"); $("#szene-einfuegen").click(); },
  neuesKapitel: () => { zeigeAnsicht("skript"); $("#neues-kapitel").click(); },
  schnittExport: () => schnittDialog(),
  meldung: (t, f) => toast(t, f),
};
if (window.SP_DESKTOP) document.body.classList.add("desktop");
$("#schnitt-export-link").addEventListener("click", (e) => { e.preventDefault(); $("#exportmenue").open = false; schnittDialog(); });
