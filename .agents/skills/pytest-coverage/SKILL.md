---
name: pytest-coverage
description: 'Run pytest tests with coverage, discover lines missing coverage, and increase coverage to 100%.'
---

The goal is for the tests to cover all lines of code.

Generate a coverage report with:

pytest --cov --cov-report=annotate:cov_annotate

To scope to one module:

pytest --cov=your_module_name --cov-report=annotate:cov_annotate

To scope to specific tests:

pytest tests/test_your_module.py --cov=your_module_name --cov-report=annotate:cov_annotate

Open the cov_annotate directory: one annotated file per source file; a file at 100% needs no review. A leading ! marks a line not covered by tests -- add tests for the uncovered lines and keep running until all lines are covered.

In this repository, coverage runs go through `commands run test.full -- --reason "覆盖率全量复核"` (command single point `.commands/test/`; gate threshold single point `tests/unit/conftest.py::pytest_configure`); the bare pytest forms above are generic mechanics.

Line coverage is not behavior coverage; for behavior-gap analysis use the `test-gap-audit` skill.
