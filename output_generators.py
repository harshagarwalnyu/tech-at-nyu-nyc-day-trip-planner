"""
Output generators for NYC Day Trip Planner.
Produces plan.md (markdown), plan.json, and map.html from a PlanResponse.
"""
from __future__ import annotations

import json
from pathlib import Path

from models import DayPlan, PlanResponse, PlanMetadata, TransitMode, LocationCategory


# ─── Category / transit icons ────────────────────────────────────────────────

_CATEGORY_ICONS: dict[str, str] = {
    "museum": "🏛️",
    "park": "🌳",
    "landmark": "🗽",
    "food": "🍽️",
    "shopping": "🛒",
    "entertainment": "🎭",
    "neighborhood": "🏘️",
    "beach": "🏖️",
    "market": "🛒",
    "other": "📍",
}

_TRANSIT_ICONS: dict[str, str] = {
    "walk": "🚶",
    "subway": "🚇",
    "rideshare": "🚗",
    "bus": "🚌",
}

_TRANSIT_COLORS: dict[str, str] = {
    "walk": "#009952",
    "subway": "#0062CF",
    "rideshare": "#9A38A1",
    "bus": "#FF6319",
}


def _star_rating(rating: float | None) -> str:
    if rating is None:
        return ""
    full = int(rating)
    stars = "⭐" * full
    return f"{stars} {rating}/5"


def _weather_line(day: DayPlan) -> str:
    if not day.weather:
        return ""
    w = day.weather
    icon = {
        "clear": "☀️",
        "cloudy": "⛅",
        "rain": "🌧️",
        "snow": "❄️",
        "extreme": "⚠️",
    }.get(w.condition.value, "🌤️")
    return f"\n> {icon} **Weather:** {w.description.title()} · {w.temperature_f:.0f}°F\n"


# ─── Markdown generator ───────────────────────────────────────────────────────

def generate_markdown(plan: PlanResponse) -> str:
    lines: list[str] = []

    for day in plan.days:
        non_meal_stops = [s for s in day.stops if not s.is_meal_stop]
        stop_count = len(non_meal_stops)

        lines.append(f"# 🚇 {day.title}")
        lines.append(_weather_line(day))

        if day.summary:
            lines.append(f"*{day.summary}*\n")

        # Top-line stats
        lines.append(
            f"📍 **{stop_count} stops** · 🚶 **{day.total_transit_minutes} min transit** "
            f"· ⏱️ **{day.total_visit_minutes} min exploring** · 🕐 {day.start_time} – {day.end_time}\n"
        )

        # Budget + group + walking summary
        budget_parts: list[str] = []
        if day.total_estimated_cost_usd > 0:
            budget_parts.append(f"💵 **~${day.total_estimated_cost_usd:.0f}** total")
            if day.group_size > 1:
                per_person = day.total_estimated_cost_usd / day.group_size
                budget_parts.append(f"(${per_person:.0f}/person × {day.group_size})")
        if day.total_walking_km > 0:
            budget_parts.append(f"👟 **{day.total_walking_km:.1f} km** walked")
        if budget_parts:
            lines.append(" · ".join(budget_parts) + "\n")

        if day.accessibility_notes:
            lines.append(f"♿ {day.accessibility_notes}\n")

        lines.append("---\n")
        lines.append("## 📅 Itinerary\n")

        for stop in day.stops:
            loc = stop.location
            if stop.is_meal_stop:
                icon = "🍽️"
                meal_label = f" *({stop.meal_type})*" if stop.meal_type else ""
                lines.append(f"### {icon} {stop.order}. {loc.name}{meal_label}\n")
            else:
                cat = loc.category.value if loc.category else "other"
                icon = _CATEGORY_ICONS.get(cat, "📍")
                lines.append(f"### {icon} {stop.order}. {loc.name}\n")

            lines.append(
                f"🕐 **{stop.arrival_time} – {stop.departure_time}** ({stop.duration_minutes} min)"
            )
            if loc.address:
                lines.append(f"📍 {loc.address}")

            stars = _star_rating(loc.rating)
            if stars and not stop.is_meal_stop:
                lines.append(stars)

            # Per-stop cost line
            cost_bits: list[str] = []
            if stop.is_meal_stop and stop.estimated_cost_usd > 0:
                cost_bits.append(f"💵 ~${stop.estimated_cost_usd:.0f}")
            elif not stop.is_meal_stop:
                admission = loc.estimated_admission_cost_usd or 0.0
                if admission > 0:
                    total_adm = stop.estimated_cost_usd or admission
                    cost_bits.append(f"🎟️ ${admission:.0f}/person (${total_adm:.0f} total)")
                else:
                    cost_bits.append("🎟️ Free")
            if cost_bits:
                lines.append(" · ".join(cost_bits))

            lines.append("")
            if stop.description:
                lines.append(stop.description)

            # Photo highlight — unique feature: tells the visitor where to snap THE shot
            if not stop.is_meal_stop and loc.photo_highlight:
                lines.append(f"📸 **Photo spot:** {loc.photo_highlight}")

            if stop.transit_to_next:
                t = stop.transit_to_next
                t_icon = _TRANSIT_ICONS.get(t.mode.value, "🚇")
                mode_label = t.mode.value.capitalize()
                lines.append(
                    f"\n> {t_icon} **{mode_label}** to next stop · ~{t.duration_minutes} min · {t.distance_km:.1f} km"
                )

            lines.append("")

        if day.triaged_locations:
            lines.append("---\n")
            lines.append("## 🔀 Locations Not Included\n")
            lines.append("These locations didn't fit in today's itinerary:\n")
            for tl in day.triaged_locations:
                lines.append(f"- **{tl.location.name}** — {tl.reason}")
            lines.append("")

    lines.append("---\n")
    m = plan.metadata
    lines.append(
        f"*Generated by NYC Day Trip Planner · Transit data: {m.transit_data_source} "
        f"· LLM: {m.llm_model_used} · Generated in {m.generation_time_seconds:.2f}s*"
    )

    return "\n".join(lines)


