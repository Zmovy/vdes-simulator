# IMPLEMENT.md — VDES & AIS 仿真平台分阶段实施手册（Phase 0 – Phase 8）

> 本手册将整个平台划分为 **9 个原子阶段（Phase 0 – Phase 8）**。每次开发会话仅允许执行单个 Phase，严格遵守 **Red → Green → Refactor** 的 TDD 铁律，完成所有验收命令并更新 `PROCESS.md` 后执行原子 `git commit`。

---

## Phase 0：仓库初始化、五文档体系与工程脚手架（当前阶段）

### 目标
建立五文档规范体系，搭建前后端 Monorepo 工程脚手架，打通 Python (`uv` + `pytest`) 与前端 (`npm` + `vitest` + `vite build`) 的基础烟雾测试与构建流水线。

### 文件清单
- 根目录：`AGENTS.md`, `SPEC.md`, `DESIGN.md`, `IMPLEMENT.md`, `PROCESS.md`, `.gitignore`
- 后端：`backend/pyproject.toml`, `backend/src/vdes_sim/__init__.py`, `backend/src/vdes_sim/api/app.py`, `backend/tests/test_smoke.py`
- 前端：`frontend/package.json`, `frontend/tsconfig.json`, `frontend/vite.config.ts`, `frontend/tailwind.config.js`, `frontend/postcss.config.js`, `frontend/index.html`, `frontend/src/main.tsx`, `frontend/src/App.tsx`, `frontend/src/index.css`, `frontend/src/App.test.tsx`
- 场景目录占位：`scenarios/.gitkeep`

### 烟雾测试用例与验收命令
1. 后端 `test_smoke.py`：验证 `vdes_sim` 版本常量、FastAPI `/api/v1/health` 返回 200 与标准版本标识。
2. 前端 `App.test.tsx`：验证主工作台骨架组件正常渲染平台标题。
3. 验收命令：
   - `uv run --directory backend pytest -v`
   - `npm --prefix frontend test`
   - `npm --prefix frontend run build`

---

## Phase 1：公共时基、几何/轨道物理层引擎与理论解析上限计算器

### 目标
实现与协议无关的底层基础设施：共享 UTC 2250 时隙时钟、WGS-84 距离与 600 km LEO 几何、物理层链路预算/天线方向图/PFD 掩模/SINR→PER 与捕获效应模型、插件 ABC 定义，以及 4 大子系统的理论解析上限计算器。

### 文件清单
- `backend/src/vdes_sim/core/constants.py`（所有标注 ITU 条款的全局与 Link ID 常量表）
- `backend/src/vdes_sim/core/clock.py`（`SimClock`, `SlotRef(frame, slot, global_slot)`）
- `backend/src/vdes_sim/core/types.py`（`SubsystemType`, `ChannelId`, `TxProposal`, `RxBurstEvent`, `SlotState`, `GeoPoint`）
- `backend/src/vdes_sim/core/entities.py`（`VesselNode`, `ShoreStation`, `LeoSatellite`）
- `backend/src/vdes_sim/plugins/base.py`（5 个插件 ABC + `PluginRegistry`）
- `backend/src/vdes_sim/phy/geometry.py`（WGS-84 Haversine 距离、无线电视距、LEO 斜距/仰角/传播时延/多普勒）
- `backend/src/vdes_sim/phy/antenna_pfd.py`（Table 14 船载增益插值、Table 56 星载增益插值、§ A1-2.1 PFD 掩模公式）
- `backend/src/vdes_sim/phy/link_budget.py`（地面两径/FSPL、星地链路预算复现 Table 59 & Table 61、CQI 换算）
- `backend/src/vdes_sim/phy/medium.py`（NumPy 向量化同频干扰、捕获效应、Step & Sigmoid PER 映射）
- `backend/src/vdes_sim/analytics/bounds.py`（AIS / ASM / VDE-TER / VDE-SAT 理论解析吞吐与最大用户数公式）

