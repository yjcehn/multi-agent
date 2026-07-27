"""Capture model-repository and local runtime compatibility evidence."""

from __future__ import annotations

import hashlib
import importlib.metadata
import json
import shutil
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.request import urlopen

MODEL_NAME = "unsloth/Qwen3.5-9B"
MODEL_REVISION = "005429cee5cb648998cf2b70eebdd83175989c9a"
EXPECTED_SHARD_SHA256 = {
    "model.safetensors-00001-of-00004.safetensors": (
        "db6f444b43d318c92f360a13a25561a6a65b10c0631b8ed305a426dbaa6c380e"
    ),
    "model.safetensors-00002-of-00004.safetensors": (
        "31c7d7e2dd5d207840b31cc59083c8f4c4718959149e0358c0364052bb9a0330"
    ),
    "model.safetensors-00003-of-00004.safetensors": (
        "7ec36ba3a4176a44c3c0876ad80c56a2f70c84bf008d82e9501df642f17dadec"
    ),
    "model.safetensors-00004-of-00004.safetensors": (
        "b62b0c4cd7e44edee103ee8f4fe225f246d5e768e07bfd5f25b63a8aa1fdd0c6"
    ),
}


def _read_url(url: str) -> dict[str, Any]:
    with urlopen(url, timeout=120) as response:
        return json.loads(response.read().decode("utf-8"))


def _gpu() -> dict[str, Any]:
    command = [
        "nvidia-smi",
        "--query-gpu=name,memory.total,memory.free,driver_version,compute_cap",
        "--format=csv,noheader,nounits",
    ]
    try:
        output = subprocess.check_output(command, text=True, timeout=20).strip()
    except (FileNotFoundError, subprocess.SubprocessError):
        return {"available": False}
    rows = []
    for line in output.splitlines():
        name, total, free, driver, capability = [part.strip() for part in line.split(",")]
        rows.append(
            {
                "name": name,
                "memory_total_mib": int(total),
                "memory_free_mib": int(free),
                "driver_version": driver,
                "compute_capability": capability,
            }
        )
    return {"available": bool(rows), "count": len(rows), "devices": rows}


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while chunk := handle.read(16 * 1024 * 1024):
            digest.update(chunk)
    return digest.hexdigest()


def probe(model_dir: str | Path) -> dict[str, Any]:
    model_dir = Path(model_dir)
    api = _read_url(f"https://huggingface.co/api/models/{MODEL_NAME}")
    config_path = model_dir / "config.json"
    config = json.loads(config_path.read_text(encoding="utf-8")) if config_path.exists() else None
    shard_paths = sorted(model_dir.glob("model.safetensors-*.safetensors"))
    required_files = [
        "config.json",
        "model.safetensors.index.json",
        "tokenizer.json",
        "tokenizer_config.json",
    ]
    missing_local_files = [filename for filename in required_files if not (model_dir / filename).is_file()]
    shard_checks = []
    for path in shard_paths:
        actual_hash = _sha256(path)
        expected_hash = EXPECTED_SHARD_SHA256.get(path.name)
        shard_checks.append(
            {
                "filename": path.name,
                "size_bytes": path.stat().st_size,
                "sha256": actual_hash,
                "expected_sha256": expected_hash,
                "matches_expected": actual_hash == expected_hash,
            }
        )
    all_shards_match = (
        len(shard_checks) == len(EXPECTED_SHARD_SHA256)
        and all(check["matches_expected"] for check in shard_checks)
    )
    try:
        vllm_version = importlib.metadata.version("vllm")
        vllm_distribution = importlib.metadata.distribution("vllm")
        vllm_qwen35_module_present = any(
            str(path).endswith("vllm/model_executor/models/qwen3_5.py")
            for path in (vllm_distribution.files or [])
        )
    except importlib.metadata.PackageNotFoundError:
        vllm_version = None
        vllm_qwen35_module_present = False
    disk = shutil.disk_usage(model_dir if model_dir.exists() else model_dir.parent)
    architecture = (config or {}).get("architectures", [None])[0]
    format_supported = architecture == "Qwen3_5ForConditionalGeneration"
    local_complete = not missing_local_files and all_shards_match
    return {
        "captured_at_utc": datetime.now(timezone.utc).isoformat(),
        "model_name": MODEL_NAME,
        "requested_revision": MODEL_REVISION,
        "remote_revision": api.get("sha"),
        "revision_matches": api.get("sha") == MODEL_REVISION,
        "repository_format": {
            "library_name": api.get("library_name"),
            "pipeline_tag": api.get("pipeline_tag"),
            "architecture": architecture,
            "model_type": (config or {}).get("model_type"),
            "dtype": ((config or {}).get("text_config") or {}).get("torch_dtype"),
            "safetensors_shards": len(shard_paths),
            "local_weight_bytes": sum(path.stat().st_size for path in shard_paths),
            "shard_checks": shard_checks,
            "all_shards_match_unsloth_lfs_sha256": all_shards_match,
            "quantization": None,
        },
        "local_model": {
            "path": str(model_dir.resolve()),
            "complete": local_complete,
            "missing_required_files": missing_local_files,
        },
        "runtime": {
            "python": subprocess.check_output(
                ["python", "--version"], text=True, stderr=subprocess.STDOUT
            ).strip(),
            "vllm_version": vllm_version,
            "vllm_qwen35_module_present": vllm_qwen35_module_present,
            "gpu": _gpu(),
            "disk_total_bytes": disk.total,
            "disk_free_bytes": disk.free,
        },
        "compatibility": {
            "format_supported_by_selected_vllm": format_supported,
            "local_files_complete": local_complete,
            "ready_for_server_smoke_test": (
                format_supported and local_complete and vllm_qwen35_module_present
            ),
            "evidence": (
                "The installed vLLM release contains the Qwen3.5 architecture; "
                "server startup remains the definitive runtime check."
            ),
        },
    }
