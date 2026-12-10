"""Part C (real PC application): icon, shortcuts, uninstall. Nothing here touches the real
desktop, Start menu, Recycle Bin or data folder."""

from __future__ import annotations

import os
import shutil
import struct
import subprocess
from pathlib import Path
from typing import Any

import pytest

from deployment.installer import icon, shortcuts, uninstall

REPO = Path(__file__).resolve().parents[2]
PNG = b"\x89PNG\r\n\x1a\n" + b"fake-image-data"


def test_ico_container_is_valid() -> None:
    data = icon.png_to_ico({16: PNG, 256: PNG + b"x"})
    reserved, kind, count = struct.unpack("<HHH", data[:6])
    assert (reserved, kind, count) == (0, 1, 2)
    first = struct.unpack("<BBBBHHII", data[6:22])
    second = struct.unpack("<BBBBHHII", data[22:38])
    assert first[0] == 0 and second[0] == 16  # 256 is stored as 0, biggest first
    for entry in (first, second):
        size, offset = entry[6], entry[7]
        assert data[offset : offset + 8] == b"\x89PNG\r\n\x1a\n" and offset + size <= len(data)


def test_ico_refuses_non_png_and_empty() -> None:
    with pytest.raises(ValueError):
        icon.png_to_ico({})
    with pytest.raises(ValueError):
        icon.png_to_ico({16: b"not a png"})


