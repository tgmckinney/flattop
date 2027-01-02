"use strict";
// The replay of a finished game: one clock and one camera for every map, in a picture that OBS can capture.

const SIZES = { wide: [1920, 1080], tall: [1080, 1920] };
const ZOOMS = [3, 11]; // of the camera
const MIN = 60e3;
/** For each layout and format: the maps with their place in the picture, the place of the clock, and the left or right and the bottom edge of the key. The first map sets the zoom. */
const LAYOUTS = {
  both: { wide: { maps: { allied: [0, 0, 957, 1080], japan: [963, 0, 957, 1080] }, clock: [810, 938], key: { left: 28, bottom: 1052 } },
          tall: { maps: { allied: [0, 0, 1080, 957], japan: [0, 963, 1080, 957] }, clock: [390, 890], key: { left: 28, bottom: 866 } } },
  truth: { wide: { maps: { true: [0, 0, 1194, 1080], allied: [1200, 0, 720, 537], japan: [1200, 543, 720, 537] }, clock: [28, 910], key: { right: 1170, bottom: 1052 } },
           tall: { maps: { true: [0, 0, 1080, 1137], allied: [0, 1143, 537, 777], japan: [543, 1143, 537, 777] }, clock: [752, 24], key: { left: 28, bottom: 1113 } } },
  ...Object.fromEntries(["allied", "japan", "true"].map((k) => [k, {
    wide: { maps: { [k]: [0, 0, 1920, 1080] }, clock: [28, 910], key: { right: 1892, bottom: 1052 } },
    tall: { maps: { [k]: [0, 0, 1080, 1920] }, clock: [752, 24], key: { left: 28, bottom: 1510 } } }])),
};
const LAYOUT_NAMES = { both: "Both views", truth: "Truth and both views", allied: "Allied", japan: "Japanese", true: "True" };
const SPEEDS = [5, 10, 20, 60]; // minutes of game time a second
// When several reports come at the same time, the first of these shows.
const NEWS = ["ship_sunk", "attack", "surface_action", "surface_contact", "sighting", "strike_missed", "strike_launched"];
const FULL_MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"];
const ms = (iso) => Date.parse(`${iso}Z`);
const hhmm = (t) => new Date(t).toISOString().slice(11, 16);
const dayMonth = (t) => `${new Date(t).getUTCDate()} ${FULL_MONTHS[new Date(t).getUTCMonth()]}`;

