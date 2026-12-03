"""Fenced frame registry: fold, canonicalise, transition, tombstone.

A registration walks four ordered stages.  The descriptor is folded and
parsed, every frame URL is reduced to a canonical origin and de-duplicated,
the API set is validated, and the frame is inserted in the ``created`` state.
An action then walks the lifecycle table, checks the per-action preconditions
and commits one transition.  A refused batch leaves the registry untouched.
"""

from __future__ import annotations

API_NAMES = ("private-aggregation", "reporting", "shared-storage")
ACTIONS = ("activate", "close", "configure", "freeze")
STATES = ("active", "closed", "configured", "created", "frozen")
MAX_ORIGINS = 8
MAX_APIS = 3
MIN_ACTIVE_ORIGINS = 2
FRAME_PARAMS = ("apis", "urls")

_ID_CHARS = frozenset("abcdefghijklmnopqrstuvwxyz0123456789-")
_LABEL_CHARS = frozenset("abcdefghijklmnopqrstuvwxyz0123456789-")

TRANSITIONS = {
    "created": {"configure": "configured"},
    "configured": {"activate": "active"},
    "active": {"close": "closed", "freeze": "frozen"},
    "frozen": {"close": "closed"},
    "closed": {},
}


def _fold_id(value):
    if not isinstance(value, str):
        raise ValueError("invalid id")
    text = value.strip().lower()
    if not 2 <= len(text) <= 24 or any(ch not in _ID_CHARS for ch in text):
        raise ValueError("invalid id")
    if not text[0].isalpha():
        raise ValueError("invalid id")
    return text


def _check_label(label):
    if not label or len(label) > 63:
        raise ValueError("invalid url")
    if label[0] == "-" or label[-1] == "-":
        raise ValueError("invalid url")
    if any(ch not in _LABEL_CHARS for ch in label):
        raise ValueError("invalid url")


def canonical_origin(url):
    """Reduce one frame URL to ``https://host[:port]``."""
    if not isinstance(url, str):
        raise ValueError("invalid url")
    text = url.strip()
    scheme, sep, rest = text.partition("://")
    if not sep or scheme.strip().lower() != "https":
        raise ValueError("invalid url")
    if not rest or "#" in rest or "?" in rest:
        raise ValueError("invalid url")
    authority = rest.split("/", 1)[0]
    if not authority or "@" in authority:
        raise ValueError("invalid url")
    host, colon, port = authority.partition(":")
    host = host.rstrip(".").lower()
    if not host:
        raise ValueError("invalid url")
    for label in host.split("."):
        _check_label(label)
    if not colon:
        return "https://" + host
    if not (port.isascii() and port.isdigit()):
        raise ValueError("invalid url")
    number = int(port)
    if not 0 < number < 65536:
        raise ValueError("invalid url")
    if number == 443:
        return "https://" + host
    return "https://" + host + ":" + str(number)


def _parse_apis(text):
    if not isinstance(text, str):
        raise ValueError("invalid apis")
    body = text.strip()
    if not body:
        return ()
    out = []
    for chunk in body.split(","):
        token = chunk.strip().lower()
        if token not in API_NAMES:
            raise ValueError("invalid apis")
        if token in out:
            continue
        out.append(token)
    if len(out) > MAX_APIS:
        raise ValueError("invalid apis")
    return tuple(sorted(out))


def _parse_urls(text):
    if not isinstance(text, str):
        raise ValueError("invalid urls")
    body = text.strip()
    if not body:
        raise ValueError("invalid urls")
    entries = [chunk.strip() for chunk in body.split(";")]
    entries = [token for token in entries if token]
    if not entries or len(entries) > MAX_ORIGINS:
        raise ValueError("invalid urls")
    seen = []
    duplicated = False
    for token in entries:
        origin = canonical_origin(token)
        if origin in seen:
            duplicated = True
            continue
        seen.append(origin)
    return tuple(sorted(seen)), duplicated


def parse_frame(raw):
    """Parse ``<id>|urls=<a;b>|apis=<x,y>`` into a folded frame descriptor."""
    if not isinstance(raw, str) or not raw.strip():
        raise ValueError("invalid frame")
    parts = raw.split("|")
    if len(parts) < 2:
        raise ValueError("invalid frame")
    ident = _fold_id(parts[0])
    seen = {}
    warnings = []
    for part in parts[1:]:
        part = part.strip()
        if not part:
            continue
        field, sep, value = part.partition("=")
        field = field.strip().lower()
        if not sep or not field:
            raise ValueError("invalid frame")
        if field not in FRAME_PARAMS:
            warnings.append("unknown:" + field)
            continue
        if field in seen:
            warnings.append("duplicate:" + field)
            continue
        seen[field] = value.strip()
    if "urls" not in seen:
        raise ValueError("invalid frame")
    origins, duplicated = _parse_urls(seen["urls"])
    if duplicated:
        warnings.append("duplicate-url")
    apis = _parse_apis(seen.get("apis", ""))
    return {
        "id": ident,
        "origins": origins,
        "apis": apis,
        "warnings": sorted(set(warnings)),
    }


