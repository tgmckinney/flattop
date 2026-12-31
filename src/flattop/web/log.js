"use strict";
// The log, in a box on the map: fixed at the bottom right, or where the player drags it.

const LOG_KEY = "flattop.log", LOG_STEP = 10; // px for one press of an arrow key
const LOG_SUBJECT = { sighting: "foe", surface_contact: "foe", snooper: "foe", search_returned: "search", dawn: "day", dusk: "day",
  strike_launched: "strike", into_wind: "strike", strike_missed: "strike", strike_recovered: "strike", strike_ready: "strike", strike_waiting: "strike", attack: "strike", engagement_pending: "strike", surface_action: "strike" };

const Log = {
  state: (() => {
    const start = { float: false, open: true, at: null };
    try {
      const { float, open, at } = JSON.parse(localStorage.getItem(LOG_KEY)) ?? start;
      return { float: float === true, open: open !== false, at: Array.isArray(at) && at.length === 2 && at.every(Number.isFinite) ? at : null };
    } catch { return start; }
  })(),
  el: null,

  /** The last 40 entries, newest first. One that names something still on the map moves the map there. */
  list() {
    const place = (e) => S.d.contacts.find((c) => c.id === e.refs?.contact)?.estimated_pos ?? S.d.tfs.find((t) => t.id === e.refs?.tf)?.pos;
    if (!S.d.log.length) return h("ul", { class: "log" }, h("li", { class: "day none" }, "Nothing yet."));
    return h("ul", { class: "log" }, S.d.log.slice(-40).reverse().map((e) => {
      const at = !deckRoute() && place(e);
      return h("li", { class: LOG_SUBJECT[e.kind] ?? "own" }, h("time", {}, fmtTime(e.time, false)),
        at ? h("button", { class: "entry", title: "Show it on the map", onclick: () => Column.look(at) }, e.text) : h("span", {}, e.text));
    }));
  },

  set(patch) {
    Object.assign(this.state, patch);
    try { localStorage.setItem(LOG_KEY, JSON.stringify(this.state)); } catch { /* private window: just don't remember */ }
    this.show();
  },

  build() {
    this.el = $("#log");
    this.title = h("div", { class: "title", role: "group", "aria-label": "Log" });
    this.newest = h("span", { class: "newest" });
    this.size = h("button", { onclick: () => this.set({ open: !this.state.open }) });
    this.hold = h("button", { class: "hold", onclick: () => (this.state.float ? this.set({ float: false, at: null }) : this.set({ float: true, at: this.place() })) });
    this.title.append(h("h2", {}, "Log"), this.newest, this.size, this.hold);
    this.body = h("div", { class: "entries" });
    this.el.append(this.title, this.body);
    this.title.addEventListener("pointerdown", (e) => {
      if (!this.state.float || e.target.closest("button")) return;
      const [x, y] = this.place(), move = (v) => this.move(x + v.clientX - e.clientX, y + v.clientY - e.clientY);
      this.title.setPointerCapture(e.pointerId);
      this.title.addEventListener("pointermove", move);
      const end = () => { this.title.removeEventListener("pointermove", move); this.set({}); };
      this.title.addEventListener("lostpointercapture", end, { once: true });
    });
    this.title.addEventListener("keydown", (e) => {
      const by = { ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, -1], ArrowDown: [0, 1] }[e.key];
      if (!by || !this.state.float || e.target !== this.title) return;
      e.preventDefault();
      const [x, y] = this.place();
      this.move(x + by[0] * LOG_STEP, y + by[1] * LOG_STEP);
      this.set({});
    });
    new ResizeObserver(() => this.show()).observe($("#map"));
  },
  /** Where the box is, from the top left of the map. */
  place() {
    const m = $("#map").getBoundingClientRect(), b = this.el.getBoundingClientRect();
    return [b.left - m.left, b.top - m.top];
  },
  /** Put the floating box there, fully inside the map. */
  move(x, y) {
    const m = $("#map"), inside = (v, room) => Math.max(0, Math.min(v, room));
    this.state.at = [inside(x, m.clientWidth - this.el.offsetWidth), inside(y, m.clientHeight - this.el.offsetHeight)];
    Object.assign(this.el.style, { left: `${this.state.at[0]}px`, top: `${this.state.at[1]}px`, right: "auto", bottom: "auto" });
  },

  draw() {
    if (!this.el) this.build();
    const away = !!S.body.setup || !!deckRoute();
    this.el.hidden = away;
    const y = this.body.firstChild?.scrollTop ?? 0;
    this.body.replaceChildren(...(away ? [] : [this.list()]));
    if (away) return;
    this.body.firstChild.scrollTop = y;
    const last = S.d.log.at(-1);
    this.newest.textContent = last ? `${fmtTime(last.time, false)} ${last.text}` : "";
    this.show();
  },
  show() {
    if (!this.el || this.el.hidden) return;
    // A small map has no room for the card and an open log.
    const tight = !Column.narrow.matches && $("#map").clientWidth < 900 && !$("#card").hidden, open = this.state.open && !tight, { float, at } = this.state;
    $("#game").classList.toggle("tight", tight);
    this.el.classList.toggle("shut", !open);
    this.el.classList.toggle("float", float);
    this.size.textContent = open ? "Shrink" : "Open";
    this.size.hidden = tight;
    this.hold.textContent = float ? "Fix" : "Float";
    if (float) this.title.setAttribute("tabindex", 0); else this.title.removeAttribute("tabindex");
    if (float && at) this.move(...at);
    else this.el.removeAttribute("style");
  },
};
