# GB/T 27930-2015 直流充电桩模拟器 — 设计文档

- 日期: 2026-05-09
- 作者: liuyuanlin
- 状态: draft (awaiting user review)

## 1. 目标与范围

在 PC 上做一台简化版的 GB/T 27930-2015 直流充电桩模拟器，通过 ZLG USB-CAN II 与车端 BMS 通信，调试充电握手→参数协商→预充→正式充电→中止的完整流程。**本项目不接真实直流电源**，PowerSupply 是哑对象，只验证协议层与状态机；接口预留以便后续接入真硬件。

明确不做：
- 绝缘检测、CC1/CC2、PE 检测（物理上不接）
- BMS 端模拟（用真实 BMS 测试）
- python-can / SocketCAN / PCAN 适配（CAN 后端固定为 ZLG ControlCAN.dll）
- GUI 之外的 CLI 入口

## 2. 技术栈与复用

- Python 3.9+
- PyQt5 + qfluentwidgets（沿用现有 motor controller HMI 风格）
- ZLG USB-CAN II，通过现有 `HDL_CAN.CANDev` 调用 `ControlCAN.dll`，250 kbps 已在波特率表中
- 配置：扩展现有 `ConfigManager` / `config.json`
- 测试：pytest（已在 `requirements-dev.txt`）

零新增依赖。

## 3. 架构

```
UI 线程 (PyQt5)                              Worker 线程 (QThread)
┌────────────────────────────┐              ┌─────────────────────────────┐
│ ChargerMainWindow          │              │ ChargingWorker              │
│  ├─ TopBar                  │              │  ├─ ZlgCanBus               │
│  ├─ FrameLog (TableView)    │  signals →  │  ├─ J1939Transport          │
│  ├─ LastFrame panels        │  ← invoke   │  ├─ ProtocolCodec           │
│  └─ ControlPanel            │             │  ├─ ChargeStateMachine      │
└────────────────────────────┘              │  ├─ TxScheduler             │
                                            │  └─ MockPowerSupply         │
                                            └─────────────────────────────┘
```

**线程边界规则**：
- ZLG 句柄只被 worker 触碰；UI 不直接 read/send。
- worker 内 5ms 固定 tick：抽 RX → 喂 TP/codec → 喂状态机 → TX 调度。周期任务用 monotonic 时间戳，不用 QTimer。
- UI → worker 通过 `QMetaObject.invokeMethod(Qt.QueuedConnection)`。
- worker → UI 通过 `pyqtSignal`：`frameLogged`、`lastFrameUpdated`、`stateChanged`、`errorRaised`。
- 退出顺序硬规则：`abort → state→STOP → MockPSU.output_off() → 等 BST or 200ms → can.close_device() → thread.quit()`。

## 4. 协议层

### 4.1 报文清单与方向

| 名称 | 方向 | PGN（待落地核对） | 周期/触发 | 长度 |
|---|---|---|---|---|
| CHM | 桩→车 | 0x00AA56 | 250ms 周期 | 8 |
| CRM | 桩→车 | 0x00AA57 | 收到 BHM 后 | 8 |
| BHM | 车→桩 | 0x00AA58 | — | 8 |
| BRM | 车→桩 | 0x00AAF9 | 多帧 (TP) | 17 |
| CRO | 桩→车 | 0x001E07 | 参数确认后 | 8 |
| BRO | 车→桩 | 0x001E08 | — | 8 |
| BCP | 车→桩 | 0x001E00 | 参数阶段 | 多帧 |
| CTS | 桩→车 | 0x001E01 | 参数阶段 | 8 |
| CML | 桩→车 | 0x001E02 | 参数阶段 | 8 |
| BCL | 车→桩 | 0x001E11 | 50ms 周期 | 8 |
| CCS | 桩→车 | 0x001E12 | 50ms 周期 | 8 |
| BCS | 车→桩 | 0x001E13 | 50ms 周期 | 8 |
| BST | 车→桩 | 0x001E14 | 触发 | 8 |
| CST | 桩→车 | 0x001E15 | 触发 | 8 |

> **落地第一项任务**：照 GB/T 27930-2015 附录 A 原文逐条核对上表 PGN 数值与字节布局，写进 `protocol_tables.py` 常量并附标准条款号。表中数值仅作引导，实现时以原文为准。

地址：桩 `0x56` / BMS `0xF4`，默认优先级 6。29-bit ID 拼装：`(prio<<26) | (PGN<<8) | dst<<8 | src`，PDU2 走广播。

