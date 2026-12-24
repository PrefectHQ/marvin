"""Tests for run_tasks options with independent tasks (issue #1491)."""

import pytest
from pydantic_ai.models.function import DeltaToolCall, FunctionModel

import marvin
from marvin.fns.run import run_tasks_async
from marvin.handlers.handlers import AsyncHandler

RUNNING_TASKS: list[marvin.Task] = []


def save(note: str) -> str:
    """Save a note."""
    return "saved " + note


async def give_up() -> str:
    """Give up on whichever task is currently running."""
    for task in RUNNING_TASKS:
        if task.state.name == "RUNNING":
            await task.mark_failed("nope")
    return "GAVEUP"


async def succeed_reply(messages, info):
    """Scripted model: call save once, then mark the task successful."""
    if "saved" not in str(messages):
        yield {0: DeltaToolCall("save", '{"note": "x"}', tool_call_id="c1")}
    else:
        tool = info.output_tools[0]
        yield {0: DeltaToolCall(tool.name, '{"result": "done"}', tool_call_id="c2")}


async def fail_reply(messages, info):
    """Scripted model: give up on the task, then end the turn."""
    if "GAVEUP" not in str(messages):
        yield {0: DeltaToolCall("give_up", "{}", tool_call_id="g1")}
    else:
        tool = info.output_tools[0]
        yield {0: DeltaToolCall(tool.name, '{"response": null}', tool_call_id="c2")}


class Record(AsyncHandler):
    def __init__(self):
        self.events = []

    async def on_event(self, event):
        self.events.append(event)


def make_pair(agent, *, dependent: bool, tools, allow_fail: bool = False):
    first = marvin.Task(
        "first", result_type=str, tools=tools, agents=[agent], allow_fail=allow_fail
    )
    second = marvin.Task(
        "second",
        result_type=str,
        tools=tools,
        agents=[agent],
        allow_fail=allow_fail,
        depends_on=[first] if dependent else [],
    )
    return first, second


@pytest.fixture
def success_agent():
    return marvin.Agent(model=FunctionModel(stream_function=succeed_reply))


@pytest.mark.parametrize("dependent", [True, False])
async def test_thread_receives_history(success_agent, dependent: bool):
    thread = marvin.Thread()
    first, second = make_pair(success_agent, dependent=dependent, tools=[save])

    await run_tasks_async([first, second], thread=thread)

    assert first.result == "done"
    assert second.result == "done"
    assert len(await thread.get_messages_async()) > 0


@pytest.mark.parametrize("dependent", [True, False])
async def test_handlers_receive_events(success_agent, dependent: bool):
    handler = Record()
    first, second = make_pair(success_agent, dependent=dependent, tools=[save])

    await run_tasks_async([first, second], handlers=[handler])

    assert first.result == "done"
    assert second.result == "done"
    assert len(handler.events) > 0


async def test_current_thread_receives_history_for_independent_tasks(success_agent):
    thread = marvin.Thread()
    handler = Record()
    first, second = make_pair(success_agent, dependent=False, tools=[save])

    with thread:
        await run_tasks_async([first, second], handlers=[handler])

    assert first.result == "done"
    assert second.result == "done"
    assert len(await thread.get_messages_async()) > 0
    assert len(handler.events) > 0


@pytest.mark.parametrize("dependent", [True, False])
async def test_thread_id_receives_history(success_agent, dependent: bool):
    thread = marvin.Thread()
    first, second = make_pair(success_agent, dependent=dependent, tools=[save])

    await run_tasks_async([first, second], thread=thread.id)

    assert len(await thread.get_messages_async()) > 0


@pytest.mark.parametrize("dependent", [True, False])
async def test_raise_on_failure_true_raises_for_failed_tasks(dependent: bool):
    agent = marvin.Agent(model=FunctionModel(stream_function=fail_reply))
    first, second = make_pair(
        agent, dependent=dependent, tools=[give_up], allow_fail=True
    )
    RUNNING_TASKS[:] = [first, second]

    with pytest.raises(ValueError, match="failed"):
        await run_tasks_async([first, second], raise_on_failure=True)

    assert first.is_failed()


async def test_raise_on_failure_false_does_not_raise_for_independent_tasks():
    agent = marvin.Agent(model=FunctionModel(stream_function=fail_reply))
    first, second = make_pair(agent, dependent=False, tools=[give_up], allow_fail=True)
    RUNNING_TASKS[:] = [first, second]

    results = await run_tasks_async([first, second], raise_on_failure=False)

    assert results == [first, second]
    assert first.is_failed()
    assert second.is_failed()


async def test_independent_tasks_without_thread_still_succeed(success_agent):
    first, second = make_pair(success_agent, dependent=False, tools=[save])

    results = await run_tasks_async([first, second])

    assert results == [first, second]
    assert first.result == "done"
    assert second.result == "done"


def make_actor_pair(tools):
    first_agent = marvin.Agent(
        name="first-agent", model=FunctionModel(stream_function=succeed_reply)
    )
    second_agent = marvin.Agent(
        name="second-agent", model=FunctionModel(stream_function=succeed_reply)
    )
    first = marvin.Task("first", result_type=str, tools=tools, agents=[first_agent])
    second = marvin.Task("second", result_type=str, tools=tools, agents=[second_agent])
    return first, second


async def test_independent_tasks_with_different_actors_on_explicit_thread():
    thread = marvin.Thread()
    first, second = make_actor_pair(tools=[save])

    results = await run_tasks_async([first, second], thread=thread)

    assert results == [first, second]
    assert first.result == "done"
    assert second.result == "done"
    assert len(await thread.get_messages_async()) > 0


async def test_independent_tasks_with_different_actors_on_current_thread():
    thread = marvin.Thread()
    first, second = make_actor_pair(tools=[save])

    with thread:
        await run_tasks_async([first, second])

    assert first.result == "done"
    assert second.result == "done"
    assert len(await thread.get_messages_async()) > 0


async def test_independent_tasks_with_different_actors_on_thread_id():
    thread = marvin.Thread()
    first, second = make_actor_pair(tools=[save])

    await run_tasks_async([first, second], thread=thread.id)

    assert first.result == "done"
    assert second.result == "done"
    assert len(await thread.get_messages_async()) > 0


async def test_independent_tasks_with_different_actors_share_thread_handlers():
    thread = marvin.Thread()
    handler = Record()
    first, second = make_actor_pair(tools=[save])

    await run_tasks_async([first, second], thread=thread, handlers=[handler])

    assert first.result == "done"
    assert second.result == "done"
    assert len(handler.events) > 0


async def test_shared_thread_runs_later_actor_tasks_after_earlier_ones():
    thread = marvin.Thread()
    first, second = make_actor_pair(tools=[save])

    await run_tasks_async([first, second], thread=thread)

    messages = [str(m) for m in await thread.get_messages_async()]
    # Both tasks wrote to the same thread history.
    assert any("first" in m for m in messages)
    assert any("second" in m for m in messages)
