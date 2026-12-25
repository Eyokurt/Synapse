"""
Automatically generates docs-site/data/changelog.js from git commit history.

Usage:
    python scripts/generate_changelog.py
    python scripts/generate_changelog.py --limit 60
"""

import argparse
import json
import os
import re
import subprocess
from collections import defaultdict
from datetime import datetime, timezone

CONVENTIONAL_RE = re.compile(r"^(?P<type>[a-z]+)(?:\((?P<scope>[^)]+)\))?!?:\s*(?P<subject>.+)$")


def get_git_commits(limit: int) -> list[dict]:
    cmd = [
        "git",
        "log",
        f"-n{limit}",
        "--date=short",
        "--pretty=format:%h%x1f%ad%x1f%s",
    ]
    out = subprocess.check_output(cmd, text=True, encoding="utf-8", errors="replace")
    entries = []
    for line in out.splitlines():
        if not line.strip():
            continue
        parts = line.split("\x1f")
        if len(parts) != 3:
            continue
        short_hash, date_str, subject = parts
        m = CONVENTIONAL_RE.match(subject)
        if m:
            ctype = m.group("type")
            scope = m.group("scope") or "-"
            desc = m.group("subject")
        else:
            ctype = "other"
            scope = "-"
            desc = subject
        entries.append(
            {
                "hash": short_hash,
                "date": date_str,
                "type": ctype,
                "scope": scope,
                "subject": desc,
            }
        )
    return entries


def build_changelog_section(commits: list[dict]) -> dict:
    by_date: dict[str, list[dict]] = defaultdict(list)
    for c in commits:
        by_date[c["date"]].append(c)

    generated_at = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    blocks = [
        {
            "type": "p",
            "text": f"Automatically generated from git commit history on every build (last updated: {generated_at}).",
        }
    ]

    for date_str in sorted(by_date.keys(), reverse=True):
        blocks.append({"type": "h2", "text": date_str})
        rows = [
            [
                c["type"],
                c["scope"],
                c["subject"],
                {"label": c["hash"], "href": f"https://github.com/Eyokurt/Synapse/commit/{c['hash']}"},
            ]
            for c in by_date[date_str]
        ]
        blocks.append(
            {
                "type": "table",
                "headers": ["Type", "Scope", "Change", "Commit"],
                "rows": rows,
            }
        )

    return {
        "id": "changelog",
        "group": "Project",
        "title": "Changelog",
        "summary": "Chronological record of commits, features, and fixes automatically generated from Git.",
        "blocks": blocks,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate docs-site/data/changelog.js from git log")
    parser.add_argument("--limit", type=int, default=60, help="Max commits to include")
    parser.add_argument(
        "--output",
        default=os.path.join("docs-site", "data", "changelog.js"),
        help="Output JS file path",
    )
    args = parser.parse_args()

    commits = get_git_commits(args.limit)
    section = build_changelog_section(commits)

    os.makedirs(os.path.dirname(args.output), exist_ok=True)
    payload = "window.SYNAPSE_CHANGELOG = " + json.dumps(section, indent=2, ensure_ascii=False) + ";\n"
    with open(args.output, "w", encoding="utf-8") as f:
        f.write(payload)

    print(f"Generated {args.output} with {len(commits)} commits.")


if __name__ == "__main__":
    main()
