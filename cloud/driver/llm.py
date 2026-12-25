"""The model browser-use drives with, wherever it runs: a step's messages turned into plain JSON,
handed to whoever holds the model (``ask``), and its text read back as the step's own shape."""

from __future__ import annotations

from typing import Any, Awaitable, Callable, Dict, List, Optional, Type, TypeVar

from pydantic import BaseModel, ValidationError

T = TypeVar("T", bound=BaseModel)
# ``ask(messages, response_format)``: the model's text.
Ask = Callable[[List[Dict[str, Any]], Optional[Dict[str, Any]]], Awaitable[str]]


class AskedLLM:
    """A `browser_use.llm.base.BaseChatModel` that holds no key: every step is ``ask``ed."""

    _verified_api_keys = True

    def __init__(self, ask: Ask):
        self.ask = ask
        self.model = "sandy"

    @property
    def provider(self) -> str:
        return "sandy"

    @property
    def name(self) -> str:
        return "sandy"

    @property
    def model_name(self) -> str:
        return self.model

    @classmethod
    def __get_pydantic_core_schema__(cls, source_type: Any, handler: Any) -> Any:
        """browser-use keeps its model in a pydantic field: any object will do."""
        from pydantic_core import core_schema
        return core_schema.any_schema()

    async def ainvoke(self, messages: List[Any], output_format: Optional[Type[T]] = None, **kwargs: Any):
        from browser_use.llm.exceptions import ModelProviderError
        from browser_use.llm.openai.serializer import OpenAIMessageSerializer
        from browser_use.llm.schema import SchemaOptimizer
        from browser_use.llm.views import ChatInvokeCompletion

        sent = OpenAIMessageSerializer.serialize_messages(messages)
        response_format = None
        if output_format is not None:
            response_format = {"type": "json_schema", "json_schema": {
                "name": "agent_output", "strict": True,
                "schema": SchemaOptimizer.create_optimized_json_schema(output_format)}}
        try:
            text = await self.ask(sent, response_format)
            completion = output_format.model_validate_json(text) if output_format is not None else text
        except (ValidationError, ValueError, RuntimeError, OSError, AttributeError, IndexError) as exc:
            raise ModelProviderError(message=f"the browser's step failed: {type(exc).__name__}",
                                     model=self.name) from exc
        return ChatInvokeCompletion(completion=completion, usage=None)
