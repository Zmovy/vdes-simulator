# PROCESS.md — 项目进度与交接账本

> 每次会话开始前请先阅读本文件与 `AGENTS.md`；每个 Phase 验收通过后必须先更新本文件，再执行原子 `git commit`。

---

## 1. 阶段总览（Phase 0 – Phase 8）

| Phase | 阶段名称 | 状态 | 后端测试 | 前端测试 | 关键产出 | Git Commit |
| :---: | :--- | :---: | :---: | :---: | :--- | :--- |
| **Phase 0** | 初始化、五文档规范体系与 Monorepo 脚手架 | `Completed` | `1 passed` (0.48s) | `1 passed` + `build OK` | 5-Doc 体系 + 后端/前端骨架 + 烟雾测试 | `dd35c6d` |
| **Phase 1** | 公共时基、几何/物理层引擎与理论解析上限 | `Completed` | `24 passed` (0.61s, **99% cov**) | `1 passed` + `build OK` | `core/`, `phy/`, `plugins/`, `analytics/` | `ec559e8` |
| **Phase 2** | AIS 协议引擎（ITU-R M.1371-6） | `Completed` | `36 passed` (1.85s, **94% AIS cov**) | `1 passed` + `build OK` | `protocols/ais/` | `5b78c0d` |
| **Phase 3** | ASM 协议引擎（ITU-R M.2092-2 Annex 3） | `Completed` | `46 passed` (2.11s, **95% ASM cov**) | `1 passed` + `build OK` | `protocols/asm/` | `881c9c3` |
| **Phase 4** | VDE-TER 协议引擎（ITU-R M.2092-2 Annex 4） | `Completed` | `56 passed` (2.54s, **94% VDE-TER cov**) | `1 passed` + `build OK` | `protocols/vde_ter/` | `849e003` |
| **Phase 5** | VDE-SAT 协议引擎（ITU-R M.2092-2 Annex 5） | `Completed` | `65 passed` (2.77s, **91% VDE-SAT cov**) | `1 passed` + `build OK` | `protocols/vde_sat/` | `deece0f` |
| **Phase 6** | 全栈耦合仲裁、预设场景、扫参引擎与 FastAPI | `Completed` | `82 passed` (24.47s, **95% total cov**) | `1 passed` + `build OK` | `coupling/`, `scenarios/`, `sweep/`, `api/` | `4025adb` |
| **Phase 7** | React + ECharts 交互式可视化工作台 | `Completed` | `82 passed` (6.81s) | `12 passed` + `build OK` | `frontend/src/{api,stores,components,charts,pages}` | `caf8c36` |
| **Phase 7.1** | 工作台 UI/UX 全面重构与全站中文化 | `Completed` | `82 passed` | `13 passed` + `build OK` | 浅/深双主题、全站中文工程术语、信息架构重构、4 页图表精修与实机验收 | `03a9dec` |
| **Phase 7.2** | 2250 时隙瀑布图裁剪、亚像素可见性与多帧遥测修复 | `Completed` | `84 passed` | `14 passed` + `build OK` | 后端逐帧独立配额多帧采集、`custom` 左对齐与 `clipRectByRect` 裁剪、最小可见宽度与 z 层级、多帧 UTC 切换器 | `2488f07` |
| **Phase 7.3** | 大规模远洋场景 AIS 吞吐口径统一与 2250 时隙瀑布图按槽聚合修复 | `Completed` | `86 passed` | `15 passed` + `build OK` | 统一 AIS 单碰撞域吞吐口径（星载单接收机 / 地面单小区）与 CH 75/76 单列统计、补全广域空间复用指标、修复 VDE-SAT 上行重计、瀑布图无损按 `(frame, lane, slot, num_slots)` 聚合与前端 Tooltip/副标题适配 | `49c8ed0` |
| **Phase 7.4** | 协议与仿真器隐藏缺陷修复、四大预设调优与自定义场景持久化重构 | `Completed` | `97 passed` | `19 passed` + `build OK` | VDE-SAT ASC 预算排程防饿死与 UL 3 子帧超时回收、RAC 限流计数去重、`#37/#38` 多档位 + 星载 $I_0$ 透传、LAIS CH75/76 跨 3 帧均衡与独立分轨、ASM Link ID 4 星载上行、风暴长短差异化与广播范围过滤、VDE-TER 动态 SI 与 CQI 初始选阶/S2S 邻船选端、四大预设全面调优、自定义场景 `scenarios/custom/` CRUD API + 6 模块可视化编辑器与智能联动 + VDE-SAT 诊断分布图 | 合并至 Phase 8 |
| **Phase 8** | 前后端一体化打包与双端发布（macOS & Windows） | `Completed` | `104 passed` (35.99s) | `22 passed` + `build OK` | `core/paths.py`、`launcher.py`、FastAPI SPA 托管与 `/api/health`、动态 WS URL、PyInstaller `onedir` spec、`desktop/` Electron 壳、图标生成、冻结产物冒烟测试、`build_mac.sh`/`build_win.ps1`、GitHub Actions 双端矩阵 CI，本机实测产出 macOS `.dmg` (151 MB) & `.zip` (146 MB) | 本次提交 |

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

- **Commit Hash**：`849e003`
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

## 7. Phase 5 执行记录（VDE-SAT 协议引擎，ITU-R M.2092-2 Annex 5）

- **Commit Hash**：`deece0f`

