"""Agent tools: stable, stateless, read-only capabilities with JSON contracts.

Each tool returns {text, cols, rows, src}. `cols` describes the record fields
(k = key, l = label, t = m money | i integer | d date offset | b status).
"""
from .rules import Engine, num, k0, usd, iso

C = {
    "cust": [dict(k="id", l="Customer"), dict(k="name", l="Name"), dict(k="cur", l="Cur"), dict(k="out", l="Outstanding", t="m"),
             dict(k="ovd", l="Overdue", t="m"), dict(k="maxd", l="Oldest (days)", t="i"), dict(k="risk", l="Risk", t="b"),
             dict(k="score", l="Priority", t="i"), dict(k="action", l="Next action")],
    "inv": [dict(k="no", l="Invoice"), dict(k="name", l="Customer"), dict(k="date", l="Invoice date", t="d"), dict(k="due", l="Due date", t="d"),
            dict(k="cur", l="Cur"), dict(k="amt", l="Amount", t="m"), dict(k="open", l="Open", t="m"), dict(k="inr", l="Open (INR)", t="m"), dict(k="days", l="Days overdue", t="i"),
            dict(k="bucket", l="Ageing"), dict(k="status", l="Status", t="b"), dict(k="dispute", l="Dispute")],
    "hist": [dict(k="id", l="Customer"), dict(k="name", l="Name"), dict(k="cleared", l="Cleared invoices", t="i"), dict(k="lateN", l="Paid late", t="i"),
             dict(k="lr", l="Late ratio %", t="i"), dict(k="avg", l="Avg days late", t="i"), dict(k="risk", l="Risk", t="b")],
    "pay": [dict(k="id", l="Receipt"), dict(k="date", l="Value date", t="d"), dict(k="name", l="Customer"), dict(k="cur", l="Cur"),
            dict(k="amt", l="Amount", t="m"), dict(k="ref", l="Remittance text"), dict(k="type", l="Match result", t="b"),
            dict(k="conf", l="Conf. %", t="i"), dict(k="invs", l="Suggested invoice(s)"), dict(k="review", l="Review", t="b")],
    "so": [dict(k="no", l="Sales order"), dict(k="name", l="Customer"), dict(k="mat", l="Material"), dict(k="plant", l="Plant"), dict(k="cur", l="Cur"),
           dict(k="val", l="Net value", t="m"), dict(k="conf", l="Confirmed date", t="d"), dict(k="stage", l="Stage"),
           dict(k="exc", l="Exception", t="b"), dict(k="days", l="Days", t="i"), dict(k="reason", l="Reason")],
    "ev": [dict(k="rule", l="Rule"), dict(k="ok", l="Result", t="b"), dict(k="d", l="Evidence")],
    "rl": [dict(k="rule", l="Rule (configurable)"), dict(k="val", l="Observed value"), dict(k="hit", l="Result", t="b")],
}
S1 = "SAP ECC mock adapter · FI-AR open and cleared items, customer master"
S2 = "SAP ECC mock adapter · bank statement lines, FI-AR open items"
S3 = "SAP ECC mock adapter · sales orders, deliveries, billing documents"
CID = {"type": "string", "description": "Customer number, e.g. C100030"}


def _outstanding(E: Engine, a, ctx):
    r = sorted(E.ar(), key=lambda x: -x["ovdUsd"])
    if a.get("customer_id"):
        r = [x for x in r if x["id"] == a["customer_id"]]
    t = [x for x in r if x["ovd"] > 0]
    text = ("Overdue balances, highest first (ranked on USD equivalent at demo rates):\n"
            + "\n".join(f"{i + 1}. {x['name']} – {x['cur']} {num(x['ovd'])}, oldest item {x['maxd']} days" for i, x in enumerate(t[:3]))
            + f"\n\n{len(t)} of {len(r)} customers have overdue items.") if t else "No overdue balances found."
    return dict(text=text, cols=C["cust"], rows=r, src=S1)


def _overdue(E, a, ctx):
    d = int(a.get("min_days") or 1)
    r = [i for i in E.inv_rows() if i["days"] >= d]
    if a.get("customer_id"):
        r = [i for i in r if i["cust"] == a["customer_id"]]
    r.sort(key=lambda i: -i["days"])
    tot = sum(usd(i["open"], i["cur"]) for i in r)
    nd = len([i for i in r if i["dispute"]])
    return dict(text=f"{len(r)} open invoice(s) are overdue by " + (f"more than {d - 1} days" if d > 1 else "at least 1 day")
                + f", about USD {k0(tot)} in total." + (f" {nd} carry an open dispute." if nd else ""),
                cols=C["inv"], rows=r, src=S1)


