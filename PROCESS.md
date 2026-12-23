# PROCESS.md — 项目进度与交接账本

> 每次会话开始前请先阅读本文件与 `AGENTS.md`；每个 Phase 验收通过后必须先更新本文件，再执行原子 `git commit`。

---

## 1. 阶段总览（Phase 0 – Phase 7）

| Phase | 阶段名称 | 状态 | 后端测试 | 前端测试 | 关键产出 | Git Commit |
| :---: | :--- | :---: | :---: | :---: | :--- | :--- |
| **Phase 0** | 初始化、五文档规范体系与 Monorepo 脚手架 | `Completed` | `1 passed` (0.48s) | `1 passed` + `build OK` | 5-Doc 体系 + 后端/前端骨架 + 烟雾测试 | Phase 0 initial commit |
| **Phase 1** | 公共时基、几何/物理层引擎与理论解析上限 | `Pending` | — | — | `core/`, `phy/`, `plugins/`, `analytics/` | — |
| **Phase 2** | AIS 协议引擎（ITU-R M.1371-6） | `Pending` | — | — | `protocols/ais/` | — |
| **Phase 3** | ASM 协议引擎（ITU-R M.2092-2 Annex 3） | `Pending` | — | — | `protocols/asm/` | — |
| **Phase 4** | VDE-TER 协议引擎（ITU-R M.2092-2 Annex 4） | `Pending` | — | — | `protocols/vde_ter/` | — |
| **Phase 5** | VDE-SAT 协议引擎（ITU-R M.2092-2 Annex 5） | `Pending` | — | — | `protocols/vde_sat/` | — |
| **Phase 6** | 全栈耦合仲裁、预设场景、扫参引擎与 FastAPI | `Pending` | — | — | `coupling/`, `scenarios/`, `sweep/`, `api/` | — |
| **Phase 7** | React + ECharts 交互式可视化工作台 | `Pending` | — | — | `frontend/src/{api,stores,components,charts}` | — |

---

## 2. Phase 0 执行记录

- **标准原件核验**：已逐表查阅 `docs/standards/` 中两份 2026 年 2 月版 PDF 原件：
  - `R-REC-M.1371-6-202602-I!!PDF-E.pdf`（156 页）：已核对 Tables 1–7, 12–16, 21–22, 36–41 与 Annex 1/2/3/6 关键条款。
  - `Recommendation ITU-R M.2092-2 (022026) Technical characteristics for VHF data exchange system in th.pdf`（159 页）：已核对 Tables 4–19, 21, 23–34, 35–51, 53–69, 72–91 及默认 Slotmap 图示（Figs. 27–28, 52–54）与 Annex 1–6 条款。
- **关键标准勘误记录**：
  - M.2092-2 Table 69 Field 3 中 Channel Pair E 上行信道 `1224` 印刷频率为 `157.2625 MHz`，而 Table 64（标准频段汇总表）与 RR Appendix 18 正确值为 `157.2125 MHz`（1024+1084）。本项目统一采信 Table 64 的 `157.2125 MHz`。
- **关键架构决策**：
  - 后端使用 `uv` + Python 3.12（兼容 `>=3.11`），内置 `FastAPI`, `Pydantic v2`, `NumPy`, `SciPy`, `PyYAML`, `pytest`, `pytest-cov`, `httpx`。
  - 前端使用 `React 18` + `TypeScript (strict)` + `Vite` + `Tailwind CSS` + `ECharts` + `Vitest` + `@testing-library/react`。
  - 严格锁定协议时隙级 DES + PHY 链路预算/PER 抽象粒度，不做逐采样点基带波形仿真。

- **烟雾测试与构建验证（全绿）**：
  - 后端：`uv run --directory backend --offline pytest -v` → **1 passed** (`tests/test_smoke.py::test_health_endpoint_smoke`, 0.48s, Python 3.12.13, FastAPI 0.168.4, Pydantic 2.14.4, NumPy 2.5.5, SciPy 1.18.1)。
  - 前端：`npm --prefix frontend test` → **1 passed** (`src/App.test.tsx`, Vitest 2.1.9, 445ms)；`npm --prefix frontend run build` → `tsc && vite build` **成功**（291ms）。
- **版本控制策略**：
  - `.gitignore` 已排除 `.venv/`、`frontend/node_modules/`、`frontend/dist/`、`__pycache__/` 及版权受限的 `docs/standards/*.pdf`（本地保留 `docs/standards/` 原件并通过 `.gitkeep` 占位）。

---

## 3. 已知限制与建模假设

1. **物理层抽象**：采用时隙级功率、$C/(N_0+I_0)$、同频捕获与 Step/Sigmoid PER 映射，不执行逐采样点调制解调与 Turbo 迭代译码。
2. **UTC 同步假设**：默认各船载终端具备直接 UTC 同步（±100 µs 内），暂不仿真全网无 GNSS 时的多级信号灯（Semaphore）时钟漂移。
3. **卫星轨道默认几何**：默认 600 km 圆轨道 LEO 过境几何，后续可通过自定义星历或仰角轨迹配置扩展。

---

## 4. 下一阶段（Phase 1）新会话启动检查项

- [ ] 阅读 `AGENTS.md` 与本文件，确认 Phase 0 Commit Hash 与测试基线。
- [ ] 运行 `uv run --directory backend pytest -v` 与 `npm --prefix frontend test` 确认基线全绿。
- [ ] 阅读 `SPEC.md` 第 1、3、4 节及 `IMPLEMENT.md` 中 Phase 1 任务与 TDD 测试清单。
- [ ] 严格遵循 Red → Green → Refactor，先在 `backend/tests/test_phase1_*.py` 中编写标准表项、LEO 几何/PFD、Table 59/61 链路预算、捕获/PER 与理论解析上限的失败测试，再实现 `core/`, `phy/`, `plugins/`, `analytics/`。
- [ ] 完成后确保 Phase 1 覆盖率 ≥ 85%，更新 `PROCESS.md` 并执行 `feat(core-phy): ...` 原子提交。
