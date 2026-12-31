"use strict";
// What every map of the game shows under its units: relief, grid, game area, place names and clouds.
// Needs common.js and geo.js. Each function takes the map that it draws on.

// Shaded relief from open elevation tiles: a height tint on land, depth bands at sea, hillshade over both.
// The flat land fill sits under it, so the map keeps its coastlines if the tiles cannot load.
const RELIEF_TILES = "https://s3.amazonaws.com/elevation-tiles-prod/terrarium/{z}/{x}/{y}.png";
const RELIEF_CREDIT = '<a href="https://registry.opendata.aws/terrain-tiles/" target="_blank">Elevation: Terrain Tiles (AWS Open Data)</a>';
const PLACES_CREDIT = '<a href="https://www.geonames.org/" target="_blank">Places: GeoNames (CC BY 4.0)</a>';
/** For the description of a published video. */
const MAP_CREDITS = "Map: elevation from Terrain Tiles (AWS Open Data). Coastlines from Natural Earth. Place names from GeoNames (CC BY 4.0).";
// Two map looks the player can switch between. Only the map changes; the panels stay dark.
const SEA_THEMES = {
  dark: {
    sea: "#0e2233", land: "#3b4a3a", landEdge: "#6b7d68", coast: "#b9c9a8", gridGroove: "#050f18", gridLip: "#4d7ea6", outside: "#03080d", edge: "#8fb3cf",
    relief: [-8000, "#06121c", -4000, "#0a1c2b", -2000, "#0e2537", -200, "#16354d", -20, "#24506b", 0, "#2f5f78",
             1, "#3b4a3a", 300, "#4d5a3f", 800, "#6b6a48", 1500, "#857a5a", 2500, "#a49a86"],
    shadow: "#02080e", highlight: "#6f8fa8", shade: [0.2, 0.3, 0.5],
  },
  light: {
    sea: "#9fd3ef", land: "#e6e0b8", landEdge: "#b8b088", coast: "#8f8a64", gridGroove: "#7ea7c6", gridLip: "#e8f6fd", outside: "#46657d", edge: "#2c4d68",
    relief: [-8000, "#5fadde", -5000, "#7cbde6", -3000, "#93c9ec", -1500, "#a9d5f0", -200, "#c0e2f4", -20, "#d8eff8", 0, "#e6f5fa",
             1, "#e9e4be", 300, "#ddd6a6", 800, "#cfc490", 1500, "#bfb17c", 2500, "#d9d1bf"],
    shadow: "#6b6f52", highlight: "#ffffff", shade: [0.1, 0.18, 0.4],
    courses: { "--accent": "#7a4300", "--allied": "#17548a", "--japan": "#a3241c" },
  },
};
const shadeAmount = (t) => ["interpolate", ["linear"], ["zoom"], 4, t.shade[0], 6, t.shade[1], 8, t.shade[2]];
const reliefColor = (t) => ["interpolate", ["linear"], ["elevation"], ...t.relief];

/** Courses and search arcs keep their color on the dark map. The light one needs darker ones. */
const courseColor = (t) => (t.courses
  ? ["match", ["get", "color"], ...Object.entries(t.courses).flatMap(([name, dark]) => [css(name), dark]), ["get", "color"]]
  : ["get", "color"]);

const GRID = { west: 90, east: 230, south: -50, north: 65 }; // the theatre: 90°E to 130°W
function graticule() {
  const f = [], { west, east, south, north } = GRID;
  for (let lon = west; lon <= east; lon += 1) f.push({ type: "Feature", properties: { major: lon % 5 === 0 }, geometry: { type: "LineString", coordinates: [[lon, south], [lon, north]] } });
  for (let lat = south; lat <= north; lat += 1) f.push({ type: "Feature", properties: { major: lat % 5 === 0 }, geometry: { type: "LineString", coordinates: [[west, lat], [east, lat]] } });
  return { type: "FeatureCollection", features: f };
}
function addGrid(map, t) {
  map.addSource("grid", { type: "geojson", data: graticule() });
  // Etched graticule: a light lip offset down-right of a dark groove, as if cut into a plate lit from the top-left.
  const major = (a, b) => ["case", ["get", "major"], a, b];
  const fadeMinor = (opacity) => ["interpolate", ["linear"], ["zoom"], 4, major(opacity[0], 0), 5, major(...opacity)]; // 1° lines go when zoomed out
  map.addLayer({ id: "grid-lip", type: "line", source: "grid",
    paint: { "line-color": t.gridLip, "line-width": major(1, 0.8), "line-opacity": fadeMinor([0.55, 0.5]), "line-translate": [0.9, 0.9] } });
  map.addLayer({ id: "grid", type: "line", source: "grid",
    paint: { "line-color": t.gridGroove, "line-width": major(1.6, 1.1), "line-opacity": fadeMinor([1, 1]) } });
}

