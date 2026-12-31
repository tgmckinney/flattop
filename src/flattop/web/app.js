"use strict";
// Flattop plotting table. Talks only to /api; a player seat only ever receives its own side's view.

const px = (p) => pointOn(map, p);
const inArea = (p, a = S.d.area) => !a || (p.lat >= a.south && p.lat <= a.north && (((p.lon - a.west) % 360) + 360) % 360 <= areaWidth(a));
// Where a strike will meet a moving contact; mirrors the aim in engine._apply_strike.
function intercept(from, c, aircraft, types) {
  const ks = Object.entries(aircraft).filter(([, n]) => n > 0).map(([k]) => k);
  if (!ks.length) return c.estimated_pos;
  const speed = Math.min(...ks.map((k) => types[k].speed_kn));
  let aim = c.estimated_pos;
  for (let i = 0; i < 2; i++) aim = dest(c.estimated_pos, c.reported_course, (c.reported_speed_kn * dist(from, aim)) / speed);
  return aim;
}
// --- state -----------------------------------------------------------------------------------
const emptyDraft = () => ({ moves: [], cap: [], decks: [], searches: [], strikes: [] });
const S = {
  body: null, d: null, selected: null, picking: false, markers: [], pollTimer: null,
  draft: emptyDraft(),
  form: { search: null, strike: null },
  sheets: [],
};

function norm(body) {
  if (body.setup) return Setup.data(body.setup);
  if (body.view) {
    const v = body.view;
    return { side: v.side, time: v.time, isDay: v.is_day, tfs: v.task_forces, bases: v.airbases, contacts: v.contacts,
             searches: v.searches, strikes: v.strikes, log: v.log, types: v.aircraft_types, weather: v.weather, forecast: v.forecast, area: v.area, keepScore: v.keep_score, headStart: v.head_start,
             targets: v.targets, attacker: v.attacker, objective: v.targets.find((t) => v.task_forces.some((f) => f.objective && dist(f.objective, t.pos) < 1))?.name };
  }
  const s = body.state;
  const tod = s.time.slice(11, 19);
  return {
    side: null, time: s.time, isDay: s.daylight.sunrise <= tod && tod < s.daylight.sunset,
    tfs: s.task_forces, bases: s.airbases, searches: s.searches, strikes: s.strikes, log: s.log, types: s.aircraft_types,
    weather: body.weather ?? [], forecast: {}, area: s.area, keepScore: s.keep_score, headStart: s.head_start,
    targets: s.open?.targets ?? [], attacker: s.open?.attacker, objective: s.open?.objective,
    contacts: s.contacts.map((c) => ({ ...c, near: body.near?.[c.id], estimated_pos: c.reported_pos, uncertainty_nm: c.error_nm, age_minutes: null })),
  };
}
const units = () => [...S.d.tfs, ...S.d.bases];
const unit = (id) => units().find((u) => u.id === id);
const mine = (u) => S.d.side && u.side === S.d.side;
const isTf = (u) => "ships" in u;
const operational = (u) => (isTf(u) ? u.ships.some(deckOpen) : u.operational);

// --- map -------------------------------------------------------------------------------------
let map;
// Degree scale along the top and left edges, like a chart border. HTML, so no glyph server is needed.
const GRID_LABEL_MIN_PX = 44; // closer than this, label fewer lines
function fmtDeg(v, pos, neg) { return `${Math.abs(v)}°${v < 0 ? neg : v > 0 ? pos : ""}`; }
const fmtLon = (v) => (Math.abs(wrapLon(v)) === 180 ? "180°" : fmtDeg(wrapLon(v), "E", "W"));
function gridLabels() {
  const box = map.getContainer().querySelector(".grid-labels");
  const b = map.getBounds(), { width, height } = map.getContainer().getBoundingClientRect();
  const degPx = map.project([161, -9]).x - map.project([160, -9]).x, step = [1, 5, 10].find((n) => n * degPx >= GRID_LABEL_MIN_PX) ?? 30;
  // Latitude labels start below the top-left controls (zoom, clouds toggle, whatever is added there later).
  const ctrls = map.getContainer().querySelector(".maplibregl-ctrl-top-left");
  const latTop = (ctrls ? ctrls.getBoundingClientRect().bottom - map.getContainer().getBoundingClientRect().top : 84) + 10;
  const out = [];
  for (let lon = Math.ceil(b.getWest() / step) * step; lon <= b.getEast(); lon += step) {
    if ((((lon - GRID.west) % 360) + 360) % 360 > GRID.east - GRID.west) continue;
    const x = map.project([lon, b.getNorth()]).x;
    if (x > 56 && x < width - 24) out.push(h("span", { class: `gl lon${lon % 5 ? "" : " major"}`, style: `left:${x}px` }, fmtLon(lon)));
  }
  for (let lat = Math.ceil(Math.max(b.getSouth(), GRID.south) / step) * step; lat <= Math.min(b.getNorth(), GRID.north); lat += step) {
    const y = map.project([b.getWest(), lat]).y;
    if (y > latTop && y < height - 40) out.push(h("span", { class: `gl lat${lat % 5 ? "" : " major"}`, style: `top:${y}px` }, fmtDeg(lat, "N", "S")));
  }
  box.replaceChildren(...out);
}
const css = (v) => getComputedStyle(document.documentElement).getPropertyValue(v).trim();

const SEA_KEY = "flattop.sea";
const Sea = { name: (() => { try { return localStorage.getItem(SEA_KEY) === "light" ? "light" : "dark"; } catch { return "dark"; } })() };
const seaTheme = () => SEA_THEMES[Sea.name];
function setSea(name) {
  Sea.name = name;
  try { localStorage.setItem(SEA_KEY, name); } catch { /* private window: just don't remember */ }
  const t = seaTheme();
  map.getContainer().classList.toggle("light-sea", name === "light");
  map.setPaintProperty("sea", "background-color", t.sea);
  map.setPaintProperty("land", "fill-color", t.land);
  map.setPaintProperty("land", "fill-outline-color", t.landEdge);
  map.setPaintProperty("relief", "color-relief-color", reliefColor(t));
  map.setPaintProperty("hillshade", "hillshade-exaggeration", shadeAmount(t));
  map.setPaintProperty("hillshade", "hillshade-shadow-color", t.shadow);
  map.setPaintProperty("hillshade", "hillshade-highlight-color", t.highlight);
  map.setPaintProperty("coast", "line-color", t.coast);
  map.setPaintProperty("grid", "line-color", t.gridGroove);
  map.setPaintProperty("grid-lip", "line-color", t.gridLip);
  map.setPaintProperty("outside", "fill-color", t.outside);
  map.setPaintProperty("area-edge", "line-color", t.edge);
  for (const id of ["lines", "areas-line"]) map.setPaintProperty(id, "line-color", courseColor(t));
  SeaToggle.btn.textContent = name === "light" ? "☾ Dark sea" : "☀ Light sea";
  SeaToggle.btn.setAttribute("aria-pressed", String(name === "light"));
}

