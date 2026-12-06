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
  const fold = text => text.normalize("NFKC").toLowerCase().trim();

  const tasks = Array.from(list.querySelectorAll(".task"), element => {
    const {operation, inputs, outputs, kinds, state} = element.dataset;
    const terms = [
      operation, inputs, outputs, kinds, element.querySelector(".task-label").textContent,
      element.querySelector(".route").textContent
    ];
    return {element, state, kinds: kinds.split(" "), inputs: inputs.split(" "), text: fold(terms.join(" "))};
  });
  const toolNames = new Set(tasks.map(task => fold(task.element.dataset.operation)));
  const extensions = new Set(tasks.flatMap(task => [...task.inputs, ...task.element.dataset.outputs.split(" ")]));

  function update() {
    const kind = fileType.value;
    const query = fold(search.value);
    const words = query.split(/\s+/);
    // A filename identifies an input. A plain format name can also match an output.
    const suffix = /(?:^|\S)\.([a-z0-9]{1,12})$/.exec(query)?.[1];
    const filename = suffix && extensions.has(suffix) && !toolNames.has(query);
    let visible = 0;

    for (const task of tasks) {
      const matches = (kind === "all" || task.kinds.includes(kind))
        && (!availability.value || task.state === availability.value)
        && (filename ? task.inputs.includes(suffix) : words.every(word => task.text.includes(word)));
      task.element.hidden = !matches;
      if (matches) visible += 1;
    }

    for (const button of buttons) {
      button.setAttribute("aria-pressed", String(button.dataset.kind === kind));
    }
    heading.textContent = kind === "all" ? "All tasks" : fileType.selectedOptions[0].text;
    count.textContent = String(visible) + (visible === 1 ? " task" : " tasks");
    list.hidden = visible === 0;
    empty.hidden = visible > 0 || tasks.length === 0;
    reset.hidden = !query && !availability.value && kind === "all";
  }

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

  update();
  document.querySelectorAll("[data-enhance]").forEach(element => { element.hidden = false; });
})();
