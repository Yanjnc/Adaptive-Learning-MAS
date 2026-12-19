"""应用装配：`uvicorn app.main:app`。"""

from __future__ import annotations

import os
from collections.abc import Awaitable, Callable
from datetime import datetime

from fastapi import FastAPI, Request, Response
from fastapi.responses import JSONResponse

from app import system_log
from app.account_api import build_learner_account_router
from app.accounts import prune_sessions
from app.api import build_router
from app.config import load_config
from app.content import load_knowledge_graph
from app.coordinator import Coordinator
from app.corpus_api import build_guide_corpus_router
from app.db import ensure_schema
from app.guide_api import build_guide_router
from app.llm_calls import MeteredProvider
from app.log_api import build_guide_logs_router
from app.message_api import build_guide_message_router, build_learner_message_router
from app.providers import LLMProvider, LLMProviderError, LLMRequest
from app.providers.deepseek import DeepSeekProvider
from app.providers.retry import RetryingProvider
from app.question_generation import QuestionGenerationError
from app.review_api import build_guide_review_router
from app.task_advice import TaskAdvisor
from app.task_api import build_guide_task_router, build_learner_task_router
from app.usage_api import build_guide_usage_router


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


def create_app(
    provider: LLMProvider | None = None,
    *,
    clock: Callable[[], datetime] | None = None,
) -> FastAPI:
    """装配应用；测试可注入假 provider 与确定性时钟，不注入时用生产实现。"""
    ensure_schema()
    prune_sessions()
    load_config()  # 启动即校验集中配置，坏配置让应用起不来，不带病运行。

    application = FastAPI(title="自适应 AI 学习系统（小学数学）")
    graph = load_knowledge_graph()
    # 记账点在装配层统一套上（#8 C）：生产 provider 与测试注入的假 provider
    # 都过同一层，Token 统计口径与实现无关。轨迹埋点（#13）看到的名字照旧透传。
    llm = MeteredProvider(provider if provider is not None else _default_provider())
    coordinator = Coordinator(graph, llm, clock=clock)
    application.include_router(build_router(coordinator))
    application.include_router(build_learner_account_router())
    application.include_router(build_guide_router(coordinator))
    application.include_router(build_learner_task_router())
    application.include_router(build_guide_task_router(coordinator, TaskAdvisor(graph, llm)))
    application.include_router(build_learner_message_router())
    application.include_router(build_guide_message_router())
    # 系统组四页（#8 A/B/C/D）：骨架先挂空路由，各特性只填自己的模块。
    application.include_router(build_guide_review_router(coordinator))
    application.include_router(build_guide_corpus_router(coordinator))
    application.include_router(build_guide_usage_router())
    application.include_router(build_guide_logs_router())

    @application.middleware("http")
    async def _record_server_errors(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        """5xx 一律补一行 http_5xx（#8 D 的埋点之一）。

        不在这里 try/except：未处理器异常继续上抛给 FastAPI 的默认 500 流程，
        中间件只观察响应码，不改写异常路径（写成吞异常会把真错误藏掉）。
        """
        response = await call_next(request)
        if response.status_code >= 500:
            system_log.log_event(
                "error",
                "http_5xx",
                f"{request.method} {request.url.path} → {response.status_code}",
                source="http",
            )
        return response

    @application.exception_handler(QuestionGenerationError)
    def _generation_failed(_request: Request, exc: QuestionGenerationError) -> JSONResponse:
        """出题重试耗尽：明确回 503，不把内部异常泄露成 500。

        归入 ``question_degraded`` 家族（降级路径的最差形态：连例题变形都做不出）；
        级别记 error 而非 warning——warning 的那几条最终还有兜底内容下发，这条没有。
        这行不叫 http_5xx：状态码的通用埋点由上面的中间件负责，此处补的是原因侧。
        """
        system_log.log_event(
            "error",
            "question_degraded",
            f"出题重试耗尽且无法降级：{exc}",
            source="coordinator",
        )
        return JSONResponse(status_code=503, content={"detail": str(exc)})

    return application


def _default_provider() -> LLMProvider:
    """生产 provider：有 key 才构造会发请求的实现，没 key 用明确失败的占位。"""
    api_key = os.environ.get("DEEPSEEK_API_KEY")
    if not api_key:
        return _MissingKeyProvider()
    return RetryingProvider(DeepSeekProvider(api_key=api_key))


app = create_app()
