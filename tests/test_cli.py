import json
import unittest

from tinysql.cli import format_csv, format_json, format_table
from tinysql.engine import Result


class CliFormatTests(unittest.TestCase):
    def setUp(self):
        self.result = Result(columns=["name", "salary"], rows=[["Ann", 100], ["Bob", None]])

    def test_table_output(self):
        text = format_table(self.result)
        self.assertIn("| name", text)
        self.assertIn("| Ann", text)
        self.assertIn("NULL", text)
        self.assertTrue(text.strip().endswith("2 rows"))

    def test_single_row_singular(self):
        text = format_table(Result(["a"], [[1]]))
        self.assertTrue(text.strip().endswith("1 row"))

    def test_csv_output(self):
        lines = format_csv(self.result).splitlines()
        self.assertEqual(lines[0], "name,salary")
        self.assertEqual(lines[1], "Ann,100")
        self.assertEqual(lines[2], "Bob,")

    def test_json_output(self):
        data = json.loads(format_json(self.result))
        self.assertEqual(data[0], {"name": "Ann", "salary": 100})
        self.assertIsNone(data[1]["salary"])


if __name__ == "__main__":
    unittest.main()
