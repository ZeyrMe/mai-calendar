"""Write confirmed timed appointments as iCalendar events in UTC."""

import hashlib
import re
from datetime import UTC, datetime


def _escape(text):
    text = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]", "", text)
    text = text.replace("\\", "\\\\").replace(";", r"\;").replace(",", r"\,")
    return re.sub(r"\r\n?|\n", r"\\n", text)


def _fold(line):
    parts = []
    size = 0
    for char in line:
        width = len(char.encode("utf-8"))
        if size + width > 75:
            parts.append("\r\n ")
            size = 1
        parts.append(char)
        size += width
    return "".join(parts)


def _stamp(moment):
    return moment.astimezone(UTC).strftime("%Y%m%dT%H%M%SZ")


def export_ical(todos, now):
    lines = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//Zeyr//Mai Calendar//ZH", "CALSCALE:GREGORIAN"]
    count = 0
    for row in todos:
        if (
            row["status"] != "open"
            or row["agreement"] != "confirmed"
            or row["owner_type"] == "care_note"
            or not row["start"]
            or not row["end"]
            or datetime.fromisoformat(row["end"]) <= now
        ):
            continue
        identifier = hashlib.sha256(row["id"].encode("utf-8")).hexdigest()
        lines.extend(
            [
                "BEGIN:VEVENT",
                f"UID:{identifier}@mai-calendar",
                f"SEQUENCE:{row['revision']}",
                f"DTSTAMP:{_stamp(now)}",
                f"DTSTART:{_stamp(datetime.fromisoformat(row['start']))}",
                f"DTEND:{_stamp(datetime.fromisoformat(row['end']))}",
                f"SUMMARY:{_escape(row['text'])}",
                "END:VEVENT",
            ]
        )
        count += 1
    lines.append("END:VCALENDAR")
    content = "\r\n".join(map(_fold, lines)) + "\r\n"
    return {"filename": "mai-calendar.ics", "content": content, "count": count}
