# SPEC.md — VDES & AIS 通信容量极限与业务仿真平台规格说明书

> **最高事实基准**：
> - **ITU-R M.1371-6 (02/2026)**：《Technical characteristics for VHF automatic identification system using time division multiple access in the maritime mobile service》
> - **ITU-R M.2092-2 (02/2026)**：《Technical characteristics for VHF data exchange system in the maritime mobile service》
>
> 本文档固化全平台所有协议常量、信道规划、帧/时隙结构、MAC/链路层状态机、物理层链路预算与 PER 模型、理论容量解析上限、4 大预设场景以及 SLA 容量拐点判定规则。

---

## 1. 系统全局时基、频谱规划与共存仲裁规则

### 1.1 共享 UTC 同步帧/时隙时基
- **标准来源**：M.1371-6 § A2-3.1.2, § A2-3.1.4；M.2092-2 § A2-1.2.2。
- **帧长度（Frame）**：$T_{\text{frame}} = 60\text{ s}$（1 分钟，起始边界严格对齐 UTC 分钟整数秒）。
- **每帧时隙数**：$N_{\text{slot}} = 2\,250\text{ slots/frame}$，时隙索引为 `0 .. 2249`。
- **单时隙时长**：$T_{\text{slot}} = \frac{60\,000}{2\,250} \approx 26.6667\text{ ms}$。
- **船载发射定时精度**：AIS ±104 µs（移动台）/ ±52 µs（基站）（M.1371-6 § A2-3.2.2.8.3）；VDES ≤ 100 µs 峰值相对 UTC（M.2092-2 § A2-1.2.1.3）。

### 1.2 VHF 海上移动频段信道规划（RR Appendix 18）
- **标准来源**：M.1371-6 § A1-5, Table 3；M.2092-2 § A1-2.3, Table 15, § A4-4.14, Table 64。

| 子系统 | 逻辑/物理信道 | RR 信道号 | 中心频率 (MHz) | 信道带宽 (kHz) | 用途与方向 |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **AIS** | AIS 1 | 87B (2087) | 161.9750 | 25 | 岸/船/星收标准 AIS |
| **AIS** | AIS 2 | 88B (2088) | 162.0250 | 25 | 岸/船/星收标准 AIS |
| **AIS-LR** | CH 75 | 75 | 156.7750 | 25 | 卫星长距广播 Msg 27（仅船发） |
| **AIS-LR** | CH 76 | 76 | 156.8250 | 25 | 卫星长距广播 Msg 27（仅船发） |
| **ASM** | ASM 1 | 2027 | 161.9500 | 25 (信号 13.0) | 应用特定消息（船/岸/星收） |
| **ASM** | ASM 2 | 2028 | 162.0000 | 25 (信号 13.0) | 应用特定消息（船/岸/星收） |
| **VDE-TER** | Lower Leg (默认 PC0) | 1284 (1024+1084+1025+1085) | 157.2375 | 25 / 50 / **100** | 船→岸（双工）或单工全向 |
| **VDE-TER** | Upper Leg (默认 PC1) | 2284 (2024+2084+2025+2085) | 161.8375 | 25 / 50 / **100** | 岸→船与船↔船 |
| **VDE-SAT** | Pair A (UL / DL) | 1226 / 2226 | 157.3125 / 161.9125 | 50 / 50 | 卫星专用频段（1026/1086, 2026/2086，不与 VDE-TER 共享） |
| **VDE-SAT** | Pair B (UL / DL) | 2226 / 1226 | 161.9125 / 157.3125 | 50 / 50 | 卫星专用频段（反向配对） |
| **VDE-SAT** | Pair C (UL / DL) | 1225 / 2284 | 157.2625 / 161.8375 | 50 / 100 | 与 VDE-TER 共享频段（无害干扰约束） |
| **VDE-SAT** | Pair D (UL / DL) | 2225 / 1284 | 161.8625 / 157.2375 | 50 / 100 | 与 VDE-TER 共享频段 |
| **VDE-SAT** | Pair E (UL / DL) | 1224 / 2225(150k) | 157.2125* / 161.8625 | 50 / 150 | 与 VDE-TER 共享频段（*注：Table 64 为 157.2125 MHz，Table 69 原文印刷为 157.2625，本平台以 Table 64 RR 规范为准） |
| **VDE-SAT** | Pair F (UL / DL) | 2224 / 1225(150k) | 161.8125 / 157.2625 | 50 / 150 | 与 VDE-TER 共享频段 |

### 1.3 运行模式与全栈耦合共存仲裁
- **标准来源**：M.2092-2 § A1-2.6, § A3-4.3.6, § A3-4.5.3, § A4-4.19, § A4-4.21.1, Annex 6 (§ A6-2, § A6-4)。
- **两种运行模式**：
  1. **独立模式（Standalone）**：仅激活单一子系统（AIS / ASM / VDE-TER / VDE-SAT），其余子系统置空，用于测定无跨系统抢占的纯净极限容量。
  2. **全栈耦合共存模式（Coupled Full-Stack）**：每艘船载多模终端共享同一 UTC 2250 时隙时基与有限天线隔离度（默认单发射机 + 多信道并行接收机）。
- **单发多收与自干扰约束**：
  - 同一船载终端在任意时隙 `s` 最多仅允许执行 **1 个发射任务**（单发约束）。
  - 同一船载终端发射时，若未配置足够隔离度（默认船载同站共址，M.2092-2 § A4-4.19.1），**本船所有正在进行的并行接收均受自干扰阻塞而丢弃**（半双工盲区效应）；同时 AIS 信道切换相邻时隙受 25 ms 切换时间约束（M.1371-6 § A2-2.11.1, § A2-3.3.1.2）。
- **严格业务优先级**：
  1. **P1（最高）：AIS 发射**（含 Class A/B 位置报、长距 Msg 27）。本船 AIS 发射永远优先，且可抢占已排程但优先级更低的 VDE/ASM 发射；系统不阻止本船 AIS 发射干扰本船 VDE/ASM 接收（依赖上层 ARQ/重传恢复，§ A4-4.19.1）。
  2. **P2：ASM 发射**（遵守 § A3-4.5.3 五级 AIS 保护候选时隙选择规则）。
  3. **P3：VDE-TER 发射**（位于岸站 TBB 控制服务区内时，严格优先于 VDE-SAT，§ A6-4；单船默认最多占 1 个 LC 以限制对 AIS 的最坏干扰 ≤ 1/6 占空比，§ A4-4.19.1）。
  4. **P4：VDE-SAT 发射**（在 VDE-TER 岸站控制服务区内，不得占用 TBB 已分配时隙/共享频段，且须礼让 AIS/ASM/VDE-TER；专用频段 Pair A/B 不与 VDE-TER 频谱重叠，但仍受本船单发射机和 AIS 优先权约束，§ A5-3.14, § A6-4）。
- **不可用时隙判定（Unavailable，§ A3-4.3.6）**：任一时隙若满足下列任一条件，则在 ASM 与 VDE 信道上均标记为 Unavailable：
  1. 本船内部已分配用于任一信道发射；
  2. 同站 AIS 信道上该时隙已被外部 AIS 台站占用且满足 `SOTDMA slot_timeout == 0` 或为 120 NM 内基站 FATDMA 预留；
  3. 分配给发往本船的寻址消息；
  4. 分配给本船的 VDE 接收；
  5. 预留用于接收 VDE-TER TBB 或 VDE-SAT SBB 公告板。

---

## 2. 子系统协议规格（MAC 与链路层）

### 2.1 AIS 子系统（ITU-R M.1371-6）