### 4.2 编解码

每条报文一个 `@dataclass`（仅示例 BCL）：

```python
@dataclass
class BCL:
    voltage_demand: float    # V,    raw * 0.1
    current_demand: float    # A,    raw * 0.1 - 400.0
    charge_mode:    int      # 1=恒压 2=恒流
    bms_voltage:    float    # V,    raw * 0.1
    soc:            int      # %
```

- 类方法 `from_bytes(b: bytes) -> Self` 按字段表带分辨率/偏移解码
- 类方法 `to_bytes(self) -> bytes` 反向
- 类属性 `name` / `pgn` 供日志直接读

字段表驱动：`protocol_tables.py` 用 `(field, byte_offset, length, scale, bias, unit)` 元组数组描述每条报文，改字节布局只动表，不动逻辑。

### 4.3 J1939 传输协议

`J1939Transport` 实现 BAM（Broadcast）：
- `send_pgn(pgn, dst, payload)`：>8 字节自动拆 TP.CM + 多个 TP.DT，TP.DT 间隔默认 21 ms
- `on_can_frame(id, data)`：吸收 TP.CM/TP.DT，组包完成回调 `on_pgn_complete(pgn, src, payload)`
- 异常：seq 乱序、超时未收齐 → 清状态并日志告警

CMDT（连接式）暂不实现；BRM/BCP 在 GB/T 27930 中是 BAM。如实测某 BMS 用 CMDT 再加。

## 5. 状态机

### 5.1 状态转移表

| 状态 | 入口动作 | 推进条件 | 超时 → ERROR |
|---|---|---|---|
| HANDSHAKE | 启 250ms CHM 周期 | 收到 BHM | 5 s |
| RECOGNITION | 立刻发 CRM (0xAA) | 收到完整 BRM (TP) | 5 s |
| PARAM_CONFIG | 发 CTS + CML | 收到完整 BCP (TP) | 5 s |
| PRECHARGE | `psu.set_voltage(BCP.current_battery_voltage)` + `set_current_limit(5A)` + `output_on()` | `|psu.read_voltage − BCP.current_battery_voltage| < 10V` 持续 500ms | 10 s |
| READY | 发 CRO (0xAA) | 收到 BRO (0xAA) | 5 s |
| CHARGING | 启 50ms CCS 周期 | 收到 BST，或操作员中止 | BCS 间隔 > 1s 或 BCL 间隔 > 1s |
| STOP | `psu.output_off()` 立即；发 CST(reason) | 收到 BST 或 200ms 已过 | 5 s 兜底 |
| ERROR | 同 STOP 安全动作 + 上抛 reason | 等 operator Reset | — |

### 5.2 半自动控制

worker 内一个 `mode: AUTO | PAUSED`：
- AUTO：按表自动推进
- PAUSED：继续接收/解析、保持当前状态的周期帧 TX（CHM/CCS 不停发，避免 BMS 端超时），但**不做状态切换**

UI 操作通过 invokeMethod 投到 worker 槽。worker 在 PAUSED 模式下仍持续解析进帧，并维护一个 `pending_advance: bool`（当前状态的推进条件是否已满足）。

- **开始** → mode=AUTO，IDLE→HANDSHAKE
- **暂停** → mode=PAUSED
- **下一步** → 仅当 `pending_advance == True` 才推进；否则状态栏给提示"当前推进条件未满足"。按下后保持 PAUSED
- **跳过当前** → 无视 `pending_advance`，强制推到下一个状态。UI 二次确认；CHARGING 状态下"跳过"按钮置灰（CHARGING 只能"中止"）
- **中止** → 任何状态都可用，立刻进 STOP；reason 记为 `operator_abort`，不视为 ERROR
- **复位** → 仅 ERROR 可用，回 IDLE

### 5.3 安全规则（即使 Mock 也强制执行）

1. **预充偏差保护**：离开 PRECHARGE 前 `|psu.read_voltage() − BCP.current_battery_voltage| > 10V` → ERROR(precharge_unstable)
2. **过流保护**：CHARGING 中**连续 3 个 BCS** `actual_current > 1.1 × BCL.current_demand` → STOP(overcurrent)
3. **BST 优先**：任何状态收 BST → 第一动作 `psu.output_off()`，第二动作走 STOP 路径

### 5.4 关机顺序（hardcoded）

