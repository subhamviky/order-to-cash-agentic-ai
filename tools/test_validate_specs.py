"""Tests for validate_specs.py: a consistent fixture passes, and each kind of broken link is reported. Standard library only.

    python -m unittest discover -s tools -p "test_validate_specs.py"
"""
import tempfile
import unittest
from pathlib import Path

import validate_specs as v

DESIGN = "| ID | Invariant | Enforced by |\n|---|---|---|\n| I-1 | Once | the claim |\n| I-2 | Balanced | the ledger |\n"
REQS = """| ID | Use case | Actor | Outcome |
|---|---|---|---|
| UC-1 | Submit | Client | Done |

| ID | Rule |
|---|---|
| BR-1 | A rule. |

| ID | Criterion | Test |
|---|---|---|
| AC-1 | Works | `test_works` |
| AC-2 | Pipeline | CI `terraform` job |
"""
INV = """design_doc = "design.md"
[[invariant]]
id = "I-1"
enforced_by = ["src/code.py#claim"]
verified_by = ["tests/test_a.py#test_works"]
[[invariant]]
id = "I-2"
enforced_by = ["src/code.py#claim"]
gap = "not tested yet"
"""
TRACE = """requirements_doc = "reqs.md"
test_roots = ["tests"]
[[requirement]]
id = "UC-1"
acceptance = ["AC-1"]
invariants = ["I-1"]
implemented_by = ["src/code.py#claim"]
[[requirement]]
id = "BR-1"
acceptance = ["AC-1", "AC-2"]
implemented_by = ["src/code.py"]
"""


class SpecChecks(unittest.TestCase):
    def repo(self, **overrides):
        d = Path(tempfile.mkdtemp())
        files = {"design.md": DESIGN, "reqs.md": REQS, "specs/invariants.toml": INV, "specs/traceability.toml": TRACE,
                 "src/code.py": "def claim(): pass\n", "tests/test_a.py": "def test_works(): pass\n"}
        files.update(overrides)
        for name, text in files.items():
            (d / name).parent.mkdir(parents=True, exist_ok=True)
            (d / name).write_text(text, encoding="utf-8")
        return d

    def problems(self, **overrides):
        return v.check_repo(self.repo(**overrides))[0]

    def test_consistent_repo_passes_and_reports_its_gap(self):
        problems, gaps = v.check_repo(self.repo())
        self.assertEqual(problems, [])
        self.assertEqual(len(gaps), 1)

    def test_invariant_missing_from_the_yaml(self):
        self.assertTrue(any("I-2 is in design.md" in p for p in self.problems(**{"specs/invariants.toml": INV.split("[[invariant]]\nid = \"I-2\"")[0]})))

    def test_invariant_not_in_the_design_document(self):
        self.assertTrue(any("not in design.md" in p for p in self.problems(**{"design.md": DESIGN.replace("| I-2 | Balanced | the ledger |\n", "")})))

    def test_link_to_a_missing_file_or_symbol(self):
        self.assertTrue(any("file not found" in p for p in self.problems(**{"specs/invariants.toml": INV.replace("src/code.py#claim", "src/gone.py#claim", 1)})))
        self.assertTrue(any("symbol not found" in p for p in self.problems(**{"specs/invariants.toml": INV.replace("#claim", "#nothing", 1)})))

    def test_invariant_without_test_or_reason(self):
        self.assertTrue(any("no verified_by and no gap" in p for p in self.problems(**{"specs/invariants.toml": INV.replace('gap = "not tested yet"', "")})))

    def test_requirement_not_traced(self):
        self.assertTrue(any("BR-1 is in reqs.md" in p for p in self.problems(**{"specs/traceability.toml": TRACE.split("[[requirement]]\nid = \"BR-1\"")[0]})))

    def test_unknown_acceptance_or_invariant(self):
        self.assertTrue(any("AC-9" in p for p in self.problems(**{"specs/traceability.toml": TRACE.replace('["AC-1"]', '["AC-9"]')})))
        self.assertTrue(any("I-9" in p for p in self.problems(**{"specs/traceability.toml": TRACE.replace('["I-1"]', '["I-9"]')})))

    def test_acceptance_test_that_does_not_exist(self):
        self.assertTrue(any("`test_works` not found" in p for p in self.problems(**{"tests/test_a.py": "def test_other(): pass\n"})))

    def test_acceptance_row_naming_nothing(self):
        self.assertTrue(any("AC-2: names no test" in p for p in self.problems(**{"reqs.md": REQS.replace("CI `terraform` job", "manual")})))

    def test_truncated_test_name_matches_by_prefix(self):
        reqs = REQS.replace("`test_works`", "`test_wo…`")
        self.assertEqual(self.problems(**{"reqs.md": reqs}), [])


if __name__ == "__main__":
    unittest.main()
