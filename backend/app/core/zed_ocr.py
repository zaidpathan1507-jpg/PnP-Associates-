"""Convert positioned OCR words into candidates for the assessor's review."""
from datetime import date
import re

from app.core.config import Settings
from app.core.zed_ocr_engine import OcrFailed, Word, recognize_words

MAX_ROWS = 100
LOW_CONFIDENCE = 75
# Accept labelled plain IDs and visible ZED prefixes. Keep the observed characters.
ID_PATTERN = re.compile(
    r"\bZED[ \t]*(?:ID|No\.?)[ \t]*[:#=-]?[ \t]*(?P<labelled>(?:ZED[ \t]*[-/]?[ \t]*[A-Z0-9][A-Z0-9/-]{1,118}|[A-Z0-9][A-Z0-9/-]{1,119}))\b"
    r"|\b(?P<prefixed>ZED[ \t]*[-/]?[ \t]*[A-Z0-9]*\d[A-Z0-9/-]*)\b", re.IGNORECASE,
)
DATE_PATTERN = re.compile(r"\b(?:\d{4}[-/.]\d{1,2}[-/.]\d{1,2}|\d{1,2}[-/.]\d{1,2}[-/.]\d{4})\b")
NAMED_DATE = re.compile(r"\b(\d{1,2})[- /]+([A-Za-z]{3,9})[- ,/]+(\d{4})\b", re.IGNORECASE)
MONTHS = {name: index for index, name in enumerate(
    ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"), 1
)}
LABELS = {
    "zed_id": r"ZED\s*(?:ID|No\.?)",
    "location": r"(?:Surveillance\s+)?(?:Location|City|District)",
    "date": r"(?:Surveillance|Assessment|Visit)\s+Date",
    "company": r"(?:Company|Enterprise|MSME)(?:\s+Name)?",
    "status": r"(?:Completion\s+Status|Status)",
    "result": r"(?:Outcome|Result)",
}
LABEL_PATTERN = re.compile(
    r"\b(?:" + "|".join(f"(?P<{name}>{label})" for name, label in LABELS.items()) + r")\s*[:=]\s*",
    re.IGNORECASE,
)
HEADER_PATTERN = re.compile(
    r"\b(?:" + "|".join(f"(?P<{name}>{label})" for name, label in {**LABELS, "date": LABELS["date"] + "|Date"}.items()) + r")\b",
    re.IGNORECASE,
)


def physical_lines(words: list[Word]) -> list[list[Word]]:
    lines: list[list[Word]] = []
    for word in sorted(words, key=lambda item: item.y + item.height / 2):
        if lines:
            first = lines[-1][0]
            if abs((word.y + word.height / 2) - (first.y + first.height / 2)) <= max(3, min(word.height, first.height) * .55):
                lines[-1].append(word)
                continue
        lines.append([word])
    return [sorted(line, key=lambda word: word.x) for line in lines]


def minimum_confidence(words: list[Word]) -> int | None:
    scores = [word.confidence for word in words if word.confidence is not None]
    return round(min(scores)) if scores else None


class Line:
    def __init__(self, words: list[Word]):
        self.text = " ".join(word.text for word in words)
        self.spans: list[tuple[int, int, Word]] = []
        position = 0
        for word in words:
            self.spans.append((position, position + len(word.text), word))
            position += len(word.text) + 1

    def value(self, start: int, end: int) -> tuple[str, int | None]:
        words = [word for left, right, word in self.spans if left < end and right > start]
        return self.text[start:end].strip(" |;:\t"), minimum_confidence(words)

    def column(self, left: float, right: float) -> tuple[str, int | None]:
        words = [word for _, _, word in self.spans if left <= word.x < right and word.text != "|"]
        return " ".join(word.text for word in words), minimum_confidence(words)


def normalize_id(value: str) -> str:
    return re.sub(r"\s+", "", value).upper()


def observed_date(value: str) -> str | None:
    candidates = DATE_PATTERN.findall(value)
    named = [match for match in NAMED_DATE.finditer(value) if match[2][:3].lower() in MONTHS]
    if not candidates and not named and re.fullmatch(r"[\d./\-\s]+", value):
        compact = re.sub(r"\s+", "", value)
        if DATE_PATTERN.fullmatch(compact):
            candidates.append(compact)
    if len(candidates) + len(named) != 1:
        return None
    if named:
        day, month_name, year = named[0].groups()
        month = MONTHS[month_name[:3].lower()]
    else:
        parts = re.split(r"[-/.]", candidates[0])
        year, month, day = parts if len(parts[0]) == 4 else parts[::-1]
    try:
        return date(int(year), int(month), int(day)).isoformat()
    except ValueError:
        return None


