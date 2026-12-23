# PROCESS.md — 项目进度与交接账本

> 每次会话开始前请先阅读本文件与 `AGENTS.md`；每个 Phase 验收通过后必须先更新本文件，再执行原子 `git commit`。

---

## 1. 阶段总览（Phase 0 – Phase 7）

| Phase | 阶段名称 | 状态 | 后端测试 | 前端测试 | 关键产出 | Git Commit |
| :---: | :--- | :---: | :---: | :---: | :--- | :--- |
| **Phase 0** | 初始化、五文档规范体系与 Monorepo 脚手架 | `Completed` | `1 passed` (0.48s) | `1 passed` + `build OK` | 5-Doc 体系 + 后端/前端骨架 + 烟雾测试 | `dd35c6d` |
| **Phase 1** | 公共时基、几何/物理层引擎与理论解析上限 | `Completed` | `24 passed` (0.61s, **99% cov**) | `1 passed` + `build OK` | `core/`, `phy/`, `plugins/`, `analytics/` | `ec559e8` |
| **Phase 2** | AIS 协议引擎（ITU-R M.1371-6） | `Completed` | `36 passed` (1.85s, **94% AIS cov**) | `1 passed` + `build OK` | `protocols/ais/` | `5b78c0d` |
| **Phase 3** | ASM 协议引擎（ITU-R M.2092-2 Annex 3） | `Completed` | `46 passed` (2.11s, **95% ASM cov**) | `1 passed` + `build OK` | `protocols/asm/` | `881c9c3` |
| **Phase 4** | VDE-TER 协议引擎（ITU-R M.2092-2 Annex 4） | `Completed` | `56 passed` (2.54s, **94% VDE-TER cov**) | `1 passed` + `build OK` | `protocols/vde_ter/` | `feat(vde-ter)` (本阶段提交) |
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

- **Commit Hash**：`5b78c0d`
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

## 5. Phase 3 执行记录（ASM 协议引擎，ITU-R M.2092-2 Annex 3）

- **Commit Hash**：`881c9c3`
- **交付文件清单**：
  - `backend/src/vdes_sim/protocols/asm/slot_selection.py`（Tables 25–33 消息 ID 0–7 与应用数据位宽表、Link ID 1–7 单包匹配与 Link ID 4 卫星 8 ms 保护校验、`AsmFrameMap` 双信道帧图及滚动 2250 槽每信道负载计量、Msg 7 Link ID 5 FATDMA 120 NM 预留、§ A3-4.5.3 / Fig. 16 五级 AIS 保护候选时隙筛选与多时隙连续块校验）
  - `backend/src/vdes_sim/protocols/asm/ratdma.py`（Table 19 / Fig. 17 p-persistent RATDMA 状态机：`SI = 235`、初始 `RTCSC ≥ 8`、最大初始发射概率 `12%`、`RTPI = (100 - RTP2) / RTCSC`、外部占用时自动补齐维持 `RTCSC + RTA ≥ 8` 与末候选必发保障）
  - `backend/src/vdes_sim/protocols/asm/mitdma.py`（Table 20 38-bit MITDMA 通信状态、Tables 27/29 自动分段最多 15 块、`Block 0` 强制 1-slot RATDMA、同信道链式预约 `[20, 255]` 步长、寻址链最后 3 块重复通告 1-slot Msg 5 ACK 槽位、Table 31 16-bit ACK/NACK 掩码编解码、§ A3-6.5.2 / Table 23 强制重发 `Block 0` 的选择性重传及最多 3 次重传 / 超 22 slots/min 放弃机制）
  - `backend/src/vdes_sim/protocols/asm/rate_control.py`（§ A3-5.3 单信道独立滑动 1 分钟 `50 新发 + 22 重传 slots/min` 限流器、Table 21 `<10% (1×) / 10–30% (2×) / >30% (3×)` Mandatory Quiet Time 计算与计时器）
  - `backend/src/vdes_sim/protocols/asm/engine.py`（实现 `ProtocolEngine` ABC 的 `AsmProtocolEngine`、ASM1/ASM2 双信道交替与同信道 ACK/MITDMA、支持 `ctx.shared_ledger` 与 Phase 2 `AisProtocolEngine.get_slot_occupancy_view()` 跨层接入、以及向量化 `run_asm_standalone_simulation` 独立仿真包装器）
  - `backend/src/vdes_sim/protocols/asm/__init__.py`
  - `backend/tests/test_phase3_asm.py`（10 项协议合规、边界条件、跨层协同与密集负载测试）
