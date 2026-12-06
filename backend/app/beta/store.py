import asyncio
import hmac
import json
import re
import secrets
import sqlite3
import time
from contextlib import closing

from ..core import APIError, sha256

MiB = 1024 * 1024
DEFAULTS = {
    "researchDaily": 8, "geminiDaily": 16, "globalGeminiDaily": 100,
    "geminiTokensDaily": 2_000_000, "globalGeminiTokensDaily": 8_000_000,
    "uploadsDaily": 20, "fileBytes": 6 * MiB, "storageBytes": 128 * MiB,
    "scienceActive": 3, "dockingDaily": 3, "externalDaily": 200, "globalExternalDaily": 1600,
}
MAXIMUM = {
    "researchDaily": 50, "geminiDaily": 150, "globalGeminiDaily": 2000,
    "geminiTokensDaily": 20_000_000, "globalGeminiTokensDaily": 100_000_000,
    "uploadsDaily": 100, "fileBytes": 8 * MiB, "storageBytes": 512 * MiB,
    "scienceActive": 8, "dockingDaily": 25, "externalDaily": 1000, "globalExternalDaily": 12000,
}
GLOBAL = {"geminiDaily": "globalGeminiDaily", "geminiTokensDaily": "globalGeminiTokensDaily",
          "externalDaily": "globalExternalDaily"}
IDENTITY = re.compile(r"[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}\Z")
EMAIL = re.compile(r"[^\s@]{1,64}@[a-z0-9](?:[a-z0-9.-]{0,185}[a-z0-9])?\.[a-z0-9]{2,24}\Z")
SQL = """
CREATE TABLE IF NOT EXISTS accounts(
    id TEXT PRIMARY KEY, email TEXT UNIQUE NOT NULL, role TEXT NOT NULL, status TEXT NOT NULL,
    created INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS invitations(
    email TEXT PRIMARY KEY, state TEXT NOT NULL, expires INTEGER NOT NULL, created INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS sessions(
    digest TEXT PRIMARY KEY, account TEXT NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
    seen INTEGER NOT NULL, expires INTEGER NOT NULL);
CREATE INDEX IF NOT EXISTS sessions_account ON sessions(account);
CREATE TABLE IF NOT EXISTS scopes(
    owner TEXT PRIMARY KEY, account TEXT NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
    practice TEXT NOT NULL, UNIQUE(account,practice));
CREATE TABLE IF NOT EXISTS limits(
    resource TEXT PRIMARY KEY, value INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS counters(
    subject TEXT NOT NULL, resource TEXT NOT NULL, window INTEGER NOT NULL,
    total INTEGER NOT NULL, PRIMARY KEY(subject,resource,window));
CREATE INDEX IF NOT EXISTS counters_window ON counters(window);
CREATE TABLE IF NOT EXISTS model_usage(
    day INTEGER NOT NULL, account TEXT NOT NULL, kind TEXT NOT NULL,
    observed INTEGER NOT NULL DEFAULT 0, input INTEGER NOT NULL DEFAULT 0, output INTEGER NOT NULL DEFAULT 0,
    reasoning INTEGER NOT NULL DEFAULT 0, priced INTEGER NOT NULL DEFAULT 0, usd REAL NOT NULL DEFAULT 0,
    PRIMARY KEY(day,account,kind));
CREATE TABLE IF NOT EXISTS model_reservations(
    id TEXT PRIMARY KEY, account TEXT NOT NULL, day INTEGER NOT NULL,
    tokens INTEGER NOT NULL CHECK(tokens > 0), settled INTEGER NOT NULL DEFAULT 0);
CREATE INDEX IF NOT EXISTS model_reservations_day ON model_reservations(day);
CREATE TABLE IF NOT EXISTS audit(
    id INTEGER PRIMARY KEY, time INTEGER NOT NULL, action TEXT NOT NULL, actor TEXT NOT NULL, target TEXT NOT NULL);
"""


