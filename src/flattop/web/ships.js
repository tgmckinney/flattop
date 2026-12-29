"use strict";
// Ship drawings shared by the fleet view, the ship record and the print cards. Needs common.js.

const Ships = {
  classes: null,

  async load() { Ships.classes ??= await api("/api/ship-classes"); },

  /** Name, length and drawing for a ship. A ship with no class gets the drawing for her type. */
  outline(ship) { return Ships.classes[ship.cls] ?? Ships.classes[ship.type]; },

  svg(tag, attrs = {}, ...kids) {
    const el = document.createElementNS("http://www.w3.org/2000/svg", tag);
    for (const [k, v] of Object.entries(attrs)) if (v != null) el.setAttribute(k, v);
    el.append(...kids.flat().filter((k) => k != null));
    return el;
  },

  height(ship) { // of the drawing above the waterline, in metres
    const ys = [...Ships.outline(ship).outline.matchAll(/,(-?[\d.]+)/g)].map((m) => -m[1]);
    return Math.max(...ys);
  },

  /** Side view. `width` in metres pads the picture so that ships in a set keep one scale. `over` is drawn on top. */
  silhouette(ship, { width = null, height = null, over = [] } = {}) {
    const o = Ships.outline(ship), w = width ?? o.length_m, top = (height ?? Ships.height(ship)) + 1;
    return Ships.svg("svg", { viewBox: `${(o.length_m - w) / 2} ${-top} ${w} ${top}`, role: "img", "aria-label": `Side view of ${ship.name}` },
      Ships.svg("path", { d: o.outline }), ...over);
  },

  /** One box for each point that sinks her. Damage is filled. A thick edge marks the point that closes the flight deck. */
  boxes(ship) {
    const { capacity, deck_out_at } = ship.ratings;
    return h("span", { class: "boxes", role: "img", "aria-label": `Damage ${ship.damage} of ${capacity}` },
      Array.from({ length: capacity }, (_, i) => h("i", { class: `${i < ship.damage ? "hit" : ""} ${i + 1 === deck_out_at ? "deck" : ""}` })));
  },

  deckClosed: (ship) => ship.ratings.deck_out_at != null && !isSunk(ship) && !deckOpen(ship),

  sorted: (ships) => [...ships].sort((a, b) => Ships.outline(b).length_m - Ships.outline(a).length_m),

  /** A task force on the horizon: rows of ships at one scale, longest first. `rowM` is the width of a row in metres. */
  fleet(ships, { href, rowM }) {
    const gap = rowM * 0.02, rows = [];
    let used = Infinity;
    for (const s of Ships.sorted(ships)) {
      const len = Ships.outline(s).length_m;
      if (used + gap + len > rowM) { rows.push([]); used = -gap; }
      rows.at(-1).push(s);
      used += gap + len;
    }
    return h("div", { class: "fleet" }, rows.map((row) => {
      const widths = row.map((s) => (Ships.outline(s).length_m / rowM) * 100);
      const spare = Math.min(8, (100 - widths.reduce((a, b) => a + b, 0)) / row.length); // the last column takes what is left
      const style = `grid-template-columns:${widths.map((w) => `${w.toFixed(2)}%`).join(" ")} 1fr;column-gap:${Math.max(0, spare - 0.05).toFixed(2)}%`;
      return h("div", { class: "horizon", style }, h("div", { class: "sea" }),
        row.map((s, i) => h("a", { class: `ship ${isSunk(s) ? "sunk" : ""}`, href: href(s), style: `grid-column:${i + 1}` },
          Ships.silhouette(s),
          h("span", { class: "tag" }, h("b", {}, s.name),
            isSunk(s) ? h("span", { class: "alert" }, "Sunk") : [h("span", {}, `AA ${s.ratings.aa}, ${s.ratings.speed_kn} knots`), Ships.boxes(s),
              Ships.deckClosed(s) && h("span", { class: "alert" }, "Flight deck closed")]))));
    }));
  },
};
