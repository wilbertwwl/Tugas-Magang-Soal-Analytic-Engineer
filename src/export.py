"""Ekspor hasil dari database sendiri ke data/processed/*.csv."""
import os
from pathlib import Path

import psycopg
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[1]
COLS = "reporter, partner, hs_code, produk, year, trade_flow, trade_value, source, retrieved_at"
QUERIES = {
    "trade_data": f"SELECT {COLS} FROM trade_data ORDER BY partner, hs_code, year, trade_flow",
    "common_hs": "SELECT * FROM v_common_hs",
    "acquisition_log": "SELECT * FROM acquisition_log ORDER BY id",
}

load_dotenv(ROOT / ".env")
with psycopg.connect(os.environ["DATABASE_URL"], prepare_threshold=None) as conn:
    for name, query in QUERIES.items():
        with open(ROOT / f"data/processed/{name}.csv", "wb") as f, conn.cursor() as cur:
            with cur.copy(f"COPY ({query}) TO STDOUT WITH CSV HEADER") as copy:
                for chunk in copy:
                    f.write(chunk)
        print("tersimpan:", name)