```
ERROR or STOP triggered
  → psu.output_off()                 # 1. 先断输出
  → state = STOP                     # 2. 状态机切换
  → 发 CST(reason)                    # 3. 通告 BMS
  → 等 BST 或 5s                      # 4. 兜底等待
  → 停止周期 TX (CHM/CCS)             # 5. 停心跳
  → can.close_device() 仅当用户点"断 CAN"  # 6. 默认 CAN 留着观察 BMS
```

ERROR 状态**不自动**关 CAN，便于继续观察 BMS 后续故障帧。CAN 由顶部按钮显式控制。

### 5.5 异常分类

worker 上抛 → UI 弹 InfoBar、日志写分隔符。前 4 类视为 ERROR（红色 InfoBar、`### ERROR ###` 分隔符、状态机进 ERROR）；最后一项是正常路径不算异常：

- `ProtocolTimeout(state, expected_pgn)` — 红色
- `SafetyViolation(rule, measured, threshold)` — 红色
- `BmsAbort(reason_code, fault_codes)` — 红色（收到 BST，先断 PSU 再走 STOP）
- `CanError(detail)` — 红色
- `operator_abort` — 黄色 InfoBar，状态机走 STOP，不进 ERROR

## 6. UI 布局

```
┌────────────────────────────────────────────────────────────────────────────┐
│ [打开 CAN] CAN1 ●  链路 ●   当前状态: ● CHARGING        GB/T 27930 充电桩模拟器│
├────────────────────────────────────────────────────────────────────────────┤
│ 时间线: IDLE──HS──REC──PARAM──PRE──READY──[CHARGING]──STOP                  │
├──────────────────────────────────────┬─────────────────────────────────────┤
│ 报文日志（筛选: 方向/PGN/折叠周期帧）│ 最后一帧                             │
│ TableView (环形 5000 行)              │ ┌─ BHM ─┐ ┌─ BRM ─┐ ┌─ BCP ─┐      │
│ [清空] [导出 CSV] [跟随尾部]          │ ┌─ BCL ─┐ ┌─ BCS ─┐                 │
│   ◀ 选中行的字节级解析（折叠面板）    │ 值变化短暂高亮                        │
├──────────────────────────────────────┴─────────────────────────────────────┤
│ [▶开始][⏸暂停][⏭下一步][⤼跳过][⏹中止][↻复位]                              │
│ CML 上限 V/A   Mock PSU 爬升速率   优先级   桩源 0x56   BMS 源 0xF4         │
└────────────────────────────────────────────────────────────────────────────┘
```

具体决定：
- 报文日志用 `QTableView + QAbstractTableModel`（环形缓冲），不用 `QTableWidget`
- "折叠周期帧"开关默认开：BCL/BCS/CCS 仅在字段值变化超过阈值时记录一行（电压±0.5V、电流±1A）；**原始字节始终 100% 写入日志文件**
- 选中行展开"字节级 inspector"，按报文表逐字节列 raw / 物理量 / scale / bias
- 时间线条 = 8 个圆点 + 进入时间戳 + 停留时长，卡住时一眼看出"卡 PARAM_CONFIG 已 8s"
- 控制按钮按状态联动可用性
- 关键事件用 `InfoBar` 弹 TOP_RIGHT（沿用 motor_widget）

## 7. 文件结构

```
GBT27930-Sim/
├── main.py                       (新)
├── config.json                   (改：新增 charger 块)
├── config_manager.py             (改：新增 ChargerConfig 字段)
├── HDL_CAN.py                    (复用)
├── ControlCAN.dll                (复用)
├── requirements.txt              (无新依赖)
│
├── charger/
│   ├── __init__.py
│   ├── protocol_tables.py        (14 条报文字段表)
│   ├── protocol.py               (dataclass + encode/decode + PGN 常量)
│   ├── j1939_transport.py        (TP.CM/TP.DT BAM)
│   ├── can_bus.py                (HDL_CAN 包装 + 29-bit ID 拼装)
│   ├── power_supply.py           (PowerSupply 抽象 + MockPowerSupply)
│   ├── state_machine.py          (8 状态 + 超时表 + 安全规则)
│   └── worker.py                 (ChargingWorker(QThread))
│
├── ui/
│   ├── __init__.py
│   ├── charger_widget.py
│   ├── frame_log_model.py
│   ├── frame_log_view.py
│   ├── last_frame_panel.py
│   ├── timeline_widget.py
│   └── control_panel.py
│
├── tests/
│   ├── test_protocol_codec.py
│   ├── test_j1939_transport.py
│   ├── test_state_machine.py
│   └── test_safety_rules.py
│
└── docs/superpowers/specs/
    └── 2026-05-09-gbt27930-charger-sim-design.md
```