def email_address(value):
    if not isinstance(value, str) or not EMAIL.fullmatch(value.strip().lower()):
        raise APIError(400, "Enter a valid email address.")
    return value.strip().lower()


def exceeded(resource):
    return APIError(429, "The beta allowance for this operation was reached.", "BETA_LIMIT_" + resource)


class BetaStore:
    def __init__(self, path, secret, admins, defaults=None, *, idle=1800, lifetime=28800, clock=time.time):
        self.path = path
        self.key = bytes.fromhex(secret)
        self.admins = admins
        self.defaults = {**DEFAULTS, **(defaults or {})}
        self.idle, self.lifetime, self.clock = idle, lifetime, clock
        self.slots = asyncio.Semaphore(8)
        self.pruned = 0

    @property
    def now(self):
        return int(self.clock())

    def sign(self, text):
        return hmac.digest(self.key, text.encode(), "sha256").hex()

    def connect(self):
        db = sqlite3.connect(self.path, timeout=4)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        return db

    async def start(self):
        def setup():
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with closing(self.connect()) as db:
                db.execute("PRAGMA journal_mode=WAL")
                db.executescript(SQL)
            self.path.chmod(0o600)
        await asyncio.to_thread(setup)

    async def reconcile_roles(self):
        def work(db):
            for row in db.execute("SELECT id,email,role FROM accounts WHERE status IN ('active','disabled')").fetchall():
                role = "admin" if row["email"] in self.admins else "researcher"
                if role != row["role"]:
                    db.execute("UPDATE accounts SET role=? WHERE id=?", (role, row["id"]))
                    db.execute("DELETE FROM sessions WHERE account=?", (row["id"],))
                    self.audit(db, "operator_role_updated", "operator", row["id"])
        await self.run(work, write=True)

    async def run(self, operation, *, write=False):
        def execute():
            with closing(self.connect()) as db, db:
                if write:
                    db.execute("BEGIN IMMEDIATE")
                return operation(db)
        async with self.slots:
            return await asyncio.to_thread(execute)

    def audit(self, db, action, actor, target=""):
        db.execute("INSERT INTO audit(time,action,actor,target) VALUES(?,?,?,?)",
                   (self.now, action, actor, target))

    async def prune(self):
        if self.now < self.pruned + 3600:
            return
        now = self.now
        def work(db):
            db.execute("DELETE FROM sessions WHERE expires<=? OR seen<=?", (now, now - self.idle))
            db.execute("DELETE FROM counters WHERE window>0 AND window<?", (now - 90 * 86400,))
            db.execute("DELETE FROM model_usage WHERE day<?", (now - 90 * 86400,))
            db.execute("DELETE FROM model_reservations WHERE day<?", (now - 2 * 86400,))
            db.execute("DELETE FROM audit WHERE time<?", (now - 90 * 86400,))
        await self.run(work, write=True)
        self.pruned = now

    async def approved(self, email, mode):
        def work(db):
            current = db.execute("SELECT status FROM accounts WHERE email=?", (email,)).fetchone()
            if current:
                return current["status"] == "active" and mode == "email"
            if email in self.admins:
                return mode == "invite"
            invite = db.execute("SELECT state,expires FROM invitations WHERE email=?", (email,)).fetchone()
            return mode == "invite" and bool(invite and invite["state"] in {"pending", "sent"} and invite["expires"] > self.now)
        return await self.run(work)

    async def allow_contact(self, email):
        return await self.approved(email, "email") or await self.approved(email, "invite")

    async def invite(self, actor, email, action="send"):
        def work(db):
            invited = db.execute("SELECT state,created FROM invitations WHERE email=?", (email,)).fetchone()
            if email in self.admins or db.execute("SELECT 1 FROM accounts WHERE email=?", (email,)).fetchone():
                raise APIError(409, "This email already belongs to a beta account or operator.")
            if action == "revoke":
                if not invited:
                    raise APIError(404, "Invitation not found.")
                db.execute("UPDATE invitations SET state='revoked' WHERE email=?", (email,))
            else:
                if invited and invited["state"] in {"pending", "sent"} and invited["created"] > self.now - 60:
                    raise APIError(429, "Wait a minute before resending this invitation.")
                if not invited and db.execute("SELECT count(*) FROM invitations").fetchone()[0] >= 200:
                    raise APIError(409, "The beta invitation roster is full.")
                db.execute("""INSERT INTO invitations VALUES(?,'pending',?,?)
                    ON CONFLICT(email) DO UPDATE SET state='pending',expires=excluded.expires,created=excluded.created""",
                    (email, self.now + 86400, self.now))
            self.audit(db, "invite_" + action, actor, self.sign("email:" + email))
        await self.run(work, write=True)

    async def sent(self, email):
        await self.run(lambda db: db.execute("UPDATE invitations SET state='sent' WHERE email=? AND state='pending'",
                                             (email,)).rowcount, write=True)

    async def session(self, user_id, email, mode):
        now = self.now
        raw = secrets.token_hex(32)
        def work(db):
            current = db.execute("SELECT * FROM accounts WHERE id=?", (user_id,)).fetchone()
            if current:
                if current["status"] != "active" or current["email"] != email or mode != "email":
                    raise APIError(401, "Sign-in could not be verified.")
            else:
                invite = db.execute("SELECT state,expires FROM invitations WHERE email=?", (email,)).fetchone()
                approved = invite and invite["state"] in {"pending", "sent"} and invite["expires"] > now
                if mode != "invite" or not (email in self.admins or approved):
                    raise APIError(401, "Sign-in could not be verified.")
                if db.execute("SELECT 1 FROM accounts WHERE email=?", (email,)).fetchone():
                    raise APIError(401, "Sign-in could not be verified.")
                role = "admin" if email in self.admins else "researcher"
                db.execute("INSERT INTO accounts VALUES(?,?,?,'active',?)", (user_id, email, role, now))
                db.execute("UPDATE invitations SET state='accepted' WHERE email=?", (email,))
                self.audit(db, "accepted", user_id)
            db.execute("""DELETE FROM sessions WHERE account=? AND digest NOT IN
                (SELECT digest FROM sessions WHERE account=? ORDER BY seen DESC LIMIT 4)""", (user_id, user_id))
            db.execute("INSERT INTO sessions VALUES(?,?,?,?)", (sha256(raw), user_id, now, now + self.lifetime))
        await self.run(work, write=True)
        return raw

    async def authenticate(self, digest, *, touch=True):
        now = self.now
        def work(db):
            row = db.execute("""SELECT a.id,a.email,a.role,s.seen,s.expires FROM sessions s
                JOIN accounts a ON a.id=s.account WHERE s.digest=? AND a.status='active'
                AND s.seen>? AND s.expires>?""", (digest, now - self.idle, now)).fetchone()
            return dict(row) if row else None
        row = await self.run(work)
        if row and touch and now - row["seen"] >= min(60, self.idle // 4):
            await self.run(lambda db: db.execute("UPDATE sessions SET seen=? WHERE digest=? AND seen<?",
                                                 (now, digest, now)).rowcount, write=True)
        if row:
            return {key: row[key] for key in ("id", "email", "role")}
        return None

    async def logout(self, digest):
        if digest:
            await self.run(lambda db: db.execute("DELETE FROM sessions WHERE digest=?", (digest,)).rowcount, write=True)

    async def clear_sessions(self):
        def work(db):
            db.execute("DELETE FROM sessions")
            self.audit(db, "restored_sessions_revoked", "operator")
        await self.run(work, write=True)

    async def status(self, actor, target, status, *, self_service=False):
        def work(db):
            row = db.execute("SELECT status,role FROM accounts WHERE id=?", (target,)).fetchone()
            if not row:
                raise APIError(404, "Beta account not found.")
            if row["status"] in {"deletion_requested", "deleted"} or not self_service and row["role"] == "admin":
                raise APIError(409, "This account cannot be changed here.")
            db.execute("UPDATE accounts SET status=? WHERE id=?", (status, target))
            if status != "active":
                db.execute("DELETE FROM sessions WHERE account=?", (target,))
            self.audit(db, status, actor, target)
        await self.run(work, write=True)

    async def scope(self, account, practice=""):
        token = self.sign("workspace:v1:" + account + ":" + practice)
        owner = sha256(token)
        def present(db):
            return db.execute("SELECT owner FROM scopes WHERE account=? AND practice=?", (account, practice)).fetchone()
        existing = await self.run(present)
        if existing:
            if existing["owner"] != owner:
                raise APIError(503, "Restore the beta workspace secret before opening account data.")
            return token, owner
        def create(db):
            if match := present(db):
                if match["owner"] != owner:
                    raise APIError(503, "Restore the beta workspace secret before opening account data.")
                return
            if db.execute("SELECT count(*) FROM scopes WHERE account=?", (account,)).fetchone()[0] >= 24:
                raise APIError(429, "This account has reached its practice workspace limit.")
            db.execute("INSERT INTO scopes VALUES(?,?,?)", (owner, account, practice))
        await self.run(create, write=True)
        return token, owner

    async def account_for(self, owner):
        row = await self.run(lambda db: db.execute("""SELECT a.id FROM scopes s JOIN accounts a ON a.id=s.account
            WHERE s.owner=? AND a.status='active'""", (owner,)).fetchone())
        if not row:
            raise APIError(403, "This beta workspace is unavailable.", "BETA_INACTIVE")
        return row["id"]

    async def scopes(self, account):
        return await self.run(lambda db: [dict(row) for row in db.execute(
            "SELECT owner,practice FROM scopes WHERE account=? ORDER BY practice", (account,))])

    def current_limits(self, db):
        return {**self.defaults, **dict(db.execute("SELECT resource,value FROM limits").fetchall())}

    async def limit_values(self):
        return await self.run(self.current_limits)

    async def set_limits(self, actor, values):
        if not values or any(key not in MAXIMUM or type(value) is not int or not 0 <= value <= MAXIMUM[key]
                             for key, value in values.items()):
            raise APIError(400, "Supply supported numeric usage limits.")
        def work(db):
            db.executemany("INSERT INTO limits VALUES(?,?) ON CONFLICT(resource) DO UPDATE SET value=excluded.value",
                           values.items())
            self.audit(db, "limits_changed", actor, json.dumps(sorted(values)))
            return self.current_limits(db)
        return await self.run(work, write=True)

    async def throttle(self, subject, resource, limit, seconds):
        now = self.now
        def work(db):
            self.increment(db, self.sign(subject), resource, now - now % seconds, 1, limit)
        await self.run(work, write=True)

    @staticmethod
    def increment(db, subject, resource, window, amount, maximum):
        value = db.execute("""INSERT INTO counters(subject,resource,window,total)
            SELECT ?,?,?,? WHERE ?<=? ON CONFLICT(subject,resource,window) DO UPDATE SET total=total+excluded.total
            WHERE total+excluded.total<=? RETURNING total""",
            (subject, resource, window, amount, amount, maximum, maximum)).fetchone()
        if not value:
            raise exceeded(resource)

    def debit(self, db, account, debits, window, file_bytes=0):
        if not db.execute("SELECT 1 FROM accounts WHERE id=? AND status='active'", (account,)).fetchone():
            raise APIError(403, "This beta workspace is unavailable.", "BETA_INACTIVE")
        values = self.current_limits(db)
        if file_bytes > values["fileBytes"]:
            raise APIError(413, "The selected files exceed the beta upload size limit.", "BETA_FILE_LIMIT")
        for resource, amount in debits.items():
            if not amount:
                continue
            self.increment(db, account, resource, 0 if resource == "storageBytes" else window, amount, values[resource])
            if resource in GLOBAL:
                self.increment(db, "*", resource, window, amount, values[GLOBAL[resource]])

    async def charge(self, account, debits, *, file_bytes=0):
        window = self.now // 86400 * 86400
        await self.run(lambda db: self.debit(db, account, debits, window, file_bytes), write=True)

    async def reserve_model(self, account, tokens):
        attempt = secrets.token_hex(16)
        window = self.now // 86400 * 86400
        def work(db):
            self.debit(db, account, {"geminiDaily": 1, "geminiTokensDaily": tokens}, window)
            db.execute("INSERT INTO model_reservations(id,account,day,tokens) VALUES(?,?,?,?)",
                       (attempt, account, window, tokens))
        await self.run(work, write=True)
        return attempt

    async def record_model(self, account, attempt, receipt):
        incoming, outgoing, reasoning, cost = (receipt[name] for name in ("inputTokens", "outputTokens", "reasoningTokens", "estimatedUsd"))
        total = receipt["totalTokens"]
        known = incoming is not None and (outgoing is not None or receipt["kind"] == "embedding")
        if total is not None or known:
            total = max(total or 0, (incoming or 0) + (outgoing or 0) + (reasoning or 0))
        observed = any(value is not None for value in (incoming, outgoing, reasoning, total))

        def work(db):
            reservation = db.execute("""UPDATE model_reservations SET settled=1
                WHERE id=? AND account=? AND settled=0 RETURNING day,tokens""", (attempt, account)).fetchone()
            if not reservation:
                return
            day, reserved = reservation
            if total is not None:
                db.executemany("""UPDATE counters SET total=total+? WHERE subject=? AND window=?
                    AND resource='geminiTokensDaily'""", ((total - reserved, subject, day) for subject in (account, "*")))
            db.executemany("""INSERT INTO model_usage VALUES(?,?,?,?,?,?,?,?,?)
                ON CONFLICT(day,account,kind) DO UPDATE SET observed=observed+excluded.observed,
                input=input+excluded.input,output=output+excluded.output,reasoning=reasoning+excluded.reasoning,
                priced=priced+excluded.priced,usd=usd+excluded.usd""",
                ((day, subject, receipt["kind"], int(observed), incoming or 0, outgoing or 0, reasoning or 0,
                  int(cost is not None), cost or 0) for subject in (account, "*")))
        await self.run(work, write=True)

    async def usage(self, account=None):
        day = self.now // 86400 * 86400
        def work(db):
            where = "subject NOT IN ('*','') AND resource NOT LIKE 'auth_%'" if account is None else "subject=?"
            args = (day,) if account is None else (day, account)
            counts = dict(db.execute(f"""SELECT resource,sum(total) FROM counters
                WHERE window IN (0,?) AND {where} GROUP BY resource""", args).fetchall())
            if account is None:
                counts.update(dict(db.execute("SELECT resource,total FROM counters WHERE subject='*' AND window=?",
                                              (day,)).fetchall()))
            query = """SELECT coalesce(sum(observed),0) as tokenReceipts, coalesce(sum(input),0) as inputTokens,
                coalesce(sum(output),0) as outputTokens,coalesce(sum(reasoning),0) as reasoningTokens,
                coalesce(sum(priced),0) as pricedReceipts,sum(CASE WHEN priced>0 THEN usd ELSE NULL END) as estimatedUsd
                FROM model_usage WHERE day=? AND account=?"""
            rows = db.execute(query, (day, account or "*"))
            return {"from": day, "counts": counts, "gemini": dict(rows.fetchone()), "limits": self.current_limits(db)}
        return await self.run(work)

    async def roster(self):
        def work(db):
            rows = db.execute("SELECT id,email,role,status,created FROM accounts WHERE status!='deleted' ORDER BY created DESC LIMIT 200")
            invites = db.execute("SELECT email,state,expires,created FROM invitations ORDER BY created DESC LIMIT 200")
            return {"accounts": [dict(row) for row in rows], "invitations": [dict(row) for row in invites]}
        return await self.run(work)