const Replay = {
  info: null, moments: [], maps: {}, start: 0,
  loaded: false, stuck: false, waits: [500, 2000, 5000], // the waits before a failed part is asked for again
  wanted: null, // a time that is not loaded yet
  state: { time: 0, layout: "both", format: "wide", truePositions: false, searches: true, legend: false, playing: false, speed: 10, clouds: false, places: false, stopAtReports: false, bare: false },
  camera: { center: [161, -8], zoom: 6 },
  gliding: null, // the camera move in progress
  changed: [], // called after each change

  shown() { return Object.keys(LAYOUTS[this.state.layout][this.state.format].maps).map((k) => this.maps[k]); },
  get end() { return ms(this.moments.at(-1).time); },

  /** The only way to change the state or the camera. */
  set({ camera, ...patch }) {
    const before = { ...this.state };
    if (patch.time != null) {
      this.wanted = !this.loaded && patch.time > this.end ? patch.time : null;
      patch.time = Math.min(this.end, Math.max(this.start, patch.time));
    }
    Object.assign(this.state, patch);
    const is = (k) => this.state[k] !== before[k];
    if (camera) this.camera = { center: camera.center, zoom: Math.min(ZOOMS[1], Math.max(ZOOMS[0], camera.zoom)) };
    if (is("bare")) {
      $("#controls").hidden = this.state.bare;
      if (this.state.bare) { document.activeElement?.blur(); $("#toast").hidden = true; }
      Keys.pointer();
    }
    if (is("layout") || is("format") || is("bare")) this.arrange();
    else if (camera) this.aim();
    if (["legend", "layout", "format", "truePositions", "searches"].some(is)) this.legend();
    if (is("places")) for (const m of Object.values(this.maps)) { m.places.maxRank = this.state.places ? 3 : 1; m.places.draw(); }
    if (is("clouds")) for (const m of Object.values(this.maps)) m.clouds.show(this.state.clouds);
    if (is("playing") && this.state.playing) this.play();
    if (Object.keys(patch).length) this.draw();
    for (const f of this.changed) f();
  },

  // --- picture ---------------------------------------------------------------------------------
  arrange() {
    const { layout, format } = this.state, [w, hgt] = SIZES[format], { maps, clock } = LAYOUTS[layout][format], stage = $("#stage");
    Object.assign(stage.style, { width: `${w}px`, height: `${hgt}px` });
    Object.assign($("#clock").style, { left: `${clock[0]}px`, top: `${clock[1]}px` });
    const fit = $("#fit").getBoundingClientRect(), scale = Math.min(fit.width / w, fit.height / hgt);
    stage.style.transform = `translate(${(fit.width - w * scale) / 2}px, ${(fit.height - hgt * scale) / 2}px) scale(${scale})`;
    const sizes = Object.values(maps).map((b) => Math.min(b[2], b[3])), ratio = Math.max(0.5, devicePixelRatio * scale);
    this.busy = true; // these moves are not the user's
    for (const [k, m] of Object.entries(this.maps)) {
      if (maps[k]) m.place(maps[k], Math.log2(Math.min(maps[k][2], maps[k][3]) / sizes[0]), ratio, ZOOMS);
      else m.hide();
      // A report must not run under the clock.
      const b = maps[k], beside = b && clock[1] < b[1] + 240 && clock[1] + 145 > b[1] + 98 && clock[0] < b[0] + b[2] && clock[0] + 300 > b[0];
      $(".note", m.el).style.maxWidth = beside ? `${clock[0] - b[0] - 48}px` : "";
    }
    this.busy = false;
    this.aim();
  },
  /** The key: a row for each kind of mark that this picture can have. */
  legend() {
    const { layout, format, truePositions, searches, legend } = this.state, el = $("#legend"), { left, right, bottom } = LAYOUTS[layout][format].key;
    el.hidden = !legend;
    if (!legend) return;
    const ours = SIDE_COLOR.allied, theirs = SIDE_COLOR.japan, sides = layout !== "true", truth = layout === "true" || layout === "truth";
    const diamond = (style) => `<rect x="25" y="7" width="24" height="24" transform="rotate(45 37 19)" ${style}/>`;
    const plane = (x, opacity) => `<text x="${x}" y="33" text-anchor="middle" font-size="40" fill="${ours}" opacity="${opacity}">✈</text>`;
    const rows = [
      [diamond(`fill="${ours}" stroke="#fff" stroke-width="3"`), "Ships, where they really are"],
      [`<circle cx="37" cy="19" r="17" fill="none" stroke="${theirs}" stroke-width="4" stroke-dasharray="9 6"/>`, "Report: where one side thinks they are"],
      sides && truePositions && [diamond(`fill="none" stroke="${theirs}" stroke-width="3"`), "Enemy ships that this side cannot see"],
      (truth || truePositions) && [`<line x1="4" y1="19" x2="70" y2="19" stroke="${theirs}" stroke-width="5" stroke-linecap="round" stroke-dasharray="0.1 11"/>`, "How wrong the report is"],
      [`${plane(18, 1)}<line x1="40" y1="19" x2="74" y2="19" stroke="${ours}" stroke-width="3" stroke-dasharray="9 6"/>`, "Strike on its way to its target"],
      [plane(37, 0.75), "Strike on its way home"],
      sides && searches && [`<path d="M6 19 L66 2 Q72 19 66 36 Z" fill="${ours}" fill-opacity=".15" stroke="${ours}" stroke-width="2" stroke-dasharray="6 4"/>`, "Area that search planes look at"],
    ].filter(Boolean);
    el.innerHTML = rows.map(([svg, text]) => `<svg viewBox="0 0 74 38" aria-hidden="true">${svg}</svg><span>${text}</span>`).join("");
    Object.assign(el.style, { left: `${left ?? right - el.offsetWidth}px`, top: `${bottom - el.offsetHeight}px` });
  },
  aim(except) {
    this.busy = true;
    for (const m of this.shown()) if (m !== except) m.setCamera(this.camera);
    this.busy = false;
  },
  /** The user moved one map: the others follow in the same frame. */
  follow(m) {
    if (this.busy || m.el.classList.contains("away")) return;
    this.gliding = null;
    this.camera = { center: m.map.getCenter().toArray(), zoom: m.map.getZoom() - m.dz };
    this.aim(m);
  },
  /** Move the camera smoothly. */
  glide(to, duration = 1600) {
    const from = this.camera, began = performance.now(), id = (this.gliding = {});
    const go = (now) => {
      if (this.gliding !== id) return;
      const t = Math.min(1, Math.max(0, (now - began) / duration)), k = t * t * (3 - 2 * t);
      this.set({ camera: { center: [from.center[0] + wrapLon(to.center[0] - from.center[0]) * k, from.center[1] + (to.center[1] - from.center[1]) * k],
        zoom: from.zoom + (to.zoom - from.zoom) * k } });
      if (t < 1) requestAnimationFrame(go);
      else this.gliding = null;
    };
    requestAnimationFrame(go);
  },

  // --- time ------------------------------------------------------------------------------------
  draw() {
    const t = this.state.time, ts = this.moments;
    let lo = 0, hi = ts.length - 1; // the last moment that is not later than t
    while (lo < hi) { const mid = (lo + hi + 1) >> 1; if (ms(ts[mid].time) <= t) lo = mid; else hi = mid - 1; }
    const a = ts[lo], b = ts[lo + 1] ?? a, share = a === b ? 0 : (t - ms(a.time)) / (ms(b.time) - ms(a.time));
    $("#clock .t").textContent = hhmm(t).replace(":", "");
    $("#clock .d").textContent = `${dayMonth(t)} ${new Date(t).getUTCFullYear()}${a.is_day ? "" : ", night"}`;
    for (const m of this.shown()) {
      m.draw(a, b, share, { truePositions: this.state.truePositions, searches: this.state.searches, note: m.side ? this.news(m.side, t) : "" });
      if (this.state.clouds) m.clouds.draw(a.weather);
      m.blow(a.wind);
      if (!this.state.playing || a !== this.drawn) m.places.draw();
    }
    this.drawn = a;
  },
  /** The newest report of one side. */
  news(side, t) {
    const mine = this.info.reports.filter((r) => r.sides.includes(side) && ms(r.time) <= t);
    if (!mine.length) return "";
    const at = mine.at(-1).time, rank = (r) => (NEWS.indexOf(r.kind) + 1 || NEWS.length + 1);
    const now = mine.filter((r) => r.time === at), best = now.reduce((x, r) => (rank(r) < rank(x) ? r : x));
    const sunk = now.filter((r) => r.kind === "ship_sunk").map((r) => r.text.replace(/ (sinks|has sunk)\.$/, ""));
    const text = sunk.length > 1 ? `${sunk.slice(0, -1).join(", ")} and ${sunk.at(-1)} sink.` : best.text;
    return `${hhmm(ms(at)).replace(":", "")} ${text}`;
  },
  play() {
    let last = performance.now();
    const run = (this.run = {}); // a second press of Play ends the first run
    const go = (now) => {
      if (!this.state.playing || this.run !== run) return;
      const from = this.state.time;
      let to = from + (Math.min(100, Math.max(0, now - last)) / 1000) * this.state.speed * MIN; // a browser stops the frames of a covered window: do not jump
      let stop = this.loaded && to >= this.end;
      to = Math.min(to, this.end);
      last = now;
      const next = this.state.stopAtReports && this.info.reports.map((r) => ms(r.time)).find((x) => x > from);
      if (next && next <= to) { to = next; stop = true; }
      this.set({ time: to, ...(stop ? { playing: false } : {}) });
      if (!stop) requestAnimationFrame(go);
    };
    requestAnimationFrame(go);
  },

  // --- start -----------------------------------------------------------------------------------
  async load() {
    const base = `/api/seats/${encodeURIComponent(seat)}/replay`;
    this.info = await api(base);
    this.moments = await this.part();
    this.start = this.state.time = ms(this.moments[0].time);
    const { area, bases } = this.info;
    if (area) setMiddle(area.west + areaWidth(area) / 2);
    for (const k of ["true", "allied", "japan"]) this.maps[k] = new ReplayMap(k, bases, area, (m) => this.follow(m));
    this.camera = this.opening();
    $("#controls").hidden = false;
    Controls.build();
    this.arrange();
    this.set({});
    this.draw();
    Keys.start();
    Shots.load();
    addEventListener("resize", () => this.arrange());
    new ResizeObserver(() => this.arrange()).observe($("#fit")); // the controls can take more or less room
    this.more();
  },
  part() { return api(`/api/seats/${encodeURIComponent(seat)}/replay/moments?after=${this.moments.at(-1)?.tick ?? -1}`); },
  /** Load the rest of the recording. The picture stays, whatever happens. */
  async more() {
    this.stuck = false;
    Controls.show();
    for (let tries = 0; !this.loaded;) {
      try {
        const next = await this.part();
        tries = 0;
        this.moments.push(...next);
        this.loaded = !next.length;
        if (this.wanted != null) this.set({ time: this.wanted });
      } catch {
        if (tries === this.waits.length) { this.stuck = true; break; }
        await new Promise((r) => setTimeout(r, this.waits[tries++]));
      }
      Controls.show();
    }
    Controls.show();
  },
  /** The first picture: the box around everything at the start. */
  opening() {
    const all = [...this.info.bases, ...Object.values(this.moments[0].sides).flatMap((s) => s.groups)].map((x) => ll(x.pos));
    const lons = all.map((p) => p[0]), lats = all.map((p) => p[1]), [w, e, s, n] = [Math.min(...lons), Math.max(...lons), Math.min(...lats), Math.max(...lats)];
    const degrees = Math.max(e - w, n - s, 1) * 1.2; // in the shorter side of the first map
    return { center: [(w + e) / 2, (s + n) / 2], zoom: Math.min(8, Math.max(ZOOMS[0], Math.log2((957 * 360) / (512 * degrees)))) };
  },
};

