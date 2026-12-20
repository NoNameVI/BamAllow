from __future__ import annotations

import argparse
import asyncio
import logging
import sys
from pathlib import Path

from agy_remote.bot import RemoteBotApp
from agy_remote.calibrator import format_inspection_summary, inspect_dom
from agy_remote.cdp import AsyncCDPClient, CDPError
from agy_remote.config import Settings
from agy_remote.power import AwakeGuard


def _configure_logging(level: str) -> None:
    logging.basicConfig(
        level=getattr(logging, level.upper(), logging.INFO),
        format="%(asctime)s | %(levelname)-7s | %(name)s | %(message)s",
    )


async def _cmd_inspect(settings: Settings, output_dir: Path) -> int:
    selectors = settings.load_selectors(Path.cwd())
    cdp = AsyncCDPClient(
        host=settings.cdp_host,
        port=settings.cdp_port,
        target_filter=settings.cdp_target_filter,
    )
    try:
        result = await inspect_dom(cdp, selectors, output_dir=output_dir)
        print(format_inspection_summary(result))
        return 0
    except CDPError as exc:
        print(f"[ERROR] {exc}", file=sys.stderr)
        return 1
    finally:
        await cdp.close()


async def _cmd_doctor(settings: Settings) -> int:
    ok = True
    print(f"Python: {sys.version.split()[0]}")

    try:
        selectors = settings.load_selectors(Path.cwd())
        print(f"[OK]   selectors.json loaded ({len(selectors.chat_input)} chat_input candidates)")
    except Exception as exc:
        print(f"[FAIL] selectors.json: {exc}")
        ok = False

    try:
        settings.validate_for_bot()
        print(f"[OK]   .env valid (allowed_user_ids={sorted(settings.parsed_allowed_user_ids())})")
    except Exception as exc:
        print(f"[WARN] .env incomplete: {exc}")
        ok = False

    cdp = AsyncCDPClient(
        host=settings.cdp_host,
        port=settings.cdp_port,
        target_filter=settings.cdp_target_filter,
    )
    try:
        targets = await cdp.list_targets()
        selected = cdp.pick_target(targets)
        print(f"[OK]   CDP reachable at {cdp.base_url} -> target={selected.title!r} ({selected.url})")
        pages = [t for t in targets if t.type == "page" and not t.url.startswith("devtools://")]
        if len(pages) > 1:
            print(f"[INFO] Available page targets ({len(pages)}):")
            for t in pages:
                marker = "*" if t.id == selected.id else " "
                print(f"   {marker} title={t.title[:60]!r} | url={t.url[:80]}")
    except CDPError as exc:
        print(f"[FAIL] CDP not reachable: {exc}")
        ok = False
    finally:
        await cdp.close()

    return 0 if ok else 1


async def _cmd_run(settings: Settings) -> int:
    selectors = settings.load_selectors(Path.cwd())
    app = RemoteBotApp(settings=settings, selectors=selectors)
    with AwakeGuard(enabled=settings.prevent_sleep):
        await app.run()
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="agy-remote",
        description="Remote-control Google Antigravity 2.0 Desktop App via Telegram over localhost CDP.",
    )
    sub = parser.add_subparsers(dest="command")
    sub.add_parser("run", help="Start the Telegram remote control bot (default).")
    sub.add_parser("doctor", help="Check .env, selectors.json, and localhost CDP connectivity.")
    insp = sub.add_parser("inspect", help="Inspect live Antigravity 2.0 DOM over CDP and dump diagnostics.")
    insp.add_argument(
        "--out",
        type=Path,
        default=Path("_inspect_output"),
        help="Directory to save dom_report.json and window.png (default: _inspect_output).",
    )
    return parser


def main(argv: list[str] | None = None) -> None:
    parser = build_parser()
    args = parser.parse_args(argv)
    settings = Settings()
    _configure_logging(settings.log_level)

    cmd = args.command or "run"
    try:
        if cmd == "inspect":
            code = asyncio.run(_cmd_inspect(settings, args.out))
        elif cmd == "doctor":
            code = asyncio.run(_cmd_doctor(settings))
        else:
            code = asyncio.run(_cmd_run(settings))
    except KeyboardInterrupt:
        code = 0
    except Exception as exc:
        print(f"[ERROR] {exc}", file=sys.stderr)
        code = 1
    sys.exit(code)


if __name__ == "__main__":
    main()