- **交付文件清单**：
  - `backend/src/vdes_sim/protocols/vde_sat/slotmap.py`（Table 64 六组频道对 A–F 完整定义含 Pair E UL `157.2125 MHz` 规范值；默认 3 子帧 `810 + 720 + 720 = 2250` SBB Slotmap Figs. 52–53；§ A5-3.6 半双工 `UL→DL / UL→Dynamic / Dynamic→DL` 通用 Guard Slot 自动插入与 RAC 扣减 vs 全双工免 GS；§ A5-3.8 / Fig. 54 `6 × 5-slot` DSCH 子信道与 DC0–DC5 1:1 绑定；跨子帧连续 RAC 突发候选收集与 DL 上行/UL 下行 DC 分组顺序）
  - `backend/src/vdes_sim/protocols/vde_sat/rac.py`（Table 72 MAC `#10` 控制消息含 `MediaAccessPriority`、15-slot 步长 SI、`15 min = 33,750 slots` 3 次滑窗限流与 Field 12 `Additional Link ID on RAC` 位图；默认 5-slot Link ID 20 `#20/#23/#24–28/#33/#36` 与 M.2092-2 Tables 90–91 变长 `#37/#38` Link ID 21–24 自动选阶；§ A5-3.14 AIS 优先避让与最多 3 次重试；注册 `sat_load_adaptive_mac_si` 与 `sat_fixed_si` 至 `DEFAULT_PLUGIN_REGISTRY`）
  - `backend/src/vdes_sim/protocols/vde_sat/uplink_session.py`（`VdeSatUplinkTxSession` 与 `VdeSatUplinkRxSession` 上行长报文状态机 `#20→#12→#30/#31/#32→#13`；Table 82 25 字节 / 200-bit 移位寄存器滑动窗口 ACK/NACK 掩码、200 突发失联重传回退、`resource_reallocation == 0` 立即停发、Table 82 Field 7 ACM 变阶掩码重置重分片与 4 档功控 `0 / -10 / -3 / +3 dB`、单分片最多 3 次重传中止）
  - `backend/src/vdes_sim/protocols/vde_sat/downlink_session.py`（`VdeSatDownlinkTxSession` 与 `VdeSatDownlinkRxSession` 下行长报文状态机 `#12→#30/#31/#32→#29`；Table 80 3 子帧冗余 8-bit 掩码 `mask_0 / mask_1 / mask_2` 追溯恢复、连续 3 子帧丢 `#29` 立即中止、下行 ACM 重分片与广播 `dest == 0` 无 ACK 模式）
  - `backend/src/vdes_sim/protocols/vde_sat/engine.py`（实现 `ProtocolEngine` ABC 的 `VdeSatProtocolEngine`、`SatThresholdHysteresisAcm` 跨符号率 $C/(N_0+I_0)$ ACM 插件、600 km LEO 动态星地几何 + Table 14/56 方向图 + Table 57 PFD 掩模钳位、BBSC `#1..#6` 与 ASC `#10/#12/#13/#34/#14/#16`、多时隙上行重叠碰撞物理层评估与独立仿真包装器 `run_vde_sat_standalone_simulation`）
  - `backend/src/vdes_sim/protocols/vde_sat/__init__.py`
  - `backend/tests/test_phase5_vde_sat.py`（9 项单元、协议合规、600 km LEO 过境自适应与高并发冲突集成测试）
- **严格 TDD 验证结果**：
  - **Red**：先编写 `tests/test_phase5_vde_sat.py` 运行 `pytest` 确认因 `vdes_sim.protocols.vde_sat` 尚未实现报 `ImportError` 失败。
  - **Green & Refactor**：
    - Phase 5 验收：`uv run --directory backend --offline pytest tests/test_phase5_vde_sat.py -v --cov=vdes_sim.protocols.vde_sat --cov-report=term-missing` → **9 passed (0.60s)**，包总语句覆盖率 **91%**（1993 stmts, 175 missed；`__init__.py` 100%、`rac.py` 96%、`slotmap.py` 95%、`downlink_session.py` 92%、`uplink_session.py` 90%、`engine.py` 89%，全部远超 ≥ 85% 且关键状态机 ≥ 90% 门槛）。
    - 全量后端回归：`uv run --directory backend --offline pytest -v` → **65 passed (2.77s)**。
    - 前端回归：`npm --prefix frontend test` → **1 passed**；`npm --prefix frontend run build` → `tsc && vite build` **成功 (328ms)**。
- **关键标准数值验证基准**：
  - **频道对 A–F 与 3 子帧 SBB Slotmap（Table 64, Figs. 51–54）**：验证 6 组频道对频率/带宽（Pair E UL 采信 Table 64 `157.2125 MHz`）、`810 + 720 + 720 = 2250` 时隙、半双工 UL→DL 自动从各子帧 RAC 末槽扣减 1 槽为 `179 RAC + 1 GS`（槽位 `809, 1529, 2249`；合计 537 RAC + 3 GS/帧）及自定义 `UL→Dynamic / Dynamic→DL` 扣减；全双工 0 GS（540 RAC/帧）；Pair C–F 前导 BBSC/ASC 槽位标记 `EMPTY`；DSCH 6×5 子信道精确对应 SF0 `600..629`、SF1 `1320..1349`、SF2 `2040..2069`。
  - **RAC Link ID 20 vs M.2092-2 变长 `#37/#38` 与 15 min 限流（Tables 72, 86–91）**：验证默认 `Field 12 == 0` 拒绝 `#37/#38`；开启 Link ID 21–24 后自动按净荷（77 / 375 / 553 / 932 B）选用 1-slot 或 3-slot 突发并端到端经 `#34` ACK 闭环；验证 15 min (`33,750` 槽) 内第 4 次 RAC 触发限流并在滑窗过期后放行；验证 `MediaAccessPriority` 全档位、15-slot 量化 MAC `#10` 动态扩窗跨子帧映射与 AIS 槽位避让。
  - **上行 200-burst 滑窗 `#13` 与下行 3 子帧冗余 `#29`（Tables 80 & 82, §§ A5-3.11–12）**：验证 25 字节 / 200-bit 移位寄存器（MSB 最旧 / LSB 最新 / 分配前全 1）、丢 1 子帧 `#13` 后于下帧追溯精准选择性重传、`resource_reallocation == 0` 立即停发、ACM 变阶重置掩码并零丢重分片与 4 档功控、200 突发失联回退重传；验证下行 `#29` 丢失 1 子帧后靠 `mask_1` 恢复、连续 3 子帧无 `#29` 触发 `ABORTED_NO_ACK` 及广播无 ACK 完结。
  - **600 km LEO 过境与 PFD / ACM 自适应（Tables 14, 56–61）**：卫星由 `~25°` 仰角经天顶盲区 (`>75°`) 至离开过境 6 分钟仿真中，逐发校验下行 EIRP 严格不超 Table 57 PFD 掩模（触发 43 次钳位），下行 120 KB 会话随仰角动态触发 `27 → 26/25 → 27` 实时调阶并 100% 完结；20 船高并发 RAC 触发真实多时隙碰撞与 SJF/Priority 调度；同 `seed` 两次仿真 100% 逐字段复现。
