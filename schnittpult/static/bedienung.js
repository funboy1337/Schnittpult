/* Rechtsklick-Menüs, Umbenennen und Verschieben. Wird als letztes geladen und startet die Seite. */
"use strict";

// ------------------------------------------------------------ Das Menü
// Ein Eintrag: {text, tu, kuerzel?, aus?: "Grund, warum es gerade nicht geht", an?: Häkchen, farbe?, unter?: Einträge oder Funktion}
// oder "-" für einen Trenner. Bedienbar mit Maus, Pfeiltasten, Enter und Esc.
const MENUE = { offen: [], vorher: null, feldAktiv: null };
const MAC = /Mac/.test(navigator.platform);

function menueZu(zurueck = true) {
  if (!MENUE.offen.length) return;
  MENUE.offen.forEach((m) => m.remove());
  MENUE.offen = [];
  if (zurueck && MENUE.vorher && MENUE.vorher.isConnected) MENUE.vorher.focus({ preventScroll: true });
  MENUE.vorher = null;
}

function menueZeigen(eintraege, x, y) {
  menueZu(false);
  MENUE.vorher = document.activeElement === document.body ? null : document.activeElement;
  menueBauen(eintraege, { left: x, right: x, top: y, bottom: y }, 0);
}

function menueBauen(eintraege, neben, ebene) {
  MENUE.offen.splice(ebene).forEach((m) => m.remove());
  const m = document.createElement("div");
  m.className = "rkmenue";
  m.setAttribute("role", "menu");
  for (const e of eintraege) {
    if (e === "-") { if (m.lastElementChild && m.lastElementChild.tagName !== "HR") m.append(document.createElement("hr")); continue; }
    const b = document.createElement("button");
    b.type = "button";
    b.setAttribute("role", "menuitem");
    b.tabIndex = -1;
    b.innerHTML = `<span class="haken">${e.an ? "✓" : ""}</span>${e.farbe ? `<i class="punkt" style="--f:${esc(e.farbe)}"></i>` : ""}<span class="text">${esc(e.text)}${e.aus ? `<small>${esc(e.aus)}</small>` : ""}</span>
      <span class="rand">${e.unter ? "▸" : esc(e.kuerzel || "")}</span>`;
    if (e.aus) b.setAttribute("aria-disabled", "true");
    if (e.unter) b.setAttribute("aria-haspopup", "menu");
    b.eintrag = e;
    m.append(b);
  }
  if (m.lastElementChild && m.lastElementChild.tagName === "HR") m.lastElementChild.remove();
  document.body.append(m);
  MENUE.offen.push(m);
  const r = m.getBoundingClientRect(), B = document.documentElement.clientWidth, H = document.documentElement.clientHeight;
  const links = ebene ? (neben.right + r.width <= B ? neben.right - 2 : neben.left - r.width + 2) : Math.min(neben.left, B - r.width - 4);
  const oben = ebene ? neben.top - 5 : neben.top + r.height <= H ? neben.top : neben.top - r.height;
  m.style.left = Math.max(4, links) + "px";
  m.style.top = Math.max(4, Math.min(oben, H - r.height - 4)) + "px";
  const erstes = $("button:not([aria-disabled])", m) || $("button", m);
  if (erstes) erstes.focus({ preventScroll: true });
  m.addEventListener("mousemove", (ev) => {
    const b = ev.target.closest("button");
    if (!b || b === document.activeElement) return;
    b.focus({ preventScroll: true });
    if (b.eintrag.unter && !b.eintrag.aus) untermenue(b); else MENUE.offen.splice(ebene + 1).forEach((x) => x.remove());
  });
  m.addEventListener("click", (ev) => { const b = ev.target.closest("button"); if (b) menueWaehlen(b); });
  m.addEventListener("contextmenu", (ev) => ev.preventDefault());
  return m;
}

