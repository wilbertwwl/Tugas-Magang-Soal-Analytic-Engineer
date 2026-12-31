"""Disalin dari main.ipynb (minmax dan compute_scores, tanpa perubahan)."""
import numpy as np
import pandas as pd


def minmax(series: pd.Series) -> pd.Series:
    s = pd.Series(series, dtype=float)
    lo, hi = s.min(), s.max()
    if pd.isna(lo) or pd.isna(hi) or hi == lo:
        return pd.Series(0.5, index=s.index)
    return (s - lo) / (hi - lo)


def compute_scores(
    export_df: pd.DataFrame,
    years: list[int],
    weights: dict[str, float] | None = None,
    boost: tuple[str, int, int, float] | None = None,
) -> pd.DataFrame:
    if weights is None:
        weights = {"value": 0.35, "growth": 0.25, "consistency": 0.20, "completeness": 0.20}

    years_sorted = sorted(years)
    work = export_df[export_df["year"].isin(years_sorted)].copy()

    if boost is not None:
        partner, hs_code, yr, factor = boost
        mask = (work["partner"] == partner) & (work["hs_code"] == hs_code) & (work["year"] == yr)
        work.loc[mask, "trade_value"] = work.loc[mask, "trade_value"] * factor

    hs_labels = export_df.groupby("hs_code")["produk"].first().to_dict()
    piv = work.pivot_table(index=["partner", "hs_code"], columns="year", values="trade_value", aggfunc="sum")
    for y in years_sorted:
        if y not in piv.columns:
            piv[y] = np.nan
    piv = piv[years_sorted]

    rows = []
    n_years = len(years_sorted)
    for (partner, hs), row in piv.iterrows():
        vals = row.values.astype(float)
        present = ~np.isnan(vals)
        completeness = present.sum() / n_years if n_years else 0.0
        total_export = float(np.nansum(vals))
        latest_export = float(vals[-1]) if not np.isnan(vals[-1]) else 0.0

        yoy_rates = [
            (vals[i] - vals[i - 1]) / vals[i - 1]
            for i in range(1, len(vals))
            if not np.isnan(vals[i - 1]) and not np.isnan(vals[i]) and vals[i - 1] > 0
        ]
        mean_yoy = float(np.mean(yoy_rates)) if yoy_rates else 0.0
        std_yoy = float(np.std(yoy_rates)) if len(yoy_rates) > 1 else 1.0
        consistency = 1.0 / (1.0 + std_yoy) if yoy_rates else 0.0

        pos_idx = [i for i, v in enumerate(vals) if not np.isnan(v) and v > 0]
        if len(pos_idx) >= 2 and pos_idx[-1] > pos_idx[0]:
            periods = years_sorted[pos_idx[-1]] - years_sorted[pos_idx[0]]
            cagr = float((vals[pos_idx[-1]] / vals[pos_idx[0]]) ** (1.0 / periods) - 1.0)
        else:
            cagr = 0.0

        rows.append(
            {
                "partner": partner,
                "hs_code": int(hs),
                "produk": hs_labels.get(hs, ""),
                "total_export": total_export,
                "latest_export": latest_export,
                "mean_yoy": mean_yoy,
                "cagr": cagr,
                "std_yoy": std_yoy,
                "consistency": consistency,
                "completeness": completeness,
            }
        )

    res = pd.DataFrame(rows)
    res["val_norm"] = minmax(np.log1p(res["total_export"].clip(lower=0)))
    growth_proxy = 0.5 * res["cagr"].clip(-1, 3) + 0.5 * res["mean_yoy"].clip(-1, 3)
    res["growth_norm"] = minmax(growth_proxy)
    res["cons_norm"] = minmax(res["consistency"])
    res["comp_norm"] = minmax(res["completeness"])

    col_map = {
        "value": "val_norm",
        "growth": "growth_norm",
        "consistency": "cons_norm",
        "completeness": "comp_norm",
    }
    w_sum = sum(weights.values())
    composite = sum((w / w_sum) * res[col_map[k]] for k, w in weights.items())
    res["potential_score"] = composite * 100.0
    res = res.sort_values("potential_score", ascending=False).reset_index(drop=True)
    res["rank"] = res.index + 1
    return res
