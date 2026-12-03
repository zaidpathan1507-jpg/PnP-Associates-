"""Read OCR words and screen coordinates through the installed engine."""
import csv
from dataclasses import dataclass
from io import BytesIO, StringIO
import json
from os import environ
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import BoundedSemaphore

from PIL import Image, ImageOps

from app.core.config import Settings

OCR_SLOTS = BoundedSemaphore(2)


class OcrUnavailable(Exception):
    pass


class OcrBusy(Exception):
    pass


class OcrFailed(Exception):
    pass


@dataclass(frozen=True)
class Word:
    text: str
    x: int
    y: int
    height: int
    confidence: float | None


def tesseract_binary(settings: Settings) -> str | None:
    if settings.tesseract_cmd:
        return settings.tesseract_cmd
    bundled = Path(__file__).resolve().parents[2] / ".runtime" / "tesseract" / "tesseract.exe"
    installed = Path(environ.get("ProgramFiles", "C:/Program Files")) / "Tesseract-OCR" / "tesseract.exe"
    for candidate in (bundled, installed):
        if candidate.is_file():
            return str(candidate)
    return shutil.which("tesseract")


def recognize_words(content: bytes, settings: Settings) -> list[Word]:
    binary = tesseract_binary(settings)
    use_windows = settings.ocr_engine == "windows" or (
        settings.ocr_engine == "auto" and sys.platform == "win32" and not binary and settings.ocr_language == "eng"
    )
    if not OCR_SLOTS.acquire(blocking=False):
        raise OcrBusy("OCR is busy. Try this screenshot again shortly.")
    try:
        prepared = BytesIO()
        with Image.open(BytesIO(content)) as image:
            gray = ImageOps.grayscale(ImageOps.exif_transpose(image))
            gray.thumbnail((3200, 3200))
            gray.save(prepared, format="PNG")
        if use_windows:
            return windows_words(prepared.getvalue(), settings.ocr_timeout_seconds)
        process = subprocess.run(
            [binary or "tesseract", "stdin", "stdout", "-l", settings.ocr_language, "--psm", "6", "tsv"],
            input=prepared.getvalue(), capture_output=True, timeout=settings.ocr_timeout_seconds, check=True,
        )
        return tesseract_words(process.stdout.decode("utf-8"))
    except (FileNotFoundError, PermissionError) as error:
        raise OcrUnavailable("Tesseract OCR is unavailable. Contact your administrator.") from error
    except subprocess.TimeoutExpired as error:
        raise OcrFailed("OCR timed out. Crop the screenshot to the surveillance table and retry.") from error
    except subprocess.CalledProcessError as error:
        if b"language" in error.stderr.lower() or b"traineddata" in error.stderr.lower():
            raise OcrUnavailable("The OCR language data is unavailable. Contact your administrator.") from error
        raise OcrFailed("OCR could not read the screenshot. Try a clearer PNG or JPEG.") from error
    except (OSError, ValueError) as error:
        raise OcrFailed("OCR could not read the screenshot. Try opening it and exporting it again.") from error
    finally:
        OCR_SLOTS.release()


def windows_words(content: bytes, timeout: int) -> list[Word]:
    script = Path(__file__).with_name("windows_ocr.ps1")
    with TemporaryDirectory(prefix="pp-ocr-") as folder:
        image = Path(folder) / "screenshot.png"
        image.write_bytes(content)
        process = subprocess.run(
            ["powershell.exe", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "RemoteSigned",
             "-File", str(script), str(image)],
            capture_output=True, timeout=timeout, creationflags=subprocess.CREATE_NO_WINDOW,
        )
        if process.returncode == 3:
            raise OcrUnavailable("The Windows English OCR language pack is unavailable. Contact your administrator.")
        process.check_returncode()
        return [Word(**row, confidence=None) for row in json.loads(process.stdout.decode("utf-8"))]


def tesseract_words(tsv: str) -> list[Word]:
    words = []
    for row in csv.DictReader(StringIO(tsv), delimiter="\t", quoting=csv.QUOTE_NONE):
        if row["level"] != "5" or not row.get("text", "").strip():
            continue
        words.append(Word(row["text"].strip(), int(row["left"]), int(row["top"]),
                          int(row["height"]), max(0.0, min(100.0, float(row["conf"])))))
    return words