const Controls = {
  build() {
    const button = (text, onclick, title) => h("button", { type: "button", onclick, title }, text);
    const set = (patch) => () => Replay.set(typeof patch === "function" ? patch() : patch);
    this.play = button("Play", set(() => ({ playing: !Replay.state.playing })));
    this.slider = h("input", { type: "range", "aria-label": "Time", step: MIN, oninput: (e) => Replay.set({ time: +e.target.value, playing: false }) });
    this.now = h("span", { class: "now" });
    const segs = (name, all, key) => h("span", { class: "seg", role: "group", "aria-label": name }, Object.entries(all).map(([v, t]) => h("button", { type: "button", "data-set": key, "data-value": v, onclick: set({ [key]: v }) }, t)));
    const check = (text, key) => h("label", {}, h("input", { type: "checkbox", onchange: (e) => Replay.set({ [key]: e.target.checked }) }), text);
    $("#controls").replaceChildren(
      h("div", { class: "row" }, this.play, h("span", { class: "seg", role: "group", "aria-label": "Move the time" },
        [[-60, "−1 h"], [-10, "−10 min"], [10, "+10 min"], [60, "+1 h"]].map(([n, t]) => button(t, () => Keys.minutes(n)))), this.slider, this.now,
        button("Hide controls", set({ bare: true }), "Key H. Press H again to show them.")),
      h("div", { class: "row" }, segs("Layout", LAYOUT_NAMES, "layout"), segs("Format", { wide: "YouTube", tall: "Short" }, "format"),
        h("button", { type: "button", "data-toggle": "truePositions", onclick: set(() => ({ truePositions: !Replay.state.truePositions })) }, "Show true positions"),
        ...[["searches", "Show searches"], ["legend", "Show key"]].map(([k, text]) => h("button", { type: "button", "data-toggle": k, onclick: set(() => ({ [k]: !Replay.state[k] })) }, text)),
        h("label", {}, "Speed", h("select", { onchange: (e) => Replay.set({ speed: +e.target.value }) },
          SPEEDS.map((n) => h("option", { value: n, selected: n === Replay.state.speed }, `${n} min a second`)))),
        check("Stop at reports", "stopAtReports"), check("Clouds", "clouds"), check("Small place names", "places")),
      h("div", { class: "row" }, button("Add shot", () => Shots.add(), "Keep the time, the camera and the layout"),
        button("Previous shot", () => Shots.previous(), "Key Page Up"), button("Next shot", () => Shots.next(), "Key Page Down"),
        h("span", { class: "small muted" }, "Keys: Space play, ← → 10 min (with Shift 1 h), Page Up and Page Down shots, T switch layout, 1 to 5 layouts, P true positions, S searches, K key, H controls")),
      h("ol", { id: "shots", hidden: true }),
      h("div", { id: "loading", class: "row small", role: "status", hidden: true }, this.loading = h("span", {}), this.again = button("Try again", () => Replay.more())),
      h("div", { class: "row small muted" },
        !Replay.info.from_start && h("span", { id: "from" }, `The recording starts at ${dayMonth(Replay.start)}, ${hhmm(Replay.start)}.`),
        h("a", { href: `/?seat=${encodeURIComponent(seat)}` }, "Back to the game"), h("span", {}, MAP_CREDITS),
        button("Copy map credits", async () => {
          try { await navigator.clipboard.writeText(MAP_CREDITS); toast("The map credits are on the clipboard."); }
          catch { toast("The browser does not permit the copy. Select the text of the credits and copy it."); }
        }, "For the description of a published video")));
    Replay.changed.push(() => this.show());
  },
  show() {
    const s = Replay.state, to = `${dayMonth(Replay.end)}, ${hhmm(Replay.end)}`;
    $("#loading").hidden = Replay.loaded;
    this.again.hidden = !Replay.stuck;
    this.loading.textContent = Replay.stuck ? `The replay is loaded only to ${to}.` : `The replay is loading. It is here to ${to}.`;
    this.play.textContent = s.playing ? "Pause" : "Play";
    Object.assign(this.slider, { min: Replay.start, max: Replay.end });
    this.slider.value = s.time;
    this.now.textContent = `${dayMonth(s.time)}, ${hhmm(s.time)}`;
    this.slider.setAttribute("aria-valuetext", this.now.textContent);
    for (const b of document.querySelectorAll("#controls [data-set]")) b.setAttribute("aria-pressed", String(s[b.dataset.set] === b.dataset.value));
    for (const b of document.querySelectorAll("#controls [data-toggle]")) b.setAttribute("aria-pressed", String(s[b.dataset.toggle]));
  },
};
