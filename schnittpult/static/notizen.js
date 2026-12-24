/* Notizen einer Szene, auch zu einer Textstelle. Im Skript selbst steht davon nichts: Die Stelle wird über ihren
   Wortlaut und den Text davor und danach gefunden. Wird nach live.js und vor app.js geladen. */
"use strict";

const N = { entwurf: null, erledigteOffen: false, zeigt: 0 };  // entwurf: neue Notiz, in der noch nichts steht
const notizenVon = (d) => (Array.isArray(d.notizen) ? d.notizen.filter((n) => n && typeof n === "object" && n.id) : []);

/** Kurzfassung für Listen und Farben, wie sie auch der Datenteil liefert */
function szeneKurz(d) {
  const offen = notizenVon(d).filter((n) => !n.erledigt);
  return { status: d.status, clips: d.clips.length, notizen: offen.length + (String(d.notiz || "").trim() ? 1 : 0),
    stellen: offen.filter((n) => n.stelle).map((n) => ({ id: n.id, ...n.stelle })) };
}

// ------------------------------------------------------------ Textstellen
/** Text einer Szene ohne Kopf, „:::“ und Auszeichnung; ort[i] = Stelle des i-ten Zeichens im Editor */
function szenenKlartext(s, zeilen = editor.value.split("\n")) {
  let text = "", ab = 0;
  const ort = [];
  for (let i = 0; i < s.start; i++) ab += zeilen[i].length + 1;
  for (let i = s.start; i <= s.ende && i < zeilen.length; i++) {
    const z = zeilen[i];
    if (i > s.start && !SZENE_ENDE.test(z.trim())) {
      for (const t of zerlegen(z)) if (!t.marke) for (let k = t.von; k < t.bis; k++) { text += z[k]; ort.push(ab + k); }
      text += "\n"; ort.push(ab + z.length);
    }
    ab += z.length + 1;
  }
  return { text, ort };
}

const UMGEBUNG = 40, NAH = 12;
/** Sucht die Stelle. Nur ein eindeutiger Treffer zählt, sonst null: lieber „geändert“ als die falsche Stelle. */
function stelleFinden(text, st) {
  if (!st || typeof st.zitat !== "string" || !st.zitat) return null;
  const davor = String(st.davor || ""), danach = String(st.danach || "");
  const orte = [];
  for (let p = text.indexOf(st.zitat); p >= 0; p = text.indexOf(st.zitat, p + 1)) {
    const e = p + st.zitat.length;
    const v = davor.length < NAH ? text.slice(0, p) === davor : text.slice(p - NAH, p) === davor.slice(-NAH) && p >= NAH;
    const h = danach.length < NAH ? text.slice(e) === danach : text.slice(e, e + NAH) === danach.slice(0, NAH);
    const aehnlich = text.slice(0, p).endsWith(davor.slice(-NAH)) && text.startsWith(danach.slice(0, NAH), e);
    orte.push({ p, e, n: v + h, aehnlich });
  }
  if (orte.filter((o) => o.aehnlich).length > 1) return null;  // etwa eine verdoppelte Zeile am Ende der Szene
  const beide = orte.filter((o) => o.n === 2), eine = orte.filter((o) => o.n >= 1);
  const treffer = beide.length ? beide : eine.length ? eine : st.zitat.length >= 25 ? orte : [];
  return treffer.length === 1 ? [treffer[0].p, treffer[0].e] : null;
}

/** Zeile -> [[von, bis)] für die gepunktete Linie. Offene Notizen aller Szenen dieses Kapitels. */
function stellenZeilen(zeilen) {
  const aus = new Map();
  let ab = null;
  for (const s of S.szenen) {
    const kurz = S.daten && S.daten.id === s.id ? szeneKurz(S.daten) : S.status[s.id];
    const stellen = [...((kurz && kurz.stellen) || [])];
    if (N.entwurf && N.entwurf.sid === s.id && N.entwurf.stelle) stellen.push(N.entwurf.stelle);
    if (!stellen.length) continue;
    const k = szenenKlartext(s, zeilen);
    if (!ab) { ab = [0]; zeilen.forEach((z, i) => ab.push(ab[i] + z.length + 1)); }
    for (const st of stellen) {
      const t = stelleFinden(k.text, st);
      if (!t) continue;
      const von = k.ort[t[0]], bis = k.ort[t[1] - 1] + 1;
      for (let i = s.start; i <= s.ende; i++) {
        const a = Math.max(von, ab[i]) - ab[i], b = Math.min(bis, ab[i + 1] - 1) - ab[i];
        if (a < b) aus.set(i, [...(aus.get(i) || []), [a, b]]);
      }
    }
  }
  return aus;
}