def _history(E, a, ctx):
    r = sorted(E.ar(), key=lambda x: -x["lr"])
    if a.get("customer_id"):
        r = [x for x in r if x["id"] == a["customer_id"]]
    lim = E.cfg["lateRatio"]
    rep = [x for x in r if x["cleared"] >= 3 and x["lr"] >= lim]
    text = (f"{len(rep)} customer(s) meet the repeated-delay rule (late ratio ≥ {lim}% on at least 3 cleared invoices):\n"
            + "\n".join(f"• {x['name']} – {x['lateN']} of {x['cleared']} paid late, average {x['avg']} days late" for x in rep)
            ) if rep else "No customer meets the repeated-delay rule."
    return dict(text=text, cols=C["hist"], rows=r, src="SAP ECC mock adapter · FI-AR cleared items")


def _priorities(E, a, ctx):
    g = E.cfg
    r = [x for x in E.ar() if x["ovd"] > 0][: int(a.get("top") or 5)]
    return dict(text=f"Collection priorities, ranked by score (overdue amount {g['wAmt']} / age {g['wAge']} / payment history {g['wHist']}):\n"
                + "\n".join(f"{i + 1}. {x['name']} – score {x['score']}, {x['cur']} {num(x['ovd'])} overdue → {x['action']}" for i, x in enumerate(r)),
                cols=C["cust"], rows=r, src=S1)


def _ageing(E, a, ctx):
    r = E.ageing()
    return dict(text="Open receivables by ageing bucket (USD equivalent at demo rates):\n"
                + "\n".join(f"• {x['bucket'] if x['bucket'] == 'Not due' else x['bucket'] + ' days'}: USD {k0(x['usd'])} ({x['count']} items)" for x in r),
                cols=[dict(k="bucket", l="Bucket (days)"), dict(k="count", l="Items", t="i"), dict(k="usd", l="USD equivalent", t="i")], rows=r, src=S1)


def _explain(E, a, ctx):
    x = next((r for r in E.ar() if r["id"] == a.get("customer_id")), None)
    if not x:
        return dict(text="Customer not found.", rows=[])
    return dict(text=f"{x['name']} is classified {x['risk'].upper()} risk: {x['hits']} of 4 rules triggered (2 or more = High, 1 = Medium).\n"
                f"Priority score {x['score']} = amount {x['sAmt']} + age {x['sAge']} + history {x['sHist']}."
                + (f"\nData quality: {x['dq']}." if x["dq"] else "") + f"\nRecommended: {x['action']}.",
                cols=C["rl"], rows=x["rules"], src=S1)


def _email(E, a, ctx):
    cid = a.get("customer_id")
    body = E.email_body(cid)
    if not body:
        return dict(text=f"{E.cname(cid)} has no overdue items, so no follow-up email was drafted.", rows=[])
    d = ctx["store"].add_draft(cid, body, ctx.get("role", "system"))
    return dict(text=f"Draft {d['id']} created for {E.cname(cid)} and placed in the Approval Inbox. Nothing has been sent.\n\n{body}",
                rows=[], src=S1, draft_id=d["id"])


def _unmatched(E, a, ctx):
    r = [p for p in E.pay_rows() if p["type"] in ("Unmatched", "Amount-only candidate")]
    return dict(text=f"{len(r)} incoming payment(s) have no reliable match. {len([p for p in r if not p['cust']])} of them have no identified payer.",
                cols=C["pay"], rows=r, src=S2)


def _match(E, a, ctx):
    p = next((x for x in E.PAY if x["id"] == a.get("payment_id")), None)
    if not p:
        return dict(text=f"Give a receipt number such as {E.PAY[0]['id']}, or paste a remittance advice in the Remittance tab.", rows=[])
    m = E.match(p)
    return dict(text=f"{p['id']} · {p['cur']} {num(p['amt'])} · {E.cname(p['cust'])}\nResult: {m['type']} – confidence {m['conf']}%"
                + (f"\nSuggested invoice(s): {', '.join(m['invs'])}" if m["invs"] else "") + f"\nRecommendation: {m['rec']}",
                cols=C["ev"], rows=m["ev"], src=S2)


