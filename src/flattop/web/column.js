"use strict";
// The column beside the map, and the card of the selected force. Each part is a function that returns an element or
// null. A layout only puts the parts in order.

/** One part of the column. The color says what it is about; so does the title. */
const part = (subject, title, note, ...kids) => h("section", { class: `part ${subject}` }, h("h2", {}, title, note && h("span", {}, note)), h("div", { class: "in" }, kids));
const capital = (s) => s[0].toUpperCase() + s.slice(1);
/** The first `n` of a list, and a button for the rest. */
function firstOf(n, items, what) {
  const all = Column.all.has(what) || items.length <= n + 1;
  return [all ? items : items.slice(0, n), !all && h("button", { class: "more", onclick: () => { Column.all.add(what); render(); } }, `Show all ${items.length} ${what}`)];
}

const weatherOver = (p) => S.d.weather.filter((w) => dist(w.centre, p) <= w.radius_nm);
const COMPASS = ["north", "north-east", "east", "south-east", "south", "south-west", "west", "north-west"];

const LAYOUT_KEY = "flattop.layout";
const LAYOUTS = { situation: "Situation", sections: "Color sections", tabs: "Tabs" };

const Column = {
  narrow: matchMedia("(max-width: 760px)"), // the map is on top, and the card and the log stand below it
  layout: (() => { try { const x = localStorage.getItem(LAYOUT_KEY); return x in LAYOUTS ? x : "situation"; } catch { return "situation"; } })(),
  tab: "forces",
  seen: {}, // by tab: what it held when the player last had it open
  all: new Set(), // the lists that the player opened in full
  battles: new Map(), // by engagement: { key, el }, its form for a tabletop result
  place: 0, // how far the card is scrolled

  parts: {
    /** The forms for tabletop results. Each is built once, so that a new drawing does not clear it. */
    battle() {
      const st = S.body.status, B = Column.battles;
      if (!st.can_resolve || !st.awaiting_umpire) { B.clear(); return null; }
      const ids = S.sheets.map((s) => s.engagement.id);
      for (const id of B.keys()) if (!ids.includes(id)) B.delete(id);
      for (const s of S.sheets) {
        const id = s.engagement.id, key = JSON.stringify(s), old = B.get(id);
        if (old?.key === key) continue;
        const el = battleForm(s);
        // The sheet changed, for example because another battle hit the same ship: keep the numbers typed.
        if (old) for (const x of el.querySelectorAll("[aria-label]:is(input, select)")) {
          const was = old.el.querySelector(`[aria-label="${CSS.escape(x.getAttribute("aria-label"))}"]`);
          if (was) x.value = was.value;
        }
        B.set(id, { key, el });
      }
      return h("section", {}, h("h2", {}, "Battle awaiting result"), ids.map((id) => B.get(id).el));
    },
    umpire: () => (S.body.status.role === "umpire" ? umpirePanel() : null),
    contacts(n = 3) {
      const age = (c) => c.age_minutes ?? (Date.parse(S.d.time) - Date.parse(c.reported_at)) / 60e3;
      const ago = (n) => (n < 10 ? "Just seen" : n < 120 ? `${Math.round(n)} min old` : `${Math.round(n / 60)} h old`);
      const cs = [...S.d.contacts].sort((a, b) => age(a) - age(b));
      const row = (c) => h("li", { class: "contact-row" },
        h("button", { class: "plain", title: "Show it on the map", onclick: () => Column.look(c.estimated_pos) }, c.description),
        h("span", { class: "age" }, ago(age(c))),
        h("span", { class: "sub" }, c.reported_speed_kn >= 1 ? `${capital(COMPASS[Math.round(c.reported_course / 45) % 8])} at ${Math.round(c.reported_speed_kn)} kn` : "Stopped",
          `, give or take ${Math.round(c.uncertainty_nm)} nm`, c.near && `, ${c.near}`, c.target_id && ` (${c.target_id})`),
        S.d.side ? h("button", { class: `aim ${Strike.at?.form?.target === c.id ? "active" : ""}`, disabled: S.body.status.finished, onclick: () => targetContact(c.id) }, `Target ${c.id}`)
          : h("b", { class: enemyOf(c.side) }, c.id));
      return part("foe", S.d.side ? "Enemy contacts" : "Contacts of both sides", cs.length || null,
        cs.length ? h("ul", { class: "plain-list" }, firstOf(n, cs.map(row), "contacts")) : h("div", { class: "muted small" }, "None. Send searches out at dawn."));
    },
    coming(n = 6) {
      const es = Upcoming.events();
      const row = (e) => h("li", { class: `event ${e.subject} ${e.sent ? "" : "draft"} ${e.strike && S.d.side ? "click" : ""}`, onclick: () => e.strike && S.d.side && Strike.openId(e.strike) }, h("time", {}, e.at ? fmtTime(e.at, false) : "Now"),
        h("span", {}, !S.d.side && e.side && h("b", { class: e.side }, e.side === "japan" ? "Japan: " : "Allies: "), e.strike && S.d.side ? h("button", { class: "plain-link", title: "Open the strike card" }, e.text) : e.text, " ", h("small", {}, e.detail), !e.sent && h("small", { class: "mark" }, " Not sent")));
      return part("strike", "Coming up", null, es.length ? h("ul", { class: "plain-list" }, firstOf(n, es.map(row), "events")) : h("div", { class: "muted small" }, "Nothing before the end."));
    },
    /** `inline`: the selected force opens in its place in the list. */
    forces(inline = false) {
      const own = units().filter(mine);
      if (!own.length) return null;
      return part("own", "Your forces", own.length, own.map((u) => {
        const { text, urgent } = forceState(u), open = S.selected === u.id;
        return h("div", { class: "force" },
          h("button", { class: "force-row", "data-id": u.id, "aria-expanded": String(open), onclick: () => { select(u.id); if (S.selected) Column.look(u.pos); } },
            h("i", { class: `${isTf(u) ? "dia" : "sq"} ${u.side}` }), h("span", {}, u.name), h("span", { class: `state ${urgent ? "urgent" : ""}` }, text)),
          inline && open && h("div", { class: "det" }, unitPanel(u)));
      }));
    },
    targets() {
      if (!S.d.targets.length) return null;
      return part("foe", "Possible targets", null,
        h("div", { class: "small" }, S.d.objective ? `${S.d.side ? "Your objective" : "The objective"}: ${S.d.objective}` : `${S.d.attacker === "japan" ? "Japan" : "The Allies"} will land at one of these places.`),
        h("ul", { class: "list" }, S.d.targets.map((t) => h("li", { class: "click", onclick: () => Column.look(t.pos) }, h("span", { class: "target-dot" }, "◎"), h("span", {}, t.name), h("span", { class: "muted small" }, Setup.worth(t))))));
    },
    weather() {
      const under = (w) => units().filter((u) => (!S.d.side || mine(u)) && dist(w.centre, u.pos) <= w.radius_nm).map((u) => u.name);
      const w = S.d.wind, wind = w && h("div", { class: "small" }, `Wind from the ${Wind.name(w.from_deg)}. It can change at ${fmtTime(w.next_change, false)}.`);
      if (!S.d.weather.length) return part("wx", "Weather", null, wind, h("div", { class: "muted small" }, "Clear skies."));
      return part("wx", "Weather", S.d.weather.length, wind,
        h("ul", { class: "plain-list" }, S.d.weather.map((w) => h("li", { class: "front" },
          h("button", { class: "plain", title: "Show it on the map", onclick: () => Column.look(w.centre) }, w.name),
          h("span", { class: "sub" }, [under(w).length && `Over ${under(w).join(", ")}`, w.drift_kn ? `Moves ${COMPASS[Math.round(w.drift_deg / 45) % 8]} at ${w.drift_kn} kn` : "Stays in place", w.end && `Clears ${fmtTime(w.end)}`].filter(Boolean).join(". "), ".")))),
        h("div", { class: "muted small" }, "Groups under cloud are hard to find from the air, and strikes must come close to find them."));
    },
    score: () => S.d.keepScore && S.d.side && h("div", { class: "muted small score-note" }, `This game keeps score.${headStarts()}`),
    dock() {
      if (S.d.side) return ordersPanel();
      const st = S.body.status, blocked = st.awaiting_umpire || st.finished;
      return h("section", {}, h("div", { class: "row" },
        h("button", { class: "primary", disabled: blocked, onclick: () => force("phase") }, "Advance one phase now"),
        h("button", { disabled: blocked, onclick: () => force("run") }, "Run")));
    },
  },

  draw() {
    const P = this.parts, scroll = $("#scroll"), y = scroll.scrollTop;
    const u = S.selected && !S.body.setup && unit(S.selected), open = u && mine(u) ? u : null;
    const layout = S.body.setup ? "setup" : S.d.side ? this.layout : "umpire";
    const show = {
      setup: () => Setup.page(S.body.setup),
      umpire: () => [P.battle(), P.umpire(), P.coming(), P.contacts(), P.targets(), P.weather()],
      situation: () => [P.battle(), P.contacts(), P.coming(), P.forces(), P.targets(), P.weather(), P.score()],
      sections: () => [P.battle(), P.contacts(), P.coming(), P.forces(true), P.targets(), P.weather(), P.score()],
      tabs: () => [P.battle(), ...{ forces: () => [P.forces(true), P.score()], enemy: () => [P.contacts(Infinity), P.targets()], air: () => [P.coming(Infinity)], weather: () => [P.weather()] }[this.tab]()],
    }[layout]();
    this.header(layout);
    this.tabs(layout === "tabs");
    scroll.replaceChildren(...show.filter(Boolean));
    $("#dock").replaceChildren(...(S.body.setup ? [] : [P.dock()]));
    scroll.scrollTop = y;
    if (Strike.at && S.d.side) this.strike(); else this.card(layout === "situation" ? open : null);
    Log.draw();
  },

  set(layout) {
    this.layout = layout;
    try { localStorage.setItem(LAYOUT_KEY, layout); } catch { /* private window: just don't remember */ }
    render();
  },
  header(layout) {
    const pick = $("#layout-pick"), sel = $("select", pick);
    pick.hidden = !(layout in LAYOUTS);
    $("#feedback-open").hidden = layout === "setup";
    if (!sel.options.length) {
      sel.append(...Object.entries(LAYOUTS).map(([k, t]) => h("option", { value: k }, t)));
      sel.addEventListener("change", () => this.set(sel.value));
    }
    sel.value = this.layout;
  },

  /** The tabs, each with a count, and a dot when it holds something that the player has not seen. */
  tabs(on) {
    const bar = $("#tabs"), now = Date.parse(S.d.time);
    bar.hidden = !on;
    if (!on) return bar.replaceChildren();
    const own = units().filter(mine);
    const all = {
      forces: ["Forces", "own", own.length, own.map((u) => [u.id, forceState(u)]).filter(([, s]) => s.urgent).map(([id, s]) => `${id} ${s.text}`)],
      enemy: ["Enemy", "foe", S.d.contacts.length, S.d.contacts.map((c) => `${c.id} ${now - c.age_minutes * 60e3}`)],
      air: ["In the air", "strike", S.d.strikes.length + S.d.searches.length, [...S.d.strikes, ...S.d.searches].map((m) => m.id)],
      weather: ["Weather", "wx", S.d.weather.length, S.d.weather.map((w) => w.name)],
    };
    const keys = Object.keys(all);
    const go = (k) => { this.tab = k; $("#scroll").scrollTop = 0; render(); $(`[data-tab=${k}]`, bar).focus(); };
    const step = (e) => {
      const by = { ArrowRight: 1, ArrowLeft: -1 }[e.key];
      if (by) { e.preventDefault(); go(keys[(keys.indexOf(this.tab) + by + keys.length) % keys.length]); }
    };
    bar.replaceChildren(...keys.map((k) => {
      const [name, subject, n, held] = all[k], open = k === this.tab;
      if (open || !this.seen[k]) this.seen[k] = held;
      const news = held.some((x) => !this.seen[k].includes(x));
      return h("button", { role: "tab", class: `tab ${subject}`, "data-tab": k, "aria-selected": String(open), "aria-controls": "scroll", tabindex: open ? 0 : -1, onclick: () => go(k), onkeydown: step },
        `${name} ${n}`, news && h("i", { class: "dot" }), news && h("span", { class: "unseen" }, " new"));
    }));
  },

  clear() { for (const id of ["#card", "#tabs", "#scroll", "#dock"]) $(id).replaceChildren(); Log.draw(); },

  /** Move the map to a place, clear of the card. */
  look(pos) {
    const card = $("#card"), over = card.hidden || this.narrow.matches ? 0 : card.offsetLeft + card.offsetWidth;
    map.easeTo({ center: ll(pos), offset: [over / 2, 0] });
  },

  /** The card of the selected force. While the player picks a point, only its title stays. */
  card(u) {
    const card = $("#card");
    if (card.dataset.id !== u?.id) this.place = 0;
    else if (!card.classList.contains("small")) this.place = $(".body", card)?.scrollTop ?? this.place; // a small card has no place
    card.hidden = !u;
    card.classList.remove("strike");
    card.dataset.id = u?.id ?? "";
    card.classList.toggle("small", !!S.picking);
    if (!u) return card.replaceChildren();
    card.replaceChildren(
      h("div", { class: "title" }, h("i", { class: `${isTf(u) ? "dia" : "sq"} ${u.side}` }), h("h3", {}, u.name),
        S.picking ? h("button", { class: "active", onclick: () => pickOnMap(S.picking) }, "Click the map…") : h("span", { class: "muted small" }, forceState(u).text),
        h("button", { class: "x", "aria-label": "Close", onclick: () => this.close() }, "✕")),
      h("div", { class: "body" }, unitPanel(u)));
    $(".body", card).scrollTop = this.place;
  },
  /** The strike card takes the place of the force card, in every layout. */
  strike() {
    const card = $("#card"), id = Strike.at.id ?? "new";
    this.place = card.dataset.id !== id ? 0 : card.classList.contains("small") ? this.place : $(".body", card)?.scrollTop ?? 0;
    card.hidden = false;
    card.dataset.id = id;
    card.className = `strike ${S.picking ? "small" : ""}`;
    card.replaceChildren(...Strike.panel());
    $(".body", card).scrollTop = this.place;
  },
  close() {
    if (Strike.at) return Strike.close();
    const id = S.selected;
    select(id);
    document.querySelector(`.force-row[data-id="${CSS.escape(id)}"]`)?.focus();
  },
};

