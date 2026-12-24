"""Users, plans, daily usage, payment gateways and plan orders (SQLite, same file as the duplicate guard)."""
import sqlite3
from contextlib import closing
from datetime import datetime, timedelta

from .config import settings

UNLIMITED = -1
KINDS = ("live", "future", "checks")
# key, name, price ($), days, live signals / day, future signals / day, checks / day, order in the list
DEFAULT_PLANS = (
    ("free", "FREE PLAN", 0, 0, 10, 7, 5, 0),
    ("starter", "STARTER PACKAGE", 15, 30, 30, 20, 15, 1),
    ("plus", "PLUS PACKAGE", 30, 30, 80, 50, 40, 2),
    ("infinity", "INFINITY PACKAGE", 60, 30, UNLIMITED, UNLIMITED, UNLIMITED, 3),
)
PLAN_FIELDS = ("name", "price", "days", "live", "future", "checks")
_ready: set[str] = set()


def _db():
    path = settings.db_path
    db = sqlite3.connect(path)
    db.row_factory = sqlite3.Row
    if path not in _ready:
        db.executescript("""
            CREATE TABLE IF NOT EXISTS users (uid INTEGER PRIMARY KEY, name TEXT, username TEXT,
                plan TEXT NOT NULL DEFAULT 'free', expires TEXT, joined TEXT);
            CREATE TABLE IF NOT EXISTS plans (key TEXT PRIMARY KEY, name TEXT, price REAL, days INTEGER,
                live INTEGER, future INTEGER, checks INTEGER, sort INTEGER);
            CREATE TABLE IF NOT EXISTS usage (uid INTEGER, day TEXT, kind TEXT, n INTEGER NOT NULL DEFAULT 0,
                PRIMARY KEY (uid, day, kind));
            CREATE TABLE IF NOT EXISTS gateways (id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT, number TEXT, info TEXT);
            CREATE TABLE IF NOT EXISTS orders (id INTEGER PRIMARY KEY AUTOINCREMENT, uid INTEGER, plan TEXT,
                gateway TEXT, number TEXT, trx TEXT, amount REAL, status TEXT NOT NULL DEFAULT 'pending',
                created TEXT, decided TEXT);
        """)
        db.executemany("INSERT OR IGNORE INTO plans VALUES (?,?,?,?,?,?,?,?)", DEFAULT_PLANS)
        db.execute("DELETE FROM usage WHERE day < ?", (_today(-3),))
        db.commit()
        _ready.add(path)
    return db


def _now() -> datetime:
    return datetime.now(settings.tz)


def _today(offset: int = 0) -> str:
    return (_now() + timedelta(days=offset)).strftime("%Y-%m-%d")


def is_admin(uid) -> bool:
    return uid in settings.admin_ids


# ------------------------------------------------------------------ users
def touch_user(uid: int, name: str = "", username: str = ""):
    with closing(_db()) as db, db:
        db.execute("INSERT OR IGNORE INTO users(uid, joined) VALUES (?, ?)", (uid, _now().isoformat()))
        if name or username:
            db.execute("UPDATE users SET name = ?, username = ? WHERE uid = ?", (name or "", username or "", uid))


def get_user(uid: int) -> dict:
    with closing(_db()) as db:
        row = db.execute("SELECT * FROM users WHERE uid = ?", (uid,)).fetchone()
        return dict(row) if row else {}


def user_count() -> int:
    with closing(_db()) as db:
        return db.execute("SELECT COUNT(*) FROM users").fetchone()[0]


def list_users(limit: int = 30, paid_only: bool = False) -> list[dict]:
    q = "SELECT * FROM users" + (" WHERE plan != 'free'" if paid_only else "") + " ORDER BY joined DESC LIMIT ?"
    with closing(_db()) as db:
        return [dict(r) for r in db.execute(q, (limit,))]


# ------------------------------------------------------------------ plans
def list_plans() -> list[dict]:
    with closing(_db()) as db:
        return [dict(r) for r in db.execute("SELECT * FROM plans ORDER BY sort")]


def get_plan(key: str) -> dict | None:
    with closing(_db()) as db:
        row = db.execute("SELECT * FROM plans WHERE key = ?", (key,)).fetchone()
        return dict(row) if row else None


def update_plan(key: str, field: str, value) -> bool:
    if field not in PLAN_FIELDS:
        return False
    with closing(_db()) as db, db:
        return db.execute(f"UPDATE plans SET {field} = ? WHERE key = ?", (value, key)).rowcount > 0


