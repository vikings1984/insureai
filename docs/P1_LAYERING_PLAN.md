# P1 物理分层迁移清单

> 状态：待评审。基线：`baseline/baseline.json`（HEAD `109e958`，1086 用例 / 1 已知失败 BL-001）。
> 范围：**只移动 Python 模块，不改业务逻辑**。本文所有数字均由脚本对当前工作区实测得出，非估算。

## 0. 结论摘要

| 项 | 现状 | P1 后 |
|---|---|---|
| 根目录 `.py` | 89 个 | 1 个（仅 `dag.py`） |
| Python 包 | 0 个 | 8 个（core / ingest / engine / decision / governance / review / p2 / publish） |
| 需改 import 语句 | — | 87 处（跨包 60 / 同包 27） |
| 需改路径锚点 | 72 处声明 + 5 处仅行内用法 | **76 个文件**已统一到 `core.paths.ROOT`（P1-1 已落地） |
| DAG 节点命令 | 35 条 | 32 条改 `-m`，3 条仍走 `scripts/` |
| CI 命令改动 | — | 8 个 workflow、约 40 条命令 + 4 处内联断言字符串 |
| 数据产物 / 前端 | JSON、HTML、JS、CSS 全在根 | **零改动** |

## 1. 范围与硬约束

**做**：把 88 个根级模块移入 8 个包，`dag.py` 保留在根作为编排入口。

**不做（P1 明确排除）**：

1. **不移动任何数据产物**。`data.json`、`intelligence.json`、`schemas/`、`benchmarks/`、`snapshot/` 位置不变。这是把影响面压到最低的关键——`atomic_publish.py` 的 `PRODUCTION_ARTIFACTS`、`scripts/build_worker_dist.py` 的 `ROOT.glob("*.html")`、前端 `data-url="./data.json"` 全部无需改动。
2. **不改任何业务逻辑、字段、版本号**。`contract.EXPECTED_VERSION`、`ARTIFACT_VERSIONS` 保持原值。
3. **不修 BL-001**（`test_resolution_benchmark` 失败），单独 PR 处理。
4. **不拆 `collect.py` / `intelligence.py` 内部结构**，那是 P2。

**为什么产物不动**：`atomic_publish` 以仓库根为 staging 源、`wrangler` 只上传 `./dist`、前端同源加载 `./data.json`。移动产物需要同时改发布链与前端，属于 P4，不应与目录重构混在一起。

## 2. 目标目录树

```text
insureai/
├── core/                 # 契约层：版本、身份、路径（无业务依赖，禁止 import 其它包）
│   ├── __init__.py
│   ├── paths.py          # 【新增】唯一的仓库根锚点
│   ├── contract.py
│   ├── run.py
│   ├── source_tiers.py
│   ├── source_registry.py
│   ├── identity_resolver.py
│   └── event_registry.py
├── ingest/               # 采集层：外部信源 → 原始数据
│   ├── __init__.py
│   ├── collect.py
│   ├── collect_research.py
│   ├── translate.py
│   ├── snapshot.py
│   ├── freshness.py
│   └── acquisition_lifecycle.py
├── engine/               # 引擎层：Event / Claim / Evidence / Trend / KG
│   ├── __init__.py
│   ├── intelligence.py
│   ├── intelligence_signal.py
│   ├── intelligence_shards.py
│   ├── radar.py
│   ├── claims.py  claims_build.py  trust.py  trust_build.py
│   ├── temporal.py  temporal_build.py  trend_intelligence.py
│   ├── knowledge_graph.py  kg_query.py  second_brain.py
│   ├── scenario.py  semantic_alert.py
├── decision/             # 决策层：advisory 输出 + 发布风险信号
│   ├── __init__.py
│   ├── decision.py  decision_build.py  decision_stability.py  decision_credibility.py
│   ├── decision_outcome.py  decision_funnel.py  decision_gold.py  decision_ledger.py
│   ├── counterfactual.py  scenario_matrix.py  scenario_evidence.py
│   ├── action_triggers.py  execution_readiness.py  change_impact.py
│   ├── daily_risk_radar.py  owner_risk_view.py  executive_terminal.py
│   ├── deployment_risk.py  deployment_trend.py  deployment_verification.py
├── governance/           # 治理层：质量门、健康度、基准、溯源
│   ├── __init__.py
│   ├── evaluation.py  evaluation_metrics.py  quality_registry.py
│   ├── benchmark.py  real_data_benchmark.py  resolution_benchmark.py
│   ├── semantic_change_benchmark.py  robust_matrix.py
│   ├── production_quality_gate.py  production_replay.py  replay_framework.py  replay_projection.py
│   ├── module_health.py  module_health_trend.py  trend_attribution.py
│   ├── optimization_backlog.py  optimization_fix_verification.py
│   ├── calibration.py  audit_ledger.py  observability.py  source_os.py
│   ├── gold_ce_bridge.py  evidence_availability.py
├── review/               # 人工复核闭环
│   ├── __init__.py
│   ├── review.py  review_state.py  review_decision_engine.py
│   ├── review_feedback.py  review_threshold_calibration.py
│   ├── promote_reviews.py  feedback_attribution.py
├── p2/                   # P2 产品层：日报 / 监控 / 个人记忆
│   ├── __init__.py
│   ├── p2_intelligence.py  p2_monitoring.py  p2_feedback_analytics.py
│   ├── p2_personal_memory.py  p2_import_feedback.py  personalization.py
├── publish/              # 发布层
│   ├── __init__.py
│   ├── release_manifest.py  release_provenance.py  atomic_publish.py  prerender.py
│
├── dag.py                # 【保留根】编排入口，HERE 必须等于仓库根
├── scripts/              # 保留（运维脚本，允许 import 上面各包）
├── tests/                # 保留
└── 数据产物 / 页面 / 样式  # 全部保留根目录，零改动
```

包名已核验：8 个包名均不与 `sys.stdlib_module_names` 冲突（避免重演 `signal.py` 事故）。

