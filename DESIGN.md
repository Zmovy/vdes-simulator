# DESIGN.md — VDES & AIS 仿真平台软件架构设计文档

> 本文档定义系统的 Monorepo 结构、后端分层架构、时隙步进离散事件仿真（DES）内核、独立/耦合双模式仲裁接口、可扩展插件协议（ABC）、REST/WebSocket API 契约以及前端交互式可视化工作台架构。

---

## 1. Monorepo 目录结构

```text
vdes-sim/
├── AGENTS.md                   # AI 协作宪章与 TDD 铁律
├── SPEC.md                     # 标准协议规格书与理论公式
├── DESIGN.md                   # 软件架构设计文档（本文件）
├── IMPLEMENT.md                # Phase 0–8 分阶段实施手册
├── PROCESS.md                  # 项目进度与交接账本
├── .github/workflows/
│   └── build-desktop.yml       # macOS & Windows 双端矩阵自动化打包与冒烟验证 CI
├── docs/
│   └── standards/              # ITU-R M.2092-2 & M.1371-6 PDF 原件（只读事实基准）
├── scenarios/                  # 4 大内置 YAML 预设场景 + Schema 示例
│   ├── port_dense.yaml
│   ├── coastal_transition.yaml
│   ├── open_ocean_sat.yaml
│   └── emergency_storm.yaml
├── backend/                    # Python 3.11+ (uv + Python 3.12) 仿真与 API 后端
│   ├── pyproject.toml
│   ├── launcher.py             # PyInstaller 冻结启动入口（顶层 freeze_support）
│   ├── src/vdes_sim/
│   │   ├── launcher.py         # 动态端口绑定、stdout 就绪信号与 stdin EOF 守卫
│   │   ├── core/               # 时基、路径隔离(paths.py)、拓扑、运动学、随机种子、指标采集
│   │   ├── phy/                # WGS-84/LEO 几何、传播损耗、天线/PFD、SINR/PER/捕获
│   │   ├── analytics/          # 各子系统理论容量解析上限计算器
│   │   ├── protocols/
│   │   │   ├── ais/            # M.1371-6: Class A, Class B SO/CS, CH75/76 Msg 27
│   │   │   ├── asm/            # M.2092-2 Annex 3: RATDMA, MITDMA, 静默期与限流
│   │   │   ├── vde_ter/        # M.2092-2 Annex 4: Hexslot, TBB, RAC/LC, ACM, 借用开关
│   │   │   └── vde_sat/        # M.2092-2 Annex 5: SBB, GS, RAC/#37/#38, UL/DL 会话
│   │   ├── coupling/           # 船载多模终端仲裁器 (P1>P2>P3>P4) 与单发多收自干扰
│   │   ├── plugins/            # Python ABC 抽象基类（调度器/ACM/RAC退避/流量/传播）
│   │   ├── scenarios/          # YAML/JSON 场景配置 Schema (Pydantic v2) 与加载器
│   │   ├── sweep/              # 多进程扫参引擎、蒙特卡洛聚合、SLA 容量拐点定位
│   │   └── api/                # FastAPI 路由、WebSocket 进度流、SPA 托管、数据/报告导出
│   └── tests/                  # pytest 单元、协议合规、集成、路径与启动器测试
├── frontend/                   # React + TypeScript + Vite + Tailwind CSS + ECharts
│   ├── package.json
│   ├── vite.config.ts
│   ├── tsconfig.json
│   └── src/
│       ├── api/                # 相对路径 REST & 动态 Host WebSocket 客户端
│       ├── stores/             # React 状态管理（场景配置、运行任务、结果缓存）
│       ├── components/         # 工程仪表盘 UI、参数表单、YAML 编辑器、导出器
│       ├── charts/             # ECharts 双轨容量曲线、时延 CDF、2250 时隙瀑布图
│       └── pages/              # 主工作台布局
├── packaging/
│   ├── pyinstaller/
│   │   └── vdes_backend.spec   # PyInstaller onedir 规格文件（含 hiddenimports 与数据目录）
│   └── icons/                  # 自动生成的矢量 SVG / PNG / .icns / .ico 应用图标资源
├── desktop/                    # 轻量化 Electron 桌面壳工程 + electron-builder.yml
│   ├── package.json
│   ├── electron-builder.yml
│   └── src/
│       ├── main.mjs            # Electron 主进程：Sidecar 托管、就绪握手、菜单、下载与进程树清理
│       ├── preload.cjs         # 安全上下文桥接脚本
│       └── splash.html         # 启动加载等待页
├── scripts/                    # 跨平台一键构建、图标生成与真实冻结产物冒烟测试脚本
│   ├── generate_icons.py
│   ├── smoke_test_bundle.py
│   ├── build_mac.sh
│   └── build_win.ps1
└── release/                    # 本地打包最终交付产物目录（.gitignore 忽略）
```