function addRelief(map, t) {
  map.addSource("land", { type: "geojson", data: { type: "FeatureCollection", features: [] } });
  map.addLayer({ id: "land", type: "fill", source: "land", paint: { "fill-color": t.land, "fill-outline-color": t.landEdge } });
  map.addSource("dem", { type: "raster-dem", tiles: [RELIEF_TILES], encoding: "terrarium", tileSize: 256, maxzoom: 12 });
  map.addLayer({ id: "relief", type: "color-relief", source: "dem",
    paint: { "color-relief-color": reliefColor(t) } });
  map.addLayer({ id: "hillshade", type: "hillshade", source: "dem",
    paint: { "hillshade-exaggeration": shadeAmount(t),
             "hillshade-shadow-color": t.shadow, "hillshade-highlight-color": t.highlight, "hillshade-illumination-direction": 315 } });
  // Zoomed out, the tiles blur small islands into the sea: a faint coastline picks them out, then fades as the relief sharpens.
  map.addLayer({ id: "coast", type: "line", source: "land",
    paint: { "line-color": t.coast, "line-width": 0.8, "line-opacity": ["interpolate", ["linear"], ["zoom"], 5, 0.7, 7, 0] } });
}

/** Dim everything outside the game area, and draw its edge. */
function addArea(map, area, t) {
  const rings = [];
  if (area) {
    const [w, s, e, n] = areaBox(area), far = midLon - 180;
    rings.push([[far, -85], [far + 360, -85], [far + 360, 85], [far, 85], [far, -85]], [[w, s], [w, n], [e, n], [e, s], [w, s]]);
  }
  const shape = (geometry) => ({ type: "geojson", data: { type: "FeatureCollection", features: area ? [{ type: "Feature", properties: {}, geometry }] : [] } });
  map.addSource("outside", shape({ type: "Polygon", coordinates: rings }));
  map.addSource("area-edge", shape({ type: "LineString", coordinates: rings[1] }));
  map.addLayer({ id: "outside", type: "fill", source: "outside", paint: { "fill-color": t.outside, "fill-opacity": 0.5, "fill-antialias": false } });
  map.addLayer({ id: "area-edge", type: "line", source: "area-edge", paint: { "line-color": t.edge, "line-width": 1.2, "line-opacity": 0.8 } });
}

/** The coastlines. Throws if they cannot be loaded. */
async function loadLand(map) {
  const topo = await (await fetch("https://unpkg.com/world-atlas@2.0.2/land-50m.json")).json();
  map.getSource("land").setData(topojson.feature(topo, topo.objects.land));
}

