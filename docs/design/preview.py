"""Regenerate the standalone example library from the built-in plug-in descriptors."""

from pathlib import Path
from types import SimpleNamespace

from a_toolbox.catalog import render
from a_toolbox.registry import DOWNLOAD_EXTRA_HINT, HTML_EXTRA_HINT, Row, builtins


def main():
    rows = []
    for provider in builtins():
        state, hint = "Ready", ""
        if provider.id == "documents":
            state, hint = (
                "Needs setup",
                "Install LibreOffice Writer or set engines.soffice.",
            )
        elif provider.id == "download":
            state, hint = "Needs setup", DOWNLOAD_EXTRA_HINT
        elif provider.id == "html":
            state, hint = "Needs setup", HTML_EXTRA_HINT
        for task in provider.tasks:
            rows.append(Row(provider, task, state, hint))
    page = render(SimpleNamespace(rows=rows, issues=[]), preview=True)
    Path(__file__).with_name("supported-tasks.html").write_text(page, encoding="utf-8")


if __name__ == "__main__":
    main()
