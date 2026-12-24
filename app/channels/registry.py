"""The configured channel providers. Imported only by the gate and the entry points (I3)."""

from collections.abc import Iterable

from app.config import Settings
from app.core.errors import AppError
from app.recorder.recorder import Recorder

from .eval import EvalProvider
from .port import ChannelProvider
from .webchat import WebChatProvider


class UnknownChannel(AppError):
    code = "UNKNOWN_CHANNEL"


class ChannelRegistry:
    def __init__(self, providers: Iterable[ChannelProvider]) -> None:
        self._providers = {provider.name: provider for provider in providers}

    def get(self, name: str) -> ChannelProvider:
        try:
            return self._providers[name]
        except KeyError:
            raise UnknownChannel("unknown channel") from None


def build_registry(settings: Settings, recorder: Recorder) -> ChannelRegistry:
    providers: list[ChannelProvider] = [WebChatProvider(recorder)]
    if settings.eval_hooks_enabled:
        providers.append(EvalProvider())
    return ChannelRegistry(providers)
