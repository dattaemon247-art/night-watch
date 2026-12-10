# Night Watch deployment guide (Phase 16)

This phase adds a Docker deployment path and Render blueprint. It does **not**
deploy the service or create a public URL; deployment must be performed from
your own hosting account.

## Important runtime constraint

Run exactly **one Uvicorn worker**. The session manager stores sessions, event
history, sequence state, idempotency responses, holds, and balances in process
memory. Multiple workers or multiple replicas would each have different state
and can make decisions inconsistent. A restart also clears all session state.
Use a single instance for the challenge unless you first implement shared,
atomic state storage (for example Redis plus a durable ledger).

## Deploy with Render

1. Push the project to a private or public Git repository.
2. In Render, create a new Blueprint and select that repository.
3. Render reads `render.yaml`, builds the Docker image, and provides HTTPS.
4. Wait for deployment to become healthy.
5. Test `https://YOUR-SERVICE.onrender.com/health`; expected JSON:
   `{"status":"ok"}`.
6. Send a valid `POST /decide` event from the challenge fixture and verify its
   exact response. Do not submit the URL until this succeeds.

## Deploy with Docker locally

Build and run:

```bash
docker build -t night-watch .
docker run --rm -p 8000:8000 -e PORT=8000 night-watch
```

Then test:

```bash
curl -i http://localhost:8000/health
```

Expected HTTP 200 and `{"status":"ok"}`.

## Submission checklist

- [ ] Public HTTPS URL opens successfully.
- [ ] `GET /health` returns HTTP 200 and exactly `{"status":"ok"}`.
- [ ] `POST /decide` accepts JSON and returns expected decision response.
- [ ] Test Night 0 reference events against the deployed URL.
- [ ] Test two independent session IDs.
- [ ] Test a burst of concurrent requests.
- [ ] Confirm only one service instance/worker is running.
- [ ] Keep the service awake and healthy through the evaluation window.
- [ ] Save the final base URL and deployment logs.

## Known limitations to resolve before a high-stakes live evaluation

- State is in-memory and is lost on process restart.
- State is not shared across workers or replicas.
- The current implementation has no persistent database or recovery snapshot.
- The deployment blueprint uses a single instance; do not scale horizontally.

These are architectural limitations, not solved by Docker. For a short-lived
single-instance evaluation, this is the safest deployment configuration for
the current code.
