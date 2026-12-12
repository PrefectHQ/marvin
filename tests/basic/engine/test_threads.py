import uuid
from datetime import UTC, datetime, timedelta

import pytest
from pydantic_ai.messages import (
    ModelMessage,
    ModelRequest,
    ModelResponse,
    SystemPromptPart,
    UserPromptPart,
)

from marvin.database import DBMessage, get_async_session
from marvin.engine.llm import AgentMessage, SystemMessage, UserMessage
from marvin.thread import Message, Thread


async def _store_history(thread: Thread, messages: list[ModelMessage]) -> datetime:
    """Store history with distinct timestamps so window assertions are deterministic."""
    await thread._ensure_thread_exists()
    start = datetime(2025, 1, 1, tzinfo=UTC)
    async with get_async_session() as session:
        session.add_all(
            DBMessage.from_message(
                thread.id, message, created_at=start + timedelta(seconds=index)
            )
            for index, message in enumerate(messages)
        )
    return start


async def test_history_limit_counts_visible_messages() -> None:
    thread = Thread()
    await _store_history(
        thread,
        [
            UserMessage("Remember the red folder."),
            AgentMessage("I will use the red folder."),
            SystemMessage("Keep future answers concise."),
            SystemMessage("Use metric units."),
        ],
    )

    messages = await thread.get_messages_async(limit=2)
    assert [m.message.parts[0].content for m in messages] == [
        "Remember the red folder.",
        "I will use the red folder.",
    ]
    # The synchronous wrapper shares the same selection semantics.
    assert thread.get_messages(limit=2) == messages
    assert [
        m.message.parts[0].content
        for m in await thread.get_messages_async(limit=2, include_system_messages=True)
    ] == ["Keep future answers concise.", "Use metric units."]


@pytest.mark.parametrize("limit", [0, 1, 2, 10, None, -1])
@pytest.mark.parametrize("include_system_messages", [False, True])
async def test_history_limit_boundaries(
    limit: int | None, include_system_messages: bool
) -> None:
    thread = Thread()
    assert (
        await thread.get_messages_async(
            limit=limit, include_system_messages=include_system_messages
        )
        == []
    )
    await _store_history(
        thread,
        [UserMessage("first"), SystemMessage("hidden"), AgentMessage("last")],
    )
    expected = (
        ["first", "hidden", "last"] if include_system_messages else ["first", "last"]
    )
    if limit == 0:
        expected = []
    elif limit is not None and limit > 0:
        expected = expected[-limit:]
    assert [
        m.message.parts[0].content
        for m in await thread.get_messages_async(
            limit=limit, include_system_messages=include_system_messages
        )
    ] == expected


async def test_history_limit_skips_all_system_message_forms() -> None:
    thread = Thread()
    marked = SystemMessage("application rule")
    marked.metadata = {"marvin_system_source": "application"}
    mixed = ModelRequest(
        parts=[SystemPromptPart("rendered rule"), UserPromptPart("mixed")]
    )
    await _store_history(
        thread,
        [
            UserMessage("old"),
            marked,
            UserMessage("recent"),
            SystemMessage("unmarked"),
            AgentMessage("newest"),
            mixed,
            *[SystemMessage(f"hidden {i}") for i in range(105)],
        ],
    )
    assert [
        m.message.parts[0].content for m in await thread.get_messages_async(limit=2)
    ] == ["recent", "newest"]
    assert [
        m.message.parts[0].content for m in await thread.get_messages_async(limit=10)
    ] == ["old", "recent", "newest"]


async def test_history_limit_with_only_system_messages() -> None:
    thread = Thread()
    await _store_history(thread, [SystemMessage("one"), SystemMessage("two")])
    assert await thread.get_messages_async(limit=2) == []


