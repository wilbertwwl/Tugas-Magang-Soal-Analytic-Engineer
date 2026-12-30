"""Akuisisi data perdagangan Indonesia dari API UN Comtrade ke PostgreSQL."""
import argparse
import json
import logging
import os
import sys
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

import psycopg
import requests
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[1]
API_URL = "https://comtradeapi.un.org/data/v1/get/C/A/HS"
SOURCE = "UN Comtrade"
REPORTER_CODE, REPORTER = 360, "Indonesia"
PARTNERS = {"China": 156, "Japan": 392, "India": 699, "United States": 842, "South Korea": 410}
FLOWS = {"X": "Export", "M": "Import"}
YEARS = range(2020, 2026)
MAX_RECORDS = 100_000
RETRY_STATUS = {429, 500, 502, 503, 504}
log = logging.getLogger("acquire")

UPSERT = """
INSERT INTO trade_data (reporter, partner, hs_code, produk, year, trade_flow,
                        trade_value, source, retrieved_at)
VALUES (%(reporter)s, %(partner)s, %(hs_code)s, %(produk)s, %(year)s, %(trade_flow)s,
        %(trade_value)s, %(source)s, %(retrieved_at)s)
ON CONFLICT ON CONSTRAINT trade_data_uq DO UPDATE SET
    produk = EXCLUDED.produk,
    trade_value = EXCLUDED.trade_value,
    retrieved_at = EXCLUDED.retrieved_at
"""


def fetch(session, key, partner_code, year, flow, retries=5, sleep=time.sleep):
    """Satu request = satu negara x tahun x arus, seluruh HS 4 digit."""
    params = {
        "reporterCode": REPORTER_CODE, "partnerCode": partner_code, "period": year,
        "flowCode": flow, "cmdCode": "AG4", "includeDesc": "true",
        # Ambil total saja, bukan rincian moda transportasi / prosedur bea cukai
        "partner2Code": 0, "motCode": 0, "customsCode": "C00",
        "maxRecords": MAX_RECORDS,
    }
    headers = {"Ocp-Apim-Subscription-Key": key}  # di header agar tidak bocor ke log URL
    for attempt in range(1, retries + 1):
        try:
            r = session.get(API_URL, params=params, headers=headers, timeout=90)
            if r.status_code not in RETRY_STATUS:
                r.raise_for_status()  # 401/403 dll: gagal langsung
                payload = r.json()
                if payload.get("error"):
                    raise RuntimeError(f"API error: {payload['error']}")
                return payload
            reason = f"HTTP {r.status_code}"
        except (requests.ConnectionError, requests.Timeout, ValueError) as e:
            reason = type(e).__name__
        if attempt == retries:
            raise RuntimeError(f"Gagal setelah {retries} percobaan: {reason}")
        wait = 2 ** attempt
        log.warning("%s, coba lagi dalam %ss (%s/%s)", reason, wait, attempt, retries)
        sleep(wait)


def transform(payload, partner, year, flow, retrieved_at):
    data = payload.get("data") or []
    if len(data) >= MAX_RECORDS:
        raise RuntimeError("Hasil kemungkinan terpotong (mencapai batas record)")
    rows = {}
    for d in data:
        code, value = str(d.get("cmdCode", "")), d.get("primaryValue")
        if len(code) != 4 or not code.isdigit() or value is None:
            continue
        row = {
            "reporter": REPORTER, "partner": partner, "hs_code": code,
            "produk": d.get("cmdDesc") or code, "year": year, "trade_flow": FLOWS[flow],
            "trade_value": value, "source": SOURCE, "retrieved_at": retrieved_at,
        }
        if code in rows and rows[code]["trade_value"] != value:
            raise RuntimeError(f"HS {code} muncul ganda dengan nilai berbeda")
        rows[code] = row
    if data and not rows:
        raise RuntimeError("API mengirim data tetapi tidak ada baris HS4 yang valid")
    return list(rows.values())


def already_done(conn, partner, year, flow_name):
    row = conn.execute(
        "SELECT status FROM acquisition_log WHERE partner=%s AND year=%s AND trade_flow=%s "
        "ORDER BY id DESC LIMIT 1", (partner, year, flow_name)).fetchone()
    return bool(row) and row[0] == "success"


def write_log(conn, run_id, partner, year, flow_name, status, count=0, message=None):
    conn.execute(
        "INSERT INTO acquisition_log (run_id, partner, year, trade_flow, status, row_count, message) "
        "VALUES (%s,%s,%s,%s,%s,%s,%s)",
        (run_id, partner, year, flow_name, status, count, message))


def run(conn, session, key, years=YEARS, refresh=False, raw_dir=ROOT / "data/raw", delay=1.5):
    """conn harus autocommit. Mengembalikan jumlah slice per status."""
    run_id = uuid.uuid4()
    summary = {"success": 0, "empty": 0, "failed": 0, "skipped": 0}
    for partner, code in PARTNERS.items():
        for year in years:
            for flow, flow_name in FLOWS.items():
                label = f"{partner} {year} {flow_name}"
                if not refresh and already_done(conn, partner, year, flow_name):
                    summary["skipped"] += 1
                    continue
                try:
                    payload = fetch(session, key, code, year, flow)
                    now = datetime.now(timezone.utc)
                    path = Path(raw_dir) / f"{code}_{year}_{flow}_{now:%Y%m%dT%H%M%SZ}.json"
                    path.write_text(json.dumps(payload), encoding="utf-8")
                    rows = transform(payload, partner, year, flow, now)
                    status = "success" if rows else "empty"
                    with conn.transaction():  # data + log: semua tersimpan atau tidak sama sekali
                        if rows:
                            with conn.cursor() as cur:
                                cur.executemany(UPSERT, rows)
                        write_log(conn, run_id, partner, year, flow_name, status, len(rows))
                    log.info("%s: %s (%d baris)", label, status, len(rows))
                except Exception as e:  # satu slice gagal tidak menghentikan yang lain
                    status = "failed"
                    write_log(conn, run_id, partner, year, flow_name, status, message=str(e)[:500])
                    log.error("%s: gagal: %s", label, e)
                summary[status] += 1
                time.sleep(delay)
    log.info("Run %s selesai: %s", run_id, summary)
    return summary


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--years", nargs="+", type=int, default=list(YEARS))
    ap.add_argument("--refresh", action="store_true", help="ambil ulang slice yang sudah sukses")
    args = ap.parse_args()
    load_dotenv(ROOT / ".env")
    (ROOT / "logs").mkdir(exist_ok=True)
    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s",
        handlers=[logging.StreamHandler(),
                  logging.FileHandler(ROOT / "logs/acquisition.log", encoding="utf-8")])
    key, dsn = os.getenv("COMTRADE_API_KEY"), os.getenv("DATABASE_URL")
    if not key or not dsn:
        sys.exit("COMTRADE_API_KEY dan DATABASE_URL wajib diisi di .env")
    with psycopg.connect(dsn, autocommit=True, prepare_threshold=None) as conn:
        conn.execute((ROOT / "sql/schema.sql").read_text(encoding="utf-8"))
        summary = run(conn, requests.Session(), key, args.years, args.refresh)
    sys.exit(1 if summary["failed"] else 0)


if __name__ == "__main__":
    main()
