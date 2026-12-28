"""Caller-defined schemas: turn a short list of fields into a Pydantic model.

A custom schema goes through the same agent, validation and self-repair as the built-in
ones. Field names become model attributes, so they are checked and normalised first.
"""
from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable, Mapping
from typing import Annotated, Any, Literal, get_args

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    FiniteFloat,
    StringConstraints,
    TypeAdapter,
    ValidationError,
    create_model,
)

FieldType = Literal["text", "number", "integer", "boolean", "list of text"]
FIELD_TYPES: dict[str, Any] = {
    "text": str,
    "number": FiniteFloat,  # inf/nan fail validation, so they trigger self-repair
    "integer": int,
    "boolean": bool,
    "list of text": list[str],
}
TYPE_ALIASES = {
    "str": "text", "string": "text",
    "float": "number", "decimal": "number",
    "int": "integer",
    "bool": "boolean", "yes/no": "boolean",
    "list": "list of text", "list[str]": "list of text", "list of strings": "list of text",
}
MAX_FIELDS = 25
MAX_NAME = 40
MAX_DESCRIPTION = 200
_NAME = re.compile(r"^[a-z][a-z0-9_]*$")
# A required text value must hold more than whitespace, or self-repair would accept "  ".
_FILLED_TEXT = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
_BOOL = TypeAdapter(bool)
# Latin letters that Unicode does not split into a base letter plus accent.
_LATIN = str.maketrans({"ß": "ss", "ł": "l", "ø": "o", "æ": "ae", "œ": "oe", "đ": "d",
                        "ð": "d", "þ": "th", "ħ": "h", "ı": "i"})


class CustomSchemaError(ValueError):
    """The field list cannot be turned into a schema; the message says why."""


class CustomField(BaseModel):
    """One field of a caller-defined schema."""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(description="Field name, e.g. 'price' or 'release date' (becomes release_date)")
    type: FieldType = Field("text", description="Value type")
    required: bool = Field(False, description="Fail validation (and retry) if the model leaves it empty")
    description: str = Field("", description="Optional hint for the model, e.g. 'Price in USD'")


def normalize_name(raw: str) -> str:
    """``"Release Date"`` -> ``"release_date"``; accents are folded (``"Café"`` -> ``"cafe"``)."""
    folded = unicodedata.normalize("NFKD", raw.strip().lower().translate(_LATIN))
    folded = folded.encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "_", folded).strip("_")


def _required(raw: Any) -> bool:
    """Read 'required' the way Pydantic would: "false", "no" and "0" mean False."""
    if raw is None or raw == "":
        return False
    try:
        return _BOOL.validate_python(raw)
    except ValidationError:
        raise CustomSchemaError(f"'required' must be true or false, not {raw!r}.") from None


def _type_name(raw: Any) -> str:
    text = str(raw or "text").strip().lower()
    text = TYPE_ALIASES.get(text, text)
    if text not in FIELD_TYPES:
        raise CustomSchemaError(
            f"Unknown type {raw!r}. Use one of: {', '.join(get_args(FieldType))}."
        )
    return text


def parse_fields(fields: Iterable[CustomField | Mapping[str, Any]]) -> list[CustomField]:
    """Check and normalise a field list; raise CustomSchemaError with a readable reason."""
    parsed: list[CustomField] = []
    seen: set[str] = set()
    for position, item in enumerate(fields, start=1):
        data = item.model_dump() if isinstance(item, CustomField) else dict(item)
        raw_name = str(data.get("name") or "").strip()
        if not raw_name:
            continue  # blank rows in an editor are not fields
        name = normalize_name(raw_name)
        if not name:
            raise CustomSchemaError(
                f"Field {position} ({raw_name!r}) needs a name with Latin letters, e.g. 'price'."
            )
        if not _NAME.match(name):
            raise CustomSchemaError(
                f"Field {position} ({raw_name!r}) needs a name that starts with a letter, "
                "e.g. 'price' or 'release date'."
            )
        if len(name) > MAX_NAME:
            raise CustomSchemaError(f"Field name {raw_name!r} is longer than {MAX_NAME} characters.")
        if hasattr(BaseModel, name):  # model_dump, copy, json, ... would shadow Pydantic
            raise CustomSchemaError(f"{raw_name!r} is reserved by Pydantic; choose another name.")
        if name in seen:
            raise CustomSchemaError(f"Two fields are named {name!r}; each name must be unique.")
        description = str(data.get("description") or "").strip()
        if len(description) > MAX_DESCRIPTION:
            raise CustomSchemaError(
                f"The description of {name!r} is longer than {MAX_DESCRIPTION} characters."
            )
        seen.add(name)
        parsed.append(CustomField(name=name, type=_type_name(data.get("type")),
                                  required=_required(data.get("required")),
                                  description=description))
    if not parsed:
        raise CustomSchemaError("Add at least one field, e.g. 'title' as text.")
    if len(parsed) > MAX_FIELDS:
        raise CustomSchemaError(f"Use at most {MAX_FIELDS} fields (got {len(parsed)}).")
    return parsed


def build_model(fields: Iterable[CustomField | Mapping[str, Any]],
                name: str = "CustomSchema") -> type[BaseModel]:
    """A Pydantic model for the fields: required ones must be filled, others may be null."""
    definitions: dict[str, Any] = {}
    for field in parse_fields(fields):
        annotation = FIELD_TYPES[field.type]
        description = field.description or None
        if field.required:
            # Required means filled: no blank text, no empty list, no blank list items.
            if field.type == "text":
                annotation = _FILLED_TEXT
            constraint = {}
            if field.type == "list of text":
                annotation, constraint = list[_FILLED_TEXT], {"min_length": 1}
            definitions[field.name] = (annotation, Field(..., description=description, **constraint))
        else:
            definitions[field.name] = (annotation | None, Field(None, description=description))
    # Names such as model_number are fine; older Pydantic only warns about the prefix.
    return create_model(name, __config__=ConfigDict(protected_namespaces=()), **definitions)


def fields_signature(fields: Iterable[CustomField | Mapping[str, Any]]) -> str:
    """A stable text form of a field list, for noticing when it changed."""
    try:
        parsed = parse_fields(fields)
    except CustomSchemaError as exc:
        return f"invalid:{exc}"
    return ";".join(f"{f.name}:{f.type}:{int(f.required)}:{f.description}" for f in parsed)


EDITOR_COLUMNS = ("name", "type", "required", "description")


def apply_editor_state(base: list[Mapping[str, Any]],
                       state: Mapping[str, Any] | None) -> list[dict[str, Any]]:
    """Rows of a Streamlit data editor: its base rows plus the edits held in session state.

    Streamlit applies cell edits to the base rows, then deletes rows by position, then
    appends added rows. Doing the same here gives callbacks the rows as the user sees them.
    """
    rows = [{col: row.get(col) for col in EDITOR_COLUMNS} for row in base]
    state = state or {}
    for index, change in (state.get("edited_rows") or {}).items():
        position = int(index)
        if 0 <= position < len(rows):
            rows[position].update({k: v for k, v in change.items() if k in EDITOR_COLUMNS})
    deleted = {int(index) for index in state.get("deleted_rows") or []}
    rows = [row for position, row in enumerate(rows) if position not in deleted]
    for added in state.get("added_rows") or []:
        rows.append({col: added.get(col) for col in EDITOR_COLUMNS})
    return rows
