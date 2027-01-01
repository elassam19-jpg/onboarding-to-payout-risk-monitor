"""
Onboarding-to-Payout Risk Monitor — Step 1: synthetic data generator.
Creates fake customers (with planted KYC issues) and 90 days of transactions
(with planted fraud/mule patterns). Everything is synthetic; no real data.
"""
import random, os
from datetime import date, datetime, timedelta
import pandas as pd
from faker import Faker

SEED = 42
random.seed(SEED); Faker.seed(SEED)
fake = Faker("en_US")
os.makedirs("data", exist_ok=True)

N_CUSTOMERS = 5000
START = datetime(2026, 9, 1)
DAYS = 90

OCCUPATIONS = {
    "low":  ["Teacher", "Nurse", "Software Engineer", "Accountant", "Retail Associate",
             "Student", "Electrician", "Pharmacist", "Civil Servant", "Retired"],
    "med":  ["Real Estate Agent", "Restaurant Owner", "Self-Employed Contractor",
             "Car Dealer", "Freelancer"],
    "high": ["Money Services Business Owner", "Cash-Intensive Business Owner",
             "Precious Metals Dealer", "Unemployed"],
}
# Fictional country risk tiers for the demo (not a real sanctions/risk list)
COUNTRIES = {"low": ["US"] * 20 + ["CA", "GB", "DE"],
             "med": ["MX", "BR", "TR", "PH"],
             "high": ["Country X", "Country Y"]}
SOURCES = ["Salary", "Salary", "Salary", "Business Income", "Savings", "Investments",
           "Gift", "Other"]

def pick(tier_weights, table):
    tier = random.choices(list(tier_weights), weights=tier_weights.values())[0]
    return random.choice(table[tier])

customers = []
for i in range(N_CUSTOMERS):
    dob = fake.date_of_birth(minimum_age=18, maximum_age=80)
    occ = pick({"low": 80, "med": 15, "high": 5}, OCCUPATIONS)
    income = {"Student": 15000, "Retired": 35000, "Unemployed": 8000}.get(
        occ, random.randint(30000, 180000))
    customers.append(dict(
        customer_id=f"C{i:05d}",
        name=fake.name(),
        dob=dob,
        dob_on_id=dob,                       # matches unless we plant a mismatch
        email=fake.unique.email(),
        phone=fake.unique.numerify("###-###-####"),
        id_number=fake.unique.bothify("ID-########"),
        address=fake.street_address() + ", " + fake.city() + ", " + fake.state_abbr(),
        country=pick({"low": 92, "med": 6, "high": 2}, COUNTRIES),
        occupation=occ,
        annual_income=income,
        source_of_funds=random.choice(SOURCES),
        expected_monthly_volume=round(income / 12 * random.uniform(0.2, 0.6), -2),
        doc_id_uploaded=True,
        doc_proof_of_address=random.random() > 0.03,
        pep_flag=random.random() < 0.004,    # fictional PEP flag
        signup_date=START - timedelta(days=random.randint(0, 365)),
        signup_device=fake.unique.bothify("DEV-??####").upper(),
        planted_issue="",
    ))
cust = pd.DataFrame(customers)

def plant(idx, label):
    cust.loc[idx, "planted_issue"] = cust.loc[idx, "planted_issue"].str.cat(
        [label] * len(idx), sep="|").str.strip("|")

# ---- Planted KYC issues -------------------------------------------------
ids = list(cust.index); random.shuffle(ids)
take = lambda n: [ids.pop() for _ in range(n)]

# 1) Mule rings: groups of 4-8 accounts sharing phone/device/ID, recent signups
rings = []
for r in range(25):
    members = take(random.randint(4, 8))
    rings.append(members)
    shared_phone = cust.loc[members[0], "phone"]
    shared_dev = cust.loc[members[0], "signup_device"]
    for m in members:
        if random.random() < 0.7: cust.loc[m, "phone"] = shared_phone
        if random.random() < 0.6: cust.loc[m, "signup_device"] = shared_dev
        cust.loc[m, "signup_date"] = START - timedelta(days=random.randint(0, 20))
        cust.loc[m, "occupation"] = random.choice(["Student", "Unemployed", "Freelancer"])
    plant(members, "mule_ring")

# 2) Shared ID number across different names
for _ in range(15):
    a, b = take(2)
    cust.loc[b, "id_number"] = cust.loc[a, "id_number"]
    plant([a, b], "shared_id")

# 3) DOB on application doesn't match DOB on ID
for m in take(60):
    cust.loc[m, "dob_on_id"] = cust.loc[m, "dob"] + timedelta(days=random.choice([365, 730, -365, 31]))
    plant([m], "dob_mismatch")

# 4) PO box as residential address
for m in take(40):
    cust.loc[m, "address"] = f"PO Box {random.randint(100, 9999)}, {fake.city()}, {fake.state_abbr()}"
    plant([m], "po_box")

# 5) Missing ID document
for m in take(50):
    cust.loc[m, "doc_id_uploaded"] = False
    plant([m], "missing_id_doc")

# 6) Shared email across accounts
for _ in range(20):
    a, b = take(2)
    cust.loc[b, "email"] = cust.loc[a, "email"]
    plant([a, b], "shared_email")

# ---- Transactions --------------------------------------------------------
txns, tid = [], 0
def add(cid, ts, ttype, amt, counterparty="", device=None):
    global tid
    txns.append(dict(txn_id=f"T{tid:07d}", customer_id=cid, ts=ts, type=ttype,
                     amount=round(amt, 2), counterparty=counterparty,
                     device=device or cust.loc[int(cid[1:]), "signup_device"],
                     is_fraud=0, pattern=""))
    tid += 1

