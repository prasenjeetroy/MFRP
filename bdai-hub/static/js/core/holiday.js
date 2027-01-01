/**
 * core/holiday.js -- The New Year holiday theme.
 *
 * From 26 December to 19 January (it turns itself off on 20 January) the site
 * dresses up: gold and pink accents
 * (body.theme-newyear in base.css), fireworks over the landscape (landscape.js
 * draws them while that class is on) and a "Happy New Year" chip in the top
 * bar.  Clicking the chip turns the theme off, or back on; the choice is kept
 * in localStorage for the season.  Outside the season nothing changes.
 */

import { h } from "./dom.js";

const KEY = "bdai:holiday";      // "off" (turned off this season) -- for the year it names

// The year being welcomed, if today is in the New Year season, else null.
export function newYearSeason(now = new Date()) {
  const month = now.getMonth(), day = now.getDate();
  if (month === 11 && day >= 26) return now.getFullYear() + 1;
  if (month === 0 && day < 20) return now.getFullYear();     // off from 20 January
  return null;
}

export function setupHoliday(host) {
  const year = newYearSeason();
  if (!year) return;
  let on = localStorage.getItem(KEY) !== `off:${year}`;
  const chip = h("button", { class: "holiday-chip", type: "button" });

  function paint() {
    document.body.classList.toggle("theme-newyear", on);
    chip.classList.toggle("off", !on);
    chip.title = on ? "Turn off the New Year theme" : "Turn on the New Year theme";
    chip.setAttribute("aria-pressed", String(on));
    chip.replaceChildren(h("span", { class: "holiday-spark", "aria-hidden": "true" }, "🎆"),
      h("span", { class: "holiday-text" }, on ? `Happy New Year ${year}!` : "New Year theme"));
  }

  chip.addEventListener("click", () => {
    on = !on;
    if (on) localStorage.removeItem(KEY);
    else localStorage.setItem(KEY, `off:${year}`);
    paint();
  });
  host.prepend(chip);
  paint();
}