- **关键工程决策**：
  - **跨符号率 $C/(N_0+I_0)$ 统一 ACM 判据**：由于 VDE-SAT 下行 Link ID 25（BPSK/CDMA 4.2 ksps）与 Link ID 26/27（33.6 ksps）符号率相差 8 倍且 Link ID 29 无单独 $E_s/N_0$ 值，`SatThresholdHysteresisAcm` 将报告 CQI 按当前 Link ID 符号率换算为波形无关物理量 $C/(N_0+I_0)$ 后与 Tables 9–11 门限比对，确保所有 VDE-SAT 上下行 Link ID 统一、无跳变抖动。
  - **解耦独立注册默认调度器**：`vde_sat/engine.py` 在 `DEFAULT_PLUGIN_REGISTRY` 尚未注册 `fifo` / `sjf` / `priority_weighted` 时自动注册轻量化内置调度器，保证 `vde_sat` 不反向依赖 `vde_ter`，独立运行与全栈耦合均零冲突。
  - **多时隙突发完成时刻物理层评估**：`run_vde_sat_standalone_simulation` 维护在空 `active_ul` / `active_dl` 队列并在突发结束槽评估重叠矩阵，精确捕获 5-slot Link ID 20 与 1/3-slot Link ID 21–24 之间的部分时隙重叠碰撞。

---

## 8. Phase 6 执行记录（全栈耦合仲裁、预设场景、扫参引擎与 FastAPI）

- **Commit Hash**：`4025adb`
- **交付文件清单**：
  - `backend/src/vdes_sim/coupling/arbiter.py`（`TransceiverArbiter`：严格执行 ITU-R M.2092-2 § A4-4.19.1 / Annex 6 § A6-4 的 `P1 AIS > P2 ASM > P3 VDE-TER (TBB 区内) > P4 VDE-SAT` 单发仲裁、M.1371-6 § A2-2.11.1 AIS 邻槽异信道 25 ms 切换保护、TBB 覆盖区内共享频段 Pair C–F 保护 vs 专用 Pair A/B 放行、AIS 中途抢占低优先级多时隙突发、共址半双工自干扰 RX 阻塞；`SharedSlotLedger`：跨 4 大引擎的懒加载脏标记缓存 2250 时隙共享账本，同时兼容 `get_view(node_id)` 与 VDE-SAT `get_state(node_id, ch, slot)`）
  - `backend/src/vdes_sim/coupling/simulator.py`（`VdesSimulator` 统一驱动 Standalone & Coupled 5 阶段同步步进 DES 管线、内置 `PoissonTrafficGenerator` / `PeriodicTrafficGenerator` / `BurstStormTrafficGenerator` 与 `LogNormalShadowingWrapper` 插件注册、全链路 2250 时隙瀑布遥测与 SPEC.md § 5.3 效率折损归因）
  - `backend/src/vdes_sim/coupling/__init__.py`
  - `backend/src/vdes_sim/scenarios/{schema.py, loader.py, __init__.py}`（Pydantic v2 `ScenarioConfig` / `SweepRequest` / `SlaConfig` 与 YAML/JSON 校验加载器）
  - `scenarios/{port_dense, coastal_transition, open_ocean_sat, emergency_storm}.yaml`（SPEC.md § 5.2 全部 4 个内置预设场景）
  - `backend/src/vdes_sim/sweep/{sla.py, runner.py, __init__.py}`（Student-t 95% 置信区间聚合、线性插值 SLA 容量拐点检测与瓶颈识别、`ProcessPoolExecutor` 多进程蒙特卡洛扫参器及受限环境顺序回退）
  - `backend/src/vdes_sim/api/{jobs.py, exporter.py, routes.py, ws.py, app.py, __init__.py}`（线程安全异步任务管理器 + 协作取消、全部 11 个 REST & WebSocket API 端点、CSV/JSON/Markdown 一键导出器）
  - `backend/tests/{test_phase6_coupling.py, test_phase6_scenarios.py, test_phase6_sweep_sla.py, test_phase6_api.py}`（17 项新增单元、集成、多进程扫参与全链路 REST/WS/导出测试）
- **严格 TDD 验证结果**：
  - **Red**：先编写 4 份 Phase 6 测试文件并运行 `pytest`，确认全部因待实现模块缺失报 `ModuleNotFoundError` 按预期失败。
  - **Green & Refactor**：
    - 全量后端回归与覆盖率：`uv run --directory backend --offline pytest -v --cov=vdes_sim --cov-report=term-missing` → **82 passed (24.47s)**，平台总语句覆盖率 **95%**（9041 stmts, 459 missed；Phase 6 新增模块覆盖率：`coupling/arbiter.py` **97%**、`coupling/simulator.py` **97%**、`api/routes.py` **100%**、`api/app.py` **100%**、`api/exporter.py` **93%**、`api/ws.py` **89%**、`api/jobs.py` **88%**、`scenarios/schema.py` **93%**、`scenarios/loader.py` **84%**、`sweep/sla.py` **92%**、`sweep/runner.py` **89%**，全面超过 ≥ 85% 门槛）。
    - 前端回归：`npm --prefix frontend test` → **1 passed (582ms)**；`npm --prefix frontend run build` → `tsc && vite build` **成功 (332ms)**。
- **关键验证与工程决策**：
  - **懒加载跨层账本优化**：`SharedSlotLedger.get_view(node_id)` 返回 `_LazyLedgerSlotView` 代理并配合每节点 `mark_dirty(node_id)` 缓存，消除空闲时隙上冗余的 2250×2 槽扫描，将全栈耦合 1 分钟多子系统仿真从 >10 s 加速至亚秒级（12 项耦合+场景集成测试合计 **1.55 s**）。
  - **VDE-SAT 跨层接口统一**：`SharedSlotLedger` 同时提供 `get_view(node_id)`（供 ASM / VDE-TER 使用）与 `get_state(node_id, ch, slot)`（供 VDE-SAT § A5-3.14 避让使用），实现 4 大协议引擎零侵入耦合。
  - **确定性多进程扫参**：`SweepRunner` 按 `(point_idx, seed_idx)` 索引聚合 `ProcessPoolExecutor` 输出，确保无论子进程完成顺序如何，两次独立多进程扫参输出逐字段 100% 一致；40 船混合船队 1 分钟 AIS 负载实测 `~4.25%`，与理论估算 `~4.0%` 精确吻合，并在 `2.5%` SLA 门限下准确线性插值出容量拐点。
  - **WebSocket 防竞态回放**：`JobManager.subscribe(job_id)` 原子返回历史事件队列与实时订阅队列，确保即使极快完成的单次仿真在 WS 建立前已终结，前端也能可靠收到 `completed` 终态消息。

