# NYC Day Trip Planner — Design Document

> **Project:** tech@nyu Engineering Take-Home
> **Author:** Harsh (AI-assisted)
> **Created:** 2026-04-18
> **Deadline:** 2026-04-19 ~01:00 AM ET (24 hours)
> **Status:** In Progress — Backend core complete, Frontend in progress

---

## 1. Assignment Summary

Build an AI system that takes plain-text files of NYC locations and returns:
1. An **optimized itinerary** (ordered sequence minimizing transit time)
2. A **user-facing day plan** (addresses, times, transit, descriptions)
3. A way to incorporate **user preferences**

**Evaluation criteria:** Code quality, output correctness, system design, product thinking/creativity.

**Provided samples:**

| File | Locations | Theme |
|------|-----------|-------|
| `test1.txt` | Wall Street, Battery Park, South Street Seaport | Lower Manhattan (3) |
| `test2.txt` | Times Square, Bryant Park, Grand Central Terminal, Rockefeller Center, Koreatown | Midtown (5) |
| `test3.txt` | MoMA, The Met, Neue Galerie, Frick Collection, Cooper Hewitt, Morgan Library, Whitney | Museums (7) |
| `test4.txt` | Coney Island Boardwalk, Brighton Beach, Prospect Park, DUMBO, Smorgasburg Williamsburg | Brooklyn (5) |

**Submission format:** `.zip` with code + `/out/test<N>/` output folders + `approach.md`

---

## 2. Competitive Strategy

7 other candidates (assumed Staff-level engineers with Claude Code) are also building this. Our differentiators:

| Dimension | Typical Submission | Our Submission |
|---|---|---|
| Interface | CLI JSON dump | **Interactive web app** + static outputs + PDF |
| Data accuracy | LLM guesses everything | **Google Maps API** for geocoding/transit/hours, LLM only for creative tasks |
| Optimization | Greedy or LLM-ordered | **OR-Tools VRPTW** + brute-force for small sets |
| Design | Generic dark mode | **Official MTA subway design system** (real hex codes from NY Open Data) |
| User preferences | None or basic | Full preference panel: pace, interests, meals, transit thresholds, start location |
| Extra features | None | Multi-day, group planning, weather awareness, meal suggestions, print/PDF |
| Output formats | Markdown only | `plan.md` + `plan.json` + `map.html` (interactive Leaflet) + `plan.pdf` |

---

## 3. Architecture

### 3.1 High-Level Pipeline

```
Input .txt → Geocode → Places/Hours → Transit Matrix → Route Optimizer → Scheduler → LLM Narrator → Output
```

Each step has a **primary** (API-backed) and **fallback** (local/hardcoded) path:

| Step | Primary | Fallback | Never |
|------|---------|----------|-------|
| Geocoding | Google Maps Geocoding API | Hardcoded lat/lng for all 20 sample locations | — |
| Operating Hours | Google Places API (New) | Hardcoded hours for all 20 sample locations | LLM guesses |
| Transit Times | Google Maps Routes API | Haversine distance + NYC avg speeds + Manhattan grid correction | LLM estimates |
| Route Optimization | OR-Tools VRPTW | Brute-force permutation (≤8 stops), then NN+2-opt | — |
| Narrative | OpenRouter (Claude Sonnet 4.6) | Fallback to free model (Llama 3.3 70B) | — |
| Weather | OpenWeatherMap API | Skip gracefully | — |

### 3.2 Technology Stack

| Layer | Technology | Rationale |
|-------|-----------|-----------|
| Language | Python 3.12+ | Rich ecosystem, fast iteration, OR-Tools support |
| API Framework | FastAPI | Async, auto-docs, Pydantic integration |
| Models | Pydantic v2 | Type safety, serialization, API contracts |
| LLM Provider | OpenRouter | Multi-model access, structured JSON output |
| Primary LLM | Claude Sonnet 4.6 | Best structured output quality |
| Fallback LLM | Llama 3.3 70B (free) | Zero-cost fallback |
| Route Optimization | OR-Tools (Google) | Industrial-grade TSP/VRPTW solver |
| Frontend | Vanilla HTML/CSS/JS | No build step, evaluator can just open files |
| Maps | Leaflet.js (frontend) | Free, no API key needed to view output |
| Maps Data | Google Maps APIs (server-side) | Real geocoding, transit, places data |
| Weather | OpenWeatherMap | Free tier, 1000 calls/day |
| PDF | WeasyPrint | HTML→PDF, CSS support |

