"""Apify Actor entrypoint for Shopify & Cross-Border E-Commerce Price & Stock Monitor."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

import httpx
from apify import Actor

from .billing import PPEBillingManager
from .monitor import fetch_fx_rates_to_usd, monitor_single_target, normalize_url

DEFAULT_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (compatible; Apify-Ecommerce-Price-Stock-Monitor/1.0; +https://apify.com/store)"
    ),
    "Accept": "application/json,text/html,application/xhtml+xml;q=0.9,*/*;q=0.8",
}


def build_markdown_digest(rows: list[dict[str, Any]], summary: dict[str, Any]) -> str:
    target_curr = summary["targetCurrency"]
    lines = [
        "# Cross-Border E-Commerce Price & Stock Monitor Digest",
        "",
        f"- **Generated At (UTC)**: `{summary['generatedAtUtc']}`",
        f"- **Stores Monitored**: `{summary['storesMonitored']}`",
        f"- **Total Product / Variant SKUs**: `{summary['totalRows']}`",
        f"- **In-Stock SKUs**: `{summary['inStockCount']}` (`{summary['inStockRatePct']}%`)",
        f"- **Out-of-Stock SKUs**: `{summary['outOfStockCount']}`",
        f"- **Discounted SKUs**: `{summary['discountedCount']}` (Max Discount: `{summary['maxDiscountPct']}%`)",
        f"- **Triggered Alerts**: `{summary['alertRowCount']}`",
        "",
        "## Top Monitored Products & SKU Alerts",
        "",
        f"| Store | Product | Variant | Orig Price | Discount | Price ({target_curr}) | Stock | Alerts |",
        "| --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    for r in rows[:60]:
        orig_p = f"{r['currency']} {r['price']}" if r.get("price") is not None else "N/A"
        disc = f"-{r['discountPct']}%" if (r.get("discountPct") or 0) > 0 else "—"
        norm_p = f"{target_curr} {r['priceNormalized']}" if r.get("priceNormalized") is not None else "N/A"
        stk = "IN_STOCK" if r.get("inStock") else "OUT_OF_STOCK"
        al = ", ".join(r.get("alertFlags") or []) or "—"
        p_title = str(r.get("productTitle") or "")[:42].replace("|", "/")
        v_title = str(r.get("variantTitle") or "")[:24].replace("|", "/")
        lines.append(f"| {r['storeDomain']} | {p_title} | {v_title} | {orig_p} | {disc} | {norm_p} | {stk} | {al} |")
    lines.append("")
    return "\n".join(lines)


async def main() -> None:
    async with Actor:
        billing = PPEBillingManager("ponderable_zeitgeist/ecommerce-shopify-price-stock-monitor")
        actor_input: dict[str, Any] = await Actor.get_input() or {}
        raw_urls = actor_input.get("startUrls") or [
            {"url": "https://tentree.com/products/nimbus-insulated-rain-jacket-meteorite-black"},
            {"url": "https://ugmonk.com"},
        ]
        max_products = max(1, min(250, int(actor_input.get("maxProductsPerStore", 5))))
        expand_variants = bool(actor_input.get("expandVariants", True))
        target_currency = str(actor_input.get("targetCurrency") or "USD").upper().strip()
        discount_thresh = float(actor_input.get("discountAlertThresholdPct", 15))
        target_max_price = float(actor_input.get("targetMaxPriceNormalized", 0))
        only_in_stock = bool(actor_input.get("onlyInStock", False))
        only_discounted = bool(actor_input.get("onlyDiscounted", False))

        proxy_cfg_input = actor_input.get("proxyConfiguration")
        proxy_url: str | None = None
        if isinstance(proxy_cfg_input, dict) and (
            proxy_cfg_input.get("useApifyProxy") or proxy_cfg_input.get("proxyUrls")
        ):
            proxy_cfg = await Actor.create_proxy_configuration(actor_proxy_input=proxy_cfg_input)
            if proxy_cfg:
                proxy_url = await proxy_cfg.new_url()

        client_kwargs: dict[str, Any] = {
            "headers": DEFAULT_HEADERS,
            "follow_redirects": True,
            "timeout": httpx.Timeout(20.0, connect=10.0),
        }
        if proxy_url:
            client_kwargs["proxy"] = proxy_url

        scraped_at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        seen_urls: set[str] = set()
        target_urls: list[str] = []
        for entry in raw_urls:
            u = entry.get("url") if isinstance(entry, dict) else str(entry)
            nu = normalize_url(u or "")
            if nu and nu not in seen_urls:
                seen_urls.add(nu)
                target_urls.append(nu)

        all_rows: list[dict[str, Any]] = []
        async with httpx.AsyncClient(**client_kwargs) as client:
            to_usd_map = await fetch_fx_rates_to_usd(client)
            for idx, tu in enumerate(target_urls, start=1):
                if billing.budget_limit_reached:
                    break
                Actor.log.info(
                    f"[{idx}/{len(target_urls)}] Monitoring storefront/product URL: {tu} (billing={billing.billing_mode})"
                )
                extracted = await monitor_single_target(
                    client=client,
                    raw_url=tu,
                    max_products_per_store=max_products,
                    expand_variants=expand_variants,
                    target_currency=target_currency,
                    to_usd_map=to_usd_map,
                    discount_threshold_pct=discount_thresh,
                    target_max_price_norm=target_max_price,
                    scraped_at=scraped_at,
                )
                for row in extracted:
                    if only_in_stock and not row.get("inStock"):
                        continue
                    if only_discounted and (row.get("discountPct") or 0.0) <= 0.0:
                        continue
                    sid = str(row.get("snapshotId") or len(all_rows))
                    can_cont = await billing.charge_event("sku-variant-monitored", count=1, idempotency_key=f"sku:{sid}")
                    await Actor.push_data(row)
                    all_rows.append(row)
                    if can_cont and row.get("alertFlags"):
                        can_cont = await billing.charge_event(
                            "price-stock-alert-triggered",
                            count=1,
                            idempotency_key=f"alert:{sid}",
                        )
                    if not can_cont:
                        break

        bill_summary = await billing.flush_telemetry()
        stores = sorted({r["storeDomain"] for r in all_rows})
        in_stock_cnt = sum(1 for r in all_rows if r.get("inStock"))
        oos_cnt = len(all_rows) - in_stock_cnt
        disc_cnt = sum(1 for r in all_rows if (r.get("discountPct") or 0.0) > 0.0)
        max_disc = max([float(r.get("discountPct") or 0.0) for r in all_rows], default=0.0)
        alert_rows = [r for r in all_rows if r.get("alertFlags")]

        summary = {
            "generatedAtUtc": scraped_at,
            "targetCurrency": target_currency,
            "storesMonitored": len(stores),
            "storeDomains": stores,
            "totalRows": len(all_rows),
            "inStockCount": in_stock_cnt,
            "outOfStockCount": oos_cnt,
            "inStockRatePct": round(100.0 * in_stock_cnt / max(len(all_rows), 1), 2),
            "discountedCount": disc_cnt,
            "maxDiscountPct": round(max_disc, 2),
            "alertRowCount": len(alert_rows),
            "billing": bill_summary,
            "triggeredAlertsSample": [
                {
                    "storeDomain": r["storeDomain"],
                    "productTitle": r["productTitle"],
                    "variantTitle": r["variantTitle"],
                    "priceNormalized": r["priceNormalized"],
                    "normalizedCurrency": r["normalizedCurrency"],
                    "discountPct": r["discountPct"],
                    "inStock": r["inStock"],
                    "alertFlags": r["alertFlags"],
                    "productUrl": r["productUrl"],
                }
                for r in alert_rows[:30]
            ],
        }

        md_report = build_markdown_digest(all_rows, summary)
        await Actor.set_value("ALERT_SUMMARY.json", summary)
        await Actor.set_value("PRICE_STOCK_REPORT.md", md_report, content_type="text/markdown; charset=utf-8")
        Actor.log.info(
            f"Completed monitoring {len(stores)} stores -> {len(all_rows)} SKU rows "
            f"({len(alert_rows)} alerts triggered) [{bill_summary['billingMode']}]."
        )
