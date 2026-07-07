import logging

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse

from app import config
from app.api.routes import router as api_router
from app.api.websocket import telemetry_manager, log_manager
from app.services.simulator import simulator

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("obd_simulator")

app = FastAPI(
    title="OBD-II Vehicle Data Simulator",
    description="Streams recorded OBD-II telemetry as if from a live vehicle, "
                "for frontend/ML development without needing a physical car.",
    version="1.0.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=config.CORS_ORIGINS,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(api_router)


# ---------- bridge simulator events -> WebSocket broadcasts ----------
# The Simulator class doesn't know anything about WebSockets (kept decoupled
# on purpose - see the docstring in services/simulator.py). We wire the two
# together here, once, at startup.

async def _on_telemetry(payload: dict):
    await telemetry_manager.broadcast_json(payload)


def _on_log(entry: dict):
    # log_manager.broadcast_json is a coroutine; schedule it without blocking
    # the synchronous logging call site.
    import asyncio
    coro = log_manager.broadcast_json(entry)
    try:
        asyncio.get_running_loop()
        asyncio.create_task(coro)
    except RuntimeError:
        coro.close()  # no running event loop yet (e.g. early startup logging) - discard cleanly


simulator.subscribe(_on_telemetry)
simulator.subscribe_logs(_on_log)


@app.on_event("startup")
async def on_startup():
    try:
        simulator.load_dataset()
        logger.info("Default dataset pre-loaded and ready. Call POST /api/start to begin streaming.")
    except ValueError as e:
        logger.warning("No dataset available at startup: %s", e)


@app.get("/health")
def health_check():
    return {"status": "ok"}


@app.get("/")
def serve_dashboard():
    return FileResponse("app/static/dashboard.html")


app.mount("/static", StaticFiles(directory="app/static"), name="static")
