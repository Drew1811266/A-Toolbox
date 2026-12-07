"""Read native capability tables once for each binary and build in a discovery pass."""

import base64
import io
import json
import re
import subprocess
import sys
from collections import OrderedDict
from pathlib import Path
from threading import Lock
from time import monotonic
from xml.etree import ElementTree

from .routes import WRITER_FILTERS
from .writer_probe import qualify as qualify_writer


def binary_key(executable, build):
    path = Path(executable).resolve()
    stat = path.stat()
    return path, stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns, build


class Capabilities:
    def __init__(self, probe):
        self.probe = probe
        self._cache = {}

    def ffmpeg_table(self, executable, build, table):
        key = (binary_key(executable, build), table)
        if key not in self._cache:
            names = set()
            try:
                output = self.probe(executable, "-hide_banner", "-" + table)
            except (OSError, subprocess.SubprocessError):
                output = ""
            for line in output.splitlines():
                fields = line.split()
                if (
                    len(fields) >= 2
                    and re.fullmatch(r"[.A-Z|]+", fields[0])
                    and re.fullmatch(r"[\w,-]+", fields[1])
                ):
                    names.update(fields[1].split(","))
            self._cache[key] = names
        return self._cache[key]

    def ffmpeg_protocols(self, executable, build):
        key = (binary_key(executable, build), "protocols")
        if key not in self._cache:
            try:
                output = self.probe(executable, "-hide_banner", "-protocols")
            except (OSError, subprocess.SubprocessError):
                output = ""
            inputs, _, outputs = output.partition("Input:")[2].partition("Output:")
            self._cache[key] = {
                "input_protocol": set(inputs.split()),
                "output_protocol": set(outputs.split()),
            }
        return self._cache[key]

    def pillow(self, version):
        key = (binary_key(sys.executable, version), "pillow")
        if key not in self._cache:
            try:
                data = self.probe(sys.executable, "-m", "a_toolbox.capabilities")
                self._cache[key] = set(json.loads(data))
            except (OSError, subprocess.SubprocessError, ValueError, TypeError):
                self._cache[key] = set()
        return self._cache[key]

    def writer(self, executable, build, routes):
        program = Path(executable).resolve().parent
        identity = [binary_key(executable, build)]
        # The CLI can be a small launcher separate from the Writer implementation.
        for basename in (
            "soffice.bin",
            "swlo.dll",
            "mswordlo.dll",
            "mergedlo.dll",
            "libswlo.so",
            "libmswordlo.so",
            "libmergedlo.so",
            "libswlo.dylib",
            "libmswordlo.dylib",
            "libmergedlo.dylib",
        ):
            path = program / basename
            if path.is_file():
                identity.append(binary_key(path, build))
        installed = None
        for directory in (
            "share/registry",
            "Resources/registry",
            "Resources/share/registry",
        ):
            table = program.parent / directory / "writer.xcd"
            if table.is_file():
                try:
                    identity.append(binary_key(table, build))
                    installed = writer_table(table)
                except (OSError, ElementTree.ParseError):
                    pass  # A native fixture trial can still qualify an unindexed installation.
                break
        candidates = tuple(
            (r.source, r.target)
            for r in routes
            if installed is None or installed.issuperset(r.needs)
        )
        if not candidates:
            return frozenset()
        # Restarting or refreshing in a new process requalifies the installation. Repeated
        # in-process registries reuse recent trials while still observing binary/filter repairs.
        return recent_writer_trials(executable, tuple(identity), candidates)


_writer_results = OrderedDict()
_writer_lock = Lock()


def recent_writer_trials(executable, identity, candidates):
    key = (identity, candidates)
    with _writer_lock:
        cached = _writer_results.get(key)
        if cached and cached[0] > monotonic():
            _writer_results.move_to_end(key)
            return cached[1]
        flags = frozenset(qualify_writer(executable, candidates))
        _writer_results[key] = (monotonic() + 300, flags)
        _writer_results.move_to_end(key)
        if len(_writer_results) > 8:
            _writer_results.popitem(last=False)
        return flags


def writer_table(path):
    name = "{http://openoffice.org/2001/registry}name"
    flags = set()
    tree = ElementTree.parse(path)
    for component in tree.iter("{http://openoffice.org/2001/registry}component-data"):
        if component.get(name) != "Filter":
            continue
        for node in component.findall(f"node[@{name}='Filters']/node"):
            filter_name = node.get(name)
            if filter_name in WRITER_FILTERS.values():
                values = node.findtext(f"prop[@{name}='Flags']/value", "")
                for flag in {"IMPORT", "EXPORT"}.intersection(values.split()):
                    flags.add(f"writer.{flag.lower()}.{filter_name}")
    return flags


def pillow_codecs():
    from PIL import Image

    # Independent one-pixel source fixtures keep a missing writer from hiding a working reader.
    samples = {
        "jpeg": (
            "/9j/4AAQSkZJRgABAQAAAQABAAD/2wBDAAgGBgcGBQgHBwcJCQgKDBQNDAsLDBkSEw8U"
            "HRofHh0aHBwgJC4nICIsIxwcKDcpLDAxNDQ0Hyc5PTgyPC4zNDL/wAALCAABAAEBAREA"
            "/8QAFAABAAAAAAAAAAAAAAAAAAAAAf/EABQQAQAAAAAAAAAAAAAAAAAAAAD/2gAIAQEAAD8AH//Z"
        ),
        "png": "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAAAAAA6fptVAAAACklEQVR42mOoBwAAgQCAfhwpxwAAAABJRU5ErkJggg==",
    }
    flags = []
    for fmt, encoded in samples.items():
        try:
            with Image.open(
                io.BytesIO(base64.b64decode(encoded)), formats=[fmt.upper()]
            ) as image:
                image.load()
            flags.append("pillow.read." + fmt)
        except (OSError, ValueError, KeyError, ImportError, AttributeError):
            pass
        try:
            with Image.new("RGB", (1, 1)) as image:
                image.save(io.BytesIO(), format=fmt.upper())
            flags.append("pillow.write." + fmt)
        except (OSError, ValueError, KeyError, ImportError, AttributeError):
            pass
    return flags


if __name__ == "__main__":
    print(json.dumps(pillow_codecs()))
