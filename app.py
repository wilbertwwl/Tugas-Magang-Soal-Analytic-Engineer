"""Dashboard potensi ekspor Indonesia. Jalankan: streamlit run app.py"""
import pandas as pd
import plotly.express as px
import streamlit as st

from src import chatbot, pipeline
from src.pipeline import KEY, WEIGHTS

st.set_page_config(page_title="Potensi Ekspor Indonesia", layout="wide")
load = st.cache_data(pipeline.load)
models = st.cache_data(pipeline.models)


def label(d):
    return d.partner + " · " + d.hs_code.astype(int).astype(str).str.zfill(4) + " " + d.produk.str[:45]


df, exp, years, base, scen = load()
clusters, sil, evals = models(exp, years, base)
last, prev = years[-1], years[-2]
t = st.tabs(["Ringkasan", "Tren ekspor", "Potensi ekspor", "Machine learning", "Rekomendasi & uji", "Tanya AI"])

with t[0]:
    y = df.groupby(["year", "trade_flow"]).trade_value.sum().unstack()
    for col, (name, s) in zip(st.columns(3), [("Ekspor", y.Export), ("Impor", y.Import), ("Neraca", y.Export - y.Import)]):
        col.metric(f"{name} {last}", f"US$ {s[last] / 1e9:,.1f} miliar", f"{s[last] / s[prev] - 1:+.1%} vs {prev}")
    st.plotly_chart(px.bar(y.reset_index(), x="year", y=["Export", "Import"], barmode="group"))
    bal = df[df.year == last].groupby(["partner", "trade_flow"]).trade_value.sum().unstack()
    bal["Neraca"] = bal.Export - bal.Import
    st.subheader(f"Dengan negara mana Indonesia surplus pada {last}?")
    st.dataframe(bal.sort_values("Neraca", ascending=False).style.format("{:,.0f}"))
    st.caption("Cakupan: perdagangan dengan 5 negara mitra, bukan total perdagangan Indonesia.")

with t[1]:
    partners = st.multiselect("Negara", sorted(exp.partner.unique()), sorted(exp.partner.unique()))
    names = exp.groupby("hs_code").produk.first()
    order = exp.groupby("hs_code").trade_value.sum().sort_values(ascending=False).index.tolist()
    codes = st.multiselect("Produk (HS4)", order, order[:5], format_func=lambda c: f"{c:04d} {names[c][:60]}")
    f = exp[exp.partner.isin(partners) & exp.hs_code.isin(codes)].copy()
    f["HS"] = f.hs_code.astype(str).str.zfill(4)
    g = f.groupby(["year", "partner", "HS"], as_index=False).trade_value.sum()
    st.plotly_chart(px.line(g, x="year", y="trade_value", color="HS", facet_col="partner", markers=True))

with t[2]:
    floor = st.number_input("Saring total ekspor minimal (juta US$), hanya untuk eksplorasi", 0, value=0, step=50)
    v = base[base.total_export >= floor * 1e6]
    st.plotly_chart(px.scatter(v, x="total_export", y="potential_score", color="partner", log_x=True,
                               hover_name=label(v), hover_data=["cagr", "consistency"]))
    st.dataframe(v.head(30)[["rank", "partner", "hs_code", "produk", "total_export", "cagr",
                             "consistency", "completeness", "potential_score"]], hide_index=True)

with t[3]:
    st.subheader("Clustering: kelompok produk–negara mana yang serupa?")
    st.write("Silhouette per K:", {k: round(float(s), 4) for k, s in sil.items()})
    st.dataframe(clusters.groupby("cluster")[["total_export", "cagr", "consistency", "completeness"]].median()
                 .assign(jumlah=clusters.cluster.value_counts()))
    st.plotly_chart(px.scatter(clusters, x="total_export", y="consistency", color="cluster", log_x=True, hover_name=label(clusters)))
    st.subheader(f"Forecasting: seberapa akurat prediksi {last}?")
    st.dataframe(evals, hide_index=True)
    a, b = evals["MAE (USD)"]
    if a >= b:
        st.warning("Random Forest tidak mengalahkan baseline dalam MAE (USD). Jangan jadikan prediksinya dasar rekomendasi.")
    st.caption("Keterbatasan: hanya 6 titik tahunan, nilai kosong dianggap 0, dan satu tahun uji.")

with t[4]:
    st.subheader("5 prioritas dan alasannya")
    top = base.head(5)
    parts = pd.DataFrame({n: top[c] * w for n, (c, w) in WEIGHTS.items()}).assign(item=label(top))
    st.plotly_chart(px.bar(parts, x=list(WEIGHTS), y="item", orientation="h").update_yaxes(autorange="reversed"))
    for r in top.itertuples():
        st.markdown(f"**{r.rank}. {r.partner}: {r.produk[:70]}** (skor {r.potential_score:.1f}). "
                    f"Total ekspor US$ {r.total_export / 1e6:,.0f} juta, CAGR {r.cagr:.1%}, "
                    f"kelengkapan {r.completeness:.0%}.")
    st.subheader("Seberapa bisa dipercaya?")
    for name, s in scen.items():
        m = top.merge(s[KEY + ["rank"]], on=KEY, suffixes=("", "_baru"))
        keep = int((m.rank_baru <= 5).sum())
        st.markdown(f"**{name}:** {keep} dari 5 tetap di 5 besar")
        st.dataframe(m[["partner", "produk", "rank", "rank_baru"]], hide_index=True)

with t[5]:
    st.subheader("Tanya tentang hasil analisis")
    st.caption("Jawaban AI bisa salah. Cocokkan angkanya dengan tab lain.")
    key = chatbot.get_key()
    if not key:
        st.info("Isi GEMINI_API_KEY di .env (lokal) atau Secrets (Streamlit Cloud).")
    history = st.session_state.setdefault("chat", [])
    with st.form("tanya", clear_on_submit=True):
        q = st.text_input("Pertanyaan", placeholder="Mengapa ferro-alloys ke China direkomendasikan?")
        sent = st.form_submit_button("Kirim", disabled=not key)
    if sent and q.strip():
        context = chatbot.build_context(q, base, scen, evals)
        try:
            with st.spinner("Menyusun jawaban..."):
                history.append((q, chatbot.ask(q, context, key, history), context))
        except Exception as e:
            st.error(f"Gagal menghubungi Gemini ({type(e).__name__}). Cek key, kuota, atau nama model.")
    for question, answer, context in reversed(history):
        st.markdown(f"**Anda:** {question}")
        st.markdown(answer.replace("$", "\\$"))
        with st.expander("Data yang diberikan ke AI"):
            st.code(context, language="json")
