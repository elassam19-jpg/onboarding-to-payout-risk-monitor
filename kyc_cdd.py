"""
Step 2: KYC checks + CDD risk rating (SQL via SQLite, built into Python).
Outputs:
  data/kyc_flags.csv    one row per customer per KYC exception, with reason code
  data/cdd_ratings.csv  one row per customer: score, Low/Medium/High, EDD flag, reasons
"""
import sqlite3, pandas as pd

con = sqlite3.connect(":memory:")
sql = lambda q: pd.read_sql_query(q, con)
pd.read_csv("data/customers.csv").to_sql("customers", con, index=False)
pd.read_csv("data/transactions.csv", low_memory=False).to_sql("tx", con, index=False)

# ---------------- KYC checks ----------------
kyc_sql = """
WITH
shared_phone AS (
  SELECT c.customer_id, 'KYC01_SHARED_PHONE' AS reason,
         'Phone used by ' || cnt || ' accounts' AS detail
  FROM customers c JOIN (SELECT phone, COUNT(*) cnt FROM customers GROUP BY 1 HAVING cnt > 1) p
  USING (phone)),
shared_email AS (
  SELECT c.customer_id, 'KYC02_SHARED_EMAIL', 'Email used by ' || cnt || ' accounts'
  FROM customers c JOIN (SELECT email, COUNT(*) cnt FROM customers GROUP BY 1 HAVING cnt > 1) e
  USING (email)),
shared_id AS (
  SELECT c.customer_id, 'KYC03_SHARED_ID_NUMBER', 'ID number on ' || cnt || ' accounts'
  FROM customers c JOIN (SELECT id_number, COUNT(*) cnt FROM customers GROUP BY 1 HAVING cnt > 1) i
  USING (id_number)),
shared_device AS (
  SELECT c.customer_id, 'KYC04_SHARED_DEVICE', 'Signup device on ' || cnt || ' accounts'
  FROM customers c JOIN (SELECT signup_device, COUNT(*) cnt FROM customers GROUP BY 1 HAVING cnt > 2) d
  USING (signup_device)),
dob AS (
  SELECT customer_id, 'KYC05_DOB_MISMATCH',
         'Application DOB ' || dob || ' vs ID DOB ' || dob_on_id
  FROM customers WHERE dob <> dob_on_id),
pobox AS (
  SELECT customer_id, 'KYC06_PO_BOX_ADDRESS', address
  FROM customers WHERE upper(replace(replace(address,'.',''),' ','')) LIKE 'POBOX%'),
docs AS (
  SELECT customer_id, 'KYC07_MISSING_DOCUMENT',
         CASE WHEN NOT doc_id_uploaded THEN 'No government ID uploaded'
              ELSE 'No proof of address' END
  FROM customers WHERE NOT doc_id_uploaded OR NOT doc_proof_of_address)
SELECT * FROM shared_phone UNION ALL SELECT * FROM shared_email UNION ALL
SELECT * FROM shared_id   UNION ALL SELECT * FROM shared_device UNION ALL
SELECT * FROM dob         UNION ALL SELECT * FROM pobox UNION ALL SELECT * FROM docs
"""
kyc = sql(kyc_sql)
kyc.columns = ["customer_id", "reason_code", "detail"]
kyc.to_sql("kyc", con, index=False)
kyc.to_csv("data/kyc_flags.csv", index=False)

