# Log Monitoring Dashboard

Make a portable HTML dashboard of severity counts, service error ratios, and a recent 24-hour error trend from local structured JSON Lines logs. The output is static: no JavaScript, CDNs, telemetry, or network requests.

Requires Python 3.10+; no dependencies. From this folder:

    python dashboard.py --input example.jsonl --html dashboard.html

Open the generated file in your browser. To print JSON to the terminal instead, omit `--html`; add `--json` to do both. Use `--input` more than once to include distinct files. The HTML output path must be new.

Each nonblank input line requires `timestamp` (ISO date and time with a timezone), `service`, and `level`. Supported levels are DEBUG, INFO, WARNING, ERROR, CRITICAL (WARN and FATAL are accepted aliases). Other fields are ignored, and the dashboard does not include raw log messages. Service names are displayed, so review or sanitize those before sharing a report.

For a bounded time range, use `--since` (inclusive) and `--until` (exclusive), both timezone-aware. “Errors” means ERROR plus CRITICAL. The trend includes the latest observed UTC hour and the previous 23, even if empty. An empty window yields an empty report rather than inventing observations.

Limits: 20 files, 100,000 physical lines, 2,000 services, 16 KiB per line, 32 MiB combined. Exit 0 on success or 2 on invalid or unreadable input. No log files are modified. This is an offline snapshot, not a live parser or alerting service.

## Exercise

The example has six events and two errors. Run it again with `--since 2026-11-28T12:00:00Z --html demo-filtered.html`; the later view has one event and no errors. Compare summaries and confirm both charts are based on UTC rather than browser time.

## Tests

    python -m unittest discover -v
