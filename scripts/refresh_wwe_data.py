#!/usr/bin/env python3
"""Refresh WWE events and title holders from WWE.com, with results from TheSportsDB."""
from __future__ import annotations

import html
import json
import re
import sys
from datetime import datetime, timedelta, timezone
from html.parser import HTMLParser
from email.utils import parsedate_to_datetime
import xml.etree.ElementTree as ET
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


WRESTLING_FEEDS = (
    ("Fightful", "https://www.fightful.com/wrestling/rss"),
    ("Wrestling Inc", "https://feeds.feedburner.com/wrestlinginc-news"),
)
WWE_TOPIC = re.compile(
    r"\bWWE\b|\bNXT\b|\bSmackDown\b|\bRaw\b|WrestleMania|Wrestlepalooza|"
    r"Royal Rumble|SummerSlam|Survivor Series|Worlds Collide|John Cena Classic|"
    r"Triple H|Roman Reigns|Cody Rhodes|John Cena|Seth Rollins|CM Punk|Jey Uso|"
    r"Becky Lynch|Rhea Ripley|Liv Morgan|Charlotte Flair|The Rock|Randy Orton|"
    r"Gunther|LA Knight|Sami Zayn|Kevin Owens|Iyo Sky|Bianca Belair|Drew McIntyre|"
    r"Dominik Mysterio|Rey Mysterio|Jade Cargill|Tiffany Stratton|Oba Femi",
    re.I,
)


def child_text(element: ET.Element, *names: str) -> str:
    for child in element:
        if child.tag.rsplit("}", 1)[-1].casefold() in names:
            return plain("".join(child.itertext()))
    return ""


def feed_entry_link(entry: ET.Element) -> str:
    for child in entry:
        if child.tag.rsplit("}", 1)[-1].casefold() == "link":
            return child.attrib.get("href") or plain("".join(child.itertext()))
    return ""