#### 2.1.1 物理与分组参数
- **调制与速率**：GMSK/FM（$BT_{\text{Tx}} \le 0.4$, $BT_{\text{Rx}} \le 0.5$, 调制指数 $0.5$），比特率 **9 600 bit/s**，NRZI 编码，无 FEC，无交织，无加扰（Tables 3–4）。
- **发射功率**：Class A：12.5 W (高) / 1 W (低)；Class B "SO"：5 W (高) / 1 W (低)；Class B "CS"：2 W（Table 3, § A2-2.12.2, Annex 6）。
- **接收机门限**（Tables 7 & 36）：
  - 灵敏度：20% PER @ **−107 dBm**；高输入误包：1% PER @ −77 dBm / −7 dBm（Class B CS：2% @ −77 dBm, 10% @ −7 dBm）。
  - 同频选择性（捕获效应）：20% PER @ **10 dB** C/I（Table 7；Class B CS Table 36: −101 dBm 期望信号 vs −111 dBm 干扰信号，即 10 dB）。
  - 邻道选择性：70 dB；阻塞：86 dB（Class A/SO）。
- **标准单时隙分组结构（256 bits = 26.667 ms，Table 12）**：
  - Ramp-up 8b + Training 24b + Start Flag 8b + Data 168b + CRC-16 16b + End Flag 8b + Buffer 24b（4b 比特填充 + 14b 传播时延保护 ≈ 235.9 NM + 6b 同步抖动）= 256 bits。
- **多时隙分组**：最多 5 个连续时隙（非 FATDMA 限 3 时隙，Table 21）；最大数据比特 136 / 360 / 584 / 808 / 1032 bits（1–5 slots）。

#### 2.1.2 终端类型与动态上报间隔（Tables 1 & 2）
- **Class A（Table 1）**：
  - 锚泊/系泊且 SOG ≤ 3 kn（或无速）：**3 min**（若走锚 0.2 < SOG ≤ 3 kn 且满足航向漂移条件：**10 s**）
  - 0–14 kn：**10 s**（转向 >5° 相对 30s 均值：**3 1/3 s**，保持至回归 <5° 持续 20 s，§ A2-4.3.1.2）
  - 14–23 kn：**6 s**（转向：**2 s**）
  - > 23 kn：**2 s**
  - 降速回退延迟：低速状态维持 **3 min** 后降低上报率（§ A2-4.3.1.1）。
  - 静态/航次信息（Msg 5，2 slots）：每 **6 min** 一次（§ A1-4）。
- **Class B "SO"（Table 2）**：
  - ≤ 2 kn：**3 min**；2–14 kn：**30 s**；14–23 kn：**15 s**（拥塞降频：**30 s**）；14–23 kn 转向或 >23 kn：**5 s**（拥塞降频：**15 s**）。
  - **拥塞降频/恢复迟滞机制（Table 2 Note 3）**：连续 **4 帧**每帧空闲时隙比例 **< 50%** → 切换至 Modified 降频间隔；直至连续 **4 帧**每帧空闲时隙比例 **≥ 65%** 才恢复 Normal 间隔。
- **Class B "CS"（Table 2 & Annex 6）**：
  - ≤ 2 kn：**3 min**；2–14 kn：**30 s**；>14 kn：**15 s**（Modified）；静态 Msg 24 每 6 min。
- **AIS 基站**：Msg 4 默认 **10 s**（担任同步信号灯时降至 **3 1/3 s**）。

#### 2.1.3 接入机制与拥塞控制
- **SOTDMA（§ A2-3.3.4.4, § A2-3.3.5, Table 16）**：
  - 初始化监听 1 min → 网络入网（随机选 NSS ∈ [current, current+NI]，在 SI = NS ± 0.1·NI 内选 NTS，首帧用 ITDMA Msg 3 建链）→ 连续运行（Msg 1，双信道 AIS1/AIS2 交替：$\text{NI} = 2250 / R_r$，信道间隔 $2\cdot\text{NI}$ 偏移 $\text{NI}$；超时 `TMO ∈ [3, 7]` 帧，归零时在同 SI 内重选新 NTS）。
- **ITDMA（§ A2-3.3.4.1, Table 13）**：用于入网首帧、临时变间隔/转向插报、安全消息预声明、$R_r < 2\text{/min}$ 的周期报（槽位增量 `ITINC ∈ [0, 8191]`，块长 `ITSL ∈ [1, 5]`，`Keep` 标志）。
- **RATDMA（§ A2-3.3.4.2, Table 14, § A2-5.2.1）**：
  - p-persistent 算法：SI = **150 slots (4 s)**，最少 **4 个候选时隙**；初始概率 `RTPS = 100 / RTCSC`（最大 25%），每次未发送递增 `RTPI = (100 - RTP2) / RTCSC`，且维护 `RTCSC + RTA ≥ 4`。
  - **单帧上限**：移动台在单帧（1 min）内使用 RATDMA 发送 Msg 6/8/12/14 占用的总时隙数不得超过 **20 slots/frame**，超限拒绝（§ A2-5.2.1）。
  - 寻址消息（Msg 6/12）重传：等待 **4 s**，默认最多 **3 次**重传（§ A2-5.3.1）。
- **FATDMA（§ A2-3.3.4.3, Table 15）**：仅基站通过 Msg 20 预留，适用范围 **120 NM** 内（需同时收到 Msg 4），超 120 NM 视为空闲。
- **120 NM 意定复用 5 级规则（§ A2-4.4.1）**：
  - 当候选时隙集不足 4 个时，从本船 120 NM 内**距离最远**的移动台（排除无位置台站及 120 NM 内基站 FATDMA 时隙，且同一远端台站被复用后 1 帧内排除再次复用）按优先级依次补充至 4 个：
    - **Rule 1**：选定信道 Free，另一信道 Available；
    - **Rule 2**：选定信道 Available，另一信道 Free；
    - **Rule 3**：两信道均 Available；
    - **Rule 4**：选定信道 Free，另一信道 Unavailable；
    - **Rule 5**：选定信道 Available，另一信道 Unavailable。
  - 同时严格禁止使用本船另一信道发射时隙的**相邻时隙**（±1 slot）与同号时隙。
- **CSTDMA（Class B "CS"，§ A6-4.3.1, § A6-4.3.3.1, Table 41）**：
  - 在以 NTT 为中心的传输间隔 $\text{TI} = \min(\text{RI}/3,\; 10\text{ s})$ 内随机抽取 **10 个候选周期（CP）**；
  - 在每个 CP 的载波侦听窗 `[833 µs, 1979 µs]`（持续 1146 µs，跳过前 8 bits）检测信号能量；
  - 动态检测门限 = 60 s 滑动窗口背景噪声最小值 + 10 dB，钳位在 `[-107 dBm, -77 dBm]`；
  - 首个检测为 FREE 的 CP 于 $T_A = 2083\text{ µs}$ 发射（单时隙 256 bits）；若 10 个 CP 全部忙或被 Msg 20 标记 UNAVAILABLE，则放弃本次上报。
- **卫星长距 AIS Msg 27（Annex 3, Table 22, § A3-2.3）**：
  - 仅 Class A 和 Class B "SO" 支持；在 **CH 75 (156.775 MHz)** 与 **CH 76 (156.825 MHz)** 上仅发不收。
  - **MSSA（Multi-channel Slot Selection Access）**：依据 AIS1/AIS2 地面信道时隙占用图选择空闲时隙，避开本船期望接收或发射时段，实际在 CH75/76 发射。
  - 间隔 **3 min**，在 CH75 与 CH76 间交替（每信道每 6 min 一次）；岸站可通过 Msg 4 + Msg 23 在基站覆盖区内关闭 Msg 27（3 min 超时恢复）。
  - 分组结构：96-bit 数据 + 96-bit 长距保护缓冲（含 87-bit 传播时延差保护，支持至 1000 km 轨道高度），总发射时长 17 ms（160 active bits）。

---

### 2.2 ASM 子系统（ITU-R M.2092-2 Annex 3）