/** Die Auswahl im Editor als Stelle: {sid, stelle} oder {fehler} */
function stelleAusAuswahl() {
  const a = auswahl(), s = szeneBeiZeile(a.erste);
  if (!s || a.letzte > s.ende) return { fehler: "Notizen an Textstellen gibt es nur innerhalb einer Szene" };
  const k = szenenKlartext(s);
  let p = k.ort.findIndex((o) => o >= a.von), e = k.ort.length;
  while (e > 0 && k.ort[e - 1] >= a.bis) e--;
  while (p >= 0 && p < e && !k.text[p].trim()) p++;
  while (e > p && !k.text[e - 1].trim()) e--;
  if (p < 0 || p >= e) return { fehler: "In der Auswahl steht kein Szenentext" };
  if (e - p > 500) return { fehler: "Die Auswahl ist zu lang. Ein Satz genügt" };
  return { sid: s.id, stelle: { zitat: k.text.slice(p, e), davor: k.text.slice(Math.max(0, p - UMGEBUNG), p), danach: k.text.slice(e, e + UMGEBUNG) } };
}

function stelleZeigen(n) {
  const s = S.szenen.find((x) => x.id === S.daten.id);
  if (!s) return;
  const k = szenenKlartext(s), t = stelleFinden(k.text, n.stelle);
  if (!t) { springeZuSzene(s.id); return toast("Die Textstelle wurde inzwischen geändert. Die Notiz bleibt trotzdem hier."); }
  const zeigen = () => {
    editor.focus({ preventScroll: true });
    editor.setSelectionRange(k.ort[t[0]], k.ort[t[1] - 1] + 1);
    zeileZeigen(k.ort[t[0]]);
  };
  if (S.modus === "edit") return zeigen();
  modusSetzen("edit");
  requestAnimationFrame(zeigen);  // nach dem Sprung zur Szene, den modusSetzen selbst noch macht
}

// ------------------------------------------------------------ Anzeige im Szenenpanel
function notizenHtml(d) {
  // Hakt der andere ab, worin hier gerade geschrieben wird, bleibt die Notiz stehen, bis das Feld verlassen ist
  const hier = (document.activeElement && document.activeElement.dataset.notizText) || "";
  const alle = notizenVon(d), offen = alle.filter((n) => !n.erledigt || n.id === hier), fertig = alle.filter((n) => !offen.includes(n));
  if (N.entwurf && N.entwurf.sid === d.id && !alle.some((n) => n.id === N.entwurf.id)) offen.push(N.entwurf);
  const s = S.szenen.find((x) => x.id === d.id), k = s && alle.concat(N.entwurf || []).some((n) => n.stelle) ? szenenKlartext(s) : null;
  const alt = String(d.notiz || "").trim() !== "", n = szeneKurz(d).notizen;
  const eintrag = (x) => {
    const da = x.stelle && k && stelleFinden(k.text, x.stelle);
    const zitat = x.stelle ? String(x.stelle.zitat).replace(/\s+/g, " ") : "";
    return `<div class="notiz-eintrag${x.erledigt ? " erledigt" : ""}" data-notiz="${esc(x.id)}">
      <button class="haken" role="checkbox" aria-checked="${!!x.erledigt}" data-aktion="notiz-haken" title="${x.erledigt ? "Wieder öffnen" : "Erledigt"}">${x.erledigt ? "☑" : "☐"}</button>
      <div class="notiz-text">${x.stelle ? `<button class="notiz-stelle${da ? "" : " weg"}" data-aktion="notiz-stelle" title="${da ? "Im Skript zeigen" : "Dort stand: " + esc(zitat)}">${da ? `„${esc(zitat.length > 60 ? zitat.slice(0, 58) + " …" : zitat)}“` : "Textstelle geändert"}</button>` : ""}
        <textarea class="notiz-feld" rows="1" data-notiz-text="${esc(x.id)}" placeholder="Notiz schreiben …">${esc(x.text)}</textarea>
        <div class="notiz-wer">${[x.von ? esc(x.von) : "", wannText(x.am)].filter(Boolean).join(" · ")}</div></div>${MEHR}</div>`;
  };
  return `<div class="notizen abschnitt"><h3>Notizen <span class="anzahl"${n ? "" : " hidden"}>${n} offen</span>
      <span class="rechtsbuendig"><button class="klein" data-aktion="notiz-neu">+ Notiz</button></span></h3>
    ${alt ? `<div class="notiz-eintrag alt" data-notiz="alt"><div class="notiz-text"><textarea class="notiz notiz-feld" rows="1" placeholder="Notiz schreiben …">${esc(d.notiz)}</textarea></div>${MEHR}</div>` : ""}
    ${offen.map(eintrag).join("")}
    ${!alt && !offen.length ? '<div class="hinweis" style="margin:0">Keine offenen Notizen.</div>' : ""}
    ${fertig.length ? `<button class="link klein notiz-fertig" data-aktion="notiz-erledigte">${N.erledigteOffen ? "▾" : "▸"} ${fertig.length} erledigte ${N.erledigteOffen ? "ausblenden" : "anzeigen"}</button>
      <div class="notiz-erledigte">${N.erledigteOffen ? fertig.map(eintrag).join("") : ""}</div>` : ""}</div>`;
}

