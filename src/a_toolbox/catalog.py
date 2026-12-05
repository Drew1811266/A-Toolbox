import os
import tempfile
from datetime import datetime
from hashlib import sha256
from html import escape
from importlib.resources import files
from pathlib import Path
from string import Template


def render(registry):
    def cell(label, body):
        return f'<td role="cell"><span class="mobile-label" aria-hidden="true">{label}</span><span>{body}</span></td>'

    rows = []
    for entry in registry.rows:
        task = entry.task
        state = escape(entry.state)
        cls = "status" if entry.state == "Ready" else "status setup"
        hint = f'<span class="hint">{escape(entry.hint)}</span>' if entry.hint else ""
        status = f'<span class="{cls}">{state}</span>{hint}'
        rows.append(
            f'<tr role="row" data-operation="{escape(task.name)}" data-state="{state}">'
            f'<th scope="row" role="rowheader">{escape(task.title)}<span class="detail">{escape(task.description)}</span></th>'
            + cell("Input", escape(task.input_label))
            + cell("Output", escape(task.output_label))
            + cell("Availability", status)
            + "</tr>"
        )
    issues = "".join(
        f"<p>{escape(issue['provider'])}: {escape(issue['reason'])}</p>"
        for issue in registry.issues
    )
    template = Template(
        files("a_toolbox").joinpath("assets/catalog.html").read_text(encoding="utf-8")
    )
    checked = datetime.now().astimezone()
    return template.substitute(
        rows="\n".join(rows),
        timestamp=checked.isoformat(timespec="seconds"),
        checked=escape(checked.strftime("%d %b %Y, %H:%M %z")),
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
