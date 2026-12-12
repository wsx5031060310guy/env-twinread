# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [0.2.1] - 2026-12-12

### Fixed

- List exit codes 0, 1, 2, and 3 in `--help`.
- Include the test suite, fixtures, and pinned npm parser manifest and lockfile in the source distribution.
- Run Python subprocesses in tests through the current interpreter instead of a command found on `PATH`.

### Changed

- Document development dependencies and test commands.

## [0.2.0] - 2026-12-12

Changes since 0.1.0:

- Add `--libs` as an alias for `--parsers`, and add `--install-js` to install the pinned npm dotenv parser in a user cache.
- Add the `libraries` array and per-group `libraries` and `kind_text` fields to JSON reports while retaining existing fields.
- Fix `--version` without a file and make argument and file errors more actionable.
- Correct source line numbers for keys after multiline values and for kubectl invalid-key errors.
- Keep JSON output readable on non-UTF-8 terminals by escaping non-ASCII characters without changing decoded values.
