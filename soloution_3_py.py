"""
Short Description:
Solution 3 (Python): Hybrid scraper that first tries network/API interception for JSON endpoints and otherwise falls back to DOM scraping (Solution 3 logic) to collect complete product data across brands.

Long Description (Technique Details):
- Uses Playwright (Python) to load brand listing pages and product pages.
- Intercepts network responses; if a JSON endpoint with product data is detected, it is parsed directly.
- When no JSON endpoint is found, performs DOM extraction:
  - Title and brand via resilient selectors
  - Prices via currency markers and strike-through detection; ensures old > new
  - Description from the panel/dropdown/tab labeled “Description”; fallbacks to longest product-focused block; excludes “Avis des clients”
  - Images: collects gallery/main images; primaryImage is the first
  - Flavors via select/swatch detection
  - Package size parsed from title (g/gr/kg/ml/L)
- Normalizes brand names against a canonical list, validates per-product, and writes a summary.

Workflow:
1) Discover product URLs for target brands from listing pages (broad coverage).
2) For each product URL:
   - Listen for JSON responses that may contain product data and prefer them if present.
   - Otherwise extract via DOM using the hybrid approach.
3) Validate fields; write output JSON with metadata and summary.
4) Produce a “column_fit” check showing how well the data maps to expected columns.

Utility:
- Combines the reliability of official APIs with the completeness of DOM scraping.
- Delivers validated, rich product data ready for ingestion into a catalog.

Solution Provided:
- Network-first JSON extraction; DOM fallback with Solution 3’s detailed field capture.
- Column-fit validation to confirm schema compatibility.

Architecture Between Functions:
- scroll_to_load_all(page, max_scrolls): ensures listing pages are fully rendered.
- collect_product_urls_from_listing(page, url): discovers product URLs from brand pages.
- parse_price(text), parse_package_size(title): numeric parsers.
- normalize_brand(raw): canonical brand mapping.
- extract_via_dom(page): performs detailed DOM extraction for product fields.
- get_product_via_network(page): intercepts and returns JSON product data if found.
- validate_product(product): assigns verification_status.
- build_summary(products): aggregates completeness metrics.
- column_fit(products): evaluates schema compatibility.
- run(): orchestrates discovery, interception, fallback, validation, and output.
"""
import json
import os
import re
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from playwright.sync_api import sync_playwright

TARGET_BRANDS = [
    "BioTechUSA",
    "Animal",
    "Xtend",
    "Universal Nutrition",
    "SynTech Nutrition",
    "Ronnie Coleman",
    "Yava Labs",
    "Longevity Plus",
    "Real Pharm",
    "Optimum Nutrition",
    "OstroVit",
    "Kong Nutrition",
    "Nutrex",
    "Kevin Levrone",
    "Insane Labz",
    "BPI Sports",
]

BRAND_NORMALIZATION = {
    "biotech usa": "BioTechUSA",
    "biotechusa": "BioTechUSA",
    "bio tech": "BioTechUSA",
    "animal": "Animal",
    "xtend": "Xtend",
    "universal": "Universal Nutrition",
    "universal nutrition": "Universal Nutrition",
    "syntech nutrition": "SynTech Nutrition",
    "ronnie coleman": "Ronnie Coleman",
    "ronnie coleman signature": "Ronnie Coleman",
    "yava labs": "Yava Labs",
    "longevity plus": "Longevity Plus",
    "real pharm": "Real Pharm",
    "optimum nutrition": "Optimum Nutrition",
    "ostrovit": "OstroVit",
    "kong": "Kong Nutrition",
    "kong nutrition": "Kong Nutrition",
    "nutrex": "Nutrex",
    "kevin levrone": "Kevin Levrone",
    "insane labz": "Insane Labz",
    "bpi": "BPI Sports",
    "bpi sports": "BPI Sports",
}

