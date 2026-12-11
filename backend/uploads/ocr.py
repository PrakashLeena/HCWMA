"""Local OCR for uploaded images and scanned PDFs. Nothing leaves the PC and nothing is
downloaded here: HCWMA only uses an engine that is already on the PC.

Engines, in this order:
1. Tesseract, if `tesseract` is on the PATH (the owner installs it; English and, if its Tamil
   data file `tam` is installed, Tamil).
2. Windows' built-in OCR (Windows.Media.Ocr, through PowerShell): no download for the languages
   Windows already has; Tamil needs Windows' "Tamil" OCR language capability.
If neither exists, the answer says so and lists the options (see `NO_ENGINE`).

The image text is untrusted data: this module returns it as a string and never acts on it.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Protocol

OCR_TIMEOUT_S = 90
MAX_OCR_CHARS = 60_000
LANGUAGES = {"en": ("eng", "en-US"), "ta": ("tam", "ta-IN")}

NO_ENGINE = (
    "No OCR engine was found on this PC. Options (none is downloaded by HCWMA): "
    "(1) Windows' built-in OCR works when Windows has the language (English is normally there; "
    "for Tamil add the Tamil language pack with its OCR feature in Windows Settings); "
    "(2) install Tesseract (about 70 MB, free) and put it on the PATH; add the 'tam' data file "
    "for Tamil. Image understanding with the local vision model works without OCR."
)

WINDOWS_OCR_SCRIPT = r"""
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$null = [Windows.Storage.StorageFile, Windows.Storage, ContentType=WindowsRuntime]
$null = [Windows.Media.Ocr.OcrEngine, Windows.Foundation, ContentType=WindowsRuntime]
$null = [Windows.Graphics.Imaging.BitmapDecoder, Windows.Foundation, ContentType=WindowsRuntime]
$asTask = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
  $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and
  $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1' })[0]
function Await($op, [Type]$type) {
  $task = $asTask.MakeGenericMethod($type).Invoke($null, @($op))
  $null = $task.Wait(-1)
  $task.Result
}
$file = Await ([Windows.Storage.StorageFile]::GetFileFromPathAsync($env:HCWMA_OCR_FILE)) ([Windows.Storage.StorageFile])
$stream = Await ($file.OpenAsync([Windows.Storage.FileAccessMode]::Read)) ([Windows.Storage.Streams.IRandomAccessStream])
$decoder = Await ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($stream)) ([Windows.Graphics.Imaging.BitmapDecoder])
$bitmap = Await ($decoder.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])
$engine = $null
if ($env:HCWMA_OCR_LANG) {
  $lang = New-Object Windows.Globalization.Language($env:HCWMA_OCR_LANG)
  if ([Windows.Media.Ocr.OcrEngine]::IsLanguageSupported($lang)) {
    $engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromLanguage($lang)
  }
}
if (-not $engine) { $engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages() }
if (-not $engine) { throw 'no OCR language is installed in Windows' }
$result = Await ($engine.RecognizeAsync($bitmap)) ([Windows.Media.Ocr.OcrResult])
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$result.Text
"""  # noqa: E501 - a PowerShell script, kept readable as written


class OcrUnavailable(RuntimeError):
    """No usable OCR engine, or it failed. The message is safe to show."""


class OcrEngine(Protocol):
    name: str

    def read(self, image: Path, language: str = "en") -> str: ...


class TesseractOcr:
    name = "tesseract"

    def __init__(self, exe: str) -> None:
        self._exe = exe

    def read(self, image: Path, language: str = "en") -> str:
        lang = LANGUAGES.get(language, LANGUAGES["en"])[0]
        try:
            done = subprocess.run(  # noqa: S603 - fixed program, the path is a stored copy
                [self._exe, str(image), "stdout", "-l", lang],
                capture_output=True,
                timeout=OCR_TIMEOUT_S,
                check=False,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise OcrUnavailable(f"Tesseract failed ({type(exc).__name__})") from None
        if done.returncode != 0:
            raise OcrUnavailable(
                f"Tesseract could not read the image (is the '{lang}' language data installed?)"
            )
        return done.stdout.decode("utf-8", errors="replace")[:MAX_OCR_CHARS].strip()


class WindowsOcr:
    name = "windows"

    def read(self, image: Path, language: str = "en") -> str:
        tag = LANGUAGES.get(language, LANGUAGES["en"])[1]
        powershell = shutil.which("powershell") or "powershell"
        try:
            done = subprocess.run(  # noqa: S603 - fixed script; values go through the environment
                [powershell, "-NoProfile", "-NonInteractive", "-Command", WINDOWS_OCR_SCRIPT],
                env={**os.environ, "HCWMA_OCR_FILE": str(image), "HCWMA_OCR_LANG": tag},
                capture_output=True,
                timeout=OCR_TIMEOUT_S,
                check=False,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise OcrUnavailable(f"Windows OCR failed ({type(exc).__name__})") from None
        if done.returncode != 0:
            raise OcrUnavailable("Windows OCR could not read the image (no OCR language for it?)")
        return done.stdout.decode("utf-8", errors="replace")[:MAX_OCR_CHARS].strip()


def find_engine() -> OcrEngine | None:
    """The first engine already on this PC, or None."""
    exe = shutil.which("tesseract")
    if exe:
        return TesseractOcr(exe)
    if sys.platform == "win32":
        return WindowsOcr()
    return None


def read_image(image: Path, language: str = "en", engine: OcrEngine | None = None) -> str:
    chosen = engine or find_engine()
    if chosen is None:
        raise OcrUnavailable(NO_ENGINE)
    return chosen.read(image, language)