# ---------------- CDD risk rating ----------------
# Points-based model; weights documented in README (risk-rating methodology).
cdd_sql = """
WITH activity AS (
  SELECT customer_id,
         SUM(CASE WHEN type IN ('deposit','cash_deposit') THEN amount ELSE 0 END) / 3.0 AS actual_monthly_in
  FROM tx GROUP BY 1),
kyc_ct AS (SELECT customer_id, COUNT(*) AS kyc_exceptions FROM kyc GROUP BY 1),
scored AS (
  SELECT c.customer_id, c.occupation, c.country, c.source_of_funds, c.pep_flag,
         c.expected_monthly_volume, ROUND(COALESCE(a.actual_monthly_in,0),2) AS actual_monthly_in,
         COALESCE(k.kyc_exceptions,0) AS kyc_exceptions,
         CAST(julianday('2026-09-01') - julianday(c.signup_date) AS INT) AS account_age_days,
    -- occupation risk
    CASE WHEN c.occupation IN ('Money Services Business Owner','Cash-Intensive Business Owner',
                               'Precious Metals Dealer','Unemployed') THEN 20
         WHEN c.occupation IN ('Real Estate Agent','Restaurant Owner','Self-Employed Contractor',
                               'Car Dealer','Freelancer') THEN 10 ELSE 0 END AS pts_occupation,
    -- geography risk (fictional tiers)
    CASE WHEN c.country IN ('Country X','Country Y') THEN 25
         WHEN c.country IN ('MX','BR','TR','PH') THEN 10 ELSE 0 END AS pts_geography,
    CASE WHEN c.pep_flag THEN 30 ELSE 0 END AS pts_pep,
    CASE WHEN c.source_of_funds IN ('Gift','Other') THEN 10 ELSE 0 END AS pts_source_of_funds,
    -- expected vs actual activity
    CASE WHEN COALESCE(a.actual_monthly_in,0) > 3 * max(c.expected_monthly_volume,300) THEN 20
         WHEN COALESCE(a.actual_monthly_in,0) > 1.5 * max(c.expected_monthly_volume,300) THEN 10
         ELSE 0 END AS pts_activity,
    min(COALESCE(k.kyc_exceptions,0) * 10, 30) AS pts_kyc,
    CASE WHEN CAST(julianday('2026-09-01') - julianday(c.signup_date) AS INT) < 30 THEN 5 ELSE 0 END AS pts_new_account
  FROM customers c LEFT JOIN activity a USING (customer_id) LEFT JOIN kyc_ct k USING (customer_id))
SELECT *,
  pts_occupation+pts_geography+pts_pep+pts_source_of_funds+pts_activity+pts_kyc+pts_new_account AS risk_score
FROM scored
"""
cdd = sql(cdd_sql)
cdd["pep_flag"] = cdd.pep_flag.astype(bool)
cdd["risk_rating"] = pd.cut(cdd.risk_score, [-1, 19, 39, 1000], labels=["Low", "Medium", "High"])
# EDD triggers: High rating, or any PEP, or high-risk geography regardless of score
cdd["edd_required"] = (cdd.risk_rating == "High") | cdd.pep_flag | (cdd.pts_geography == 25)

factor_names = {"pts_occupation": "occupation", "pts_geography": "geography", "pts_pep": "PEP",
                "pts_source_of_funds": "source of funds", "pts_activity": "activity vs expected",
                "pts_kyc": "KYC exceptions", "pts_new_account": "new account"}
cdd["top_reasons"] = cdd.apply(lambda r: ", ".join(
    f"{n} (+{int(r[c])})" for c, n in sorted(factor_names.items(), key=lambda kv: -r[kv[0]]) if r[c] > 0
) or "none", axis=1)
cdd.to_csv("data/cdd_ratings.csv", index=False)

# ---------------- Summary ----------------
print("=== KYC exceptions by reason ===")
print(kyc.reason_code.value_counts().to_string())
print(f"\nCustomers with >=1 KYC exception: {kyc.customer_id.nunique():,}")
print("\n=== CDD risk distribution ===")
print(cdd.risk_rating.value_counts().reindex(["Low", "Medium", "High"]).to_string())
print(f"EDD required: {int(cdd.edd_required.sum()):,}")

# How well do KYC flags surface the planted issues? (validation against ground truth)
truth = pd.read_csv("data/customers.csv", usecols=["customer_id", "planted_issue"])
truth["planted"] = truth.planted_issue.notna()
flagged = set(kyc.customer_id)
truth["flagged"] = truth.customer_id.isin(flagged)
tp = (truth.planted & truth.flagged).sum(); fp = (~truth.planted & truth.flagged).sum()
fn = (truth.planted & ~truth.flagged).sum()
print(f"\nKYC validation vs planted issues: caught {tp}/{tp+fn} "
      f"({tp/(tp+fn):.0%} recall), precision {tp/(tp+fp):.0%}")
print("\nsaved -> data/kyc_flags.csv, data/cdd_ratings.csv")