## 3. 分层与依赖方向

目标依赖方向（严格单向，实测无环）：

```text
core  ←  ingest  ←  engine  ←  decision  ←  governance  ←  review
                     ↑                          ↑
                    p2 ────────────────────────┘
                     publish ←──────────────────┘（publish 可依赖 core/decision/governance）
```

实测跨包边（迁移后）：

| 来源 | 目标 | 边数 |
|---|---|---|
| engine | core | 12 |
| decision | core | 6 |
| governance | core | 6 |
| governance | engine | 15 |
| governance | decision | 4 |
| publish | core | 4 |
| publish | governance | 2 |
| publish | decision | 1 |
| p2 | engine | 3 |
| review | core | 2 |
| review | governance | 2 |
| ingest | core | 2 |

### 3.1 两处必须先拆的违规边

若直接按上表移动，会出现两个反向依赖，必须先在 P1-0 处理：

1. **`core → decision`**：`contract.py:11` `from decision import CONTEXT_FIELDS, ROLE_ACTIONS`。
   这两个都是纯常量（`decision.py:10` 的 `ROLE_ACTIONS` 字典、`decision.py:59` 的 `CONTEXT_FIELDS` 元组）。
   **处置**：把两个常量迁到 `core/contract.py`，`decision.py` 改为 `from core.contract import CONTEXT_FIELDS, ROLE_ACTIONS`。
   注意 `contract.py` 目前把 `decision_roles` 计数写进 `data_contract.counts`，迁移后行为不变。

2. **`decision → governance`**：`daily_risk_radar.py:9` `from deployment_risk import build_deployment_risk`，而 `deployment_risk → deployment_trend`。
   若把 `deployment_*` 留在 governance，会形成 `governance ↔ decision` 包级环。
   **处置**：`deployment_risk` / `deployment_trend` / `deployment_verification` 归入 `decision/`——三者共同构成「发布风险信号链」，最终被 `daily_risk_radar` 汇总为面向人的风险雷达，与决策层同属 advisory 输出。
   *备选*：若团队认为部署验证属运维，可改放 `governance/`，但需让 `daily_risk_radar` 改为读 `deployment_verification.json` 产物而非 import 模块——那是逻辑改动，不建议混入 P1。

拆完后包级图为 DAG（已用脚本验证「无环」）。

## 4. import 改写规则

统一改为**绝对包路径**（不用相对导入，避免 `-m` 执行与测试导入两种上下文行为不一致）：

| 原写法 | 新写法 |
|---|---|
| `from contract import ARTIFACT_VERSIONS` | `from core.contract import ARTIFACT_VERSIONS` |
| `import contract` | `from core import contract` |
| `import radar as r` | `from engine import radar as r` |
| 同包 `from radar import build_radar` | `from engine.radar import build_radar` |

即：在模块名前补包名，其余（导入的符号、别名）一律不动。

### 4.1 路径锚点统一（P1-1 的核心动作）

现状实测：**72 个模块**在文件顶部用 `__file__` 推导仓库根。

- 50 处：`ROOT = Path(__file__).resolve().parent`
- 22 处：`HERE = os.path.dirname(os.path.abspath(__file__))`（含 `dag.py`）

另外还有 **5 个模块**没有锚点声明、只在模块级常量/函数里直接写 `Path(__file__)...`：
`decision.py`（`CALIBRATION`）、`deployment_verification.py`（`OUTPUT`/`RELEASE_MANIFEST`）、
`evaluation_metrics.py`（`CLAIMS_ARTIFACT`）、`source_registry.py`（`registry.yaml` 路径）、
`scenario.py`（函数内 root）。
这些同样会在移入子目录后静默指错，必须一并处理。

这些模块一旦移入子目录，`ROOT` 就变成包目录，**所有数据读写会静默指错位置**（读不到 `data.json`、把产物写进 `engine/`）。这是本次迁移最大的隐性风险，因此单独作为第一批前置动作。

新增 `core/paths.py`：

```python
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
```

各模块改为：

```python
from core.paths import ROOT
```

原 `HERE` 仍按字符串语义保留，避免改动 40 余处 `os.path.join(HERE, ...)` / `cwd=HERE`：

```python
from core.paths import ROOT
HERE = str(ROOT)
```

`dag.py` 例外：它保留在根，`HERE` 本来就等于 `ROOT`，不改。

### 4.2 已执行结果（P1-1）

| 项 | 实际 |
|---|---|
| 改写文件 | **76 个**（50 个 `ROOT` 声明 + 21 个 `HERE` 声明 + 5 个仅行内用法） |
| 行内残留替换 | 7 处 |
| 改写后残留 `__file__` | 根级模块仅 `dag.py` 1 处（预期） |
| 验证 | 全量 1086 用例 / 仅 BL-001 红；`dag.py plan` 35 节点无环；`scripts/validate_data.py` 通过；工作区无产物被改动 |

## 5. 逐文件迁移清单

说明：
- 「import 改写」列中 `X→Y.Z` 表示把对模块 `X` 的导入改为包路径 `Y.Z`；`→.X` 表示同包内改为 `from 当前包 import X` 的绝对写法。
- 「路径锚点」= 该文件顶部有 `__file__` 推导的 `ROOT`/`HERE`，需替换为 `from core.paths import ROOT`。