#### 2.2.1 物理层与 Link ID（Table 7, Tables 15–18, Table 24）
- **信道**：ASM 1 (161.950 MHz) & ASM 2 (162.000 MHz)，25 kHz 信道间隔，13.0 kHz 信号带宽，π/4-QPSK 调制，符号率 **9.6 ksps**（19.2 kbit/s），默认功率 12.5 W / 1 W。
- **Link ID 1–7 参数表（Table 7）**：

| Link ID | 格式名 | 时隙数 | 保护时间 (ms) | FEC 码率 | FEC 输出 (bytes) | 净荷+填充+CRC (bits) | AWGN $E_s/N_0$ (dB) | $C/(N_0+I_0)$ 门限 (dB·Hz) | 适用场景 |
| :---: | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :--- |
| 1 | ASM-MCS-1.16-1 | 1 | 0.83 | 1 (无) | 48 | 352 + 32 CRC | 11.0 | 50.8 | 地面高 SNR |
| 2 | ASM-MCS-1.16-2 | 2 | 0.83 | 1 (无) | 112 | 864 + 32 CRC | 11.0 | 50.8 | 地面高 SNR |
| 3 | ASM-MCS-1.16-3 | 3 | 0.83 | 1 (无) | 176 | 1376 + 32 CRC | 11.0 | 50.8 | 地面高 SNR |
| 4 | ASM-MCS-1.16-4 (SAT) | 3 | **8.0** | 3/4 | 119 | 920 + 32 CRC | 4.5 | 44.3 | 船→星上行 |
| 5 | ASM-MCS-1.16-5 | 1 | 0.83 | 3/4 | 36 | 256 + 32 CRC | 5.3 | 45.1 | 地面默认 / Msg 5 ACK / Msg 7 |
| 6 | ASM-MCS-1.16-6 | 2 | 0.83 | 3/4 | 84 | 640 + 32 CRC | 5.0 | 44.8 | 地面标准 2-slot |
| 7 | ASM-MCS-1.16-7 | 3 | 0.83 | 3/4 | 132 | 1024 + 32 CRC | 4.8 | 44.6 | 地面标准 3-slot |

- **接收机门限（Table 17，无 FEC 基准）**：20% PER @ −107 dBm，1% PER @ −77 dBm / −7 dBm，邻道 70 dB，阻塞 86 dB。
- **双信道交替**：普通 ASM 发射在 ASM1 与 ASM2 间交替；**MITDMA 链式传输的所有块必须在同一信道上发送**（§ A3-3.1.3）。

#### 2.2.2 接入机制、限流与强制静默期
- **5 级 AIS 保护候选时隙选择（§ A3-4.5.3）**：
  - 选定发射 ASM 信道后，在 **SI = 235 slots (6.3 s)** 内收集满足 Free/Available 条件的候选时隙，要求至少 **8 个候选时隙**（多时隙消息要求连续块全部满足规则）：
    - **Rule 1**：所有 VDES 信道（AIS1/2, ASM1/2, VDE）均为 Free；
    - **Rule 2**：AIS 与 ASM 信道 Free，VDE 信道 Free 或 Allocated；
    - **Rule 3**：AIS 信道 Free，另一 ASM 与 VDE 信道 Free 或 Allocated；
    - **Rule 4**：一 AIS 信道 Free 且另一 AIS 信道 Available，其余 Free/Allocated；
    - **Rule 5**：两 AIS 信道均为 Available，其余 Free/Allocated。
  - 若 5 级规则全部穷尽仍不足 8 个候选时隙，放弃本次发射并重新调度。
- **p-persistent RATDMA（§ A3-4.5.7.4, Table 19）**：
  - SI = 235 slots，初始 `RTCSC ≥ 8`，初始发射概率 `RTPS = 100 / RTCSC`（最大 12%），未发则 `RTP2 += (100 - RTP2) / RTCSC`，且始终补齐使 `RTCSC + RTA ≥ 8`。
- **MITDMA 链式预约与选择性重传（§ A3-4.5.7.1, § A3-6.4, § A3-6.5, Table 23）**：
  - 数据超 3 时隙时分段为最多 **15 个块**的 MITDMA 链；**首块（Block 0）始终为 1-slot RATDMA**，并在 38-bit 通信状态中预预约后续最多 3 个传输块（每块 1–3 slots）。
  - 寻址链（Msg 3）在最后 3 个块中反复通告接收方回传 **Msg 5 ACK（强制 Link ID 5，含 16-bit ACK/NACK 掩码）** 的时隙偏移。
  - **选择性重传（§ A3-6.5.2）**：仅重传 NACK 掩码标为失败的块，但**重传链首块必须仍重发 Block 0**；同一数据最多 **3 次重传**（§ A3-5.3）；单分钟重传总时隙超 22 slots 时禁止发起选择性重传。
- **单船信道限流（§ A3-5.3）**：
  - 每艘移动台在**单个 ASM 信道**上每分钟（1 frame）新发占用上限为 **50 slots/min**（2.2% 占空比），额外预留最多 **22 slots/min** 专用于寻址数据重传（合计 50 + 22 slots/min）。
- **强制静默期（Mandatory Quiet Time，§ A3-5.3.1, Table 21）**：
  - 每次独立 Non-MITDMA 发射或整条 MITDMA 链完成后，须等待静默期结束才能启动下一次 SI 候选时隙搜索：
  - $\text{Quiet Time (s)} = N_{\text{tx\_slots}} \times M_{\text{load}}$，其中信道负载倍率 $M_{\text{load}}$ 取决于本船检测到的 ASM 信道占用率：
    - 负载 **< 10%** → `1x`
    - 负载 **10% – 30%** → `2x`
    - 负载 **> 30%** → `3x`

---

### 2.3 VDE-TER 子系统（ITU-R M.2092-2 Annex 4）

#### 2.3.1 物理层与 Link ID 11–19（Table 8, Table 34）
- 突发长度固定为 **1 slot**（25.8 ms 有效时长 + 0.83 ms 保护时间），RRC 滚降系数 0.3，32-bit CRC-32（§ A2-1.2.5）。

| Link ID | 格式名 | 带宽 (kHz) | 符号率 (ksps) | 调制方式 | 发射功率 (W) | FEC 码率 | FEC 输出 (Bytes/slot) | AWGN $E_s/N_0$ (dB) | $C/(N_0+I_0)$ 门限 (dB·Hz) | Table 34 灵敏度 (1% PER) |
| :---: | :--- | :---: | :---: | :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| **11** | TER-MCS-1.25 | 25 | 19.2 | π/4-QPSK | 12.5 | 1/2 | **54** | 1.0 | 43.8 | −111 dBm |
| **12** | TER-MCS-3.25 | 25 | 19.2 | 8-PSK | 11.0 | 3/4 | **121** | 7.9 | 50.7 | — (由 $C/(N_0+I_0)$ 推导) |
| **13** | TER-MCS-5.25 | 25 | 19.2 | 16-QAM | 6.5 | 3/4 | **162** | 10.2 | 53.0 | −108 dBm |
| **14** | TER-MCS-1.50 | 50 | 38.4 | π/4-QPSK | 12.5 | 1/2 | **112** | 1.0 | 46.8 | −108 dBm |
| **15** | TER-MCS-3.50 | 50 | 38.4 | 8-PSK | 11.0 | 3/4 | **252** | 7.9 | 53.7 | — |
| **16** | TER-MCS-5.50 | 50 | 38.4 | 16-QAM | 6.5 | 3/4 | **336** | 10.2 | 56.0 | −105 dBm |
| **17** | TER-MCS-1.100 | 100 | 76.8 | π/4-QPSK | 12.5 | 1/2 | **234** | 1.0 | 49.9 | −105 dBm |
| **18** | TER-MCS-3.100 | 100 | 76.8 | 8-PSK | 11.0 | 3/4 | **504** | 7.9 | 56.8 | — |
| **19** | TER-MCS-5.100 | 100 | 76.8 | 16-QAM | 6.5 | 3/4 | **702** | 10.2 | 59.1 | −102 dBm |