addEventListener("keydown", (e) => {
  if (e.key !== "Escape" || !S.d || S.body.setup || deckRoute() || document.querySelector("dialog[open]")) return;
  if (S.picking) { stopPicking(); render(); }
  else if (!$("#card").hidden) Column.close();
});

/** The selected force and its orders. Its name stands above, in the card or in the list. */
function unitPanel(u) {
  const sec = h("section", {}, h("div", { class: "muted small" }, fmtPos(u.pos)));
  if (isTf(u) && u.ships.every(isSunk)) return [h("section", {}, "All ships of this force have sunk.")];
  if (isTf(u)) {
    sec.append(h("div", { class: "small ships" }, u.ships.map((s, i) => [i ? ", " : "",
      h("span", { class: s.damage ? "hit" : "", title: s.damage ? (isSunk(s) ? "sunk" : `damage ${s.damage}`) : "" },
        `${s.name} ${s.type}${s.damage ? (isSunk(s) ? " (sunk)" : ` (dmg ${s.damage})`) : ""}`)])));
    const draftMove = S.draft.moves.find((o) => o.tf_id === u.id);
    sec.append(h("div", { class: "row" }, "Speed", h("input", { id: "speed", "aria-label": "Speed", type: "number", min: 0, max: 32, value: S.form.speed ?? draftMove?.speed_kn ?? u.speed_kn,
      oninput: (e) => { S.form.speed = e.target.value; }, // the panel is drawn again before the click on the map
      onchange: (e) => { if (draftMove?.waypoint && e.target.value !== "" && e.target.checkValidity()) { draftMove.speed_kn = +e.target.value; render(); } } }), "kn",
      h("button", { class: S.picking === "move" ? "active" : "", onclick: () => pickOnMap("move") },
        S.picking === "move" ? "Click the map…" : "Set waypoint"),
      h("button", { onclick: () => { S.draft.moves = S.draft.moves.filter((o) => o.tf_id !== u.id).concat({ tf_id: u.id, waypoint: null, speed_kn: 0 }); S.form.speed = null; render(); } }, "Stop")));
    sec.append(h("div", { class: "muted small" }, courseText(u)));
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
      h("button", { disabled: blocked, onclick: () => submit("run"), title: "Run until a sighting, attack, dawn or dusk" }, "Run until something happens")));
}
const phaseMinutes = () => S.body.status.phase_minutes ?? 60;

