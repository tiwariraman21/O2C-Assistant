"""Synthetic SAP ECC data set for the O2C demo.

All dates are stored as day offsets from today (0 = today, -30 = thirty days ago)
so the data set always looks current. Nothing here is real Eaton data.
"""
import random

CUSTOMERS = [
    ("C100010", "Northfield Switchgear Ltd", "Electrical", "GB", "GBP", 30, 400000, "good"),
    ("C100020", "Rheinwerk Antriebstechnik GmbH", "Industrial", "DE", "EUR", 45, 350000, "slow"),
    ("C100030", "Meridian Power Systems Inc", "Electrical", "US", "USD", 30, 500000, "chronic"),
    ("C100040", "Sahyadri Auto Components Pvt Ltd", "Mobility", "IN", "INR", 60, 30000000, "mixed"),
    ("C100050", "Aerolane Aftermarket Services", "Aerospace", "US", "USD", 45, 450000, "slow"),
    ("C100060", "Kestrel Data Centers LLC", "Electrical", "US", "USD", 30, 600000, "good"),
    ("C100070", "Volta Truck and Bus AB", "Mobility", "SE", "EUR", 60, 300000, "chronic"),
    ("C100080", "Pacific Rim Hydraulics Pte", "Industrial", "SG", "USD", 30, 250000, "mixed"),
    ("C100090", "Bharat Panel Builders", "Electrical", "IN", "INR", 45, 20000000, "slow"),
    ("C100100", "Castellan Aero Structures", "Aerospace", "FR", "EUR", 60, 400000, "good"),
    ("C100110", "Great Lakes Utilities Co-op", "Electrical", "US", "USD", 30, 550000, "mixed"),
    # deliberately incomplete master data (test scenario 12)
    ("C100120", "Orion Filtration Works", "Filtration", "", "USD", 30, None, "chronic"),
]
MATERIALS = [
    ("Moulded-case circuit breaker 250 A", 420), ("Online UPS 6 kVA", 3900),
    ("Low-voltage switchgear assembly", 28500), ("Busway section 2000 A", 5200),
    ("Hydraulic hose assembly", 95), ("Heavy-duty clutch kit", 1150),
    ("EV traction fuse 500 V", 38), ("Fuel pump overhaul kit (aerospace)", 7400),
    ("Engine valve set", 260), ("Filtration element 10 micron", 140),
    ("Variable frequency drive 30 kW", 3100), ("Panelboard 42-circuit", 1900),
]
DISPUTES = ["Open dispute – pricing difference", "Open dispute – short shipment claim", "Open dispute – damaged goods"]
BLOCKS = ["Credit block", "Delivery block – export control check", "Incomplete order data – pricing",
          "Billing block – price approval pending"]
UNBILLED = ["Billing block on order", "Pricing condition incomplete", "Proof of delivery not confirmed",
            "Billing due list not processed", "Export documents pending"]
DELAYS = ["Component shortage at plant", "Production order behind schedule", "Carrier capacity",
          "Quality hold on finished goods"]


