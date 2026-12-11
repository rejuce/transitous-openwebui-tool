"""
title: Transitous Public Transport Routing
description: Plans public transport journeys between two points using the free Transitous API (MOTIS routing, community-run, open data). Supports stop names, stop IDs and coordinates; returns itineraries with duration, transfers and legs as markdown or JSON. First-time setup: set the 'User Agent Contact' valve (required by Transitous's usage policy).
version: 1.3.1
Requires: pydantic (bundled with Open WebUI). No other third-party
packages, no injected host functions. See https://transitous.org/api/
for the usage policy: non-commercial open source only, custom
User-Agent with the OPERATOR'S contact information required (set the
User Agent Valve — deliberately not hardcoded), attribution to
https://transitous.org/sources/ and OpenStreetMap required.
"""
import asyncio
import json
import re
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone

from pydantic import BaseModel, Field

API_BASE = "https://api.transitous.org/api"

# Generic placeholder shown until the operator configures a real contact.
# Installers MUST replace this with their own name/contact (see _headers).
DEFAULT_UA_CONTACT = "transitous-openwebui-tool/1.3 (https://github.com/YOUR_REPO)"


class Tools:
    # Valves must be nested inside Tools and be a pydantic BaseModel:
    # Open WebUI checks hasattr(tools_instance, "Valves"), builds the
    # settings UI via Valves.model_json_schema(), and loads saved values
    # with Valves(**saved_values). Plain classes / module-level classes
    # are not discovered; UI labels come from Field(description=...).
    class Valves(BaseModel):
        user_agent_contact: str = Field(
            default="",
            description="REQUIRED: identifies your app to Transitous, "
            "e.g. 'my-travel-app/1.0 (you@example.org)'. Without it "
            "Transitous returns HTTP 403.",
        )
        language: str = Field(
            default="deu",
            description="Language tag for stop names and directions (deu, eng, ...)",
        )
        max_itineraries: int = Field(
            default=5,
            description="Default number of itineraries per query (1-10)",
        )
        output_format: str = Field(
            default="markdown",
            description='Default output format: "markdown" or "json"',
        )

    def __init__(self):
        # Defensive: fall back to defaults if the loader did not provide
        # valves (keeps the tool usable outside Open WebUI too).
        if not hasattr(self, "valves"):
            self.valves = self.Valves()

    # ------------------------------------------------------------------ #
    # Internal helpers (leading underscore: not exposed to the model)     #
    # ------------------------------------------------------------------ #
    def _headers(self) -> dict:
        """Build the User-Agent header required by the Transitous policy.
        Prefers the configured Valve; falls back to the generic placeholder.
        Raises RuntimeError while the placeholder is unedited, so nobody
        accidentally impersonates another operator (policy requirement).
        """
        contact = ""
        try:
            contact = (getattr(self.valves, "user_agent_contact", "") or "").strip()
        except Exception:
            pass  # Valves not loaded: fall through to the default below
        if not contact:
            contact = DEFAULT_UA_CONTACT
        if "YOUR_REPO" in contact:
            raise RuntimeError(
                "First-time setup required: set the 'User Agent Contact' "
                "valve in the tool settings to identify YOUR application, "
                "e.g. 'my-travel-app/1.0 (you@example.org)'. Transitous "
                "requires every deployment to send a custom User-Agent "
                "with the operator's contact information "
                "(https://transitous.org/api/). The fallback is a generic "
                "placeholder on purpose — it is never sent to the API."
            )
        ua = f"TransitousTool/1.3 ({contact})"
        return {"User-Agent": ua, "Accept": "application/json"}

    async def _get(self, path: str, params: dict) -> dict:
        """GET an API path. Fetches via urllib in a worker thread (the
        sandbox provides no `http_request` host function). Returns the
        parsed JSON body, or raises RuntimeError for non-2xx responses.
        """
        url = API_BASE + path
        if params:
            url += "?" + urllib.parse.urlencode(params)

        def _fetch():
            req = urllib.request.Request(url, headers=self._headers())
            try:
                with urllib.request.urlopen(req, timeout=30) as resp:
                    return resp.status, resp.read().decode("utf-8", "replace")
            except urllib.error.HTTPError as err:
                return err.code, err.read().decode("utf-8", "replace")
            except Exception as err:  # DNS, timeout, connection refused...
                return 0, f"{type(err).__name__}: {err}"

        status, text = await asyncio.to_thread(_fetch)
        if status != 200:
            raise RuntimeError(
                f"Transitous API error {status} for {path}: {text[:300]}"
            )
        try:
            return json.loads(text)
        except ValueError:
            raise RuntimeError(
                f"Transitous API returned non-JSON for {path}: {text[:200]}"
            )

    def _resolve_place(self, value: str):
        """Turn a user-provided place into a `fromPlace`/`toPlace` value.
        Accepts stop IDs (contain ":" or "way/"/"node/" prefixes),
        "lat,lon" coordinates, or returns None for a place name that must
        be geocoded first (the caller then calls _geocode_stop).
        """
        value = (value or "").strip()
        if not value:
            raise RuntimeError("Empty place given")
        # Stop ID (e.g. de-DELFI_de:09162:2, way/123, node/456)
        if ":" in value or value.startswith(("way/", "node/")):
            return value
        # Coordinate pair "lat,lon"
        if re.fullmatch(r"-?\d+(\.\d+)?\s*,\s*-?\d+(\.\d+)?", value):
            return value.replace(" ", "")
        return None

    def _format_time(self, value: str) -> str:
        """Validate/normalise an ISO 8601 time with timezone.
        Transitous rejects timestamps without a timezone (HTTP 400).
        Accepts "YYYY-MM-DDTHH:MM[:SS]" and appends Z when none is given;
        passes through anything with Z or ±HH:MM.
        """
        value = (value or "").strip()
        if not value:
            now = datetime.now(timezone.utc)
            return now.strftime("%Y-%m-%dT%H:%M:%SZ")
        if value.endswith("Z") or re.search(r"[+-]\d{2}:\d{2}$", value):
            return value
        # No timezone: assume UTC (explicit and safe).
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(:\d{2})?", value):
            return value + "Z"
        raise RuntimeError(
            f"Unparsable time '{value}'. Use ISO 8601 with timezone, "
            "e.g. 2026-12-11T12:00:00Z."
        )

    async def _geocode_stop(self, name: str) -> str:
        """Geocode a place name to its first STOP id."""
        body = await self._get(
            "/v1/geocode",
            {"text": name, "lang": self.valves.language or "deu"},
        )
        if not isinstance(body, list) or not body:
            raise RuntimeError(f"No geocoding result for '{name}'")
        for hit in body:
            if hit.get("type") == "STOP":
                return hit["id"]
        raise RuntimeError(f"No stop found for '{name}' (top hits are places)")

    # ------------------------------------------------------------------ #
    # Time-display helpers                                                #
    # ------------------------------------------------------------------ #
    @staticmethod
    def _display_offset(when: str):
        """Extract the UTC offset (as timedelta) from a normalised ISO time
        string, so itinerary timestamps can be shown in the same zone the
        caller requested. Returns None when the offset cannot be determined
        (e.g. a trailing "Z"), in which case callers keep UTC.
        """
        m = re.search(r"([+-])(\d{2}):(\d{2})$", when or "")
        if not m:
            return None
        sign = 1 if m.group(1) == "+" else -1
        hours, minutes = int(m.group(2)), int(m.group(3))
        return sign * timedelta(hours=hours, minutes=minutes)

    @staticmethod
    def _fmt_time(value: str, offset) -> str:
        """Render an API timestamp ("...Z" or "...±HH:MM") for display.
        Converts to `offset` (a timedelta) when given, else keeps UTC.
        Always shows the offset so the zone is unambiguous, e.g.
        "09:02 (+01:00)". Falls back to the raw value on any parse error.
        """
        if not value:
            return "?"
        try:
            if value.endswith("Z"):
                dt = datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ").replace(
                    tzinfo=timezone.utc
                )
            else:
                dt = datetime.fromisoformat(value)
        except ValueError:
            return value  # Not a recognised timestamp: show as-is
        if offset is not None:
            dt = dt.astimezone(timezone(offset))
        else:
            dt = dt.astimezone(timezone.utc)
        off = dt.utcoffset()
        total_min = int(off.total_seconds() // 60)
        sign = "+" if total_min >= 0 else "-"
        h, rem = divmod(abs(total_min), 60)
        offset_str = f"{sign}{h:02d}:{rem:02d}"
        return dt.strftime("%H:%M") + f" ({offset_str})"

    def _minutes(self, seconds) -> str:
        """Format a duration in seconds as e.g. '8 min' or '1 h 5 min'."""
        try:
            seconds = int(seconds)
        except (TypeError, ValueError):
            return "?"
        if seconds < 60:
            return f"{seconds} s"
        minutes = seconds // 60
        if minutes < 60:
            return f"{minutes} min"
        hours, rem = divmod(minutes, 60)
        return f"{hours} h {rem} min" if rem else f"{hours} h"

    def _leg_label(self, leg: dict) -> str:
        """Human-readable label for one leg (transit line or mode)."""
        mode = (leg.get("mode") or "?").upper()
        name = leg.get("displayName") or leg.get("routeShortName") or ""
        if name:
            return f"{mode} {name}".strip()
        return mode

    def _itinerary_to_markdown(self, itin: dict, index: int, offset=None) -> str:
        """Render one itinerary as a markdown block. `offset` (a timedelta)
        sets the display timezone for all timestamps; None keeps UTC.
        """
        duration = self._minutes(itin.get("duration"))
        transfers = itin.get("transfers", 0)
        start = self._fmt_time(itin.get("startTime", ""), offset)
        end = self._fmt_time(itin.get("endTime", ""), offset)
        legs = itin.get("legs", [])
        lines = [
            f"**Option {index}:** {duration}, {transfers} transfer(s), "
            f"{start} → {end}"
        ]
        for leg in legs:
            frm = (leg.get("from") or {}).get("name", "?")
            to = (leg.get("to") or {}).get("name", "?")
            label = self._leg_label(leg)
            leg_start = self._fmt_time(leg.get("startTime", ""), offset)
            leg_end = self._fmt_time(leg.get("endTime", ""), offset)
            lines.append(
                f"- {label}: {frm} → {to} ({leg_start} → {leg_end})"
            )
        return "\n".join(lines)

    def _itinerary_to_dict(self, itin: dict) -> dict:
        """Compact, model-friendly dict for one itinerary. Times are kept
        as returned by the API (UTC) — structured output stays faithful to
        the source; the markdown path is where display conversion happens.
        """
        legs = []
        for leg in itin.get("legs", []):
            legs.append(
                {
                    "mode": leg.get("mode"),
                    "from": (leg.get("from") or {}).get("name"),
                    "to": (leg.get("to") or {}).get("name"),
                    "start": leg.get("startTime"),
                    "end": leg.get("endTime"),
                    "duration_s": leg.get("duration"),
                    "line": leg.get("displayName") or leg.get("routeShortName"),
                }
            )
        return {
            "duration_s": itin.get("duration"),
            "transfers": itin.get("transfers"),
            "start": itin.get("startTime"),
            "end": itin.get("endTime"),
            "legs": legs,
        }

    async def _resolve_and_plan(
        self, origin: str, destination: str, time: str, arrive_by: bool,
        num_itineraries: int, output_format: str, transfer_time: int = 3,
    ) -> str:
        """Shared implementation of plan_trip."""
        # Resolve places (geocode names on demand)
        from_place = self._resolve_place(origin)
        if from_place is None:
            from_place = await self._geocode_stop(origin.strip())
        to_place = self._resolve_place(destination)
        if to_place is None:
            to_place = await self._geocode_stop(destination.strip())
        when = self._format_time(time)
        params = {
            "fromPlace": from_place,
            "toPlace": to_place,
            "time": when,
            "arriveBy": str(bool(arrive_by)).lower(),
            "language": self.valves.language or "deu",
            "numItineraries": str(max(1, min(int(num_itineraries), 10))),
            "transferTime": str(max(0, int(transfer_time))),
        }
        # v5/plan verified working live: Transitous's nginx routes
        # /api/v{1-6}/plan to the same MOTIS backend.
        body = await self._get("/v5/plan", params)
        itineraries = body.get("itineraries", []) or []
        direct = body.get("direct", []) or []
        # Display timezone: derive from the requested `time` (no new param).
        offset = self._display_offset(when)
        if output_format == "json":
            payload = {
                "origin": from_place,
                "destination": to_place,
                "time": when,
                "itineraries": [self._itinerary_to_dict(i) for i in itineraries],
                "direct": [self._itinerary_to_dict(i) for i in direct],
            }
            return json.dumps(payload, ensure_ascii=False, indent=1)
        # markdown
        if not itineraries and not direct:
            return (
                f"No journey found from {from_place} to {to_place} at {when}. "
                "Check the place names/coordinates and the time (must include "
                "a timezone, e.g. 2026-12-11T12:00:00Z). Note: Transitous only "
                "has timetables loaded for a limited future window."
            )
        # Show the requested departure in the caller's own zone for clarity.
        when_disp = self._fmt_time(when, offset)
        lines = [
            f"Journey from **{from_place}** to **{to_place}**, "
            f"departure {when_disp}:",
            "",
        ]
        for idx, itin in enumerate(itineraries, start=1):
            lines.append(self._itinerary_to_markdown(itin, idx, offset))
            lines.append("")
        if direct:
            lines.append(
                f"Direct connection: {self._minutes(direct[0].get('duration'))}"
            )
        lines.append("")
        lines.append(
            "Data: Transitous (https://transitous.org/sources/), "
            "routing by MOTIS. Attribution to OpenStreetMap required."
        )
        return "\n".join(lines)

    # ------------------------------------------------------------------ #
    # Public tools (exposed to the model)                                 #
    # ------------------------------------------------------------------ #
    async def plan_trip(
        self,
        origin: str,
        destination: str,
        time: str = "",
        arrive_by: bool = False,
        num_itineraries: int = None,
        output_format: str = None,
        transfer_time: int = 3,
    ) -> str:
        """
        Plans a public transport journey between two points using the
        free Transitous API (MOTIS routing, community-run, open data).
        :param origin: Start point. A place name ("Marienplatz München"),
            a stop ID ("de-DELFI_de:09162:2"), or coordinates "lat,lon"
            ("48.137047,11.575386").
        :param destination: Goal, same formats as origin.
        :param time: Departure (or arrival, see arrive_by) as ISO 8601
            WITH timezone, e.g. "2026-12-11T12:00:00Z" or
            "2026-12-11T12:00:00+01:00". Empty string = now (UTC).
            Itinerary times are displayed in this same timezone.
        :param arrive_by: True means `time` is the desired arrival time
            instead of the departure time.
        :param num_itineraries: How many alternative journeys to return
            (1-10). Omit to use the 'Max itineraries' valve default.
        :param output_format: "markdown" for a readable list, "json" for
            structured data. Omit to use the 'Output format' valve default.
        :param transfer_time: Minimum transfer time in minutes (default 3).
        :return: Itineraries with total duration, transfers, and per-leg
            details (line, stops, times), plus direct connections.
        """
        # Valve defaults: None sentinel means "not specified by the caller".
        if num_itineraries is None:
            num_itineraries = getattr(self.valves, "max_itineraries", 5)
        if output_format is None:
            output_format = getattr(self.valves, "output_format", "markdown")
        fmt = (output_format or "markdown").strip().lower()
        if fmt not in ("markdown", "json"):
            fmt = "markdown"
        try:
            return await self._resolve_and_plan(
                origin, destination, time, arrive_by, num_itineraries, fmt,
                transfer_time,
            )
        except RuntimeError as err:
            # Return errors as strings the model can act on (per docs).
            return f"Transitous routing failed: {err}"

    async def geocode_place(self, query: str) -> str:
        """
        Geocodes a place name (station, stop, address) via the Transitous
        geocoder and lists the best matches with their stop IDs.
        :param query: The place to look up, e.g. "München Hauptbahnhof".
        :return: Markdown list of matches: type, name, stop ID, lat/lon.
        """
        try:
            body = await self._get(
                "/v1/geocode",
                {"text": query, "lang": self.valves.language or "deu"},
            )
        except RuntimeError as err:
            return f"Geocoding failed: {err}"
        if not isinstance(body, list) or not body:
            return f"No results for '{query}'."
        lines = [f"Geocoding results for '{query}':", ""]
        for hit in body[:8]:
            name = hit.get("name", "?")
            typ = hit.get("type", "?")
            stop_id = hit.get("id", "?")
            lat = hit.get("lat")
            lon = hit.get("lon")
            lines.append(f"- [{typ}] {name} — id: `{stop_id}` ({lat}, {lon})")
        return "\n".join(lines)