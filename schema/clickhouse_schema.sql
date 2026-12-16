-- MarginPact AI: ClickHouse Analytics & Telemetry Schema
CREATE TABLE IF NOT EXISTS operational_telemetry (
    tenant_id       UUID,
    event_id        String,
    source_system   LowCardinality(String),
    event_type      LowCardinality(String),
    vendor_norm_id  UUID,
    sku_or_service  String,
    quantity        Decimal(18, 4),
    unit_price      Decimal(18, 4),
    total_amount    Decimal(18, 2),
    currency        FixedString(3),
    event_ts        DateTime64(3)
) ENGINE = MergeTree()
PARTITION BY toYYYYMM(event_ts)
ORDER BY (tenant_id, source_system, vendor_norm_id, event_ts);

CREATE MATERIALIZED VIEW IF NOT EXISTS mv_monthly_vendor_spend
ENGINE = SummingMergeTree()
PARTITION BY toYYYYMM(month_start)
ORDER BY (tenant_id, vendor_norm_id, currency, month_start)
AS SELECT
    tenant_id,
    vendor_norm_id,
    currency,
    toStartOfMonth(event_ts) AS month_start,
    sum(total_amount) AS total_spend,
    count() AS tx_count
FROM operational_telemetry
GROUP BY tenant_id, vendor_norm_id, currency, month_start;
