# VDES & AIS 通信容量仿真平台

面向海事通信容量评估、协议机理验证与算法对比的**协议时隙级离散事件仿真（DES）与交互式可视化工作台**，严格依据国际电信联盟最新标准构建：

- **ITU-R M.2092-2 (02/2026)**：VHF 数据交换系统（VDES：ASM、VDE-TER、VDE-SAT）
- **ITU-R M.1371-6 (02/2026)**：海上移动业务 VHF 自动识别系统（AIS）

---

## 核心特性

- **4 大子系统完整建模**：统一对齐 60 秒 / 2250 时隙（26.67 ms/槽）UTC 时基，完整实现 `AIS`（Class A、Class B SO/CS、CH 75/76 长距 Msg 27）、`ASM`（RATDMA、MITDMA、强制静默期与 50+22 限流）、`VDE-TER`（Hexslot、TBB/RAC/LC、ACM、空闲 LC 借用）与 `VDE-SAT`（600 km LEO 过境、PFD 掩模、半双工保护时隙、`#37/#38` 变长短消息）。
- **独立与全栈耦合双模式**：支持「单子系统独立模式」测定纯净协议极限，也支持「全栈耦合模式」真实还原船载多模终端的单发射机优先级仲裁（`P1 AIS > P2 ASM > P3 VDE-TER > P4 VDE-SAT`）与共址半双工自干扰阻塞。
- **理论解析上限 vs 时隙仿真双轨对比**：实时计算 ITU 无碰撞理论容量上限，与仿真有效吞吐量（含 95% 置信区间）同图对照，并拆解 6 项容量效率折损归因。
- **多进程扫参与 SLA 容量拐点定位**：基于多进程蒙特卡洛并行扫参，自动检测 `PDR`、`AIS` 信道负载与端到端时延的 `SLA` 瓶颈并线性插值定位容量拐点。
- **全中文交互式工作台与一键导出**：内置 4 个典型海事场景与可持久化自定义场景管理（6 模块可视化编辑器 + YAML/JSON 双向同步）、2250 时隙 10 通道无损聚合瀑布图（CH 75/76 独立分轨）、深度协议诊断视图与浅/深双主题，支持一键导出 `CSV`、`JSON` 与自动化 `Markdown` 实验报告。
- **跨平台桌面端一体化发布（macOS & Windows）**：基于 Electron 桌面壳 + PyInstaller (`onedir`) 后端 Sidecar + FastAPI 单源 SPA 托管，终端用户**无需安装 Python 或 Node.js，双击即可运行**，同时保留完整的前后端分离热重载开发工作流。

---

## 桌面端下载与安装（免配环境，推荐）

