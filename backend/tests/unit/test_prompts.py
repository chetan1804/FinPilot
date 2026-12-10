from __future__ import annotations

import pytest

from app.prompts import get_prompt, registry, render_prompt


def test_every_prompt_has_owner_and_version() -> None:
    reg = registry()
    assert "categorizer/classify" in reg
    for versions in reg.values():
        for t in versions.values():
            assert t.owner
            assert t.version >= 1


def test_render_classify() -> None:
    text = render_prompt(
        "categorizer/classify",
        categories=["Food & Dining", "Transport"],
        examples=[],
        description="UPI SWIGGY",
        merchant="swiggy",
        amount=-412.0,
    )
    assert "- Food & Dining" in text
    assert '"UPI SWIGGY"' in text
    assert "-412.00" in text


def test_missing_variable_is_an_error() -> None:
    import jinja2

    with pytest.raises(jinja2.UndefinedError):
        render_prompt("categorizer/classify", categories=[])


def test_unknown_prompt() -> None:
    with pytest.raises(KeyError):
        get_prompt("nope/nothing")
