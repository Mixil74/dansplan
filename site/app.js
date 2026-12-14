(() => {
  "use strict";
  const $ = (id) => document.getElementById(id);
  const DAYS = ["sun", "mon", "tue", "wed", "thu", "fri", "sat"];
  const DAYS_LONG = ["sunday", "monday", "tuesday", "wednesday", "thursday", "friday", "saturday"];
  const MONTHS = ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"];

  const state = { date: null, win: null, place: null, radius: 25, club: true, fest: true, sel: null };
  let EVENTS = [];
  let SOURCES = []; // [{name, url, ig}]: what we scrape

  // ---------- datums ----------
  const iso = (d) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
  const fromIso = (s) => { const [y, m, d] = s.split("-").map(Number); return new Date(y, m - 1, d); };
  function partyToday() {
    // Tot 6 uur 's ochtends hoort de nacht nog bij gisteren.
    const d = new Date();
    if (d.getHours() < 6) d.setDate(d.getDate() - 1);
    return d;
  }
  function dayLabel(s) {
    const today = iso(partyToday());
    const t = fromIso(today); t.setDate(t.getDate() + 1);
    if (s === today) return "tonight";
    if (s === iso(t)) return "tomorrow";
    const d = fromIso(s);
    return `${DAYS_LONG[d.getDay()]} ${d.getDate()} ${MONTHS[d.getMonth()]}`;
  }

  // ---------- afstand ----------
  function km(a, b) {
    const R = 6371, r = Math.PI / 180;
    const dLat = (b[0] - a[0]) * r, dLon = (b[1] - a[1]) * r;
    const h = Math.sin(dLat / 2) ** 2 + Math.cos(a[0] * r) * Math.cos(b[0] * r) * Math.sin(dLon / 2) ** 2;
    return 2 * R * Math.asin(Math.sqrt(h));
  }

  // ---------- plaats ----------
  const cityNames = Object.keys(window.CITIES);
  $("cityList").innerHTML = cityNames.map((c) => `<option value="${c}">`).join("");

  async function resolvePlace(text) {
    const q = text.trim().toLowerCase();
    if (!q) return null;
    const exact = cityNames.find((c) => c.toLowerCase() === q) || cityNames.find((c) => c.toLowerCase().startsWith(q));
    if (exact) return { name: exact, ll: window.CITIES[exact] };
    try {
      const url = `https://nominatim.openstreetmap.org/search?format=jsonv2&limit=1&countrycodes=nl,be&q=${encodeURIComponent(text)}`;
      const res = await fetch(url, { headers: { "Accept-Language": "nl" } });
      const js = await res.json();
      if (js[0]) return { name: text.trim(), ll: [+js[0].lat, +js[0].lon] };
    } catch (e) { /* netwerkfout: valt hieronder door */ }
    return null;
  }

  // ---------- URL-hash: deelbare zoekopdracht ----------
  function writeHash() {
    const p = new URLSearchParams();
    p.set("d", state.date);
    if (state.place) p.set("p", state.place.name === "My location" ? state.place.ll.map((x) => x.toFixed(3)).join(",") : state.place.name);
    p.set("r", state.radius);
    if (!state.club) p.set("club", "0");
    if (!state.fest) p.set("fest", "0");
    history.replaceState(null, "", "#" + p.toString());
  }
  async function readHash() {
    const p = new URLSearchParams(location.hash.slice(1));
    state.date = p.get("d") && /^\d{4}-\d{2}-\d{2}$/.test(p.get("d")) ? p.get("d") : iso(partyToday());
    if (state.date < iso(partyToday())) state.date = iso(partyToday());
    state.radius = Math.min(150, Math.max(5, +p.get("r") || 25));
    state.club = p.get("club") !== "0";
    state.fest = p.get("fest") !== "0";
    const pl = p.get("p") || "Amsterdam";
    const m = pl.match(/^(-?\d+\.\d+),(-?\d+\.\d+)$/);
    state.place = m ? { name: "My location", ll: [+m[1], +m[2]] } : (await resolvePlace(pl)) || { name: "Amsterdam", ll: window.CITIES.Amsterdam };
  }

  // ---------- kaart ----------
  const map = L.map("map", { zoomControl: true, attributionControl: true }).setView([52.2, 5.3], 8);
  L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", {
    maxZoom: 18,
    attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>',
  }).addTo(map);
  const layer = L.layerGroup().addTo(map);
  let circle = null, youMarker = null;
  const markers = new Map(); // venueKey -> marker

  // ---------- render ----------
  const esc = (s) => String(s ?? "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
  const vkey = (e) => `${e.lat.toFixed(4)},${e.lon.toFixed(4)}`;

  function timeCell(e) {
    if (e.kind === "festival" && e.end_date > e.date) {
      const a = fromIso(e.date), b = fromIso(e.end_date);
      return `${a.getDate()}–${b.getDate()} ${MONTHS[b.getMonth()]}`;
    }
    if (e.start && e.date === state.date) return e.start.slice(11, 16);
    if (e.start) return e.start.slice(11, 16);
    return "?";
  }

  function filtered() {
    const here = state.place.ll;
    return EVENTS
      .filter((e) => e.date <= state.date && state.date <= e.end_date)
      .filter((e) => (e.kind === "festival" ? state.fest : state.club))
      .map((e) => ({ ...e, km: km(here, [e.lat, e.lon]) }))
      .filter((e) => e.km <= state.radius)
      .sort((a, b) => a.km - b.km || (a.start || "").localeCompare(b.start || ""));
  }

  // Het zichtbare venster van 7 dagen bevat altijd de gekozen datum.
  function fitWindow() {
    const today = iso(partyToday());
    if (!state.win || state.win < today) state.win = today;
    const end = fromIso(state.win); end.setDate(end.getDate() + 6);
    if (state.date < state.win || state.date > iso(end)) state.win = state.date;
  }
  function shiftWindow(days) {
    const w = fromIso(state.win); w.setDate(w.getDate() + days);
    const today = iso(partyToday());
    state.win = iso(w) < today ? today : iso(w);
    renderDays();
  }

  function renderDays() {
    const start = fromIso(state.win);
    const today = iso(partyToday());
    const out = [];
    for (let i = 0; i < 7; i++) {
      const d = new Date(start); d.setDate(start.getDate() + i);
      const s = iso(d);
      out.push(`<button type="button" data-d="${s}" class="${s === today ? "today" : ""}" aria-pressed="${s === state.date}" aria-label="${dayLabel(s)}">${DAYS[d.getDay()]}<small>${d.getDate()} ${MONTHS[d.getMonth()]}</small></button>`);
    }
    $("days").innerHTML = out.join("");
    $("prevDays").disabled = state.win <= today;
    $("dateInput").value = state.date;
    $("dateInput").min = iso(partyToday());
    $("dateBig").textContent = dayLabel(state.date);
  }

  function render() {
    fitWindow();
    renderDays();
    $("placeInput").value = state.place.name === "My location" ? "" : state.place.name;
    $("placeInput").placeholder = state.place.name === "My location" ? "My location" : "Where are you? E.g. Utrecht";
    $("radius").value = state.radius;
    $("radiusOut").textContent = state.radius;
    $("kClub").checked = state.club;
    $("kFest").checked = state.fest;
    writeHash();

    const list = filtered();
    const where = state.place.name === "My location" ? "your location" : state.place.name;
    $("summary").textContent = list.length
      ? `${list.length} ${list.length === 1 ? "party" : "parties"} within ${state.radius} km of ${where}`
      : "";

    if (!list.length) {
      const bigger = Math.min(150, state.radius * 2);
      $("results").innerHTML = `<li class="empty">Nothing found within ${state.radius} km of ${esc(where)} ${state.date === iso(partyToday()) ? "tonight" : "on " + esc(dayLabel(state.date))}.
        ${state.radius < 150 ? `<button type="button" id="widen">Search within ${bigger} km</button>` : ""}</li>`;
      const w = $("widen");
      if (w) w.onclick = () => { state.radius = bigger; render(); };
    } else {
      $("results").innerHTML = list.map((e) => `
        <li class="ev ${e.kind === "festival" ? "fest" : ""}" data-id="${e.id}" data-v="${vkey(e)}">
          <span class="time">${esc(timeCell(e))}</span>
          <h2><a href="${esc(e.venue_url || e.sources[0].url)}" target="_blank" rel="noopener">${esc(e.title)}</a></h2>
          <span class="km">${e.km < 1 ? "<1" : Math.round(e.km)} km</span>
          <span class="place">${esc([e.venue, e.city].filter(Boolean).join(", "))}${e.approx ? ' <span class="approx">(approximate location)</span>' : ""}</span>
          ${e.artists.length ? `<p class="lineup">${esc(e.artists.slice(0, 8).join(", "))}${e.artists.length > 8 ? ` and ${e.artists.length - 8} more` : ""}</p>` : ""}
          <div class="links">${e.venue_url ? `<a href="${esc(e.venue_url)}" target="_blank" rel="noopener">${esc(e.venue || "Venue")}</a>` : ""}${e.sources.map((s) => `<a href="${esc(s.url)}" target="_blank" rel="noopener">${esc(s.name)}</a>`).join("")}</div>
        </li>`).join("");
    }
    drawMap(list);
    renderTicker();
  }

  // ---------- ticker: de bronnen die feesten leveren binnen de straal ----------
  let tickerKey = "";
  function renderTicker() {
    const here = state.place.ll;
    const today = iso(partyToday());
    const names = new Set();
    EVENTS.forEach((e) => {
      if (e.end_date < today) return;
      if (!(e.kind === "festival" ? state.fest : state.club)) return;
      if (km(here, [e.lat, e.lon]) > state.radius) return;
      e.sources.forEach((s) => names.add(s.name));
    });
    const known = new Map(SOURCES.map((s) => [s.name, s]));
    const items = [...names].map((n) => known.get(n)).filter(Boolean)
      .sort((a, b) => a.name.localeCompare(b.name, "en"));
    const p = new URLSearchParams({ p: state.place.name === "My location" ? state.place.ll.map((x) => x.toFixed(3)).join(",") : state.place.name,
      ll: state.place.ll.map((x) => x.toFixed(4)).join(","), r: state.radius });
    $("tickerLabel").href = `scrapesources.html#${p}`;
    const key = items.map((s) => s.name).join("|");
    if (key === tickerKey) return;
    tickerKey = key;
    const run = $("tickerRun");
    if (!items.length) { run.innerHTML = '<span class="ticker-none">no sources within this radius</span>'; run.style.animation = "none"; return; }
    const one = items.map((s) => `<a href="${esc(s.url)}" target="_blank" rel="noopener"${s.ig ? ' class="ig"' : ""}>${esc(s.name)}</a>`).join("");
    run.style.animation = "none";
    run.innerHTML = `<span class="ticker-set">${one}</span>`;
    requestAnimationFrame(() => {
      // Een korte lijst herhalen tot hij de balk vult, en dan alles nog een keer voor een naadloze lus.
      const w1 = run.firstElementChild.getBoundingClientRect().width || 1;
      const reps = Math.max(1, Math.ceil(run.parentElement.clientWidth / w1));
      const set = one.repeat(reps);
      const quiet = set.replace(/<a /g, '<a tabindex="-1" ');
      run.innerHTML = `<span class="ticker-set">${one}${quiet.slice(one.replace(/<a /g, '<a tabindex="-1" ').length)}</span><span class="ticker-set" aria-hidden="true">${quiet}</span>`;
      run.style.animationDuration = `${Math.max(12, (w1 * reps) / 45)}s`;
      run.style.animation = "";
    });
  }

  function drawMap(list) {
    layer.clearLayers();
    markers.clear();
    const here = state.place.ll;
    circle = L.circle(here, { radius: state.radius * 1000, color: "#ff4fb4", weight: 1, opacity: .6, fillOpacity: .04 }).addTo(layer);
    youMarker = L.marker(here, { icon: L.divIcon({ className: "", html: '<div class="you"></div>', iconSize: [14, 14] }), keyboard: false, interactive: false }).addTo(layer);

    const groups = new Map();
    list.forEach((e) => { const k = vkey(e); (groups.get(k) || groups.set(k, []).get(k)).push(e); });
    groups.forEach((evs, k) => {
      const fest = evs.every((e) => e.kind === "festival");
      const size = evs.length > 1 ? 26 : 20;
      const icon = L.divIcon({ className: "", iconSize: [size, size],
        html: `<div class="pin ${fest ? "fest" : ""}" style="width:${size}px;height:${size}px">${evs.length > 1 ? evs.length : ""}</div>` });
      const venue = evs[0].venue || evs[0].city || "";
      const m = L.marker([evs[0].lat, evs[0].lon], { icon, title: venue })
        .bindPopup(`<b>${esc(venue)}</b><ul>${evs.map((e) => `<li>${esc(e.title)}</li>`).join("")}</ul>`)
        .on("click", () => select(k, true))
        .addTo(layer);
      markers.set(k, m);
    });
    map.fitBounds(circle.getBounds(), { padding: [20, 20] });
  }

  function select(k, fromMap) {
    state.sel = k;
    document.querySelectorAll(".ev").forEach((li) => li.classList.toggle("on", li.dataset.v === k));
    markers.forEach((m, mk) => m.getElement()?.firstElementChild?.classList.toggle("on", mk === k));
    const m = markers.get(k);
    if (!m) return;
    if (fromMap) {
      const li = document.querySelector(`.ev[data-v="${k}"]`);
      li?.scrollIntoView({ block: "nearest", behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth" });
    } else {
      map.panTo(m.getLatLng());
      m.openPopup();
    }
  }

  // ---------- invoer ----------
  $("days").addEventListener("click", (ev) => {
    const b = ev.target.closest("button[data-d]");
    if (b) { state.date = b.dataset.d; render(); }
  });
  $("dateInput").addEventListener("change", (ev) => { if (ev.target.value) { state.date = ev.target.value; render(); } });
  $("radius").addEventListener("input", (ev) => { state.radius = +ev.target.value; $("radiusOut").textContent = state.radius; });
  $("radius").addEventListener("change", render);
  $("kClub").addEventListener("change", (ev) => { state.club = ev.target.checked; render(); });
  $("kFest").addEventListener("change", (ev) => { state.fest = ev.target.checked; render(); });
  $("placeInput").addEventListener("change", async (ev) => {
    const p = await resolvePlace(ev.target.value);
    if (p) { state.place = p; render(); }
    else { $("summary").textContent = `Couldn't find "${ev.target.value}". Try a town name.`; }
  });
  $("locBtn").addEventListener("click", () => {
    if (!navigator.geolocation) return;
    $("summary").textContent = "Finding your location…";
    navigator.geolocation.getCurrentPosition(
      (pos) => { state.place = { name: "My location", ll: [pos.coords.latitude, pos.coords.longitude] }; render(); },
      () => { $("summary").textContent = "Location not available. Type a place."; },
      { timeout: 10000 });
  });
  // Klik op een event: eventpagina in een nieuw tabblad en de plek op de kaart tonen.
  $("results").addEventListener("click", (ev) => {
    const li = ev.target.closest(".ev");
    if (!li) return;
    select(li.dataset.v, false);
    if (!ev.target.closest("a")) window.open(li.querySelector("h2 a").href, "_blank", "noopener");
  });
  $("prevDays").addEventListener("click", () => shiftWindow(-7));
  $("nextDays").addEventListener("click", () => shiftWindow(7));

  // ---------- start ----------
  (async () => {
    await readHash();
    try {
      const res = await fetch("events.json", { cache: "no-cache" });
      const js = await res.json();
      EVENTS = js.events || [];
      SOURCES = js.sources || [];
      if (!SOURCES.length) {
        // Oudere events.json zonder bronnenlijst: haal hem uit status.json.
        try {
          const st = await (await fetch("status.json", { cache: "no-cache" })).json();
          SOURCES = (st.sources || []).filter((x) => x.enabled).map((x) => ({ name: x.name, url: x.site, ig: !!x.instagram }));
        } catch (e) { /* ticker blijft leeg */ }
      }
      const g = new Date(js.generated);
      $("updated").textContent = `Updated ${g.getDate()} ${MONTHS[g.getMonth()]} ${String(g.getHours()).padStart(2, "0")}:${String(g.getMinutes()).padStart(2, "0")}`;
    } catch (e) {
      $("summary").textContent = "Couldn't load the parties (events.json is missing).";
    }
    render();
  })();
})();
