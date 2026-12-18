import pytest

from marvin.engine.events import OrchestratorEndEvent, OrchestratorStartEvent
from marvin.handlers.queue_handler import QueueHandler


class TestQueueHandlerFiltering:
    async def test_include_by_event_class(self):
        handler = QueueHandler(include=[OrchestratorStartEvent])
        start = OrchestratorStartEvent()
        end = OrchestratorEndEvent()

        await handler.on_event(start)
        await handler.on_event(end)

        assert handler.queue.qsize() == 1
        assert await handler.queue.get() is start

    async def test_include_by_event_type_string(self):
        handler = QueueHandler(include=["orchestrator-start"])
        start = OrchestratorStartEvent()
        end = OrchestratorEndEvent()

        await handler.on_event(start)
        await handler.on_event(end)

        assert handler.queue.qsize() == 1
        assert await handler.queue.get() is start

    async def test_exclude_takes_precedence_over_include(self):
        handler = QueueHandler(
            include=[OrchestratorStartEvent, OrchestratorEndEvent],
            exclude=["orchestrator-end"],
        )
        start = OrchestratorStartEvent()
        end = OrchestratorEndEvent()

        await handler.on_event(start)
        await handler.on_event(end)

        assert handler.queue.qsize() == 1
        assert await handler.queue.get() is start

    async def test_no_filters_queues_all_events(self):
        handler = QueueHandler()
        start = OrchestratorStartEvent()
        end = OrchestratorEndEvent()

        await handler.on_event(start)
        await handler.on_event(end)

        assert handler.queue.qsize() == 2
        assert await handler.queue.get() is start
        assert await handler.queue.get() is end

    @pytest.mark.parametrize(
        "exclude",
        [
            [OrchestratorEndEvent],
            ["orchestrator-end"],
        ],
    )
    async def test_exclude_by_class_or_type(self, exclude):
        handler = QueueHandler(exclude=exclude)
        start = OrchestratorStartEvent()
        end = OrchestratorEndEvent()

        await handler.on_event(start)
        await handler.on_event(end)

        assert handler.queue.qsize() == 1
        assert await handler.queue.get() is start
