from contextlib import contextmanager
from datetime import date, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import argparse
import json
from pathlib import Path
import re
import sqlite3
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen
from uuid import UUID

ROOT = Path(__file__).resolve().parent
TOPICS = ("Website", "Automation", "Integration", "Other")
SCHEMA = """
CREATE TABLE IF NOT EXISTS requests (
    id INTEGER PRIMARY KEY,
    submission_id TEXT UNIQUE NOT NULL,
    details TEXT NOT NULL,
    decision TEXT NOT NULL DEFAULT 'pending' CHECK(decision IN ('pending','approved','declined')),
    received_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS tasks (
    request_id INTEGER PRIMARY KEY REFERENCES requests(id),
    owner TEXT NOT NULL,
    due TEXT NOT NULL,
    completed_at TEXT
);
"""


class Problem(Exception):
    def __init__(self, status, message):
        self.status = status
        super().__init__(message)


def fields(body):
    try:
        request_id = str(UUID(body["submission_id"]))
    except (KeyError, TypeError, ValueError, AttributeError) as error:
        raise Problem(400, "Submission ID is invalid.") from error
    values = {"submission_id": request_id}
    for name, limit in (("name", 80), ("email", 254), ("topic", 20), ("summary", 1800)):
        value = body.get(name)
        if not isinstance(value, str) or not 1 <= len(value.strip()) <= limit:
            raise Problem(400, f"Check the {name} field.")
        values[name] = value.strip()
    values["email"] = values["email"].lower()
    if not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", values["email"]):
        raise Problem(400, "Enter a valid email address.")
    if values["topic"] not in TOPICS:
        raise Problem(400, "Choose a listed request type.")
    return values


class Desk:
    def __init__(self, db, n8n_port):
        self.db = db
        self.n8n = f"http://127.0.0.1:{n8n_port}"
        db.parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as connection:
            connection.executescript(SCHEMA)

    @contextmanager
    def connect(self):
        connection = sqlite3.connect(self.db, timeout=8)
        connection.row_factory = sqlite3.Row
        try:
            with connection:
                connection.execute("PRAGMA foreign_keys = ON")
                yield connection
        finally:
            connection.close()

    def call_workflow(self, name, payload):
        request = Request(self.n8n + "/webhook/" + name,
                          data=json.dumps(payload).encode(),
                          headers={"Content-Type": "application/json"})
        try:
            with urlopen(request, timeout=22) as reply:
                result = json.load(reply)
                if not isinstance(result, dict):
                    raise ValueError("Expected a JSON object.")
                return reply.status, result
        except HTTPError as error:
            if error.code in (400, 409):
                try:
                    value = json.load(error)
                    return error.code, {"error": value.get("error", "Request rejected.")}
                except (ValueError, AttributeError):
                    pass
        except (URLError, TimeoutError, ValueError):
            pass
        raise Problem(502, "Workflow unavailable. Retry with the same submission.")

    def intake(self, body):
        values = fields(body)
        submission_id = values.pop("submission_id")
        details = json.dumps(values, sort_keys=True, ensure_ascii=False)
        with self.connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            prior = connection.execute("SELECT id, details FROM requests WHERE submission_id = ?", (submission_id,)).fetchone()
            if prior:
                if prior["details"] != details:
                    raise Problem(409, "Submission ID has already been used with different details.")
                return 200, {"id": prior["id"], "duplicate": True}
            result = connection.execute("INSERT INTO requests(submission_id,details) VALUES (?,?)",
                                        (submission_id, details))
            return 201, {"id": result.lastrowid, "duplicate": False}

    def decide(self, request_id, body):
        decision = body.get("decision")
        if decision not in ("approved", "declined"):
            raise Problem(400, "Choose approve or decline.")
        with self.connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            row = connection.execute("SELECT decision FROM requests WHERE id=?", (request_id,)).fetchone()
            if not row:
                raise Problem(404, "Request not found.")
            if row["decision"] not in ("pending", decision):
                raise Problem(409, "The request already has a final decision.")
            connection.execute("UPDATE requests SET decision=? WHERE id=?", (decision, request_id))
        return {"decision": decision}

    def assign(self, request_id, body):
        owner = body.get("owner")
        if not isinstance(owner, str) or not 1 <= len(owner.strip()) <= 80:
            raise Problem(400, "Enter an owner name.")
        try:
            due = date.fromisoformat(body.get("due")).isoformat()
        except (ValueError, TypeError) as error:
            raise Problem(400, "Choose a valid due date.") from error
        with self.connect() as connection:
            result = connection.execute(
                "UPDATE tasks SET owner=?, due=? WHERE request_id=? AND completed_at IS NULL",
                (owner.strip(), due, request_id))
            if not result.rowcount:
                raise Problem(409, "Only open tasks can be reassigned.")
        return {"saved": True}

    def finish(self, request_id):
        with self.connect() as connection:
            row = connection.execute("""
                UPDATE tasks SET completed_at=COALESCE(completed_at,CURRENT_TIMESTAMP)
                WHERE request_id=? RETURNING completed_at
            """, (request_id,)).fetchone()
            if not row:
                raise Problem(404, "Follow-up not found.")
        return dict(row)

    def plan(self):
        with self.connect() as connection:
            created = connection.execute("""
                INSERT OR IGNORE INTO tasks(request_id,owner,due)
                SELECT id,'Sales desk',? FROM requests WHERE decision='approved'
                RETURNING request_id
            """, ((date.today() + timedelta(days=1)).isoformat(),)).fetchall()
        return {"created": len(created), "request_ids": [row["request_id"] for row in created]}

    def board(self):
        with self.connect() as connection:
            rows = connection.execute("""
                SELECT r.id,r.details,r.decision,r.received_at,t.owner,t.due,t.completed_at
                FROM requests r LEFT JOIN tasks t ON t.request_id=r.id ORDER BY r.id DESC
            """).fetchall()
        result = []
        for row in rows:
            values = dict(row)
            details = json.loads(values.pop("details"))
            result.append({**values, **details})
        return {"requests": result, "today": date.today().isoformat()}