| # | 模块 | 原路径 | 新路径 | import 改写 | 路径锚点 |
|---|---|---|---|---|---|
| 1 | `contract` | `contract.py` | `core/contract.py` | decision→**不改写，按 §3.1 拆常量** | 需改 |
| 2 | `event_registry` | `event_registry.py` | `core/event_registry.py` | — | 需改 |
| 3 | `identity_resolver` | `identity_resolver.py` | `core/identity_resolver.py` | event_registry→.event_registry | 需改 |
| 4 | `run` | `run.py` | `core/run.py` | contract→.contract | 需改 |
| 5 | `source_registry` | `source_registry.py` | `core/source_registry.py` | — | — |
| 6 | `source_tiers` | `source_tiers.py` | `core/source_tiers.py` | contract→.contract | — |
| 7 | `acquisition_lifecycle` | `acquisition_lifecycle.py` | `ingest/acquisition_lifecycle.py` | event_registry→core.event_registry | 需改 |
| 8 | `collect` | `collect.py` | `ingest/collect.py` | snapshot→.snapshot<br>translate→.translate | 需改 |
| 9 | `collect_research` | `collect_research.py` | `ingest/collect_research.py` | collect→.collect | 需改 |
| 10 | `freshness` | `freshness.py` | `ingest/freshness.py` | — | 需改 |
| 11 | `snapshot` | `snapshot.py` | `ingest/snapshot.py` | source_registry→core.source_registry | 需改 |
| 12 | `translate` | `translate.py` | `ingest/translate.py` | collect→.collect | 需改 |
| 13 | `claims` | `claims.py` | `engine/claims.py` | source_registry→core.source_registry<br>source_tiers→core.source_tiers | — |
| 14 | `claims_build` | `claims_build.py` | `engine/claims_build.py` | claims→.claims<br>contract→core.contract | 需改 |
| 15 | `intelligence` | `intelligence.py` | `engine/intelligence.py` | event_registry→core.event_registry<br>intelligence_signal→.intelligence_signal<br>radar→.radar<br>source_registry→core.source_registry<br>source_tiers→core.source_tiers | 需改 |
| 16 | `intelligence_shards` | `intelligence_shards.py` | `engine/intelligence_shards.py` | — | 需改 |
| 17 | `intelligence_signal` | `intelligence_signal.py` | `engine/intelligence_signal.py` | — | — |
| 18 | `kg_query` | `kg_query.py` | `engine/kg_query.py` | — | 需改 |
| 19 | `knowledge_graph` | `knowledge_graph.py` | `engine/knowledge_graph.py` | contract→core.contract<br>event_registry→core.event_registry | 需改 |
| 20 | `radar` | `radar.py` | `engine/radar.py` | contract→core.contract | — |
| 21 | `scenario` | `scenario.py` | `engine/scenario.py` | — | — |
| 22 | `second_brain` | `second_brain.py` | `engine/second_brain.py` | — | 需改 |
| 23 | `semantic_alert` | `semantic_alert.py` | `engine/semantic_alert.py` | — | 需改 |
| 24 | `temporal` | `temporal.py` | `engine/temporal.py` | — | — |
| 25 | `temporal_build` | `temporal_build.py` | `engine/temporal_build.py` | temporal→.temporal | 需改 |
| 26 | `trend_intelligence` | `trend_intelligence.py` | `engine/trend_intelligence.py` | contract→core.contract<br>intelligence→.intelligence<br>radar→.radar | 需改 |
| 27 | `trust` | `trust.py` | `engine/trust.py` | source_tiers→core.source_tiers | — |
| 28 | `trust_build` | `trust_build.py` | `engine/trust_build.py` | claims→.claims<br>trust→.trust | 需改 |
| 29 | `action_triggers` | `action_triggers.py` | `decision/action_triggers.py` | — | 需改 |
| 30 | `change_impact` | `change_impact.py` | `decision/change_impact.py` | contract→core.contract | 需改 |
| 31 | `counterfactual` | `counterfactual.py` | `decision/counterfactual.py` | decision→.decision | 需改 |
| 32 | `daily_risk_radar` | `daily_risk_radar.py` | `decision/daily_risk_radar.py` | contract→core.contract<br>deployment_risk→.deployment_risk | 需改 |
| 33 | `decision` | `decision.py` | `decision/decision.py` | — | — |
| 34 | `decision_build` | `decision_build.py` | `decision/decision_build.py` | contract→core.contract<br>decision→.decision | 需改 |
| 35 | `decision_credibility` | `decision_credibility.py` | `decision/decision_credibility.py` | contract→core.contract | 需改 |
| 36 | `decision_funnel` | `decision_funnel.py` | `decision/decision_funnel.py` | — | 需改 |
| 37 | `decision_gold` | `decision_gold.py` | `decision/decision_gold.py` | — | 需改 |
| 38 | `decision_ledger` | `decision_ledger.py` | `decision/decision_ledger.py` | — | 需改 |
| 39 | `decision_outcome` | `decision_outcome.py` | `decision/decision_outcome.py` | — | 需改 |
| 40 | `decision_stability` | `decision_stability.py` | `decision/decision_stability.py` | contract→core.contract | 需改 |
| 41 | `deployment_risk` | `deployment_risk.py` | `decision/deployment_risk.py` | deployment_trend→.deployment_trend | — |
| 42 | `deployment_trend` | `deployment_trend.py` | `decision/deployment_trend.py` | — | — |
| 43 | `deployment_verification` | `deployment_verification.py` | `decision/deployment_verification.py` | — | — |
| 44 | `execution_readiness` | `execution_readiness.py` | `decision/execution_readiness.py` | — | 需改 |
| 45 | `executive_terminal` | `executive_terminal.py` | `decision/executive_terminal.py` | — | 需改 |
| 46 | `owner_risk_view` | `owner_risk_view.py` | `decision/owner_risk_view.py` | contract→core.contract | 需改 |
| 47 | `scenario_evidence` | `scenario_evidence.py` | `decision/scenario_evidence.py` | — | 需改 |
| 48 | `scenario_matrix` | `scenario_matrix.py` | `decision/scenario_matrix.py` | — | 需改 |
| 49 | `audit_ledger` | `audit_ledger.py` | `governance/audit_ledger.py` | contract→core.contract | 需改 |
| 50 | `benchmark` | `benchmark.py` | `governance/benchmark.py` | claims→engine.claims<br>decision→decision.decision<br>intelligence→engine.intelligence<br>quality_registry→.quality_registry | 需改 |
| 51 | `calibration` | `calibration.py` | `governance/calibration.py` | — | 需改 |
| 52 | `evaluation` | `evaluation.py` | `governance/evaluation.py` | claims→engine.claims<br>decision→decision.decision<br>intelligence→engine.intelligence<br>temporal→engine.temporal | — |
| 53 | `evaluation_metrics` | `evaluation_metrics.py` | `governance/evaluation_metrics.py` | claims→engine.claims<br>decision→decision.decision<br>intelligence→engine.intelligence<br>radar→engine.radar<br>temporal→engine.temporal<br>trend_intelligence→engine.trend_intelligence<br>trust→engine.trust | — |
| 54 | `evidence_availability` | `evidence_availability.py` | `governance/evidence_availability.py` | — | 需改 |
| 55 | `gold_ce_bridge` | `gold_ce_bridge.py` | `governance/gold_ce_bridge.py` | — | 需改 |
| 56 | `module_health` | `module_health.py` | `governance/module_health.py` | contract→core.contract | 需改 |
| 57 | `module_health_trend` | `module_health_trend.py` | `governance/module_health_trend.py` | contract→core.contract | 需改 |
| 58 | `observability` | `observability.py` | `governance/observability.py` | — | 需改 |
| 59 | `optimization_backlog` | `optimization_backlog.py` | `governance/optimization_backlog.py` | contract→core.contract<br>optimization_fix_verification→.optimization_fix_verification | 需改 |
| 60 | `optimization_fix_verification` | `optimization_fix_verification.py` | `governance/optimization_fix_verification.py` | — | — |
| 61 | `production_quality_gate` | `production_quality_gate.py` | `governance/production_quality_gate.py` | decision→decision.decision | 需改 |
| 62 | `production_replay` | `production_replay.py` | `governance/production_replay.py` | intelligence→engine.intelligence | 需改 |
| 63 | `quality_registry` | `quality_registry.py` | `governance/quality_registry.py` | — | 需改 |
| 64 | `real_data_benchmark` | `real_data_benchmark.py` | `governance/real_data_benchmark.py` | claims→engine.claims<br>intelligence→engine.intelligence | 需改 |
| 65 | `replay_framework` | `replay_framework.py` | `governance/replay_framework.py` | production_replay→.production_replay | 需改 |
| 66 | `replay_projection` | `replay_projection.py` | `governance/replay_projection.py` | — | 需改 |
| 67 | `resolution_benchmark` | `resolution_benchmark.py` | `governance/resolution_benchmark.py` | gold_ce_bridge→.gold_ce_bridge<br>identity_resolver→core.identity_resolver | 需改 |
| 68 | `robust_matrix` | `robust_matrix.py` | `governance/robust_matrix.py` | — | — |
| 69 | `semantic_change_benchmark` | `semantic_change_benchmark.py` | `governance/semantic_change_benchmark.py` | semantic_alert→engine.semantic_alert | 需改 |
| 70 | `source_os` | `source_os.py` | `governance/source_os.py` | — | 需改 |
| 71 | `trend_attribution` | `trend_attribution.py` | `governance/trend_attribution.py` | contract→core.contract | 需改 |
| 72 | `feedback_attribution` | `feedback_attribution.py` | `review/feedback_attribution.py` | contract→core.contract | 需改 |
| 73 | `promote_reviews` | `promote_reviews.py` | `review/promote_reviews.py` | — | 需改 |
| 74 | `review` | `review.py` | `review/review.py` | contract→core.contract<br>review_state→.review_state<br>trend_attribution→governance.trend_attribution | 需改 |
| 75 | `review_decision_engine` | `review_decision_engine.py` | `review/review_decision_engine.py` | observability→governance.observability | 需改 |
| 76 | `review_feedback` | `review_feedback.py` | `review/review_feedback.py` | — | 需改 |
| 77 | `review_state` | `review_state.py` | `review/review_state.py` | — | 需改 |
| 78 | `review_threshold_calibration` | `review_threshold_calibration.py` | `review/review_threshold_calibration.py` | — | 需改 |
| 79 | `p2_feedback_analytics` | `p2_feedback_analytics.py` | `p2/p2_feedback_analytics.py` | p2_intelligence→.p2_intelligence | 需改 |
| 80 | `p2_import_feedback` | `p2_import_feedback.py` | `p2/p2_import_feedback.py` | — | 需改 |
| 81 | `p2_intelligence` | `p2_intelligence.py` | `p2/p2_intelligence.py` | intelligence→engine.intelligence | 需改 |
| 82 | `p2_monitoring` | `p2_monitoring.py` | `p2/p2_monitoring.py` | intelligence→engine.intelligence<br>p2_intelligence→.p2_intelligence | 需改 |
| 83 | `p2_personal_memory` | `p2_personal_memory.py` | `p2/p2_personal_memory.py` | — | 需改 |
| 84 | `personalization` | `personalization.py` | `p2/personalization.py` | — | — |
| 85 | `atomic_publish` | `atomic_publish.py` | `publish/atomic_publish.py` | contract→core.contract<br>production_quality_gate→governance.production_quality_gate<br>run→core.run | 需改 |
| 86 | `prerender` | `prerender.py` | `publish/prerender.py` | — | 需改 |
| 87 | `release_manifest` | `release_manifest.py` | `publish/release_manifest.py` | contract→core.contract<br>production_quality_gate→governance.production_quality_gate | 需改 |
| 88 | `release_provenance` | `release_provenance.py` | `publish/release_provenance.py` | contract→core.contract<br>deployment_trend→decision.deployment_trend | 需改 |
| 89 | `dag` | `dag.py` | `dag.py`（保留根） | — | 保留 |