/** Klick in eine Notiz: Die Stelle kommt ins Bild, der Cursor bleibt in der Notiz. */
document.addEventListener("click", (e) => {
  const el = e.target.closest(".notiz-eintrag"), n = el && !e.target.closest("button") && notizFinden(el.dataset.notiz);
  if (!n || !n.stelle || S.modus !== "edit") return;
  const s = S.szenen.find((x) => x.id === S.daten.id), k = s && szenenKlartext(s), t = k && stelleFinden(k.text, n.stelle);
  if (!t) return;
  N.zeigt = performance.now() + 300;  // Das Rollen darf nicht zur Nachbarszene umschalten
  zeileZeigen(k.ort[t[0]]);
});

// ------------------------------------------------------------ Bedienen
const notizFinden = (id) => S.daten && notizenVon(S.daten).find((n) => n.id === id);
/** Nach einer Änderung an den Notizen: Panel, Zahl in der Liste, gepunktete Linie */
function notizenGeaendert(auffrischen = true) {
  S.status[S.daten.id] = szeneKurz(S.daten);
  szeneGeaendert();
  if (auffrischen) panelAngleichen();
  else {
    const n = S.status[S.daten.id].notizen, z = $(".notizen .anzahl", panel);
    z.textContent = `${n} offen`;
    z.hidden = !n;
  }
  szenenListeZeichnen();
  hintergrundZeichnen();
}
function notizFeld(id) { return $(id === "alt" ? "textarea.notiz" : `[data-notiz-text="${CSS.escape(id)}"]`, panel); }
function notizBearbeiten(id) {
  const f = notizFeld(id);
  if (!f) return;
  f.focus();
  f.setSelectionRange(f.value.length, f.value.length);
}

function notizNeu(stelle = null) {
  if (!S.daten) return;
  N.entwurf = { id: neueId("n"), sid: S.daten.id, text: "", von: (L.lage && L.lage.name) || "", am: new Date().toISOString().slice(0, 19) + "Z", erledigt: false, ...(stelle ? { stelle } : {}) };
  panelAngleichen();
  hintergrundZeichnen();
  notizBearbeiten(N.entwurf.id);
}
async function notizZurAuswahl() {
  const a = stelleAusAuswahl();
  if (a.fehler) return toast(a.fehler + ".", true);
  const da = () => S.daten && S.daten.id === a.sid;
  for (let i = 0; i < 30 && !da(); i++) {  // ein anderer Wechsel kann gerade dazwischenkommen, etwa nach „Rückgängig“
    await szeneWaehlen(a.sid);
    if (!da()) await warte(100);
  }
  if (!da()) return toast("Die Szene wird noch geladen. Bitte gleich noch einmal versuchen.", true);
  notizNeu(a.stelle);
}

function notizGetippt(feld) {
  const id = feld.dataset.notizText, d = S.daten;
  let n = notizFinden(id);
  if (!n) {
    if (!N.entwurf || N.entwurf.id !== id || !feld.value.trim()) return;
    const { sid, ...neu } = N.entwurf;
    n = neu;
    N.entwurf = null;
    d.notizen = [...notizenVon(d), n];
  }
  n.text = feld.value;
  notizenGeaendert(false);
}
function notizHaken(id) {
  const n = notizFinden(id);
  if (!n) return;
  n.erledigt = !n.erledigt;
  notizenGeaendert();
}
function notizLoeschen(id) {
  if (N.entwurf && N.entwurf.id === id) { N.entwurf = null; panelAngleichen(); return hintergrundZeichnen(); }
  return teilLoeschen(id === "alt" ? { liste: "notiz" } : { liste: "notizen", kennung: id }, "Notiz gelöscht");
}
function notizMenue(id) {
  const n = notizFinden(id);
  return [
    { text: "Bearbeiten", tu: () => notizBearbeiten(id) },
    { text: "Erledigt", an: !!(n && n.erledigt), tu: () => notizHaken(id), aus: id === "alt" ? "Eine Notiz aus früheren Versionen. Bitte löschen, wenn sie erledigt ist" : n ? "" : "Erst etwas hineinschreiben" }, "-",
    { text: "Löschen", tu: () => notizLoeschen(id) },
  ];
}

/** Klick auf einen der Knöpfe. true: erledigt */
function notizKlick(b) {
  const id = (b.closest(".notiz-eintrag") || { dataset: {} }).dataset.notiz;
  switch (b.dataset.aktion) {
    case "notiz-neu": notizNeu(); return true;
    case "notiz-haken": notizHaken(id); return true;
    case "notiz-stelle": stelleZeigen(notizFinden(id) || N.entwurf); return true;
    case "notiz-erledigte": N.erledigteOffen = !N.erledigteOffen; panelAngleichen(); return true;
  }
  return false;
}
/** Leer gelassen: Ein Entwurf verschwindet wieder, eine leergeräumte Notiz auch. */
function notizVerlassen(feld) {
  const id = feld.dataset.notizText;
  setTimeout(() => {
    if (feld === document.activeElement || !S.daten) return;
    if (N.entwurf && N.entwurf.id === id) { N.entwurf = null; hintergrundZeichnen(); }
    const n = notizFinden(id);
    if (n && !String(n.text).trim()) { S.daten.notizen = notizenVon(S.daten).filter((x) => x !== n); return notizenGeaendert(); }
    if (!feld.closest(".rkmenue")) panelAngleichen();
  }, 150);
}
