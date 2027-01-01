"""
Step 3: Transaction monitoring rules + tuning (SQL via SQLite).
Runs each rule three times: v1 (first draft, broad), v2 (tightened thresholds),
v3 (risk-based: thresholds + KYC/CDD context), then scores each
against the labeled data: alerts, precision, recall, false-positive rate.
Outputs: data/alerts_v1.csv ... alerts_v3.csv, data/rule_metrics.csv
"""
import sqlite3, pandas as pd

con = sqlite3.connect(":memory:")
q = lambda s: pd.read_sql_query(s, con)
cust = pd.read_csv("data/customers.csv")
tx = pd.read_csv("data/transactions.csv", low_memory=False)
cust.to_sql("customers", con, index=False)
tx.to_sql("tx", con, index=False)
# Customer risk context from Step 2 (KYC + CDD)
ctx = pd.read_csv("data/cdd_ratings.csv")[["customer_id", "risk_rating", "kyc_exceptions", "account_age_days"]]
ctx.to_sql("ctx", con, index=False)
con.execute("CREATE INDEX ix ON tx(customer_id, ts)")

# Rule parameters: v1 = first draft, v2 = tightened, v3 = risk-based
# rio_gate: extra condition for rapid in/out (v3 only alerts when the customer
# also carries risk context: KYC exception, non-Low CDD rating, or new account)
P = {
 "v1": dict(rio_hours=72, rio_pct=0.50, rio_min=200,
            str_lo=5000, str_hi=10000, str_count=1, str_days=30,
            vel_count=4, vel_hours=24,
            fun_senders=2, fun_days=30,
            ato_hours=72, ato_min=100, rio_gate="1=1", vel_on=1),
 "v2": dict(rio_hours=2, rio_pct=0.90, rio_min=1000,
            str_lo=8500, str_hi=10000, str_count=3, str_days=10,
            vel_count=4, vel_hours=6,
            fun_senders=3, fun_days=7,
            ato_hours=12, ato_min=1000, rio_gate="1=1", vel_on=1),
 "v3": dict(rio_hours=36, rio_pct=0.80, rio_min=1000,
            str_lo=8000, str_hi=10000, str_count=2, str_days=14,
            vel_count=4, vel_hours=6,
            fun_senders=3, fun_days=7,
            ato_hours=48, ato_min=1000, vel_on=0,
            rio_gate="(x.kyc_exceptions > 0 OR x.risk_rating <> 'Low' OR x.account_age_days < 45)"),
}

RULES = {
"TM01_RAPID_IN_OUT": """
  SELECT DISTINCT d.customer_id,
    'Deposit $' || CAST(d.amount AS INT) || ' moved out within ' ||
    CAST(ROUND((julianday(o.ts)-julianday(d.ts))*24*60) AS INT) || ' min' AS detail
  FROM tx d JOIN ctx x ON x.customer_id = d.customer_id
  JOIN tx o ON o.customer_id = d.customer_id
   AND d.type IN ('deposit','cash_deposit') AND o.type IN ('transfer_out','withdrawal')
   AND o.ts > d.ts AND (julianday(o.ts)-julianday(d.ts))*24 <= {rio_hours}
   AND o.amount >= {rio_pct} * d.amount AND d.amount >= {rio_min} AND {rio_gate}""",
"TM02_STRUCTURING": """
  SELECT a.customer_id, COUNT(*) || ' cash deposits $' || {str_lo} || '-' || {str_hi} ||
         ' within {str_days} days' AS detail
  FROM tx a JOIN tx b ON a.customer_id=b.customer_id
   AND a.type='cash_deposit' AND b.type='cash_deposit'
   AND b.amount BETWEEN {str_lo} AND {str_hi}-0.01 AND a.amount BETWEEN {str_lo} AND {str_hi}-0.01
   AND julianday(b.ts)-julianday(a.ts) BETWEEN 0 AND {str_days}
  GROUP BY a.txn_id HAVING COUNT(*) >= {str_count}""",
"TM03_VELOCITY": """
  SELECT a.customer_id, COUNT(*) || ' transactions within {vel_hours}h' AS detail
  FROM tx a JOIN tx b ON a.customer_id=b.customer_id AND {vel_on}=1
   AND (julianday(b.ts)-julianday(a.ts))*24 BETWEEN 0 AND {vel_hours}
  GROUP BY a.txn_id HAVING COUNT(*) >= {vel_count}""",
"TM04_FUNNEL_ACCOUNT": """
  SELECT a.counterparty AS customer_id,
         COUNT(DISTINCT b.customer_id) || ' different senders within {fun_days} days' AS detail
  FROM tx a JOIN tx b ON a.counterparty=b.counterparty AND a.type='transfer_out' AND b.type='transfer_out'
   AND julianday(b.ts)-julianday(a.ts) BETWEEN 0 AND {fun_days}
  WHERE a.counterparty LIKE 'C%'
  GROUP BY a.txn_id HAVING COUNT(DISTINCT b.customer_id) >= {fun_senders}""",
"TM05_NEW_DEVICE_PAYOUT": """
  SELECT DISTINCT w.customer_id,
    'Withdrawal $' || CAST(w.amount AS INT) || ' on unrecognized device after payout-method change' AS detail
  FROM tx w JOIN customers c ON c.customer_id=w.customer_id
  JOIN tx m ON m.customer_id=w.customer_id AND m.type='payout_method_change'
   AND w.ts >= m.ts AND (julianday(w.ts)-julianday(m.ts))*24 <= {ato_hours}
  WHERE w.type='withdrawal' AND w.device <> c.signup_device AND w.amount >= {ato_min}""",
}

