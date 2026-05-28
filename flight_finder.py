"""
flight_finder.py
----------------
A CLI that finds the 5 lowest airfares between two cities for one or more
travel dates, powered by Google's gemini-2.5-flash model with Google Search grounding
for real-time pricing data.

Usage:
    python flight_finder.py --from "San Francisco" --to "Tokyo" --dates 2026-08-15 2026-08-22
Requires:
    - GEMINI_API_KEY environment variable (or --api-key flag)
    - google-genai, rich (see requirements.txt)
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from dataclasses import dataclass
from datetime import datetime, date
from typing import Any

from google import genai
from google.genai import types
from rich.console import Console
from rich.panel import Panel
from rich.table import Table
from rich.text import Text


# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------

# gemini-2.5-flash model.
DEFAULT_MODEL = "gemini-2.5-flash"

# Aliases callers may use to keep their CLI short.
MODEL_ALIASES = {
    "pro": "gemini-2.5-flash",
    "flash": "gemini-2.5-flash",
    "flash-lite": "gemini-2.5-flash",
    "2.5-pro": "gemini-2.5-pro",
    "2.5-flash": "gemini-2.5-flash",
}


# ---------------------------------------------------------------------------
# Data model
# ---------------------------------------------------------------------------

@dataclass
class SearchQuery:
    origin: str
    destination: str
    dates: list[str]
    currency: str = "USD"
    passengers: int = 1
    cabin: str = "economy"


# ---------------------------------------------------------------------------
# Gemini-backed fare finder
# ---------------------------------------------------------------------------

class FlightFinder:
    """Thin wrapper around the Gen AI SDK that returns structured fare data."""

    def __init__(self, api_key: str | None = None, model: str = DEFAULT_MODEL) -> None:
        key = api_key or os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY")
        if not key:
            raise RuntimeError(
                "Missing API key. Set GEMINI_API_KEY in your environment, "
                "or pass --api-key on the command line."
            )
        self.client = genai.Client(api_key=key)
        self.model = MODEL_ALIASES.get(model, model)

    # ---- prompt construction --------------------------------------------------

    @staticmethod
    def _build_prompt(q: SearchQuery) -> str:
        dates_str = ", ".join(q.dates)
        return f"""You are a flight-pricing research assistant. Use Google Search to find current airfares from reliable sources (Google Flights, Kayak, Skyscanner, airline sites).

SEARCH PARAMETERS
- Origin: {q.origin}
- Destination: {q.destination}
- Travel dates: {dates_str}
- Passengers: {q.passengers}
- Cabin class: {q.cabin}
- Currency: {q.currency}

TASK
For each travel date listed, search the lowest available one-way fares. Then,
across ALL dates combined, return the 5 cheapest options overall, sorted by
price ascending. Only include fares you actually found in search results — do
not fabricate. If you cannot find 5 real fares, return fewer and explain in
the `notes` field.

OUTPUT
Return ONLY a valid JSON object, no prose before or after, no markdown fences.
Use exactly this schema:

{{
  "query": {{
    "origin": "string",
    "destination": "string",
    "dates_searched": ["YYYY-MM-DD", ...],
    "currency": "{q.currency}",
    "cabin": "{q.cabin}",
    "passengers": {q.passengers},
    "retrieved_at": "ISO 8601 UTC timestamp"
  }},
  "fares": [
    {{
      "rank": 1,
      "travel_date": "YYYY-MM-DD",
      "airline": "string",
      "flight_number": "string or null",
      "departure_airport": "IATA code",
      "arrival_airport": "IATA code",
      "departure_time": "HH:MM 24h local",
      "arrival_time": "HH:MM 24h local",
      "duration": "Xh Ym",
      "stops": 0,
      "price": 0.00,
      "currency": "{q.currency}",
      "booking_source": "e.g. Google Flights, Kayak, United.com",
      "booking_url": "direct URL if known, else search URL"
    }}
  ],
  "notes": "string — caveats about volatility, missing data, or assumptions"
}}