### TDD 测试用例清单（`backend/tests/test_phase1_*.py`）
- `test_constants_compliance`：逐项核对 M.2092-2 Tables 7–11, 34 与 M.1371-6 Tables 1–2, 7, 12 常量表无遗漏无误差。
- `test_leo_geometry_and_pfd`：验证 600 km LEO 在 0°–90° 仰角下斜距（2829–600 km）、时延（2–10 ms）、PFD 掩模与 Table 57 最大 EIRP 误差 ≤ 0.2 dB。
- `test_link_budget_matches_tables_59_61`：用默认参数计算 0°–90° 上下行 $C/N_0$ 与 $C/(N_0+I_0)$，与 M.2092-2 Table 59 & Table 61 逐行对齐（允许 ≤ 0.5 dB 舍入误差）。
- `test_capture_effect_and_per`：验证 AIS 10 dB 同频捕获边界、Sigmoid PER 在标准门限点处匹配 1% / 20% PER、Step PER 阶跃单调性。
- `test_analytical_bounds`：验证 VDE-TER 100 kHz (Link ID 17/18/19)、VDE-SAT (UL 21–24 / DL 25–29, 32–34)、AIS (10s/2s)、ASM (Link ID 5–7) 与 RAC ALOHA 上限的闭式数值正确性。

### 验收命令
- `uv run --directory backend pytest tests/test_phase1_*.py -v --cov=vdes_sim --cov-report=term-missing`

---

## Phase 2：AIS 协议引擎（ITU-R M.1371-6）

### 目标
实现独立可测的 AIS 协议引擎：Class A（SOTDMA/ITDMA/RATDMA/FATDMA、动态上报率、120 NM 5 级意定复用、RATDMA 20 slots/frame 限额）、Class B "SO"（<50% 降频 / ≥65% 恢复迟滞）、Class B "CS"（CSTDMA 10 CP 载波侦听）、CH75/76 卫星长距 Msg 27（MSSA）。

### 文件清单
- `backend/src/vdes_sim/protocols/ais/reporting.py`（Tables 1–2 航速/转向/航行状态动态间隔状态机 + 3 min 降速延迟 + Class B SO 4 帧迟滞器）
- `backend/src/vdes_sim/protocols/ais/slot_selection.py`（120 NM 5 级意定复用算法、邻槽禁用规则、候选时隙集 ≥ 4 补齐）
- `backend/src/vdes_sim/protocols/ais/access.py`（SOTDMA 状态机、ITDMA 入网/转向插报、p-persistent RATDMA + 20 slots/frame 限流、FATDMA 120 NM 预留、CSTDMA 10 CP、MSSA Msg 27）
- `backend/src/vdes_sim/protocols/ais/engine.py`（实现 `ProtocolEngine` 的 `AisProtocolEngine` 与独立仿真测试包装器）

### TDD 测试用例清单（`backend/tests/test_phase2_ais.py`）
- `test_class_a_dynamic_reporting_intervals`：验证锚泊 3 min、0–14 kn 10 s、转向 3 1/3 s、>23 kn 2 s、降速 3 min 延迟。
- `test_class_b_so_congestion_hysteresis`：验证连续 4 帧空闲 <50% 触发降频、单帧 ≥65% 不恢复、连续 4 帧 ≥65% 恢复。
- `test_sotdma_lifecycle_and_timeout_reselection`：验证 1 min 监听 → ITDMA 首帧 → SOTDMA 连续运行、`TMO ∈ [3, 7]` 归零换槽。
- `test_120nm_five_level_slot_reuse`：构造满载帧图，验证优先复用最远台站、排除基站与无位置台站、1 帧内排除已复用台站、严格执行 Rule 1→5 与邻槽避让。
- `test_ratdma_p_persistent_and_20_slot_cap`：验证 SI=150 概率递增至 100%，且单帧超过 20 slots 触发拒绝。
- `test_class_b_cs_cstdma_10_cp`：验证 10 CP 载波侦听、动态门限钳位 `[-107, -77] dBm` 与全忙放弃。
- `test_msg27_mssa_ch75_ch76`：验证 3 min CH75/76 交替、MSSA 避让 AIS1/2 占用、基站控制区禁用与 3 min 恢复。

### 验收命令
- `uv run --directory backend pytest tests/test_phase2_ais.py -v --cov=vdes_sim.protocols.ais --cov-report=term-missing`

---

## Phase 3：ASM 协议引擎（ITU-R M.2092-2 Annex 3）

### 目标
实现独立可测的 ASM 协议引擎：ASM1/ASM2 双信道交替、Link ID 1–7（含 Link ID 4 卫星 8 ms 保护）、5 级 AIS 保护候选时隙、p-persistent RATDMA（SI=235, ≥8 候选）、MITDMA 最多 15 块链式预约与选择性重传、50+22 slots/min 限流、1x/2x/3x Mandatory Quiet Time。