fraud_customers = set(tx.loc[tx.is_fraud == 1, "customer_id"]) 
all_customers = set(cust.customer_id)
rows = []
for ver, params in P.items():
    frames = []
    for rule, sql in RULES.items():
        a = q(sql.format(**params)).drop_duplicates("customer_id")
        a.insert(1, "rule", rule)
        frames.append(a)
        hit = set(a.customer_id); tp = len(hit & fraud_customers)
        rows.append(dict(version=ver, rule=rule, alerts=len(hit), true_pos=tp,
                         false_pos=len(hit) - tp))
    alerts = pd.concat(frames, ignore_index=True)
    alerts["is_fraud_customer"] = alerts.customer_id.isin(fraud_customers)
    alerts.to_csv(f"data/alerts_{ver}.csv", index=False)
    hit = set(alerts.customer_id); tp = len(hit & fraud_customers)
    fp = len(hit) - tp; fn = len(fraud_customers - hit)
    rows.append(dict(version=ver, rule="ALL RULES", alerts=len(hit), true_pos=tp, false_pos=fp))

m = pd.DataFrame(rows)
m["precision"] = (m.true_pos / m.alerts.where(m.alerts > 0)).round(3)
m["recall"] = (m.true_pos / len(fraud_customers)).round(3)
m["false_positive_rate"] = (m.false_pos / (len(all_customers) - len(fraud_customers))).round(4)
m.to_csv("data/rule_metrics.csv", index=False)

pd.set_option("display.width", 140)
print(f"Customers: {len(all_customers):,}   Fraud customers (labeled): {len(fraud_customers)}\n")
for ver in P:
    label = {"v1": "first draft", "v2": "tightened thresholds", "v3": "risk-based (uses KYC/CDD)"}[ver]
    print(f"=== {ver.upper()} ({label}) ===")
    print(m[m.version == ver].drop(columns="version").to_string(index=False), "\n")
t1 = m[(m.version=="v1") & (m.rule=="ALL RULES")].iloc[0]
t2 = m[(m.version=="v3") & (m.rule=="ALL RULES")].iloc[0]
t_mid = m[(m.version=="v2") & (m.rule=="ALL RULES")].iloc[0]
print("=== HEADLINE (v1 first draft -> v3 risk-based) ===")
print(f"(v2 tightened-only: precision {t_mid.true_pos / t_mid.alerts:.0%}, recall {t_mid.true_pos / len(fraud_customers):.0%}"
      " -- fewer alerts but missed fraud)")
print(f"Alerts: {t1.alerts:,} -> {t2.alerts:,}  ({1 - t2.alerts/t1.alerts:.0%} fewer to review)")
print(f"False positives: {t1.false_pos:,} -> {t2.false_pos:,}  ({1 - t2.false_pos/max(t1.false_pos,1):.0%} reduction)")
print(f"Precision: {t1.true_pos / t1.alerts:.0%} -> {t2.true_pos / t2.alerts:.0%}   "
      f"Recall: {t1.true_pos / len(fraud_customers):.0%} -> {t2.true_pos / len(fraud_customers):.0%}")
