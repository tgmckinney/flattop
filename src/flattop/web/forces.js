"use strict";
// The forces page: the fleet, one ship's record, print cards and the report. Read-only: orders and results stay on the map page.
// Addresses: # (fleet), #ship/<tf id>/<ship name>, #print/tf/<tf id>, #print/battle/<engagement id>, #report.

const REFRESH_MS = 10000;
const NARROW = matchMedia("(max-width: 760px)");
const SIDE_NAME = { allied: "Allied", japan: "Japan" };
const TYPE_NAME = { CV: "carrier", CVL: "light carrier", BB: "battleship", CA: "heavy cruiser", CL: "light cruiser", DD: "destroyer", AP: "transport" };
const F = { body: null, sheets: null, report: null, wait: null, drawn: null };

const link = (...parts) => "#" + parts.map(encodeURIComponent).join("/");
const route = () => location.hash.slice(1).split("/").filter(Boolean).map(decodeURIComponent);
const plural = (n, one, many = `${one}s`) => `${n} ${n === 1 ? one : many}`;
const taskForces = () => (F.body.view ?? F.body.state).task_forces;
/** After the scenario ends the report opens both sides' records. */
const knownForces = () => (F.report ? Object.values(F.report.sides).flatMap((s) => s.task_forces) : taskForces());
const className = (s) => (s.cls && s.type !== "AP" ? `${Ships.outline(s).name}-class ${TYPE_NAME[s.type]}` : Ships.outline(s).name);
const fmtDate = (iso) => { const [y, m, d] = iso.split("-").map(Number); return `${d} ${MONTHS[m - 1]} ${y}`; };

// --- fleet -----------------------------------------------------------------------------------
function groupSection(tf) {
  const afloat = tf.ships.filter((s) => !isSunk(s)), carriers = afloat.filter(isCarrier).length;
  const facts = [`${plural(afloat.length, "ship")} afloat`, carriers && plural(carriers, "carrier"), `total AA ${afloat.reduce((a, s) => a + s.ratings.aa, 0)}`,
    sum(aboard(tf)) > 0 && `aircraft aboard: ${airText(aboard(tf))}`].filter(Boolean).join(", ");
  return h("section", { class: "group" }, h("div", { class: "group-head" }, h("h2", {}, tf.name), h("p", {}, facts), afloat.length > 0 && h("a", { class: "button", href: link("print", "tf", tf.id) }, "Print cards")),
    Ships.fleet(tf.ships, { rowM: NARROW.matches ? 285 : 600, href: (s) => link("ship", tf.id, s.name) }));
}

function fleetView(tfs = taskForces()) {
  const sides = [...new Set(tfs.map((t) => t.side))];
  return sides.flatMap((side) => [sides.length > 1 && h("h1", { class: "side" }, SIDE_NAME[side]), ...tfs.filter((t) => t.side === side).map(groupSection)]);
}

// --- ship record -----------------------------------------------------------------------------
const CAUSE = { bomb: "Bomb", torpedo: "Torpedo", gunfire: "Gunfire", fire: "Fire among aircraft", unknown: "Cause not recorded" };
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
          h("section", {}, h("h2", {}, "Out of action"), outOfAction(s)), airGroup(s))))];
}

/** A carrier's air group and what is on her deck now. Orders for it are on the map page. */
function airGroup(s) {
  if (!s.deck || isSunk(s)) return null;
  const d = s.deck, up = d.patrols.reduce((a, p) => a + sum(p.aircraft), 0), landed = onDeck(d) - sum(d.strike?.up);
  const rows = [["Aboard", airText(aboardShip(d))], ["Strike on deck", airText(d.strike?.up)], ["Armed or arming below", armedBelow(d) || "None"], ["Just landed", landed || "None"], ["Patrol in the air", up || "None"]];
  return h("section", {}, h("h2", {}, "Aircraft"), h("table", {}, rows.map(([k, v]) => h("tr", {}, h("td", {}, k), h("td", {}, v)))), dangerText(s, d).map((t) => h("p", { class: "alert" }, t)));
}

// --- print cards -----------------------------------------------------------------------------
const CARD_M = 275; // width of every drawing in metres: one scale for all cards