---

## 2. 后端分层架构与仿真内核设计

### 2.1 分层依赖原则
依赖方向严格自顶向下，下层严禁反向导入上层：
```text
api (FastAPI / WS)
  └── sweep (ProcessPoolExecutor / Monte Carlo / SLA Knee)
        └── scenarios (YAML/JSON Config & Builder)
              └── coupling (MultiModeTransceiver & Priority Arbiter)
                    ├── protocols.{ais, asm, vde_ter, vde_sat} (独立可测子引擎)
                    │     └── plugins (Scheduler / ACM / Backoff / Traffic ABCs)
                    ├── analytics (Theoretical Upper Bound Calculator)
                    └── phy (LinkBudget, Antenna/PFD, Capture, PER)
                          └── core (SimClock, Entities, SlotMap, Telemetry)
```

### 2.2 混合“时隙步进 + 离散事件”内核（Slot-Stepped DES）
由于 AIS、ASM、VDE-TER、VDE-SAT 全部严格对齐同一 UTC 2250 时隙网格（26.667 ms/slot），采用 **以全局时隙 `global_slot = frame * 2250 + slot` 为主拍的同步步进引擎**，内部结合优先队列处理亚秒级业务到达与状态机定时器：

每个仿真时隙 `t` 的确定性执行流水线（5 阶段原子管线）：
1. **Stage 1 — 拓扑与业务更新（Kinematics & Traffic）**：
   - 更新移动船只位置/航速/航向（按配置步长如每秒更新）及 600 km LEO 卫星轨道位置与仰角；
   - 由 `BaseTrafficGenerator` 产生新到达的短消息或长报文会话并投入各节点协议队列。
2. **Stage 2 — 发射意图收集（TX Proposal Collection）**：
   - 每个启用的协议引擎（AIS / ASM / VDE-TER / VDE-SAT）独立基于本地帧图与状态机，决定本节点在时隙 `t` 是否提出发射请求 `TxProposal(node_id, subsystem, channel, link_id, num_slots, power_w, priority, payload_meta)`。
   - **独立模式**：仅运行所选单一子系统的提案。
   - **全栈耦合模式**：所有活跃子系统提案交由节点级 `TransceiverArbiter` 裁决。
3. **Stage 3 — 节点级多模共存仲裁（Coupling Arbitration）**：
   - 若节点当前处于多时隙发射锁定（`tx_lock_until > t`）或 AIS 邻槽切换保护期，低优先级提案被抑制/退避；
   - 同槽多提案严格按 **`P1 (AIS) > P2 (ASM) > P3 (VDE-TER in TBB) > P4 (VDE-SAT)`** 选出唯一获胜发射；被抢占的提案回调所属协议引擎触发标准退避或重试计数；
   - 标记该节点本时隙为 `TX_ACTIVE`，在共址半双工配置下阻塞本节点同槽所有接收（记录 `self_interference_blocked` 指标）。
4. **Stage 4 — 物理层信道传播与冲突捕获（Vectorized PHY Medium）**：
   - 按物理信道（频率 + 带宽重叠集合）分组本时隙所有激活发射；
   - 利用 NumPy 向量化矩阵一次性计算发射机→接收机的接收功率 $P_{\text{rx}}$、噪声底 $N_0+I_0$、同频干扰和 $I_{\text{co}}$、有效 $\text{SINR}$、CQI 与 PER 抽样判定；
   - 对 600 km LEO 卫星链路同时计算下行 PFD 掩模钳位与传播时延。
5. **Stage 5 — 协议状态机交付与遥测记录（Delivery & Telemetry）**：
   - 将成功解码的突发交付接收节点协议栈（更新 SOTDMA/MITDMA 外部槽图、触发 ACK/NACK、推进长报文重组、记录端到端时延）；
   - 将失败/冲突/静默/抢占事件写入轻量环形缓冲区，供 2250 时隙瀑布图与效率折损归因统计使用。

