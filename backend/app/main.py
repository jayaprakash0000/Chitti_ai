import logging
import asyncio
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from . import auth, chat, extras, routes, scheduler, voice
from .config import settings
from .db import Base, engine

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
logging.getLogger("httpx").setLevel(logging.WARNING)  # request URLs can contain user queries


@asynccontextmanager
async def lifespan(app: FastAPI):
    if engine.dialect.name == "sqlite":  # zero-setup local mode; Postgres uses `alembic upgrade head`
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
    settings.upload_dir.mkdir(parents=True, exist_ok=True)
    await scheduler.recover()
    worker = asyncio.create_task(scheduler.run())
    yield
    worker.cancel()


app = FastAPI(title="Chitti AI", lifespan=lifespan, docs_url="/api/docs", openapi_url="/api/openapi.json")


@app.middleware("http")
async def guard(request: Request, call_next):
    # CSRF: browsers cannot add a custom header cross-site without a CORS preflight, which is never granted.
    if request.method not in ("GET", "HEAD", "OPTIONS") and request.headers.get("x-chitti") != "1":
        return JSONResponse({"detail": "Missing request header."}, status_code=403)
    length = request.headers.get("content-length", "")
    if length.isdigit() and int(length) > settings.max_upload_bytes + 1_000_000:
        return JSONResponse({"detail": "Request too large."}, status_code=413)
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "no-referrer"
    return response


@app.get("/api/health")
async def health():
    return {"ok": True}


for module in (auth, chat, extras, routes, voice):
    app.include_router(module.router)