Sort `fares` by `price` ascending. Use exactly 5 entries unless fewer are available."""

    # ---- main entry point -----------------------------------------------------

    def search(self, q: SearchQuery) -> dict[str, Any]:
        prompt = self._build_prompt(q)
        config = types.GenerateContentConfig(
            tools=[types.Tool(google_search=types.GoogleSearch())],
            temperature=0.2,
        )
        response = self.client.models.generate_content(
            model=self.model,
            contents=prompt,
            config=config,
        )

        raw = (response.text or "").strip()
        data = self._extract_json(raw)
        data["sources"] = self._extract_sources(response)
        data["model"] = self.model
        return data

    # ---- response helpers -----------------------------------------------------

    @staticmethod
    def _extract_json(text: str) -> dict[str, Any]:
        """Pull the first JSON object out of the model's reply, tolerant of fences."""
        # Strip ```json fences if the model added them despite instructions.
        fenced = re.search(r"```(?:json)?\s*(\{[\s\S]*?\})\s*```", text)
        candidate = fenced.group(1) if fenced else None
        if candidate is None:
            # Otherwise grab from the first `{` to the last `}`.
            start = text.find("{")
            end = text.rfind("}")
            if start == -1 or end == -1 or end <= start:
                raise ValueError(
                    "Model did not return a JSON object. Raw output:\n" + text[:500]
                )
            candidate = text[start : end + 1]
        try:
            return json.loads(candidate)
        except json.JSONDecodeError as e:
            raise ValueError(f"Failed to parse JSON from model: {e}\n\n{candidate[:500]}") from e

    @staticmethod
    def _extract_sources(response: Any) -> list[dict[str, str]]:
        """Pull the grounding citations (Google Search results) from the response."""
        sources: list[dict[str, str]] = []
        try:
            metadata = response.candidates[0].grounding_metadata
            if metadata and metadata.grounding_chunks:
                for chunk in metadata.grounding_chunks:
                    if getattr(chunk, "web", None):
                        sources.append(
                            {
                                "title": chunk.web.title or "",
                                "uri": chunk.web.uri or "",
                            }
                        )
        except (AttributeError, IndexError):
            pass
        return sources


# ---------------------------------------------------------------------------
# Display
# ---------------------------------------------------------------------------

