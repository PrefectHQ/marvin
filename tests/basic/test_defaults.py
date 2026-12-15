import pytest

from marvin.defaults import defaults, override_defaults


def test_invalid_default_override_preserves_existing_value(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    original_model = defaults.model
    monkeypatch.setattr(defaults, "model", original_model)

    with (
        pytest.raises(ValueError, match="Invalid default setting: unknown_setting"),
        override_defaults(model="invalid-override-model", unknown_setting=True),  # type: ignore[call-arg]
    ):
        pytest.fail("invalid override entered its context")

    assert defaults.model is original_model


def test_invalid_nested_default_override_preserves_outer_value() -> None:
    with override_defaults(model="outer-model"):
        with (
            pytest.raises(ValueError, match="Invalid default setting: unknown_setting"),
            override_defaults(model="inner-model", unknown_setting=True),  # type: ignore[call-arg]
        ):
            pytest.fail("invalid override entered its context")

        assert defaults.model == "outer-model"
