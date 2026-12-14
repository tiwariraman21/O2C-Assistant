"""Application store: audit records, email drafts, review decisions and rule values.

SQLite keeps the demo dependency-free. The platform design calls for PostgreSQL;
the four tables here map one-to-one onto that schema.
"""
import json
import sqlite3
import threading
from datetime import datetime

from .rules import DEFAULTS


class Store:
    def __init__(self, path: str):
        self.db = sqlite3.connect(path, check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.lock = threading.Lock()
        with self.lock:
            self.db.executescript("""
            create table if not exists audit(id integer primary key autoincrement, ts text, role text, agent text, tool text, input text, result text, status text);
            create table if not exists draft(id integer primary key autoincrement, cust text, body text, status text, created_by text);
            create table if not exists review(payment_id text primary key, status text);
            create table if not exists rule(k text primary key, v real);
            """)
            self.db.commit()

    def _x(self, sql, args=()):
        with self.lock:
            cur = self.db.execute(sql, args)
            self.db.commit()
            return cur

    # audit
    def log(self, role, agent, tool, inp, result, status="OK"):
        self._x("insert into audit(ts,role,agent,tool,input,result,status) values(?,?,?,?,?,?,?)",
                (datetime.now().strftime("%d/%m/%Y, %H:%M:%S"), role, agent, tool, json.dumps(inp, ensure_ascii=False), result, status))

    def audit(self, limit=500):
        rows = self._x("select * from audit order by id desc limit ?", (limit,)).fetchall()
        return [dict(id="AUD-%04d" % r["id"], ts=r["ts"], role=r["role"], agent=r["agent"], tool=r["tool"], input=r["input"],
                     result=r["result"], status=r["status"]) for r in rows]

    # drafts
    @staticmethod
    def _d(r): return dict(id="EM-%03d" % r["id"], cust=r["cust"], body=r["body"], status=r["status"], by=r["created_by"])

    def add_draft(self, cust, body, by):
        cur = self._x("insert into draft(cust,body,status,created_by) values(?,?,?,?)", (cust, body, "Draft – pending review", by))
        return self.draft("EM-%03d" % cur.lastrowid)

    def drafts(self): return [self._d(r) for r in self._x("select * from draft order by id desc").fetchall()]

    def draft(self, did):
        r = self._x("select * from draft where id=?", (int(did.split("-")[1]),)).fetchone()
        return self._d(r) if r else None

    def set_draft(self, did, status, body):
        self._x("update draft set status=?, body=? where id=?", (status, body, int(did.split("-")[1])))

    # payment proposal reviews
    def reviews(self): return {r["payment_id"]: r["status"] for r in self._x("select * from review").fetchall()}

    def set_review(self, pid, status): self._x("insert or replace into review values(?,?)", (pid, status))

    # rules
    def cfg(self):
        c = dict(DEFAULTS)
        for r in self._x("select * from rule").fetchall():
            if r["k"] in c:
                c[r["k"]] = int(r["v"]) if float(r["v"]).is_integer() else r["v"]
        return c

    def set_rule(self, k, v): self._x("insert or replace into rule values(?,?)", (k, v))

    def reset_rules(self): self._x("delete from rule")
