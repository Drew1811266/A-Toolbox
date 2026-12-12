import base64
import json
import os
import tempfile
from datetime import datetime
from hashlib import sha256
from html import escape
from importlib.resources import files
from pathlib import Path
from string import Template

from .library_tasks import FolderTask
from .messages import Message

ASSETS = files("a_toolbox").joinpath("assets")

LANGUAGES = {
    "en": "English",
    "zh-Hans": "简体中文",
    "es": "Español",
    "fr": "Français",
    "ja": "日本語",
    "ko": "한국어",
}

INPUT_LABELS = {
    "image": "Images",
    "audio": "Audio",
    "video": "Video",
    "document": "Documents",
    "text": "Text",
    "url": "Web links",
    "folder": "Folders",
    "other": "Other files",
}
INPUT_EXTENSIONS = {
    "image": "jpg jpeg png webp gif bmp tiff tif avif heic heif svg ico jxl",
    "audio": "wav mp3 flac m4a aac aif aiff ogg opus wma",
    "video": "mp4 mov webm mkv avi m4v mpg mpeg wmv",
    "document": "doc docx odt pdf rtf xls xlsx ods ppt pptx odp epub",
    "text": "txt md markdown csv tsv json jsonl xml yaml yml html htm log srt vtt",
}
KIND_BY_EXTENSION = {
    ext: kind
    for kind, extensions in INPUT_EXTENSIONS.items()
    for ext in extensions.split()
}
STATES = {
    "Ready": "ready",
    "Needs setup": "setup",
    "Disabled": "disabled",
    "Unavailable": "unavailable",
}


def copy_text(value):
    """Mark a leaf of visible text and preserve any literal interpolation values."""
    if not value:
        return ""
    attributes = "data-i18n"
    if isinstance(value, Message):
        values = escape(json.dumps(value.values, ensure_ascii=False))
        attributes += f' data-key="{escape(value.template)}" data-values="{values}"'
    return f"<span {attributes}>{escape(value)}</span>"


def parameter_html(name, schema, required):
    """Show common constraints inline and preserve other JSON Schema rules."""
    rule = dict(schema) if isinstance(schema, dict) else {}
    description = rule.pop("description", "")
    kind = rule.pop("type", "")
    kind = (
        " / ".join(map(copy_text, kind)) if isinstance(kind, list) else copy_text(kind)
    )
    labels = {
        "enum": "Choices",
        "default": "Default",
        "minimum": "Minimum",
        "maximum": "Maximum",
        "minLength": "Minimum length",
        "maxLength": "Maximum length",
    }
    facts = []
    for key, label in labels.items():
        if key in rule:
            value = rule.pop(key)
            values = value if key == "enum" else [value]
            formatted = ", ".join(
                escape(v if isinstance(v, str) else json.dumps(v, ensure_ascii=False))
                for v in values
            )
            facts.append(f"<span>{copy_text(label)} <code>{formatted}</code></span>")
    details = ""
    if rule or isinstance(schema, bool):
        remaining = rule if isinstance(schema, dict) else schema
        details = (
            f"<pre>{escape(json.dumps(remaining, ensure_ascii=False, indent=2))}</pre>"
        )
    requirement = "Required" if required else "Optional"
    kind_label = f" · {kind}" if kind else ""
    return (
        f'<div class="parameter"><dt><code>{escape(name)}</code>'
        f"<small>{copy_text(requirement)}{kind_label}</small></dt>"
        f'<dd>{copy_text(description)}<div class="facts">{"".join(facts)}</div>{details}</dd></div>'
    )


