import asyncio

import pytest
from pydantic_ai import UnexpectedModelBehavior
from pydantic_ai.models.function import DeltaToolCall, FunctionModel
from pydantic_ai.models.test import TestModel

import marvin


async def test_run_tasks_executes_shared_prerequisite_once():
    calls = []
    other_started = asyncio.Event()

    async def complete(messages, info):
        await asyncio.wait_for(other_started.wait(), timeout=5)
        tool = info.output_tools[0].name
        calls.append(tool)
        yield {0: DeltaToolCall(name=tool, json_args='{"result": "ok"}')}

    async def complete_other(messages, info):
        other_started.set()
        name = info.output_tools[0].name
        yield {0: DeltaToolCall(name=name, json_args='{"result": "other"}')}

    agent = marvin.Agent(model=FunctionModel(stream_function=complete))
    other = marvin.Agent(model=FunctionModel(stream_function=complete_other))
    source = marvin.Task("Fetch the data", agents=[agent])
    draft = marvin.Task("Summarize", agents=[agent], depends_on=[source])
    tasks = [
        marvin.Task("Review", agents=[agent], depends_on=[draft]),
        marvin.Task("Unrelated", agents=[other]),
        marvin.Task("Translate", agents=[agent], depends_on=[source]),
    ]

    results = await marvin.run_tasks_async(tasks)

    assert results == tasks
    assert tasks[1].result == "other"
    assert all(t.is_successful() for t in [source, draft, *tasks])
    assert calls.count(source.mark_successful_tool().__name__) == 1
    assert len(calls) == 4


async def test_run_tasks_waits_for_both_independent_branches(monkeypatch):
    left = marvin.Task("Load A")
    right = marvin.Task("Load B")
    done = marvin.Task("Load configuration")
    await done.mark_successful("ready")
    a = marvin.Task("Summarize A", depends_on=[left, done])
    b = marvin.Task("Summarize B", depends_on=[right, done])
    both = marvin.Task("Compare", depends_on=[left, right])
    started = asyncio.Barrier(2)
    finished = set()

    async def run_task(task, **kwargs):
        if task is both:
            assert finished == {a, b}
        else:
            # Neither branch should be forced to wait for the other.
            await asyncio.wait_for(started.wait(), timeout=5)
        finished.add(task)

    monkeypatch.setattr(marvin.Task, "run_async", run_task)
    await marvin.run_tasks_async([a, b, both])
    assert finished == {a, b, both}


def test_simple_run(test_model: TestModel):
    task = marvin.Task("Test task")
    test_model.custom_output_args = dict(task_id=task.id, result="hello world")
    result = task.run()
    assert result == "hello world"


def test_simple_run_with_result_type(test_model: TestModel):
    task = marvin.Task("Test task", result_type=int)
    test_model.custom_output_args = dict(task_id=task.id, result=1)
    result = task.run()
    assert result == 1


@pytest.mark.skip(reason="TODO: what is the expected behavior here?")
def test_simple_run_with_wrong_result_type(test_model: TestModel):
    task = marvin.Task("Test task", result_type=int)
    test_model.custom_output_args = dict(task_id=task.id, result="hello world")
    with pytest.raises(UnexpectedModelBehavior):
        task.run()


@pytest.mark.skip(reason="TODO: solve Received empty model response")
def test_run_with_thread(test_model: TestModel):
    thread = marvin.Thread()
    result = marvin.run("say 'hello world'", thread=thread)
    assert result == "hello world"
