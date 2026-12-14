"""Core multi-engine product, variant, price, FX & stock monitor."""

from __future__ import annotations

import hashlib
import json
import re
from typing import Any
from urllib.parse import urljoin, urlparse

import httpx
from bs4 import BeautifulSoup

# Deterministic USD conversion baseline (1 unit of currency -> USD), refreshed live when open.er-api.com is reachable
FALLBACK_TO_USD: dict[str, float] = {
    "USD": 1.0,
    "EUR": 1.085,
    "GBP": 1.275,
    "CAD": 0.725,
    "AUD": 0.655,
    "SGD": 0.745,
    "JPY": 0.0066,
    "CNY": 0.138,
    "RMB": 0.138,
    "HKD": 0.128,
    "CHF": 1.135,
    "SEK": 0.095,
    "NOK": 0.092,
    "DKK": 0.145,
    "NZD": 0.605,
    "MXN": 0.052,
    "BRL": 0.175,
    "INR": 0.0119,
    "KRW": 0.00072,
    "AED": 0.2723,
}

CURRENCY_SYMBOLS: dict[str, str] = {
    "$": "USD",
    "US$": "USD",
    "€": "EUR",
    "£": "GBP",
    "¥": "JPY",
    "CA$": "CAD",
    "A$": "AUD",
    "S$": "SGD",
    "HK$": "HKD",
}


def normalize_url(raw_url: str) -> str:
    u = (raw_url or "").strip()
    if not u:
        return ""
    if not u.startswith(("http://", "https://")):
        u = "https://" + u
    parsed = urlparse(u)
    if not parsed.netloc:
        return ""
    clean_path = re.sub(r"/+$", "", parsed.path) or ""
    return f"{parsed.scheme}://{parsed.netloc}{clean_path}"


def make_snapshot_id(store_domain: str, product_id: str, variant_id: str) -> str:
    raw = f"{store_domain.lower()}|{product_id}|{variant_id}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]


def parse_float(val: Any) -> float | None:
    if val is None or isinstance(val, bool):
        return None
    if isinstance(val, (int, float)):
        return round(float(val), 4)
    s = str(val).strip()
    if not s:
        return None
    # Strip currency symbols & spaces; handle European vs US decimal separators
    cleaned = re.sub(r"[^\d,.\-]", "", s)
    if not cleaned:
        return None
    if "," in cleaned and "." in cleaned:
        if cleaned.rfind(",") > cleaned.rfind("."):
            cleaned = cleaned.replace(".", "").replace(",", ".")
        else:
            cleaned = cleaned.replace(",", "")
    elif "," in cleaned and "." not in cleaned:
        parts = cleaned.split(",")
        if len(parts[-1]) == 2:
            cleaned = cleaned.replace(",", ".")
        else:
            cleaned = cleaned.replace(",", "")
    try:
        return round(float(cleaned), 4)
    except ValueError:
        return None


async def fetch_fx_rates_to_usd(client: httpx.AsyncClient) -> dict[str, float]:
    rates = dict(FALLBACK_TO_USD)
    try:
        resp = await client.get("https://open.er-api.com/v6/latest/USD", timeout=5.0)
        if resp.status_code == 200:
            data = resp.json()
            usd_per_unit = data.get("rates") or {}
            for code, per_usd in usd_per_unit.items():
                if isinstance(per_usd, (int, float)) and per_usd > 0:
                    rates[code.upper()] = 1.0 / float(per_usd)
    except Exception:
        pass
    return rates


def convert_currency(amount: float | None, from_curr: str, to_curr: str, to_usd_map: dict[str, float]) -> float | None:
    if amount is None:
        return None
    fc = (from_curr or "USD").upper().strip()
    tc = (to_curr or "USD").upper().strip()
    if fc == tc:
        return round(amount, 2)
    usd_val = amount * to_usd_map.get(fc, 1.0)
    tc_to_usd = to_usd_map.get(tc, 1.0)
    if tc_to_usd <= 0:
        return round(usd_val, 2)
    return round(usd_val / tc_to_usd, 2)


