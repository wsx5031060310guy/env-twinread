# env-twinread 第一版規格（2026-12-10）

## 一句話

把同一份 `.env` 交給 Python、Node、docker compose、kubectl 實際在用的解析器各讀一次，列出哪些鍵讀出的值不同，並說明差在哪（例如「值在 `#` 處被截斷」「引號被當成值的一部分」）。**預設不印出任何值**，因為 `.env` 通常放密碼。

使用者：同一份 `.env` 同時給 Python 後端、Node 前端、docker compose、Kubernetes 使用的團隊，以及替他們寫程式的 coding agent。

## 範圍

**做：**
- 指令 `env-twinread FILE`，選項 `--json`、`--show-values`、`--parsers LIST`。
- 五個解析器，名稱固定、順序固定（下文稱「標準順序」）：`python-dotenv`、`node`、`dotenv`、`compose`、`kubectl`。
- 輸出要寫上當次各解析器的版本，因為解析器改版就可能改變結果。

**不做（第一版）：**
- `bash source`：它會執行檔案內容（反引號、`$(...)`），所以絕對不能拿來讀檔。README 要寫明原因。
- `docker run --env-file`：需要映像檔才能讀到結果。實測行為和 kubectl 一樣，引號會原樣保留；README 要提這點。
- MCP server、自動修正、`.env.example` 比對（已有很多同類工具在做）。

## 套件

- PyPI 名稱 `env-twinread`；匯入名稱 `env_twinread`；指令 `env-twinread`（`[project.scripts] env-twinread = "env_twinread.cli:main"`）。
- `src/` 版面。執行期相依只有 `python-dotenv>=1.0`，其餘只用標準函式庫。Python `>=3.11`。
- 用 uv 管理：`uv run pytest` 要能直接跑。pytest 放在 `[dependency-groups] dev`。`uv.lock` 要 commit；`[tool.uv] constraint-dependencies = ["python-dotenv==1.2.4"]`，因為驗收值是用這個版本實測的。
- 版本號只寫在 `pyproject.toml`（`0.1.0`）。`__version__` 用 `importlib.metadata.version("env-twinread")` 讀，不要寫死。
- 檔案：
  - `src/env_twinread/parsers.py`：五個解析器，以及可用性和版本偵測。
  - `src/env_twinread/compare.py`：分組、差異類型、行號、報告資料結構。
  - `src/env_twinread/cli.py`：argparse、文字與 JSON 輸出、結束碼。
  - `src/env_twinread/__init__.py`
- 已備好的檔案（不要改）：`tests/fixtures/*.env`（實測樣本）、`tests/package.json` 與 `tests/package-lock.json`（把整合測試用的 npm dotenv 固定在 18.0.10；執行 `npm ci --prefix tests --ignore-scripts` 安裝）。

## 解析器

每個解析器回傳一個結果，`status` 是以下三種之一：
- `ok`：附 `values: dict[str, str | None]` 和 `version`。
- `error`：解析器執行了，但讀檔失敗。附 `error`（見「錯誤訊息遮蔽」）。
- `skipped`：環境裡沒有這個解析器。附 `reason`，例如 `node not found`。

共同規則：
- 檔案一律用絕對路徑傳入。
- 子行程逾時 30 秒，逾時算 `error`。
- 子行程沿用目前的環境變數，因為 python-dotenv 和 compose 會用環境變數展開 `${VAR}`，這正是要比對的實際行為。
- 不得用 shell 執行（`subprocess.run([...])`，不要 `shell=True`），也不得 source 或執行 `.env` 的內容。

| 名稱 | 怎麼讀 | 版本 | 什麼時候算 skipped |
|---|---|---|---|
| `python-dotenv` | `dotenv.dotenv_values(path)`，用預設參數。值可能是 `None`（只有鍵、沒有 `=`）。 | `importlib.metadata.version("python-dotenv")` | 不會 |
| `node` | `node -e <腳本> <path>`：腳本用 `require("util").parseEnv(fs.readFileSync(p, "utf8"))` 讀檔，輸出 JSON。Node 的 `--env-file` 用的是同一套解析器。 | `process.version` | 找不到 `node`；或 `util.parseEnv` 不存在（Node < 20.12），reason 寫 `node <版本> has no util.parseEnv` |
| `dotenv` | npm 的 dotenv，從專案自己的 `node_modules` 找：`require.resolve("dotenv", {paths: [檔案所在資料夾, process.cwd()]})`，再呼叫 `parse(fs.readFileSync(p))`。 | 解析到的 `dotenv/package.json` 裡的 `version` | 找不到 `node`；或解析不到 dotenv，reason 寫 `dotenv not installed near the file` |
| `compose` | 在暫存資料夾寫一個 `compose.yaml`：`services: {s: {image: scratch, env_file: <絕對路徑>}}`，執行 `docker compose -f <yaml> --project-directory <暫存資料夾> config --format json`，取 `services.s.environment`。**輸出裡每個 `$$` 都要換回 `$`**：compose 會把字面上的 `$` 轉義成 `$$`。已用真的容器驗證，`A=a$$b` 在容器裡是 `a$b`。不需要 Docker daemon。 | `docker compose version --short` | 找不到 `docker`，或 `docker compose version` 失敗 |
| `kubectl` | `kubectl create configmap x --from-env-file=<path> --dry-run=client -o json`，取 `data`（沒有就當成 `{}`）。不需要叢集。 | `kubectl version --client -o json` 的 `clientVersion.gitVersion` | 找不到 `kubectl` |