## 8. 配置

`config.json` 新增 `charger` 块：

```json
{
  "device_name": "GB/T 27930 充电桩模拟器",
  "can_baud_rate": 250000,
  "can_channel": 0,
  "charger": {
    "src_addr": 86,
    "bms_addr": 244,
    "priority": 6,
    "cml_max_voltage_v": 750.0,
    "cml_min_voltage_v": 200.0,
    "cml_max_current_a": 250.0,
    "cml_min_current_a": 0.0,
    "tp_dt_interval_ms": 21,
    "log_ring_size": 5000,
    "log_collapse_periodic": true,
    "mock_psu_ramp_v_per_s": 200.0
  }
}
```

## 9. 启动与首次运行

```
python main.py
```

无命令行参数；CAN 通道从 config 读，"打开 CAN"按钮显式触发。

第一次跑预期日志：
```
[12:01:00.000] config loaded: src=0x56 dst=0xF4 baud=250kbps ch=0
[12:01:00.020] UI ready, click [打开 CAN] to start
[12:01:05.300] CAN opened, channel=0
[12:01:05.301] state: IDLE → (waiting operator)
[12:01:08.000] operator: START
[12:01:08.001] state: IDLE → HANDSHAKE
[12:01:08.001] TX CHM (250ms periodic) started
[12:01:08.250] TX 0x1856F456 [CHM] 00 00 ...
[12:01:08.612] RX 0x18AAF456 [BHM] 02 EE ... max_voltage=750.0V
[12:01:08.613] state: HANDSHAKE → RECOGNITION
[12:01:08.614] TX 0x1856F456 [CRM] AA ... identification=success
[12:01:08.700] RX 0x18ECFF F4 [TP.CM BAM] pgn=BRM, total=17 bytes, 3 packets
[12:01:08.730..790] RX TP.DT seq 1..3 ✓ BRM complete
[12:01:08.791] state: RECOGNITION → PARAM_CONFIG
...
```

落盘：
- `logs/charge_session_2026-05-09_120100.log` — CSV 风格每行一帧
- `logs/charge_session_2026-05-09_120100.events.log` — 状态切换 + 错误

## 10. 测试策略

### 10.1 单元 / 协议（pytest）

- **编解码往返**：每条报文 1000 次随机往返，容差 = 分辨率 / 2
- **边界值**：每个字段 min/max/0/偏移点（BCL 电流 -400/0/4143.5A）
- **黄金样本**：从 GB/T 27930 附录抄 1-2 个示例字节序列，断言与标准一致

### 10.2 J1939 TP

- BRM 17 字节拆包：`send_pgn` → 截 CAN 帧 → 断言 1 个 TP.CM + 3 个 TP.DT
- 反向：手拼 TP.CM + TP.DT 喂入 → 回调拿到完整 17 字节
- 异常：丢段 / 顺序乱 / 超时未收齐 → 上抛或丢弃且清状态

### 10.3 状态机（FakeBus）

- `FakeBus` 实现 send/receive，可脚本化按时间序列回放预录 BMS 帧
- happy path：HANDSHAKE→...→CHARGING (10 个 BCS 周期)→operator abort→STOP
- 每个超时单独测：屏蔽对应 PGN，断言 5s/1s/10s 后进 ERROR 且 reason 正确
- 三条安全规则各一个用例

### 10.4 PowerSupply mock

- 设 600V，按 200V/s 爬升；500ms 后在 [99,101]V，2s 后稳定 600V
- 保证 PRECHARGE 10s 超时在合理速率下能稳定通过

### 10.5 UI 手测

不写 Qt 测试。手测清单：
- 完整流程跑通（开启 CAN → 开始 → CHARGING → 中止）
- 暂停 / 下一步 / 跳过 / 复位 联动
- 1 万行日志滚动流畅、跟随尾部正确
- 断 BMS 模拟超时 → ERROR 弹 InfoBar，按钮切 Reset
- ERROR 后 CAN 仍开，能继续观察 BMS 帧

## 11. 实现阶段第一项任务

PGN 与字节布局以 GB/T 27930-2015 附录 A 原文为准。第一步是把 14 条报文的 PGN、字节顺序、分辨率、偏移、单位完整抄到 `protocol_tables.py`，**附标准条款号**，再开始写 codec。本设计文档第 4.1 节的 PGN 数值仅作引导，遇分歧以原文为准。