> 注：物理信道带宽在服务区内固定，ACM 仅在同一带宽档内切换 Link ID（§ A4-4.7），例如 100 kHz 档在 `{17, 18, 19}` 间切换，50 kHz 档在 `{14, 15, 16}` 间切换，25 kHz 档在 `{11, 12, 13}` 间切换。BBSC 强制使用 Link ID 11（§ A4-4.8.1）。

#### 2.3.2 TDMA 交织层级与默认 Slotmap（§ A4-4.1, § A4-4.14, Figs. 23, 27–28）
- **Hexslot**：6 个连续时隙（160 ms），构成 **6 条时间交织 TDMA 信道（TDMA 0..5）**，每条 TDMA 信道取 `slot % 6 == k`。
- **TDMA 帧**：默认 15 个 Hexslot（即每条 TDMA 信道 15 个时隙 = 90 全局时隙 = 2.4 s），每分钟共 **25 个 TDMA 帧**（编号 `0..24`，$25 \times 90 = 2250$）。
- **单工 vs 双工（§ A1-2.2, § A4-4.17, Figs. 29–30）**：
  - **双工（Duplex）**：数据 DC 与信令 DSCH 位于不同物理信道（Lower Leg 157.2375 MHz / Upper Leg 161.8375 MHz），同一 TDMA 信道号。
  - **单工（Simplex）**：DC 与 DSCH 位于同一物理信道（Lower Leg）。
- **默认 Slotmap（Figs. 27–28）**：
  - **Lower Leg (PC0)**：TDMA 0 内 TDMA slots `0..2` = **BBSC (LC 0)**（3 slots/frame），`3..14` = **RAC (LC 1)**（12 slots/frame）；TDMA 1..5 内 `0..13` = **DC**（14 slots/frame，LC 2/4/6/8/10），`14` = **DSCH**（1 slot/frame，LC 3/5/7/9/11）。
  - **Upper Leg (PC1)**：TDMA 0 内 `0..2` = **BBSC (LC 12)**（3 slots/frame），`3..14` 交替为 **RAC (LC 13, TDMA slots 3,5,7,9,11,13 共 6 slots)** 与 **ASC (LC 14, TDMA slots 4,6,8,10,12,14 共 6 slots)**；TDMA 1..5 内 `0..13` = **DC**（LC 15/17/19/21/23），`14` = **DSCH**（LC 16/18/20/22/24）。

#### 2.3.3 业务控制、短消息、长报文与特殊开关
- **岸站控制区 vs 区外直连（§ A4-4.3, § A4-4.26）**：
  - 处于岸站 TBB 控制区内时，船↔船数据会话均经岸站中继与资源调度；
  - 处于控制区外时，采用默认 100 kHz TBB，船↔船可直接发送 `#90` 并由接收船从本地空闲 LC 映射中随机分配 LC。
- **短消息（#92 需 ACK / #93 无需 ACK，§ A4-4.20–4.22, Tables 40–41）**：
  - 船发走 **RAC**，岸发走 **ASC**；遵循 § A4-4.21.1 的 5 级 AIS/ASM 保护规则（默认 SI = 235 slots，最少 8 候选时隙，可被 MAC 消息 `#0` 调整，最多 **3 次**重传；短消息 `#92` 头开销 13 B + 4 B CRC-32 = 17 B，`#93` 头开销 12 B + 4 B CRC-32 = 16 B）。
- **长报文会话（§ A4-4.17–4.18, Tables 37–39, 49–51）**：
  - 流程：船在 RAC 发 `#90` 资源请求 → 岸站（或区外对端船）在 ASC 回 `#4` 资源分配（指定 `LC_Tx`, `LC_Rx`, `Link ID`, `TDMA frame delay ≥ 1`）→ 下一 TDMA 帧起在 DC 连续发送最多 14 个分片（`#74` Start → `#75` Continuation → `#76` End，含 `continue_resource_usage` 续配位；分片头开销 14 B + 4 B CRC-32）→ 在第 15 时隙 DSCH 回传 `#13` ACK/NACK（携带**最近 3 个 TDMA 帧的 3 组 16-bit 冗余掩码**、`CQI`、`ACM/EDN` 指令，续配时同槽复用 `#4`）。
  - **重传上限**：每个分片最多重传 **3 次**；连续 3 个 TDMA 帧未收到 `#13` 立即中止会话（§ A4-4.18）。
- **CQI 与 ACM 自适应（§ A2-1.2.8, § A4-4.7）**：
  - $\text{CQI} = \text{clip}\!\left(\text{round}(40 + 4\cdot\text{SINR}_{\text{dB}}),\; 0,\; 255\right)$，分辨率 0.25 dB（对应 SINR −10.0 至 +53.75 dB）。
  - 仅当本帧所有分片成功确认（ACK/NACK mask = 0）时允许通过 `#13` 下达升/降 Link ID 指令；变更后自首个未确认分片起重新分片。
- **单船 LC 上限与 AIS 保护（§ A4-4.19.1）**：单船默认最多同时占用 **1 个 LC**（最坏对 AIS 干扰占空比 ≤ 1/6）；若预测到本船在当前 TDMA 帧内有 AIS 发射冲突，可动态缩减 `#74` 宣告分片数以避免重传。
- **可配置开关：`enable_idle_lc_borrowing`（§ A4-4.25）**：
  - 开启时，当前 TDMA 帧内标记为 Free 的 LC（连续 3 帧无分配记录，且本帧内不可再新分配给长会话）的剩余时隙可被纳入 **RAC 候选时隙池**（仍须满足 § A4-4.21.1 规则），显著缓解高并发短消息与 `#90` 接入碰撞。

---

### 2.4 VDE-SAT 子系统（ITU-R M.2092-2 Annex 5）

#### 2.4.1 600 km LEO 典型轨道几何与传播参数（§ A5-2.1）
- **轨道高度**：$h = 600\text{ km}$（地球半径 $R_E = 6\,371\text{ km}$）。
- **斜距范围**：仰角 $90^\circ \to 0^\circ$ 对应斜距 **$600\text{ km} \to 2\,829\text{ km}$**（定时规范取最大 3 000 km，Table 57 / § A5-2.1.1）。
  - 几何斜距公式：$d(\theta) = \sqrt{(R_E \sin\theta)^2 + 2 R_E h + h^2} - R_E \sin\theta$。
- **传播时延与保护间隔**：$2\text{ ms} \sim 10\text{ ms}$，时延差 **8 ms** → 上下行突发均设置 **≥ 8 ms 保护时间**；卫星下行预补偿提前 2 ms 发射，导致半双工卫星 UL→DL 切换损失 1 个时隙（Guard Slot, GS）。
- **最大多普勒频移**：星速 ~8 km/s → VHF 频段最大 **±4 kHz**（卫星本振误差 ≤ 1 ppm ≈ ±160 Hz，§ A5-2.1.2）。

#### 2.4.2 物理层与 Link ID（Tables 9, 10, 11）
- **上行 Link ID 20–24（Table 9，均为 50 kHz 信道 / 42.0 kHz 信号带宽，保护时间 8 ms）**：

