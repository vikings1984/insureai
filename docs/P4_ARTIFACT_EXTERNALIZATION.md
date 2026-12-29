# P4 数据产物外置（移出 Git 跟踪）

> 状态：**已实施，待评审**（PR 不合并）。
> 基线：HEAD `b9babf3`（`insureai`），`python3 -m unittest discover tests/` = 1086 用例 / 仅 BL-001 红；
> `python3 dag.py plan` = `count=35, acyclic=True`。本次改动后两项判据**保持不变**。
> 本文数字均由脚本对当前工作区实测。

## 0. 结论摘要

| 项 | 改动前 | 改动后 |
|---|---|---|
| Git 跟踪的根级 `*.json` | 81 个（其中 76 个为流水线产物，≈ 109.65 MiB） | 5 个（schema / 示例 / 人工输入） |
| 产物位置 | 仓库根 | `artifacts/`（不入库，`.gitignore` 忽略） |
| 内容可校验性 | 依赖 Git 提交 | `artifacts.lock.json`（入库，逐文件 sha256） |
| 前端加载路径 | `./data.json` | `./artifacts/data.json` |
| Workers dist | 根级外置 19 个大文件 | `dist/artifacts/` 只放首屏分片，其余仍走 Pages CDN |
| 流水线回写方式 | `git commit` 76 个 JSON | `pack → publish` 到 GitHub Release（`artifacts-latest`） |
| 产物内容 | — | **逐字节不变**（bundle 内 76 个文件与迁移前一致，sha256 见 lock） |

**未做（需要决策/授权，见 §7）**：改写 Git 历史以回收已产生的 110 MB 历史体积、
force push、首次 bootstrap（在仓库上创建 `artifacts-latest` Release）。

## 1. 现状审计：这 76 个 JSON 被谁消费

按「路径怎么构造」分类，共 4 类消费方。所有数字为 `git ls-files` + 全仓扫描实测。

### 1.1 数量与体积

| 分档 | 文件数 | 说明 |
|---|---|---|
| ≥ 10 MB | 5 | `event_replays`(29.4) / `intelligence`(26.5) / `p2_stage_history`(13.2) / `knowledge_graph`(13.3) / `claims`(11.4) |
| 1–10 MB | 8 | `data`(4.5) / `canonical_events`(3.6) / `p2_monitoring_store`(1.6) / `p2_alert_baseline`(1.4) / `lifecycle_report`(1.6) / `p2_monitoring`(0.12) … |
| 100 KB–1 MB | 12 | 场景、回放、执行就绪、复核队列等 |
| < 100 KB | 51 | 台账类、摘要类小产物 |
| 合计 | **76** | **114,976,473 B ≈ 109.65 MiB** |

保留在 Git 的 5 个：`knowledge_graph.schema.json`（schema）、`inbox.json`（人工输入）、
`inbox.example.json` / `p2_state.example.json` / `review_labels.example.json`（示例）。

### 1.2 消费方清单

**A. 前端（浏览器侧 fetch 路径）** — 15 个文件 / 32 处 URL 字面量

| 文件 | 消费的产物 |
|---|---|
| `index.html`（`<meta name="data-url">`）+ `js/app.js` | `data.json`、`research.json` |
| `data-store.js` | `intelligence.json` + 三个分片 |
| `data-cdn.js` | 19 个大文件的 CDN 路由表 |
| `intelligence.html` / `event-intelligence.html` | `review_queue`、`event_replays`、`claims` |
| `knowledge-graph.html` / `kg-graph.html` / `kg-visual.html` | `knowledge_graph`、`kg_viz` |
| `executive_home.html` / `executive_terminal.html` | `p2_alerts`、`p2_daily_brief`、`p2_state`、`decisions_pending`、`canonical_events`、`second_brain`、`p2_personal_memory`、`knowledge_graph`、`executive_terminal` |
| `personal_memory.html` / `review-ui.html` / `review-ui.js` | `p2_personal_memory`、`p2_state`、`review_queue`、`second_brain` |
| `action-triggers-ui.js` / `execution-readiness-ui.js` / `owner-risk-ui.js` | `action_triggers`、`execution_readiness`、`owner_risk_view` |