def conversion_list(routes):
    if not routes:
        return ""
    items = []
    for route in routes:
        source, target = escape(route["source"]), escape(route["target"])
        state = route["state"]
        details = " ".join(
            copy_text(route[k]) for k in ("constraints", "losses") if route[k]
        )
        hint = (
            f'<p class="route-hint">{copy_text(route["hint"])}</p>'
            if route["hint"]
            else ""
        )
        items.append(
            f'<li data-route-source="{source}" data-route-target="{target}" '
            f'data-target-suffix="{escape(route["suffix"])}" '
            f'data-extensions="{escape(" ".join(route["extensions"]))}" '
            f'data-state="{escape(state)}" data-status-class="{STATES[state]}">'
            f"<div><b>{source.upper()} → {target.upper()}</b> "
            f'<span class="status status-{STATES[state]}">{copy_text(state)}</span></div>'
            f"<p>{details}</p>{hint}</li>"
        )
    return f'<h3 data-i18n>Supported conversions</h3><ul class="conversion-list">{"".join(items)}</ul>'


def video_site_list(entry):
    if not entry.site_hints:
        return ""
    items = []
    for site in entry.public()["sites"]:
        hint = (
            f'<p class="route-hint">{copy_text(site["hint"])}</p>'
            if site["hint"]
            else ""
        )
        pilot = " · " + copy_text("Pilot") if site["qualification"] == "pilot" else ""
        items.append(
            f'<li data-video-site="{escape(site["id"])}"><b>{escape(site["name"])}</b>'
            f" · {copy_text(site['state'])}{pilot}{hint}</li>"
        )
    return (
        '<h3 data-i18n>Video platforms</h3><ul class="conversion-list">'
        + "".join(items)
        + "</ul>"
    )


def mode_list(entry):
    if not entry.mode_hints:
        return ""
    items = []
    for mode in entry.public()["modes"]:
        title = {
            "text": "Written content",
            "visual": "Images and video frames",
            "native": "Embedded text",
            "ocr": "Printed English OCR",
        }[mode["name"]]
        hint = (
            f'<p class="route-hint">{copy_text(mode["hint"])}</p>'
            if mode["hint"]
            else ""
        )
        items.append(
            f'<li data-search-mode="{mode["name"]}"><b>{copy_text(title)}</b> · {copy_text(mode["state"])}{hint}</li>'
        )
    heading = (
        "Search modes" if entry.task.name == "asset_search" else "Extraction methods"
    )
    return (
        f'<h3 data-i18n>{heading}</h3><ul class="conversion-list">'
        + "".join(items)
        + "</ul>"
    )


def example_html(provider, operation):
    if (provider, operation) == ("image", "image_remove_background"):
        tiles = []
        for direction, caption, filename, mime, alt in (
            (
                "Input",
                "JPEG",
                "example-mug.jpg",
                "jpeg",
                "Blue mug on a wooden surface",
            ),
            (
                "Output",
                "Transparent PNG",
                "example-mug-cutout.png",
                "png",
                "The same blue mug with its background removed",
            ),
        ):
            encoded = base64.b64encode(ASSETS.joinpath(filename).read_bytes()).decode(
                "ascii"
            )
            label = caption if caption == "JPEG" else copy_text(caption)
            tiles.append(
                f"<figure><figcaption>{copy_text(direction)} · {label}</figcaption>"
                f'<img width="640" height="512" class="sample-{mime}" alt="{alt}" data-i18n-alt '
                f'src="data:image/{mime};base64,{encoded}"></figure>'
            )
    elif (provider, operation) == ("library", "document_extract"):
        sample = json.loads(ASSETS.joinpath("example-citations.json").read_bytes())[
            "pages"
        ][1]
        page = sample["page"]
        source_lines = []
        cited_lines = []
        for line in sample["lines"]:
            name, price = line["text"].rsplit(" ", 1)
            source_lines.append(
                f"<li><span>{escape(name)}</span> <span>{escape(price)}</span></li>"
            )
            citation = Message(
                "Page {page} · Line {line}", page=page, line=line["line"]
            )
            cited_lines.append(
                f'<li><small>{copy_text(citation)}</small><p lang="en">{escape(line["text"])}</p></li>'
            )
        tiles = [
            (
                f'<figure><figcaption>{copy_text("Input")} · PDF</figcaption><div class="paper">'
                f"<small>{copy_text(Message('Page {page}', page=page))}</small>"
                f'<ul class="source-lines" lang="en">{"".join(source_lines)}</ul></div></figure>'
            ),
            (
                f"<figure><figcaption>{copy_text('Output')} · {copy_text('Cited lines')}</figcaption>"
                f'<ul class="cited-lines">{"".join(cited_lines)}</ul></figure>'
            ),
        ]
    else:
        return ""
    return (
        '<section class="example"><h3 data-i18n>Example</h3><div class="examples">'
        + "".join(tiles)
        + "</div></section>"
    )