function card(s, side, caught) {
  const r = s.ratings, d = s.deck;
  const aboard = caught ? caughtText(caught) : d && (dangerText(s, d).join(" ") || "No planes on deck, none armed");
  return h("article", { class: `card ${side}` },
    h("header", {}, h("h3", {}, s.name), h("span", {}, s.hull_no)), h("p", {}, className(s)),
    Ships.silhouette(s, { width: CARD_M }),
    h("dl", {}, [["AA", r.aa], ["Guns", r.guns], ["Torpedoes", r.torpedoes], ["Speed", r.speed_kn]].map(([k, v]) => h("div", {}, h("dt", {}, k), h("dd", {}, v)))),
    aboard && h("p", { class: "caught" }, aboard),
    h("footer", {}, Ships.boxes(s), h("span", {}, `${plural(r.capacity, "point")} ${r.capacity === 1 ? "sinks" : "sink"} her`)));
}
const cards = (ships, side, caught = []) => h("div", { class: "cards" }, Ships.sorted(ships.filter((s) => !isSunk(s))).map((s) => card(s, side, caught.find((c) => c.ship === s.name))));
const printBar = () => h("p", { class: "bar" }, h("a", { href: "#" }, "All ships"), h("button", { class: "button", onclick: () => print() }, "Print"));
const legend = () => h("p", { class: "legend" }, "Cross off one box for each point of damage. The box with a thick edge closes the flight deck.");

function battleSheet({ engagement: e, doctrine, points_per_hit: points, caught }) {
  const types = (F.body.view ?? F.body.state).aircraft_types;
  const list = (air) => { const l = Object.entries(air).filter(([, n]) => n > 0); return l.length ? h("ul", {}, l.map(([k, n]) => h("li", {}, `${n} × ${types[k].name}`))) : h("p", {}, "None"); };
  const row = (k, ...v) => h("div", {}, h("dt", {}, k), h("dd", {}, v));
  const surface = e.kind === "surface", sides = surface ? Object.keys(e.ships).sort() : [e.attacker_side === "allied" ? "japan" : "allied"];
  const ships = surface ? e.ships : { [sides[0]]: e.ships };
  return [h("section", { class: "brief" }, h("h1", {}, surface ? `Surface action ${e.id}` : `Air attack ${e.id}`),
      h("dl", {}, row("Time", `${fmtTime(e.time)}, ${e.daylight ? "day" : "night"}`), row("Position", fmtPos(e.pos)),
        surface ? [row("Surprised", e.surprised.length ? `${e.surprised.map((s) => SIDE_NAME[s]).join(", ")} (no fire in the first round)` : "Neither side"),
          sides.map((s) => row(`${SIDE_NAME[s]} torpedo factor`, doctrine[s].torpedo_factor))]
          : [row("Attacker", SIDE_NAME[e.attacker_side]), row("Attacking aircraft", list(e.attackers)), row("Defending CAP", list(e.defender_cap)),
            row("Total AA of the target group", e.ships.filter((s) => !isSunk(s)).reduce((a, s) => a + s.ratings.aa, 0))]),
      h("p", {}, Object.entries(points).map(([c, n]) => `${CAUSE[c]} hit: ${plural(n, "point")}.`).join(" ")), legend(), h("p", {}, "Enter the result on the map page: damage points for each ship, by cause.", caught.length > 0 && " Enter the hits as you rolled them: the game adds the fire damage to carriers.")),
    ...sides.map((s) => h("section", { class: "deal" }, h("h2", {}, SIDE_NAME[s]), cards(ships[s], s, caught)))];
}

function printView(kind, id) {
  if (kind === "tf") {
    const tf = knownForces().find((t) => t.id === id);
    return tf ? [printBar(), h("section", { class: "deal" }, h("h2", {}, tf.name), cards(tf.ships, tf.side))] : null;
  }
  if (!F.body.status.can_resolve) return [printBar(), h("p", {}, "Only the umpire or a solo player can print this battle.")];
  if (!F.sheets) return [h("p", {}, "Loading the battle.")];
  const sheet = F.sheets.find((x) => x.engagement.id === id);
  return sheet ? [printBar(), ...battleSheet(sheet)] : [h("p", {}, "This battle has a result already."), h("a", { href: "#" }, "All ships")];
}

