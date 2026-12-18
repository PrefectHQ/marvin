from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from pydantic_ai import ImageUrl
from pydantic_ai.messages import (
    ModelMessage,
    SystemPromptPart,
    UserPromptPart,
)
from pydantic_ai.models.function import AgentInfo, DeltaToolCall, FunctionModel
from pydantic_ai.profiles import ModelProfile
from sqlalchemy import event

import marvin
from marvin import Thread
from marvin.agents.agent import Agent
from marvin.database import DBMessage, get_async_session
from marvin.engine.llm import AgentMessage, SystemMessage, UserMessage
from marvin.engine.orchestrator import Orchestrator
from marvin.memory.memory import Memory, MemoryProvider
from marvin.tasks.task import Task
from marvin.thread import Message


@pytest.mark.parametrize("hidden_count", [0, 300], ids=["visible", "system-gap"])
async def test_automatic_memory_uses_latest_visible_messages(hidden_count: int) -> None:
    class RecordingMemoryProvider(MemoryProvider):
        def __init__(self) -> None:
            self.queries: list[str] = []

        async def add(self, memory_key: str, content: str) -> str:
            raise NotImplementedError

        async def delete(self, memory_key: str, memory_id: str) -> None:
            raise NotImplementedError

        async def search(
            self, memory_key: str, query: str, n: int = 20
        ) -> dict[str, str]:
            self.queries.append(query)
            return {}

    provider = RecordingMemoryProvider()
    memory = Memory(key="history_regression", provider=provider, auto_use=True)
    thread = Thread()
    await thread._ensure_thread_exists()
    start = datetime(2025, 1, 1, tzinfo=UTC)
    history = [
        *[UserMessage(f"obsolete dialogue {i}") for i in range(104)],
        UserMessage("Remember the red folder."),
        AgentMessage("I will use the red folder."),
        UserMessage("Find it tomorrow."),
        *[SystemMessage(f"hidden rule {i}") for i in range(hidden_count)],
    ]
    async with get_async_session() as session:
        session.add_all(
            DBMessage.from_message(
                thread.id, message, created_at=start + timedelta(seconds=index)
            )
            for index, message in enumerate(history)
        )

    loaded_rows = 0

    def record_load(_message: DBMessage, _context: Any) -> None:
        nonlocal loaded_rows
        loaded_rows += 1

    # Observe recall before the orchestrator reads history again for model replay.
    event.listen(DBMessage, "load", record_load)
    try:
        await Orchestrator(tasks=[], thread=thread)._check_memories(
            actor=Agent(memories=[memory]), assigned_tasks=[]
        )
    finally:
        event.remove(DBMessage, "load", record_load)

    assert len(provider.queries) == 1
    query = provider.queries[0]
    assert "obsolete dialogue" not in query
    assert "hidden rule" not in query
    assert (
        query.index("Remember the red folder.")
        < query.index("I will use the red folder.")
        < query.index("Find it tomorrow.")
    )
    if hidden_count == 0:
        assert loaded_rows == 3


@pytest.mark.asyncio
async def test_get_messages_empty_thread():
    """Test _get_messages with an empty thread."""
    # Create objects directly in the test
    thread = Thread()
    actor = Agent()
    orchestrator = Orchestrator(tasks=[], thread=thread)
    task = Task("Test task")
    tasks = [task]

    # Call the method
    user_prompt, messages = await orchestrator._get_messages(actor, tasks)

    # Assertions
    assert user_prompt == " "  # Default minimal prompt
    assert len(messages) == 1  # Only system message
    assert isinstance(messages[0], Message)


@pytest.mark.asyncio
async def test_get_messages_with_user_content():
    """Test _get_messages when there's a user message in the thread."""
    # Create objects directly in the test
    thread = Thread()
    actor = Agent()
    orchestrator = Orchestrator(tasks=[], thread=thread)
    task = Task("Test task")
    tasks = [task]

    # Add a user message to the thread
    await thread.add_user_message_async("Test user prompt")

    # Call the method
    user_prompt, messages = await orchestrator._get_messages(actor, tasks)

    # Assertions
    assert user_prompt == "Test user prompt"
    assert len(messages) == 1  # Just the system message, user message was extracted
    assert isinstance(messages[0], Message)


@pytest.mark.asyncio
async def test_get_messages_with_multiple_messages():
    """Test _get_messages with multiple messages in history."""
    # Create objects directly in the test
    thread = Thread()
    actor = Agent()
    orchestrator = Orchestrator(tasks=[], thread=thread)
    task = Task("Test task")
    tasks = [task]

    # Add multiple messages to the thread
    await thread.add_user_message_async("First user message")
    await thread.add_agent_message_async("First AI message")
    await thread.add_user_message_async("Second user message")
    await thread.add_agent_message_async("Second AI message")
    await thread.add_user_message_async("Third user message")

    # Call the method
    user_prompt, messages = await orchestrator._get_messages(actor, tasks)

    # Assertions
    assert user_prompt == "Third user message"

    # Check message count - should be 5 messages:
    # 1 new system message + 4 original messages (minus the last user message)
    assert len(messages) == 5

    # Verify content
    system_message = messages[0]
    assert isinstance(system_message, Message)


