# Intake Action Desk

**Anwar Hussein**

A website form and review desk for incoming project requests. n8n delivers each submission to the request store. The team approves or declines it, then a second workflow creates one follow-up for each approved request.

![Request form with a receipt from n8n](docs/01-request-receipt.jpg)
![Approved request with a follow-up task created through n8n](docs/02-approved-follow-up.jpg)

## Run locally

1. Start n8n on port 5679. On a different port, pass that port to the app with `--n8n-port`.
2. Import and publish [Website Request Intake](workflows/action-desk-request.json) and [Approved Request Follow-ups](workflows/action-desk-followups.json) in n8n. Run n8n on the same host as Python so its HTTP nodes can reach the loopback service at port 8790.
3. Run `python app.py` with Python 3.12 or later. The app uses the standard library and stores its data in SQLite.
4. Open [the request form](http://127.0.0.1:8790/). Choose **Use sample**, send the form, and note the receipt number. Send the same form again to see the existing reference.
5. Open [the review desk](http://127.0.0.1:8790/desk), approve that request, then click **Run follow-ups in n8n**. Assign the owner and due date, and mark the task done. Running the workflow again leaves the same task.

## Workflow canvases

- [Website Request Intake](docs/03-n8n-intake.jpg) receives a POST from the website, stores the request through the Python API, and returns the receipt to the form.
- [Approved Request Follow-ups](docs/04-n8n-follow-up.jpg) starts from the review desk or on a 15-minute schedule. It creates tasks for approved requests. A unique SQLite key per request keeps retries and overlapping runs from creating duplicates.

```mermaid
flowchart LR
  A[Website request form] --> B[n8n intake webhook]
  B --> C[(SQLite requests)]
  C --> D[Human review]
  D -->|Approved| E[n8n follow-up workflow]
  E --> F[(One follow-up per request)]
  F --> G[Assign owner and due date]
  G --> H[Mark task done]
```

The demo binds to localhost and uses sample data. It creates local follow-up tasks. A public deployment would need access control on the review desk and internal routes before accepting real customer details.

## Verify the flow

With the server and both workflows running, execute `python verify_flow.py`. It submits a unique synthetic request through the same route the website uses, checks the receipt on replay, verifies approval creates one task through n8n, and checks assignment and completion.
