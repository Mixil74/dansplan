/**
 * Dansplan-brievenbus: ontvangt inzendingen van de site en geeft ze door aan de agent op GitHub.
 *
 * Installeren (eenmalig, 5 minuten):
 * 1. Maak een nieuwe Google Sheet, bijvoorbeeld "Dansplan inzendingen".
 * 2. Extensies > Apps Script. Vervang alles door dit bestand en klik op Opslaan.
 * 3. Projectinstellingen (tandwiel) > Scripteigenschappen > Eigenschap toevoegen:
 *    naam KEY, waarde: een lange willekeurige reeks. Dezelfde reeks wordt het GitHub-secret SUGGEST_KEY.
 * 4. Implementeren > Nieuwe implementatie > type Web-app.
 *    Uitvoeren als: ik. Wie heeft toegang: iedereen. Implementeren, toestemming geven.
 * 5. Kopieer de URL van de web-app (eindigt op /exec).
 */
const SHEET = "Inzendingen";
const HEAD = ["Tijd", "Invoer", "Toelichting", "Pagina", "Status", "Uitkomst"];
const MAX_PER_DAY = 200;

function sheet_() {
  const ss = SpreadsheetApp.getActiveSpreadsheet();
  let sh = ss.getSheetByName(SHEET);
  if (!sh) {
    sh = ss.insertSheet(SHEET);
    sh.appendRow(HEAD);
    sh.setFrozenRows(1);
  }
  return sh;
}

function text_(s) {
  return ContentService.createTextOutput(typeof s === "string" ? s : JSON.stringify(s))
    .setMimeType(typeof s === "string" ? ContentService.MimeType.TEXT : ContentService.MimeType.JSON);
}

// De site stuurt: {"input": "...", "note": "...", "page": "..."}
function doPost(e) {
  try {
    const d = JSON.parse((e.postData && e.postData.contents) || "{}");
    const input = String(d.input || "").trim().slice(0, 300);
    if (!input) return text_("leeg");
    const cache = CacheService.getScriptCache();
    const today = "n" + new Date().toISOString().slice(0, 10);
    const n = Number(cache.get(today) || 0);
    if (n >= MAX_PER_DAY) return text_("vol");
    cache.put(today, String(n + 1), 86400);
    const lock = LockService.getScriptLock();
    lock.waitLock(10000);
    try {
      const sh = sheet_();
      // Dezelfde invoer van de laatste 200 regels niet nog eens.
      const last = sh.getLastRow();
      if (last > 1) {
        const from = Math.max(2, last - 199);
        const seen = sh.getRange(from, 2, last - from + 1, 1).getValues().map((r) => String(r[0]).toLowerCase());
        if (seen.indexOf(input.toLowerCase()) >= 0) return text_("al bekend");
      }
      sh.appendRow([new Date(), input, String(d.note || "").slice(0, 500), String(d.page || "").slice(0, 200), "nieuw", ""]);
    } finally {
      lock.releaseLock();
    }
    return text_("ok");
  } catch (err) {
    return text_("fout");
  }
}

// De agent: ?key=...&action=list  of  ?key=...&action=mark&row=5&status=toegevoegd&note=...
function doGet(e) {
  const p = e.parameter || {};
  const key = PropertiesService.getScriptProperties().getProperty("KEY");
  if (!key || p.key !== key) return text_("Dit is de brievenbus van Dansplan.");
  const sh = sheet_();
  if (p.action === "list") {
    const last = sh.getLastRow();
    if (last < 2) return text_([]);
    const rows = sh.getRange(2, 1, last - 1, 6).getValues();
    const out = [];
    rows.forEach((r, i) => {
      if (r[4] === "nieuw" || r[4] === "wacht") out.push({ row: i + 2, time: r[0], input: r[1], note: r[2], status: r[4] });
    });
    return text_(out.slice(0, 50));
  }
  if (p.action === "mark" && p.row) {
    const row = Number(p.row);
    if (row >= 2 && row <= sh.getLastRow()) {
      sh.getRange(row, 5, 1, 2).setValues([[String(p.status || ""), String(p.note || "").slice(0, 500)]]);
      return text_("ok");
    }
  }
  return text_("onbekende actie");
}

// Dagelijkse mail met statistieken. Eenmalig instellen: Triggers (wekker links) > Trigger toevoegen >
// functie dailyMail, tijdgestuurd, dagtimer, 8 tot 9 uur. De mail gaat naar het adres in MAIL_TO.
const MAIL_TO = "michiel@gmail.com";
const STATS_URL = "https://mixil74.github.io/dansplan/stats.json";
function dailyMail() {
  const r = UrlFetchApp.fetch(STATS_URL + "?t=" + Date.now(), { muteHttpExceptions: true });
  if (r.getResponseCode() !== 200) {
    MailApp.sendEmail(MAIL_TO, "Dansplan: geen statistieken", "stats.json gaf " + r.getResponseCode());
    return;
  }
  const s = JSON.parse(r.getContentText());
  const age = (Date.now() - new Date(s.generated).getTime()) / 36e5;
  const warn = age > 26 ? "LET OP: de laatste scrape is " + Math.round(age) + " uur oud.\n\n" : "";
  MailApp.sendEmail(MAIL_TO, s.subject, warn + s.text);
}
