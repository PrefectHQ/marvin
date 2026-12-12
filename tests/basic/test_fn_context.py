import asyncio
import threading
from collections.abc import AsyncIterator

import pytest
from pydantic_ai.messages import ModelMessage, ModelMessagesTypeAdapter
from pydantic_ai.models.function import AgentInfo, DeltaToolCall, FunctionModel
from pydantic_ai.profiles import ModelProfile

import marvin


@pytest.fixture
def context_agent() -> tuple[marvin.Agent, list[str]]:
    requests: list[str] = []

    async def respond(
        messages: list[ModelMessage], info: AgentInfo
    ) -> AsyncIterator[dict[int, DeltaToolCall]]:
        requests.append(ModelMessagesTypeAdapter.dump_json(messages).decode())
        yield {
            0: DeltaToolCall(
                name=info.output_tools[0].name,
                json_args='{"result":"generated answer"}',
            )
        }

    model = FunctionModel(
        stream_function=respond,
        profile=ModelProfile(supports_inline_system_prompts=True),
    )
    return marvin.Agent(model=model), requests


async def test_async_fn_awaits_pending_context_in_callers_loop(
    context_agent: tuple[marvin.Agent, list[str]],
) -> None:
    agent, requests = context_agent
    calls = []

    async def retrieve() -> str:
        await asyncio.sleep(0)
        return "retrieved-context-marker"

    retrieval = asyncio.create_task(retrieve())

    @marvin.fn(agent=agent)
    async def summarize(topic: str, limit: int = 2) -> str:
        """Summarize {{ topic }} in {{ limit }} sentences."""
        calls.append((topic, limit))
        return await retrieval

    assert not retrieval.done()
    result = await summarize("agent tools")

    assert result == "generated answer"
    assert calls == [("agent tools", 2)]
    assert len(requests) == 1
    assert requests[0].count("retrieved-context-marker") == 1
    assert "Summarize agent tools in 2 sentences." in requests[0]


async def test_async_fn_collects_context_once(
    context_agent: tuple[marvin.Agent, list[str]],
) -> None:
    agent, requests = context_agent
    calls = []

    @marvin.fn(agent=agent)
    async def answer() -> str:
        """Answer using the supplied context."""
        calls.append("called")
        await asyncio.sleep(0)
        return "async-context-marker"

    assert await answer() == "generated answer"
    assert calls == ["called"]
    assert len(requests) == 1
    assert requests[0].count("async-context-marker") == 1


async def test_async_fn_propagates_body_error(
    context_agent: tuple[marvin.Agent, list[str]],
) -> None:
    agent, requests = context_agent
    error = ValueError("retrieval failed")
    calls = []

    @marvin.fn(agent=agent)
    async def answer() -> str:
        calls.append("called")
        await asyncio.sleep(0)
        raise error

    with pytest.raises(ValueError) as caught:
        await answer()

    assert caught.value is error
    assert calls == ["called"]
    assert requests == []


async def test_async_fn_cancellation_reaches_context_body(
    context_agent: tuple[marvin.Agent, list[str]],
) -> None:
    agent, requests = context_agent
    pending: asyncio.Future[str] = asyncio.get_running_loop().create_future()
    calls = []

    @marvin.fn(agent=agent)
    async def answer() -> str:
        calls.append("started")
        try:
            return await pending
        except asyncio.CancelledError:
            calls.append("cancelled")
            raise

    task = asyncio.create_task(answer())
    await asyncio.sleep(0)
    if task.done():
        await task
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task

    assert calls == ["started", "cancelled"]
    assert pending.cancelled()
    assert requests == []


def test_sync_fn_collects_context_on_calling_thread(
    context_agent: tuple[marvin.Agent, list[str]],
) -> None:
    agent, requests = context_agent
    calling_thread = threading.get_ident()
    calls = []

    @marvin.fn(agent=agent)
    def answer() -> str:
        calls.append(threading.get_ident())
        return "sync-context-marker"

    assert answer() == "generated answer"
    assert calls == [calling_thread]
    assert len(requests) == 1
    assert requests[0].count("sync-context-marker") == 1


def test_sync_as_task_collects_context_without_model_request(
    context_agent: tuple[marvin.Agent, list[str]],
) -> None:
    agent, requests = context_agent
    calls = []

    @marvin.fn(agent=agent)
    def answer(topic: str, limit: int = 2) -> str:
        """Summarize {{ topic }} in {{ limit }} sentences."""
        calls.append((topic, limit))
        return "sync-task-context"

    task = answer.as_task("agent tools")

    assert isinstance(task, marvin.Task)
    assert task.context["Additional context"] == "sync-task-context"
    assert task.context["Function arguments"] == {"topic": "agent tools", "limit": 2}
    assert (
        task.context["Function definition"]["docstring"]
        == "Summarize agent tools in 2 sentences."
    )
    assert calls == [("agent tools", 2)]
    assert requests == []


async def test_async_as_task_remains_synchronous(
    context_agent: tuple[marvin.Agent, list[str]],
) -> None:
    agent, requests = context_agent
    calls = []

    @marvin.fn(agent=agent)
    async def answer() -> str:
        calls.append("called")
        await asyncio.sleep(0)
        return "async-task-context"

    task = answer.as_task()

    assert isinstance(task, marvin.Task)
    assert task.context["Additional context"] == "async-task-context"
    assert calls == ["called"]
    assert requests == []