## 6. DAG 节点改动点（`dag.py`）

`dag.py` 留在根目录，`HERE` 仍等于仓库根，因此 `requires` / `produces`（都是根级 JSON 文件名）与 `--only/--from/--to/--dry-run` 参数语义**完全不变**。只需把 `cmd` 从脚本路径改为模块路径：

| 步 | 节点 id | 现命令 | 新命令 |
|---|---|---|---|
| 1 | `intelligence` | `python3 intelligence.py` | `python3 -m engine.intelligence` |
| 2 | `claims_build` | `python3 claims_build.py` | `python3 -m engine.claims_build` |
| 3 | `trust_build` | `python3 trust_build.py` | `python3 -m engine.trust_build` |
| 4 | `temporal_build` | `python3 temporal_build.py` | `python3 -m engine.temporal_build` |
| 5 | `trend_intelligence` | `python3 trend_intelligence.py` | `python3 -m engine.trend_intelligence` |
| 6 | `calibration` | `python3 calibration.py` | `python3 -m governance.calibration` |
| 7 | `decision_build` | `python3 decision_build.py` | `python3 -m decision.decision_build` |
| 8 | `decision_stability` | `python3 decision_stability.py` | `python3 -m decision.decision_stability` |
| 9 | `decision_credibility` | `python3 decision_credibility.py` | `python3 -m decision.decision_credibility` |
| 10 | `counterfactual` | `python3 counterfactual.py` | `python3 -m decision.counterfactual` |
| 11 | `scenario` | `python3 scenario.py` | `python3 -m engine.scenario` |
| 12 | `scenario_matrix` | `python3 scenario_matrix.py` | `python3 -m decision.scenario_matrix` |
| 13 | `action_triggers` | `python3 action_triggers.py` | `python3 -m decision.action_triggers` |
| 14 | `execution_readiness` | `python3 execution_readiness.py` | `python3 -m decision.execution_readiness` |
| 15 | `audit_ledger` | `python3 audit_ledger.py` | `python3 -m governance.audit_ledger` |
| 16 | `change_impact` | `python3 change_impact.py` | `python3 -m decision.change_impact` |
| 17 | `contract` | `python3 contract.py` | `python3 -m core.contract` |
| 18 | `shards_check` | `python3 intelligence_shards.py --check` | `python3 -m engine.intelligence_shards --check` |
| 19 | `evaluation` | `python3 evaluation.py` | `python3 -m governance.evaluation` |
| 20 | `quality_metrics_gate` | `python3 scripts/quality_metrics_gate.py` | `python3 scripts/quality_metrics_gate.py` |
| 21 | `production_replay` | `python3 production_replay.py` | `python3 -m governance.production_replay` |
| 22 | `replay_compare` | `python3 scripts/replay_compare_gate.py` | `python3 scripts/replay_compare_gate.py` |
| 23 | `review` | `python3 review.py` | `python3 -m review.review` |
| 24 | `feedback_attribution` | `python3 feedback_attribution.py` | `python3 -m review.feedback_attribution` |
| 25 | `decision_ledger` | `python3 decision_ledger.py` | `python3 -m decision.decision_ledger` |
| 26 | `knowledge_graph` | `python3 knowledge_graph.py` | `python3 -m engine.knowledge_graph` |
| 27 | `validate_kg` | `python3 scripts/validate_knowledge_graph.py` | `python3 scripts/validate_knowledge_graph.py` |
| 28 | `module_health` | `python3 module_health.py` | `python3 -m governance.module_health` |
| 29 | `module_health_trend` | `python3 module_health_trend.py` | `python3 -m governance.module_health_trend` |
| 30 | `trend_attribution` | `python3 trend_attribution.py` | `python3 -m governance.trend_attribution` |
| 31 | `optimization_backlog` | `python3 optimization_backlog.py` | `python3 -m governance.optimization_backlog` |
| 32 | `daily_risk_radar` | `python3 daily_risk_radar.py` | `python3 -m decision.daily_risk_radar` |
| 33 | `owner_risk_view` | `python3 owner_risk_view.py` | `python3 -m decision.owner_risk_view` |
| 34 | `freshness` | `python3 freshness.py` | `python3 -m ingest.freshness` |
| 35 | `evidence_availability` | `python3 evidence_availability.py` | `python3 -m governance.evidence_availability` |