def _short(E, a, ctx):
    r = [p for p in E.pay_rows() if p["type"].startswith("Short")]
    return dict(text=f"{len(r)} short payment(s) / deduction(s) within the {E.cfg['tol']}% tolerance:\n"
                + "\n".join(f"• {p['id']} {p['name']} – short by {p['cur']} {num(-p['diff'])}" for p in r), cols=C["pay"], rows=r, src=S2)


def _partial(E, a, ctx):
    r = [p for p in E.pay_rows() if p["type"] == "Partial payment"]
    pi = [i for i in E.INV if 0 < i["open"] < i["amt"]]
    names = list(dict.fromkeys(E.cname(i["cust"]) for i in pi))
    return dict(text=f"{len(r)} incoming payment(s) cover only part of the referenced invoice.\nIn the AR ledger, {len(pi)} invoice(s) are already "
                f"partially paid, across {len(names)} customers: {', '.join(names[:5])}.", cols=C["pay"], rows=r, src=S2)


def _exceptions(E, a, ctx):
    r = [p for p in E.pay_rows() if p["type"] != "Exact match"]
    g = {}
    for p in r:
        g[p["type"]] = g.get(p["type"], 0) + 1
    return dict(text=f"{len(r)} of {len(E.PAY)} receipts need review:\n" + "\n".join(f"• {k}: {v}" for k, v in g.items()),
                cols=C["pay"], rows=r, src=S2)


def _blocked(E, a, ctx):
    r = [o for o in E.so_rows() if o["block"]]
    g = {}
    for o in r:
        g[o["block"]] = g.get(o["block"], 0) + 1
    return dict(text=f"{len(r)} sales order(s) are blocked, about USD {k0(sum(o['valUsd'] for o in r))} of order value:\n"
                + "\n".join(f"• {k}: {v}" for k, v in g.items()), cols=C["so"], rows=r, src=S3)


def _delayed(E, a, ctx):
    r = sorted([o for o in E.so_rows() if "Delayed delivery" in o["x"]], key=lambda o: -o["days"])
    return dict(text=f"{len(r)} order(s) are past the confirmed delivery date with no goods issue. Longest delay: "
                + (f"{r[0]['days']} days (order {r[0]['no']}, {r[0]['name']})" if r else "none") + ".", cols=C["so"], rows=r, src=S3)


def _unbilled(E, a, ctx):
    r = sorted([o for o in E.so_rows() if "Unbilled delivery" in o["x"]], key=lambda o: -o["days"])
    return dict(text=f"{len(r)} delivered order(s) are not billed more than {E.cfg['billDelay']} days after goods issue – about USD "
                f"{k0(sum(o['valUsd'] for o in r))} of unbilled value.", cols=C["so"], rows=r, src=S3)


def _billing_delay(E, a, ctx):
    g = {}
    for o in [o for o in E.so_rows() if "Unbilled delivery" in o["x"]]:
        x = g.setdefault(o["reason"], dict(reason=o["reason"], count=0, usd=0.0, d=0))
        x["count"] += 1
        x["usd"] += o["valUsd"]
        x["d"] += o["days"]
    r = sorted([dict(reason=x["reason"], count=x["count"], usd=round(x["usd"]), avg=round(x["d"] / x["count"])) for x in g.values()],
               key=lambda x: -x["usd"])
    text = ("Billing delay reasons, by unbilled value:\n" + "\n".join(
        f"{i + 1}. {x['reason']} – {x['count']} order(s), USD {k0(x['usd'])}, average {x['avg']} days since goods issue" for i, x in enumerate(r))
            ) if r else "No billing delays beyond the threshold."
    return dict(text=text, cols=[dict(k="reason", l="Reason"), dict(k="count", l="Orders", t="i"), dict(k="usd", l="USD equivalent", t="i"),
                                 dict(k="avg", l="Avg days since GI", t="i")], rows=r, src=S3)


def _at_risk(E, a, ctx):
    r = sorted([o for o in E.so_rows() if "At risk" in o["x"] or "Delayed delivery" in o["x"]], key=lambda o: o["conf"])
    return dict(text=f"{len(r)} order(s) are at risk of missing or have already missed the customer commitment: "
                f"{len([o for o in r if 'Delayed delivery' in o['x']])} already late, {len([o for o in r if 'At risk' in o['x']])} due within "
                f"{E.cfg['riskWindow']} days with a block or no delivery created.", cols=C["so"], rows=r, src=S3)


