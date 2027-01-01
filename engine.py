"""Interactive rules engine (pandas) — mirrors the SQL rules in tm_rules.py so
thresholds can be changed live in the dashboard's Rule Lab."""
import numpy as np, pandas as pd

PRESETS = {
 "v1 · first draft": dict(rio_hours=72, rio_pct=0.50, rio_min=200, str_lo=5000, str_count=1, str_days=30,
     vel_on=True, vel_count=4, vel_hours=24, fun_senders=2, fun_days=30, ato_hours=72, ato_min=100, gate=False),
 "v2 · tightened": dict(rio_hours=2, rio_pct=0.90, rio_min=1000, str_lo=8500, str_count=3, str_days=10,
     vel_on=True, vel_count=4, vel_hours=6, fun_senders=3, fun_days=7, ato_hours=12, ato_min=1000, gate=False),
 "v3 · risk-based": dict(rio_hours=36, rio_pct=0.80, rio_min=1000, str_lo=8000, str_count=2, str_days=14,
     vel_on=False, vel_count=4, vel_hours=6, fun_senders=3, fun_days=7, ato_hours=48, ato_min=1000, gate=True),
}
RULE_NAMES = {"TM01": "Rapid in/out", "TM02": "Structuring", "TM03": "Velocity",
              "TM04": "Funnel account", "TM05": "New-device payout"}

def prepare(cust, tx, cdd):
    """Precompute candidate events once; rules then just filter them."""
    tx = tx.sort_values(["customer_id", "ts"]).reset_index(drop=True)
    ctx = cdd.set_index("customer_id")
    risky = (ctx.kyc_exceptions > 0) | (ctx.risk_rating != "Low") | (ctx.account_age_days < 45)
    dep = tx[tx.type.isin(["deposit", "cash_deposit"])][["customer_id", "ts", "amount"]]
    out = tx[tx.type.isin(["transfer_out", "withdrawal"])][["customer_id", "ts", "amount"]]
    rio = dep.merge(out, on="customer_id", suffixes=("_d", "_o"))
    rio["hours"] = (rio.ts_o - rio.ts_d).dt.total_seconds() / 3600
    rio = rio[(rio.hours > 0) & (rio.hours <= 72)].copy()
    rio["pct"] = rio.amount_o / rio.amount_d
    rio["risky"] = rio.customer_id.map(risky)
    cash = tx[tx.type == "cash_deposit"][["customer_id", "ts", "amount", "txn_id"]]
    sig = cust.set_index("customer_id").signup_device
    chg = tx[tx.type == "payout_method_change"][["customer_id", "ts"]]
    wd = tx[tx.type == "withdrawal"][["customer_id", "ts", "amount", "device"]]
    ato = chg.merge(wd, on="customer_id", suffixes=("_m", "_w"))
    ato["hours"] = (ato.ts_w - ato.ts_m).dt.total_seconds() / 3600
    ato = ato[(ato.hours >= 0) & (ato.device != ato.customer_id.map(sig))]
    fun = tx[(tx.type == "transfer_out") & tx.counterparty.astype(str).str.match(r"^C\d{5}$")][
        ["customer_id", "counterparty", "ts", "txn_id"]]
    vel = tx[["customer_id", "ts"]]
    fraud = set(tx.loc[tx.is_fraud == 1, "customer_id"])
    return dict(rio=rio, cash=cash, ato=ato, fun=fun, vel=vel, fraud=fraud, n=len(cust))