class SeaToggle {
  onAdd() {
    SeaToggle.btn = h("button", { type: "button", title: "Switch between the dark and the light map",
      onclick: () => setSea(Sea.name === "light" ? "dark" : "light") }, "");
    this.el = h("div", { class: "maplibregl-ctrl maplibregl-ctrl-group wx-toggle" }, SeaToggle.btn);
    return this.el;
  }
  onRemove() { this.el.remove(); }
}
function initMap() {
  const area = norm(S.body).area;
  if (area) setMiddle(area.west + areaWidth(area) / 2);
  map = new maplibregl.Map({
    container: "map",
    style: { version: 8, sources: {}, layers: [{ id: "sea", type: "background", paint: { "background-color": seaTheme().sea } }] },
    ...(area ? { bounds: areaBox(area), fitBoundsOptions: { padding: 12 } } : { center: [161, -9], zoom: 5.2 }), attributionControl: false,
  });
  map.addControl(new maplibregl.AttributionControl({ compact: true, customAttribution: [RELIEF_CREDIT, PLACES_CREDIT] }), "bottom-right");
  map.addControl(new maplibregl.NavigationControl({ showCompass: false }), "top-left");
  map.addControl(new maplibregl.ScaleControl({ unit: "nautical" }), "bottom-left");
  map.addControl(new CloudToggle(), "top-left");
  map.addControl(new PlaceToggle(), "top-left");
  map.addControl(new SeaToggle(), "top-left");
  Places.layer = new PlaceLayer(map, { taken: takenBoxes, inside: (p) => !!S.d && inArea(p), // the map can move before the game is there
    skip: () => new Set([...(S.d?.bases ?? []), ...(S.d?.targets ?? [])].map((b) => b.name)) });
  if (area) Places.layer.opening = map.getZoom();
  Places.layer.show(Places.on);
  Places.layer.load().catch(() => toast("Place names could not be loaded; the plot still works."));
  Clouds.layer = new CloudLayer(map);
  Clouds.layer.show(Clouds.on);
  map.on("load", async () => {
    addRelief(map, seaTheme());
    addGrid(map, seaTheme());
    addArea(map, area, seaTheme());
    map.addSource("weather", { type: "geojson", data: { type: "FeatureCollection", features: [] } });
    // The clouds themselves are an HTML overlay (see clouds below); this outline only shows while they are hidden.
    map.addLayer({ id: "weather-line", type: "line", source: "weather", layout: { visibility: Clouds.on ? "none" : "visible" },
      paint: { "line-color": css("--cloud"), "line-width": 1, "line-opacity": 0.6, "line-dasharray": [1, 2] } });
    for (const id of ["areas", "lines"]) map.addSource(id, { type: "geojson", data: { type: "FeatureCollection", features: [] } });
    map.addLayer({ id: "areas-fill", type: "fill", source: "areas", paint: { "fill-color": ["get", "color"], "fill-opacity": ["get", "opacity"] } });
    map.addLayer({ id: "areas-line", type: "line", source: "areas", paint: { "line-color": ["get", "color"], "line-width": 1, "line-dasharray": [3, 2] } });
    map.addLayer({ id: "lines", type: "line", source: "lines", paint: { "line-color": ["get", "color"], "line-width": 1.6, "line-dasharray": [4, 3] } });
    map.on("click", onMapClick);
    map.on("zoomend", declutter);
    map.getContainer().append(h("div", { class: "grid-labels" }));
    map.on("move", gridLabels);
    map.on("resize", gridLabels);
    gridLabels();
    setSea(Sea.name);
    try {
      await loadLand(map);
    } catch { toast("Coastlines could not be loaded; the plot still works."); }
    drawMap();
  });
}

// --- places ----------------------------------------------------------------------------------
const PLACES_KEY = "flattop.places";
const Places = {
  on: (() => { try { return localStorage.getItem(PLACES_KEY) !== "off"; } catch { return true; } })(),
  layer: null,
  get all() { return this.layer?.all ?? []; },
};

function setPlaces(on) {
  Places.on = on;
  try { localStorage.setItem(PLACES_KEY, on ? "on" : "off"); } catch { /* private window: just don't remember */ }
  PlaceToggle.show();
  Places.layer.show(on);
}

class PlaceToggle {
  static show() {
    PlaceToggle.btn.classList.toggle("off", !Places.on);
    PlaceToggle.btn.setAttribute("aria-pressed", String(Places.on));
    PlaceToggle.btn.title = Places.on ? "Hide place names" : "Show place names";
  }
  onAdd() {
    PlaceToggle.btn = h("button", { type: "button", onclick: () => setPlaces(!Places.on) }, "⌖ Places");
    PlaceToggle.show();
    this.el = h("div", { class: "maplibregl-ctrl maplibregl-ctrl-group wx-toggle" }, PlaceToggle.btn);
    return this.el;
  }
  onRemove() { this.el.remove(); }
}

/** The boxes on the map that place names must not cover: each marker with its label, and the buttons at the top left. */
function takenBoxes() {
  const m = map.getContainer().getBoundingClientRect(), b = map.getContainer().querySelector(".maplibregl-ctrl-top-left").getBoundingClientRect();
  return [...S.markers.flatMap((k) => {
    const p = px(k.at), t = k.tagBox;
    return [[p.x - 10, p.y - 10, p.x + 10, p.y + 10], ...(t ? [[p.x + t.x, p.y + t.y, p.x + t.x + t.w, p.y + t.y + t.h]] : [])];
  }), [0, 0, b.right - m.left, b.bottom - m.top]];
}

// --- clouds ----------------------------------------------------------------------------------
// They cover everything on the map, markers included, so the player can click them away to see what is underneath.
const CLOUD_KEY = "flattop.clouds";
const Clouds = {
  on: (() => { try { return localStorage.getItem(CLOUD_KEY) !== "off"; } catch { return true; } })(),
  layer: null,
};

function setClouds(on) {
  Clouds.on = on;
  try { localStorage.setItem(CLOUD_KEY, on ? "on" : "off"); } catch { /* private window: just don't remember */ }
  Clouds.layer.show(on);
  if (map.getLayer("weather-line")) map.setLayoutProperty("weather-line", "visibility", on ? "none" : "visible");
  CloudToggle.btn.classList.toggle("off", !on);
  CloudToggle.btn.setAttribute("aria-pressed", String(on));
  CloudToggle.btn.title = on ? "Hide clouds to see what is underneath" : "Show clouds";
}

class CloudToggle {
  onAdd() {
    const btn = h("button", { type: "button", class: Clouds.on ? "" : "off", "aria-pressed": String(Clouds.on),
      title: Clouds.on ? "Hide clouds to see what is underneath" : "Show clouds", onclick: () => setClouds(!Clouds.on) }, "☁ Clouds");
    CloudToggle.btn = btn;
    this.el = h("div", { class: "maplibregl-ctrl maplibregl-ctrl-group wx-toggle" }, btn);
    return this.el;
  }
  onRemove() { this.el.remove(); }
}

function sideColor(side) { return css(side === "japan" ? "--japan" : "--allied"); }
function enemyOf(side) { return side === "japan" ? "allied" : "japan"; }

