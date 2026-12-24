/* Papierkorb in der Oberfläche. Die Schritte auf dem Datenträger macht der Datenteil (papierkorb.py) in einem Zug.
   Hier: vorher speichern, sperren, das Ergebnis einsetzen, Rückgängig anbieten. Wird nach app.js geladen. */
"use strict";

const PK = { liste: { eintraege: [], reste: [] }, letzte: null, arbeitet: false, eingaben: 0 };
const ART = {
  kapitel: ["📖", "Kapitel"], szene: ["🎬", "Szene"], clip: ["🎞", "Clip-Zuordnung"], kommentar: ["💬", "Kommentar"],
  raster: ["▦", "Zeile im Quellraster"], notiz: ["📝", "Notiz"], datei: ["📼", "Datei"], daten: ["🗂", "Szenendaten"],
};

/** Speichert Offenes und führt fn aus, ohne dass inzwischen jemand weitertippt. Fehler werden gezeigt; dann null. */
async function gesperrt(fn, szeneDarfOffenSein = false) {
  if (PK.arbeitet || (S.akt && editor.readOnly)) { toast("Einen Moment, es wird noch gearbeitet.", true); return null; }
  PK.arbeitet = true;
  editor.readOnly = true;
  panel.inert = true;
  let erg = null, fehler = null;
  try {
    await kapitelSpeichern();
    if (!szeneDarfOffenSein) await szeneSpeichern();
    if (kapitelOffen() || L.konflikt || L.weg) throw new Error("Das Kapitel ist noch nicht gespeichert. Bitte erst das klären.");
    if (!szeneDarfOffenSein && (szeneOffen || L.szeneKonflikt)) throw new Error("Die Szene rechts ist noch nicht gespeichert. Bitte erst das klären.");
    await reihe("kapitel", () => reihe("szene", async () => {
      try { erg = await fn(); } catch (e) { fehler = e; }
    }));
    if (fehler) throw fehler;
    return erg;
  } catch (e) {
    if (e.daten && e.daten.kapitel_fehlt) throw e;
    toast(e.message, true);
    return null;
  } finally {
    PK.arbeitet = false;
    editor.readOnly = !S.akt;
    panel.inert = false;
  }
}

/** Vom Datenteil geänderter Text des offenen Kapitels. Cursor, Scrollstand und Rückgängig bleiben. */
function kapitelUebernehmen(text, version) {
  const alt = editor.value;
  if (alt !== text) {
    const a = alt.split("\n"), b = text.split("\n"), n = Math.min(a.length, b.length);
    let v = 0, h = 0;
    while (v < n && a[v] === b[v]) v++;
    while (h < n - v && a[a.length - 1 - h] === b[b.length - 1 - h]) h++;
    stueckeAnwenden([[v, a.length - h, b.slice(v, b.length - h)]], text);
  }
  S.version = version;
  S.gespeicherterText = text;
  L.geparkt = null;
  speicherAnzeige("gespeichert");
}

/** Listen auffrischen. Mit Live-Abgleich kommt das meiste ohnehin von selbst. */
async function allesAuffrischen() {
  const [p, st] = await Promise.all([api("GET", "/api/projekt"), api("GET", "/api/szenen")]);
  S.kapitel = p.kapitel;
  S.status = st;
  kapitelListeZeichnen();
  if (S.akt) textGeaendert(true);
  papierkorbHolen();
}

function panelLeeren() {
  clearTimeout(szeneSpeicherTimer);
  S.daten = null; szeneOffen = false;
  L.szeneKonflikt = L.szeneWeg = L.verschwunden = null;
  leistenZeichnen();
}
/** Die Szene im Panel steht nicht mehr im Text: die nächste zeigen. */
async function nachbarWaehlen(zeile) {
  const s = szeneBeiZeile(zeile ?? zeileAmCursor()) || S.szenen.find((x) => x.start >= (zeile ?? zeileAmCursor())) || S.szenen[S.szenen.length - 1];
  S.aktSzene = null;
  await szeneWaehlen(s ? s.id : null);
}
async function szeneNeuLaden(sid) {
  if (!S.daten || S.daten.id !== sid) return;
  const d = await api("GET", "/api/szene/" + encodeURIComponent(sid));
  if (S.daten && S.daten.id === sid && !szeneOffen) panelAngleichen(d);
}

