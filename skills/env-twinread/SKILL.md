---
name: env-twinread
description: Use when one .env file is read by more than one tool (python-dotenv, Node's --env-file, the dotenv npm package, docker compose env_file, kubectl --from-env-file), when a password, URL or token from .env works in one service but not in another, or before switching a project from the dotenv package to Node's built-in --env-file. Runs env-twinread to list the keys those tools read differently, without printing any value.
---

# env-twinread

The same `.env` line can give each tool a different value, and none of them raises an error. Measured on 2026-12-10:
- `DATABASE_URL=postgres://app:s3cr#t@db/shop`: Node and npm dotenv stop at `#` and read `postgres://app:s3cr`. Python and compose read the whole URL.
- `APP_NAME="Acme Shop"`: kubectl (and `docker run --env-file`) keep the quotes as part of the value.
- `LOG_DIR=${HOME}/logs`: python-dotenv and compose expand `${HOME}`; Node, npm dotenv and kubectl keep it as text.

`env-twinread` reads the file with every parser it finds installed and reports each key they disagree on. It never prints values unless you pass `--show-values`.

## When to run it

- The file is shared between services written in different languages, or between an app and docker compose / Kubernetes.
- A secret works locally but fails in a container, or the reverse.
- Before replacing `require("dotenv").config()` with `node --env-file`.

## Steps

1. Run it on the real file, from the project directory (so it finds the project's own npm `dotenv`):

   ```sh
   env-twinread .env --json
   ```

   If `env-twinread` is not installed, run `uvx env-twinread .env --json`.

   Pass `--parsers python-dotenv,compose` to compare only the tools this project actually uses. Parsers that are not installed are listed under `skipped`; say so in your report instead of treating them as agreeing.

2. Read the exit code:

   | Code | Meaning |
   |---|---|
   | 0 | At least two parsers ran and read every key the same way. |
   | 1 | At least two parsers read the file, and some keys differ or another parser could not read the file at all (see `parsers.<name>.status` in JSON). |
   | 2 | Fewer than two parsers could read the file (the others were skipped or failed), so nothing was compared. |
   | 3 | File not found or unreadable, bad arguments, missing python-dotenv, or `--install-js` failure. |

3. In JSON, `keys[].groups` shows which parsers agree for each key. Group `A` is the largest; every other group has a `kind` that says how it differs from `A`. Skipped parsers appear in `parsers` with `status` `skipped` and a `reason`, failed ones with `status` `error` and an `error`; `skipped` and `failed` are headings in the text report, not top-level JSON fields.

4. Ask for verified spellings, limited to the parsers this project uses:

   ```sh
   env-twinread .env --libs python-dotenv,node --suggest
   ```

   `--suggest` needs a version newer than 0.2.1. If the option is unknown, use the table below.

   - Apply `Change these lines first`, then the spelling given for each key. Only `verified with ...` was checked with the real parsers.
   - Without `--want`, it keeps the value most parsers read. Check that this is the right one: Node and npm dotenv can outvote Python with a value cut at `#`. On a tie it asks for `--want NAME`; if you don't know which reading is right, ask the user.
   - `no spelling works for all of` means the file cannot serve all of them: give one tool its own file, or change the value.
   - Run again after the edit; exit code 0 means they agree.

   What each kind means, and the usual fix:

   | kind | What happened | Fix |
   |---|---|---|
   | `cut_at_hash` | The value stops at `#` | Quote the value: `PASS="abc#123"` |
   | `comment_kept` | Text after ` #` became part of the value | Move the comment to its own line |
   | `quotes_kept` | Quotes became part of the value (kubectl, `docker run`) | Remove the quotes if the value has no spaces, `#` or `$`; otherwise give kubectl / docker run a separate unquoted file |
   | `expanded` / `not_expanded` | Only some parsers expand `${VAR}` | Write the final value, or expand it in code |
   | `whitespace` | Trailing spaces were kept | Delete them |
   | `line_endings` | CR characters were kept inside a multiline value | Save the file with LF line endings |
   | `backslashes`, `backticks`, `dollar_escape` | Escape rules differ | Avoid `\"`, backticks and `$$` in shared files |
   | `absent` / `extra` | Some parsers skip the line or key | Use plain `KEY=value` lines; no `export`, `:` or duplicate keys if kubectl reads the file |

   Some values have no spelling that satisfies every parser: quoting fixes Node and npm dotenv but kubectl then keeps the quotes. Choose the fix for the parsers this project uses.

5. Use `--show-values` (with `--suggest` it prints the whole line to paste) only on your own machine, when you need to see the actual strings. Never paste its output into an issue, PR or chat.

## Report to the user

For each differing key, list the key, its line, which parsers read it differently and the `kind`, plus the fix you applied or recommend. Do not include values. Include the parser versions from `parsers`, because results change between versions.

Exit code 0 only means the parsers that ran agree. It does not mean the values are correct, and skipped parsers were not checked.
