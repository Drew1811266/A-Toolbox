// Runs after the packaged catalog script in a temporary file opened by Chromium.
(() => {
  const byId = id => document.getElementById(id);
  const visible = () => Array.from(document.querySelectorAll(".task:not([hidden])"),
    task => task.dataset.operation).sort().join(" ");
  const check = (condition, message) => { if (!condition) throw new Error(message); };
  const expect = (...names) => check(visible() === names.sort().join(" "), "Visible tasks: " + visible());
  const change = (id, value) => {
    const control = byId(id);
    control.value = value;
    control.dispatchEvent(new Event(id === "task-search" ? "input" : "change"));
  };

  try {
    const video = ["media_generate_subtitles", "video_detect_cuts", "video_frame"];
    for (const term of ["Mp4", ".mp4", "clips/rough cut.MP4"]) {
      change("task-search", term);
      expect(...video);
      check(byId("result-count").textContent === "3 tasks", "Result count");
    }
    change("availability", "Needs setup");
    expect("media_generate_subtitles");
    const subtitle = document.querySelector('[data-operation="media_generate_subtitles"]');
    check(!subtitle.open && subtitle.querySelector(".remedy").innerText.includes("Install"), "Setup hint");
    subtitle.querySelector("summary").click();
    check(subtitle.open && subtitle.innerText.includes("language"), "Tool details");
    check(subtitle.innerText.includes("Optional") && subtitle.innerText.includes("Required"), "Parameters");

    document.querySelector('button[data-kind="audio"]').click();
    expect("media_generate_subtitles");
    check(byId("file-type").value === "audio", "Desktop filter updates mobile filter");
    change("file-type", "other");
    expect();
    check(!byId("no-match").hidden && byId("task-list").hidden, "No-match state");
    check(document.querySelector('button[data-kind="other"]').getAttribute("aria-pressed") === "true",
      "Mobile filter updates desktop filter");

    byId("reset").click();
    check(byId("result-count").textContent === "9 tasks" && byId("reset").hidden, "Clear filters");
    check(document.activeElement === byId("task-search"), "Keyboard focus after reset");
    change("file-type", "other");
    expect("notes.png");
    change("availability", "Disabled");
    expect("notes.png");
    byId("reset").click();

    change("task-search", "png");
    check(visible().split(" ").includes("video_frame"), "Find a produced format");
    change("task-search", "sample.png");
    expect("image_remove_background", "image_resize");
    change("task-search", "captions.srt");
    expect();
    change("task-search", "notes.png");
    expect("notes.png");
    change("task-search", "video_frame");
    expect("video_frame");
    change("task-search", "english subtitles");
    expect("media_generate_subtitles");
    document.documentElement.dataset.check = "passed";
  } catch (error) {
    document.documentElement.dataset.check = error.message;
  }
})();
