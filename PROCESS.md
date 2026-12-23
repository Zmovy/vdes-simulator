# PROCESS.md — 项目进度与交接账本

> 每次会话开始前请先阅读本文件与 `AGENTS.md`；每个 Phase 验收通过后必须先更新本文件，再执行原子 `git commit`。

---

## 1. 阶段总览（Phase 0 – Phase 7）

| Phase | 阶段名称 | 状态 | 后端测试 | 前端测试 | 关键产出 | Git Commit |
| :---: | :--- | :---: | :---: | :---: | :--- | :--- |
| **Phase 0** | 初始化、五文档规范体系与 Monorepo 脚手架 | `Completed` | `1 passed` (0.48s) | `1 passed` + `build OK` | 5-Doc 体系 + 后端/前端骨架 + 烟雾测试 | `dd35c6d` |
| **Phase 1** | 公共时基、几何/物理层引擎与理论解析上限 | `Completed` | `24 passed` (0.61s, **99% cov**) | `1 passed` + `build OK` | `core/`, `phy/`, `plugins/`, `analytics/` | `feat(core-phy)` (本阶段提交) |
| **Phase 2** | AIS 协议引擎（ITU-R M.1371-6） | `Pending` | — | — | `protocols/ais/` | — |
| **Phase 3** | ASM 协议引擎（ITU-R M.2092-2 Annex 3） | `Pending` | — | — | `protocols/asm/` | — |
| **Phase 4** | VDE-TER 协议引擎（ITU-R M.2092-2 Annex 4） | `Pending` | — | — | `protocols/vde_ter/` | — |
| **Phase 5** | VDE-SAT 协议引擎（ITU-R M.2092-2 Annex 5） | `Pending` | — | — | `protocols/vde_sat/` | — |
| **Phase 6** | 全栈耦合仲裁、预设场景、扫参引擎与 FastAPI | `Pending` | — | — | `coupling/`, `scenarios/`, `sweep/`, `api/` | — |
| **Phase 7** | React + ECharts 交互式可视化工作台 | `Pending` | — | — | `frontend/src/{api,stores,components,charts}` | — |

---

## 2. Phase 0 执行记录

- **Commit Hash**：`dd35c6d`
- **标准原件核验**：已逐表查阅 `docs/standards/` 中两份 2026 年 2 月版 PDF 原件：
  - `R-REC-M.1371-6-202602-I!!PDF-E.pdf`（156 页）：已核对 Tables 1–7, 12–16, 21–22, 36–41 与 Annex 1/2/3/6 关键条款。
  - `Recommendation ITU-R M.2092-2 (022026) Technical characteristics for VHF data exchange system in th.pdf`（159 页）：已核对 Tables 4–19, 21, 23–34, 35–51, 53–69, 72–91 及默认 Slotmap 图示（Figs. 27–28, 52–54）与 Annex 1–6 条款。
- **关键标准勘误记录**：
  - M.2092-2 Table 69 Field 3 中 Channel Pair E 上行信道 `1224` 印刷频率为 `157.2625 MHz`，而 Table 64（标准频段汇总表）与 RR Appendix 18 正确值为 `157.2125 MHz`（1024+1084）。本项目统一采信 Table 64 的 `157.2125 MHz`。
- **关键架构决策**：
  - 后端使用 `uv` + Python 3.12（兼容 `>=3.11`），内置 `FastAPI`, `Pydantic v2`, `NumPy`, `SciPy`, `PyYAML`, `pytest`, `pytest-cov`, `httpx`。
  - 前端使用 `React 18` + `TypeScript (strict)` + `Vite` + `Tailwind CSS` + `ECharts` + `Vitest` + `@testing-library/react`。
  - 严格锁定协议时隙级 DES + PHY 链路预算/PER 抽象粒度，不做逐采样点基带波形仿真。

---

## 3. Phase 1 执行记录（公共时基、物理层引擎与理论解析上限）

- **交付文件清单**：
  - `backend/src/vdes_sim/core/{constants.py, clock.py, types.py, entities.py, __init__.py}`
  - `backend/src/vdes_sim/plugins/{base.py, __init__.py}`
  - `backend/src/vdes_sim/phy/{geometry.py, antenna_pfd.py, link_budget.py, medium.py, __init__.py}`
  - `backend/src/vdes_sim/analytics/{bounds.py, __init__.py}`
  - `backend/tests/{test_phase1_constants_and_core.py, test_phase1_phy.py, test_phase1_analytics.py}`
- **严格 TDD 验证结果**：
  - **Red**：先编写 3 份测试文件确认全部因模块缺失按预期失败。
  - **Green & Refactor**：后端全量 `uv run --directory backend --offline pytest -v --cov=vdes_sim --cov-report=term-missing` → **24 passed (0.61s)**，总语句覆盖率 **99%**（957 stmts, 8 missed；各核心模块覆盖率 96%–100%，远超 ≥ 85% 门槛）。
  - 前端回归：`npm --prefix frontend test` → **1 passed**；`npm --prefix frontend run build` → `tsc && vite build` **成功**。
