"use strict";
// The pictures that the user prepared, the keys, and the hidden controls.

const Shots = {
  list: [],
  version: null, // of the list on the server; null until it is here
  at: -1, // the shot that was shown last
  saving: Promise.resolve(),
  url: `/api/seats/${encodeURIComponent(seat)}/shots`,

  async load() {
    try {
      const { version, shots } = await api(this.url);
      Object.assign(this, { version, list: shots, at: Math.min(this.at, shots.length - 1) });
    } catch (e) { toast(`The shots could not be loaded: ${e.message}`); }
    this.show();
  },
  /** Save the whole list. One save at a time, each with the list as it is then. */
  save() {
    this.saving = this.saving.then(async () => {
      try {
        this.version = (await api(this.url, { method: "PUT", body: JSON.stringify({ version: this.version, shots: this.list }) })).version;
      } catch (e) {
        if (e.status !== 409) return toast(`The shots are not saved: ${e.message}`);
        await this.load();
        toast("The shots changed on another page. The newest list is here now. Make your change again.");
      }
    });
  },
  /** What the page shows now. */
  now(name) {
    const { time, layout, format, truePositions, searches, legend } = Replay.state, { center, zoom } = Replay.camera;
    return { name, time: new Date(Math.round(time / 1000) * 1000).toISOString().slice(0, 19), lat: center[1], lon: wrapLon(center[0]), zoom, layout, format, true_positions: truePositions, searches, legend };
  },
  change(edit) {
    if (this.version === null) return toast("The shots are not loaded. Load them first.");
    edit(); this.save(); this.show();
  },
  add() { this.change(() => { this.list.push(this.now(`Shot ${this.list.length + 1}`)); this.at = this.list.length - 1; }); },
  replace(i) { this.change(() => { this.list[i] = this.now(this.list[i].name); this.at = i; }); },
  remove(i) { this.change(() => { this.list.splice(i, 1); if (this.at >= i) this.at--; }); },
  move(i, by) {
    if (!this.list[i + by]) return;
    this.change(() => {
      [this.list[i], this.list[i + by]] = [this.list[i + by], this.list[i]];
      if (this.at === i) this.at = i + by; else if (this.at === i + by) this.at = i;
    });
  },
  rename(i, input) {
    const name = input.value.trim();
    if (!name) { input.value = this.list[i].name; return; }
    this.list[i].name = name;
    this.save();
  },
  /** Cut to the time of a shot, and move the camera to it. */
  go(i) {
    const s = this.list[i];
    if (!s) return;
    this.at = i;
    Replay.set({ time: ms(s.time), layout: s.layout, format: s.format, truePositions: s.true_positions, searches: s.searches, legend: s.legend, playing: false });
    Replay.glide({ center: ll(s), zoom: s.zoom });
    this.mark();
  },
  next() { this.go(this.at + 1); },
  previous() { this.go(this.at - 1); },

  mark() { [...$("#shots").children].forEach((li, i) => li.classList.toggle("on", i === this.at)); },
  show() {
    const button = (text, label, onclick, disabled = false) => h("button", { type: "button", "aria-label": label, title: label, onclick, disabled }, text);
    $("#shots").replaceChildren(...this.list.map((s, i) => {
      const n = `shot ${i + 1}`;
      return h("li", {}, button(String(i + 1), `Show ${n}`, () => this.go(i)),
        h("input", { type: "text", value: s.name, maxlength: 80, "aria-label": `Name of ${n}`, onchange: (e) => this.rename(i, e.target), onkeydown: (e) => { if (e.key === "Enter") e.target.blur(); } }),
        h("span", { class: "muted" }, `${dayMonth(ms(s.time))}, ${hhmm(ms(s.time))}`),
        button("↑", `Move ${n} up`, () => this.move(i, -1), i === 0), button("↓", `Move ${n} down`, () => this.move(i, 1), i === this.list.length - 1),
        button("Replace", `Replace ${n} with this picture`, () => this.replace(i)), button("Delete", `Delete ${n}`, () => this.remove(i)));
    }));
    if (this.version === null) $("#shots").append(h("li", {}, h("span", {}, "The shots could not be loaded."), h("button", { type: "button", onclick: () => this.load() }, "Load the shots again")));
    $("#shots").hidden = !$("#shots").childElementCount;
    this.mark();
  },
};

const Keys = {
  toggle: (key) => () => Replay.set({ [key]: !Replay.state[key] }),
  minutes: (n) => Replay.set({ time: Replay.state.time + n * MIN }),
  swap: () => Replay.set({ layout: Replay.state.layout === "both" ? "truth" : "both" }),

  press(e) {
    const el = e.target, typing = el.matches?.("input[type=text], select, textarea");
    if (e.ctrlKey || e.metaKey || e.altKey || typing) return;
    const bare = Replay.state.bare;
    if (e.key === " " && el.matches?.("button, input[type=checkbox], a")) return; // Space presses what has the focus
    const act = {
      " ": this.toggle("playing"), ArrowLeft: () => this.minutes(e.shiftKey ? -60 : -10), ArrowRight: () => this.minutes(e.shiftKey ? 60 : 10),
      PageDown: () => Shots.next(), PageUp: () => Shots.previous(),
      t: this.swap, p: this.toggle("truePositions"), s: this.toggle("searches"), k: this.toggle("legend"), h: this.toggle("bare"), ...(bare ? { Tab: this.swap } : {}),
      ...Object.fromEntries(Object.keys(LAYOUT_NAMES).map((layout, i) => [String(i + 1), () => Replay.set({ layout })])),
    }[e.key.length === 1 ? e.key.toLowerCase() : e.key];
    if (!act) return;
    e.preventDefault();
    if (e.repeat && !e.key.startsWith("Arrow")) return;
    act();
  },

  /** With the controls hidden, the pointer goes away when it has not moved for 2 seconds. */
  pointer() {
    const body = document.body;
    body.classList.remove("no-pointer");
    clearTimeout(this.timer);
    if (Replay.state.bare) this.timer = setTimeout(() => body.classList.add("no-pointer"), 2000);
  },
  start() {
    addEventListener("keydown", (e) => this.press(e));
    addEventListener("pointermove", () => this.pointer());
    // A control that the mouse used gives the keys back to the picture.
    const release = (e) => { if (e.target.matches("button, input[type=checkbox], input[type=range], select")) e.target.blur(); };
    $("#controls").addEventListener("click", (e) => { if (e.detail && !e.target.matches("select")) release(e); });
    $("#controls").addEventListener("change", (e) => { if (e.target.matches("select")) release(e); });
  },
};

Replay.load().catch((e) => {
  $("#fit").hidden = $("#controls").hidden = true;
  $("#message").hidden = false;
  $("#message").replaceChildren(h("p", {}, seat ? e.message : "This address has no player in it. Open the replay from the game."),
    seat && h("p", {}, h("a", { href: `/?seat=${encodeURIComponent(seat)}` }, "Back to the game")));
});
