from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, fields
from typing import Any, TypedDict

from pydantic_ai.models import KnownModelName, Model
from typing_extensions import NotRequired, Unpack

import marvin
from marvin import Agent


class _Defaults(TypedDict):
    agent: NotRequired[Agent]
    model: NotRequired[KnownModelName | str | Model]
    memory_provider: NotRequired[str]


_default_overrides: ContextVar[dict[str, Any] | None] = ContextVar(
    "marvin_default_overrides", default=None
)


@dataclass
class Defaults:
    agent: Agent
    model: KnownModelName | str | Model
    memory_provider: str

    def __getattribute__(self, name: str) -> Any:
        if name in _DEFAULT_FIELDS and self is globals().get("defaults"):
            overrides = _default_overrides.get()
            if overrides is not None and name in overrides:
                return overrides[name]
        return super().__getattribute__(name)

    def __setattr__(self, name: str, value: Any) -> None:
        if name in _DEFAULT_FIELDS and self is globals().get("defaults"):
            overrides = _default_overrides.get()
            if overrides is not None and name in overrides:
                _default_overrides.set({**overrides, name: value})
                return
        super().__setattr__(name, value)


_DEFAULT_FIELDS = frozenset(field.name for field in fields(Defaults))


defaults = Defaults(
    agent=Agent(name="Marvin"),
    model=marvin.settings.agent_model,
    memory_provider=marvin.settings.memory_provider,
)


@contextmanager
def override_defaults(**kwargs: Unpack[_Defaults]):
    """Temporarily override default settings for the active execution context.

    Any attribute of the defaults object can be temporarily overridden by passing
    it as a keyword argument. Overrides are stored in a `ContextVar`, so
    concurrent asyncio tasks and threads remain isolated while child tasks
    inherit active overrides.

    Assigning directly to an attribute of `defaults` that is currently
    overridden only affects the innermost active `override_defaults` block and
    rolls back when that block exits. Assigning to a field not overridden in
    any active block updates the process-wide default.

    Example:
        >>> with override_defaults(model="gpt-4", agent=Agent(name="Custom")):
        ...     # code that uses the temporary defaults
        ...     pass

    """
    for key in kwargs:
        if key not in _DEFAULT_FIELDS:
            raise ValueError(f"Invalid default setting: {key}")

    current = _default_overrides.get()
    updated = {**(current or {}), **kwargs}
    token = _default_overrides.set(updated)
    try:
        yield
    finally:
        _default_overrides.reset(token)
