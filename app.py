"""Dashboard potensi ekspor Indonesia. Jalankan: streamlit run app.py"""
from pathlib import Path

import numpy as np
import pandas as pd
import plotly.express as px
import streamlit as st
from sklearn.cluster import KMeans
from sklearn.ensemble import RandomForestRegressor
from sklearn.metrics import mean_absolute_error, r2_score, root_mean_squared_error, silhouette_score
from sklearn.preprocessing import StandardScaler

from src.analysis import compute_scores

WEIGHTS = {"Nilai": ("val_norm", 35), "Pertumbuhan": ("growth_norm", 25),
           "Konsistensi": ("cons_norm", 20), "Kelengkapan": ("comp_norm", 20)}
KEY = ["partner", "hs_code"]
st.set_page_config(page_title="Potensi Ekspor Indonesia", layout="wide")


@st.cache_data
def load():
    df = pd.read_csv(Path(__file__).parent / "data/processed/trade_data.csv")
    exp = df[df.trade_flow == "Export"]
    years = sorted(exp.year.unique().tolist())
    base = compute_scores(exp, years)
    top = base.iloc[0]
    scen = {
        "Tahun terakhir tidak tersedia": compute_scores(exp, years[:-1]),
        f"Nilai {years[-1]} peringkat 1 naik 100%": compute_scores(
            exp, years, boost=(top.partner, int(top.hs_code), years[-1], 2.0)),
        "Tanpa indikator konsistensi": compute_scores(
            exp, years, weights={"value": 0.45, "growth": 0.30, "completeness": 0.25}),
    }
    return df, exp, years, base, scen


@st.cache_data
def models(exp, years, base):
    c = base[base.completeness >= 0.5].copy()
    X = StandardScaler().fit_transform(c[[v for v, _ in WEIGHTS.values()]])
    fits = {k: KMeans(k, random_state=42, n_init=10).fit_predict(X) for k in (3, 4, 5, 6)}
    sil = {k: silhouette_score(X, v) for k, v in fits.items()}
    c["cluster"] = fits[max(sil, key=sil.get)].astype(str)

    piv = exp.pivot_table(index=KEY, columns="year", values="trade_value", aggfunc="sum").reindex(columns=years).fillna(0)
    lags = ["lag1", "lag2", "lag3"]
    frames = []
    for i in range(3, len(years)):
        f = pd.DataFrame({f"lag{n}": np.log1p(piv[years[i - n]]) for n in (1, 2, 3)})
        f["target"], f["actual"], f["year"] = np.log1p(piv[years[i]]), piv[years[i]], years[i]
        frames.append(f)
    panel = pd.concat(frames)
    train, test = panel[panel.year < years[-1]], panel[panel.year == years[-1]]
    rf = RandomForestRegressor(n_estimators=150, max_depth=10, random_state=42, n_jobs=-1)
    rf.fit(train[lags], train.target)
    evals = []
    for name, p in {"Random Forest": rf.predict(test[lags]), "Baseline (= tahun lalu)": test.lag1.values}.items():
        usd = np.expm1(np.clip(p, 0, None))
        evals.append({"Model": name, "MAE (USD)": mean_absolute_error(test.actual, usd),
                      "RMSE (USD)": root_mean_squared_error(test.actual, usd), "R² (log)": r2_score(test.target, p)})
    return c, sil, pd.DataFrame(evals)


def label(d):
    return d.partner + " · " + d.hs_code.astype(int).astype(str).str.zfill(4) + " " + d.produk.str[:45]


df, exp, years, base, scen = load()
clusters, sil, evals = models(exp, years, base)
last, prev = years[-1], years[-2]
t = st.tabs(["Ringkasan", "Tren ekspor", "Potensi ekspor", "Machine learning", "Rekomendasi & uji"])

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
