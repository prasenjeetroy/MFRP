/**
 * core/theme.js -- The site's themes.
 *
 *   Signature  the blue look the Hub was made with (the default)
 *   Midnight   deeper, darker panels and calm indigo accents
 *   Bright     light cards, menus and top bar over the same landscape
 *   New Year   gold and pink, with fireworks over the landscape
 *
 * The background landscape is the same in every theme.  Each theme is a class
 * on <body> (theme-midnight, ...; Signature has none) that base.css turns into
 * colours.  The choice is kept in localStorage.  "Automatic" (the default) is
 * Signature, except in the New Year season (see holiday.js), when it is New
 * Year unless the chip in the top bar turned that off.
 */

import { newYearSeason } from "./holiday.js";

export const THEMES = [
  { id: "auto", label: "Automatic", hint: "Signature, with New Year in the season", colors: ["#22d3ee", "#a78bfa"] },
  { id: "signature", label: "Signature", hint: "The blue Hub look", colors: ["#22d3ee", "#a78bfa"] },
  { id: "midnight", label: "Midnight", hint: "Deeper and darker", colors: ["#818cf8", "#38bdf8"] },
  { id: "bright", label: "Bright", hint: "Light cards", colors: ["#f8faff", "#0e7490"] },
  { id: "newyear", label: "New Year", hint: "Gold, pink and fireworks", colors: ["#fbbf24", "#f472b6"] },
];
const KEY = "bdai:theme";
const SEASON_OFF = "bdai:holiday";       // "off:2027": the chip turned New Year off this season
const BEFORE = "bdai:theme-before";      // the theme the chip's "on" replaced, for its "off"
const listeners = new Set();

export function chosenTheme() {
  const id = localStorage.getItem(KEY);
  return THEMES.some((t) => t.id === id) ? id : "auto";
}

// The theme in use now: what was chosen, with "auto" worked out.
export function activeTheme() {
  const chosen = chosenTheme();
  if (chosen !== "auto") return chosen;
  const year = newYearSeason();
  return year && localStorage.getItem(SEASON_OFF) !== `off:${year}` ? "newyear" : "signature";
}

export function applyTheme() {
  const active = activeTheme();
  for (const t of THEMES) document.body.classList.toggle(`theme-${t.id}`, t.id === active && t.id !== "signature");
  for (const fn of listeners) fn(active);
}

export function setTheme(id) {
  localStorage.removeItem(BEFORE);
  if (id === "auto") localStorage.removeItem(KEY);
  else localStorage.setItem(KEY, id);
  applyTheme();
}

// The New Year chip: turn the season's theme on, or off again (back to the
// theme it replaced, or Signature).
export function setSeasonTheme(on) {
  const year = newYearSeason();
  if (!year) return;
  const chosen = chosenTheme();
  if (on) {
    localStorage.removeItem(SEASON_OFF);
    if (chosen !== "auto" && chosen !== "newyear") localStorage.setItem(BEFORE, chosen);
    if (chosen !== "newyear") localStorage.removeItem(KEY);          // Automatic: New Year in the season
  } else {
    localStorage.setItem(SEASON_OFF, `off:${year}`);
    const before = localStorage.getItem(BEFORE);
    localStorage.removeItem(BEFORE);
    if (before) localStorage.setItem(KEY, before);
    else if (chosen === "newyear") localStorage.removeItem(KEY);
  }
  applyTheme();
}

export function onThemeChange(fn) {
  listeners.add(fn);
  return () => listeners.delete(fn);
}