@pytest.mark.asyncio
async def test_get_messages_with_non_user_last_message():
    """Test _get_messages when the last message is not a user message."""
    # Create objects directly in the test
    thread = Thread()
    actor = Agent()
    orchestrator = Orchestrator(tasks=[], thread=thread)
    task = Task("Test task")
    tasks = [task]

    # Add messages with AI message at the end
    await thread.add_user_message_async("First user message")
    await thread.add_agent_message_async("First AI message")
    await thread.add_user_message_async("Second user message")
    await thread.add_agent_message_async("Second AI message")

    # Call the method
    user_prompt, messages = await orchestrator._get_messages(actor, tasks)

    # Assertions
    assert user_prompt == " "  # Default minimal prompt

    # Should have 5 messages:
    # 1 new system message + 4 original messages
    assert len(messages) == 5


@pytest.mark.asyncio
async def test_get_messages_with_multiple_tasks():
    """Test _get_messages with multiple tasks."""
    # Create objects directly in the test
    thread = Thread()
    actor = Agent()
    orchestrator = Orchestrator(tasks=[], thread=thread)
    task1 = Task("First task")
    task2 = Task("Second task")
    tasks = [task1, task2]

    # Call the method
    user_prompt, messages = await orchestrator._get_messages(actor, tasks)

    # Assertions
    assert user_prompt == " "  # Default minimal prompt
    assert len(messages) == 1  # Only system message


@pytest.mark.asyncio
async def test_get_messages_extracts_user_prompt_correctly():
    """Test that _get_messages correctly extracts the user prompt."""
    # Create objects directly in the test
    thread = Thread()
    actor = Agent()
    orchestrator = Orchestrator(tasks=[], thread=thread)
    task = Task("Test task")
    tasks = [task]

    # Add a series of messages and ensure the last one is extracted
    await thread.add_user_message_async("First message")
    await thread.add_agent_message_async("First response")
    await thread.add_user_message_async("Second message")
    await thread.add_agent_message_async("Second response")
    await thread.add_user_message_async("Latest user prompt")

    # Call the method
    user_prompt, messages = await orchestrator._get_messages(actor, tasks)

    # Assertions
    assert user_prompt == "Latest user prompt"

    # Should have 5 messages:
    # 1 new system message + 4 original messages (minus the last user message)
    assert len(messages) == 5

    # Verify each message is included except the last user message
    message_kinds = [msg.message.kind for msg in messages[1:]]
    assert message_kinds == ["request", "response", "request", "response"]


def message_contents(messages: list[Message]) -> list[str]:
    return [part.content for m in messages for part in m.message.parts]


async def test_get_messages_replaces_rendered_prompt_and_keeps_system_messages():
    thread = Thread()
    orchestrator = Orchestrator(tasks=[], thread=thread)

    await orchestrator._get_messages(Agent(name="EarlierAgent"), [Task("Test task")])
    await thread.add_system_message_async("First rule")
    await thread.add_system_message_async("Second rule")
    await thread.add_user_message_async("User message")
    await thread.add_agent_message_async("AI response")
    await thread.add_system_message_async("Third rule")
    await thread.add_user_message_async("Final user message")

    for _ in range(2):
        user_prompt, messages = await orchestrator._get_messages(
            Agent(name="CurrentAgent"), [Task("Test task")]
        )
        rendered, *history = message_contents(messages)

        assert user_prompt == "Final user message"
        assert "CurrentAgent" in rendered
        assert history == [
            "First rule",
            "Second rule",
            "User message",
            "AI response",
            "Third rule",
        ]


async def test_get_messages_keeps_user_prompt_before_trailing_system_messages():
    thread = Thread()
    orchestrator = Orchestrator(tasks=[], thread=thread)
    await thread.add_agent_message_async("AI response")
    await thread.add_user_message_async("User message")
    await thread.add_system_message_async("First rule")
    await thread.add_system_message_async("Second rule")

    user_prompt, messages = await orchestrator._get_messages(
        Agent(), [Task("Test task")]
    )

    assert user_prompt == "User message"
    assert message_contents(messages)[1:] == [
        "AI response",
        "First rule",
        "Second rule",
    ]


