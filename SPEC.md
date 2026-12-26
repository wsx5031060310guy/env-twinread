# env-twinread v1 Specification (2026-12-10)

## One-liner

Pass the same `.env` file to the actual parsers used by Python, Node, docker compose, and kubectl, list which keys are read with different values, and explain how they differ (for example, "value stops at `#`" or "quotes treated as part of the value"). **No values are printed by default**, because `.env` files usually contain passwords.

Users: teams sharing the same `.env` file across a Python backend, a Node frontend, docker compose, and Kubernetes, as well as coding agents writing code for them.

## Scope

**In scope:**
- Command `env-twinread PATH`, with options `--json`, `--show-values`, `--libs LIST` (alias `--parsers LIST`), `--install-js`, `--suggest`, `--want NAME`, `--version`, and `-h`/`--help`. `PATH` may be omitted with `--install-js`.
- Five parsers, with fixed names and fixed order (referred to below as the "canonical order"): `python-dotenv`, `node`, `dotenv`, `compose`, `kubectl`.
- Output must include the version of each parser used in the run, because parser version changes can change the results.

**Out of scope (v1):**
- `bash source`: it executes file contents (backticks, `$(...)`), so it must never be used to read the file. The README must state why.
- `docker run --env-file`: requires an image to read the result. Observed behavior matches kubectl, preserving quotes verbatim; the README must mention this.
- MCP server, changing the user's file (`--suggest` only says what to write), and `.env.example` diffing (many existing tools already cover these).

## Package

- PyPI name `env-twinread`; import name `env_twinread`; command `env-twinread` (`[project.scripts] env-twinread = "env_twinread.cli:main"`).
- `src/` layout. The only runtime dependency is `python-dotenv>=1.0`; everything else uses only the standard library. Python `>=3.11`.
- Managed with uv: `uv run pytest` must work out of the box. Put pytest in `[dependency-groups] dev`. Commit `uv.lock`; set `[tool.uv] constraint-dependencies = ["python-dotenv==1.2.4"]`, because the acceptance values were measured with this version.
- Define the version number only in `pyproject.toml`. Read `__version__` with `importlib.metadata.version("env-twinread")`; do not hardcode it. When the package is imported from source without being installed, `__version__` is `unknown`.
- Files:
  - `src/env_twinread/parsers.py`: the five parsers, plus availability and version detection.
  - `src/env_twinread/compare.py`: grouping, difference kinds, line numbers, and report data structures.
  - `src/env_twinread/suggest.py`: `--suggest`: finding and verifying spellings, and their text output.
  - `src/env_twinread/cli.py`: argparse, text and JSON output, and exit codes.
  - `src/env_twinread/__init__.py`
- Pre-existing files (do not modify): `tests/fixtures/*.env` (measured samples), `tests/package.json` and `tests/package-lock.json` (pin npm dotenv to 18.0.10 for integration tests; install with `npm ci --prefix tests --ignore-scripts`).

## Parsers

Each parser returns a result whose `status` is one of three values:
- `ok`: includes `values: dict[str, str | None]` and `version`.
- `error`: the parser ran, but failed to read the file. Includes `error` (see "Error Message Redaction").
- `skipped`: the parser is not available in the environment. Includes `reason`, for example `node not found`.

Common rules:
- Always pass the file as an absolute path.
- Subprocess timeout is 30 seconds; a timeout counts as `error`.
- Subprocesses inherit the current environment variables, because python-dotenv and compose expand `${VAR}` using environment variables, which is the actual behavior being compared.
- Do not execute via a shell (`subprocess.run([...])`, never `shell=True`), and never source or execute the contents of `.env`.