> **性能保障**：在 500–2000 艘船规模下，Stage 4 采用 NumPy 广播矩阵计算（仅对活跃发射行与对应接收列求值，稀疏发射时每槽仅数个发射机），避免 $O(N^2)$ Python 循环，确保单分钟 2250 槽仿真耗时在毫秒至亚秒级。

---

## 3. 解耦与全栈耦合仲裁接口

### 3.1 统一协议子引擎接口 (`ProtocolEngine` ABC)
4 个协议引擎均实现统一接口，确保既可被单元测试独立驱动，也可无缝挂载至耦合工作台：
```python
class ProtocolEngine(ABC):
    @property
    @abstractmethod
    def subsystem(self) -> SubsystemType: ...

    @abstractmethod
    def on_slot_start(self, ctx: SlotContext) -> list[TxProposal]: ...

    @abstractmethod
    def on_tx_granted(self, proposal: TxProposal, ctx: SlotContext) -> None: ...

    @abstractmethod
    def on_tx_preempted(self, proposal: TxProposal, reason: PreemptReason, ctx: SlotContext) -> None: ...

    @abstractmethod
    def on_rx_burst(self, rx_event: RxBurstEvent, ctx: SlotContext) -> None: ...

    @abstractmethod
    def on_slot_end(self, ctx: SlotContext) -> None: ...

    @abstractmethod
    def get_slot_occupancy_view(self, node_id: int) -> SlotStateView: ...
```
- **跨层共享视图（`SharedSlotLedger`）**：在耦合模式下，各船维护统一的 2250 槽多信道状态视图（AIS1/2、ASM1/2、VDE-TER、VDE-SAT），供 ASM § A3-4.5.3 和 VDE-TER § A4-4.21.1 的 5 级 AIS 保护候选时隙规则直接查询；在独立模式下，未启用信道默认返回 `FREE`，实现零分支污染。

---

## 4. 可扩展插件协议（Python ABCs）

在 `backend/src/vdes_sim/plugins/` 中定义以下抽象基类与注册表（`PluginRegistry`），用户可通过场景 YAML 中的策略名或自定义 Python 类注入实验算法：

1. **`BaseResourceScheduler(ABC)`**：VDE-TER 岸站 / VDE-SAT 卫星长报文 LC 分配与续配算法（内置 `FifoScheduler`、`ShortestJobFirstScheduler`、`PriorityWeightedScheduler`）。
2. **`BaseAcmPolicy(ABC)`**：基于历史 CQI 与 ACK/NACK 状态的 MCS 速率自适应策略（内置 `ThresholdHysteresisAcm`、`FixedLinkIdAcm`）。
3. **`BaseRacBackoffPolicy(ABC)`**：RAC 拥塞控制与选择间隔动态调节算法（内置 `StandardFixedSiPolicy`、`LoadAdaptiveMacSiPolicy`）。
4. **`BasePropagationModel(ABC)`**：地面/星地路径损耗与衰落模型（内置 `MaritimeTwoRayModel`、`FreeSpaceLeoModel`、`LogNormalShadowingWrapper`）。
5. **`BaseTrafficGenerator(ABC)`**：业务流到达发生器（内置 `PoissonTrafficGenerator`、`PeriodicTrafficGenerator`、`BurstStormTrafficGenerator`）。

---

## 5. 多进程扫参引擎与 SLA 容量分析

- **并行执行**：`SweepRunner` 使用 `concurrent.futures.ProcessPoolExecutor` 对 `(sweep_point, random_seed)` 笛卡尔积任务并发派发，子进程间仅传递不可变 `ScenarioConfig` 与聚合摘要，避免大对象序列化瓶颈。
- **统计聚合**：对每个扫描点跨 $M$ 个随机种子计算均值、标准差、95% 置信区间（t 分布/正态近似）、P50/P95/P99 时延分位数与效率折损分解项。
- **SLA 容量拐点器**：支持单调/非单调扫描曲线判定，输出精确拐点 `capacity_knee_value`、受限瓶颈指标（如 `pdr` / `latency_p95` / `ais_channel_load`）以及相对理论上限的**协议效率比（Efficiency Ratio）**。

---

## 6. REST & WebSocket API 契约（FastAPI）