### 3.3 LLM Strategy: Hybrid (Deterministic + LLM)

**Deterministic code handles:** geocoding, transit times, operating hours, route optimization, scheduling
**LLM handles:** narrative descriptions, triage reasoning, meal suggestions, preference interpretation

**Why:** LLMs hallucinate factual data (times, distances, hours). Google Maps doesn't. We use each tool for what it's best at.

**LLM features:**
- Structured JSON output via `response_format: json_schema`
- Retry + correction loop (if JSON is invalid, feed error back and retry)
- Primary/fallback model switching on failure
- Rate limit handling with exponential backoff

### 3.4 Route Optimization Strategy

```python
if n_locations <= 8:
    # Brute force: O(n!) but guaranteed optimal
    brute_force_tsp(locations, transit_matrix)
elif ortools_available:
    # OR-Tools VRPTW: handles time windows, scales to 100+ locations
    ortools_vrptw(locations, transit_matrix, time_windows)
else:
    # Nearest Neighbor + 2-opt improvement: fast heuristic
    nearest_neighbor_2opt(locations, transit_matrix)
```

**Subset selection** (when too many locations for one day):
1. Geographic clustering (greedy: always add closest to current cluster)
2. LLM-assisted grouping for multi-day plans (thematic coherence)

### 3.5 Transit Mode Selection

| Distance | Mode | Rationale |
|----------|------|-----------|
| < 0.5 mi | 🚶 Walk | ~10 min, enjoyable in NYC |
| 0.5–8 mi | 🚇 Subway | NYC's backbone, faster than rideshare in traffic |
| > 8 mi | 🚗 Rideshare | Cross-borough trips |

Thresholds are **user-configurable** via the preferences panel.

Haversine estimates include a **1.3x Manhattan grid correction factor** for walking/driving (straight-line underestimates grid distance by ~30%).

---

## 4. Design System: MTA Subway Theme

