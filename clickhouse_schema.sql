-- MarginPact ClickHouse Telemetry Schema
CREATE TABLE IF NOT EXISTS operational_telemetry (
    tenant_id       UUID,
    event_id        String,
    source_system   LowCardinality(String), -- 'NETSUITE', 'QBO', 'STRIPE', 'RAMP', 'OKTA'
    event_type      LowCardinality(String), -- 'AP_INVOICE_LINE', 'CARD_TX', 'SSO_LOGIN', 'USAGE_METER'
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