// --- after the battle ------------------------------------------------------------------------
function lossList(side) {
  const ships = side.task_forces.flatMap((tf) => tf.ships.map((s) => ({ tf, s })));
  const order = (a, b) => isCarrier(b.s) - isCarrier(a.s) || b.s.days_out - a.s.days_out;
  const sunk = ships.filter(({ s }) => isSunk(s)).sort(order), hurt = ships.filter(({ s }) => !isSunk(s) && s.hits.length).sort(order);
  const name = ({ tf, s }) => h("td", {}, h("a", { href: link("ship", tf.id, s.name) }, s.name), ` ${TYPE_NAME[s.type]}`);
  const air = Object.entries(side.aircraft_lost);
  return [h("h3", {}, "Ships"), sunk.length + hurt.length ? h("table", {},
      sunk.map((x) => h("tr", {}, name(x), h("td", { class: "alert" }, "Sunk"), h("td", {}, ""))),
      hurt.map((x) => h("tr", {}, name(x), h("td", {}, `${plural(x.s.days_out, "day")} out`),
        h("td", {}, x.s.back_on ? `back about ${fmtDate(x.s.back_on)}` : "from the end of the scenario")))) : h("p", {}, "No ships lost or damaged."),
    h("h3", {}, "Aircraft"), h("p", {}, air.length ? `${air.reduce((a, [, n]) => a + n, 0)} lost: ${air.map(([k, n]) => `${n} ${k}`).join(", ")}` : "No aircraft lost.")];
}

/** Stepped lines of carriers fit for service, one per side. Hover or use the arrow keys to read a week. */
function carrierChart(report) {
  const sides = Object.entries(report.sides), all = sides[0][1].carriers_by_week.length;
  const steady = Math.max(...sides.map(([, s]) => s.carriers_by_week.findIndex((n, i, a) => a.slice(i).every((m) => m === n))));
  const weeks = Math.min(all, Math.max(4, steady + 2)), max = Math.max(1, ...sides.map(([, s]) => s.carriers));
  const small = NARROW.matches, W = small ? 360 : 720, H = 230, L = small ? 22 : 34, R = small ? 52 : 74, T = 14, B = 34, x = (w) => L + ((W - L - R) * w) / weeks, y = (n) => T + (H - T - B) * (1 - n / max);
  const day = (w) => { const d = new Date(`${report.end.slice(0, 10)}T00:00:00Z`); d.setUTCDate(d.getUTCDate() + 7 * w); return `${d.getUTCDate()} ${MONTHS[d.getUTCMonth()]}`; };
  const t = (tx, ty, text, anchor = "middle") => Ships.svg("text", { x: tx, y: ty, "text-anchor": anchor }, text);
  const every = Math.ceil(weeks / (small ? 3 : 6)), nudge = (i) => (i ? 1.5 : -1.5); // equal counts stay visible side by side
  const lastSame = sides[0][1].carriers_by_week[weeks - 1] === sides[1][1].carriers_by_week[weeks - 1];
  const cross = Ships.svg("line", { class: "cross", y1: T, y2: H - B, visibility: "hidden" });
  const chart = Ships.svg("svg", { viewBox: `0 0 ${W} ${H}`, role: "img", tabindex: 0, "aria-label": "Carriers fit for service each week after the battle. The table below has the numbers." },
    Array.from({ length: max + 1 }, (_, n) => [Ships.svg("line", { class: "grid", x1: L, x2: W - R, y1: y(n), y2: y(n) }), t(L - 10, y(n) + 5, String(n), "end")]).flat(),
    Array.from({ length: weeks }, (_, w) => w).filter((w) => w % every === 0).map((w) => t(x(w), H - 10, day(w), w ? "middle" : "start")), cross,
    sides.map(([side, s], i) => Ships.svg("path", { class: `line ${side}`, d: s.carriers_by_week.slice(0, weeks).map((n, w) => `${w ? "L" : "M"}${x(w)},${y(n) + nudge(i)}L${x(w + 1)},${y(n) + nudge(i)}`).join("") })),
    sides.map(([side, s], i) => t(W - R + 8, y(s.carriers_by_week[weeks - 1]) + 5 + (lastSame ? (i ? 9 : -9) : 0), SIDE_NAME[side], "start")));
  const idle = "Point at the chart to read a week.", read = h("p", { class: "readout", "aria-live": "polite" }, idle);
  let at = null;
  const show = (w) => {
    at = w;
    cross.setAttribute("visibility", w == null ? "hidden" : "visible");
    if (w == null) { read.textContent = idle; return; }
    for (const a of ["x1", "x2"]) cross.setAttribute(a, x(w + 0.5));
    read.textContent = `Week from ${day(w)}: ${sides.map(([side, s]) => `${SIDE_NAME[side]} ${s.carriers_by_week[w]} of ${s.carriers}`).join(", ")}`;
  };
  chart.addEventListener("pointermove", (e) => { const b = chart.getBoundingClientRect(); show(Math.max(0, Math.min(weeks - 1, Math.floor((((e.clientX - b.left) / b.width) * W - L) / ((W - L - R) / weeks))))); });
  chart.addEventListener("pointerleave", () => show(null));
  chart.addEventListener("blur", () => show(null));
  chart.addEventListener("keydown", (e) => {
    const step = { ArrowRight: 1, ArrowLeft: -1 }[e.key];
    if (step) { e.preventDefault(); show(at == null ? 0 : Math.max(0, Math.min(weeks - 1, at + step))); }
  });
  return h("figure", { class: "chart" }, h("figcaption", {}, h("h2", {}, "Carriers fit for service"),
      h("p", { class: "legend" }, sides.map(([side]) => h("span", {}, h("i", { class: side }), SIDE_NAME[side])))), chart, read,
    h("details", {}, h("summary", {}, "Show the numbers"), h("table", {}, h("tr", {}, h("th", {}, "Week from"), sides.map(([side]) => h("th", {}, SIDE_NAME[side]))),
      Array.from({ length: weeks }, (_, w) => h("tr", {}, h("td", {}, day(w)), sides.map(([, s]) => h("td", {}, s.carriers_by_week[w])))))));
}

