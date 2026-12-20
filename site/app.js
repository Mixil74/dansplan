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
      const url = `https://nominatim.openstreetmap.org/search?format=jsonv2&limit=1&countrycodes=nl,be,de&q=${encodeURIComponent(text)}`;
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
  // Vector map (MapLibre + OpenFreeMap), recoloured to the night palette, with extruded buildings
  // seen almost isometrically: steep pitch and a very narrow field of view.
  const REDUCED = matchMedia("(prefers-reduced-motion: reduce)").matches;
  const VIEW = { pitch: 38, bearing: 25 }; // fairly top-down, turned a little
  // Blue hour over Amsterdam: dark ground, navy water, roads glowing sodium orange,
  // facades warm from the street up, roofs cool slate catching the last of the sky.
  const C = { land: "#0c1124", water: "#0a1838", park: "#0e1a2c", road: "#b8662c", major: "#ffc46e",
              rail: "#1a2150", label: "#9aa5d6", halo: "#0b1029", ink: "#04050f" };
  // Night: dark blue roofs and walls, moonlight from a fixed angle, the feet of the buildings lit
  // warm by the street (three hard bands: a graphic gradient), varying in colour and strength per building.
  // One blue per building, from slate to indigo to steel, so a row of houses reads as separate roofs.
  const ROOFS = ["#3b4766", "#2c3d6e", "#4a5d8c", "#36425e", "#5a6a96", "#28335a", "#43577e",
                 "#3a3f78", "#5b6688", "#2f4a6c", "#4b4f86", "#64739e"];
  const STREET = ["#ffb347", "#ff9a3c", "#ffd27a", "#ff8550", "#ffc061", "#f7a35c", "#ffe09a"];   // lowest band
  const DUSK = ["#a05a4e", "#8f4f52", "#a8735a", "#8a4a5a", "#a0684e", "#93605c", "#aa7f62"];     // middle band
  const HX = 2.25;
  const CLOUDS = false;
  const MOON_SHADOWS = false;   // flat street shadows switched off
  const CITY3D = /[?&]city3d/.test(location.search);   // test: ?city3d draws the buildings in three.js
  // The moon: upper right of the screen in the default view (bearing 25 + 45), 50 degrees from the zenith.
  const MOON = { az: 70, polar: 55 };                                                                                    // height exaggeration
  // Colour by height only: overlapping building parts of the same height then get the same colour,
  // so where OSM stacks them on top of each other there is nothing to flicker between.
  const bhash = (n) => ["%", ["floor", ["+", ["*", ["coalesce", ["get", "render_height"], 6], 37], ["*", ["coalesce", ["get", "render_min_height"], 0], 101]]], n];
  const pick = (arr, salt) => ["match", ["%", ["+", bhash(997), salt], arr.length], ...arr.slice(0, -1).flatMap((c, i) => [i, c]), arr[arr.length - 1]];
  const map = new maplibregl.Map({
    container: "map", style: "https://tiles.openfreemap.org/styles/liberty",
    center: [5.3, 52.2], zoom: 7, ...VIEW, maxPitch: 70, attributionControl: { compact: true },
  });
  window.dpMap = map;
  map.addControl(new maplibregl.NavigationControl({ visualizePitch: true }), "top-left");
  let styleReady = false, pending = null, youMarker = null;
  const markers = new Map(); // venueKey -> marker

  function paint(id, prop, val) { try { map.setPaintProperty(id, prop, val); } catch (e) { /* not this layer type */ } }
  function restyle() {
    const style = map.getStyle();
    const vec = Object.keys(style.sources).find((k) => style.sources[k].type === "vector");
    vecSource = vec;
    for (const l of style.layers) {
      const id = l.id, sl = l["source-layer"] || "";
      if (l.type === "background") paint(id, "background-color", C.land);
      else if (sl === "building" || l.type === "fill-extrusion") map.removeLayer(id);
      else if (l.type === "fill") {
        if (/water/.test(id + sl)) paint(id, "fill-color", C.water);
        else if (/park|wood|grass|forest|landcover|green|cemetery|pitch/.test(id + sl)) paint(id, "fill-color", C.park);
        else paint(id, "fill-color", C.land);
        paint(id, "fill-outline-color", C.ink);
      } else if (l.type === "line") {
        if (/water|river|canal/.test(id + sl)) paint(id, "line-color", C.water);
        else if (/boundary|admin/.test(id + sl)) map.setLayoutProperty(id, "visibility", "none");
        else if (/rail|transit/.test(id)) paint(id, "line-color", C.rail);
        else if (/motorway|trunk|primary/.test(id)) paint(id, "line-color", C.major);
        else if (sl === "transportation") paint(id, "line-color", C.road);
        if (/casing/.test(id)) paint(id, "line-color", C.ink);
      } else if (l.type === "symbol") {
        if (/poi|shield|aerodrome|oneway/.test(id) || sl === "poi") map.setLayoutProperty(id, "visibility", "none");
        else { paint(id, "text-color", C.label); paint(id, "text-halo-color", C.halo); paint(id, "text-halo-width", 1.4); }
      }
    }
    // Street-light glow: a wide blurred line under every road, brightest on the main roads.
    const firstRoad = style.layers.find((l) => (l["source-layer"] || "") === "transportation" && l.type === "line");
    map.addLayer({ id: "dp-road-glow", type: "line", source: vec, "source-layer": "transportation", minzoom: 11,
      filter: ["match", ["get", "class"], ["motorway", "trunk", "primary", "secondary", "tertiary", "minor", "street"], true, false],
      layout: { "line-cap": "round", "line-join": "round" },
      paint: {
        "line-color": ["match", ["get", "class"], ["motorway", "trunk", "primary", "secondary"], "#ffb052", "#ff8a2e"],
        "line-width": ["interpolate", ["exponential", 1.6], ["zoom"], 11, 3, 14, 14, 17, 60],
        "line-blur": ["interpolate", ["exponential", 1.6], ["zoom"], 11, 3, 14, 12, 17, 50],
        "line-opacity": ["match", ["get", "class"], ["motorway", "trunk", "primary", "secondary"], 0.35, 0.2],
      } }, firstRoad ? firstRoad.id : undefined);
    // Buildings: flat comic colours, no shading, a dark ink line along the foot of every wall.
    map.addLayer({ id: "dp-building-ink", type: "line", source: vec, "source-layer": "building", minzoom: 14,
      paint: { "line-color": C.ink, "line-width": ["interpolate", ["linear"], ["zoom"], 14, 0.6, 18, 2] } });
    // City glow on the ground: a heat map over the place labels, so it is strongest in the dense
    // centres and patchy at the edges.
    map.addLayer({ id: "dp-citylight", type: "heatmap", source: vec, "source-layer": "place",
      filter: ["in", ["get", "class"], ["literal", ["city", "town", "village", "suburb", "quarter", "neighbourhood"]]],
      paint: {
        "heatmap-weight": ["match", ["get", "class"], "city", 1, "town", 0.7, "suburb", 0.6, "quarter", 0.5, "neighbourhood", 0.4, 0.35],
        "heatmap-radius": ["interpolate", ["exponential", 2], ["zoom"], 6, 6, 10, 40, 14, 260, 16, 900],
        "heatmap-intensity": ["interpolate", ["linear"], ["zoom"], 6, 0.6, 14, 1.2],
        "heatmap-color": ["interpolate", ["linear"], ["heatmap-density"],
          0, "rgba(0,0,0,0)", 0.2, "rgba(120,60,60,0.25)", 0.5, "rgba(230,120,50,0.45)", 0.8, "rgba(255,170,70,0.6)", 1, "rgba(255,215,130,0.7)"],
        "heatmap-opacity": ["interpolate", ["linear"], ["zoom"], 6, 0.5, 13, 0.4, 17, 0.25],
      } }, "dp-building-ink");
    const H = ["*", ["coalesce", ["get", "render_height"], 6], HX], B0 = ["*", ["coalesce", ["get", "render_min_height"], 0], HX];
    const at = (f) => ["+", B0, ["*", ["-", H, B0], f]];
    const grow = (v) => ["interpolate", ["linear"], ["zoom"], 13, 0, 14.5, v];
    // Street light up the walls as a smooth gradient: thin bands near the street, fading into the
    // dark roof colour. Each building gets its own warm tint and strength; one in six stays dark.
    const NB = 2, LIT = 0.96, NIGHT = "#2a2140";   // two wall tones: street-lit foot, dimmer top
    const hex = (c) => [1, 3, 5].map((i) => parseInt(c.slice(i, i + 2), 16));
    const mix = (a, b, t) => "#" + hex(a).map((v, i) => Math.round(v + (hex(b)[i] - v) * t).toString(16).padStart(2, "0")).join("");
    const STRENGTH = [0.35, 0.6, 0.8, 1, 0.7, 0.9];
    const variant = ["+", ["*", ["%", bhash(991), STRENGTH.length], STREET.length], ["%", bhash(997), STREET.length]];
    const bandColor = (f) => {
      const fall = 0.25 + 0.75 * Math.pow(1 - f, 1.3);   // bright at the street, still warm under the eaves
      const cols = [];
      STRENGTH.forEach((st) => STREET.forEach((c) => cols.push(mix(NIGHT, c, fall * st))));
      return ["match", variant, ...cols.slice(0, -1).flatMap((c, i) => [i, c]), cols[cols.length - 1]];
    };
    const edges = [0, 0.3, LIT];
    const bands = [["dp-buildings", at(LIT), H, pick(ROOFS, 0)]];
    for (let i = 0; i < NB; i++) {
      bands.push([`dp-buildings-${i}`, i === 0 ? B0 : at(edges[i]), at(edges[i + 1]), bandColor((edges[i] + edges[i + 1]) / 2 / LIT)]);
    }
    // Prefer the three.js city (real shadows, smooth street light); the MapLibre layers below stay
    // as the fallback when it can't load.
    const firstSymbol = (map.getStyle().layers.find((l) => l.type === "symbol") || {}).id;
    const useCity3D = () => {
      if (map.getLayer("dp-city3d") || !window.dpCity3D) return;
      try {
        window.dpCity3D(map, { source: vec, exaggerate: HX, moon: { az: MOON.az, el: 90 - MOON.polar }, shade: 0.6,
          roofs: ROOFS, street: STREET, strength: [0.35, 0.6, 0.8, 1, 0.7, 0.9], night: "#2a2140", minZoom: 13,
          // three.js draws the buildings now: MapLibre keeps only the flat map.
          onReady: () => map.getStyle().layers.forEach((l) => {
            if (/^dp-(buildings|moonshadow|building-ink)/.test(l.id)) map.setLayoutProperty(l.id, "visibility", "none");
          }) });
      } catch (e) { console.warn("3D city failed", e); }
    };
    if (CITY3D) { if (window.dpCity3D) setTimeout(useCity3D, 0); else window.addEventListener("dp-city3d", useCity3D, { once: true }); }
    // Hard moon shadows. MapLibre can't cast shadows, so each building's footprint is drawn again,
    // shifted away from the moon by its own shadow length, in a few steps so the copies join into
    // one solid shadow. Buildings are bucketed by height because a shift can't vary per building.
    const away = (MOON.az + 180) * Math.PI / 180, slope = Math.tan(MOON.polar * Math.PI / 180);
    const mpp18 = 78271.517 * Math.cos(52.37 * Math.PI / 180) / 2 ** 18;   // metres per pixel at zoom 18
    const BUCKETS = [[0, 8, 7], [8, 13, 11], [13, 19, 16], [19, 28, 24], [28, 45, 36], [45, 80, 60], [80, 999, 110]];
    if (MOON_SHADOWS) BUCKETS.forEach(([lo, hi, h], bi) => {
      [0.34, 0.67, 1].forEach((f, si) => {
        const px18 = (h * HX * slope * f) / mpp18;
        const tr = (k) => [Math.sin(away) * px18 * k, -Math.cos(away) * px18 * k];
        map.addLayer({ id: `dp-moonshadow-${bi}-${si}`, type: "fill", source: vec, "source-layer": "building", minzoom: 13.5,
          filter: ["all", [">=", ["coalesce", ["get", "render_height"], 6], lo], ["<", ["coalesce", ["get", "render_height"], 6], hi]],
          paint: { "fill-color": "#04081a", "fill-antialias": false,
            "fill-opacity": ["interpolate", ["linear"], ["zoom"], 13.5, 0, 14.2, 0.85],
            "fill-translate-anchor": "map",
            "fill-translate": ["interpolate", ["exponential", 2], ["zoom"], 14, ["literal", tr(1 / 16)], 18, ["literal", tr(1)], 20, ["literal", tr(4)]] } },
          "dp-building-ink");
      });
    });
    for (const [id, base, top, color] of bands) {
      map.addLayer({ id, type: "fill-extrusion", source: vec, "source-layer": "building", minzoom: 13,
        paint: { "fill-extrusion-color": color, "fill-extrusion-height": grow(top), "fill-extrusion-base": grow(base),
          "fill-extrusion-vertical-gradient": false, "fill-extrusion-opacity": 1 } });
    }
    const empty = { type: "FeatureCollection", features: [] };
    map.addSource("dp-cloud-shadows", { type: "geojson", data: empty });
    map.addSource("dp-clouds", { type: "geojson", data: empty });
    map.addSource("dp-rain", { type: "geojson", data: empty });
    map.addLayer({ id: "dp-cloud-shadows", type: "fill", source: "dp-cloud-shadows",
      paint: { "fill-color": "#05061a", "fill-opacity": ["interpolate", ["linear"], ["zoom"], 9, 0.16, 14, 0.1, 15, 0] } }, "dp-building-ink");
    map.addLayer({ id: "dp-clouds", type: "fill-extrusion", source: "dp-clouds",
      paint: {
        "fill-extrusion-color": ["interpolate", ["linear"], ["get", "tone"], 0, "#aab0d6", 0.5, "#e4e7fb", 1, "#ffffff"],
        "fill-extrusion-base": ["get", "b"], "fill-extrusion-height": ["get", "t"],
        "fill-extrusion-vertical-gradient": true,
        // Fade out when you zoom in to street level, so the clouds never block the view.
        "fill-extrusion-opacity": ["interpolate", ["linear"], ["zoom"], 9, 0.15, 13.5, 0.13, 14.8, 0],
      } });
    map.addLayer({ id: "dp-rain", type: "fill-extrusion", source: "dp-rain",
      paint: { "fill-extrusion-color": "#b9c8ff", "fill-extrusion-base": ["get", "b"], "fill-extrusion-height": ["get", "t"],
        "fill-extrusion-vertical-gradient": false,
        "fill-extrusion-opacity": ["interpolate", ["linear"], ["zoom"], 9, 0.45, 14, 0.3, 15, 0] } }, "dp-clouds");
    map.addSource("dp-cloud-points", { type: "geojson", data: empty });
    // Realistic cloud photos (generated once, black keyed out) shown as floating sprites; the 3D puffs
    // above stay only as a fallback when the textures can't load.
    const sizeExpr = (k) => ["interpolate", ["exponential", 2], ["zoom"],
      6, ["*", ["/", ["get", "s"], ["get", "w"]], 1.3393 * k], 16, ["*", ["/", ["get", "s"], ["get", "w"]], 1371.5 * k]];
    const fade = (v) => ["interpolate", ["linear"], ["zoom"], 9, v, 13.5, ["*", v, 0.8], 14.8, 0];
    const load = (id) => map.loadImage(`clouds/${id}.png`).then((r) => { map.addImage(id, r.data); imgWidth[id] = r.data.width; return id; });
    if (CLOUDS) Promise.all(Array.from({ length: 16 }, (_, i) => {
      const id = `cloud${String(i + 1).padStart(2, "0")}`;
      return Promise.all([load(id), load(`${id}-glow`)]).then(() => id).catch(() => null);
    })).then((ids) => {
      cloudImgs = ids.filter(Boolean);
      if (!cloudImgs.length) return;
      map.setLayoutProperty("dp-clouds", "visibility", "none");
      const layout = (img) => ({
        "icon-image": img, "icon-anchor": "center", "icon-rotate": ["get", "rot"],
        "icon-allow-overlap": true, "icon-ignore-placement": true,
        "icon-pitch-alignment": "viewport", "icon-rotation-alignment": "viewport",
        "icon-size": sizeExpr(1),   // follows the map scale: a cloud keeps its size in kilometres
      });
      map.addLayer({ id: "dp-cloud-sprites", type: "symbol", source: "dp-cloud-points", layout: layout(["get", "img"]),
        paint: { "icon-opacity": ["*", ["get", "vis"], 0.25] } });
      // The red rim of the original sheet, recoloured warm: only lit above towns and villages.
      map.addLayer({ id: "dp-cloud-glow", type: "symbol", source: "dp-cloud-points", layout: layout(["concat", ["get", "img"], "-glow"]),
        paint: { "icon-opacity": ["*", ["get", "vis"], ["get", "lit"], 0.7] } });
      clouds.forEach(assignImg);
      refreshPlaces();
      renderClouds();
    });
    let moveQueued = false;
    map.on("move", () => { if (moveQueued) return; moveQueued = true; requestAnimationFrame(() => { moveQueued = false; renderClouds(); }); });
    map.on("idle", () => { const n = places.length; refreshPlaces(); if (places.length !== n) renderClouds(); });
    // Moonlight: cool, from the south-west, fixed to the map so it doesn't turn with the view.
    map.setLight({ anchor: "map", position: [1.5, MOON.az, MOON.polar], color: "#bcd0ff", intensity: 0.6 });
    map.addSource("dp-radius", { type: "geojson", data: empty });
    map.addLayer({ id: "dp-radius-fill", type: "fill", source: "dp-radius", paint: { "fill-color": "#ff4fb4", "fill-opacity": 0.05 } });
    map.addLayer({ id: "dp-radius-line", type: "line", source: "dp-radius", paint: { "line-color": "#ff4fb4", "line-width": 1.5, "line-opacity": 0.7 } });
  }
  map.on("style.load", () => {
    if (map.setVerticalFieldOfView) map.setVerticalFieldOfView(12);
    restyle();
    styleReady = true;
    if (pending) { drawMap(pending); pending = null; }
    renderClouds();
  });

  function circlePoly(ll, km) {
    const pts = [], lat = ll[0] * Math.PI / 180;
    for (let i = 0; i <= 72; i++) {
      const a = (i / 72) * 2 * Math.PI;
      pts.push([ll[1] + (km / (111.32 * Math.cos(lat))) * Math.cos(a), ll[0] + (km / 110.57) * Math.sin(a)]);
    }
    return { type: "Feature", geometry: { type: "Polygon", coordinates: [pts] } };
  }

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
    if (typeof updateChip === "function") updateChip();
    updateWeather();
  }

  // ---------- weather: 3D clouds floating over the map, as cloudy as the forecast for party time ----------
  // Each cloud is a stack of puffs (extruded circles hung at an altitude), so it sits in the scene:
  // it moves, turns and tilts with the map. A soft shadow on the ground, drift along the real wind.
  const weatherCache = new Map();
  let weatherKey = "", clouds = [], wind = { dx: 1, dy: 0 }, cloudTimer = null, cloudImgs = [], vecSource = null;
  const imgWidth = {};
  // Towns and villages in view (from the map's own place labels): clouds above them catch the city light.
  let places = [];
  const PLACE_R = { city: 7, town: 3.5, village: 1.6, suburb: 2, quarter: 1.2, neighbourhood: 0.8 };
  function refreshPlaces() {
    if (!vecSource) return;
    try {
      places = map.querySourceFeatures(vecSource, { sourceLayer: "place" })
        .filter((f) => PLACE_R[f.properties.class] && f.geometry.type === "Point")
        .map((f) => ({ lon: f.geometry.coordinates[0], lat: f.geometry.coordinates[1], r: PLACE_R[f.properties.class] }));
    } catch (e) { places = []; }
    if (!places.length && window.CITIES) places = Object.values(window.CITIES).map((ll) => ({ lat: ll[0], lon: ll[1], r: 4 }));
  }
  function cityLight(lon, lat, rKm) {
    const cl = Math.cos(lat * Math.PI / 180);
    let lit = 0;
    for (const p of places) {
      const d = Math.hypot((p.lon - lon) * 111.32 * cl, (p.lat - lat) * 110.57);
      const reach = p.r + rKm * 0.5;
      if (d < reach) lit = Math.max(lit, 1 - (d / reach) ** 2);
    }
    return lit;
  }
  function assignImg(c) {
    if (!cloudImgs.length) return;
    c.img = cloudImgs[Math.floor(Math.random() * cloudImgs.length)];
  }
  const WEATHER_DEMO = new URLSearchParams(location.search).has("weatherdemo");

  async function forecast(ll) {
    const k = ll.map((x) => x.toFixed(1)).join(",");
    if (!weatherCache.has(k)) {
      const url = `https://api.open-meteo.com/v1/forecast?latitude=${ll[0].toFixed(2)}&longitude=${ll[1].toFixed(2)}` +
        "&hourly=cloud_cover,precipitation,wind_direction_10m&timezone=Europe%2FAmsterdam&forecast_days=16";
      weatherCache.set(k, fetch(url).then((r) => r.json()).catch(() => null));
    }
    return weatherCache.get(k);
  }

  async function updateWeather() {
    if (!CLOUDS) return;
    const key = `${state.date}|${state.place.ll.map((x) => x.toFixed(1))}|${state.radius}`;
    if (key === weatherKey) return;
    weatherKey = key;
    if (WEATHER_DEMO) {
      const days = Math.round((fromIso(state.date) - fromIso(iso(partyToday()))) / 86400000);
      return makeClouds([95, 60, 30][days] ?? 0, days === 0 ? 1 : 0, 250);
    }
    const js = await forecast(state.place.ll);
    if (key !== weatherKey) return; // the user moved on meanwhile
    const next = fromIso(state.date); next.setDate(next.getDate() + 1);
    const want = new Set([21, 22, 23].map((h) => `${state.date}T${String(h).padStart(2, "0")}:00`)
      .concat([0, 1, 2, 3].map((h) => `${iso(next)}T0${h}:00`)));
    let cloud = 0, rain = 0, sx = 0, sy = 0, n = 0;
    (js?.hourly?.time || []).forEach((t, i) => {
      if (!want.has(t)) return;
      cloud += js.hourly.cloud_cover[i] || 0; rain += js.hourly.precipitation[i] || 0;
      const d = (js.hourly.wind_direction_10m[i] || 0) * Math.PI / 180; sx += Math.sin(d); sy += Math.cos(d); n++;
    });
    // wind_direction is where the wind comes FROM: the clouds go the other way.
    makeClouds(n ? cloud / n : 0, n ? rain / n : 0, n ? Math.atan2(sx, sy) * 180 / Math.PI : 250);
  }

  function rnd(a, b) { return a + Math.random() * (b - a); }

  function makeClouds(cover, rain, fromDeg) {
    const to = (fromDeg + 180) * Math.PI / 180;
    wind = { dx: Math.sin(to), dy: Math.cos(to) };
    const km = state.radius;
    const count = Math.round((cover / 100) * 130);
    clouds = [];
    for (let i = 0; i < count; i++) {
      const size = Math.min(1, Math.max(0.18, km * rnd(0.02, 0.048))); // cloud width in km
      const base = rnd(5000, 10000);                                  // metres up: where clouds really hang
      // A cumulus: many overlapping puffs of different sizes on a flat base, tallest in the middle,
      // stretched a little along its length.
      const puffs = [];
      const np = 5 + Math.floor(Math.random() * 4);
      for (let j = 0; j < np; j++) {
        const ang = Math.random() * 2 * Math.PI, d = Math.sqrt(Math.random()) * 0.45;
        const x = Math.cos(ang) * d * size * 1.5, y = Math.sin(ang) * d * size * 0.75;
        const centre = 1 - d / 0.45;                                    // 1 in the middle, 0 at the rim
        puffs.push({ x, y, r: size * rnd(0.1, 0.22) * (0.7 + 0.5 * centre),
          b: base + rnd(0, 25) + (1 - centre) * size * 25,
          t: base + size * (60 + 220 * centre * rnd(0.6, 1.1)), ground: d < 0.35 });
      }
      const wet = rain >= 0.3;
      const drops = [];
      if (wet) for (let j = 0; j < 14; j++) {
        const ang = Math.random() * 2 * Math.PI, d = Math.sqrt(Math.random()) * 0.4;
        drops.push({ x: Math.cos(ang) * d * size * 1.5, y: Math.sin(ang) * d * size * 0.75, phase: Math.random(), v: rnd(0.8, 1.2) });
      }
      const c = { x: rnd(-1.1, 1.1) * km, y: rnd(-1.1, 1.1) * km, puffs, speed: rnd(0.8, 1.4), base, size, drops,
        tone: wet ? rnd(0, 0.15) : rnd(0.55, 1), rot: rnd(-8, 8) };
      assignImg(c);
      clouds.push(c);
    }
    renderClouds();
    clearInterval(cloudTimer);
    if (clouds.length && !REDUCED) cloudTimer = setInterval(() => {
      const lim = state.radius * 1.5;
      clouds.forEach((c) => {
        c.x += wind.dx * c.speed * state.radius * 0.0012;
        c.y += wind.dy * c.speed * state.radius * 0.0012;
        if (Math.abs(c.x) > lim) c.x = -Math.sign(c.x) * lim * 0.95;
        if (Math.abs(c.y) > lim) c.y = -Math.sign(c.y) * lim * 0.95;
      });
      renderClouds();
    }, clouds.some((c) => c.drops.length) ? 60 : 120);
  }

  function puffPoly(lon, lat, rKm, n = 28) {
    const pts = [], cl = Math.cos(lat * Math.PI / 180);
    for (let i = 0; i <= n; i++) {
      const a = (i / n) * 2 * Math.PI;
      pts.push([lon + (rKm / (111.32 * cl)) * Math.cos(a), lat + (rKm / 110.57) * Math.sin(a)]);
    }
    return [pts];
  }

  function square(lon, lat, mKm, cl) {
    const dx = mKm / (111.32 * cl), dy = mKm / 110.57;
    return [[[lon - dx, lat - dy], [lon + dx, lat - dy], [lon + dx, lat + dy], [lon - dx, lat + dy], [lon - dx, lat - dy]]];
  }

  // Where the camera's line of sight through a cloud at altitude h meets the ground: draw the sprite
  // there, scaled up because it is closer to the camera. Gives true parallax against the streets.
  function camera() {
    const c = map.getCenter(), z = map.getZoom(), pitch = map.getPitch() * Math.PI / 180, bear = map.getBearing() * Math.PI / 180;
    const fov = (map.getVerticalFieldOfView ? map.getVerticalFieldOfView() : 36.87) * Math.PI / 180;
    const mpp = 40075016.686 * Math.cos(c.lat * Math.PI / 180) / (512 * 2 ** z);
    const dist = (map.getCanvas().clientHeight / 2) / Math.tan(fov / 2) * mpp;
    return { lon: c.lng, lat: c.lat, alt: dist * Math.cos(pitch),
             e: -Math.sin(bear) * dist * Math.sin(pitch), n: -Math.cos(bear) * dist * Math.sin(pitch) };
  }
  function lift(cam, lon, lat, h) {
    const cl = Math.cos(cam.lat * Math.PI / 180);
    const pe = (lon - cam.lon) * 111320 * cl, pn = (lat - cam.lat) * 110570;
    const ratio = cam.alt / h;
    if (ratio < 1.15) return null;                                    // camera at or under the clouds
    const t = cam.alt / (cam.alt - h);
    const ge = cam.e + (pe - cam.e) * t, gn = cam.n + (pn - cam.n) * t;
    return { lon: cam.lon + ge / (111320 * cl), lat: cam.lat + gn / 110570, scale: t, vis: Math.min(1, (ratio - 1.15) / 0.6) };
  }

  function renderClouds() {
    if (!CLOUDS) return;
    if (!styleReady || !map.getSource("dp-clouds")) return;
    const [lat0, lon0] = state.place.ll, cl = Math.cos(lat0 * Math.PI / 180);
    const toLL = (xKm, yKm) => [lon0 + xKm / (111.32 * cl), lat0 + yKm / 110.57];
    const puffs = [], shadows = [];
    clouds.forEach((c) => c.puffs.forEach((p) => {
      const [lon, lat] = toLL(c.x + p.x, c.y + p.y);
      puffs.push({ type: "Feature", properties: { b: p.b, t: p.t, tone: c.tone }, geometry: { type: "Polygon", coordinates: puffPoly(lon, lat, p.r) } });
    }));
    // One soft oval shadow per cloud: three nested ovals, so it is darkest in the middle.
    // The moon is low in the north-west tonight; shadows fall a little to the south-east.
    clouds.forEach((c) => {
      const cx = c.x + c.size * 0.25, cy = c.y - c.size * 0.25;
      [1, 0.72, 0.45].forEach((k) => {
        const pts = [];
        for (let i = 0; i <= 36; i++) {
          const a = (i / 36) * 2 * Math.PI;
          pts.push(toLL(cx + Math.cos(a) * c.size * 0.8 * k, cy + Math.sin(a) * c.size * 0.38 * k));
        }
        shadows.push({ type: "Feature", properties: {}, geometry: { type: "Polygon", coordinates: [pts] } });
      });
    });
    // Rain: thin streaks falling from the cloud base to the street, each on its own clock.
    const rainF = [], now = performance.now() / 1000;
    clouds.forEach((c) => c.drops.forEach((d) => {
      const t = (d.phase + now * 0.35 * d.v) % 1;
      const top = c.base * (1 - t), len = c.base * 0.45;
      const [lon, lat] = toLL(c.x + d.x + t * c.size * 0.08, c.y + d.y);
      rainF.push({ type: "Feature", properties: { b: Math.max(0, top - len), t: top },
        geometry: { type: "Polygon", coordinates: square(lon, lat, Math.max(0.008, state.radius * 0.0014), cl) } });
    }));
    map.getSource("dp-rain").setData({ type: "FeatureCollection", features: rainF });
    map.getSource("dp-clouds").setData({ type: "FeatureCollection", features: puffs });
    const cam = camera(), pts = [];
    clouds.filter((c) => c.img).forEach((c) => {
      const [lon, lat] = toLL(c.x, c.y);
      const g = lift(cam, lon, lat, c.base);
      if (!g) return;
      pts.push({ type: "Feature", properties: { img: c.img, w: imgWidth[c.img] || 256, s: c.size * 1.7 * g.scale, rot: c.rot,
        vis: +g.vis.toFixed(2), lit: +cityLight(lon, lat, c.size).toFixed(2) }, geometry: { type: "Point", coordinates: [g.lon, g.lat] } });
    });
    map.getSource("dp-cloud-points").setData({ type: "FeatureCollection", features: pts });
    map.getSource("dp-cloud-shadows").setData({ type: "FeatureCollection", features: shadows });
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
      run.style.animationDuration = `${Math.max(24, (w1 * reps) / 22.5)}s`;
      run.style.animation = "";
    });
  }

  function drawMap(list) {
    if (!styleReady) { pending = list; return; }
    markers.forEach((m) => m.remove());
    markers.clear();
    const here = state.place.ll;
    const poly = circlePoly(here, state.radius);
    map.getSource("dp-radius").setData({ type: "FeatureCollection", features: [poly] });
    if (youMarker) youMarker.remove();
    const you = document.createElement("div"); you.className = "you";
    youMarker = new maplibregl.Marker({ element: you }).setLngLat([here[1], here[0]]).addTo(map);

    const groups = new Map();
    list.forEach((e) => { const k = vkey(e); (groups.get(k) || groups.set(k, []).get(k)).push(e); });
    groups.forEach((evs, k) => {
      const fest = evs.every((e) => e.kind === "festival");
      const size = evs.length > 1 ? 26 : 20;
      const el = document.createElement("button");
      el.type = "button"; el.className = "pinwrap";
      el.setAttribute("aria-label", evs[0].venue || evs[0].city || "Party");
      const tip = evs.length > 1 ? `${evs[0].title} +${evs.length - 1}` : evs[0].title;
      el.innerHTML = `<div class="pin ${fest ? "fest" : ""}" style="width:${size}px;height:${size}px">${evs.length > 1 ? evs.length : ""}</div>`
        + `<span class="pintip">${esc(tip || "")}</span>`;
      const venue = evs[0].venue || evs[0].city || "";
      const popup = new maplibregl.Popup({ offset: 16, closeButton: false })
        .setHTML(`<b>${esc(venue)}</b><ul>${evs.map((e) => `<li>${esc(e.title)}</li>`).join("")}</ul>`);
      const m = new maplibregl.Marker({ element: el, anchor: "bottom" }).setLngLat([evs[0].lon, evs[0].lat]).setPopup(popup).addTo(map);
      el.addEventListener("click", () => select(k, true));
      markers.set(k, m);
    });
    const xs = poly.geometry.coordinates[0].map((p) => p[0]), ys = poly.geometry.coordinates[0].map((p) => p[1]);
    map.fitBounds([[Math.min(...xs), Math.min(...ys)], [Math.max(...xs), Math.max(...ys)]],
      { ...VIEW, padding: (() => { const p = window.mapPadding ? window.mapPadding() : { top: 0, bottom: 0, left: 0, right: 0 }; return { top: p.top + 30, bottom: p.bottom + 30, left: p.left + 30, right: p.right + 30 }; })(), duration: REDUCED ? 0 : 900 });
  }

  // Zoom at which about 500 m fills the shorter side of the map.
  function zoomFor(metres, lat) {
    const c = map.getCanvas(), px = Math.min(c.clientWidth, c.clientHeight);
    return Math.log2(40075016.686 * Math.cos(lat * Math.PI / 180) * px / (512 * metres));
  }
  function select(k, fromMap) {
    state.sel = k;
    document.querySelectorAll(".ev").forEach((li) => li.classList.toggle("on", li.dataset.v === k));
    markers.forEach((m, mk) => m.getElement().firstElementChild?.classList.toggle("on", mk === k));
    const m = markers.get(k);
    if (!m) return;
    if (fromMap) {
      const li = document.querySelector(`.ev[data-v="${k}"]`);
      if (PHONE.matches) {
        document.querySelectorAll(".ev.open").forEach((x) => x.classList.remove("open"));
        li?.classList.add("open");
        if (sheetPos === "peek") setSheet("half");
      }
      li?.scrollIntoView({ block: "nearest", behavior: REDUCED ? "auto" : "smooth" });
      // Clicked on the map: glide in, the same way hovering a name in the list does.
      map.flyTo({ center: m.getLngLat(), zoom: Math.max(map.getZoom(), zoomFor(500, m.getLngLat().lat)), ...VIEW, padding: window.mapPadding ? window.mapPadding() : 0,
        duration: REDUCED ? 0 : 1600, curve: 1.3 });
    } else {
      // Fly in close enough for the buildings to rise around the venue.
      map.flyTo({ center: m.getLngLat(), zoom: zoomFor(500, m.getLngLat().lat), ...VIEW, padding: window.mapPadding ? window.mapPadding() : 0, duration: REDUCED ? 0 : 1400 });
      if (!m.getPopup().isOpen()) m.togglePopup();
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
    if (PHONE.matches) {
      // Phone: a tap opens the row (lineup, links) and shows the venue on the map above the sheet.
      if (ev.target.closest("a")) return;
      const was = li.classList.contains("open");
      document.querySelectorAll(".ev.open").forEach((x) => x.classList.remove("open"));
      li.classList.toggle("open", !was);
      setSheet("half");
      select(li.dataset.v, false);
      return;
    }
    select(li.dataset.v, false);
    if (!ev.target.closest("a")) window.open(li.querySelector("h2 a").href, "_blank", "noopener");
  });

  // ---------- phone: the list lives in a sheet you pull up over the full-screen map ----------
  const PHONE = matchMedia("(max-width: 760px)");
  const sheet = $("sheet");
  let sheetPos = "half";
  const SNAP = { peek: () => 150, half: () => innerHeight * 0.5, full: () => sheet.offsetHeight };
  function setSheet(pos) {
    if (!PHONE.matches) return;
    sheetPos = pos;
    sheet.style.setProperty("--sheet-y", `${Math.max(0, sheet.offsetHeight - SNAP[pos]())}px`);
  }
  // Space the sheet covers, so the map centres venues in the part you can still see.
  window.mapPadding = () => PHONE.matches
    ? { top: 40, left: 20, right: 20, bottom: Math.min(innerHeight * 0.6, sheet.offsetHeight - (parseFloat(getComputedStyle(sheet).getPropertyValue("--sheet-y")) || 0)) }
    : { top: 0, left: 0, right: 0, bottom: 0 };
  function updateChip() {
    const where = state.place.name === "My location" ? "My location" : state.place.name;
    const day = state.date === iso(partyToday()) ? "tonight" : dayLabel(state.date);
    $("chip").textContent = `${where} · ${state.radius} km · ${day}`;
  }
  $("chip").addEventListener("click", () => {
    const open = $("filters").classList.toggle("open");
    $("chip").setAttribute("aria-expanded", open);
    if (open) setSheet("full");
  });
  // Drag by the handle, the chip or the day strip; a flick decides where it lands.
  let drag = null;
  const startDrag = (ev) => {
    if (!PHONE.matches || ev.target.closest("input, select, .filters")) return;
    drag = { y0: ev.clientY, t0: performance.now(), base: parseFloat(getComputedStyle(sheet).getPropertyValue("--sheet-y")) || 0, moved: false };
    sheet.classList.add("dragging");
  };
  const moveDrag = (ev) => {
    if (!drag) return;
    const dy = ev.clientY - drag.y0;
    if (Math.abs(dy) > 6) drag.moved = true;
    const y = Math.min(sheet.offsetHeight - SNAP.peek(), Math.max(0, drag.base + dy));
    sheet.style.setProperty("--sheet-y", `${y}px`);
  };
  const endDrag = (ev) => {
    if (!drag) return;
    sheet.classList.remove("dragging");
    const dy = ev.clientY - drag.y0, v = dy / Math.max(1, performance.now() - drag.t0);
    const moved = drag.moved;
    drag = null;
    if (!moved) return;
    const visible = sheet.offsetHeight - (parseFloat(getComputedStyle(sheet).getPropertyValue("--sheet-y")) || 0);
    let pos;
    if (v < -0.5) pos = sheetPos === "peek" ? "half" : "full";
    else if (v > 0.5) pos = sheetPos === "full" ? "half" : "peek";
    else pos = ["peek", "half", "full"].reduce((a, b) => Math.abs(SNAP[b]() - visible) < Math.abs(SNAP[a]() - visible) ? b : a);
    setSheet(pos);
  };
  for (const el of [$("grab"), $("chip"), sheet.querySelector(".search"), $("summary")]) el.addEventListener("pointerdown", startDrag);
  addEventListener("pointermove", moveDrag);
  addEventListener("pointerup", endDrag);
  addEventListener("pointercancel", endDrag);
  $("grab").addEventListener("click", () => setSheet(sheetPos === "full" ? "half" : sheetPos === "half" ? "full" : "half"));
  // The list pulls the sheet down when you drag it down from the very top.
  let listTouch = null;
  $("results").addEventListener("touchstart", (ev) => { listTouch = $("results").scrollTop <= 0 ? ev.touches[0].clientY : null; }, { passive: true });
  $("results").addEventListener("touchmove", (ev) => {
    if (listTouch != null && ev.touches[0].clientY - listTouch > 60 && sheetPos !== "peek") {
      setSheet(sheetPos === "full" ? "half" : "peek"); listTouch = null;
    }
  }, { passive: true });
  // Ticker sits at the bottom of the sheet on a phone.
  function placeTicker() {
    const t = document.querySelector(".ticker");
    if (PHONE.matches && t.parentElement !== sheet) sheet.appendChild(t);
    else if (!PHONE.matches && t.parentElement === sheet) document.body.insertBefore(t, document.querySelector(".app").nextSibling);
  }
  PHONE.addEventListener("change", () => { placeTicker(); setSheet(sheetPos); map.resize(); });
  addEventListener("resize", () => setSheet(sheetPos));
  placeTicker();
  setSheet("half");
  // Hover over an event: glide to it. A short pause first, so sweeping the mouse down the list
  // doesn't send the map back and forth.
  let hoverTimer = null, hoverKey = null;
  $("results").addEventListener("mouseover", (ev) => {
    const li = ev.target.closest(".ev");
    if (!li || li.dataset.v === hoverKey) return;
    hoverKey = li.dataset.v;
    clearTimeout(hoverTimer);
    hoverTimer = setTimeout(() => {
      const m = markers.get(hoverKey);
      if (!m) return;
      document.querySelectorAll(".ev").forEach((x) => x.classList.toggle("on", x.dataset.v === hoverKey));
      markers.forEach((mm, mk) => mm.getElement().firstElementChild?.classList.toggle("on", mk === hoverKey));
      map.flyTo({ center: m.getLngLat(), zoom: zoomFor(500, m.getLngLat().lat), ...VIEW, padding: window.mapPadding ? window.mapPadding() : 0,
        duration: REDUCED ? 0 : 1600, curve: 1.3, essential: false });
    }, 220);
  });
  $("results").addEventListener("mouseleave", () => { clearTimeout(hoverTimer); hoverKey = null; });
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
