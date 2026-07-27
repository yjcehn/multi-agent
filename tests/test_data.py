import unittest

from math_collab.data import DatasetValidationError, select_and_validate


def records() -> list[dict[str, object]]:
    rows = []
    for level in range(1, 6):
        for number in range(40):
            rows.append(
                {
                    "unique_id": f"test/level_{level}/{number}.json",
                    "problem": f"problem {level}-{number}",
                    "answer": str(number),
                    "solution": "",
                    "subject": "Test",
                    "level": level,
                }
            )
    return rows


class DatasetTests(unittest.TestCase):
    def test_valid_exact_selection(self) -> None:
        source = records()
        ids = [row["unique_id"] for row in reversed(source)]
        selected, report = select_and_validate(source, ids)
        self.assertEqual(report["total"], 200)
        self.assertEqual(report["level_counts"], {str(level): 40 for level in range(1, 6)})
        self.assertEqual(report["duplicate_count"], 0)
        self.assertEqual(report["missing_count"], 0)
        self.assertEqual(selected[0]["unique_id"], ids[0])

    def test_missing_id_fails_closed(self) -> None:
        source = records()
        ids = [row["unique_id"] for row in source]
        ids[-1] = "missing"
        with self.assertRaises(DatasetValidationError):
            select_and_validate(source, ids)

    def test_duplicate_id_fails_closed(self) -> None:
        source = records()
        ids = [row["unique_id"] for row in source]
        ids[-1] = ids[0]
        with self.assertRaises(DatasetValidationError):
            select_and_validate(source, ids)


if __name__ == "__main__":
    unittest.main()
