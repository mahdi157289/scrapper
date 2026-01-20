import json
import os
import re
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from playwright.sync_api import sync_playwright

TARGET_BRANDS = [
    "luxury","muscletech","olimp","proactive","rule1","scenit","worth it nutrition"
]

BRAND_NORMALIZATION = {
    "luxury": "Luxury",
    "muscle tech": "Muscletech",
    "muscletech": "Muscletech",
    "olimp": "Olimp",
    "proactive": "Proactive",
    "rule1": "Rule1",
    "rule 1": "Rule1",
    "scenit": "Scenit",
    "worth it nutrition": "Worth It Nutrition",
    "worthit nutrition": "Worth It Nutrition",
}

DECORATIVE_TOKENS = ["logo","banner","icon","favicon","sprite","badge","header","footer"]

DEFAULT_LISTING_URL = "https://nutribeast.tn"

TARGET_BRANDS_URLS = [
    {"name": "Luxury", "url": "https://nutribeast.tn/brand/luxury-nutrition"},
    {"name": "Muscletech", "url": "https://nutribeast.tn/brand/muscletech"},
    {"name": "Olimp", "url": "https://nutribeast.tn/brand/olimp-sport-nutrition"},
    {"name": "Proactive", "url": "https://nutribeast.tn/brand/proactive"},
    {"name": "Rule1", "url": "https://nutribeast.tn/brand/rule-one"},
    {"name": "Scenit", "url": "https://nutribeast.tn/brand/scenit-nutrition"},
    {"name": "Worth It Nutrition", "url": "https://nutribeast.tn/brand/worth-it-nutrition"},
]

def parse_price(text: Optional[str]) -> Optional[float]:
    if not text:
        return None
    m = re.search(r"\d+(?:[.,]\d+)?", str(text))
    if not m:
        return None
    return float(m.group(0).replace(",", "."))

def normalize_brand(raw: Optional[str]) -> Optional[str]:
    if not raw:
        return None
    key = raw.strip().lower()
    return BRAND_NORMALIZATION.get(key) or raw.strip()

def grams_from_package(title: Optional[str]) -> Optional[float]:
    if not title:
        return None
    m = re.search(r"(\d+(?:[.,]\d+)?)\s*(g|kg|ml|l)\b", title.lower())
    if not m:
        return None
    val = float(m.group(1).replace(",", "."))
    unit = m.group(2)
    if unit == "g":
        return val
    if unit == "kg":
        return val * 1000
    if unit in ("ml", "l"):
        return val
    return None

def get_card_selectors() -> List[str]:
    return [
        "article.product-miniature",
        ".products .product",
        ".product_list .product",
        ".js-product",
        ".product-card",
        ".ajax_block_product",
        ".product-item"
    ]

def collect_product_cards_count(page) -> int:
    for sel in get_card_selectors():
        try:
            n = page.locator(sel).count()
            if n > 0:
                return n
        except Exception:
            pass
    return page.locator("css=div,article").count()

def head_image_urls_from_modal(page) -> List[str]:
    urls: List[str] = []
    imgs = page.locator(".modal img")
    count = imgs.count()
    for i in range(count):
        el = imgs.nth(i)
        src = el.get_attribute("src") or ""
        ds = el.get_attribute("data-src") or el.get_attribute("data-original") or el.get_attribute("data-lazy") or ""
        ss = el.get_attribute("srcset") or ""
        if src.strip():
            urls.append(src.strip())
        if ds.strip():
            urls.append(ds.strip())
        if ss.strip():
            parts = [p.strip().split(" ")[0] for p in ss.split(",") if p.strip()]
            urls.extend(parts)
    sources = page.locator(".modal picture source")
    scount = sources.count()
    for i in range(scount):
        ss = sources.nth(i).get_attribute("srcset") or ""
        if ss.strip():
            parts = [p.strip().split(" ")[0] for p in ss.split(",") if p.strip()]
            urls.extend(parts)
    metas = page.locator("meta[property='og:image']")
    mcount = metas.count()
    for i in range(mcount):
        c = metas.nth(i).get_attribute("content") or ""
        if c.strip():
            urls.append(c.strip())
    style_nodes = page.locator(".modal [style]")
    sc = style_nodes.count()
    for i in range(sc):
        st = style_nodes.nth(i).get_attribute("style") or ""
        m = re.search(r"background-image:\s*url\(([^)]+)\)", st, re.I)
        if m:
            u = m.group(1).strip().strip("'\"")
            urls.append(u)
    out = []
    seen = set()
    for u in urls:
        if not u:
            continue
        ul = u.lower()
        if any(t in ul for t in DECORATIVE_TOKENS):
            continue
        if u in seen:
            continue
        seen.add(u)
        out.append(u)
    return out

