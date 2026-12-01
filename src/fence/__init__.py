"""Public interface for the sec8-fenced-frame exercise."""

from .registry import (
    ACTIONS,
    API_NAMES,
    FRAME_PARAMS,
    MAX_APIS,
    MAX_ORIGINS,
    MIN_ACTIVE_ORIGINS,
    STATES,
    TRANSITIONS,
    apply_action,
    canonical_origin,
    next_state,
    parse_frame,
    register,
    summary,
)

__all__ = [
    "ACTIONS",
    "API_NAMES",
    "FRAME_PARAMS",
    "MAX_APIS",
    "MAX_ORIGINS",
    "MIN_ACTIVE_ORIGINS",
    "STATES",
    "TRANSITIONS",
    "apply_action",
    "canonical_origin",
    "next_state",
    "parse_frame",
    "register",
    "summary",
]