const POINT_ROWS = { head_start: "Head start", landing: "Loads put ashore", sunk: "Enemy ships sunk", damaged: "Enemy ships under repair", aircraft: "Enemy aircraft lost", total: "Total" };
/** The winner, and where the points came from. Only a game that keeps score has them. */
function scoreView(score) {
  if (!score) return [];
  const sides = Object.entries(score.sides), best = Math.max(...sides.map(([, p]) => p.total - p.head_start));
  const why = best < 50 ? `Neither side scored 50 points${sides.some(([, p]) => p.head_start) ? " in the battle" : ""}.` : score.winner ? "" : "Both sides have the same number of points.";
  return [h("section", { class: "score" },
    h("h2", { class: score.winner ?? "" }, score.winner ? `${score.winner === "japan" ? "Japan wins" : "The Allies win"}` : "A draw"), why && h("p", {}, why),
    h("table", {}, h("tr", {}, h("th", {}, "Points"), sides.map(([side]) => h("th", {}, SIDE_NAME[side]))),
      Object.entries(POINT_ROWS).filter(([k]) => k !== "head_start" || sides.some(([, p]) => p[k])).map(([k, label]) => h("tr", { class: k }, h("td", {}, label), sides.map(([, p]) => h("td", {}, p[k]))))))];
}

/** Open play: the real target, and what each side bought. */
function openView(open) {
  if (!open) return [];
  return [h("section", { class: "open-play" }, h("h2", {}, `Target: ${open.objective}`),
    h("p", {}, `${SIDE_NAME[open.attacker]} attacked. The possible targets were ${open.targets.map((t) => t.name).join(", ")}.`),
    Object.entries(open.extras).map(([side, names]) => h("p", {}, h("b", { class: side }, `${SIDE_NAME[side]} bought: `), names.join("; ") || "no extras", ".")))];
}

