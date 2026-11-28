# Post-Audit Test Implementation

When to read this: the user asked you to add tests after a test gap audit, instead of only receiving the read-only audit report.

- Implement the highest-priority gaps first.
- Follow existing test style, factories, mocks, helpers, naming, and file placement.
- Prefer focused tests that prove behavior with clear assertions.
- Avoid broad snapshot tests unless snapshots are already the right local convention.
- Update fixtures, test data, or contract examples only when needed for the selected tests.
- Run the new tests and the closest existing related tests.
- Final response should map gaps to added tests and list checks run.