def run(E, p):
    hits = {}
    r = E["rio"]
    m = (r.hours <= p["rio_hours"]) & (r.pct >= p["rio_pct"]) & (r.amount_d >= p["rio_min"])
    if p["gate"]: m &= r.risky
    hits["TM01"] = set(r.loc[m, "customer_id"])
    c = E["cash"][(E["cash"].amount >= p["str_lo"]) & (E["cash"].amount < 10000)]
    cc = c.merge(c, on="customer_id")
    d = (cc.ts_y - cc.ts_x).dt.total_seconds() / 86400
    cc = cc[(d >= 0) & (d <= p["str_days"])]
    cnt = cc.groupby("txn_id_x").size()
    hits["TM02"] = set(c.set_index("txn_id").loc[cnt[cnt >= p["str_count"]].index, "customer_id"])
    if p["vel_on"]:
        v = E["vel"]; k = int(p["vel_count"]) - 1
        ahead = v.groupby("customer_id").ts.shift(-k)
        hits["TM03"] = set(v.loc[(ahead - v.ts).dt.total_seconds() <= p["vel_hours"] * 3600, "customer_id"])
    else:
        hits["TM03"] = set()
    f = E["fun"]; ff = f.merge(f, on="counterparty")
    d = (ff.ts_y - ff.ts_x).dt.total_seconds() / 86400
    ff = ff[(d >= 0) & (d <= p["fun_days"])]
    s = ff.groupby("txn_id_x").customer_id_y.nunique()
    hits["TM04"] = set(f.set_index("txn_id").loc[s[s >= p["fun_senders"]].index, "counterparty"])
    a = E["ato"]
    hits["TM05"] = set(a.loc[(a.hours <= p["ato_hours"]) & (a.amount >= p["ato_min"]), "customer_id"])
    return hits

def score(hits, E):
    fraud, n = E["fraud"], E["n"]
    rows = []
    for k, h in list(hits.items()) + [("ALL", set().union(*hits.values()))]:
        tp = len(h & fraud)
        rows.append(dict(rule=k, name=RULE_NAMES.get(k, "All rules"), alerts=len(h), true_pos=tp,
                         false_pos=len(h) - tp, precision=tp / len(h) if h else np.nan,
                         recall=tp / len(fraud), fpr=(len(h) - tp) / (n - len(fraud))))
    return pd.DataFrame(rows)


# ---------------------------------------------------------------------------
# Alert timestamps: when each customer's first alert would have fired
# ---------------------------------------------------------------------------
def alert_times(E, p):
    t = {}
    r = E["rio"]
    m = (r.hours <= p["rio_hours"]) & (r.pct >= p["rio_pct"]) & (r.amount_d >= p["rio_min"])
    if p["gate"]: m &= r.risky
    t["TM01"] = r.loc[m].groupby("customer_id").ts_o.min()
    c = E["cash"][(E["cash"].amount >= p["str_lo"]) & (E["cash"].amount < 10000)]
    cc = c.merge(c, on="customer_id")
    d = (cc.ts_y - cc.ts_x).dt.total_seconds() / 86400
    cc = cc[(d >= 0) & (d <= p["str_days"])]
    g = cc.groupby("txn_id_x").agg(n=("ts_y", "size"), fired=("ts_y", "max"), customer_id=("customer_id", "first"))
    t["TM02"] = g[g.n >= p["str_count"]].groupby("customer_id").fired.min()
    if p["vel_on"]:
        v = E["vel"]; k = int(p["vel_count"]) - 1
        ahead = v.groupby("customer_id").ts.shift(-k)
        ok = (ahead - v.ts).dt.total_seconds() <= p["vel_hours"] * 3600
        t["TM03"] = pd.Series(ahead[ok].values, index=v.customer_id[ok]).groupby(level=0).min()
    f = E["fun"]; ff = f.merge(f, on="counterparty")
    d = (ff.ts_y - ff.ts_x).dt.total_seconds() / 86400
    ff = ff[(d >= 0) & (d <= p["fun_days"])]
    g = ff.groupby("txn_id_x").agg(n=("customer_id_y", "nunique"), fired=("ts_y", "max"), cp=("counterparty", "first"))
    t["TM04"] = g[g.n >= p["fun_senders"]].groupby("cp").fired.min()
    a = E["ato"]
    t["TM05"] = a.loc[(a.hours <= p["ato_hours"]) & (a.amount >= p["ato_min"])].groupby("customer_id").ts_w.min()
    rows = [pd.DataFrame({"customer_id": s.index, "rule": k, "fired_at": s.values}) for k, s in t.items() if len(s)]
    return pd.concat(rows, ignore_index=True)


