"""Chatbot Gemini yang hanya menjawab dari hasil perhitungan (grounding)."""
import json
import os
import re
from pathlib import Path

from dotenv import load_dotenv

ROOT_DIR = Path(__file__).resolve().parents[2] 
for env_file in(ROOT_DIR / ".env", Path(__file__).resolve().parents[1] / ".env"):
    if env_file.exists():
        load_dotenv(env_file, override=False)

SYSTEM = """Anda asisten analisis ekspor Indonesia. Jawab dalam bahasa Indonesia yang ringkas.
Gunakan HANYA angka dan fakta pada DATA. Jika tidak ada di DATA, katakan tidak tersedia.
Jangan menghitung angka baru dan jangan menebak penyebab ekonomi.
Skor = 35% nilai + 25% pertumbuhan + 20% konsistensi + 20% kelengkapan (dinormalisasi 0-1, skala 100).
Nilai dalam juta USD. Cakupan hanya 5 negara mitra, 2020-2025. Sebutkan keterbatasan bila relevan."""

ALIAS = {"jepang": "Japan", "japan": "Japan", "china": "China", "tiongkok": "China", "india": "India",
         "amerika": "United States", "united states": "United States", "korea": "South Korea"}
PRODUCT = {"sawit": "1511", "nikel": "7501", "ferro": "7202", "tembaga": "2603", "pulp": "4703",
           "aluminium": "7601", "batu bara": "2701", "batubara": "2701", "semikonduktor": "8541"}


def get_key():
    key = os.getenv("AIzaSyDGLY0xpdOdGSlLovV96iPiNODNJHUAa50")
    if key and key.strip():
        return key.strip()
    try:
        import streamlit as st
        secret_key = st.secrets.get("AIzaSyDGLY0xpdOdGSlLovV96iPiNODNJHUAa50")
        return secret_key.strip() if isinstance(secret_key, str) and secret_key.strip() else None
    except Exception:
        return None


def rows(d):
    return [{
        "peringkat": int(r.rank), "negara": r.partner, "hs": f"{int(r.hs_code):04d}", "produk": r.produk[:80],
        "skor": round(r.potential_score, 1), "total_ekspor_juta_usd": round(r.total_export / 1e6, 1),
        "ekspor_tahun_terakhir_juta_usd": round(r.latest_export / 1e6, 1),
        "cagr_persen": round(r.cagr * 100, 1), "konsistensi_0_1": round(r.consistency, 2),
        "kelengkapan_persen": round(r.completeness * 100),
    } for r in d.itertuples()]


def build_context(question, base, scen, evals):
    """Top 10 + baris yang cocok dengan negara/produk di pertanyaan + uji skenario + evaluasi model."""
    q = question.lower()
    partners = {v for k, v in ALIAS.items() if k in q}
    codes = {int(c) for c in re.findall(r"\b\d{4}\b", q) if not 2020 <= int(c) <= 2025}
    codes |= {int(v) for k, v in PRODUCT.items() if k in q}
    match = base.iloc[0:0]
    if codes:
        match = base[base.hs_code.isin(codes)]
    if partners:
        match = (match if codes else base)
        match = match[match.partner.isin(partners)]
    top = base.head(5)
    tests = {}
    for name, s in scen.items():
        m = top.merge(s[["partner", "hs_code", "rank"]], on=["partner", "hs_code"], suffixes=("", "_baru"))
        tests[name] = [{"negara": r.partner, "hs": f"{int(r.hs_code):04d}",
                        "peringkat_awal": int(r.rank), "peringkat_baru": int(r.rank_baru)} for r in m.itertuples()]
    return json.dumps({
        "jumlah_kombinasi": len(base), "top10": rows(base.head(10)), "cocok_pertanyaan": rows(match.head(15)),
        "uji_skenario_top5": tests, "evaluasi_forecasting": evals.round(3).to_dict("records"),
    }, ensure_ascii=False)


def ask(question, context, key, history=(), client=None):
    from google import genai
    from google.genai import types

    client = client or genai.Client(api_key=key)
    past = "".join(f"Tanya: {q}\nJawab: {a}\n" for q, a, _ in list(history)[-3:])
    r = client.models.generate_content(
        model=os.getenv("GEMINI_MODEL", "gemini-3.8-flash"),
        contents=f"DATA:\n{context}\n\nRIWAYAT:\n{past}\nPERTANYAAN: {question}",
        config=types.GenerateContentConfig(system_instruction=SYSTEM))
    return r.text or "Model tidak memberikan jawaban."