| Link ID | 格式名 | 突发 (slots) | 符号率 (ksps) | 调制 / 扩频 | 功率 (W) | FEC 码率 | FEC 输出 (Bytes) | AWGN $E_s/N_0$ (dB) | $C/(N_0+I_0)$ 门限 (dB·Hz) | 用途 |
| :---: | :--- | :---: | :---: | :--- | :---: | :---: | :---: | :---: | :---: | :--- |
| **20** | SAT-MCS-1.50-2 | **5** | 2.1 (33.6 kcps) | QPSK/CDMA (SF=16) | 12.5 | 1/4 | **12** (CRC-16) | −0.9 | **32.3** | 默认 RAC / DSCH ACK |
| **21** | SAT-MCS-1.50-3 | **1** | 33.6 | π/4-QPSK | 11.0 | 2/3 | **92** | 3.9 | **49.2** | 上行 DC / 可选 RAC |
| **22** | SAT-MCS-1.50-4 | **3** | 33.6 | π/4-QPSK | 11.0 | 2/3 | **390** | 3.9 | **49.2** | 上行 DC / 可选 RAC |
| **23** | SAT-MCS-3.50-2 | **3** | 33.6 | 8-PSK | 10.0 | 2/3 | **568** | 8.0 | **53.3** | 上行 DC / 可选 RAC |
| **24** | SAT-MCS-5.50 | **3** | 33.6 | 16-QAM | 6.0 | 5/6 | **947** (2×3788b) | 12.2 | **57.5** | 上行高阶 DC / 可选 RAC |

- **下行 Link ID 25–29（90-slot 长突发，Table 10）与 32–34（15-slot 短突发，Table 11）**：

| Link ID | 格式名 | 带宽 (kHz) | 突发 (slots) | 调制 / 扩频 | FEC 码率 | FEC 输出 (Bytes) | AWGN $E_s/N_0$ (dB) | $C/(N_0+I_0)$ 门限 (dB·Hz) | 用途 |
| :---: | :--- | :---: | :---: | :--- | :---: | :---: | :---: | :---: | :--- |
| **25** | SAT-MCS-0.50-1 | 50 | 90 | BPSK/CDMA (SF=8) | 1/2 | **597** | −2.0 | **34.2** | 下行稳健 DC |
| **26** | SAT-MCS-1.50-1 | 50 | 90 | π/4-QPSK | 1/4 | **4 774** (7×682) | −2.4 | **42.9** | 下行标准 DC |
| **27** | SAT-MCS-3.50-1 | 50 | 90 | 8-PSK | 1/2 | **14 326** (19×754) | 5.0 | **50.3** | 下行高速 DC |
| **28** | SAT-MCS-0.100 | 100 | 90 | BPSK/CDMA (SF=2) | 1/4 | **2 640** (4×660) | −2.0 | **40.6** | 100 kHz 下行 DC |
| **29** | SAT-MCS-0.150 | 150 | 90 | BPSK/CDMA (SF=2) | 1/4 | **4 164** (6×694) | — | **42.5** | 150 kHz 下行 DC |
| **32** | SAT-MCS-0.50-2 | 50 | **15** | BPSK/CDMA (SF=8) | 1/4 | **39** | −4.5 | **31.6** | **BBSC & ASC 强制格式** |
| **33** | SAT-MCS-0.50-3 | 50 | **15** | BPSK | 1/3 | **535** | −3.6 | **41.7** | 15-slot 下行 DC (30-slot DC0/5) |
| **34** | SAT-MCS-1.50-2 | 50 | **15** | π/4-QPSK | 1/3 | **1 040** (2×520) | −0.6 | **44.7** | 15-slot 高阶下行 DC |

#### 2.4.3 默认 3 子帧 SBB Slotmap 与保护时隙扣减（§ A5-3.6–3.8, Figs. 51–54, Tables 66–69）
- **帧结构**：每 1 分钟帧分为 **3 个 VDE-SAT 子帧**（810 + 720 + 720 = **2250 slots**）：
  - **Subframe 0 (slots `0..809`, 810 slots)**：BBSC `0..89` (90, Pair A/B; C–F EMPTY) | ASC `90..179` (90, Pair A/B; C–F EMPTY) | DC0 `180..209` (30) | DC1 `210..299` (90) | DC2 `300..389` (90) | DC3 `390..479` (90) | DC4 `480..569` (90) | DC5 `570..599` (30) | DSCH `600..629` (30 = 6×5 slots) | RAC `630..808` (179) | GS `809` (1)。
  - **Subframe 1 (slots `810..1529`, 720 slots)**：ASC `810..899` (90) | DC0..DC5 `900..1319` (30+90×4+30=420) | DSCH `1320..1349` (30) | RAC `1350..1528` (179) | GS `1529` (1)。
  - **Subframe 2 (slots `1530..2249`, 720 slots)**：ASC `1530..1619` (90) | DC0..DC5 `1620..2039` (420) | DSCH `2040..2069` (30) | RAC `2070..2248` (179) | GS `2249` (1)。
- **半双工 / 全双工与 Guard Slot (GS) 自动扣减（§ A5-2.8, § A5-3.6）**：
  - 半双工卫星下，凡出现 `UL → DL`、`UL → Dynamic(UL/DL)`、`Dynamic → DL` 转换，须在切换前插入 **1 个 GS**，并从当前或下一 RAC 逻辑信道末尾扣减 1 个时隙以保持帧长恒为 2250 slots（默认每个子帧末尾 RAC 由 180 扣减为 179 slots + 1 GS）。全双工模式可配置关闭 UL→DL GS 扣减。
  - 动态 DC 遵循“先下行（DC0..DCk）、后上行（DC5 向下）”分组策略以最小化切换次数（§ A5-3.6, § A5-3.8）。

#### 2.4.4 随机接入、短消息与长报文会话
- **RAC 短消息与 M.2092-2 变长扩展（§ A5-3.10.2, § A5-3.10.14–19, § A5-3.14）**：
  - 默认使用 **5-slot Link ID 20**（12 B 净荷，扣除 CRC-16 与消息头后 `#33`/`#23` 载 1 B 数据、`#24–28` 载 5 B 无地址数据），默认每子帧 179 RAC slots 可容纳 $\lfloor 179/5 \rfloor = 35$ 个 5-slot 机会窗（或按 5-slot 步长偏移 `0, 5, 10, ...` 映射，跨越子帧边界）。
  - **M.2092-2 新增开关（Table 72 Field 12 + Tables 90–91）**：当卫星 MAC 消息 `#10` 开放 `Additional Link ID on RAC`（Link ID 21–24）时，船站可发送变长上行短消息 **`#37`（需 ACK） / `#38`（无需 ACK）**（单突发最多 92 B / 390 B / 568 B / 947 B 含头与 CRC-32）。
  - **MAC 动态拥塞控制（Table 72）**：
    - `Random selection interval`（15-slot 倍数，默认 12 × 15 = 180 slots，可动态拉长）；
    - `RAC Message access limit`：**15 分钟窗口内单船最大 RAC 接入次数，默认 3 次**；
    - `Media Access Priority`（0=全允许, 1=禁短消息, 2=仅短消息, 255=忙停）；
    - RAC 失败最多重试 **3 次**（§ A5-3.14）。
- **上行长报文会话（§ A5-3.2, § A5-3.10.11, § A5-3.12, Table 82）**：
  - 船在 RAC 发 `#20` 资源请求 → 卫星在 ASC 发 `#12` 资源分配（1 条消息最多含 4 组船分配，指定 LC、Link ID 21–24、Session ID）→ 船在分配的上行 DC 内发分片（`#30` Start / `#31` Cont / `#32` End，头开销 15 B + 4 B CRC-32）→ 卫星在下一子帧 ASC 发 **`#13` Uplink ACK**：
    - 携带 **200-bit（25 字节）滑动窗口 ACK/NACK 掩码**（覆盖历史最近 200 个上行突发）；
    - 携带 `Resource re-allocation`（后续续配子帧数，为 0 则停止发射）；
    - 携带 `ACM control`（维持/升/降 Link ID）与 `Power control`（默认 / −10 dB / −3 dB / +3 dB）。
    - 每分片最多重传 $N$ 次（MAC `#10` 字段 10，默认 $N = 3$）。