# ---------------------------------------------------------------------------
# Simulated analyst activity (for the Ops page) — clearly labeled as simulated
# ---------------------------------------------------------------------------
def simulate_ops(times, cdd, fraud, as_of, per_day=5, weekend=2, seed=7):
    """Queue simulation: a small team decides ~`per_day` alerts each weekday (fewer on weekends), highest priority first."""
    rng = np.random.default_rng(seed)
    a = times.groupby("customer_id").agg(created_at=("fired_at", "min"), rules=("rule", lambda s: ", ".join(sorted(set(s))))).reset_index()
    a = a.merge(cdd[["customer_id", "risk_rating", "risk_score"]], on="customer_id", how="left")
    a["priority"] = (a.risk_score + 15 * a.rules.str.count(",") + 10).clip(upper=100)
    a["decided_at"] = pd.NaT
    day = a.created_at.min().normalize() + pd.Timedelta(days=1)
    while day < as_of:
        if True:
            q = a[a.decided_at.isna() & (a.created_at < day + pd.Timedelta(hours=9))].sort_values(["priority", "created_at"], ascending=[False, True])
            n = int(rng.poisson(per_day if day.dayofweek < 5 else weekend))
            for i, idx in enumerate(q.index[:n]):
                a.loc[idx, "decided_at"] = max(day + pd.Timedelta(hours=9 + 8 * (i + rng.random()) / max(n, 1)),
                                               a.loc[idx, "created_at"] + pd.Timedelta(minutes=20))
        day += pd.Timedelta(days=1)
    a.loc[a.decided_at > as_of, "decided_at"] = pd.NaT
    a["hours_to_decision"] = (a.decided_at - a.created_at).dt.total_seconds() / 3600
    is_f = a.customer_id.isin(fraud)
    u = rng.random(len(a))
    a["decision"] = np.where(a.decided_at.isna(), "Open",
                    np.where(is_f, np.where(u < 0.82, "Escalated for AML review", "RFI sent"),
                             np.where(u < 0.86, "Closed · no concern", "RFI sent")))
    a["age_days"] = np.where(a.decided_at.isna(), (as_of - a.created_at).dt.total_seconds() / 86400, np.nan)
    return a


# ---------------------------------------------------------------------------
# Ongoing due diligence: re-rate every customer after 90 days of activity
# ---------------------------------------------------------------------------
BANDS = [-1, 19, 39, 1000]
def rate(score):
    return pd.cut(score, BANDS, labels=["Low", "Medium", "High"]).astype(str)

def periodic_review(cdd, hits):
    d = cdd.copy()
    # At onboarding we only knew profile + KYC; no activity yet, and every account was new
    d["onboarding_score"] = (d.pts_occupation + d.pts_geography + d.pts_pep + d.pts_source_of_funds + d.pts_kyc + 5)
    n_rules = pd.Series(0, index=d.customer_id)
    for h in hits.values():
        n_rules[n_rules.index.isin(h)] += 1
    d["pts_alerts"] = d.customer_id.map(n_rules.clip(upper=2) * 15).values
    # At review: activity vs expected + alert history added; new-account points drop off after 90 days
    d["review_score"] = (d.onboarding_score - 5 + d.pts_activity + d.pts_alerts)
    d["onboarding_rating"] = rate(d.onboarding_score)
    d["review_rating"] = rate(d.review_score)
    order = {"Low": 0, "Medium": 1, "High": 2}
    d["change"] = np.sign(d.review_rating.map(order) - d.onboarding_rating.map(order)).map({1: "Upgraded", 0: "No change", -1: "Downgraded"})
    return d