def compute_discount_pct(price: float | None, compare_at: float | None) -> float:
    if price is None or compare_at is None or compare_at <= 0 or compare_at <= price:
        return 0.0
    return round(100.0 * (compare_at - price) / compare_at, 2)


def build_alert_flags(
    in_stock: bool,
    discount_pct: float,
    price_norm: float | None,
    partial_variant_oos: bool,
    discount_threshold_pct: float,
    target_max_price_norm: float,
) -> list[str]:
    flags: list[str] = []
    if not in_stock:
        flags.append("OUT_OF_STOCK")
    elif partial_variant_oos:
        flags.append("PARTIAL_VARIANT_STOCKOUT")
    if discount_pct >= discount_threshold_pct and discount_threshold_pct > 0:
        flags.append(f"DISCOUNT_{int(discount_threshold_pct)}PCT_PLUS")
    if target_max_price_norm > 0 and price_norm is not None and price_norm <= target_max_price_norm:
        flags.append("PRICE_BELOW_TARGET")
    return flags


def detect_store_currency_from_html(html_text: str) -> str:
    m = re.search(r'Shopify\.currency\s*=\s*\{\s*"active"\s*:\s*"([A-Z]{3})"', html_text)
    if m:
        return m.group(1).upper()
    m2 = re.search(r'"currencyCode"\s*:\s*"([A-Z]{3})"', html_text)
    if m2:
        return m2.group(1).upper()
    m3 = re.search(r'property=["\'](?:og|product):price:currency["\'][^>]*content=["\']([A-Z]{3})["\']', html_text, re.I)
    if m3:
        return m3.group(1).upper()
    return "USD"


def parse_shopify_product_obj(
    prod: dict[str, Any],
    origin: str,
    store_domain: str,
    currency: str,
    target_currency: str,
    to_usd_map: dict[str, float],
    expand_variants: bool,
    discount_threshold_pct: float,
    target_max_price_norm: float,
    scraped_at: str,
) -> list[dict[str, Any]]:
    handle = str(prod.get("handle") or "")
    prod_id = str(prod.get("id") or handle or prod.get("title") or "item")
    prod_title = str(prod.get("title") or "").strip()
    brand = str(prod.get("vendor") or store_domain).strip()
    prod_type = str(prod.get("product_type") or "").strip()
    raw_tags = prod.get("tags") or []
    if isinstance(raw_tags, str):
        tags = [t.strip() for t in raw_tags.split(",") if t.strip()]
    else:
        tags = [str(t).strip() for t in raw_tags if str(t).strip()]

    images = prod.get("images") or []
    first_img = ""
    if images and isinstance(images[0], dict):
        first_img = str(images[0].get("src") or "")
    elif isinstance(prod.get("featured_image"), str):
        first_img = str(prod.get("featured_image") or "")
    if first_img.startswith("//"):
        first_img = "https:" + first_img

    prod_url = f"{origin}/products/{handle}" if handle else origin
    variants = prod.get("variants") or []
    if not variants:
        return []

    def _var_avail(v: dict[str, Any]) -> bool:
        if "available" in v and v["available"] is not None:
            return bool(v["available"])
        inv_qty = v.get("inventory_quantity")
        if isinstance(inv_qty, int):
            return inv_qty > 0
        return True

    avail_flags = [_var_avail(v) for v in variants]
    partial_oos = any(avail_flags) and not all(avail_flags)

    rows: list[dict[str, Any]] = []
    target_variants = variants if expand_variants else [variants[0]]

    for idx, v in enumerate(target_variants):
        vid = str(v.get("id") or idx)
        v_title = str(v.get("title") or "Default").strip()
        if not expand_variants and len(variants) > 1:
            v_title = f"Summary ({sum(avail_flags)}/{len(variants)} variants in stock)"

        raw_price = parse_float(v.get("price"))
        raw_compare = parse_float(v.get("compare_at_price"))
        # Note: Shopify /products/<handle>.js uses integer cents while /products.json uses decimal strings!
        if isinstance(v.get("price"), int) and not isinstance(v.get("price"), bool):
            raw_price = round(float(v["price"]) / 100.0, 2)
        if isinstance(v.get("compare_at_price"), int) and not isinstance(v.get("compare_at_price"), bool):
            raw_compare = round(float(v["compare_at_price"]) / 100.0, 2)

        in_stock = _var_avail(v) if expand_variants else any(avail_flags)
        inv_qty = v.get("inventory_quantity") if isinstance(v.get("inventory_quantity"), int) else None
        disc_pct = compute_discount_pct(raw_price, raw_compare)
        price_norm = convert_currency(raw_price, currency, target_currency, to_usd_map)
        compare_norm = convert_currency(raw_compare, currency, target_currency, to_usd_map)

        alerts = build_alert_flags(
            in_stock=in_stock,
            discount_pct=disc_pct,
            price_norm=price_norm,
            partial_variant_oos=partial_oos,
            discount_threshold_pct=discount_threshold_pct,
            target_max_price_norm=target_max_price_norm,
        )

        v_url = f"{prod_url}?variant={vid}" if (expand_variants and vid and vid != "0" and len(variants) > 1) else prod_url
        rows.append({
            "snapshotId": make_snapshot_id(store_domain, prod_id, vid if expand_variants else "all"),
            "scrapedAt": scraped_at,
            "platform": "shopify",
            "storeDomain": store_domain,
            "brand": brand,
            "productId": prod_id,
            "productTitle": prod_title,
            "productType": prod_type,
            "variantId": vid,
            "variantTitle": v_title,
            "sku": str(v.get("sku") or "").strip(),
            "barcode": str(v.get("barcode") or "").strip(),
            "currency": currency,
            "price": raw_price,
            "compareAtPrice": raw_compare,
            "discountPct": disc_pct,
            "normalizedCurrency": target_currency,
            "priceNormalized": price_norm,
            "compareAtNormalized": compare_norm,
            "inStock": in_stock,
            "totalVariants": len(variants),
            "availableVariants": sum(avail_flags),
            "inventoryQuantity": inv_qty,
            "alertFlags": alerts,
            "tags": tags[:15],
            "imageUrl": first_img,
            "productUrl": v_url,
        })
    return rows


