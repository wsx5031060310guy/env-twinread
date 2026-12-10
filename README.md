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

[`tests/fixtures/demo.env`](https://github.com/wsx5031060310guy/env-twinread/blob/main/tests/fixtures/demo.env):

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

(`API_TOKEN` ends with three spaces.)

```console
$ env-twinread demo.env
env-twinread 0.1.0  demo.env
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
```

## Install

```sh
uvx env-twinread .env        # run once without installing
uv tool install env-twinread # or: pipx install env-twinread
```

Python 3.11+. python-dotenv is installed with it. The other parsers are used when they are on your machine (`node` 20.12+, `docker compose`, `kubectl`; npm `dotenv` from the `node_modules` above the file or the current directory). Missing ones are listed under `skipped` and left out of the comparison. Neither a Docker daemon nor a Kubernetes cluster is needed.

## Usage

```
env-twinread FILE [--json] [--show-values] [--parsers python-dotenv,node,dotenv,compose,kubectl]
```

- `--parsers`: compare only the tools your project uses.
- `--json`: machine-readable report, with the same no-values rule.
- `--show-values`: also print the values and the parsers' raw error messages. Use it locally; don't paste the output anywhere.

| Exit code | Meaning |
|---:|---|
| 0 | At least two parsers ran and read every key the same way |
| 1 | Some keys differ, or a parser could not read the file at all |
| 2 | Fewer than two parsers could run, so nothing was compared |
| 3 | File not found or bad arguments |

## What the differences mean

Group `A` is the largest group of parsers that agree. Every other group says how it differs from `A`:

| kind | Example |
|---|---|
| `cut_at_hash` | `PASS=abc#123`: Node and npm dotenv read `abc` |
| `comment_kept` | `A=abc #123`: kubectl keeps ` #123` |
| `quotes_kept` | `A="quoted"`: kubectl keeps the quotes (so does `docker run --env-file`) |
| `expanded` / `not_expanded` | `A=${HOME}/x`: python-dotenv and compose expand it, the others don't |
| `whitespace` | trailing spaces: kubectl keeps them |
| `dollar_escape` | `A=a$$b`: compose reads `a$b` |
| `backticks` | ``A=`tick` ``: Node and npm dotenv drop the backticks |
| `backslashes` | `A="say \"hi\""`: npm dotenv keeps the backslashes |
| `absent` / `extra` | a key only some parsers define, e.g. `KEY` with no `=`, `A: b`, or a BOM that Node reads into the first key name |
| `no_value` / `has_value` | python-dotenv reads `KEY` (no `=`) as "no value" |
| `other` | anything else, e.g. Node reads `say \` from the `GREETING` line above |

kubectl rejects the whole file when it contains `export`, a duplicate key, `KEY = value` with spaces, or a quoted value spanning lines. That shows up under `failed`, with the line number.

No single spelling satisfies all five parsers. Quoting `PASS="abc#123"` fixes Node and npm dotenv, but then kubectl keeps the quotes. Decide which parsers your project actually uses, pass them with `--parsers`, and fix the file until they agree.

## Limits

- Results depend on parser versions; the report lists them. The tests pin python-dotenv 1.2.4, Node 24, npm dotenv 18.0.10.
- `bash`'s `set -a; source .env` is deliberately not run: it executes backticks and `$(...)` in the file.
- `docker run --env-file` is not run because it needs an image; in our tests it reads quotes like kubectl does.

## For coding agents

[`skills/env-twinread/SKILL.md`](https://github.com/wsx5031060310guy/env-twinread/blob/main/skills/env-twinread/SKILL.md) is an agent skill telling an agent when to run `env-twinread`, how to read the report and which fix to apply for each kind of difference.

Sister tool: [csv-twinread](https://github.com/wsx5031060310guy/csv-twinread) compares how pandas and DuckDB read the same CSV.

## License

MIT
