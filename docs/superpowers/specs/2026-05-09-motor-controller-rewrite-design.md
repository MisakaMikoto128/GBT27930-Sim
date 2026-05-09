# 250kW 电机驱动器上位机重写设计

> 日期：2026-05-09
> 范围：把现有 `OledVersionHostComputer`（英飞源 REG1K0100A2 充电模块组控制上位机）改写为单页电机控制上位机。
> 通讯协议：`doc/250kW电机驱动器控制通讯协议.md`（CAN 2.0B 扩展帧 / 500kbps）。

---

## 1. 目标与非目标

### 目标
- 单页 GUI，提供：转速显示（实际+设定双线曲线）、转速设置（输入框 + Set）、Start/Stop、母线电压电流显示、相电流/电机温度显示、28 个故障位实时显示。
- 心跳：固定周期（默认 300ms）发送转速控制命令；不区分有无变化。
- 状态查询：每周期联合发送状态 0 + 状态 1 查询，解析应答更新 UI。
- 配置由 JSON 加载；文件不存在时生成默认；上位机不提供编辑功能。
- 构建脚本全英文输出，避免 Windows 中文编码报错。
- Git 仓库完全重新初始化，不保留旧 commit 历史。

### 非目标
- 不实现多页 / 主题切换 / 系统托盘。
- 不实现 PI 参数下发（协议提到但本期不需要）。
- 不实现配置编辑 UI。
- 不模拟 ControlCAN.dll 硬件层。

---

## 2. 模块拆分

### 保留并改造
| 文件 | 改造 |
|---|---|
| `HDL_CAN.py` | 波特率 / 通道改为构造参数（默认 500k、ch0），其余不动 |
| `chart_widget.py` | 剥离"模块下拉"和"功率面积"，单 Y 轴 r/min 双线（实际实线 + 设定虚线） |
| `config_manager.py` | dataclass 字段全部替换为电机配置（见 §5） |
| `main.py` | 精简为：加载 config → 建 `MotorWidget` → 单窗口 show |

### 新增
| 文件 | 职责 |
|---|---|
| `motor_protocol.py` | CAN ID 常量、帧编解码、心跳/查询 QTimer、RX 派发 |
| `motor_state.py` | `@dataclass MotorState`：实际转速/电压/电流/相电流/温度/故障位/running/RX 时间戳 |
| `motor_widget.py` | 单页 UI（顶部条 + 读数卡片 + 曲线 + 控制面板 + 故障网格） |
| `tests/test_motor_protocol.py` | 协议层 pytest |
| `tests/test_config_manager.py` | 配置层 pytest |

### 删除
- 代码：`BMSDataType.py / FluentQtTest.py / FluentQtTest.ui / REG1K0100A2.py / group_poller.py / group_state.py / module_table.py / manual_widget.py / home_widget.py`
- 构建：`build_folder.bat / build_nuitka.bat / build_nuitka_debug.bat / build_onefile.bat / make_package.bat / main.spec`
- 产物 / 缓存：`dist/ / build/ / release/ / __pycache__/`
- 旧测试：`tests/` 内与旧协议相关的测试
- 截图：`doc/images/` 内 README 未引用的批量清理
- 配置：旧 `config.json`（生成新默认）

---

## 3. 协议层

### 3.1 CAN ID 计算（29 位扩展帧）

位段：`[D28-26 优先级 3b][D25-13 接收节点 13b][D12-8 发送节点 5b][D7 状态/数据 1b][D6-0 报文编号 7b]`。

控制端 → 电机（优先级 011=0x3，发送节点 00001=0x01，接收节点 0x0400，数据标志 0）：

```
ID = (0b011 << 26) | (0x0400 << 13) | (0x01 << 8) | (0 << 7) | msg_no
   = 0x0C800100 | msg_no
```