def _iter_jsonld_nodes(obj: Any) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    if isinstance(obj, dict):
        out.append(obj)
        if "@graph" in obj and isinstance(obj["@graph"], list):
            for item in obj["@graph"]:
                out.extend(_iter_jsonld_nodes(item))
        if "hasVariant" in obj and isinstance(obj["hasVariant"], list):
            for item in obj["hasVariant"]:
                out.extend(_iter_jsonld_nodes(item))
    elif isinstance(obj, list):
        for item in obj:
            out.extend(_iter_jsonld_nodes(item))
    return out


def extract_generic_ecommerce_html(
    html_text: str,
    page_url: str,
    target_currency: str,
    to_usd_map: dict[str, float],
    expand_variants: bool,
    discount_threshold_pct: float,
    target_max_price_norm: float,
    scraped_at: str,
) -> list[dict[str, Any]]:
    parsed = urlparse(page_url)
    store_domain = parsed.netloc.lower()
    soup = BeautifulSoup(html_text, "html.parser")

    # Detect platform hint
    html_low = html_text.lower()
    platform = "generic_ecommerce"
    if "cdn.shopify.com" in html_low or "shopify.theme" in html_low:
        platform = "shopify_html"
    elif "woocommerce" in html_low or "wp-content/plugins/woocommerce" in html_low:
        platform = "woocommerce"
    elif "magento" in html_low or "mage/cookies" in html_low:
        platform = "magento"
    elif "bigcommerce" in html_low:
        platform = "bigcommerce"
    elif "shoplazza" in html_low:
        platform = "shoplazza"

    default_curr = detect_store_currency_from_html(html_text)
    rows: list[dict[str, Any]] = []

    # 1. Try Schema.org JSON-LD Product / ProductGroup / Offer
    product_nodes: list[dict[str, Any]] = []
    for script in soup.find_all("script", attrs={"type": re.compile(r"ld\+json", re.I)}):
        raw_txt = (script.string or script.get_text() or "").strip()
        if not raw_txt:
            continue
        try:
            parsed_json = json.loads(raw_txt)
        except Exception:
            continue
        for node in _iter_jsonld_nodes(parsed_json):
            ntype = node.get("@type")
            types = [str(t).lower() for t in (ntype if isinstance(ntype, list) else [ntype]) if t]
            if any(t in ("product", "productgroup") for t in types):
                product_nodes.append(node)

    for p_idx, pnode in enumerate(product_nodes):
        p_title = str(pnode.get("name") or "").strip()
        brand_obj = pnode.get("brand")
        if isinstance(brand_obj, dict):
            brand = str(brand_obj.get("name") or store_domain).strip()
        elif isinstance(brand_obj, str):
            brand = brand_obj.strip()
        else:
            brand = store_domain

        p_sku = str(pnode.get("sku") or pnode.get("mpn") or pnode.get("productID") or f"ld-{p_idx}").strip()
        img_field = pnode.get("image")
        if isinstance(img_field, list) and img_field:
            img_url = str(img_field[0].get("url") if isinstance(img_field[0], dict) else img_field[0])
        elif isinstance(img_field, dict):
            img_url = str(img_field.get("url") or "")
        else:
            img_url = str(img_field or "")

        offers_raw = pnode.get("offers")
        offers_list: list[dict[str, Any]] = []
        if isinstance(offers_raw, dict):
            if str(offers_raw.get("@type", "")).lower() == "aggregateoffer" and isinstance(offers_raw.get("offers"), list):
                offers_list = [o for o in offers_raw["offers"] if isinstance(o, dict)]
            else:
                offers_list = [offers_raw]
        elif isinstance(offers_raw, list):
            offers_list = [o for o in offers_raw if isinstance(o, dict)]

        if not offers_list:
            continue

        def _offer_instock(o: dict[str, Any]) -> bool:
            av = str(o.get("availability") or "").lower()
            if any(k in av for k in ("outofstock", "soldout", "discontinued")):
                return False
            return True

        avail_vec = [_offer_instock(o) for o in offers_list]
        partial_oos = any(avail_vec) and not all(avail_vec)
        use_offers = offers_list if expand_variants else [offers_list[0]]

        for o_idx, off in enumerate(use_offers):
            curr = str(off.get("priceCurrency") or default_curr or "USD").upper()[:3]
            price_val = parse_float(off.get("price") or off.get("lowPrice"))
            high_val = parse_float(off.get("highPrice"))
            compare_val = high_val if (high_val and price_val and high_val > price_val) else None
            in_stock = _offer_instock(off) if expand_variants else any(avail_vec)
            v_sku = str(off.get("sku") or p_sku).strip()
            v_name = str(off.get("name") or ("Default" if len(offers_list) == 1 else f"Offer #{o_idx + 1}")).strip()
            v_url = urljoin(page_url, str(off.get("url") or page_url))
            disc_pct = compute_discount_pct(price_val, compare_val)
            price_norm = convert_currency(price_val, curr, target_currency, to_usd_map)

            alerts = build_alert_flags(
                in_stock=in_stock,
                discount_pct=disc_pct,
                price_norm=price_norm,
                partial_variant_oos=partial_oos,
                discount_threshold_pct=discount_threshold_pct,
                target_max_price_norm=target_max_price_norm,
            )

            rows.append({
                "snapshotId": make_snapshot_id(store_domain, p_sku, f"{v_sku}-{o_idx}"),
                "scrapedAt": scraped_at,
                "platform": platform,
                "storeDomain": store_domain,
                "brand": brand,
                "productId": p_sku,
                "productTitle": p_title,
                "productType": str(pnode.get("category") or ""),
                "variantId": f"{v_sku}-{o_idx}",
                "variantTitle": v_name,
                "sku": v_sku,
                "barcode": str(pnode.get("gtin13") or pnode.get("gtin") or ""),
                "currency": curr,
                "price": price_val,
                "compareAtPrice": compare_val,
                "discountPct": disc_pct,
                "normalizedCurrency": target_currency,
                "priceNormalized": price_norm,
                "compareAtNormalized": convert_currency(compare_val, curr, target_currency, to_usd_map),
                "inStock": in_stock,
                "totalVariants": len(offers_list),
                "availableVariants": sum(avail_vec),
                "inventoryQuantity": None,
                "alertFlags": alerts,
                "tags": [],
                "imageUrl": img_url,
                "productUrl": v_url,
            })

    if rows:
        return rows

    # 2. Fallback: OpenGraph / Meta tags + DOM heuristic price detection
    def _meta(prop_names: tuple[str, ...]) -> str:
        for pn in prop_names:
            tag = soup.find("meta", attrs={"property": pn}) or soup.find("meta", attrs={"name": pn})
            if tag and tag.get("content"):
                return str(tag["content"]).strip()
        return ""

    title = _meta(("og:title", "twitter:title")) or (soup.title.get_text(strip=True) if soup.title else "")
    price_str = _meta(("product:price:amount", "og:price:amount"))
    curr_str = (_meta(("product:price:currency", "og:price:currency")) or default_curr or "USD").upper()[:3]
    avail_str = _meta(("product:availability", "og:availability")).lower()
    img_str = _meta(("og:image", "twitter:image"))

    price_val = parse_float(price_str)
    if price_val is None:
        # Regex scan visible price elements
        price_el = soup.select_one('[class*="price"], [id*="price"], [itemprop="price"]')
        if price_el:
            txt = price_el.get("content") or price_el.get_text(" ", strip=True)
            for sym, c_code in CURRENCY_SYMBOLS.items():
                if sym in str(txt):
                    curr_str = c_code
                    break
            m_p = re.search(r"(\d[\d,.]*)", str(txt))
            if m_p:
                price_val = parse_float(m_p.group(1))

    if title and price_val is not None:
        in_stock = not any(k in avail_str for k in ("oos", "out of stock", "outofstock", "sold out"))
        price_norm = convert_currency(price_val, curr_str, target_currency, to_usd_map)
        alerts = build_alert_flags(
            in_stock=in_stock,
            discount_pct=0.0,
            price_norm=price_norm,
            partial_variant_oos=False,
            discount_threshold_pct=discount_threshold_pct,
            target_max_price_norm=target_max_price_norm,
        )
        rows.append({
            "snapshotId": make_snapshot_id(store_domain, page_url, "meta-0"),
            "scrapedAt": scraped_at,
            "platform": platform,
            "storeDomain": store_domain,
            "brand": store_domain,
            "productId": hashlib.md5(page_url.encode("utf-8")).hexdigest()[:10],
            "productTitle": title,
            "productType": "",
            "variantId": "default",
            "variantTitle": "Default",
            "sku": "",
            "barcode": "",
            "currency": curr_str,
            "price": price_val,
            "compareAtPrice": None,
            "discountPct": 0.0,
            "normalizedCurrency": target_currency,
            "priceNormalized": price_norm,
            "compareAtNormalized": None,
            "inStock": in_stock,
            "totalVariants": 1,
            "availableVariants": 1 if in_stock else 0,
            "inventoryQuantity": None,
            "alertFlags": alerts,
            "tags": [],
            "imageUrl": img_str,
            "productUrl": page_url,
        })
    return rows


