# Live data sources

## Current state

The dashboard reads `data/live.json` every five minutes. The page can accept story, score and table payloads, while keeping its sample data if the feed is empty or unavailable. Lead stories advance every 60 seconds. The ticker combines news headlines with matches whose status is live.

The current `data/live.json` is an empty endpoint scaffold; it does not contain real scores or news. The visible match data remains clearly labelled as demo content until a provider is connected.

## Football scores and tables

API-Football is the best coverage match found for the five English divisions in scope: Premier League, Championship, League One, League Two and National League. Its current Pro plan is listed at $16/month before VAT, with 7,500 requests/day; the free plan allows 100 requests/day, which is too small for useful frequent refreshes across five divisions. Before choosing it, confirm its data display/redistribution terms fit a public GitHub Pages dashboard. Keep its API key in a server-side secret (for example a GitHub Actions secret) and have a scheduled collector publish only the normalized `data/live.json` result. Never put the key in `index.html` or this repository.

Suggested refresh: live fixtures every five minutes while a match is active; tables less frequently and after matchdays. The score/table response should map league keys `premier`, `championship`, `leagueone`, `leaguetwo` and `national`.

Each match is an array in the existing display order:
`[homeAbbreviation, homeName, homeGoalsOrNull, awayAbbreviation, awayName, awayGoalsOrNull, status, sourceLabel]`.

Each table row is:
`[clubName, played, points, form1, form2, form3, form4, form5]`, where form values are `W`, `D` or `L`.

## Football news

BBC Sport provides an official UK football RSS feed, updated ad hoc and often by the minute. Its terms allow people to add the BBC News RSS feed to a website if they leave the feed unchanged and show prominent BBC credit and a nearby link. A custom dashboard that picks/rewrites items into a summary carousel may not fit those conditions; business use requires permission. So we should not copy BBC RSS text into this custom layout until the intended use is confirmed. A licensed news feed or an approved BBC integration is needed for the summary cards.

A news item in the UI feed shape is:
`{ "title": "...", "summary": "...", "url": "https://...", "publishedAt": "...", "source": "...", "category": "...", "time": "...", "mark": "NEWS" }`.

The item title, provider summary and source link should be preserved as supplied. The lead box displays one item for roughly one minute, while the ticker cycles the headlines alongside live match scores.
