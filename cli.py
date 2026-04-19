import sys
import asyncio
import os
from jinja2 import Environment, FileSystemLoader
from playwright.async_api import async_playwright

from models import UserPreferences, TransitThresholds, MealPreferences, PlanRequest
from engine import run_pipeline

async def generate_pdf(input_file: str, output_file: str):
    print(f"Reading locations from {input_file}...")
    try:
        with open(input_file, 'r', encoding='utf-8') as f:
            locations = [line.strip() for line in f if line.strip()]
    except Exception as e:
        print(f"Error reading file: {e}")
        return

    if not locations:
        print("No locations found in the input file.")
        return

    print(f"Found {len(locations)} locations. Initializing AI Pipeline...")
    
    # We will use moderate defaults for the PDF generator
    prefs = UserPreferences(
        start_time="09:00",
        end_time="20:00",
        pace="moderate",
        starting_location=None,
        transit_thresholds=TransitThresholds(
            walk_max_miles=0.5,
            subway_max_miles=8.0
        ),
        meal_preferences=MealPreferences(
            include_meals=True,
            budget="$$",
            cuisine_preferences=[]
        )
    )

    req = PlanRequest(locations=locations, preferences=prefs)
    
    print("Optimizing route and generating itinerary (this may take 20-30 seconds)...")
    plan_response = await run_pipeline(req)
    
    if not plan_response.days:
        print("Failed to generate a plan.")
        return
        
    print("Plan generated successfully. Rendering HTML template...")
    
    # Setup Jinja2
    template_dir = os.path.dirname(os.path.abspath(__file__))
    env = Environment(loader=FileSystemLoader(template_dir))
    template = env.get_template("pdf_template.html")
    
    html_content = template.render(plan=plan_response)
    
    print("Generating stunning PDF via Playwright...")
    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True)
        page = await browser.new_page()
        
        # Set content and wait for network idle to ensure fonts load
        await page.set_content(html_content, wait_until="networkidle")
        
        # We use print_to_pdf for a pixel-perfect export
        await page.pdf(
            path=output_file,
            format="A4",
            print_background=True,
            margin={"top": "0", "right": "0", "bottom": "0", "left": "0"}
        )
        
        await browser.close()
        
    print(f"Success! Beautiful PDF saved to: {output_file}")

def main():
    if len(sys.argv) < 3:
        print("Usage: uv run python cli.py <input.txt> <output.pdf>")
        sys.exit(1)
        
    input_file = sys.argv[1]
    output_file = sys.argv[2]
    
    asyncio.run(generate_pdf(input_file, output_file))

if __name__ == "__main__":
    main()