### 文件清单
- `backend/src/vdes_sim/protocols/asm/slot_selection.py`（§ A3-4.5.3 五级 AIS 保护候选时隙筛选、多时隙连续块校验）
- `backend/src/vdes_sim/protocols/asm/ratdma.py`（Table 19 p-persistent 算法，SI=235, ≥8 候选）
- `backend/src/vdes_sim/protocols/asm/mitdma.py`（15 块链式预约、同信道约束、最后 3 块 ACK 预留、Msg 5 Link ID 5 ACK、Block 0 强制重发选择性重传）
- `backend/src/vdes_sim/protocols/asm/rate_control.py`（单信道 50 新发 + 22 重传滑动分钟限流、Table 21 `<10%/10-30%/>30%` 静默期计时器）
- `backend/src/vdes_sim/protocols/asm/engine.py`（`AsmProtocolEngine`）

### TDD 测试用例清单（`backend/tests/test_phase3_asm.py`）
- `test_asm_link_id_1_to_7_payload_and_guard`：核对 Link ID 1–7 时隙数、净荷与 Link ID 4 8 ms 保护时间。
- `test_asm_five_rule_candidate_selection`：验证 Rule 1→5 优先级递进与不足 8 候选时延后重排。
- `test_asm_p_persistent_ratdma`：验证 SI=235、最大初始概率 12% 与 `RTCSC + RTA ≥ 8` 补齐逻辑。
- `test_mitdma_chain_and_selective_retransmit`：验证超 3 时隙分段、首块 1-slot RATDMA、最多 15 块同信道链、最后 3 块通告 ACK 槽，以及丢失 Block 3/7 后仅重传 Block 0+3+7 且最多 3 次。
- `test_asm_rate_limit_50_plus_22`：验证新发超过 50 slots/min 限流、重传使用 22 slots/min 独立配额及超 22 放弃选择性重传。
- `test_asm_mandatory_quiet_time_multipliers`：验证信道负载 5% (1×)、20% (2×)、35% (3×) 下单发与 MITDMA 链后静默时长严格等于 `slots * multiplier` 秒。

### 验收命令
- `uv run --directory backend pytest tests/test_phase3_asm.py -v --cov=vdes_sim.protocols.asm --cov-report=term-missing`

---

## Phase 4：VDE-TER 协议引擎（ITU-R M.2092-2 Annex 4）

### 目标
实现独立可测的 VDE-TER 协议引擎：6 交织 TDMA 信道（Hexslot=6, 15 Hexslots/frame, 25 frames/min）、25/50/100 kHz Link ID 11–19、单工/双工、岸站 TBB 服务区 vs 区外船间直连、短消息 `#92/#93`、长报文会话 `#90→#4→#74/#75/#76→#13`（3 帧冗余掩码、最多 3 次重传）、CQI/ACM 速率自适应、单船 1-LC 保护，以及**可开关的“空闲 LC 借用作 RAC”**。

### 文件清单
- `backend/src/vdes_sim/protocols/vde_ter/slotmap.py`（Hexslot/TDMA 映射、默认 Lower/Upper Leg Slotmap Figs. 27–28、空闲 LC 3 帧释放与 RAC 借用逻辑）
- `backend/src/vdes_sim/protocols/vde_ter/acm.py`（基于 CQI 的同带宽档 ACM 策略与重分片逻辑）
- `backend/src/vdes_sim/protocols/vde_ter/session.py`（长报文会话状态机 `#90/#4/#74/#75/#76/#13`、3 帧冗余 ACK/NACK、最大 3 次重传与 3 帧失联中止）
- `backend/src/vdes_sim/protocols/vde_ter/engine.py`（`VdeTerProtocolEngine`，支持 Duplex/Simplex、岸站控制区/区外直连、单船 1-LC 上限、RAC 5 级选槽）

