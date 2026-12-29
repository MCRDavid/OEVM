// The search box: type a postcode or place and the map goes there (ADR 0044). A text box
// with a list of suggestions, worked from the keyboard as the WAI-ARIA combobox pattern
// describes: arrow keys move through the list, Enter picks, Escape closes it.

import { h } from "./dom.js";
import { findPlaces, notFound, readPlaces } from "./places.js";

const FAILED = "The list of places could not be loaded. You can move the map by hand instead.";

// load() gives the contents of assets/places.json; it is asked for only once someone uses
// the box. onPick is called with { label, centre, zoom }.
export function setUpPlaceSearch({ load, onPick }) {
  const form = document.getElementById("place-search");
  const input = document.getElementById("place");
  const options = document.getElementById("place-options");
  const message = document.getElementById("place-message");
  let loading = null;
  let found = [];
  let active = -1;

  const data = () => {
    loading ??= load().then(readPlaces);
    loading.catch(() => (loading = null)); // so the next try asks again
    return loading;
  };

  function say(text, quiet = false) {
    message.classList.toggle("visually-hidden", quiet);
    message.textContent = text;
  }

  function close() {
    options.hidden = true;
    input.setAttribute("aria-expanded", "false");
    input.removeAttribute("aria-activedescendant");
    active = -1;
  }

  function mark(index) {
    active = index;
    [...options.children].forEach((option, i) => option.setAttribute("aria-selected", String(i === index)));
    if (index < 0) input.removeAttribute("aria-activedescendant");
    else {
      input.setAttribute("aria-activedescendant", options.children[index].id);
      options.children[index].scrollIntoView({ block: "nearest" });
    }
  }

  function pick(place) {
    close();
    found = [];
    input.value = place.label.replace(/^Postcode area /, "");
    input.blur(); // puts a phone's keyboard away, so the map can be seen
    say(`Showing chargers near ${place.label}.`, true);
    onPick(place);
  }

  function show() {
    options.replaceChildren(
      ...found.map((place, i) =>
        h("li", { id: `place-option-${i}`, role: "option", "aria-selected": "false", text: place.label, onClick: () => pick(place) }),
      ),
    );
    options.hidden = found.length === 0;
    input.setAttribute("aria-expanded", String(found.length > 0));
    mark(-1);
  }

  async function look() {
    const typed = input.value;
    let places;
    try {
      places = await data();
    } catch {
      close();
      say(FAILED);
      return false;
    }
    if (input.value !== typed) return false; // more was typed meanwhile, which looks again
    found = findPlaces(typed, places);
    return true;
  }

  input.addEventListener("focus", () => data().catch(() => {}));
  input.addEventListener("input", async () => {
    say("");
    if (input.value.trim().length < 2) {
      found = [];
      close();
    } else if (await look()) show();
  });
  input.addEventListener("keydown", (event) => {
    if (event.key === "Escape" && !options.hidden) {
      event.stopPropagation(); // the list closes, not an open charger's details
      close();
    } else if ((event.key === "ArrowDown" || event.key === "ArrowUp") && found.length) {
      event.preventDefault();
      if (options.hidden) show();
      const step = event.key === "ArrowDown" ? 1 : -1;
      mark(active < 0 && step < 0 ? found.length - 1 : (active + step + found.length) % found.length);
    }
  });
  // Keeps the text box's focus, so the list is not closed before a press on it counts.
  options.addEventListener("pointerdown", (event) => event.preventDefault());
  input.addEventListener("blur", close);
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    if (active >= 0) return pick(found[active]);
    if (!input.value.trim()) return input.focus();
    if (!(await look())) return;
    if (found.length) pick(found[0]);
    else {
      close();
      say(notFound(input.value));
    }
  });
}