**B. 发布链（Python）**

| 位置 | 关系 | 处置 |
|---|---|---|
| `publish/atomic_publish.PRODUCTION_ARTIFACTS` | 32 个文件的发布包定义 | 源目录由 `ROOT` 改为 `ARTIFACTS`；列表本身不动 |
| `publish/atomic_publish.STAGING` | `ROOT/staging`（构建临时区） | **保持不变**（不是产物） |
| `publish/release_manifest.py` | 写 `release_manifest.json`、读 `audit_ledger` / `run.json` | 默认根改 `ARTIFACTS` |
| `publish/release_provenance.py` | `build_provenance` / `attach_deployment_verification` 的 `root` 默认值 | 默认根改 `ARTIFACTS` |
| `governance/production_quality_gate.run_gate(root=ROOT)` | 质量门读产物 | 默认根改 `ARTIFACTS`（`staging` 入参不变） |

**C. Workers / Pages 构建**

| 位置 | 关系 | 处置 |
|---|---|---|
| `scripts/build_worker_dist.py` | `EXTERNAL_JSON`（19 个）不进 dist；分片从仓库根移入 dist | 键改为 `artifacts/*.json`；分片从 `artifacts/` 复制到 `dist/artifacts/`；`release_manifest.json` 改为从 `artifacts/` 取 |
| `data-cdn.js` | 把 19 个大文件路由到 Pages CDN | 路由键统一加 `artifacts/` 前缀 |
| `wrangler.jsonc` | 只声明 `assets.directory = "./dist"` | **无需改动**（它只认 dist，不认仓库根） |
| `.assetsignore` | Workers 上传排除清单（按 dist 根的文件名） | 原 JSON 条目变为惰性（dist 根已无这些文件），保留作纵深防御 |

**D. 编排与 CI**

| 位置 | 关系 | 处置 |
|---|---|---|
| `dag.py` 35 个节点的 `requires` / `produces` | 逻辑文件名；`missing_requires()` 用 `HERE` 解析 | 逻辑名不变，解析基准改 `ARTIFACTS`；`dag_run.json` 写入 `artifacts/` |
| `daily-collect.yml` | 20 处内联 `json.load(open('x.json'))`、`--news data.json`、`upload-artifact` 路径、整包 commit | 全部改 `artifacts/`；commit 改为 `pack+publish` |
| `test.yml` | 内联校验读 `p2_state.json`；跑全量测试 | 改 `artifacts/p2_state.json`；**新增 restore 前置** |
| `deploy-cloudflare.yml` / `deployment-verification.yml` | 读写 `deployment_verification*`、`release_provenance`，并把状态 commit 回仓库 | 改读写 `artifacts/`；回写改为 `pack+publish` |
| `deploy-pages.yml` | `git add -f` 分片让 Pages 产物包含它们 | 改为 `git add -f artifacts` |
| `benchmark.yml` / `intelligence-contract.yml` / `knowledge-graph.yml` / `weekly-research.yml` / `release-provenance.yml` | 读 `benchmark_results` / `claims` / `knowledge_graph` / `research` / `release_provenance`；部分 `paths:` 触发器写的是产物名 | 路径改 `artifacts/`；`paths:` 改为 `artifacts.lock.json` / 生成器，避免"永不触发" |

**E. 测试（1086 用例）**

- 直接构造产物路径的测试只有 12 个文件（早期统计的"97 个文件"把字典键、断言文本一并计入，属高估）。
- 6 个测试用 `patch("模块.ROOT"/"模块.HERE", tmp)` 隔离生产数据 → 改为 patch `ARTIFACT_ROOT`
  （`decision/executive_terminal.py`、`governance/audit_ledger.py`、`decision/decision_credibility.py`、
  `governance/observability.py` 各新增一个可替换的 `ARTIFACT_ROOT`）。
- `test_dag.missing_requires` 的样例由 `dag.py`（源码）改为 `data.json`（产物），与"requires 只能是产物"的新契约一致。
- `test_x1_convergence` 断言 `executive_home.html` 的数据源 URL，随前端路径同步为 `./artifacts/...`。

