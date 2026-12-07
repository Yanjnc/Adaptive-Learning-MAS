"""应用装配：`uvicorn app.main:app`。"""

from fastapi import FastAPI

from app.api import router
from app.db import ensure_schema


def create_app() -> FastAPI:
    ensure_schema()
    application = FastAPI(title="自适应 AI 学习系统（小学数学）")
    application.include_router(router)
    return application


app = create_app()