function umpirePanel() {
  const st = S.body.status;
  const points = S.body.score && Object.entries(S.body.score.sides).map(([side, p]) => `${side === "japan" ? "Japan" : "Allies"} ${p.total}`).join(", ");
  return h("section", {}, h("h2", {}, "Umpire"), points && h("div", { class: "small" }, `Points now: ${points}`),
    h("div", { class: "small" }, `Submitted: ${st.submitted.join(", ") || "nobody yet"}`),
    h("ul", { class: "list small" }, units().map((u) => h("li", { class: "click", onclick: () => Column.look(u.pos) },
      h("span", { class: u.side }, isTf(u) ? "◆" : "■"), u.name, h("span", { class: "muted" }, airText(aboard(u)))))));
}

/** The form for the result of one battle. */
function battleForm({ engagement: e, sheet_md, points_per_hit: points, caught }) {
  if (e.kind === "surface") return h("div", {}, surfaceForm(e, sheet_md, points));
  const boxes = (what, planes) => Object.fromEntries(Object.entries(planes).map(([k, n]) => [k, h("input", { type: "number", min: 0, max: n, value: 0, "aria-label": `${what}, ${k}` })]));
  const att = boxes("Attackers lost", e.attackers), cap = boxes("CAP lost", e.defender_cap);
  const ships = hitInputs(e.ships, points, caught);
  const group = (title, inputs) => h("div", {}, h("div", { class: "muted small" }, title),
    h("div", { class: "row" }, Object.entries(inputs).map(([k, el]) => h("label", { class: "small" }, `${k} `, el))));
  const vals = (o) => Object.fromEntries(Object.entries(o).map(([k, el]) => [k, +el.value]).filter(([, n]) => n > 0));
  return h("div", {}, h("pre", {}, sheet_md), printLink(e), group("Attackers lost", att), group("CAP lost", cap), h("div", {}, h("div", { class: "muted small" }, "Damage points to ships, by cause. Enter the hits as you rolled them: the game adds the fire damage."), ships.el),
    h("button", { class: "primary", onclick: async () => {
      try {
        S.body = await post(`/api/seats/${seat}/engagements/${e.id}`, { attacker_losses: vals(att), cap_losses: vals(cap), hits: ships.read() });
        await loadSheets(); render();
      } catch (err) { toast(err.message); }
    } }, "Enter result"));
}