for _, c in cust.iterrows():
    monthly = max(c.expected_monthly_volume, 300)
    n = random.randint(4, 25)
    for _ in range(n):
        ts = START + timedelta(days=random.uniform(0, DAYS))
        ttype = random.choices(["deposit", "card_payment", "transfer_out", "withdrawal"],
                               [35, 40, 15, 10])[0]
        amt = random.lognormvariate(4.5, 1.0) * (monthly / 2500)
        add(c.customer_id, ts, ttype, max(amt, 5))

def mark(n, pattern):
    for t in txns[-n:]:
        t["is_fraud"], t["pattern"] = 1, pattern

# Pattern A: mule rings funnel money to one collector, rapid in/out
for members in rings:
    collector = cust.loc[members[0], "customer_id"]
    day0 = START + timedelta(days=random.randint(10, 80))
    for m in members[1:]:
        cid = cust.loc[m, "customer_id"]
        amt = random.uniform(1500, 4800)
        ts = day0 + timedelta(hours=random.uniform(0, 48))
        delay = timedelta(minutes=random.choice([random.randint(5, 120)] * 3 + [random.randint(120, 1800)]))
        add(cid, ts, "deposit", amt); add(cid, ts + delay, "transfer_out",
                                          amt * random.uniform(0.85, 0.99), counterparty=collector)
        mark(2, "mule_funnel")
    add(collector, day0 + timedelta(days=3), "withdrawal",
        random.uniform(6000, 20000)); mark(1, "mule_funnel")

# Pattern B: structuring — repeated cash deposits just under $10k
for m in random.sample(range(N_CUSTOMERS), 30):
    cid = cust.loc[m, "customer_id"]; d0 = START + timedelta(days=random.randint(0, 75))
    n_dep = random.randint(2, 6)
    for k in range(n_dep):
        add(cid, d0 + timedelta(days=k * random.uniform(0.5, 3)), "cash_deposit",
            random.uniform(8000, 9950))
    mark(n_dep, "structuring")

# Pattern C: payout after new device + payout-method change (account takeover)
for m in random.sample(range(N_CUSTOMERS), 40):
    cid = cust.loc[m, "customer_id"]; ts = START + timedelta(days=random.randint(5, 85))
    newdev = fake.bothify("DEV-??####").upper()
    add(cid, ts, "payout_method_change", 0, device=newdev)
    add(cid, ts + timedelta(hours=random.choice([random.uniform(0.2, 6)] * 3 + [random.uniform(6, 40)])), "withdrawal",
        random.uniform(1200, 7000), device=newdev); mark(2, "ato_payout")

# ---- Legitimate look-alike activity (what makes monitoring hard) ----------
legit_pool = [m for m in range(N_CUSTOMERS) if cust.loc[m, "planted_issue"] == ""]
random.shuffle(legit_pool)
lp = lambda n: [legit_pool.pop() for _ in range(n)]

# L1: paycheck in, rent/bills out the same day (looks like rapid in/out)
for m in lp(250):
    cid = cust.loc[m, "customer_id"]
    for _ in range(random.randint(1, 3)):
        ts = START + timedelta(days=random.uniform(0, DAYS)); amt = random.uniform(1000, 4500)
        add(cid, ts, "deposit", amt)
        add(cid, ts + timedelta(hours=random.uniform(0.3, 30)), "transfer_out",
            amt * random.uniform(0.8, 1.0), counterparty="LANDLORD/BILLER")

# L2: genuine cash businesses making regular large cash deposits
for m in lp(25):
    cust.loc[m, "occupation"] = random.choice(["Restaurant Owner", "Cash-Intensive Business Owner"])
    cid = cust.loc[m, "customer_id"]
    for _ in range(random.randint(3, 8)):
        add(cid, START + timedelta(days=random.uniform(0, DAYS)), "cash_deposit",
            random.uniform(4000, 9990))

# L3: customer gets a new phone, updates payout method, withdraws
for m in lp(120):
    cid = cust.loc[m, "customer_id"]; ts = START + timedelta(days=random.uniform(0, DAYS))
    newdev = fake.bothify("DEV-??####").upper()
    add(cid, ts, "payout_method_change", 0, device=newdev)
    add(cid, ts + timedelta(hours=random.uniform(0.5, 72)), "withdrawal",
        random.uniform(300, 4000), device=newdev)

# L4: family members sending money to one relative (looks like a funnel)
for _ in range(20):
    fam = lp(random.randint(3, 5)); recv = cust.loc[fam[0], "customer_id"]
    d0 = START + timedelta(days=random.uniform(0, DAYS - 10))
    for m in fam[1:]:
        add(cust.loc[m, "customer_id"], d0 + timedelta(days=random.uniform(0, 6)),
            "transfer_out", random.uniform(100, 1500), counterparty=recv)

tx = pd.DataFrame(txns).sort_values("ts").reset_index(drop=True)
cust.to_csv("data/customers.csv", index=False)
tx.to_csv("data/transactions.csv", index=False)
print(f"customers: {len(cust):,}  (with planted KYC issues: {(cust.planted_issue!='').sum()})")
print(f"transactions: {len(tx):,}  (labeled fraud: {tx.is_fraud.sum():,})")
print("saved -> data/customers.csv, data/transactions.csv")
