"use strict";
// One map of the replay: what one side believed ("allied", "japan"), or where everybody was ("true").

const SIDE_COLOR = { allied: "#5aa9e6", japan: "#e0645c" };
const otherSide = (side) => (side === "japan" ? "allied" : "japan");
const PANE_NAMES = { allied: "Allied view", japan: "Japanese view", true: "True positions" };
const OLD_MINUTES = 6 * 60; // an older report is drawn fainter
const RANKS = ["carriers", "group", "contact", "flight", "wreck", "base"]; // whose label gets its room first

/** "TF 11 (Saratoga)" is "Saratoga"; "Kido Butai (Shokaku, Zuikaku)" is "Kido Butai". */
function shortName(name) {
  const [, head, inside] = name.match(/^(.*?)(?: \((.*)\))?$/);
  return inside && !inside.includes(",") ? inside : head;
}
const ageText = (min) => (min < 10 ? "just seen" : min < 120 ? `${Math.round(min / 10) * 10} min old` : `${Math.round(min / 60)} h old`);
/** The place between two positions, the short way round. */
const between = (a, b, share) => ({ lon: wrapLon(a.lon + wrapLon(b.lon - a.lon) * share), lat: a.lat + (b.lat - a.lat) * share });

class ReplayMap {
  /** `moved` is called when the user moves this map. */
  constructor(kind, bases, area, moved) {
    this.kind = kind;
    this.side = kind === "true" ? null : kind;
    this.bases = bases.filter((b) => !this.side || b.side === this.side);
    this.dz = 0;
    this.ready = false;
    this.marks = new Map(); // id -> { marker, at, rank, label, w, h, spot }
    this.lines = [];
    this.areas = [];
    this.el = h("div", { class: "pane", "data-kind": kind, style: `--c:${SIDE_COLOR[kind] ?? "#e8c15a"}` },
      h("div", { class: "rmap" }), h("div", { class: "name" }, PANE_NAMES[kind]), h("div", { class: "note" }), h("div", { class: "wind", hidden: true }));
    $("#stage").append(this.el);
    const theme = SEA_THEMES.dark;
    this.map = new maplibregl.Map({
      container: $(".rmap", this.el), attributionControl: false, keyboard: false, dragRotate: false, pitchWithRotate: false, fadeDuration: 0,
      trackResize: false, // place() does it; a late resize looks like a move by the user
      style: { version: 8, sources: {}, layers: [{ id: "sea", type: "background", paint: { "background-color": theme.sea } }] }, center: [midLon, -8], zoom: 5,
    });
    this.map.touchZoomRotate.disableRotation();
    this.map.on("move", () => { moved(this); this.label(); }); // labels first: place names keep clear of them
    this.places = new PlaceLayer(this.map, { taken: () => this.boxes ?? [], skip: () => new Set(this.bases.map((b) => b.name)), maxRank: 1 });
    this.places.load().catch(() => {});
    this.clouds = new CloudLayer(this.map);
    this.map.on("load", () => {
      addRelief(this.map, theme);
      addGrid(this.map, theme);
      addArea(this.map, area, theme);
      for (const id of ["r-areas", "r-lines"]) this.map.addSource(id, { type: "geojson", data: { type: "FeatureCollection", features: [] } });
      this.map.addLayer({ id: "r-fill", type: "fill", source: "r-areas", paint: { "fill-color": ["get", "color"], "fill-opacity": ["get", "opacity"] } });
      this.map.addLayer({ id: "r-edge", type: "line", source: "r-areas", paint: { "line-color": ["get", "color"], "line-width": 1.5, "line-opacity": 0.7, "line-dasharray": [3, 2] } });
      this.map.addLayer({ id: "r-errors", type: "line", source: "r-lines", filter: ["==", ["get", "join"], true], layout: { "line-cap": "round" },
        paint: { "line-color": ["get", "color"], "line-width": 4, "line-opacity": 0.75, "line-dasharray": [0.01, 2.6] } });
      this.map.addLayer({ id: "r-lines", type: "line", source: "r-lines", filter: ["==", ["get", "join"], false], paint: { "line-color": ["get", "color"], "line-width": 3, "line-dasharray": [3, 2] } });
      loadLand(this.map).catch(() => {});
      this.ready = true;
      this.sendShapes();
    });
  }

