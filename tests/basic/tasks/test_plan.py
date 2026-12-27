import pytest

from marvin.fns.plan import PlanTask, create_tasks
from marvin.tasks.task import Task


async def test_parent_can_depend_on_a_task_that_needs_its_child() -> None:
    plan = [
        PlanTask(id=1, instructions="publish", depends_on_ids=[2]),
        PlanTask(id=2, instructions="review", depends_on_ids=[3]),
        PlanTask(id=3, instructions="draft", parent_id=1),
    ]
    outer = Task("project")
    tasks = create_tasks(plan, agent_map={}, tool_map={}, parent_task=outer)
    by_name = {task.instructions: task for task in tasks}
    publish, review, draft = by_name["publish"], by_name["review"], by_name["draft"]

    assert draft.parent is publish
    assert outer.subtasks == {publish, review}
    assert [task for task in tasks if task.is_ready()] == [draft]
    await draft.mark_successful("draft")
    assert [task for task in tasks if task.is_ready()] == [review]
    await review.mark_successful("approved")
    assert [task for task in tasks if task.is_ready()] == [publish]


def test_child_cannot_indirectly_depend_on_its_parent() -> None:
    plan = [
        PlanTask(id=1, instructions="publish"),
        PlanTask(id=2, instructions="review", depends_on_ids=[1]),
        PlanTask(id=3, instructions="draft", parent_id=1, depends_on_ids=[2]),
    ]
    outer = Task("project")
    with pytest.raises(ValueError, match="Cycle detected"):
        create_tasks(plan, agent_map={}, tool_map={}, parent_task=outer)
    assert not outer.subtasks
