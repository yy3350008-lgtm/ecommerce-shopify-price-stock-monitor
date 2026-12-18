# Shopify Price, Stock & Product Variant Scraper

Extract **Shopify & global DTC product prices, size/color SKU stock availability, discount percentages, 18-currency USD FX prices, and webhook-ready markdown/restock alerts** at **$0.80 per 1,000 SKUs** — using pure async HTTP (`128–256 MB` RAM, **zero headless browser overhead**, up to 12x faster than Puppeteer/Playwright scrapers).

> **Free Tier & Zero-Key Local CLI**: Apify's **$5.00/mo free Starter credit** monitors **6,250 Shopify SKU variants/month** (the prefilled 1-Click test costs **~$0.02**). Testing one Shopify store inside Claude Code or Cursor? Run `uvx shopify-price-ai-seo-mcp` (`v0.3.1` on Official MCP Registry) with zero API key, then schedule multi-store alerts here.

> **Zero-Config 1-Click Test**: Click **Start** with the default input to extract live multi-variant SKU pricing, inventory flags, and `PRICE_STOCK_REPORT.md` in under 5 seconds.

## Real Output Sample (Dataset Row + Preview Table)

| Store | Product | Variant | SKU | Original | Sale Price | Discount | USD Normalized | In Stock | Alert Flags |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| `tentree.com` | Nimbus Insulated Rain Jacket | Meteorite Black / M | `TT-NIM-BLK-M` | `$228.00 CAD` | `$159.60 CAD` | `30.0%` | `$114.91 USD` | `true` | `DISCOUNT_THRESHOLD_HIT` |
| `tentree.com` | Nimbus Insulated Rain Jacket | Meteorite Black / XL | `TT-NIM-BLK-XL` | `$228.00 CAD` | `$159.60 CAD` | `30.0%` | `$114.91 USD` | `false` | `DISCOUNT_THRESHOLD_HIT, OUT_OF_STOCK` |

```json
{
  "storeDomain": "tentree.com",
  "platform": "shopify",
  "productUrl": "https://tentree.com/products/nimbus-insulated-rain-jacket-meteorite-black",
  "productId": "7819204198570",
  "productTitle": "Nimbus Insulated Rain Jacket",
  "brand": "tentree",
  "productType": "Outerwear",
  "variantId": "43198710251690",
  "variantTitle": "Meteorite Black / M",
  "sku": "TT-NIM-BLK-M",
  "price": 159.6,
  "compareAtPrice": 228.0,
  "discountPct": 30.0,
  "currency": "CAD",
  "normalizedCurrency": "USD",
  "priceNormalized": 114.91,
  "inStock": true,
  "inventoryQuantity": 14,
  "alertFlags": ["DISCOUNT_THRESHOLD_HIT"],
  "imageUrl": "https://cdn.shopify.com/s/files/1/2404/6643/files/nimbus-jacket.jpg",
  "scrapedAt": "2026-12-17T00:00:00Z"
}
```

Every run also saves two ready-to-send artifacts in Apify Key-Value Store:
- **`PRICE_STOCK_REPORT.md`** — Executive Markdown digest ready for Slack, Discord, Email, or LLM/RAG agents.
- **`ALERT_SUMMARY.json`** — Structured webhook payload listing store stockout rates, deepest markdowns, and triggered SKU alerts for n8n / Make / Zapier.

## Key Capabilities

1. **Native Shopify Storefront JSON Engine (Product, Collection & Full-Store Auto-Discovery)**
   - Paste any Shopify product URL (`/products/<handle>`), collection URL (`/collections/<slug>`), or bare store domain (`https://ugmonk.com`) to extract every size/color/material SKU variant without rendering JavaScript.
2. **Universal Global DTC Fallback (Schema.org JSON-LD + OpenGraph Product Meta)**
   - Works out-of-the-box on **WooCommerce, Magento, BigCommerce, Shoplazza, Squarespace, and custom DTC storefronts** via `Product`, `ProductGroup`, `Offer`, and `AggregateOffer` structured data.
3. **18-Currency Cross-Border FX Normalization**
   - Normalizes `USD`, `EUR`, `GBP`, `CAD`, `AUD`, `SGD`, `JPY`, `CNY`, `HKD`, `KRW`, `CHF`, `SEK`, `NZD`, `MXN`, `BRL`, `INR`, and `AED` into `USD` (or any target currency).
4. **Actionable Repricing, Dropshipping & MAP Compliance Alerts**
   - Flags `DISCOUNT_THRESHOLD_HIT`, `PRICE_BELOW_TARGET` (MAP violations), `OUT_OF_STOCK`, and `PARTIAL_VARIANT_STOCKOUT`.

## Example Input

```json
{
  "startUrls": [
    { "url": "https://tentree.com/products/nimbus-insulated-rain-jacket-meteorite-black" },
    { "url": "https://ugmonk.com" }
  ],
  "maxProductsPerStore": 5,
  "expandVariants": true,
  "normalizedCurrency": "USD",
  "discountAlertThresholdPct": 15,
  "targetMaxPriceNormalized": 0,
  "onlyInStock": false,
  "onlyDiscounted": false
}
```

## Transparent Pay-Per-Event (PPE) Pricing

| Event | Unit Price | Per 1,000 Units | When Charged |
| :--- | :--- | :--- | :--- |
| `sku-variant-monitored` | `$0.0008` | `$0.80` | Per extracted product / size-color SKU variant with live price, stock & USD FX |
| `price-stock-alert-triggered` | `$0.001` | `$1.00` | Charged **only** when a configured discount, MAP target-price, or stockout alert triggers |

## Quick Start: Python SDK & Apify MCP Server

```python
from apify_client import ApifyClient

client = ApifyClient("YOUR_APIFY_API_TOKEN")
run = client.actor("ponderable_zeitgeist/ecommerce-shopify-price-stock-monitor").call(run_input={
    "startUrls": [{"url": "https://allbirds.com/products/mens-tree-runners"}],
    "normalizedCurrency": "USD",
    "discountAlertThresholdPct": 10,
})
for item in client.dataset(run["defaultDatasetId"]).iterate_items():
    print(item["productTitle"], item["variantTitle"], item["priceNormalized"], item["inStock"])
```

Connect directly to **Claude Desktop, Cursor, Windsurf, or n8n** via Apify MCP (`https://mcp.apify.com/sse?actors=ponderable_zeitgeist/ecommerce-shopify-price-stock-monitor`).

### 1-Command Claude Code CLI Setup
```bash
claude mcp add --transport sse apify-ecommerce-shopify-price-stock-monitor "https://mcp.apify.com/sse?actors=ponderable_zeitgeist/ecommerce-shopify-price-stock-monitor" --header "Authorization: Bearer YOUR_APIFY_API_TOKEN"
```
