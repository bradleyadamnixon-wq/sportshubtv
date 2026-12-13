#!/usr/bin/env python3
"""Refresh WWE event cards from TheSportsDB and headlines from WWE.com."""
from __future__ import annotations

import html
import json
import re
import sys
from datetime import datetime, timezone
from html.parser import HTMLParser
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]
DATA_FILE = ROOT / "data" / "live.json"
SPORTSDB = "https://www.thesportsdb.com/api/v1/json/123"
WWE_NEWS_URL = "https://www.wwe.com/news"
USER_AGENT = "SportsCentreTV/1.0 (personal dashboard)"


def get(url: str, accept: str = "application/json") -> bytes:
    request = Request(url, headers={"User-Agent": USER_AGENT, "Accept": accept})
    with urlopen(request, timeout=25) as response:
        return response.read()


def plain(value: str | None) -> str:
    return " ".join(html.unescape(re.sub(r"<[^>]+>", " ", value or "")).split())


class ArticleLinks(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.href = ""
        self.parts: list[str] = []
        self.items: list[tuple[str, str]] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag == "a":
            self.href = dict(attrs).get("href") or ""
            self.parts = []

    def handle_data(self, data: str) -> None:
        if self.href:
            self.parts.append(data)

    def handle_endtag(self, tag: str) -> None:
        if tag == "a" and self.href:
            title = plain(" ".join(self.parts))
            path = self.href.split("?", 1)[0]
            if path.startswith("/article/") or path.startswith("https://www.wwe.com/article/"):
                if title and len(title) > 12:
                    url = self.href if self.href.startswith("http") else "https://www.wwe.com" + self.href
                    if (title, url) not in self.items:
                        self.items.append((title, url))
            self.href = ""
            self.parts = []


class MetaTags(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.values: dict[str, str] = {}

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag != "meta":
            return
        values = {key.lower(): value or "" for key, value in attrs}
        key = values.get("property") or values.get("name")
        if key:
            self.values[key.lower()] = html.unescape(values.get("content", "")).strip()


def summarize_article(url: str) -> tuple[str, str]:
    try:
        parser = MetaTags()
        parser.feed(get(url, "text/html,application/xhtml+xml").decode("utf-8", errors="replace"))
        summary = parser.values.get("og:description") or parser.values.get("description") or ""
        published = parser.values.get("article:published_time") or parser.values.get("og:updated_time") or ""
        return plain(summary), published
    except (HTTPError, URLError, TimeoutError):
        return "", ""


def get_news() -> list[dict]:
    parser = ArticleLinks()
    parser.feed(get(WWE_NEWS_URL, "text/html,application/xhtml+xml").decode("utf-8", errors="replace"))
    items: list[dict] = []
    for title, url in parser.items[:8]:
        summary, published = summarize_article(url)
        title = re.sub(r"\\s+WWE News$", "", title).strip()
        items.append({
            "mark": "WWE",
            "category": "WWE news",
            "title": title,
            "summary": summary or "Open WWE.com for the full story.",
            "url": url,
            "publishedAt": published,
            "time": "LATEST",
            "source": "WWE.com",
        })
    return items


def map_event(event: dict) -> dict:
    return {
        "id": event.get("idEvent", ""),
        "title": event.get("strEvent") or "WWE event",
        "date": event.get("dateEventLocal") or event.get("dateEvent") or "",
        "time": (event.get("strTimeLocal") or event.get("strTime") or "")[:5],
        "venue": event.get("strVenue") or "",
        "city": event.get("strCity") or "",
        "status": event.get("strStatus") or "",
        "summary": plain(event.get("strResult") or event.get("strDescriptionEN") or ""),
        "image": event.get("strThumb") or event.get("strSquare") or "",
        "leagueBadge": event.get("strLeagueBadge") or "",
        "url": event.get("strVideo") or "",
    }


def fetch_events(path: str) -> list[dict]:
    payload = json.loads(get(f"{SPORTSDB}/{path}?id=4444").decode("utf-8"))
    return [map_event(event) for event in payload.get("events") or []]


def main() -> int:
    try:
        payload = json.loads(DATA_FILE.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        payload = {"status": "pending", "news": [], "leagues": {}}

    existing = payload.get("wwe") or {}
    wrestling = dict(existing)
    try:
        next_events = fetch_events("eventsnextleague.php")
        past_events = fetch_events("eventspastleague.php")
        wrestling.update({
            "source": "TheSportsDB",
            "leagueId": "4444",
            "logo": next((event["leagueBadge"] for event in next_events + past_events if event.get("leagueBadge")), ""),
            "events": next_events[:6],
            "results": past_events[:6],
            "updatedAt": datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z"),
        })
        print(f"Saved {len(next_events[:6])} upcoming WWE events and {len(past_events[:6])} recent results.")
    except (HTTPError, URLError, TimeoutError, json.JSONDecodeError, ValueError) as exc:
        print(f"WWE event refresh failed; retaining last event data: {exc}", file=sys.stderr)

    try:
        headlines = get_news()
        if headlines:
            wrestling["news"] = headlines
            wrestling["newsSource"] = "WWE.com"
            print(f"Saved {len(headlines)} WWE headlines from WWE.com.")
        else:
            print("WWE news page had no parseable stories; retaining last headlines.")
    except (HTTPError, URLError, TimeoutError, UnicodeError) as exc:
        print(f"WWE news refresh failed; retaining last headlines: {exc}", file=sys.stderr)

    payload["wwe"] = wrestling
    DATA_FILE.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