| Name | How it reads | Version | When `skipped` |
|---|---|---|---|
| `python-dotenv` | `dotenv.dotenv_values(path)`, with default arguments. Values may be `None` (key only, no `=`). | `importlib.metadata.version("python-dotenv")` | Never |
| `node` | `node -e <script> <path>`: the script reads the file with `require("util").parseEnv(fs.readFileSync(p, "utf8"))` and outputs JSON. Node's `--env-file` uses the same parser. | `process.version` | `node` not found; or `util.parseEnv` does not exist (Node < 20.12), with reason `node <version> has no util.parseEnv` |
| `dotenv` | npm's dotenv, resolved from the project's own `node_modules`: `require.resolve("dotenv", {paths: [<file directory>, process.cwd(), <user cache>]})`, then call `parse(fs.readFileSync(p))`. The user cache is `$XDG_CACHE_HOME/env-twinread/node` (or `~/.cache/env-twinread/node`), filled by `--install-js`. | `version` in the resolved `dotenv/package.json` | `node` not found; or dotenv cannot be resolved, with reason `not installed (run env-twinread --install-js, or run from a project that has it)` |
| `compose` | Write a `compose.yaml` in a temporary directory: `services: {s: {image: scratch, env_file: <absolute path>}}`, run `docker compose -f <yaml> --project-directory <temp dir> config --format json`, and read `services.s.environment`. **Replace every `$$` in the output back to `$`**: compose escapes literal `$` as `$$`. Verified with a real container: `A=a$$b` is `a$b` inside the container. Does not require a Docker daemon. | `docker compose version --short` | `docker` not found, or `docker compose version` fails |
| `kubectl` | `kubectl create configmap x --from-env-file=<path> --dry-run=client -o json`, and read `data` (treat as `{}` if absent). Does not require a cluster. | `clientVersion.gitVersion` from `kubectl version --client -o json` | `kubectl` not found |

`--libs` (alias `--parsers`) takes a comma-separated list of names (exact spelling, no spaces) and runs only the specified parsers. Output is ordered in canonical order, not the order specified by the user. Any name not in these five exits with code 3.

### Error Message Redaction

Parser error messages may contain fragments of values. For example, a multiline value causes kubectl to report `"line2\"" is not a valid key name`. Therefore, **raw error messages are not printed by default**:
- For kubectl's `error: "<fragment>" is not a valid key name...`: the fragment is a Go `%q` string; unescape it with `ast.literal_eval`, then find the first line in the source file whose "part before `=` (or the whole line if there is no `=`, with trailing line endings stripped)" equals the fragment. Output `invalid key name at line N`; if no line matches, output only `invalid key name`.
- For kubectl's `cannot add key "<key>", another key by that name already exists`: output `duplicate key <key>`. Key names are not secrets and may be printed.
- All other errors output `failed (rerun with --show-values to see the message)`.
- When `--show-values` is passed, output the raw text of the first non-empty line of stderr (up to 300 characters).

## Comparison

Only compare parsers with `status == ok`.

1. **Key set**: the union of keys across all ok parsers.
2. **Value per key and parser**: three states—string, `None` (key with no value, only possible with python-dotenv), and undefined (the parser does not have this key).
3. **Grouping**: parsers with identical values are placed in the same group; undefined counts as a value. A single group means `equal`; otherwise `differ`.
4. **Group order**: larger groups come first; ties are broken by comparing each group's earliest member in canonical order, with the earlier one first. The first group is labeled `A`, followed by `B`, `C`, ...
5. **Difference kind**: group A has no difference kind (`null`). Each other group is compared against group A, checking the following rules **in order** and stopping at the first match. `a` is group A's value and `x` is this group's value:

