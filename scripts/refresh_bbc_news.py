#!/usr/bin/env python3
"""Refresh English-language football and NHL headlines from publisher feeds."""
from __future__ import annotations

import html
import json
import re
import sys
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen
from xml.etree import ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
DATA_FILE = ROOT / "data" / "live.json"
USER_AGENT = "SportsCentreTV/1.0 (personal football dashboard)"
NON_ENGLISH = re.compile(r"[\u3400-\u9fff\u3040-\u30ff\uac00-\ud7af]")
STREAM_PROMO = re.compile(r"\b(live[- ]stream(?:ing)?|streaming links|watch(?:ing)? (?:the )?(?:match|game) live|free streaming|watch live for free|sports stream)\b", re.I)
FEEDS = (
    ("ESPN NHL", "https://www.espn.com/espn/rss/nhl/news"),
    ("CBS Sports NHL", "https://www.cbssports.com/rss/headlines/nhl/"),
    ("BBC Sport", "https://feeds.bbci.co.uk/sport/football/rss.xml"),
    ("BBC Sport Premier League", "https://feeds.bbci.co.uk/sport/football/premier-league/rss.xml"),
    ("BBC Sport Champions League", "https://feeds.bbci.co.uk/sport/football/champions-league/rss.xml"),
    ("EFL", "https://www.efl.com/rss.xml"),
    ("Primeira Liga English", "https://news.google.com/rss/search?q=%28%22Primeira+Liga%22+OR+%22Liga+Portugal%22%29+football&hl=en-GB&gl=GB&ceid=GB%3Aen"),
    ("Sky Sports", "https://www.skysports.com/rss/11095"),
    ("The Guardian", "https://www.theguardian.com/football/rss"),
    ("Bundesliga.com", "https://www.bundesliga.com/rss/en/rss-news.rss"),
    ("Get German Football News", "https://www.getfootballnewsgermany.com/feed/"),
    ("Football Italia", "https://football-italia.net/feed/"),
    ("Football España", "https://www.football-espana.net/feed"),
    ("Get French Football News", "https://www.getfootballnewsfrance.com/feed/"),
    ("Get Belgian & Dutch Football News", "https://getfootballnewsbene.com/feed/"),
)
NHL_SOURCES = {"ESPN NHL", "CBS Sports NHL"}


def plain_text(value: str) -> str:
    value = re.sub(r"<[^>]*>", " ", value or "")
    return " ".join(html.unescape(value).split())


def local_name(tag: str) -> str:
    return tag.rsplit("}", 1)[-1].casefold()


def child_text(element: ET.Element, *names: str) -> str:
    for child in element:
        if local_name(child.tag) in names:
            return plain_text("".join(child.itertext()))
    return ""


def entry_link(element: ET.Element) -> str:
    links = [child for child in element if local_name(child.tag) == "link"]
    for link in links:
        rel = link.attrib.get("rel", "alternate").casefold()
        if rel == "alternate":
            return link.attrib.get("href") or plain_text("".join(link.itertext()))
    return links[0].attrib.get("href", "") if links else ""


def entry_time(element: ET.Element) -> datetime | None:
    value = child_text(element, "pubdate", "published", "updated", "date")
    if not value:
        return None
    try:
        moment = parsedate_to_datetime(value)
    except (TypeError, ValueError, OverflowError):
        try:
            moment = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            return None
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment.astimezone(timezone.utc)


def main() -> int:
    items: list[dict] = []
    available_sources: list[str] = []
    seen: set[str] = set()

    for source, feed_url in FEEDS:
        request = Request(feed_url, headers={
            "User-Agent": USER_AGENT,
            "Accept": "application/rss+xml, application/atom+xml, application/xml, text/xml",
        })
        try:
            with urlopen(request, timeout=25) as response:
                root = ET.fromstring(response.read())
        except (HTTPError, URLError, TimeoutError, ET.ParseError) as exc:
            print(f"{source} feed refresh failed: {exc}", file=sys.stderr)
            continue

        available_sources.append(source)
        entries = [node for node in root.iter() if local_name(node.tag) in {"item", "entry"}]
        for entry in entries:
            title = child_text(entry, "title")
            url = entry_link(entry)
            published = entry_time(entry)
            if not title or not url or not published:
                continue
            key = re.sub(r"[^a-z0-9]+", " ", title.casefold()).strip()
            if key in seen:
                continue
            seen.add(key)
            summary = child_text(entry, "description", "summary", "content", "encoded")
            if NON_ENGLISH.search(title + " " + summary) or STREAM_PROMO.search(title + " " + summary):
                continue
            if re.search(r"\.(?:cn|hk|tw)(?:/|$)", url, re.I):
                continue
            items.append({
                "mark": "NHL" if source in NHL_SOURCES else "NEWS",
                "category": "NHL news" if source in NHL_SOURCES else "Football news",
                "title": title,
                "summary": summary[:500],
                "url": url,
                "publishedAt": published.isoformat(timespec="seconds").replace("+00:00", "Z"),
                "time": "LATEST",
                "source": source,
            })

    items.sort(key=lambda item: item["publishedAt"], reverse=True)
    # A small quota per publisher keeps international stories visible among the UK feeds.
    balanced: list[dict] = []
    counts: dict[str, int] = {}
    for item in items:
        source = item["source"]
        if counts.get(source, 0) >= (6 if source in NHL_SOURCES else 4):
            continue
        counts[source] = counts.get(source, 0) + 1
        balanced.append(item)
    balanced.sort(key=lambda item: item["publishedAt"], reverse=True)
    balanced = balanced[:60]

    try:
        payload = json.loads(DATA_FILE.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        payload = {"status": "pending", "leagues": {}}

    football_sources = [source for source in available_sources if source not in NHL_SOURCES]
    football_items = [item for item in balanced if item["source"] not in NHL_SOURCES]
    nhl_sources = [source for source in available_sources if source in NHL_SOURCES]
    nhl_items = [item for item in balanced if item["source"] in NHL_SOURCES]
    if football_sources:
        payload["newsSource"] = "English football: " + " · ".join(football_sources)
        payload["news"] = football_items
        payload["newsUpdatedAt"] = datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")
        print(f"Saved {len(football_items)} English-language football headlines from {len(football_sources)} publisher feeds.")
    else:
        print("No football news feeds responded; retaining the last available headlines.", file=sys.stderr)

    if nhl_sources:
        nhl_data = payload.get("nhl") or {}
        nhl_data["news"] = nhl_items
        nhl_data["newsSource"] = " · ".join(nhl_sources)
        nhl_data["newsUpdatedAt"] = datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")
        payload["nhl"] = nhl_data
        print("Saved " + str(len(nhl_items)) + " English-language NHL headlines from " + str(len(nhl_sources)) + " publisher feeds: " + ", ".join(nhl_sources) + ".")
    elif not isinstance(payload.get("nhl"), dict):
        payload["nhl"] = {"scores": [], "recentResults": [], "standings": {"east": [], "west": []}, "news": [], "newsSource": "ESPN NHL · CBS Sports NHL"}

    DATA_FILE.parent.mkdir(parents=True, exist_ok=True)
    DATA_FILE.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
