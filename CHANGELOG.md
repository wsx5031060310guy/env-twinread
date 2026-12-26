# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Added

- Add `--suggest`, which finds a spelling that the selected parsers all read the same for each differing key, checks it with the real parsers, and says so when there is none. It lists lines to change first when kubectl rejects the file. The file is not changed, and values stay hidden unless `--show-values` is given.
- Add `--want NAME` to choose which parser's reading `--suggest` keeps; it is needed when no reading has the most parsers.

### Fixed

- Report `comment_kept` instead of `other` when a parser keeps both the quotes and the trailing comment, as in `A="a#b" # note`.
- Report the line number of keys that only compose reads from `KEY:value=with=equals`, and of single-quoted keys such as `export 'KEY'=value`.
- Keep line numbers of later keys correct after a value such as `"C:\dir\" # note`.
- For a duplicate key, do not report the line of an earlier `KEY: value` or bare `KEY` that none of the compared parsers reads.
- Report `backslashes` or `comment_kept` instead of `other` when parsers differ only in decoding escapes such as `\n`, as in `A="a\nb" # note`.
- Stop reporting `expanded` or `not_expanded` when a parser reads only the first line of a multiline quoted value and a later line contains `$`.
- Report `quotes_kept` or `comment_kept` instead of `other` or `not_expanded` when a parser also keeps whitespace around the value, as in `KEY= ""` or `KEY= a # costs $5`.
- Report `comment_kept` for single-quoted values with `\\` or `\'` followed by a comment; a literal `\n` in single quotes is not decoded.
- Report `expanded` or `not_expanded` instead of `other`, `quotes_kept` or another kind when the expanded value still contains `$` or is itself quoted, as in `A="\$X ${UNSET}"`, `A="${UNSET}'x'"`, and self or circular references next to an escaped `\$X`.
- Allow importing the package from a source checkout that is not installed; `__version__` is then `unknown`.
- Report the line number of the first key when Node reads a BOM and indentation into its name, and of keys that only python-dotenv reads from `KEY # note`.
- Report the new kind `line_endings` instead of `other` when parsers differ only in keeping CRLF inside a multiline value.
- Report the line number of a key with a BOM in front of it on a later line, as left by joining two files: npm dotenv drops the BOM, and python-dotenv keeps it in a bare `KEY`.
- Report the line number of keys such as `B: "x"` or `'B'=x` that follow a value with an unclosed quote, including names that start with a digit or contain a hyphen (`1B`, `A-B`).
- Report `backticks` instead of `quotes_kept` when a value in backticks is itself quoted, as in ``A=`"x"` ``, and instead of `other` when kubectl also keeps the spaces around the backticks.
- Report `cut_at_hash` or `comment_kept` instead of `other`, `expanded`, or `not_expanded` for a comment after a value in backticks, as in ``A=`x`#note``.
- Report `quotes_kept` instead of `other` when the value inside the kept quotes is itself quoted, as in `A="\"x\""` or `A="'x'"`, and `backslashes` instead of `quotes_kept` when two parsers differ only in decoding `\"`.
- Report `comment_kept` instead of `quotes_kept` when the comment ends in the same quote as the value starts with, as in `A="x" # say "hi"` or, with an unclosed quote, `A="open # say "hi"`.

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
