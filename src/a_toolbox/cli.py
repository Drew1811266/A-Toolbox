import argparse
import asyncio
import json
import webbrowser
from pathlib import Path

from . import models
from .config import Settings
from .registry import Registry


def main():
    parser = argparse.ArgumentParser(
        prog="a-toolbox", description="Local asset exports for AI agents"
    )
    commands = parser.add_subparsers(dest="command", required=True)
    for name, help_text in (
        ("serve", "start the local stdio MCP server"),
        ("tasks", "open the offline task catalog"),
        ("status", "print the registry as JSON"),
    ):
        cmd = commands.add_parser(name, help=help_text)
        cmd.add_argument("--workspace", type=Path, default=Path.cwd())
        cmd.add_argument(
            "--config",
            type=Path,
            help="operator-owned TOML file (default: .a-toolbox.local.toml in the launch directory)",
        )
        if name == "tasks":
            cmd.add_argument(
                "--no-open",
                action="store_true",
                help="print the generated file path without launching the browser",
            )
    model_cmd = commands.add_parser("models", help="manage offline task models")
    install_cmd = model_cmd.add_subparsers(dest="action", required=True).add_parser(
        "install"
    )
    install_cmd.add_argument("model", choices=models.PACKS)
    install_cmd.add_argument(
        "--from-file",
        type=Path,
        help="import a verified model file, or a directory of the published files for a voice pack",
    )
    install_cmd.add_argument("--config", type=Path)
    args = parser.parse_args()
    try:
        if args.command == "models":
            settings = Settings.load(Path.cwd(), args.config)
            print(models.install(args.model, settings.model_directory, args.from_file))
            return
        settings = Settings.load(args.workspace, args.config)
        registry = Registry(settings)
        if args.command == "status":
            print(json.dumps(registry.status(), indent=2, ensure_ascii=False))
        elif args.command == "tasks":
            from .catalog import save_catalog

            path = save_catalog(registry, settings.workspace)
            print(path, flush=True)
            if not args.no_open:
                webbrowser.open(path.as_uri())
        else:
            from .runtime import Runtime
            from .server import serve

            asyncio.run(serve(Runtime(settings, registry)))
    except (OSError, TypeError, ValueError) as exc:
        parser.exit(2, f"a-toolbox: {exc}\n")
    except KeyboardInterrupt:
        return


if __name__ == "__main__":
    main()