---

## 9. Phase 7 执行记录（React + TypeScript + ECharts 交互式可视化工作台与全栈验收）

- **交付文件清单**：
  - `frontend/src/api/{types.ts, client.ts, ws.ts}`（与后端 `/api/v1/*` Pydantic v2 契约 1:1 严格对齐的 TypeScript Strict 类型、REST 客户端、Blob 文件下载与 `/api/v1/ws/jobs/{job_id}` WebSocket 进度订阅器）
  - `frontend/src/stores/workbenchStore.ts`（基于 React 18 `useSyncExternalStore` 的轻量化零额外依赖状态管理，维护后端健康状态、4 预设场景与插件目录、实时场景编辑、自动刷新 `/api/v1/analytics/bounds`、单次仿真与多进程扫参提交流、WS 实时进度与结果缓存）
  - `frontend/src/components/{HeaderBar.tsx, ScenarioPanel.tsx, SlaConfigPanel.tsx, YamlModal.tsx, ExportBar.tsx}`（深色射频/海事工程仪表盘顶栏、4 预设场景一键切换卡片、Standalone vs Coupled 模式切换、VDE-TER 空闲 LC 借用 § A4-4.25 开关、VDE-SAT `#37/#38` M.2092-2 变长短消息开关、插件下拉选择、SLA 门限与实时 ITU 解析上限面板、实时调用 `/api/v1/scenarios/validate` 的 YAML/JSON 导入校验弹窗与 CSV/JSON/Markdown 一键导出栏）
  - `frontend/src/charts/{EChartBox.tsx, CapacityDualTrackChart.tsx, LatencyCdfChart.tsx, EfficiencyLossChart.tsx, SlotWaterfallChart.tsx, DiagnosticsCharts.tsx}`（ECharts 5 Canvas 封装；双轨容量极限曲线含实测均值 + 95% 置信区间带 + 理论解析上限虚线 + SLA 容量拐点垂直标注、PDR/AIS 负载 SLA 红线曲线、平均/P95 时延曲线、时延 CDF、效率折损归因堆叠柱图、2250 时隙 9 通道瀑布热力图含帧切换/语义状态筛选/单 Hexslot 缩放、以及 VDE-TER ACM Link ID 分布与 VDE-SAT 600 km LEO 仰角-链路质量/PFD 余量双轴诊断图）
  - `frontend/src/pages/WorkbenchPage.tsx` & `frontend/src/App.tsx`（4 标签页完整工程工作台：Capacity Dual-Track / 2250-Slot Waterfall / Protocol Diagnostics / Export & Summary 含 Markdown 报告预览与原始 JSON 查看器）
  - `frontend/vite.config.ts`（拆分 `react` 与 `echarts` 独立 vendor chunk，业务主包压缩前 `68.08 kB` / gzip `16.33 kB`）
  - `frontend/src/{components/ScenarioPanel.test.tsx, components/YamlModal.test.tsx, charts/CapacityDualTrackChart.test.tsx, charts/SlotWaterfallChart.test.tsx, pages/WorkbenchIntegration.test.tsx}`（5 份新增 TDD 测试套件，共 11 项新增前端单元与集成测试）
- **严格 TDD 验证结果**：
  - **Red**：先编写全部 5 份 Phase 7 测试套件并运行 `npm --prefix frontend test`，确认全部 5 个套件因模块尚未实现按预期失败。
  - **Green & Refactor**：
    - 前端测试：`npm --prefix frontend test` → **6 test files passed, 12 passed (829ms)**；
    - 前端严格类型与生产构建：`npm --prefix frontend run build`（`tsc && vite build`）→ **零错误通过 (1.34s)**；
    - 后端全量回归：`uv run --directory backend --offline pytest -v` → **82 passed (6.81s)**，无任何回归。
- **关键工程决策**：
  - **严格消费真实后端契约**：前端绝不硬编码模拟假数据，所有预设场景、YAML/JSON 校验、理论解析上限、仿真/扫参作业、WS 进度与 CSV/JSON/Markdown 报告全部实时调用 `/api/v1/*`（开发模式经 Vite 代理转发至 `http://127.0.0.1:8000` 含 WebSocket）。
  - **纯函数 ECharts Option 构建器**：将所有核心图表配置提取为纯函数（`buildCapacityDualTrackOption`、`buildEfficiencyLossOption`、`buildLatencyCdfOption`、`buildSlotWaterfallOption`、`buildVdeTerAcmOption`、`buildVdeSatElevationOption`），确保复杂视觉映射（95% CI 带、理论虚线、SLA 拐点标线、2250 槽边界与 7 色语义映射）在 Vitest 中可精确断言。
  - **零新增外部依赖**：利用 React 18 原生 `useSyncExternalStore` 构建响应式 `WorkbenchStore`，保持离线可复现与极小运行体积。

### 9.1 Phase 7.1 工作台 UI/UX 全面重构与全站中文化记录

- **视觉体系与双主题**：默认升级为现代清爽浅色工程工作台（画布 `#F4F6F9` + 纯白卡片 + 海事钴蓝 `#2563EB` 主色 + 柔和青绿参考色），提供低饱和专业深色主题一键切换（联动 Tailwind `dark` 类与全部 ECharts 调色盘 `frontend/src/charts/chartTheme.ts`）。
- **全站 100% 工程中文化**：新增 `frontend/src/utils/labels.ts` 统一管理子系统、任务状态、瓶颈指标、扫参变量、频道对与全部后端插件的中文工程映射；全面清理 `SPEC § 5.2` / `SPEC § 5.3` 等面向用户的内部文档编号，保留 `VDES`、`AIS`、`ASM`、`VDE-TER`、`VDE-SAT`、`PDR`、`CDF`、`SINR`、`PFD`、`ACM`、`RAC`、`LC` 等国际标准专有名词。
- **信息架构与首屏重构**：移除顶栏重复运行模式切换（全局仅在左侧栏核心区保留唯一一处）；4 张预设场景压缩为紧凑 `2×2` 卡片网格；高级协议参数与 SLA 门限改为可折叠抽屉，确保 `1440×900` 笔记本首屏直达核心配置与启动按钮；主画布顶部新增「当前实验上下文摘要条」；KPI 指标卡统一采用 `tabular-nums` 与克制语义色（仅超 SLA 警戒线或异常态亮警示色）。
- **4 标签页图表缺陷修复与实机验收**：
  - 单次仿真双轨对比图限制 `barMaxWidth: 28`、柔化悬浮提示、新增「线性坐标 / 对数坐标」切换（以 `0.1 kbps` 为统一向上基准）并配套子系统效率与 PDR 明细卡；
  - 时延 CDF 图右侧留白扩至 `64px` 并采用线性分位插值与 KPI P95 口径对齐，彻底消除 `P50`/`P95` 裁切；
  - 容量效率折损归因图重构为「横向预算堆叠条 + 6 项中文图例与 `kbps`/占比明细卡片」，清晰呈现各损耗环节；
  - 2250 时隙瀑布图、子系统协议诊断、YAML/JSON 校验弹窗与报告导出页均完成全中文双主题适配，并经本地后端+前端联调在真实浏览器 `1440×900` 视口下完成两轮视觉复检。

