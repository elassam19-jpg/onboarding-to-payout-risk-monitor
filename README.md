# Onboarding-to-Payout Risk Monitor

A fraud and AML monitoring program built end to end: **KYC checks → CDD risk rating → transaction monitoring → rule tuning → case review**, with an interactive dashboard an analyst can actually work in.

Built with **Python, SQL (SQLite), pandas and Streamlit** on fully synthetic data (5,000 customers, ~74,000 transactions, 90 days).

**[▶ Try the live demo](https://payout-risk-monitor.streamlit.app)** · no install needed

![Overview](docs/images/overview.png)

---

## The finding

Most fraud projects stop at "the model catches fraud." The harder part of the job is the **alert queue**: every false alarm is an analyst's time. So I measured each version of the monitoring rules against labeled data.

| Version | What changed | Alerts | False alarms | Precision | Recall |
|---|---|---:|---:|---:|---:|
| **v1** · first draft | Broad thresholds from common typologies | 943 | 725 | 23% | 100% |
| **v2** · tightened | Shorter windows, higher minimums | 181 | 48 | 73% | **61%** |
| **v3** · risk-based | Moderate thresholds **+ KYC/CDD customer context**, velocity rule retired | 393 | 175 | 55% | 100% |

- **v1** caught everything, but 3 of 4 alerts were noise.
- **v2** looked great on precision, but quietly missed **85 fraud customers**. Fraudsters who waited a few hours slipped through. Rejected.
- **v3** only alerts on rapid money movement when onboarding risk already shows up (a KYC exception, a Medium/High CDD rating, or a brand-new account). Every fraud customer was still caught, with **76% fewer false alarms** and **58% fewer alerts** than v1.
- The **velocity rule was retired** after tuning showed it caught no fraud that other rules missed and added 47 false alarms of its own.

**Takeaway:** thresholds alone trade recall for precision. Connecting onboarding risk (KYC/CDD) to transaction monitoring improved both.

![Rule Lab](docs/images/rule-lab.png)

---

## What's inside

```mermaid
flowchart LR
    A[generate_data.py<br/>synthetic customers<br/>+ transactions] --> B[kyc_cdd.py<br/>7 KYC checks<br/>CDD risk rating · SQL]
    B --> C[tm_rules.py<br/>5 monitoring rules<br/>v1 / v2 / v3 · SQL]
    C --> D[app.py<br/>Streamlit dashboard]
    E[engine.py<br/>live rules engine] --> D
```

| Page | What it does |
|---|---|
| **Overview** | Customer risk funnel from signup to alert, activity vs fraud over time |
| **Rule Lab** | Drag thresholds and watch alerts, precision and recall recalculate live |
| **Case Review** | Prioritized alert queue, case view, decision (close / RFI / escalate for AML review), exportable audit trail |
| **Operations** | Queue volume, backlog, time to decision vs a 48-hour SLA, decision mix, escalation rate by rule |
| **Customer 360** | Profile, how the risk score is built, transaction timeline, KYC exceptions, linked accounts |
| **Linked Accounts** | Network of accounts sharing phones, devices, emails or IDs, plus money flows between them |
| **Name Screening** | Fuzzy name matching against a fictional watchlist |
| **KYC & CDD** | Exceptions by reason code, rating distribution, what drives High ratings, EDD queue |
| **Ongoing Due Diligence** | Every customer re-rated after 90 days: rating migration and what drove upgrades |
| **Rules & Methodology** | Rule catalog, tuning change log, risk-rating method, data and limitations |

<table>
<tr>
<td><img src="docs/images/customer-360.png" alt="Customer 360"/></td>
<td><img src="docs/images/case-review.png" alt="Case review"/></td>
</tr>
<tr>
<td><img src="docs/images/kyc-cdd.png" alt="KYC and CDD"/></td>
<td><img src="docs/images/change-log.png" alt="Tuning change log"/></td>
</tr>
</table>

---

## KYC checks

| Code | Check | Logic |
|---|---|---|
| KYC01 | Shared phone | Same phone number on more than one account |
| KYC02 | Shared email | Same email on more than one account |
| KYC03 | Shared ID number | Same government ID number on different names |
| KYC04 | Shared device | Signup device used by 3+ accounts |
| KYC05 | DOB mismatch | Date of birth on application differs from ID |
| KYC06 | PO box address | PO box given as residential address |
| KYC07 | Missing document | No government ID or proof of address |

Validated against the planted issues: **355 of 370 caught (96%)**.

## CDD risk rating

A transparent points model, so every rating can be explained:

| Factor | Points |
|---|---|
| Occupation | Cash-intensive / MSB / precious metals / unemployed: 20 · self-employed, real estate, etc.: 10 |
| Geography | High-risk tier: 25 · medium tier: 10 (fictional tiers) |
| PEP | 30 |
| Source of funds | Gift or unspecified: 10 |
| Activity vs expected | Actual monthly inflow over 3× expected: 20 · over 1.5×: 10 |
| KYC exceptions | 10 each, capped at 30 |
| New account | 5 |

**Low** 0–19 · **Medium** 20–39 · **High** 40+. **EDD** is required for any High rating, any PEP, or any high-risk geography.

## Monitoring rules (v3)

| Rule | Typology | Logic |
|---|---|---|
| TM01 Rapid in/out | Money mules, pass-through accounts | $1,000+ deposit with 80%+ moved out within 36h, only for customers with KYC/CDD risk or a new account |
| TM02 Structuring | Avoiding the $10,000 cash reporting threshold | 2+ cash deposits of $8,000–$9,999 within 14 days |
| TM03 Velocity | Bursts of activity | *Retired in v3* |
| TM04 Funnel account | Collector accounts | Transfers from 3+ different customers within 7 days |
| TM05 New-device payout | Account takeover | $1,000+ withdrawal on an unrecognized device within 48h of a payout-method change |

---

## Run it

```bash
git clone https://github.com/elassam19-jpg/onboarding-to-payout-risk-monitor.git
cd onboarding-to-payout-risk-monitor
pip install -r requirements.txt
streamlit run app.py
```

The first run builds the synthetic dataset automatically (~20 seconds). To run the pipeline by hand and see the SQL results in the terminal:

```bash
python generate_data.py   # synthetic customers + transactions
python kyc_cdd.py         # KYC exceptions + CDD ratings
python tm_rules.py        # monitoring rules v1 / v2 / v3 with precision and recall
```

## Project structure

```
generate_data.py   synthetic data with planted fraud patterns and legitimate look-alikes
kyc_cdd.py         KYC checks and CDD risk rating (SQL)
tm_rules.py        transaction monitoring rules and tuning metrics (SQL)
engine.py          the same rules in pandas for the live Rule Lab, ongoing due diligence, queue simulation
app.py             Streamlit dashboard
run.sh             optional launcher (sets up the theme and starts the app)
```

---

## Data and limitations

- **All data is synthetic**, generated with Python and Faker. No real customer data is used anywhere.
- Fraud patterns were planted on purpose: mule rings funnelling money to a collector, structuring below $10,000, and account takeover.
- **Legitimate look-alikes** were added so monitoring is realistically hard: same-day rent payments, genuine cash businesses, customers getting new phones, and family members sending money to one relative.
- The rules were written with knowledge of the planted patterns, so **recall is optimistic**. The useful lesson is the precision trade-off, not the 100% recall.
- Country risk tiers and the watchlist are fictional. Name screening here is a fuzzy-matching demo, not sanctions screening.
- Analyst activity on the Operations page (review times and decisions) is **simulated** to demonstrate queue metrics.

---

**Mohamed Elassa** · [LinkedIn](https://www.linkedin.com/in/mohamed-elassa) · B.S. Financial Technology, NJIT
