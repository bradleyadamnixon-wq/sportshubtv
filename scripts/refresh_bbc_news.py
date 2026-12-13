#!/usr/bin/env python3
"""Copy the official BBC Sport football RSS headlines into the dashboard feed."""
from __future__ import annotations

import html
import json
import re
import sys
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen
from xml.etree import ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
DATA_FILE = ROOT / "data" / "live.json"
RSS_URL = "http://newsrss.bbc.co.uk/rss/sportonline_uk_edition/football/rss.xml"


def plain_text(value: str) -> str:
    value = re.sub(r"<[^>]*>", " ", value or "")
    return " ".join(html.unescape(value).split())


def main() -> int:
    request = Request(RSS_URL, headers={"User-Agent": "SportsHubTV/1.0", "Accept": "application/rss+xml, application/xml"})
    try:
        with urlopen(request, timeout=25) as response:
            root = ET.fromstring(response.read())
    except (HTTPError, URLError, ET.ParseError) as exc:
        print(f"BBC feed refresh failed: {exc}", file=sys.stderr)
        return 1

    items = []
    channel = root.find("channel")
    for item in (channel.findall("item") if channel is not None else []):
        title = plain_text(item.findtext("title", ""))
        url = (item.findtext("link") or "").strip()
        summary = plain_text(item.findtext("description", ""))
        published = (item.findtext("pubDate") or "").strip()
        if not title or not url:
            continue
        items.append({
            "mark": "NEWS",
            "category": "Football news",
            "title": title,
            "summary": summary,
            "url": url,
            "publishedAt": published,
            "time": "LATEST",
            "source": "BBC Sport",
        })
        if len(items) >= 20:
            break

    try:
        payload = json.loads(DATA_FILE.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        payload = {"status": "pending", "leagues": {}}
    payload["newsSource"] = "BBC Sport"
    payload["news"] = items
    payload["newsUpdatedAt"] = __import__("datetime").datetime.now(__import__("datetime").timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")
    DATA_FILE.parent.mkdir(parents=True, exist_ok=True)
    DATA_FILE.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"Saved {len(items)} BBC Sport headlines with source links.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
