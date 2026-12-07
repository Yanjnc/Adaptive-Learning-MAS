"""应用装配：`uvicorn app.main:app`。"""

from fastapi import FastAPI

from app.api import build_router
from app.config import load_config
from app.content import load_knowledge_graph
from app.coordinator import Coordinator
from app.db import ensure_schema


def create_app() -> FastAPI:
    ensure_schema()
    load_config()  # 启动即校验集中配置，坏配置让应用起不来，不带病运行。
    application = FastAPI(title="自适应 AI 学习系统（小学数学）")
    coordinator = Coordinator(load_knowledge_graph())
    application.include_router(build_router(coordinator))
    return application


app = create_app()
