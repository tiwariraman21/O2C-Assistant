"""Deterministic O2C business rules. No LLM, no framework dependency.

Everything an agent states as a figure comes from this module, so it can be reused
unchanged behind REST, an MCP server or a Joule tool.
"""
import re
from datetime import date, timedelta

DEFAULTS = dict(b1=30, b2=60, b3=90, riskDays=60, lateRatio=50, avgLate=15, expoPct=50, grace=3,
                wAmt=50, wAge=30, wHist=20, tol=3, billDelay=3, riskWindow=7)
FX = dict(USD=1, EUR=1.08, GBP=1.27, INR=0.012)  # demo conversion rates only


def ct(v): return int(round(v * 100))
def rnd(v): return int(v + 0.5) if v >= 0 else -int(-v + 0.5)
def num(v): return f"{v:,.2f}"
def k0(v): return f"{rnd(v):,}"
def usd(v, cur): return v * FX[cur]
def fd(n): return "–" if n is None else (date.today() + timedelta(days=n)).strftime("%d %b %Y")
def iso(n): return None if n is None else (date.today() + timedelta(days=n)).isoformat()


RECS = {
    "Exact match": "Propose clearing against the listed invoice(s). A cash applicator posts it in SAP after review.",
    "Short payment / deduction": "Propose clearing with a residual item for the difference; route the deduction to the dispute owner for a reason code.",
    "Partial payment": "Propose a partial-payment assignment; the invoice stays open for the remainder. Include it in the next collection follow-up.",
    "Overpayment": "Propose clearing the invoice and leaving the excess on account; confirm with the customer whether it relates to another invoice.",
    "Combination match": "Amount equals a combination of open items with no reference given. Confirm the allocation with the customer before clearing.",
    "Ambiguous": "More than one open item fits. Ask the customer for remittance detail before clearing.",
    "Currency mismatch": "Do not clear. Verify the payment currency and exchange-rate treatment with treasury.",
    "Customer mismatch": "Do not clear. The invoice referenced belongs to a different account – check for a group payer relationship.",
    "Reference already cleared": "Referenced invoice is already cleared – treat as possible duplicate payment.",
    "Amount-only candidate": "Payer unknown. Candidate found on amount only – identify the remitter with the bank before any assignment.",
    "Possible duplicate": "Hold. Same reference and amount as an earlier receipt – confirm with the customer and prepare a refund or on-account decision.",
    "Unmatched": "Leave unapplied. Request remittance advice from the customer or identify the remitter with the bank.",
}