function drawMap() {
  if (!map || !map.getSource("areas") || !S.d) return;
  const areas = [], lines = [];
  const poly = (coords, color, opacity = 0.08) => areas.push({ type: "Feature", properties: { color, opacity }, geometry: { type: "Polygon", coordinates: [coords] } });
  const line = (a, b, color) => lines.push({ type: "Feature", properties: { color }, geometry: { type: "LineString", coordinates: [ll(a), ll(b)] } });

  for (const c of S.d.contacts) poly(circle(c.estimated_pos, Math.max(c.uncertainty_nm, 3)), sideColor(enemyOf(c.side ?? S.d.side)), 0.12);
  for (const m of S.d.searches) poly(sector(m.origin, m.bearing_from, m.bearing_to, m.radius_nm), sideColor(m.side), 0.06);
  for (const m of S.d.strikes) {
    const src = unit(m.source_id);
    if (src) line(src.pos, m.aim, sideColor(m.side));
  }
  const path = (from, points, color) => points.forEach((p, i) => line(i ? points[i - 1] : from, p, color));
  for (const tf of S.d.tfs) if (tf.waypoint && tf.speed_kn > 0) path(tf.pos, tf.route, sideColor(tf.side));
  // Draft orders, in the accent colour.
  const acc = css("--accent");
  for (const o of S.draft.moves) path(unit(o.tf_id).pos, Decks.routeOf(o)?.points ?? [], acc);
  for (const o of S.draft.searches) {
    const u = unit(o.source_id);
    poly(sector(u.pos, o.bearing_from, o.bearing_to, o.radius_nm || S.d.types[o.aircraft].search_radius_nm), acc, 0.1);
  }
  for (const o of S.draft.strikes) {
    const src = unit(o.source_id), c = S.d.contacts.find((c) => c.id === o.contact_id);
    if (c || o.aim) line(src.pos, o.aim ?? intercept(src.pos, c, strikeAir(o), S.d.types), acc);
  }
  const sel = S.selected && unit(S.selected);
  if (sel && S.form.strike?.aim && S.form.strike.target === "point") line(sel.pos, S.form.strike.aim, acc);
  if (sel && S.form.search) {
    const f = S.form.search, t = S.d.types[f.aircraft];
    if (t) poly(sector(sel.pos, f.bearing_from, f.bearing_to, t.search_radius_nm), acc, 0.05);
  }
  map.getSource("weather").setData({ type: "FeatureCollection", features: S.d.weather.map((w) => ({
    type: "Feature", properties: {}, geometry: { type: "Polygon", coordinates: [circle(w.centre, w.radius_nm)] } })) });
  Clouds.layer.draw(S.d.weather);
  map.getSource("areas").setData({ type: "FeatureCollection", features: areas });
  map.getSource("lines").setData({ type: "FeatureCollection", features: lines });

  for (const m of S.markers) m.remove();
  S.markers = [];
  const add = (el, p) => S.markers.push(Object.assign(new maplibregl.Marker({ element: el }).setLngLat(ll(p)).addTo(map), { at: p }));
  for (const t of S.d.targets) {
    const own = t.name === S.d.objective;
    add(h("div", { class: `mk target ${own ? "own" : ""}` }, h("div", { class: "sym aim" }), h("span", { class: "tag" }, `${own ? "Objective" : "Target"}: ${t.name}`)), t.pos);
  }
  for (const u of units()) {
    const sunk = isTf(u) && !u.ships.some((s) => !isSunk(s));
    const el = h("div", { class: `mk ${u.id === S.selected ? "sel" : ""} ${sunk ? "sunk" : ""}`, title: u.name },
      h("div", { class: `sym ${isTf(u) ? "tf" : "base"} ${u.side}` }),
      h("span", { class: "tag" }, isTf(u) ? u.name.replace(/\s*\(.*\)/, "") : u.name));
    el.addEventListener("click", (e) => { e.stopPropagation(); if (S.picking === "search" && u.id !== S.selected) aimSearch(u.pos); else select(u.id); });
    add(el, u.pos);
  }
  for (const c of S.d.contacts) {
    const color = sideColor(enemyOf(c.side ?? S.d.side));
    const label = `${c.id}${c.target_id ? " = " + c.target_id : ""}${c.age_minutes != null ? ` · ${c.age_minutes}m` : ""}`;
    const targeted = S.form.strike?.target === c.id && S.selected;
    const el = h("div", { class: `mk contact ${targeted ? "sel" : ""}`, style: `color:${color}`, title: `${c.description} (click to target)` },
      h("div", { class: "sym ring" }), h("span", { class: "tag" }, label));
    el.addEventListener("click", (e) => { e.stopPropagation(); if (S.picking === "search") aimSearch(c.estimated_pos); else targetContact(c.id); });
    add(el, c.estimated_pos);
  }
  for (const m of S.d.strikes) {
    const when = m.phase === "outbound" ? `over target ${fmtTime(m.arrive_at, false)}` : m.return_at ? `home ${fmtTime(m.return_at, false)}` : "returning";
    const pos = m.phase === "outbound" ? m.aim : (unit(m.source_id)?.pos ?? m.aim);
    add(h("div", { class: "mk", style: `color:${sideColor(m.side)}` }, h("div", { class: "sym plane" }, "✈"), h("span", { class: "tag" }, `${m.id} ${when}`)), pos);
  }
  declutter();
}

// Stack labels of markers that sit on top of each other (e.g. two task forces in company).
function declutter() {
  const pts = S.markers.map((m) => px(m.at));
  S.markers.forEach((m, i) => {
    const p = pts[i];
    const n = pts.slice(0, i).filter((q) => Math.abs(q.x - p.x) < 70 && Math.abs(q.y - p.y) < 14).length;
    // Start the label clear of any symbol sitting just to the right of this one.
    const push = Math.max(0, ...pts.filter((q) => Math.abs(q.y - p.y) < 16 && q.x > p.x && q.x - p.x < 24).map((q) => q.x - p.x));
    const tag = m.getElement().querySelector(".tag");
    if (!tag) return;
    Object.assign(tag.style, { top: `${-1 + n * 14}px`, left: `${18 + push}px` });
    m.tagBox = { x: 11 + push, y: -8 + n * 14, w: tag.offsetWidth, h: tag.offsetHeight }; // from the middle of the marker
  });
  Places.layer.draw();
}

function targetContact(id) {
  const c = S.d.contacts.find((c) => c.id === id);
  const u = S.selected && unit(S.selected);
  if (u && mine(u) && operational(u)) {
    S.form.strike = { ...(S.form.strike ?? newStrike()), target: id };
    render();
  } else if (c) {
    map.easeTo({ center: ll(c.estimated_pos) });
    if (S.d.side) toast("Select one of your carriers or airfields first, then click a contact to aim a strike at it.");
  }
}
function onMapClick(e) {
  if (!S.picking || !S.selected) return;
  const p = { lat: +e.lngLat.lat.toFixed(3), lon: +wrapLon(e.lngLat.lng).toFixed(3) };
  if (S.picking === "search") return aimSearch(p);
  if (S.picking === "aim") {
    S.form.strike.aim = p;
    stopPicking();
    return render();
  }
  const tf = unit(S.selected);
  const speed = +($("#speed")?.value || tf.speed_kn || 12);
  S.draft.moves = S.draft.moves.filter((o) => o.tf_id !== tf.id).concat({ tf_id: tf.id, waypoint: p, speed_kn: speed });
  stopPicking();
  render();
}
/** Turn the search toward a point. */
function aimSearch(p) {
  S.form.search.mid = Math.round(bearing(unit(S.selected).pos, p)) % 360;
  setArc(S.form.search);
  stopPicking();
  render();
}
function pickOnMap(what) {
  if (deckRoute()) location.hash = "map";
  S.picking = S.picking === what ? false : what;
  map.getCanvas().classList.toggle("picking", !!S.picking);
  render();
}
function stopPicking() {
  S.picking = false;
  map?.getCanvas().classList.remove("picking");
}

// --- panel -----------------------------------------------------------------------------------
function select(id) {
  S.selected = S.selected === id ? null : id;
  stopPicking();
  S.form = { search: null, strike: null };
  render();
}

function header() {
  const st = S.body.status;
  if (S.body.setup) {
    const { role, mode } = S.body.setup;
    $("#clock").textContent = fmtTime(S.d.time);
    $("#status").textContent = `${{ umpire: "Umpire", allied: "Allied", japan: "Japan" }[role]} · ${mode.replace("_", "-")} · setup`;
    return;
  }
  $("#clock").textContent = `${fmtTime(S.d.time)} ${S.d.isDay ? "☀ day" : "☾ night"}`;
  const role = st.role === "umpire" ? "Umpire" : st.role === "allied" ? "Allied" : "Japan";
  let msg = `${role} · ${st.mode.replace("_", "-")} · phase ${st.phase}`;
  if (st.finished) msg += " · scenario ended";
  else if (st.awaiting_umpire) msg += " · battle awaiting result";
  else {
    const waiting = st.must_submit.filter((r) => !st.submitted.includes(r));
    if (st.submitted.length) msg += ` · waiting for ${waiting.join(", ")}`;
  }
  $("#status").textContent = msg;
  $("#report-link").href = `forces.html?seat=${encodeURIComponent(seat)}#report`;
  $("#replay-link").href = `/replay.html?seat=${encodeURIComponent(seat)}`;
  $("#report-link").hidden = $("#replay-link").hidden = !st.finished || st.awaiting_umpire;
}