## 2. 外置方案对比（存储位置）

约束：产物 110 MB、每日整包重写、CI 需要"全新 clone 也能拿到、且能验证内容未漂移"。

| 方案 | 存储位置 | 优点 | 代价 / 风险 | 结论 |
|---|---|---|---|---|
| **A. 目录外置 + Release bundle**（采纳） | `artifacts/`（本地/CI 工作区）+ GitHub Release `artifacts-latest` 存 `artifacts.bundle.tar.gz`（7.5 MB）+ 入库 `artifacts.lock.json`（11 KB） | 不新增第三方服务与凭据（复用 `GITHUB_TOKEN` 与既有的 `gh`）；内容可用 sha256 双向校验；取回一条命令；历史体积不再增长 | 每次流水线多一次 7.5 MB 上传；Release 上公开可下载（产物本来就是公开页面数据）；PR 首跑需先有该 Release（bootstrap，见 §7） | **采用** |
| B. Cloudflare R2 | R2 bucket + 新 API Token | 与 Workers 同厂；支持私有 ACL | 需要新服务、新凭据、新配额管理 | 备选（若团队要求私有/大带宽） |
| C. 独立 `artifacts` 分支 | Git 分支（orphan） | 零新服务 | 仍是 Git，仓库体积继续增长；主分支"干净"但问题未根治 | 仅作过渡 |
| D. Git LFS | GitHub LFS | 使用简单 | 文件仍在 Git 跟踪；LFS 配额/带宽受限；Pages/Workers 取用需改造 | 不采用 |
| E. 提交压缩包 | 仓库内 1 个 tar.gz | 改动最小 | 仍是"把产物放进仓库"，违背 P4 目标 | 不采用 |

**为什么保留 lock 文件**：产物移出 Git 后，"内容没变"不能靠 diff 证明。`artifacts.lock.json`
把 76 个文件的 sha256 + 字节数入库，`verify` 可对任意来源取回的内容做逐字节比对；
它同时是 `restore` 的完整性门禁（不一致即 fail-closed）。

**为什么存储放在 Release 而不是 Pages**：Pages 由 `push` 触发，而产物不再进 Git，
Pages 构建必须先"有"产物 —— 会形成自依赖。Release 是"先发布、后消费"的单向链路，
且 CI 取回不依赖 Pages 是否在线。

## 3. 目标布局

```text
insureai/
├── artifacts/                 # 【新增，git 忽略】76 个数据产物（运行时读写唯一位置）
├── artifacts.lock.json        # 【新增，入库】产物内容指纹
├── artifacts.bundle.tar.gz    # 【生成物，忽略】传输入口
├── artifacts_store.py → scripts/artifacts_store.py   # pack / verify / restore / publish / status
├── core/paths.py              # 新增 ARTIFACTS 与 artifact()；INSUREAI_ARTIFACT_ROOT 可外置
├── schemas/ + knowledge_graph.schema.json            # 保留
├── 8 个 Python 包 + dag.py                            # 保留（生成器）
├── 前端 *.html / *.js / css / assets                  # 保留，URL 前缀改 artifacts/
└── staging/ dist/                                     # 构建临时区，仍忽略
```

## 4. 迁移步骤（本 PR 已执行）

1. `core/paths.py` 增加 `ARTIFACTS`（默认 `ROOT/artifacts`，可被 `INSUREAI_ARTIFACT_ROOT` 覆盖）
   与 `artifact(name)`（`artifacts/` 优先、根目录仅作迁移期只读回退）。
2. 机械迁移 Python 路径锚点：67 个模块的 `ROOT / "x.json"` → `ARTIFACTS / "x.json"`、
   `os.path.join(HERE, "x.json")` → `os.path.join(str(ARTIFACTS), "x.json")`（共 190 处）；
   4 个"按名字读"的 helper 与 8 个运维脚本单独处理。
3. `git mv` 76 个产物 → `artifacts/`，随后 `git rm -r --cached artifacts` + `.gitignore`
   （工作区文件保留，Git 不再跟踪）。