所有接口均挂在 `/api/v1` 前缀下，使用 Pydantic v2 自动生成 OpenAPI 3.1 Schema：

| 方法与路径 | 用途 | 核心请求/响应字段 |
| :--- | :--- | :--- |
| `GET /api/v1/health` | 健康检查与版本信息 | `{status: "ok", version, standards: ["ITU-R M.2092-2", "ITU-R M.1371-6"]}` |
| `GET /api/v1/scenarios` | 列出内置 4 大预设（`source="builtin"`）、用户自定义场景（`source="custom"`）与插件选项 | `scenarios: list[ScenarioSummary]`, `plugins: PluginCatalog` |
| `GET /api/v1/scenarios/{id}` | 获取指定内置预设或自定义场景完整配置（`?format=json\|yaml`） | `ScenarioConfig` 或 YAML 文本 |
| `POST /api/v1/scenarios/custom` | 新建并持久化用户自定义场景至 `scenarios/custom/<id>.yaml`（支持 `?overwrite=true`，拒绝非法 ID/路径穿越及与内置预设重名） | 请求 `ScenarioConfig` → 返回 `201 ScenarioSummary` |
| `PUT /api/v1/scenarios/custom/{id}` | 更新已有用户自定义场景（拒绝修改只读内置预设 `403`） | 请求 `ScenarioConfig` → 返回 `200 ScenarioSummary` |
| `DELETE /api/v1/scenarios/custom/{id}` | 删除已有用户自定义场景（拒绝删除只读内置预设 `403`） | `{id, deleted: true}` |
| `POST /api/v1/scenarios/validate` | 校验用户编辑或导入的 YAML/JSON 场景 | `{valid: bool, errors: list[str], normalized: ScenarioConfig}` |
| `POST /api/v1/analytics/bounds` | 实时计算当前配置下各子系统理论解析上限 | `AnalyticalBoundsResponse`（理想吞吐、ALOHA 上限、最大用户数） |
| `POST /api/v1/simulations/run` | 提交单次仿真任务（异步后台执行） | 请求 `ScenarioConfig` → 返回 `{job_id, status}` |
| `POST /api/v1/sweeps/run` | 提交多参数蒙特卡洛扫参任务 | 请求 `SweepRequest` → 返回 `{job_id, total_runs}` |
| `GET /api/v1/jobs/{job_id}` | 查询任务状态与完整结果（含时隙矩阵/曲线数据） | `JobResultResponse` |
| `DELETE /api/v1/jobs/{job_id}` | 取消运行中的仿真或扫参任务 | `{job_id, status: "cancelled"}` |
| `WS /api/v1/ws/jobs/{job_id}` | 实时推送进度百分比、当前扫描点中间指标与完成通知 | `{type: "progress"\|"point_done"\|"completed"\|"error", ...}` |
| `GET /api/v1/jobs/{job_id}/export` | 一键导出实验结果（`?format=csv\|json\|markdown`） | 文件流下载（原始 CSV/JSON 或自动生成的 Markdown 实验分析报告） |

---

## 7. 前端交互式可视化工作台架构

采用 **React 18 + TypeScript (Strict) + Vite + Tailwind CSS + ECharts 5**，定位为**现代清爽浅色工程工作台（Light Engineering Workbench，支持一键切换低饱和深色模式）**，全站采用专业中文工程术语并合理保留 ITU 国际标准缩写（`VDES` / `AIS` / `ASM` / `VDE-TER` / `VDE-SAT` / `PDR` / `CDF` / `SINR` / `PFD` / `ACM` / `RAC` / `LC`）：