`--parsers` 用逗號分隔名稱，只跑指定的解析器。輸出照標準順序排列，不照使用者寫的順序。名稱不在這五個裡面就結束碼 3。

### 錯誤訊息遮蔽

解析器的錯誤訊息可能含有值的片段。例如多行值會讓 kubectl 回報 `"line2\"" is not a valid key name`。所以**預設不輸出原始錯誤訊息**：
- kubectl 的 `error: "<片段>" is not a valid key name...`：片段是 Go 的 `%q` 字串，先用 `ast.literal_eval` 還原，再到原始檔裡找第一個「`=` 前面的部分（沒有 `=` 就是整行，去掉行尾換行）」等於片段的行。輸出 `invalid key name at line N`；找不到行就只輸出 `invalid key name`。
- kubectl 的 `cannot add key "<鍵>", another key by that name already exists`：輸出 `duplicate key <鍵>`。鍵名不是秘密，可以印。
- 其他錯誤一律輸出 `failed (rerun with --show-values to see the message)`。
- 加 `--show-values` 時，輸出 stderr 第一個非空行的原文（最多 300 字）。

## 比對

只比 `status == ok` 的解析器。

1. **鍵集合**：所有 ok 解析器的鍵取聯集。
2. **每個鍵、每個解析器的值**：三種狀態——字串、`None`（有鍵沒值，只有 python-dotenv 會有）、未定義（該解析器沒有這個鍵）。
3. **分組**：值完全相同的解析器分成一組，未定義也算一種值。只有一組就是 `equal`，否則是 `differ`。
4. **組的順序**：成員多的在前；一樣多時，比較各組在標準順序裡最前面的成員，較前的排前面。第一組叫 `A`，之後依序是 `B`、`C`……
5. **差異類型**：A 組沒有差異類型（`null`）。其他組各自跟 A 組比，**依序**檢查以下規則，第一條成立就停。`a` 是 A 組的值，`x` 是這組的值：

| 類型 | 條件 | 說明文字（文字輸出用） |
|---|---|---|
| `absent` | x 未定義 | key not defined |
| `extra` | a 未定義 | key defined only here |
| `no_value` | x 是 None | key has no value |
| `has_value` | a 是 None | has a value where others have none |
| `quotes_kept` | `len(x) >= 2`、x 頭尾是同一個 `"` 或 `'`，而且 a 不是頭尾都是同一個引號 | surrounding quotes kept in the value |
| `cut_at_hash` | x 是 a 的前綴，而且 `a[len(x):].lstrip()` 以 `#` 開頭 | value stops at '#' |
| `comment_kept` | a 是 x 的前綴，而且 `x[len(a):].lstrip()` 以 `#` 開頭 | text after ' #' kept in the value |
| `whitespace` | `x.strip() == a.strip()` | leading/trailing spaces differ |
| `not_expanded` | x 含 `$`、a 不含 | ${VAR} not expanded |
| `expanded` | a 含 `$`、x 不含 | ${VAR} expanded |
| `dollar_escape` | `x.replace("$$","$") == a` 或 `a.replace("$$","$") == x` | '$$' read differently |
| `backticks` | `x.strip("`") == a.strip("`")` | backticks handled differently |
| `backslashes` | 去掉所有 `\` 後兩者相等 | backslash escapes handled differently |
| `other` | 以上都不成立 | different value |

6. **行號**：先把檔案內容開頭的 BOM（`﻿`）去掉，鍵名開頭的 BOM 也去掉。依 `\n` 計算實際行號，從 1 開始；略過引號跨行值內的續行，找第一個符合鍵名的定義行。若解析器讀到的鍵不在索引中，就依原始行的 `=` 前片段（沒有 `=` 則取整行）補查，包含續行與單獨 `\r` 後的片段；找不到就是 `null`。同一份檔案只掃描一次以建立鍵到行號的索引。
7. **鍵的順序**：依行號排序，沒有行號的排最後；行號相同（或都沒有）時，依「標準順序裡第一個有這個鍵的解析器、該解析器輸出中的順序」排序。

鍵名在文字輸出時，如果 `key.isprintable()` 為假，就改印 `repr(key)`。這樣 Node 讀進鍵名的 BOM 會顯示成 `'﻿A'`。

## 結束碼

| 碼 | 意思 |
|---|---|
| 0 | 至少 2 個解析器 ok，所有鍵一致，而且沒有任何解析器 error |
| 1 | 有鍵不一致，或有解析器 error（無法讀這份檔案本身就是一種差異），而且至少 2 個解析器 ok |
| 2 | ok 的解析器少於 2 個，無法比對 |
| 3 | 檔案不存在、不是檔案、無法讀取，或參數錯誤（argparse 的錯誤也要回 3，不是 2） |

## 輸出

### 文字（預設）

```
env-twinread 0.1.0  tests/fixtures/hash.env
read by: python-dotenv 1.2.4, node v24.23.0, dotenv 18.0.10, compose 5.8.1, kubectl v1.36.1
skipped: none
failed: none

