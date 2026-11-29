from asyncio import CancelledError
from unittest.mock import Mock

import pytest
from pydantic_ai.messages import UserPromptPart
from pydantic_ai.models.test import TestModel

import marvin
from marvin.memory.memory import MemoryProvider


async def recalled_messages(thread: marvin.Thread) -> list[str]:
    messages = await thread.get_messages_async()
    return [
        part.content
        for message in messages
        for part in message.message.parts
        if isinstance(part, UserPromptPart)
        and isinstance(part.content, str)
        and part.content.startswith("Automatically recalled memories: ")
    ]


@pytest.mark.parametrize("error_type", [RuntimeError, CancelledError])
async def test_automatic_recall_is_saved_only_after_all_searches_complete(error_type):
    provider = Mock(spec=MemoryProvider)
    provider.search.side_effect = [
        {"first": "recall-marker"},
        error_type("second lookup interrupted"),
        {"first": "recall-marker"},
        {"second": "another recall"},
    ]
    model = TestModel(call_tools=[])
    actor = marvin.Agent(
        model=model,
        memories=[
            marvin.Memory(key, provider=provider, auto_use=True)
            for key in ("first", "second")
        ],
    )
    thread = marvin.Thread()
    await thread.add_user_message_async("Starting prompt.")

    with pytest.raises(error_type, match="second lookup interrupted"):
        await marvin.run_async("Answer briefly.", agents=[actor], thread=thread)

    assert model.last_model_request_parameters is None
    reopened_thread = marvin.Thread(id=thread.id)
    assert await recalled_messages(reopened_thread) == []

    await marvin.run_async("Answer briefly.", agents=[actor], thread=reopened_thread)

    queries = [call.args[1] for call in provider.search.await_args_list]
    assert len(queries) == 4
    assert all("recall-marker" not in query for query in queries[2:])
    recalls = await recalled_messages(reopened_thread)
    assert len(recalls) == 2
    assert any("recall-marker" in recall for recall in recalls)
    assert any("another recall" in recall for recall in recalls)
