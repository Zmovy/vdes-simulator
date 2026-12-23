# AGENTS.md — VDES & AIS 通信容量仿真平台 AI 协作宪章

> 本文件是所有 AI 编程代理与人类开发者在本仓库中开展开发、测试、重构与文档维护的**最高工程宪章**。在任何会话开始编写代码之前，必须先阅读本文件与 `PROCESS.md`。

---

## 1. 最高事实基准（Single Source of Truth）

1. **国际标准原文优先**：所有协议参数、帧/时隙结构、Link ID、消息类型、状态机、门限值与优先级规则，必须严格以 `docs/standards/` 目录下的两份 PDF 原件为最高事实基准：
   - `docs/standards/Recommendation ITU-R M.2092-2 (022026) Technical characteristics for VHF data exchange system in th.pdf`（简称 **M.2092-2**）
   - `docs/standards/R-REC-M.1371-6-202602-I!!PDF-E.pdf`（简称 **M.1371-6**）
2. **禁止常量幻觉与强制条款溯源**：
   - 代码中定义的所有协议常量（如 `SLOTS_PER_FRAME = 2250`、Link ID 表项、`Es/N0` 与 `C/(N0+I0)` 门限、静默时间倍率、保护时隙等），**必须在注释或文档字符串中显式标注标准来源条款/表号**（例如 `# ITU-R M.2092-2 Table 8, § A2-1.2.7`）。
   - 任何与标准存在差异的仿真抽象简化，必须在 `SPEC.md` 与 `PROCESS.md` 的“已知限制与建模假设”中明确说明，严禁静默修改标准数值。

---

## 2. 五文档驱动开发体系（5-Doc Driven Development）

仓库根目录维护五份核心契约文档，任何架构、规格或进度变更必须同步更新对应文档：

| 文档 | 角色与职责 | 更新时机 |
| :--- | :--- | :--- |
| [`AGENTS.md`](AGENTS.md) | AI 协作宪章、TDD 铁律、Git 规范与编码红线 | 仅在工程治理规则调整时更新 |
| [`SPEC.md`](SPEC.md) | 标准协议规格书、物理层模型、理论解析上限、预设场景与 SLA 定义 | 新增/修订标准参数或场景定义时更新 |
| [`DESIGN.md`](DESIGN.md) | 后端分层架构、DES 内核、解耦/耦合仲裁、ABC 插件协议、API 契约与前端架构 | 接口契约或模块边界调整时更新 |
| [`IMPLEMENT.md`](IMPLEMENT.md) | Phase 0–7 精细任务拆解、文件路径、Schema、TDD 用例清单与验收命令 | 细化或调整阶段实施计划时更新 |
| [`PROCESS.md`](PROCESS.md) | 项目进度账本、测试覆盖率、决策记录、Git Commit Hash 与下一阶段交接清单 | **每个 Phase 完成前强制更新** |

---

## 3. 严格 TDD 铁律（Red -> Green -> Refactor）

1. **禁止先写业务代码再补测试**：
   - 每一个协议模块、数学模型、状态机、API 端点与前端核心逻辑，**必须先编写可复现失败的单元测试 / 协议合规性测试（Red）**，确认测试因预期功能缺失而失败；
   - 再编写**最小可行实现**使测试全部通过（Green）；
   - 最后在保持测试全绿的前提下进行结构清晰化、性能优化与类型补全（Refactor）。
2. **协议合规性测试强制要求**：
   - 每个子系统（AIS / ASM / VDE-TER / VDE-SAT）必须包含**标准表项核对测试**（如验证 Link ID 净荷字节、时隙结构求和等于 2250、门限表查表精度、边界条件与异常退避）。
   - 仿真随机性测试必须使用**显式固定随机种子（`seed`）**，保证结果 100% 可复现（Deterministic Reproducibility）。
3. **测试覆盖率门槛**：
   - Phase 1–6 后端核心协议与物理层代码单元测试覆盖率目标 **≥ 85%**（关键状态机分支 ≥ 90%）。
   - 禁止通过删除、弱化或 `skip` 已有测试来“修绿”构建。

---

## 4. 单会话单 Phase 与原子 Git 提交规范

1. **严禁单次会话跨越多个 Phase**：
   - 每次开发会话仅聚焦执行 `IMPLEMENT.md` 中的**单个 Phase**（例如 Phase 1 仅做公共时基、物理层与理论解析引擎，不得提前编写 Phase 2 的 AIS 业务代码）。
   - 仅当当前 Phase 的所有验收命令全部通过后，才可进入收尾提交。
2. **Phase 收尾检查清单（强制）**：
   - [ ] 当前 Phase 所有新增与既有后端测试（`pytest`）与前端测试/构建（`vitest` / `build`）全部通过。
   - [ ] 代码无未标注标准出处的魔法协议常量，类型注解完整（Python type hints / TypeScript strict mode）。
   - [ ] 已同步更新 `PROCESS.md`（状态、测试通过数、覆盖率、关键决策、已知限制、下一阶段启动检查项）。
   - [ ] 工作区无临时垃圾文件（临时脚本或中间导出请放在 scratch 目录或已被 `.gitignore` 忽略）。
3. **Conventional Commits 原子提交**：
   - 每个 Phase 验收通过后立即执行一次原子 `git commit`，提交信息严格遵循 Conventional Commits 规范：
     - `chore(init): ...`（Phase 0）
     - `feat(core-phy): ...`（Phase 1）
     - `feat(ais): ...`（Phase 2）
     - `feat(asm): ...`（Phase 3）
     - `feat(vde-ter): ...`（Phase 4）
     - `feat(vde-sat): ...`（Phase 5）
     - `feat(coupling-api): ...`（Phase 6）
     - `feat(frontend): ...`（Phase 7）
   - 若同一 Phase 内存在架构修复，可使用 `fix(<scope>): ...` 或 `refactor(<scope>): ...`，但严禁将未通过测试的半成品代码提交到主分支。

---

## 5. 新会话启动检查协议（Session Bootstrap）

任何新会话在启动下一 Phase 之前，必须按顺序完成以下动作：
1. 读取 `AGENTS.md` 与 `PROCESS.md`，确认上一个 Phase 的 Commit Hash 与遗留说明。
2. 读取 `IMPLEMENT.md` 中当前目标 Phase 的章节，明确文件清单、Schema、TDD 测试清单与验收命令。
3. 运行既有测试套件确认基线全绿（`uv run --directory backend pytest` 与 `npm --prefix frontend test`）。
4. 核对 `SPEC.md`（必要时回查 `docs/standards/` 原文）后，以编写 Red 测试启动实现。

---

## 6. 建模边界与代码风格红线

1. **建模粒度红线**：本项目定位为**协议时隙级 DES + 物理层链路预算/PER 抽象**，严禁引入逐采样点基带波形调制、RRC 滤波或逐比特 Turbo 迭代译码，确保百至千艘船规模扫参可在秒至分钟级完成。
2. **后端规范**：Python 3.11+（本仓库锁用 `uv` + Python 3.12）、Pydantic v2、严格类型注解、NumPy 向量化链路计算、禁止在热循环中执行 I/O 或沉重对象序列化。
3. **前端规范**：React 18+ + TypeScript Strict + Vite + Tailwind CSS + ECharts；禁止硬编码模拟假数据冒充后端仿真结果，所有图表必须消费后端真实 API 契约。
4. **插件可扩展性**：资源调度器、ACM 策略、RAC 拥塞退避策略与业务流发生器必须面向 `DESIGN.md` 中定义的 Python ABC 抽象基类编码，避免硬编码耦合。
