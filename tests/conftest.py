import asyncio
import os
import re
import shutil
from pathlib import Path

import pytest

from a_toolbox.config import Settings
from a_toolbox.registry import Registry
from a_toolbox.runtime import Runtime

ROOT = Path(__file__).resolve().parents[1]
ASSETS = ROOT / "tests/fixtures/assets"


@pytest.fixture(scope="session")
def settings():
    config = ROOT / ".a-toolbox.local.toml"
    return Settings.load(ROOT, config if config.exists() else None)


@pytest.fixture(scope="session")
def registry(settings):
    return Registry(settings)


@pytest.fixture
def service(tmp_path, settings, registry):
    from dataclasses import replace

    result = Runtime(replace(settings, workspace=tmp_path), registry)
    for asset in ASSETS.iterdir():
        shutil.copyfile(asset, tmp_path / asset.name)
    return result


def require(service, name, *, path=None, target_format=None):
    row = next(row for row in service.registry.rows if row.task.name == name)
    status = row
    if path and target_format:
        suffix = Path(path).suffix.removeprefix(".").lower()
        status = next(
            (
                entry
                for entry in row.routes
                if suffix in entry.route.extensions
                and entry.route.target == target_format
            ),
            row,
        )
    if status.state != "Ready":
        if os.getenv("ATOOLBOX_REQUIRE_ALL"):
            pytest.fail(status.hint)
        pytest.skip(status.hint)


def invoke(service, name, **arguments):
    require(
        service,
        name,
        path=arguments.get("path"),
        target_format=arguments.get("target_format"),
    )
    return asyncio.run(service.call(name, arguments))


def read_srt(path):
    def ms(parts):
        h, m, s, milli = map(int, parts)
        return ((h * 60 + m) * 60 + s) * 1000 + milli

    records = []
    for i, block in enumerate(
        path.read_text(encoding="utf-8").strip().split("\n\n"), 1
    ):
        index, line, words = block.split("\n")
        match = re.fullmatch(
            r"(\d{2}):(\d{2}):(\d{2}),(\d{3}) --> (\d{2}):(\d{2}):(\d{2}),(\d{3})", line
        )
        assert int(index) == i and match and words.strip()
        start, end = ms(match.groups()[:4]), ms(match.groups()[4:])
        assert end > start >= (records[-1][1] if records else 0)
        records.append((start, end, words))
    return records
