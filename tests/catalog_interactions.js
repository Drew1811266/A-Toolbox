// Runs after the packaged catalog script in a temporary file opened by Chromium.
(() => {
  const byId = id => document.getElementById(id);
  const details = task => byId(task.querySelector("summary").getAttribute("aria-controls"));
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
    const video = ["asset_inspect", "media_generate_subtitles", "video_convert", "video_detect_cuts", "video_frame"];
    const image = ["asset_inspect", "image_convert", "image_remove_background", "image_resize"];
    const taskCount = document.querySelectorAll(".task").length;
    change("task-search", "Mp4");
    expect(...video, "video_download", "html_render_video");
    for (const term of [".mp4", "clips/rough cut.MP4"]) {
      change("task-search", term);
      expect(...video);
      check(byId("result-count").textContent === `${video.length} tasks`, "Result count");
    }
    change("availability", "Needs setup");
    expect("media_generate_subtitles");
    const subtitle = document.querySelector('[data-operation="media_generate_subtitles"]');
    check(subtitle.open && details(subtitle).querySelector(".remedy").innerText.includes("Install"), "Selected task setup hint");
    subtitle.querySelector("summary").click();
    check(subtitle.open && details(subtitle).innerText.includes("language"), "Tool details");
    check(details(subtitle).innerText.includes("Optional") && details(subtitle).innerText.includes("Required"), "Parameters");

    change("file-type", "audio");
    expect("media_generate_subtitles");
    check(byId("file-type").value === "audio", "Input filter");
    change("file-type", "other");
    expect();
    check(!byId("no-match").hidden && byId("task-list").hidden, "No-match state");
    check(byId("task-inspector").hidden && byId("task-inspector").childElementCount === 0, "Empty inspector");

    byId("reset").click();
    check(byId("result-count").textContent === `${taskCount} tasks` && byId("reset").hidden, "Clear filters");
    check(document.activeElement === byId("task-search"), "Keyboard focus after reset");
    change("file-type", "other");
    expect("notes.png");
    change("availability", "Disabled");
    expect("notes.png");
    byId("reset").click();

    const download = document.querySelector('[data-operation="video_download"]');
    change("file-type", "url");
    expect("video_download");
    check(byId("file-type").value === "url", "Web links filter");
    change("availability", "Ready");
    expect();
    change("availability", "Needs setup");
    download.querySelector("summary").click();
    check(details(download).querySelector(".identity code").textContent === "video_download", "Download MCP tool name");
    check(details(download).querySelector(".parameters dt code").textContent === "url", "Download URL parameter");
    const setupHints = new Set();
    for (const [locale, verb, network] of [
      ["en", "download", "Internet"],
      ["zh-Hans", "下载", "互联网"],
      ["es", "descargar", "Internet"],
      ["fr", "télécharger", "Internet"],
      ["ja", "ダウンロード", "インターネット"],
      ["ko", "다운로드", "인터넷"],
    ]) {
      change("task-search", verb);
      expect("video_download");
      change("language", locale);
      check(details(download).querySelector(".description").textContent.includes(network), "Download internet requirement in " + locale);
      check(details(download).querySelector(".from").textContent.includes("YouTube") && details(download).querySelector(".to").textContent.includes("MP4"),
        "Download input and output in " + locale);
      const hint = details(download).querySelector(".remedy").innerText;
      check(hint.includes("yt-dlp") && hint.includes("EJS") && hint.includes("download"), "Dependency names in " + locale);
      setupHints.add(hint);
      change("task-search", "video_download");
      expect("video_download");
    }
    check(setupHints.size === 6, "Translated download setup hints");
    change("language", "en");
    byId("reset").click();

    change("file-type", "folder");
    expect("asset_search");
    byId("reset").click();
    change("task-search", "png");
    check(visible().split(" ").includes("video_frame"), "Find a produced format");
    change("task-search", "sample.png");
    expect(...image);
    change("task-search", "captions.srt");
    expect();
    change("task-search", "notes.png");
    expect("notes.png");
    change("task-search", "video_frame");
    expect("video_frame");
    change("task-search", "english subtitles");
    expect("media_generate_subtitles");

    const language = byId("language");
    check(language && language.closest("#settings"), "Language control in Settings");
    check(document.documentElement.lang === "en" && language.value === "en", "English first launch");
    check(Array.from(language.options, o => o.text).join("|") === "English|简体中文|Español|Français|日本語|한국어", "Language names");
    byId("settings").querySelector("summary").click();
    change("availability", "Needs setup");
    change("file-type", "video");
    for (const [locale, title, query, status] of [
      ["zh-Hans", "任务库", "字幕", "需要设置"],
      ["es", "Biblioteca de tareas", "subtítulos", "Requiere configuración"],
      ["ja", "タスクライブラリ", "字幕", "要設定"],
      ["ko", "작업 라이브러리", "자막", "설정 필요"],
      ["fr", "Bibliothèque de tâches", "sous-titres", "Configuration requise"],
    ]) {
      change("task-search", "MP4");
      change("language", locale);
      check(document.documentElement.lang === locale && document.querySelector("h1").textContent === title, "Localized heading for " + locale);
      check(byId("task-search").value === "MP4" && byId("file-type").value === "video" && byId("availability").value === "Needs setup", "Filters survived switch");
      check(subtitle.open && details(subtitle).querySelector(".status").textContent.trim() === status, "Open details and translated availability");
      const hint = details(subtitle).querySelector(".remedy").innerText;
      const install = {"zh-Hans": "安装", es: "Instala ", fr: "Installez ", ja: "インストール", ko: "설치"};
      check(hint.includes(install[locale]) && hint.includes("engines.whisper-cli"), "Localized setup for " + locale);
      check(!details(subtitle).querySelector(".parameters").innerText.includes("Spoken language."), "Parameter help translated");
      change("task-search", query);
      expect("media_generate_subtitles");
      change("task-search", "english subtitles");
      expect("media_generate_subtitles");
    }
    byId("reset").click();
    change("task-search", "カイト");
    expect();
    change("task-search", "ガイド".normalize("NFD"));
    expect("notes.png");
    change("task-search", "자막".normalize("NFD"));
    expect("media_generate_subtitles", "asset_search");
    change("task-search", "media_generate_subtitles");
    expect("media_generate_subtitles");
    change("task-search", "image d'une video");
    expect("video_frame");
    check(details(subtitle).querySelector(".identity code").textContent === "media_generate_subtitles", "Exact MCP identifier");
    check(details(subtitle).querySelector(".parameters").textContent.includes("en"), "Exact language argument");
    change("task-search", "Export project notes");
    expect("notes.png");
    const extension = document.querySelector('[data-operation="notes.png"]');
    check(extension.querySelector(".task-label strong").lang === "en", "Fallback language on extension copy");
    check(details(extension).querySelector(".remedy").textContent === "Activez l’extension project dans la configuration du projet.", "Translated plug-in hint with literal provider ID");
    change("task-search", "no-such-format");
    check(byId("result-count").textContent === "0 tâche" && !byId("no-match").hidden, "French empty result");
    byId("settings").open = true;
    language.focus();
    byId("task-search").focus();
    check(!byId("settings").open, "Settings closes when keyboard focus moves to search");
    change("language", "en");
    check(subtitle.querySelector(".task-label strong").textContent === "Generate multilingual subtitles", "Return to English");
    document.documentElement.dataset.check = "passed";
  } catch (error) {
    document.documentElement.dataset.check = error.message;
  }
})();
