"use strict";
// The forces page: the fleet, one ship's record, print cards and the report. Read-only: orders and results stay on the map page.
// Addresses: # (fleet), #ship/<tf id>/<ship name>.

const REFRESH_MS = 10000;
const NARROW = matchMedia("(max-width: 760px)");
const SIDE_NAME = { allied: "Allied", japan: "Japan" };
const TYPE_NAME = { CV: "carrier", CVL: "light carrier", BB: "battleship", CA: "heavy cruiser", CL: "light cruiser", DD: "destroyer", AP: "transport" };
const F = { body: null, drawn: null };

const link = (...parts) => "#" + parts.map(encodeURIComponent).join("/");
const route = () => location.hash.slice(1).split("/").filter(Boolean).map(decodeURIComponent);
const plural = (n, one, many = `${one}s`) => `${n} ${n === 1 ? one : many}`;
const taskForces = () => (F.body.view ?? F.body.state).task_forces;
const isCarrier = (s) => s.type === "CV" || s.type === "CVL";
const className = (s) => (s.cls && s.type !== "AP" ? `${Ships.outline(s).name}-class ${TYPE_NAME[s.type]}` : Ships.outline(s).name);
const fmtDate = (iso) => { const [y, m, d] = iso.split("-").map(Number); return `${d} ${MONTHS[m - 1]} ${y}`; };

// --- fleet -----------------------------------------------------------------------------------
function groupSection(tf) {
  const afloat = tf.ships.filter((s) => !isSunk(s)), carriers = afloat.filter(isCarrier).length;
  const facts = [`${plural(afloat.length, "ship")} afloat`, carriers && plural(carriers, "carrier"), `total AA ${afloat.reduce((a, s) => a + s.ratings.aa, 0)}`,
    sum(tf.air) > 0 && `aircraft: ${airText(tf.air)}`].filter(Boolean).join(", ");
  return h("section", { class: "group" }, h("div", { class: "group-head" }, h("h2", {}, tf.name), h("p", {}, facts)),
    Ships.fleet(tf.ships, { rowM: NARROW.matches ? 285 : 600, href: (s) => link("ship", tf.id, s.name) }));
}

function fleetView(tfs = taskForces()) {
  const sides = [...new Set(tfs.map((t) => t.side))];
  return sides.flatMap((side) => [sides.length > 1 && h("h1", { class: "side" }, SIDE_NAME[side]), ...tfs.filter((t) => t.side === side).map(groupSection)]);
}

// --- ship record -----------------------------------------------------------------------------
const CAUSE = { bomb: "Bomb", torpedo: "Torpedo", gunfire: "Gunfire", unknown: "Cause not recorded" };
function hitState(ship, hit) {
  if (isSunk(ship)) return "";
  const part = hit.patched > 0 && hit.patched < hit.points ? ` (${hit.patched} of ${hit.points} patched)` : "";
  return (hit.repairable > 0 ? "Can be patched" : hit.patched === hit.points ? "Patched at sea" : "Needs a dockyard") + part;
}

/** Numbered pins, evenly spaced: the game does not record where a hit landed. */
function hitMarkers(ship) {
  const len = Ships.outline(ship).length_m, k = len / 250, top = Ships.height(ship), n = ship.hits.length;
  return ship.hits.map((hit, i) => {
    const x = (len * (i + 1)) / (n + 1), el = Ships.svg("g", { class: `marker ${hit.patched === hit.points ? "patched" : ""}` },
      Ships.svg("line", { x1: x, x2: x, y1: -top - 4 * k, y2: -8 * k, "stroke-width": 0.8 * k }),
      Ships.svg("circle", { cx: x, cy: -top - 8 * k, r: 4.6 * k, "stroke-width": k }),
      Ships.svg("text", { x, y: -top - 5.9 * k, "font-size": 6 * k }, String(i + 1)));
    return el;
  });
}

function outOfAction(s) {
  if (isSunk(s)) return h("p", { class: "big" }, "Sunk");
  if (!s.hits.length) return h("p", {}, "Fit for service.");
  return [h("p", { class: "big" }, plural(s.days_out, "day")),
    h("p", {}, s.back_on ? `Back in service about ${fmtDate(s.back_on)}` : "Counted from the end of the scenario")];
}