要点：
- 3 个节点仍走 `scripts/`（`quality_metrics_gate` / `replay_compare` / `validate_kg`），命令不变。
- `shards_check` 需改为 `python3 -m engine.intelligence_shards --check`。
- `subprocess.run(node["cmd"], shell=True, cwd=HERE)` 保持不变；`-m` 在 `cwd=仓库根` 下能正确解析包。

## 7. CI 工作流改动点

| 文件 | 需改 | 具体 |
|---|---|---|
| `daily-collect.yml` | 23 条命令 | `collect`→`-m ingest.collect`；其余 22 条按第 5 节映射（`release_manifest`/`prerender`/`atomic_publish`/`executive_terminal`/`second_brain` 等）。`dag.py run`、3 条 `scripts/*.py` 不变 |
| `test.yml` | 5 处 | ①语法检查的 `py_compile` 清单 **70 个路径**全部改新路径；②③**内联断言字符串** `'run: python3 audit_ledger.py'`、`'python3 executive_terminal.py'`、`'run: python3 p2_intelligence.py'` 必须同步改，否则「Daily collect workflow contract」步骤失败；④`evaluation.py`；⑤`production_replay.py`；`atomic_publish.py verify` 同步 |
| `benchmark.yml` | 1 清单 + 6 命令 | `py_compile` 15 个路径；`benchmark`/`real_data_benchmark`(×3)/`resolution_benchmark`/`semantic_change_benchmark` |
| `intelligence-contract.yml` | 1 清单 + 2 命令 | `py_compile` 5 个路径；`intelligence.py`、`claims_build.py` |
| `knowledge-graph.yml` | 1 命令 | `knowledge_graph.py`；2 条 `scripts/` 不变 |
| `deploy-cloudflare.yml` | 2 命令 | `python3 intelligence_shards.py`；**注意条件式写法** `if python3 deployment_verification.py; then` 也要改 |
| `deployment-verification.yml` | 1 命令 | 同上条件式 `if python3 deployment_verification.py; then` |
| `deploy-pages.yml` | 1 命令 | `python3 intelligence_shards.py` |
| `weekly-research.yml` | 1 命令 | `collect_research.py` |
| `release-provenance.yml` / `branch-hygiene.yml` | 0 | 无直接 `.py` 调用（后者只跑 `scripts/branch_hygiene.py`） |

