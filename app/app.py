"""Three-Tier Web Application Backend (Flask + PostgreSQL).

Exposes:
  - GET  /                : Web UI showing app title, instance/host identity,
                            database connection status, and interactive items manager.
  - GET  /health          : Liveness health check (HTTP 200 JSON) for AWS ALB.
  - GET  /ready           : Readiness check including DB connectivity (200/503).
  - GET  /items           : List all items from PostgreSQL.
  - GET  /items/<id>      : Fetch a single item by ID.
  - POST /items           : Create a new item (JSON body: {"name": "...", "description": "..."}).
  - PUT  /items/<id>      : Update an existing item.
  - DELETE /items/<id>    : Delete an item by ID.
"""

from contextlib import contextmanager
import logging
import os
import socket
import time
from typing import Any, Generator, Optional

from flask import Flask, jsonify, render_template_string, request
import psycopg2
from psycopg2 import OperationalError, pool
from psycopg2.extras import RealDictCursor

# -----------------------------------------------------------------------------
# Configuration (all sourced from environment variables — never hardcoded)
# -----------------------------------------------------------------------------
APP_TITLE = os.getenv("APP_TITLE", "AWS Three-Tier Web App")
INSTANCE_ID = os.getenv("INSTANCE_ID", "").strip()
HOSTNAME = socket.gethostname()
DISPLAY_HOST = INSTANCE_ID if INSTANCE_ID else HOSTNAME

DB_HOST = os.getenv("DB_HOST", "localhost")
DB_PORT = int(os.getenv("DB_PORT", "5432"))
DB_NAME = os.getenv("DB_NAME", "appdb")
DB_USER = os.getenv("DB_USER", "postgres")
DB_PASSWORD = os.getenv("DB_PASSWORD", "")
DB_CONNECT_TIMEOUT = int(os.getenv("DB_CONNECT_TIMEOUT", "3"))
DB_INIT_RETRIES = int(os.getenv("DB_INIT_RETRIES", "5"))
DB_INIT_DELAY_SECONDS = float(os.getenv("DB_INIT_DELAY_SECONDS", "2.0"))

logging.basicConfig(
    level=os.getenv("LOG_LEVEL", "INFO"),
    format="%(asctime)s [%(levelname)s] %(name)s - %(message)s",
)
logger = logging.getLogger("three-tier-app")

app = Flask(__name__)

# Lazily initialized threaded connection pool so gunicorn workers safely share
# or recreate connections after DB restarts / failovers.
_db_pool: Optional[pool.ThreadedConnectionPool] = None
_schema_ready: bool = False


def _get_pool() -> pool.ThreadedConnectionPool:
    """Return an active PostgreSQL connection pool, creating it if needed."""
    global _db_pool
    if _db_pool is None or _db_pool.closed:
        _db_pool = pool.ThreadedConnectionPool(
            minconn=1,
            maxconn=5,
            host=DB_HOST,
            port=DB_PORT,
            dbname=DB_NAME,
            user=DB_USER,
            password=DB_PASSWORD,
            connect_timeout=DB_CONNECT_TIMEOUT,
        )
    return _db_pool


@contextmanager
def get_db_connection() -> Generator[Any, None, None]:
    """Yield a pooled PostgreSQL connection and always return it safely."""
    db_pool = _get_pool()
    conn = db_pool.getconn()
    if conn.closed:
        db_pool.putconn(conn, close=True)
        conn = db_pool.getconn()
    broken = False
    try:
        yield conn
    except OperationalError:
        broken = True
        raise
    except Exception:
        if not conn.closed:
            conn.rollback()
        raise
    finally:
        db_pool.putconn(conn, close=broken)


def init_db() -> bool:
    """Create the items table if it does not exist yet."""
    global _schema_ready
    create_table_sql = """
        CREATE TABLE IF NOT EXISTS items (
            id          SERIAL PRIMARY KEY,
            name        VARCHAR(120) NOT NULL,
            description TEXT DEFAULT '',
            created_at  TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );
    """
    for attempt in range(1, DB_INIT_RETRIES + 1):
        try:
            with get_db_connection() as conn:
                with conn.cursor() as cur:
                    cur.execute(create_table_sql)
                conn.commit()
            _schema_ready = True
            logger.info("Database schema verified successfully.")
            return True
        except Exception as exc:
            logger.warning(
                "DB initialization attempt %d/%d failed: %s",
                attempt,
                DB_INIT_RETRIES,
                exc,
            )
            if attempt < DB_INIT_RETRIES:
                time.sleep(DB_INIT_DELAY_SECONDS)
    return False