function shipView(tf, s) {
  const r = s.ratings, k = Ships.outline(s).length_m / 250, len = Ships.outline(s).length_m;
  const drawing = Ships.silhouette(s, { width: len * 1.02, height: Ships.height(s) + (s.hits.length ? 14 * k : 2), over: hitMarkers(s) });
  if (isSunk(s)) drawing.classList.add("gone");
  const facts = [["AA", r.aa], ["Damage", `${s.damage} of ${r.capacity}`], ["Guns", r.guns || "None"], ["Torpedoes", r.torpedoes || "None"], ["Speed", `${r.speed_kn} kn`],
    ["Radar", s.radar_nm ? `${s.radar_nm} nm` : "None"], r.deck_out_at != null && ["Flight deck", deckOpen(s) ? "Open" : "Closed"]].filter(Boolean);
  return [h("a", { href: "#" }, "All ships"),
    h("div", { class: "record" },
      h("nav", { "aria-label": tf.name }, h("h2", {}, tf.name), Ships.sorted(tf.ships).map((o) => h("a", { href: link("ship", tf.id, o.name), "aria-current": o === s ? "page" : null },
        o.name, (isSunk(o) || o.damage > 0) && h("span", {}, isSunk(o) ? "Sunk" : `${o.damage} of ${o.ratings.capacity}`)))),
      h("article", { class: "plate" }, h("h1", {}, s.name), h("p", {}, [s.hull_no, className(s)].filter(Boolean).join(", ")), drawing,
        h("dl", { class: "facts" }, facts.map(([name, v]) => h("div", {}, h("dt", {}, name), h("dd", {}, v)))),
        h("div", { class: "lower" },
          h("section", {}, h("h2", {}, "Damage history"), s.hits.length
            ? h("table", {}, s.hits.map((hit, i) => h("tr", {}, h("td", {}, i + 1), h("td", {}, hit.time ? fmtTime(hit.time) : "Time not recorded"),
              h("td", {}, `${CAUSE[hit.cause]}, ${plural(hit.points, "point")}`), h("td", {}, hitState(s, hit)))))
            : h("p", {}, "No hits so far.")),
          h("section", {}, h("h2", {}, "Out of action"), outOfAction(s)))))];
}

// --- page ------------------------------------------------------------------------------------
function currentView() {
  const [name, tfId, shipName] = route();
  if (name === "ship") {
    const tf = taskForces().find((t) => t.id === tfId), s = tf?.ships.find((x) => x.name === shipName);
    return s ? shipView(tf, s) : [h("p", {}, "This ship is not in your forces. "), h("a", { href: "#" }, "All ships")];
  }
  return fleetView();
}

function header() {
  $("#clock").textContent = fmtTime((F.body.view ?? F.body.state).time);
  $("#links").replaceChildren(h("a", { href: `./?seat=${encodeURIComponent(seat)}` }, "Map"), h("a", { href: "guide.html" }, "How to play"));
}

/** Redraw only when the data or the address changed. A refresh keeps the scroll position and the focus. */
function render() {
  const key = JSON.stringify([location.hash, NARROW.matches, F.body]);
  if (key === F.drawn?.key) return;
  const moved = location.hash !== F.drawn?.hash, y = scrollY, focused = document.activeElement?.getAttribute("href");
  header();
  $("#view").replaceChildren(...currentView().filter(Boolean));
  F.drawn = { key, hash: location.hash };
  if (moved) scrollTo(0, 0);
  else {
    scrollTo(0, y);
    if (focused) [...document.querySelectorAll("a")].find((a) => a.getAttribute("href") === focused)?.focus({ preventScroll: true });
  }
}

function notice(text) { $("#notice").textContent = text ?? ""; $("#notice").hidden = !text; }

function noSeat() {
  notice(null);
  $("#view").replaceChildren(h("p", {}, "This link has no valid seat."), h("p", {}, h("a", { href: "./" }, "New game")));
}

async function refresh() {
  clearTimeout(refresh.timer);
  try {
    await Ships.load();
    F.body = await api(`/api/seats/${encodeURIComponent(seat)}`);
    notice(null);
    render();
  } catch (err) {
    if (err.status === 404) return noSeat();
    console.warn(err);
    notice("Connection lost. Trying again.");
  }
  if (!document.hidden) refresh.timer = setTimeout(refresh, REFRESH_MS);
}

if (!seat) noSeat();
else {
  addEventListener("hashchange", () => F.body && render());
  addEventListener("focus", refresh);
  document.addEventListener("visibilitychange", () => { if (!document.hidden) refresh(); });
  NARROW.addEventListener("change", () => F.body && render());
  refresh();
}
