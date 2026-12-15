# Shopify & Cross-Border E-Commerce Price, Stock & Variant Monitor

Ultra-fast, **zero-browser** cross-border e-commerce & Shopify competitor price, SKU variant inventory, discount percentage, and restock alert monitor built for **Amazon/Shopify/TikTok Shop sellers, dropshippers, MAP compliance teams, and AI Pricing / MCP Agents**.

Runs in **128–256 MB RAM** via pure async HTTP (`httpx`)—up to **12x cheaper and faster** than headless browser scrapers.

## Key Capabilities

1. **Native Shopify Storefront JSON Engine (Product, Collection & Full-Store Auto-Discovery)**
   - Automatically detects Shopify product URLs (`/products/<handle>`), collection URLs (`/collections/<slug>`), and root store domains, extracting complete variant-level JSON (`/products/<handle>.json`, `/products.json`) without rendering JavaScript.
   - Captures every size/color/material variant (`variantId`, `variantTitle`, `sku`, `barcode`, `price`, `compareAtPrice`, `discountPct`, `inStock`, `inventoryQuantity`, `brand`, `productType`, `tags`, `imageUrl`).
2. **Universal Global Storefront Fallback (Schema.org JSON-LD + OpenGraph Product Meta)**
   - Seamlessly monitors **WooCommerce, Magento, BigCommerce, Shoplazza, Squarespace, and custom global DTC storefronts** via `Product`, `ProductGroup`, `Offer`, and `AggregateOffer` structured data plus OpenGraph `product:price:amount` / `og:availability` tags.
3. **Cross-Border Multi-Currency FX Normalization**
   - Converts `18+` international storefront currencies (`USD`, `EUR`, `GBP`, `CAD`, `AUD`, `SGD`, `JPY`, `CNY`, `HKD`, `KRW`, `CHF`, `SEK`, `NZD`, `MXN`, `BRL`, `INR`, `AED`) into your chosen `targetCurrency` (default `USD`) using live open FX rates with deterministic offline fallback.
4. **Automated Price-Drop, Markdown & Stockout Alert Signals**
   - Emits machine-actionable `alertFlags` (`DISCOUNT_THRESHOLD_HIT`, `PRICE_BELOW_TARGET`, `OUT_OF_STOCK`, `PARTIAL_VARIANT_STOCKOUT`) on every row.
   - Generates two ready-to-consume Key-Value Store artifacts on every run:
     - `PRICE_STOCK_REPORT.md` — clean executive Markdown digest for Slack, Discord, Feishu, Email, or LLM/RAG agents.
     - `ALERT_SUMMARY.json` — structured webhook payload with store-level stockout rates, deepest markdowns, and triggered SKU alerts.

## Example Input

```json
{
  "startUrls": [
    { "url": "https://tentree.com/products/nimbus-insulated-rain-jacket-meteorite-black" },
    { "url": "https://ugmonk.com" }
  ],
  "maxProductsPerStore": 5,
  "expandVariants": true,
  "targetCurrency": "USD",
  "discountAlertThresholdPct": 15,
  "targetMaxPriceNormalized": 0,
  "onlyInStock": false,
  "onlyDiscounted": false
}
```

## Typical Automation Workflows

- **Competitor Dynamic Repricing**: Schedule hourly/daily runs in Apify and trigger a Make / Zapier / n8n webhook on `ALERT_SUMMARY.json` whenever a competitor drops price by 15%+ or runs out of popular sizes.
- **Dropshipping & Cross-Border Arbitrage**: Monitor upstream Shopify/DTC supplier inventory (`inStock`, `PARTIAL_VARIANT_STOCKOUT`) before ad spend is wasted on out-of-stock SKUs.
- **MAP (Minimum Advertised Price) Enforcement**: Set `targetMaxPriceNormalized` to your brand's MAP floor to flag unauthorized retailer discounting automatically.

## Transparent Pay-Per-Event (PPE) Pricing

| Event | Unit Price | Per 1,000 Units | When Charged |
| --- | --- | --- | --- |
| `sku-variant-monitored` | `$0.0008` | `$0.80` | Per monitored product / size-color SKU variant with live price, discount & USD FX |
| `price-stock-alert-triggered` | `$0.001` | `$1.00` | Charged **only** when an actionable discount, target-price, or stockout alert triggers |

Every run writes `BILLING_TELEMETRY.json` to Key-Value Store and strictly honors your Apify `Maximum cost per run` budget cap.

## Quick Start: API & MCP Agent Integration

### 1. Call via Python (`apify-client`)
```python
from apify_client import ApifyClient

client = ApifyClient("YOUR_APIFY_API_TOKEN")
run = client.actor("ponderable_zeitgeist/ecommerce-shopify-price-stock-monitor").call(run_input={
  "startUrls": [
    {
      "url": "https://allbirds.com/products/mens-tree-runners"
    }
  ],
  "targetCurrency": "USD",
  "discountAlertThresholdPct": 10
})

for item in client.dataset(run["defaultDatasetId"]).iterate_items():
    print(item)
```

### 2. Connect directly to Claude Desktop, Cursor, or Windsurf via Apify MCP
Every input field is strictly typed for zero-hallucination AI Agent tool calling via `https://mcp.apify.com`:
```json
{
  "mcpServers": {
    "apify-ecommerce-shopify-price-stock-monitor": {
      "url": "https://mcp.apify.com/sse?actors=ponderable_zeitgeist/ecommerce-shopify-price-stock-monitor",
      "headers": {
        "Authorization": "Bearer YOUR_APIFY_API_TOKEN"
      }
    }
  }
}
```

### 3. Scheduled Automation & Custom Enterprise Pipelines
- **n8n / Make / Zapier Webhooks**: Pair with Apify Schedules to push structured JSON alerts directly into Slack, HubSpot, Salesforce, Clay, or Airtable.
- **Search Tags**: Shopify product scraper, e-commerce price & stock availability monitor, SKU size/color variant inventory tracker, competitor price drop & restock webhook API.

