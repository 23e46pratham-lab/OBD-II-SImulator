# OBD-II Vehicle Data Simulator

Streams recorded OBD-II telemetry as if it were coming live from a car, so
your dashboard/ML pipeline can be built and demoed without a physical
vehicle. Built for the "Smart Vehicle ECU Monitoring and Predictive
Maintenance" project.

## Architecture

```
Dataset (CSV/XLSX)  ->  DatasetManager  ->  Simulator (playback engine)  ->  WebSocket + REST API  ->  Dashboard / your web app
```

| Layer | File | Responsibility |
|---|---|---|
| Config | `app/config.py` | All tunables, overridable via env vars |
| Dataset Manager | `app/services/dataset_manager.py` | Loads CSV/XLSX, fixes encoding, cleans missing values, standardizes column names |
| Simulator | `app/services/simulator.py` | Plays back rows in real time with pause/resume/speed/loop |
| WebSocket layer | `app/api/websocket.py` | Broadcasts live ticks + logs to all connected clients |
| REST API | `app/api/routes.py` | Dataset CRUD + playback controls |
| Dashboard | `app/static/dashboard.html` | Control panel + live view (single file, no build step) |

**Why it's built this way:** the `Simulator` class only knows how to produce
a dict of standard sensor readings + a timestamp — it has zero knowledge of
WebSockets, HTTP, or where the data physically comes from. That's a
deliberate seam: when you're ready to plug in a real ELM327 Bluetooth/WiFi
adapter or CAN bus reader, you write one new class with the same shape
(`current_state` + a way to push new readings) and nothing in the API layer
or your frontend needs to change.

### Why WebSockets, not SSE
The dashboard needs continuous low-latency push (ticks every ~0.1–1s), and
WebSockets keep the door open for bidirectional messages later (e.g. a
future mobile app sending controls over the same socket). Both browsers and
mobile WebViews support them consistently, so it was the safer default here.

### Standard sensor field names (the ML contract)
Every tick — from the WebSocket, REST `/api/live-data`, and `/api/history` —
uses these exact keys, regardless of what the original dataset called its
columns:

```
coolant_temp, map_kpa, rpm, vss, intake_air_temp,
maf, throttle_pos, ambient_temp, pedal_d, pedal_e
```

Keep any ML inference service you build pointed at these names — that's
the abstraction that lets you swap datasets, and later swap in real
hardware, without touching downstream code.

## Handling messy real-world data

The actual KIT dataset has two real quirks this project handles automatically:

1. **Mis-encoded headers** (`Â°C` instead of `°C`) — the loader tries
   `utf-8-sig`, `utf-8`, `cp1252`, and `latin-1` in order, and matches
   columns by keyword (`"coolant"`, `"throttle"`, etc.) rather than exact
   string match, so encoding quirks don't break column detection.
2. **Missing values, including a fully-blank `Time` column after the first
   ~150 rows** — sensor columns are forward/back-filled (configurable via
   `MISSING_VALUE_STRATEGY`), and the elapsed-time column is extrapolated
   forward from the last known real timestamp instead of flatlining, so
   playback pacing stays realistic even through the gap. Every missing
   value is logged with a count at load time.

## Local Setup

### 1. Install dependencies
```bash
cd obd_simulator
python3 -m venv venv
source venv/bin/activate        # Windows: venv\Scripts\activate
pip install -r requirements.txt
```

### 2. Add your datasets
Drop your `.csv` or `.xlsx` OBD-II files into `datasets/`. A sample is
already included. You can also upload more later through the dashboard.

### 3. Run
```bash
uvicorn app.main:app --reload --port 8000
```

### 4. Open the dashboard
Go to **http://localhost:8000** in a browser. You'll see the control panel:
pick a dataset, hit Start, adjust speed, watch the live cards/charts update.

### 5. Connect your frontend
Point your web app at:
- `GET  http://localhost:8000/api/live-data` — latest reading (polling)
- `ws://localhost:8000/api/ws/live` — live streaming (recommended)
- `GET  http://localhost:8000/api/status` — playback state
- Full endpoint list below.

## API Reference

| Method | Endpoint | Purpose |
|---|---|---|
| GET | `/api/datasets` | List all datasets with row counts, duration, missing-value report |
| POST | `/api/upload` | Upload a new `.csv`/`.xlsx` dataset (multipart form, field name `file`) |
| DELETE | `/api/datasets/{id}` | Delete an uploaded dataset |
| PATCH | `/api/datasets/{id}/rename` | Rename a dataset (`{"dataset_id": "...", "new_name": "..."}`) |
| POST | `/api/change-dataset` | Switch the active dataset (`{"dataset_id": "..."}`) |
| POST | `/api/start` | Start streaming (`{"dataset_id"?, "speed"?, "loop"?}`) |
| POST | `/api/pause` | Pause |
| POST | `/api/resume` | Resume |
| POST | `/api/stop` | Stop |
| POST | `/api/reset` | Restart from row 0 |
| POST | `/api/speed` | Set playback speed (`{"speed": 5}`, one of 0.5/1/2/5/10) |
| POST | `/api/loop` | Toggle looping (`{"loop": true}`) |
| GET | `/api/status` | Current playback state, row, %, dataset name |
| GET | `/api/live-data` | Most recent tick |
| GET | `/api/history?limit=100` | Recent ticks (for backfilling a chart on page load) |
| WS | `/api/ws/live` | Live telemetry stream |
| WS | `/api/ws/logs` | Live log stream (dataset switches, warnings, errors) |
| GET | `/health` | Health check (used by cloud platforms) |