| 名称 | ID | Payload |
|---|---|---|
| `STATUS0_QUERY_ID` | `0x0C800101` | `F0 0F` |
| `SPEED_CMD_ID` | `0x0C800102` | int16 BE r/min |
| `STATUS1_QUERY_ID` | `0x0C800103` | `F2 2F` |

电机 → 控制端（优先级 010=0x2，发送节点 01110=0x0E，接收节点 0x0001，数据标志 0）：

```
ID = (0b010 << 26) | (0x0001 << 13) | (0x0E << 8) | (0 << 7) | msg_no
   = 0x08002E00 | msg_no
```

| 名称 | ID | 长度 |
|---|---|---|
| `STATUS0_RESP_ID` | `0x08002E01` | 8 字节 |
| `STATUS1_RESP_ID` | `0x08002E02` | 8 字节 |

### 3.2 帧编解码

```python
def encode_speed(rpm: int) -> bytes:
    rpm = max(-32768, min(32767, int(rpm)))
    raw = rpm & 0xFFFF
    return bytes([(raw >> 8) & 0xFF, raw & 0xFF])

def decode_status0(data: bytes):
    flags1 = data[0]
    rpm    = struct.unpack(">h", data[1:3])[0]
    flags4 = data[3]
    volt   = struct.unpack(">h", data[4:6])[0]
    curr   = struct.unpack(">h", data[6:8])[0]
    return rpm, volt, curr, flags1, flags4

def decode_status1(data: bytes):
    flags1 = data[0]
    flags2 = data[1]
    ia     = struct.unpack(">h", data[2:4])[0]
    ib     = struct.unpack(">h", data[4:6])[0]
    t1     = data[6]
    t2     = data[7]
    return ia, ib, t1, t2, flags1, flags2
```

### 3.3 故障位映射

每位映射成 `(key, 中文显示名)`。`_reserved/_r*` 占位不显示。

**Status0 flags1（Bit7→Bit0）**：母线软件过流 / A 相软件过流 / B 相软件过流 / C 相软件过流 / 母线硬件过流 / A 相硬件过流 / B 相硬件过流 / C 相硬件过流。

**Status0 flags4（Bit7→Bit0）**：控制器过流 / 母线过压 / 母线欠压 / 功率器件保护 / 控制器过热 / 电机过热 / `_reserved` / 母线硬件过压。

**Status1 flags1（Bit7→Bit0）**：NTC1 错误 / NTC2 错误 / NTC3 错误 / NTC4 错误 / VBus 错误 / IBus 错误 / Ia 错误 / Ib 错误。

**Status1 flags2（Bit7→Bit0）**：Ic 错误 / Fault_temp1 / Fault_temp2 / `_r5` / `_r4` / `_r3` / 内部超速 / 位置传感器异常。

故障网格显示项数 = 8 + 7 + 8 + 5 = **28**。

### 3.4 调度（QTimer，主线程）

| Timer | 默认周期 | 触发动作 |
|---|---|---|
| `_heartbeat_timer` | 300ms | 发 SPEED_CMD：running 时发 `set_rpm`，否则发 0 |
| `_query_timer` | 100ms | 同周期内连发 STATUS0_QUERY → STATUS1_QUERY |
| `_rx_pump_timer` | 30ms | 拉 `read_ch1()`，按 ID 派发到 `on_status0_resp` / `on_status1_resp` |
| `_link_check_timer` | 500ms | `now - max(last_rx_*) > link_timeout_ms` → 链路徽章灰 |

CAN 未打开时全部 stop；打开后全部 start。

---

## 4. UI 布局