function untermenue(b, hinein = false) {
  const ebene = MENUE.offen.indexOf(b.parentElement) + 1;
  const e = typeof b.eintrag.unter === "function" ? b.eintrag.unter() : b.eintrag.unter;
  menueBauen(e.length ? e : [{ text: "Nichts vorhanden", aus: " " }], b.getBoundingClientRect(), ebene).eltern = b;
  if (!hinein) b.focus({ preventScroll: true });
}
function menueWaehlen(b) {
  const e = b.eintrag;
  if (e.aus) return;
  if (e.unter) return untermenue(b, true);
  menueZu();
  Promise.resolve().then(e.tu).catch((x) => toast(x.message, true));
}

document.addEventListener("keydown", (ev) => {
  if (MENUE.offen.length) {
    const m = MENUE.offen[MENUE.offen.length - 1], alle = $$("button", document.activeElement.closest(".rkmenue") || m);
    const i = alle.indexOf(document.activeElement), b = alle[i];
    const hin = (n) => alle[(n + alle.length) % alle.length].focus({ preventScroll: true });
    ev.preventDefault(); ev.stopImmediatePropagation();
    switch (ev.key) {
      case "ArrowDown": return hin(i + 1);
      case "ArrowUp": return hin(i < 0 ? -1 : i - 1);
      case "Home": return hin(0);
      case "End": return hin(-1);
      case "ArrowRight": return b && b.eintrag.unter && !b.eintrag.aus ? untermenue(b, true) : undefined;
      case "ArrowLeft": case "Escape":
        if (MENUE.offen.length > 1) {
          const u = MENUE.offen.pop();
          u.remove();
          return u.eltern.focus({ preventScroll: true });
        }
        return ev.key === "Escape" ? menueZu() : undefined;
      case "Enter": case " ": return b && menueWaehlen(b);
      case "Tab": return menueZu();
    }
    return;
  }
  if (ev.key === "ContextMenu" || (ev.key === "F10" && ev.shiftKey)) {
    const el = document.activeElement;
    MENUE.feldAktiv = el;
    const eintraege = menueFuer(el);
    if (!eintraege) return;
    ev.preventDefault();
    MENUE.taste = performance.now();
    const r = el.getBoundingClientRect();
    if (el !== editor) return menueZeigen(eintraege, r.left + 20, Math.min(r.bottom, r.top + 40));
    hintergrundZeichnen();
    menueZeigen(eintraege, r.left + 40, Math.max(r.top, Math.min(r.bottom - 40, r.top + yVon(editor.selectionEnd) - editor.scrollTop + 22)));
  }
}, true);
// Rechtsklick auf eine Notiz: ihr Menü. Wird gerade darin geschrieben, bleibt es beim gewöhnlichen Menü für Text.
document.addEventListener("mousedown", (e) => {
  if (e.button !== 2 && !(MAC && e.ctrlKey)) return;
  MENUE.feldAktiv = document.activeElement;
  if (e.target.classList.contains("notiz-feld") && e.target !== document.activeElement) e.preventDefault();
}, true);
document.addEventListener("mousedown", (e) => { MENUE.taste = -1e9; if (!e.target.closest(".rkmenue")) menueZu(false); }, true);
window.addEventListener("blur", () => menueZu(false));
window.addEventListener("resize", () => menueZu(false));
document.addEventListener("wheel", (e) => { if (!e.target.closest(".rkmenue")) menueZu(false); }, { capture: true, passive: true });

document.addEventListener("contextmenu", (e) => {
  if (performance.now() - (MENUE.taste || -1e9) < 600) { e.preventDefault(); return; }  // die Menütaste hat es schon geöffnet
  const eintraege = $("#dialog").open ? null : menueFuer(e.target);
  if (!eintraege) return;
  e.preventDefault();
  menueZeigen(eintraege, e.clientX, e.clientY);
});
// Der kleine Knopf „⋯“ öffnet dasselbe Menü
document.addEventListener("click", (e) => {
  const b = e.target.closest(".mehr");
  if (!b) return;
  e.preventDefault(); e.stopImmediatePropagation();
  const eintraege = b.id === "text-mehr" ? textMenue() : menueFuer(b.parentElement);
  if (!eintraege) return;
  const r = b.getBoundingClientRect();
  menueZeigen(eintraege, r.left, r.bottom + 2);
}, true);
for (const l of ["#kapitelliste", "#szenenliste"]) $(l).addEventListener("keydown", (e) => {
  if (e.key === "Enter" && e.target.tagName === "LI") e.target.click();
});