### 7.1 布局与核心视图
- **顶栏（Header）**：系统品牌与后端在线状态胶囊、ITU-R M.2092-2 / M.1371-6 标准基线、当前激活任务进度条与取消操作、浅色/深色主题一键切换按钮、快捷导出按钮组（CSV / JSON / Markdown）。
- **左侧配置区（场景与参数工作台）**：
  - 顶部清晰分区展示 **「内置预设场景」**（紧凑 `2×2` 只读卡片）与 **「我的自定义场景」**（持久化列表，支持新建、选择、删除），提供 `+ 新建场景`、`完整编辑器`、`另存为自定义` 与 `YAML` 快捷入口；修改任意参数时展示 `已修改 · 未保存` 状态条，支持 `保存修改`（自定义场景）或 `还原默认`；
  - **可视化场景配置编辑器（`ScenarioEditorModal`）**：6 大标签页（基础与模式 / 海域拓扑与设施含岸站与 LEO 卫星增删改 / 子系统协议含 LAIS Msg 27 与 ASM Link ID 4 开关 / 业务流量模型含 `#37/#38` 变长多档位 / 物理层与 SLA 含星载干扰 $I_0$ / YAML·JSON 双向源码同步）；
  - **智能联动防坑**：勾选启用原本关闭的子系统时，若到达率为 `0` 则自动填充合理默认正值业务速率（并在缺失必需基础设施时自动补入默认岸站或 600 km LEO 卫星），通过顶部轻提示条告知用户；
  - 全局唯一一处运行模式切换（`全栈耦合模式` vs `单子系统独立模式`）、核心仿真参数（船数、时长、覆盖半径、随机种子）、主操作按钮（`运行单次仿真` / `运行扫参分析`）及蒙特卡洛扫参配置首屏直达；
  - 默认折叠的高级参数抽屉：`子系统与高级协议参数` 与 `SLA 门限与理论上限`（实时联动 `/api/v1/analytics/bounds`）。
- **主画布（实验上下文摘要条 + 4 个中文工程分析标签页）**：
  - **实验上下文摘要条**：固定展示当前场景名称、运行模式、船数/时长/种子、已启用子系统与当前视图数据来源；
  - **KPI 指标卡**：采用 `tabular-nums` 等宽数字与克制色彩语义（正常态统一中性深色，仅超 SLA 警戒线或存在跨系统抢占/自干扰时高亮警示色），附带参考红线说明；
  1. **容量极限双轨对比**：
     - 单次仿真模式支持「线性坐标 / 对数坐标」切换（对数坐标以 `0.1 kbps` 为统一向上基线）、限制最大柱宽并配套子系统效率与 PDR 明细卡；
     - 扫参模式呈现吞吐量双轨曲线（实测均值 + 95% 置信区间 + 理论解析上限虚线 + SLA 容量拐点垂直标注）、PDR/AIS 负载曲线与时延均值/P95 曲线；
     - 端到端时延累积分布 (CDF) 图（充足右侧留白确保 `P50`/`P95` 零裁切，并与 KPI 指标口径一致）；
     - 容量效率折损归因图（横向预算堆叠条 + 6 项中文图例明细卡片，逐项列示 `kbps` 与占比 `%`）。
  2. **2250 时隙瀑布图**：
     - ECharts Canvas 渲染单帧 2250 时隙 **10 通道**矩阵（将 LAIS 拆分为独立的 `CH 75` 与 `CH 76` 双泳道），纵轴中文+频点分轨，7 种柔和语义状态筛选（成功发射、同频冲突、ARQ 重传、控制信令、强制静默期、跨系统抢占、半双工自干扰），支持多帧切换与单 Hexslot/单时隙缩放。
  3. **子系统协议诊断**：
     - AIS 双信道负载与意定复用/拥塞统计、**LAIS 长距 Msg 27（CH 75 / CH 76）独立卡片**、**ASM 卫星上行（Link ID 4）与静默/限流卡片**、VDE-TER ACM Link ID 柱状分布、**VDE-SAT 上/下行 Link ID（20–24 / 25–29 / 32–34）与消息类型分布切换图**、以及 VDE-SAT 600 km LEO 仰角与链路质量 / PFD 余量双轴曲线。
  4. **实验报告与数据导出**：
     - 在线预览自动生成的 Markdown 工程报告或切换查看原始 JSON 数据，支持一键下载 `.md` / `.csv` / `.json`。

---

## 8. 跨平台桌面端打包与进程生命周期架构（Phase 8）

