# Transitous Public Transport Tool for Open WebUI

Plans public transport journeys with your AI — using real timetables from
[Transitous](https://transitous.org), the community-run, open-data routing
service built on [MOTIS](https://github.com/Motion-Project/motis).

## Features

- **`plan_trip`** — journeys between place names, stop IDs, or coordinates
  (`"lat,lon"`), returned as markdown or JSON: duration, transfers, and
  per-leg details (line, stops, times). Supports `arrive_by`, number of
  alternatives, and minimum transfer time.
- **`geocode_place`** — resolves place names to stops and addresses with
  their IDs, so the model can chain lookups on its own.
- **Local-time display** — itinerary timestamps are shown in the timezone
  of the requested departure (e.g. `09:02 (+01:00)`), not raw UTC.
- **Pure Python** — stdlib + pydantic only (both bundled with Open WebUI),
  no external services or injected host functions.

## Installation

1. Copy `transitous_public_transport_routing.py` into your Open WebUI
   instance (Admin Panel → Functions → Tools → Create Function, or via the
   tool file upload).
2. Save. The tool's settings (gear icon) should appear.
3. Set the **User Agent Contact** valve — see setup below. **Required.**

## Setup: User Agent Contact (required)

Transitous's usage policy requires every deployment to send a custom
User-Agent identifying the operator, e.g.

```
my-travel-app/1.0 (you@example.org)
```

Set this value in the tool's **User Agent Contact** valve. Until it is
set, the tool refuses to call the API and returns a clear setup message
instead of failing with an opaque HTTP 403.

The contact is deliberately **not hardcoded**: each installation must
identify its own operator.

## Usage

Ask your assistant, for example:

> Plan a trip from Helsinkistraße 78 to Lilienstraße in Munich at 9 am.

Or call the tool directly:

```python
plan_trip(
    origin="48.1289415,11.6888231",
    destination="48.1265475,11.5835275",
    time="2026-12-14T09:00:00+01:00",
)
```

### `plan_trip` parameters

| Parameter | Description |
|---|---|
| `origin` | Place name, stop ID (`de-DELFI_de:09162:2`), or `"lat,lon"` |
| `destination` | Same formats as `origin` |
| `time` | ISO 8601 **with timezone** (e.g. `2026-12-14T09:00:00+01:00`); empty = now (UTC). Itinerary times are displayed in this timezone. |
| `arrive_by` | `true` = `time` is the desired arrival time |
| `num_itineraries` | 1–10 alternatives (default: valve setting) |
| `output_format` | `markdown` or `json` (default: valve setting; JSON keeps UTC times) |
| `transfer_time` | Minimum transfer time in minutes (default 3) |

### Valves (tool settings)

| Valve | Default | Purpose |
|---|---|---|
| `user_agent_contact` | *(empty — required)* | Identifies your app to Transitous |
| `language` | `deu` | Language for stop names/directions |
| `max_itineraries` | `5` | Default number of alternatives |
| `output_format` | `markdown` | Default output format |

## Notes & limitations

- **Timetable window**: Transitous only has timetables loaded for a
  limited future window (currently ~Nov 2026 – Dec 2027). Queries outside
  it return an explicit API error rather than results.
- **Rate limits**: `/plan` is limited (20 req/min/IP); `/geocode` is
  generous (1000 req/min). Fine for personal use.
- **Coverage**: wherever Transitous/MOTIS has data — mainly Europe.
- Place names are geocoded to the first matching stop; ambiguous street
  names may resolve to a different location than intended. For exact
  results, use coordinates or stop IDs.

## Attribution & license

Routing data: [Transitous](https://transitous.org/sources/) (MOTIS),
based on OpenStreetMap and public transport feed data. Attribution to
Transitous and OpenStreetMap is required — the tool includes it in its
output.

This tool is provided for **non-commercial, open-source** use in line
with the Transitous usage policy. See the [API terms](https://transitous.org/api/).

## More from this GitHub

- [LikeTaskManager](https://github.com/rejuce/LikeTaskManager) — Linux AppImage mimicking the Windows Task Manager Performance tab.
- [germany-jobsearch-openwebui-toolbox](https://github.com/rejuce/germany-jobsearch-openwebui-toolbox) — Open WebUI tools for German job search.
- [solidcraft-openwebui-skill](https://github.com/rejuce/solidcraft-openwebui-skill) — Open WebUI skill for 3D modeling with SolidCraft.
- [MDToGotenbergPDF](https://github.com/rejuce/MDToGotenbergPDF) — LLM-generated rendered PDFs via Gotenberg.
- [epub2tts-chatterbox-next](https://github.com/rejuce/epub2tts-chatterbox-next) — EPUB/text to audiobook.