def check_db_status() -> dict[str, Any]:
    """Check PostgreSQL connectivity without raising an exception."""
    try:
        with get_db_connection() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT 1;")
                cur.fetchone()
        return {"connected": True, "engine": "PostgreSQL", "host": DB_HOST, "error": None}
    except Exception as exc:
        logger.error("Database health check failed: %s", exc)
        return {"connected": False, "engine": "PostgreSQL", "host": DB_HOST, "error": str(exc)}


def ensure_table_exists() -> None:
    """Ensure the items table exists before handling CRUD requests."""
    global _schema_ready
    if _schema_ready:
        return
    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                CREATE TABLE IF NOT EXISTS items (
                    id          SERIAL PRIMARY KEY,
                    name        VARCHAR(120) NOT NULL,
                    description TEXT DEFAULT '',
                    created_at  TIMESTAMPTZ NOT NULL DEFAULT NOW()
                );
                """
            )
        conn.commit()
    _schema_ready = True


# -----------------------------------------------------------------------------
# HTML Template for the Homepage
# -----------------------------------------------------------------------------
INDEX_TEMPLATE = """
<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>{{ title }}</title>
  <style>
    :root {
      --bg: #0f172a;
      --card: #1e293b;
      --border: #334155;
      --text: #f8fafc;
      --muted: #94a3b8;
      --accent: #38bdf8;
      --ok: #22c55e;
      --err: #ef4444;
    }
    * { box-sizing: border-box; }
    body {
      margin: 0;
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
      background: var(--bg);
      color: var(--text);
      padding: 2rem 1rem;
    }
    .container { max-width: 820px; margin: 0 auto; }
    header {
      display: flex;
      justify-content: space-between;
      align-items: center;
      flex-wrap: wrap;
      gap: 0.75rem;
      margin-bottom: 1.5rem;
    }
    h1 { margin: 0; font-size: 1.75rem; }
    .badge {
      padding: 0.35rem 0.75rem;
      border-radius: 999px;
      font-size: 0.85rem;
      font-weight: 600;
      background: #0b1220;
      border: 1px solid var(--border);
    }
    .badge.ok { color: var(--ok); border-color: rgba(34, 197, 94, 0.45); }
    .badge.err { color: var(--err); border-color: rgba(239, 68, 68, 0.45); }
    .grid {
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(220px, 1fr));
      gap: 1rem;
      margin-bottom: 1.5rem;
    }
    .card {
      background: var(--card);
      border: 1px solid var(--border);
      border-radius: 12px;
      padding: 1.15rem 1.25rem;
    }
    .label { color: var(--muted); font-size: 0.78rem; text-transform: uppercase; letter-spacing: 0.06em; }
    .value { margin-top: 0.35rem; font-size: 1.05rem; font-weight: 600; word-break: break-all; }
    .hint { color: var(--muted); font-size: 0.85rem; margin-top: 0.5rem; }
    form { display: flex; flex-wrap: wrap; gap: 0.65rem; margin-top: 0.75rem; }
    input[type="text"] {
      flex: 1 1 200px;
      padding: 0.6rem 0.75rem;
      border-radius: 8px;
      border: 1px solid var(--border);
      background: #0f172a;
      color: var(--text);
      font-size: 0.95rem;
    }
    button {
      padding: 0.6rem 1.1rem;
      border-radius: 8px;
      border: none;
      background: var(--accent);
      color: #082f49;
      font-weight: 700;
      cursor: pointer;
    }
    button.danger {
      background: transparent;
      color: #fca5a5;
      border: 1px solid rgba(239, 68, 68, 0.4);
      padding: 0.35rem 0.7rem;
      font-size: 0.8rem;
    }
    table { width: 100%; border-collapse: collapse; margin-top: 0.75rem; }
    th, td {
      text-align: left;
      padding: 0.65rem 0.5rem;
      border-bottom: 1px solid var(--border);
      font-size: 0.92rem;
    }
    th { color: var(--muted); font-weight: 600; }
    .empty { color: var(--muted); padding: 1rem 0 0.25rem; font-size: 0.92rem; }
    #msg { margin-top: 0.6rem; font-size: 0.88rem; }
  </style>
