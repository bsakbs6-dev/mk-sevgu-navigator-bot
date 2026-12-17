from __future__ import annotations

import asyncio
import os
import re
import shutil
import subprocess
import sys
import tempfile
from datetime import date
from pathlib import Path

from vk_parser import download_image_sync

MONTH_PREFIXES: dict[str, int] = {
    "янв": 1,
    "фев": 2,
    "мар": 3,
    "апр": 4,
    "ма": 5,
    "июн": 6,
    "июл": 7,
    "авг": 8,
    "сен": 9,
    "окт": 10,
    "ноя": 11,
    "дек": 12,
}

PS_OCR_SCRIPT = r"""
param([string]$ImagePath)
$OutputEncoding = [Console]::OutputEncoding = [System.Text.Encoding]::UTF8
Add-Type -AssemblyName System.Runtime.WindowsRuntime

$asTaskGeneric = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
    $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and
    $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1'
})[0]

function Await($WinRtTask, $ResultType) {
    $asTask = $asTaskGeneric.MakeGenericMethod($ResultType)
    $netTask = $asTask.Invoke($null, @($WinRtTask))
    $netTask.Wait(-1) | Out-Null
    return $netTask.Result
}

[Windows.Storage.StorageFile,Windows.Storage,ContentType=WindowsRuntime] | Out-Null
[Windows.Graphics.Imaging.BitmapDecoder,Windows.Graphics.Imaging,ContentType=WindowsRuntime] | Out-Null
[Windows.Media.Ocr.OcrEngine,Windows.Foundation,ContentType=WindowsRuntime] | Out-Null
[Windows.Globalization.Language,Windows.Globalization,ContentType=WindowsRuntime] | Out-Null

$file = Await ([Windows.Storage.StorageFile]::GetFileFromPathAsync($ImagePath)) ([Windows.Storage.StorageFile])
$stream = Await ($file.OpenAsync([Windows.Storage.FileAccessMode]::Read)) ([Windows.Storage.Streams.IRandomAccessStream])
$decoder = Await ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($stream)) ([Windows.Graphics.Imaging.BitmapDecoder])
$bitmap = Await ($decoder.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])

$lang = [Windows.Globalization.Language]::new("ru")
$ocr = [Windows.Media.Ocr.OcrEngine]::TryCreateFromLanguage($lang)
if ($null -eq $ocr) {
    $ocr = [Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages()
}
$result = Await ($ocr.RecognizeAsync($bitmap)) ([Windows.Media.Ocr.OcrResult])
foreach ($line in $result.Lines) {
    Write-Output $line.Text
}
"""

_SCRIPT_FILE = Path(__file__).parent / "_win_ocr.ps1"


def extract_date_from_ocr(ocr_text: str) -> date | None:
    low = ocr_text.lower()

    m = re.search(r"[«\"'\s]?(\d{1,2})[»\"']?\s+([а-яё]{3,10})(?:\s+(\d{4}))?", low)
    if m:
        day = int(m.group(1))
        month_word = m.group(2)
        year = int(m.group(3)) if m.group(3) else date.today().year
        month = None
        for pref, num in MONTH_PREFIXES.items():
            if month_word.startswith(pref):
                month = num
                break
        if month and 1 <= day <= 31:
            try:
                return date(year, month, day)
            except ValueError:
                pass

    m2 = re.search(r"(\d{1,2})[./](\d{1,2})[./](20\d{2})", low)
    if m2:
        try:
            return date(int(m2.group(3)), int(m2.group(2)), int(m2.group(1)))
        except ValueError:
            pass

    return None


def _ocr_file_sync(image_path: str) -> str:
    if shutil.which("tesseract"):
        proc = subprocess.run(
            ["tesseract", image_path, "stdout", "-l", "rus+eng"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=25,
        )
        if proc.returncode == 0 and proc.stdout.strip():
            return proc.stdout.strip()

    if sys.platform.startswith("win"):
        if not _SCRIPT_FILE.exists():
            _SCRIPT_FILE.write_text(PS_OCR_SCRIPT, encoding="utf-8")
        proc = subprocess.run(
            [
                "powershell",
                "-NoProfile",
                "-ExecutionPolicy",
                "Bypass",
                "-File",
                str(_SCRIPT_FILE),
                image_path,
            ],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=25,
        )
        return proc.stdout.strip()

    return ""


async def ocr_image_url(url: str) -> str:
    def _run() -> str:
        with tempfile.TemporaryDirectory() as tmp:
            img_path = str(Path(tmp) / "schedule.jpg")
            download_image_sync(url, img_path)
            return _ocr_file_sync(img_path)

    return await asyncio.to_thread(_run)
