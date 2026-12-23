# PROCESS.md — 项目进度与交接账本

> 每次会话开始前请先阅读本文件与 `AGENTS.md`；每个 Phase 验收通过后必须先更新本文件，再执行原子 `git commit`。

---

## 1. 阶段总览（Phase 0 – Phase 7）

| Phase | 阶段名称 | 状态 | 后端测试 | 前端测试 | 关键产出 | Git Commit |
| :---: | :--- | :---: | :---: | :---: | :--- | :--- |
| **Phase 0** | 初始化、五文档规范体系与 Monorepo 脚手架 | `Completed` | `1 passed` (0.48s) | `1 passed` + `build OK` | 5-Doc 体系 + 后端/前端骨架 + 烟雾测试 | `dd35c6d` |
| **Phase 1** | 公共时基、几何/物理层引擎与理论解析上限 | `Completed` | `24 passed` (0.61s, **99% cov**) | `1 passed` + `build OK` | `core/`, `phy/`, `plugins/`, `analytics/` | `ec559e8` |
| **Phase 2** | AIS 协议引擎（ITU-R M.1371-6） | `Completed` | `36 passed` (1.85s, **94% AIS cov**) | `1 passed` + `build OK` | `protocols/ais/` | `feat(ais)` (本阶段提交) |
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

- **Commit Hash**：`ec559e8`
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

## 4. Phase 2 执行记录（AIS 协议引擎，ITU-R M.1371-6）

- **交付文件清单**：
  - `backend/src/vdes_sim/protocols/ais/reporting.py`（Tables 1–2 动态上报间隔、30 s 航向均值转向检测、20 s 恢复保持、3 min 降速延迟、走锚判定与 Class B "SO" 4 帧 `<50% / ≥65%` 迟滞器）
  - `backend/src/vdes_sim/protocols/ais/slot_selection.py`（2250 槽双信道 `AisFrameMap`、120 NM 5 级意定复用 Rule 1→5、最远台站优先、1 帧复用排除、邻槽 ±1 与异信道同槽禁选、3 min 静默超时、跨层 `SlotStateView` 导出）
  - `backend/src/vdes_sim/protocols/ais/access.py`（`SotdmaController` 1 min 监听 → ITDMA 首帧 Msg 3 → SOTDMA 连续 Msg 1 及 `TMO ∈ [3,7]` 归零换槽、`Rr<2` ITDMA 与 RI 变更重排；`RatdmaController` SI=150 p-persistent 概率递升至 100% + 20 slots/frame 上限 + 寻址 Msg 6/12 4 s 重传最多 3 次；`FatdmaReservation` 120 NM + Msg 4 前提校验；`CstdmaController` 10 CP 载波侦听 + `[-107, -77] dBm` 动态门限 + Msg 20 不可用排除；`MssaMsg27Controller` CH75/76 3 min 交替 + MSSA 避让 + Msg 4/23 区域禁用与 3 min 超时恢复）
  - `backend/src/vdes_sim/protocols/ais/engine.py`（实现 `ProtocolEngine` ABC 的 `AisProtocolEngine` 及向量化 `run_ais_standalone_simulation` 独立仿真包装器）
  - `backend/src/vdes_sim/protocols/ais/__init__.py`
  - `backend/tests/test_phase2_ais.py`（12 项单元、协议合规与密集负载集成测试）
- **严格 TDD 验证结果**：
  - **Red**：先编写 `tests/test_phase2_ais.py` 运行 `pytest` 确认因模块尚未实现报 `ModuleNotFoundError` 失败。
  - **Green & Refactor**：
    - Phase 2 验收：`uv run --directory backend --offline pytest tests/test_phase2_ais.py -v --cov=vdes_sim.protocols.ais --cov-report=term-missing` → **12 passed**，包总语句覆盖率 **94%**（1338 stmts, 83 missed；`__init__.py` 100%、`reporting.py` 98%、`engine.py` 95%、`slot_selection.py` 93%、`access.py` 92%，全部超过 ≥ 85% 及关键状态机 ≥ 90% 门槛）。
    - 全量后端回归：`uv run --directory backend --offline pytest -v` → **36 passed (1.85s)**。
    - 前端回归：`npm --prefix frontend test` → **1 passed**；`npm --prefix frontend run build` → `tsc && vite build` **成功 (347ms)**。
- **关键标准数值验证基准**：
  - **动态上报与迟滞（Tables 1–2, § A2-4.3.1）**：验证 Class A 锚泊 `180 s` / 走锚 `10 s` / 0–14 kn `10 s`（转向 `3 1/3 s`）/ 14–23 kn `6 s`（转向 `2 s`）/ >23 kn `2 s`、降速维持满 `180 s` 才降频；Class B "SO" 连续 4 帧 `<50%` 降频（`15→30 s`, `5→15 s`）、单帧 `≥65%` 不恢复、连续 4 帧 `≥65%` 恢复。
  - **120 NM 5 级意定复用（§ A2-4.4.1, Figs. 20–21）**：严格验证 Rule 1→2→3→4→5 优先级递进、Rule 2 最远台站优先（90 NM 优于 30 NM）、被复用台站 1 帧（2250 槽）排除、≤120 NM 基站与无位置台站不可复用、>120 NM 基站视为 FREE、以及异信道同槽与 ±1 邻槽硬排除。
  - **接入机制与边界**：验证 SOTDMA 1 min 监听静默、首帧 6 条 ITDMA Msg 3 (`keep_flag=True`, 末条 `slot_increment=0`)、`TMO ∈ [3,7]` 归零重选且 `slot_offset > 0`；RATDMA 初始概率 `100/RTCSC ≤ 25%` 且末候选必达 100%、单帧 20 slots 上限拦截及跨帧清零、寻址 Msg 6 4 s 重传 3 次（共 4 发）与 Msg 7 VDL ACK 闭环；Class B "CS" 10 CP、动态 CS 门限精确钳位 `[-107, -77] dBm` 与全忙放弃；Msg 27 CH75/76 3 min 无漂移交替（每信道 6 min）与基站 Msg 4+23 禁用及 3 min (`6750` 槽) 自动恢复。
  - **密集负载与确定性**：相同 `seed` 两次独立仿真输出逐字段完全一致；120 艘混合船（90 Class A + 30 Class B SO）3 分钟仿真在亚秒级完成，信道负载与 PDR 符合物理预期。