# ─── JSON generator ────────────────────────────────────────────────────────────

def generate_json(plan: PlanResponse) -> str:
    return plan.model_dump_json(indent=2)


# ─── HTML map generator ────────────────────────────────────────────────────────

def generate_html_map(plan: PlanResponse) -> str:
    day = plan.days[0]
    title = day.title
    non_meal_count = sum(1 for s in day.stops if not s.is_meal_stop)

    stops_data = []
    for stop in day.stops:
        loc = stop.location
        coords = loc.coordinates
        if not coords:
            continue
        transit_mode = ""
        transit_time = 0
        if stop.transit_to_next:
            transit_mode = stop.transit_to_next.mode.value
            transit_time = stop.transit_to_next.duration_minutes
        stops_data.append({
            "name": loc.name,
            "lat": coords.lat,
            "lng": coords.lng,
            "order": stop.order,
            "arrival": stop.arrival_time,
            "departure": stop.departure_time,
            "address": loc.address,
            "category": loc.category.value if loc.category else "other",
            "is_meal": stop.is_meal_stop,
            "description": (stop.description or "")[:120] + ("..." if len(stop.description or "") > 120 else ""),
            "duration": stop.duration_minutes,
            "transit_mode": transit_mode,
            "transit_time": transit_time,
        })

    stops_json = json.dumps(stops_data, indent=2)

    polylines_data = []
    stops_with_coords = [s for s in day.stops if s.location.coordinates and s.transit_to_next]
    for i, stop in enumerate(stops_with_coords):
        next_stops = [s for s in day.stops if s.order == stop.order + 1 and s.location.coordinates]
        if not next_stops:
            continue
        nxt = next_stops[0]
        mode = stop.transit_to_next.mode.value
        polylines_data.append({
            "from": [stop.location.coordinates.lat, stop.location.coordinates.lng],
            "to": [nxt.location.coordinates.lat, nxt.location.coordinates.lng],
            "mode": mode,
            "color": _TRANSIT_COLORS.get(mode, "#888"),
        })

    polylines_json = json.dumps(polylines_data, indent=2)

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>{title} — NYC Day Trip Planner</title>
    <link rel="stylesheet" href="https://unpkg.com/leaflet@1.9.4/dist/leaflet.css" />
    <style>
        * {{ margin: 0; padding: 0; box-sizing: border-box; }}

        body {{
            font-family: "Helvetica Neue", "Inter", -apple-system, sans-serif;
            background: #1A1A2E;
            color: #EAEAEA;
        }}

        .header {{
            background: linear-gradient(135deg, #16213E 0%, #0F3460 100%);
            padding: 20px 24px;
            border-bottom: 3px solid #D82233;
        }}

        .header h1 {{
            font-size: 1.5rem;
            font-weight: 700;
            letter-spacing: -0.5px;
        }}

        .header .subtitle {{
            color: #A0A0B0;
            font-size: 0.85rem;
            margin-top: 4px;
        }}

        #map {{
            width: 100%;
            height: calc(100vh - 80px);
        }}

        .stop-popup {{
            font-family: "Helvetica Neue", "Inter", sans-serif;
            min-width: 200px;
        }}

        .stop-popup .popup-order {{
            display: inline-flex;
            align-items: center;
            justify-content: center;
            width: 28px;
            height: 28px;
            border-radius: 50%;
            background: #D82233;
            color: white;
            font-weight: 700;
            font-size: 14px;
            margin-right: 8px;
            vertical-align: middle;
        }}

        .stop-popup .popup-name {{
            font-weight: 700;
            font-size: 15px;
            color: #1A1A2E;
            vertical-align: middle;
        }}

        .stop-popup .popup-time {{
            color: #666;
            font-size: 13px;
            margin-top: 6px;
            font-family: "JetBrains Mono", monospace;
        }}

        .stop-popup .popup-address {{
            color: #888;
            font-size: 12px;
            margin-top: 4px;
        }}

        .stop-popup .popup-desc {{
            color: #444;
            font-size: 12px;
            margin-top: 6px;
            line-height: 1.4;
        }}

        .stop-popup .popup-transit {{
            margin-top: 8px;
            padding-top: 8px;
            border-top: 1px solid #eee;
            font-size: 12px;
            color: #0062CF;
        }}

        .mta-marker {{
            display: flex;
            align-items: center;
            justify-content: center;
            width: 32px;
            height: 32px;
            border-radius: 50%;
            color: white;
            font-weight: 700;
            font-size: 14px;
            border: 3px solid white;
            box-shadow: 0 2px 8px rgba(0,0,0,0.3);
        }}

        .legend {{
            position: fixed;
            bottom: 20px;
            right: 20px;
            background: rgba(26, 26, 46, 0.95);
            backdrop-filter: blur(10px);
            border-radius: 12px;
            padding: 16px;
            font-size: 12px;
            color: #EAEAEA;
            z-index: 1000;
            border: 1px solid rgba(255,255,255,0.1);
        }}

        .legend h3 {{
            font-size: 13px;
            margin-bottom: 8px;
            color: #F6BC26;
        }}

        .legend-item {{
            display: flex;
            align-items: center;
            gap: 8px;
            margin-bottom: 4px;
        }}

        .legend-dot {{
            width: 10px;
            height: 10px;
            border-radius: 50%;
        }}

        @media print {{
            .header {{ background: white; color: black; border-color: black; }}
            #map {{ height: 600px; }}
            .legend {{ display: none; }}
        }}
    </style>