</head>
<body>
  <div class="container">
    <header>
      <h1>{{ title }}</h1>
      <span class="badge {{ 'ok' if db_status.connected else 'err' }}">
        DB: {{ 'Connected' if db_status.connected else 'Disconnected' }}
      </span>
    </header>

    <div class="grid">
      <div class="card">
        <div class="label">Served By (Instance / Host)</div>
        <div class="value">{{ display_host }}</div>
        <div class="hint">Container hostname: <code>{{ hostname }}</code></div>
      </div>
      <div class="card">
        <div class="label">Database Tier</div>
        <div class="value">{{ db_status.engine }}</div>
        <div class="hint">
          {% if db_status.connected %}
            Reachable at <code>{{ db_status.host }}</code>
          {% else %}
            Error: {{ db_status.error }}
          {% endif %}
        </div>
      </div>
    </div>

    <div class="card" style="margin-bottom: 1.5rem;">
      <div class="label">Add Item (POST /items)</div>
      <form id="item-form">
        <input id="item-name" type="text" placeholder="Item name (required)" maxlength="120" required />
        <input id="item-desc" type="text" placeholder="Description (optional)" />
        <button type="submit">Add Item</button>
      </form>
      <div id="msg"></div>
    </div>

    <div class="card">
      <div class="label">Stored Items (GET /items)</div>
      <div id="items-container" class="empty">Loading items...</div>
    </div>

    <p class="hint" style="margin-top: 1.25rem; text-align: center;">
      Refresh the page to observe AWS Application Load Balancer distributing requests across EC2 instances.
      Health endpoint: <a href="/health" style="color: var(--accent);">/health</a>
    </p>
  </div>

  <script>
    async function loadItems() {
      const container = document.getElementById("items-container");
      try {
        const res = await fetch("/items");
        if (!res.ok) throw new Error("HTTP " + res.status);
        const data = await res.json();
        if (!data.items.length) {
          container.className = "empty";
          container.textContent = "No items yet. Add one above to verify database persistence.";
          return;
        }
        container.className = "";
        const rows = data.items.map(item => `
          <tr>
            <td>${item.id}</td>
            <td>${escapeHtml(item.name)}</td>
            <td>${escapeHtml(item.description || "")}</td>
            <td>${new Date(item.created_at).toLocaleString()}</td>
            <td><button class="danger" onclick="deleteItem(${item.id})">Delete</button></td>
          </tr>
        `).join("");
        container.innerHTML = `
          <table>
            <thead><tr><th>ID</th><th>Name</th><th>Description</th><th>Created</th><th>Action</th></tr></thead>
            <tbody>${rows}</tbody>
          </table>`;
      } catch (err) {
        container.className = "empty";
        container.textContent = "Could not load items: " + err.message;
      }
    }

    function escapeHtml(str) {
      return str.replace(/[&<>"']/g, c => ({
        "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"
      }[c]));
    }

    async function deleteItem(id) {
      const res = await fetch("/items/" + id, { method: "DELETE" });
      if (res.ok) loadItems();
    }

    document.getElementById("item-form").addEventListener("submit", async (e) => {
      e.preventDefault();
      const msg = document.getElementById("msg");
      const name = document.getElementById("item-name").value.trim();
      const description = document.getElementById("item-desc").value.trim();
      if (!name) return;
      try {
        const res = await fetch("/items", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ name, description }),
        });
        const body = await res.json();
        if (!res.ok) throw new Error(body.error || ("HTTP " + res.status));
        msg.style.color = "#22c55e";
        msg.textContent = "Saved item #" + body.item.id;
        e.target.reset();
        loadItems();
      } catch (err) {
        msg.style.color = "#ef4444";
        msg.textContent = "Failed: " + err.message;
      }
    });

    loadItems();
  </script>
