r"""Uninstall HCWMA (Part C): shortcuts, "Start with Windows", and, only if the owner says so,
the data folder.

    python -m deployment.installer.uninstall [--remove-data yes|no|ask] [--dry-run]

Order and rules:
- The shortcuts (desktop, Start menu) and the Start-with-Windows entry are removed first.
- The data folder (`%LOCALAPPDATA%\HCWMA`: memory, chat history, planner, backups, settings)
  is touched only after the owner answers yes to a question that names it and its size.
  The default answer is NO. A yes moves it to the Recycle Bin (never a permanent delete).
- The program folder itself is removed by `uninstall.ps1` after this script has finished (a
  running program cannot remove its own folder); it also goes to the Recycle Bin.
Passwords and keys in the Windows credential store are not touched (they are the owner's:
remove them in Credential Manager, entries starting with "HCWMA").
"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Callable
from pathlib import Path

from send2trash import send2trash

from deployment.installer import shortcuts
from memory.config import REPO_ROOT, resolve_data_dir


def folder_size_mb(path: Path) -> float:
    total = 0
    for item in path.rglob("*"):
        try:
            if item.is_file():
                total += item.stat().st_size
        except OSError:
            continue
    return round(total / (1024 * 1024), 1)


def uninstall(
    *,
    repo: Path = REPO_ROOT,
    data_dir: Path | None = None,
    remove_data: str = "ask",
    ask: Callable[[str], bool] | None = None,
    dry_run: bool = False,
    autostart_off: Callable[[], bool] | None = None,
    say: Callable[[str], None] = print,
) -> dict[str, object]:
    """Returns what was done. `ask(question)` -> True only for an explicit yes."""
    data = data_dir or resolve_data_dir()
    report: dict[str, object] = {"shortcuts": [], "autostart_off": False, "data_removed": False}

    links = [link for link in shortcuts.link_paths(repo) if link.is_file()]
    if dry_run:
        say(f"(dry run) would remove {len(links)} shortcut(s)")
    else:
        report["shortcuts"] = [str(p) for p in shortcuts.remove_links(repo)]
        say(f"removed {len(report['shortcuts'])} shortcut(s)")  # type: ignore[arg-type]

    if dry_run:
        say("(dry run) would turn off Start with Windows")
    else:
        try:
            if autostart_off is None:
                from app.desktop.autostart import get_autostart

                autostart_off = get_autostart().disable
            report["autostart_off"] = bool(autostart_off())
        except Exception as exc:  # noqa: BLE001 - not turned on, or not supported
            say(f"Start with Windows: nothing to turn off ({type(exc).__name__})")

    if data.is_dir():
        size = folder_size_mb(data)
        question = (
            f"Also remove your HCWMA data (memory, chat history, planner, backups) in {data} "
            f"({size} MB)? It goes to the Recycle Bin."
        )
        if remove_data == "yes":
            wanted = True
        elif remove_data == "no":
            wanted = False
        else:
            wanted = bool(ask and ask(question))
        if not wanted:
            say(f"Your data in {data} was left alone.")
        elif dry_run:
            say(f"(dry run) would move {data} to the Recycle Bin")
        else:
            send2trash(str(data))
            report["data_removed"] = True
            say(f"Your data was moved to the Recycle Bin: {data}")
    return report


def _ask(question: str) -> bool:
    answer = input(f"{question} [y/N] ").strip().lower()
    return answer in ("y", "yes")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m deployment.installer.uninstall")
    parser.add_argument("--remove-data", choices=["yes", "no", "ask"], default="ask")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)
    uninstall(remove_data=args.remove_data, ask=_ask, dry_run=args.dry_run)
    return 0


if __name__ == "__main__":
    sys.exit(main())