  /** The wind of the moment, or null. */
  blow(wind) {
    const el = $(".wind", this.el), from = wind?.from_deg ?? null;
    if (this.from === from) return;
    this.from = from;
    el.hidden = from == null;
    if (from != null) el.replaceChildren(Wind.arrow(from), h("span", {}, `Wind ${Wind.point(from)}`));
  }

  /** Put the map at `[left, top, width, height]` of the picture. `dz` corrects the zoom for its size. */
  place([x, y, w, hgt], dz, pixelRatio, zooms) {
    this.el.classList.remove("away");
    this.el.classList.toggle("small", w < 800);
    Object.assign(this.el.style, { left: `${x}px`, top: `${y}px`, width: `${w}px`, height: `${hgt}px` });
    this.dz = dz;
    this.map.setMinZoom(null); this.map.setMaxZoom(null);
    this.map.setPixelRatio(pixelRatio);
    this.map.resize();
    this.map.setMinZoom(zooms[0] + dz); this.map.setMaxZoom(zooms[1] + dz);
  }
  hide() { this.el.classList.add("away"); }
  setCamera({ center, zoom }) { this.map.jumpTo({ center, zoom: zoom + this.dz }); }
  point(p) { return pointOn(this.map, p); }

  // --- drawing -----------------------------------------------------------------------------------
  /** Show the time that is `share` of the way from moment `a` to moment `b`. */
  draw(a, b, share, { truePositions, searches, note }) {
    const seen = new Set();
    this.lines = []; this.areas = [];
    const put = (id, rank, at, { color, symbol = "", label = "", cls = "", turn = null }) => {
      seen.add(id);
      let m = this.marks.get(id);
      if (!m || m.cls !== `${rank} ${cls}`) {
        m?.marker.remove();
        const el = h("div", { class: `rm ${rank === "carriers" ? "group carriers" : rank} ${cls}` }, h("div", { class: "sym" }, h("i", {}, symbol)), h("span", { class: "lab" }));
        m = { cls: `${rank} ${cls}`, rank: RANKS.indexOf(rank), el, lab: el.lastChild, marker: new maplibregl.Marker({ element: el, subpixelPositioning: true }).setLngLat(ll(at)).addTo(this.map), label: null, spot: 0 };
        this.marks.set(id, m);
      }
      m.at = at;
      m.marker.setLngLat(ll(at));
      m.el.style.setProperty("--c", color);
      if (turn != null) m.el.querySelector("i").style.transform = `rotate(${Math.round(turn) - 90}deg)`;
      if (m.label !== label) { m.label = m.lab.textContent = label; m.w = m.lab.offsetWidth; m.h = 30; }
    };
    for (const x of this.bases) put(`base ${x.name}`, "base", x.pos, { color: SIDE_COLOR[x.side], label: x.name });

    const truth = {}; // where every group really is
    for (const side of ["allied", "japan"]) {
      const next = new Map(b.sides[side].groups.map((g) => [g.id, g]));
      for (const g of a.sides[side].groups) {
        const at = between(g.pos, next.get(g.id)?.pos ?? g.pos, share), color = SIDE_COLOR[side];
        truth[g.id] = at;
        if (!g.afloat) { if (!this.side) put(g.id, "wreck", at, { color, symbol: "✕", label: `${shortName(g.name)} sunk` }); }
        else if (!this.side || side === this.side) put(g.id, g.carriers ? "carriers" : "group", at, { color, label: shortName(g.name) });
        else if (truePositions) put(g.id, "group", at, { color, cls: "outline" });
      }
    }
    for (const side of this.side ? [this.side] : ["allied", "japan"]) {
      const now = a.sides[side], then = b.sides[side], color = SIDE_COLOR[side], enemy = SIDE_COLOR[otherSide(side)];
      const next = new Map(then.contacts.map((c) => [c.id, c])), later = new Map(then.flights.map((f) => [f.id, f]));
      for (const c of now.contacts) {
        const n = next.get(c.id), same = n && n.age_minutes >= c.age_minutes; // a new report jumps; an old one drifts
        const at = same ? between(c.pos, n.pos, share) : c.pos, old = c.age_minutes > OLD_MINUTES ? "old" : "";
        put(c.id, "contact", at, { color: enemy, cls: old, label: this.side ? `${c.description}, ${ageText(c.age_minutes)}` : "" });
        if (this.side && !old) this.areas.push({ color: enemy, opacity: 0.12, ring: circle(at, Math.max(4, c.uncertainty_nm)) });
        const about = truth[a.about[c.id]];
        if (about && (!this.side || truePositions)) this.lines.push({ color: enemy, join: true, points: [ll(at), ll(about)] });
      }
      if (this.side && searches) for (const s of now.arcs) this.areas.push({ color, opacity: 0.05, ring: sector(s.origin, s.bearing_from, s.bearing_to, s.radius_nm) });
      for (const f of now.flights) {
        const at = between(f.pos, later.get(f.id)?.pos ?? f.pos, share);
        put(f.id, "flight", at, { color, symbol: "✈", label: planesText(f.planes), turn: bearing(at, f.to), cls: f.outbound ? "" : "home" });
        if (f.outbound) this.lines.push({ color, join: false, points: [ll(at), ll(f.to)] });
      }
    }
    for (const [id, m] of this.marks) if (!seen.has(id)) { m.marker.remove(); this.marks.delete(id); }
    $(".note", this.el).textContent = note;
    this.sendShapes();
    this.label();
  }

