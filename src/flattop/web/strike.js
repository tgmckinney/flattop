"use strict";
// The strike card: who launches at a target, with what, when, and how good the aim is. The server makes the figures
// (flattop.strikeplan). The page only shows them.

const WHEN = { launch: "Launch", deck: "Hold on deck", below: "Hold below" };
const CHANCE = { good: "Good chance to find them", fair: "Fair chance to find them", poor: "Poor chance to find them" };
const LEG = { arm: "Arm", up: "Up", turn: "Turn", launch: "Launch", fly: "Fly" };
const BAR_PX = 330; // the bar on a narrow phone: a step shows its word only where it fits
const hours = (min) => (min < 60 ? `${min} min` : `${Math.floor(min / 60)} h${min % 60 ? ` ${min % 60} min` : ""}`);
const sentence = (s) => capital(s.endsWith(".") ? s : `${s}.`);
const andList = (names) => names.join(names.length > 2 ? ", " : " and ");
const canStrikeWith = (k) => S.d.types[k]?.strike_radius_nm > 0;

const Strike = {
  at: null, // what the card shows: { form } for a new strike, { form, order } for one in the draft, { id } for one that exists
  forms: new Map(), // what the player typed for a new strike, by target; for one phase
  answer: null, stale: false, failed: false, // the server's last answer, and if it matches the card
  key: null, timer: null, newest: 0,
  back: null, // the words on the control that opened the card

  // --- open and close ------------------------------------------------------------------------------
  /** A new strike at a contact, "point" or "none". `by` is the force and the ship that launch, if the player began there. */
  open(target, by = null) {
    const form = this.forms.get(target) ?? { target, aim: null, when: target === "none" ? "below" : "launch", unit: null, ships: [], parts: {} };
    if (by) Object.assign(form, { unit: by.unit, ships: by.ship ? [by.ship] : [], want: by.unit });
    this.forms.set(target, form);
    this.show({ form });
  },
  /** The card of a strike by its id. One in the draft has an id too, from the preview. */
  openId(id) {
    if (this.exists(id)) return this.show({ id });
    const ship = Object.entries(Decks.preview?.decks ?? {}).find(([, d]) => d.strike?.id === id)?.[0];
    const order = S.draft.strikes.find((o) => o.parts?.[ship]);
    if (order) this.openOrder(order);
  },
  openOrder(order) {
    this.show({ order, form: { target: order.contact_id ?? (order.aim ? "point" : "none"), aim: order.aim, when: order.when ?? "launch", unit: order.source_id,
      ships: Object.keys(order.parts ?? {}), parts: structuredClone(order.parts ?? { [unit(order.source_id).name]: order.aircraft }) } });
  },
  show(at) {
    const el = document.activeElement;
    this.back ??= el && el !== document.body ? el.getAttribute("aria-label") || el.textContent : null;
    if (deckRoute()) location.hash = "map";
    stopPicking();
    S.selected = null;
    this.at = at;
    Object.assign(this, { answer: null, key: null });
    render();
    if (Column.narrow.matches) $("#card").scrollIntoView();
  },
  close() {
    this.at = null;
    stopPicking();
    render();
    [...document.querySelectorAll("#game button")].find((b) => (b.getAttribute("aria-label") || b.textContent) === this.back)?.focus();
    this.back = null;
  },
  exists: (id) => !!Strike.parts(id).length || S.d.strikes.some((m) => m.id === id),
  /** The carriers that prepare this strike, with the crew's strike and what the player's own orders make of it. */
  parts(id) {
    const all = (id ? S.d.tfs : []).filter(mine).flatMap((tf) => tf.ships.filter((s) => s.deck?.strike?.id === id).map((ship) => ({ tf, ship, prep: ship.deck.strike })));
    const { change, down } = strikeOrders(all.map((x) => x.ship.name)), aimed = change?.contact_id || change?.aim;
    return all.map((x) => ({ ...x, draft: { ...x.prep, ...(aimed && { contact_id: change.contact_id, aim: change.aim }), ...(change?.when && { when: change.when }),
      standing_down: x.prep.standing_down || down.has(x.ship.name) } }));
  },
  /** The part that speaks for the strike: a carrier that stands down gets no more changes. */
  lead: (parts) => parts.find((x) => !x.draft.standing_down) ?? parts[0],

  /** The game or the draft changed: show what the strike has become, or close. */
  check() {
    const { at } = this;
    if (!at) return;
    const gone = at.id ? !this.exists(at.id) : at.order ? !S.draft.strikes.includes(at.order)
      : !["point", "none"].includes(at.form.target) && !S.d.contacts.some((c) => c.id === at.form.target);
    if (gone || S.body.status.finished) this.at = null;
  },
  /** The phase ends. An order that was sent is a strike now. */
  newPhase() {
    this.forms.clear();
    this.sent = this.at?.order ?? null;
    this.at = this.at?.id ? this.at : null;
  },
  /** After the orders ran: find the strike that came from the order on the card. */
  follow() {
    const o = this.sent;
    if (!o) return;
    this.sent = null;
    const ship = Object.keys(o.parts ?? {})[0], prep = S.d.tfs.flatMap((t) => t.ships).find((s) => s.name === ship)?.deck?.strike;
    const m = S.d.strikes.filter((x) => x.source_id === o.source_id && (!ship || x.parts[ship])).at(-1);
    if (prep || m) this.at = { id: prep?.id ?? m.id };
  },

  // --- the server's answer ---------------------------------------------------------------------------
  order() {
    const f = this.at?.form;
    if (!f?.unit) return null;
    const target = { contact_id: ["point", "none"].includes(f.target) ? null : f.target, aim: f.target === "point" ? f.aim : null }, u = unit(f.unit);
    if (!u) return null;
    const some = (p) => Object.fromEntries(Object.entries(p ?? {}).filter(([, n]) => n > 0).sort());
    if (!isTf(u)) return sum(f.parts[u.name]) ? { source_id: u.id, ...target, aircraft: some(f.parts[u.name]) } : null;
    const parts = Object.fromEntries(f.ships.map((s) => [s, some(f.parts[s])]).filter(([, p]) => sum(p)));
    return Object.keys(parts).length ? { source_id: u.id, ...target, parts, when: f.when } : null;
  },
  query() {
    const { at } = this;
    if (at.id) return { strike_id: at.id };
    const { target, aim } = at.form, order = target === "point" && !aim ? null : this.order();
    return { order, contact_id: ["point", "none"].includes(target) ? null : target, aim: target === "point" ? aim : null };
  },
  /** Ask for the figures. Safe to call on every render: the same card is asked once. */
  request() {
    if (!this.at) return Object.assign(this, { key: null, answer: null, stale: false, failed: false });
    const draft = { ...S.draft, strikes: S.draft.strikes.filter((o) => o !== this.at.order) }, card = this.query();
    const key = JSON.stringify([S.d.time, S.body.status.phase, draft, card]);
    if (key === this.key) return;
    this.key = key;
    clearTimeout(this.timer);
    const mine = ++this.newest;
    this.stale = true;
    this.timer = setTimeout(() => this.ask(draft, card, mine), this.answer ? PREVIEW_WAIT_MS : 0);
  },
  async ask(draft, card, mine) {
    const send = (body) => api(`/api/seats/${seat}/preview`, { method: "POST", body: JSON.stringify(body), signal: AbortSignal.timeout(PREVIEW_TIMEOUT_MS) });
    try {
      // Another order in the draft can be wrong. Its error shows with the orders; the card still gets its figures.
      const names = this.parts(this.at.id).map((x) => x.ship.name), own = draft.decks.filter((o) => names.includes(o.ship) && !STANDING.includes(o.action));
      const refused = (err) => (err.status === 422 ? err : Promise.reject(err));
      let got = await send({ ...draft, card }).catch(refused);
      if (got instanceof Error) got = await send({ decks: own, card }).catch(refused);
      if (mine !== this.newest || !this.at) return;
      const error = got instanceof Error ? got.message : null; // the change of this strike is what is wrong
      Object.assign(this, { answer: error ? { plan: null, launchers: [], error } : got.card, stale: false, failed: false });
      if (this.at.form) this.fill(this.at.form);
    } catch {
      if (mine !== this.newest || !this.at) return;
      this.failed = true;
      this.timer = setTimeout(() => this.ask(draft, card, mine), PREVIEW_RETRY_MS);
    }
    render();
  },

  // --- the form ----------------------------------------------------------------------------------------
  /** The nearest one that can reach the target with bombers, or the nearest that can launch. */
  pickFirst() {
    const can = this.answer.launchers.filter((x) => !x.why_not), bombs = can.filter((x) => sum(x.load));
    const x = bombs.find((x) => x.in_reach) ?? bombs[0] ?? can[0];
    if (x) this.pick(x);
  },
  /** Give a carrier that has no planes picked yet its suggested load. */
  fill(f) {
    if (!f.unit) this.pickFirst();
    for (const x of this.answer.launchers) if (f.unit === x.unit_id && (!x.ship || f.ships.includes(x.ship))) f.parts[x.name] ??= { ...x.load };
  },
  pick(x) {
    const f = this.at.form;
    if (!x.ship || f.unit !== x.unit_id) Object.assign(f, { unit: x.unit_id, ships: x.ship ? [x.ship] : [] });
    else if (!f.ships.includes(x.ship)) f.ships = [...f.ships, x.ship];
    else if (f.ships.length > 1) f.ships = f.ships.filter((s) => s !== x.ship);
    f.parts[x.name] ??= { ...x.load };
  },
  setTarget(value) {
    const { at } = this;
    if (at.id) return value === "point" ? pickOnMap("aim") : this.give({ contact_id: value, aim: null });
    const f = at.form;
    if (!at.order) this.forms.delete(f.target);
    f.target = value;
    if (value === "none" && f.when === "launch") f.when = "below";
    if (!at.order) this.forms.set(value, f);
    if (value === "point") return pickOnMap("aim"); // it draws
    stopPicking();
    render();
  },
  aimAt(p) {
    stopPicking();
    if (this.at.id) return this.give({ aim: p, contact_id: null });
    this.at.form.aim = p;
    render();
  },
  add() {
    const o = this.order(), { at } = this;
    if (at.order) {
      S.draft.strikes = S.draft.strikes.map((x) => (x === at.order ? o : x));
    } else {
      S.draft.strikes.push(o);
      this.forms.delete(at.form.target); // the next strike starts new, and another cannot use these carriers
      for (const f of this.forms.values()) { // the card's own form is not here
        f.ships = f.ships.filter((s) => !o.parts?.[s]);
        if (o.parts && !f.ships.length) f.unit = null;
      }
    }
    this.at = { order: o, form: at.form };
    this.key = null;
    render();
  },

  // --- orders for a strike that exists ------------------------------------------------------------------
  /** Change the target or the hold of the strike on the card, or give it another order. */
  give(change) { giveStrikeOrder(this.at.id, change); },

  // --- the card -----------------------------------------------------------------------------------------
  panel() {
    const { at } = this, plan = this.answer?.plan, body = at.id ? this.strikeBody(plan) : this.formBody(plan);
    const c = at.form && S.d.contacts.find((x) => x.id === at.form.target);
    const name = at.id ? `Strike ${at.id} from ${this.from(at.id)}` : c ? `${c.id}: ${c.description}` : at.form.target === "point" ? "Point on the map" : "No target yet";
    return [h("div", { class: "title" }, h("i", { class: at.id ? "plane" : "aim-ring" }), h("h3", {}, name),
      S.picking ? h("button", { class: "active", onclick: () => pickOnMap(S.picking) }, "Click the map…")
        : this.stale ? h("span", { class: "not-current" }, this.failed ? "No answer. Trying again." : "Not current") : at.order && h("span", { class: "muted small" }, "Not sent yet"),
      h("button", { class: "x", "aria-label": "Close", onclick: () => this.close() }, "✕")),
    h("div", { class: "body" }, body.flat().filter(Boolean)), at.form && this.foot(plan)].filter(Boolean);
  },
  from(id) {
    const parts = this.parts(id), m = S.d.strikes.find((x) => x.id === id);
    return parts.length ? andList(parts.map((p) => p.ship.name)) : m && (andList(Object.keys(m.parts)) || (unit(m.source_id)?.name ?? m.source_id));
  },
  targetPicker(value, { none = true } = {}) {
    const all = [...S.d.contacts.map((c) => [c.id, `${c.id}: ${c.description}`]), ["point", "Point on the map"], (none || value === "none") && ["none", "No target yet"]].filter(Boolean);
    const p = this.at.id ? this.lead(this.parts(this.at.id))?.draft.aim : this.at.form.aim;
    return h("div", { class: "row" }, h("label", {}, "Target ", h("select", { "aria-label": "Target", onchange: (e) => this.setTarget(e.target.value) },
      all.map(([v, t]) => h("option", { value: v, selected: v === value }, t)))),
      value === "point" && [h("span", { class: "small" }, p ? fmtPos(p) : ""), h("button", { onclick: () => pickOnMap("aim") }, p ? "Move the point" : "Pick the point")]);
  },
  reportText(c) {
    const course = c.reported_speed_kn >= 1 ? `Heading ${COMPASS[Math.round(c.reported_course / 45) % 8]} at ${Math.round(c.reported_speed_kn)} kn` : "Stopped";
    return h("div", { class: "sub" }, `Seen ${c.age_minutes < 10 ? "just now" : `${hours(c.age_minutes)} ago`}. ${course}, give or take ${Math.round(c.uncertainty_nm)} nm.`);
  },

  formBody(plan) {
    const { at, answer } = this, f = at.form, u = f.unit && unit(f.unit), base = u && !isTf(u), c = S.d.contacts.find((x) => x.id === f.target);
    const needsPoint = f.target === "point" && !f.aim;
    return [c && this.reportText(c), this.targetPicker(f.target, { none: !base }), this.rows(answer?.launchers ?? []), this.loads(answer?.launchers ?? []),
      u && !base && [h("h4", {}, "When ready"), launchControl(f.when, (w) => { f.when = w; render(); }, { launch: f.target === "none" })],
      plan && !needsPoint && this.figures(plan, f.when, base)];
  },
  /** The order itself, always in sight, and what is wrong with it. */
  foot(plan) {
    const { at } = this, f = at.form, base = f.unit && !isTf(unit(f.unit)), refused = !this.stale && plan?.error;
    const off = !this.order() || (f.target === "point" && !f.aim) || !!refused || (base && f.target === "none");
    return h("div", { class: "foot" }, refused && h("p", { class: "hit", role: "alert" }, sentence(plan.error)),
      h("div", { class: "row" }, h("button", { class: "primary", disabled: off, onclick: () => this.add() }, at.order ? "Update strike" : base ? "Launch strike" : "Ready strike"),
        at.order && h("button", { onclick: () => { S.draft.strikes = S.draft.strikes.filter((o) => o !== at.order); render(); } }, "Remove")));
  },
  rows(launchers) {
    const f = this.at.form, plan = this.answer?.plan;
    if (!launchers.length) return h("p", { class: "muted" }, this.answer ? "You have no planes that can strike." : "…");
    const row = (x) => {
      const on = f.unit === x.unit_id && (!x.ship || f.ships.includes(x.ship)), own = on && plan && f.ships.length < 2 ? plan : x;
      const drafted = !x.why_not?.includes("closed") && x.strike_id && !this.exists(x.strike_id);
      const nm = own.distance_nm != null && `${Math.round(own.distance_nm)} nm`, reach = own.in_reach == null ? "" : own.in_reach ? "In reach" : "Too far";
      return h("button", { class: `who ${on ? "on" : ""}`, role: "checkbox", "aria-checked": String(on), disabled: !!x.why_not && !x.strike_id,
        "aria-label": x.name, "aria-describedby": `who-${x.name}`,
        onclick: () => { if (drafted) return this.openOrder(S.draft.strikes.find((o) => o.parts?.[x.ship])); if (x.strike_id) return this.openId(x.strike_id); this.pick(x); render(); } },
      h("i"), h("span", {}, x.name, x.why_not && h("small", {}, drafted ? "Its strike is not sent yet." : x.why_not)), h("span", {}, nm || ""), h("span", { class: own.in_reach ? "ok" : "hit" }, reach),
      h("span", { id: `who-${x.name}`, hidden: true }, [nm, reach, x.why_not && (drafted ? "Its strike is not sent yet." : x.why_not)].filter(Boolean).join(". ")));
    };
    return [h("h4", {}, "Who launches?"), h("div", { class: "whos", role: "group", "aria-label": "Who launches" }, launchers.map(row))];
  },
  loads(launchers) {
    const f = this.at.form, picked = launchers.filter((x) => f.unit === x.unit_id && (!x.ship || f.ships.includes(x.ship)));
    const kinds = [...new Set(picked.flatMap((x) => Object.keys(x.ready)))].sort();
    if (!picked.length) return null;
    return [h("h4", {}, "Planes"), h("table", { class: "strike-grid small" }, h("tr", {}, h("th", {}), kinds.map((k) => h("th", {}, k))),
      picked.map((x) => h("tr", {}, h("th", {}, x.name), kinds.map((k) => h("td", {}, x.ready[k] > 0 && [h("input", { type: "number", min: 0, max: x.ready[k], "aria-label": `${x.name}, ${k}`,
        value: f.parts[x.name]?.[k] ?? 0, oninput: (e) => { (f.parts[x.name] ??= {})[k] = Math.max(0, Math.floor(+e.target.value)); render(); } }), h("small", {}, ` of ${x.ready[k]}`)])))))];
  },

  /** The times, the steps and the report. */
  figures(p, when, base = false) {
    if (p.error && !p.aim) return null;
    const t = hhmm, after = `From your order to the last plane away: ${p.minutes_to_leave} min.`, out = p.in_reach === false;
    const lines = p.error ? [] : base ? [`Leaves at once. Over the target ${t(p.arrive_at)}.`]
      : when === "deck" && !p.away_at ? [p.ready_at ? (p.ready_at <= S.d.time ? "Ready on deck, and it waits." : `Ready on deck ${t(p.ready_at)}, then it waits.`) : "It is not on deck in the next two hours.", `${after} Until then nothing can land.`, out && "The target is out of reach. The strike comes up anyway."]
      : when === "below" && !p.away_at ? [p.ready_at > S.d.time ? `Armed ${t(p.ready_at)}, then it waits below.` : "Armed, and it waits below.", `${after} The deck stays open.`]
      : p.away_at ? [`Away ${t(p.away_at)}. Over the target ${t(p.arrive_at)}.`]
      : out ? ["Not away yet.", "The strike waits below until the target comes in reach."] : [`Not away in the next two hours. ${p.waits ?? ""}`];
    const [first, ...rest] = lines.filter(Boolean);
    return [first && h("div", { class: "times" }, h("p", { class: "big" }, first), rest.map((x) => h("p", { class: "sub" }, x)), p.legs.length > 1 && this.bar(p.legs)),
      out && !p.error && h("p", { class: "hit small" }, `${Math.round(p.distance_nm)} nm to the target. The strike radius is ${Math.round(p.reach_nm)} nm.`), this.report(p)];
  },
  bar(legs) {
    const min = (l) => minutesBetween(l.start, l.end), all = legs.reduce((n, l) => n + min(l), 0);
    const word = (l) => ((min(l) / all) * BAR_PX > 12 + 7.5 * LEG[l.kind].length ? LEG[l.kind] : "");
    return h("div", { class: "legs", role: "img", "aria-label": legs.map((l) => `${LEG[l.kind]} ${hhmm(l.start)} to ${hhmm(l.end)}`).join(", ") },
      legs.map((l) => h("span", { class: `leg ${l.kind} ${l.end <= S.d.time ? "done" : ""}`, "data-kind": l.kind, style: `flex: ${min(l)} 1 0`, title: `${LEG[l.kind]}: ${hhmm(l.start)} to ${hhmm(l.end)}` }, word(l))));
  },
  report(p) {
    if (!p.aim) return null;
    const nearest = "The strike attacks the nearest enemy group in the circle. If nobody is there, it comes home.";
    const cloud = p.cloud_nm != null && `Under the clouds the strike sees only ${Math.round(p.cloud_nm)} nm.`, n = p.newest;
    if (n) {
      return h("div", { class: `intel ${n.inside ? "good" : "poor"}` }, h("b", {}, n.inside ? CHANCE.good : CHANCE.poor),
        h("p", {}, `The report of ${hhmm(n.reported_at)} puts them ${Math.round(n.off_nm)} nm from the target point at that time: ${n.inside ? "inside" : "outside"} the circle.`), cloud && h("p", {}, cloud));
    }
    if (!p.chance) return h("div", { class: "intel" }, h("b", {}, "No report for this point"), h("p", {}, nearest), cloud && h("p", {}, cloud));
    const flying = p.home_at != null, help = p.chance === "good" || flying ? "" : " If they turn, the strike can miss. A new sighting before the first planes leave moves the aim.";
    return h("div", { class: `intel ${p.chance}` }, h("b", {}, CHANCE[p.chance]),
      h("p", {}, `Their report will be ${hours(p.report_age_minutes)} old when the strike arrives.${help}`), h("p", {}, nearest), cloud && h("p", {}, cloud));
  },

  strikeBody(plan) {
    const { id } = this.at, parts = this.parts(id), m = S.d.strikes.find((x) => x.id === id);
    const c = (cid) => S.d.contacts.find((x) => x.id === cid);
    if (!parts.length) {
      const what = h("div", { class: "sub" }, `${airText(m.aircraft)} against ${m.contact_id ?? `a point at ${fmtPos(m.aim)}`}.`);
      if (m.phase !== "outbound") return [what, h("p", { class: "big" }, m.return_at ? `On the way home. Back at ${hhmm(m.return_at)}.` : "Over the target. The battle waits for its result.")];
      return [what, h("p", { class: "big" }, `Over the target at ${hhmm(m.arrive_at)}`), plan && this.report(plan), h("p", { class: "sub" }, "The strike cannot change its target now.")];
    }
    const p = this.lead(parts).draft, air = airText(addAir(...parts.map((x) => x.prep.aircraft))), busy = parts.some((x) => x.prep.launching);
    const head = h("div", { class: "sub" }, `${air} against ${p.contact_id ?? (p.aim ? `a point at ${fmtPos(p.aim)}` : "no target yet")}.`);
    if (busy) return [head, h("p", { class: "big" }, "The planes are taking off."), plan && this.figures(plan, "launch")];
    if (parts.every((x) => x.draft.standing_down)) return [head, h("p", { class: "big" }, "The strike stands down. Its planes are unarmed below.")];
    const danger = parts.flatMap((x) => dangerText(x.ship, x.ship.deck).map((t) => (parts.length > 1 ? `${x.ship.name}: ${t}` : t)));
    const contact = p.contact_id && c(p.contact_id);
    return [head, contact && this.reportText(contact), launchNow(id), this.targetPicker(p.contact_id ?? (p.aim ? "point" : "none"), { none: false }),
      h("h4", {}, "When ready"), launchControl(p.when, (when) => this.give({ when }), { launch: !p.contact_id && !p.aim }),
      this.answer?.error && !this.stale && h("p", { class: "hit", role: "alert" }, sentence(this.answer.error)), plan && this.figures(plan, p.when),
      danger.length > 0 && h("div", { class: "deck-warn" }, h("b", {}, "If she is hit now"), danger.map((t) => h("p", {}, t))),
      h("div", { class: "row" }, h("button", { onclick: () => this.give({ action: "stand_down" }) }, "Stand down"))];
  },

  // --- the map ---------------------------------------------------------------------------------------------
  draw(line, add) {
    const p = this.at && this.answer?.plan, features = [], m = p?.home_at && S.d.strikes.find((x) => x.id === p.strike_id);
    if (p?.aim && !(m && m.phase !== "outbound")) {
      const ringOf = (kind, nm) => features.push({ type: "Feature", properties: { kind }, geometry: { type: "Polygon", coordinates: [circle(p.aim, nm)] } });
      ringOf("see", p.find_nm);
      if (p.uncertainty_nm && !p.newest) ringOf("may", p.uncertainty_nm);
      if (p.launch_from) {
        const u = this.at.form ? unit(this.at.form.unit) : this.parts(this.at.id)[0]?.tf;
        if (u && isTf(u) && !this.parts(this.at.id).length && dist(u.pos, p.launch_from) > 1) line(u.pos, p.launch_from, css("--ink"));
        line(p.launch_from, p.aim, css(p.in_reach ? "--accent" : "--bad"));
      }
      const label = (text, deg, nm, side) => add(h("div", { class: `mk aim-label ${side}` }, h("span", {}, text)), dest(p.aim, deg, nm));
      label(`The strike looks here (${Math.round(p.find_nm)} nm)`, 0, p.find_nm, "above");
      if (p.uncertainty_nm && !p.newest) label("Where they may be by then", 180, Math.max(p.uncertainty_nm, p.find_nm), "under");
    }
    map.getSource("strike").setData({ type: "FeatureCollection", features });
  },
};

