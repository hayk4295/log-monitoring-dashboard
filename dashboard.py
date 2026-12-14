"""Build an offline severity dashboard from local structured logs."""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from html import escape
import json
from pathlib import Path
import sys

LEVELS = ("DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL")
ALIASES = {"WARN": "WARNING", "FATAL": "CRITICAL"}
MAX_ROWS = 100_000
MAX_LINE = 16_384
MAX_BYTES = 32 * 1024 * 1024


def timezone_stamp(value):
    if not isinstance(value, str) or len(value) > 64:
        raise ValueError("invalid timestamp")
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        raise ValueError("timestamp lacks timezone")
    stamp = parsed.astimezone(timezone.utc)
    if not 1970 <= stamp.year <= 2099:
        raise ValueError("timestamp must be within 1970–2099")
    return stamp


def record(raw):
    item = json.loads(raw)
    if not isinstance(item, dict):
        raise ValueError("record must be an object")
    service = item.get("service")
    if not isinstance(service, str) or not 1 <= len(service) <= 100 or not service.isprintable() or not service.strip():
        raise ValueError("invalid service name")
    original_level = item.get("level")
    if not isinstance(original_level, str) or not 1 <= len(original_level) <= 20:
        raise ValueError("invalid severity")
    level = original_level.strip().upper()
    level = ALIASES.get(level, level)
    if level not in LEVELS:
        raise ValueError("invalid severity")
    return service.strip(), level, timezone_stamp(item.get("timestamp"))


def counts(values):
    return {level: values[level] for level in LEVELS}


def bad(values):
    return values["ERROR"] + values["CRITICAL"]


def summarize(paths, since=None, until=None):
    rows = raw_bytes = 0
    totals = Counter()
    by_service = defaultdict(Counter)
    by_hour = defaultdict(Counter)
    earliest = latest = None
    for file_num, path in enumerate(paths, start=1):
        with path.open("rb") as source:
            line_num = 0
            while data := source.readline(MAX_LINE + 1):
                line_num += 1
                rows += 1
                raw_bytes += len(data)
                if len(data) > MAX_LINE or rows > MAX_ROWS or raw_bytes > MAX_BYTES:
                    raise ValueError("input too large: limits are 16 KiB per line, 100,000 lines, and 32 MiB")
                if not data.strip():
                    continue
                try:
                    service, level, at = record(data.decode("utf-8"))
                except (ValueError, OverflowError, RecursionError):
                    raise ValueError(f"input {file_num}, line {line_num}: invalid JSONL record") from None
                if (since is not None and at < since) or (until is not None and at >= until):
                    continue
                if service not in by_service and len(by_service) == 2000:
                    raise ValueError("too many distinct services (maximum 2,000)")
                totals[level] += 1
                by_service[service][level] += 1
                by_hour[at.replace(minute=0, second=0, microsecond=0)][level] += 1
                earliest = at if earliest is None else min(earliest, at)
                latest = at if latest is None else max(latest, at)

    def severity_rate(stats):
        return round(100 * bad(stats) / sum(stats.values()), 2) if stats else 0.0

    services = [{"service": label, "total": sum(profile.values()), "counts": counts(profile),
                 "error_percent": severity_rate(profile)}
                for label, profile in sorted(by_service.items(), key=lambda x: (-bad(x[1]), x[0]))]
    hours = []
    if latest is not None:
        end = latest.replace(minute=0, second=0, microsecond=0)
        for hours_ago in reversed(range(24)):
            at = end - timedelta(hours=hours_ago)
            hours.append({"hour_utc": at.isoformat(), "counts": counts(by_hour.get(at, Counter()))})
    return {"total": sum(totals.values()), "counts": counts(totals),
            "error_percent": severity_rate(totals), "services": services, "recent_24_hours": hours,
            "observed_from": earliest.isoformat() if earliest else None,
            "observed_through": latest.isoformat() if latest else None}