/** Draw the page again. The control in use keeps its focus, and a half-typed value stays. */
// A new drawing replaces every button. One that comes while the mouse is down on a button would lose the click, so
// it waits until the click is done.
const Press = { down: false, owed: false, timer: null };
function endPress() {
  Press.down = false;
  if (Press.owed) render();
}
addEventListener("pointerdown", (e) => { clearTimeout(Press.timer); Press.down = !!e.target.closest?.("button, a, .click"); }, true);
addEventListener("click", () => { Press.down = false; }, true); // before the button's own work, which can draw
for (const name of ["pointerup", "pointercancel", "blur"]) addEventListener(name, (e) => { if (name !== "blur" || e.target === window) { clearTimeout(Press.timer); Press.timer = setTimeout(endPress); } }, true); // a busy page can run this after the next press
function render() {
  Press.owed = Press.down;
  if (!Press.down) keepInputs(draw);
}

function draw() {
  S.d = norm(S.body);
  header();
  const p = $("#panel");
  p.replaceChildren();
  if (S.body.setup) {
    p.append(...Setup.page(S.body.setup));
    return drawMap();
  }
  const st = S.body.status, at = deckRoute();
  if (at) {
    if (S.selected !== at.tf.id) { S.selected = at.tf.id; S.form = { search: null, strike: null }; }
    S.deckShip = at.ship.name;
    stopPicking();
    Decks.request(S.draft);
    showDeckView(at);
    return drawMap();
  }
  showDeckView(null);
  if (st.can_resolve && st.awaiting_umpire) p.append(resolvePanel());
  if (st.role === "umpire") p.append(umpirePanel());
  else {
    const sel = S.selected && unit(S.selected);
    Decks.request(S.draft);
    p.append(ordersPanel());
    if (sel && mine(sel)) p.append(...[unitPanel(sel)].flat());
    p.append(forcesPanel());
  }
  if (S.d.targets.length) p.append(targetsPanel());
  p.append(missionsPanel(), contactsPanel(), weatherPanel(), logPanel());
  drawMap();
}

function forcesPanel() {
  const own = units().filter(mine);
  return h("section", {}, h("h2", {}, "Your forces"),
    h("ul", { class: "list" }, own.map((u) => h("li", { class: "click", onclick: () => { select(u.id); map.easeTo({ center: ll(u.pos) }); } },
      h("span", { class: u.side }, isTf(u) ? "◆" : "■"), h("span", {}, u.name), h("span", { class: "muted small" }, sum(aboard(u)) ? `${sum(aboard(u))} a/c` : "")))));
}

function targetsPanel() {
  return h("section", {}, h("h2", {}, "Possible targets"),
    h("div", { class: "small" }, S.d.objective ? `${S.d.side ? "Your objective" : "The objective"}: ${S.d.objective}` : `${S.d.attacker === "japan" ? "Japan" : "The Allies"} will land at one of these places.`),
    h("ul", { class: "list" }, S.d.targets.map((t) => h("li", { class: "click", onclick: () => map.easeTo({ center: ll(t.pos) }) }, h("span", { class: "target-dot" }, "◎"), h("span", {}, t.name), h("span", { class: "muted small" }, Setup.worth(t))))));
}

const LOADS = 8, LOAD_POINTS = 3; // as in flattop.landing and flattop.score. The points are for a scenario; in open play the target sets it
/** What the transports of a force have put ashore, and when they will finish. */
function landingInfo(u) {
  const boats = u.ships.filter((s) => s.type === "AP"), left = Math.max(0, ...boats.filter((s) => !isSunk(s)).map((s) => LOADS - s.loads));
  if (!boats.length) return "";
  const minutes = u.landing && Math.round((new Date(u.landing.next_load_at) - new Date(S.d.time)) / 60000) + 60 * (left - 1);
  const state = !left ? (boats.every(isSunk) ? "No transports left." : "All ashore.")
    : !u.landing ? `Stop within 5 nm of ${fmtPos(u.objective)} to unload.`
      : new Date(S.d.time) - new Date(u.landing.anchored_at) < 3600e3 ? `At anchor. All ashore about ${fmtTime(minutesAfter(S.d.time, minutes))} if nothing stops the work.`
        : `Unloading. All ashore about ${fmtTime(minutesAfter(S.d.time, minutes))} if nothing stops the work.`;
  return h("div", { class: "small landing" }, h("h2", {}, "Landing"), h("div", {}, state),
    boats.map((s) => h("div", { class: "boat" }, h("span", {}, s.name), h("span", { class: "loads", "aria-hidden": "true" }, Array.from({ length: LOADS }, (_, i) => h("i", { class: i < s.loads ? "on" : "" }))),
      h("span", { class: isSunk(s) ? "hit" : "muted" }, `${s.loads} of ${LOADS} ashore${isSunk(s) ? ", sunk" : ""}`))),
    S.d.keepScore && h("div", {}, `Landing points: ${(S.d.targets.find((t) => t.name === S.d.objective)?.load_points ?? LOAD_POINTS) * units().filter((t) => isTf(t) && t.side === u.side).flatMap((t) => t.ships).reduce((n, s) => n + s.loads, 0)}`));
}

/** The way by sea for a move that is not sent yet: length, time and arrival. */
function routeText(move) {
  const r = Decks.routeOf(move), line = (text, cls = "") => h("div", { class: `small ${cls}` }, text);
  const short = (n) => (n < 10 ? +n.toFixed(1) : Math.round(n));
  if (!r) {
    if (Decks.error) return []; // the list of orders says why
    return [line(Decks.failed ? "The route is not available now. You can still send the order." : "Finding the route…", "muted")];
  }
  const time = r.hours == null ? "" : `, ${short(r.hours)} h at ${move.speed_kn} kn. Arrives ${fmtTime(r.arrives).replace(/ \d{4} /, " ")}`;
  return [line(`By sea: ${Math.round(r.distance_nm)} nm${time}.`),
    ...(r.moved_nm ? [line(`That point is on land. The force will stop ${Math.max(1, Math.round(r.moved_nm))} nm from it.`)] : [])];
}
function unitPanel(u) {
  const sec = h("section", {}, h("h3", { class: u.side }, u.name), h("div", { class: "muted small" }, fmtPos(u.pos)));
  if (isTf(u)) {
    sec.append(h("div", { class: "small ships" }, u.ships.map((s, i) => [i ? ", " : "",
      h("span", { class: s.damage ? "hit" : "", title: s.damage ? (isSunk(s) ? "sunk" : `damage ${s.damage}`) : "" },
        `${s.name} ${s.type}${s.damage ? (isSunk(s) ? " (sunk)" : ` (dmg ${s.damage})`) : ""}`)])));
    const draftMove = S.draft.moves.find((o) => o.tf_id === u.id);
    sec.append(h("div", { class: "row" }, "Speed", h("input", { id: "speed", type: "number", min: 0, max: 32, value: S.form.speed ?? draftMove?.speed_kn ?? u.speed_kn,
      oninput: (e) => { S.form.speed = e.target.value; }, // the panel is drawn again before the click on the map
      onchange: (e) => { if (draftMove?.waypoint && e.target.value !== "" && e.target.checkValidity()) { draftMove.speed_kn = +e.target.value; render(); } } }), "kn",
      h("button", { class: S.picking === "move" ? "active" : "", onclick: () => pickOnMap("move") },
        S.picking === "move" ? "Click the map…" : "Set waypoint"),
      h("button", { onclick: () => { S.draft.moves = S.draft.moves.filter((o) => o.tf_id !== u.id).concat({ tf_id: u.id, waypoint: null, speed_kn: 0 }); S.form.speed = null; render(); } }, "Stop")));
    sec.append(h("div", { class: "muted small" }, u.waypoint ? `Heading for ${fmtPos(u.waypoint)} at ${u.speed_kn} kn` : "Stopped"));
    if (draftMove?.waypoint) sec.append(...routeText(draftMove));
    if (draftMove?.waypoint && !inArea(draftMove.waypoint)) sec.append(h("div", { class: "small hit" }, "This waypoint is outside the game area."));
  }
  if (isTf(u) && u.objective) sec.append(landingInfo(u));
  const wx = weatherOver(u.pos);
  if (wx.length) sec.append(h("div", { class: "small cloud" }, `☁ Under cloud: ${wx.map((w) => w.name).join(", ")}`));
  sec.append(h("div", { class: "small" }, `Aircraft${isTf(u) ? " aboard" : ""}: ${airText(aboard(u))}`));
  if (isTf(u)) {
    const carriers = u.ships.filter((s) => isCarrier(s) && s.deck && !isSunk(s));
    return [sec, ...carriers.map((s) => deckPanel(u, s)), airOrders(u, carriers.filter(deckOpen))];
  }
  sec.append(h("div", { class: "small" }, `On CAP: ${u.cap}`));
  if (u.hangar != null) sec.append(h("div", { class: `small ${sum(u.air) >= u.hangar ? "hit" : "muted"}` }, `Room: ${sum(u.air)} of ${u.hangar} aircraft`));
  if (!operational(u)) return sec.append(h("div", { class: "hit small" }, "Cannot launch or recover aircraft")), sec;
  if (Object.keys(u.air).some((k) => S.d.types[k]?.role === "fighter")) {
    const inp = h("input", { type: "number", min: 0, "aria-label": "CAP fighters", value: S.draft.cap.find((o) => o.unit_id === u.id)?.fighters ?? u.cap });
    sec.append(h("div", { class: "row" }, "CAP fighters", inp, h("button", { onclick: () => {
      S.draft.cap = S.draft.cap.filter((o) => o.unit_id !== u.id).concat({ unit_id: u.id, fighters: +inp.value }); render(); } }, "Set")));
  }
  return [sec, airOrders(u, [])];
}