- **下行长报文会话（§ A5-3.8, § A5-3.10.10, § A5-3.11, Table 80）**：
  - 卫星在 ASC 发 `#12` 分配下行 DC（Link ID 25–29 或 33–34）并发送分片（`#30/#31/#32`）→ 船在对应 **5-slot DSCH 子信道**（Link ID 20，共 6 个子信道分别绑定 DC0–DC5，起始于子帧内偏移 600/1320/2040）回传 **`#29` Downlink ACK**（含 **最近 3 个 VDE-SAT 子帧的 3 字节冗余 ACK/NACK 掩码** + Downlink CQI）。
  - 卫星未收到 `#29` 时暂视为成功继续推进，若连续 $N$（默认 3）个子帧无 `#29` 则立即终止会话。

---

## 3. 物理层链路预算与 PER / 冲突抽象模型

### 3.1 几何与路径损耗模型
- **地面链路（AIS / ASM / VDE-TER）**：
  - 距离采用 WGS-84 椭球大地线 / Haversine 公式计算，支持无线电视距判定：$d_{\text{RLOS}} \approx 4.12(\sqrt{h_{\text{tx}}} + \sqrt{h_{\text{rx}}})\text{ km}$（$k=4/3$ 等效地球半径）。
  - 路径损耗支持可插拔传播模型（默认组合：**自由空间 FSPL + 两径海面反射/绕射过渡衰减**，或 ITU-R P.1546-6 海上 VHF 经验查表插值，覆盖 VDE-TER 典型 20–50 NM 与 AIS 20–40 NM 通信半径）。
  - 自由空间基准：$L_{\text{FSPL}}(\text{dB}) = 32.45 + 20\log_{10}(f_{\text{MHz}}) + 20\log_{10}(d_{\text{km}})$。
- **星地链路（VDE-SAT / AIS-LR / ASM-SAT）**：
  - 基于 600 km LEO 卫星星下点经纬度与船位计算真实仰角 $\theta \in [0^\circ, 90^\circ]$ 与斜距 $d(\theta) \in [600, 2829]\text{ km}$。
  - **路径损耗**：自由空间 $L_{\text{FSPL}}(f, d)$ + **极化损耗 3.0 dB**（船载线极化 vs 星载圆极化，Tables 59 & 61）+ 可选对流层/海面多径衰落余量（默认 0 dB 理论基准，支持配置莱斯/瑞利衰落方差）。
  - **天线方向图查表线性插值**：
    - 船载天线增益 $G_{\text{ship}}(\theta)$ 严格采用 **M.2092-2 Table 14**：`0°: 3.0, 10°: 3.0, 20°: 2.5, 30°: 1.0, 40°: 0.0, 50°: -1.5, 60°: -3.0, 70°: -4.0, 80°: -10.0, 90°: -20.0 dBi`（地面水平链路默认 2 dBi，§ A2-1.2.10）。
    - 星载圆极化 3 单元 Yagi 增益 $G_{\text{sat}}(\theta)$ 严格采用 **M.2092-2 Table 56**：`0°: 8.0, 10°: 8.0, 20°: 8.0, 30°: 7.8, 40°: 6.9, 50°: 5.5, 60°: 3.6, 70°: 0.7, 80°: -2.2, 90°: -5.5 dBi`。
  - **下行 PFD 掩模约束（M.2092-2 § A1-2.1, Tables 57–58）**：
    $$\text{PFD}(\theta)\;[\text{dBW}/(\text{m}^2\cdot 4\text{ kHz})] = \begin{cases} -149 + 0.16\,\theta, & 0^\circ \le \theta < 45^\circ \\ -142 + 0.53\,(\theta - 45^\circ), & 45^\circ \le \theta < 60^\circ \\ -134 + 0.10\,(\theta - 60^\circ), & 60^\circ \le \theta \le 90^\circ \end{cases}$$
    默认 50 kHz 下行星载发射功率 −10.2 dBW（Tables 58–59），卫星下行 EIRP 受 PFD 掩模上限自动钳位。

### 3.2 噪声底、SINR 与同频冲突 / 捕获效应
- **船载接收机噪声底（M.2092-2 Table 12 & § A5-2.2.3）**：
  - 系统等效噪声温度 $T_{\text{sys,ship}} = 1058.8\text{ K}$ ($30.2\text{ dBK}$)，固有 $N_0 = -168.4\text{ dBm/Hz}$；
  - 含船载电磁干扰基准（IEC 61993）：$N_0 + I_0 = -161.0\text{ dBm/Hz}$（对应 50 kHz 内 $-114.0\text{ dBm}$），支持在场景中切换“理想纯净噪声（−168.4）”或“船载典型干扰（−161.0）”。
- **星载接收机噪声底（M.2092-2 Table 60）**：
  - $T_{\text{sys,sat}} = 374.7\text{ K}$ ($25.7\text{ dBK}$)，固有 $N_0 = -202.9\text{ dBW/Hz} = -172.9\text{ dBm/Hz}$（含 1.0 dB 馈损），支持在 `PhyConfig.sat_external_i0_dbw_hz` 叠加地面 VHF 外部同频干扰底噪 $I_{0,\text{ext}}$，同步透传至 VDE-SAT 上行与 ASM Link ID 4 卫星上行链路预算及星载接收机有效噪底 $N_0 + I_0$。
- **载噪比与 SINR 换算（§ A2-1.2.8）**：
  $$\frac{C}{N_0 + I_0}\;[\text{dB}\cdot\text{Hz}] = \text{SINR}_{\text{dB}} + 10\log_{10}(R_s)$$
- **同频冲突与捕获效应（Capture Effect）**：
  - 当同一物理信道与重叠时隙内有 $K \ge 2$ 个并发信号到达接收机时，对任意信号 $i$ 计算：
    $$I_{\text{co},i} = \sum_{j \ne i} P_{\text{rx},j} \cdot \rho_{\text{overlap}}(i, j) \cdot \eta_{\text{spread}}(i, j)$$
    其中 $\rho_{\text{overlap}} \in (0, 1]$ 为时频重叠比例，扩频信号（Link ID 20/25/32）计入正交/准正交扩频处理增益或同码冲突惩罚；
  - **AIS 捕获规则（M.1371-6 Table 7 & Table 36）**：要求 $P_{\text{rx},i} \ge -107\text{ dBm}$ 且 $P_{\text{rx},i} - 10\log_{10}(\sum_{j \ne i} P_{\text{rx},j}) \ge 10\text{ dB}$（可配置平滑过渡）才可捕获成功，否则冲突丢包。
  - **ASM / VDE-TER / VDE-SAT 捕获规则**：将同频干扰功率折算为等效干扰谱密度 $I_{0,\text{co}} = I_{\text{co},i} / B_{\text{sig}}$，合并计算有效 $\text{SINR}_{\text{eff}}$ 并送入 PER 映射函数。
- **SINR → PER 映射模型（可切换）**：
  1. **阶跃模型（Step）**：$\text{PER} = 0$ 若 $\text{SINR}_{\text{eff}} \ge \gamma_{\text{th}}$，否则 $\text{PER} = 1$（适合快速理论逼近与协议调试）。
  2. **平滑 Sigmoid 模型（默认）**：
     $$\text{PER}(\gamma) = \frac{1}{1 + \exp\!\left(k_{\text{slope}} \cdot (\gamma - \gamma_{0.5})\right)}$$
     其中 $\gamma_{0.5}$ 与斜率 $k_{\text{slope}}$ 严格锚定标准门限点（AIS 20% PER @ −107 dBm / 10 dB C/I；VDE-TER 1% PER @ Table 34 / Table 8 $E_s/N_0$；ASM & VDE-SAT 1% PER @ Tables 7, 9, 10, 11 $E_s/N_0$）。

---

## 4. 理论容量解析上限模型（Analytical Upper Bound）

为与离散事件仿真形成“理论 vs. 实测”双轨量化对照，平台内置严格基于 ITU 标准帧结构的解析上限计算器：

