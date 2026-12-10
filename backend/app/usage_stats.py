"""Token 调用统计的只读聚合（#8 C）：把 ``llm_calls`` 汇成总量 / 按 agent / 按日。

口径（design §4.C，冻结）：

- 区间是「UTC 今天往前 ``days-1`` 天」到 UTC 今天，按 ``substr(ts, 1, 10)``
  分桶——``ts`` 是 ISO UTC 串，前 10 位就是 UTC 日期，按字符串比较即可；
- ``outcome='error'`` 算一次失败，仍计入 calls；
- 没上报 usage 的行（三列 NULL）tokens 记 0，但 calls/failed 照算：少报的是用量，
  不是调用本身；
- ``by_day`` 补齐区间内缺失日期为 0、日期升序，图表因此不用自己补空档。

聚合放在 Python 而不是三条 SQL：90 天窗口的行数在千级，一次读出、补零与排序
一处写清，比让 ``SUM`` 去对付 NULL 更好读。
"""

from __future__ import annotations

from contextlib import closing
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta

from app.db import connect

MIN_DAYS = 1
MAX_DAYS = 90
DEFAULT_DAYS = 30

_SELECT_WINDOW = """
SELECT substr(ts, 1, 10) AS day, agent, outcome,
       COALESCE(prompt_tokens, 0) AS prompt_tokens,
       COALESCE(completion_tokens, 0) AS completion_tokens,
       COALESCE(total_tokens, 0) AS total_tokens
FROM llm_calls
WHERE substr(ts, 1, 10) BETWEEN ? AND ?
"""


@dataclass(frozen=True)
class TokenTotals:
    """区间内的总量：调用与失败次数，以及三种 Token 数。"""

    calls: int
    failed: int
    prompt_tokens: int
    completion_tokens: int
    total_tokens: int


@dataclass(frozen=True)
class AgentUsage:
    """一个 agent 在区间内的一行：量级与失败数并排，失败多的 agent 一眼看得见。"""

    agent: str
    calls: int
    failed: int
    total_tokens: int
    prompt_tokens: int
    completion_tokens: int


@dataclass(frozen=True)
class DayUsage:
    """一天的一行：按日的图形只画调用次数与总 tokens，够回答「哪天烧得多」。"""

    date: str
    calls: int
    total_tokens: int


@dataclass(frozen=True)
class TokenStats:
    """``GET /guide/token-stats`` 的完整结果：窗口天数 + 三块聚合。"""

    days: int
    totals: TokenTotals
    by_agent: list[AgentUsage]
    by_day: list[DayUsage]


@dataclass
class _Aggregate:
    """可变的累加器：读完一行加一次，最后才冻结成交付用的 dataclass。"""

    calls: int = 0
    failed: int = 0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0

    def add(self, *, failed: bool, prompt: int, completion: int, total: int) -> None:
        self.calls += 1
        self.failed += 1 if failed else 0
        self.prompt_tokens += prompt
        self.completion_tokens += completion
        self.total_tokens += total


def utc_today() -> date:
    """统计窗口的「今天」：与 ``llm_calls.ts`` 同一口径，按 UTC 算。"""
    return datetime.now(UTC).date()


def summarise(days: int) -> TokenStats:
    """汇总最近 ``days`` 天（含今天）的调用与 Token 用量。

    ``days`` 的边界由端点校验（``MIN_DAYS``–``MAX_DAYS``），这里按调用方已校验处理；
    空库返回全 0 与一份补零的 ``by_day``，不是错误。
    """
    today = utc_today()
    start = today - timedelta(days=days - 1)
    buckets = {(start + timedelta(days=offset)).isoformat(): _Aggregate() for offset in range(days)}
    totals = _Aggregate()
    agents: dict[str, _Aggregate] = {}

    with closing(connect()) as connection:
        rows = connection.execute(_SELECT_WINDOW, (start.isoformat(), today.isoformat())).fetchall()

    for row in rows:
        day = str(row["day"])
        agent = str(row["agent"])
        failed = str(row["outcome"]) == "error"
        prompt = int(row["prompt_tokens"])
        completion = int(row["completion_tokens"])
        total = int(row["total_tokens"])
        totals.add(failed=failed, prompt=prompt, completion=completion, total=total)
        agents.setdefault(agent, _Aggregate()).add(
            failed=failed, prompt=prompt, completion=completion, total=total
        )
        # BETWEEN 已保证 day 落在区间内，bucket 必然存在——缺了就是口径 bug，不静默丢行。
        buckets[day].add(failed=failed, prompt=prompt, completion=completion, total=total)

    return TokenStats(
        days=days,
        totals=TokenTotals(
            calls=totals.calls,
            failed=totals.failed,
            prompt_tokens=totals.prompt_tokens,
            completion_tokens=totals.completion_tokens,
            total_tokens=totals.total_tokens,
        ),
        # 用量大的 agent 排前面；同量按名字，列表顺序稳定，界面不跳。
        by_agent=[
            AgentUsage(
                agent=name,
                calls=aggregate.calls,
                failed=aggregate.failed,
                total_tokens=aggregate.total_tokens,
                prompt_tokens=aggregate.prompt_tokens,
                completion_tokens=aggregate.completion_tokens,
            )
            for name, aggregate in sorted(
                agents.items(), key=lambda item: (-item[1].total_tokens, item[0])
            )
        ],
        # dict 保持构造顺序（日期升序），不依赖 SQL 的返回顺序。
        by_day=[
            DayUsage(date=day, calls=aggregate.calls, total_tokens=aggregate.total_tokens)
            for day, aggregate in buckets.items()
        ],
    )