class Engine:
    def __init__(self, data: dict, cfg: dict):
        self.C, self.INV, self.PAY, self.SO = data["customers"], data["invoices"], data["payments"], data["orders"]
        self.cfg = cfg

    # ---------- helpers ----------
    def cby(self, cid): return next((c for c in self.C if c["id"] == cid), None)

    def cname(self, cid):
        if not cid:
            return "Unidentified payer"
        c = self.cby(cid)
        return c["name"] if c else cid

    def buckets(self):
        g = self.cfg
        return ["Not due", f"1–{g['b1']}", f"{g['b1'] + 1}–{g['b2']}", f"{g['b2'] + 1}–{g['b3']}", f">{g['b3']}"]

    def bucket(self, i):
        if i["open"] <= 0:
            return "Cleared"
        d, b = -i["due"], self.buckets()
        g = self.cfg
        return b[0] if d <= 0 else b[1] if d <= g["b1"] else b[2] if d <= g["b2"] else b[3] if d <= g["b3"] else b[4]

    def inv_row(self, i):
        return {**i, "inr": round(usd(i["open"], i["cur"]) / FX["INR"], 2), "name": self.cname(i["cust"]), "days": -i["due"] if i["open"] > 0 and i["due"] < 0 else 0,
                "bucket": self.bucket(i),
                "status": "Cleared" if i["clr"] is not None else "Partially paid" if i["open"] < i["amt"] else "Open",
                "late": i["clr"] - i["due"] if i["clr"] is not None else None}

    def inv_rows(self): return [self.inv_row(i) for i in self.INV]

    # ---------- AR and collections ----------
    def ar(self):
        g, rows = self.cfg, []
        for c in self.C:
            iv = [i for i in self.INV if i["cust"] == c["id"]]
            op = [i for i in iv if i["open"] > 0]
            ov = [i for i in op if i["due"] < 0]
            cl = [i for i in iv if i["clr"] is not None]
            out, ovd = round(sum(i["open"] for i in op), 2), round(sum(i["open"] for i in ov), 2)
            maxd = max((-i["due"] for i in ov), default=0)
            late_n = len([i for i in cl if i["clr"] - i["due"] > g["grace"]])
            lr = rnd(late_n / len(cl) * 100) if cl else 0
            avg = rnd(sum(max(0, i["clr"] - i["due"]) for i in cl) / len(cl)) if cl else 0
            disp = len([i for i in op if i["dispute"]])
            expo = rnd(out / c["limit"] * 100) if c["limit"] else None
            T = lambda b: "Triggered" if b else "Not triggered"
            rules = [
                dict(rule=f"Oldest overdue item ≥ {g['riskDays']} days", val=f"{maxd} days", hit=T(maxd >= g["riskDays"])),
                dict(rule=f"Late-payment ratio ≥ {g['lateRatio']}% (minimum 3 cleared invoices)",
                     val=f"{lr}% of {len(cl)} cleared invoices" if len(cl) >= 3 else f"Not enough history ({len(cl)} cleared)",
                     hit=T(len(cl) >= 3 and lr >= g["lateRatio"])),
                dict(rule=f"Average days late ≥ {g['avgLate']}", val=f"{avg} days", hit=T(avg >= g["avgLate"])),
                dict(rule=f"Outstanding ≥ {g['expoPct']}% of credit limit",
                     val="Credit limit missing – rule not evaluated" if expo is None else f"{expo}% of limit",
                     hit=T(expo is not None and expo >= g["expoPct"])),
            ]
            hits = len([r for r in rules if r["hit"] == "Triggered"])
            dq = []
            if not c["email"]:
                dq.append("contact email missing")
            if c["limit"] is None:
                dq.append("credit limit missing")
            if not c["country"]:
                dq.append("country missing")
            rows.append(dict(id=c["id"], name=c["name"], seg=c["seg"], cur=c["cur"], out=out, ovd=ovd,
                             ovdUsd=usd(ovd, c["cur"]), outUsd=usd(out, c["cur"]), maxd=maxd, cleared=len(cl),
                             lateN=late_n, lr=lr, avg=avg, disp=disp, expo=expo, rules=rules, hits=hits,
                             risk="High" if hits >= 2 else "Medium" if hits == 1 else "Low", dq="; ".join(dq)))
        mx = max([1] + [r["ovdUsd"] for r in rows])
        for r in rows:
            r["sAmt"] = rnd(r["ovdUsd"] / mx * g["wAmt"])
            r["sAge"] = rnd(min(r["maxd"] / g["b3"], 1) * g["wAge"]) if g["b3"] else 0
            r["sHist"] = rnd(r["lr"] / 100 * g["wHist"])
            r["score"] = r["sAmt"] + r["sAge"] + r["sHist"]
            r["action"] = ("No collection action – nothing overdue" if r["ovd"] <= 0
                           else "Resolve open dispute with sales / customer service before dunning" if r["disp"]
                           else "Escalate to credit manager; collector call this week" if r["maxd"] > g["b3"]
                           else "Collector call plus formal reminder" if r["maxd"] > g["b2"]
                           else "Send reminder email and confirm payment date" if r["maxd"] > g["b1"]
                           else "Courtesy reminder")
        return sorted(rows, key=lambda r: -r["score"])

    def ageing(self):
        iv = [i for i in self.INV if i["open"] > 0]
        out = []
        for b in self.buckets():
            lst = [i for i in iv if self.bucket(i) == b]
            out.append(dict(bucket=b, count=len(lst), usd=rnd(sum(usd(i["open"], i["cur"]) for i in lst))))
        return out

    def email_body(self, cid):
        c = self.cby(cid)
        ov = sorted([r for r in self.inv_rows() if r["cust"] == cid and r["days"] > 0], key=lambda r: -r["days"])
        if not c or not ov:
            return None
        firm = ov[0]["days"] >= self.cfg["riskDays"]
        dis = [i for i in ov if i["dispute"]]
        lines = "\n".join(f"  {i['no']}   due {fd(i['due'])}   {c['cur']} {num(i['open'])}   ({i['days']} days overdue)" for i in ov)
        return (f"To: {c['email'] or '[contact email missing in customer master]'}\n"
                f"Subject: Overdue account – {c['name']} ({c['id']})\n\nDear Accounts Payable team,\n\n"
                f"Our records show the following invoice(s) on your account are past their due date:\n\n{lines}\n\n"
                f"Total overdue: {c['cur']} {num(sum(i['open'] for i in ov))}\n\n"
                + (f"We are aware of an open query on invoice {', '.join(i['no'] for i in dis)}; it is being reviewed "
                   f"separately and is listed here for completeness.\n\n" if dis else "")
                + ("These items are now significantly overdue. Please confirm the payment date by return, or let us know "
                   "what is preventing payment." if firm else
                   "Could you confirm when payment is scheduled, or let us know if you need copies of any documents?")
                + "\n\nKind regards,\n[Collector name]\nAccounts Receivable")

    # ---------- cash application ----------
    @staticmethod
    def _subset(cands, target):
        t, c, best = ct(target), cands[:14], []

        def go(s, acc, lst):
            if best or len(lst) > 4:
                return
            if acc == t and len(lst) > 1:
                best.append(list(lst))
                return
            if acc > t:
                return
            for i in range(s, len(c)):
                go(i + 1, acc + ct(c[i]["open"]), lst + [c[i]])

        go(0, 0, [])
        return best[0] if best else None

    def match(self, p, pool=None):
        pool = self.PAY if pool is None else pool
        g, ev = self.cfg, []
        open_items = [i for i in self.INV if i["open"] > 0]
        refs = list(dict.fromkeys(re.findall(r"\b9\d{7}\b", p["ref"])))
        ref_inv = [x for x in (next((i for i in self.INV if i["no"] == n), None) for n in refs) if x]
        typ, conf, invs = "Unmatched", 0, []
        P = lambda b: "Pass" if b else "Fail"
        ev.append(dict(rule="Customer identified", ok=P(p["cust"]),
                       d=f"{self.cname(p['cust'])} ({p['cust']})" if p["cust"] else "Payer not identified on the bank statement line"))
        ev.append(dict(rule="Invoice reference in remittance text", ok=P(ref_inv),
                       d=", ".join(i["no"] for i in ref_inv) if ref_inv else f"No known invoice number recognised in “{p['ref']}”"))
        if ref_inv:
            invs = ref_inv
            s = round(sum(i["open"] for i in invs), 2)
            cur_ok = all(i["cur"] == p["cur"] for i in invs)
            cust_ok = (not p["cust"]) or all(i["cust"] == p["cust"] for i in invs)
            diff = ct(p["amt"]) - ct(s)
            ev.append(dict(rule="Currency equals invoice currency", ok=P(cur_ok), d=f"Payment {p['cur']} vs invoice {invs[0]['cur']}"))
            ev.append(dict(rule="Referenced invoice belongs to paying customer", ok=P(cust_ok),
                           d="Same customer account" if cust_ok else f"Invoice is on account {invs[0]['cust']}"))
            ev.append(dict(rule="Amount equals open amount of referenced invoice(s)", ok=P(diff == 0 and cur_ok),
                           d=f"Payment {num(p['amt'])} vs open {num(s)} (difference {num(diff / 100)})"))
            if not cur_ok:
                typ, conf = "Currency mismatch", 30
            elif not cust_ok:
                typ, conf = "Customer mismatch", 40
            elif s == 0:
                typ, conf = "Reference already cleared", 20
            elif diff == 0:
                typ, conf = "Exact match", 98
            elif diff < 0 and -diff / ct(s) * 100 <= g["tol"]:
                typ, conf = "Short payment / deduction", 85
            elif diff < 0:
                typ, conf = "Partial payment", 75
            else:
                typ, conf = "Overpayment", 70
        elif p["cust"]:
            c = [i for i in open_items if i["cust"] == p["cust"] and i["cur"] == p["cur"]]
            ex = [i for i in c if ct(i["open"]) == ct(p["amt"])]
            if len(ex) == 1:
                invs, typ, conf = ex, "Exact match", 88
            elif len(ex) > 1:
                invs, typ, conf = ex, "Ambiguous", 55
            else:
                cb = self._subset(c, p["amt"])
                if cb:
                    invs, typ, conf = cb, "Combination match", 72
                else:
                    near = [i for i in c if p["amt"] < i["open"] and (i["open"] - p["amt"]) / i["open"] * 100 <= g["tol"]]
                    if len(near) == 1:
                        invs, typ, conf = near, "Short payment / deduction", 62
            ev.append(dict(rule="Amount equals open item(s) of the customer", ok=P(invs),
                           d=(f"Sum of {len(invs)} open items equals the payment" if typ == "Combination match"
                              else f"{len(invs)} open items carry the same amount" if typ == "Ambiguous"
                              else "Candidate " + ", ".join(i["no"] for i in invs)) if invs
                           else f"No open item or combination (up to 4 items) equals {num(p['amt'])}"))
        else:
            ex = [i for i in open_items if i["cur"] == p["cur"] and ct(i["open"]) == ct(p["amt"])]
            if ex:
                invs, typ, conf = ex, "Amount-only candidate", 40
            ev.append(dict(rule="Amount equals an open item on any account", ok=P(ex),
                           d=", ".join(f"{i['no']} ({self.cname(i['cust'])})" for i in ex) if ex
                           else "No open item with this amount and currency"))
        dup = next((q for q in pool if q is not p and q["id"] < p["id"] and q["ref"] and q["ref"] == p["ref"]
                    and ct(q["amt"]) == ct(p["amt"]) and q["cust"] == p["cust"]), None)
        ev.append(dict(rule="Duplicate payment reference check", ok=P(not dup),
                       d=f"Same reference and amount as earlier receipt {dup['id']}" if dup
                       else "No earlier receipt with the same reference and amount"))
        if dup:
            typ, conf = "Possible duplicate", min(conf, 25)
        return dict(type=typ, conf=conf, invs=[i["no"] for i in invs],
                    diff=round(p["amt"] - sum(i["open"] for i in invs), 2) if invs else None,
                    ev=ev, rec=RECS[typ], dup=dup["id"] if dup else None)

    def pay_rows(self):
        out = []
        for p in self.PAY:
            m = self.match(p)
            out.append({**p, "name": self.cname(p["cust"]), "type": m["type"], "conf": m["conf"],
                        "invs": ", ".join(m["invs"]), "diff": m["diff"]})
        return out

    def parse_remittance(self, text):
        low = text.lower()
        m = re.search(r"C\d{6}", text)
        cid = m.group(0) if m and self.cby(m.group(0)) else next(
            (c["id"] for c in self.C if c["name"].split(" ")[0].lower() in low), None)
        m = re.search(r"\b(USD|EUR|GBP|INR)\b", text)
        cur = m.group(1) if m else (self.cby(cid)["cur"] if cid else "USD")
        tm = re.search(r"total[^\d\n-]*([\d,]+\.\d{2})", text, re.I)
        nums = [float(x.replace(",", "")) for x in re.findall(r"[\d,]+\.\d{2}", text)]
        amt = float(tm.group(1).replace(",", "")) if tm else (max(nums) if nums else 0.0)
        refs = " ".join(re.findall(r"\b9\d{7}\b", text)) or "(no invoice numbers found)"
        p = dict(id="REMIT", cust=cid, cur=cur, amt=amt, ref=refs, date=0, review="Proposed")
        return p, self.match(p, pool=[])

    # ---------- order process ----------
    def so_x(self, o):
        g, x = self.cfg, []
        if o["block"]:
            x.append("Blocked")
        if o["conf"] < 0 and o["gi"] is None:
            x.append("Delayed delivery")
        if o["gi"] is not None and not o["bill"] and -o["gi"] > g["billDelay"]:
            x.append("Unbilled delivery")
        if o["bill"] and ct(o["billVal"]) != ct(o["val"]):
            x.append("Billing discrepancy")
        if o["gi"] is None and 0 <= o["conf"] <= g["riskWindow"] and (o["block"] or not o["del"]):
            x.append("At risk")
        return x

    def so_rec(self, o, x):
        if "Blocked" in x:
            b = o["block"]
            return ("Credit team to review the customer exposure (see AR position). Release decision stays with the credit team in SAP." if b.startswith("Credit")
                    else "Trade compliance to complete the export control check before the delivery can be created." if b.startswith("Delivery")
                    else "Customer service to complete the missing pricing data on the order." if b.startswith("Incomplete")
                    else "Pricing owner to approve the price so that the billing block can be reviewed.")
        if "Delayed delivery" in x:
            return f"Planner to confirm a new date for “{o['reason']}”; customer service to inform the customer of the revised commitment."
        if "Unbilled delivery" in x:
            return f"Billing team to resolve “{o['reason']}” and include the delivery in the next billing run."
        if "Billing discrepancy" in x:
            return "Compare order pricing with the billing document; raise a credit or debit memo request if the difference is confirmed."
        if "At risk" in x:
            return f"Confirmed date is within {self.cfg['riskWindow']} days and no delivery exists – expedite picking or agree a new date with the customer."
        return "No action – order is progressing normally."

    def so_rows(self):
        out = []
        for o in self.SO:
            x = self.so_x(o)
            out.append({**o, "name": self.cname(o["cust"]),
                        "stage": "Billed" if o["bill"] else "Goods issued" if o["gi"] is not None else "Delivery created" if o["del"] else "Order open",
                        "exc": ", ".join(x) or "None", "x": x, "rec": self.so_rec(o, x),
                        "days": -o["conf"] if "Delayed delivery" in x else -o["gi"] if "Unbilled delivery" in x else None,
                        "valUsd": usd(o["val"], o["cur"])})
        return out

    def cycle(self):
        a = [o for o in self.SO if o["gi"] is not None]
        b = [o for o in self.SO if o["bill"]]
        c = [i for i in self.INV if i["clr"] is not None]
        av = lambda lst, f: round(sum(f(x) for x in lst) / len(lst), 1) if lst else 0
        return [dict(stage="Order → goods issue", days=av(a, lambda o: o["gi"] - o["od"]), n=len(a), src="Sales orders, deliveries"),
                dict(stage="Goods issue → billing", days=av(b, lambda o: o["billD"] - o["gi"]), n=len(b), src="Deliveries, billing documents"),
                dict(stage="Invoice → cash", days=av(c, lambda i: i["clr"] - i["date"]), n=len(c), src="FI-AR cleared items")]

    # ---------- test scenarios and independent checks ----------
    def tests(self):
        a, p, so, iv = self.ar(), self.pay_rows(), self.so_rows(), self.inv_rows()
        n = lambda t: [o for o in so if t in o["x"]]
        curs = [dict(c=c) for c in dict.fromkeys(i["cur"] for i in self.INV)] + \
               [dict(c="mismatch " + x["id"]) for x in p if x["type"] == "Currency mismatch"]
        T = [("Fully paid invoice", [i for i in iv if i["status"] == "Cleared"], lambda i: i["no"], "Excluded from open and overdue totals"),
             ("Overdue invoice", [i for i in iv if i["days"] > 0], lambda i: f"{i['no']} ({i['days']} days)", "Days overdue and bucket from due date"),
             ("Partially paid invoice", [i for i in iv if i["status"] == "Partially paid"], lambda i: i["no"], "Open amount below invoice amount"),
             ("Unmatched incoming payment", [x for x in p if x["type"] == "Unmatched"], lambda x: x["id"], "No customer, reference or amount match"),
             ("Duplicate payment reference", [x for x in p if x["type"] == "Possible duplicate"], lambda x: x["id"], "Same reference, amount and customer as an earlier receipt"),
             ("Customer with repeated delays", [r for r in a if r["cleared"] >= 3 and r["lr"] >= self.cfg["lateRatio"]], lambda r: r["name"], "Late ratio rule"),
             ("Blocked sales order", n("Blocked"), lambda o: o["no"], "Block indicator"),
             ("Delayed delivery", n("Delayed delivery"), lambda o: o["no"], "Confirmed date passed, no goods issue"),
             ("Delivered but unbilled order", n("Unbilled delivery"), lambda o: o["no"], "Goods issue older than threshold, no billing document"),
             ("Billing discrepancy", n("Billing discrepancy"), lambda o: o["no"], "Billing value differs from order value"),
             ("Multiple currencies", curs, lambda x: x["c"], "Document currency kept; mismatch flagged in matching"),
             ("Missing or inconsistent customer data", [r for r in a if r["dq"]], lambda r: f"{r['name']} – {r['dq']}", "Affected rules skipped and flagged")]
        rows = [dict(n=k + 1, s=t[0], rule=t[3], count=len(t[1]), ex=", ".join(t[2](x) for x in t[1][:3]),
                     res="Covered" if t[1] else "Not covered") for k, t in enumerate(T)]
        direct = round(sum(usd(i["open"], i["cur"]) for i in self.INV), 2)
        agg = round(sum(r["outUsd"] for r in a), 2)
        age = sum(r["usd"] for r in self.ageing())
        bad_cl = len([i for i in iv if i["status"] == "Cleared" and i["days"] > 0])
        bad_ex = len([x for x in p if x["type"] == "Exact match" and x["diff"] != 0])
        P = lambda b: "Pass" if b else "Fail"
        checks = [dict(c="Σ invoice open amounts = Σ customer outstanding", a="$" + num(direct), b="$" + num(agg), r=P(abs(direct - agg) < 0.01)),
                  dict(c="Σ ageing buckets = total outstanding (rounded per bucket)", a="$" + k0(age), b="$" + k0(direct), r=P(abs(age - direct) <= 5)),
                  dict(c="No cleared invoice appears in the overdue list", a=f"{bad_cl} found", b="0 expected", r=P(bad_cl == 0)),
                  dict(c="Every exact match has zero difference", a=f"{bad_ex} found", b="0 expected", r=P(bad_ex == 0))]
        return dict(rows=rows, checks=checks)