- **关键工程决策**：
  - **MSSA Msg 27 名义节拍无漂移**：`MssaMsg27Controller` 在选槽后按名义周期 `self._next_due_global += 6750` 推进，避免在每次 150 槽 MSSA 搜索窗内随机偏置导致的长期累积漂移，严格满足 § A3-2.3.4 每信道 6 min 周期。
  - **CSTDMA 同槽先听后发建模**：`AisProtocolEngine.on_slot_start` 先收集同槽非 CS 提案（Class A / Class B SO / Shore），再对处于 CP 的 Class B "CS" 终端计算来自本槽所有非 CS 发射机的总接收功率并与 `[-107, -77] dBm` 动态门限比较，真实还原 Annex 6 `[833, 1979] µs` 载波侦听与 `TA = 2083 µs` 发射的先听后发时序（且允许两个 CS 站选到同一空闲 CP 时发生真实 CS-to-CS 冲突）。
  - **向量化分组路径损耗**：`run_ais_standalone_simulation` 按接收端唯一天线高度分组调用 `terrestrial_path_loss_db`，保持全向量化无逐链路 Python 循环。

---

## 5. 已知限制与建模假设

1. **物理层抽象**：采用时隙级功率、$C/(N_0+I_0)$、同频捕获与 Step/Sigmoid PER 映射，不执行逐采样点调制解调与 Turbo 迭代译码。
2. **UTC 同步假设**：默认各船载终端具备直接 UTC 同步（±100 µs 内），暂不仿真全网无 GNSS 时的多级信号灯（Semaphore）时钟漂移。
3. **卫星轨道默认几何**：默认 600 km 圆轨道 LEO 过境几何，后续可通过自定义星历或仰角轨迹配置扩展。
4. **地面海面传播模型**：默认 `maritime_two_ray` 采用 FSPL 与两径海面反射渐近线切换叠加超视距绕射衰减（`0.6 dB/km` beyond $d_{\text{RLOS}}$），用于代表典型 20–50 NM 海上 VHF 传播特征；后续可通过 `BasePropagationModel` 插件替换为 ITU-R P.1546-6 查表或对数正态阴影包装器。
5. **AIS 转向插报抽象**：当前 Class A / Class B SO 在 `DynamicReportingController` 触发转向（>5° vs 30 s 均值、>20 s 恢复）后立即缩短有效上报间隔并由 `SotdmaController` 重排发射节拍；在后续全栈耦合中可直接复用该上报间隔控制器，无需重复维护航向历史。

---

## 6. 下一阶段（Phase 3）新会话启动检查项

- [ ] 阅读 `AGENTS.md` 与本文件，先用 `git log -n 3 --oneline` 确认 Phase 2 实际 Commit Hash 并在 Phase 3 收尾时回填至第 1 节表格。
- [ ] 运行 `uv run --directory backend --offline pytest -v` 与 `npm --prefix frontend test` 确认基线全绿（36 backend + 1 frontend）。
- [ ] 阅读 `SPEC.md` 第 2.2 节及 `IMPLEMENT.md` 中 Phase 3 任务与 TDD 测试清单（必要时回查 `Recommendation ITU-R M.2092-2 (022026)...pdf` Annex 3 原文，重点核对 Tables 7, 15–19, 21, 23–28 及 § A3-4.5.3, § A3-4.5.7, § A3-5.3, § A3-6.4–6.5）。
- [ ] 严格遵循 Red → Green → Refactor，先编写 `backend/tests/test_phase3_asm.py` 覆盖：Link ID 1–7 净荷与 Link ID 4 卫星 8 ms 保护、5 级 AIS 保护候选时隙（SI=235, ≥8 候选）、p-persistent RATDMA（最大初始概率 12%, `RTCSC + RTA ≥ 8`）、MITDMA 最多 15 块同信道链式预约 + 最后 3 块通告 Msg 5 (Link ID 5) ACK + Block 0 强制重发选择性重传（最多 3 次）、单信道 `50 新发 + 22 重传 slots/min` 限流、以及 Table 21 `<10% (1×) / 10–30% (2×) / >30% (3×)` Mandatory Quiet Time。
- [ ] 复用 Phase 1 产出的 `LINK_ID_SPECS`, `ASM_*` 常量、`SlotStateView`, `ProtocolEngine` ABC 与 `phy.medium.evaluate_vdes_reception`，并无缝兼容 Phase 2 `AisProtocolEngine.get_slot_occupancy_view()` 输出的 AIS1/AIS2 槽位状态视图。
- [ ] 完成后确保 `vdes_sim.protocols.asm` 覆盖率 ≥ 85%（关键状态机 ≥ 90%），更新 `PROCESS.md` 并执行 `feat(asm): ...` 原子提交。
