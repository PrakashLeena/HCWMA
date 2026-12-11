"""Desktop and Start-menu shortcuts for HCWMA (Part C).

The shortcut starts `.venv\\Scripts\\pythonw.exe -m app.desktop` directly: no console window, the
HCWMA icon, and (single instance, build step 18) a second click only brings the running window
forward. Windows only; the .lnk is made by PowerShell's WScript.Shell. Every value reaches
PowerShell through environment variables, never pasted into the script text.

    python -m deployment.installer.shortcuts install     # icon + desktop + Start menu
    python -m deployment.installer.shortcuts remove
    python -m deployment.installer.shortcuts status
"""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

from send2trash import send2trash

from deployment.installer.icon import ICON_NAME
from memory.config import REPO_ROOT, resolve_data_dir

APP_NAME = "HCWMA"
POWERSHELL_MAKE_SHORTCUT = (
    "$s = (New-Object -ComObject WScript.Shell).CreateShortcut($env:HCWMA_LNK);"
    "$s.TargetPath = $env:HCWMA_TARGET;"
    "$s.Arguments = $env:HCWMA_ARGS;"
    "$s.WorkingDirectory = $env:HCWMA_WORKDIR;"
    "$s.Description = $env:HCWMA_DESC;"
    "if ($env:HCWMA_ICON -and (Test-Path $env:HCWMA_ICON)) { $s.IconLocation = $env:HCWMA_ICON };"
    "$s.Save()"
)


@dataclass(frozen=True)
class ShortcutSpec:
    link: Path
    target: Path
    arguments: str
    workdir: Path
    description: str
    icon: Path | None = None

    def env(self) -> dict[str, str]:
        return {
            "HCWMA_LNK": str(self.link),
            "HCWMA_TARGET": str(self.target),
            "HCWMA_ARGS": self.arguments,
            "HCWMA_WORKDIR": str(self.workdir),
            "HCWMA_DESC": self.description,
            "HCWMA_ICON": str(self.icon) if self.icon else "",
        }


def desktop_dir() -> Path:
    return Path(os.environ.get("HCWMA_DESKTOP_DIR") or Path.home() / "Desktop")


def start_menu_dir() -> Path:
    base = os.environ.get("HCWMA_START_MENU_DIR")
    if base:
        return Path(base)
    appdata = os.environ.get("APPDATA") or str(Path.home() / "AppData" / "Roaming")
    return Path(appdata) / "Microsoft" / "Windows" / "Start Menu" / "Programs" / APP_NAME


def app_shortcut(repo: Path, link: Path, icon: Path | None) -> ShortcutSpec:
    return ShortcutSpec(
        link=link,
        target=repo / ".venv" / "Scripts" / "pythonw.exe",
        arguments="-m app.desktop",
        workdir=repo,
        description="HCWMA, your private assistant (starts it, or brings it forward)",
        icon=icon,
    )


def uninstall_shortcut(repo: Path, link: Path, icon: Path | None) -> ShortcutSpec:
    return ShortcutSpec(
        link=link,
        target=repo / "deployment" / "installer" / "uninstall.cmd",
        arguments="",
        workdir=Path(os.environ.get("TEMP") or repo),
        description="Remove HCWMA (asks before touching your data)",
        icon=icon,
    )


def plan(
    repo: Path, icon: Path | None, *, desktop: bool = True, start_menu: bool = True
) -> list[ShortcutSpec]:
    specs: list[ShortcutSpec] = []
    if desktop:
        specs.append(app_shortcut(repo, desktop_dir() / f"{APP_NAME}.lnk", icon))
    if start_menu:
        folder = start_menu_dir()
        specs.append(app_shortcut(repo, folder / f"{APP_NAME}.lnk", icon))
        specs.append(uninstall_shortcut(repo, folder / f"Uninstall {APP_NAME}.lnk", icon))
    return specs


def create(spec: ShortcutSpec) -> None:
    spec.link.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(  # noqa: S603 - fixed command; every value goes through the environment
        [
            shutil.which("powershell") or "powershell",
            "-NoProfile",
            "-NonInteractive",
            "-Command",
            POWERSHELL_MAKE_SHORTCUT,
        ],
        env={**os.environ, **spec.env()},
        check=True,
        capture_output=True,
        timeout=60,
    )


def link_paths(repo: Path = REPO_ROOT) -> list[Path]:
    return [spec.link for spec in plan(repo, None)]


def remove_links(repo: Path = REPO_ROOT) -> list[Path]:
    """Move HCWMA's own .lnk files (and the Start-menu folder once it is empty) to the Recycle
    Bin. Nothing is deleted for good (architecture rule 9)."""
    removed: list[Path] = []
    for link in link_paths(repo):
        if link.suffix == ".lnk" and link.is_file():
            send2trash(link)
            removed.append(link)
    folder = start_menu_dir()
    if folder.is_dir() and not any(folder.iterdir()):
        send2trash(folder)
    return removed


def install(repo: Path = REPO_ROOT, *, desktop: bool = True, start_menu: bool = True) -> list[Path]:
    if sys.platform != "win32":
        raise RuntimeError("shortcuts are made on Windows only")
    icon: Path | None = resolve_data_dir() / ICON_NAME
    try:
        from deployment.installer.icon import write_icon

        write_icon(icon)  # type: ignore[arg-type]
    except Exception:  # noqa: BLE001 - no icon is not a reason to skip the shortcut
        icon = None
    made = []
    for spec in plan(repo, icon, desktop=desktop, start_menu=start_menu):
        create(spec)
        made.append(spec.link)
    return made


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m deployment.installer.shortcuts")
    parser.add_argument("action", choices=["install", "remove", "status"])
    parser.add_argument("--no-desktop", action="store_true")
    parser.add_argument("--no-start-menu", action="store_true")
    args = parser.parse_args(argv)
    if args.action == "install":
        for link in install(desktop=not args.no_desktop, start_menu=not args.no_start_menu):
            print(f"created {link}")
    elif args.action == "remove":
        for link in remove_links():
            print(f"removed {link}")
    else:
        for link in link_paths():
            print(("present  " if link.is_file() else "missing  ") + str(link))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