class Handler(BaseHTTPRequestHandler):
    def dispatch(self):
        desk = self.server.desk
        route = self.path.split("?", 1)[0]
        pages = {"/": "request.html", "/desk": "desk.html", "/style.css": "style.css", "/desk.js": "desk.js"}
        if self.command == "GET" and route in pages:
            suffix = Path(pages[route]).suffix
            return self.reply(200, (ROOT / "public" / pages[route]).read_bytes(), {
                ".html": "text/html", ".css": "text/css", ".js": "text/javascript",
            }[suffix])
        if self.command == "GET" and route == "/api/desk":
            return self.json_reply(200, desk.board())
        if self.command != "POST":
            raise Problem(404, "Route not found.")
        try:
            size = int(self.headers.get("Content-Length", "0"))
            if not 0 < size <= 16384:
                raise ValueError()
            body = json.loads(self.rfile.read(size))
            if not isinstance(body, dict):
                raise ValueError()
        except (ValueError, UnicodeError) as error:
            raise Problem(400, "Send a valid JSON object.") from error
        if route == "/api/request":
            return self.json_reply(*desk.call_workflow("action-desk-request", fields(body)))
        if route == "/internal/record":
            return self.json_reply(*desk.intake(body))
        if route == "/internal/plan":
            return self.json_reply(200, desk.plan())
        if route == "/api/run-followups":
            return self.json_reply(*desk.call_workflow("action-desk-followups", {}))
        match = re.fullmatch(r"/api/(review|assign|finish)/(\d{1,18})", route)
        if match:
            action, request_id = match[1], int(match[2])
            result = desk.finish(request_id) if action == "finish" else (
                desk.assign(request_id, body) if action == "assign" else desk.decide(request_id, body)
            )
            return self.json_reply(200, result)
        raise Problem(404, "Route not found.")

    def reply(self, code, data, content_type):
        self.send_response(code)
        self.send_header("Content-Type", content_type + "; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def json_reply(self, code, payload):
        self.reply(code, json.dumps(payload, ensure_ascii=False).encode(), "application/json")

    def handle_request(self):
        try:
            self.dispatch()
        except Problem as error:
            self.json_reply(error.status, {"error": str(error)})
        except sqlite3.Error as error:
            self.log_error("Database error: %s", error)
            self.json_reply(503, {"error": "Request store is temporarily unavailable."})

    do_GET = do_POST = handle_request


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--n8n-port", type=int, default=5679)
    parser.add_argument("--db", type=Path, default=ROOT / ".runtime/intake.db")
    options = parser.parse_args()
    with ThreadingHTTPServer(("127.0.0.1", 8790), Handler) as server:
        server.desk = Desk(options.db, options.n8n_port)
        print("Intake Action Desk: http://127.0.0.1:8790", flush=True)
        server.serve_forever()