- **严格 TDD 验证结果**：
  - **Red**：先编写 `tests/test_phase3_asm.py` 运行 `pytest` 确认因模块尚未实现报 `ImportError` 失败。
  - **Green & Refactor**：
    - Phase 3 验收：`uv run --directory backend --offline pytest tests/test_phase3_asm.py -v --cov=vdes_sim.protocols.asm --cov-report=term-missing` → **10 passed (1.36s)**，包总语句覆盖率 **95%**（1315 stmts, 64 missed；`__init__.py` 100%、`slot_selection.py` 97%、`ratdma.py` 96%、`rate_control.py` 96%、`engine.py` 95%、`mitdma.py` 93%，全部远超 ≥ 85% 及关键状态机 ≥ 90% 门槛）。
    - 全量后端回归：`uv run --directory backend --offline pytest -v` → **46 passed (2.11s)**。
    - 前端回归：`npm --prefix frontend test` → **1 passed**；`npm --prefix frontend run build` → `tsc && vite build` **成功 (330ms)**。
- **关键标准数值验证基准**：
  - **Link ID 1–7 与净荷（Tables 7, 18, 24, 26–32）**：核对全部 7 个 Link ID 时隙数、FEC 输出字节、32-bit CRC、$C/(N_0+I_0)$ 门限、Link ID 4 卫星上行 **8.0 ms** 保护时间（对比地面 0.83 ms）以及 Msg 1–4 精确应用数据位宽上限。
  - **5 级 AIS 保护候选时隙（§ A3-4.5.3, Fig. 16）**：验证 `SI = 235` 下 Rule 1→2→3→4→5 逐级累积至 `≥ 8` 即停止、不越级引入更低规则槽位、不足 8 候选返回重排、多时隙连续块逐槽校验，以及直接消费 Phase 2 `AisFrameMap.to_slot_state_view()` 避开 AIS `UNAVAILABLE` 槽位。
  - **p-persistent RATDMA（Table 19, Fig. 17）**：验证初始 `RTPS = min(12%, 100/RTCSC)`、逐次未发按 `RTPI = (100 - RTP2)/RTCSC` 递增、外部台站抢占候选槽触发 `RTCSC + RTA < 8` 时在 `[current, RTES]` 内自动补槽、以及末候选槽保底发射。
  - **MITDMA 链与选择性重传（Tables 20, 23, 31, Figs. 21–22）**：验证 10 块（8192 bits）与 15 块上限分段（超 15 块报错）、Block 0 强制 1-slot RATDMA、全链锁定同一 ASM 信道、步长 `[20, 255]`、最后 3 块（TBC 3/2/1）通告同一 1-slot Msg 5 ACK 槽（Link ID 5 同信道）、丢失 Block 3 & 7 后仅重传 `[0, 3, 7]`（强制含 Block 0）、以及最多 3 次重传上限。
  - **50+22 限流与 1×/2×/3× 静默期（§ A3-5.3, § A3-6.5.2, Table 21）**：验证单信道 50 新发 slots/min 上限、ASM1/ASM2 独立配额、22 重传 slots/min 独立配额及超 22 slots 放弃选择性重传、以及 5% (`1×`) / 10%–30% (`2×`) / 35% (`3×`) 负载下单发与 MITDMA 链静默时长严格等于 `slots * multiplier` 秒。
  - **确定性与密集仿真**：相同 `seed` 两次 2 分钟独立仿真逐字段一致；50 艘船 200 条 3-slot ASM 并发仿真在亚秒级完成，正确触发同频碰撞与静默期。