// --- searches and strikes ----------------------------------------------------------------------
const newStrike = () => ({ target: S.d.contacts[0]?.id ?? "none", aim: null, when: S.d.contacts.length ? "launch" : "below", parts: {} });
const strikeAir = (o) => (Object.keys(o.parts ?? {}).length ? addAir(...Object.values(o.parts)) : o.aircraft ?? {});

/** Search and strike forms for a base, or for a task force with these open carriers. */
function airOrders(u, carriers) {
  const sec = h("section", {}), base = !isTf(u);
  if (S.d.isDay) sec.append(...searchForm(u, carriers));
  else sec.append(h("div", { class: "muted small" }, base ? "Searches and strikes launch in daylight only." : "Searches launch in daylight only. You can arm a strike now."));
  if (S.d.isDay || carriers.length) sec.append(...strikeForm(u, base ? [{ name: u.name, air: u.air, limit: Infinity }]
    : carriers.map((s) => ({ name: s.name, air: Decks.of(s.name).deck.below, limit: DECK_LIMIT[s.type], busy: !!Decks.of(s.name).deck.strike }))));
  return sec.childElementCount ? sec : "";
}

const DEG_PER_PLANE = 10; // as in flattop.engine
const turn = (deg) => ((deg % 360) + 360) % 360;
const arcWidth = (f) => turn(f.bearing_to - f.bearing_from) || 360;
/** Lay the arc around `mid`: what the planes can cover, and `extra` degrees more. Typed bearings have no `mid`. */
function setArc(f) {
  if (f.mid == null) return;
  const w = Math.min(360, Math.max(1, f.count) * DEG_PER_PLANE + f.extra);
  Object.assign(f, { bearing_from: turn(f.mid - w / 2), bearing_to: turn(f.mid + w / 2) });
}
function widen(f, by) {
  const w = arcWidth(f);
  if (f.mid == null) f.mid = turn(f.bearing_from + w / 2);
  f.extra = Math.max(0, w + by - f.count * DEG_PER_PLANE);
  setArc(f);
  render();
}
const coverText = (f) => {
  const w = arcWidth(f), part = (f.count * DEG_PER_PLANE) / w;
  return `${w}° wide, ${part >= 1 ? "full" : `${Math.round(100 * part)}%`} coverage`;
};

function searchForm(u, carriers) {
  const from = [...Object.keys(u.air).map((k) => ({ aircraft: k, ship: null, n: u.air[k] })),
    ...carriers.flatMap((s) => Object.entries(s.deck.below).map(([k, n]) => ({ aircraft: k, ship: s.name, n })))]
    .filter((x) => x.n > 0 && S.d.types[x.aircraft]?.search_radius_nm > 0);
  if (!from.length) return [];
  const f = (S.form.search ??= { aircraft: from[0].aircraft, ship: from[0].ship, count: Math.min(4, from[0].n), mid: Math.min(4, from[0].n) * DEG_PER_PLANE / 2, extra: 0 });
  if (f.bearing_from == null) setArc(f);
  const box = (k, label) => h("input", { type: "number", "aria-label": label, value: f[k], oninput: (e) => { f[k] = +e.target.value; f.mid = null; show(); } });
  const ends = { bearing_from: box("bearing_from", "Bearing from"), bearing_to: box("bearing_to", "Bearing to") };
  const cover = h("div", { class: "small coverage", role: "status" });
  const narrower = h("button", { onclick: () => widen(f, -DEG_PER_PLANE) }, "Narrower"), wider = h("button", { onclick: () => widen(f, DEG_PER_PLANE) }, "Wider");
  const send = h("button", { onclick: () => {
    const { mid, extra, ...order } = f;
    S.draft.searches.push({ source_id: u.id, ...order, bearing_from: turn(f.bearing_from), bearing_to: turn(f.bearing_to) });
    S.form.search = null; stopPicking(); render();
  } }, "Add search");
  const fill = () => {
    cover.textContent = coverText(f);
    narrower.disabled = arcWidth(f) <= f.count * DEG_PER_PLANE;
    wider.disabled = arcWidth(f) >= 360;
    send.disabled = !(f.count >= 1);
  };
  const show = () => { fill(); drawMap(); }; // the box that the player types in stays as it is
  fill();
  return [h("h2", {}, "Search"),
    h("div", { class: "row" },
      h("select", { "aria-label": "Search aircraft", onchange: (e) => { const x = from[+e.target.value]; f.aircraft = x.aircraft; f.ship = x.ship; drawMap(); } },
        from.map((x, i) => h("option", { value: i, selected: x.aircraft === f.aircraft && x.ship === f.ship }, `${x.n} ${x.aircraft}${x.ship ? `, ${x.ship}` : ""} (${S.d.types[x.aircraft].search_radius_nm} nm)`))),
      "×", h("input", { type: "number", min: 1, "aria-label": "Search planes", value: f.count, oninput: (e) => { f.count = +e.target.value; setArc(f); for (const k in ends) ends[k].value = f[k]; show(); } })),
    h("div", { class: "row" }, h("button", { class: S.picking === "search" ? "active" : "", onclick: () => pickOnMap("search") }, S.picking === "search" ? "Click the map…" : "Aim on map"), narrower, wider),
    cover,
    h("div", { class: "row" }, "Bearing", ends.bearing_from, "° to", ends.bearing_to, "°", send),
    h("div", { class: "muted small" }, `Each plane covers ${DEG_PER_PLANE}°. A wider arc makes each ship harder to find.${f.ship ? " Scouts from a carrier need the deck." : ""}`)];
}

