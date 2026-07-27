import json
import tempfile
import unittest
from pathlib import Path

from math_collab.jsonl_log import JsonlExperimentLogger
from math_collab.token_accounting import TokenAccounting


class LoggingTests(unittest.TestCase):
    def test_append_only_jsonl(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "trace.jsonl"
            logger = JsonlExperimentLogger(path, "run-1")
            logger.write("run_start", {"seed": 42})
            logger.write("run_summary", {"correct": 1})
            lines = [json.loads(line) for line in path.read_text().splitlines()]
            self.assertEqual([line["event_type"] for line in lines], ["run_start", "run_summary"])
            with self.assertRaises(FileExistsError):
                JsonlExperimentLogger(path, "run-2")

    def test_token_accounting(self) -> None:
        counter = TokenAccounting()
        counter.add({"prompt_tokens": 3, "completion_tokens": 2, "total_tokens": 5})
        counter.add({"prompt_tokens": 4, "completion_tokens": 1, "total_tokens": 5})
        self.assertEqual(
            counter.to_dict(),
            {"prompt_tokens": 7, "completion_tokens": 3, "total_tokens": 10, "generations": 2},
        )


if __name__ == "__main__":
    unittest.main()
