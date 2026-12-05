"""Cooperative marker plus an ordinary child process for lifecycle tests."""

import subprocess
import sys
import time

from a_toolbox.contracts import Product, ToolError


def run(operation, source, output, arguments, context):
    mode = arguments["mode"]
    if mode == "wait":
        child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
        (source.parent / "test-child.pid").write_text(str(child.pid))
        time.sleep(60)
    if mode == "partial":
        output.write_bytes(b"partial")
        raise ToolError("conversion_failed", "Example converter stopped.")
    if mode == "large":
        (output.parent / "work-in-progress.txt").write_bytes(
            bytes(context.max_output_bytes + 1)
        )
        time.sleep(60)
    output.write_text("complete", encoding="utf-8")
    return Product({"complete": True}, "test", "1")
