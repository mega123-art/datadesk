"""A scripted provider for tests: free, offline and deterministic."""

from datadesk.shared.model_gateway import ModelRequest, ModelResponse, ModelSpec, Usage


class FakeProvider:
    name = "fake"

    def __init__(self, replies: list[str | ModelResponse]) -> None:
        self._replies = list(replies)
        self.calls: list[tuple[ModelSpec, ModelRequest]] = []

    def complete(self, spec: ModelSpec, request: ModelRequest) -> ModelResponse:
        self.calls.append((spec, request))
        if not self._replies:
            raise AssertionError("FakeProvider has no scripted reply left")
        reply = self._replies.pop(0)
        if isinstance(reply, ModelResponse):
            return reply
        return ModelResponse(reply, self.name, spec.model, Usage(0, 0), "end")