</head>
<body>
    <div class="header">
        <h1>🚇 {title}</h1>
        <div class="subtitle">Interactive route map · {non_meal_count} stops</div>
    </div>
    <div id="map"></div>

    <div class="legend">
        <h3>Transit Modes</h3>
        <div class="legend-item">
            <div class="legend-dot" style="background: #009952"></div>
            <span>🚶 Walking</span>
        </div>
        <div class="legend-item">
            <div class="legend-dot" style="background: #0062CF"></div>
            <span>🚇 Subway</span>
        </div>
        <div class="legend-item">
            <div class="legend-dot" style="background: #9A38A1"></div>
            <span>🚗 Rideshare</span>
        </div>
    </div>

    <script src="https://unpkg.com/leaflet@1.9.4/dist/leaflet.js"></script>
    <script>
        const stops = {stops_json};
        const polylines = {polylines_json};

        const map = L.map('map').setView([40.7128, -74.0060], 13);

        L.tileLayer('https://{{s}}.basemaps.cartocdn.com/dark_all/{{z}}/{{x}}/{{y}}{{r}}.png', {{
            attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors &copy; <a href="https://carto.com/attributions">CARTO</a>',
            subdomains: 'abcd',
            maxZoom: 20
        }}).addTo(map);

        // Draw transit polylines
        const transitColors = {{
            walk: '#009952',
            subway: '#0062CF',
            rideshare: '#9A38A1',
            bus: '#FF6319'
        }};

        polylines.forEach(leg => {{
            L.polyline([leg.from, leg.to], {{
                color: leg.color,
                weight: 4,
                opacity: 0.8,
                dashArray: leg.mode === 'walk' ? '6 4' : null
            }}).addTo(map);
        }});

        // Add stop markers
        const bounds = [];
        stops.forEach(stop => {{
            bounds.push([stop.lat, stop.lng]);

            const color = stop.is_meal ? '#F6BC26' : '#D82233';
            const markerHtml = `<div class="mta-marker" style="background: ${{color}}">${{stop.order}}</div>`;
            const icon = L.divIcon({{
                html: markerHtml,
                className: '',
                iconSize: [32, 32],
                iconAnchor: [16, 16],
                popupAnchor: [0, -18]
            }});

            const transitInfo = stop.transit_mode
                ? `<div class="popup-transit">→ ${{stop.transit_mode}} · ${{stop.transit_time}} min to next stop</div>`
                : '';

            const popup = `
                <div class="stop-popup">
                    <div>
                        <span class="popup-order">${{stop.order}}</span>
                        <span class="popup-name">${{stop.name}}</span>
                    </div>
                    <div class="popup-time">🕐 ${{stop.arrival}} – ${{stop.departure}} (${{stop.duration}} min)</div>
                    <div class="popup-address">📍 ${{stop.address}}</div>
                    <div class="popup-desc">${{stop.description}}</div>
                    ${{transitInfo}}
                </div>
            `;

            L.marker([stop.lat, stop.lng], {{ icon }})
                .bindPopup(popup, {{ maxWidth: 280 }})
                .addTo(map);
        }});

        // Fit map to all stops
        if (bounds.length > 0) {{
            map.fitBounds(bounds, {{ padding: [40, 40] }});
        }}
    </script>
</body>
</html>"""


# ─── Save all outputs for a single test ──────────────────────────────────────

def save_outputs(plan: PlanResponse, output_dir: Path) -> None:
    output_dir.mkdir(parents=True, exist_ok=True)

    (output_dir / "plan.md").write_text(generate_markdown(plan), encoding="utf-8")
    (output_dir / "plan.json").write_text(generate_json(plan), encoding="utf-8")
    (output_dir / "map.html").write_text(generate_html_map(plan), encoding="utf-8")
