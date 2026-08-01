import json
import tempfile
import unittest
from pathlib import Path

from math_collab.backends.base import ModelBackend
from math_collab.backends.mock import MockModelBackend
from math_collab.runner import run
from math_collab.types import GenerationConfig, GenerationResult, ModelMetadata


class InterruptingBackend(ModelBackend):
    def __init__(self) -> None:
        self.delegate = MockModelBackend(["\\boxed{1}"])
        self.calls = 0

    @property
    def metadata(self) -> ModelMetadata:
        return self.delegate.metadata

    def generate(self, prompt: str, config: GenerationConfig) -> GenerationResult:
        self.calls += 1
        if self.calls == 2:
            raise KeyboardInterrupt("simulated process interruption")
        return self.delegate.generate(prompt, config)


class FlakyBackend(ModelBackend):
    def __init__(self) -> None:
        self.delegate = MockModelBackend(["\\boxed{1}"])
        self.calls = 0

    @property
    def metadata(self) -> ModelMetadata:
        return self.delegate.metadata

    def generate(self, prompt: str, config: GenerationConfig) -> GenerationResult:
        self.calls += 1
        if self.calls == 1:
            raise RuntimeError("simulated transient model error")
        return self.delegate.generate(prompt, config)


def _write_fixture(directory: Path, *, max_retries: int = 0) -> dict[str, object]:
    data_path = directory / "data.jsonl"
    rows = [
        {
            "unique_id": "test/1.json",
            "teacher_order": 0,
            "problem": "Compute 1.",
            "answer": "1",
            "subject": "Test",
            "level": 1,
        },
        {
            "unique_id": "test/2.json",
            "teacher_order": 1,
            "problem": "Compute 2.",
            "answer": "2",
            "subject": "Test",
            "level": 2,
        },
    ]
    data_path.write_text(
        "".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8"
    )
    return {
        "model": {
            "model_name": "unsloth/Qwen3.5-9B",
            "revision": "test-revision",
            "dtype": "bfloat16",
            "quantization": None,
            "inference_backend": "vllm-openai",
            "inference_backend_version": "test",
            "endpoint": "http://127.0.0.1:8000/v1",
            "api_key": "EMPTY",
            "served_model_name": "unsloth/Qwen3.5-9B",
            "server_parameters": {},
            "gpu": {"name": "test", "count": 1},
        },
        "dataset": {"path": str(data_path), "source": "test", "revision": "test"},
        "methods": ["direct"],
        "generation": {
            "max_tokens": 32,
            "temperature": 0.0,
            "top_p": 1.0,
            "seed": 7,
            "enable_thinking": False,
        },
        "execution": {"max_retries": max_retries, "retry_delay_seconds": 0},
        "output_dir": str(directory / "results"),
    }


class RunnerTests(unittest.TestCase):
    def test_transient_model_failure_is_logged_and_retried(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            config = _write_fixture(directory, max_retries=1)
            trace_path, summary_path, summary = run(
                config,
                limit=1,
                per_level=None,
                tag="retry-test",
                backend_override=FlakyBackend(),
            )
            self.assertIsNotNone(summary_path)
            events = [json.loads(line) for line in trace_path.read_text().splitlines()]
            self.assertEqual(
                [event["event_type"] for event in events].count("example_failure"), 1
            )
            self.assertEqual(
                [event["event_type"] for event in events].count("example_result"), 1
            )
            method = summary["methods"]["direct"]
            self.assertTrue(method["complete"])
            self.assertEqual(method["failure_events"], 1)
            self.assertEqual(method["tokens"]["generations"], 1)

    def test_resume_skips_completed_key_without_duplicate_pollution(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            config = _write_fixture(directory)
            with self.assertRaises(KeyboardInterrupt):
                run(
                    config,
                    limit=2,
                    per_level=None,
                    tag="resume-test",
                    backend_override=InterruptingBackend(),
                )
            traces = list((directory / "results").glob("*.jsonl"))
            self.assertEqual(len(traces), 1)
            trace_path = traces[0]

            trace_path, summary_path, summary = run(
                config,
                limit=2,
                per_level=None,
                tag="resume-test",
                resume_path=trace_path,
                backend_override=MockModelBackend(["\\boxed{2}"]),
            )
            self.assertIsNotNone(summary_path)
            events = [json.loads(line) for line in trace_path.read_text().splitlines()]
            results = [event for event in events if event["event_type"] == "example_result"]
            keys = [(event["problem_id"], event["method"]) for event in results]
            self.assertEqual(len(keys), 2)
            self.assertEqual(len(set(keys)), 2)
            self.assertEqual(
                [event["event_type"] for event in events].count("run_start"), 1
            )
            self.assertEqual(
                [event["event_type"] for event in events].count("run_resume"), 1
            )
            self.assertEqual(summary["methods"]["direct"]["interrupted_attempts"], 1)
            self.assertEqual(summary["methods"]["direct"]["tokens"]["generations"], 2)
            self.assertTrue(summary["complete"])


if __name__ == "__main__":
    unittest.main()