```
┌──────────────────────────────────────────────────────────────────────┐
│ [⏻ 打开 CAN] CAN1[●] 链路[●]                       250kW Motor HMI │
├──────────────────────────────────────────────────────────────────────┤
│ [母线电压] [母线电流] [相电流 Ia/Ib] [电机温度 T1/T2]                │
├──────────────────────────────────────────┬───────────────────────────┤
│   ── 实际  ·· 设定                        │  实际转速                │
│  ┌─────────────────────────────────────┐  │   ╔═══════════════╗      │
│  │   转速曲线（双线、单 Y 轴 r/min）    │  │   ║   1862        ║      │
│  └─────────────────────────────────────┘  │   ╚═══════════════╝      │
│   -60s         -30s                  0s   │  设定转速                 │
│                                           │  [SpinBox] [Set]          │
│                                           │  当前生效: 2000 r/min     │
│                                           │  [▶ Start ] [⏹ Stop ]    │
│                                           │  状态: ● 运行中           │
├──────────────────────────────────────────┴───────────────────────────┤
│ 故障状态                                                              │
│ 状态 0: ● 母线软件过流  ● 母线过压  ● 控制器过热  ...                │
│ 状态 1: ● NTC1 错误     ● Ia 错误   ● 内部超速  ...                  │
└──────────────────────────────────────────────────────────────────────┘
```

### 4.1 关键组件

- **顶部条**：`ToggleButton('打开 CAN'/'关闭 CAN')` + CAN1 徽章 + 链路徽章 + 标题 = `device_name`。
- **读数卡片**：4 卡 QGridLayout（母线电压、母线电流、相电流 Ia/Ib、温度 T1/T2）。
- **曲线**：`SpeedChart`（即原 `RealtimeChart` 改造）。Y 轴 0..speed_max（或 ±speed_max）。时间窗口 60s。
- **控制面板**（QFrame，固定宽 ~280px）：
  - 实际转速 48pt 大字。
  - SpinBox（int，单步 10）+ Set 按钮。
  - "当前生效: {set_rpm}" CaptionLabel。
  - PrimaryPushButton "▶ Start" + PushButton "⏹ Stop"。
  - 状态指示（绿/灰圆点）。
- **故障网格**：QGridLayout 5 列 × N 行；每格 IconInfoBadge + 中文名；状态 0/1 分组。
- **故障 InfoBar**：故障位 0→1 时弹 `InfoBar.error`，3s 自动消失，多故障合并为一条；故障消失静默。

### 4.2 主题与窗口
- 沿用 `setThemeColor('#28afe9')` + qfluentwidgets Light。不再切换主题。
- 默认 `1200×800`，最小 `1024×720`。不 maximize。

---

## 5. JSON 配置

文件：`config.json`（项目根）。

```json
{
  "device_name": "250kW Motor Controller",
  "can_baud_rate": 500000,
  "can_channel": 0,
  "speed_max": 3000,
  "speed_min_setpoint": 10,
  "allow_negative_speed": false,
  "heartbeat_interval_ms": 300,
  "query_interval_ms": 100,
  "rx_pump_interval_ms": 30,
  "ui_refresh_interval_ms": 200,
  "link_timeout_ms": 500,
  "chart_window_seconds": 60
}
```

### 字段含义

| 字段 | 类型 | 默认 | 说明 |
|---|---|---|---|
| `device_name` | str | `"250kW Motor Controller"` | 窗口标题 |
| `can_baud_rate` | int | `500000` | 白名单：125000/250000/500000/1000000，否则退默认 |
| `can_channel` | int | `0` | 0=CAN1, 1=CAN2 |
| `speed_max` | int | `3000` | 转速绝对上限（r/min），SpinBox 范围 + 曲线 Y 轴 |
| `speed_min_setpoint` | int | `10` | Stop 后再 Start 时使用的转速；Set 校验下限 |
| `allow_negative_speed` | bool | `false` | true 时允许负转速输入，曲线 Y 轴对称 |
| `heartbeat_interval_ms` | int | `300` | 转速命令周期 |
| `query_interval_ms` | int | `100` | 状态 0+1 联合查询周期 |
| `rx_pump_interval_ms` | int | `30` | RX 拉取周期 |
| `ui_refresh_interval_ms` | int | `200` | UI 刷新周期 |
| `link_timeout_ms` | int | `500` | 多久未收 RX 即判链路灰 |
| `chart_window_seconds` | int | `60` | 曲线时间窗口 |