/** `decks` are the places planes leave from: each open carrier, or the base itself. */
function strikeForm(u, decks) {
  const base = !isTf(u), can = (air) => Object.keys(air).filter((k) => air[k] > 0 && S.d.types[k]?.strike_radius_nm > 0);
  const free = decks.filter((d) => !d.busy), types = [...new Set(free.flatMap((d) => can(d.air)))].sort();
  if (!types.length || (base && !S.d.contacts.length)) return [];
  const f = (S.form.strike ??= newStrike());
  const c = S.d.contacts.find((c) => c.id === f.target);
  const targets = [...S.d.contacts.map((c) => [c.id, `${c.id}: ${c.description}`]), !base && ["point", "Point on the map"], !base && ["none", "No target yet"]].filter(Boolean);
  const add = (parts, air) => {
    const target = { contact_id: c?.id ?? null, aim: f.target === "point" ? f.aim : null };
    S.draft.strikes.push(base ? { source_id: u.id, contact_id: c.id, aircraft: air } : { source_id: u.id, ...target, parts, when: f.when });
    const rest = Object.entries(f.parts).filter(([name, p]) => sum(p) && !decks.some((d) => d.name === name)); // typed for a sister on the map
    S.form.strike = rest.length ? { ...f, parts: Object.fromEntries(rest) } : null;
    render();
  };
  // The part that depends on the numbers. Typing redraws only this, so that the next click or Tab is not lost.
  const verdict = () => {
    const parts = Object.fromEntries(free.map((d) => [d.name, Object.fromEntries(Object.entries(f.parts[d.name] ?? {}).filter(([k, n]) => n > 0 && d.air[k] > 0))]).filter(([, p]) => sum(p)));
    const air = addAir(...Object.values(parts)), chosen = Object.keys(air);
    const aim = f.target === "point" ? f.aim : c && intercept(u.pos, c, air, S.d.types);
    const reach = chosen.length ? Math.min(...chosen.map((k) => S.d.types[k].strike_radius_nm)) : null, range = aim && dist(u.pos, aim);
    const crowded = free.filter((d) => sum(parts[d.name]) > d.limit);
    return [...crowded.map((d) => h("div", { class: "hit small" }, `${d.name}: ${sum(parts[d.name])} planes. Only ${d.limit} fit on deck.`)),
      range != null && h("div", { class: `small ${reach != null && range > reach ? "hit" : "muted"}` },
        `${reach != null ? "Intercept" : "Target"} ${range.toFixed(0)} nm, bearing ${bearing(u.pos, aim).toFixed(0)}°` + (reach != null ? `; strike radius ${reach} nm` : "")),
      h("button", { disabled: !chosen.length || crowded.length > 0 || (f.target === "point" && !f.aim), onclick: () => add(parts, air) }, "Add strike")].filter(Boolean);
  };
  const result = h("div", {}, verdict());
  return [h("h2", {}, "Strike"),
    h("div", { class: "row" }, h("label", {}, "Target ", h("select", { "aria-label": "Target", onchange: (e) => { f.target = e.target.value; if (f.target === "none") f.when = "below"; render(); } },
      targets.map(([v, t]) => h("option", { value: v, selected: v === f.target }, t))))),
    f.target === "point" && h("div", { class: "row" }, h("button", { class: S.picking === "aim" ? "active" : "", onclick: () => pickOnMap("aim") }, S.picking === "aim" ? "Click the map…" : "Pick the point"), h("span", { class: "small" }, f.aim ? fmtPos(f.aim) : "")),
    h("table", { class: "strike-grid small" }, h("tr", {}, h("th", {}, ""), types.map((k) => h("th", {}, k))),
      free.map((d) => h("tr", {}, h("th", {}, d.name), types.map((k) => h("td", {}, can(d.air).includes(k) && h("input", { type: "number", min: 0, max: d.air[k], "aria-label": `${d.name}, ${k}`, title: `${d.air[k]} ready`,
        value: f.parts[d.name]?.[k] ?? 0, oninput: (e) => { (f.parts[d.name] ??= {})[k] = +e.target.value; result.replaceChildren(...verdict()); } })))))),
    decks.filter((d) => d.busy).map((d) => h("div", { class: "muted small" }, `${d.name} has a strike in preparation.`)),
    !base && h("div", { class: "row" }, h("label", {}, "When armed ", h("select", { "aria-label": "When armed", onchange: (e) => { f.when = e.target.value; render(); } },
      [["launch", "Bring up and launch"], ["deck", "Bring up and wait on deck"], ["below", "Wait below"]].map(([v, t]) => h("option", { value: v, selected: v === f.when, disabled: v === "launch" && f.target === "none" }, t))))),
    result].filter(Boolean).flat();
}

const headStarts = () => {
  const some = Object.entries(S.d.headStart ?? {}).filter(([, n]) => n).map(([side, n]) => `${side === "japan" ? "Japan" : "Allies"} ${n}`);
  return some.length ? ` Head start: ${some.join(", ")}.` : "";
};
/** The last searches of each force in this game, kept in the browser. */
const Repeat = {
  HOURS: 24, // of game time; older searches are forgotten
  get key() { return `flattop-searches-${S.body.status.game_id}-${S.d.side}`; },
  read() { try { return JSON.parse(localStorage.getItem(this.key)) ?? {}; } catch { return {}; } },
  /** `time` is the game time of the orders. Orders that are sent again for the same time replace the first ones. */
  keep(searches, time) {
    const last = Object.fromEntries(Object.entries(this.read()).filter(([, x]) => x.time !== time));
    for (const o of searches) {
      const from = o.ship ?? o.source_id;
      if (last[from]?.time !== time) last[from] = { time, searches: [] };
      last[from].searches.push(o);
    }
    try { localStorage.setItem(this.key, JSON.stringify(last)); } catch { /* private window: just don't remember */ }
  },
  /** What can be sent again now, with the planes that are there. `short`: some searches have fewer planes, or none. */
  now() {
    const out = { searches: [], short: false };
    if (!S.d.isDay || !S.d.side) return out;
    for (const [from, x] of Object.entries(this.read())) {
      const hours = (new Date(S.d.time) - new Date(x.time)) / 3600e3;
      if (hours < 0 || hours > this.HOURS || S.draft.searches.some((o) => (o.ship ?? o.source_id) === from)) continue;
      const left = {};
      for (const o of x.searches) {
        const u = unit(o.source_id), ship = o.ship && u?.ships.find((s) => s.name === o.ship);
        const planes = !u || (o.ship ? !ship || !deckOpen(ship) : !isTf(u) && !u.operational) ? {} : ship ? ship.deck.below : u.air;
        left[o.aircraft] ??= planes[o.aircraft] ?? 0;
        const count = Math.min(o.count, left[o.aircraft]);
        left[o.aircraft] -= count;
        if (count < o.count) out.short = true;
        if (count) out.searches.push({ ...o, count });
      }
    }
    return out;
  },
  add() {
    const { searches, short } = this.now();
    S.draft.searches.push(...searches);
    if (short) toast("Some searches have fewer planes, or none, because the others are not there.");
    render();
  },
};

/** Each order that is not sent yet: the order, its text, and how to remove it. */
function orderItems() {
  const d = S.draft;
  const when = { launch: "", deck: ", wait on deck", below: ", wait below" };
  const target = (o) => o.contact_id ?? (o.aim ? `a map point, ${fmtPos(o.aim)},` : "no target yet,");
  return [
    ...d.moves.map((o, i) => [o, `${unit(o.tf_id).name}: ${o.waypoint ? `to ${fmtPos(o.waypoint)} at ${o.speed_kn} kn` : "stop"}`, () => d.moves.splice(i, 1)]),
    ...d.cap.map((o, i) => [o, `${o.ship ?? unit(o.unit_id).name}: ${o.fighters} on CAP`, () => d.cap.splice(i, 1)]),
    ...d.decks.map((o, i) => [o, deckOrderText(o), () => d.decks.splice(i, 1)]),
    ...d.searches.map((o, i) => [o, `${o.ship ?? unit(o.source_id).name}: search ${o.count} ${o.aircraft}, ${o.bearing_from}°–${o.bearing_to}°`, () => d.searches.splice(i, 1)]),
    ...d.strikes.map((o, i) => [o, o.parts ? `${unit(o.source_id).name}: strike ${target(o)} with ${Object.entries(o.parts).map(([s, a]) => `${airText(a)} from ${s}`).join("; ")}${when[o.when]}`
      : `${unit(o.source_id).name}: strike ${o.contact_id} with ${airText(o.aircraft)}`, () => d.strikes.splice(i, 1)]),
  ];
}
const orderText = (order) => orderItems().find(([o]) => o === order)[1];

