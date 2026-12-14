import asyncio
from contextlib import asynccontextmanager, suppress
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.config import get_settings
from app.database import SessionLocal, init_db
from app.routers import auth, codechef_connect, whatsapp, whatsapp_connect
from app.services.contest_codes import purge_expired_contest_codes


async def _contest_code_cleanup_loop():
    while True:
        db = SessionLocal()
        try:
            purge_expired_contest_codes(db)
        except Exception:
            pass
        finally:
            db.close()
        await asyncio.sleep(900)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    init_db()
    cleanup_task = asyncio.create_task(_contest_code_cleanup_loop())
    try:
        yield
    finally:
        cleanup_task.cancel()
        with suppress(asyncio.CancelledError):
            await cleanup_task


settings = get_settings()

app = FastAPI(
    title=settings.app_name,
    version="1.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(auth.router)
app.include_router(whatsapp_connect.router)
app.include_router(codechef_connect.router)
app.include_router(whatsapp.router)


@app.get("/health")
def health_check():
    return {"status": "ok"}