def task_html(entry, index, kinds, inputs, outputs, routes):
    task = entry.task
    state = escape(entry.state)
    schema = entry.input_schema
    parameters = "".join(
        parameter_html(name, rule, name in schema["required"])
        for name, rule in schema["properties"].items()
    )
    hint = ""
    if entry.hint or routes:
        selected_hint = '<span class="selected-hint" hidden></span>' if routes else ""
        hidden = "" if entry.hint else " hidden"
        hint = f'<span class="remedy" id="hint-{index}"{hidden}>{copy_text(entry.hint)}{selected_hint}</span>'
    kind = kinds[0] if len(kinds) == 1 else "other"
    icon = {
        "image_resize": "resize",
        "image_remove_background": "image",
        "image_convert": "convert",
        "video_convert": "convert",
        "audio_convert": "convert",
        "document_convert": "convert",
        "asset_inspect": "inspect",
        "asset_search": "folder",
        "video_download": "download",
        "video_detect_cuts": "cuts",
        "media_generate_subtitles": "captions",
        "document_extract": "document",
        "text_to_speech": "audio",
        "html_render_video": "video",
    }.get(task.name, kind)
    badge, badge_class = entry.state, STATES.get(entry.state, "unavailable")
    if len({route["state"] for route in routes}) > 1:
        badge = Message(
            "{ready} of {total} ready",
            ready=sum(route["state"] == "Ready" for route in routes),
            total=len(routes),
        )
        badge_class = "setup"
    example = example_html(entry.provider.id, task.name)
    modes = mode_list(entry)
    mode_setup = any(entry.mode_hints.values())
    formats = f"""<div class="route">
        <div class="from"><b data-i18n>Input</b>{copy_text(task.input_label)}</div>
        <div class="to"><b data-i18n>Output</b>{copy_text(task.output_label)}</div>
{'<p class="selected-conversions" hidden></p>' if routes else ""}
      </div>"""
    return f"""
    <details class="task" data-operation="{escape(task.name)}" data-state="{state}"
             data-kinds="{" ".join(kinds)}" data-inputs="{escape(" ".join(inputs))}" data-outputs="{escape(" ".join(outputs))}">
      <summary aria-controls="detail-{index}" aria-describedby="state-{index}">
        <svg class="icon task-symbol" aria-hidden="true"><use href="#icon-{icon}"/></svg>
        <span class="task-label"><strong id="title-{index}" data-i18n>{escape(task.title)}</strong></span>
        <svg class="icon chevron" aria-hidden="true"><use href="#icon-next"/></svg>
      </summary>
      <div class="task-details" id="detail-{index}">
        <h2 class="detail-title" tabindex="-1" data-i18n>{escape(task.title)}</h2>
        <span class="status status-{badge_class}" id="state-{index}">
          <span class="status-dot" aria-hidden="true"></span>{copy_text(badge)}</span>
{hint}
        <p class="description" data-i18n>{escape(task.description)}</p>
{modes if mode_setup else ""}
{example or formats}
        <dl class="identity"><div><dt data-i18n>Agent tool</dt><dd><code>{escape(task.name)}</code></dd></div>
          <div><dt data-i18n>Plug-in</dt><dd><code>{escape(entry.provider.id)}</code></dd></div></dl>
{conversion_list(routes)}
{video_site_list(entry)}
{"" if mode_setup else modes}
        <h3 data-i18n>Parameters</h3><dl class="parameters">{parameters}</dl>
{formats if example else ""}
      </div>
    </details>"""