### 加载行为
1. 文件不存在 → 写入默认值文件，返回默认 dataclass。
2. 文件存在但解析失败 → stderr warning，**返回默认值，不覆写文件**。
3. 文件存在且解析成功 → 缺失字段填默认；越界字段（任一 `*_interval_ms < 10`、`speed_max < 1`、`speed_min_setpoint > speed_max` 等）退回该字段默认 + warning；类型错误退回整体默认。

---

## 6. 错误处理与边界

### CAN 设备
- `open_device()` 失败 → `InfoBar.error('CAN 打开失败')`，按钮复位，timer 不启。
- `read_ch1()` 返回 ret < 0 → 自动 `_toggle_can()` 关闭，弹 InfoBar.warning，UI 回 idle。
- `send_data` 失败 → DLL 内部 print，不阻塞；连续失败由 link_timeout 隐式发现。

### 调度边界
- CAN 未打开：所有 timer 停；输入/Set/Start/Stop 全部 disabled。
- CAN 刚打开：timer 启；UI 显示"— —"直到第一帧 RX。
- 关闭 CAN 时仍 running：先 `running=False` + `send 0` 两次，**再**关 timer 关设备。
- 窗口关闭：同上路径，确保最后一定发出 0。

### Set 校验
- SpinBox 范围限制 + Set 时再校验。越界 InfoBar.warning，不更新 set_rpm。

### Start
- `state.set_rpm = speed_min_setpoint`、SpinBox 同步、`running=True`。
- 即便用户 Stop 前手动 Set 过其他值，Start 仍强制回到 `speed_min_setpoint`（spec 显式约定）。

### Stop
- `running=False` → SpinBox=0 → `set_rpm=0`。
- 立即 `send_speed_setpoint(0)` 两次，中间一次 `processEvents()` 避免合并。
- Stop 状态下 SpinBox/Set 按钮禁用（禁止预设下次值），强化"Start 永远从 min 起步"的语义；Start 后再启用。

### 故障行为
- UI 网格 0→1 → 红点 + 顶部 `InfoBar.error('激活: ...')`，3s 自动消失，多故障合并一条。
- 1→0 静默。
- **故障升起时不自动 Stop**：协议不主动报、电机驱动器自身有保护；上位机如实显示，由用户决定是否 Stop。这是有意识的取舍。

### 转速符号
- `allow_negative_speed=false`：SpinBox 下限 0；接收到负转速时**带符号显示**（曲线画到负区，便于发现异常）。
- `allow_negative_speed=true`：SpinBox 下限 -speed_max；曲线 Y 轴对称。

---

## 7. 构建与 Git

### 构建脚本（全英文输出）

**`build.bat`**
```bat
@echo off
setlocal
chcp 65001 >nul
python build.py %*
endlocal
```

**`build.py`**：PyInstaller 包装。流程：
1. 清理 `build/`、`dist/`（`shutil.rmtree`，try/except FileNotFoundError）。
2. 调 `subprocess.run([sys.executable, '-m', 'PyInstaller', ...])`：
   - `--name MotorController`
   - `--icon img/star.png`（若存在）
   - `--add-data 'ControlCAN.dll;.'`
   - `--add-data 'config.json;.'`
   - `--add-data 'resource;resource'`
   - `--add-data 'img;img'`
   - `--noconfirm`
   - `--windowed`（`--debug` 参数关闭它）
   - `main.py`
3. 打印 `Build OK: dist/MotorController/MotorController.exe`。

所有日志/异常文案英文。不保留 `main.spec`。

**`start.bat`**：开发期直跑（保留）。

### `requirements.txt`
```
PyQt5>=5.15
PyQt5-stubs
pyqt5-fluent-widgets[full]
```
按 pip freeze 实际差额补齐。

**`requirements-dev.txt`**
```
pytest
pytest-qt
```