`tests/test_module_hygiene.py::WorkflowReferenceTests` 会自动校验 workflow 引用的每个 `.py` 真实存在——**这是改漏工作流时的兜底网，务必让它先绿。**

## 8. 测试改动点

| 项 | 数量 / 位置 | 处理 |
|---|---|---|
| 测试对根级模块的 import | **148 条语句 / 108 个测试文件** | 按第 4 节规则批量加包前缀 |
| `test_module_hygiene.py:47,55` | 硬编码 `ROOT / "intelligence_signal.py"` | 改为 `ROOT / "engine" / "intelligence_signal.py"`；`find_spec` 断言改为 `engine.intelligence_signal` |
| `test_module_hygiene.py:19` | `SCAN_DIRS = ("", "scripts")` | 扩展为 8 个包目录，否则标准库同名守卫会漏扫新位置（守卫能力退化） |
| `test_deployment_url_contract.py:41-47` | 断言 workflow 文本含 `"deployment_verification.py"`，并读取 `ROOT/"deployment_verification.py"` | 文本断言改为 `decision.deployment_verification`；文件路径改到 `decision/` |
| `test_intelligence_shards.py:204` | 断言 workflow 文本含 `"intelligence_shards.py"` | 改为 `engine.intelligence_shards` |
| `test_ci_invocation_canonical.py` | 只校验 `unittest discover tests/` 口径，且禁止 `from tests.x import` | **不受影响**，但禁止在迁移中顺手改成包化 `tests/` |
| `tests/gold`、`spec_from_file_location` 引用（`test_gold_incremental` / `test_replay_compare_gate` / `test_source_degrade_confirm`） | 指向 `scripts/` | 不受影响（`scripts/` 不移动） |

## 9. `scripts/` 与其他隐藏耦合（最容易漏的地方）

| 位置 | 内容 | 处理 |
|---|---|---|
| `scripts/verify_full_pipeline.py` | **36 条**模块路径字符串（`[sys.executable, "intelligence.py"]` 等） | 全量改为 `["-m", "engine.intelligence"]` 形式，或改为 `["-m", "pkg.mod"]`；该脚本是 CI 端到端冒烟，漏改会直接失败 |
| `scripts/build_worker_dist.py` | `ROOT / "intelligence_shards.py"` | 改为 `ROOT / "engine" / "intelligence_shards.py"` |
| `scripts/replay_compare_gate.py` | `REPLAY_FRAMEWORK` 路径 + `spec_from_file_location("replay_framework", ...)` | 路径改 `governance/replay_framework.py`；`spec_from_file_location` 的 name 建议同步改 `governance.replay_framework` |
| `scripts/evaluate_balance.py` | 字符串引用 `collect.py` | 改为 `ingest/collect.py`（CE 工具，非 CI 关键链路） |
| `.context/compound-engineering/ce-optimize/**/evaluate_*.py` | 2 处引用 `collect.py` | 同上；不参与 CI，但会静默失效 |
| `audit_ledger.py` 的 `STAGES` 元组 | `producer` 字段写死 `"decision_stability"` 等模块名 | 功能不受影响（字符串只入台账），建议同步为 `decision.decision_stability` 保持可读 |
| `Makefile` | `collect: $(PY) collect.py` | 改为 `$(PY) -m ingest.collect` |
| `README.md` / `CLAUDE.md` | 「主要目录」「关键文件与职责」「采集通道」「快速开始」中的路径与命令 | 同步更新。`CLAUDE.md` 是 Agent 上下文，若不同步会导致后续 AI 协助按旧路径操作 |

已确认无需改动：`wrangler.jsonc`（只指向 `./dist`）、`.gitignore`（无 `.py` 路径规则）、`atomic_publish.PRODUCTION_ARTIFACTS`（全是根级 JSON）、`.assetsignore`。

## 10. 分批执行计划

| 批次 | 内容 | 影响面 | 验证 | 回滚 | 状态 |
|---|---|---|---|---|---|
| **P1-0** | 拆 `core→decision`：`ROLE_ACTIONS` / `CONTEXT_FIELDS` 迁到 `contract.py`，`decision.py` 反向引用 | 2 文件 | 49 个聚焦用例通过；全量仍 1086/仅 BL-001 | 单 PR revert | **已完成** |
| **P1-1** | 建包骨架 + `core/paths.py` + **76 个文件**锚点统一（文件不移动） | 76 文件顶部 1~3 行 | 全量 1086/仅 BL-001；`dag.py plan` 35 无环；`validate_data.py` 通过 | 纯机械替换，可整体 revert | **已完成** |
| **P1-2** | 移动 `core/` + `ingest/`，改本批 import + 对应 DAG/CI 命令 | 12 模块 + 68 处 import | 全量 1086/仅 BL-001；`dag.py plan` 35 无环；根级 `.py` 89→77 | 12 个 `git mv` 可批量 revert | **已完成** |
| **P1-3** | 移动 `engine/` + `decision/`（含 `deployment_*` 归位） | 36 模块 + 69 文件 import | 全量 1086/仅 BL-001；`dag.py plan` 35 无环；包级图无环；根级 `.py` 77→41 | 36 个 `git mv` 可批量 revert | **已完成** |
| **P1-4** | 移动 `governance/` + `review/` + `p2/` + `publish/`，收尾 workflow / scripts / Makefile / 文档 | 40 模块 + 62 文件 import | 全量 1086/仅 BL-001；`dag.py plan` 35 无环；包级图无环；根级 `.py` 41→1 | 40 个 `git mv` 可批量 revert | **已完成** |

