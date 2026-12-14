import asyncio
import contextvars

import pytest

import marvin
from marvin.defaults import Defaults, override_defaults


class TestOverrideDefaults:
    def test_sequential_and_nested_scopes_restore_defaults(self):
        original_model = marvin.defaults.model
        original_agent = marvin.defaults.agent
        agent_a = marvin.Agent(name="A")
        agent_b = marvin.Agent(name="B")

        with override_defaults(model="model-outer", agent=agent_a):
            assert marvin.defaults.model == "model-outer"
            assert marvin.defaults.agent is agent_a

            with override_defaults(model="model-inner"):
                assert marvin.defaults.model == "model-inner"
                assert marvin.defaults.agent is agent_a

            assert marvin.defaults.model == "model-outer"
            assert marvin.defaults.agent is agent_a

        assert marvin.defaults.model == original_model
        assert marvin.defaults.agent is original_agent

        with override_defaults(agent=agent_b):
            assert marvin.defaults.agent is agent_b

        assert marvin.defaults.agent is original_agent

    def test_invalid_keyword_does_not_mutate_defaults(self):
        original_model = marvin.defaults.model

        with (
            pytest.raises(ValueError, match="Invalid default setting: unknown_key"),
            override_defaults(model="model-a", unknown_key="bad"),  # type: ignore[arg-type]
        ):
            pass

        assert marvin.defaults.model == original_model

    def test_direct_assignment_inside_override_is_restored_on_exit(self):
        original_model = marvin.defaults.model

        with override_defaults(**marvin.defaults.__dict__):
            marvin.defaults.model = "mutated-inside-scope"
            assert marvin.defaults.model == "mutated-inside-scope"

        assert marvin.defaults.model == original_model

    def test_nested_override_rolls_back_direct_assignment_to_outer_field(self):
        agent_a = marvin.Agent(name="A")

        def run_in_clean_context():
            original_model = marvin.defaults.model
            original_agent = marvin.defaults.agent
            original_provider = marvin.defaults.memory_provider
            try:
                with override_defaults(model="model-outer"):
                    with override_defaults(agent=agent_a):
                        marvin.defaults.model = "mutated-in-inner"
                        marvin.defaults.memory_provider = "process-wide-provider"
                        assert marvin.defaults.model == "mutated-in-inner"
                        assert marvin.defaults.agent is agent_a
                        assert (
                            marvin.defaults.memory_provider == "process-wide-provider"
                        )

                    assert marvin.defaults.model == "model-outer"
                    assert marvin.defaults.agent is original_agent
                    assert marvin.defaults.memory_provider == "process-wide-provider"

                assert marvin.defaults.model == original_model
                assert marvin.defaults.memory_provider == "process-wide-provider"
            finally:
                marvin.defaults.memory_provider = original_provider

        contextvars.Context().run(run_in_clean_context)

    async def test_overlapping_async_scopes_exiting_in_entry_order(self):
        original_model = marvin.defaults.model
        a_entered, b_entered, a_exited = (asyncio.Event() for _ in range(3))
        agent = marvin.Agent()
        seen: dict[str, object] = {}

        async def task_a():
            with override_defaults(model="model-a"):
                a_entered.set()
                await b_entered.wait()
                seen["a_while_overlapping"] = agent.get_model()
            a_exited.set()

        async def task_b():
            await a_entered.wait()
            with override_defaults(model="model-b"):
                b_entered.set()
                await a_exited.wait()
                seen["b_after_a_exited"] = agent.get_model()

        await asyncio.gather(task_a(), task_b())

        assert seen["a_while_overlapping"] == "model-a"
        assert seen["b_after_a_exited"] == "model-b"
        assert agent.get_model() == original_model
        assert marvin.defaults.model == original_model

    async def test_overlapping_async_scopes_exiting_in_reverse_order(self):
        original_model = marvin.defaults.model
        a_entered, b_entered, b_exited = (asyncio.Event() for _ in range(3))
        agent = marvin.Agent()
        seen: dict[str, object] = {}

        async def task_a():
            with override_defaults(model="model-a"):
                a_entered.set()
                await b_entered.wait()
                seen["a_while_overlapping"] = agent.get_model()
                await b_exited.wait()
                seen["a_after_b_exited"] = agent.get_model()

        async def task_b():
            await a_entered.wait()
            with override_defaults(model="model-b"):
                b_entered.set()
                seen["b_while_overlapping"] = agent.get_model()
            b_exited.set()

        await asyncio.gather(task_a(), task_b())

        assert seen["a_while_overlapping"] == "model-a"
        assert seen["b_while_overlapping"] == "model-b"
        assert seen["a_after_b_exited"] == "model-a"
        assert marvin.defaults.model == original_model

    async def test_child_task_inherits_active_override(self):
        original_model = marvin.defaults.model
        agent = marvin.Agent()

        async def child():
            return agent.get_model()

        with override_defaults(model="model-parent"):
            result = await asyncio.create_task(child())
            assert result == "model-parent"

        assert agent.get_model() == original_model

    async def test_cancelled_task_restores_defaults(self):
        original_model = marvin.defaults.model
        entered = asyncio.Event()

        async def cancellable():
            with override_defaults(model="model-cancelled"):
                entered.set()
                await asyncio.sleep(60)

        task = asyncio.create_task(cancellable())
        await entered.wait()
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

        assert marvin.defaults.model == original_model

    def test_direct_assignment_remains_process_wide_outside_overrides(self):
        original_model = marvin.defaults.model
        try:
            marvin.defaults.model = "process-wide-model"
            assert marvin.defaults.model == "process-wide-model"

            with override_defaults(model="scoped-model"):
                assert marvin.defaults.model == "scoped-model"

            assert marvin.defaults.model == "process-wide-model"
        finally:
            marvin.defaults.model = original_model

    def test_separate_defaults_instance_is_unaffected(self):
        custom = Defaults(
            agent=marvin.Agent(name="Standalone"),
            model="standalone-model",
            memory_provider="chroma",
        )
        with override_defaults(model="scoped-model"):
            assert custom.model == "standalone-model"
            assert marvin.defaults.model == "scoped-model"