/** Launch, Hold on deck or Hold below. `off` names the choices that are not possible. */
function launchControl(when, pick, off = {}) {
  return h("div", { class: "deck-pair launch-control", role: "group", "aria-label": "When ready" }, Object.entries(WHEN).map(([k, text]) =>
    h("button", { class: `deck-button ${k === when ? "on" : ""}`, "aria-pressed": String(k === when), disabled: !!off[k], onclick: () => pick(k) }, text)));
}

/** The main button of a strike with planes on deck. */
function launchNow(id) {
  const parts = Strike.parts(id), up = parts.reduce((n, x) => n + (deckOpen(x.ship) && !x.draft.standing_down ? count(x.prep.up) : 0), 0), p = Strike.lead(parts)?.draft;
  if (!up || !S.d.isDay || !(p.contact_id || p.aim) || p.launching) return null;
  const on = strikeOrders(parts.map((x) => x.ship.name)).now;
  return h("button", { class: `primary launch-now ${on ? "on" : ""}`, "aria-pressed": String(on), onclick: () => giveStrikeOrder(id, { action: "launch_now" }) }, `Launch ${up} now`);
}

/**
 * One order for a strike in preparation. The engine gives a new target or hold, and "launch now", to every carrier of
 * the strike, so one carrier passes it on. `only` is the one ship that stands down, for the deck view.
 */