- **关键标准数值验证基准**：
  - **常量表合规**：逐项验证 M.1371-6 Tables 1, 2, 3, 7, 12, 21 与 M.2092-2 Tables 7–12, 14, 34, 56, 60, 64（全部 Link ID 1–7, 11–19, 20–29, 32–34 与 Pair E UL `157.2125 MHz` 勘误值）。
  - **600 km LEO 几何与 PFD 掩模（M.2092-2 Tables 56–58）**：0°–90° 仰角下斜距（`2829.3 km` → `600.0 km`）、传播时延（`2.00 ms` → `9.44 ms`，3000 km 对应 `10.01 ms`）、最大多普勒（≤ `4.0 kHz`）、星下点偏移角（0°→`66.1°`, 30°→`52.3°`）及 4/50/100/150 kHz 最大卫星 EIRP 与 Table 57 偏差均 ≤ `0.2 dB`；Table 58 在 `-9.4 dBW` (50 kHz) 下 30° 仰角余量准确为 `0.0 dB`。
  - **星地链路预算（M.2092-2 Tables 59 & 61）**：下行（`-10.2 dBW` in 42 kHz, $T_{\text{sys}}=1058.8\text{ K}$, $N_0+I_0=-161.0\text{ dBm/Hz}$）与上行（`6 W`, 含星载 `1.0 dB` 馈损, $T_{\text{sys}}=374.7\text{ K}$）全部 10 组仰角行（0°–90°）与标准表偏差 ≤ `0.3 dB`。
  - **捕获效应与 PER 校准**：AIS 同频捕获边界（`10 dB` C/I）与灵敏度锚点（`-107 dBm @ 20% PER`）精确匹配；VDES Sigmoid PER 在所有 Link ID（含 `Es/N0 = N/A` 的 Link ID 29）的 $C/(N_0+I_0)$ 门限点精确命中 `1% PER`。
  - **理论解析上限（SPEC.md § 4）**：验证 AIS（`12.6 kbps`, 10s 报间隔 `750/375` 艘, 2s `150/75` 艘）、ASM（Link ID 7 `24.2 kbps`, Link ID 3 `33.0 kbps`, 1×/2×/3× 静默期）、VDE-TER 100 kHz（Link ID 17/18/19 单向 `50.4 / 113.4 / 159.6 kbps`, RAC ALOHA `110.36` vs 空闲 LC 借用 `754.15 msgs/min`）、VDE-SAT（UL 21–24: `12.26 / 20.78 / 30.74 / 51.97 kbps`, DL 26+34 `9.24 kbps` / 27+34 `24.52 kbps` / 29 `6.63 kbps`, RAC Link ID 20 `38.63` vs `#37/#38` Link ID 21 `197.55 msgs/min`）。
- **关键工程决策**：
  - 在 `phy/medium.py::evaluate_vdes_reception` 中，同频干扰等效功率谱密度以符号速率 $R_s$ 为基准（`I_co / R_s`），仅对不同扩频码（如 Link ID 25/32 的 Gold 码 SS0/SS1）或扩频接收机抗非扩频干扰施加 $1/\text{SF}$ 抑制因子，确保同码扩频冲突与非扩频冲突严格给出 `SINR = C/I = 0 dB` 而异码扩频获得真实 $10\log_{10}(\text{SF})$ 处理增益。
  - 在 `phy/link_budget.py` 中已注册默认传播插件 `maritime_two_ray` 与 `free_space_leo` 至 `DEFAULT_PLUGIN_REGISTRY`。

---

## 4. 已知限制与建模假设

1. **物理层抽象**：采用时隙级功率、$C/(N_0+I_0)$、同频捕获与 Step/Sigmoid PER 映射，不执行逐采样点调制解调与 Turbo 迭代译码。
2. **UTC 同步假设**：默认各船载终端具备直接 UTC 同步（±100 µs 内），暂不仿真全网无 GNSS 时的多级信号灯（Semaphore）时钟漂移。
3. **卫星轨道默认几何**：默认 600 km 圆轨道 LEO 过境几何，后续可通过自定义星历或仰角轨迹配置扩展。
4. **地面海面传播模型**：默认 `maritime_two_ray` 采用 FSPL 与两径海面反射渐近线切换叠加超视距绕射衰减（`0.6 dB/km` beyond $d_{\text{RLOS}}$），用于代表典型 20–50 NM 海上 VHF 传播特征；后续可通过 `BasePropagationModel` 插件替换为 ITU-R P.1546-6 查表或对数正态阴影包装器。

---

## 5. 下一阶段（Phase 2）新会话启动检查项

- [ ] 阅读 `AGENTS.md` 与本文件，先用 `git log -n 3 --oneline` 确认 Phase 1 实际 Commit Hash 并在 Phase 2 收尾时回填至第 1 节表格。
- [ ] 运行 `uv run --directory backend --offline pytest -v` 与 `npm --prefix frontend test` 确认基线全绿（24 backend + 1 frontend）。
- [ ] 阅读 `SPEC.md` 第 2.1 节及 `IMPLEMENT.md` 中 Phase 2 任务与 TDD 测试清单（必要时回查 `R-REC-M.1371-6-202602-I!!PDF-E.pdf` Annex 2/3/6 原文）。
- [ ] 严格遵循 Red → Green → Refactor，先编写 `backend/tests/test_phase2_ais.py` 覆盖 Class A 动态上报与 3 min 降速延迟、Class B SO 4 帧 <50%/≥65% 迟滞、SOTDMA 生命周期、120 NM 5 级意定复用与邻槽避让、RATDMA p-persistent 与 20 slots/frame 上限、Class B CS CSTDMA 10 CP、以及 CH75/76 Msg 27 MSSA。
- [ ] 复用 Phase 1 产出的 `SimClock`, `SlotRef`, `VesselNode`, `ShoreStation`, `CHANNEL_SPECS`, `AIS_*` 常量、`ProtocolEngine` ABC 与 `phy.medium.evaluate_ais_reception`，严禁重复定义标准常量或修改 Phase 1 外部契约。
- [ ] 完成后确保 `vdes_sim.protocols.ais` 覆盖率 ≥ 85%（关键状态机 ≥ 90%），更新 `PROCESS.md` 并执行 `feat(ais): ...` 原子提交。