@pytest.fixture
def places(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[Path, Path]:
    desktop, menu = tmp_path / "Desktop", tmp_path / "Programs" / "HCWMA"
    monkeypatch.setenv("HCWMA_DESKTOP_DIR", str(desktop))
    monkeypatch.setenv("HCWMA_START_MENU_DIR", str(menu))
    return desktop, menu


def test_shortcut_plan_starts_the_app_without_a_console(places: tuple[Path, Path]) -> None:
    desktop, menu = places
    specs = shortcuts.plan(REPO, REPO / "x.ico")
    by_link = {s.link: s for s in specs}
    assert set(by_link) == {
        desktop / "HCWMA.lnk",
        menu / "HCWMA.lnk",
        menu / "Uninstall HCWMA.lnk",
    }
    app = by_link[desktop / "HCWMA.lnk"]
    assert app.target == REPO / ".venv" / "Scripts" / "pythonw.exe"  # pythonw: no console window
    assert app.arguments == "-m app.desktop" and app.workdir == REPO
    assert by_link[menu / "Uninstall HCWMA.lnk"].target.name == "uninstall.cmd"
    assert [s.link for s in shortcuts.plan(REPO, None, desktop=False)] == [
        menu / "HCWMA.lnk",
        menu / "Uninstall HCWMA.lnk",
    ]


def test_values_reach_powershell_only_through_the_environment() -> None:
    nasty = Path("C:/Users/o'brien; Remove-Item x/HCWMA")
    spec = shortcuts.app_shortcut(nasty, nasty / "a.lnk", None)
    assert str(nasty) not in shortcuts.POWERSHELL_MAKE_SHORTCUT  # script text is fixed
    assert spec.env()["HCWMA_WORKDIR"] == str(nasty)


def test_create_runs_a_fixed_powershell_command(
    places: tuple[Path, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: dict[str, Any] = {}

    def fake_run(cmd: list[str], **kw: Any) -> None:
        seen.update(cmd=cmd, env=kw["env"])

    monkeypatch.setattr(subprocess, "run", fake_run)
    spec = shortcuts.plan(REPO, None)[0]
    shortcuts.create(spec)
    assert "powershell" in seen["cmd"][0].lower()
    assert seen["cmd"][-1] == shortcuts.POWERSHELL_MAKE_SHORTCUT
    assert seen["env"]["HCWMA_LNK"] == str(spec.link) and spec.link.parent.is_dir()


def test_remove_links_sends_only_hcwma_shortcuts_to_the_recycle_bin(
    places: tuple[Path, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    desktop, menu = places
    trashed: list[Path] = []

    def fake_trash(path: Any) -> None:
        trashed.append(Path(path))
        p = Path(path)
        shutil.rmtree(p) if p.is_dir() else p.unlink()  # the "bin" for the test

    monkeypatch.setattr(shortcuts, "send2trash", fake_trash)
    for link in shortcuts.link_paths(REPO):
        link.parent.mkdir(parents=True, exist_ok=True)
        link.write_bytes(b"lnk")
    other = desktop / "Other app.lnk"
    other.write_bytes(b"lnk")
    removed = shortcuts.remove_links(REPO)
    assert len(removed) == 3 and other.exists()  # someone else's shortcut is untouched
    assert menu in trashed and not menu.exists()  # the empty Start-menu folder goes too


def _uninstall(
    tmp: Path, monkeypatch: pytest.MonkeyPatch, **kw: Any
) -> tuple[dict, list[str], Path]:
    data = tmp / "data"
    (data / "sub").mkdir(parents=True)
    (data / "sub" / "memory.sqlite3").write_bytes(b"x" * 2048)
    trashed: list[str] = []
    monkeypatch.setattr(uninstall, "send2trash", lambda p: trashed.append(str(p)))
    monkeypatch.setattr(shortcuts, "remove_links", lambda repo=REPO: [])
    said: list[str] = []
    report = uninstall.uninstall(
        repo=REPO, data_dir=data, autostart_off=lambda: True, say=said.append, **kw
    )
    return report, trashed, data


def test_uninstall_leaves_the_data_unless_the_owner_says_yes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    questions: list[str] = []
    report, trashed, data = _uninstall(
        tmp_path, monkeypatch, remove_data="ask", ask=lambda q: questions.append(q) or False
    )
    assert trashed == [] and report["data_removed"] is False and report["autostart_off"] is True
    assert len(questions) == 1 and str(data) in questions[0] and "Recycle Bin" in questions[0]
    # no answer function at all: still the safe default
    report, trashed, _ = _uninstall(tmp_path / "b", monkeypatch, remove_data="ask", ask=None)
    assert trashed == [] and report["data_removed"] is False


def test_uninstall_data_yes_goes_to_the_recycle_bin(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    report, trashed, data = _uninstall(tmp_path, monkeypatch, remove_data="ask", ask=lambda q: True)
    assert trashed == [str(data)] and report["data_removed"] is True


def test_uninstall_dry_run_changes_nothing(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    report, trashed, data = _uninstall(tmp_path, monkeypatch, remove_data="yes", dry_run=True)
    assert trashed == [] and report == {
        "shortcuts": [],
        "autostart_off": False,
        "data_removed": False,
    }
    assert data.exists()


@pytest.mark.skipif(shutil.which("powershell") is None, reason="needs Windows PowerShell")
@pytest.mark.parametrize("name", ["install.ps1", "uninstall.ps1"])
def test_powershell_scripts_parse(name: str) -> None:
    script = REPO / "deployment" / "installer" / name
    check = (
        "$e=$null;$t=$null;"
        "[void][System.Management.Automation.Language.Parser]::ParseFile($env:PS_FILE,[ref]$t,[ref]$e);"
        "if($e.Count){$e|%{$_.Message};exit 1}"
    )
    result = subprocess.run(  # noqa: S603
        [shutil.which("powershell") or "powershell", "-NoProfile", "-Command", check],
        env={**os.environ, "PS_FILE": str(script)},
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert result.returncode == 0, result.stdout


def test_the_uninstaller_never_deletes_for_good() -> None:
    text = (REPO / "deployment" / "installer" / "uninstall.ps1").read_text(encoding="utf-8")
    assert "SendToRecycleBin" in text and "Remove-Item" not in text
    assert "LOCALAPPDATA" in text  # named in the question, asked before it is touched