1. **通用理想调度吞吐上限**：
   $$R_{\text{max,ideal}} = \frac{N_{\text{data\_slots/frame}} \times B_{\text{payload\_net/burst}} \times 8}{N_{\text{slots/burst}} \times 60\text{ s}}\quad [\text{bit/s}]$$
   其中 $B_{\text{payload\_net/burst}}$ 扣除物理层保护时间、同步字、CRC、以及链路层分片协议头（如 VDE-TER 14 B、VDE-SAT 15 B、ASM 报头）。
2. **各子系统典型理论上限基准**：
   - **AIS（2 信道 = 4500 slots/min，单碰撞域口径）**：
     - 理想无碰撞满载总吞吐：$4500 \text{ slots/min} \times 168\text{ bit} / 60\text{ s} = 12.6\text{ kbps}$（AIS 1 + AIS 2 双信道单碰撞域总净比特率，不含 CH 75/76 长距 Msg 27）；
     - **双轨对比口径对齐规则**：仿真主指标 `throughput_kbps` 严格采用与 `12.6 kbps` 同口径的**单碰撞域有效吞吐**——在含 LEO 卫星且无岸站的远洋场景（如 `open_ocean_sat`）下按**星载单接收机碰撞域**统计 AIS 1/2 解码吞吐（每槽每信道至多解码 1 条突发）；在有岸站或纯地面场景下按**单地面 VHF 局部小区均值**统计（每节点每槽每信道至多计入 1 条成功突发），从数学上恒满足 $R_{\text{sim,AIS}} \le 12.6\text{ kbps}$。广域多小区带来的船间空间复用总吞吐单列为 `spatial_aggregate_goodput_kbps`（及等效空间复用因子 `spatial_reuse_factor`），CH 75/76 Msg 27 吞吐单列为 `ais_msg27_goodput_kbps`，不与单小区 `12.6 kbps` 上限混比；
     - 单一上报间隔 $\text{RI}$ 下的理论最大无复用船只数：$U_{\text{max,AIS}} = \lfloor 4500 / (60/\text{RI}) \rfloor = 75 \times \text{RI}$ 艘（如全 10 s 报间隔理论上限 750 艘，50% 负载 SLA 对应 375 艘；全 2 s 报间隔上限 150 艘，50% 负载对应 75 艘）；
     - RATDMA 随机接入竞争信道吞吐上限受 Slotted ALOHA 极限 $1/e \approx 36.79\%$ 制约（单船另受 20 slots/min 上限）。
   - **ASM（ASM1 + ASM2 = 4500 slots/min）**：
     - 理想满载（无碰撞、无静默期瓶颈）：以 Link ID 7 (3-slot, 132 B FEC 输出, 968 bits = 121 B 应用净荷) 计算：$(4500/3) \times 968 / 60 = 24.2\text{ kbps}$；以 Link ID 3 (无 FEC, 1320 bits) 计算：$33.0\text{ kbps}$；
     - 竞争接入（p-persistent RATDMA）理论有效利用率上限 $\eta_{\text{ALOHA}} \le 1/e \approx 36.8\%$；
     - 单船极限受 `50 slots/min` + 静默期双重约束：低负载 (<10%) 下 1-slot 发射周期 ≥ $1\text{ s} + \text{SI}/2$，3-slot 发射静默 3 s，高负载 (>30%) 静默倍率 3× 导致单船速率骤降至 $1/3$。
   - **VDE-TER（单/双工默认 100 kHz Slotmap）**：
     - 每分钟 25 TDMA 帧 × 5 数据 TDMA 信道 × 14 DC slots = **1 750 DC slots/min**（单向）；
     - Link ID 17 (234 B) / 18 (504 B) / 19 (702 B) 扣除 4 B CRC-32 与 14 B 分片头后净荷为 216 / 486 / 684 B/slot，理论单向有效吞吐上限分别为：**50.4 kbps** / **113.4 kbps** / **159.6 kbps**（双工双向可达 2×，单工共享时按上下行比例分摊）；
     - RAC 槽位：默认 Lower Leg 每分钟 $25 \times 12 = 300\text{ slots/min}$（Upper Leg 150 RAC + 150 ASC），Slotted ALOHA 理论最大成功接入率 $300 / e \approx 110.4\text{ msgs/min}$；开启“空闲 LC 借用作 RAC”后最高可达 $(300 + 1750)/e \approx 754.1\text{ msgs/min}$。
   - **VDE-SAT（默认 3 子帧 SBB，单频道对）**：
     - 每分钟 DC 总时隙：$3 \times (30 + 90\times 4 + 30) = 1\,260\text{ slots/min}$（其中 4 个 90-slot DC = 1 080 slots/min，2 个 30-slot DC = 180 slots/min）；
     - **上行最大有效吞吐（单 50 kHz 频道对全作上行 DC）**：
       - Link ID 21 (1-slot, 92 B → 73 B net)：$1260 \times 73 \times 8 / 60 \approx 12.26\text{ kbps}$；
       - Link ID 22 (3-slot, 390 B → 371 B net)：$420 \times 371 \times 8 / 60 \approx 20.78\text{ kbps}$；
       - Link ID 23 (3-slot, 568 B → 549 B net)：$420 \times 549 \times 8 / 60 \approx 30.74\text{ kbps}$；
       - Link ID 24 (3-slot, 947 B → 928 B net)：$420 \times 928 \times 8 / 60 \approx 51.97\text{ kbps}$。
     - **下行最大有效吞吐（4×90-slot DC + 2×30-slot DC）**：
       - 50 kHz Link ID 26 (90-slot, 4774 B → 4755 B net) + Link ID 34 (15-slot, 1040 B → 1021 B net)：$(12\times 4755 + 12\times 1021)\times 8 / 60 \approx 9.24\text{ kbps}$；
       - 50 kHz Link ID 27 (90-slot, 14326 B → 14307 B net) + Link ID 34：$(12\times 14307 + 12\times 1021)\times 8 / 60 \approx 24.52\text{ kbps}$；
       - 150 kHz Link ID 29 (90-slot, 4164 B, 低仰角稳健扩频)：$12\times 4145\times 8/60 \approx 6.63\text{ kbps}$。
     - **RAC 随机接入理论上限**：默认每分钟 $3 \times 179 = 537\text{ RAC slots/min}$，Link ID 20 (5-slot) 等效 $3 \times 35 = 105\text{ 机会窗/min}$，Slotted ALOHA 成功接入上限 $105 / e \approx 38.6\text{ msgs/min}$；启用 Link ID 21 (1-slot `#37/#38`) 后理论机会窗提升至 $537\text{ /min}$，ALOHA 上限提升至 $537/e \approx 197.5\text{ msgs/min}$；另受单船 15 min 最多 3 次限流约束。

---

## 5. 业务流模型、4 大预设场景与 SLA 容量判定

### 5.1 核心业务流模型
1. **周期性 AIS 态势上报**：按船只类型（Class A / Class B SO / Class B CS）、航速分布（锚泊/低速/中速/高速）与转向概率自动生成动态上报率，可选开启 CH75/76 Msg 27。
2. **短消息随机接入流**：支持 **泊松到达（Poisson）**、**周期到达（Periodic）** 与 **窗口突发到达（Burst/Storm）**，支持配置消息字节数与是否需要 ACK。
3. **长报文分片会话流**：支持固定大小（如 1 KB / 10 KB / 100 KB）或混合分布（对数正态 / 离散加权），区分船→岸、岸→船、船↔船、船→星、星→船方向。

### 5.2 四大内置预设场景（`scenarios/` YAML）