4. `python3 scripts/artifacts_store.py pack` 生成 `artifacts.lock.json` 与 bundle。
5. 前端 32 处 URL 字面量 + `data-cdn.js` 19 个键改 `artifacts/` 前缀。
6. `build_worker_dist.py`：分片从 `artifacts/` 复制到 `dist/artifacts/`，泄漏断言按站点路径比对。
7. CI：10 个 workflow 全部在 checkout 后插入 `artifacts_store.py restore`；
   写产物的步骤改为 `pack → publish`；`paths:` 触发器由产物名改为 `artifacts.lock.json`。
8. 测试：12 个文件同步路径/断言；4 个模块暴露 `ARTIFACT_ROOT` 供测试隔离。

## 5. 验证结果

```text
python3 -m unittest discover tests/
  → Ran 1086 tests … FAILED (failures=1, skipped=1)   # 仅 BL-001 test_resolution_benchmark
python3 dag.py plan
  → count=35 acyclic=True
python3 scripts/validate_data.py
  → Validation passed: news=3640 events=3397 … baseline=True
python3 -m publish.atomic_publish verify
  → {"status":"verified","gate":"passed","artifacts":32}
python3 scripts/artifacts_store.py verify
  → {"ok":true,"expected":76,"actual":76,"missing":[],"unexpected":[],"drift":[]}
```

产物内容不变的证明：bundle 解包后 76 个文件与迁移前逐一 sha256 相同（lock 即该指纹集），
`verify` 在迁移前后均通过。

> 注意：`run.json` 记录本轮 `run_id`，任何一次真实流水线运行都会改写它，因此
> **本地跑过流水线后 `verify` 会报 `drift: ["run.json"]`**，这是预期行为；
> 重新 `pack` 即可（CI 的顺序是「跑完流水线 → pack → verify → publish」，不会遇到该问题）。

## 6. 回退路径

| 粒度 | 操作 |
|---|---|
| 只回退"外置"，保留路径改造 | `git checkout <base> -- artifacts` 之外，用 `git mv artifacts/*.json .` 后撤销 `.gitignore` 两行；`ARTIFACTS` 的根目录回退分支会继续命中根文件，无需改代码 |
| 回退单个产物 | 把文件放回 `artifacts/` 并 `artifacts_store.py pack` 重算 lock |
| 完全回退本 PR | `git revert <merge-commit>`：产物回到根、CI 回到 `git commit` 整包、前端回到无前缀 URL。**注意**：若已 merge 且流水线已按新方式跑过，需先 `restore` 再 revert |
| 存储后端切换 | `INSUREAI_ARTIFACT_BUNDLE=<本地/URL bundle>` 或 `INSUREAI_ARTIFACT_ROOT=<挂载目录>`，不改代码 |

## 7. 状态与待决事项

1. **首次 bootstrap：已完成（2026-12-29）**。已在 `vikings1984/insureai` 创建
   `artifacts-latest` Release 并上传 `artifacts.bundle.tar.gz`（7,808,510 B）。
   干净 clone（`--depth 1`）+ `artifacts_store.py restore` 实测：
   `{"status":"restored","count":76}`，随后全量测试 **1086 用例仅 BL-001 失败**、
   `dag.py plan` 仍为 `count=35 acyclic=True` —— 即 CI 的"取回 → 测试"链路可用。
   Release 地址：`https://github.com/vikings1984/insureai/releases/tag/artifacts-latest`。
2. **历史体积回收：仍不在本轮范围，未执行**。`.git` 中已累计多日产物历史；回收需
   `git filter-repo` + force push，影响所有协作者的 clone、PR 引用与镜像，需单独立项评审。
3. **并发写产物**：`daily-collect`、`deploy-cloudflare`、`deployment-verification`、
   `knowledge-graph`、`weekly-research` 都会 `publish` 整包。当前用 `--clobber` 后写覆盖先写，
   与既有"后 push 覆盖"语义一致；若需严格串行，可加 `concurrency` 或改为按文件上传。