- **关键工程决策**：
  - **静默期站级实施与上取整槽位**：依据 § A3-5.3.1 原文（"the ASM station shall wait for a specific time before additional transmission can be scheduled"），`AsmRateController` 对站级下一次调度施加 Mandatory Quiet Time，并以 `math.ceil(quiet_s / SLOT_DURATION_S)` 换算槽数确保完整满足 `slots * multiplier` 秒（同时保留精确 `last_quiet_duration_s` 遥测），避免切换 ASM1/ASM2 绕过静默期。
  - **多时隙空中重叠建模**：`run_asm_standalone_simulation` 维护 `active_air` 在空多时隙突发列表，确保 2-slot / 3-slot 突发与后续重叠起始突发在 `evaluate_vdes_reception` 中产生真实同频干扰。

---

## 6. Phase 4 执行记录（VDE-TER 协议引擎，ITU-R M.2092-2 Annex 4）

- **交付文件清单**：
  - `backend/src/vdes_sim/protocols/vde_ter/slotmap.py`（Hexslot=6 / 6 TDMA 信道 / 15 Hexslots per TDMA 帧 / 25 TDMA 帧 = 2250 槽双射坐标换算；默认 Lower Leg PC0 LC 0..11 与 Upper Leg PC1 LC 12..24 槽图 Figs. 27–28；§ A4-4.24 `LogicalChannelUseMap` 连续 3 帧无分配自动释放 + 内部 3 帧保持；§ A4-4.21.1 5 级 AIS/ASM 保护 RAC 选槽；§ A4-4.25 当前 TDMA 帧剩余空闲 DC 槽借用作 RAC）
  - `backend/src/vdes_sim/protocols/vde_ter/acm.py`（25/50/100 kHz 同带宽档 Link ID 11–19 映射与净荷计算；面向 `BaseAcmPolicy` ABC 的 `ThresholdHysteresisAcm` 与 `FixedLinkIdAcm`；§ A4-4.7 未确认字节零丢零重重分片 `refragment_remaining_bytes`；面向 `BaseResourceScheduler` ABC 的 `FifoScheduler` / `ShortestJobFirstScheduler` / `PriorityWeightedScheduler` 与面向 `BaseRacBackoffPolicy` ABC 的 `StandardFixedSiPolicy` / `LoadAdaptiveMacSiPolicy`，均已注册至 `DEFAULT_PLUGIN_REGISTRY`）
  - `backend/src/vdes_sim/protocols/vde_ter/session.py`（`VdeTerTxSession` 与 `VdeTerRxSession` 长报文会话状态机 `#90 → #4 (delay ≥ 1) → #74/#75/#76 (≤ 14 分片) → #13`、Table 38 3 帧冗余 16-bit ACK/NACK 掩码、单分片最多 3 次重传、连续 3 帧无 `#13` 立即中止、EDN 终止与 `mask == 0` ACM 门控）
  - `backend/src/vdes_sim/protocols/vde_ter/engine.py`（实现 `ProtocolEngine` ABC 的 `VdeTerProtocolEngine`：Duplex Fig. 30 / Simplex Fig. 29、BBSC Link ID 11 TBB 广播、岸站控制区内 S2S 中继 Fig. 38 vs 区外船间直接 `#90→#4` 随机选空闲 LC Fig. 37、短消息 `#92` 需 ACK 最多 3 次重传与 `#93` 无 ACK 广播、单船 1-LC 上限与 § A4-4.19.1 本船 AIS 冲突缩减 `#74` 分片数、`enable_idle_lc_borrowing` 开关，及向量化 `run_vde_ter_standalone_simulation`）
  - `backend/src/vdes_sim/protocols/vde_ter/__init__.py`
  - `backend/tests/test_phase4_vde_ter.py`（10 项协议合规、状态机边界、跨层集成与高并发借用增益测试）