Interactive API docs are auto-generated at `http://localhost:8000/docs`.

## Deployment (Free)

**Recommendation: Render.** It has the simplest free-tier setup for a
FastAPI + WebSocket app, needs no credit card, and Dockerfile deploys work
out of the box. (Railway is a close second but its free tier is
usage-credit-based rather than a flat free plan; Fly.io's free allowances
have gotten stingier; both work if you'd rather use them — steps are
similar to Render's below.)

### Deploy to Render (recommended, free)

1. Push this project to a GitHub repository (public or private).
2. Go to https://render.com and sign up (GitHub login is easiest).
3. Click **New +** → **Web Service**, connect your GitHub repo.
4. Render will detect the `Dockerfile` automatically. If it asks for
   settings manually instead:
   - **Environment**: Docker
   - **Build Command**: (leave blank, Dockerfile handles it)
   - **Start Command**: (leave blank, Dockerfile's `CMD` handles it)
5. Under **Environment Variables**, add anything you want to override
   (optional — sensible defaults are baked in). Render sets `PORT`
   automatically; the Dockerfile already reads it.
6. Choose the **Free** instance type.
7. Click **Create Web Service**. First deploy takes 3–5 minutes.
8. Once live, Render gives you a URL like
   `https://your-app-name.onrender.com` — that's your backend URL.
9. Visit `https://your-app-name.onrender.com` to see the dashboard, or
   point your frontend's WebSocket at
   `wss://your-app-name.onrender.com/api/ws/live`.

**Free tier caveats to know before your demo:**
- Render's free web services **spin down after ~15 minutes of
  inactivity** and take ~30-60 seconds to wake back up on the next
  request. Before your demo/viva, open the dashboard URL a few minutes
  early so it's already warm.
- **Uploaded datasets are not persistent on the free tier** — the
  filesystem resets on redeploy/restart. For a demo this is usually fine
  since your bundled sample datasets in `datasets/` (committed to the
  repo) always come back; if you need uploads to survive restarts, you'd
  need a paid instance with a persistent disk, or store uploads in an
  external bucket (S3, Cloudflare R2, etc. — out of scope for now).

### Alternative for demo day: skip cloud entirely

If you just need this running for a live viva/demo and don't want to deal
with cold starts, the simplest option is to run it locally and expose it
with a tunnel:

```bash
uvicorn app.main:app --port 8000
# in a second terminal:
npx localtunnel --port 8000
# or, if you have ngrok installed:
ngrok http 8000
```

This gives you a public HTTPS URL pointing at your own laptop for the
duration of the demo — zero cold-start risk, and you can watch the server
logs live while presenting.

### Railway (alternative)
1. https://railway.app → New Project → Deploy from GitHub repo.
2. Railway auto-detects the Dockerfile.
3. Add a **Volume** mounted at `/app/uploads` if you want uploaded
   datasets to persist across restarts (Railway's free tier supports
   small volumes; check current limits on their pricing page).
4. Railway assigns a public domain automatically under Settings → Networking.

## Project Structure
```
obd_simulator/
├── app/
│   ├── main.py                 # FastAPI app entrypoint
│   ├── config.py                # All settings (env-var overridable)
│   ├── api/
│   │   ├── routes.py             # REST + WebSocket endpoints
│   │   └── websocket.py          # Connection manager
│   ├── services/
│   │   ├── dataset_manager.py    # Load/clean/manage datasets
│   │   └── simulator.py          # Playback engine
│   └── static/
│       └── dashboard.html        # Control panel (single file)
├── datasets/                    # Bundled sample datasets (committed to git)
├── uploads/                     # User-uploaded datasets (gitignore this)
├── requirements.txt
├── Dockerfile
├── docker-compose.yml
├── .env.example
└── README.md
```

## Extending to a real OBD-II adapter later

Only `app/services/simulator.py` needs a sibling, not a rewrite. Create
e.g. `app/services/live_adapter.py` implementing the same tick-producing
loop (using `python-OBD` against a real ELM327 adapter instead of reading
DataFrame rows), then swap which one `app/main.py` instantiates behind a
config flag. Everything in `api/`, `static/`, and any ML service you build
against the standard field names keeps working unchanged.