// Names of real places. They are HTML, so no glyph server is needed, and they sit under the markers in the map's own
// container, so a click or a drag on a name still reaches the map.
const RANK_ZOOM = { 1: 0, 2: 5.5, 3: 6.8 }; // the zoom at which each rank appears; on a large screen, not before the opening view is closer
const PLACE_KINDS = ["airfield", "anchorage", "port", "town", "island"]; // the first that fits gives the mark
class PlaceLayer {
  /**
   * `taken` gives the boxes on the map that names must not cover, `skip` the names that a marker shows already, and
   * `inside` says if a position is in the game area. Places of a rank over `maxRank` stay hidden.
   */
  constructor(map, { taken = () => [], skip = () => new Set(), inside = () => true, maxRank = 3 } = {}) {
    Object.assign(this, { map, taken, skip, inside, maxRank, opening: 0, on: true, all: [], els: new Map() }); // els: place id -> { el, w, hgt }
    this.box = h("div", { class: "places" });
    map.getCanvasContainer().append(this.box);
    for (const e of ["move", "resize"]) map.on(e, () => this.draw());
  }
  show(on) { this.on = on; this.draw(); }
  async load() {
    this.all = (await api("/api/places")).sort((a, b) => a.rank - b.rank); // major places first, so they get their room first
    this.draw();
  }
  el(p) {
    if (!this.els.has(p.id)) {
      const kind = PLACE_KINDS.find((k) => p.kinds.includes(k)) ?? "water";
      const el = h("div", { class: `place r${p.rank} is-${kind}`, title: p.modern ? `${p.name} (now ${p.modern})` : p.name, "data-place": p.id },
        kind !== "water" && h("i", {}), h("span", {}, p.name));
      this.box.append(el);
      const name = el.querySelector("span");
      this.els.set(p.id, { el, water: kind === "water", w: name.offsetWidth, hgt: name.offsetHeight });
    }
    return this.els.get(p.id);
  }
  /** Put a name on each place that this zoom calls for, where no unit and no more important name is in the way. */
  draw() {
    this.box.hidden = !this.on;
    if (!this.on) return;
    const { map, opening } = this, zoom = map.getZoom(), skip = this.skip(), taken = this.taken();
    const { clientWidth: width, clientHeight: height } = map.getContainer();
    const onMap = (b) => b[0] >= 0 && b[1] >= 0 && b[2] <= width && b[3] <= height;
    const free = (boxes) => boxes.every((a) => taken.every((b) => a[2] < b[0] || a[0] > b[2] || a[3] < b[1] || a[1] > b[3]));
    const shown = new Set();
    for (const p of this.all) {
      if (p.rank > this.maxRank) continue;
      if (zoom < Math.max(RANK_ZOOM[p.rank], p.rank > 1 ? opening + 0.6 * (p.rank - 1) : 0) || skip.has(p.name) || !this.inside(p.pos)) continue;
      const { x, y } = pointOn(map, p.pos);
      if (x < 0 || y < 0 || x > width || y > height) continue;
      const { el, water, w, hgt } = this.el(p), half = hgt / 2, mark = [x - 4, y - 4, x + 4, y + 4];
      const spots = water ? [[-w / 2, -half]] : [[7, -half], [-7 - w, -half], [-w / 2, 5], [-w / 2, -5 - hgt]]; // right, left, below, above
      const box = ([dx, dy]) => [x + dx, y + dy, x + dx + w, y + dy + hgt];
      const spot = spots.find((s) => onMap(box(s)) && free(water ? [box(s)] : [mark, box(s)]));
      if (!spot) continue;
      taken.push(box(spot), ...(water ? [] : [mark]));
      shown.add(p.id);
      el.style.transform = `translate(${x}px, ${y}px)`;
      el.lastChild.style.transform = `translate(${spot[0]}px, ${spot[1]}px)`;
    }
    for (const [id, { el }] of this.els) el.classList.toggle("shown", shown.has(id));
  }
}