def _cycle(E, a, ctx):
    r = E.cycle()
    return dict(text=f"Average order-to-cash cycle time: {round(sum(x['days'] for x in r), 1)} days.\n"
                + "\n".join(f"• {x['stage']}: {x['days']} days (n={x['n']})" for x in r),
                cols=[dict(k="stage", l="Stage"), dict(k="days", l="Avg days", t="i"), dict(k="n", l="Documents", t="i"), dict(k="src", l="Source")],
                rows=r, src=S3)


def T(ag, desc, run, inp=None, req=(), side_effect=False, out=None):
    return dict(ag=ag, desc=desc, run=run, input=inp or {}, required=list(req), side_effect=side_effect, out=out)


TOOLS = {
    "get_customer_outstanding": T("ar", "Outstanding and overdue balance per customer, in document currency.", _outstanding, {"customer_id": CID}),
    "get_overdue_invoices": T("ar", "Open invoices past their due date, optionally at or above a minimum number of days overdue.", _overdue,
                              {"min_days": {"type": "integer", "default": 1, "description": "Minimum days overdue, inclusive"}, "customer_id": CID}),
    "analyse_customer_payment_history": T("ar", "Payment behaviour per customer from cleared invoices: late ratio and average days late.", _history, {"customer_id": CID}),
    "identify_collection_priorities": T("ar", "Ranked collection worklist using the configurable priority score.", _priorities,
                                        {"top": {"type": "integer", "default": 5}}),
    "get_ageing_analysis": T("ar", "Open receivables by ageing bucket.", _ageing),
    "explain_risk_classification": T("ar", "Rule-by-rule explanation of a customer's risk class.", _explain, {"customer_id": CID}, ["customer_id"]),
    "draft_collection_email": T("ar", "Draft a collection follow-up email for human review. Never sends.", _email, {"customer_id": CID}, ["customer_id"],
                                side_effect=True, out={"draft_id": "string", "status": "string", "body": "string"}),
    "get_unmatched_payments": T("cash", "Incoming payments with no reliable invoice match.", _unmatched),
    "match_incoming_payment": T("cash", "Run deterministic matching for one receipt and return evidence and confidence.", _match,
                                {"payment_id": {"type": "string", "description": "Receipt number, e.g. BS-1401"}}, ["payment_id"]),
    "identify_short_payments": T("cash", "Receipts paid short within tolerance, treated as deductions.", _short),
    "identify_partial_payments": T("cash", "Receipts covering only part of an invoice, plus invoices already partially paid.", _partial),
    "get_matching_exceptions": T("cash", "All receipts that are not an exact match, including duplicate references.", _exceptions),
    "get_blocked_sales_orders": T("proc", "Sales orders with a credit, delivery, billing or incompletion block.", _blocked),
    "get_delayed_deliveries": T("proc", "Orders past the confirmed delivery date with no goods issue.", _delayed),
    "identify_unbilled_deliveries": T("proc", "Goods-issued deliveries not billed within the configured billing delay.", _unbilled),
    "analyse_billing_delay": T("proc", "Unbilled deliveries grouped by reason.", _billing_delay),
    "get_orders_at_risk": T("proc", "Open orders likely to miss, or already past, the confirmed customer date.", _at_risk),
    "get_o2c_cycle_time": T("proc", "Average days per order-to-cash stage.", _cycle),
}


def input_schema(name):
    t = TOOLS[name]
    return {"type": "object", "properties": t["input"], "required": t["required"]}


def public_records(res):
    """Records for the REST/Joule contract: only declared fields, dates as ISO strings."""
    cols = res.get("cols") or []
    return [{c["k"]: (iso(r.get(c["k"])) if c.get("t") == "d" else r.get(c["k"])) for c in cols} for r in res.get("rows", [])]


def contracts(E: Engine):
    ty = lambda c: "number" if c.get("t") in ("m", "i") else "string (date)" if c.get("t") == "d" else "string"
    out = []
    for name, t in TOOLS.items():
        if t["out"]:
            schema = t["out"]
        else:
            res = t["run"](E, {"customer_id": E.C[2]["id"], "payment_id": E.PAY[0]["id"]}, {})
            schema = {"summary": "string", "source": "string",
                      "records": {"type": "array", "items": {c["k"]: ty(c) for c in res.get("cols") or []}}}
        out.append(dict(name=name, ag=t["ag"], desc=t["desc"], input_schema=input_schema(name), output_schema=schema,
                        needs_approval=t["side_effect"]))
    return out