/** Welches Menü gehört zu dieser Stelle? null: das gewöhnliche Menü (Eingabefelder, freie Flächen) */
function menueFuer(el) {
  if (!el || !el.closest) return null;
  if (el === editor) return textMenue();
  const n = el.closest(".notiz-eintrag");
  if (n && !(el.matches("textarea") && MENUE.feldAktiv === el)) return notizMenue(n.dataset.notiz);
  if (el.matches("input, textarea, select")) return null;
  const k = el.closest("#kapitelliste li[data-datei]"), s = el.closest("#szenenliste li[data-sid]"), c = el.closest(".clip");
  if (k) return kapitelMenue(k.dataset.datei);
  if (s) return szenenMenue(s.dataset.sid, Number(s.dataset.start));
  if (c && S.daten) return clipMenue(S.daten.clips.find((x) => x.id === c.dataset.clip));
  return null;
}

// ------------------------------------------------------------ Text im Editor ändern (mit Rückgängig)
function textErsetzen(neu, von, bis = von) {
  const u = unterschied(editor.value, neu);
  editor.setRangeText(u.neu, u.a, u.a + u.weg.length, "preserve");
  editor.setSelectionRange(von, bis);
  editor.dispatchEvent(new Event("input"));
}
const zeilenAnfang = (z, i) => z.slice(0, i).join("\n").length + (i ? 1 : 0);

function auswahl() {
  const von = editor.selectionStart, bis = editor.selectionEnd, text = editor.value.slice(von, bis);
  const erste = editor.value.slice(0, von).split("\n").length - 1, letzte = erste + text.split("\n").length - 1;
  return { von, bis, text, erste, letzte };
}

function textMenue() {
  const a = auswahl(), sz = szeneBeiZeile(zeileAmCursor());
  const gesperrt = editor.readOnly ? "Es ist kein Kapitel geladen" : "";
  const fenster = window.SP_DESKTOP ? "" : "Nur im Programmfenster, sonst mit Strg+V";
  if (a.text.trim()) {
    const kopf = editor.value.split("\n").slice(a.erste, a.letzte + 1).some((z) => /^\s*:::/.test(z));
    return [
      ...Object.keys(FORMATE).map((f) => ({ text: FORMAT_NAME[f], kuerzel: taste(FORMAT_TASTE[f]), tu: () => formatieren(f), aus: gesperrt })), "-",
      { text: "Notiz dazu …", tu: notizZurAuswahl, aus: gesperrt || stelleAusAuswahl().fehler || "" },
      { text: "Neue Szene daraus", tu: neueSzeneAusAuswahl, aus: gesperrt || (kopf ? "Die Auswahl geht über den Rand einer Szene" : "") }, "-",
      { text: "Ausschneiden", kuerzel: taste("X"), tu: () => fensterBefehl("cut"), aus: gesperrt },
      { text: "Kopieren", kuerzel: taste("C"), tu: () => fensterBefehl("copy") },
      { text: "Einfügen", kuerzel: taste("V"), tu: () => fensterBefehl("paste"), aus: gesperrt || fenster },
    ];
  }
  return [
    { text: "Neue Szene hier", tu: () => $("#szene-einfuegen").click(), aus: gesperrt },
    { text: sz ? `Szene ${sz.id} löschen` : "Szene löschen", tu: () => szeneLoeschen(sz.id, sz.start), aus: gesperrt || (sz ? "" : "Der Cursor steht in keiner Szene") }, "-",
    { text: "Einfügen", kuerzel: taste("V"), tu: () => fensterBefehl("paste"), aus: gesperrt || fenster },
  ];
}
const taste = (t) => (MAC ? "⌘" + t.replace("Umschalt+", "⇧") : "Strg+" + t);

