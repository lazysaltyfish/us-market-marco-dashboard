"""Pure-Python JSON Schema Draft 2020-12 subset validator + payload invariant checks."""

from __future__ import annotations

import json
import math
import re
from pathlib import Path
from typing import Any

from tracker.config import SCHEMA_DIR as DEFAULT_SCHEMA_DIR


class SchemaValidationError(ValueError):
    """Raised when a payload fails JSON Schema or structural invariant validation."""

    def __init__(self, errors: list[str], label: str = "payload") -> None:
        self.errors = errors
        self.label = label
        preview = "; ".join(errors[:8])
        suffix = f" (+{len(errors) - 8} more)" if len(errors) > 8 else ""
        super().__init__(f"Schema validation failed for {label}: {preview}{suffix}")


def load_schema(schema_name_or_path: str | Path, schema_dir: Path | None = None) -> dict[str, Any]:
    path = Path(schema_name_or_path)
    if not path.is_absolute() and not path.exists():
        base = schema_dir or DEFAULT_SCHEMA_DIR
        path = base / schema_name_or_path
    with path.open("r", encoding="utf-8") as fh:
        return json.load(fh)


def _resolve_ref(ref: str, root_schema: dict[str, Any]) -> dict[str, Any]:
    if not ref.startswith("#/"):
        raise ValueError(f"Only local JSON pointer $ref supported, got: {ref!r}")
    node: Any = root_schema
    for part in ref[2:].split("/"):
        part = part.replace("~1", "/").replace("~0", "~")
        if not isinstance(node, dict) or part not in node:
            raise ValueError(f"Unresolvable $ref: {ref!r}")
        node = node[part]
    if not isinstance(node, dict):
        raise ValueError(f"$ref target is not a schema object: {ref!r}")
    return node


def _matches_type(value: Any, expected: str) -> bool:
    if expected == "null":
        return value is None
    if expected == "boolean":
        return isinstance(value, bool)
    if expected == "integer":
        return isinstance(value, int) and not isinstance(value, bool)
    if expected == "number":
        return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)
    if expected == "string":
        return isinstance(value, str)
    if expected == "array":
        return isinstance(value, list)
    if expected == "object":
        return isinstance(value, dict)
    raise ValueError(f"Unsupported schema type: {expected!r}")


def _check_finite_recursive(value: Any, path: str, errors: list[str]) -> None:
    if isinstance(value, float) and not math.isfinite(value):
        errors.append(f"{path}: non-finite float {value!r}")
    elif isinstance(value, list):
        for idx, item in enumerate(value):
            _check_finite_recursive(item, f"{path}[{idx}]", errors)
    elif isinstance(value, dict):
        for k, v in value.items():
            _check_finite_recursive(v, f"{path}.{k}", errors)