### TDD 测试用例清单（`backend/tests/test_phase4_vde_ter.py`）
- `test_vde_ter_default_slotmap_2250`：验证 25 TDMA 帧 × 6 信道 × 15 时隙 = 2250；Lower Leg 每帧 3 BBSC + 12 RAC + 5×(14 DC + 1 DSCH)；Upper Leg TDMA 0 交替 6 RAC + 6 ASC。
- `test_short_messages_92_93_and_retry`：验证 `#92` 需 ACK 最多 3 次重试与 `#93` 广播无 ACK。
- `test_long_session_handshake_and_3frame_redundant_ack`：验证 `#90 → #4 (delay≥1) → 14 分片 → #13` 完整流程；模拟单个 `#13` 丢失，验证下一帧冗余掩码成功恢复；模拟连续 3 帧丢失 `#13` 中止会话。
- `test_acm_rate_adaptation_and_refragmentation`：验证 SNR 下降时在 100 kHz 档从 Link ID 19→18→17 降速并重新分片未确认字节。
- `test_single_lc_cap_and_service_area_s2s`：验证单船默认 1-LC 上限（对 AIS 最坏 1/6 干扰）；验证服务区内经岸站中继 vs 区外船间直接 `#90→#4` 分配。
- `test_idle_lc_borrowing_toggle`：同一高并发短消息负载下，验证开启 `enable_idle_lc_borrowing=True` 相比关闭时 RAC 候选槽增加且短消息 PDR 显著提升。

### 验收命令
- `uv run --directory backend pytest tests/test_phase4_vde_ter.py -v --cov=vdes_sim.protocols.vde_ter --cov-report=term-missing`

---

## Phase 5：VDE-SAT 协议引擎（ITU-R M.2092-2 Annex 5）

### 目标
实现独立可测的 VDE-SAT 协议引擎：600 km LEO 动态星地几何、6 组频道对 A–F、3 子帧默认 SBB Slotmap（810+720+720）、半双工/全双工与 UL→DL GS 自动扣减、Link ID 20–24 & 25–29/32–34、RAC 短消息（默认 5-slot Link ID 20 + 可选开启 M.2092-2 `#37/#38` 变长短消息与 Link ID 21–24、MAC 动态 SI 窗口与 15 min 3 次限流）、上行 200-burst 滑窗 ACK `#13` + 续配 + ACM/功控、下行 5-slot DSCH 3 子帧冗余 ACK `#29`。

### 文件清单
- `backend/src/vdes_sim/protocols/vde_sat/slotmap.py`（频道对 A–F 定义、3 子帧 810+720+720 SBB Slotmap、UL→DL GS 自动扣减、DSCH 6×5 子信道映射）
- `backend/src/vdes_sim/protocols/vde_sat/rac.py`（5-slot Link ID 20 与变长 `#37/#38` RAC 接入、MAC `#10` 动态 SI 窗口与 15 min 接入次数限流）
- `backend/src/vdes_sim/protocols/vde_sat/uplink_session.py`（`#20→#12→#30/#31/#32→#13` 200-burst 滑动窗口 ACK、续配计数、ACM 与功控指令）
- `backend/src/vdes_sim/protocols/vde_sat/downlink_session.py`（`#12→#30/#31/#32→#29` 5-slot DSCH 3 子帧冗余 ACK 与广播支持）
- `backend/src/vdes_sim/protocols/vde_sat/engine.py`（`VdeSatProtocolEngine`）

### TDD 测试用例清单（`backend/tests/test_phase5_vde_sat.py`）
- `test_sbb_slotmap_810_720_720_and_guard_slot`：验证 Pair A–F 频率/带宽、Subframe 0/1/2 总和 = 2250、半双工 UL→DL 自动扣减 RAC 末槽为 179 + 1 GS、全双工可免 GS。
- `test_rac_link20_vs_m2092_2_variable_37_38`：验证默认 5-slot Link ID 20 接入与开启 `#37/#38` + Link ID 21–24 变长短消息传输。
- `test_mac_si_window_and_15min_access_limit`：验证单船 15 min 内超 3 次 RAC 访问被限流，及 MAC `#10` 动态扩窗生效。
- `test_uplink_200_burst_sliding_window_ack13`：验证上行跨多子帧长报文传输、200-bit 掩码精准选择性重传、续配为 0 时停发、ACM/功控字段生效。
- `test_downlink_dsch_5slot_3subframe_ack29`：验证下行 DC0–DC5 精准绑定 6 个 5-slot DSCH 子信道、`#29` 丢失 1 子帧时靠 3 子帧冗余掩码恢复、连续 3 子帧无 ACK 终止。
- `test_leo_elevation_link_adaptation`：验证卫星过境仰角变化时遵循 PFD 掩模与仰角查表增益，低仰角自动回落稳健 Link ID。

### 验收命令
- `uv run --directory backend pytest tests/test_phase5_vde_sat.py -v --cov=vdes_sim.protocols.vde_sat --cov-report=term-missing`

---