Using **official MTA hex colors** from [NY Open Data](https://data.ny.gov/resource/3uhz-sej2.json).

### Colors

| Token | Line | Hex | Usage |
|-------|------|-----|-------|
| `--mta-red` | 1,2,3 | `#D82233` | Primary accent, CTA buttons |
| `--mta-blue` | A,C,E | `#0062CF` | Links, active states |
| `--mta-orange` | B,D,F,M | `#EB6800` | Warnings, transit indicators |
| `--mta-green` | 4,5,6 | `#009952` | Success, open status |
| `--mta-purple` | 7 | `#9A38A1` | Highlights, premium features |
| `--mta-yellow` | N,Q,R,W | `#F6BC26` | Ratings, emphasis |
| `--mta-gray` | L,S | `#7C858C` | Muted text, borders |
| `--mta-teal` | T | `#008EB7` | Info, weather |
| `--bg-dark` | — | `#1A1A2E` | Page background |
| `--bg-card` | — | `#16213E` | Card backgrounds |
| `--bg-surface` | — | `#0F3460` | Elevated surfaces |

### Typography
- **Headlines:** `"Helvetica Neue", "Inter", system-ui` (NYC subway typeface family)
- **Body:** `"Inter", -apple-system, sans-serif`
- **Mono (times):** `"JetBrains Mono", "SF Mono", monospace`

### Design Elements
- Circular MTA-style route badges (①②③)
- Vertical subway-map timeline connecting stops
- Station-card layout for each itinerary stop
- MetroCard-inspired gradient on CTAs
- Borough color badges
- Sequential card animations on load

---

## 5. Project Structure

```
tech-at-nyu/
├── backend/
│   ├── __init__.py
│   ├── main.py                  # FastAPI app + routes
│   ├── config.py                # Pydantic Settings, env vars
│   ├── models.py                # All Pydantic data models
│   ├── services/
│   │   ├── __init__.py
│   │   ├── geocoding.py         # Google Maps Geocoding + hardcoded fallback
│   │   ├── places.py            # Google Places (hours) + hardcoded fallback
│   │   ├── routing.py           # Google Maps Routes + haversine fallback
│   │   ├── optimizer.py         # OR-Tools VRPTW + brute force + NN+2-opt
│   │   ├── scheduler.py         # Time-window-aware scheduling + meal insertion
│   │   ├── llm.py               # OpenRouter client (narrator, triage, meals)
│   │   ├── weather.py           # OpenWeatherMap client
│   │   └── pipeline.py          # Full orchestration pipeline
│   ├── output/
│   │   ├── __init__.py
│   │   ├── markdown.py          # plan.md generator
│   │   ├── json_out.py          # plan.json generator
│   │   ├── html_map.py          # Standalone Leaflet map.html
│   │   └── pdf_gen.py           # PDF via WeasyPrint
│   └── tests/
│       ├── __init__.py
│       ├── test_optimizer.py
│       └── test_scheduler.py
├── frontend/
│   ├── index.html               # Main SPA
│   ├── css/
│   │   ├── tokens.css           # MTA design tokens
│   │   ├── reset.css            # CSS reset
│   │   ├── layout.css           # Grid/flex layouts
│   │   ├── components.css       # Cards, badges, timeline
│   │   ├── animations.css       # Micro-animations
│   │   ├── responsive.css       # Mobile breakpoints
│   │   └── print.css            # Print stylesheet
│   └── js/
│       ├── app.js               # Main controller
│       ├── api.js               # Backend API client
│       ├── map.js               # Leaflet integration
│       ├── timeline.js          # Itinerary renderer
│       ├── preferences.js       # Preference panel logic
│       └── utils.js             # Helpers
├── email_ready_samples/         # Provided test .txt files
├── out/                         # Generated output (per test case)
│   ├── test1/ (plan.md, plan.json, map.html, plan.pdf)
│   ├── test2/ ...
│   ├── test3/ ...
│   └── test4/ ...
├── .env.example                 # API key template
├── .github/workflows/ci.yml    # Lint + test CI
├── approach.md                  # 1-page submission summary
├── plan.md                      # THIS FILE — design doc
├── requirements.txt             # Python dependencies
├── run_tests.py                 # Generate all 4 test outputs
└── README.md                    # Setup + usage
```

---

## 6. API Keys Required

| Key | Required | Source | Purpose |
|-----|----------|--------|---------|
| `OPENROUTER_API_KEY` | ✅ Yes | [openrouter.ai/keys](https://openrouter.ai/keys) | LLM inference (narration, triage, meals) |
| `GOOGLE_MAPS_API_KEY` | 🟡 Recommended | [Google Cloud Console](https://console.cloud.google.com/) | Real geocoding, transit, hours (fallbacks exist) |
| `OPENWEATHER_API_KEY` | 🟢 Optional | [openweathermap.org](https://openweathermap.org/) | Weather-aware recommendations |

Google Maps APIs to enable: Geocoding API, Routes API, Places API (New), Maps JavaScript API.

---

## 7. Data Models (Key Types)

```
Location: name, address, coordinates, borough, category, operating_hours, rating, description
TransitLeg: origin, destination, mode, duration_minutes, distance_km, is_estimated
TransitMatrix: locations[], matrix[][] of TransitLeg
ScheduleStop: order, location, arrival_time, departure_time, transit_to_next, is_meal_stop
DayPlan: title, summary, stops[], weather, triaged_locations[]
UserPreferences: start_time, end_time, pace, starting_location, interests, transit_thresholds, meal_preferences, multi_day, group_size
PlanRequest: locations[], preferences
PlanResponse: days[], metadata
```

All models are Pydantic v2 with full type safety and JSON serialization.

---

## 8. Frontend Features

### Core
- File upload or sample selector
- Preference panel (start/end time, pace, interests, transit thresholds)
- Starting location input
- Interactive Leaflet map with MTA-styled markers and route lines
- Live-updating timeline with station cards
- Weather banner

### Advanced
- Meal suggestion cards with skip/add (live-updates itinerary)
- Multi-day tab view
- Group planning mode
- Print-optimized CSS
- Mobile responsive (320px → 1440px)

### Design Philosophy
- **Anti-vibe-coded**: No Tailwind, no generic templates. Hand-crafted CSS with intentional design decisions.
- **MTA-authentic**: Real subway line colors, real typography family, real design language.
- **Premium feel**: Micro-animations, glassmorphism-lite cards, smooth transitions.

---

## 9. Decisions Log

| # | Decision | Rationale |
|---|----------|-----------|
| D1 | Leaflet.js over Google Maps JS | Free, no API key exposure in frontend HTML, better custom styling |
| D2 | Haversine fallback with 1.3x grid correction | Manhattan grid makes straight-line distances 30% shorter than reality |
| D3 | OR-Tools over custom TSP | Industrial-grade solver, handles time windows natively |
| D4 | Brute-force for ≤8 locations | Guaranteed optimal, O(8!) = 40320 permutations is instant |
| D5 | Hardcoded data for all 20 sample locations | Demo must work perfectly even without API keys |
| D6 | LLM for narratives only, never for factual data | Eliminates hallucinated times/addresses/hours |
| D7 | Vanilla HTML/CSS/JS frontend | No build step, evaluator can open files directly |
| D8 | FastAPI over Flask | Async (needed for concurrent API calls), Pydantic native |
| D9 | OpenRouter over direct Anthropic/OpenAI | Multi-model access, easy fallback switching |
| D10 | Dark theme with MTA colors | NYC-authentic, visually striking, shows design intent |
| D11 | Structured JSON output from LLM | Reliable parsing, validation loop catches errors |
| D12 | No Docker | Take-home simplicity, `pip install` + `python run_tests.py` |

---

## 10. Execution Plan

### Phase 1: Backend Foundation ✅ COMPLETE
- Project structure, config, models
- All 6 services (geocoding, places, routing, optimizer, scheduler, LLM)
- Weather service
- Pipeline orchestrator
- Output generators (markdown, json, html_map)
- FastAPI app with routes
- run_tests.py

### Phase 2: Frontend 🔧 IN PROGRESS
- MTA design system CSS
- Interactive web app (file upload, preferences, map, timeline)
- Meal management, multi-day, group planning
- Responsive + print

### Phase 3: Polish & Ship
- Unit tests for optimizer + scheduler
- GitHub Actions CI
- approach.md (product + technical narrative)
- README.md with architecture diagram
- Final output generation for all 4 test cases
- Visual QA
- ZIP packaging

---

## 11. How to Run

```bash
# 1. Install dependencies
pip install -r requirements.txt

# 2. Copy and fill .env
cp .env.example .env
# Edit .env with your API keys

# 3. Generate all test outputs
python run_tests.py

# 4. Start the web app
python -m uvicorn backend.main:app --reload --port 8000

# 5. Open http://localhost:8000
```

---

## 12. For Other Agents

If you're another AI agent working in this repo:

1. **Don't refactor existing services** — they follow a consistent pattern (singleton + async + fallback chain)
2. **All models are in `backend/models.py`** — add new types there, not in service files
3. **Config is in `backend/config.py`** — all env vars are typed via Pydantic Settings
4. **Frontend is vanilla** — no build tools, no npm, just HTML/CSS/JS served by FastAPI
5. **The `plan.md` (this file) is the source of truth** — update it if you change architecture
6. **MTA colors are sacred** — use only the tokens defined in the design system (Section 4)
7. **Never use LLM for factual data** — geocoding, transit times, operating hours must come from APIs or hardcoded data
8. **Test with `python run_tests.py`** — it processes all 4 sample files