def feed_entry_time(entry: ET.Element) -> datetime | None:
    raw = child_text(entry, "pubdate", "published", "updated", "date")
    if not raw:
        return None
    try:
        parsed = parsedate_to_datetime(raw)
    except (TypeError, ValueError, OverflowError):
        try:
            parsed = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        except ValueError:
            return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def relative_time(published: datetime, now: datetime) -> str:
    minutes = max(1, int((now - published).total_seconds() // 60))
    if minutes < 60:
        return f"{minutes} MIN AGO"
    hours = minutes // 60
    if hours < 24:
        return f"{hours} HR{'S' if hours != 1 else ''} AGO"
    return "LATEST"


def get_news() -> list[dict]:
    now = datetime.now(timezone.utc)
    cutoff = now - timedelta(hours=24)
    items: list[dict] = []
    seen: set[str] = set()

    for source, url in WRESTLING_FEEDS:
        try:
            root = ET.fromstring(get(url, "application/rss+xml,application/atom+xml,application/xml,text/xml"))
        except (HTTPError, URLError, TimeoutError, ET.ParseError) as exc:
            print(f"{source} feed unavailable: {exc}", file=sys.stderr)
            continue

        entries = [node for node in root.iter() if node.tag.rsplit("}", 1)[-1].casefold() in {"item", "entry"}]
        for entry in entries:
            title = child_text(entry, "title")
            summary = child_text(entry, "description", "summary", "content", "encoded")
            published = feed_entry_time(entry)
            if not title or not published or published < cutoff or published > now + timedelta(minutes=5):
                continue
            if not WWE_TOPIC.search(f"{title} {summary}"):
                continue
            link = feed_entry_link(entry)
            key = re.sub(r"[^a-z0-9]+", " ", title.casefold()).strip()
            if key in seen:
                continue
            seen.add(key)
            items.append({
                "mark": "WWE",
                "category": "WWE news",
                "title": title,
                "summary": summary or "Open the source for the full story.",
                "url": link,
                "publishedAt": published.isoformat(timespec="seconds").replace("+00:00", "Z"),
                "time": relative_time(published, now),
                "source": source,
            })

    items.sort(key=lambda item: item["publishedAt"], reverse=True)
    return items[:16]

def map_event(event: dict) -> dict:
    return {
        "id": event.get("idEvent", ""),
        "title": event.get("strEvent") or "WWE event",
        "date": event.get("dateEventLocal") or event.get("dateEvent") or "",
        "time": (event.get("strTimeLocal") or event.get("strTime") or "")[:5],
        "timestamp": event.get("strTimestamp") or "",
        "venue": event.get("strVenue") or "",
        "city": event.get("strCity") or "",
        "status": event.get("strStatus") or "",
        "summary": plain(event.get("strResult") or event.get("strDescriptionEN") or ""),
        "image": event.get("strThumb") or event.get("strSquare") or "",
        "leagueBadge": event.get("strLeagueBadge") or "",
        "url": event.get("strVideo") or "",
    }


def fetch_events(path: str, league_id: str = "4444") -> list[dict]:
    payload = json.loads(get(f"{SPORTSDB}/{path}?id={league_id}").decode("utf-8"))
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
        timestamp = ""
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
            timestamp = uk_time.isoformat(timespec="seconds")

        if event_date < datetime.now(ZoneInfo("Europe/London")).date():
            continue
        if not title or title.casefold() in {"this week", "upcoming"} or "aaa " in title.casefold():
            continue
        events.append({
            "id": "wwe-official-" + re.sub(r"[^a-z0-9]+", "-", title.casefold()).strip("-"),
            "title": title,
            "date": event_date.isoformat(),
            "time": time,
            "timestamp": timestamp,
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



CHAMPIONSHIP_PAGES = (
    ("Undisputed WWE Championship", "https://www.wwe.com/titlehistory/wwe-championship"),
    ("World Heavyweight Championship", "https://www.wwe.com/classics/titlehistory/world-heavyweight-championship"),
    ("WWE Women's Championship", "https://www.wwe.com/classics/titlehistory/wwe-womens-championship"),
    ("Women's World Championship", "https://www.wwe.com/titlehistory/smackdown-womens-championship"),
    ("Intercontinental Championship", "https://www.wwe.com/titlehistory/intercontinental-championship"),
    ("United States Championship", "https://www.wwe.com/titlehistory/united-states-championship"),
    ("Women's Intercontinental Championship", "https://www.wwe.com/classics/titlehistory/womens-intercontinental-championship"),
    ("Women's United States Championship", "https://www.wwe.com/classics/titlehistory/womens-united-states-championship"),
    ("World Tag Team Championship", "https://www.wwe.com/titlehistory/raw-tag-team-championship"),
    ("WWE Tag Team Championship", "https://www.wwe.com/classics/titlehistory/wwe-tag-team-championship"),
    ("WWE Women's Tag Team Championship", "https://www.wwe.com/classics/titlehistory/wwe-womens-tag-team-championship"),
    ("NXT Championship", "https://www.wwe.com/titlehistory/nxt-championship"),
    ("NXT Women's Championship", "https://www.wwe.com/titlehistory/nxt-womens-championship"),
    ("NXT Tag Team Championship", "https://www.wwe.com/titlehistory/nxt-tag-team-championship"),
    ("NXT North American Championship", "https://www.wwe.com/titlehistory/nxt-north-american-championship"),
    ("NXT Women's North American Championship", "https://www.wwe.com/classics/titlehistory/nxt-womens-north-american-championship"),
)


class PageText(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.parts: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in {"br", "p", "div", "li", "h1", "h2", "h3", "h4", "section"}:
            self.parts.append(" ")

    def handle_data(self, data: str) -> None:
        self.parts.append(data)

    def handle_endtag(self, tag: str) -> None:
        if tag in {"p", "div", "li", "h1", "h2", "h3", "h4", "section"}:
            self.parts.append(" ")


def fetch_champion(item: tuple[str, str]) -> dict | None:
    title, url = item
    try:
        document = get(url, "text/html,application/xhtml+xml").decode("utf-8", errors="replace")
        parser = PageText()
        parser.feed(document)
        metadata = MetaTags()
        metadata.feed(document)
    except (HTTPError, URLError, TimeoutError) as exc:
        print(f"WWE title page unavailable ({title}): {exc}", file=sys.stderr)
        return None
    text = plain(" ".join(parser.parts))
    image = metadata.values.get("og:image") or metadata.values.get("twitter:image") or ""
    match = re.search(r"Championship Holder\s+(.+?)(?=\s+(?:Time Held\b|Hall of\b|Championship Holders over time\b|Longest Reign\b))", text, re.I)
    if not match:
        print(f"WWE title holder not parsed ({title}).", file=sys.stderr)
        return None
    name = plain(match.group(1)).strip(" :-")
    if not name or len(name) > 100:
        return None
    return {"title": title, "name": name, "url": url, "image": image}


def refresh_champions() -> list[dict]:
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(max_workers=8) as pool:
        rows = list(pool.map(fetch_champion, CHAMPIONSHIP_PAGES))
    return [row for row in rows if row]


AAA_CHAMPIONSHIP_PAGES = (
    ("AAA Mega Championship", "AAA_Mega_Championship"),
    ("AAA Reina de Reinas Championship", "AAA_Reina_de_Reinas_Championship"),
    ("AAA Latin American Championship", "AAA_Latin_American_Championship"),
    ("AAA World Cruiserweight Championship", "AAA_World_Cruiserweight_Championship"),
    ("AAA World Tag Team Championship", "AAA_World_Tag_Team_Championship"),
    ("AAA World Mixed Tag Team Championship", "AAA_World_Mixed_Tag_Team_Championship"),
    ("AAA World Trios Championship", "AAA_World_Trios_Championship"),
)
AAA_FALLBACK_HOLDERS = {
    "AAA Mega Championship": "El Grande Americano",
    "AAA Reina de Reinas Championship": "La Catalina",
    "AAA Latin American Championship": "La Parka",
    "AAA World Cruiserweight Championship": "Rey Fénix",
    "AAA World Tag Team Championship": "The Wagner Brothers (El Hijo de Dr. Wagner Jr. and Galeno)",
    "AAA World Mixed Tag Team Championship": "Big Mami and Niño Hamburguesa",
    "AAA World Trios Championship": "Los Perros del Mal (Daga, Angel, and Berto)",
}


class WikiInfoboxRows(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.in_row = False
        self.in_cell = False
        self.cell: list[str] = []
        self.row: list[str] = []
        self.rows: list[list[str]] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag == "tr":
            self.in_row = True
            self.row = []
        elif self.in_row and tag in {"th", "td"}:
            self.in_cell = True
            self.cell = []
        elif self.in_cell and tag == "br":
            self.cell.append(" / ")
        elif self.in_cell and tag == "img":
            alt = dict(attrs).get("alt") or ""
            if alt:
                self.cell.append(alt)

    def handle_data(self, data: str) -> None:
        if self.in_cell:
            self.cell.append(data)

    def handle_endtag(self, tag: str) -> None:
        if tag in {"th", "td"} and self.in_cell:
            self.row.append(plain("".join(self.cell)))
            self.cell = []
            self.in_cell = False
        elif tag == "tr" and self.in_row:
            if self.row:
                self.rows.append(self.row)
            self.row = []
            self.in_row = False


def fetch_aaa_champion(item: tuple[str, str]) -> dict | None:
    title, slug = item
    url = "https://en.wikipedia.org/wiki/" + slug
    try:
        document = get(url, "text/html,application/xhtml+xml").decode("utf-8", errors="replace")
    except (HTTPError, URLError, TimeoutError) as exc:
        print(f"AAA title page unavailable ({title}): {exc}", file=sys.stderr)
        return None
    parser = WikiInfoboxRows()
    parser.feed(document)
    holder = ""
    for row in parser.rows:
        if len(row) >= 2 and re.search(r"current champion", row[0], re.I):
            holder = row[1].strip(" :-")
            break
    if not holder:
        print(f"AAA title holder not parsed ({title}); retaining known holder if available.", file=sys.stderr)
        return None
    metadata = MetaTags()
    metadata.feed(document)
    return {"title": title, "name": holder, "url": url, "image": metadata.values.get("og:image") or ""}


def fetch_aaa_champions() -> list[dict]:
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(max_workers=7) as pool:
        rows = list(pool.map(fetch_aaa_champion, AAA_CHAMPIONSHIP_PAGES))
    found = {row["title"]: row for row in rows if row}
    for title, slug in AAA_CHAMPIONSHIP_PAGES:
        if title not in found:
            found[title] = {
                "title": title,
                "name": AAA_FALLBACK_HOLDERS[title],
                "url": "https://en.wikipedia.org/wiki/" + slug,
                "image": "",
            }
    return [found[title] for title, _ in AAA_CHAMPIONSHIP_PAGES]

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
        champions = refresh_champions()
        merged_champions = {item.get("title", "").casefold(): item for item in existing.get("champions", []) if item.get("title")}
        merged_champions.update({item.get("title", "").casefold(): item for item in champions if item.get("title")})
        guaranteed_holders = {
            "Intercontinental Championship": ("Ethan Page", "https://www.wwe.com/titlehistory/intercontinental-championship"),
            "NXT Women's Championship": ("Kendal Grey", "https://www.wwe.com/titlehistory/nxt-womens-championship"),
        }
        for title, (holder, url) in guaranteed_holders.items():
            if title.casefold() not in merged_champions:
                merged_champions[title.casefold()] = {"title": title, "name": holder, "url": url, "image": ""}
        old_aaa = payload.get("aaa") or {}
        try:
            aaa_events = fetch_events("eventsnextleague.php", "4593")
            aaa_results = fetch_events("eventspastleague.php", "4593")
            aaa_champions = fetch_aaa_champions()
        except (HTTPError, URLError, TimeoutError, json.JSONDecodeError, ValueError) as exc:
            print(f"AAA refresh failed; retaining last AAA data: {exc}", file=sys.stderr)
            aaa_events = old_aaa.get("events") or []
            aaa_results = old_aaa.get("results") or []
            aaa_champions = old_aaa.get("champions") or []
        if not aaa_champions:
            aaa_champions = old_aaa.get("champions") or []
        aaa = dict(old_aaa)
        aaa.update({
            "source": "TheSportsDB", "leagueId": "4593",
            "logo": next((event["leagueBadge"] for event in aaa_events + aaa_results if event.get("leagueBadge")), old_aaa.get("logo", "")),
            "events": aaa_events[:12], "results": aaa_results[:12],
            "champions": aaa_champions,
            "championsSource": "Wikipedia current title pages",
            "updatedAt": datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z"),
        })
        payload["aaa"] = aaa
        wrestling.update({
            "source": "TheSportsDB",
            "scheduleSource": "WWE.com",
            "championsSource": "WWE.com title history",
            "leagueId": "4444",
            "logo": next((event["leagueBadge"] for event in next_events + past_events if event.get("leagueBadge")), ""),
            "events": combined_events[:12],
            "results": past_events[:12],
            "champions": list(merged_champions.values()),
            "championsUpdatedAt": datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z") if champions else existing.get("championsUpdatedAt", ""),
            "updatedAt": datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z"),
        })
        print(f"Saved {len(combined_events[:12])} WWE upcoming events, {len(past_events[:12])} WWE results and {len(merged_champions)} WWE title holders; {len(aaa_events[:12])} AAA upcoming events, {len(aaa_results[:12])} AAA results and {len(aaa_champions)} AAA title holders.")
    except (HTTPError, URLError, TimeoutError, json.JSONDecodeError, ValueError) as exc:
        print(f"WWE event refresh failed; retaining last event data: {exc}", file=sys.stderr)

    headlines = get_news()
    wrestling["news"] = headlines
    wrestling["newsSource"] = "Fightful · Wrestling Inc · last 24 hours"
    print(f"Saved {len(headlines)} WWE-related headlines from wrestling outlets in the last 24 hours.")

    payload["wwe"] = wrestling
    DATA_FILE.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