### 9.2 Phase 7.2 2250 时隙多信道占用瀑布图专项修复记录

- **问题 1（时隙 0 蓝色色块向左溢出遮挡 Y 轴标签）**：将 `frontend/src/charts/SlotWaterfallChart.tsx` 由居中的 `scatter` 重构为左对齐的 `custom` 系列，按 `[start_slot, start_slot + num_slots]` 向右绘制，开启 `clip: true` 并在 `renderItem` 中使用 `echarts.graphic.clipRectByRect` 严格裁剪至 `params.coordSys` 绘图区内；同步将 `grid.left` 扩至 `176`、`yAxis.axisLabel.margin` 设为 `12`，彻底消除左侧标签遮挡。
- **问题 2（0–2250 全览模式下 1-slot 绿色事件不可见）**：移除 `scatter` 的 `large: true` 降级路径，并在 `custom` 系列的 `renderItem` 中为每个事件保障最小可见像素宽度（`Math.max(1.8, rawSpan - gap)`，放大时自动保留 `0.5–1 px` 时隙间隙）；按 `z` 层级将同频冲突、半双工自干扰、跨系统抢占、ARQ 重传置于普通绿色成功发射之上绘制；将两个 `dataZoom` 的 `filterMode` 统一设为 `'none'`，防止跨视图边界的多时隙突发被意外过滤。
- **问题 3（多帧仿真仅返回第 0 帧与帧切换器语义优化）**：
  - 后端将 `ScenarioConfig.capture_waterfall_frames` 默认值改为 `None`（默认采集全部仿真帧，上限 `12` 帧），移除 4 个内置 YAML 场景中的硬编码 `capture_waterfall_frames: 1`；将 `VdesSimulator` 的瀑布图事件上限由全局 6000 条改为每帧独立配额 `4000` 条（防止第 0 帧吃光配额导致后续帧为空），并在 `WaterfallData` 中新增 `total_frames` 与 `frame_event_counts` 字段（保留 0 事件空帧）。
  - 前端升级帧切换器：附带 `每帧 = 1 分钟 UTC（2250 时隙）` 说明，≤5 帧展示带时间区间的分段按钮（如 `第 0 帧 (00:00–01:00)`、`第 1 帧 (01:00–02:00)`、`第 2 帧 (02:00–03:00)`），>5 帧切换为紧凑下拉框 + `上一帧`/`下一帧` 快捷按钮，空帧正常可选并提示“本帧无射频事件”。
- **验证结果**：
  - 后端新增多帧采集、逐帧配额隔离与空帧保留 TDD 用例，`uv run --directory backend pytest -v` → **84 passed**；
  - 前端新增 `SlotWaterfallChart` 左对齐、最小宽度、绘图区裁剪、z 层级与多帧/多于 5 帧切换 TDD 用例，`npm --prefix frontend test` → **14 passed**，`npm --prefix frontend run build` → **成功**；
  - 实机浏览器运行「远洋开阔海域卫星覆盖（3 分钟 / 6750 时隙）」单次仿真，截图确认时隙 0 零溢出、全览态 1-slot 绿色与红/蓝事件清晰可见、第 0/1/2 帧（1380 / 1307 / 1297 条事件）切换顺畅、缩放裁剪干净。

### 9.3 Phase 7.3 大规模远洋场景 AIS 吞吐统计口径统一与瀑布图按槽聚合专项修复记录

- **问题 1（1500 艘船 / 450 NM 远洋场景 AIS 实测 33.74 kbps 反超 12.6 kbps 理论上限）**：
  - **根因确认**：(1) 每条 AIS1/2 突发已用 `any_decoded` 按发端去重，不存在被 $K$ 艘邻船接收重复计 $K\times 168$ bit 的 Bug；(2) 核心根因是将 450 NM 广域内上百个互不干扰的地面 VHF 局部小区的空间复用成功突发全部累加（~33.31 kbps），再拿该广域多小区总和直接去对比单碰撞域理论上限 `12.6 kbps`；(3) CH 75/76（Msg 27，96 bit，~0.43 kbps）也被混入 AIS 总吞吐，而理论上限仅含 AIS 1/2 两信道（`33.31 + 0.43 = 33.74 kbps`）；(4) 含 LEO 卫星且无岸站的远洋场景下，AIS 1/2 原按船间地面多小区接收累计而未按星载单接收机碰撞域统计。同时顺带修复了 VDE-SAT 上行将 `#20` 资源请求与已计入 `ul_payload_bytes_delivered` 的 `ul_dc` 分片重复累加的隐患。
  - **修复方案**：
    - `backend/src/vdes_sim/coupling/simulator.py` 明确区分**单碰撞域有效吞吐**（`subsystems["ais"].throughput_kbps`，恒满足 `<= 12.6 kbps`）与**广域空间复用总吞吐**（`spatial_aggregate_goodput_kbps` 及 `spatial_reuse_factor`）：远洋无岸站卫星场景按星载单接收机碰撞域评估 AIS 1/2（每槽每信道至多解码 1 条突发），海岸/港口/纯地面场景按节点均值单 VHF 小区碰撞域统计（对 ASM 同步统一）；
    - 将 CH 75/76（Msg 27）从 AIS 1/2 吞吐与 `rx_decoded` 中拆出，单列 `ais_msg27_rx_decoded` 与 `ais_msg27_goodput_kbps`，确保分子分母信道集合严格对齐 AIS 1 + AIS 2；
    - 效率折损归因 6 项严格非负、利用率恒 `<= 100%` 且总和精确守恒等于 `theoretical_upper_bound_kbps`；同步更新 Markdown 报告导出器与前端双轨明细卡/协议诊断卡展示补充空间复用指标。
