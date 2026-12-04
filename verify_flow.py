"""Exercise the two published n8n workflows through the web application's API."""
import json
from urllib.request import Request, urlopen
from uuid import uuid4

base_url = "http://127.0.0.1:8790"


def call(path, payload=None):
    body = None if payload is None else json.dumps(payload).encode()
    request = Request(base_url + path, data=body, headers={"Content-Type": "application/json"})
    with urlopen(request, timeout=25) as response:
        return response.status, json.load(response)


request = {"submission_id": str(uuid4()), "name": "Portfolio QA", "email": "check@example.test",
           "topic": "Integration", "summary": "Verify website intake, review, and follow-up."}
status, receipt = call("/api/request", request)
assert status == 201 and receipt["duplicate"] is False
record_id = receipt["id"]
assert call("/api/request", request) == (200, {"id": record_id, "duplicate": True})
assert call(f"/api/review/{record_id}", {"decision": "approved"})[1]["decision"] == "approved"
call("/api/run-followups", {})
assert record_id not in call("/api/run-followups", {})[1]["request_ids"]
call(f"/api/assign/{record_id}", {"owner": "QA desk", "due": "2030-01-02"})
assert call(f"/api/finish/{record_id}", {})[1]["completed_at"]
rows = [item for item in call("/api/desk")[1]["requests"] if item["id"] == record_id]
assert len(rows) == 1 and rows[0]["owner"] == "QA desk" and rows[0]["completed_at"]
print("PASS: website request > n8n > one receipt > approval > n8n task > assignment > completion")