def intercept_quickview_json(page) -> Optional[Dict[str, Any]]:
    captured: List[Dict[str, Any]] = []
    def on_response(resp):
        try:
            ct = resp.headers.get("content-type", "")
            if ct and "application/json" in ct.lower():
                url = resp.url
                if "ajax" in url or "quickview" in url or "product" in url:
                    try:
                        data = resp.json()
                        if isinstance(data, dict):
                            captured.append({"url": url, "json": data})
                    except:
                        pass
        except Exception:
            pass
    page.context.on("response", on_response)
    time.sleep(1.5)
    for item in captured:
        data = item["json"]
        if "product" in data and isinstance(data["product"], dict):
            return data["product"]
        if any(k in data for k in ["name","title","price","brand"]):
            return data
    return None

def clean_text(text: Optional[str]) -> Optional[str]:
    if not text:
        return None
    # Remove "Brand:", "Reference:" prefixes and extra whitespace
    text = re.sub(r"^(Brand|Reference|Marque|Référence)\s*[:\-\.]\s*", "", text.strip(), flags=re.IGNORECASE)
    return " ".join(text.split())

def extract_from_quickview(page) -> Dict[str, Any]:
    data = page.evaluate("""() => {
        // Find visible modal
        const visibleModal = document.querySelector('.modal.show, .modal.in, .quickview.active, .quickview[style*="display: block"], #quickview-modal');
        const container = visibleModal || document;

        const getText = (selList) => {
            for (const s of selList) { 
                const el = container.querySelector(s); 
                if (el) { 
                    const t = (el.textContent||'').trim(); 
                    if (t) return t; 
                } 
            }
            return null;
        };
        
        const labelValue = (label) => {
            // Scope to container
            const els = Array.from(container.querySelectorAll('*')).filter(el => el && (el.textContent||'').toLowerCase().includes(label.toLowerCase()));
            for (const el of els) {
                // Check if this element is a leaf or close to leaf (no big children)
                if (el.children.length > 2) continue; 
                
                const txt = (el.textContent||'').trim();
                // Regex match for cleaner extraction
                // Look for "Label: Value" and stop at newline or next Label
                // Need double escaping for Python string -> JS string -> RegExp
                const regex = new RegExp(label + '\\\\s*[:\\\\-\\\\.]\\\\s*([^\\\\n\\\\r]+)', 'i');
                const m = txt.match(regex);
                if (m) {
                    let val = m[1].trim();
                    // Cut off at "Reference" or "Brand" if present in value
                    val = val.split(/Reference:|Brand:|Marque:|Référence:/i)[0].trim();
                    return val;
                }
            }
            return null;
        };
        
        const title = getText(['.product-title', '.product-name', 'h1', '.modal-title']);
        const brand = labelValue('Brand') || labelValue('Marque') || getText(['.product-manufacturer', '.manufacturer-name']);
        const reference = labelValue('Reference') || labelValue('Référence') || getText(['.product-reference']);
        
        const priceNew = getText(['.current-price', '.price', '.product-prices .price']);
        const priceOld = getText(['.regular-price', '.price-regular', '.product-prices .regular-price']);
        
        // Description: Try multiple selectors
        const desc = getText(['.product-description', '#product-details', '.description', '.product-summary', '[itemprop="description"]', '.product-description-short']);
        
        function extractParfum() {
            const result = new Set();
            const keywords = ['parfum', 'flavor', 'saveur', 'arome', 'goût', 'flavour'];
            
            const selects = Array.from(container.querySelectorAll('select'));
            for (const sel of selects) {
                const name = (sel.name||'').toLowerCase(); 
                const label = (sel.getAttribute('aria-label')||'').toLowerCase();
                const parentText = (sel.parentElement.textContent||'').toLowerCase();
                if (keywords.some(k => name.includes(k) || label.includes(k) || parentText.includes(k))) {
                     Array.from(sel.querySelectorAll('option')).map(o => (o.textContent||'').trim()).filter(Boolean).forEach(t => result.add(t));
                }
            }
            
            const groups = Array.from(container.querySelectorAll('.product-variants-item, .variant-group'));
            for (const g of groups) {
                 const label = (g.querySelector('span.control-label, label') || {}).textContent || '';
                 if (keywords.some(k => label.toLowerCase().includes(k))) {
                     const opts = Array.from(g.querySelectorAll('li span, input + span, label')).map(el => (el.textContent||'').trim()).filter(Boolean);
                     opts.forEach(t => result.add(t));
                 }
            }
            return Array.from(result);
        }
        return { title, brand, reference, priceNew, priceOld, description: desc, parfum: extractParfum() };
    }""")
    return data