- **问题 2（1500 艘船高并发下 2250 时隙瀑布图约在 slot 700 处硬截断）**：
  - **根因确认**：`VdesSimulator` 原按每帧上限 4000 条直接向列表追加原始射频事件，1500 艘船单帧产生 ~13,700 条原始事件，导致 `slot ≈ 700` 即耗尽配额、`slot 700–2249`（含 VDE-SAT 子帧 1/2）全部丢失。
  - **修复方案**：
    - 后端引入 `_WaterfallAggregator`，改为按 `(frame, lane, slot, num_slots)` 无损聚合每帧全部 `0–2249` 时隙单元，严禁按时间先后头截断；状态严格按优先级归并（`self_interference > preempted > collision > retransmit > signaling > quiet > success`），并记录 `tx_count`、`collision_count`、`preempted_count`、最差/均值 `sinr_db` / `sinr_avg_db` 以及每帧 `frame_raw_event_counts`；显式传入紧配额时改为全帧均匀分层采样而非截断尾部；
    - 前端 `SlotWaterfallChart.tsx` 适配聚合字段：当 `tx_count > 1` 时在 Tooltip 中展示并发发射数、冲突数、抢占数及最差/均值 SINR；副标题精确展示“全帧 0–2249 完整统计 · 聚合时隙单元数 / 原始射频事件总数”。
- **验证结果**：
  - 严格 TDD 新增后端高密远洋（600 船 450 NM 耦合与纯地面）与前端聚合 Tooltip/副标题用例；`uv run --directory backend pytest -v` → **86 passed**，`npm --prefix frontend test` → **15 passed**，`npm --prefix frontend run build` → **成功**；
  - 实机浏览器在 `open_ocean_sat` 切换为 **1500 艘船 / 3 分钟 / 450 NM / 全栈耦合** 运行完整仿真（耗时 ~22 s）：AIS 实测 `2.42 / 12.6 kbps`（利用率 `19.2%`，广域空间复用总吞吐单列 `33.31 kbps / 13.8×`，Msg 27 单列 `0.43 kbps`），VDE-SAT `2.85 / 76.5 kbps`，效率折损归因 6 项非负且精确守恒 `89.09 kbps`；瀑布图第 0/1/2 帧分别展示 `4,918 / 13,718`、`4,205 / 13,389`、`4,125 / 13,216` 个聚合单元/原始事件，从 `0` 至 `2249` 全帧连续覆盖，VDE-SAT 3 个子帧清晰完整，悬停高密槽位准确展示并发发射与冲突计数。

### 9.4 Phase 8 专项优化升级记录（协议缺陷修复、预设调优与自定义场景持久化重构）

- **目标一（协议与仿真器核心缺陷修复 + 四大预设调优 + 诊断增强）**：
  1. **VDE-SAT 上行死锁与统计修复**（`protocols/vde_sat/engine.py`、`rac.py`）：
     - 重构 `_plan_subframe_at_asc` 为 6 突发预算感知排程：固定预留 `#10` MAC、优先保障 `#12` 资源分配、为待发 `#34` 保底 1 个 ASC 突发且仅在获得突发位时弹出队列、`#13` 采用轮转游标避免饥饿；
     - 为 `_sat_active_ul_rx` 增加 `max_ul_idle_subframes = 3` 连续无上行突发超时释放机制，防止空会话永久占满 DC；
     - 在 `SatRacAccessRequest` 增加 `rate_limited_counted` 标记并跳过配额耗尽时的逐时隙冗余轮询，彻底消除 `rate_limited_count` 虚高数十万次的问题；
     - `TrafficConfig` 新增 `vde_sat_ul_short_payload_tiers`（支持同时触发 Link ID 21–24 变长短消息），`PhyConfig` 新增 `sat_external_i0_dbw_hz` 并完整透传至上行链路预算与星载接收机噪底。
  2. **LAIS（CH 75/76，Msg 27）相位与双信道展示修复**（`protocols/ais/engine.py`、`access.py`、`coupling/simulator.py`、`SlotWaterfallChart.tsx`）：
     - 首次发射槽位改为在完整 3 分钟周期 `[0, 6750)` 均匀随机初始化、初始信道在 `CH75/CH76` 间等概率随机；
     - 瀑布图将 `ch75_76` 拆分为 `ch75` 与 `ch76` 两条独立泳道，诊断页新增独立 `LAIS 长距 Msg 27（CH 75 / CH 76）` 卡片。
  3. **ASM Link ID 4 卫星上行与星载接收**（`scenarios/schema.py`、`protocols/asm/engine.py`、`coupling/simulator.py`）：
     - `AsmConfig` 新增 `enable_satellite_uplink` 与 `satellite_uplink_ratio`；修复 `asm/engine.py::on_rx_burst` 星载 RX 不计 `rx_decoded` 的隐藏缺陷；补全 `simulator.py` 星载 ASM1/2 接收解调与单星载接收机碰撞域吞吐统计。
  4. **风暴流量发生器合理化与自查隐藏缺陷修复**（`coupling/simulator.py`、`protocols/vde_ter/engine.py`）：
     - `BurstStormTrafficGenerator` 区分高并发应急短消息风暴与按到达率缩放的适量长报文请求；
     - 修复 ASM / VDE-TER 广播与旁听接收范围过滤（仅对 `-118 dBm` 以上物理可检测接收机计入广播 `rx_attempts`，单播寻址仍无条件评估），同步校准 AIS 覆盖边缘过滤至 `AIS_SENSITIVITY_DBM - 3 dB`；
     - 激活 `VdeTerProtocolEngine` 中原本未调用的 `rac_backoff_policy` 动态 SI 调节、基于 `#90` CQI 的初始 Link ID 选阶及 S2S 邻船（≤18 NM）选端逻辑。
  5. **四大内置预设场景全面调优**（`scenarios/*.yaml`）：
     - `port_dense.yaml`（80 艘 / 2 min）：综合 PDR `93.5%`、P95 `5.67 s` 全面达标，`ter_brw = 70`，向上扫参清晰展现 AIS 50% 红线与拥塞拐点；
     - `coastal_transition.yaml`（60 艘 / 2 min，关闭 Msg 27）：`vde_ter_link_id_counts` 同时覆盖 `17/18/19` 且 `ter_acm = 3`、`s2s = 3 中继 / 6 直连`、综合 PDR ≥ 85%；
     - `open_ocean_sat.yaml`（120 艘 / 3 min）：全栈远洋生态（AIS + LAIS `CH75 58/59` & `CH76 58/59` + ASM Link ID 4 星载 `116/121` + VDE-SAT UL `20–24` & DL `26/32` + PFD 钳位 >3000 次 + 上下行长会话稳定交付）；
     - `emergency_storm.yaml`（120 艘 / 2 min）：卫星轨道路经中仰角有效过境段，四栈均活跃且上下行长会话均正常完成无死锁。
  6. **前端诊断视图补充**（`DiagnosticsCharts.tsx`）：新增 `VDE-SAT 上/下行 Link ID 与消息类型分布` 切换柱状图及 LAIS/ASM 卫星上行独立诊断卡。