BRAND_LISTINGS = [
    {"url": "https://www.housenutrition.tn/brand/biotech-usa", "brandCanonical": "BioTechUSA"},
    {"url": "https://www.housenutrition.tn/brand/animal", "brandCanonical": "Animal"},
    {"url": "https://www.housenutrition.tn/brand/xtend", "brandCanonical": "Xtend"},
    {"url": "https://www.housenutrition.tn/brand/universal", "brandCanonical": "Universal Nutrition"},
    {"url": "https://www.housenutrition.tn/brand/yava-labs", "brandCanonical": "Yava Labs"},
    {"url": "https://www.housenutrition.tn/brand/longevity-plus", "brandCanonical": "Longevity Plus"},
    {"url": "https://www.housenutrition.tn/brand/real-pharm", "brandCanonical": "Real Pharm"},
    {"url": "https://www.housenutrition.tn/brand/optimum-nutrition", "brandCanonical": "Optimum Nutrition"},
    {"url": "https://www.housenutrition.tn/brand/ostrovit", "brandCanonical": "OstroVit"},
    {"url": "https://www.housenutrition.tn/brand/kong", "brandCanonical": "Kong Nutrition"},
    {"url": "https://www.housenutrition.tn/brand/nutrex", "brandCanonical": "Nutrex"},
    {"url": "https://www.housenutrition.tn/brand/kevin-levrone", "brandCanonical": "Kevin Levrone"},
    {"url": "https://www.housenutrition.tn/brand/insane-labz", "brandCanonical": "Insane Labz"},
    {"url": "https://www.housenutrition.tn/brand/bpi", "brandCanonical": "BPI Sports"},
]

DECORATIVE_TOKENS = [
    "logo", "banner", "icon", "favicon", "sprite", "badge", "header", "footer"
]
UNWANTED_IMAGE_URLS = {
    "https://www.housenutrition.tn/assets/images/logo-light.png",
    "https://www.housenutrition.tn/website/assets/images/empty_cart.png",
}


def normalize_brand(raw: Optional[str]) -> Optional[str]:
    if not raw:
        return None
    key = raw.lower().strip()
    if key in BRAND_NORMALIZATION:
        return BRAND_NORMALIZATION[key]
    for b in TARGET_BRANDS:
        if b.lower().strip() == key:
            return b
    return None


def parse_price(text: Optional[str]) -> Optional[float]:
    if not text:
        return None
    m = re.search(r"\d+(?:[.,]\d+)?", text)
    if not m:
        return None
    num = float(m.group(0).replace(",", "."))
    return num


def parse_package_size(title: Optional[str]) -> Optional[Dict[str, Any]]:
    if not title:
        return None
    m = re.search(r"(\d+(?:[.,]\d+)?)\s*(kg|g|gr|ml|l)\b", title, re.IGNORECASE)
    if not m:
        return None
    value = float(m.group(1).replace(",", "."))
    unit = m.group(2).lower()
    if unit == "gr":
        unit = "g"
    if unit == "l":
        unit = "L"
    return {"value": value, "unit": unit}


def validate_product(product: Dict[str, Any]) -> str:
    issues = []
    if not product.get("brandCanonical"):
        issues.append("unrecognized_brand")
    if not product.get("title"):
        issues.append("missing_title")
    if product.get("oldPrice") is None and product.get("newPrice") is None:
        issues.append("missing_price")
    if product.get("oldPrice") is not None and product.get("newPrice") is not None:
        if product["oldPrice"] <= product["newPrice"]:
            issues.append("old_price_not_higher")
    if not product.get("productUrl"):
        issues.append("missing_product_url")
    if not product.get("primaryImage") and not product.get("images"):
        issues.append("missing_image")
    if not product.get("description"):
        issues.append("missing_description")
    return "ok" if not issues else issues[0]


def scroll_to_load_all(page, max_scrolls: int = 6) -> None:
    last_height = page.evaluate("() => document.body.scrollHeight")
    while True:
        page.evaluate("() => window.scrollTo(0, document.body.scrollHeight)")
        time.sleep(2)
        new_height = page.evaluate("() => document.body.scrollHeight")
        if new_height == last_height:
            break
        last_height = new_height


def collect_product_urls_from_listing(page, url: str) -> List[str]:
    page.goto(url, wait_until="networkidle", timeout=60000)
    scroll_to_load_all(page, 50)
    hrefs: List[str] = page.evaluate(
        """() => {
        const anchors = Array.from(document.querySelectorAll('a[href*="/product/"], a[href*="/pack/"]'));
        const urls = anchors.map(a => a.href.split("#")[0].split("?")[0]);
        return Array.from(new Set(urls));
    }"""
    )
    return hrefs


