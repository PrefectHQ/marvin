import pytest
from pydantic_ai import UnexpectedModelBehavior, capture_run_messages
from pydantic_ai.models.test import TestModel

import marvin
from marvin.memory.memory import MemoryProvider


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


async def test_automatic_recall_uses_task_then_agent_memory_order():
    lookups = []

    class Provider(MemoryProvider):
        async def add(self, memory_key, content):
            raise AssertionError("Unexpected memory write")

        async def delete(self, memory_key, memory_id):
            raise AssertionError("Unexpected memory deletion")

        async def search(self, memory_key, query, n=20):
            lookups.append(memory_key)
            return {"fixture": memory_key}

    class FixedHashMemory(marvin.Memory):
        # Make the old set's order deterministic and different from the declaration.
        def __hash__(self):
            return int(self.key[-1])

    provider = Provider()
    task_memories = [
        FixedHashMemory(key, provider=provider, auto_use=True)
        for key in ("task3", "task1")
    ]
    agent_memories = [
        FixedHashMemory(key, provider=provider, auto_use=True)
        for key in ("agent2", "agent0")
    ]
    agent_memories.insert(1, FixedHashMemory("disabled4", provider=provider))
    agent = marvin.Agent(model=TestModel(call_tools=[]), memories=agent_memories)

    with capture_run_messages() as messages:
        await marvin.run_async(
            "Return a short answer.",
            agents=[agent],
            memories=task_memories,
            thread=marvin.Thread(),
        )

    recalls = [
        part.content.split("<Memory key=", 1)[1].split(">", 1)[0]
        for message in messages
        for part in message.parts
        if part.part_kind == "user-prompt"
        and isinstance(part.content, str)
        and part.content.startswith("Automatically recalled memories: ")
    ]
    assert lookups == recalls == ["task3", "task1", "agent2", "agent0"]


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
