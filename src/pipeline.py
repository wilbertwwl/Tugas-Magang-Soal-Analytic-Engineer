"""Perhitungan bersama untuk dashboard, chatbot, dan uji chatbot."""
from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.cluster import KMeans
from sklearn.ensemble import RandomForestRegressor
from sklearn.metrics import mean_absolute_error, r2_score, root_mean_squared_error, silhouette_score
from sklearn.preprocessing import StandardScaler

from src.analysis import compute_scores

WEIGHTS = {"Nilai": ("val_norm", 35), "Pertumbuhan": ("growth_norm", 25),
           "Konsistensi": ("cons_norm", 20), "Kelengkapan": ("comp_norm", 20)}
KEY = ["partner", "hs_code"]

def load():
    df = pd.read_csv(Path(__file__).resolve().parents[1] / "data/processed/trade_data.csv")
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