- **严格 TDD 验证结果**：
  - **Red**：先编写 `tests/test_phase4_vde_ter.py` 运行 `pytest` 确认因 `vdes_sim.protocols.vde_ter` 尚未实现报 `ModuleNotFoundError` 失败。
  - **Green & Refactor**：
    - Phase 4 验收：`uv run --directory backend --offline pytest tests/test_phase4_vde_ter.py -v --cov=vdes_sim.protocols.vde_ter --cov-report=term-missing` → **10 passed (1.18s)**，包总语句覆盖率 **94%**（1520 stmts, 93 missed；`__init__.py` 100%、`engine.py` 95%、`session.py` 94%、`acm.py` 92%、`slotmap.py` 91%，全部远超 ≥ 85% 及关键状态机 ≥ 90% 门槛）。
    - 全量后端回归：`uv run --directory backend --offline pytest -v` → **56 passed (2.54s)**。
    - 前端回归：`npm --prefix frontend test` → **1 passed**；`npm --prefix frontend run build` → `tsc && vite build` **成功 (338ms)**。
- **关键标准数值验证基准**：
  - **默认 2250 槽图（Figs. 27–28）**：逐槽验证 25 TDMA 帧 × 6 信道 × 15 时隙 = 2250；Lower Leg 为 75 BBSC (LC 0) + 300 RAC (LC 1) + 1750 DC (LC 2/4/6/8/10) + 125 DSCH (LC 3/5/7/9/11)；Upper Leg 为 75 BBSC (LC 12) + 150 RAC (LC 13, TDMA slots 3,5,7,9,11,13) + 150 ASC (LC 14, TDMA slots 4,6,8,10,12,14) + 1750 DC (LC 15..23) + 125 DSCH (LC 16..24)。
  - **LC 释放与当前帧借用边界（§ A4-4.24–4.25）**：验证外部 `#4 (delay=1)` 占用的 LC 经连续 3 帧无续配自动释放；内部占用保持当前帧 + 后续 3 帧；开启 `enable_idle_lc_borrowing=True` 严格仅借用当前 TDMA 帧内空闲 LC 的剩余 DC 槽（5 空闲 LC = 70 槽，1 个占用剩 4 空闲 LC = 56 槽），绝不提前借用下一 TDMA 帧。
  - **5 级 AIS/ASM 保护 RAC 选槽（§ A4-4.21.1）**：验证 Rule 1→2→3→4 累满 8 个候选即停止不引入 Rule 5，不足 8 个返回重排，无缝兼容 `SlotStateView`。
  - **长报文 ARQ、ACM 与重分片（§ A4-4.7, § A4-4.17–4.18, Table 38）**：验证 `tdma_frame_delay=0` 拒绝、丢第 10 分片产生精确掩码 `0x0200`、单帧 `#13` 丢失靠下一帧 `mask_1` 恢复、连续 3 帧丢 `#13` 触发 `aborted_no_ack`、单分片重传超 3 次触发 `aborted_max_retries`、EDN 触发 `aborted_edn`、`mask!=0` 禁止 ACM 变阶、100 kHz 档 `19→18→17→18→19` 及精确字节重分片（216 / 486 / 684 B/frag），以及 ~20 NM 边缘海域端到端实时 ACM 调阶。
  - **单船 1-LC 上限、服务区内外 S2S 与借用增益**：验证单船并发两会话峰值同时占用 LC ≤ 1；验证本船 2 个 AIS 冲突时 `#74` 准确缩减为 12 分片；验证服务区内 S2S 经岸站两跳中继 vs 区外直接 `#90→#4` 分配；40 船高并发突发短消息下 `enable_idle_lc_borrowing=True` 相比关闭 PDR 提升远超 15 个百分点；相同 `seed` 两次仿真 100% 逐字段复现。
- **关键工程决策**：
  - **下行 `#4` ASC 发射帧对齐**：岸站发起 Shore→Ship 下行长会话（含 S2S 中继第二跳）时，在 `#4` 真正经 Upper Leg ASC 发出的当帧 `tdma_frame` 才调用 `tx_sess.on_resource_allocated(alloc, tdma_frame)`，确保发射端与接收船对 `tdma_frame + delay` 的起始 TDMA 帧 100% 同步，消除在 TDMA slot 14 排队引起的跨帧错位。
  - **分片头开销对齐**：M.2092-2 Tables 49–51 列有 14 字节有效字段 + 1 字节保留 Session ID；本引擎沿用 Phase 1 `core/constants.py` 中 `VDE_TER_FRAG_HEADER_BYTES = 14`（加 4 B CRC-32 = 18 B），保证 DES 仿真与 `analytics/bounds.py` 理论解析上限（216 / 486 / 684 B/slot）严格一致。