## Phase 6：全栈耦合仲裁器、4 大预设场景、多进程扫参引擎与 FastAPI 后端

### 目标
将 4 大协议引擎集成至统一耦合仿真内核，实现多模船载优先级仲裁与自干扰、4 个 YAML 预设场景、多进程蒙特卡洛 Sweep 与 SLA 容量拐点检测，并补齐完整 REST + WebSocket API 与 CSV/JSON/Markdown 导出。

### 文件清单
- `backend/src/vdes_sim/coupling/arbiter.py`（`TransceiverArbiter`：P1 AIS > P2 ASM > P3 VDE-TER in TBB > P4 VDE-SAT，单发多收与自干扰阻塞）
- `backend/src/vdes_sim/coupling/simulator.py`（`VdesSimulator` 统一驱动 Standalone & Coupled 模式，输出 2250-slot 瀑布遥测与折损归因）
- `backend/src/vdes_sim/scenarios/schema.py` & `loader.py`（Pydantic v2 `ScenarioConfig`, `SweepRequest`, YAML/JSON 校验加载）
- `scenarios/{port_dense,coastal_transition,open_ocean_sat,emergency_storm}.yaml`
- `backend/src/vdes_sim/sweep/runner.py` & `sla.py`（`ProcessPoolExecutor` 并发扫参、95% CI 聚合、SLA 容量拐点器）
- `backend/src/vdes_sim/api/{routes.py,ws.py,exporter.py,jobs.py}`（完整 API 端点、WS 进度推送、CSV/JSON/Markdown 报告导出）

### TDD 测试用例清单（`backend/tests/test_phase6_*.py`）
- `test_coupled_priority_arbitration_and_self_interference`：验证同槽冲突下严格遵循 AIS > ASM > VDE-TER (控制区内) > VDE-SAT；验证船载发射期间本船接收受自干扰阻塞。
- `test_four_preset_scenarios_load_and_run`：加载并运行全部 4 个预设 YAML 场景，验证无报错且产出合理指标与效率折损归因。
- `test_sweep_engine_and_sla_knee_detection`：运行多进程 2-seed 扫参，验证确定性可复现、95% CI 计算正确，且正确识别 PDR / AIS 负载 SLA 拐点。
- `test_fastapi_rest_ws_and_exports`：利用 `TestClient` 测试全部 REST 端点、WebSocket 进度推送及 CSV/JSON/Markdown 导出格式完整性。

### 验收命令
- `uv run --directory backend pytest -v --cov=vdes_sim --cov-report=term-missing`

---

## Phase 7：React + TypeScript + ECharts 交互式可视化工作台与全栈验收

### 目标
构建深色专业工程仪表盘前端工作台，完整对接后端 REST/WebSocket API，实现场景可视化配置与 YAML/JSON 导入导出、单次/扫参任务提交与实时进度条、双轨容量极限对比图、2250 时隙占用瀑布热力图，以及一键数据与报告导出。

### 文件清单
- `frontend/src/api/{types.ts,client.ts,ws.ts}`
- `frontend/src/stores/workbenchStore.ts`
- `frontend/src/components/{HeaderBar.tsx,ScenarioPanel.tsx,YamlModal.tsx,SlaConfigPanel.tsx,ExportBar.tsx}`
- `frontend/src/charts/{CapacityDualTrackChart.tsx,LatencyCdfChart.tsx,EfficiencyLossChart.tsx,SlotWaterfallChart.tsx,DiagnosticsCharts.tsx}`
- `frontend/src/pages/WorkbenchPage.tsx`

### TDD 测试用例清单（`frontend/src/**/*.test.tsx`）
- `ScenarioPanel.test.tsx`：验证 4 大预设场景切换、独立/耦合模式切换、空闲 LC 借用与 `#37/#38` 开关联动。
- `YamlModal.test.tsx`：验证 YAML/JSON 导入校验错误提示与合法导入回填。
- `CapacityDualTrackChart.test.tsx`：验证理论解析上限虚线、仿真置信区间带与 SLA 拐点标注线正确映射至 ECharts option。
- `SlotWaterfallChart.test.tsx`：验证 2250 时隙多通道渲染、帧切换与颜色语义图例映射。
- `WorkbenchIntegration.test.tsx`：模拟 API & WebSocket 流，验证完整提交流程、实时进度更新与 CSV/JSON/MD 导出触发。

