import os
import time
from playwright.sync_api import sync_playwright

# Define target brands and URLs
NUTRITION_BEAST_URLS = [
    {"name": "Luxury", "url": "https://nutribeast.tn/brand/luxury-nutrition"},
    {"name": "Muscletech", "url": "https://nutribeast.tn/brand/muscletech"},
    {"name": "Olimp", "url": "https://nutribeast.tn/brand/olimp-sport-nutrition"},
    {"name": "Proactive", "url": "https://nutribeast.tn/brand/proactive"},
    {"name": "Rule1", "url": "https://nutribeast.tn/brand/rule-one"},
    {"name": "Scenit", "url": "https://nutribeast.tn/brand/scenit-nutrition"},
    {"name": "Worth It Nutrition", "url": "https://nutribeast.tn/brand/worth-it-nutrition"},
]

HOUSE_NUTRITION_URLS = [
    {"name": "BioTechUSA", "url": "https://www.housenutrition.tn/brand/biotech-usa"},
    {"name": "Animal", "url": "https://www.housenutrition.tn/brand/animal"},
    {"name": "Xtend", "url": "https://www.housenutrition.tn/brand/xtend"},
    {"name": "Universal Nutrition", "url": "https://www.housenutrition.tn/brand/universal"},
    {"name": "Yava Labs", "url": "https://www.housenutrition.tn/brand/yava-labs"},
    {"name": "Longevity Plus", "url": "https://www.housenutrition.tn/brand/longevity-plus"},
    {"name": "Real Pharm", "url": "https://www.housenutrition.tn/brand/real-pharm"},
    {"name": "Optimum Nutrition", "url": "https://www.housenutrition.tn/brand/optimum-nutrition"},
    {"name": "OstroVit", "url": "https://www.housenutrition.tn/brand/ostrovit"},
    {"name": "Kong Nutrition", "url": "https://www.housenutrition.tn/brand/kong"},
    {"name": "Nutrex", "url": "https://www.housenutrition.tn/brand/nutrex"},
    {"name": "Kevin Levrone", "url": "https://www.housenutrition.tn/brand/kevin-levrone"},
    {"name": "Insane Labz", "url": "https://www.housenutrition.tn/brand/insane-labz"},
    {"name": "BPI Sports", "url": "https://www.housenutrition.tn/brand/bpi"},
]

OUTPUT_DIR = "verification_proofs"

def scroll_to_bottom(page):
    """Scrolls to the bottom of the page to trigger lazy loading."""
    last_height = page.evaluate("document.body.scrollHeight")
    while True:
        page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
        time.sleep(2)
        new_height = page.evaluate("document.body.scrollHeight")
        if new_height == last_height:
            break
        last_height = new_height

def verify_brand(page, brand_info, source_name, selector):
    """Visits a brand page, counts items, and takes a screenshot."""
    name = brand_info["name"]
    url = brand_info["url"]
    print(f"Checking {name} ({source_name})...")
    
    try:
        page.goto(url, timeout=60000, wait_until="networkidle")
        scroll_to_bottom(page)
        
        # Count elements
        count = page.locator(selector).count()
        
        # Screenshot
        safe_name = name.replace(" ", "_").lower()
        filename = f"{source_name}_{safe_name}.png"
        filepath = os.path.join(OUTPUT_DIR, filename)
        page.screenshot(path=filepath, full_page=True)
        
        return {
            "brand": name,
            "source": source_name,
            "count": count,
            "screenshot": filepath,
            "url": url
        }
    except Exception as e:
        print(f"Error checking {name}: {e}")
        return {
            "brand": name,
            "source": source_name,
            "count": -1,
            "error": str(e)
        }

def main():
    if not os.path.exists(OUTPUT_DIR):
        os.makedirs(OUTPUT_DIR)
        
    results = []
    
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        context = browser.new_context(viewport={"width": 1280, "height": 720})
        page = context.new_page()
        
        # Verify Nutrition Beast
        print("\n--- Nutrition Beast ---")
        for brand in NUTRITION_BEAST_URLS:
            # Selector for Nutrition Beast: article.product-miniature
            res = verify_brand(page, brand, "nutrition_beast", "article.product-miniature")
            results.append(res)
            print(f"  {res['brand']}: {res['count']} products found.")
            
        # Verify House Nutrition
        print("\n--- House Nutrition ---")
        for brand in HOUSE_NUTRITION_URLS:
            # Selector for House Nutrition: based on solution 3, likely .product-item or similar, 
            # but counting unique links is safer if generic. 
            # Let's try to find a common class. Usually 'div.product-item' or 'div.product-wrapper'.
            # From solution 3 logic: anchors = document.querySelectorAll('a[href*="/product/"], a[href*="/pack/"]')
            # Let's use the anchor count logic via evaluate for accuracy.
            
            # Custom logic for House Nutrition verification inside the loop
            print(f"Checking {brand['name']} (house_nutrition)...")
            try:
                page.goto(brand['url'], timeout=60000, wait_until="networkidle")
                scroll_to_bottom(page)
                
                # Count unique product links
                count = page.evaluate("""() => {
                    const anchors = Array.from(document.querySelectorAll('a[href*="/product/"], a[href*="/pack/"]'));
                    const urls = anchors.map(a => a.href.split("#")[0].split("?")[0]);
                    return new Set(urls).size;
                }""")
                
                safe_name = brand['name'].replace(" ", "_").lower()
                filename = f"house_nutrition_{safe_name}.png"
                filepath = os.path.join(OUTPUT_DIR, filename)
                page.screenshot(path=filepath, full_page=True)
                
                res = {
                    "brand": brand['name'],
                    "source": "house_nutrition",
                    "count": count,
                    "screenshot": filepath,
                    "url": brand['url']
                }
                results.append(res)
                print(f"  {res['brand']}: {res['count']} products found.")
                
            except Exception as e:
                print(f"Error checking {brand['name']}: {e}")
                results.append({"brand": brand['name'], "source": "house_nutrition", "count": -1, "error": str(e)})

        browser.close()

    # Generate Report
    report_path = os.path.join(OUTPUT_DIR, "verification_report.md")
    with open(report_path, "w", encoding="utf-8") as f:
        f.write("# Verification Report\n\n")
        f.write("| Brand | Source | Count | Screenshot |\n")
        f.write("|---|---|---|---|\n")
        for r in results:
            if "error" in r:
                 f.write(f"| {r['brand']} | {r['source']} | ERROR | {r.get('error')} |\n")
            else:
                 f.write(f"| {r['brand']} | {r['source']} | {r['count']} | [View]({os.path.basename(r['screenshot'])}) |\n")
    
    print(f"\nVerification complete. Report saved to {report_path}")

if __name__ == "__main__":
    main()