---

## 7. 已知限制与建模假设

1. **物理层抽象**：采用时隙级功率、$C/(N_0+I_0)$、同频捕获与 Step/Sigmoid PER 映射，不执行逐采样点调制解调与 Turbo 迭代译码。
2. **UTC 同步假设**：默认各船载终端具备直接 UTC 同步（±100 µs 内），暂不仿真全网无 GNSS 时的多级信号灯（Semaphore）时钟漂移。
3. **卫星轨道默认几何**：默认 600 km 圆轨道 LEO 过境几何，后续可通过自定义星历或仰角轨迹配置扩展。
4. **地面海面传播模型**：默认 `maritime_two_ray` 采用 FSPL 与两径海面反射渐近线切换叠加超视距绕射衰减（`0.6 dB/km` beyond $d_{\text{RLOS}}$），用于代表典型 20–50 NM 海上 VHF 传播特征；后续可通过 `BasePropagationModel` 插件替换为 ITU-R P.1546-6 查表或对数正态阴影包装器。
5. **AIS 转向插报抽象**：当前 Class A / Class B SO 在 `DynamicReportingController` 触发转向（>5° vs 30 s 均值、>20 s 恢复）后立即缩短有效上报间隔并由 `SotdmaController` 重排发射节拍；在后续全栈耦合中可直接复用该上报间隔控制器，无需重复维护航向历史。

---

## 8. 下一阶段（Phase 5）新会话启动检查项

- [ ] 阅读 `AGENTS.md` 与本文件，先用 `git log -n 3 --oneline` 确认 Phase 4 实际 Commit Hash 并在 Phase 5 收尾时回填至第 1 节与第 6 节。
- [ ] 运行 `uv run --directory backend --offline pytest -v` 与 `npm --prefix frontend test` 确认基线全绿（56 backend + 1 frontend）。
- [ ] 阅读 `SPEC.md` 第 2.4 节及 `IMPLEMENT.md` 中 Phase 5 任务与 TDD 测试清单（必要时回查 `Recommendation ITU-R M.2092-2 (022026)...pdf` Annex 5 原文，重点核对 Tables 9–11, 56–69, 72, 77–82, 90–91 及 Figs. 51–54）。
- [ ] 严格遵循 Red → Green → Refactor，先编写 `backend/tests/test_phase5_vde_sat.py` 覆盖：频道对 A–F（含 Pair E UL `157.2125 MHz` Table 64 规范值）、3 子帧 810+720+720 = 2250 SBB Slotmap 与半双工/全双工 UL→DL Guard Slot 自动扣减（179 + 1 GS vs 180）、5-slot Link ID 20 与 M.2092-2 变长 `#37/#38`（Link ID 21–24）RAC 接入、MAC `#10` 动态 SI 窗口与 15 min 3 次限流、上行 `#20→#12→#30/#31/#32→#13` 200-burst 滑动窗口 ACK + 续配 + ACM/功控、下行 `#12→#30/#31/#32→#29` 6×5-slot DSCH 3 子帧冗余 ACK、以及 600 km LEO 过境仰角 + PFD 掩模自适应。
- [ ] 复用 Phase 1 产出的 `LINK_ID_SPECS` (Link ID 20–29, 32–34)、`VDE_SAT_*` 常量、`compute_sat_downlink_budget` / `compute_sat_uplink_budget`、`leo_elevation_deg`、`clamp_sat_eirp_to_pfd` 与 `evaluate_vdes_reception`（含扩频 Gold 码干扰抑制），以及 Phase 4 已注册的 `BaseResourceScheduler` / `BaseAcmPolicy` / `BaseRacBackoffPolicy` 插件生态。
- [ ] 完成后确保 `vdes_sim.protocols.vde_sat` 覆盖率 ≥ 85%（关键状态机 ≥ 90%），更新 `PROCESS.md` 并执行 `feat(vde-sat): ...` 原子提交。