每批次结束时必须同时满足：`find . -maxdepth 1 -name "*.py"` 只剩预期文件（防止新旧副本并存，导致 import 到旧模块却"测试仍绿"）。

### 10.1 执行中发现的硬约束：包目录会遮蔽同名模块

P1-1 建骨架时实测到一个必须先处理的冲突：**同目录下 `decision/` 包会优先于 `decision.py` 被导入**。
建了空的 `decision/` 后，`from decision import CONTEXT_FIELDS` 立刻变成从空 `__init__.py` 取符号，
`atomic_publish` 链路直接 ImportError。

因此：

- P1-1 **只建不与现有模块同名的包**：`core/ ingest/ engine/ governance/ p2/ publish/`。
- `decision/` 与 `review/` **必须等到 P1-3 / P1-4 把同名模块移入的那一刻再创建**，不允许提前留空目录。
- 该约束对 `tests/`、`scripts/` 同样成立：任何新建包名都不得与根级模块名重名。
- 检测手段：`for p in <包名>; do [ -f "$p.py" ] && echo "冲突: $p"; done`；以及每批先跑一次 import 冒烟。

### 10.2 P1-2 执行记录

移动（`git mv`，保留历史）：`core/` 6 个 —— `contract`、`run`、`source_tiers`、`source_registry`、`identity_resolver`、`event_registry`；
`ingest/` 6 个 —— `collect`、`collect_research`、`translate`、`snapshot`、`freshness`、`acquisition_lifecycle`。

| 项 | 实际 |
|---|---|
| import 改写 | 57 个文件、68 处引用（含 `tests/` 与 `scripts/`） |
| DAG 命令 | `contract` → `python3 -m core.contract`；`freshness` → `python3 -m ingest.freshness` |
| 工作流 | `daily-collect`（collect / event_registry / identity_resolver / acquisition_lifecycle）、`weekly-research`、`test.yml` 与 `benchmark.yml` 的 `py_compile` 路径 |
| 脚本与工具 | `verify_full_pipeline`（3 条）、`evaluate_balance`（`COLLECT` 路径）、CE 目录下 2 个评测脚本 + 3 个 `spec.yaml` |
| 其他 | `Makefile` 的 `collect` / `collect-dry` |
| 守卫增强 | `test_module_hygiene` 的 `SCAN_DIRS` 改为动态包含所有含 `__init__.py` 的包；`_workflow_python_targets` 新增 `python3 -m pkg.mod` 解析（只认本仓库包），避免改成 `-m` 后工作流引用失去校验 |
| 验证 | 1086 用例 / 仅 BL-001；`dag.py plan` 35 无环；根级 `.py` 89 → 77；无产物被改动 |

**发现（预存在行为，非本次引入）**：`ingest/collect.py` 不使用 argparse，只检查 `sys.argv` 中是否含 `--dry-run` / `--limit=N`，
因此 `python3 -m ingest.collect --help` **不会退出，而是直接执行真实采集**。`-m` 执行与直接执行在参数语义上等价（argv 仍含相同标志），
但排查时不要用 `--help` 做冒烟；请用 `python3 -c "import ingest.collect"` 或 `dag.py plan`。

### 10.3 P1-3 执行记录

移动：`engine/` 16 个、`decision/` 20 个（`deployment_risk` / `deployment_trend` / `deployment_verification` 按确认归入 `decision/`）。
`decision/` 包在本批与 `decision.py` 迁移同一动作中创建，未出现空包窗口。

| 项 | 实际 |
|---|---|
| import 改写 | 69 个文件 |
| DAG 命令 | 32 条节点命令改为 `-m pkg.mod`（含 `shards_check` 的 `--check` 参数保留） |
| 工作流 | `daily-collect` / `benchmark` / `intelligence-contract` / `knowledge-graph` / `deploy-*` / `deployment-verification` / `test.yml`（含 `py_compile` 路径与内联契约断言字符串） |
| 路径触发 | `knowledge-graph.yml` 的 `paths:` 由 `knowledge_graph.py` 改为 `engine/knowledge_graph.py`（漏改会导致该工作流永不触发） |
| 脚本 | `verify_full_pipeline` 32 条、`build_worker_dist` 的 `intelligence_shards.py` 路径 |
| 前端提示 | `intelligence.html` / `executive_terminal.html` 的空状态提示改为 `python3 -m engine.intelligence` / `decision.executive_terminal` |
| 验证 | 1086 用例 / 仅 BL-001；`dag.py plan` 35 无环；包级依赖 `decision→core 25`、`engine→core 23`、`ingest→core 8`、`root→core/engine/decision`，**无反向边、无环**；根级 `.py` 77 → 41 |

**发现的漏点（已修）**：`unittest.mock.patch("模块名.属性")` 用的是**字符串**而非 import 语句，
11 处 `patch("deployment_verification.urllib...")` 未被 import 改写覆盖，导致 10 个用例报
`ModuleNotFoundError`。教训：迁移模块时必须同时全仓 grep `patch("<模块名>.`，这类引用编译期发现不了。

### 10.4 P1-4 执行记录

移动 40 个模块：`governance/` 23、`review/` 7、`p2/` 6、`publish/` 4；`review/` 包与 `review.py` 同一步迁入。
根目录只剩 `dag.py`。

| 项 | 实际 |
|---|---|
| import 改写 | 62 个 .py 文件 |
| DAG | 35 节点全部为 `-m pkg.mod`（仅 3 条 `scripts/*.py` 保持脚本形式） |
| 工作流 | `benchmark` / `daily-collect` / `test.yml` 的裸命令、`py_compile` 路径 |
| 脚本 | `verify_full_pipeline` 17 条、`replay_compare_gate` 的 `replay_framework.py` 路径 |
| 文档 | `README.md`（目录表重写为 8 包 + `dag.py`）、`CLAUDE.md`（关键文件路径 + 新增「代码分层」节）、`PRODUCTION_REPLAY.md` / `HUMAN_REVIEW.md` / `EVALUATION.md` 共 4 条命令 |
| `Makefile` | 仅 `collect` / `collect-dry` 两个 python 目标，P1-2 已改完，无需再动 |
| 验证 | 1086 用例 / 仅 BL-001；`dag.py plan` 35 无环；包级依赖与设计一致、无环；根级 `.py` 41 → 1 |