function giveStrikeOrder(id, { action = "retarget", ...change }, only = null) {
  const parts = Strike.parts(id), names = parts.map((x) => x.ship.name), able = parts.filter((x) => !x.prep.launching && !x.prep.standing_down);
  let { change: order, now, down } = strikeOrders(names);
  if (action === "stand_down") {
    for (const x of able) if (!only || x.ship.name === only) down.add(x.ship.name);
  } else {
    if (able.every((x) => down.has(x.ship.name))) down.clear(); // the player wants the strike after all
    if (action === "launch_now") {
      now = true;
      order = { ...order, when: null }; // a hold would keep the planes that must go
    } else {
      order = { ...order, ...change };
      if (change.when) now = false;
    }
  }
  const work = able.filter((x) => !down.has(x.ship.name)), first = work.find((x) => deckOpen(x.ship)) ?? work[0], up = work.find((x) => deckOpen(x.ship) && count(x.prep.up));
  S.draft.decks = S.draft.decks.filter((o) => !names.includes(o.ship) || STANDING.includes(o.action));
  const push = (x, o) => S.draft.decks.push({ tf_id: x.tf.id, ship: x.ship.name, ...o });
  const when = order?.when ?? first?.prep.when;
  if (first && order && (order.contact_id || order.aim || when !== first.prep.when)) push(first, { action: "retarget", contact_id: order.contact_id ?? null, aim: order.aim ?? null, when });
  if (now && up) push(up, { action: "launch_now" }); // after the new target
  for (const x of able) if (down.has(x.ship.name)) push(x, { action: "stand_down" });
  render();
}
/** What the draft holds for the strike of these carriers: the change, "launch now", and who stands down. */
function strikeOrders(names) {
  const of = (action) => S.draft.decks.filter((o) => names.includes(o.ship) && o.action === action);
  return { change: of("retarget").at(-1), now: of("launch_now").length > 0, down: new Set(of("stand_down").map((o) => o.ship)) };
}

/** The button on a force or a deck that starts a strike, or opens the one that is there. */
function strikeButton(u, ship = null) {
  const ships = ship ? [ship] : isTf(u) ? u.ships.filter((s) => isCarrier(s) && s.deck && !isSunk(s)) : [];
  const ids = [...new Set(ships.map((s) => Decks.of(s.name).deck.strike?.id).filter(Boolean))];
  const newest = [...S.d.contacts].sort((a, b) => a.age_minutes - b.age_minutes)[0]?.id ?? "point";
  const free = ships.find((s) => deckOpen(s) && !Decks.of(s.name).deck.strike && Object.entries(Decks.of(s.name).deck.below).some(([k, n]) => n > 0 && canStrikeWith(k)));
  const can = !S.body.status.finished && canStrike(u) && (!ship || free);
  return h("div", { class: "row" }, ids.map((id) => h("button", { "aria-label": ids.length > 1 ? `Open the card of strike ${id}` : null, onclick: () => Strike.openId(id) }, ids.length > 1 ? `Open strike ${id}` : "Open the strike card")),
    can && h("button", { onclick: () => Strike.open(newest, { unit: u.id, ship: isTf(u) ? free.name : null }) }, "Ready a strike"));
}
