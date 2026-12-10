"""应用装配：`uvicorn app.main:app`。"""

from __future__ import annotations

import os

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from app.account_api import build_learner_account_router
from app.accounts import prune_sessions
from app.api import build_router
from app.config import load_config
from app.content import load_knowledge_graph
from app.coordinator import Coordinator
from app.db import ensure_schema
from app.guide_api import build_guide_router
from app.message_api import build_guide_message_router, build_learner_message_router
from app.providers import LLMProvider, LLMProviderError, LLMRequest
from app.providers.deepseek import DeepSeekProvider
from app.providers.retry import RetryingProvider
from app.question_generation import QuestionGenerationError
from app.task_advice import TaskAdvisor
from app.task_api import build_guide_task_router, build_learner_task_router


class _MissingKeyProvider(LLMProvider):
    """没有配置 API key 时的占位实现：调用即抛结构化错误，而不是启动崩溃。

    于是缺 key 时取题走降级路径（回 200、题目来自例题变形且 ``degraded=true``），
    应用本身仍能起、其余端点（图谱、例题、进度）可用；连降级都失败才回 503。
    """

    def complete(self, request: LLMRequest) -> str:
        raise LLMProviderError("未配置 DEEPSEEK_API_KEY")

    @property
    def provider_name(self) -> str:
        """轨迹埋点的 provider 字段（#13）：缺 key 的降级行如实标 missing_key。"""
        return "missing_key"


def create_app(provider: LLMProvider | None = None) -> FastAPI:
    """装配应用；测试可注入假 provider，不注入时用生产 provider。"""
    ensure_schema()
    prune_sessions()
    load_config()  # 启动即校验集中配置，坏配置让应用起不来，不带病运行。

    application = FastAPI(title="自适应 AI 学习系统（小学数学）")
    graph = load_knowledge_graph()
    llm = provider if provider is not None else _default_provider()
    coordinator = Coordinator(graph, llm)
    application.include_router(build_router(coordinator))
    application.include_router(build_learner_account_router())
    application.include_router(build_guide_router(coordinator))
    application.include_router(build_learner_task_router())
    application.include_router(build_guide_task_router(coordinator, TaskAdvisor(graph, llm)))
    application.include_router(build_learner_message_router())
    application.include_router(build_guide_message_router())

    @application.exception_handler(QuestionGenerationError)
    def _generation_failed(_request: Request, exc: QuestionGenerationError) -> JSONResponse:
        """出题重试耗尽：明确回 503，不把内部异常泄露成 500。"""
        return JSONResponse(status_code=503, content={"detail": str(exc)})

    return application


def _default_provider() -> LLMProvider:
    """生产 provider：有 key 才构造会发请求的实现，没 key 用明确失败的占位。"""
    api_key = os.environ.get("DEEPSEEK_API_KEY")
    if not api_key:
        return _MissingKeyProvider()
    return RetryingProvider(DeepSeekProvider(api_key=api_key))


app = create_app()
