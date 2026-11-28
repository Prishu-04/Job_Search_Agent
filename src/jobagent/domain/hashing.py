"""Deterministic content hash used to decide whether a posting changed materially."""

from __future__ import annotations

import hashlib
import json
import re
import unicodedata
from collections.abc import Mapping

# Changes to these fields are "material" and trigger an update event. Everything else (view counts,
# tracking parameters, ordering of unrelated metadata) is ignored.
MATERIAL_FIELDS: tuple[str, ...] = (
    "title",
    "location_raw",
    "work_mode",
    "employment_type",
    "seniority",
    "raw_description",
    "apply_url",
)

_WS = re.compile(r"\s+")


def normalize_text(value: str | None) -> str:
    if not value:
        return ""
    value = unicodedata.normalize("NFC", value).replace(" ", " ")
    return _WS.sub(" ", value).strip()


def compute_content_hash(fields: Mapping[str, str | None]) -> str:
    payload = {name: normalize_text(fields.get(name)) for name in MATERIAL_FIELDS}
    blob = json.dumps(payload, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()


def changed_material_fields(old: Mapping[str, str | None], new: Mapping[str, str | None]) -> list[str]:
    return [name for name in MATERIAL_FIELDS if normalize_text(old.get(name)) != normalize_text(new.get(name))]