const andereHier = (feld, wert) => (L.an && L.lage ? L.lage.anwesend.filter((a) => a[feld] === wert).map((a) => a.name) : []);
async function trotzdem(was, namen) {
  if (!namen.length) return true;
  const { wert } = await dialog(`${was} löschen?`,
    `<p class="warnung">⚠ ${esc(namen.join(" und "))} ${namen.length > 1 ? "haben" : "hat"} das gerade offen.</p>
     <p>Gelöschtes liegt ${PK.liste.aufheben || 30} Tage im Papierkorb. Dort können es alle wiederherstellen.</p>`,
    [["abbrechen", "Abbrechen"], ["ok", "Trotzdem löschen", "primaer"]]);
  return wert === "ok";
}

// ------------------------------------------------------------ Löschen
function geloeschtMelden(text, id, zurueck) {
  const tu = async () => {
    if (PK.letzte !== tu) return;
    PK.letzte = null;
    $("#toast").hidden = true;
    await zurueck();
  };
  PK.letzte = tu;
  tu.id = id;
  toastMitKnopf(text, "Rückgängig", tu);
  papierkorbHolen();
}
for (const art of ["keydown", "mousedown"]) document.addEventListener(art, () => { PK.eingaben++; }, true);
// Strg+Z meint das Löschen nur, solange danach nichts eingegeben wurde
document.addEventListener("input", () => { PK.letzte = null; }, true);

async function szeneLoeschen(sid, start = null, wiederholt = false) {
  const datei = S.akt;
  if (!S.szenen.some((s) => s.id === sid) || !(await trotzdem(`Szene ${sid}`, andereHier("szene", sid)))) return;
  const r = await gesperrt(async () => {
    const gleiche = S.szenen.filter((s) => s.id === sid);
    const nr = Math.max(0, gleiche.findIndex((s) => s.start === start));
    const e = await api("POST", "/api/papierkorb/loeschen", {
      art: "szene", kapitel: datei, szene: sid, nr, version: S.version, szene_version: S.daten && S.daten.id === sid ? S.daten.version : null,
    });
    const zeile = gleiche[nr].start;
    if (S.daten && S.daten.id === sid) panelLeeren();
    kapitelUebernehmen(e.text, e.version);
    if (!wiederholt) verlauf.vor = [];
    verlauf.zurueck.push({ a: Math.min(editor.value.length, editor.selectionStart), weg: "", neu: "", loeschung: e.id, sid });
    return { ...e, zeile };
  });
  if (!r) return;
  await allesAuffrischen();
  if (!S.daten) await nachbarWaehlen(r.zeile);
  geloeschtMelden(`Szene ${sid} gelöscht`, r.id, () => loeschungZurueck(r.id, sid));
}

/** Rückgängig für eine gelöschte Szene, über Strg+Z im Text oder den Knopf in der Meldung. */
async function loeschungZurueck(id, sid) {
  const r = await zurueckholen(id);
  if (!r) return;
  verlauf.zurueck = verlauf.zurueck.filter((e) => e.loeschung !== id);
  if (r.kapitel === S.akt) verlauf.vor.push({ a: 0, weg: "", neu: "", loeschung: id, sid: r.szene || sid });
}