def get_product_via_network(page) -> Optional[Dict[str, Any]]:
    captured: List[Dict[str, Any]] = []

    def on_response(resp):
        try:
            ct = resp.headers.get("content-type", "")
            if "application/json" in ct.lower():
                url = resp.url
                # Heuristic: only parse product-like JSON
                if "/product" in url or "/api" in url or "/catalog" in url:
                    data = resp.json()
                    if isinstance(data, dict) and any(
                        k in data for k in ["product", "name", "title", "price"]
                    ):
                        captured.append({"url": url, "json": data})
        except Exception:
            pass

    # Attach listener and briefly wait to collect any buffered responses
    page.context.on("response", on_response)
    time.sleep(0.5)

    # Prefer the most detailed JSON
    for item in captured:
        data = item["json"]
        if "product" in data and isinstance(data["product"], dict):
            p = data["product"]
            title = p.get("title") or p.get("name")
            brand = p.get("brand") or p.get("brandName")
            description = p.get("description") or p.get("content")
            images = p.get("images") or []
            old_price = p.get("oldPrice") or p.get("priceOld")
            new_price = p.get("newPrice") or p.get("price") or p.get("priceNew")
            return {
                "title": title,
                "brand": brand,
                "description": description,
                "images": images if isinstance(images, list) else [images],
                "oldPriceRaw": str(old_price) if old_price is not None else None,
                "newPriceRaw": str(new_price) if new_price is not None else None,
            }
        # Fallback simple mapping
        title = data.get("title") or data.get("name")
        brand = data.get("brand") or data.get("brandName")
        description = data.get("description") or data.get("content")
        images = data.get("images") or []
        old_price = data.get("oldPrice") or data.get("priceOld")
        new_price = data.get("newPrice") or data.get("price") or data.get("priceNew")
        if title or brand or description:
            return {
                "title": title,
                "brand": brand,
                "description": description,
                "images": images if isinstance(images, list) else [images],
                "oldPriceRaw": str(old_price) if old_price is not None else None,
                "newPriceRaw": str(new_price) if new_price is not None else None,
            }
    return None