function ordersPanel() {
  const st = S.body.status, items = orderItems(), again = Repeat.now().searches.length;
  const place = (o) => [o.ship, ...Object.keys(o.parts ?? {}), unit(o.tf_id ?? o.unit_id ?? o.source_id).name].filter(Boolean);
  // The server names the ship or force in its reason: show it with the last order for that name.
  const refused = Decks.error && (items.find(([o]) => o === Decks.wrong) ?? items.findLast(([o]) => place(o).some((n) => Decks.error.startsWith(n))) ?? items.at(-1));
  const blocked = st.awaiting_umpire || st.finished;
  const mineIn = st.submitted.includes(st.role);
  return h("section", {}, h("h2", {}, "Orders this phase"),
    items.length ? h("ul", { class: "list small" }, items.map((it) => { const [, t, del] = it; return h("li", {}, h("span", {}, t, it === refused && h("span", { class: "refused" }, Decks.error)), h("button", { class: "x", title: "Remove", onclick: () => { del(); render(); } }, "✕")); }))
      : h("div", { class: "muted small" }, `No new orders.${deckRoute() ? "" : " Select a force on the map or in the list."}`),
    again > 0 && !st.finished && h("div", { class: "row" }, h("button", { onclick: () => Repeat.add(), title: "The same bearings and planes as each force's last searches" }, `Repeat last searches (${again})`)),
    mineIn ? h("div", { class: "small", style: "color:var(--accent)" }, "Orders sent. Waiting for the other side; you can still revise them.") : "",
    h("div", { class: "row", style: "margin-top:8px" },
      h("button", { class: "primary", disabled: blocked, onclick: () => submit("phase") }, `Next phase (${phaseMinutes()} min)`),
      h("button", { disabled: blocked, onclick: () => submit("run"), title: "Run until a sighting, attack, dawn or dusk" }, "Run until something happens")),
    S.d.keepScore && h("div", { class: "muted small", style: "margin-top:8px" }, `This game keeps score.${headStarts()}`));
}
const phaseMinutes = () => S.body.status.phase_minutes ?? 60;

function contactsPanel() {
  const cs = S.d.contacts;
  return h("section", {}, h("h2", {}, S.d.side ? "Contacts" : "All contacts"),
    cs.length ? h("ul", { class: "list small" }, cs.map((c) => h("li", { class: "click", onclick: () => targetContact(c.id) },
      h("b", { class: enemyOf(c.side ?? S.d.side) }, c.id),
      h("span", {}, `${c.description}${c.target_id ? ` (${c.target_id})` : ""} · course ${Math.round(c.reported_course)}°, ${Math.round(c.reported_speed_kn)} kn`
        + (c.age_minutes != null ? ` · ${c.age_minutes} min old, ±${Math.round(c.uncertainty_nm)} nm` : "")
        + (c.near ? ` · ${c.near}` : "")))))
      : h("div", { class: "muted small" }, "None. Send searches out at dawn."));
}

function missionsPanel() {
  const rows = [];
  for (const m of S.d.searches) {
    const t = S.d.types[m.aircraft];
    const back = new Date(Date.parse(m.launched_at + "Z") + (2 * m.radius_nm / t.speed_kn) * 3600e3).toISOString();
    rows.push([m.side, `${m.id} search`, `${m.count} ${m.aircraft} from ${unit(m.source_id)?.name ?? m.source_id}, ${m.bearing_from}°–${m.bearing_to}°`, `back ~${fmtTime(back, false)}`]);
  }
  for (const m of S.d.strikes) {
    const when = m.phase === "outbound" ? `over target ${fmtTime(m.arrive_at, false)}` : m.return_at ? `lands ${fmtTime(m.return_at, false)}` : "returning";
    rows.push([m.side, `${m.id} strike`, `${airText(m.aircraft)} from ${unit(m.source_id)?.name ?? m.source_id} at ${m.contact_id ?? "a map point"}`, when]);
  }
  if (!rows.length) return "";
  return h("section", {}, h("h2", {}, "Aircraft aloft"),
    h("ul", { class: "list small" }, rows.map(([side, id, what, when]) => h("li", {}, h("b", { class: side }, id), h("span", {}, what), h("span", { class: "eta" }, when)))));
}

const weatherOver = (p) => S.d.weather.filter((w) => dist(w.centre, p) <= w.radius_nm);
const COMPASS = ["north", "north-east", "east", "south-east", "south", "south-west", "west", "north-west"];

function weatherPanel() {
  if (!S.d.weather.length) return h("section", {}, h("h2", {}, "Weather"), h("div", { class: "muted small" }, "Clear skies."));
  return h("section", {}, h("h2", {}, "Weather"),
    h("div", { class: "muted small" }, "Groups under cloud are hard to find from the air, and strikes must come close to find them."),
    h("ul", { class: "list small" }, S.d.weather.map((w) => h("li", { class: "click", onclick: () => map.easeTo({ center: ll(w.centre) }) },
      h("span", { class: "cloud" }, "☁"), h("span", {}, w.name),
      h("span", { class: "eta" }, [w.drift_kn ? `moving ${COMPASS[Math.round(w.drift_deg / 45) % 8]} ${w.drift_kn} kn` : "", w.drift_kn && w.end ? ", " : "", w.end ? `clears ${fmtTime(w.end)}` : ""])))));
}

function logPanel() {
  const log = S.d.log.slice(-40).reverse();
  return h("section", {}, h("h2", {}, "Log"),
    h("ul", { class: "list log" }, log.map((e) => h("li", {}, h("time", {}, fmtTime(e.time, false)), e.text))));
}

function umpirePanel() {
  const st = S.body.status;
  const blocked = st.awaiting_umpire || st.finished;
  const points = S.body.score && Object.entries(S.body.score.sides).map(([side, p]) => `${side === "japan" ? "Japan" : "Allies"} ${p.total}`).join(", ");
  return h("section", {}, h("h2", {}, "Umpire"), points && h("div", { class: "small" }, `Points now: ${points}`),
    h("div", { class: "small" }, `Submitted: ${st.submitted.join(", ") || "nobody yet"}`),
    h("div", { class: "row" },
      h("button", { class: "primary", disabled: blocked, onclick: () => force("phase") }, "Advance one phase now"),
      h("button", { disabled: blocked, onclick: () => force("run") }, "Run")),
    h("ul", { class: "list small" }, units().map((u) => h("li", { class: "click", onclick: () => map.easeTo({ center: ll(u.pos) }) },
      h("span", { class: u.side }, isTf(u) ? "◆" : "■"), u.name, h("span", { class: "muted" }, airText(aboard(u)))))));
}

function resolvePanel() {
  const sec = h("section", {}, h("h2", {}, "Battle awaiting result"));
  for (const { engagement: e, sheet_md, points_per_hit: points, caught } of S.sheets) {
    if (e.kind === "surface") { sec.append(...surfaceForm(e, sheet_md, points)); continue; }
    const num = (max) => h("input", { type: "number", min: 0, max, value: 0 });
    const att = Object.fromEntries(Object.entries(e.attackers).map(([k, n]) => [k, num(n)]));
    const cap = Object.fromEntries(Object.entries(e.defender_cap).map(([k, n]) => [k, num(n)]));
    const ships = hitInputs(e.ships, points, caught);
    const group = (title, inputs) => h("div", {}, h("div", { class: "muted small" }, title),
      h("div", { class: "row" }, Object.entries(inputs).map(([k, el]) => h("label", { class: "small" }, `${k} `, el))));
    const vals = (o) => Object.fromEntries(Object.entries(o).map(([k, el]) => [k, +el.value]).filter(([, n]) => n > 0));
    sec.append(h("pre", {}, sheet_md), printLink(e), group("Attackers lost", att), group("CAP lost", cap), h("div", {}, h("div", { class: "muted small" }, "Damage points to ships, by cause. Enter the hits as you rolled them: the game adds the fire damage."), ships.el),
      h("button", { class: "primary", onclick: async () => {
        try {
          S.body = await post(`/api/seats/${seat}/engagements/${e.id}`, { attacker_losses: vals(att), cap_losses: vals(cap), hits: ships.read() });
          await loadSheets(); render();
        } catch (err) { toast(err.message); }
      } }, "Enter result"));
  }
  return sec;
}

