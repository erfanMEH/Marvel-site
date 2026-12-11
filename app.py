import os, hmac, json
from flask import Flask, request, jsonify, send_from_directory
import psycopg2
from psycopg2.extras import Json

app = Flask(__name__, static_folder="static")
DB_URL = os.environ["DATABASE_URL"]
ADMIN_PASSWORD = os.environ.get("ADMIN_PASSWORD", "")
ACCESS_KEY = os.environ.get("ACCESS_KEY", "")


def conn():
    return psycopg2.connect(DB_URL)


def init_db():
    with conn() as c, c.cursor() as cur:
        cur.execute("CREATE TABLE IF NOT EXISTS cfg (k TEXT PRIMARY KEY, val JSONB NOT NULL)")
        cur.execute(
            "CREATE TABLE IF NOT EXISTS entries ("
            "name TEXT PRIMARY KEY, data JSONB NOT NULL, updated TIMESTAMPTZ DEFAULT now())"
        )


init_db()


def same(a, b):
    return hmac.compare_digest(a.encode(), b.encode())


def key_ok():
    return not ACCESS_KEY or same(request.headers.get("X-Key", ""), ACCESS_KEY)


def admin_ok():
    return bool(ADMIN_PASSWORD) and same(request.headers.get("X-Admin", ""), ADMIN_PASSWORD)


@app.get("/")
def index():
    return send_from_directory("static", "index.html")


@app.get("/health")
def health():
    return "ok"


@app.get("/api/state")
def state():
    if not key_ok():
        return jsonify(error="key"), 403
    name = request.args.get("name", "").strip()[:60]
    with conn() as c, c.cursor() as cur:
        cur.execute("SELECT val FROM cfg WHERE k='main'")
        r = cur.fetchone()
        cfg = r[0] if r else {}
        mine = {}
        if name:
            cur.execute("SELECT data FROM entries WHERE name=%s", (name,))
            r = cur.fetchone()
            mine = r[0] if r else {}
    return jsonify(cfg=cfg, mine=mine)


@app.post("/api/save")
def save():
    if not key_ok():
        return jsonify(error="key"), 403
    body = request.get_json(silent=True) or {}
    name = str(body.get("name", "")).strip()[:60]
    data = body.get("data", {})
    if not name or not isinstance(data, dict) or len(json.dumps(data)) > 300000:
        return jsonify(error="bad"), 400
    with conn() as c, c.cursor() as cur:
        cur.execute(
            "INSERT INTO entries (name, data) VALUES (%s, %s) "
            "ON CONFLICT (name) DO UPDATE SET data=EXCLUDED.data, updated=now()",
            (name, Json(data)),
        )
    return jsonify(ok=True)


@app.get("/api/admin/entries")
def admin_entries():
    if not admin_ok():
        return jsonify(error="admin"), 403
    with conn() as c, c.cursor() as cur:
        cur.execute("SELECT name, data FROM entries ORDER BY updated DESC")
        rows = cur.fetchall()
    return jsonify(entries=[{"name": n, "d": d} for n, d in rows])


@app.post("/api/admin/cfg")
def admin_cfg():
    if not admin_ok():
        return jsonify(error="admin"), 403
    body = request.get_json(silent=True) or {}
    if not isinstance(body, dict) or len(json.dumps(body)) > 100000:
        return jsonify(error="bad"), 400
    with conn() as c, c.cursor() as cur:
        cur.execute(
            "INSERT INTO cfg (k, val) VALUES ('main', %s) "
            "ON CONFLICT (k) DO UPDATE SET val=EXCLUDED.val",
            (Json(body),),
        )
    return jsonify(ok=True)
