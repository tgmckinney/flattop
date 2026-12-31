"use strict";
// The wind: its arrow and its words. Shared by the map page and the replay.

const WIND_POINTS = ["N", "NE", "E", "SE", "S", "SW", "W", "NW"];
const WIND_NAMES = ["north", "northeast", "east", "southeast", "south", "southwest", "west", "northwest"];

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
};