const printLink = (e) => h("a", { class: "print-link", target: "_blank", href: `forces.html?seat=${encodeURIComponent(seat)}#print/battle/${encodeURIComponent(e.id)}` }, "Print cards");

/** A table of damage inputs, one row per ship afloat and one column per cause. `points` is what one hit is worth. */
function hitInputs(ships, points, caught = []) {
  const causes = Object.keys(points);
  const rows = ships.filter((s) => !isSunk(s)).map((s) => ({ s, inputs: causes.map((cause) =>
    [cause, h("input", { type: "number", min: 0, max: s.ratings.capacity - s.damage, value: 0, "aria-label": `${s.name}, ${cause}` })]) }));
  const el = h("table", { class: "hits small" },
    h("tr", {}, h("th", {}, "Ship"), causes.map((c) => h("th", {}, `${c[0].toUpperCase() + c.slice(1)} (${points[c]} a hit)`))),
    rows.map(({ s, inputs }) => h("tr", {}, h("td", {}, s.name, caught.filter((c) => c.ship === s.name).map((c) => h("div", { class: "deck-warn" }, caughtText(c)))), inputs.map(([, i]) => h("td", {}, i)))));
  const read = () => rows.flatMap(({ s, inputs }) => inputs.filter(([, i]) => +i.value > 0).map(([cause, i]) => ({ ship: s.name, cause, points: +i.value })));
  return { el, read };
}

function surfaceForm(e, sheet_md, points) {
  const sides = Object.keys(e.ships).sort();
  const inputs = Object.fromEntries(sides.map((side) => [side, hitInputs(e.ships[side], points)]));
  return [h("pre", {}, sheet_md), printLink(e),
    ...sides.map((side) => h("div", {}, h("div", { class: "muted small" }, `Damage points to ${side} ships, by cause`), inputs[side].el)),
    h("button", { class: "primary", onclick: async () => {
      try {
        const hits = Object.fromEntries(sides.map((side) => [side, inputs[side].read()]));
        S.body = await post(`/api/seats/${seat}/surface-actions/${e.id}`, { hits });
        await loadSheets(); render();
      } catch (err) { toast(err.message); }
    } }, "Enter result")];
}

// --- actions ---------------------------------------------------------------------------------
async function submit(advance) {
  try {
    const before = S.body.status.phase, time = S.d.time, sent = S.draft;
    S.body = await post(`/api/seats/${seat}/orders`, { orders: sent, advance });
    Repeat.keep(sent.searches, time);
    if (S.body.status.phase !== before) S.draft = emptyDraft();
    S.form = { search: null, strike: null };
    await afterUpdate();
  } catch (err) {
    const at = wrongOrder(err, S.draft);
    toast(at ? `${orderText(at.order)}. ${at.text}` : err.message);
  }
}
async function force(advance) {
  try { S.body = await post(`/api/seats/${seat}/advance`, { advance }); await afterUpdate(); }
  catch (err) { toast(err.message); }
}
async function loadSheets() {
  S.sheets = S.body.status?.can_resolve && S.body.status.awaiting_umpire ? await api(`/api/seats/${seat}/engagements`) : [];
}
async function afterUpdate() {
  await loadSheets();
  render();
  schedulePoll();
}
function schedulePoll() {
  clearTimeout(S.pollTimer);
  if (S.body.setup) return pollSetup();
  const st = S.body.status;
  const waiting = st.awaiting_umpire || (st.role !== "umpire" && st.submitted.includes(st.role)) || st.role === "umpire";
  if (!waiting || st.mode === "solo" && !st.awaiting_umpire) return;
  S.pollTimer = setTimeout(async () => {
    try {
      const prev = JSON.stringify(S.body.status);
      const body = await api(`/api/seats/${seat}`);
      const moved = body.status.phase !== S.body.status.phase;
      S.body = body;
      if (moved) S.draft = emptyDraft();
      if (JSON.stringify(body.status) !== prev) { await loadSheets(); render(); }
    } catch { /* keep polling */ }
    schedulePoll();
  }, 3000);
}

/** Wait for the players. The page becomes the game when the last one is ready. */
function pollSetup() {
  S.pollTimer = setTimeout(async () => {
    try {
      const body = await api(`/api/seats/${seat}`);
      const news = JSON.stringify(body.setup) !== JSON.stringify(S.body.setup);
      if (news && S.body.setup) { S.body = body; await loadSheets(); render(); }
    } catch { /* keep polling */ }
    schedulePoll();
  }, 3000);
}

// --- setup -----------------------------------------------------------------------------------
async function setup() {
  $("#setup").hidden = false;
  const form = $("#new-game");
  const sel = form.scenario;
  for (const s of await api("/api/scenarios")) sel.append(h("option", { value: s }, s.replace(/_/g, " ").replace(/\b\w/g, (c) => c.toUpperCase())));
  const sync = () => { form.querySelector('[data-for="solo"]').hidden = form.mode.value !== "solo"; };
  form.mode.addEventListener("change", sync); sync();
  const heads = { allied: form.head_allied, japan: form.head_japan };
  const syncScore = () => { $("#head-starts").hidden = !form.keep_score.checked || form.scenario.value.startsWith("open:"); for (const i of Object.values(heads)) i.disabled = !form.keep_score.checked; };
  form.keep_score.addEventListener("change", syncScore); form.addEventListener("scenario", syncScore); syncScore();
  const loadHeads = async () => { if (sel.value.startsWith("open:")) return; const { head_start } = await api(`/api/scenarios/${sel.value}`); for (const [side, i] of Object.entries(heads)) i.value = head_start[side] ?? 0; };
  sel.addEventListener("change", () => loadHeads().catch((err) => toast(err.message)));
  await loadHeads();
  const readOpen = await Setup.form(form);
  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    const cfg = Object.fromEntries(new FormData(form));
    cfg.phase_minutes = +cfg.phase_minutes;
    cfg.keep_score = form.keep_score.checked;
    delete cfg.head_allied; delete cfg.head_japan;
    if (cfg.keep_score) cfg.head_start = { allied: +heads.allied.value, japan: +heads.japan.value };
    if (!cfg.surface_resolver) delete cfg.surface_resolver;
    delete cfg.attacker; delete cfg.objective;
    const open = readOpen();
    if (open) {
      if (open.choice && open.attacker === cfg.solo_side && !open.choice.objective) return toast("Choose your objective first.");
      for (const k of ["scenario", "weather", "keep_score", "head_start"]) delete cfg[k];
      cfg.open = open;
    }
    try {
      const { seats } = await post("/api/games", cfg);
      const out = $("#seat-links");
      out.replaceChildren(h("p", { class: "small" }, "Each link is that seat's only key. Send each player their own link; keep the umpire link private."));
      for (const [role, tok] of Object.entries(seats)) {
        const url = `${location.origin}/?seat=${tok}`;
        out.append(h("p", {}, h("b", { class: role }, role), " ", h("a", { href: url }, url)));
      }
    } catch (err) { toast(err.message); }
  });
  form.querySelector("button:not([type])").disabled = false; // a press before this would load the page again
}

async function start() {
  if (!seat) return setup();
  $("#game").hidden = false;
  $("#forces-link").href = `forces.html?seat=${encodeURIComponent(seat)}`;
  $("#forces-link").hidden = false;
  try { S.body = await api(`/api/seats/${seat}`); }
  catch (err) { toast(err.message); return; }
  if (S.body.setup) {
    try { await Setup.prepare(S.body.setup); }
    catch (err) { toast(err.message); return; }
  }
  initMap();
  await afterUpdate();
  Ships.load().then(render, () => {}); // until the outlines come, a deck has a plain shape
}
start();
