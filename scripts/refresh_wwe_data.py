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
from zoneinfo import ZoneInfo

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
        title = re.sub(r"\s+WWE News$", "", title).strip()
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


WWE_SCHEDULE_URL = "https://www.wwe.com/article/wwe-upcoming-events"


class TextBlocks(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.parts: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in {"br", "p", "li", "h1", "h2", "h3", "h4", "section"}:
            self.parts.append("\n")

    def handle_data(self, data: str) -> None:
        self.parts.append(data)

    def handle_endtag(self, tag: str) -> None:
        if tag in {"p", "li", "h1", "h2", "h3", "h4", "section"}:
            self.parts.append("\n")


def official_upcoming_events() -> list[dict]:
    parser = TextBlocks()
    parser.feed(get(WWE_SCHEDULE_URL, "text/html,application/xhtml+xml").decode("utf-8", errors="replace"))
    lines = [plain(part) for part in "".join(parser.parts).splitlines()]
    lines = [line for line in lines if line]
    start = next((i for i, line in enumerate(lines) if line.casefold() == "this week"), -1)
    if start < 0:
        start = next((i for i, line in enumerate(lines) if line.casefold() == "upcoming"), -1)
    if start < 0:
        return []

    month = r"(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Sept|Oct|Nov|Dec)\.?|(?:January|February|March|April|May|June|July|August|September|October|November|December)"
    date_pattern = re.compile(r"(?:" + month + r")\s+(\d{1,2}),?\s+(\d{4})", re.I)
    time_pattern = re.compile(r"\b(\d{1,2})(?::(\d{2}))?\s*(a\.m\.|p\.m\.)\s*ET\b", re.I)
    events: list[dict] = []
    previous = ""
    for line in lines[start + 1:]:
        if line.casefold().startswith("what's trending"):
            break
        found = date_pattern.search(line)
        if not found:
            if len(line) > 2 and not line.casefold().startswith(("get tickets", "sign up", "learn more")):
                previous = line
            continue

        title = previous or line[:found.start()].strip(" ,·-")
        previous = ""
        try:
            month_name = re.search(month, found.group(0), re.I).group(0).replace(".", "")
            parsed = datetime.strptime(f"{month_name} {found.group(1)} {found.group(2)}", "%b %d %Y")
        except (AttributeError, ValueError):
            try:
                parsed = datetime.strptime(f"{month_name} {found.group(1)} {found.group(2)}", "%B %d %Y")
            except (NameError, ValueError):
                continue

        time = ""
        clock = time_pattern.search(line)
        event_date = parsed.date()
        if clock:
            hour = int(clock.group(1)) % 12
            if clock.group(3).lower().startswith("p"):
                hour += 12
            minute = int(clock.group(2) or 0)
            eastern = datetime(parsed.year, parsed.month, parsed.day, hour, minute, tzinfo=ZoneInfo("America/New_York"))
            uk_time = eastern.astimezone(ZoneInfo("Europe/London"))
            event_date = uk_time.date()
            time = uk_time.strftime("%H:%M")

        if event_date < datetime.now(ZoneInfo("Europe/London")).date():
            continue
        if not title or title.casefold() in {"this week", "upcoming"} or "aaa " in title.casefold():
            continue
        events.append({
            "id": "wwe-official-" + re.sub(r"[^a-z0-9]+", "-", title.casefold()).strip("-"),
            "title": title,
            "date": event_date.isoformat(),
            "time": time,
            "venue": "",
            "city": "",
            "status": "UPCOMING",
            "summary": "",
            "image": "",
            "leagueBadge": "",
            "url": WWE_SCHEDULE_URL,
        })
    unique: dict[tuple[str, str], dict] = {}
    for event in events:
        unique[(event["date"], event["title"])] = event
    return sorted(unique.values(), key=lambda item: (item["date"], item["time"], item["title"]))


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
        official_events = official_upcoming_events()
        combined_events = []
        seen = set()
        for event in official_events + next_events:
            key = (event.get("date"), event.get("title"))
            if key not in seen:
                seen.add(key)
                combined_events.append(event)
        wrestling.update({
            "source": "TheSportsDB",
            "scheduleSource": "WWE.com",
            "leagueId": "4444",
            "logo": next((event["leagueBadge"] for event in next_events + past_events if event.get("leagueBadge")), ""),
            "events": combined_events[:6],
            "results": past_events[:6],
            "updatedAt": datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z"),
        })
        print(f"Saved {len(combined_events[:6])} upcoming WWE events ({len(official_events)} from WWE.com) and {len(past_events[:6])} recent results.")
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
        print(f"WWE news refresh failed; retaining last headlines.", file=sys.stderr)

    payload["wwe"] = wrestling
    DATA_FILE.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