| 场景 ID | 场景名称 | 地理拓扑与覆盖 | 节点构成与典型扫描维度 | 重点测试目标 |
| :--- | :--- | :--- | :--- | :--- |
| `port_dense` | **繁忙港口/海峡近岸高密区** | 24 NM 直径港区，1 座岸站位于中心（TBB 覆盖半径 25 NM） | 默认 80 艘（Class A 60% / B SO 25% / B CS 15%），扫描 40 → 350+ 艘船；混合 AIS + ASM + VDE-TER 短/长报文 | 基准点 PDR/时延达标，向上扫参清晰呈现 AIS 50% 负载红线、120 NM 复用、Class B SO 降频、VDE-TER 1-LC 保护及空闲 LC 借用增益 |
| `coastal_transition` | **近海/离岸过渡区** | 岸站位于原点（天线高 30 m、TBB 覆盖 24 NM），船只分布在 8–32 NM 离岸走廊（区内外混合 + 1.5 dB 阴影衰落） | 默认 60 艘（关闭 Msg 27），长报文 20 KB 跨多 TDMA 帧；覆盖区内外混合 + 邻船 S2S 直连 | 真实触发 VDE-TER ACM Link ID `19→18→17` 吞吐阶梯与区外船↔船自组织直连（`s2s_direct > 0`），整体 PDR 健康 |
| `open_ocean_sat` | **远洋开阔海域卫星覆盖** | 380 NM 半径远洋区域，1 颗 600 km LEO 卫星动态过境（`-7.8 dBW` + 星载干扰 `sat_external_i0_dbw_hz = -199 dBW/Hz`） | 默认 120 艘 / 3 min；全栈耦合 AIS + LAIS（CH 75/76 跨 3 帧均衡）+ ASM 卫星上行（Link ID 4, 8 ms 保护）+ VDE-SAT（Pair A、`#37/#38` 多档位 `[60, 240, 480, 800]` B + 上下行长报文） | 完整展现远洋星载生态：CH 75/76 均衡解码、ASM Link ID 4 星载接收、VDE-SAT UL Link ID `20–24` & DL `25–27/32`、PFD 掩模钳位与 15 min 限流 |
| `emergency_storm` | **突发应急/高并发接入风暴** | 36 NM 直径近海应急区，岸站 + 600 km LEO 卫星（中仰角有效过境段，避开全程天顶盲区）双覆盖 | 默认 120 艘 / 2 min；在 20 s 风暴窗口（slot 180–930）内四栈并发触发应急短消息风暴与按到达率缩放的适量长报文请求 | 检验 RAC 高并发碰撞、ASM 2×/3× 静默期、跨系统抢占、VDE-TER 空闲 LC 借用、VDE-SAT 动态扩窗及上下行长/短报文无死锁交付 |

### 5.3 SLA 容量拐点判定（Empirical Capacity Knee）
扫参引擎沿指定自变量 $x \in \{\text{num\_vessels},\; \lambda_{\text{msg}}\}$ 自动执行多随机种子蒙特卡洛仿真（计算均值与 95% 置信区间），并判定**实际可达容量极限 $x_{\text{SLA}}^*$**：为所有满足以下全部可配置 SLA 约束的最大自变量值（支持相邻采样点线性插值定位拐点）：
- **分组投递率（PDR）**：默认 `PDR ≥ 95%`（可选 `90%` 等）；
- **接入/端到端时延**：默认平均时延 $\bar{D} \le D_{\text{avg,max}}$ 且 P95 时延 $D_{95} \le D_{95,\text{max}}$（按业务场景可配，例如短消息 P95 ≤ 10 s、长报文按大小折算有效速率下限）；
- **AIS 信道保护红线（耦合或 AIS 场景）**：AIS1/AIS2 平均信道负载 $\le 50\%$（ITU/IALA 推荐安全红线，可配）。
- **效率折损分解（Efficiency Loss Attribution）**：自动对比理论解析上限 $R_{\text{max,ideal}}$ 与实测吞吐 $R_{\text{sim}}$，将折损量化归因至：
  1. 协议信令与帧头开销（BBSC/ASC/DSCH/GS/头字节）；
  2. 随机接入碰撞与退避空耗；
  3. 物理层误包与 ARQ 重传；
  4. 静默期（ASM Quiet Time）与跨子系统抢占/自干扰阻塞（全栈耦合模式）。

---

## 6. 跨平台桌面端一体化打包与双端发布规格（Phase 8）

### 6.1 目标发布形态与平台矩阵
为面向非开发海事工程用户提供“零依赖、双击即用”的本地桌面端仿真软件，平台采用 **Electron 桌面壳 + PyInstaller (`onedir`) 后端 Sidecar + FastAPI 单源静态 SPA 托管** 架构：

| 目标平台 | 默认架构 | 产出格式 | 输出目录 | 终端用户前置依赖 |
| :--- | :--- | :--- | :--- | :--- |
| **macOS** | `arm64`（支持参数扩展 `x64`） | `.dmg` 安装镜像 + `.zip` 归档（内置 `.app`） | `release/` | 无需安装 Python / Node.js |
| **Windows** | `x64` | NSIS 安装包（`.exe`，支持自定义安装路径与桌面快捷方式）+ 绿色免安装 `.zip` | `release/` | 无需安装 Python / Node.js |

### 6.2 路径隔离与只读/可写边界
打包应用在 macOS（`/Applications/*.app`）与 Windows（`C:\Program Files\...`）下安装目录均为只读，必须严格隔离只读内置资源与用户可写数据目录：
- **只读内置资源目录**（兼容开发模式仓库根目录与 PyInstaller `sys._MEIPASS` / `_internal` 冻结目录）：
  - 内置 4 大标准预设场景：`scenarios/*.yaml`（支持 `VDES_SCENARIOS_DIR` 环境变量覆写）；
  - 前端编译静态资源：`frontend/dist/`（支持 `VDES_FRONTEND_DIST_DIR` 环境变量覆写）。
- **用户可写数据目录**（用于用户自定义场景持久化、CSV/JSON/Markdown 导出与后端运行日志，支持 `VDES_DATA_DIR` 环境变量覆写）：
  - **macOS**：`~/Library/Application Support/VDES-AIS-Simulator`
  - **Windows**：`%APPDATA%/VDES-AIS-Simulator`
  - **Linux/其他**：`${XDG_DATA_HOME:-~/.local/share}/VDES-AIS-Simulator`
  - 常规开发模式（非冻结且未显式设置 `VDES_DATA_DIR`）仍兼容沿用仓库内 `scenarios/custom/`，保障开发工作流零回归。

### 6.3 单源静态托管、健康检查与就绪握手规格
- **单源静态 SPA 托管**：生产/打包模式下，FastAPI 挂载 `frontend/dist/assets` 静态资源并为前端路由提供 `index.html` SPA Fallback；路由拦截严格排除 `/api`、`/api/*`、`/ws`、`/ws/*`、`/docs`、`/redoc`、`/openapi.json`，保证不存在的 `/api/*` 路径仍返回 HTTP `404` JSON 而非 HTML。
- **双路径健康检查**：同时暴露 `GET /api/health` 与 `GET /api/v1/health`，返回 `{status: "ok", version, standards}`。
- **动态空闲端口与就绪信号**：后端打包入口支持 `--host 127.0.0.1 --port 0` 由 OS 分配空闲端口，完成端口绑定并准备就绪后立即向 `stdout` 输出单行结构化握手信号 `VDES_BACKEND_READY:{"port": <int>}`（`flush=True`），随后由 Electron 主进程轮询 `/api/health` 确认服务可用。
- **多进程冻结安全与进程清理 SLA**：
  - 入口顶层必须第一时间调用 `multiprocessing.freeze_support()`，确保冻结二进制内多进程 Sweep（`ProcessPoolExecutor`）在 Windows 与 macOS `spawn` 模式下正常运行，不发生无限递归派生；
  - 支持 `--watch-stdin` 父进程存活监听（检测到 `stdin` EOF/关闭立即触发优雅停机）；
  - 桌面壳退出或收到终止信号后，后端主进程及其所有工作子进程必须在 **5 秒内完全退出**、无孤儿残留进程。
