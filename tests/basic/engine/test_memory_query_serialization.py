"""Automatic recall must serialize stored Message wrappers without warnings."""

import warnings
from dataclasses import dataclass, field

import pytest
from pydantic_ai import ImageUrl
from pydantic_ai.models.test import TestModel

import marvin
from marvin import Agent, Memory, Thread
from marvin.engine.orchestrator import Orchestrator
from marvin.memory.memory import MemoryProvider
from marvin.tasks.task import Task
from marvin.thread import message_adapter


@dataclass(kw_only=True)
class RecordingMemory(MemoryProvider):
    queries: list[tuple[str, str, int]] = field(default_factory=list)

    async def add(self, memory_key: str, content: str) -> str:
        raise AssertionError("This fixture only recalls memories")

    async def delete(self, memory_key: str, memory_id: str) -> None:
        raise AssertionError("This fixture only recalls memories")

    async def search(self, memory_key: str, query: str, n: int = 20) -> dict[str, str]:
        self.queries.append((memory_key, query, n))
        return {"fixture": "A synthetic remembered fact"}


@pytest.mark.parametrize("history", ["empty", "text", "multipart"])
async def test_recall_query_keeps_legacy_json_without_serializer_warning(
    history: str,
) -> None:
    thread = Thread()
    if history == "text":
        await thread.add_user_message_async("An earlier synthetic message")
    elif history == "multipart":
        await thread.add_user_message_async(
            [
                "An earlier synthetic message",
                ImageUrl(url="https://example.test/fixture.png"),
            ]
        )
    rows = await thread.get_messages_async(limit=3)
    # Compare exactly what the old serializer sent, including wrapper metadata.
    with warnings.catch_warnings():
        warnings.filterwarnings(
            "ignore", message="Pydantic serializer warnings:", category=UserWarning
        )
        expected = message_adapter.dump_json(rows).decode()

    provider = RecordingMemory()
    memory = Memory("local", provider=provider, auto_use=True)
    actor = Agent(model=TestModel(call_tools=[]), memories=[memory])
    task = Task("An offline task", memories=[memory])
    orchestrator = Orchestrator(tasks=[task], thread=thread)
    with warnings.catch_warnings():
        warnings.filterwarnings(
            "error", message="Pydantic serializer warnings:", category=UserWarning
        )
        await orchestrator._check_memories(actor, [task])

    assert provider.queries == [("local", expected, 3)]


@pytest.mark.parametrize("auto_use", [False, True])
async def test_run_reaches_offline_model_under_strict_serializer_warnings(
    auto_use: bool,
) -> None:
    thread = Thread()
    await thread.add_user_message_async("An earlier synthetic message")
    provider = RecordingMemory()
    model = TestModel(call_tools=[])
    agent = Agent(
        model=model, memories=[Memory("local", provider=provider, auto_use=auto_use)]
    )
    with warnings.catch_warnings():
        warnings.filterwarnings(
            "error", message="Pydantic serializer warnings:", category=UserWarning
        )
        await marvin.run_async("Answer briefly.", agents=[agent], thread=thread)

    assert len(provider.queries) == int(auto_use)
    assert model.last_model_request_parameters is not None