function reportView() {
  if (!F.report) return [h("h1", { class: "side" }, "After the battle"), h("p", {}, F.wait ?? "Loading the report."), h("a", { href: "#" }, "All ships")];
  const sides = Object.entries(F.report.sides), weeks = sides[0][1].carriers_by_week.length;
  return [h("h1", { class: "side" }, "After the battle"), ...scoreView(F.report.score), ...openView(F.report.open),
    h("div", { class: "sides" }, sides.map(([side, s]) => h("section", { class: `loss ${side}` }, h("h2", {}, SIDE_NAME[side]),
      h("p", {}, h("b", {}, plural(s.carrier_weeks_lost, "carrier-week")), ` lost over ${weeks} weeks`),
      s.loads != null && h("p", {}, `${plural(s.loads, "load")} put ashore.`), lossList(s)))),
    carrierChart(F.report),
    h("p", { class: "note" }, `A carrier-week is one carrier out of action for one week. A sunk carrier counts all ${weeks}. Return dates are estimates.`),
    ...fleetView(knownForces())];
}

// --- page ------------------------------------------------------------------------------------
function currentView() {
  if (F.body.setup) return [h("h1", { class: "side" }, "Forces"), h("p", {}, "The game waits for setup. This page shows your forces when both players are ready."), h("a", { href: `./?seat=${encodeURIComponent(seat)}` }, "Go to the setup")];
  const [name, tfId, shipName] = route();
  if (name === "ship") {
    const tf = knownForces().find((t) => t.id === tfId), s = tf?.ships.find((x) => x.name === shipName);
    return s ? shipView(tf, s) : [h("p", {}, "This ship is not in your forces. "), h("a", { href: "#" }, "All ships")];
  }
  if (name === "print") return printView(tfId, shipName) ?? fleetView();
  if (name === "report") return reportView();
  return fleetView();
}

function header() {
  $("#clock").textContent = F.body.setup ? "" : fmtTime((F.body.view ?? F.body.state).time);
  $("#links").replaceChildren(...[h("a", { href: `./?seat=${encodeURIComponent(seat)}` }, "Map"),
    F.report && h("a", { href: "#report" }, "After the battle"), h("a", { href: "guide.html" }, "How to play")].filter(Boolean));
}

/** Redraw only when the data or the address changed. A refresh keeps the scroll position and the focus. */
function render() {
  const key = JSON.stringify([location.hash, NARROW.matches, F.body, F.sheets, F.report, F.wait]);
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
  F.drawn = null;
  notice(null);
  $("#view").replaceChildren(h("p", {}, "This link has no valid seat."), h("p", {}, h("a", { href: "./" }, "New game")));
}

/** Get everything the current address needs. Nothing on the page changes until all of it has arrived. */
async function load() {
  const base = `/api/seats/${encodeURIComponent(seat)}`, [view, kind] = route();
  await Ships.load();
  const got = { body: await api(base), sheets: null, report: null, wait: null };
  const st = got.body.status;
  if (!st) return got; // the game waits for setup
  if (view === "print" && kind === "battle" && st.can_resolve) got.sheets = await api(`${base}/engagements`);
  if (view === "report" || (st.finished && !st.awaiting_umpire)) {
    try { got.report = await api(`${base}/report`); }
    catch (err) { if (err.status !== 409) throw err; got.wait = err.message; }
  }
  return got;
}

async function refresh() {
  clearTimeout(refresh.timer);
  const turn = refresh.turn = (refresh.turn ?? 0) + 1; // only the newest request may draw
  let got = null, error = null;
  try { got = await load(); } catch (err) { error = err; }
  if (turn !== refresh.turn) return;
  if (!document.hidden && error?.status !== 404) refresh.timer = setTimeout(refresh, REFRESH_MS);
  if (error?.status === 404) return noSeat();
  if (error) { console.warn(error); return notice("Connection lost. Trying again."); }
  Object.assign(F, got);
  notice(null);
  render();
}

if (!seat) noSeat();
else {
  addEventListener("hashchange", () => {
    if (F.body) render();
    if (route()[1] === "battle" || route()[0] === "report") refresh();
  });
  addEventListener("focus", refresh);
  document.addEventListener("visibilitychange", () => { if (!document.hidden) refresh(); });
  NARROW.addEventListener("change", () => F.body && render());
  refresh();
}