async def test_history_limit_respects_time_window_and_thread() -> None:
    thread = Thread()
    start = await _store_history(
        thread,
        [
            UserMessage("at after"),
            UserMessage("older eligible"),
            SystemMessage("hidden"),
            UserMessage("recent"),
            AgentMessage("newest eligible"),
            SystemMessage("trailing hidden"),
            UserMessage("at before"),
        ],
    )
    await _store_history(Thread(), [UserMessage(f"other thread {i}") for i in range(6)])
    messages = await thread.get_messages_async(
        after=start,
        before=start + timedelta(seconds=6),
        limit=2,
    )
    assert [m.message.parts[0].content for m in messages] == [
        "recent",
        "newest eligible",
    ]
    assert [
        m.message.parts[0].content
        for m in await thread.get_messages_async(
            after=start, before=start + timedelta(seconds=6), limit=10
        )
    ] == ["older eligible", "recent", "newest eligible"]


def test_basic_message_handling():
    """Test basic message operations with new message types."""
    thread = Thread()

    # Test user message
    user_msg = UserMessage("Hello")
    thread.add_messages([user_msg])
    messages = thread.get_messages()

    assert len(messages) == 1
    assert isinstance(messages[0], Message)
    assert isinstance(messages[0].message, ModelRequest)
    assert len(messages[0].message.parts) == 1
    assert isinstance(messages[0].message.parts[0], UserPromptPart)
    assert messages[0].message.parts[0].content == "Hello"


def test_get_messages_doesnt_include_system_messages():
    thread = Thread()
    thread.add_messages([SystemMessage("You are a helpful assistant")])
    messages = thread.get_messages()
    assert len(messages) == 0

    all_messages = thread.get_messages(include_system_messages=True)
    assert len(all_messages) == 1
    assert isinstance(all_messages[0], Message)
    assert isinstance(all_messages[0].message, ModelRequest)
    assert all_messages[0].message.parts[0].content == "You are a helpful assistant"


def test_get_messages_excludes_adjacent_system_messages():
    thread = Thread()
    thread.add_system_message("one")
    thread.add_system_message("two")
    thread.add_user_message("hi")

    assert [m.message.parts[0].content for m in thread.get_messages()] == ["hi"]


def test_conversation_flow():
    """Test a complete conversation flow with different message types."""
    thread = Thread()

    conversation = [
        SystemMessage("You are a helpful assistant"),
        UserMessage("Hi there"),
        AgentMessage("Hello! How can I help?"),
        UserMessage("What's the weather?"),
        AgentMessage("I don't have access to weather data"),
    ]

    thread.add_messages(conversation)
    messages = thread.get_messages()
    all_messages = thread.get_messages(include_system_messages=True)

    assert len(messages) == 4
    assert len(all_messages) == 5
    assert messages == all_messages[1:]

    # Verify alternating message types
    assert isinstance(all_messages[0].message, ModelRequest)  # System
    assert isinstance(all_messages[1].message, ModelRequest)  # User
    assert isinstance(all_messages[2].message, ModelResponse)  # Agent
    assert isinstance(all_messages[3].message, ModelRequest)  # User
    assert isinstance(all_messages[4].message, ModelResponse)  # Agent


def test_thread_persistence():
    """Test thread persistence with new message structures."""
    # Create and populate first thread
    thread1 = Thread()
    messages = [
        UserMessage("Save this message"),
        AgentMessage("Message saved"),
    ]
    thread1.add_messages(messages)

    # Create new thread instance with same ID
    thread2 = Thread(id=thread1.id)
    loaded_messages = thread2.get_messages()

    assert len(loaded_messages) == 2
    assert isinstance(loaded_messages[0].message, ModelRequest)
    assert isinstance(loaded_messages[1].message, ModelResponse)
    assert loaded_messages[0].message.parts[0].content == "Save this message"
    assert loaded_messages[1].message.parts[0].content == "Message saved"


def test_thread_messages():
    thread = Thread()
    user_msg = UserMessage(content="Hello")

    thread.add_messages([user_msg])
    messages = thread.get_messages()

    assert len(messages) == 1
    assert messages[0].message.parts[0].content == "Hello"


def test_uuid_thread_id():
    with pytest.raises(ValueError):
        Thread(id=uuid.uuid4())