async def test_get_messages_ignores_system_messages_without_a_source():
    """Rows stored before sources were recorded may be old rendered prompts."""
    thread = Thread()
    orchestrator = Orchestrator(tasks=[], thread=thread)
    await thread.add_user_message_async("User message")
    async with get_async_session() as session:
        session.add(DBMessage.from_message(thread.id, SystemMessage("Old prompt")))

    user_prompt, messages = await orchestrator._get_messages(
        Agent(), [Task("Test task")]
    )

    assert user_prompt == "User message"
    assert len(messages) == 1
    assert "Old prompt" not in message_contents(messages)[0]

    copied = await thread.get_messages_async(include_system_messages=True)
    other = Thread()
    await other.add_messages_async([m.message for m in copied])
    _, messages = await Orchestrator(tasks=[], thread=other)._get_messages(
        Agent(), [Task("Test task")]
    )
    assert "Old prompt" not in message_contents(messages)


async def test_rendered_prompt_from_run_history_is_not_replayed():
    """Pydantic AI drops request metadata when it merges adjacent requests."""

    async def respond(messages: list[ModelMessage], info: AgentInfo):
        yield {
            0: DeltaToolCall(
                name=info.output_tools[0].name, json_args='{"result": "ok"}'
            )
        }

    source = Thread()
    await source.add_user_message_async("Question")
    agent = Agent(name="EarlierAgent", model=FunctionModel(stream_function=respond))
    [run] = await Orchestrator(
        tasks=[Task("Test task", agents=[agent])], thread=source
    ).run()
    history = run.result.all_messages()
    assert [part.part_kind for part in history[0].parts[:2]] == [
        "system-prompt",
        "user-prompt",
    ]

    thread = Thread()
    await thread.add_messages_async(history)
    _, messages = await Orchestrator(tasks=[], thread=thread)._get_messages(
        Agent(name="CurrentAgent"), [Task("Test task")]
    )

    system_prompts = [
        part.content
        for m in messages
        for part in m.message.parts
        if isinstance(part, SystemPromptPart)
    ]
    assert len(system_prompts) == 1
    assert "CurrentAgent" in system_prompts[0]


async def test_copied_rendered_prompts_are_not_replayed():
    source = Thread()
    await Orchestrator(tasks=[], thread=source)._get_messages(
        Agent(name="EarlierAgent"), [Task("Test task")]
    )
    await source.add_system_message_async("Rule")
    copied = await source.get_messages_async(include_system_messages=True)

    thread = Thread()
    await thread.add_messages_async([m.message for m in copied])
    _, messages = await Orchestrator(tasks=[], thread=thread)._get_messages(
        Agent(name="CurrentAgent"), [Task("Test task")]
    )

    assert "CurrentAgent" in message_contents(messages)[0]
    assert message_contents(messages)[1:] == ["Rule"]


@pytest.mark.parametrize(
    "inline, expected",
    [
        (True, ("system-prompt", "Reply only in German.")),
        # Pydantic AI tags the message when a model has no inline system role.
        (False, ("user-prompt", "<system>Reply only in German.</system>")),
    ],
)
async def test_system_messages_reach_the_model_on_every_run(
    inline: bool, expected: tuple[str, str]
):
    requests: list[list[tuple[str, Any]]] = []

    async def respond(messages: list[ModelMessage], info: AgentInfo):
        requests.append(
            [
                (part.part_kind, part.content)
                for message in messages
                for part in message.parts
                if isinstance(part, (SystemPromptPart, UserPromptPart))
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
        profile=ModelProfile(supports_inline_system_prompts=inline),
    )
    names = ["FirstAgent", "SecondAgent"]
    await thread.add_agent_message_async("Yes, all lines are running.")
    rule = await thread.add_system_message_async("Reply only in German.")

    for name in names:
        agent = Agent(name=name, model=model)
        assert await marvin.run_async("Hi", agents=[agent], thread=thread) == "ok"

    assert len(requests) == 2
    for (rendered, *rest), name in zip(requests, names):
        assert name in rendered[1]
        assert rest.count(expected) == 1
        rest.remove(expected)
        assert all(kind == "user-prompt" for kind, _ in rest)

    calls = await thread.get_llm_calls_async()
    assert len(calls) == 2
    for call in calls:
        recorded = await call.get_messages_async()
        assert rule.id in [m.id for m in recorded.prompt]


@pytest.mark.asyncio
async def test_get_messages_with_complex_user_prompt():
    """Test _get_messages handling a user message with text and ImageUrl."""
    # Create objects directly in the test
    thread = Thread()
    actor = Agent()
    orchestrator = Orchestrator(tasks=[], thread=thread)
    task = Task("Test task")
    tasks = [task]

    # Create a complex user message with text and ImageUrl
    text_and_image = [
        "Describe this image:",
        ImageUrl(url="https://example.com/image.jpg"),
    ]

    # Add messages to the thread, ending with the complex user message
    await thread.add_user_message_async("Previous message")
    await thread.add_agent_message_async("Previous response")
    await thread.add_user_message_async(text_and_image)

    # Call the method
    user_prompt, messages = await orchestrator._get_messages(actor, tasks)

    # Assertions
    # The entire complex message should be returned as the user prompt
    assert user_prompt == text_and_image

    # There should be system message + 2 previous messages (the complex one was extracted)
    assert len(messages) == 3