def user_plan(uid: int) -> tuple[dict, datetime | None]:
    """(plan, expiry). An expired or unknown plan falls back to the free plan."""
    touch_user(uid)
    with closing(_db()) as db, db:
        row = db.execute("SELECT plan, expires FROM users WHERE uid = ?", (uid,)).fetchone()
        key, expires = row["plan"], row["expires"]
        when = datetime.fromisoformat(expires) if expires else None
        plan = db.execute("SELECT * FROM plans WHERE key = ?", (key,)).fetchone()
        if key != "free" and (plan is None or (when is not None and when <= _now())):
            db.execute("UPDATE users SET plan = 'free', expires = NULL WHERE uid = ?", (uid,))
            key, when, plan = "free", None, None
        if plan is None:
            plan = db.execute("SELECT * FROM plans WHERE key = 'free'").fetchone()
        return dict(plan), when


def activate_plan(uid: int, key: str, days: int | None = None) -> datetime | None:
    """Give `uid` the plan. Buying the plan a user already has adds the days on top."""
    plan = get_plan(key)
    if plan is None:
        return None
    current, until = user_plan(uid)
    days = plan["days"] if days is None else days
    if key == "free" or days <= 0:
        when = None
    else:
        base = until if (current["key"] == key and until and until > _now()) else _now()
        when = base + timedelta(days=days)
    with closing(_db()) as db, db:
        db.execute("UPDATE users SET plan = ?, expires = ? WHERE uid = ?",
                   (key, when.isoformat() if when else None, uid))
    return when


# ------------------------------------------------------------------ daily usage
def used(uid: int, kind: str) -> int:
    with closing(_db()) as db:
        row = db.execute("SELECT n FROM usage WHERE uid = ? AND day = ? AND kind = ?", (uid, _today(), kind)).fetchone()
        return row["n"] if row else 0


def add_usage(uid: int, kind: str, n: int = 1):
    if n <= 0:
        return
    with closing(_db()) as db, db:
        db.execute("INSERT INTO usage(uid, day, kind, n) VALUES (?, ?, ?, ?) "
                   "ON CONFLICT(uid, day, kind) DO UPDATE SET n = n + excluded.n", (uid, _today(), kind, n))


def remaining(uid: int, kind: str) -> int | None:
    """How many more the user may take today. None = unlimited (admins and unlimited plans)."""
    if is_admin(uid):
        return None
    limit = user_plan(uid)[0][kind]
    if limit is None or limit < 0:
        return None
    return max(0, limit - used(uid, kind))


# ------------------------------------------------------------------ payment gateways
def list_gateways() -> list[dict]:
    with closing(_db()) as db:
        return [dict(r) for r in db.execute("SELECT * FROM gateways ORDER BY id")]


def get_gateway(gid: int) -> dict | None:
    with closing(_db()) as db:
        row = db.execute("SELECT * FROM gateways WHERE id = ?", (gid,)).fetchone()
        return dict(row) if row else None


def add_gateway(name: str, number: str, info: str = "") -> int:
    with closing(_db()) as db, db:
        return db.execute("INSERT INTO gateways(name, number, info) VALUES (?, ?, ?)", (name, number, info)).lastrowid


def delete_gateway(gid: int) -> bool:
    with closing(_db()) as db, db:
        return db.execute("DELETE FROM gateways WHERE id = ?", (gid,)).rowcount > 0


# ------------------------------------------------------------------ orders
def create_order(uid: int, plan_key: str, gateway: dict, trx: str) -> int | None:
    """New pending order. None when that TRX ID was already sent (and not rejected)."""
    plan = get_plan(plan_key)
    with closing(_db()) as db, db:
        dup = db.execute("SELECT 1 FROM orders WHERE lower(trx) = lower(?) AND status != 'rejected'", (trx,)).fetchone()
        if dup or plan is None:
            return None
        return db.execute(
            "INSERT INTO orders(uid, plan, gateway, number, trx, amount, created) VALUES (?,?,?,?,?,?,?)",
            (uid, plan_key, gateway["name"], gateway["number"], trx, plan["price"], _now().isoformat())).lastrowid


def get_order(oid: int) -> dict | None:
    with closing(_db()) as db:
        row = db.execute("SELECT * FROM orders WHERE id = ?", (oid,)).fetchone()
        return dict(row) if row else None


def pending_orders(limit: int = 20) -> list[dict]:
    with closing(_db()) as db:
        return [dict(r) for r in db.execute("SELECT * FROM orders WHERE status = 'pending' ORDER BY id LIMIT ?", (limit,))]


def has_pending_order(uid: int) -> bool:
    with closing(_db()) as db:
        return db.execute("SELECT 1 FROM orders WHERE uid = ? AND status = 'pending'", (uid,)).fetchone() is not None


def decide_order(oid: int, approve: bool) -> dict | None:
    """Approve / reject a PENDING order exactly once. Approval activates the plan."""
    with closing(_db()) as db, db:
        done = db.execute("UPDATE orders SET status = ?, decided = ? WHERE id = ? AND status = 'pending'",
                          ("approved" if approve else "rejected", _now().isoformat(), oid)).rowcount > 0
    if not done:
        return None
    order = get_order(oid)
    if approve:
        order["expires"] = activate_plan(order["uid"], order["plan"])
    return order