- **目标二（自定义场景完整持久化与可视化编辑工作流）**：
  - **后端 CRUD 与安全防护**（`scenarios/loader.py`、`api/routes.py`、`.gitignore`）：区分内置只读预设（`source="builtin"`）与持久化于 `scenarios/custom/<id>.yaml` 的自定义场景（`source="custom"`），新增 `POST/PUT/DELETE /api/v1/scenarios/custom` 端点，严格正校验 ID 防路径穿越与内置只读保护（`403`/`409`/`422`）。
  - **前端可视化编辑器与智能联动**（`ScenarioPanel.tsx`、`ScenarioEditorModal.tsx`、`workbenchStore.ts`、`WorkbenchPage.tsx`）：左侧栏分区展示内置预设与我的自定义场景、提供未保存修改提示与还原/保存/另存为/删除操作、内置 6 模块完整可视化配置编辑器（含岸站/卫星增删改与 YAML/JSON 双向同步）以及勾选启用子系统自动填充默认业务速率与必需基础设施的智能联动防坑机制。
- **全量验证结果**：
  - 后端 TDD 新增 `test_phase8_protocol_fixes.py`（10 项）与 `test_phase8_custom_scenarios_api.py`（1 项全生命周期），`uv run --directory backend pytest -v` → **97 passed**；
  - 前端 TDD 新增 `DiagnosticsCharts.test.tsx`（3 项）与 `CustomScenarioWorkflow.test.tsx`（1 项），`npm --prefix frontend test` → **8 test files, 19 passed**，`npm --prefix frontend run build` → **零错误通过**；
  - 真实浏览器 `1440×900` 端到端走查验证了 `open_ocean_sat`、`coastal_transition`、瀑布图 CH75/76 独立泳道、VDE-SAT 诊断分布图、智能联动、可视化编辑器保存/刷新持久化/删除全流程，并顺手精修了 VDE-SAT 分布图图例与 X 轴标签防裁切排布。

---

## 10. Phase 8 执行记录（前后端一体化打包与双端发布：macOS & Windows）

- **交付文件清单**：
  - **后端路径隔离与打包运行时**：
    - `backend/src/vdes_sim/core/paths.py`（开发态 / PyInstaller `sys._MEIPASS` 冻结态只读资源解析与 macOS `~/Library/Application Support/VDES-AIS-Simulator` / Windows `%APPDATA%/VDES-AIS-Simulator` 可写数据目录解析，支持 `VDES_DATA_DIR` / `VDES_SCENARIOS_DIR` / `VDES_FRONTEND_DIST_DIR` 覆写）
    - `backend/src/vdes_sim/scenarios/loader.py`（接入 `core/paths.py`，冻结态或设置 `VDES_DATA_DIR` 时将自定义场景落盘至可写数据目录，开发态保持 `scenarios/custom/` 零回归）
    - `backend/src/vdes_sim/api/app.py` & `jobs.py`（双路径 `/api/health` + `/api/v1/health`、FastAPI 静态 `frontend/dist` 挂载与非 `/api|/ws|/docs|/redoc|/openapi.json` SPA 回退、lifespan 优雅回收 `JobManager`）
    - `backend/src/vdes_sim/launcher.py` & `backend/launcher.py`（顶层 `multiprocessing.freeze_support()`、`--port 0` 动态空闲端口绑定、stdout 单行 `VDES_BACKEND_READY:{"port": ...}` 握手信号、日志定向至 stderr 与文件、`--watch-stdin` 父进程断连孤儿防护）
    - `backend/pyproject.toml` & `backend/uv.lock`（新增 `packaging` 依赖组含 `pyinstaller>=6.11.0`，`uv.lock` 保持默认 PyPI 源）
  - **前端相对路径与动态 WebSocket**：
    - `frontend/src/api/ws.ts` & `frontend/src/api/ws.test.ts`（彻底移除硬编码 `8000` 端口，动态适配任意端口及 `ws://`/`wss://`）
  - **PyInstaller 规格与图标资产**：
    - `packaging/pyinstaller/vdes_backend.spec`（`onedir` 模式，显式声明 `uvicorn`/`fastapi`/`pydantic`/`numpy`/`scipy`/`vdes_sim` `hiddenimports`，仅打入只读内置 `scenarios/*.yaml` 与 `frontend/dist/`）
    - `scripts/generate_icons.py` & `packaging/icons/{icon.svg,icon.png,icon.ico,icon.icns}`（雷达/LEO 轨道风格全套跨平台工程图标）
  - **Electron 桌面壳与打包配置**：
    - `desktop/package.json`、`desktop/package-lock.json`、`desktop/electron-builder.yml`
    - `desktop/src/{main.mjs,preload.cjs,splash.html}`（Sidecar 拉起与 `VDES_BACKEND_READY` + `/api/health` 双重握手、启动 Splash 页、原生保存弹窗下载体验、工程菜单栏含 DevTools/重启后端/打开用户数据与日志目录、跨平台进程树彻底清理 `taskkill /pid <pid> /T /F` 与 POSIX `kill(-pid)`）
  - **自动化脚本、真实冻结冒烟测试与双端 CI**：
    - `scripts/smoke_test_bundle.py`、`scripts/build_mac.sh`、`scripts/build_win.ps1`、`.github/workflows/build-desktop.yml`
  - **TDD 测试套件**：
    - `backend/tests/test_paths.py`（4 项）、`backend/tests/test_launcher.py`（3 项）、`frontend/src/api/ws.test.ts`（3 项）
