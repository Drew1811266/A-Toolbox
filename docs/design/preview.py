"""Regenerate the standalone example library from the built-in plug-in descriptors."""

from pathlib import Path
from types import SimpleNamespace

from a_toolbox.catalog import render
from a_toolbox.registry import Row, builtins


def main():
    rows = [
        Row(provider, task, "Ready", "")
        for provider in builtins()
        for task in provider.tasks
    ]
    for row in rows:
        if row.task.name == "document_to_pdf":
            row.state = "Needs setup"
            row.hint = "Install LibreOffice Writer or set engines.soffice."
    page = render(SimpleNamespace(rows=rows, issues=[]), preview=True)
    Path(__file__).with_name("supported-tasks.html").write_text(page, encoding="utf-8")


if __name__ == "__main__":
    main()