async function kapitelLoeschen(datei) {
  const k = S.kapitel.find((x) => x.datei === datei);
  if (!k) return;
  const n = datei === S.akt ? S.szenen.length : ((await api("GET", "/api/uebersicht")).kapitel.find((x) => x.datei === datei) || { szenen: [] }).szenen.length;
  const da = andereHier("kapitel", datei);
  const { wert } = await dialog("Kapitel löschen?",
    `<p>„<b>${esc(k.titel)}</b>“ kommt mit ${n === 1 ? "seiner Szene" : `seinen ${n} Szenen`}, allen Notizen und Clip-Zuordnungen in den Papierkorb.
       Videodateien bleiben liegen.</p>
     ${da.length ? `<p class="warnung">⚠ ${esc(da.join(" und "))} ${da.length > 1 ? "haben" : "hat"} es gerade offen.</p>` : ""}
     <p class="erklaerung">Dort liegt es ${PK.liste.aufheben || 30} Tage und lässt sich wiederherstellen.</p>`,
    [["abbrechen", "Abbrechen"], ["ok", "In den Papierkorb", "primaer"]]);
  if (wert !== "ok") return;
  const offen = datei === S.akt;
  const i = Math.max(0, S.kapitel.findIndex((x) => x.datei === datei));  // vorher: Der Live-Abgleich kann es gleich aus der Liste nehmen
  const r = await gesperrt(async () => {
    const e = await api("POST", "/api/papierkorb/loeschen", { art: "kapitel", kapitel: datei, version: offen ? S.version : null });
    if (offen) {
      panelLeeren();
      S.akt = null; S.aktSzene = null; editor.value = S.gespeicherterText = "";
      verlaufNeu(); speicherAnzeige("gespeichert");
    }
    return e;
  });
  if (!r) return;
  await allesAuffrischen();
  if (offen) {
    const naechstes = S.kapitel[Math.min(i, S.kapitel.length - 1)];
    if (naechstes) await kapitelOeffnen(naechstes.datei);
    else { textGeaendert(true); await szeneWaehlen(null); }
  }
  geloeschtMelden(`Kapitel „${k.titel}“ gelöscht`, r.id, () => zurueckholen(r.id));
}

/** Clip-Zuordnung, Kommentar, Rasterzeile oder Notiz der offenen Szene. teil: {liste, kennung?, clip?, nr?} */
async function teilLoeschen(teil, text) {
  const sid = S.daten && S.daten.id;
  if (!sid) return;
  if (teil.liste === "clips") S.offenePlayer.delete(teil.kennung);
  const r = await gesperrt(async () => {
    const e = await api("POST", "/api/papierkorb/loeschen", { art: "teil", szene: sid, version: S.daten.version, ...teil });
    await szeneNeuLaden(sid);
    return e;
  });
  if (!r) return;
  await allesAuffrischen();
  geloeschtMelden(text, r.id, () => zurueckholen(r.id));
}

async function dateiLoeschen(pfad) {
  let v;
  try { v = await api("POST", "/api/papierkorb/verwendung", { pfad }); } catch (e) { return toast(e.message, true); }
  const szenen = Object.keys(v.clips);
  const { wert } = await dialog("Datei in den Papierkorb legen?",
    `<p><b>${esc(dateiname(pfad))}</b></p>
     <p>${szenen.length ? `Benutzt in ${szenen.length === 1 ? "Szene" : "den Szenen"} <b>${szenen.map(esc).join(", ")}</b>. Die Zuordnungen bleiben und zeigen „im Papierkorb“.` : "Keine Szene benutzt diese Datei."}</p>
     <p class="erklaerung">Die Datei wird für alle im Team verschoben, nicht kopiert. Videodateien löscht das Schnittpult nie von selbst.</p>`,
    [["abbrechen", "Abbrechen"], ["ok", "In den Papierkorb", "primaer"]]);
  if (wert !== "ok") return;
  // Unter Windows sperrt ein offener Player die Datei
  for (const el of $$(".player video, .player audio", panel)) {
    const c = S.daten && S.daten.clips.find((x) => x.id === el.dataset.clip);
    if (!c || c.pfad !== pfad) continue;
    el.pause(); el.removeAttribute("src"); el.load();
    S.offenePlayer.delete(c.id);
    const p = el.closest(".player"); p.innerHTML = ""; p.hidden = true;
  }
  const r = await gesperrt(async () => {
    const e = await api("POST", "/api/papierkorb/loeschen", { art: "datei", pfad });
    if (S.daten) await szeneNeuLaden(S.daten.id);
    return e;
  });
  if (!r) return;
  if (!$("#ansicht-scan").hidden) scanZeichnen();
  geloeschtMelden(`${dateiname(pfad)} liegt im Papierkorb`, r.id, () => zurueckholen(r.id));
}

