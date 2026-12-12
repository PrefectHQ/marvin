from collections.abc import AsyncIterator
from typing import Literal

import pytest
from pydantic_ai import ImageUrl
from pydantic_ai.messages import (
    ModelMessage,
    ModelRequest,
    SystemPromptPart,
    UserPromptPart,
)
from pydantic_ai.models.function import AgentInfo, DeltaToolCall, FunctionModel
from pydantic_ai.profiles import ModelProfile

import marvin
from marvin import Agent, Task, Thread


@pytest.mark.parametrize("suffix", [None, "system", "assistant", "empty"])
async def test_llm_call_preserves_original_user_message(
    suffix: Literal["system", "assistant", "empty"] | None,
) -> None:
    requests: list[list[str]] = []

    async def respond(
        messages: list[ModelMessage], info: AgentInfo
    ) -> AsyncIterator[dict[int, DeltaToolCall]]:
        requests.append(
            [
                part.content
                for message in messages
                for part in message.parts
                if isinstance(part, (SystemPromptPart, UserPromptPart))
                and isinstance(part.content, str)
            ]
        )
        yield {
            0: DeltaToolCall(
                name=info.output_tools[0].name, json_args='{"result": "ok"}'
            )
        }

    thread = Thread()
    model = FunctionModel(
        stream_function=respond,
        profile=ModelProfile(supports_inline_system_prompts=True),
    )
    task = Task("Answer the question.", agents=[Agent(model=model)])
    question = "When is the next maintenance window?"
    user_message = None
    rule_message = None
    if suffix == "empty":
        await task.mark_running()
    else:
        await task.mark_running(thread=thread)
        user_message = await thread.add_user_message_async(question)
    if suffix == "system":
        rule_message = await thread.add_system_message_async("Answer in UTC.")
    elif suffix == "assistant":
        await thread.add_agent_message_async("I will check.")

    await marvin.run_tasks_async([task], thread=thread)

    assert len(requests) == 1
    reopened = Thread(id=thread.id)
    [call] = await reopened.get_llm_calls_async()
    recorded = await call.get_messages_async()
    prompt_ids = [message.id for message in recorded.prompt]
    assert len(prompt_ids) == len(set(prompt_ids))
    if user_message is None:
        assert requests[0][-1] == " "
        assert not any(
            isinstance(part, UserPromptPart)
            for message in recorded.prompt
            for part in message.message.parts
        )
    else:
        assert requests[0].count(question) == 1
        assert prompt_ids.count(user_message.id) == 1
        assert user_message.id not in [message.id for message in recorded.completion]
        history = await reopened.get_messages_async()
        assert sum(message.id == user_message.id for message in history) == 1
        assert (
            sum(
                isinstance(part, UserPromptPart) and part.content == question
                for message in history
                for part in message.message.parts
            )
            == 1
        )
        if suffix != "assistant":
            assert prompt_ids[-1] == user_message.id
    if rule_message is not None:
        assert requests[0].index("Answer in UTC.") < requests[0].index(question)
        assert prompt_ids.index(rule_message.id) < prompt_ids.index(user_message.id)


@pytest.mark.parametrize("system_suffix", [False, True])
@pytest.mark.parametrize("include_image", [False, True])
async def test_llm_call_records_all_multipart_input(
    system_suffix: bool, include_image: bool
) -> None:
    requests = []

    async def respond(
        messages: list[ModelMessage], info: AgentInfo
    ) -> AsyncIterator[dict[int, DeltaToolCall]]:
        requests.append(messages)
        yield {
            0: DeltaToolCall(
                name=info.output_tools[0].name, json_args='{"result": "ok"}'
            )
        }

    model = FunctionModel(
        stream_function=respond,
        profile=ModelProfile(supports_inline_system_prompts=True),
    )
    thread = Thread()
    task = Task("Answer the question.", agents=[Agent(model=model)])
    await task.mark_running(thread=thread)
    parts = [UserPromptPart("First question"), UserPromptPart("Final instruction")]
    expected = ["First question", "Final instruction"]
    if include_image:
        image = ImageUrl(url="https://example.com/image.jpg")
        parts.insert(1, UserPromptPart(["Describe this image:", image]))
        expected = [
            "First question",
            "Describe this image:",
            image,
            "Final instruction",
        ]
    [user_message] = await thread.add_messages_async([ModelRequest(parts=parts)])
    if system_suffix:
        await thread.add_system_message_async("Answer in UTC.")

    await marvin.run_tasks_async([task], thread=thread)

    assert len(requests) == 1
    sent_parts = [part for message in requests[0] for part in message.parts]
    assert isinstance(sent_parts[-1], UserPromptPart)
    assert sent_parts[-1].content == expected
    if system_suffix:
        assert any(
            isinstance(part, SystemPromptPart) and part.content == "Answer in UTC."
            for part in sent_parts[:-1]
        )
    reopened = Thread(id=thread.id)
    [call] = await reopened.get_llm_calls_async()
    recorded = await call.get_messages_async()
    prompt_ids = [message.id for message in recorded.prompt]
    assert len(prompt_ids) == len(set(prompt_ids))
    assert prompt_ids[-1] == user_message.id
    assert recorded.prompt[-1].message.parts == parts
    assert user_message.id not in [message.id for message in recorded.completion]
    history = await reopened.get_messages_async()
    assert sum(message.id == user_message.id for message in history) == 1