### 验收命令
- `npm --prefix frontend test`
- `npm --prefix frontend run build`
- `uv run --directory backend pytest -v`

---

## Phase 8：前后端一体化打包与双端发布（macOS & Windows）

### 目标
在不破坏原有前后端分离开发模式的前提下，实现基于 **Electron 桌面壳 + PyInstaller (`onedir`) 后端 Sidecar + FastAPI 单源静态 SPA 托管** 的跨平台桌面端一体化打包方案，支持 macOS (`.dmg` / `.zip`) 与 Windows (`.exe` 安装包 + 便携 `.zip`) 双端本地构建与 GitHub Actions 自动化矩阵发布。

### 文件清单
- **后端路径隔离、SPA 托管与打包启动器**：
  - `backend/src/vdes_sim/core/paths.py`（开发态 / `sys._MEIPASS` 冻结态只读资源目录与平台标准用户可写数据目录解析）
  - `backend/src/vdes_sim/scenarios/loader.py`（接入 `core/paths.py` 实现内置预设与可写自定义场景隔离）
  - `backend/src/vdes_sim/api/app.py`（补齐 `/api/health` 别名、静态 `frontend/dist` 挂载与非 `/api|/ws|/docs` SPA Fallback）
  - `backend/src/vdes_sim/launcher.py` & `backend/launcher.py`（顶层 `multiprocessing.freeze_support()`、`--port 0` 动态端口绑定、`VDES_BACKEND_READY` 单行 stdout 握手信号、`--watch-stdin` 孤儿防护）
  - `backend/pyproject.toml`（补充 `packaging` 依赖组包含 `pyinstaller`）
- **前端相对路径与动态 WebSocket 适配**：
  - `frontend/src/api/ws.ts` & `frontend/src/api/ws.test.ts`（彻底移除硬编码 `8000` 端口，动态适配 `window.location.host` 与 `ws://` / `wss://`）
- **PyInstaller 规格与图标生成**：
  - `packaging/pyinstaller/vdes_backend.spec`（`onedir` 模式、显式 `hiddenimports`、打入 `scenarios/` 与 `frontend/dist/`）
  - `scripts/generate_icons.py` & `packaging/icons/`（自动生成雷达/卫星风格 SVG、PNG、`.icns`、`.ico` 图标）
- **Electron 桌面壳与打包配置**：
  - `desktop/package.json`、`desktop/electron-builder.yml`
  - `desktop/src/{main.mjs,preload.cjs,splash.html}`（Sidecar 启动/就绪握手/健康轮询、Splash 加载页、菜单栏含 DevTools/重启后端/打开日志与数据目录、原生保存下载提示、跨平台进程树彻底清理）
- **自动化脚本、冻结冒烟测试与双端 CI**：
  - `scripts/smoke_test_bundle.py`（启动真实冻结二进制、解析 `VDES_BACKEND_READY`、校验 `/` + `/api/health` + `/api/v1/scenarios`、运行真实多进程 2-point Sweep、校验 5 s 内干净退出无残留进程）
  - `scripts/build_mac.sh`、`scripts/build_win.ps1`
  - `.github/workflows/build-desktop.yml`

### TDD 测试用例清单
- `backend/tests/test_paths.py`：验证开发模式、`sys._MEIPASS` 模拟冻结模式、macOS/Windows 平台可写数据目录解析、环境变量覆写及自定义场景路径隔离。
- `backend/tests/test_launcher.py`：验证动态空闲端口（`--port 0`）绑定、`VDES_BACKEND_READY` 就绪信号、`/api/health` 与 `/api/v1/health`、静态资源与 SPA 路由回退（`/sweep` 返回 `index.html`，`/api/nonexistent` 仍返回 `404` JSON 而非 HTML），以及 `--watch-stdin` EOF 自动退出。
- `frontend/src/api/ws.test.ts`：验证动态 `http:`/`https:` 与任意动态端口下的 WebSocket URL 构建，无硬编码 `localhost:8000`。
- `scripts/smoke_test_bundle.py`：对真实 PyInstaller 编译出的 `vdes_backend` 冻结产物执行端到端冒烟验证（含多进程 2-point Sweep 与 5 秒进程树退出断言）。

### 验收命令
- `uv run --directory backend pytest -v`
- `npm --prefix frontend test && npm --prefix frontend run build`
- `bash scripts/build_mac.sh`（macOS 本地全链路实测构建 + 冒烟测试 + `release/` 产出验证）