/** Ausschneiden, Kopieren und Einfügen erledigt das Programmfenster: Die Seite selbst darf nicht an die Zwischenablage. */
async function fensterBefehl(befehl, mehr = {}) {
  if (befehl === "cut" || befehl === "copy" || befehl === "paste") {
    editor.focus({ preventScroll: true });
    if (!window.SP_DESKTOP) return document.execCommand(befehl);
  }
  await api("POST", "/api/fenster", { befehl, ...mehr });
}

function formatieren(art) {
  if (editor.readOnly) return;
  let { von, bis } = auswahl();
  const t = editor.value;
  if (von === bis) {  // ohne Auswahl: das Wort, in dem der Cursor steht
    while (von > 0 && wortZeichen(t[von - 1])) von--;
    while (bis < t.length && wortZeichen(t[bis])) bis++;
  }
  const r = formatUmschalten(t, von, bis, art);
  if (r.fehler) return toast(r.fehler);
  const oben = editor.scrollTop;
  textErsetzen(r.text, r.von, r.bis);
  editor.focus({ preventScroll: true });
  editor.scrollTop = oben;
}
editor.addEventListener("keydown", (e) => {
  if (!(MAC ? e.metaKey : e.ctrlKey) || e.altKey) return;
  const art = e.shiftKey ? { h: "h" }[e.key.toLowerCase()] : { b: "b", i: "i", u: "u" }[e.key.toLowerCase()];
  if (!art) return;
  e.preventDefault();
  formatieren(art);
});

async function neueSzeneId() {
  return (await api("POST", "/api/szenen-id", { ids: S.szenen.map((s) => s.id) })).id;
}
async function neueSzeneAusAuswahl() {
  const vorher = editor.value, a = auswahl(), id = await neueSzeneId();
  if (editor.value !== vorher || editor.readOnly) return;
  const inhalt = a.text.replace(/^\n+|\s+$/g, "");
  // Wurden ganze Zeilen ausgewählt, bleibt keine leere zurück
  let { von, bis } = a;
  if ((von === 0 || vorher[von - 1] === "\n") && vorher[bis] === "\n") bis++;
  const rest = vorher.slice(0, von) + vorher.slice(bis), z = rest.split("\n");
  const drin = szeneBeiZeile(a.erste);
  let p = drin ? szenenParsen(rest).find((s) => s.start === drin.start).ende + 1 : rest.slice(0, von).split("\n").length - 1;
  if (!drin && z[p] && z[p].trim() && von > 0 && rest[von - 1] !== "\n") p++;
  const block = [`::: szene ${id} "Neue Szene"`, ...inhalt.split("\n"), ":::"];
  if (p > 0 && z[p - 1].trim()) block.unshift("");
  if (p < z.length && z[p].trim() || p >= z.length) block.push("");
  const neu = [...z.slice(0, p), ...block, ...z.slice(p)], i = neu.findIndex((x) => x.startsWith(`::: szene ${id} `));
  const titel = zeilenAnfang(neu, i) + neu[i].indexOf('"') + 1;
  textErsetzen(neu.join("\n"), titel, titel + "Neue Szene".length);
  zeileZeigen(titel);
  kapitelSpeichern();
  toast(`Szene ${id} angelegt. Der Titel ist markiert, einfach überschreiben.`);
}