def _check_frame(record):
    if not isinstance(record, dict):
        raise ValueError("invalid frame")
    for field in ("id", "origins", "apis"):
        if field not in record:
            raise ValueError("invalid frame")
    origins = record["origins"]
    if isinstance(origins, (str, bytes)) or not isinstance(origins, (list, tuple)):
        raise ValueError("invalid urls")
    if not origins or len(origins) > MAX_ORIGINS:
        raise ValueError("invalid urls")
    folded = []
    for item in origins:
        origin = canonical_origin(item)
        if origin not in folded:
            folded.append(origin)
    apis = record["apis"]
    if isinstance(apis, (str, bytes)):
        apis = tuple(part for part in apis.split(",") if part.strip())
    if not isinstance(apis, (list, tuple)):
        raise ValueError("invalid apis")
    checked = []
    for item in apis:
        if not isinstance(item, str):
            raise ValueError("invalid apis")
        token = item.strip().lower()
        if token not in API_NAMES:
            raise ValueError("invalid apis")
        if token not in checked:
            checked.append(token)
    return {"id": _fold_id(record["id"]), "origins": tuple(sorted(folded)), "apis": tuple(sorted(checked))}


def next_state(state, action):
    """Return the state reached by ``action``, or raise on an illegal step."""
    if state not in STATES:
        raise ValueError("invalid state")
    if not isinstance(action, str):
        raise ValueError("invalid action")
    token = action.strip().lower()
    if token not in ACTIONS:
        raise ValueError("invalid action")
    target = TRANSITIONS[state].get(token)
    if target is None:
        raise ValueError("invalid transition")
    return target


def _check_registry(registry):
    if not isinstance(registry, dict):
        raise ValueError("invalid registry")
    if not isinstance(registry.get("frames"), dict):
        raise ValueError("invalid registry")
    if not isinstance(registry.get("closed"), (list, tuple)):
        raise ValueError("invalid registry")
    if not isinstance(registry.get("actions"), int) or isinstance(registry.get("actions"), bool):
        raise ValueError("invalid registry")
    for key, row in registry["frames"].items():
        if not isinstance(key, str) or not isinstance(row, dict):
            raise ValueError("invalid registry")
        if row.get("state") not in STATES:
            raise ValueError("invalid registry")
        if not isinstance(row.get("origins"), (list, tuple)) or not row["origins"]:
            raise ValueError("invalid registry")
        if not isinstance(row.get("apis"), (list, tuple)):
            raise ValueError("invalid registry")
    for key in registry["closed"]:
        if not isinstance(key, str):
            raise ValueError("invalid registry")


def _copy(registry):
    return {
        "frames": {
            key: {"state": row["state"], "origins": tuple(row["origins"]), "apis": tuple(row["apis"])}
            for key, row in registry["frames"].items()
        },
        "closed": tuple(registry["closed"]),
        "actions": registry["actions"],
    }


def register(registry, raws):
    """Register a batch of frames, refusing duplicates and malformed rows."""
    _check_registry(registry)
    if not isinstance(raws, (list, tuple)):
        raise ValueError("invalid batch")
    parsed = []
    for item in raws:
        if isinstance(item, str):
            parsed.append(parse_frame(item))
        elif isinstance(item, dict):
            parsed.append(_check_frame(item))
        else:
            raise ValueError("invalid frame")
    existing = set(registry["frames"]) | set(registry["closed"])
    batch_ids = set()
    reports = []
    refused = False
    for rec in parsed:
        ident = rec["id"]
        if ident in existing or ident in batch_ids:
            reports.append({"id": ident, "codes": ("duplicate-id",), "outcome": "register"})
            refused = True
        else:
            reports.append({"id": ident, "codes": (), "outcome": "register"})
        batch_ids.add(ident)
    reports.sort(key=lambda row: row["id"])
    if refused or not parsed:
        return {
            "registry": _copy(registry),
            "registered": (),
            "reports": tuple(reports),
            "codes": ["no-registered-frames"],
        }
    new = _copy(registry)
    for rec in parsed:
        new["frames"][rec["id"]] = {
            "state": "created",
            "origins": tuple(rec["origins"]),
            "apis": tuple(rec["apis"]),
        }
    return {
        "registry": new,
        "registered": tuple(sorted(rec["id"] for rec in parsed)),
        "reports": tuple(reports),
        "codes": [],
    }


def apply_action(registry, frame_id, action):
    """Commit one lifecycle transition for a registered frame."""
    _check_registry(registry)
    key = _fold_id(frame_id)
    if not isinstance(action, str):
        raise ValueError("invalid action")
    token = action.strip().lower()
    if token not in ACTIONS:
        raise ValueError("invalid action")
    row = registry["frames"].get(key)
    if row is None:
        return {"registry": _copy(registry), "frame": None, "codes": ("unknown-frame",)}
    if row["state"] == "closed" and token == "close":
        return {"registry": _copy(registry), "frame": None, "codes": ("already-closed",)}
    try:
        target = next_state(row["state"], token)
    except ValueError:
        return {"registry": _copy(registry), "frame": None, "codes": ("invalid-transition",)}
    if token == "configure":
        if not row["origins"] or not row["apis"]:
            return {"registry": _copy(registry), "frame": None, "codes": ("incomplete-config",)}
    if token == "activate":
        if len(set(row["origins"])) < MIN_ACTIVE_ORIGINS:
            return {"registry": _copy(registry), "frame": None, "codes": ("insufficient-origins",)}
    new = _copy(registry)
    new["frames"][key]["state"] = target
    new["actions"] = new["actions"] + 1
    if target == "closed" and key not in new["closed"]:
        new["closed"] = tuple(sorted(set(new["closed"]) | {key}))
    return {
        "registry": new,
        "frame": {"id": key, "state": target},
        "codes": (),
    }


def summary(registry):
    """Report the registry without mutating it."""
    _check_registry(registry)
    counts = {}
    for row in registry["frames"].values():
        counts[row["state"]] = counts.get(row["state"], 0) + 1
    return {
        "frames": len(registry["frames"]),
        "closed": len(registry["closed"]),
        "by_state": {key: counts[key] for key in sorted(counts)},
        "actions": registry["actions"],
    }