// Each front is drawn as cumulus above everything on the map (markers included). The cloud art is rendered once per front
// to a bitmap and then only moved and scaled, which keeps panning and zooming cheap.
// In the cloud art's own units the front's radius is 62 of the 200-wide image (ragged edges spill past it).
const CLOUD_R = 62, CLOUD_PX = 640;
function seeded(str) {
  let a = 0;
  for (const ch of str) a = (Math.imul(a, 31) + ch.charCodeAt(0)) | 0;
  return () => { // mulberry32
    a = (a + 0x6d2b79f5) | 0;
    let t = Math.imul(a ^ (a >>> 15), 1 | a);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

// SVG for one front: a core blob ringed by lobes, roughened with fractal noise, plus a soft shadow on the sea.
function cloudSvg(id) {
  const rnd = seeded(id), seed = 1 + Math.floor(rnd() * 900);
  const blobs = [[0, 0, 48]];
  const n = 5 + Math.floor(rnd() * 3);
  for (let i = 0; i < n; i++) {
    const a = ((i + rnd() * 0.6) / n) * 2 * Math.PI, d = 26 + rnd() * 12;
    blobs.push([Math.cos(a) * d, Math.sin(a) * d, 22 + rnd() * 10]);
  }
  const circles = blobs.map(([x, y, r]) => `<circle cx="${x.toFixed(1)}" cy="${y.toFixed(1)}" r="${r.toFixed(1)}"/>`).join("");
  return `<svg xmlns="http://www.w3.org/2000/svg" width="${CLOUD_PX}" height="${CLOUD_PX}" viewBox="-100 -100 200 200">
<defs>
<filter id="c" x="-100" y="-100" width="200" height="200" filterUnits="userSpaceOnUse">
<feTurbulence type="fractalNoise" baseFrequency="0.022" numOctaves="4" seed="${seed}" result="n"/>
<feDisplacementMap in="SourceGraphic" in2="n" scale="50" xChannelSelector="R" yChannelSelector="G" result="d"/>
<feGaussianBlur in="d" stdDeviation="2.2" result="b"/>
<feTurbulence type="fractalNoise" baseFrequency="0.045" numOctaves="5" seed="${seed + 7}" result="t"/>
<feColorMatrix in="t" type="matrix" values="0 0 0 0 1  0 0 0 0 1  0 0 0 0 1  0 0 0 1.8 -0.55" result="ta"/>
<feComposite in="ta" in2="b" operator="in" result="p"/>
<feMerge><feMergeNode in="b"/><feMergeNode in="p"/></feMerge>
</filter>
<filter id="s" x="-100" y="-100" width="200" height="200" filterUnits="userSpaceOnUse">
<feTurbulence type="fractalNoise" baseFrequency="0.022" numOctaves="4" seed="${seed}" result="n"/>
<feDisplacementMap in="SourceGraphic" in2="n" scale="50" xChannelSelector="R" yChannelSelector="G" result="d"/>
<feGaussianBlur in="d" stdDeviation="6"/>
</filter>
<radialGradient id="g"><stop offset="0" stop-color="#fff" stop-opacity=".85"/><stop offset=".7" stop-color="#eef2f6" stop-opacity=".55"/><stop offset="1" stop-color="#fff" stop-opacity="0"/></radialGradient>
</defs>
<g filter="url(#s)" fill="#000" opacity=".35" transform="translate(6 8)">${circles}</g>
<g filter="url(#c)" fill="url(#g)">${circles}</g>
</svg>`;
}

// Rasterise the SVG once; if the browser won't let us read it back, use the SVG itself.
async function cloudSrc(id) {
  const svgUrl = "data:image/svg+xml;charset=utf-8," + encodeURIComponent(cloudSvg(id));
  try {
    const img = new Image();
    img.src = svgUrl;
    await img.decode();
    const cv = document.createElement("canvas");
    cv.width = cv.height = CLOUD_PX;
    cv.getContext("2d").drawImage(img, 0, 0);
    const blob = await new Promise((res, rej) => cv.toBlob((b) => (b ? res(b) : rej(new Error("no blob")))));
    return URL.createObjectURL(blob);
  } catch { return svgUrl; }
}

class CloudLayer {
  constructor(map) {
    Object.assign(this, { map, weather: [], els: new Map() }); // els: front id -> <img>
    this.box = h("div", { class: "clouds", "aria-hidden": "true" });
    map.getContainer().append(this.box);
    for (const e of ["move", "resize"]) map.on(e, () => this.place());
  }
  show(on) { this.box.classList.toggle("off", !on); }
  draw(weather) {
    this.weather = weather;
    const live = new Set(weather.map((w) => w.id));
    for (const [id, el] of this.els) if (!live.has(id)) { el.remove(); this.els.delete(id); }
    for (const w of weather) {
      if (this.els.has(w.id)) continue;
      const el = h("img", { alt: "", draggable: "false" });
      el.hidden = true; // until its art is ready and it has been placed
      this.els.set(w.id, el);
      this.box.append(el);
      cloudSrc(w.id).then((src) => { el.src = src; el.hidden = false; this.place(); });
    }
    this.place();
  }
  place() {
    for (const w of this.weather) {
      const el = this.els.get(w.id);
      if (!el) continue;
      const c = pointOn(this.map, w.centre);
      const e = pointOn(this.map, dest(w.centre, 90, w.radius_nm));
      const nn = pointOn(this.map, dest(w.centre, 0, w.radius_nm));
      const sx = (Math.hypot(e.x - c.x, e.y - c.y) * 100) / CLOUD_R, sy = (Math.hypot(nn.x - c.x, nn.y - c.y) * 100) / CLOUD_R;
      el.style.width = `${2 * sx}px`;
      el.style.height = `${2 * sy}px`;
      el.style.transform = `translate(${c.x - sx}px, ${c.y - sy}px)`;
    }
  }
}
