"""Append-only JSONL experiment logging."""

from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


class JsonlExperimentLogger:
    schema_version = "1.1"

    def __init__(self, path: str | Path, run_id: str, *, resume: bool = False) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        if resume and not self.path.is_file():
            raise FileNotFoundError(f"Cannot resume missing experiment trace: {self.path}")
        if not resume and self.path.exists():
            raise FileExistsError(f"Refusing to overwrite experiment evidence: {self.path}")
        self.run_id = run_id

    def write(self, event_type: str, payload: dict[str, Any]) -> None:
        record = {
            "schema_version": self.schema_version,
            "run_id": self.run_id,
            "event_type": event_type,
            "timestamp_utc": datetime.now(timezone.utc).isoformat(),
            **payload,
        }
        with self.path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(record, ensure_ascii=False, sort_keys=True) + "\n")
            handle.flush()
            os.fsync(handle.fileno())