// ------------------------------------------------------------ Wiederherstellen
async function kapitelWaehlen(text) {
  if (!S.kapitel.length) { toast("Es gibt noch kein Kapitel. Bitte erst eines anlegen.", true); return null; }
  const { wert, form } = await dialog("In welches Kapitel?", `<p>${esc(text)}</p>
    <p><select name="k" style="width:100%">${S.kapitel.map((k) => `<option value="${esc(k.datei)}" ${k.datei === S.akt ? "selected" : ""}>${esc(k.titel)}</option>`).join("")}</select></p>`,
    [["abbrechen", "Abbrechen"], ["ok", "Wiederherstellen", "primaer"]]);
  return wert === "ok" ? form.k.value : null;
}

/** Eintrag {id} oder Szenendaten ohne Text {rest} zurückholen. Liefert die Antwort des Datenteils oder null. */
async function zurueckholen(id, { rest = null, kapitel = null, szeneDarfOffenSein = false } = {}) {
  let r;
  try {
    r = await gesperrt(async () => {
      const e = await api("POST", "/api/papierkorb/wiederherstellen", rest ? { rest, kapitel } : { id, kapitel });
      if (e.text !== undefined && e.kapitel === S.akt) kapitelUebernehmen(e.text, e.version);
      // noch in der Sperre: Danach darf der Cursor nicht mehr springen, vielleicht wird schon wieder getippt
      if (e.szene && e.kapitel === S.akt && !szeneDarfOffenSein) ansichtZuSzene(e.szene);
      if (S.daten && !szeneOffen) await szeneNeuLaden(S.daten.id);  // sonst gälte der nächste Klick einem alten Stand
      return e;
    }, szeneDarfOffenSein);
  } catch (e) {
    const k = await kapitelWaehlen(e.message);
    return k ? zurueckholen(id, { rest, kapitel: k, szeneDarfOffenSein }) : null;
  }
  if (!r) return null;
  PK.letzte = null;
  await allesAuffrischen();
  if (r.szene && r.kapitel === S.akt && !szeneDarfOffenSein) {
    const s = szeneBeiZeile(zeileAmCursor());
    if (S.modus !== "edit" || (s && s.id === r.szene)) await szeneWaehlen(r.szene);
  }
  if (r.art === "kapitel") {
    if (!$("#ansicht-skript").hidden) await kapitelOeffnen(r.kapitel);
    const alt = S.kapitel.find((k) => k.datei === r.kapitel);
    if (alt) r.titel = alt.titel;
  }
  const neu = Object.entries(r.ids || {});
  const was = r.pfad ? dateiname(r.pfad) : r.szene ? `Szene ${r.szene}` : r.titel ? `Kapitel „${r.titel}“` : "";
  toast((r.art === "szene" || r.art === "kapitel" || r.art === "datei" || rest || r.art === "daten" ? `${was} wiederhergestellt.` : "Wiederhergestellt.")
    + (neu.length ? ` Die Kennung war wieder vergeben: ${neu.map(([a, b]) => `${a} heißt jetzt ${b}`).join(", ")}.` : "")
    + ((r.beiseite || []).length ? ` Zu ${r.beiseite.join(", ")} gab es inzwischen andere Daten, sie liegen als eigener Eintrag im Papierkorb.` : ""),
  neu.length > 0 || (r.beiseite || []).length > 0);
  return r;
}