PASS  (line 1)  2 different readings
  A  python-dotenv, compose, kubectl
  B  node, dotenv  -- value stops at '#'

1 of 1 keys read differently.
```

- `skipped:` 和 `failed:` 在有項目時寫成 `名稱 (reason)`、`名稱 (error)`，用逗號分隔。
- 只列出不一致的鍵。全部一致時最後一行是 `All N keys read the same.`
- 加 `--show-values` 時，每組那一行最後加上 `  = <值>`：字串用 `repr()`，None 寫 `(no value)`，未定義寫 `(not defined)`。

### JSON（`--json`）

```json
{
  "tool": "env-twinread", "version": "0.1.0", "file": "<使用者給的路徑>",
  "parsers": {
    "python-dotenv": {"status": "ok", "version": "1.2.4", "keys": 1},
    "kubectl": {"status": "error", "version": "v1.36.1", "error": "invalid key name at line 1"},
    "dotenv": {"status": "skipped", "reason": "dotenv not installed near the file"}
  },
  "keys": [
    {"key": "PASS", "line": 1, "groups": [
      {"label": "A", "parsers": ["python-dotenv", "compose", "kubectl"], "kind": null},
      {"label": "B", "parsers": ["node", "dotenv"], "kind": "cut_at_hash"}
    ]}
  ],
  "summary": {"keys": 1, "differ": 1, "exit_code": 1}
}
```

- `parsers` 的鍵依標準順序排列，包含所有被要求的解析器。
- `keys` 只列不一致的鍵。
- 加 `--show-values` 時，每組多一個 `value` 欄位：字串照原樣、None 寫成 `null`、未定義寫成 `{"undefined": true}`。**沒加時，JSON 裡不得出現任何值，也不得出現原始錯誤訊息。**

## 驗收（實測值：python-dotenv 1.2.4、Node v24.23.0、npm dotenv 18.0.10、docker compose 5.8.1、kubectl v1.36.1，macOS，2026-12-10）

### 各解析器讀出的值

`—` 代表未定義，`ERR` 代表讀檔失敗。

| 樣本 | 檔案內容 | python-dotenv | node | dotenv | compose | kubectl |
|---|---|---|---|---|---|---|
| hash | `PASS=abc#123` | `abc#123` | `abc` | `abc` | `abc#123` | `abc#123` |
| hash_sp | `A=abc #123` | `abc` | `abc` | `abc` | `abc` | `abc #123` |
| dq | `A="quoted"` | `quoted` | `quoted` | `quoted` | `quoted` | `"quoted"` |
| dq_esc | `A="a\nb"` | a＋換行＋b | 同左 | 同左 | 同左 | `"a\nb"`（字面上的反斜線 n，含引號） |
| sq | `A='single $HOME'` | `single $HOME` | 同左 | 同左 | 同左 | `'single $HOME'` |
| sq_esc | `A='a\nb'` | `a\nb`（字面） | 同左 | 同左 | 同左 | `'a\nb'` |
| expand | `A=${TWINREAD_UNSET}/x` | `/x` | `${TWINREAD_UNSET}/x` | 同 node | `/x` | 同 node |
| backtick | ``A=`tick` `` | `` `tick` `` | `tick` | `tick` | `` `tick` `` | `` `tick` `` |
| trail | `A=value␠␠␠` | `value` | `value` | `value` | `value` | `value␠␠␠` |
| dollars | `A=a$$b` | `a$$b` | `a$$b` | `a$$b` | `a$b` | `a$$b` |
| inner_dq | `A="say \"hi\""` | `say "hi"` | `say \` | `say \"hi\"` | `say "hi"` | `"say \"hi\""` |
| noval | `NOVAL` 換行 `B=1` | NOVAL=None | — | — | — | NOVAL=`""` |
| colon | `A: b` | — | — | `b` | `b` | ERR |
| bom | BOM＋`A=bom` | A=`bom` | 鍵是 `﻿A` | A=`bom` | A=`bom` | A=`bom` |
| export | `export A=1` | `1` | `1` | `1` | `1` | ERR（invalid key name at line 1） |
| dup | `A=first`、`A=second` | `second` | `second` | `second` | `second` | ERR（duplicate key A） |
| multiline | 雙引號內換行 | line1＋換行＋line2 | 同左 | 同左 | 同左 | ERR（invalid key name at line 2） |
| spaced | `A = spaced` | `spaced` | 同左 | 同左 | 同左 | ERR（invalid key name at line 1） |
| crlf | CRLF 換行 | 全部一致 | | | | |
| empty | `A=` | 全部是 `""` | | | | |

### 比對結果與結束碼（五個解析器都可用時）

| 樣本 | 不一致的鍵：組別與差異類型 | 結束碼 |
|---|---|---:|
| hash | PASS：A＝python-dotenv、compose、kubectl；node、dotenv＝`cut_at_hash` | 1 |
| hash_sp | A：kubectl＝`comment_kept` | 1 |
| dq、dq_esc、sq、sq_esc | A：kubectl＝`quotes_kept` | 1 |
| expand | A：A＝node、dotenv、kubectl；python-dotenv、compose＝`expanded` | 1 |
| backtick | A：node、dotenv＝`backticks` | 1 |
| trail | A：kubectl＝`whitespace` | 1 |
| dollars | A：compose＝`dollar_escape` | 1 |
| inner_dq | A：A＝python-dotenv、compose；node＝`other`；dotenv＝`backslashes`；kubectl＝`quotes_kept` | 1 |
| noval | NOVAL：A＝node、dotenv、compose；python-dotenv＝`extra`；kubectl＝`extra` | 1 |
| colon | A：A＝python-dotenv、node；dotenv、compose＝`extra`（kubectl error） | 1 |
| bom | A：node＝`absent`；`﻿A`：node＝`extra` | 1 |
| export、dup、multiline、spaced | 沒有不一致的鍵，但 kubectl error | 1 |
| crlf、empty | 全部一致 | 0 |
| demo | APP_NAME、SESSION_KEY：kubectl＝`quotes_kept`；DATABASE_URL：node、dotenv＝`cut_at_hash`；LOG_DIR：python-dotenv、compose＝`expanded`；GREETING：同 inner_dq；API_TOKEN：kubectl＝`whitespace`；REDIS_URL 一致（7 個鍵有 6 個不一致） | 1 |

### 其他驗收

- `secret.env`（`PASS=Zq9#topsecret`）：沒加 `--show-values` 時，文字和 JSON 輸出都不得出現 `Zq9` 或 `topsecret`。加了之後兩者都要出現。
- `multiline.env`：沒加 `--show-values` 時，輸出不得出現 `line2`（kubectl 原始錯誤訊息裡有這段）。
- `--parsers python-dotenv,node` 對 hash.env：只跑這兩個，結束碼 1。
- `--parsers python-dotenv` 對任何檔案：結束碼 2。
- `--parsers foo`：結束碼 3。檔案不存在：結束碼 3。
- 把 `PATH` 設成只剩 Python 所在的資料夾（讓 node、docker、kubectl 都找不到）：這三個都是 skipped，只剩 python-dotenv，結束碼 2，不能崩潰。

## 測試

- `tests/test_compare.py`：純邏輯，用手寫的解析器結果測分組、組的順序、每一種差異類型（每種至少一筆會成立、一筆不成立）、行號、鍵的順序。不呼叫子行程。
- `tests/test_parsers.py`：整合測試，用上面的驗收表逐一比對。某個解析器不存在時，用 `pytest.skip` 跳過該項，不算失敗。node 和 dotenv 的期待值以 Node 24 為準；`node` 的主版本不是 24 時跳過 node 和 dotenv 的期待值測試。npm dotenv 要從 `tests/node_modules` 解析，找不到就跳過。
- `tests/test_cli.py`：結束碼、`--json` 結構、`--parsers`、遮蔽規則（secret、multiline）、`PATH` 清空的情境。
- 每一條差異類型規則都要有測試；故意改壞規則時，測試必須變紅。
