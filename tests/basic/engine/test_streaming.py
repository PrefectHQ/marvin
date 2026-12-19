from collections.abc import AsyncIterator

import pytest
from pydantic_ai import messages
from pydantic_ai.messages import (
    PartDeltaEvent,
    PartStartEvent,
    TextPart,
    TextPartDelta,
    ToolCallPart,
    ToolCallPartDelta,
)
from pydantic_ai.models.function import AgentInfo, DeltaToolCall, FunctionModel

import marvin
from marvin import Agent
from marvin.engine.events import EndTurnToolResultEvent
from marvin.engine.streaming import _process_pydantic_event
from marvin.handlers.handlers import Handler


def test_incomplete_tool_call_snapshot():
    parts = {0: ToolCallPartDelta(args_delta="", tool_call_id="call-1")}
    event = PartDeltaEvent(index=0, delta=ToolCallPartDelta(args_delta="{"))
    result = _process_pydantic_event(event, Agent(), parts, {}, {})
    assert result.snapshot.args_delta == "{"
    assert result.tool_call_id == "call-1"


def test_interleaved_streaming_parts():
    actor = Agent()
    parts = {}
    events = [
        PartStartEvent(index=0, part=TextPart(content="Checking ")),
        PartStartEvent(
            index=1,
            part=ToolCallPart(
                tool_name="lookup", args='{"city":', tool_call_id="call-1"
            ),
        ),
        PartDeltaEvent(index=0, delta=TextPartDelta(content_delta="weather")),
        PartDeltaEvent(index=1, delta=ToolCallPartDelta(args_delta='"Chicago"}')),
    ]
    results = [_process_pydantic_event(event, actor, parts, {}, {}) for event in events]
    assert results[0].snapshot.content == "Checking "
    assert results[2].snapshot.content == "Checking weather"
    assert results[3].snapshot.args_as_dict() == {"city": "Chicago"}
    assert results[3].tool_call_id == "call-1"


async def test_end_turn_result_uses_the_call_that_produced_the_output():
    async def respond(
        history: list[messages.ModelMessage], info: AgentInfo
    ) -> AsyncIterator[dict[int, DeltaToolCall]]:
        name = info.output_tools[0].name
        yield {
            0: DeltaToolCall(name=name, json_args="{}", tool_call_id="invalid"),
            1: DeltaToolCall(
                name=name, json_args='{"result": "ok"}', tool_call_id="accepted"
            ),
        }

    results: list[EndTurnToolResultEvent] = []

    class RecordResults(Handler):
        def on_end_turn_tool_result(self, event: EndTurnToolResultEvent) -> None:
            results.append(event)

    result = await marvin.run_async(
        "End the turn",
        agents=[Agent(model=FunctionModel(stream_function=respond))],
        handlers=[RecordResults()],
    )
    assert result == "ok"
    [event] = results
    assert event.result.tool_call_id == "accepted"
    assert event.tool_call_id == "accepted"


@pytest.mark.parametrize(
    "event_name", ["FunctionToolResultEvent", "OutputToolResultEvent"]
)
@pytest.mark.parametrize("outcome", ["success", "retried"])
def test_current_tool_result_events(event_name, outcome):
    from marvin.engine.events import ToolResultEvent, ToolRetryEvent

    part = messages.ToolReturnPart(
        tool_name="lookup",
        content="try again" if outcome == "retried" else "42",
        tool_call_id="call-1",
        outcome=outcome,
    )
    event = getattr(messages, event_name)(part=part)
    result = _process_pydantic_event(event, Agent(), {}, {}, {})
    if outcome == "retried":
        assert isinstance(result, ToolRetryEvent)
        assert result.message is part
    elif event_name == "OutputToolResultEvent":
        assert result is None
    else:
        assert isinstance(result, ToolResultEvent)
        assert result.message is part