</body>
</html>
"""


# -----------------------------------------------------------------------------
# Routes
# -----------------------------------------------------------------------------
@app.route("/", methods=["GET"])
def index():
    """Render homepage with instance identity and live DB connectivity status."""
    db_status = check_db_status()
    return render_template_string(
        INDEX_TEMPLATE,
        title=APP_TITLE,
        display_host=DISPLAY_HOST,
        hostname=HOSTNAME,
        db_status=db_status,
    )


@app.route("/health", methods=["GET"])
def health():
    """ALB liveness health check.

    Always returns HTTP 200 while the Flask process is alive so the ASG does
    not terminate healthy app instances during brief RDS startups or failovers.
    Use /ready when you need a strict DB-coupled readiness check.
    """
    db_status = check_db_status()
    return (
        jsonify(
            {
                "status": "ok",
                "instance_id": INSTANCE_ID or None,
                "hostname": HOSTNAME,
                "database_connected": db_status["connected"],
            }
        ),
        200,
    )


@app.route("/ready", methods=["GET"])
def ready():
    """Readiness probe that returns HTTP 503 if PostgreSQL is unreachable."""
    db_status = check_db_status()
    code = 200 if db_status["connected"] else 503
    return (
        jsonify(
            {
                "status": "ready" if db_status["connected"] else "degraded",
                "database": db_status,
                "instance": DISPLAY_HOST,
            }
        ),
        code,
    )


@app.route("/items", methods=["GET"])
def list_items():
    """Return all items ordered by newest first."""
    try:
        ensure_table_exists()
        with get_db_connection() as conn:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                cur.execute(
                    "SELECT id, name, description, created_at FROM items ORDER BY id DESC;"
                )
                rows = cur.fetchall()
        for row in rows:
            row["created_at"] = row["created_at"].isoformat()
        return jsonify({"served_by": DISPLAY_HOST, "count": len(rows), "items": rows}), 200
    except Exception as exc:
        logger.exception("Failed to list items")
        return jsonify({"error": f"Database error: {exc}"}), 500


@app.route("/items/<int:item_id>", methods=["GET"])
def get_item(item_id: int):
    """Fetch a single item by its ID."""
    try:
        ensure_table_exists()
        with get_db_connection() as conn:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                cur.execute(
                    "SELECT id, name, description, created_at FROM items WHERE id = %s;",
                    (item_id,),
                )
                row = cur.fetchone()
        if not row:
            return jsonify({"error": "Item not found"}), 404
        row["created_at"] = row["created_at"].isoformat()
        return jsonify({"served_by": DISPLAY_HOST, "item": row}), 200
    except Exception as exc:
        logger.exception("Failed to fetch item %s", item_id)
        return jsonify({"error": f"Database error: {exc}"}), 500


@app.route("/items", methods=["POST"])
def create_item():
    """Create a new item from a JSON payload."""
    payload = request.get_json(silent=True) or {}
    name = str(payload.get("name", "")).strip()
    description = str(payload.get("description", "")).strip()

    if not name:
        return jsonify({"error": "Field 'name' is required."}), 400
    if len(name) > 120:
        return jsonify({"error": "Field 'name' must be 120 characters or fewer."}), 400

    try:
        ensure_table_exists()
        with get_db_connection() as conn:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                cur.execute(
                    """
                    INSERT INTO items (name, description)
                    VALUES (%s, %s)
                    RETURNING id, name, description, created_at;
                    """,
                    (name, description),
                )
                row = cur.fetchone()
            conn.commit()
        row["created_at"] = row["created_at"].isoformat()
        return jsonify({"served_by": DISPLAY_HOST, "item": row}), 201
    except Exception as exc:
        logger.exception("Failed to create item")
        return jsonify({"error": f"Database error: {exc}"}), 500


@app.route("/items/<int:item_id>", methods=["PUT"])
def update_item(item_id: int):
    """Update an existing item's name and/or description."""
    payload = request.get_json(silent=True) or {}
    name = payload.get("name")
    description = payload.get("description")

    if name is None and description is None:
        return jsonify({"error": "Provide at least 'name' or 'description'."}), 400
    if name is not None:
        name = str(name).strip()
        if not name or len(name) > 120:
            return jsonify({"error": "Field 'name' must be between 1 and 120 characters."}), 400

    try:
        ensure_table_exists()
        with get_db_connection() as conn:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                cur.execute(
                    """
                    UPDATE items
                    SET name = COALESCE(%s, name),
                        description = COALESCE(%s, description)
                    WHERE id = %s
                    RETURNING id, name, description, created_at;
                    """,
                    (name, str(description).strip() if description is not None else None, item_id),
                )
                row = cur.fetchone()
            conn.commit()
        if not row:
            return jsonify({"error": "Item not found"}), 404
        row["created_at"] = row["created_at"].isoformat()
        return jsonify({"served_by": DISPLAY_HOST, "item": row}), 200
    except Exception as exc:
        logger.exception("Failed to update item %s", item_id)
        return jsonify({"error": f"Database error: {exc}"}), 500


@app.route("/items/<int:item_id>", methods=["DELETE"])
def delete_item(item_id: int):
    """Delete an item by its ID."""
    try:
        ensure_table_exists()
        with get_db_connection() as conn:
            with conn.cursor() as cur:
                cur.execute("DELETE FROM items WHERE id = %s RETURNING id;", (item_id,))
                deleted = cur.fetchone()
            conn.commit()
        if not deleted:
            return jsonify({"error": "Item not found"}), 404
        return jsonify({"served_by": DISPLAY_HOST, "deleted_id": item_id}), 200
    except Exception as exc:
        logger.exception("Failed to delete item %s", item_id)
        return jsonify({"error": f"Database error: {exc}"}), 500


# Initialize schema on module load (best effort — app still boots for /health).
init_db()

if __name__ == "__main__":
    port = int(os.getenv("PORT", "5000"))
    app.run(host="0.0.0.0", port=port, debug=False)