def put(row: dict, field: str, value: str, confidence: int | None):
    if not value or field in row["confidence"]:
        return
    if field == "date":
        value = observed_date(value)
    elif field in {"status", "result"}:
        normalized = value.lower().replace("-", " ").strip()
        statuses = {
            "full": ("completed", "full"), "nc": ("completed", "nc"),
            "completed": ("completed", None), "complete": ("completed", None),
            "full completed": ("completed", "full"), "non conformity": ("completed", "nc"),
            "pending": ("pending", None), "in progress": ("in_progress", None),
        }
        status = statuses.get(normalized)
        if not status or (field == "result" and not status[1]):
            return
        completion, outcome = status
        if not row.get("completion_status"):
            row["completion_status"] = completion
            row["confidence"]["completion_status"] = confidence
        if outcome and row["completion_status"] == completion and not row.get("outcome"):
            row["outcome"] = outcome
            row["confidence"]["outcome"] = confidence
        return
    elif len(value) > (200 if field == "company" else 300):
        return
    if value:
        row[field] = value
        row["confidence"][field] = confidence


def labelled_values(line: Line, row: dict, start: int = 0, end: int | None = None):
    end = len(line.text) if end is None else end
    labels = list(LABEL_PATTERN.finditer(line.text, start, end))
    for index, label in enumerate(labels):
        field = label.lastgroup
        if field != "zed_id":
            stop = labels[index + 1].start() if index + 1 < len(labels) else end
            put(row, field, *line.value(label.end(), stop))


def extract_rows(words: list[Word]) -> list[dict]:
    rows: list[dict] = []
    columns: dict[str, tuple[float, float]] = {}
    previous = None
    for group in physical_lines(words):
        line = Line(group)
        headers = list(HEADER_PATTERN.finditer(line.text))
        if not re.search(r"[:=]", line.text) and len(headers) >= 2 and any(h.lastgroup == "zed_id" for h in headers) and not any(any(c.isdigit() for c in match.group()) for match in ID_PATTERN.finditer(line.text)):
            positions = [(header.lastgroup, next(word.x for left, right, word in line.spans if left <= header.start() < right)) for header in headers]
            columns = {field: (x - 8, positions[index + 1][1] - 8 if index + 1 < len(positions) else float("inf"))
                       for index, (field, x) in enumerate(positions)}
            previous = None
            continue

        matches = []
        for match in ID_PATTERN.finditer(line.text):
            group = match.lastgroup
            zed_id = normalize_id(match.group(group))
            if len(zed_id) <= 120 and any(character.isdigit() for character in zed_id) and not DATE_PATTERN.fullmatch(zed_id[3:].lstrip("-/") if zed_id.startswith("ZED") else zed_id):
                matches.append((zed_id, match.start(), match.end(), line.value(*match.span(group))[1]))
        if not matches and "zed_id" in columns:
            value, confidence = line.column(*columns["zed_id"])
            if re.fullmatch(r"[A-Z0-9/-]{2,120}", value, re.IGNORECASE) and any(character.isdigit() for character in value) and not DATE_PATTERN.fullmatch(value):
                matches.append((normalize_id(value), 0, len(line.text), confidence))

        if not matches:
            if previous is not None and not columns:
                labelled_values(line, previous)
            continue

        previous = None
        for index, (zed_id, start, _, confidence) in enumerate(matches):
            if len(rows) == MAX_ROWS:
                raise OcrFailed("More than 100 ZED IDs were detected. Split the screenshot into smaller sections.")
            row = {"zed_id": zed_id, "confidence": {"zed_id": confidence}}
            if len(matches) == 1:
                for field in ("location", "date", "company", "status", "result"):
                    if field in columns:
                        put(row, field, *line.column(*columns[field]))
                labelled_values(line, row)
                previous = row
            else:
                end = matches[index + 1][1] if index + 1 < len(matches) else len(line.text)
                labelled_values(line, row, start, end)
            rows.append(row)
    return rows


def recognize(content: bytes, settings: Settings) -> list[dict]:
    return extract_rows(recognize_words(content, settings))