/** Nur die Daten: Der Text der Szene ist schon wieder da. */
async function datenZurueck(sid) {
  const r = await gesperrt(() => api("POST", "/api/papierkorb/daten", { szene: sid }));
  if (!r) return;
  await allesAuffrischen();
  await szeneNeuLaden(sid);
  toast(`Clips und Notizen von ${sid} sind wieder da.`);
}

/** Jemand hat die Szene gelöscht, an der hier noch etwas Ungespeichertes hängt. */
async function szeneWegEntscheiden(zurueck) {
  const w = L.szeneWeg, d = S.daten;
  if (!w || !d) return;
  if (zurueck) {
    const r = await zurueckholen(w.id, { szeneDarfOffenSein: true });
    if (!r) return;
    L.szeneWeg = L.verschwunden = null;
    if (S.daten === d) { d.id = r.szene || d.id; S.aktSzene = d.id; szeneOffen = true; await szeneSpeichern(); }
    leistenZeichnen();
    return springeZuSzene(d.id);
  }
  if (L.an) await api("POST", "/api/parken", { art: "szene", name: d.id, version: d.version, inhalt: d });  // legt eine gesicherte Fassung ab
  panelLeeren();
  await nachbarWaehlen();
}

// ------------------------------------------------------------ Fenster
let papierkorbNr = 0;
async function papierkorbHolen() {
  const nr = ++papierkorbNr;
  let l;
  try { l = await api("GET", "/api/papierkorb"); } catch { return; }
  if (nr !== papierkorbNr) return;
  PK.liste = l;
  const n = l.eintraege.length + l.reste.length;
  setzen($("#papierkorb-knopf"), `<span>🗑 Papierkorb</span>${n ? `<span class="anzahl">${n}</span>` : ""}`);
  if (!$("#ansicht-papierkorb").hidden) papierkorbZeichnen();
}

function wannText(iso) {
  if (!iso) return "";
  const d = new Date(iso), h = new Date(), uhr = d.toLocaleTimeString("de-DE", { hour: "2-digit", minute: "2-digit" });
  const tage = Math.round((new Date(h.getFullYear(), h.getMonth(), h.getDate()) - new Date(d.getFullYear(), d.getMonth(), d.getDate())) / 864e5);
  return tage === 0 ? `heute, ${uhr}` : tage === 1 ? `gestern, ${uhr}` : d.toLocaleDateString("de-DE", { day: "2-digit", month: "2-digit", year: "numeric" });
}
const groesseText = (n) => (n >= 1e9 ? (n / 1e9).toFixed(1) + " GB" : n >= 1e6 ? Math.round(n / 1e6) + " MB" : "");

