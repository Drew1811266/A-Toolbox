"""An independently installable provider using the version 1 worker interface."""

import json

from a_toolbox.contracts import Product, ToolError


def run(operation, source, output, arguments, context):
    try:
        text = source.read_bytes().decode("utf-8")
    except UnicodeDecodeError as exc:
        raise ToolError("invalid_file", "Save the source as UTF-8 text.") from exc
    counts = {"characters": len(text), "lines": len(text.splitlines())}
    output.write_text(json.dumps(counts), encoding="utf-8")
    if json.loads(output.read_bytes()) != counts:
        raise ToolError("invalid_output", "The exported counts could not be verified.")
    return Product(counts, "a-toolbox-text-stats", "0.1.0")