def extract_via_dom(page) -> Dict[str, Any]:
    raw = page.evaluate(
        """() => {
        const textOf = sel => { const el = document.querySelector(sel); return el ? el.textContent.trim() : null; };
        const firstTextOf = selectors => { for (const s of selectors) { const t = textOf(s); if (t) return t; } return null; };
        const title = firstTextOf(["h1.product-title",".product-title h1",".product-title","h1"]);
        const brandLink = document.querySelector('a[href*="/brand/"]'); const brand = brandLink ? brandLink.textContent.trim() : null;
        let oldPriceRaw = null; let newPriceRaw = null;
        try {
          const nodes = Array.from(document.querySelectorAll("span, div, p, del, s")).map(el => ({ el, text: (el.textContent || "").trim(), tag: el.tagName })).filter(c => c.text && /\\b(TND|DT)\\b/.test(c.text));
          const isStrike = el => { try { const cs = getComputedStyle(el); const td = (cs.textDecoration || cs.textDecorationLine || "").toLowerCase(); return td.includes("line-through"); } catch { return false; } };
          const strike = nodes.find(n => n.tag === "DEL" || n.tag === "S" || isStrike(n.el));
          if (strike) {
            oldPriceRaw = strike.text;
            const container = strike.el.closest('[class*="price"], [class*="prices"], [class*="product"]') || strike.el.parentElement || document.body;
            const locals = Array.from(container.querySelectorAll("span, div, p")).filter(el => el !== strike.el).map(el => (el.textContent || "").trim()).filter(t => /\\d/.test(t));
            newPriceRaw = locals.find(t => /\\b(TND|DT)\\b/.test(t)) || locals.sort((a, b) => {
              const ta = parseFloat((a.match(/\\d+(?:[.,]\\d+)?/) || [""])[0].replace(",", ".")) || -Infinity;
              const tb = parseFloat((b.match(/\\d+(?:[.,]\\d+)?/) || [""])[0].replace(",", ".")) || -Infinity;
              return tb - ta;
            })[0] || null;
          } else {
            if (nodes.length >= 2) { oldPriceRaw = nodes[0].text; newPriceRaw = nodes[nodes.length - 1].text; }
            else if (nodes.length === 1) { newPriceRaw = nodes[0].text; }
          }
        } catch {}
        function extractDescriptionFromDropdown() {
          const labelMatch = el => /description/i.test((el.textContent || "").trim());
          const candidates = Array.from(document.querySelectorAll("a, button")).filter(labelMatch);
          for (const trigger of candidates) {
            const href = trigger.getAttribute("href");
            const target = trigger.getAttribute("data-bs-target") || trigger.getAttribute("aria-controls") || href;
            if (target) {
              let sel = target.trim();
              if (sel.startsWith("#")) {
                const panel = document.querySelector(sel);
                if (panel) { const txt = (panel.innerText || "").trim(); if (txt && !/Avis des clients/i.test(txt)) return txt; }
              } else {
                const idSel = `#${sel}`;
                const panel = document.querySelector(idSel) || document.getElementById(sel);
                if (panel) { const txt = (panel.innerText || "").trim(); if (txt && !/Avis des clients/i.test(txt)) return txt; }
              }
            }
          }
          const container = document.querySelector(".tab-content, .accordion, .tabs, .product-details, .description") || document.body;
          const panels = Array.from(container.querySelectorAll(".tab-pane, .collapse, .panel, [id*='description'], [class*='description']"));
          for (const p of panels) { const txt = (p.innerText || "").trim(); if (txt && /[A-Za-z]/.test(txt) && !/Avis des clients/i.test(txt)) return txt; }
          const descSelectors = [".product-description",".description",".product-details",".tab-content",".single-product-description"];
          for (const sel of descSelectors) { const el = document.querySelector(sel); if (el) { const txt = (el.innerText || "").trim(); if (txt && !/Avis des clients/i.test(txt)) return txt; } }
          return null;
        }
        function extractFlavors() {
          const result = new Set(); const labelTexts = ["flavor","saveur","arome","taste"];
          const isFlavorish = s => { const t = (s || "").toLowerCase(); return labelTexts.some(k => t.includes(k)); };
          const selects = Array.from(document.querySelectorAll("select")).filter(s => isFlavorish(s.name) || isFlavorish(s.id) || isFlavorish(s.className));
          for (const sel of selects) { Array.from(sel.querySelectorAll("option")).map(o => (o.textContent || "").trim()).filter(t => t && !/choose|select/i.test(t)).forEach(t => result.add(t)); }
          const swatchContainers = Array.from(document.querySelectorAll('[class*="variation"], [class*="swatch"], [class*="flavor"]'));
          for (const c of swatchContainers) {
            Array.from(c.querySelectorAll("li, button, span")).map(el => (el.textContent || "").trim()).filter(t => t && t.length <= 50).forEach(t => {
              if (isFlavorish(c.className) || isFlavorish(c.id) || /vanilla|chocolate|strawberry|banana|cookies|cream|peanut|berry|lemon|lime|orange|apple|caramel|mocha|mint/i.test(t)) result.add(t);
            });
          }
          return Array.from(result);
        }
        const description = extractDescriptionFromDropdown();
        function isDecorative(img) {
          const cls = (img.className || "").toLowerCase();
          const src = (img.src || "").toLowerCase();
          const alt = (img.alt || "").toLowerCase();
          const toks = ["logo","banner","icon","favicon","sprite","badge","header","footer"];
          if (toks.some(t => cls.includes(t) || src.includes(t) || alt.includes(t))) return true;
          if (src.includes("/assets/images/") && !src.includes("/uploads/products/")) return true;
          const w = img.naturalWidth || 0, h = img.naturalHeight || 0;
          if (w > 0 && h > 0 && (w <= 80 || h <= 80)) return true;
          return false;
        }
        const container = document.querySelector(".single-product, .product-detail, .product-details, .product") || document.body;
        function absolute(u) {
          try { return new URL(u, location.href).href; } catch { return u; }
        }
        function srcsFrom(img) {
          const urls = new Set();
          const s = img.getAttribute("src");
          const ds = img.getAttribute("data-src") || img.getAttribute("data-original") || img.getAttribute("data-lazy");
          const ss = img.getAttribute("srcset");
          if (s && s.trim()) urls.add(absolute(s.trim()));
          if (ds && ds.trim()) urls.add(absolute(ds.trim()));
          if (ss && ss.trim()) {
            ss.split(",").map(x => x.trim().split(" ")[0]).filter(Boolean).forEach(u => urls.add(absolute(u)));
          }
          return Array.from(urls);
        }
        const images = [];
        Array.from(container.querySelectorAll(".product-gallery img, .single-product-gallery img, .product-image img, .product-main-image img, img"))
          .forEach(img => {
            if (!img) return;
            if (isDecorative(img)) return;
            srcsFrom(img).forEach(u => { if (u) images.push(u); });
          });
        Array.from(container.querySelectorAll("picture source")).forEach(src => {
          const ss = src.getAttribute("srcset");
          if (ss && ss.trim()) {
            ss.split(",").map(x => x.trim().split(" ")[0]).filter(Boolean).forEach(u => images.push(absolute(u)));
          }
        });
        const og = document.querySelector('meta[property="og:image"]');
        if (og && og.getAttribute("content")) {
          images.push(absolute(og.getAttribute("content")));
        }
        Array.from(container.querySelectorAll("[style]")).forEach(el => {
          const st = (el.getAttribute("style") || "").toLowerCase();
          const m = st.match(/background-image:\\s*url\\(([^)]+)\\)/i);
          if (m && m[1]) {
            let u = m[1].trim().replace(/^['\"]|['\"]$/g, "");
            images.push(absolute(u));
          }
        });
        return { title, brand, oldPriceRaw, newPriceRaw, description, images, flavors: extractFlavors() };
    }"""
    )
    return raw