def scrape_listing(url: str, context, brand_hint: str = "") -> Dict[str, Any]:
    page = context.new_page()
    try:
        page.goto(url, wait_until="networkidle", timeout=60000)
    except Exception as e:
        print(f"Error loading {url}: {e}")
        page.close()
        return {"cards": [], "total": 0}

    time.sleep(2.0)
    total_cards = collect_product_cards_count(page)
    cards = []
    quick_sel_candidates = [
        'a[data-link-action="quickview"]',
        '.quick-view',
        '.quickview',
        '.apercu-rapide',
        'button[aria-label*="aperçu"], button[title*="aperçu"]',
        'a[title*="aperçu"], a[href*="quickview"]'
    ]
    card_nodes = []
    for sel in get_card_selectors():
        n = page.locator(sel).count()
        if n > 0:
            card_nodes = [sel, n]
            break
    
    max_cards = int(os.environ.get("NB_MAX_CARDS", "100"))
    total = card_nodes[1] if card_nodes else 0
    print(f"Found {total} cards for {brand_hint}")

    for i in range(min(total, max_cards)):
        card = page.locator(card_nodes[0]).nth(i)
        clicked = False
        
        # Scroll to card and hover
        try:
            card.scroll_into_view_if_needed()
            card.hover()
            time.sleep(0.5)
        except:
            pass

        for qs in quick_sel_candidates:
            btn = card.locator(qs)
            if btn.count() > 0:
                try:
                    # print(f"    Clicking quickview: {qs}")
                    btn.first.click(timeout=2000, force=True)
                    clicked = True
                    break
                except Exception:
                    pass
        if not clicked:
            qbtn = page.locator('a[data-link-action="quickview"], .quickview, .quick-view')
            if qbtn.count() > 0:
                try:
                    qbtn.first.click(timeout=2000, force=True)
                    clicked = True
                except Exception:
                    pass
        
        time.sleep(2.0) # Wait for modal
        
        modal_open = page.locator(".modal.show, .quickview, #quickview-modal, .modal-content")
        is_modal = modal_open.count() > 0
        
        if not is_modal:
            # Fallback to product page if quickview fails
            link = None
            anchors = card.locator("a[href]")
            ac = anchors.count()
            for j in range(ac):
                href = anchors.nth(j).get_attribute("href") or ""
                # Looser regex for product links (look for html or digits-name)
                if href and (re.search(r"\.html", href) or re.search(r"nutribeast\.tn/.*?/\d+", href) or re.search(r"nutribeast\.tn/.*?-[a-z0-9]+$", href)):
                    # Avoid category links if possible?
                    # Usually product links are deeper.
                    # Just take the first valid looking link that isn't the brand link
                    if "brand/" not in href and "search" not in href:
                        link = href
                        break
            if not link:
                # print("    No link found for fallback")
                continue
            
            try:
                # print(f"    Fallback to: {link}")
                prod = context.new_page()
                prod.goto(link, wait_until="networkidle", timeout=60000)
                network = intercept_quickview_json(prod) or {}
                dom = extract_from_quickview(prod)
                images = head_image_urls_from_modal(prod)
                prod.close()
            except:
                continue
        else:
            network = intercept_quickview_json(page) or {}
            dom = extract_from_quickview(page)
            images = head_image_urls_from_modal(page)
            
            # Close modal
            try:
                page.keyboard.press("Escape")
                page.locator("button.close, .modal .close").click(timeout=1000)
            except:
                pass
            time.sleep(0.5)

        title = network.get("name") or network.get("title") or dom.get("title")
        brand = clean_text(network.get("brand") or dom.get("brand") or brand_hint)
        reference = clean_text(network.get("reference") or network.get("sku") or dom.get("reference"))
        price_new_raw = network.get("price") or network.get("priceNew") or dom.get("priceNew")
        price_old_raw = network.get("priceOld") or network.get("regular_price") or dom.get("priceOld")
        parfum = dom.get("parfum") or []
        description = network.get("description") or dom.get("description")
        
        # Strip HTML from description if it looks like HTML
        if description and "<" in description and ">" in description:
            try:
                # Simple regex to strip tags
                description = re.sub(r'<[^>]+>', ' ', description)
                description = " ".join(description.split())
            except:
                pass
        
        brand_canonical = normalize_brand(brand)
        old_price = parse_price(price_old_raw)
        new_price = parse_price(price_new_raw)
        
        if old_price is not None and new_price is not None and new_price > old_price:
            old_price, new_price = new_price, old_price
        
        cards.append({
            "title": title,
            "brand": brand,
            "brandCanonical": brand_canonical,
            "reference": reference,
            "oldPrice": old_price,
            "newPrice": new_price,
            "description": description,
            "parfum": parfum if parfum else None,
            "images": list(dict.fromkeys(images)),
        })
        print(f"  Collected: {title}")

    page.close()
    return {"cards": cards, "total": total}

def run() -> None:
    all_products = []
    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True)
        context = browser.new_context(
            user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
        )
        
        for item in TARGET_BRANDS_URLS:
            brand_name = item["name"]
            url = item["url"]
            print(f"Scraping {brand_name} at {url}...")
            res = scrape_listing(url, context, brand_hint=brand_name)
            print(f"  -> Found {res['total']} cards, collected {len(res['cards'])}")
            all_products.extend(res["cards"])
            time.sleep(1.0)
            
        browser.close()
        
    now = datetime.utcnow().isoformat().replace(":","-").replace(".","-")
    out_dir = Path(os.getcwd()) / "output"
    out_dir.mkdir(parents=True, exist_ok=True)
    out_path = out_dir / f"nutribeast_full_{now}.json"
    
    payload = {
        "metadata": {
            "source": "nutribeast.tn",
            "timestamp": now,
            "totalCollected": len(all_products)
        },
        "products": all_products
    }
    
    out_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\nSaved {len(all_products)} products to: {out_path}")

if __name__ == "__main__":
    run()