普通工程用户无需配置 Python 或 Node.js 环境，直接前往 [GitHub Releases](https://github.com/Zmovy/vdes-simulator/releases)（或仓库 [Actions](https://github.com/Zmovy/vdes-simulator/actions) 构建产物）下载对应平台安装包即可双击运行：

| 平台与架构 | 交付产物 | 说明 |
| :--- | :--- | :--- |
| **macOS (`arm64`)** | `VDES-AIS-Simulator-<ver>-mac-arm64.dmg` / `.zip` | 拖入 `Applications` 后双击启动；首次打开如遇未签名拦截，可右键「打开」或在终端执行 `xattr -cr /Applications/VDES-AIS-Simulator.app` |
| **Windows (`x64`)** | `VDES-AIS-Simulator-<ver>-win-x64.exe` | NSIS 图形化安装向导，支持自定义安装目录与创建桌面快捷方式 |
| **Windows 便携版 (`x64`)** | `VDES-AIS-Simulator-<ver>-win-x64.zip` | 绿色免安装，解压后直接双击 `VDES-AIS-Simulator.exe` 运行 |

- **用户数据隔离目录**（自定义场景、导出结果与后端运行日志，升级或重装不丢失）：
  - **macOS**：`~/Library/Application Support/VDES-AIS-Simulator`
  - **Windows**：`%APPDATA%\VDES-AIS-Simulator`
  - 也可在桌面应用顶部菜单栏直接点击 **`文件 → 打开用户数据目录 / 打开自定义场景目录 / 打开运行日志目录`** 快速访问。

---

## 源码开发模式：环境要求与安装

### 环境要求

| 组件 | 版本要求 | 说明 |
| :--- | :--- | :--- |
| **Python** | `>= 3.11`（推荐 `3.12`） | 后端仿真引擎与 FastAPI 服务 |
| **uv** | 最新稳定版 | Python 依赖与虚拟环境管理（自动按 `backend/uv.lock` 安装） |
| **Node.js** | `>= 18`（推荐 `20` / `22` LTS） | 前端 Vite 构建与开发服务器 |
| **npm** | 随 Node.js 自带 | 前端依赖安装与脚本执行 |

### 安装步骤

在仓库根目录依次安装后端与前端依赖：

```bash
# 1. 安装后端 Python 依赖（包含测试与开发工具）
uv sync --directory backend

# 2. 安装前端 Node.js 依赖
npm --prefix frontend install
```

---

## 快速启动（Quick Start）

分别打开两个终端窗口，在仓库根目录启动后端与前端服务：

**终端 1 — 启动后端 FastAPI 服务（默认端口 `8000`）：**

```bash
uv run --directory backend uvicorn vdes_sim.api.app:app --reload --port 8000
```

**终端 2 — 启动前端 Web 工作台（默认端口 `5173`）：**

```bash
npm --prefix frontend run dev
```

### 访问与验证

1. **打开工作台**：浏览器访问 [http://localhost:5173](http://localhost:5173)。
   - 前端开发服务器（`frontend/vite.config.ts`）已自动将 `/api` 下的 HTTP 与 WebSocket 请求代理至 `http://127.0.0.1:8000`，无需额外配置跨域。
2. **确认服务健康**：
   - 页面顶栏左上角显示绿色胶囊 **`后端在线 · v0.1.0`** 即表示连接正常（右上角可一键切换「深色模式 / 浅色模式」）。
   - 也可通过命令行验证健康检查接口：
     ```bash
     curl http://127.0.0.1:8000/api/v1/health
     ```
     预期返回：
     ```json
     {"status":"ok","version":"0.1.0","standards":["ITU-R M.2092-2 (02/2026)","ITU-R M.1371-6 (02/2026)"]}
     ```
3. **查看后端交互式 API 文档**：访问 [http://127.0.0.1:8000/docs](http://127.0.0.1:8000/docs)。

---

## Web 工作台使用指南

工作台采用“左侧参数配置 + 右侧 4 标签页分析画布”布局，按以下 4 步即可完成完整实验。

### 第一步：选择场景

在左侧栏顶部的 **「预设仿真场景」** 2×2 卡片网格中点击切换内置场景。切换场景后，左侧「蒙特卡洛扫参设置」也会自动匹配该场景最典型的默认扫描变量与取值。

| 预设场景 | 配置文件 | 默认规模 | 启用子系统 | 适用测试目标 |
| :--- | :--- | :--- | :--- | :--- |
| **繁忙港口/海峡近岸高密区** | `scenarios/port_dense.yaml` | 80 艘 · 2 分钟 | `AIS` + `ASM` + `VDE-TER` | 验证 `AIS` 50% 安全负载红线、单船 1-`LC` 保护与 `VDE-TER` 空闲 `LC` 借用增益 |
| **近海/离岸过渡区** | `scenarios/coastal_transition.yaml` | 60 艘 · 2 分钟 | `AIS` + `ASM` + `VDE-TER` | 量化 8–32 NM 离岸走廊边缘低 `SINR` 触发 `ACM` 调阶（Link ID 19→18→17）及覆盖区内外船间中继/直连效率 |
| **远洋开阔海域卫星覆盖** | `scenarios/open_ocean_sat.yaml` | 120 艘 · 3 分钟 | `AIS` (含 LAIS CH 75/76) + `ASM` (Link ID 4 星载) + `VDE-SAT` | 评估 600 km LEO 过境、专用频道对 A、`#37/#38` 多档位变长短消息、星载外部干扰 $I_0$ 以及仰角与 `PFD` 掩模约束 |
| **突发应急/高并发接入风暴** | `scenarios/emergency_storm.yaml` | 120 艘 · 2 分钟 | `AIS` + `ASM` + `VDE-TER` + `VDE-SAT` | 模拟 20 秒突发应急风暴下的四栈并发冲击，检验 `RAC` 碰撞、`ASM` 2×/3× 静默期、空闲 `LC` 借用与星地动态扩窗 |

### 第二步：配置参数

1. **仿真运行模式**（左侧核心区唯一全局开关）：
   - **`全栈耦合模式`**：同时激活多个子系统，船载终端受单发射机约束并严格按 `P1 AIS > P2 ASM > P3 VDE-TER > P4 VDE-SAT` 仲裁，且发射时触发共址半双工自干扰接收阻塞。
   - **`单子系统独立模式`**：在下方「独立仿真子系统」下拉框中仅选择 `AIS` / `ASM` / `VDE-TER` / `VDE-SAT` 之一运行，隔离跨系统干扰以测定纯净协议容量。
2. **核心拓扑与时长参数**：
   - **`船只总数（艘）`**：仿真区域内船只规模（`1–10000`），决定整体并发负载。
   - **`仿真时长（分钟）`**：每分钟对应 1 个标准 UTC 帧（2250 时隙），支持 `1–120` 分钟。
   - **`覆盖半径（NM）`**：船只分布海域半径（海里），影响路径损耗与边缘链路质量。
   - **`随机种子`**：固定整数种子，相同场景与种子可 100% 复现一致的仿真结果。
3. **子系统与高级协议参数**（点击 **`展开`** 查看）：
   - **子系统开关**：`AIS（P1）`、`ASM（P2）`、`VDE-TER（P3）`、`VDE-SAT（P4）` 复选框（全栈耦合模式下控制各协议栈启停）。
   - **`业务到达模型`**：可选「泊松随机到达」「固定周期到达」「突发高并发风暴」。
   - **VDE-TER 地面数据链路**：可切换 **`信道带宽`**（`25 / 50 / 100 kHz`）、**`调度策略`**（FIFO / SJF / 优先级加权调度）、**`双工模式（上下行分离）`**，以及 **`空闲 LC 借用作 RAC`** 开关（ITU-R M.2092-2 § A4-4.25，开启后将当前 TDMA 帧内空闲逻辑信道数据槽借用作随机接入，显著缓解高并发 `RAC` 碰撞）。
   - **VDE-SAT 卫星数据链路**：可切换 **`卫星频道对`**（A/B 卫星专用，C–F 岸星共享）、**`RAC 退避策略`**、**`半双工保护时隙（UL→DL）`**，以及 **`启用 #37/#38 变长短消息`** 开关（开启后支持 1/3 时隙的 Link ID 21–24 变长短消息接入，大幅突破传统 5 时隙 Link ID 20 的 `RAC` 瓶颈）。
4. **SLA 门限与理论上限**（点击 **`展开`** 查看）：
   - 可配置 **`最低投递率 PDR（0–1）`**、**`AIS 负载红线（0–1）`**、**`最大平均时延（s）`** 与 **`最大 P95 时延（s）`**。
   - 下方 **「实时 ITU 理论解析上限参考」** 面板会随左侧配置变动实时向后端重算并刷新各子系统的理论上限。

### 第三步：运行实验

左侧栏提供两种实验入口，按需选择：

- **`运行单次仿真`**：以当前参数和单个随机种子运行 1 次仿真，速度最快，适合直观检验参数调整效果，并生成完整的 **2250 时隙瀑布图** 与 **子系统协议诊断** 数据。
- **`运行扫参分析`**：在 **「蒙特卡洛扫参设置」** 中选择 `扫描变量`（如船只总数、最大离岸距离、各子系统短消息到达率或突发风暴单船消息数），填写逗号分隔的 `扫描取值（逗号分隔）` 与 `随机种子列表`，点击后由后端多进程并行执行全部组合（总运行次数 = 扫描点数 × 种子数），用于绘制容量极限曲线并定位 **SLA 容量拐点**。

**进度监控与任务取消**：
- 任务提交后，顶栏右侧实时显示状态与百分比进度条（如 `扫参分析 · 运行中 50%`），通过 WebSocket 实时回传进度与已完成扫参点。
- 若需中止正在排队或运行的任务，直接点击进度条右侧的红色 **`取消`** 按钮即可。
- 主画布顶部的 **「实验上下文摘要条」** 会始终标明当前场景名称、运行模式、船数/时长/种子以及当前结果视图类型。

### 第四步：看懂结果与导出

主画布上方共有 4 个分析标签页：

1. **`容量极限双轨对比`**
   - **单次仿真视图**：顶部显示 5 张核心 KPI 卡片（`综合有效吞吐量`、`分组投递率 (PDR)`、`端到端时延 (均值 / P95)`、`AIS 信道负载`、`跨系统抢占 / 自干扰丢包`），超 SLA 门限时自动标红/标黄警示。主图为各子系统实测有效吞吐 vs 理论解析上限柱状图，支持右上角切换 **`线性坐标` / `对数坐标`**（量级相差大时建议切对数坐标），并附各子系统利用率与 `PDR` 明细卡。
   - **扫参分析视图**：顶部展示 **SLA 容量拐点** 横幅（拐点数值、是否线性插值、受限瓶颈指标、拐点处协议效率、总运行次数）；主图呈现「吞吐量双轨对比」（实测均值曲线 + 95% 置信区间阴影带 + 理论解析上限虚线 + SLA 拐点垂直标线）；下方并排展示「分组投递率 (PDR) 与 AIS 信道负载」与「端到端访问时延趋势（均值 / P95）」及其 SLA 红线。
   - **时延与折损分析**：底部两张通用图分别展示 **「端到端时延累积分布 (CDF)」**（标注 `P50` / `P95` 分位线）与 **「容量效率折损归因」**（将理论上限拆解为实际有效吞吐、协议信令与帧头开销、随机接入碰撞与退避、物理层误包与 ARQ 重传、静默期与跨系统抢占、空闲与未满载余量 6 项明细）。
2. **`2250 时隙瀑布图`**
   - 纵轴按 10 条射频通道分轨（AIS 1/2、LAIS CH 75 / CH 76、ASM 1/2、VDE-TER 下/上行、VDE-SAT 上/下行），横轴覆盖 1 个完整 UTC 帧（`0–2249` 时隙），高密场景下按时隙单元无损聚合全帧不截断。
   - 支持右上角按 UTC 分钟切换已采集的 `第 N 帧`，点击 7 色状态胶囊按事件类型筛选（成功发射、同频冲突、ARQ 重传、控制信令、强制静默期、跨系统抢占、半双工自干扰）；使用鼠标滚轮或底部滑块可缩放至单个 Hexslot（6 时隙）甚至单时隙（26.67 ms），悬停即可查看发射节点、并发冲突统计、Link ID 与 `SINR`。
3. **`子系统协议诊断`**
   - 聚焦单次仿真的深度协议状态：顶部统计卡列出 AIS 双信道负载与意定复用、LAIS 长距 Msg 27（CH 75 / CH 76）、ASM 卫星上行（Link ID 4）与静默/限流、VDE-TER 空闲 LC 借用与 ACM 调阶次数；
   - 下方展示 **「VDE-TER 自适应编码调制 (ACM) 分布」**、**「VDE-SAT 上/下行 Link ID 与消息类型分布」** 与 **「VDE-SAT 600 km 低轨卫星仰角与链路质量 / PFD 余量」** 双轴曲线。
4. **`实验报告与数据导出`**
   - 自动加载后端生成的 `Markdown` 工程实验报告在线预览，可点击 **`查看原始 JSON 数据`** / **`查看 Markdown 报告`** 随时切换。
   - 点击本页右上角或页面顶栏右侧的导出按钮组 **`CSV`** / **`JSON`** / **`Markdown`**，即可一键下载对应格式文件到本地。

---

## 自定义场景（可视化编辑器 & YAML / JSON）指南

除了在左侧表单微调参数，还可以通过工作台内置的 **6 模块可视化场景编辑器** 或 **YAML / JSON 源码弹窗** 持久化管理自定义场景（开发模式落盘至 `scenarios/custom/<id>.yaml`，桌面打包模式自动隔离持久化至用户可写数据目录）：

### 方式一：工作台可视化新建、编辑与持久化

1. 在左侧栏点击 **`+ 新建场景`** 或选中任意场景后点击 **`完整编辑器`** / **`另存为自定义`**。
2. 在 6 模块可视化编辑器中配置基础模式、海域拓扑（支持岸站与 600 km LEO 卫星增删改）、子系统协议、业务流量、物理层/SLA，或切换至「YAML / JSON 源码」页双向同步编辑。
3. 启用原本关闭的子系统时，工作台会自动补齐合理的默认到达率与必需基础设施（岸站/卫星）防坑。
4. 点击保存后，自定义场景将持久化展示在左侧「我的自定义场景」列表中（4 大内置预设保持只读保护）。

### 方式二：YAML / JSON 校验导入

1. 点击左侧栏 **`YAML`** 快捷入口，粘贴或编辑 YAML / JSON 文本。
2. 点击 **`校验配置`**，后端按 `ScenarioConfig` Schema 执行严格校验并逐条提示错误路径，通过后应用到工作台或另存为自定义场景。

### 精简 YAML 场景示例

以下示例的所有字段名均与 `backend/src/vdes_sim/scenarios/schema.py` 中的 `ScenarioConfig` 完全一致，可直接粘贴至弹窗校验或保存至 `scenarios/`：

```yaml
id: custom_coastal_demo           # 唯一标识（建议与文件名一致）
name: "自定义近岸混合业务场景"      # 工作台卡片展示名称
description: "80 艘船近岸 AIS + ASM + VDE-TER 耦合测试"
mode: coupled                     # coupled（全栈耦合）或 standalone（单子系统独立）
# standalone_subsystem: vde_ter   # 仅 mode: standalone 时指定：ais / asm / vde_ter / vde_sat
duration_frames: 2                # 仿真时长（分钟，每帧 2250 时隙，范围 1–120）
seed: 42                          # 随机种子，保证结果 100% 可复现

topology:
  num_vessels: 80                 # 船只总数（1–10000）
  center_lat_deg: 31.20           # 区域中心纬度
  center_lon_deg: 121.80          # 区域中心经度
  area_radius_nm: 20.0            # 船只分布半径（海里）
  min_distance_nm: 1.0            # 距中心最小距离（海里）
  max_distance_nm: 20.0           # 距中心最大距离（海里）
  class_a_ratio: 0.65             # Class A 船只比例
  class_b_so_ratio: 0.25          # Class B "SO" 比例
  class_b_cs_ratio: 0.10          # Class B "CS" 比例
  shore_stations:                 # 地面岸站列表（可配置多座，纯远洋场景可设 []）
    - node_id: 10000
      mmsi: 4120001
      name: "Shore-Demo"
      lat_deg: 31.20
      lon_deg: 121.80
      antenna_height_m: 60.0
      coverage_radius_nm: 25.0
      tx_power_w: 12.5
  leo_satellites: []              # 启用 VDE-SAT 时可在此配置 600 km LEO 卫星参数

phy:
  per_model: sigmoid              # 误包模型：sigmoid 或 step
  propagation_model: maritime_two_ray  # maritime_two_ray / free_space_leo / log_normal_shadowing
  ship_noise_mode: ship_emi       # ship_emi（含船载电磁干扰）或 clean
  shadowing_std_db: 0.0           # 阴影衰落标准差（dB，0 表示关闭）
  colocated_half_duplex: true     # 共址半双工自干扰约束
  enforce_tbb_spectrum_sharing: true   # 岸站覆盖区内岸星共享频段保护

ais:
  enabled: true
  enable_msg27: false             # 是否启用 CH 75/76 长距 Msg 27

asm:
  enabled: true
  default_link_id: 7              # 默认 ASM Link ID（1–7）

vde_ter:
  enabled: true
  bandwidth_khz: 100              # 信道带宽：25 / 50 / 100
  duplex: true                    # 双工（true）或单工（false）
  enable_idle_lc_borrowing: true  # 空闲 LC 借用作 RAC（M.2092-2 § A4-4.25）
  acm_policy: threshold_hysteresis # threshold_hysteresis / fixed_link_id
  scheduler: fifo                 # fifo / sjf / priority_weighted
  rac_backoff_policy: standard_fixed_si  # standard_fixed_si / load_adaptive_mac_si

vde_sat:
  enabled: false                  # 启用时请在 topology.leo_satellites 添加卫星
  pair_id: A                      # 卫星频道对：A–F
  half_duplex: true               # 半双工保护时隙（UL→DL）
  enable_variable_short_messages: false  # 是否启用 #37/#38 变长短消息

traffic:
  generator: poisson              # poisson / periodic / burst_storm
  asm_short_rate_per_vessel_per_min: 0.6
  vde_ter_short_rate_per_vessel_per_min: 1.5
  vde_ter_short_payload_bytes: 120
  vde_ter_long_rate_per_vessel_per_min: 0.15
  vde_ter_long_payload_bytes: 4096

sla:
  min_pdr: 0.95                   # 最低投递率门限
  max_avg_latency_s: 5.0          # 最大平均时延（秒）
  max_p95_latency_s: 10.0         # 最大 P95 时延（秒）
  max_ais_channel_load: 0.50      # AIS 信道安全负载红线

capture_waterfall_frames: null    # 默认 null 自动采集全部仿真帧（上限 12 帧），设为 0 关闭采集
```

> 更多卫星轨道（`leo_satellites`）与突发风暴（`storm_start_slot` / `storm_end_slot` / `storm_msgs_per_vessel`）字段示例，可直接参考 `scenarios/open_ocean_sat.yaml` 与 `scenarios/emergency_storm.yaml`。

---

## API 调用与二次扩展入口

### REST & WebSocket API

后端基于 FastAPI 构建，启动后可在 **[http://127.0.0.1:8000/docs](http://127.0.0.1:8000/docs)** 查看完整 OpenAPI（Swagger UI）文档并直接在线调试。核心端点如下（均挂载于 `/api/v1`）：

| 方法与路径 | 用途说明 |
| :--- | :--- |
| `GET /api/health` / `GET /api/v1/health` | 健康检查，返回版本与所依据的 ITU 标准列表 |
| `GET /api/v1/scenarios` | 获取内置预设（`builtin`）、用户自定义场景（`custom`）与已注册插件目录 |
| `GET /api/v1/scenarios/{scenario_id}?format=json\|yaml` | 获取指定预设或自定义场景的完整 JSON 或 YAML 配置 |
| `POST /api/v1/scenarios/custom` | 新建并持久化用户自定义场景（拒绝覆盖只读内置预设与非法路径 ID） |
| `PUT /api/v1/scenarios/custom/{scenario_id}` | 更新已有用户自定义场景 |
| `DELETE /api/v1/scenarios/custom/{scenario_id}` | 删除已有用户自定义场景 |
| `POST /api/v1/scenarios/validate` | 校验并规范化自定义 YAML / JSON 场景文本 |
| `POST /api/v1/analytics/bounds` | 实时计算给定配置下各子系统的 ITU 理论解析上限 |
| `POST /api/v1/simulations/run` | 提交异步单次仿真任务，返回 `job_id` |
| `POST /api/v1/sweeps/run` | 提交异步多进程蒙特卡洛扫参任务，返回 `job_id` 与 `total_runs` |
| `GET /api/v1/jobs/{job_id}` | 查询任务状态、进度及完成后的完整指标/图表结果 |
| `DELETE /api/v1/jobs/{job_id}` | 取消排队中或运行中的任务 |
| `GET /api/v1/jobs/{job_id}/export?format=csv\|json\|markdown` | 导出任务结果为 CSV、JSON 或自动化 Markdown 报告 |
| `WS /api/v1/ws/jobs/{job_id}` | WebSocket 实时订阅任务进度、扫参中间点与终态事件 |

### 算法插件扩展入口（5 类 Python ABC）

所有可扩展算法基类与全局注册表 `DEFAULT_PLUGIN_REGISTRY` 均定义在 [`backend/src/vdes_sim/plugins/base.py`](backend/src/vdes_sim/plugins/base.py)：

| 抽象基类 | 注册类别名 | 职责说明 | 当前内置插件 |
| :--- | :--- | :--- | :--- |
| `BaseResourceScheduler` | `scheduler` | VDE-TER / VDE-SAT 长报文数据信道资源调度 | `fifo`、`sjf`、`priority_weighted` |
| `BaseAcmPolicy` | `acm` | 基于 CQI 与 ACK 状态的自适应编码调制（Link ID）选择 | `threshold_hysteresis`、`fixed_link_id`、`sat_threshold_hysteresis` |
| `BaseRacBackoffPolicy` | `rac_backoff` | RAC 随机接入拥塞控制与选择间隔（SI）动态调整 | `standard_fixed_si`、`load_adaptive_mac_si`、`sat_fixed_si`、`sat_load_adaptive_mac_si` |
| `BasePropagationModel` | `propagation` | 海上地面或星地 RF 路径损耗与衰落建模 | `maritime_two_ray`、`free_space_leo`、`log_normal_shadowing` |
| `BaseTrafficGenerator` | `traffic` | 短消息与长报文会话的业务到达分布生成 | `poisson`、`periodic`、`burst_storm` |

**扩展思路**：继承上述任意基类实现抽象方法，调用 `DEFAULT_PLUGIN_REGISTRY.register("<category>", "<my_plugin>", MyPluginClass)` 完成注册，并确保应用启动时导入该模块（如在 `backend/src/vdes_sim/api/routes.py` 中引入）。注册完成后，即可在 YAML 场景配置和 Web 工作台下拉菜单中直接选用。

---

## 桌面端打包与双端自动化发布（macOS & Windows）

项目采用 **Electron 桌面壳 + PyInstaller (`onedir`) 后端 Sidecar + FastAPI 单源静态 SPA 托管** 架构。由于 PyInstaller 依赖目标操作系统的原生二进制编译环境，提供本地一键脚本与 GitHub Actions 双端矩阵两种构建途径：

### 本地一键构建

- **macOS 本地打包**（自动执行依赖同步 → 图标生成 → 前端构建 → PyInstaller `onedir` 编译 → 真实冻结产物冒烟测试含多进程 Sweep → Electron `.dmg` & `.zip` 打包至 `release/`）：
  ```bash
  bash scripts/build_mac.sh             # 默认适配本机架构（arm64）
  bash scripts/build_mac.sh --arch x64  # Intel Mac 指定 x64
  ```
- **Windows 本地打包**（在 Windows PowerShell 中执行，自动产出 NSIS `.exe` 安装包与便携 `.zip` 至 `release\`）：
  ```powershell
  powershell -ExecutionPolicy Bypass -File scripts\build_win.ps1
  ```

### GitHub Actions 双端云端构建（`.github/workflows/build-desktop.yml`）

工作流内置 `macos-latest (arm64)` 与 `windows-latest (x64)` 矩阵，在双端自动完成全量单测 → 前端构建 → PyInstaller 打包 → **真实冻结产物冒烟测试** → Electron 打包：

1. **手动触发产出 Artifacts**：进入仓库 **[Actions → Build Desktop Installers (macOS & Windows)](https://github.com/Zmovy/vdes-simulator/actions/workflows/build-desktop.yml)** 点击 **Run workflow**，完成后下载双端安装包。
2. **推送版本标签自动发布 GitHub Release**：
   ```bash
   git tag v0.1.0
   git push origin v0.1.0
   ```
   双端构建与冒烟验证通过后，自动创建对应版本的 [GitHub Release](https://github.com/Zmovy/vdes-simulator/releases) 并附上 macOS (`.dmg` / `.zip`) 与 Windows (`.exe` / `.zip`) 全部产物。

---

## 测试验证与常见问题排查

### 自动化测试与构建命令

在仓库根目录执行以下命令验证后端引擎、前端界面与生产构建是否正常：

```bash
# 后端全量测试（包含协议合规、物理层、耦合仲裁、扫参与 API 测试）
uv run --directory backend pytest -v

# 前端单元测试（Vitest + React Testing Library）
npm --prefix frontend test

# 前端 TypeScript 严格类型检查与生产构建
npm --prefix frontend run build
```

### 常见问题排查

1. **打开工作台后顶栏显示「后端未连接」或左侧预设场景一直加载失败**
   - 确认后端终端已启动且监听在 `127.0.0.1:8000`；运行 `curl http://127.0.0.1:8000/api/v1/health` 验证是否返回 `{"status":"ok",...}`。
   - 若先开了前端后启动后端，后端就绪后刷新一次浏览器页面即可。
2. **启动服务时报端口 `8000` 或 `5173` 已被占用**
   - 可先检查占用进程（macOS / Linux：`lsof -i :8000` 或 `lsof -i :5173`）。
   - 如需更换后端端口（例如 `8001`），启动时改为 `--port 8001`，并同步将 `frontend/vite.config.ts` 中 `server.proxy["/api"].target` 修改为 `http://127.0.0.1:8001`。
3. **执行命令提示 `uv: command not found` 或缺少 Python / Node 依赖**
   - 安装 `uv`（参考 [https://docs.astral.sh/uv/](https://docs.astral.sh/uv/)）后重新执行 `uv sync --directory backend`。
   - 前端若提示模块缺失或 Vite 版本报错，请确认 `node -v` 为 `18+` 后重新执行 `npm --prefix frontend install`。
4. **蒙特卡洛扫参耗时过长**
   - 扫参总计算量取决于 `扫描点数 × 种子数 × 船只数 × 仿真时长（分钟）`。
   - 探索阶段建议先把 `仿真时长（分钟）` 调为 `1–2` 分钟、`随机种子列表` 设为 `2` 个（如 `42, 43`）、扫描点控制在 `4–5` 个，待确认规律后再增加种子数或时长；运行中随时可点击顶栏 **`取消`** 中止任务。
5. **切换至「子系统协议诊断」或「2250 时隙瀑布图」提示暂无数据**
   - **「子系统协议诊断」** 展示单次仿真的深度状态遥测，需先执行一次 **`运行单次仿真`**。
   - 若 **「2250 时隙瀑布图」** 未显示事件，请检查自定义场景配置中的 `capture_waterfall_frames` 是否设为 `0`（默认值为 `1`，可设 `1–5` 采集多帧）。

---

## 开发文档导航与建模边界

### 开发文档与标准原件导航

如需深入查阅协议数学公式、架构细节或参与二次开发，请按以下文档索引查阅：

| 文档 / 目录 | 定位与主要内容 |
| :--- | :--- |
| [`AGENTS.md`](AGENTS.md) | AI 协作工程宪章、严格 TDD 铁律、Git 提交规范与建模红线 |
| [`SPEC.md`](SPEC.md) | ITU-R M.2092-2 / M.1371-6 协议常量表、状态机规则、物理层公式、理论解析上限与 SLA 定义 |
| [`DESIGN.md`](DESIGN.md) | 后端分层架构、5 阶段时隙步进 DES 内核、耦合仲裁接口、ABC 插件与 API 契约 |
| [`IMPLEMENT.md`](IMPLEMENT.md) | Phase 0–8 分阶段任务拆解、核心文件路径、TDD 用例清单与验收命令 |
| [`PROCESS.md`](PROCESS.md) | 全阶段交付记录、测试覆盖率账本、关键工程决策与已知限制 |
| `docs/standards/` | 国际标准 PDF 原件（ITU-R M.2092-2 与 M.1371-6，只读事实基准） |

### 主要建模假设与已知限制

- **物理层抽象粒度**：采用时隙级功率、`C/(N0+I0)`、同频捕获与 Step / Sigmoid PER 映射，**不执行**逐采样点基带波形调制解调或逐比特 Turbo 迭代译码，以确保百至千艘船规模扫参可在秒至分钟级完成。
- **UTC 时间同步假设**：默认所有船载终端具备直接 UTC 同步（±100 µs 内），暂不仿真全网无 GNSS 时的多级信号灯（Semaphore）时钟漂移。
- **卫星轨道默认几何**：默认采用 600 km 圆轨道 LEO 过境几何，自定义星历或复杂多星星座需通过后续配置扩展。
- **海面传播模型**：默认 `maritime_two_ray` 采用自由空间与两径海面反射渐近线切换并叠加超视距绕射衰减，表征典型 20–50 NM 海上 VHF 传播特征；需要随机衰落时可切换 `log_normal_shadowing` 并配置 `shadowing_std_db`。
- **AIS 转向插报抽象**：Class A 与 Class B SO 触发转向判定后立即缩短上报间隔并重排发射节拍。
- **作业与结果存储**：后端当前采用进程内内存字典存储任务与结果，适合单机本地工程工作台；重启后端进程后历史任务记录会清空，重要实验结果请及时通过导出功能保存为 `CSV` / `JSON` / `Markdown`。
