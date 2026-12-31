"use strict";
// Setup of an open play game: on the new game page for a solo game, and on each player's own link for a game for two.

const Setup = {
  draft: { extras: new Set(), objective: null, attacker: null },
  offers: null, // umpire: what each side can choose, for the names

  sideName: (side) => (side === "japan" ? "Japan" : "the Allies"),
  worth: (t) => `${t.load_points} ${t.load_points === 1 ? "point" : "points"} a load`,
  points: (offer) => offer.extras.filter((e) => Setup.draft.extras.has(e.key)).reduce((n, e) => n + e.points, 0),
  choice: () => ({ extras: [...Setup.draft.extras], objective: Setup.draft.objective }),

  /** Drop what this side cannot choose. */
  keep(offer) {
    Setup.draft.extras = new Set(offer.extras.map((e) => e.key).filter((k) => Setup.draft.extras.has(k)));
    if (Setup.points(offer) > offer.points) Setup.draft.extras.clear(); // the points to spend depend on who attacks
    const other = Setup.draft.attacker !== offer.attacker; // both sides can have a target of the same name
    Setup.draft.attacker = offer.attacker;
    if (other || offer.side !== offer.attacker || !offer.targets.some((t) => t.key === Setup.draft.objective)) Setup.draft.objective = null;
  },

  /** The extras, with a running total. `changed` draws the page again. */
  extras(offer, changed) {
    const left = offer.points - Setup.points(offer), d = Setup.draft.extras;
    return h("fieldset", { class: "extras" }, h("legend", {}, "Extras"),
      h("div", { class: "small", role: "status" }, h("b", {}, `Points left: ${left}`), ` of ${offer.points}. Points that you do not spend are lost.`),
      offer.extras.map((e) => h("label", { class: !d.has(e.key) && e.points > left ? "extra off" : "extra" },
        h("input", { type: "checkbox", value: e.key, "aria-label": `${e.name}, ${e.points} points`, checked: d.has(e.key), disabled: !d.has(e.key) && e.points > left,
          onchange: (ev) => { d[ev.target.checked ? "add" : "delete"](e.key); changed(); } }),
        h("span", {}, e.name), h("span", { class: "price" }, e.points))));
  },

  objective(offer, changed) {
    return offer.side === offer.attacker && h("fieldset", { class: "objective" }, h("legend", {}, "Your objective"),
      h("div", { class: "small muted" }, "The enemy sees all three places and their values, and does not know which one you choose. Each transport carries 8 loads. A harder landing is usually worth more."),
      offer.targets.map((t) => h("label", { class: "extra" },
        h("input", { type: "radio", name: "objective", value: t.key, "aria-label": `${t.name}, ${Setup.worth(t)}`, checked: Setup.draft.objective === t.key, onchange: () => { Setup.draft.objective = t.key; changed(); } }),
        h("span", {}, t.name), h("span", { class: "price" }, Setup.worth(t)))));
  },

  // --- the new game page ---------------------------------------------------------------------
  /** Add open play to the form. Returns `read`, which gives the part of the request for it, or null for a scenario. */
  async form(form) {
    const box = $("#open-play"), sel = form.scenario, prefix = "open:";
    const phases = await api("/api/open-play"), sides = [...form.attacker.options];
    for (const [key, { name }] of Object.entries(phases)) sel.append(h("option", { value: prefix + key }, `Open play: ${name}`));
    const create = form.querySelector("button:not([type])");
    const isOpen = () => sel.value.startsWith(prefix), solo = () => form.mode.value === "solo";
    let turn = 0;
    const draw = (offer) => {
      const at = document.activeElement?.closest("#open-choices") && document.activeElement.value;
      $("#open-choices").replaceChildren(...(offer
        ? [Setup.objective(offer, () => draw(offer)), Setup.extras(offer, () => draw(offer))].filter(Boolean)
        : [h("p", { class: "small" }, "Each player chooses on their own link. The game starts when both are ready.")]));
      if (at) $(`#open-choices input[value="${at}"]`)?.focus({ preventScroll: true });
    };
    const sync = async () => {
      const mine = ++turn;
      box.hidden = !isOpen();
      for (const el of form.querySelectorAll('[data-for="scenario"]')) el.hidden = isOpen();
      form.dispatchEvent(new Event("scenario"));
      create.disabled = isOpen() && solo(); // until the offer arrives, the draft holds the choices for another battle or attacker
      if (!isOpen()) return;
      const { attackers } = phases[sel.value.slice(prefix.length)], was = form.attacker.value;
      form.attacker.replaceChildren(...sides.filter((o) => attackers.includes(o.value)));
      if (attackers.includes(was)) form.attacker.value = was;
      form.attacker.closest("label").hidden = attackers.length === 1;
      $("#one-attacker").hidden = attackers.length > 1;
      $("#one-attacker").textContent = attackers[0] === "japan" ? "Japan attacks. The Allies defend." : "The Allies attack. Japan defends.";
      if (!solo()) return draw(null);
      try {
        const offer = await api(`/api/open-play/${sel.value.slice(prefix.length)}/${form.attacker.value}/${form.solo_side.value}`);
        if (mine !== turn) return; // a newer choice is on its way
        Setup.keep(offer);
        draw(offer);
        create.disabled = false;
      } catch (err) { toast(err.message); }
    };
    for (const el of [sel, form.mode, form.solo_side, form.attacker]) el.addEventListener("change", sync);
    await sync();
    return () => isOpen() ? { phase: sel.value.slice(prefix.length), attacker: form.attacker.value, ...(solo() && { choice: Setup.choice() }) } : null;
  },

  // --- a seat that waits ---------------------------------------------------------------------
  async prepare(setup) {
    if (setup.offer || Setup.offers) return;
    const get = (side) => api(`/api/open-play/${setup.phase}/${setup.attacker}/${side}`);
    Setup.offers = { allied: await get("allied"), japan: await get("japan") };
  },

  /** What the map needs, before there is a game. */
  data(setup) {
    const o = setup.offer ?? Setup.offers.allied, goal = setup.choice?.objective ?? Setup.draft.objective;
    return { side: setup.role === "umpire" ? null : setup.role, time: o.time, isDay: false, tfs: [], bases: [], contacts: [], searches: [], strikes: [], log: [], types: {},
             weather: [], forecast: {}, area: o.area, targets: o.targets, attacker: setup.attacker, objective: o.targets.find((t) => t.key === goal)?.name };
  },

  page(setup) {
    if (setup.role === "umpire") return Setup.umpire(setup);
    const o = setup.offer, attacks = o.side === o.attacker, names = o.targets.map((t) => t.name);
    const list = `${names.slice(0, -1).join(", ")} or ${names.at(-1)}`;
    const task = h("section", {}, h("h2", {}, `Open play: ${o.phase}`),
      h("p", { class: "task" }, attacks ? `You attack. Land your transports at ${list}, and keep them there until they unload.`
        : `You defend. The enemy will land at ${list}. Find out which, and stop the transports.`),
      !attacks && h("div", { class: "small muted" }, `Points for each load that lands: ${o.targets.map((t) => `${t.name} ${t.load_points}`).join(", ")}.`),
      h("div", { class: "small muted" }, `From ${fmtTime(o.time)} to ${fmtTime(o.end)}.`));
    const lines = (title, rows) => h("section", {}, h("h2", {}, title), rows.map((f) => h("div", { class: "force" }, h("b", { class: o.side }, f.name), h("span", { class: "small" }, f.text))));
    return [task, setup.choice ? Setup.done(setup) : Setup.choose(setup), lines("Your fixed forces", o.forces), lines("Your airfields", o.bases)];
  },

  choose(setup) {
    const o = setup.offer, attacks = o.side === o.attacker, other = setup.must_ready.find((r) => r !== o.side);
    return h("section", {}, h("h2", {}, "Your choices"), Setup.objective(o, render), Setup.extras(o, render),
      h("button", { class: "primary", disabled: attacks && !Setup.draft.objective, onclick: Setup.ready }, "Ready"),
      h("div", { class: "small muted", style: "margin-top:6px" }, attacks && !Setup.draft.objective ? "Choose an objective first." : "You cannot change your choices after you press Ready."),
      setup.ready.includes(other) && h("div", { class: "small" }, `${other === "japan" ? "Japan is" : "The Allies are"} ready.`));
  },

  done(setup) {
    const o = setup.offer, bought = o.extras.filter((e) => setup.choice.extras.includes(e.key)).map((e) => e.name);
    const goal = o.targets.find((t) => t.key === setup.choice.objective);
    return h("section", {}, h("h2", {}, "You are ready"), goal && h("div", {}, `Your objective: ${goal.name}`), Setup.bought(bought),
      setup.must_ready.filter((r) => !setup.ready.includes(r)).map((r) => h("p", { class: "waiting" }, `Waiting for ${Setup.sideName(r)} to set up.`)));
  },

  bought: (names) => names.length ? h("ul", { class: "bought small" }, names.map((n) => h("li", {}, n))) : h("div", { class: "small" }, "No extras."),

  umpire(setup) {
    return [h("section", {}, h("h2", {}, "Umpire"), h("p", {}, "The game starts when both players are ready.")),
      ...setup.must_ready.map((side) => {
        const c = setup.choices[side], o = Setup.offers[side];
        return h("section", {}, h("h3", { class: side }, side === "japan" ? "Japan" : "Allies"), !c ? h("div", { class: "muted" }, "Not ready")
          : [c.objective && h("div", {}, `Objective: ${o.targets.find((t) => t.key === c.objective)?.name}`), Setup.bought(o.extras.filter((e) => c.extras.includes(e.key)).map((e) => e.name))]);
      })];
  },

  async ready() {
    try { S.body = await post(`/api/seats/${seat}/setup`, Setup.choice()); }
    catch (err) {
      toast(err.message);
      if (err.status !== 409) return;
      try { S.body = await api(`/api/seats/${seat}`); } catch { return; } // ready from another window
    }
    await afterUpdate();
  },
};
