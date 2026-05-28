# ✈ Flight Finder

> Find the 5 lowest airfares between two cities for any travel dates, using **Google Gemini 3** with **Google Search grounding** for live pricing.

A small, well-factored Python CLI that asks Gemini — Google's latest LLM — to search the web (Google Flights, Kayak, Skyscanner, airline sites), then return a strictly-structured list of the five cheapest fares it can find. Results are rendered as a colored terminal table with booking links and source citations, or as raw JSON for piping into other tools.

---

## Table of contents

- [Why this exists](#why-this-exists)
- [How it works](#how-it-works)
- [Requirements](#requirements)
- [Installation](#installation)
- [Configuration](#configuration)
- [Usage](#usage)
- [Output](#output)
- [Architecture](#architecture)
- [Project layout](#project-layout)
- [Choosing a model](#choosing-a-model)
- [Troubleshooting](#troubleshooting)
- [Caveats and honest limitations](#caveats-and-honest-limitations)
- [Extending it](#extending-it)
- [License](#license)

---

## Why this exists

Traditional flight aggregators require API keys, partner agreements, and per-call fees (Amadeus, Sabre, Skyscanner Partners, Kiwi Tequila, etc.). For lightweight personal use, ad-hoc research, or "how cheap *could* this trip be?" questions, that's overkill.

Gemini 3 with Google Search grounding can read the public-facing flight aggregators directly and synthesize a structured answer in one round-trip. That's exactly what this tool does.

## How it works

1. You provide an origin, a destination, and one or more travel dates.
2. The CLI builds a tightly-constrained prompt that tells Gemini exactly what JSON schema to return.
3. Gemini, with the `google_search` tool enabled, issues real-time search queries against the open web, reads the results, and assembles the 5 lowest fares it can verify.
4. The CLI parses the JSON, pulls the grounding citations off the response, and renders everything as a Rich table.

```
┌───────────┐   prompt + schema   ┌────────────────────┐
│  CLI args │ ──────────────────▶ │ Gemini 2.5 model   │
└───────────┘                     │  + google_search   │
      ▲                           └─────────┬──────────┘
      │                                     │ web queries
      │                                     ▼
      │                           ┌────────────────────┐
      │      structured JSON      │  flight sites      │
      └─────────────────────────  │  (Kayak, GF, etc.) │
                                  └────────────────────┘
```

## Requirements

- **Python 3.10+** (uses `from __future__ import annotations` and PEP 604 union types)
- A free Gemini API key from [Google AI Studio](https://aistudio.google.com/apikey)
- Internet access (the model needs Google Search to ground its answers)

## Installation

```bash
git clone <this-repo>
cd flight-finder

# (recommended) create a virtualenv
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate

pip install -r requirements.txt
```

That installs two dependencies: `google-genai` (Google's unified Gen AI SDK) and `rich` (terminal rendering).

## Configuration

The app needs a Gemini API key. Three ways to provide it, in order of precedence:

| Method | How |
|---|---|
| CLI flag | `--api-key sk-...` |
| Environment | `export GEMINI_API_KEY=sk-...` |
| `.env` file | copy `.env.example` to `.env` and edit (then `source .env`) |

> Tip: the SDK also accepts `GOOGLE_API_KEY` as a fallback name.

## Usage

The CLI takes two cities (origin + destination) and one or more dates. Cities can be full names or IATA codes.

```bash
export GEMINI_API_KEY="api_key"
# Basic — round-trip-style search across two candidate dates
python flight_finder.py --from "San Francisco" --to "Tokyo" dates 2026-08-15 2026-08-22
```

```bash
# IATA codes + a non-USD currency
python flight_finder.py --from SFO --to NRT dates 2026-09-01 --currency JPY
```

```bash
# Multi-date scan in business class
python flight_finder.py --from "New York" --to London dates 2026-07-04 2026-07-05 2026-07-06 

```

```bash
# Use the faster/cheaper Flash model and emit JSON for downstream tooling
python flight_finder.py --from BLR --to SIN dates 2026-12-20 --model flash --json | jq '.fares[0]'
```

### Full flag reference

| Flag | Required | Default | Description |
|---|---|---|---|
| `--from` | yes | — | Origin city name or IATA code |
| `--to` | yes | — | Destination city name or IATA code |
| `--dates` | yes | — | One or more `YYYY-MM-DD` dates |
| `--currency` | no | `USD` | ISO 4217 currency code |
| `--passengers` | no | `1` | Number of travellers |
| `--cabin` | no | `economy` | `economy` / `premium-economy` / `business` / `first` |
| `--model` | no | `gemini-3-pro-preview` | Model name or alias (see below) |
| `--api-key` | no | env var | Overrides `GEMINI_API_KEY` |
| `--json` | no | off | Print raw JSON instead of a table |

## Output

The default rendering looks like this:

```
╭───────────────────────────────────────────────────────────╮
│ ✈  Flight Fare Search                                     │
│ San Francisco  →  Tokyo                                   │
│ Dates searched: 2026-08-15, 2026-08-22                    │
│ Cabin: economy • Passengers: 1 • Currency: USD            │
│ Model: gemini-3-pro-preview • Retrieved: 2026-05-27T...   │
╰───────────────────────────────────────────────────────────╯

                          Top 5 Lowest Fares
┏━━━┳━━━━━━━━━━━━┳━━━━━━━━━━━━┳━━━━━━━━┳━━━━━━━━━━━━┳━━━━━━━━━━━━┓
┃ # ┃ Date       ┃ Airline    ┃ Flight ┃ Route       ┃ Price      ┃
┡━━━╇━━━━━━━━━━━━╇━━━━━━━━━━━━╇━━━━━━━━╇━━━━━━━━━━━━╇━━━━━━━━━━━━┩
│ 1 │ 2026-08-15 │ ZIPAIR     │ ZG 25  │ SFO → NRT   │ USD 612.40 │
│ 2 │ 2026-08-22 │ ANA        │ NH 7   │ SFO → HND   │ USD 689.00 │
│ 3 │ 2026-08-15 │ United     │ UA 837 │ SFO → NRT   │ USD 724.50 │
│ 4 │ 2026-08-22 │ JAL        │ JL 1   │ SFO → HND   │ USD 758.10 │
│ 5 │ 2026-08-15 │ Singapore  │ SQ 33  │ SFO → NRT   │ USD 812.00 │
└───┴────────────┴────────────┴────────┴─────────────┴────────────┘

Booking links:
  #1  [Google Flights]  https://www.google.com/travel/flights?...
  ...

Grounding sources (Google Search):
  • Google Flights — SFO to Tokyo, Aug 2026
    https://www.google.com/travel/flights/...
  • Skyscanner — SFO → NRT
    https://www.skyscanner.com/...
```

With `--json`, you get the full payload (truncated below for clarity):

```json
{
  "query": {
    "origin": "San Francisco",
    "destination": "Tokyo",
    "dates_searched": ["2026-08-15", "2026-08-22"],
    "currency": "USD",
    "cabin": "economy",
    "passengers": 1,
    "retrieved_at": "2026-05-27T15:42:18Z"
  },
  "fares": [
    {
      "rank": 1,
      "travel_date": "2026-08-15",
      "airline": "ZIPAIR",
      "flight_number": "ZG 25",
      "departure_airport": "SFO",
      "arrival_airport": "NRT",
      "departure_time": "20:40",
      "arrival_time": "23:55+1",
      "duration": "11h 15m",
      "stops": 0,
      "price": 612.40,
      "currency": "USD",
      "booking_source": "Google Flights",
      "booking_url": "https://www.google.com/travel/flights?..."
    }
  ],
  "notes": "Prices verified from Google Flights and Skyscanner as of the timestamp above. Availability changes by the minute — re-check before booking.",
  "sources": [...],
  "model": "gemini-3-pro-preview"
}
```

## Architecture

The codebase is intentionally tiny — one module, four logical layers:

| Layer | Lives in | Responsibility |
|---|---|---|
| **Configuration** | top of `flight_finder.py` | Model defaults and aliases |
| **Domain types** | `SearchQuery` dataclass | Strongly-typed request representation |
| **Gemini client** | `FlightFinder` class | Prompt construction, SDK call, JSON parsing, grounding extraction |
| **Presentation** | `display_results` + `main` | Rich tables, panels, CLI parsing |

Each piece is small enough to read in one sitting and easy to swap (e.g. drop in a different LLM provider, or call `FlightFinder.search()` directly from a notebook or web service).

## Project layout

```
flight-finder/
├── flight_finder.py     # the entire app
├── requirements.txt     # two dependencies, pinned to major versions
├── .env.example         # template for your API key
└── README.md            # you are here
```

## Choosing a model

The `--model` flag accepts a full Gemini name or one of these short aliases:

| Alias | Resolves to | When to use it |
|---|---|---|
| `pro` *(default)* | `gemini-3-pro-preview` | Best reasoning, fewest hallucinations. Use for real planning. |
| `flash` | `gemini-3-flash-preview` | ~2-3× faster, free tier available. Great for quick scans. |
| `flash-lite` | `gemini-3.1-flash-lite-preview` | Cheapest. Use for bulk batch runs. |
| `2.5-pro` | `gemini-2.5-pro` | Previous-gen flagship. Fallback if Gemini 3 is unavailable. |
| `2.5-flash` | `gemini-2.5-flash` | Previous-gen Flash. |

You can also pass a full model name directly — anything supported by the Gen AI SDK with the `google_search` tool will work.

## Troubleshooting

**`Missing API key`** — set `GEMINI_API_KEY` or pass `--api-key`. Generate one at [aistudio.google.com/apikey](https://aistudio.google.com/apikey).

**`Model did not return a JSON object`** — usually transient. Re-run; if it keeps happening, try `--model pro` (better instruction-following than Flash for strict-schema tasks).

**Empty `fares` array** — the model couldn't verify five real fares from search results. Check the `notes` field for why. Common reasons: dates too far in the future, an obscure route with limited carriers, or temporary blocking of aggregators by Google Search.

**Wrong cabin class or currency in the table** — the source sites may not have offered that cabin/currency. Inspect `sources` and `notes`.

**Past dates** — the CLI warns but doesn't block; search results will be empty or stale.

## Caveats and honest limitations

This tool is a **research aid**, not a booking engine.

- **Prices change by the minute.** A fare quoted at 14:02 may be gone by 14:03. Always click through to the booking source to confirm.
- **No actual reservations are made.** The "booking links" point you at search results or fare pages.
- **The LLM can be wrong.** Grounding reduces hallucination dramatically but doesn't eliminate it. The `sources` list lets you spot-check.
- **Aggregator sites change their HTML/SEO constantly.** If Google Search results stop including useful fare data, the tool's quality degrades. This is the main reason flight APIs exist.
- **Search-grounded calls cost money.** With Gemini 3, billing is per search query the model decides to issue (see [Google's pricing docs](https://ai.google.dev/gemini-api/docs/pricing)). Flash tiers have a free quota.

If you need authoritative pricing, sub-second latency, or guaranteed availability, use a proper flight API (Amadeus, Duffel, Kiwi Tequila) and skip the LLM.

## Extending it

Likely directions:

- **Round-trip / multi-city.** Add `--return-dates` and pivot the prompt to two-leg fares.
- **Filter constraints.** `--max-stops`, `--exclude-carriers`, `--prefer-arrival-before`.
- **Concurrent date scans.** Spawn one Gemini call per date in `asyncio` and merge results — faster for big date ranges.
- **Caching.** Hash (origin, destination, date, cabin) into a SQLite or DuckDB store with a short TTL to avoid duplicate API calls during a planning session.
- **Web UI.** `FlightFinder.search()` already returns clean JSON — wrap it in FastAPI and pair with a small React frontend.
- **Function calling.** Gemini 3 supports combining built-in tools with custom function calls; you could plug in a real airline API for verification and have the model cross-check itself.

## License

MIT — do whatever you want with it. No warranty.