def render(registry, *, preview=False):
    installed_kinds = set()
    rows = []
    for index, entry in enumerate(registry.rows):
        routes = entry.public().get("routes", [])
        if routes:
            inputs = dict.fromkeys(
                ext for route in routes for ext in route["extensions"]
            )
            outputs = dict.fromkeys(route["suffix"] for route in routes)
        else:
            inputs = entry.task.formats
            outputs = dict.fromkeys(fmt[0] for fmt in inputs.values())
        if entry.task.source_key == "url":
            inputs = ()
            kinds = ["url"]
        elif isinstance(entry.task, FolderTask):
            inputs = ()
            kinds = ["folder"]
        else:
            present = {KIND_BY_EXTENSION.get(ext.lower(), "other") for ext in inputs}
            kinds = [kind for kind in INPUT_LABELS if kind in present]
        installed_kinds.update(kinds)
        rows.append(task_html(entry, index, kinds, inputs, outputs, routes))

    total = len(rows)
    ready = sum(row.state == "Ready" for row in registry.rows)
    filters = [("all", "All input types")]
    filters.extend(
        (kind, label) for kind, label in INPUT_LABELS.items() if kind in installed_kinds
    )
    issues = ""
    if registry.issues:
        notices = "".join(
            f"<li><strong>{escape(issue['provider'])}</strong> {copy_text(issue['reason'])}</li>"
            for issue in registry.issues
        )
        issues = f'<section class="issues" aria-labelledby="issues-title"><h2 id="issues-title" data-i18n>Plug-in issues</h2><ul>{notices}</ul></section>'
    template = Template(ASSETS.joinpath("catalog.html").read_text(encoding="utf-8"))
    translations = {
        code: json.loads(
            ASSETS.joinpath("locales", code + ".json").read_text(encoding="utf-8")
        )
        for code in LANGUAGES
        if code != "en"
    }
    snapshot = copy_text("Example installation")
    if not preview:
        checked = datetime.now().astimezone()
        snapshot = (
            f'{copy_text("Availability checked")}<time datetime="{checked.isoformat(timespec="seconds")}">'
            f"{escape(checked.strftime('%d %b %Y, %H:%M %z'))}</time>"
        )
    return template.substitute(
        styles=ASSETS.joinpath("catalog.css").read_text(encoding="utf-8"),
        icons=ASSETS.joinpath("catalog-icons.svg").read_text(encoding="utf-8"),
        script=ASSETS.joinpath("catalog.js").read_text(encoding="utf-8"),
        translations=json.dumps(
            translations, ensure_ascii=False, separators=(",", ":")
        ).replace("<", r"\u003c"),
        languages="".join(
            f'<option value="{code}" lang="{code}">{label}</option>'
            for code, label in LANGUAGES.items()
        ),
        rows="\n".join(rows),
        total=total,
        ready=ready,
        result_count=f"{total} {'task' if total == 1 else 'tasks'}",
        list_hidden="" if total else " hidden",
        no_tasks=""
        if total
        else '<p class="unregistered" data-i18n>No tasks are registered.</p>',
        kind_options="".join(
            f'<option value="{kind}" data-i18n>{label}</option>'
            for kind, label in filters
        ),
        status_options="".join(
            f'<option value="{escape(state)}" data-i18n>{escape(state)}</option>'
            for state in dict.fromkeys([*STATES, *(r.state for r in registry.rows)])
        ),
        snapshot=snapshot,
        issues=issues,
    )


def save_catalog(registry, workspace):
    default = Path.home() / ".cache"
    cache = Path(
        os.environ.get("LOCALAPPDATA") or os.environ.get("XDG_CACHE_HOME") or default
    )
    folder = cache / "A-Toolbox" / sha256(os.fsencode(workspace)).hexdigest()[:16]
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / "supported-tasks.html"
    with tempfile.NamedTemporaryFile(
        "w", encoding="utf-8", dir=folder, delete=False
    ) as stream:
        temp = Path(stream.name)
        try:
            stream.write(render(registry))
        except BaseException:
            stream.close()
            temp.unlink(missing_ok=True)
            raise
    try:
        temp.replace(target)
    finally:
        temp.unlink(missing_ok=True)
    return target
