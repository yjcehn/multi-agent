"""Strict, revision-pinned MATH-500 selection."""

from __future__ import annotations

import json
from collections import Counter
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Any
from urllib.request import urlopen

DATASET_NAME = "HuggingFaceH4/MATH-500"
DATASET_REVISION = "6e4ed1a2a79af7d8630a6b768ec859cb5af4d3be"
DATASET_URL = (
    "https://huggingface.co/datasets/HuggingFaceH4/MATH-500/resolve/"
    f"{DATASET_REVISION}/test.jsonl"
)


class DatasetValidationError(ValueError):
    pass


def read_requested_ids(path: str | Path) -> list[str]:
    lines = Path(path).read_text(encoding="utf-8").splitlines()
    return [line.strip() for line in lines if line.strip() and not line.lstrip().startswith("#")]


def load_jsonl(path: str | Path) -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    with Path(path).open(encoding="utf-8") as handle:
        for line_number, line in enumerate(handle, 1):
            if not line.strip():
                continue
            try:
                records.append(json.loads(line))
            except json.JSONDecodeError as exc:
                raise DatasetValidationError(
                    f"Invalid JSON on line {line_number} of {path}: {exc}"
                ) from exc
    return records


def download_source(destination: str | Path) -> Path:
    destination = Path(destination)
    destination.parent.mkdir(parents=True, exist_ok=True)
    with urlopen(DATASET_URL, timeout=120) as response:
        content = response.read()
    destination.write_bytes(content)
    return destination


def select_and_validate(
    source_records: list[dict[str, Any]], requested_ids: list[str]
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    requested_counts = Counter(requested_ids)
    duplicate_ids = sorted(identifier for identifier, count in requested_counts.items() if count > 1)
    source_by_id = {str(row.get("unique_id")): (index, row) for index, row in enumerate(source_records)}
    missing_ids = [identifier for identifier in requested_ids if identifier not in source_by_id]

    selected: list[dict[str, Any]] = []
    for teacher_order, identifier in enumerate(requested_ids):
        if identifier not in source_by_id:
            continue
        source_index, original = source_by_id[identifier]
        selected.append(
            {
                **original,
                "teacher_order": teacher_order,
                "source_index": source_index,
                "source_dataset": DATASET_NAME,
                "source_revision": DATASET_REVISION,
            }
        )
    levels = Counter(int(record["level"]) for record in selected)
    report = {
        "total": len(selected),
        "requested_total": len(requested_ids),
        "level_counts": {str(level): levels.get(level, 0) for level in range(1, 6)},
        "duplicate_count": len(duplicate_ids),
        "duplicate_ids": duplicate_ids,
        "missing_count": len(missing_ids),
        "missing_ids": missing_ids,
        "source_total": len(source_records),
        "source_dataset": DATASET_NAME,
        "source_revision": DATASET_REVISION,
    }
    problems: list[str] = []
    if len(requested_ids) != 200:
        problems.append(f"requested total is {len(requested_ids)}, expected 200")
    if len(selected) != 200:
        problems.append(f"selected total is {len(selected)}, expected 200")
    if duplicate_ids:
        problems.append(f"duplicate IDs: {duplicate_ids}")
    if missing_ids:
        problems.append(f"missing IDs: {missing_ids}")
    invalid_levels = {level: levels.get(level, 0) for level in range(1, 6) if levels.get(level, 0) != 40}
    if invalid_levels:
        problems.append(f"level counts must each equal 40, got {invalid_levels}")
    if problems:
        raise DatasetValidationError("; ".join(problems))
    return selected, report


def write_jsonl_atomic(records: list[dict[str, Any]], destination: str | Path) -> None:
    destination = Path(destination)
    destination.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(
        "w", encoding="utf-8", dir=destination.parent, delete=False
    ) as handle:
        temporary = Path(handle.name)
        for record in records:
            handle.write(json.dumps(record, ensure_ascii=False, sort_keys=True) + "\n")
    temporary.replace(destination)


def prepare_dataset(
    *,
    ids_path: str | Path,
    output_path: str | Path,
    raw_path: str | Path = "data/raw/math500_test.jsonl",
) -> dict[str, Any]:
    raw_path = download_source(raw_path)
    source_records = load_jsonl(raw_path)
    requested_ids = read_requested_ids(ids_path)
    selected, report = select_and_validate(source_records, requested_ids)
    write_jsonl_atomic(selected, output_path)
    return report
