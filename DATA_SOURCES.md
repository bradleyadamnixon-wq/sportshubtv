# Live data sources

## Scope

The dashboard's rotation now follows football-data.org's free competition set:

- England: Premier League and Championship
- Europe: Champions League and European Championship
- Portugal: Primeira Liga
- Netherlands: Eredivisie
- Germany: Bundesliga
- France: Ligue 1
- Italy: Serie A
- Spain: La Liga
- Brazil: Serie A
- World: World Cup

That is 12 competitions. The free plan provides fixtures, tables and delayed scores, with 10 requests per minute. League One, League Two and the National League are not part of the free set.

The three cup competitions (Champions League, European Championship and World Cup) do not have ordinary season tables in this API. Their second rotation view should show group/stage information when available, or a clear cup-stage panel rather than a fake league table.

## Current state

The page checks `data/live.json` every five minutes. Lead stories advance every 60 seconds. The ticker combines news headlines with matches marked live by the feed.

The current JSON is an empty endpoint scaffold. The two English demo divisions still have sample data; the other competitions show waiting states until real data is connected. No match results or tables from football-data.org are in the app yet.

## API integration

football-data.org uses a registered API token. Never put that token in `index.html`, `data/live.json` or any public file. A server-side collector should read it from a GitHub Actions secret and write a normalized public JSON file. The page should only fetch that JSON. Include the required visible attribution: “Football data provided by the Football-Data.org API”.

Map the API competition codes to dashboard keys:

| Dashboard key | API code | Competition |
| --- | --- | --- |
| `champions` | `CL` | Champions League |
| `premier` | `PL` | Premier League |
| `championship` | `ELC` | Championship |
| `portugal` | `PPL` | Primeira Liga |
| `netherlands` | `DED` | Eredivisie |
| `germany` | `BL1` | Bundesliga |
| `france` | `FL1` | Ligue 1 |
| `italy` | `SA` | Serie A |
| `spain` | `PD` | La Liga |
| `brazil` | `BSA` | Brazilian Serie A |
| `worldcup` | `WC` | World Cup |
| `euro` | `EC` | European Championship |

Each match in `leagues[key].scores` is:
`[homeAbbreviation, homeName, homeGoalsOrNull, awayAbbreviation, awayName, awayGoalsOrNull, status, sourceLabel, homeCrestUrl, awayCrestUrl]`.

Each table row in `leagues[key].table` is:
`[clubName, played, points, form1, form2, form3, form4, form5, crestUrl]`, where form values are `W`, `D` or `L`. The competition object can include `emblem` and `name`. The UI only loads crest images from the provider's HTTPS crests host.

## Logo rights

football-data.org's API supplies competition emblems and team crest URLs, and the dashboard now has image slots for them. Its terms say the graphics remain copyrighted by their legal owners and that the app owner must arrange permission to display them. The URLs alone do not grant those rights. Until rights are confirmed, initials are the safe fallback; do not copy logos into this repo.

## Football news

BBC Sport has an official UK football RSS feed that is updated ad hoc, often by the minute. For personal use, BBC terms allow adding its News RSS feed to a site if the feed stays unchanged and prominent BBC credit with a nearby hyperlink is included. The terms say not to add the BBC logo or other branding unless it is already embedded in the feed. The app can show a textual “BBC Sport” credit linked to the source story, but it should not add a separate BBC logo. If the app restructures or rewrites RSS content into custom summary cards, confirm that treatment is permitted before connecting it.

A news item in the UI feed shape is:
`{ "title": "...", "summary": "...", "url": "https://...", "publishedAt": "...", "source": "...", "category": "...", "time": "...", "mark": "NEWS" }`.

The lead box displays one story for roughly a minute, with a source link; the ticker cycles news highlights alongside live match scores.