| Kind | Condition | Description text (for text output) |
|---|---|---|
| `absent` | x is undefined | key not defined |
| `extra` | a is undefined | key defined only here |
| `no_value` | x is None | key has no value |
| `has_value` | a is None | has a value where others have none |
| `not_expanded` / `expanded` | the value with references (x / a) becomes the other value when its `$NAME` and `${...}` references (an unclosed `${` is plain text) are replaced by any text, and at least one of them is gone; backslash escapes are decoded on both sides first, and the other value may only contain references that appear in the first | ${VAR} not expanded / ${VAR} expanded |
| `cut_at_hash` | x is a prefix of a, and `a[len(x):].lstrip()` starts with `#`; or a is x wrapped in one pair of backticks followed by such a comment (`` `x`#note ``) | value stops at '#' |
| `comment_kept` | a is a prefix of x, and `x[len(a):].lstrip()` starts with `#`; or x is `a` wrapped in one pair of `"`, `'`, or backticks followed by such a comment (`"a#b" # note`); the text inside `"` also matches when it equals a after escapes are decoded (`"a\nb" # note`), and the text inside `'` when it equals a after only `\\` and `\'` are decoded; whitespace before x is ignored | text after ' #' kept in the value |
| `backticks` | one value is the other wrapped in one pair of backticks, ignoring whitespace around the wrapped one; the wrapped value may itself be quoted (`` `"x"` ``) | backticks handled differently |
| `quotes_kept` | ignoring whitespace around x, `len(x) >= 2`, x starts and ends with the same `"` or `'`, and either a does not start and end with the same quote and the two differ in more than backslash escapes (`\"x\"` and `"x"` are `backslashes`), or a is itself quoted and equals the text inside x's quotes, as is or after escapes are decoded (`"\"x\""`, `"'x'"`) | surrounding quotes kept in the value |
| `whitespace` | `x.strip() == a.strip()` | leading/trailing spaces differ |
| `line_endings` | replacing every CRLF with LF makes both equal | CRLF and LF line endings differ |
| `other` | one value is an opening `"`, `'`, or `` ` `` plus only the first line of the other, multiline value; a `$` on a later line is not a sign of expansion | different value |
| `not_expanded` | x contains `$` and a does not | ${VAR} not expanded |
| `expanded` | a contains `$` and x does not | ${VAR} expanded |
| `dollar_escape` | `x.replace("$$","$") == a` or `a.replace("$$","$") == x` | '$$' read differently |
| `backticks` | `x.strip("`") == a.strip("`")` | backticks handled differently |
| `backslashes` | removing all `\` makes both equal, optionally after decoding escapes such as `\n` and `\t` | backslash escapes handled differently |
| `other` | none of the above hold | different value |

6. **Line numbers**: First strip any leading BOM (`﻿`) from the file content, and strip any leading BOM from the key name as well, unless a line defines the key with the BOM (Node keeps the BOM and any indentation after it in the first key). Count actual 1-based line numbers by `\n`; skip continuation lines inside quoted multiline values, and find the first definition line matching the key name. `KEY: value` counts only when npm dotenv or compose is among the parsers that read the key; `KEY:value` and `KEY : value` count only when compose is, because npm dotenv needs the `:` right after the key and whitespace after it. A line with only `KEY` counts only when python-dotenv or kubectl is, and `KEY # note` only when python-dotenv is. If a key read by a parser is not in the index, first try definition lines whose key is written `KEY:...` (compose ends the key at `:` even when `=` follows), `'KEY'` (python-dotenv removes the quotes), or with a BOM before the key on any line (npm dotenv skips it as whitespace), each only when that parser is among those that read the key. Then apply the same rules to the lines skipped as continuation lines, because a parser that sees an unclosed quote on an earlier line may read them as definitions, and last fall back to looking up the raw line's prefix before `=` (or the whole line if there is no `=`), including continuation lines and segments after a standalone `\r`; if not found, use `null`. Scan each file only once to build the key-to-line-number index.
7. **Key order**: Sort by line number, with keys without a line number placed last; when line numbers are equal (or both absent), sort by the first parser in canonical order that has the key, and then by the key's position in that parser's output.

In text output, if `key.isprintable()` is false, print `repr(key)` instead. That way, a BOM that Node reads into a key name is displayed as `'﻿A'`.

## Exit Codes

| Code | Meaning |
|---|---|
| 0 | At least 2 parsers are ok, all keys match, and no parser returned an error |
| 1 | At least one key differs, or at least one parser returned an error (failing to read the file is itself a difference), and at least 2 parsers are ok |
| 2 | Fewer than 2 parsers are ok; comparison is not possible |
| 3 | File does not exist, is a directory, cannot be read, or invalid arguments (argparse errors must also exit with 3, not 2); python-dotenv is not installed; or `--install-js` failed; or `--want` names a parser that is unknown, not selected, or did not read the file (for kubectl: not even after the line changes `--suggest` lists), or is used without `--suggest` |

## Output

### Text (default)

```
env-twinread 0.2.1  tests/fixtures/hash.env
read by: python-dotenv 1.2.4, node v24.23.0, dotenv 18.0.10, compose 5.8.1, kubectl v1.36.1
skipped: none
failed: none

PASS  (line 1)  2 different readings
  A  python-dotenv, compose, kubectl
  B  node, dotenv  -- value stops at '#'

1 of 1 keys read differently.
```

- When non-empty, `skipped:` and `failed:` list items as `name (reason)` and `name (error)`, separated by commas.
- List only keys that differ. When all keys match, the final line is `All N keys read the same.` With fewer than 2 ok parsers, it is `Fewer than 2 parsers could read the file; nothing was compared.`
- With `--show-values`, append `  = <value>` to the end of each group's line: format strings with `repr()`, write `(no value)` for None, and write `(not defined)` for undefined.

### JSON (`--json`)

The report is printed on one line; it is wrapped here for reading. Example for a file `app.env` containing `export PASS=abc#123`, with npm dotenv not installed:

```json
{
  "tool": "env-twinread", "version": "0.2.1", "file": "app.env",
  "parsers": {
    "python-dotenv": {"status": "ok", "version": "1.2.4", "keys": 1},
    "node": {"status": "ok", "version": "v24.23.0", "keys": 1},
    "dotenv": {"status": "skipped", "reason": "not installed (run env-twinread --install-js, or run from a project that has it)"},
    "compose": {"status": "ok", "version": "5.8.1", "keys": 1},
    "kubectl": {"status": "error", "version": "v1.36.1", "error": "invalid key name at line 1"}
  },
  "libraries": [
    {"name": "python-dotenv", "status": "ok", "version": "1.2.4", "reason": null, "keys": 1},
    {"name": "node", "status": "ok", "version": "v24.23.0", "reason": null, "keys": 1},
    {"name": "dotenv", "status": "skipped", "version": null, "reason": "not installed (run env-twinread --install-js, or run from a project that has it)"},
    {"name": "compose", "status": "ok", "version": "5.8.1", "reason": null, "keys": 1},
    {"name": "kubectl", "status": "error", "version": "v1.36.1", "reason": null, "error": "invalid key name at line 1"}
  ],
  "keys": [
    {"key": "PASS", "line": 1, "groups": [
      {"label": "A", "parsers": ["python-dotenv", "compose"], "kind": null, "libraries": ["python-dotenv", "compose"], "kind_text": null},
      {"label": "B", "parsers": ["node"], "kind": "cut_at_hash", "libraries": ["node"], "kind_text": "value stops at '#'"}
    ]}
  ],
  "summary": {"keys": 1, "differ": 1, "exit_code": 1}
}
```

- Keys in `parsers` are ordered in canonical order and include all requested parsers.
- `keys` lists only keys that differ.
- With `--show-values`, each group includes an additional `value` field: strings as-is, None as `null`, and undefined as `{"undefined": true}`. **Without it, no values and no raw error messages may appear anywhere in the JSON.**

## Suggestions (`--suggest`)

Adds a section after the text report, or a top-level `suggestions` object in JSON. Without it, the output is unchanged. It never changes the exit code or the user's file.

1. **Parsers**: the selected parsers that read the file. kubectl also counts when it reads the file after the line changes in step 2. Others that failed are listed as not covered. With fewer than two, there is no suggestion.
2. **Line changes**, listed before any key, each with its line and reason. For kubectl: `export`, spaces around `=`, `:` instead of `=`, earlier duplicates of a key, names it does not accept, and quoted values that span lines. For Node: a BOM read into the first key. The parser must then read a temporary copy with these changes; if kubectl still cannot, it is not covered.
3. **Target value**: the value of `--want NAME` when given, otherwise of the largest group. When the largest group is tied or has no value, do not guess: list one option per group that has a value, and ask for `--want`. A key that spans lines has no kubectl reading, so kubectl does not count for it.
4. **Spellings**, in this order: `unquoted`, `single_quotes`, `double_quotes`, `double_quotes_escaped` (`\\`, `\"`, `\n`, `\r`). Use the first that every parser reads as the target. A value with a line break is never spelled over several lines when kubectl takes part. `export` is kept when kubectl does not take part.
5. **Verification** uses the real `parse()`. All open keys go into one temporary file per spelling, separated by comment lines that end a quote left open. Keys that a parser may read as the same key, such as `'K'` and `K`, go into separate files. If a parser rejects the file, it is split in halves. Then the complete file is read with all suggested lines in place, with and without the partial ones from step 6; a spelling that fails there is reported as `unverified`, not suggested. So is one that changes a key that is not rewritten: a key that all parsers read the same must keep its value in each of them, and a differing key must keep the reading chosen in step 3 (every reading, when it is tied). This is repeated without the failed ones until everything that is left passes. A timeout, a missing parser, or a different parser version stops the run without any suggestion.
6. **No spelling**: print `no spelling works for all of: ...` and the largest set of parsers that agree, with its spelling.
7. **Environment**: if the line or any reading contains `${...}`, or compose expanded a `$NAME`, or compose or kubectl may take a bare `KEY` from the environment, do not say `verified`; say that the result is not guaranteed.
8. **Values**: the same rule as the rest of the output. Only `--show-values` adds the line to paste (`replacement` in JSON). When the target differs from the text in the file, say which parser's reading to use. When the reading spans lines, name the lines to replace, up to and including the one with the closing quote. With `--suggest`, kubectl's `duplicate key <key>` names the key only when another parser reads that key: it can be a line of a multiline value.
9. **Temporary files**: directory mode 0700, files 0600, deleted after every read; the directory is removed on success, failure, Ctrl-C, SIGTERM and SIGHUP.

## Acceptance Criteria (Measured Values: python-dotenv 1.2.4, Node v24.23.0, npm dotenv 18.0.10, docker compose 5.8.1, kubectl v1.36.1, macOS, 2026-12-10)

### Values Read by Each Parser

`—` means undefined; `ERR` means reading the file failed.

| Sample | File content | python-dotenv | node | dotenv | compose | kubectl |
|---|---|---|---|---|---|---|
| hash | `PASS=abc#123` | `abc#123` | `abc` | `abc` | `abc#123` | `abc#123` |
| hash_sp | `A=abc #123` | `abc` | `abc` | `abc` | `abc` | `abc #123` |
| dq | `A="quoted"` | `quoted` | `quoted` | `quoted` | `quoted` | `"quoted"` |
| dq_esc | `A="a\nb"` | a + newline + b | same as left | same as left | same as left | `"a\nb"` (literal backslash-n, including quotes) |
| sq | `A='single $HOME'` | `single $HOME` | same as left | same as left | same as left | `'single $HOME'` |
| sq_esc | `A='a\nb'` | `a\nb` (literal) | same as left | same as left | same as left | `'a\nb'` |
| expand | `A=${TWINREAD_UNSET}/x` | `/x` | `${TWINREAD_UNSET}/x` | same as node | `/x` | same as node |
| backtick | ``A=`tick` `` | `` `tick` `` | `tick` | `tick` | `` `tick` `` | `` `tick` `` |
| trail | `A=value␠␠␠` | `value` | `value` | `value` | `value` | `value␠␠␠` |
| dollars | `A=a$$b` | `a$$b` | `a$$b` | `a$$b` | `a$b` | `a$$b` |
| inner_dq | `A="say \"hi\""` | `say "hi"` | `say \` | `say \"hi\"` | `say "hi"` | `"say \"hi\""` |
| noval | `NOVAL` newline `B=1` | NOVAL=None | — | — | — | NOVAL=`""` |
| colon | `A: b` | — | — | `b` | `b` | ERR |
| bom | BOM + `A=bom` | A=`bom` | key is `﻿A` | A=`bom` | A=`bom` | A=`bom` |
| export | `export A=1` | `1` | `1` | `1` | `1` | ERR (invalid key name at line 1) |
| dup | `A=first`, `A=second` | `second` | `second` | `second` | `second` | ERR (duplicate key A) |
| multiline | newline inside double quotes | line1 + newline + line2 | same as left | same as left | same as left | ERR (invalid key name at line 2) |
| spaced | `A = spaced` | `spaced` | same as left | same as left | same as left | ERR (invalid key name at line 1) |
| crlf | CRLF line endings | all match | | | | |
| empty | `A=` | all are `""` | | | | |

### Comparison Results and Exit Codes (When All Five Parsers Are Available)

| Sample | Differing keys: groups and difference kinds | Exit code |
|---|---|---:|
| hash | PASS: A = python-dotenv, compose, kubectl; node, dotenv = `cut_at_hash` | 1 |
| hash_sp | A: kubectl = `comment_kept` | 1 |
| dq, dq_esc, sq, sq_esc | A: kubectl = `quotes_kept` | 1 |
| expand | A: A = node, dotenv, kubectl; python-dotenv, compose = `expanded` | 1 |
| backtick | A: node, dotenv = `backticks` | 1 |
| trail | A: kubectl = `whitespace` | 1 |
| dollars | A: compose = `dollar_escape` | 1 |
| inner_dq | A: A = python-dotenv, compose; node = `other`; dotenv = `backslashes`; kubectl = `quotes_kept` | 1 |
| noval | NOVAL: A = node, dotenv, compose; python-dotenv = `extra`; kubectl = `extra` | 1 |
| colon | A: A = python-dotenv, node; dotenv, compose = `extra` (kubectl error) | 1 |
| bom | A: node = `absent`; `﻿A`: node = `extra` | 1 |
| export, dup, multiline, spaced | No differing keys, but kubectl error | 1 |
| crlf, empty | All match | 0 |
| demo | APP_NAME, SESSION_KEY: kubectl = `quotes_kept`; DATABASE_URL: node, dotenv = `cut_at_hash`; LOG_DIR: python-dotenv, compose = `expanded`; GREETING: same as inner_dq; API_TOKEN: kubectl = `whitespace`; REDIS_URL matches (6 of 7 keys differ) | 1 |

### Other Acceptance Criteria

- `secret.env` (`PASS=Zq9#topsecret`): without `--show-values`, neither `Zq9` nor `topsecret` may appear in text or JSON output. With it, both must appear in both outputs.
- `multiline.env`: without `--show-values`, `line2` must not appear in the output (it appears in kubectl's raw error message).
- `--parsers python-dotenv,node` on hash.env: runs only these two, exit code 1.
- `--parsers python-dotenv` on any file: exit code 2.
- `--parsers foo`: exit code 3. Nonexistent file: exit code 3.
- Set `PATH` to only the directory containing Python (so node, docker, and kubectl cannot be found): those three are skipped, leaving only python-dotenv, exit code 2, without crashing.

## Tests

- `tests/test_compare.py`: pure logic; uses hand-crafted parser results to test grouping, group order, every difference kind (at least one matching case and one non-matching case for each), line numbers, and key order. Does not spawn subprocesses.
- `tests/test_parsers.py`: integration tests checking each item in the acceptance tables above. When a parser is unavailable, skip that test with `pytest.skip` rather than failing. Expected values for node and dotenv are based on Node 24; when the major version of `node` is not 24, skip the expected-value tests for node and dotenv. npm dotenv must be resolved from `tests/node_modules`; skip if not found.
- `tests/test_cli.py`: exit codes, `--json` structure, `--parsers`, redaction rules (secret, multiline), and the cleared-`PATH` scenario.
- `tests/test_suggest.py`: `--suggest` and `--want`: verified spellings, ties, redaction, cleanup after errors, timeouts and signals, and batching.
- Every difference-kind rule must have tests; deliberately breaking any rule must make the tests fail.