def display_results(data: dict[str, Any], console: Console) -> None:
    q = data.get("query", {})
    fares = data.get("fares", []) or []

    header = Text()
    header.append("✈  Flight Fare Search\n", style="bold cyan")
    header.append(
        f"{q.get('origin', '?')}  →  {q.get('destination', '?')}\n",
        style="bold white",
    )
    header.append(
        f"Dates searched: {', '.join(q.get('dates_searched', []))}\n",
        style="dim",
    )
    header.append(
        f"Cabin: {q.get('cabin', '?')}  •  "
        f"Passengers: {q.get('passengers', '?')}  •  "
        f"Currency: {q.get('currency', '?')}\n",
        style="dim",
    )
    header.append(
        f"Model: {data.get('model', '?')}  •  Retrieved: {q.get('retrieved_at', '')}",
        style="dim",
    )
    console.print(Panel(header, border_style="cyan"))

    if not fares:
        console.print("[yellow]No fares were returned for these parameters.[/yellow]")
        if data.get("notes"):
            console.print(f"[yellow]Notes:[/yellow] {data['notes']}")
        return

    table = Table(
        title="Top 5 Lowest Fares",
        show_lines=True,
        header_style="bold magenta",
        title_style="bold cyan",
    )
    table.add_column("#", style="bold yellow", width=3, justify="right")
    table.add_column("Date", style="cyan", no_wrap=True)
    table.add_column("Airline", style="white")
    table.add_column("Flight", style="dim")
    table.add_column("Route", style="white", no_wrap=True)
    table.add_column("Depart → Arrive", style="white", no_wrap=True)
    table.add_column("Duration", style="dim")
    table.add_column("Stops", style="dim", justify="center")
    table.add_column("Price", style="bold green", justify="right")

    for fare in fares[:5]:
        price_value = fare.get("price")
        try:
            price_text = f"{fare.get('currency', '')} {float(price_value):,.2f}".strip()
        except (TypeError, ValueError):
            price_text = str(price_value or "?")

        stops = fare.get("stops", 0) or 0
        stops_text = "Nonstop" if stops == 0 else f"{stops} stop" + ("s" if stops > 1 else "")

        table.add_row(
            str(fare.get("rank", "?")),
            fare.get("travel_date", ""),
            fare.get("airline", "?"),
            fare.get("flight_number", "") or "—",
            f"{fare.get('departure_airport', '?')} → {fare.get('arrival_airport', '?')}",
            f"{fare.get('departure_time', '?')} → {fare.get('arrival_time', '?')}",
            fare.get("duration", "") or "—",
            stops_text,
            price_text,
        )

    console.print(table)

    # Booking links
    console.print("\n[bold]Booking links:[/bold]")
    for fare in fares[:5]:
        url = fare.get("booking_url") or "(no direct link)"
        source = fare.get("booking_source") or "source"
        console.print(f"  [yellow]#{fare.get('rank', '?')}[/yellow]  [{source}]  {url}")

    if data.get("notes"):
        console.print(Panel(data["notes"], title="Notes", border_style="yellow"))

    sources = data.get("sources") or []
    if sources:
        console.print("\n[dim]Grounding sources (Google Search):[/dim]")
        for src in sources[:10]:
            console.print(f"  [dim]• {src.get('title', '?')}[/dim]")
            uri = src.get("uri", "")
            if uri:
                console.print(f"    [dim blue]{uri}[/dim blue]")


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def _parse_date(value: str) -> str:
    try:
        return datetime.strptime(value, "%Y-%m-%d").date().isoformat()
    except ValueError as e:
        raise argparse.ArgumentTypeError(
            f"Invalid date '{value}'. Use YYYY-MM-DD (e.g. 2026-08-15)."
        ) from e


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="flight-finder",
        description=(
            "Find the 5 lowest airfares between two cities for one or more travel "
            "dates, powered by Google Gemini with Search grounding."
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""\
Examples:
  flight-finder --from "San Francisco" --to Tokyo --dates 2026-08-15 2026-08-22
  flight-finder --from SFO --to NRT --dates 2026-09-01 --currency JPY
  flight-finder --from "New York" --to London \\
                --dates 2026-07-04 2026-07-05 2026-07-06 --cabin business
  flight-finder --from BLR --to SIN --dates 2026-12-20 --model flash --json
""",
    )
    parser.add_argument(
        "--from", dest="origin", required=True,
        help="Origin city name or IATA airport code (e.g. 'San Francisco' or 'SFO').",
    )
    parser.add_argument(
        "--to", dest="destination", required=True,
        help="Destination city name or IATA airport code.",
    )
    parser.add_argument(
        "--dates", nargs="+", required=True, type=_parse_date, metavar="YYYY-MM-DD",
        help="One or more travel dates.",
    )
    parser.add_argument(
        "--currency", default="USD",
        help="ISO currency code for prices (default: USD).",
    )
    parser.add_argument(
        "--passengers", type=int, default=1,
        help="Number of passengers (default: 1).",
    )
    parser.add_argument(
        "--cabin", default="economy",
        choices=["economy", "premium-economy", "business", "first"],
        help="Cabin class (default: economy).",
    )
    parser.add_argument(
        "--model", default=DEFAULT_MODEL,
        help=(
            f"Gemini model. Accepts aliases ({', '.join(MODEL_ALIASES)}) or full names. "
            f"Default: {DEFAULT_MODEL}."
        ),
    )
    parser.add_argument(
        "--api-key", default=None,
        help="Gemini API key (overrides GEMINI_API_KEY env var).",
    )
    parser.add_argument(
        "--json", dest="as_json", action="store_true",
        help="Print raw JSON instead of the formatted table.",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)
    console = Console()

    # Warn about past dates rather than hard-failing — useful for testing.
    today = date.today()
    past = [d for d in args.dates if datetime.strptime(d, "%Y-%m-%d").date() < today]
    if past:
        console.print(
            f"[yellow]Warning:[/yellow] {len(past)} date(s) are in the past; "
            "results may be empty or stale.",
        )

    try:
        finder = FlightFinder(api_key=args.api_key, model=args.model)
    except RuntimeError as e:
        console.print(f"[red]Configuration error:[/red] {e}")
        return 1

    query = SearchQuery(
        origin=args.origin,
        destination=args.destination,
        dates=args.dates,
        currency=args.currency,
        passengers=args.passengers,
        cabin=args.cabin,
    )

    with console.status(
        f"[cyan]Searching fares with {finder.model} (Google Search grounded)…[/cyan]",
        spinner="dots",
    ):
        try:
            data = finder.search(query)
        except Exception as e:  # noqa: BLE001 — surface any SDK / parse error
            console.print(f"[red]Search failed:[/red] {e}")
            return 2

    if args.as_json:
        print(json.dumps(data, indent=2))
    else:
        display_results(data, console)
    return 0


if __name__ == "__main__":
    sys.exit(main())