def validate_json(
    instance: Any,
    schema: dict[str, Any],
    *,
    root_schema: dict[str, Any] | None = None,
    path: str = "$",
) -> list[str]:
    """Validate *instance* against *schema*. Returns a list of error strings (empty = valid)."""
    root = root_schema if root_schema is not None else schema
    errors: list[str] = []

    if root_schema is None:
        _check_finite_recursive(instance, path, errors)
        if errors:
            return errors

    if "$ref" in schema:
        target = _resolve_ref(schema["$ref"], root)
        errors.extend(validate_json(instance, target, root_schema=root, path=path))
        # Also evaluate sibling keywords if any (Draft 2020-12)
        sibling = {k: v for k, v in schema.items() if k != "$ref"}
        if sibling:
            errors.extend(validate_json(instance, sibling, root_schema=root, path=path))
        return errors

    if "allOf" in schema:
        for sub in schema["allOf"]:
            errors.extend(validate_json(instance, sub, root_schema=root, path=path))

    if "anyOf" in schema:
        if not any(len(validate_json(instance, sub, root_schema=root, path=path)) == 0 for sub in schema["anyOf"]):
            errors.append(f"{path}: value does not match anyOf schemas")

    if "oneOf" in schema:
        matches = sum(1 for sub in schema["oneOf"] if len(validate_json(instance, sub, root_schema=root, path=path)) == 0)
        if matches != 1:
            errors.append(f"{path}: value matched {matches} of oneOf schemas (expected 1)")

    if "const" in schema:
        expected_const = schema["const"]
        if type(instance) is bool and type(expected_const) is not bool:
            errors.append(f"{path}: expected const {expected_const!r}, got {instance!r}")
        elif instance != expected_const:
            errors.append(f"{path}: expected const {expected_const!r}, got {instance!r}")

    if "enum" in schema:
        enum_vals = schema["enum"]
        matched = any(
            (type(instance) is bool) == (type(v) is bool) and instance == v
            for v in enum_vals
        )
        if not matched:
            errors.append(f"{path}: {instance!r} not in enum {enum_vals!r}")

    if "type" in schema:
        expected_types = schema["type"]
        if isinstance(expected_types, str):
            expected_types = [expected_types]
        if not any(_matches_type(instance, t) for t in expected_types):
            errors.append(f"{path}: expected type {expected_types}, got {type(instance).__name__} ({instance!r})")
            return errors

    if isinstance(instance, str):
        if "minLength" in schema and len(instance) < schema["minLength"]:
            errors.append(f"{path}: string length {len(instance)} < minLength {schema['minLength']}")
        if "maxLength" in schema and len(instance) > schema["maxLength"]:
            errors.append(f"{path}: string length {len(instance)} > maxLength {schema['maxLength']}")
        if "pattern" in schema and re.search(schema["pattern"], instance) is None:
            errors.append(f"{path}: string {instance!r} does not match pattern {schema['pattern']!r}")

    if isinstance(instance, (int, float)) and not isinstance(instance, bool):
        if "minimum" in schema and instance < schema["minimum"]:
            errors.append(f"{path}: {instance} < minimum {schema['minimum']}")
        if "maximum" in schema and instance > schema["maximum"]:
            errors.append(f"{path}: {instance} > maximum {schema['maximum']}")
        if "exclusiveMinimum" in schema and instance <= schema["exclusiveMinimum"]:
            errors.append(f"{path}: {instance} <= exclusiveMinimum {schema['exclusiveMinimum']}")
        if "exclusiveMaximum" in schema and instance >= schema["exclusiveMaximum"]:
            errors.append(f"{path}: {instance} >= exclusiveMaximum {schema['exclusiveMaximum']}")

    if isinstance(instance, list):
        if "minItems" in schema and len(instance) < schema["minItems"]:
            errors.append(f"{path}: array length {len(instance)} < minItems {schema['minItems']}")
        if "maxItems" in schema and len(instance) > schema["maxItems"]:
            errors.append(f"{path}: array length {len(instance)} > maxItems {schema['maxItems']}")
        if "items" in schema and isinstance(schema["items"], dict):
            item_schema = schema["items"]
            for idx, item in enumerate(instance):
                errors.extend(validate_json(item, item_schema, root_schema=root, path=f"{path}[{idx}]"))

    if isinstance(instance, dict):
        if "minProperties" in schema and len(instance) < schema["minProperties"]:
            errors.append(f"{path}: object has {len(instance)} keys < minProperties {schema['minProperties']}")
        if "required" in schema:
            for req in schema["required"]:
                if req not in instance:
                    errors.append(f"{path}: missing required key {req!r}")
        props = schema.get("properties", {})
        pat_props = schema.get("patternProperties", {})
        add_props = schema.get("additionalProperties", True)
        for key, val in instance.items():
            matched_prop = False
            if key in props:
                matched_prop = True
                errors.extend(validate_json(val, props[key], root_schema=root, path=f"{path}.{key}"))
            for pat, sub in pat_props.items():
                if re.search(pat, key):
                    matched_prop = True
                    errors.extend(validate_json(val, sub, root_schema=root, path=f"{path}.{key}"))
            if not matched_prop:
                if add_props is False:
                    errors.append(f"{path}: unexpected additional property {key!r}")
                elif isinstance(add_props, dict):
                    errors.extend(validate_json(val, add_props, root_schema=root, path=f"{path}.{key}"))

    return errors


