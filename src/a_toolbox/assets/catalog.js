(() => {
  "use strict";

  const search = document.getElementById("task-search");
  const fileType = document.getElementById("file-type");
  const availability = document.getElementById("availability");
  const reset = document.getElementById("reset");
  const list = document.getElementById("task-list");
  const count = document.getElementById("result-count");
  const heading = document.getElementById("group-title");
  const empty = document.getElementById("no-match");
  const buttons = Array.from(document.querySelectorAll("button[data-kind]"));
  // Fold Latin accents for search while keeping voiced kana and composing Hangul.
  const fold = text => text.normalize("NFKD").replace(/(\p{Script=Latin})\p{M}+/gu, "$1")
    .normalize("NFC").replace(/[‘’]/g, "'").toLowerCase().trim();

  const settings = document.getElementById("settings");
  const language = document.getElementById("language");
  const sessionNote = document.getElementById("session-language");
  const packs = JSON.parse(document.getElementById("language-packs").textContent);
  const locales = Array.from(language.options, option => option.value);
  const storageKey = "a-toolbox.catalog.language";
  const messages = Array.from(document.querySelectorAll("[data-i18n]"), element => ({
    element,
    source: element.dataset.key || element.textContent,
    values: element.dataset.values ? JSON.parse(element.dataset.values) : null
  }));
  const attributes = [["[data-i18n-aria]", "aria-label"], ["[data-i18n-placeholder]", "placeholder"]]
    .flatMap(([selector, attribute]) => Array.from(document.querySelectorAll(selector), element =>
      [element, attribute, element.getAttribute(attribute)]));
  let locale = "en";
  let plurals = new Intl.PluralRules(locale);
  let numbers = new Intl.NumberFormat(locale);

  function translate(source, target = locale) {
    const pack = packs[target];
    return pack && Object.hasOwn(pack, source) ? pack[source] : source;
  }

  function format(source, values) {
    return translate(source).replace(/\{(\w+)\}/g, (match, key) => {
      if (!Object.hasOwn(values, key)) return match;
      // Only the diagnostic prose is translatable. Names, codes and commands are literals.
      return key === "reason" ? translate(values[key]) : values[key];
    });
  }

  const kindLabels = new Map(Array.from(fileType.options, option => [option.value, option.text]));
  const tasks = Array.from(list.querySelectorAll(".task"), element => {
    const {operation, inputs, outputs, kinds, state} = element.dataset;
    const groups = kinds.split(" ");
    const labels = [
      ...Array.from(element.querySelectorAll(".task-label [data-i18n], .route [data-i18n]"), label => label.textContent),
      ...groups.map(kind => kindLabels.get(kind))
    ];
    const terms = new Set([operation, inputs, outputs, kinds]);
    for (const label of labels) {
      for (const code of locales) terms.add(translate(label, code));
    }
    const routes = Array.from(element.querySelectorAll("[data-route-target]"), row => ({
      row, ...row.dataset, extensions: row.dataset.extensions.split(" "), hint: row.querySelector(".route-hint")
    }));
    for (const route of routes) {
      terms.add(route.routeSource);
      terms.add(route.routeTarget);
    }
    return {element, state, routes, kinds: groups, inputs: inputs.split(" "), text: fold([...terms].join(" "))};
  });
  const toolNames = new Set(tasks.map(task => fold(task.element.dataset.operation)));
  const extensions = new Set(tasks.flatMap(task => [...task.inputs, ...task.element.dataset.outputs.split(" ")]));
  const formats = new Set([...extensions].filter(Boolean));
  for (const task of tasks) {
    for (const route of task.routes) {
      formats.add(route.routeSource);
      formats.add(route.routeTarget);
    }
  }

  function filterRoutes(task, suffix, formatWords, state) {
    const matches = [];
    for (const route of task.routes) {
      const tokens = [...route.extensions, route.routeSource, route.routeTarget, route.targetSuffix];
      route.row.hidden = Boolean((suffix && !route.extensions.includes(suffix)) || (state && route.state !== state)
        || !formatWords.every(word => tokens.includes(word)));
      if (!route.row.hidden) matches.push(route);
    }
    const summary = task.element.querySelector("summary");
    const remedy = summary.querySelector(".remedy");
    const generalHint = remedy.querySelector("[data-i18n]");
    const selectedHint = remedy.querySelector(".selected-hint");
    const hints = new Set(matches.map(route => route.hint?.textContent || ""));
    const specific = hints.size === 1;
    selectedHint.textContent = specific ? matches[0].hint?.textContent || "" : "";
    selectedHint.hidden = !selectedHint.textContent;
    if (generalHint) generalHint.hidden = specific;
    remedy.hidden = selectedHint.hidden && (!generalHint || generalHint.hidden);
    const selected = summary.querySelector(".selected-conversions");
    const mixed = new Set(matches.map(route => route.state)).size > 1;
    selected.hidden = !(suffix || formatWords.length || state || mixed);
    for (const label of summary.querySelectorAll(".from, .to")) label.hidden = !selected.hidden;
    selected.textContent = matches.map(r => r.routeSource.toUpperCase() + " → " + r.routeTarget.toUpperCase()
      + (mixed ? " (" + translate(r.state) + ")" : "")).join(" · ");
    const displayed = matches.find(r => r.state === "Ready") || matches[0];
    if (displayed) {
      const badge = summary.querySelector(".status");
      badge.className = "status status-" + (mixed ? "setup" : displayed.statusClass);
      badge.querySelector("[data-i18n]").textContent = mixed ? format("{ready} of {total} ready", {
        ready: numbers.format(matches.filter(route => route.state === "Ready").length), total: numbers.format(matches.length)
      }) : translate(displayed.state);
    }
    return matches.length > 0;
  }

  function update() {
    const kind = fileType.value;
    const query = fold(search.value);
    const words = query.split(/\s+/);
    // A filename identifies an input. A plain format name can also match an output.
    const suffix = /(?:^|\S)\.([a-z0-9]{1,12})$/.exec(query)?.[1];
    const filename = suffix && extensions.has(suffix) && !toolNames.has(query);
    const formatWords = filename ? [] : words.filter(word => formats.has(word));
    let visible = 0;

    for (const task of tasks) {
      const stateMatches = task.routes.length
        ? filterRoutes(task, filename ? suffix : "", formatWords, availability.value)
        : !availability.value || task.state === availability.value;
      const matches = (kind === "all" || task.kinds.includes(kind))
        && stateMatches
        && (filename ? task.inputs.includes(suffix) : words.every(word => task.text.includes(word)));
      task.element.hidden = !matches;
      if (matches) visible += 1;
    }

    for (const button of buttons) {
      button.setAttribute("aria-pressed", String(button.dataset.kind === kind));
    }
    heading.textContent = kind === "all" ? translate("All tasks") : fileType.selectedOptions[0].text;
    const countMessage = plurals.select(visible) === "one" ? "{count} task" : "{count} tasks";
    count.textContent = format(countMessage, {count: numbers.format(visible)});
    list.hidden = visible === 0;
    empty.hidden = visible > 0 || tasks.length === 0;
    reset.hidden = !query && !availability.value && kind === "all";
  }

  function applyLanguage(code) {
    locale = locales.includes(code) ? code : "en";
    language.value = locale;
    plurals = new Intl.PluralRules(locale);
    numbers = new Intl.NumberFormat(locale);
    document.documentElement.lang = locale;
    document.title = translate("Task library") + " · A-Toolbox";
    for (const {element, source, values} of messages) {
      element.textContent = values ? format(source, values) : translate(source);
      if (locale !== "en" && !Object.hasOwn(packs[locale], source)) element.lang = "en";
      else element.removeAttribute("lang");
    }
    for (const [element, attribute, source] of attributes) {
      element.setAttribute(attribute, translate(source));
    }
    for (const badge of document.querySelectorAll(".nav-count")) {
      badge.textContent = numbers.format(Number(badge.dataset.count));
    }
    const ready = document.querySelector(".readiness").dataset.ready;
    document.getElementById("readiness-text").textContent = format("{ready} of {total} ready", {
      ready: numbers.format(Number(ready)), total: numbers.format(tasks.length)
    });
    const time = document.querySelector(".snapshot time");
    if (time) {
      time.textContent = new Intl.DateTimeFormat(locale, {
        year: "numeric", month: "short", day: "numeric", hour: "2-digit", minute: "2-digit", timeZoneName: "short"
      }).format(new Date(time.dateTime));
    }
    update();
  }

  language.addEventListener("change", () => {
    applyLanguage(language.value);
    try {
      localStorage.setItem(storageKey, locale);
      sessionNote.hidden = true;
    } catch {
      sessionNote.hidden = false;
    }
  });
  settings.addEventListener("keydown", event => {
    if (event.key === "Escape" && settings.open) {
      settings.open = false;
      settings.querySelector("summary").focus();
    }
  });
  settings.addEventListener("focusout", event => {
    if (event.relatedTarget && !settings.contains(event.relatedTarget)) settings.open = false;
  });
  document.addEventListener("click", event => {
    if (settings.open && !settings.contains(event.target)) settings.open = false;
  });

  for (const button of buttons) {
    button.addEventListener("click", () => {
      fileType.value = button.dataset.kind;
      update();
    });
  }
  search.addEventListener("input", update);
  fileType.addEventListener("change", update);
  availability.addEventListener("change", update);
  reset.addEventListener("click", () => {
    search.value = "";
    fileType.value = "all";
    availability.value = "";
    update();
    search.focus();
  });

  let savedLanguage;
  try { savedLanguage = localStorage.getItem(storageKey); } catch { /* Local file storage can be disabled. */ }
  applyLanguage(savedLanguage);
  document.querySelectorAll("[data-enhance]").forEach(element => { element.hidden = false; });
})();
