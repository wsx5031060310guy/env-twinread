# env-twinread

Your Python API, your Node app, docker compose and kubectl can all read the same `.env` file and get different values, without any of them raising an error.

`env-twinread` reads one `.env` file with each of these parsers and lists the keys they read differently:

| Name | What it runs |
|---|---|
| `python-dotenv` | `dotenv.dotenv_values()` (Flask and pydantic-settings load `.env` files through it) |
| `node` | Node's built-in parser: `util.parseEnv`, the same one behind `node --env-file` |
| `dotenv` | the `dotenv` npm package, taken from your project's own `node_modules` |
| `compose` | `docker compose config` with the file as an `env_file` |
| `kubectl` | `kubectl create configmap --from-env-file --dry-run=client` |

By default it never prints values, only key names and how the readings differ, so the output is safe to paste into an issue.

## Example

Use [`tests/fixtures/demo.env`](https://github.com/wsx5031060310guy/env-twinread/blob/main/tests/fixtures/demo.env). In a source checkout, run `cp tests/fixtures/demo.env demo.env`. If you installed from PyPI, create `demo.env` from the block below; the package does not include this example file.

```sh
# Settings shared by the API (Python), the web app (Node) and docker compose
APP_NAME="Acme Shop"
DATABASE_URL=postgres://app:s3cr#t@db:5432/shop
REDIS_URL=redis://cache:6379/0
SESSION_KEY='k3y$with$dollars'
LOG_DIR=${HOME}/logs
GREETING="say \"hi\""
API_TOKEN=tok_123   
```

`API_TOKEN` must end with exactly three spaces. Some editors remove trailing spaces on save; if that happens, the result changes from six differing keys to five.

To reproduce the five-parser output below, install npm dotenv in the directory containing `demo.env` first, or use `env-twinread --install-js` to install the pinned npm parser in your user cache:

```sh
npm install dotenv
```

Without it, `dotenv` appears under `skipped`, and the groups and number of readings change. The parser version numbers below reflect the example machine and may differ on yours.

```console
$ env-twinread demo.env
env-twinread 0.2.1  demo.env
read by: python-dotenv 1.2.4, node v24.23.0, dotenv 18.0.10, compose 5.8.1, kubectl v1.36.1
skipped: none
failed: none

APP_NAME  (line 2)  2 different readings
  A  python-dotenv, node, dotenv, compose
  B  kubectl  -- surrounding quotes kept in the value

DATABASE_URL  (line 3)  2 different readings
  A  python-dotenv, compose, kubectl
  B  node, dotenv  -- value stops at '#'

SESSION_KEY  (line 5)  2 different readings
  A  python-dotenv, node, dotenv, compose
  B  kubectl  -- surrounding quotes kept in the value

LOG_DIR  (line 6)  2 different readings
  A  node, dotenv, kubectl
  B  python-dotenv, compose  -- ${VAR} expanded

GREETING  (line 7)  4 different readings
  A  python-dotenv, compose
  B  node  -- different value
  C  dotenv  -- backslash escapes handled differently
  D  kubectl  -- surrounding quotes kept in the value

API_TOKEN  (line 8)  2 different readings
  A  python-dotenv, node, dotenv, compose
  B  kubectl  -- leading/trailing spaces differ

6 of 7 keys read differently.
```

Six of seven keys differ. The worst one is `DATABASE_URL`: the Python API connects with the password `s3cr#t`, while the Node app, reading the same line, gets `postgres://app:s3cr`. With `--show-values` you can see it on your own machine:

```console
$ env-twinread demo.env --parsers python-dotenv,node --show-values
...
DATABASE_URL  (line 3)  2 different readings
  A  python-dotenv  = 'postgres://app:s3cr#t@db:5432/shop'
  B  node  -- value stops at '#'  = 'postgres://app:s3cr'
...
```

The `...` lines abbreviate other key sections; the command also prints `LOG_DIR`, `GREETING`, and a summary. Expanded values such as `LOG_DIR` depend on your environment.

## Install

```sh
uvx env-twinread .env        # run once without installing
uv tool install env-twinread # or: pipx install env-twinread
# In a Python virtual environment, you can also run: pip install env-twinread
```

Python 3.11+. python-dotenv is installed with it. Run the `env-twinread` command after installation; `python -m env_twinread` is not supported. The other parsers are used when they are on your machine (`node` 20.12+, `docker compose`, `kubectl`; npm `dotenv` from the `node_modules` above the file, the current directory, or the optional user cache). Missing ones are listed under `skipped` and left out of the comparison. Neither a Docker daemon nor a Kubernetes cluster is needed.

## Usage

```
env-twinread PATH [--json] [--show-values] [--libs LIST | --parsers LIST] [--install-js]
                  [--suggest [--want NAME]]
env-twinread --install-js
env-twinread --version
env-twinread --help
```

- `--libs LIST`: compare only the parsers your project uses. `LIST` is one or more of `python-dotenv,node,dotenv,compose,kubectl`, in lowercase and separated by commas without spaces. The default is all five. The report always uses this order. `--parsers LIST` is an alias; if both are given, the last one wins.
- `--json`: machine-readable report, with the same no-values rule.
- `--show-values`: also print the values and the parsers' raw error messages. Use it locally; don't paste the output anywhere.
- `--suggest`: for each differing key, find a spelling the parsers all read the same. See [Fixing what it finds](#fixing-what-it-finds).
- `--want NAME`: with `--suggest`, use the value this parser reads as the right one, for every differing key. `NAME` must be one of the parsers being compared, and it must have read the file; otherwise the exit code is 3. kubectl also counts if it can read the file after the line changes that `--suggest` lists.
- `--install-js`: install the pinned npm `dotenv` parser into `$XDG_CACHE_HOME/env-twinread/node` (or `~/.cache/env-twinread/node`). With `PATH`, compare after installation. The file's nearby `node_modules` and the current project's `node_modules` take precedence over the cache. Installation output goes to stderr; installation failures return exit code 3.
- `--version`: print `env-twinread` and its installed version.
- `-h`, `--help`: print the options and exit codes.

When comparing, `PATH` must name a file; reading `.env` content from standard input is not supported.

Unknown options print usage; invalid parser names print the value and the known names without usage. Missing files and directories report the path and cause.

In `--json` output, `parsers` remains the named object. The added `libraries` array contains `name`, `status`, `version`, and `reason` for every selected parser (unused fields are `null`), plus `keys` or `error` when relevant. Each difference group now includes `libraries` alongside `parsers`, and `kind_text` alongside `kind`. JSON remains one line and does not print values unless `--show-values` is set.

| Exit code | Meaning |
|---:|---|
| 0 | At least two parsers ran and read every key the same way |
| 1 | At least two parsers read the file, and some keys differ or another parser could not read the file at all |
| 2 | Fewer than two parsers could read the file (the others were skipped or failed), so nothing was compared |
| 3 | File not found, unreadable, bad arguments, missing required Python dependency, or `--install-js` failure |

If a parser appears under `failed` and at least two others read the file, the exit code is 1 even when those agree and the summary says `All N keys read the same.` If fewer than two read it, the exit code is 2. Select only the parsers your project uses with `--parsers`. On malformed input, python-dotenv can also write a diagnostic to stderr, including in `--json` mode.

Results can depend on your shell environment: for a line without `=`, compose and kubectl may read a variable of the same name from the environment; `${HOME}` and similar references expand according to the machine running the command.

## What the differences mean

Group `A` is the largest group of parsers that agree. Every other group says how it differs from `A`. The text report prints a description such as `value stops at '#'`; `--json` gives the `kind` below and the same description as `kind_text`:

| kind | Example |
|---|---|
| `cut_at_hash` | `PASS=abc#123`: Node and npm dotenv read `abc` |
| `comment_kept` | `A=abc #123`: kubectl keeps ` #123` |
| `quotes_kept` | `A="quoted"`: kubectl keeps the quotes (so does `docker run --env-file`) |
| `expanded` / `not_expanded` | `A=${HOME}/x`: python-dotenv and compose expand it, the others don't |
| `whitespace` | trailing spaces: kubectl keeps them |
| `line_endings` | a quoted value that spans lines in a CRLF file: compose keeps the CR characters |
| `dollar_escape` | `A=a$$b`: compose reads `a$b` |
| `backticks` | ``A=`tick` ``: Node and npm dotenv drop the backticks |
| `backslashes` | `A="say \"hi\""`: npm dotenv keeps the backslashes |
| `absent` / `extra` | a key only some parsers define, e.g. `KEY` with no `=`, `A: b`, or a BOM that Node reads into the first key name |
| `no_value` / `has_value` | python-dotenv reads `KEY` (no `=`) as "no value" |
| `other` | anything else, e.g. Node reads `say \` from the `GREETING` line above |

kubectl rejects the whole file when it contains `export`, a duplicate key, `KEY = value` with spaces, or a quoted value spanning lines. That shows up under `failed`. Invalid key names include the line number when it can be found; duplicate keys are reported by key name without a line number (for example, `duplicate key A`).

Some values have no spelling that satisfies all five parsers. Quoting `PASS="abc#123"` fixes Node and npm dotenv, but then kubectl keeps the quotes. Decide which parsers your project actually uses, pass them with `--libs`, and let `--suggest` find a spelling they all read the same.

## Fixing what it finds

`--suggest` tells you how to write each differing key. It is not in 0.2.1; until the next release is on PyPI, install from the main branch: `pip install git+https://github.com/wsx5031060310guy/env-twinread`.

With the `demo.env` above, `env-twinread demo.env --suggest` prints the same report, followed by:

```console
Suggestions (your file was not changed):
APP_NAME  (line 2)  write only the value, without quotes, comments or extra spaces  -- verified with python-dotenv, node, dotenv, compose, kubectl
DATABASE_URL  (line 3)  no spelling works for all of: python-dotenv, node, dotenv, compose, kubectl
  at most: python-dotenv, node, dotenv, compose  -- wrap the value in single quotes
SESSION_KEY  (line 5)  no spelling works for all of: python-dotenv, node, dotenv, compose, kubectl
  at most: python-dotenv, node, dotenv, kubectl  -- write only the value, without quotes, comments or extra spaces
LOG_DIR  (line 6)  no spelling works for all of: python-dotenv, node, dotenv, compose, kubectl
  at most: node, dotenv, kubectl  -- write only the value, without quotes, comments or extra spaces
  not guaranteed: the value depends on environment variables (such as ${VAR}), so the result can change
GREETING  (line 7)  write only the value, without quotes, comments or extra spaces (use the value as python-dotenv reads it now; the file spells it differently)  -- verified with python-dotenv, node, dotenv, compose, kubectl
API_TOKEN  (line 8)  write only the value, without quotes, comments or extra spaces  -- verified with python-dotenv, node, dotenv, compose, kubectl
```

This example exits **1**: `--suggest` never changes the exit code, and env-twinread never changes your file. Leave out the parsers you don't use and more keys can be fixed: without kubectl, `DATABASE_URL` gets a verified spelling and `SESSION_KEY` no longer differs.

- The value to keep is the one most parsers read now (group `A`). That can be the wrong one: for `PASS=abc#123`, Node and npm dotenv together outvote python-dotenv with `abc`. Check group `A`, and use `--want NAME` to follow another parser.
- If no reading has the most parsers, or most parsers read no value, nothing is guessed. You get one option per reading and choose with `--want`. With only two parsers every difference is a tie:

  ```console
  $ env-twinread app.env --libs python-dotenv,node --suggest
  ...
  PASS  (line 1)  no reading has the most parsers; choose the right one with --want
    --want python-dotenv: wrap the value in single quotes  -- verified with python-dotenv, node
    --want node: write only the value, without quotes, comments or extra spaces (use the value as node reads it now; the file spells it differently)  -- verified with python-dotenv, node
  ```

- Four spellings are tried, simplest first: no quotes, single quotes, double quotes, and double quotes with escapes. `verified with` means the real parsers read the value back from a temporary file, and again from a copy of your whole file with the suggested lines in place, where the keys that all parsers read the same must keep their values. If the value spans lines, the text says which lines to replace. "No spelling works" means none of these four does. Backtick quotes are not tried: only Node and npm dotenv accept them, and a shell that sources the file would run the contents.
- Values with a reference such as `${VAR}` are never guaranteed, because the result changes with the environment.
- If kubectl rejects the file (`export`, duplicate keys, spaces around `=`, values that span lines), or Node reads a BOM into the first key, the lines to change are listed first. The spellings below them assume those changes.
- Values are not printed. Add `--show-values` to get the whole line, ready to paste; use it locally, like all `--show-values` output.
- The temporary files contain your values. They are readable only by you and are removed when the run ends, also after an error, a timeout, Ctrl-C or SIGTERM. Only a forced kill (`kill -9`) or a crash of the machine can leave one behind.

With `--json`, the report has one more field, `suggestions`:

| Field | Content |
|---|---|
| `status` | `ok`, `nothing_to_change`, `not_compared` (fewer than two parsers) or `failed` (nothing could be verified); the last two have a `reason` |
| `parsers`, `want` | the parsers every spelling has to satisfy, and the `--want` name or `null` |
| `file_changes` | lines to change first: `line`, `end_line`, `reason`, and the `parsers` that need it |
| `not_covered` | parsers that could not read the file, with the reason |
| `keys` | `key`, `line` and `status` for each differing key |

A key's `status` is `verified` or `depends_on_environment` (both with `spelling`, `text` and `parsers`), `no_spelling` (with the `best` partial one), `choose` (with `options`, one per `--want` name), `no_value` (the `--want` parser reads none), `unverified` (works alone, but fails in this file or changes another key there), `bad_key` (kubectl does not accept the name) or `no_line` (its line was not found). `replacement`, the line to paste, is there only with `--show-values`.

## Limits

- Results depend on parser versions; the report lists them. The tests pin python-dotenv 1.2.4, Node 24, npm dotenv 18.0.10.
- `bash`'s `set -a; source .env` is deliberately not run: it executes backticks and `$(...)` in the file.
- `docker run --env-file` is not run because it needs an image; in our tests it reads quotes like kubectl does.

## For coding agents

[`skills/env-twinread/SKILL.md`](https://github.com/wsx5031060310guy/env-twinread/blob/main/skills/env-twinread/SKILL.md) is an agent skill telling an agent when to run `env-twinread`, how to read the report and which fix to apply for each kind of difference.

Sister tool: [csv-twinread](https://github.com/wsx5031060310guy/csv-twinread) compares how pandas and DuckDB read the same CSV.

## Development

Use Python 3.11 or newer and pip 25.1 or newer to install the development dependency group from `pyproject.toml`:

```sh
python -m pip install -e . --group dev
```

To run tests with the npm dotenv parser, install its pinned dependency first:

```sh
npm ci --prefix tests --ignore-scripts
python -m pytest
# Run only the generated large-file CLI and output-format regressions:
python -m pytest tests/test_cli_large_pipeline.py
```

Build a source distribution with `python -m build`; the development group includes `build`.

## License

MIT
