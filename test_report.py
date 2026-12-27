from collections import Counter
import re
import unittest

from turn_tokens import report


class ReportTests(unittest.TestCase):
    def test_screenshot_layout_and_colors(self):
        main = Counter(input_tokens=2_523_995, cached_input_tokens=2_371_404,
                       output_tokens=9_603, reasoning_output_tokens=3_433,
                       total_tokens=2_533_598)
        agents = {
            name: Counter(input_tokens=inputs, cached_input_tokens=inputs,
                          output_tokens=outputs, total_tokens=inputs + outputs)
            for name, inputs, outputs in [
                ("Heisenberg", 481_111, 6_519), ("Tesla", 280_000, 2_362),
                ("Russell", 180_500, 1_829), ("A", 34_000, 488), ("B", 33_500, 0),
            ]
        }
        plain = report(main, agents, False, color=False)
        self.assertEqual(plain.splitlines()[:5], [
            "Turn usage  3,553,907 tokens  Cache hit    95.7%",
            "Input       3,533,106         Uncached   152,591",
            "Output         20,801         Reasoning    3,433",
            "",
            "Agent           Total  Share  Distribution",
        ])
        rows = plain.splitlines()[5:]
        self.assertEqual([row[:30] for row in rows], [
            "Main agent  2,533,598  71.3%  ",
            "Heisenberg    487,630  13.7%  ",
            "Tesla         282,362   7.9%  ",
            "Russell       182,329   5.1%  ",
            "Other          67,988   1.9%  ",
        ])
        self.assertEqual([row[30:] for row in rows], [
            "█" * 14 + "·" * 6, "█" * 3 + "·" * 17, "█" * 2 + "·" * 18,
            "█" + "·" * 19, "▍" + "·" * 19,
        ])
        colored = report(main, agents, False)
        self.assertEqual(re.sub(r"\x1b\[[0-9;]+m", "", colored), plain)
        for code, value in [("1;36", "3,553,907"), ("1;32", "95.7%"),
                            ("1;36", "Main agent"), ("1;36", "2,533,598"),
                            ("1;36", "71.3%"), ("36", "█" * 14), ("34", "█" * 3),
                            ("2", "·" * 6)]:
            self.assertIn(f"\x1b[{code}m{value}\x1b[0m", colored)

    def test_progress_cache_writes_and_single_token(self):
        main = Counter(input_tokens=1, cache_write_input_tokens=1, total_tokens=1)
        plain = report(main, {}, True, color=False)
        self.assertIn("1 token (in progress)", plain)
        self.assertRegex(plain, r"Cache writes +1\n")
        self.assertIn("100.0%  " + "█" * 20, plain)

    def test_top_three_with_ties_and_combined_remainder(self):
        main = Counter(output_tokens=500, total_tokens=500)
        agents = {
            name: Counter(output_tokens=count, total_tokens=count)
            for name, count in [("z", 10), ("c", 90), ("b", 90), ("a", 300), ("d", 10)]
        }
        plain = report(main, agents, False, color=False)
        self.assertNotIn("Cache writes", plain)
        self.assertEqual([line.split()[:-1] for line in plain.splitlines()[5:]], [
            ["Main", "agent", "500", "50.0%"],
            ["a", "300", "30.0%"],
            ["b", "90", "9.0%"],
            ["c", "90", "9.0%"],
            ["Other", "20", "2.0%"],
        ])
        self.assertTrue(plain.endswith("▍" + "·" * 19))

    def test_long_unicode_names_keep_printable_text_and_escape_controls(self):
        name = "long agent \u754c\u754c e\u0301\n\t\x1b[31m\r"
        agents = {name: Counter(total_tokens=1)}
        lines = report(Counter(total_tokens=10_000_000_000), agents, False,
                       color=False).splitlines()
        main, child = lines[-2:]
        self.assertIn("long agent \u754c\u754c e\u0301???[31m?", child)
        # Two wide characters and a combining mark add one column over len().
        self.assertEqual(child.index("%") + 1, main.index("%"))
        self.assertEqual(child.index("▍") + 1, main.index("█"))
        self.assertEqual(child.rindex("1") + 1, main.rindex("0", 0, main.index("100.0%")))

    def test_zero_total(self):
        plain = report(Counter(), {}, False, color=False)
        self.assertRegex(plain, r"Cache hit +0.0%")
        self.assertTrue(plain.endswith("0.0%  " + "·" * 20))


if __name__ == "__main__":
    unittest.main()
