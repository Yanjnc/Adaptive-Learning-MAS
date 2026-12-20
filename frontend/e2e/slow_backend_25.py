import time
from collections.abc import Iterator

from app.main import create_app
from app.providers import LLMProvider, LLMRequest
from app.providers.offline import OfflineProvider

TUTOR_TEXT = '先看看个位相加够不够十，再把十位算清楚。你可以先说说第一步。'


class SlowProvider(LLMProvider):
    def __init__(self) -> None:
        self._inner = OfflineProvider()

    @property
    def provider_name(self) -> str:
        return 'offline'

    def complete(self, request: LLMRequest) -> str:
        if request.agent == 'tutor':
            return TUTOR_TEXT
        return self._inner.complete(request)

    def stream(self, request: LLMRequest) -> Iterator[str]:
        if request.agent == 'tutor':
            for index in range(0, len(TUTOR_TEXT), 4):
                time.sleep(0.18)
                yield TUTOR_TEXT[index : index + 4]
            return
        yield from self._inner.stream(request)


app = create_app(provider=SlowProvider())