- **严格 TDD 与实机打包验收结果**：
  - **Red → Green**：先编写 `test_paths.py`、`test_launcher.py` 与 `ws.test.ts` 验证失败，再完成实现使全部用例转绿。
  - **后端全量回归**：`uv run --no-sync --directory backend pytest -v` → **104 passed (35.99s)**，零回归；
  - **前端全量回归与构建**：`npm --prefix frontend test -- --run && npm --prefix frontend run build` → **9 test files, 22 passed**，`tsc && vite build` **零错误通过 (1.59s)**；
  - **本机 macOS (arm64) 端到端实测构建**：执行 `bash scripts/build_mac.sh --skip-sync` 全流程通过（耗时 1m28s）：
    - PyInstaller `onedir` 产物：`packaging/dist/vdes_backend/`（**77 MB**）；
    - 真实冻结产物冒烟测试（分别对 `packaging/dist/vdes_backend/vdes_backend` 与最终 `.app/Contents/Resources/backend/vdes_backend/vdes_backend` 均验证通过）：动态端口握手、`/api/health` & `/api/v1/health`、SPA `/` + `/sweep` 与 `/api/nonexistent` 404 隔离、4 内置预设加载、`VDES_DATA_DIR` 可写隔离、**2-worker 多进程 2-point Sweep（4 runs: N=8 → 1.35 kbps / PDR 99.9%, N=12 → 1.08 kbps / PDR 99.0%）**、发送终止信号后 **0.29 s** 退出且零残留进程；
    - 最终 macOS 交付安装包（`release/`）：
      - `release/VDES-AIS-Simulator-0.1.0-mac-arm64.dmg`（**151 MB**）
      - `release/VDES-AIS-Simulator-0.1.0-mac-arm64.zip`（**146 MB**）
- **关键工程决策**：
  - **stdout 协议纯净性**：`launcher.py` 将 Uvicorn `default` 与 `access` 日志全部重定向至 `stderr`（并在冻结态同步落盘至 `logs/backend.log`），保证 `stdout` 仅输出结构化就绪信号 `VDES_BACKEND_READY:{"port": ...}`。
  - **Windows 管道与无黑框兼顾**：PyInstaller spec 保持 `console=True` 确保 Windows 下 `stdin`/`stdout` 管道稳定可用，同时 Electron `spawn()` 传入 `windowsHide: true` 彻底隐藏控制台黑框。
  - **工作区内缓存隔离**：构建脚本通过 `PYINSTALLER_CONFIG_DIR` 将 PyInstaller 缓存收拢至 `packaging/build/pyinstaller_cache`，避免污染宿主机用户目录。

---

## 11. 已知限制与建模假设

1. **物理层抽象**：采用时隙级功率、$C/(N_0+I_0)$、同频捕获与 Step/Sigmoid PER 映射，不执行逐采样点调制解调与 Turbo 迭代译码。
2. **UTC 同步假设**：默认各船载终端具备直接 UTC 同步（±100 µs 内），暂不仿真全网无 GNSS 时的多级信号灯（Semaphore）时钟漂移。
3. **卫星轨道默认几何**：默认 600 km 圆轨道 LEO 过境几何，后续可通过自定义星历或仰角轨迹配置扩展。
4. **地面海面传播模型**：默认 `maritime_two_ray` 采用 FSPL 与两径海面反射渐近线切换叠加超视距绕射衰减（`0.6 dB/km` beyond $d_{\text{RLOS}}$），用于代表典型 20–50 NM 海上 VHF 传播特征；已支持通过 `log_normal_shadowing` 叠加对数正态阴影衰落。
5. **AIS 转向插报抽象**：当前 Class A / Class B SO 在 `DynamicReportingController` 触发转向（>5° vs 30 s 均值、>20 s 恢复）后立即缩短有效上报间隔并由 `SotdmaController` 重排发射节拍。
6. **作业存储**：当前 `JobManager` 采用进程内线程安全内存字典存储任务与结果，适合单机本地工程工作台；若未来部署多实例分布式后端可平滑替换为 Redis/SQLite 存储。
7. **广域多小区 AIS/ASM 单碰撞域归一化口径**：
   - 在含 LEO 卫星且无岸站的远洋场景（如 `open_ocean_sat`）下，AIS 1/2 主有效吞吐与信道负载按星载单接收机碰撞域评估（每槽每信道至多解码 1 条突发，与 `12.6 kbps` 双信道理论上限同口径），同时保留地面船间接收用于维护本地 `AisFrameMap` 并单独输出广域空间复用总吞吐（`spatial_aggregate_goodput_kbps`）与等效空间复用因子（`spatial_reuse_factor`）；
   - 在有岸站或纯地面多小区场景下，AIS 1/2 与 ASM 主有效吞吐采用全网节点平均单 VHF 小区碰撞域口径（每节点每槽每信道至多计入 1 条成功突发），从物理与数学上严格保证实测不超过单碰撞域理论上限；CH 75/76（Msg 27）单列统计（`ais_msg27_rx_decoded` / `ais_msg27_goodput_kbps`），不混入 AIS 1/2 分子。

---

## 12. 全栈交付、开发运行与双端打包指南（Phase 0 – Phase 8 全部完成）

全部阶段（Phase 0–8）已验收交付：
1. **开发模式启动（前后端分离热重载，100% 保留）**：
   - 后端 FastAPI：`uv run --directory backend uvicorn vdes_sim.api.app:app --reload --port 8000`
   - 前端工作台：`npm --prefix frontend run dev`（访问 `http://localhost:5173`，`/api` 与 WebSocket 自动代理至 `127.0.0.1:8000`）
2. **全量自动化验证**：
   - 后端：`uv run --directory backend pytest -v`
   - 前端测试与构建：`npm --prefix frontend test && npm --prefix frontend run build`
3. **双端桌面安装包一键构建**：
   - **macOS 本地打包**（产出 `release/*.dmg` 与 `*.zip`）：`bash scripts/build_mac.sh`（可选 `--arch x64`）
   - **Windows 本地打包**（产出 `release/*.exe` 与便携 `*.zip`）：`powershell -ExecutionPolicy Bypass -File scripts/build_win.ps1`
   - **GitHub Actions 双端云端构建**：推送代码后在仓库 Actions 页手动触发 `Build Desktop Installers (macOS & Windows)`，或推送 `v*` 标签（如 `git tag v0.1.0 && git push origin v0.1.0`）自动产出并发布 macOS + Windows 双端安装包。