function papierkorbZeichnen() {
  const { eintraege, reste, aufheben } = PK.liste;
  const frist = (e) => e.zustand === "am_platz" ? "Das Verschieben wurde unterbrochen. Die Datei liegt an ihrem Platz."
    : e.zustand !== "vollstaendig" ? '<span class="warnung">Noch nicht vollständig angekommen</span>'
    : e.art === "datei" ? (e.tage !== null && e.tage <= 0 ? "<b>kann weg</b>, wird aber nie von selbst gelöscht" : "wird nie von selbst gelöscht")
    : e.tage === null ? '<span class="warnung">Datum unklar, bleibt liegen</span>'
    : e.tage <= 0 ? "wird beim nächsten Öffnen aufgeräumt" : `noch ${Math.ceil(e.tage)} ${Math.ceil(e.tage) === 1 ? "Tag" : "Tage"}`;
  const zeile = (e) => {
    const [zeichen, name] = ART[e.art] || ["❔", "Unbekannt"];
    return `<div class="pk-eintrag" data-id="${esc(e.id)}"><span class="pk-art" title="${name}">${zeichen}</span>
      <div class="meta"><b>${esc(e.titel)}</b>
        <div class="leise">${[name + (e.art === "kapitel" && e.szenen.length ? ` mit ${e.szenen.length} ${e.szenen.length === 1 ? "Szene" : "Szenen"}` : ""),
          e.von ? "gelöscht von " + esc(e.von) : "", wannText(e.am), groesseText(e.groesse), frist(e)].filter(Boolean).join(" · ")}</div></div>
      ${e.zustand === "vollstaendig" ? '<button class="primaer" data-pk="zurueck">Wiederherstellen</button>' : ""}
      <button class="gefahr" data-pk="weg">${e.zustand === "am_platz" ? "Eintrag entfernen" : "Endgültig löschen"}</button></div>`;
  };
  setzen($("#ansicht-papierkorb"), `<h1>Papierkorb</h1>
    <p class="erklaerung">Gelöschtes bleibt ${aufheben || 30} Tage hier und lässt sich zurückholen, von allen im Team. Danach wird aufgeräumt.
      Videodateien löscht das Schnittpult nie von selbst.</p>
    ${eintraege.map(zeile).join("") || "<p><i>Der Papierkorb ist leer.</i></p>"}
    ${reste.length ? `<h2>Szenen ohne Text</h2><p class="erklaerung">Der Text dieser Szenen wurde von Hand aus dem Skript gelöscht.
      Ihre Clips und Notizen sind noch da.</p>${reste.map((r) => `<div class="pk-eintrag" data-rest="${esc(r.id)}"><span class="pk-art">🗂</span>
      <div class="meta"><b>${esc(r.id)}</b><div class="leise">${[`${r.clips} ${r.clips === 1 ? "Clip" : "Clips"}`, r.raster ? `${r.raster} im Quellraster` : "",
        r.notizen ? `${r.notizen} ${r.notizen === 1 ? "Notiz" : "Notizen"}` : "", r.notiz ? `„${esc(r.notiz.slice(0, 80))}“` : ""].filter(Boolean).join(" · ")}</div></div>
      <button class="primaer" data-pk="zurueck">Wiederherstellen</button><button class="gefahr" data-pk="weg">In den Papierkorb</button></div>`).join("")}` : ""}`);
}

$("#papierkorb-knopf").addEventListener("click", () => zeigeAnsicht("papierkorb"));
$("#ansicht-papierkorb").addEventListener("click", async (ev) => {
  const b = ev.target.closest("[data-pk]"), z = b && b.closest(".pk-eintrag");
  if (!z) return;
  const { id, rest } = z.dataset;
  if (b.dataset.pk === "zurueck") {
    const kapitel = rest ? await kapitelWaehlen(`Zu ${rest} gibt es keinen Text mehr. Die Szene kommt ans Ende des Kapitels.`) : null;
    if (rest && !kapitel) return;
    await zurueckholen(id, { rest, kapitel });
    return papierkorbHolen();
  }
  if (rest) {
    const r = await gesperrt(() => api("POST", "/api/papierkorb/loeschen", { art: "rest", szene: rest }));
    if (r && S.daten && S.daten.id === rest) panelLeeren();
    return papierkorbHolen();
  }
  const e = PK.liste.eintraege.find((x) => x.id === id);
  if (!e) return;
  if (e.zustand !== "am_platz") {
    const { wert } = await dialog("Endgültig löschen?", `<p><b>${esc(e.titel)}</b></p>
      <p class="warnung">Das lässt sich nicht rückgängig machen, und es gilt für alle im Team.</p>`,
      [["abbrechen", "Abbrechen"], ["ok", "Endgültig löschen", "primaer"]]);
    if (wert !== "ok") return;
  }
  try { await api("POST", "/api/papierkorb/endgueltig", { id }); } catch (x) { toast(x.message, true); }
  papierkorbHolen();
});

Object.assign(window.SP, { szeneLoeschen, kapitelLoeschen, papierkorb: () => zeigeAnsicht("papierkorb") });