def build(seed: int = 20261208) -> dict:
    R = random.Random(seed)
    ri, pick = R.randint, R.choice
    customers = [dict(id=a[0], name=a[1], seg=a[2], country=a[3], cur=a[4], terms=a[5], limit=a[6], beh=a[7],
                      email="" if a[0] == "C100120" else "ap@" + a[1].split(" ")[0].lower() + ".example")
                 for a in CUSTOMERS]

    invoices, inv_seq, acc_seq = [], 90001200, 1400003000
    for c in customers:
        sc = 80 if c["cur"] == "INR" else 1
        for _ in range(ri(6, 9)):
            date = -ri(8, 210)
            due = date + c["terms"]
            amt = float(ri(800, 9500) * 10 * sc)
            beh = c["beh"]
            late = (ri(-6, 3) if beh == "good" else ri(4, 28) if beh == "slow" else ri(25, 75) if beh == "chronic"
                    else (ri(-3, 2) if R.random() < .5 else ri(10, 40)))
            never = (beh == "chronic" and R.random() < .3) or (beh == "slow" and R.random() < .12)
            clr = due + late if (not never and due + late <= -1) else None
            open_amt = amt if clr is None else 0.0
            dispute = ""
            if clr is None and R.random() < .18:
                open_amt = round(amt * ri(30, 70) / 100, 2)
            if clr is None and due < -10 and R.random() < .2:
                dispute = pick(DISPUTES)
            invoices.append(dict(no=str(inv_seq), acc=str(acc_seq), cust=c["id"], cur=c["cur"], date=date, due=due,
                                 amt=amt, open=open_amt, clr=clr, dispute=dispute))
            inv_seq += 1
            acc_seq += 1

    payments = []

    def add(cust, cur, amt, ref, date):
        payments.append(dict(id="BS-%d" % (1401 + len(payments)), cust=cust, cur=cur, amt=round(amt, 2), ref=ref,
                             date=date, review="Proposed"))

    full = [i for i in invoices if i["clr"] is None and i["open"] == i["amt"]]
    used, state = set(), {"off": 0}

    def grab(n):
        for k in range(len(customers)):
            c = customers[(k + state["off"]) % len(customers)]
            lst = [i for i in full if i["cust"] == c["id"] and i["no"] not in used]
            if len(lst) >= n:
                state["off"] += k + 1
                for i in lst[:n]:
                    used.add(i["no"])
                return lst[:n]
        return None

    g = grab(1)
    if g:  # exact match, then the same payment again (duplicate reference)
        add(g[0]["cust"], g[0]["cur"], g[0]["amt"], "INV %s PAYMENT" % g[0]["no"], -2)
        add(g[0]["cust"], g[0]["cur"], g[0]["amt"], "INV %s PAYMENT" % g[0]["no"], -1)
    g = grab(2)
    if g:
        add(g[0]["cust"], g[0]["cur"], g[0]["amt"] + g[1]["amt"], "REMIT %s / %s" % (g[0]["no"], g[1]["no"]), -3)
    g = grab(1)
    if g:
        add(g[0]["cust"], g[0]["cur"], g[0]["amt"], "WIRE TRANSFER THANK YOU", -1)
    g = grab(1)
    if g:
        add(g[0]["cust"], g[0]["cur"], g[0]["amt"] * 0.98, "%s LESS FREIGHT DEDUCTION" % g[0]["no"], -4)
    g = grab(1)
    if g:
        add(g[0]["cust"], g[0]["cur"], g[0]["amt"] * 0.5, "PART PAYMENT INV %s" % g[0]["no"], -6)
    add(None, "USD", 12345.67, "TRF 8841-XK REMITTER UNKNOWN", -2)
    g = grab(3)
    if g:
        add(g[0]["cust"], g[0]["cur"], sum(i["amt"] for i in g), "BULK SETTLEMENT NOV", -5)
    g = grab(1)
    if g:
        add(g[0]["cust"], "EUR" if g[0]["cur"] == "USD" else "USD", g[0]["amt"], "PAYMENT %s" % g[0]["no"], -7)
    g = grab(1)
    if g:
        add(g[0]["cust"], g[0]["cur"], g[0]["amt"] + 500, "INV %s" % g[0]["no"], -3)
    add("C100080", "USD", 7777.77, "ON ACCOUNT", -9)
    g = grab(1)
    if g:
        add(g[0]["cust"], g[0]["cur"], g[0]["amt"], "SETTLEMENT %s" % g[0]["no"], -8)
    g = grab(1)
    if g:
        add(None, g[0]["cur"], g[0]["amt"], "PAYMENT RECEIVED", -10)
    g = grab(1)
    if g:
        add(g[0]["cust"], g[0]["cur"], g[0]["amt"], "REF %s" % g[0]["no"], 0)

    orders = []
    for i in range(56):
        c, m = pick(customers), pick(MATERIALS)
        qty = ri(2, 60)
        val = round(qty * m[1] * (80 if c["cur"] == "INR" else 1), 2)
        r = R.random()
        o = dict(no=str(10045000 + i * 3), cust=c["id"], cur=c["cur"], mat=m[0], plant="DM0%d" % ri(1, 4), qty=qty,
                 val=val, od=0, conf=0, block="", **{"del": ""}, gi=None, bill="", billD=None, billVal=None, reason="")
        dn, bn = str(80031000 + i * 2), str(90050000 + i)
        if r < .38 or .80 <= r < .86:
            o["conf"] = -ri(5, 70)
            o["del"] = dn
            o["gi"] = min(o["conf"] + ri(-3, 2), -1)
            o["billD"] = min(o["gi"] + ri(0, 3), 0)
            o["bill"], o["billVal"] = bn, val
            if r >= .80:
                o["billVal"] = round(val * (1 + pick([-1, 1]) * ri(3, 8) / 100), 2)
                o["reason"] = "Billing document value differs from order net value"
        elif r < .52:
            o["conf"] = -ri(3, 40)
            o["del"] = dn
            o["gi"] = min(o["conf"] + ri(-2, 2), -1)
            o["reason"] = pick(UNBILLED)
        elif r < .66:
            o["conf"] = -ri(1, 25)
            if R.random() < .5:
                o["del"] = dn
            o["reason"] = pick(DELAYS)
        elif r < .80:
            o["conf"] = ri(-6, 25)
            o["block"] = pick(BLOCKS)
            o["reason"] = o["block"]
        else:
            o["conf"] = ri(1, 45)
            if R.random() < .4:
                o["del"] = dn
        o["od"] = min(o["conf"], 0) - ri(14, 45)
        orders.append(o)

    return dict(customers=customers, invoices=invoices, payments=payments, orders=orders)