// ------------------------------------------------------------ Kapitel
function kapitelMenue(datei) {
  const i = S.kapitel.findIndex((k) => k.datei === datei);
  return [
    { text: "Umbenennen …", tu: () => kapitelUmbenennen(datei) },
    { text: "Nach oben", tu: () => kapitelVerschieben(datei, -1), aus: i > 0 ? "" : "Es ist schon das erste" },
    { text: "Nach unten", tu: () => kapitelVerschieben(datei, 1), aus: i < S.kapitel.length - 1 ? "" : "Es ist schon das letzte" }, "-",
    { text: "Neues Kapitel …", tu: () => $("#neues-kapitel").click() }, "-",
    { text: "Löschen …", tu: () => kapitelLoeschen(datei) },
  ];
}
async function kapitelVerschieben(datei, richtung) {
  let r;
  try { r = await api("POST", "/api/ordnen", { was: "kapitel_verschieben", datei, richtung }); } catch (e) { return toast(e.message, true); }
  S.kapitel = r.kapitel;
  kapitelListeZeichnen();
  if (!L.an) S.projektVersion = (await api("GET", "/api/projekt")).version;
}
async function kapitelUmbenennen(datei) {
  const k = S.kapitel.find((x) => x.datei === datei);
  if (!k) return;
  const titel = ((await eingabe("Kapitel umbenennen", "Neuer Titel:", k.titel)) || "").replace(/\s+/g, " ").trim();
  if (!titel || titel === k.titel) return;
  if (datei !== S.akt) {
    try { await api("POST", "/api/ordnen", { was: "kapitel_umbenennen", datei, titel }); } catch (e) { return toast(e.message, true); }
    return allesAuffrischen();
  }
  if (editor.readOnly) return;
  const z = editor.value.split("\n"), i = z.findIndex((x) => x.startsWith("# "));
  if (i < 0) z.unshift(`# ${titel}`, ""); else z[i] = `# ${titel}`;
  const zeile = Math.max(0, i), pos = zeilenAnfang(z, zeile) + z[zeile].length;
  textErsetzen(z.join("\n"), pos);
  await kapitelSpeichern();
}

// ------------------------------------------------------------ Szenen
const szeneBei = (sid, start) => S.szenen.find((s) => s.id === sid && s.start === start) || S.szenen.find((s) => s.id === sid);

function szenenMenue(sid, start) {
  const i = S.szenen.indexOf(szeneBei(sid, start)), status = (S.status[sid] || {}).status || "geplant";
  const andere = S.kapitel.filter((k) => k.datei !== S.akt);
  const gesperrt = editor.readOnly ? "Es wird noch gearbeitet" : "";
  return [
    { text: "Umbenennen …", tu: () => szeneUmbenennen(sid, start), aus: gesperrt },
    { text: "Status", unter: S.konfig.status.map((s) => ({ text: s.name, farbe: s.farbe, an: s.id === status, tu: () => statusSetzen(sid, s.id) })) }, "-",
    { text: "Nach oben", tu: () => szeneTauschen(sid, start, -1), aus: gesperrt || (i > 0 ? "" : "Sie ist schon die erste im Kapitel") },
    { text: "Nach unten", tu: () => szeneTauschen(sid, start, 1), aus: gesperrt || (i < S.szenen.length - 1 ? "" : "Sie ist schon die letzte im Kapitel") },
    { text: "In anderes Kapitel", aus: gesperrt || (andere.length ? "" : "Es gibt kein anderes"),
      unter: andere.map((k) => ({ text: k.titel, tu: () => szeneInKapitel(sid, start, k) })) }, "-",
    { text: "Löschen", tu: () => szeneLoeschen(sid, start), aus: gesperrt },
  ];
}

