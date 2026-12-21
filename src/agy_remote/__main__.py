from __future__ import annotations

import argparse
import asyncio
import logging
import sys
from pathlib import Path
from typing import Callable

from agy_remote.bot import RemoteBotApp
from agy_remote.calibrator import format_inspection_summary, inspect_dom
from agy_remote.cdp import AsyncCDPClient, CDPError
from agy_remote.config import Settings
from agy_remote.plugin_control import install_antigravity_plugin, uninstall_bamallow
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


def _set_env_value(lines: list[str], key: str, value: str) -> list[str]:
    prefix = f"{key}="
    updated = False
    out: list[str] = []
    for line in lines:
        if line.lstrip().startswith(prefix):
            out.append(f"{key}={value}")
            updated = True
        else:
            out.append(line)
    if not updated:
        out.append(f"{key}={value}")
    return out


def run_setup_wizard(
    root: Path | None = None,
    *,
    input_fn: Callable[[str], str] = input,
    plugins_dir: Path | None = None,
) -> int:
    base = root or Path.cwd()
    env_path = base / ".env"
    example_path = base / ".env.example"
    if env_path.exists():
        lines = env_path.read_text(encoding="utf-8").splitlines()
    elif example_path.exists():
        lines = example_path.read_text(encoding="utf-8").splitlines()
    else:
        lines = []

    token = ""
    while not token:
        token = input_fn("TELEGRAM_BOT_TOKEN (@BotFather): ").strip()

    user_ids_raw = ""
    while True:
        user_ids_raw = input_fn("ALLOWED_USER_IDS (@userinfobot, so nguyen): ").strip()
        try:
            parsed = Settings(_env_file=None, telegram_bot_token=token, allowed_user_ids=user_ids_raw).parsed_allowed_user_ids()
            if parsed:
                break
        except ValueError as exc:
            print(f"[WARN] {exc}")

    lines = _set_env_value(lines, "TELEGRAM_BOT_TOKEN", token)
    lines = _set_env_value(lines, "ALLOWED_USER_IDS", user_ids_raw)

    print("[INFO] Cong CDP mac dinh la 9222 (hop le: 1024..65535; doi cong khac neu trung Chrome/Playwright).")
    port_str = "9222"
    while True:
        raw_port = input_fn("CDP_PORT [9222]: ").strip()
        if not raw_port:
            port_str = "9222"
            break
        try:
            port_val = int(raw_port)
            Settings(_env_file=None, cdp_port=port_val)
            port_str = str(port_val)
            break
        except ValueError as exc:
            print(f"[WARN] {exc}")

    lines = _set_env_value(lines, "CDP_PORT", port_str)
    env_path.write_text("\n".join(lines).rstrip() + "\n", encoding="utf-8")
    print(f"[OK] Da luu cau hinh vao {env_path}")
    if (base / "plugin" / "plugin.json").is_file():
        dest = install_antigravity_plugin(base, plugins_dir=plugins_dir)
        print(f"[OK] Da cai plugin BamAllow vao {dest}")
    return 0


def run_uninstall_command(
    root: Path | None = None,
    *,
    yes: bool = False,
    keep_env: bool = False,
    restart_clean: bool = False,
    input_fn: Callable[[str], str] = input,
    plugins_dir: Path | None = None,
) -> int:
    base = root or Path.cwd()
    if not yes:
        env_note = "giu lai .env" if keep_env else "xoa luon .env"
        print(f"[!] Chuan bi go BamAllow (dung Bot/MCP, xoa plugin Antigravity, don file runtime, {env_note}).")
        answer = input_fn("Ban co chac chan muon go cai dat BamAllow khong (y/N)? ").strip().lower()
        if answer not in {"y", "yes"}:
            print("[INFO] Da huy go cai dat.")
            return 0

    res = uninstall_bamallow(
        base,
        plugins_dir=plugins_dir,
        keep_env=keep_env,
        restart_clean=restart_clean,
    )
    print(f"[OK] Dung tien trinh Bot/MCP: {'Co' if res['stopped_bot'] else 'Khong co tien trinh chay'}")
    if res["removed_plugins"]:
        for path in res["removed_plugins"]:
            print(f"[OK] Da go plugin: {path}")
    elif not res.get("locked_plugins"):
        print("[INFO] Khong thay thu muc plugin BamAllow trong Antigravity.")
    for path in res.get("locked_plugins", []):
        print(f"[WARN] Da xoa ruot plugin, thu muc rong dang duoc Antigravity giu handle: {path}")
    if res["removed_artifacts"]:
        for path in res["removed_artifacts"]:
            print(f"[OK] Da don: {path}")
    if res["restarted_clean"]:
        print("[OK] Dang khoi dong lai Antigravity o che do thuong (khong mo CDP).")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="agy-remote",
        description="Remote-control Google Antigravity 2.0 Desktop App via Telegram over localhost CDP.",
    )
    sub = parser.add_subparsers(dest="command")
    sub.add_parser("run", help="Start the Telegram remote control bot (default).")
    sub.add_parser("setup", help="Interactive 1-step .env setup wizard.")
    uninst = sub.add_parser("uninstall", help="Stop bot/MCP, remove Antigravity plugin, and clean runtime files.")
    uninst.add_argument("-y", "--yes", action="store_true", help="Skip confirmation prompt.")
    uninst.add_argument("--keep-env", action="store_true", help="Keep .env file instead of deleting it.")
    uninst.add_argument("--restart-clean", action="store_true", help="Restart Antigravity without CDP if active.")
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
    cmd = args.command or "run"
    if cmd == "setup":
        try:
            sys.exit(run_setup_wizard())
        except KeyboardInterrupt:
            sys.exit(0)
        except Exception as exc:
            print(f"[ERROR] {exc}", file=sys.stderr)
            sys.exit(1)
    if cmd == "uninstall":
        try:
            sys.exit(
                run_uninstall_command(
                    yes=bool(args.yes),
                    keep_env=bool(args.keep_env),
                    restart_clean=bool(args.restart_clean),
                )
            )
        except KeyboardInterrupt:
            sys.exit(0)
        except Exception as exc:
            print(f"[ERROR] {exc}", file=sys.stderr)
            sys.exit(1)

    settings = Settings()
    _configure_logging(settings.log_level)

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