def render_html(summary):
    h = [
        '<!doctype html><html lang="en"><head><meta charset="utf-8">',
        '<meta name="viewport" content="width=device-width, initial-scale=1">',
        "<title>Local Log Severity Dashboard</title><style>",
        "body{font:16px system-ui;max-width:75rem;margin:2rem auto;padding:0 1rem;color:#172b42;background:#f5f8fb}",
        "table{width:100%;border-collapse:collapse;background:white;margin-bottom:2rem}",
        "th,td{border-bottom:1px solid #bccbd8;padding:.55rem;text-align:left}thead{background:#dde8f2}",
        ".cards{display:flex;gap:.7rem;flex-wrap:wrap;padding:0}.cards li{background:white;padding:.75rem;list-style:none}",
        "meter{width:min(16rem,100%)} .scroll{overflow-x:auto}</style></head><body>",
        "<h1>Local Log Severity Dashboard</h1>",
        f"<p>{summary['total']} records, {summary['error_percent']:.2f}% ERROR/CRITICAL.</p>",
        '<ul class="cards">',
    ]
    h += [f"<li>{level}: {summary['counts'][level]}</li>" for level in LEVELS]
    if summary["observed_from"]:
        h.append("</ul><p>Observed range (UTC): " + escape(summary["observed_from"]) +
                 " to " + escape(summary["observed_through"]) + ".</p>")
    else:
        h.append("</ul><p>No records in this view.</p>")
    h.append("<h2>Services</h2><p>Up to 25 shown, ordered by error count. JSON contains all services.</p>")
    h.append('<div class="scroll"><table><thead><tr><th scope="col">Service</th><th scope="col">Total</th>' +
             "".join(f'<th scope="col">{name}</th>' for name in LEVELS) +
             '<th scope="col">Errors %</th></tr></thead><tbody>')
    for item in summary["services"][:25]:
        h.append("<tr><th scope=\"row\">" + escape(item["service"]) + "</th>" +
                 f"<td>{item['total']}</td>" +
                 "".join(f"<td>{item['counts'][name]}</td>" for name in LEVELS) +
                 f"<td>{item['error_percent']:.2f}</td></tr>")
    if not summary["services"]:
        h.append('<tr><td colspan="8">No services in this view.</td></tr>')
    h.append("</tbody></table></div>")
    h.append("<h2>24-hour error trend</h2><p>Ends at the latest observed UTC hour, not the current time.</p>")
    h.append('<div class="scroll"><table><thead><tr><th scope="col">UTC hour</th>'
             '<th scope="col">ERROR and CRITICAL count</th></tr></thead><tbody>')
    peak = max((bad(x["counts"]) for x in summary["recent_24_hours"]), default=0) or 1
    for item in summary["recent_24_hours"]:
        count = bad(item["counts"])
        h.append(f'<tr><th scope="row">{escape(item["hour_utc"])}</th>'
                 f'<td><meter min="0" max="{peak}" value="{count}">{count}</meter> {count}</td></tr>')
    if not summary["recent_24_hours"]:
        h.append('<tr><td colspan="2">No hourly observations in this view.</td></tr>')
    return "\n".join(h + ["</tbody></table></div></body></html>"]) + "\n"


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--input", action="append", required=True, type=Path, help="JSONL file; repeat for more files")
    p.add_argument("--since", help="include timestamps at or after this ISO time with timezone")
    p.add_argument("--until", help="exclude timestamps at or after this ISO time with timezone")
    p.add_argument("--html", type=Path, help="new output file; will not overwrite")
    p.add_argument("--json", action="store_true", help="emit JSON even when writing HTML")
    a = p.parse_args()
    try:
        if not 1 <= len(a.input) <= 20:
            raise ValueError("expected 1–20 input files")
        since = timezone_stamp(a.since) if a.since else None
        until = timezone_stamp(a.until) if a.until else None
        if since and until and since >= until:
            raise ValueError("since must be earlier than until")
        report = summarize(a.input, since, until)
        if a.html is not None:
            html = render_html(report)
            with a.html.open("x", encoding="utf-8") as out:
                out.write(html)
        if a.json or a.html is None:
            print(json.dumps(report, indent=2))
        else:
            print(f"Dashboard written ({report['total']} records).")
    except (OSError, ValueError, OverflowError) as exc:
        print(f"Cannot build dashboard: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