async function szeneUmbenennen(sid, start) {
  const s = szeneBei(sid, start);
  if (!s) return;
  const titel = await eingabe(`Szene ${sid} umbenennen`, "Neuer Titel:", s.titel);
  const t = szeneBei(sid, start);
  if (titel === null || !t || editor.readOnly) return;
  const neu = titel.replace(/"/g, "'").replace(/\s+/g, " ").trim();  // " begrenzt den Titel im Skript
  const z = editor.value.split("\n"), m = /^(\s*:::\s*szene\s+[A-Za-z0-9][A-Za-z0-9_\-]*)(\s*"[^"]*")?(.*)$/i.exec(z[t.start]);
  if (!m || neu === t.titel) return;
  z[t.start] = `${m[1]} "${neu}"${m[3]}`;
  const pos = zeilenAnfang(z, t.start) + m[1].length + 3 + neu.length;
  textErsetzen(z.join("\n"), pos);
  textGeaendert(true);
  if (S.daten && S.daten.id === sid) panelAngleichen();
  await kapitelSpeichern();
}

/** Mit der Szene darüber oder darunter tauschen. Text, der zwischen den Szenen steht, bleibt an seinem Platz. */
async function szeneTauschen(sid, start, richtung) {
  const i = S.szenen.indexOf(szeneBei(sid, start)), j = i + richtung;
  if (i < 0 || !S.szenen[j] || editor.readOnly) return;
  const a = S.szenen[Math.min(i, j)], b = S.szenen[Math.max(i, j)], z = editor.value.split("\n");
  const block = (s) => {  // ohne „:::“ endet eine Szene nur, weil die nächste beginnt; nach dem Tausch verschluckte sie, was folgt
    const x = z.slice(s.start, s.ende + 1);
    if (SZENE_ENDE.test(x[x.length - 1].trim())) return x;
    while (x.length > 1 && !x[x.length - 1].trim()) x.pop();
    return [...x, ":::"];
  };
  const A = block(a), B = block(b), mitte = z.slice(a.ende + 1, b.start);
  const zwischen = mitte.length ? mitte : [""];
  const neu = [...z.slice(0, a.start), ...B, ...zwischen, ...A, ...z.slice(b.ende + 1)];
  const zeile = richtung < 0 ? a.start : a.start + B.length + zwischen.length;
  textErsetzen(neu.join("\n"), Math.min(zeilenAnfang(neu, zeile + 1), neu.join("\n").length));
  textGeaendert(true);
  springeZuSzene(sid);
  await kapitelSpeichern();
}

async function szeneInKapitel(sid, start, k) {
  const datei = S.akt, titel = (S.kapitel.find((x) => x.datei === datei) || {}).titel;
  const verschieben = async (von, nach, mehr) => {
    const r = await gesperrt(async () => {
      const e = await api("POST", "/api/ordnen", { was: "szene_verschieben", von, sid, nach, ...mehr });
      if (e.kapitel === S.akt) {
        if (S.daten && S.daten.id === sid) panelLeeren();
        kapitelUebernehmen(e.text, e.version);
      }
      return e;
    });
    if (!r) return null;
    await allesAuffrischen();
    if (nach === S.akt) {
      const da = await api("GET", "/api/kapitel/" + encodeURIComponent(nach));
      if (!kapitelOffen() && S.akt === nach) kapitelUebernehmen(da.text, da.version);
    }
    if (!S.daten) await nachbarWaehlen();
    return r;
  };
  const gleiche = S.szenen.filter((s) => s.id === sid);
  const r = await verschieben(datei, k.datei, { version: S.version, nr: Math.max(0, gleiche.findIndex((s) => s.start === start)) });
  const zurueck = async () => {
    const eingaben = PK.eingaben;
    if (!(await verschieben(k.datei, datei, { stelle: r.stelle }))) return;
    toast(`Szene ${sid} ist wieder in „${titel}“.`);
    if (PK.eingaben === eingaben) springeZuSzene(sid);  // sonst wird schon woanders weitergearbeitet
  };
  if (r) geloeschtMelden(`Szene ${sid} steht jetzt am Ende von „${k.titel}“`, null, zurueck);
}

/** Ändert die Daten einer Szene, ob sie gerade offen ist oder nicht. */
async function anSzene(sid, tu) {
  if (S.daten && S.daten.id === sid) { tu(S.daten); szeneGeaendert(); panelAngleichen(); return szeneSpeichern(); }
  const d = await api("GET", "/api/szene/" + encodeURIComponent(sid));
  if (S.daten && S.daten.id === sid) return anSzene(sid, tu);
  tu(d);
  await szeneNebenbeiSpeichern(d);
}
async function statusSetzen(sid, status) {
  await anSzene(sid, (d) => { d.status = status; });
  S.status[sid] = { ...(S.status[sid] || { clips: 0 }), status };
  hintergrundZeichnen(); szenenListeZeichnen();
  if (S.modus === "lesen") lesenZeichnen();
}

// ------------------------------------------------------------ Clips
function clipArt(c, art) {
  if (c.art === art) return;
  c.art = art;
  if (art === "bearbeitet" && !c.version)
    c.version = Math.max(0, ...S.daten.clips.filter((x) => x.art === "bearbeitet" && x !== c).map((x) => x.version || 0)) + 1;
  szeneGeaendert(true);
}

function clipMenue(c) {
  if (!c) return null;
  const fehlt = c._papierkorb ? "Die Datei liegt im Papierkorb" : c._vorhanden === false ? "Die Datei ist nicht da" : "";
  const fenster = fehlt || (window.SP_DESKTOP ? "" : "Nur im Programmfenster");
  const ziele = S.szenen.filter((s) => s.id !== S.daten.id);
  return [
    { text: "Abspielen", tu: () => $(`.clip[data-clip="${CSS.escape(c.id)}"] .bild`, panel).click(), aus: fehlt },
    { text: "In anderem Programm öffnen", tu: () => fensterBefehl("oeffnen", { pfad: c.pfad }), aus: fenster },
    { text: "Im Ordner zeigen", tu: () => fensterBefehl("ordner", { pfad: c.pfad }), aus: fenster }, "-",
    { text: "In andere Szene", unter: [
      ...ziele.map((s) => ({ text: `${s.id} ${s.titel}`, farbe: farbe(s.id), tu: () => clipInSzene(c, s.id) })), "-",
      { text: "In einem anderen Kapitel …", tu: () => clipInSzeneFragen(c), aus: S.kapitel.length > 1 ? "" : "Es gibt kein anderes" }] },
    c.art === "bearbeitet" ? { text: "Als Rohmaterial einordnen", tu: () => clipArt(c, "roh") } : { text: "Als Bearbeitet einordnen", tu: () => clipArt(c, "bearbeitet") }, "-",
    { text: "Aus der Szene entfernen", tu: () => teilLoeschen({ liste: "clips", kennung: c.id }, `„${dateiname(c.pfad)}“ aus ${S.daten.id} entfernt`) },
    c._papierkorb ? { text: "Datei aus dem Papierkorb holen", tu: () => zurueckholen(c._papierkorb) }
      : { text: "Datei in den Papierkorb legen …", tu: () => dateiLoeschen(c.pfad),
        aus: fehlt || (c._im_projekt ? "" : "Sie liegt außerhalb des Projektordners. Dort löscht das Schnittpult nichts") },
  ];
}

async function clipInSzeneFragen(c) {
  const u = await api("GET", "/api/uebersicht");
  const { wert, form } = await dialog("In welche Szene?", `<p>„${esc(dateiname(c.pfad))}“ kommt samt Kommentaren und Quellraster-Zeilen dorthin.</p>
    <p><select name="s" style="width:100%">${u.kapitel.filter((k) => k.datei !== S.akt && k.szenen.length).map((k) => `<optgroup label="${esc(k.titel)}">${k.szenen.map((s) =>
      `<option value="${esc(s.id)}">${esc(s.id)} ${esc(s.titel)}</option>`).join("")}</optgroup>`).join("")}</select></p>`,
    [["abbrechen", "Abbrechen"], ["ok", "Verschieben", "primaer"]]);
  if (wert === "ok" && form.s.value) await clipInSzene(c, form.s.value);
}
async function clipInSzene(c, nach) {
  const von = S.daten.id;
  const verschieben = async (a, b, mehr) => {
    S.offenePlayer.delete(c.id);
    const r = await gesperrt(async () => {
      const e = await api("POST", "/api/ordnen", { was: "clip_verschieben", von: a, clip: c.id, nach: b, ...mehr });
      if (S.daten) await szeneNeuLaden(S.daten.id);
      return e;
    });
    if (r) await allesAuffrischen();
    return r;
  };
  const r = await verschieben(von, nach, { version: S.daten.version });
  if (r) geloeschtMelden(`„${dateiname(c.pfad)}“ gehört jetzt zu ${nach}`, null, async () => {
    if (await verschieben(nach, von, { stelle: r.stelle })) toast(`„${dateiname(c.pfad)}“ ist wieder bei ${von}.`);
  });
}

start().catch((e) => { document.body.innerHTML = `<p style="padding:30px">Fehler beim Start: ${esc(e.message)}</p>`; });
