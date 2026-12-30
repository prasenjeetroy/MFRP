"""
bdai.dsl.storage -- what `store { ... }` keeps between runs.

Values are kept as JSON, so they can go to the browser (a store for this
page, gone when it is refreshed) or to the database (`store -> { ... }`,
kept until `remove` or `reset()`).  Lists and text stay plain JSON; every
other kind of value is a small object tagged with "$":

    3.5.2f            {"$": "fixed", "v": 3.5, "d": 2}
    inf, NaN          {"$": "num", "v": "inf"}
    undefined         {"$": "undefined"}
    (1, 2)            {"$": "tuple", "items": [1, 2]}
    {1, 2}            {"$": "set", "items": [1, 2]}
    JSON {"a": 1}     {"$": "json", "v": "{\"a\": 1}"}
    {a: 1, "b": 2}    {"$": "dict", "items": [[{"$": "key", "v": "a"}, 1], ["b", 2]]}
    Student("Asha")   {"$": "object", "interface": "Student", "fields": {"name": "Asha"}}

An interface object is made again from the interface of that name, so the
interface has to be defined before the store block that brings it back.
"""

from __future__ import annotations

import json
import math

KINDS = ("page", "forever")
MAX_STORED = 100_000            # characters of JSON in one kind of store
MAX_DEPTH = 60


class StoreError(Exception):
    """A value that can't be kept, or stored data that can't be brought back."""


def empty() -> dict:
    return {kind: {} for kind in KINDS}


def size(entries: dict) -> int:
    return len(json.dumps(entries, separators=(",", ":")))


def encode(value, name: str):
    """A value as JSON-ready data; StoreError for one that can't be kept."""
    from .datatypes import DSLSet, JSONValue, Key
    from .interpreter import UNDEFINED, FixedFloat, Instance, type_name

    seen: set[int] = set()

    def enc(v, depth):
        if depth > MAX_DEPTH:
            raise StoreError(f"'{name}' is nested too deeply to store")
        if v is None or isinstance(v, bool):
            return v
        if v is UNDEFINED:
            return {"$": "undefined"}
        if isinstance(v, Key):
            return {"$": "key", "v": str.__str__(v)}
        if isinstance(v, str):
            return str.__str__(v)
        if isinstance(v, FixedFloat):
            return {"$": "fixed", "v": enc(float(v), depth), "d": v.digits}
        if isinstance(v, int):
            return int(v)
        if isinstance(v, float):
            if math.isnan(v):
                return {"$": "num", "v": "nan"}
            if math.isinf(v):
                return {"$": "num", "v": "inf" if v > 0 else "-inf"}
            return float(v)
        if isinstance(v, JSONValue):
            return {"$": "json", "v": v.text}
        if isinstance(v, (list, tuple, dict, DSLSet, Instance)):
            if id(v) in seen:
                raise StoreError(f"'{name}' holds itself, so it can't be stored")
            seen.add(id(v))
            try:
                if isinstance(v, list):
                    return [enc(x, depth + 1) for x in v]
                if isinstance(v, tuple):
                    return {"$": "tuple", "items": [enc(x, depth + 1) for x in v]}
                if isinstance(v, DSLSet):
                    return {"$": "set", "items": [enc(x, depth + 1) for x in v.values()]}
                if isinstance(v, dict):
                    return {"$": "dict", "items": [[enc(k, depth + 1), enc(x, depth + 1)] for k, x in v.items()]}
                return {"$": "object", "interface": v.group.name,
                        "fields": {k: enc(x, depth + 1) for k, x in v.fields.items()}}
            finally:
                seen.discard(id(v))
        raise StoreError(f"'{name}' is a {type_name(v)}, and a {type_name(v)} can't be stored. "
                         "store keeps numbers, text, true/false, null, lists, tuples, sets, dicts "
                         "and interface objects")

    return enc(value, 0)


def decode(data, name: str, find_interface):
    """Stored data as a value again.  find_interface(name) gives the interface
    of that name, or None."""
    from .datatypes import DSLDict, DSLSet, JSONValue, Key
    from .interpreter import UNDEFINED, FixedFloat, Group, Instance

    def dec(d):
        if d is None or isinstance(d, (bool, int, float, str)):
            return d
        if isinstance(d, list):
            return [dec(x) for x in d]
        if not isinstance(d, dict):
            raise StoreError(f"The stored '{name}' is damaged")
        tag = d.get("$")
        if tag == "undefined":
            return UNDEFINED
        if tag == "key":
            return Key(d["v"])
        if tag == "num":
            return float(d["v"])
        if tag == "fixed":
            return FixedFloat(dec(d["v"]), int(d["d"]))
        if tag == "json":
            return JSONValue(d["v"])
        if tag == "tuple":
            return tuple(dec(x) for x in d["items"])
        if tag == "set":
            return DSLSet(dec(x) for x in d["items"])
        if tag == "dict":
            out = DSLDict()
            for k, x in d["items"]:
                key = dec(k)
                out[tuple(key) if isinstance(key, list) else key] = dec(x)
            return out
        if tag == "object":
            group = find_interface(d["interface"])
            if not isinstance(group, Group):
                raise StoreError(f"The stored '{name}' holds a {d['interface']} object, but there is no "
                                 f"interface {d['interface']} here: define it before the store block")
            obj = Instance(group)
            obj.fields = {k: dec(x) for k, x in d["fields"].items()}
            return obj
        raise StoreError(f"The stored '{name}' is damaged")

    try:
        return dec(data)
    except (KeyError, TypeError, ValueError) as exc:
        raise StoreError(f"The stored '{name}' is damaged") from exc


def clean(data) -> dict:
    """A store sent from outside (the browser): {"page": {...}, "forever": {...}}
    with names as keys, or ValueError."""
    if data is None:
        return empty()
    if not isinstance(data, dict) or set(data) - set(KINDS):
        raise ValueError("'store' must be {\"page\": {...}, \"forever\": {...}}")
    out = empty()
    for kind in KINDS:
        entries = data.get(kind) or {}
        if not isinstance(entries, dict) or not all(isinstance(k, str) and k.isidentifier() for k in entries):
            raise ValueError(f"'store.{kind}' must map names to stored values")
        if size(entries) > MAX_STORED:
            raise ValueError(f"'store.{kind}' is too big")
        out[kind] = dict(entries)
    return out