def build_summary(products: List[Dict[str, Any]]) -> Dict[str, Any]:
    byVerificationStatus: Dict[str, int] = {}
    byBrand: Dict[str, int] = {}
    fieldCompleteness = {
        "titlePresent": 0,
        "brandPresent": 0,
        "brandCanonicalPresent": 0,
        "oldPricePresent": 0,
        "newPricePresent": 0,
        "descriptionPresent": 0,
        "imagesPresent": 0,
        "productUrlPresent": 0,
        "flavorsPresent": 0,
        "packageSizePresent": 0,
    }
    for p in products:
        v = p.get("verificationStatus", "unknown")
        byVerificationStatus[v] = byVerificationStatus.get(v, 0) + 1
        bc = p.get("brandCanonical")
        if bc:
            byBrand[bc] = byBrand.get(bc, 0) + 1
        if p.get("title"):
            fieldCompleteness["titlePresent"] += 1
        if p.get("brand"):
            fieldCompleteness["brandPresent"] += 1
        if p.get("brandCanonical"):
            fieldCompleteness["brandCanonicalPresent"] += 1
        if p.get("oldPrice") is not None:
            fieldCompleteness["oldPricePresent"] += 1
        if p.get("newPrice") is not None:
            fieldCompleteness["newPricePresent"] += 1
        if p.get("description"):
            fieldCompleteness["descriptionPresent"] += 1
        if p.get("images"):
            fieldCompleteness["imagesPresent"] += 1
        if p.get("productUrl"):
            fieldCompleteness["productUrlPresent"] += 1
        if p.get("flavors"):
            fieldCompleteness["flavorsPresent"] += 1
        if p.get("packageSize"):
            fieldCompleteness["packageSizePresent"] += 1
    return {"byVerificationStatus": byVerificationStatus, "byBrand": byBrand, "fieldCompleteness": fieldCompleteness}


EXPECTED_COLUMNS = [
    "title",
    "brandCanonical",
    "productUrl",
    "primaryImage",
    "oldPrice",
    "newPrice",
    "description",
    "images",
    "flavors",
    "packageSize",
]