### 8.1 Electron + PyInstaller (`onedir`) Sidecar 架构
```text
┌──────────────────────────────────────────────────────────────────────────┐
│ Electron Main Process (desktop/src/main.mjs)                             │
│  ├─ 1. 立即打开 BrowserWindow 展示本地 Splash 启动页                       │
│  ├─ 2. 拉起 extraResources/backend/vdes_backend(--host 127.0.0.1 --port 0│
│  │     --watch-stdin)，macOS 使用 detached 进程组，Windows 正常子进程树     │
│  ├─ 3. 逐行解析 stdout 捕获 VDES_BACKEND_READY:{"port": <port>}           │
│  ├─ 4. 轮询 GET http://127.0.0.1:<port>/api/health 确认 HTTP 服务就绪      │
│  ├─ 5. 窗口导航至 http://127.0.0.1:<port>，启用原生下载保存提示与工程菜单    │
│  └─ 6. before-quit / window-all-closed：关闭 stdin + SIGTERM，超时强杀树   │
└──────────────────────────────────┬───────────────────────────────────────┘
                                   │ stdin EOF / stdout READY / HTTP+WS
┌──────────────────────────────────▼───────────────────────────────────────┐
│ PyInstaller onedir Sidecar: vdes_backend (backend/launcher.py)           │
│  ├─ 顶层第一时间调用 multiprocessing.freeze_support()                     │
│  ├─ 预先绑定 127.0.0.1:0 Socket 获取 OS 分配空闲端口并交由 Uvicorn 接管     │
│  ├─ 挂载 FastAPI：/api/health + /api/v1/* + WS + frontend/dist SPA 托管   │
│  ├─ core/paths.py：只读资源(_internal/scenarios, frontend/dist) 与        │
│  │  用户可写目录(Application Support / %APPDATA%) 严格分离                 │
│  └─ 后台 stdin 守卫线程：主壳崩溃断连时触发 Uvicorn 优雅退出并回收子进程池  │
└──────────────────────────────────────────────────────────────────────────┘
```

### 8.2 路径隔离策略（`vdes_sim.core.paths`）
- `is_frozen()`：检测 `getattr(sys, "frozen", False)` 判断是否处于 PyInstaller 冻结运行态。
- `get_bundle_root()`：冻结态优先返回 `Path(sys._MEIPASS)`（PyInstaller 6 `onedir` 即 `_internal/`），退化返回可执行文件父目录；开发态返回仓库根目录。
- `get_builtin_scenarios_dir()` / `get_frontend_dist_dir()`：优先读取环境变量 `VDES_SCENARIOS_DIR` / `VDES_FRONTEND_DIST_DIR`，否则从 `get_bundle_root()` 定位只读资源。
- `get_user_data_dir()`：优先读取环境变量 `VDES_DATA_DIR`，否则按平台解析至 `~/Library/Application Support/VDES-AIS-Simulator`（macOS）或 `%APPDATA%/VDES-AIS-Simulator`（Windows），派生 `scenarios/custom/`、`exports/` 与 `logs/` 三个可写子目录。
- `scenarios/loader.py` 委托 `core/paths.py`：`get_scenarios_dir()` 指向内置只读预设；`get_custom_scenarios_dir()` 在冻结态或显式指定 `VDES_DATA_DIR` 时落盘至用户可写目录，常规开发态保持仓库 `scenarios/custom/` 零侵入兼容。

### 8.3 进程清理与防孤儿机制
1. **正常退出**：Electron `before-quit` / `window-all-closed` 立即关闭后端子进程 `stdin` 并发送终止信号；
2. **后台兜底**：后端 `--watch-stdin` 守护线程阻塞读取 `sys.stdin` 直到 EOF，在 Electron 进程被强制终止（SIGKILL / 任务管理器结束）时自动设置 Uvicorn `server.should_exit = True` 并通知 `JobManager` 取消运行中任务；
3. **跨平台强杀进程树**：若后端在宽限期（3 s）内未退出，Electron 按平台执行彻底清理——Windows 调用 `taskkill /pid <pid> /T /F`，macOS/POSIX 向进程组发送 `process.kill(-pid, "SIGTERM")` / `"SIGKILL"`，杜绝残留子进程。

### 8.4 双端构建与 CI 矩阵流水线
- **本地一键构建**：`scripts/build_mac.sh`（macOS）与 `scripts/build_win.ps1`（Windows PowerShell），串联执行图标生成 → 前端 `npm run build` → PyInstaller `onedir` 编译 → `scripts/smoke_test_bundle.py` 真实冻结产物冒烟验证（含多进程 2-point Sweep 与 5 s 退出检查）→ `electron-builder` 打包输出至 `release/`。
- **GitHub Actions 矩阵**（`.github/workflows/build-desktop.yml`）：支持 `workflow_dispatch` 与 `v*` tag 触发，在 `macos-latest` (`arm64`) 与 `windows-latest` (`x64`) 双 Runner 上并行执行全量单测、打包、冻结冒烟测试与安装包归档/Release 发布。
