# 🚇 NYC Day Trip Planner

> AI-powered NYC day trip optimizer — tech@nyu Engineering Take-Home

Given a plain-text file of NYC locations, the system generates an optimized itinerary with timed stops, realistic transit estimates, operating-hours-aware scheduling, and LLM-written narratives.

## Quick Start

```bash
# 1. Install dependencies
pip install -r requirements.txt
python -m playwright install chromium

# 2. Copy and configure .env
cp .env.example .env
# Add your OpenRouter API key (required)
# Google Maps and OpenWeatherMap keys are optional (fallbacks exist)

# 3. Plan a single trip (interactive CLI)
python plan.py
# ...or specify a file directly:
python plan.py email_ready_samples/test1.txt

# 4. Generate all 4 test outputs at once
python run_tests.py
```

## Output Structure

Each test produces four files in `/out/test<N>/`:

| File | Description |
|------|-------------|
| `plan.pdf` | **Beautiful, print-ready PDF** with MTA-styled dark theme and timeline layout |
| `plan.md` | Human-readable Markdown itinerary with times, addresses, descriptions, and transit |
| `plan.json` | Machine-readable structured data (Pydantic-serialized) |
| `map.html` | Interactive Leaflet map with MTA-styled markers and route lines (open in browser) |

## Architecture

```
Input .txt → Geocode → Place Details → Transit Matrix → Route Optimizer → Scheduler → LLM Narrator → Output
```

| Step | Primary | Fallback |
|------|---------|----------|
| Geocoding | Google Maps Geocoding API | Hardcoded lat/lng for all 20 sample locations |
| Operating Hours | Google Places API (New) | Hardcoded hours for all 20 locations |
| Transit Times | Google Maps Routes API | Haversine + NYC avg speeds + 1.3× grid correction |
| Route Optimization | OR-Tools VRPTW | Brute-force (≤8 stops), then NN+2-opt |
| Narratives | Claude Sonnet 4.6 (OpenRouter) | Llama 3.3 70B (free tier) |
| Weather | OpenWeatherMap | Skip gracefully |

## Tech Stack

| Component | Technology |
|-----------|-----------|
| Language | Python 3.12+ |
| API Framework | FastAPI |
| Models | Pydantic v2 |
| Route Optimization | OR-Tools (Google) |
| Frontend | Vanilla HTML/CSS/JS |
| Maps | Leaflet.js |
| LLM | OpenRouter (multi-model) |

## Project Structure

```
tech-at-nyu/
├── backend/
│   ├── main.py              # FastAPI app + routes
│   ├── config.py            # Pydantic Settings
│   ├── models.py            # All data models
│   ├── services/
│   │   ├── geocoding.py     # Google Maps + hardcoded fallback
│   │   ├── places.py        # Operating hours + metadata
│   │   ├── routing.py       # Transit times + haversine fallback
│   │   ├── optimizer.py     # OR-Tools / brute-force / NN+2-opt
│   │   ├── scheduler.py     # Time-aware scheduling + meals
│   │   ├── llm.py           # OpenRouter client
│   │   ├── weather.py       # OpenWeatherMap
│   │   └── pipeline.py      # Full orchestration
│   ├── output/
│   │   ├── markdown.py      # plan.md generator
│   │   ├── json_out.py      # plan.json generator
│   │   └── html_map.py      # Interactive Leaflet map
│   └── tests/
│       ├── test_optimizer.py
│       └── test_scheduler.py
├── frontend/                # Vanilla HTML/CSS/JS (MTA design system)
├── email_ready_samples/     # Provided test .txt files
├── out/                     # Generated outputs
├── plan.py                  # CLI tool (single trip)
├── run_tests.py             # Batch: generate all 4 test outputs
├── approach.md              # 1-page approach summary
└── requirements.txt
```

## API Keys

| Key | Required | Source |
|-----|----------|--------|
| `OPENROUTER_API_KEY` | ✅ Yes | [openrouter.ai/keys](https://openrouter.ai/keys) |
| `GOOGLE_MAPS_API_KEY` | Optional | [Google Cloud Console](https://console.cloud.google.com/) |
| `OPENWEATHER_API_KEY` | Optional | [openweathermap.org](https://openweathermap.org/) |

The system works without Google Maps or OpenWeatherMap keys — hardcoded fallback data exists for all 20 sample locations.

## API Endpoints

| Method | Path | Description |
|--------|------|-------------|
| `GET` | `/` | Interactive web app |
| `POST` | `/api/plan` | Generate plan from JSON request |
| `POST` | `/api/plan/upload` | Generate plan from uploaded .txt file |
| `GET` | `/api/samples` | List available sample files |
| `GET` | `/api/weather` | Current NYC weather |
| `GET` | `/api/health` | Health check |