def column_fit(products: List[Dict[str, Any]]) -> Dict[str, Any]:
    total = len(products)
    present_counts: Dict[str, int] = {col: 0 for col in EXPECTED_COLUMNS}
    for p in products:
        for col in EXPECTED_COLUMNS:
            v = p.get(col)
            if v is not None and (not isinstance(v, list) or len(v) > 0):
                present_counts[col] += 1
    fit_ratio = {col: (present_counts[col] / total if total else 0.0) for col in EXPECTED_COLUMNS}
    overall_fit = sum(fit_ratio.values()) / len(EXPECTED_COLUMNS) if EXPECTED_COLUMNS else 1.0
    return {"total": total, "present_counts": present_counts, "fit_ratio": fit_ratio, "overall_fit": round(overall_fit, 3)}


def run() -> None:
    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True)
        context = browser.new_context()
        page = context.new_page()

        # Discover product urls
        product_brand_map: Dict[str, str] = {}
        for listing in BRAND_LISTINGS:
            url = listing["url"]
            brand_canonical = listing["brandCanonical"]
            try:
                urls = collect_product_urls_from_listing(page, url)
                for u in urls:
                    if u not in product_brand_map:
                        product_brand_map[u] = brand_canonical
                print("Collected", len(urls), "product urls from listing", url)
            except Exception as e:
                print("Error collecting from listing", url, str(e))

        all_urls = list(product_brand_map.keys())
        results: List[Dict[str, Any]] = []

        for i, url in enumerate(all_urls, start=1):
            try:
                product_page = context.new_page()
                product_page.goto(url, wait_until="networkidle", timeout=60000)
                # Try network-first
                network_data = get_product_via_network(product_page)
                if network_data is None:
                    network_data = {}
                # DOM fallback
                dom_data = extract_via_dom(product_page)
                # Prefer network fields when present, fallback to DOM
                title = network_data.get("title") or dom_data.get("title")
                brand = network_data.get("brand") or dom_data.get("brand")
                description = network_data.get("description") or dom_data.get("description")
                images = network_data.get("images") or dom_data.get("images") or []
                old_raw = network_data.get("oldPriceRaw") or dom_data.get("oldPriceRaw")
                new_raw = network_data.get("newPriceRaw") or dom_data.get("newPriceRaw")
                flavors = dom_data.get("flavors") or []

                brand_canonical = normalize_brand(brand) or product_brand_map.get(url)
                old_price = parse_price(old_raw)
                new_price = parse_price(new_raw)
                price_swapped = False
                if old_price is not None and new_price is not None and new_price > old_price:
                    old_price, new_price = new_price, old_price
                    price_swapped = True
                package_size = parse_package_size(title)
                def _contains_decorative_token(u: str) -> bool:
                    ul = u.lower()
                    if any(t in ul for t in DECORATIVE_TOKENS):
                        return True
                    if "/assets/images/" in ul and "/uploads/products/" not in ul:
                        return True
                    return False
                images_unique = [u for u in list(dict.fromkeys(images)) if u not in UNWANTED_IMAGE_URLS and not _contains_decorative_token(u)]
                primary_image = images_unique[0] if images_unique else None
                # Clean description
                if description:
                    cleaned = re.sub(r"\s+", " ", description).strip()
                    parts = [s.strip() for s in re.split(r"(?:\.\s|\n{2,})", cleaned) if s.strip() and not re.search(r"Avis des clients", s, re.IGNORECASE)]
                    longest = sorted(parts, key=lambda s: len(s), reverse=True)[0] if parts else cleaned
                    description = longest if len(longest) >= 150 else cleaned
                product = {
                    "productUrl": url,
                    "title": title,
                    "brand": brand,
                    "brandCanonical": brand_canonical,
                    "packageSize": package_size,
                    "oldPrice": old_price,
                    "newPrice": new_price,
                    "description": description,
                    "images": images_unique,
                    "primaryImage": primary_image,
                    "flavors": flavors if flavors else None,
                    "corrections": {"price_swapped": price_swapped},
                }
                product["verificationStatus"] = validate_product(product)
                # Only keep target brands
                if product["brandCanonical"] in TARGET_BRANDS:
                    results.append(product)
                product_page.close()
                
                # Save progress every 5 items
                if i % 5 == 0:
                     partial_out_dir = Path(os.getcwd()) / "output"
                     partial_out_dir.mkdir(parents=True, exist_ok=True)
                     partial_path = partial_out_dir / "soloution3_py_products_partial.json"
                     # We can't easily build full summary yet, but we can dump products
                     with open(partial_path, "w", encoding="utf-8") as f:
                         json.dump({"partial": True, "scraped_count": i, "products": results}, f, ensure_ascii=False, indent=2)

                if i % 10 == 0 or i == len(all_urls):
                    print("Scraped", i, "of", len(all_urls))
            except Exception as e:
                print(f"Error scraping {url}: {e}")
                results.append({"productUrl": url, "error": str(e)})

        def _title_tokens(title: Optional[str]) -> List[str]:
            if not title:
                return []
            toks = re.split(r"[\s\-_\/\|\.,]+", title.lower())
            stops = {"the","and","with","for","from","plus","core","mass","protein","whey","casein","isolate","concentrate"}
            return [t for t in toks if t and len(t) >= 3 and t not in stops]

        def _filename_core_tokens(url: str) -> List[str]:
            fn = url.split("/")[-1].lower()
            fn = re.sub(r"\.(webp|jpg|jpeg|png|svg)$", "", fn)
            fn = re.sub(r"[-_][0-9a-f]{8,}$", "", fn)
            return [t for t in re.split(r"[\s\-_]+", fn) if t and len(t) >= 2]

        def _name_corresponds(url: str, title: Optional[str]) -> Tuple[bool, int]:
            tt = _title_tokens(title)
            ft = _filename_core_tokens(url)
            if not tt or not ft:
                return False, 0
            k = min(4, len(ft))
            tail = ft[-k:]
            overlap = sum(1 for t in tail if t in tt)
            return (overlap >= 2, overlap)

        for p in results:
            imgs = p.get("images") or []
            filtered = [u for u in imgs if u not in UNWANTED_IMAGE_URLS and not any(t in u.lower() for t in DECORATIVE_TOKENS)]
            p["images"] = filtered
        image_best_owner: Dict[str, Tuple[int, int]] = {}
        for idx, p in enumerate(results):
            title = p.get("title")
            imgs = p.get("images") or []
            for u in imgs:
                ok, sc = _name_corresponds(u, title)
                if not ok:
                    continue
                prev = image_best_owner.get(u)
                if prev is None or sc > prev[1]:
                    image_best_owner[u] = (idx, sc)
        for u, (best_idx, _) in image_best_owner.items():
            for idx, p in enumerate(results):
                imgs = p.get("images") or []
                if idx == best_idx:
                    if u not in imgs:
                        imgs.append(u)
                        p["images"] = imgs
                    try:
                        i = imgs.index(u)
                        if i > 0:
                            imgs.insert(0, imgs.pop(i))
                            p["images"] = imgs
                    except ValueError:
                        pass
                    p["primaryImage"] = u
                else:
                    if u in imgs:
                        p["images"] = [x for x in imgs if x != u]

        # Final Save
        try:
            summary = build_summary(results)
            fit = column_fit(results)
            now = datetime.utcnow().isoformat()
            output = {
                "metadata": {
                    "source": "House Nutrition",
                    "scrapedAt": now,
                    "totalProducts": len(results),
                    "listingUrls": [l["url"] for l in BRAND_LISTINGS],
                },
                "summary": summary,
                "column_fit": fit,
                "products": results,
            }
            out_dir = Path(os.getcwd()) / "output"
            out_dir.mkdir(parents=True, exist_ok=True)
            # Remove partial if exists
            partial_path = out_dir / "soloution3_py_products_partial.json"
            if partial_path.exists():
                os.remove(partial_path)
                
            out_path = out_dir / f"soloution3_py_products_{now.replace(':','-').replace('.','-')}.json"
            with open(out_path, "w", encoding="utf-8") as f:
                json.dump(output, f, ensure_ascii=False, indent=2)
            print("Saved Python Solution 3 output to", str(out_path))
        except Exception as e:
             print(f"Error saving final output: {e}")
             # Try to save at least products
             with open("emergency_dump.json", "w", encoding="utf-8") as f:
                 json.dump(results, f, ensure_ascii=False, indent=2)

        browser.close()


if __name__ == "__main__":
    run()