async def monitor_single_target(
    client: httpx.AsyncClient,
    raw_url: str,
    max_products_per_store: int,
    expand_variants: bool,
    target_currency: str,
    to_usd_map: dict[str, float],
    discount_threshold_pct: float,
    target_max_price_norm: float,
    scraped_at: str,
) -> list[dict[str, Any]]:
    norm = normalize_url(raw_url)
    if not norm:
        return []

    parsed = urlparse(norm)
    origin = f"{parsed.scheme}://{parsed.netloc}"
    store_domain = parsed.netloc.lower()
    path = parsed.path

    # Detect store active currency once from homepage or product HTML if Shopify JSON omits currency
    store_currency = "USD"
    if store_domain.endswith(".co.uk") or store_domain.endswith(".uk"):
        store_currency = "GBP"
    elif store_domain.endswith(".eu") or store_domain.endswith(".de") or store_domain.endswith(".fr"):
        store_currency = "EUR"
    elif store_domain.endswith(".ca"):
        store_currency = "CAD"
    elif store_domain.endswith(".com.au"):
        store_currency = "AUD"
    elif store_domain.endswith(".jp"):
        store_currency = "JPY"
    elif store_domain.endswith(".sg"):
        store_currency = "SGD"

    # Case 1: Shopify single product URL (/products/<handle>)
    m_prod = re.search(r"/products/([^/?#]+)", path)
    if m_prod:
        handle = re.sub(r"\.(json|js|html)$", "", m_prod.group(1))
        js_url = f"{origin}/products/{handle}.js"
        json_url = f"{origin}/products/{handle}.json"
        for api_u in (json_url, js_url):
            try:
                r = await client.get(api_u)
                if r.status_code == 200 and "json" in r.headers.get("content-type", "").lower() or (
                    r.status_code == 200 and r.text.lstrip().startswith("{")
                ):
                    payload = r.json()
                    prod_obj = payload.get("product") if isinstance(payload, dict) and "product" in payload else payload
                    if isinstance(prod_obj, dict) and prod_obj.get("variants"):
                        return parse_shopify_product_obj(
                            prod=prod_obj,
                            origin=origin,
                            store_domain=store_domain,
                            currency=store_currency,
                            target_currency=target_currency,
                            to_usd_map=to_usd_map,
                            expand_variants=expand_variants,
                            discount_threshold_pct=discount_threshold_pct,
                            target_max_price_norm=target_max_price_norm,
                            scraped_at=scraped_at,
                        )
            except Exception:
                pass

    # Case 2: Direct /products.json, /collections/<slug>, or Store root domain -> probe Shopify catalog endpoint!
    catalog_api_url: str | None = None
    m_col = re.search(r"/collections/([^/?#]+)", path)
    if path.endswith("/products.json"):
        catalog_api_url = f"{norm}?limit={max_products_per_store}"
    elif m_col:
        col_slug = m_col.group(1)
        catalog_api_url = f"{origin}/collections/{col_slug}/products.json?limit={max_products_per_store}"
    elif path in ("", "/"):
        catalog_api_url = f"{origin}/products.json?limit={max_products_per_store}"

    if catalog_api_url:
        try:
            r_cat = await client.get(catalog_api_url)
            if r_cat.status_code == 200 and r_cat.text.lstrip().startswith("{"):
                cat_json = r_cat.json()
                prods = cat_json.get("products") if isinstance(cat_json, dict) else None
                if isinstance(prods, list) and prods:
                    out_rows: list[dict[str, Any]] = []
                    for p_obj in prods[:max_products_per_store]:
                        out_rows.extend(
                            parse_shopify_product_obj(
                                prod=p_obj,
                                origin=origin,
                                store_domain=store_domain,
                                currency=store_currency,
                                target_currency=target_currency,
                                to_usd_map=to_usd_map,
                                expand_variants=expand_variants,
                                discount_threshold_pct=discount_threshold_pct,
                                target_max_price_norm=target_max_price_norm,
                                scraped_at=scraped_at,
                            )
                        )
                    if out_rows:
                        return out_rows
        except Exception:
            pass

    # Case 3: Generic HTML E-Commerce Extraction (JSON-LD Product / Offer + OpenGraph + DOM fallback)
    try:
        r_html = await client.get(norm)
        if r_html.status_code == 200 and r_html.text:
            return extract_generic_ecommerce_html(
                html_text=r_html.text,
                page_url=str(r_html.url),
                target_currency=target_currency,
                to_usd_map=to_usd_map,
                expand_variants=expand_variants,
                discount_threshold_pct=discount_threshold_pct,
                target_max_price_norm=target_max_price_norm,
                scraped_at=scraped_at,
            )
    except Exception:
        pass

    return []
