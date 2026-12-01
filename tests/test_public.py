"""Public smoke tests for the fenced frame registry."""

from __future__ import annotations

import pytest

from fence import (
    apply_action,
    canonical_origin,
    next_state,
    parse_frame,
    register,
    summary,
)


def _registry():
    return {"frames": {}, "closed": (), "actions": 0}


def test_origin_canonicalisation_and_frame_folding() -> None:
    assert canonical_origin("HTTPS://Ads.Example.:443/x") == "https://ads.example"
    assert canonical_origin("https://ads.example:8443/a") == "https://ads.example:8443"
    with pytest.raises(ValueError):
        canonical_origin("http://ads.example/x")
    with pytest.raises(ValueError):
        canonical_origin("https://user@ads.example/x")
    frame = parse_frame(" Frame-1 | urls=https://A.example/x;https://b.example:8443/ | zz=1 ")
    assert frame["id"] == "frame-1"
    assert frame["origins"] == ("https://a.example", "https://b.example:8443")
    assert frame["apis"] == ()
    assert frame["warnings"] == ["unknown:zz"]


def test_origin_deduplication_is_reported() -> None:
    frame = parse_frame(
        "frame-1|urls=https://a.example/x;HTTPS://A.EXAMPLE.:443/y;https://c.example/|apis=reporting"
    )
    assert frame["origins"] == ("https://a.example", "https://c.example")
    assert frame["warnings"] == ["duplicate-url"]
    assert frame["apis"] == ("reporting",)
    assert parse_frame("frame-2|urls=https://a.example/|apis=REPORTING,shared-Storage")["apis"] == (
        "reporting",
        "shared-storage",
    )


def test_lifecycle_table_is_strict() -> None:
    assert next_state("created", "configure") == "configured"
    assert next_state("configured", "activate") == "active"
    assert next_state("active", "freeze") == "frozen"
    assert next_state("active", "close") == "closed"
    assert next_state("frozen", "close") == "closed"
    with pytest.raises(ValueError):
        next_state("created", "activate")
    with pytest.raises(ValueError):
        next_state("closed", "configure")
    with pytest.raises(ValueError):
        next_state("created", "nope")


def test_duplicate_ids_are_refused() -> None:
    registry = _registry()
    first = register(registry, ["frame-1|urls=https://a.example/x|apis=reporting"])
    assert first["registered"] == ("frame-1",)
    assert first["codes"] == []
    second = register(first["registry"], ["FRAME-1|urls=https://b.example/x|apis=reporting"])
    assert second["registered"] == ()
    assert second["codes"] == ["no-registered-frames"]
    assert second["reports"][0]["codes"] == ("duplicate-id",)
    assert second["registry"]["frames"]["frame-1"]["origins"] == ("https://a.example",)


def test_registration_is_atomic_and_actions_are_idempotent() -> None:
    registry = _registry()
    batch = ["frame-1|urls=https://a.example/x;https://b.example/x|apis=reporting"]
    with pytest.raises(ValueError):
        register(registry, batch + ["oops"])
    assert registry == _registry()
    registered = register(registry, batch)
    assert registered["registered"] == ("frame-1",)
    assert registry == _registry()
    early = apply_action(registered["registry"], "frame-1", "activate")
    assert early["codes"] == ("invalid-transition",)
    configured = apply_action(registered["registry"], "frame-1", "configure")
    assert configured["codes"] == ()
    activated = apply_action(configured["registry"], "frame-1", "activate")
    assert activated["codes"] == ()
    assert activated["registry"]["frames"]["frame-1"]["state"] == "active"
    closed = apply_action(activated["registry"], "frame-1", "close")
    assert closed["registry"]["frames"]["frame-1"]["state"] == "closed"
    assert closed["registry"]["closed"] == ("frame-1",)
    again = apply_action(closed["registry"], "frame-1", "close")
    assert again["codes"] == ("already-closed",)
    assert again["registry"] == closed["registry"]
    assert summary(closed["registry"]) == {
        "frames": 1,
        "closed": 1,
        "by_state": {"closed": 1},
        "actions": 3,
    }