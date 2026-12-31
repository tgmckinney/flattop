"use strict";
// The wind: its arrow, its words, and what it does to a launch. Shared by the map page and the replay.
// `Wind.launch` matches flattop.wind.after_launch, but does not know about land.

const WIND_POINTS = ["N", "NE", "E", "SE", "S", "SW", "W", "NW"];
const WIND_NAMES = ["north", "northeast", "east", "southeast", "south", "southwest", "west", "northwest"];
const RUN_KN = 25, NEAR_WIND_DEG = 45, TICK_MIN = 10;
const CREW = { CV: 12, CVL: 8 }, CREW_DAMAGED = 8; // planes in 10 minutes, as in flattop.deck

const Wind = {
  point: (from) => WIND_POINTS[Math.round(from / 45) % 8],
  name: (from) => WIND_NAMES[Math.round(from / 45) % 8],
  /** An arrow that points where the wind blows to. */
  arrow(from) {
    const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg"), path = document.createElementNS("http://www.w3.org/2000/svg", "path");
    svg.setAttribute("viewBox", "-10 -10 20 20");
    svg.setAttribute("aria-hidden", "true");
    svg.style.transform = `rotate(${(from + 180) % 360}deg)`;
    path.setAttribute("d", "M0 -9 L6 0 L1.8 -1.6 L1.8 9 L-1.8 9 L-1.8 -1.6 L-6 0 Z");
    svg.append(path);
    return svg;
  },

  /**
   * A launch of these planes from a force: `minutes` for the planes, `turn` minutes before that, and the distance and
   * place at its end. `move` is a new course that is not sent yet: { points, speed_kn }. Null in a game with no wind.
   */
  launch(tf, parts, wind, now, move = null) {
    if (!wind) return null;
    const crew = (s) => (s.damage ? Math.min(CREW[s.type], CREW_DAMAGED) : CREW[s.type]);
    const minutes = Math.max(0, ...Object.entries(parts).map(([name, p]) =>
      TICK_MIN * Math.ceil(Object.values(p).reduce((a, n) => a + n, 0) / crew(tf.ships.find((s) => s.name === name)))));
    if (!minutes) return null;
    const speed = move ? move.speed_kn : tf.speed_kn, next = move ? move.points[0] : tf.waypoint && (tf.route[0] ?? tf.waypoint);
    const off = next && speed ? Math.abs(((bearing(tf.pos, next) - wind.from_deg + 540) % 360) - 180) : 180;
    const turn = tf.upwind?.until === now || off <= NEAR_WIND_DEG ? 0 : TICK_MIN;
    const run = Math.min(Math.max(speed, RUN_KN), ...tf.ships.filter((s) => s.damage < s.ratings.capacity).map((s) => s.ratings.speed_kn));
    const nm = (run * (turn + minutes)) / 60;
    return { turn, minutes, nm, pos: dest(tf.pos, wind.from_deg, nm) };
  },
  /** That launch in words. */
  launchText({ turn, minutes, nm }, from) {
    const into = `${minutes} min into the wind (${Wind.point(from)}), about ${nm.toFixed(0)} nm.`;
    return turn ? `Launch: turn ${turn} min, then ${into}` : `Launch: ${into} No turn needed.`;
  },
};