### `.gitignore`
```
__pycache__/
*.pyc
*.pyo
.pytest_cache/
build/
dist/
release/
*.spec
.vscode/
.idea/
*.egg-info/
```

`config.json` **不**入 ignore（默认配置入仓库做示例）。

### CI
`/.github/workflows/ci.yml` 重写为只跑 `pytest tests/`，windows-latest，跳过 GUI 测试。

### Git 重新初始化
1. 先备份当前 `.git` 到 `../OledVersionHostComputer.git.backup`。
2. 删除 `.git`。
3. `git init`，写 `.gitignore`。
4. `git add` 全部保留文件。
5. 单次 commit：`init: 250kW motor controller HMI`。
6. 不自动设置 remote。

---

## 8. 测试策略

### 8.1 协议层 pytest（`tests/test_motor_protocol.py`，CI 必跑）
- `test_can_id_constants`：6 个 ID 常量等值。
- `test_encode_speed_zero/positive/negative/clamp`：编码 0/1500/-1500/越界。
- `test_decode_status0_normal/faults/negative_rpm`：转速 1862/电压 524/电流 138；flags1=0b10000001 → 仅 `bus_sw_oc` 与 `pc_hw_oc` True；负转速补码。
- `test_decode_status1_normal`：Ia/Ib/T1/T2/flags。
- `test_dispatch_unknown_id`：未知 ID 不更新。
- `test_dispatch_status0_updates_timestamp`：last_rx_status0_ts 被刷新。
- `test_send_speed_writes_correct_id_and_payload`：mock CANDev → `(0, 0x0C800102, b'\x07\xD0')`。
- `test_send_query0_payload / query1_payload`。

### 8.2 配置层 pytest（`tests/test_config_manager.py`，CI 必跑）
- `test_load_creates_default_when_missing`
- `test_load_returns_user_values`
- `test_load_fills_missing_fields`
- `test_load_rejects_out_of_range`：越界字段退默认
- `test_load_rejects_bad_baud_rate`
- `test_load_rejects_bad_channel`
- `test_load_handles_corrupt_json`：返回默认且不覆写
- `test_load_handles_wrong_types`：整体默认

### 8.3 pytest-qt 集成（可选，CI 跳过）
- `test_widget_launches`
- `test_set_button_updates_setpoint`
- `test_stop_resets_setpoint_and_sends_twice`：fake_can.sent 末尾两条 `b'\x00\x00'`
- `test_start_uses_min_rpm`

### 8.4 手测清单（README "Manual Test"）
1. 插 USB-CAN、启动 exe。
2. 点"打开 CAN"→ CAN1 徽章绿。
3. 点 Start → 转速 → ~10 r/min。
4. 输 1500 + Set → 设定线 1500，实际线追上。
5. 点 Stop → 实际线回 0；抓包看到两个紧贴 `00 00`。
6. 拔 USB-CAN → 链路灰，按钮回 idle。
7. 改 `config.json` 心跳为 1000ms 重启 → 抓包心跳间隔变化。

### 不做
- 不模拟 ControlCAN.dll 硬件层（黑盒）。
- 不做性能压测。
- 不做主题切换的视觉回归。

---

## 9. 实施顺序提示（供 writing-plans 参考）

1. 备份 `.git`、清理删除文件。
2. 重写 `config_manager.py` + 测试。
3. 写 `motor_state.py` + `motor_protocol.py` + 测试。
4. 改造 `chart_widget.py` 为 `SpeedChart`。
5. 写 `motor_widget.py`（自上而下：顶部条 → 读数卡片 → 曲线 → 控制面板 → 故障网格）。
6. 改 `HDL_CAN.py` 接收波特率/通道参数。
7. 重写 `main.py` 为单页 shell。
8. 重写 `build.py / build.bat`、`requirements*.txt`、`.gitignore`、`README.md`、CI workflow。
9. 删 `.git`、`git init`、首次 commit。
10. 实物联调（手测清单）。