**本批最大漏点：workflow 内联 python 的 import**。前几批的改写脚本只扫 `.py` 文件，
`daily-collect.yml` / `test.yml` 里 heredoc 中的 `from p2_import_feedback import ...`（以及
`from contract import ...`、`from second_brain import ...` 等 15 处）全部漏改。
`test_inline_workflow_contracts` 只执行了其中一段，所以只报了 1 个失败，
其余 14 处会在 CI 上静默炸。**结论：迁移批次的改写脚本必须覆盖 `.yml` 内联 python，且内联契约测试要尽量覆盖所有 heredoc 步骤。**

**文档债已单独清理（2026-12-25）**：11 份文档、70 行叙述性旧模块名已改为包路径（`intelligence.py` → `engine/intelligence.py` 等），
`docs/P1_LAYERING_PLAN.md` 作为迁移映射记录保持原样不退改。补充两点核实：

- `run_collect.py` 正文引用实际只有 1 处（`CLAUDE.md` 的"上游旧版已归档"说明，属历史事实，保留）；
  早前统计的"6 处"是把 `archive/` 一并计入所致。
- 无法解析的 `.py` 引用归零：`signal.py`、`run_collect.py`、`event_lifecycle.py` 三处都是**有意保留的历史叙述**（重命名记录 / 归档说明 / 审计结论"该文件不存在"）。
- 复用规则：替换时须排除已带目录前缀的引用（`tests/`、`scripts/`、8 个包目录），否则会二次套壳。

## 10.5 P1 整体完成状态

| 项 | 迁移前 | 迁移后 |
|---|---|---|
| 根级 `.py` | 89 | 1（`dag.py`） |
| 包 | 0 | 8（core / ingest / engine / decision / governance / review / p2 / publish） |
| 根级路径锚点 `Path(__file__)` | 71 处 | 0（统一 `from core.paths import ROOT`） |
| `core → decision` 反向依赖 | 存在 | 已断开 |
| 包级循环依赖 | — | 无 |
| 测试 | 1086 / 1 红（BL-001） | 1086 / 1 红（BL-001，无新增） |
| 数据产物 | 根目录 | **未动**（代码与产物解耦） |

回滚方式：四个批次各自是独立的 `git mv` + import 改写集合，可按 P1-4 → P1-2 逆序单批 revert。

## 11. 验收判据

```bash
python3 -m unittest discover tests/        # 1086 tests，仅 test_resolution_benchmark 1 红
python3 dag.py plan                        # count=35, acyclic=true
find . -maxdepth 1 -name "*.py"            # 仅 dag.py
git grep -nE "^import (contract|intelligence|decision|claims|radar)$"   # 应为空
python3 -m py_compile <新路径清单>          # 通过
python3 scripts/verify_full_pipeline.py --collect-limit 3   # 端到端冒烟（需网络）
```

补充判据（结构性）：

1. 8 个包的跨包依赖只允许指向"更下层"，包级图无环（可用 `dag.py` 之外的小脚本复核）。
2. `core/` 不 import 任何其它内部包。
3. 根目录不再出现任何业务 `.py`。

## 12. 风险清单

| 风险 | 后果 | 控制 |
|---|---|---|
| 71 处锚点漏改 | 产物写进包目录 / 读不到 `data.json`，且**不报错** | P1-1 只做这一件事；迁移后用 `ls engine/*.json` 断言无新产物 |
| 新旧模块并存 | `import` 命中旧文件，测试假绿 | 每批 `find . -maxdepth 1 -name "*.py"` 校验 |
| `-m` 执行与脚本执行差异 | `sys.path[0]` 由脚本目录变为 cwd | 所有 CI/dag 的 cwd 都是仓库根，已核验 |
| 工作流内联断言字符串 | `test.yml` 的契约检查步骤红，且不是 ImportError，容易误判 | 第 7 节已列出 3 条字符串 |
| 148 条测试 import 漏改 | 大面积 ImportError | 快速失败，易发现；建议用脚本按映射表批量替换 |
| 包名遮蔽标准库 | 历史事故重演 | 8 个包名已核验无冲突；`test_module_hygiene` 扫描目录需同步扩展 |
| **包目录遮蔽同名模块** | 空包抢在 `.py` 之前被导入，报 `cannot import name`（本次已实际触发） | 见 §10.1：`decision/`、`review/` 延后到模块迁入时再建；每批先跑 import 冒烟 |
| **`mock.patch("模块名.属性")` 字符串引用** | 编译期发现不了，只在跑测试时炸（本次 P1-3 触发 10 个用例） | 每批迁移后 grep `patch("<模块名>.` 与 `find_spec("<模块名>")` |
| **workflow `paths:` 过滤** | 改名后工作流静默不再触发（无报错） | 每批检查各 yml 的 `paths:` 是否含被移动的文件名 |
| 与每日数据漂移交织 | 测试红分不清是迁移还是数据导致 | 迁移期间只允许出现 BL-001 一条红；其余红一律视为回归 |

## 13. 已确认的三点（2026-12-24 定稿）

1. **`deployment_*` 归入 `decision/`** —— 已确认，P1-3 已执行。备选方案（留 `governance/` 并让 `daily_risk_radar` 读产物）不采用。
2. **`p2` 包名**保留原名 —— 已确认，不改 `brief` / `product`。
3. **薄工具模块**（`robust_matrix.py`、`promote_reviews.py` 等）**全部进包** —— 已确认，无根级残留。
