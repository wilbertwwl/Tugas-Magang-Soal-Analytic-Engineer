CREATE TABLE IF NOT EXISTS trade_data (
    id           bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    reporter     text        NOT NULL,
    partner      text        NOT NULL,
    hs_code      text        NOT NULL CHECK (hs_code ~ '^[0-9]{4}$'),
    produk       text        NOT NULL,
    year         smallint    NOT NULL,
    trade_flow   text        NOT NULL CHECK (trade_flow IN ('Export', 'Import')),
    trade_value  numeric(20,3) NOT NULL CHECK (trade_value >= 0),  -- USD
    source       text        NOT NULL,
    retrieved_at timestamptz NOT NULL,
    CONSTRAINT trade_data_uq UNIQUE (reporter, partner, hs_code, year, trade_flow, source)
);

CREATE TABLE IF NOT EXISTS acquisition_log (
    id          bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    run_id      uuid        NOT NULL,
    partner     text        NOT NULL,
    year        smallint    NOT NULL,
    trade_flow  text        NOT NULL,
    status      text        NOT NULL CHECK (status IN ('success', 'empty', 'failed')),
    row_count   integer     NOT NULL DEFAULT 0,
    message     text,
    logged_at   timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS acquisition_log_slice_idx
    ON acquisition_log (partner, year, trade_flow, id DESC);

-- HS4 yang diekspor ke KELIMA negara, diurutkan menurut total nilai ekspor.
CREATE OR REPLACE VIEW v_common_hs AS
SELECT hs_code, max(produk) AS produk, sum(trade_value) AS total_export
FROM trade_data
WHERE trade_flow = 'Export' AND trade_value > 0
GROUP BY hs_code
HAVING count(DISTINCT partner) = 5
ORDER BY total_export DESC;