def validate_payload_invariants(instance: dict[str, Any], schema_name: str) -> list[str]:
    """Cross-field structural checks that JSON Schema alone cannot express."""
    errors: list[str] = []
    name = Path(schema_name).name

    if name == "manifest.schema.json":
        indicators = instance.get("indicators", [])
        indices = [ind.get("index") for ind in indicators]
        if indices != list(range(len(indicators))):
            errors.append(f"$.indicators: indices {indices} are not sequential 0..{len(indicators)-1}")
        for idx, ind in enumerate(indicators):
            spark = (ind.get("card") or {}).get("spark") or {}
            dates = spark.get("dates") or []
            values = spark.get("values") or []
            if len(dates) != len(values):
                errors.append(f"$.indicators[{idx}].card.spark: len(dates)={len(dates)} != len(values)={len(values)}")
        counts = (instance.get("synthesis") or {}).get("counts") or {}
        if sum(counts.values()) != len(indicators):
            errors.append(f"$.synthesis.counts sum={sum(counts.values())} != {len(indicators)}")

    elif name == "benchmark.schema.json":
        for group_key in ("d", "w", "m"):
            grp = instance.get(group_key) or {}
            n = len(grp.get("dates") or [])
            if len(grp.get("close") or []) != n:
                errors.append(f"$.{group_key}: len(close) != len(dates) ({n})")
            if group_key == "d" and len(grp.get("drawdown_pct") or []) != n:
                errors.append(f"$.d: len(drawdown_pct) != len(dates) ({n})")

    elif name == "indicator.schema.json":
        for gname, grp in (instance.get("series") or {}).items():
            n = len(grp.get("dates") or [])
            units = grp.get("units") or {}
            decimals = grp.get("decimals") or {}
            for mname, arr in (grp.get("values") or {}).items():
                if len(arr) != n:
                    errors.append(f"$.series.{gname}.values.{mname}: len={len(arr)} != len(dates)={n}")
                if mname not in units:
                    errors.append(f"$.series.{gname}.units: missing metric {mname!r}")
                if mname not in decimals:
                    errors.append(f"$.series.{gname}.decimals: missing metric {mname!r}")
        for ridx, rev in enumerate(instance.get("reviews") or []):
            for field in ("headline_zh", "body_zh"):
                txt = rev.get(field) or ""
                if "{{" in txt or "}}" in txt:
                    errors.append(f"$.reviews[{ridx}].{field}: unrendered placeholder token found")
            for nidx, note in enumerate(rev.get("user_notes_zh") or []):
                if "{{" in note or "}}" in note:
                    errors.append(f"$.reviews[{ridx}].user_notes_zh[{nidx}]: unrendered placeholder token found")

    return errors


def assert_valid(
    instance: Any,
    schema_name_or_dict: str | Path | dict[str, Any],
    *,
    schema_dir: Path | None = None,
    label: str | None = None,
) -> None:
    """Validate *instance* and raise SchemaValidationError on any violation."""
    if isinstance(schema_name_or_dict, dict):
        schema = schema_name_or_dict
        schema_name = ""
        err_label = label or "payload"
    else:
        schema = load_schema(schema_name_or_dict, schema_dir=schema_dir)
        schema_name = str(schema_name_or_dict)
        err_label = label or Path(schema_name).name

    errors = validate_json(instance, schema)
    if not errors and schema_name and isinstance(instance, dict):
        errors.extend(validate_payload_invariants(instance, schema_name))
    if errors:
        raise SchemaValidationError(errors, label=err_label)