  sendShapes() {
    if (!this.ready) return;
    const send = (id, features) => this.map.getSource(id).setData({ type: "FeatureCollection", features });
    send("r-areas", this.areas.map(({ color, opacity, ring }) => ({ type: "Feature", properties: { color, opacity }, geometry: { type: "Polygon", coordinates: [ring] } })));
    send("r-lines", this.lines.map(({ color, join, points }) => ({ type: "Feature", properties: { color, join }, geometry: { type: "LineString", coordinates: points } })));
  }

  /** Put each label right, left, below or above its mark, where nothing is in the way. The more important marks go first. */
  label() {
    if (this.el.classList.contains("away")) return;
    const over = (a, b) => a[0] < b[2] && b[0] < a[2] && a[1] < b[3] && b[1] < a[3];
    const marks = [...this.marks.values()].map((m) => ({ m, p: this.point(m.at) })).sort((a, b) => a.m.rank - b.m.rank);
    const boxOf = (e, x = 0, y = 0) => [e.offsetLeft - x, e.offsetTop - y, e.offsetLeft - x + e.offsetWidth, e.offsetTop - y + e.offsetHeight], there = (e) => e.offsetWidth;
    const fixed = [$(".name", this.el), $(".note", this.el), $(".wind", this.el)].filter(there).map((e) => boxOf(e));
    const above = [$("#clock"), $("#legend")].filter(there).map((e) => boxOf(e, this.el.offsetLeft, this.el.offsetTop));
    const taken = [...fixed, ...above, ...marks.map(({ p }) => [p.x - 17, p.y - 15, p.x + 17, p.y + 15])];
    const { clientWidth: width, clientHeight: height } = this.map.getContainer();
    const inside = (b) => b[0] >= 0 && b[1] >= 0 && b[2] <= width && b[3] <= height;
    for (const { m, p } of marks) {
      if (!m.label) continue;
      const spots = [[24, -15], [-24 - m.w, -15], [-m.w / 2, 22], [-m.w / 2, -22 - m.h]];
      const box = ([x, y]) => [p.x + x, p.y + y, p.x + x + m.w, p.y + y + m.h];
      const i = [m.spot, 0, 1, 2, 3].find((k) => inside(box(spots[k])) && taken.every((t) => !over(box(spots[k]), t))); // the last spot first, so labels do not jump
      m.lab.classList.toggle("on", i != null);
      if (i == null) continue;
      m.spot = i;
      m.lab.style.transform = `translate(${spots[i][0]}px, ${spots[i][1]}px)`;
      taken.push(box(spots[i]));
    }
    this.boxes = taken;
  }
}
