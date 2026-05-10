# GB/T 27930-2015 充电桩模拟器 — C99 移植交接 Prompt

> 把这份文档喂给 AI 助手当作起手 prompt。包含全部经过**真实 BMS 验证**的协议细节、踩过的坑、以及偏离标准的实战取舍。Python 参考实现在本仓库 `charger/` 目录下，可对照阅读。

---

## 1. 任务目标

在 C99 平台（嵌入式 MCU 或 Linux 用户态）上重新实现一个 GB/T 27930-2015 直流充电桩模拟器，作为充电机一端，与真实 BMS 通信，**目标是骗 BMS 闭合主继电器开始充电**（即跑通 HANDSHAKE → RECOGNITION → PARAM_CONFIG → PRECHARGE → READY → CHARGING 全流程，并能干净地走 STOP 阶段让 BMS 释放继电器）。

**已在 Python 参考实现上充电成功**：实测 BMS 闭合继电器、DC+/DC- 出现 392V 母线电压；点中止后 BMS 干净释放继电器。

---

## 2. 硬件与电气

- **CAN 总线**：CAN 2.0B（29-bit ID），波特率 **250 kbps**
- **充电机源地址**：0x56；**BMS 源地址**：0xF4；**优先级**：6
- **辅助电源 A+/A-**：实测**不接也能通信和闭合继电器**（BMS 用主电池给自己的 CPU 供电）。接 A+/A- 后 BMS CPU 更稳定，BCS 周期不会有 1s 卡顿
- **真 BMS 实测参数**（参考用，非协议要求）：LiFePO4 / 280Ah / 384V 标称 / 438V 满电 / VIN: CN20215216418N100

---

## 3. J1939 链路层

### 29-bit CAN ID 编码

```
| Priority(3) | Reserved(1)=0 | DataPage(1)=0 | PF(8) | PS(8) | SourceAddr(8) |
```

- **PDU1**（PF < 0xF0）：PS = 目的地址。PGN 取值的低字节是 0（PGN 概念上是 PF<<8）
- **PDU2**（PF ≥ 0xF0）：PS = 组扩展。PGN = (PF<<8) | PS，目的地址隐含为 0xFF（广播）

GB/T 27930 大部分应用层消息都是 **PDU1**（PF 字节如 0x26、0x27、0x01、0x02、0x10、0x11、0x12 等都 < 0xF0），所以 PGN 的"标准形式"是 `0x00pf00`，发送时把目的地址塞到 PS 字段。

```c
// 编码示例
uint32_t encode_29bit_id(uint8_t prio, uint32_t pgn, uint8_t dst, uint8_t src) {
    uint32_t pf = (pgn >> 8) & 0xFF;
    uint32_t ps = (pf < 0xF0) ? dst : (pgn & 0xFF);
    return ((uint32_t)(prio & 0x7) << 26)
         | (pf << 16) | (ps << 8) | src;
}
```

### 关键 PGN 表（标准的 0x00pf00 形式，**必须用这个值**）

| 名称 | PGN | 方向 | 长度 | 周期 | §  |
|---|---|---|---|---|---|
| CHM | 0x002600 | 桩→车 | 3 | 250ms | §11.1.1 |
| BHM | 0x002700 | 车→桩 | 2 | 250ms | §11.1.2 |
| CRM | 0x000100 | 桩→车 | 8 | 250ms | §11.1.3 |
| BRM | 0x000200 | 车→桩 | 49 (TP) | 一次 | §11.1.4 |
| CTS | 0x000700 | 桩→车 | 7 | 500ms | §11.2.2 |
| CML | 0x000800 | 桩→车 | 8 | 500ms | §11.2.3 |
| BCP | 0x000600 | 车→桩 | 13 (TP) | 一次 | §11.2.1 |
| CRO | 0x000A00 | 桩→车 | 1 | 250ms | §11.2.5 |
| BRO | 0x000900 | 车→桩 | 1 | 250ms | §11.2.4 |
| BCL | 0x001000 | 车→桩 | 5 | 50ms | §11.3.1 |
| BCS | 0x001100 | 车→桩 | 9 (TP) | 250ms | §11.3.2 |
| CCS | 0x001200 | 桩→车 | 7 | 50ms | §11.3.3 |
| BSM | 0x001300 | 车→桩 | 7 | 250ms | §11.3.4 |
| BMV | 0x001400 | 车→桩 | 变长 (TP) | 1s | §11.3.5 |
| BMT | 0x001500 | 车→桩 | 变长 (TP) | 1s | §11.3.6 |
| BSP | 0x001600 | 车→桩 | 变长 (TP) | 1s | §11.3.7 |
| BST | 0x001900 | 车→桩 | 4 | 10ms | §11.3.8 |
| CST | 0x001A00 | 桩→车 | 4 | 10ms | §11.3.9 |
| BSD | 0x001C00 | 车→桩 | 7 | 250ms | §11.4.1 |
| CSD | 0x001D00 | 桩→车 | 8 | 250ms | §11.4.2 |
| BEM | 0x001E00 | 车→桩 | 4 | 一次 | §11.5.1 |
| CEM | 0x001F00 | 桩→车 | 4 | 一次 | §11.5.2 |

**TP 标识** = 长度 > 8 字节，必须走 J1939 传输协议。

---

## 4. J1939 传输协议（必须实现两个方向）

### 接收方向：必须支持 BAM 和 **CMDT** 两种

实测 **BMS 用 CMDT 发 BRM/BCP/BCS**（不是 BAM！）。早期实现只支持 BAM 时，所有大于 8 字节的消息都接收不到。

**CMDT 接收时序（充电机作为接收方）**：

```
BMS  → 桩  : TP.CM RTS    (ctrl=0x10, total_len, n_packets, max_per_cts, PGN_low3)
桩   → BMS : TP.CM CTS    (ctrl=0x11, n_packets, next_seq=1, FF FF, PGN_low3)
BMS  → 桩  : TP.DT × N    (seq=1..N, 每帧 8 字节 = 1 序号 + 7 数据)
桩   → BMS : TP.CM EOMACK (ctrl=0x13, total_len, n_packets, FF, PGN_low3)
```

**BAM 接收**（控制字 0x20）：广播，无握手，桩端只需收 N 帧 TP.DT 重组即可。

控制字常量：
```c
#define TP_CM_RTS      0x10
#define TP_CM_CTS      0x11
#define TP_CM_EOM_ACK  0x13
#define TP_CM_BAM      0x20
#define TP_CM_ABORT    0xFF
```

**TP 用的 PGN**：
- TP.CM = 0x00EC00（PDU1）
- TP.DT = 0x00EB00（PDU1）

### 发送方向：BAM 即可（充电机不需要主动发 CMDT）

BRM/BCP/BCS 都是车端发；桩端唯一可能 >8 字节的就是统计类消息（CSD 8 字节正好够，不需要 TP）。但实现 BAM 出口为日后扩展留路。

---

## 5. 状态机（**最关键也最易错的部分**）

### 5.0 总览图

```
                 +----- start() -----+
                 ↓                   |
    IDLE → HANDSHAKE → RECOGNITION → PARAM_CONFIG → PRECHARGE → READY → CHARGING
              ↑          ↑              ↑              ↑          ↑        ↑
              |          |              |              |          |        |
              +----------+--------------+--------------+----------+--------+
                                          BST → STOP / 看门狗 → ERROR

    STOP --8s--> IDLE          ERROR --reset()--> IDLE / start()--> HANDSHAKE
```

### 5.1 状态 × 事件决策矩阵（**穷举，必须每格都填**）

横轴 = 当前状态，纵轴 = 事件。`-` = 忽略；`→X` = 转移到状态 X；`*` = 见对应小节描述。

| 事件 \ 状态 | IDLE | HANDSHAKE | RECOGNITION | PARAM_CONFIG | PRECHARGE | READY | CHARGING | STOP | ERROR |
|---|---|---|---|---|---|---|---|---|---|
| start() | →HANDSHAKE | - | →HANDSHAKE¹ | →HANDSHAKE¹ | →HANDSHAKE¹ | →HANDSHAKE¹ | →HANDSHAKE¹ | →HANDSHAKE¹ | →HANDSHAKE¹ |
| abort() | - | →STOP | →STOP | →STOP | →STOP | →STOP | →STOP | - | - |
| reset() | - | - | - | - | - | - | - | - | →IDLE |
| pause() | * | * | * | * | * | * | * | * | * |
| resume() | * | * | * | * | * | * | * | * | * |
| RX BHM | - | →RECOGNITION | - | - | - | - | - | - | - |
| RX BRM | - | - | →PARAM_CONFIG² | - | - | - | - | - | - |
| RX BCP | - | - | - | →PRECHARGE | - | - | - | - | - |
| RX BRO(0xAA) | latch | latch | latch | latch | **latch**³ | →CHARGING | latch | - | - |
| RX BRO(0x00) | - | - | - | - | - | - | - | - | - |
| RX BCL | - | - | - | - | - | →CHARGING⁴ | record⁵ | - | - |
| RX BCS | - | - | - | - | - | - | record⁶ | - | - |
| RX BST | - | →STOP | →STOP | →STOP | →STOP | →STOP | →STOP | - | - |
| RX BSD | - | - | - | - | - | - | - | trigger CSD⁷ | - |
| RX 其他 | - | - | - | - | - | - | - | - | - |
| 5ms tick | - | * | * | * | * | * | * | * | - |

**脚注**：

¹ start() 从非 IDLE 状态调用：先 PSU 下电 + 清空 session + 重置 `pending_advance` 再进 HANDSHAKE。HANDSHAKE → HANDSHAKE 是 no-op（保护 250ms 节奏，不能重复刷新调度时间）。

² BRM 收到时：(a) 把 `crm_recognized` 置 true → 下一帧 CRM 第一字节翻 0xAA；(b) `next_crm_at = now`（立即发一次新值）；(c) 进 PARAM_CONFIG。

³ BRO(0xAA) 在任何状态都先**锁存** `bro_aa_seen = true`（包括 CHARGING 之后再到的也要锁，幂等）。**只有当前状态 == READY 时才立即触发转移**。

⁴ BCL 在 READY 状态：BMS 已经闭合主继电器，跳过 BRO 等待，直接 →CHARGING，并把这帧 BCL 重新喂给 CHARGING 的 on_frame 处理（递归一次，不会无限递归因为已 ≠ READY）。

⁵ CHARGING 收到 BCL：更新 `last_bcl_at = now`、`session.last_bcl = frame`，把 voltage/current clamp 到 [cml_min, cml_max] 后驱动 PSU。

⁶ CHARGING 收到 BCS：更新 `last_bcs_at = now`、`session.last_bcs = frame`，跑过流检测（连续 3 帧 > 110% × BCL.current_demand → STOP）。

⁷ STOP 收到 BSD（首次）：`bsd_seen = true`、`next_csd_at = now`，下一 tick 起开始 CSD 250ms 周期。

**`*` 含义见下面 5.2 各状态详细规格。**

---

### 5.2 各状态完整规格

> 严格按以下五段式实现：**入场 / 周期 tick / 输入事件 / 退出 / 不变量**。每个状态都要全部覆盖，不能省略任何一段。

#### IDLE

- **入场**：无（构造时的初始状态）
- **周期 tick**：**无任何周期发射**。tick 函数遇到 IDLE 直接 return
- **输入事件**：所有 RX 帧忽略（不响应 BHM/BCP/...）
- **退出**：仅 start()
- **不变量**：PSU.output_off 已被调用过；session 数据为空

#### HANDSHAKE

- **入场**：
  ```
  next_chm_at = now
  立即调用 emit_chm()  // 发第一帧 CHM，并设 next_chm_at = now + 250ms
  ```
- **周期 tick**：
  ```
  if (now >= next_chm_at) emit_chm()  // 内部自更新 next_chm_at
  if (now - state_entered_at > 5000ms) → ERROR("no BHM within 5s")
  ```
- **输入事件**：
  - BHM → 缓存 `session.bms_max_voltage_v = BHM.max_battery_voltage_v`，转 RECOGNITION
  - BST → 转 STOP（reason=BMS_REQUEST）
  - 其他 → 忽略
- **退出**：→RECOGNITION（收到 BHM）/ →ERROR（超时）/ →STOP（BST）
- **不变量**：CRM 调度未启用；CHM 250ms 节奏稳定

#### RECOGNITION

- **入场**：
  ```
  next_chm_at = INFINITY      // ⚠️ 必须停 CHM
  crm_recognized = false      // CRM 第一字节先发 0x00
  next_crm_at = now
  立即调用 emit_crm()
  ```
- **周期 tick**：
  ```
  if (now >= next_crm_at) emit_crm()
  if (now - state_entered_at > 5000ms) → ERROR("no BRM within 5s")
  ```
- **输入事件**：
  - BRM → 缓存 frame、`crm_recognized = true`、`next_crm_at = now`（让 CRM 立即翻 0xAA），转 PARAM_CONFIG
  - BRO(0xAA) → 仅锁存 `bro_aa_seen = true`，不转移
  - BST → 转 STOP
  - 其他 → 忽略
- **退出**：→PARAM_CONFIG / →ERROR / →STOP
- **不变量**：`next_chm_at == INFINITY`（CHM 不会再发）；CRM 持续 250ms 周期

#### PARAM_CONFIG

- **入场**：
  ```
  next_cml_at = now
  立即调用 emit_cml()
  next_cts_at = now           // ⚠️ 故意违反 §11.2.2，见踩坑#1
  立即调用 emit_cts()
  ```
- **周期 tick**：
  ```
  if (now >= next_crm_at) emit_crm()
  if (now >= next_cml_at) emit_cml()
  if (now >= next_cts_at) emit_cts()
  if (now - state_entered_at > 5000ms) → ERROR("no BCP within 5s")
  ```
- **输入事件**：
  - BCP → 缓存 frame、`next_cts_at = now`（保险再发一次），转 PRECHARGE
  - BRO(0xAA) → 仅锁存
  - BST → 转 STOP
  - 其他 → 忽略
- **退出**：→PRECHARGE / →ERROR / →STOP
- **不变量**：CRM/CML/CTS 三个调度都活跃

#### PRECHARGE

- **入场**：
  ```
  target = session.bcp.current_battery_voltage_v
  psu.set_voltage(target)
  psu.set_current_limit(precharge_current_limit_a)  // 默认 5A
  psu.output_on()
  precharge_stable_since = NULL
  next_cro_at = INFINITY      // CRO 在 READY 才开始
  ```
- **周期 tick**：
  ```
  if (now >= next_crm_at) emit_crm()
  if (now >= next_cml_at) emit_cml()
  if (now >= next_cts_at) emit_cts()
  // 预充稳定性检测：
  actual = psu.read_voltage()
  if (|actual - target| <= 10V) {
      if (precharge_stable_since == NULL) precharge_stable_since = now
      if (now - precharge_stable_since >= 500ms) {
          if (mode == AUTO) → READY
          else pending_advance = true
      }
  } else {
      precharge_stable_since = NULL  // 重置
  }
  if (now - state_entered_at > 10000ms) → ERROR("precharge timeout / unstable")
  ```
- **输入事件**：
  - BRO(0xAA) → **仅锁存**（关键！见踩坑#6）
  - BST → 转 STOP
  - 其他 → 忽略
- **退出**：→READY / →ERROR / →STOP
- **不变量**：PSU.is_output_on == true；目标电压已下发

#### READY

- **入场**：
  ```
  next_cro_at = now
  立即调用 emit_cro()  // 发 CRO(0xAA)
  // ⚠️ 关键逻辑：检查锁存位
  if (session.bro_aa_seen && mode == AUTO) {
      enter(CHARGING)        // 直接再进一层！不要等下一帧 BRO
      return                 // 不再做后续 READY 入场逻辑
  }
  ```
- **周期 tick**：
  ```
  if (now >= next_crm_at) emit_crm()
  if (now >= next_cml_at) emit_cml()
  if (now >= next_cts_at) emit_cts()
  if (now >= next_cro_at) emit_cro()
  if (now - state_entered_at > 5000ms) → ERROR("no BRO within 5s")
  ```
- **输入事件**：
  - BRO(0xAA) → 锁存 + 转 CHARGING
  - **BCL → 转 CHARGING + 把这帧 BCL 重新喂给 on_frame**（防御性，见脚注 ⁴）
  - BST → 转 STOP
  - 其他 → 忽略
- **退出**：→CHARGING / →ERROR / →STOP
- **不变量**：PSU 已在 BCP 目标电压上 ±10V

#### CHARGING

- **入场**：
  ```
  next_ccs_at = now
  last_bcl_at = now           // ⚠️ 必须设为 now，不是 0！否则看门狗立即跳
  last_bcs_at = now           // 同上
  charging_started_at = now   // CSD 算时长用
  ```
- **周期 tick**：
  ```
  if (now >= next_crm_at) emit_crm()
  if (now >= next_cml_at) emit_cml()
  if (now >= next_cts_at) emit_cts()
  if (now >= next_ccs_at) emit_ccs()  // CCS 内部读 PSU 实测值
  // 看门狗（注意 epsilon 防浮点累积误差，见 5.3）
  if (now - last_bcs_at > 2500ms + 0.5ms) → ERROR("no BCS for >2.5s")
  if (now - last_bcl_at > 2500ms + 0.5ms) → ERROR("no BCL for >2.5s")
  ```
- **输入事件**：
  - BCL → 更新 last_bcl_at + clamp + 驱动 PSU
  - BCS → 更新 last_bcs_at + 跑过流检测（buffered actions）
  - BRO(0xAA) → 仅锁存（已锁过则 no-op）
  - BST → 转 STOP（reason=BMS_REQUEST）
  - 其他 → 忽略
- **退出**：→STOP（BST）/ →ERROR（看门狗 / 过流）
- **不变量**：PSU.is_output_on == true；CRM/CML/CTS/CCS 四个调度都活跃

#### STOP

- **入场**：
  ```
  psu.output_off()
  stop_reason = (来源 BST 则 BMS_REQUEST，操作员则 OPERATOR，安全则 SAFETY)
  next_cst_at = now
  next_csd_at = INFINITY      // CSD 等 BSD 触发
  bsd_seen = false
  立即调用 emit_cst()         // 发第一帧 CST，并设 next_cst_at = now + 10ms
  ```
- **周期 tick**：
  ```
  if (now >= next_cst_at) emit_cst()      // 10ms 周期
  if (now >= next_csd_at) emit_csd()      // 250ms 周期，但 INFINITY 时永不触发
  if (now - state_entered_at > 8000ms) {
      // 自动回 IDLE，方便操作员开下一轮
      next_cst_at = INFINITY
      next_csd_at = INFINITY
      session = empty
      → IDLE
  }
  ```
- **输入事件**：
  - BSD → 首次到达：`bsd_seen = true; next_csd_at = now`（下一 tick 起 CSD 周期）；后续 BSD 忽略
  - BST → no-op（我们已经在 STOP，不需要再嵌一层）
  - 其他 → 忽略
- **退出**：→IDLE（8s 待机）
- **不变量**：PSU.is_output_on == false；CST 10ms 持续；CRM/CML/CTS/CCS/CRO **全部停止**

#### ERROR

- **入场**：
  ```
  psu.output_off()
  ```
- **周期 tick**：**无任何周期发射**，return
- **输入事件**：所有 RX 帧忽略
- **退出**：→IDLE（reset() ）/ →HANDSHAKE（start()）
- **不变量**：PSU.is_output_on == false；无周期帧

---

### 5.3 单 tick 内的执行顺序（**严格按这个顺序**）

```
sm_tick(now):
    1. 把 buffered_actions 取出（清空缓冲），赋给本 tick 的 actions 列表
    2. switch (state):
         case HANDSHAKE: actions += tick_handshake(now)
         case RECOGNITION: actions += [tick_periodic_crm, tick_timeout_check]
         case PARAM_CONFIG: actions += [tick_periodic_crm, tick_periodic_cml,
                                        tick_periodic_cts, tick_timeout_check]
         case PRECHARGE: actions += [tick_periodic_crm, tick_periodic_cml,
                                     tick_periodic_cts, tick_precharge]
         case READY: actions += [tick_periodic_crm, tick_periodic_cml,
                                 tick_periodic_cts, tick_periodic_cro,
                                 tick_timeout_check]
         case CHARGING: actions += [tick_periodic_crm, tick_periodic_cml,
                                    tick_periodic_cts, tick_charging]
         case STOP: actions += tick_stop(now)
         case IDLE / ERROR: nothing
    3. return actions
```

**周期发射的"是否到期"判断**：

```c
if ((int32_t)(now - next_at) >= 0) {       // ⚠️ 必须用有符号差防溢出
    emit();                                 // emit 内部更新 next_at = now + period
}
```

**浮点时间或 32-bit ms 都要警惕累积误差**。Python 实现里加了 `_WATCHDOG_EPS = 5e-4`（0.5ms）容忍。C99 用 ms 整数则不需要。

**`buffered_actions` 的存在意义**：on_frame 处理某些事件时（典型如 BCS 触发过流 → STOP），状态转移本身已经发生（self.state 被改写），但 STOP 入场产生的 SendFrame 等动作要延后到下一 tick 才被 dispatch。这避免在 on_frame 里直接调用 send_can。**C99 实现可以选择不用缓冲**，直接在 on_frame 里同步 send，但要小心可重入（emit 内部又触发 on_frame_complete）。

---

### 5.4 所有时间字段的初始化值（**容易漏，必查**）

构造状态机对象时：

| 字段 | 初值 | 说明 |
|---|---|---|
| `state` | IDLE | |
| `state_entered_at` | 0 | start() 时会被覆盖 |
| `mode` | AUTO | |
| `pending_advance` | false | |
| `next_chm_at` | 0 | start() 进 HANDSHAKE 时被设为 now |
| `next_crm_at` | **INFINITY** | RECOGNITION 入场才启用 |
| `next_ccs_at` | 0 | CHARGING 入场才用 |
| `next_cml_at` | 0 | PARAM_CONFIG 入场才启用 |
| `next_cts_at` | 0 | 同上 |
| `next_cro_at` | 0 | READY 入场才启用 |
| `next_cst_at` | **INFINITY** | STOP 入场才启用 |
| `next_csd_at` | **INFINITY** | STOP 中 BSD 触发才启用 |
| `crm_recognized` | false | |
| `bro_aa_seen` | false | session 字段，**reset on start()** |
| `bsd_seen` | false | |
| `last_bcl_at` | 0 | CHARGING 入场必须设为 now |
| `last_bcs_at` | 0 | 同上 |
| `charging_started_at` | 0 | CHARGING 入场设 |
| `precharge_stable_since` | NULL/-1 | PRECHARGE 入场设 NULL |
| `stop_reason` | OPERATOR (0x01) | enter(STOP) 时被覆盖 |

**初值 INFINITY 的意义**：表示"该周期帧调度未启用"。tick 时 `now >= INFINITY` 永远 false，不会误发。**写 0 是错的**——会立即触发首次发射。**写 -1 / UINT32_MAX 同样错**。C99 推荐 `#define SCHED_DISABLED  0xFFFFFFFFu` 并显式比较。

---

### 5.5 锁存 / Session 数据的生命周期

```
session_data = {
    bms_max_voltage_v,    // BHM 收到时填，→ CML clamp 用
    brm,                  // BRM 收到时填
    bcp,                  // BCP 收到时填，→ PRECHARGE 目标电压
    last_bcl,             // CHARGING 收到时滚动更新
    last_bcs,             // CHARGING 收到时滚动更新
    overcurrent_strikes,  // 过流连击计数
    bro_aa_seen,          // 任意状态锁存，跨状态有效
};
```

**清空时机**：
- start() 从非 IDLE 状态调用（"重新握手"）
- STOP → IDLE 自动回退（8s 待机后）
- reset() ERROR → IDLE

**注意**：HANDSHAKE → RECOGNITION → ... 正常流转期间 **不要** 清 session（否则 BHM/BRM 数据丢失）。只有"会话级重启"才清。

---

### 5.6 ⚠️ AI 实现状态机最容易犯的 12 个错误

**这一节是为 AI 准备的反模式清单。每写完一段状态机代码，对照检查一遍。**

#### 错误 1：在 CHARGING 入场时不更新 last_bcl_at / last_bcs_at

```c
// ❌ 错的
case STATE_CHARGING:
    sm.next_ccs_at = now;
    // ↑↑↑ 漏了 last_bcl_at / last_bcs_at，下一 tick 看门狗立即跳 ERROR

// ✅ 正确
case STATE_CHARGING:
    sm.next_ccs_at = now;
    sm.last_bcl_at = now;     // 必须！
    sm.last_bcs_at = now;     // 必须！
```

#### 错误 2：周期帧调度初值用 0 而不是 INFINITY

```c
// ❌ 错的
sm.next_cst_at = 0;
// 任何状态的 tick 里只要写了 `if (now >= next_cst_at) emit_cst()`
// 都会从一开始就乱发 CST

// ✅ 正确
sm.next_cst_at = SCHED_DISABLED;  // 仅 STOP 入场才启用
```

#### 错误 3：BRO(0xAA) 只在 READY 状态处理

```c
// ❌ 错的
case STATE_READY:
    if (frame == BRO && payload[0] == 0xAA) → CHARGING;
// 真 BMS 在 PRECHARGE 期间就发了 BRO(0xAA)，然后再也不发，永远卡 READY

// ✅ 正确
on_frame(name, frame):
    if (name == BRO && payload[0] == 0xAA) {
        session.bro_aa_seen = true;          // 任何状态先锁
        if (state == READY) → CHARGING;
    }
on_enter(READY):
    if (session.bro_aa_seen) → CHARGING;     // 入场再查一次
```

#### 错误 4：CHM 在 RECOGNITION 没停

```c
// ❌ 错的
case STATE_RECOGNITION:
    emit_if_due(&next_chm_at, now, 250, emit_chm);   // CHM 还在发！
    emit_if_due(&next_crm_at, now, 250, emit_crm);
// BMS 看到 CHM 不停，认为桩端识别异常，不前进

// ✅ 正确
on_enter(RECOGNITION):
    next_chm_at = SCHED_DISABLED;   // 显式停 CHM
case STATE_RECOGNITION:
    emit_if_due(&next_crm_at, now, 250, emit_crm);   // 只发 CRM
```

#### 错误 5：start() 不清 session 直接转 HANDSHAKE

```c
// ❌ 错的
sm_start():
    enter(HANDSHAKE);
// 第二次充电会带上一次的 bro_aa_seen=true，
// 还没握手就直接跳到 CHARGING

// ✅ 正确
sm_start():
    if (state == HANDSHAKE) return;   // no-op 保护节奏
    if (state != IDLE) {
        psu.output_off();
        memset(&session, 0, sizeof(session));
        pending_advance = false;
    }
    enter(HANDSHAKE);
```

#### 错误 6：BST 在 STOP 状态再次触发 STOP 入场

```c
// ❌ 错的
on_frame BST:
    psu.output_off();
    enter(STOP);            // 在 STOP 状态又调一次 enter(STOP)
// 重入会重置 next_cst_at，CST 节奏被打断

// ✅ 正确
on_frame BST:
    if (state == IDLE || state == ERROR) return;
    if (state == STOP) return;       // 已在 STOP，no-op
    psu.output_off();
    enter(STOP, reason=BMS_REQUEST);
```

#### 错误 7：on_frame 直接 send_can，不走缓冲

```c
// ⚠️ 注意但不一定错
on_frame BCS:
    update_last_bcs_at(now);
    if (overcurrent_detected) {
        emit_error(...);
        send_can(cst_frame);    // 在 RX 中断回调里发 CAN？
        enter(STOP);
    }
// 可重入风险：send_can 可能阻塞或触发 ISR 嵌套

// ✅ 推荐：用 buffered_actions 列表，统一在 sm_tick 末尾 dispatch
```

#### 错误 8：tick 内对状态变更后的状态再做老状态的逻辑

```c
// ❌ 错的
case STATE_CHARGING:
    actions += tick_periodic_ccs(now);   // 可能转 ERROR
    actions += tick_periodic_crm(now);   // 已经 ERROR 了还在发 CRM
    actions += tick_charging_watchdog(now);

// ✅ 正确
case STATE_CHARGING:
    actions += tick_periodic_crm(now);
    actions += tick_periodic_cml(now);
    actions += tick_periodic_cts(now);
    actions += tick_charging(now);       // 这一步可能转 ERROR，放最后
    // 或者每一步后检查 if (state != CHARGING) break;
```

#### 错误 9：watchdog 用 `>` 不用 `> + epsilon`（浮点累积误差）

```c
// ❌ 浮点版本可能误判
if (now - last_bcs_at > 2.5) trigger_error();
// now=2.500000001, last_bcs_at=0.0 → 触发；
// 操作员等了 50 个 50ms 没收到 BCS，期望刚好 2.5s 不触发

// ✅ 正确（浮点）
if (now - last_bcs_at > 2.5 + 0.0005) trigger_error();
// ✅ 整数 ms 不存在这个问题
if (now_ms - last_bcs_ms > 2500u) trigger_error();
```

#### 错误 10：周期发射后用 `now + period` 而不是 `next_at + period`

```c
// ⚠️ 看情况
emit_ccs(now):
    next_ccs_at = now + 50;      // 用本次实际触发时间
// vs.
emit_ccs(now):
    next_ccs_at += 50;           // 用上次预定时间

// 第一种：节奏会"漂移"——如果 tick 晚到 5ms，CCS 节奏就慢 5ms，长时间累积
// 第二种：节奏精确，但如果某次 tick 拖了 100ms，下一帧会立即补发追平
// 推荐用第一种 (now + period)，工业场景对节奏精确度没那么严
```

#### 错误 11：在 PRECHARGE/READY 期间没把 BRO(0xAA) 锁存

```c
// ❌ 错的
case STATE_PRECHARGE:
    actions += tick_periodic_crm/cml/cts;
    actions += tick_precharge_check;
on_frame BRO:
    return;     // 不在 READY 状态就忽略
// 真 BMS 在 PRECHARGE 末尾就发了 BRO(0xAA)，然后停发；READY 入场后再也等不到

// ✅ 正确：见错误 3
```

#### 错误 12：reset() / start() 不清 bro_aa_seen 锁存位

```c
// ❌ 错的
sm_reset():
    state = IDLE;
    // 没清 session.bro_aa_seen

// 第二次充电从 HANDSHAKE 一路走到 READY，
// 入场就检查锁存位 → 直接跳 CHARGING，CCS 满天飞但 BMS 还没准备好

// ✅ 正确：见错误 5
```

---

### 5.7 状态机自检 checklist（写完代码必跑）

把这份清单当作单元测试用例的纲要。每条都该有对应的 test。

- [ ] start() 从 IDLE → HANDSHAKE，立即发出第一帧 CHM
- [ ] start() 在 HANDSHAKE 是 no-op，CHM 节奏不被打断
- [ ] start() 从 ERROR/STOP/CHARGING 回 HANDSHAKE，session 被清空
- [ ] HANDSHAKE 5s 没收到 BHM → ERROR
- [ ] 收到 BHM → RECOGNITION，下一 tick 发 CRM(0x00)
- [ ] RECOGNITION 期间 next_chm_at == INFINITY，不再发 CHM
- [ ] CRM 第一字节在收到 BRM 之前是 0x00，之后翻 0xAA
- [ ] CRM 250ms 周期稳定
- [ ] RECOGNITION 5s 没收到 BRM → ERROR
- [ ] 收到 BRM → PARAM_CONFIG，立即发 CML 和 CTS
- [ ] PARAM_CONFIG 期间 CRM/CML/CTS 三调度并行
- [ ] CML.max_voltage 不能超 BHM.max_battery_voltage
- [ ] PARAM_CONFIG 5s 没收到 BCP → ERROR
- [ ] 收到 BCP → PRECHARGE，PSU.set_voltage(BCP.current_battery_voltage_v) + output_on
- [ ] PRECHARGE 期间 BRO(0xAA) 只锁存不转移
- [ ] PRECHARGE 电压稳定 ±10V 持续 500ms → READY
- [ ] PRECHARGE 10s 不稳定 → ERROR
- [ ] READY 入场立即发 CRO(0xAA)
- [ ] READY 入场如果 bro_aa_seen 已锁存 → 立即转 CHARGING
- [ ] READY 收到 BCL（即使没 BRO）→ 转 CHARGING + 重新处理这帧 BCL
- [ ] READY 5s 没收到 BRO → ERROR
- [ ] CHARGING 入场把 last_bcl_at / last_bcs_at 都设为 now
- [ ] CHARGING 入场立即发 CCS
- [ ] CCS 50ms 周期稳定
- [ ] BCS 间隔 1s（标准之内）不触发看门狗
- [ ] BCS 间隔 2.6s 触发看门狗 → ERROR
- [ ] BCL 间隔 2.6s 触发看门狗 → ERROR
- [ ] BCS 连续 3 帧 > 110% × BCL.current_demand → STOP（safety）
- [ ] 单帧过流不触发 STOP
- [ ] 收到 BST → STOP（reason = BMS_REQUEST）
- [ ] abort() 在 CHARGING → STOP（reason = OPERATOR）
- [ ] STOP 入场后 100ms 内发出 ≥9 帧 CST（10ms 周期）
- [ ] STOP 收到 BSD → 触发 CSD 250ms 周期
- [ ] STOP 第二帧 BSD 不重复触发
- [ ] STOP 8s 后自动 → IDLE，session 清空
- [ ] STOP 期间 BST 是 no-op，CST 节奏不被打断
- [ ] ERROR reset() → IDLE，session 清空
- [ ] ERROR start() → HANDSHAKE
- [ ] PSU.is_output_on() 在 STOP/ERROR/IDLE 都 == false
- [ ] PSU.is_output_on() 在 PRECHARGE/READY/CHARGING 都 == true

---

## 6. 实战踩坑表（**比标准更重要**——这些都是被真 BMS 坑出来的）

### 踩坑#1：CTS 必须在 BCP **之前**发

§11.2.2 字面意思是"收到 BCP 后开始发 CTS"。**真 BMS 反过来**：不收到 CTS 不发 BCP，死锁。

**对策**：`_enter(PARAM_CONFIG)` 立即发一帧 CTS，并启动 500ms 周期。

### 踩坑#2：CHM 在 RECOGNITION 必须停发

§11.1.3 明确："CRM 开始后 CHM 停止"。如果继续发 CHM，BMS 不前进。

**对策**：`_enter(RECOGNITION)` 把 CHM 调度时间设为 +∞。

### 踩坑#3：CRM 必须先发 0x00 再发 0xAA

§11.1.3 + §11.1.4：

- BHM 收到后立即开始发 CRM，**第一字节 = 0x00**（识别未完成）
- 收到 BRM 后，CRM 第一字节切到 **0xAA**（识别完成）
- BMS 看到 0xAA 后停发 BRM，前进到 PARAM_CONFIG

如果上来就发 0xAA，BMS 不发 BRM 就直接进 BCP；如果一直发 0x00，BMS 不前进。

### 踩坑#4：CTS BCD 编码年份**高位先**

§11.2.2 表 13 例子："byte6—20H byte7—19H" 表示年 2019。**bytes 6-7 是 (CC, YY) 不是 (YY, CC)**。

```c
// 正确写法（年=2026）
data[5] = 0x20;  // CC = 世纪
data[6] = 0x26;  // YY = 年份末两位
```

写反会被 BMS 解读为 2620 年并悄悄拒绝（不报错，但拒绝前进）。

### 踩坑#5：CRM 可选字段必须填 0xFF

§8.7：未使用的字段填 PAD = 0xFF。CRM 的 region_code（bytes 5-7）是可选项，**必须填 FF FF FF**，不能填 0。填 0 BMS 可能拒绝。

### 踩坑#6：BRO(0xAA) 在 PRECHARGE 期间就到了，必须锁存

实测 BMS 在我们 PRECHARGE 还没结束时就发 BRO(0xAA)，然后**看到 CRO 后就停发 BRO**。如果状态机只在 READY 状态里收 BRO，永远等不到，死锁。

**对策**：
```c
// 任何状态收到 BRO(0xAA) 都置位
if (frame == BRO && payload[0] == 0xAA) {
    session.bro_aa_seen = true;
}
// READY 入场时检查锁存位，若已置位直接进 CHARGING
if (state == READY && session.bro_aa_seen) {
    enter(CHARGING);
}
```

防御性补一条：READY 状态收到 **BCL** 也直接进 CHARGING（BMS 已经闭合继电器了，跟它走）。

### 踩坑#7：BCS/BCL 看门狗 1s 太严

§11.3.1 / §11.3.2 标准说"超过 1s 未收到即为超时错误"。**真 BMS 偶尔会卡 ~1s**（实测 frame_log_20260510_144927.txt 有 1031ms BCS 间隔）。1s 看门狗会误杀。

**对策**：`TIMEOUT_BCS_S = TIMEOUT_BCL_S = 2.5s`（BCS 10 倍冗余、BCL 50 倍冗余）。

### 踩坑#8：CST 单帧不顶用，必须 10ms 狂发

§11.3.9 明确说 CST **10ms 周期**。早期实现进 STOP 只发一帧就完事，BMS 把它当噪声丢，**主继电器不开**（实测 DC+/DC- 持续 392V 不掉）。

**对策**：进 STOP 后 CST 10ms 周期连续发，直到 STOP_LINGER（8s）超时回 IDLE，或操作员明确退出。

### 踩坑#9：CHM 版本必须 V1.1

§11.1.1：CHM 三字节固定为 `01 01 00`（V1.1）。某些 BMS 看到 V1.0 拒绝识别。

### 踩坑#10：BCL.current_demand 偏移 -400

BCL bytes 2-3 是 current_demand，物理值 = raw × 0.1 + (-400)。**真 BMS 在协议未充电时常发 raw=3500（即 -50A）**，理论上超出标准范围 0-1000A，但桩端要能容忍——实现时把 demand clamp 到 [cml_min, cml_max] 再驱动 PSU。

### 踩坑#11：BCS 走 CMDT 不走 BAM

BCS 9 字节 > 8，必须走传输协议。实测 BMS 用 **CMDT**（控制字 0x10），不是 BAM（0x20）。所以传输协议**必须实现 CMDT 接收方**。

---

## 7. 关键消息字节布局

> 全部 little-endian。物理值公式：`physical = raw × scale + bias`。未使用字节填 0xFF。

### CHM（3 字节，V1.1 固定）
```
[0]=0x01  [1]=0x01  [2]=0x00
```

### CRM（8 字节）
```
[0] recognition  : 0x00 未识别 / 0xAA 已识别
[1-4] charger_sn : 充电机编号（自填，必须项）
[5-7] region_code: 0xFF 0xFF 0xFF（可选项）
```

### CTS（7 字节，全部 BCD）
```
[0] second  [1] minute  [2] hour  [3] day  [4] month
[5] CC (世纪 BCD)  [6] YY (年末两位 BCD)
```

### CML（8 字节）
```
[0-1] max_voltage_v   : raw × 0.1, 0-1000V
[2-3] min_voltage_v   : raw × 0.1
[4-5] max_current_a   : raw × 0.1 + (-400)
[6-7] min_current_a   : raw × 0.1 + (-400)
```

### CRO/BRO（1 字节，pad 到 8）
```
[0] = 0x00 未就绪 / 0xAA 就绪
```

### BCP（13 字节，via TP）
```
[0-1] max_cell_voltage_v     : raw × 0.01
[2]   max_charge_current_a   : raw  (0-255A)
[3-4] max_energy_kwh         : raw × 0.1
[5-6] max_total_voltage_v    : raw × 0.1
[7]   max_temperature_c      : raw + (-50)
[8-9] soc                    : raw × 0.1   (% × 10)
[10-11] current_battery_voltage_v : raw × 0.1
[12]  reserved
```

### BCL（5 字节）
```
[0-1] voltage_demand_v : raw × 0.1
[2-3] current_demand_a : raw × 0.1 + (-400)
[4]   charge_mode      : 0x01 CV / 0x02 CC
```

### BCS（9 字节，via TP）
```
[0-1] voltage_v        : raw × 0.1
[2-3] current_a        : raw × 0.1 + (-400)
[4-5] packed           : SPN3077 — bits 0..11 = max_cell_v × 0.01
                                    bits 12..15 = pack_no (0..15)
[6]   soc              : 0..100 %
[7-8] remaining_min    : raw 直接是分钟
```

### CCS（7 字节）
```
[0-1] voltage_v         : raw × 0.1
[2-3] current_a         : raw × 0.1 + (-400)
[4-5] charge_time_min   : raw 直接是分钟
[6]   charge_allow_bits : SPN3929
                          bits 0-1 : 00=允许 01=请求停止 10=未知
                          bits 2-3 : 00=正常 01=请求暂停
                          bits 4-7 : 1（保留）
                          典型值 = 0xFC（允许充电、不暂停）
```

### BST/CST（4 字节）
```
[0]   reason_bits  : 中止原因（位字段）
[1-2] fault_bits   : 故障位字段
[3]   error_bits   : 错误位字段
```

CST.reason_bits 桩侧可用值（自定义，BMS 一般忽略）：
- 0x00 = 接收 BST 后被动停止
- 0x01 = 操作员主动中止
- 0x02 = 安全规则触发（过流等）

### BSD（7 字节，车→桩 STOP 阶段）
```
[0]   stop_soc        : %
[1-2] min_cell_v      : raw × 0.01
[3-4] max_cell_v      : raw × 0.01
[5]   min_temp_c      : raw + (-50)
[6]   max_temp_c      : raw + (-50)
```

### CSD（8 字节）
```
[0-1] charge_time_min : 分钟
[2-3] output_energy_kwh : raw × 0.1
[4-7] charger_sn      : 充电机编号
```

---

## 8. 推荐 C99 架构

```
+-------------------------------+
|  main.c (5ms 主循环)          |  ← 单线程主循环或 RTOS task
+---------------+---------------+
                |
        +-------+-------+-------+
        |       |       |       |
    can_drv  j1939_tp  sm    psu_drv
       ↓        ↓      ↓        ↓
    硬件驱动  传输层  状态机  电源驱动
```

### 主循环骨架

```c
void main_tick_5ms(uint32_t now_ms) {
    // 1. 读 CAN RX
    can_frame_t frame;
    while (can_recv(&frame)) {
        j1939_on_can_rx(&frame, now_ms);
    }
    // 2. J1939 传输层 tick（处理重组超时、BAM 发送泵）
    j1939_tick(now_ms);
    // 3. 状态机 tick（周期帧发射、看门狗）
    sm_tick(now_ms);
}

void j1939_on_pgn_complete(uint32_t pgn, uint8_t src,
                            const uint8_t* payload, uint8_t len) {
    frame_decoded_t f;
    if (frame_decode(pgn, payload, len, &f) == 0) {
        sm_on_frame(&f);
    }
}
```

### 状态机核心数据

```c
typedef enum {
    STATE_IDLE = 0,
    STATE_HANDSHAKE,
    STATE_RECOGNITION,
    STATE_PARAM_CONFIG,
    STATE_PRECHARGE,
    STATE_READY,
    STATE_CHARGING,
    STATE_STOP,
    STATE_ERROR,
} sm_state_t;

typedef struct {
    sm_state_t state;
    uint32_t state_entered_ms;

    // 周期帧的下次到期时间
    uint32_t next_chm_ms;
    uint32_t next_crm_ms;
    uint32_t next_ccs_ms;
    uint32_t next_cml_ms;
    uint32_t next_cts_ms;
    uint32_t next_cro_ms;
    uint32_t next_cst_ms;
    uint32_t next_csd_ms;

    // 看门狗时间戳
    uint32_t last_bcl_ms;
    uint32_t last_bcs_ms;

    // 会话锁存位
    bool crm_recognized;       // BRM 收到后翻 0x00 → 0xAA
    bool bro_aa_seen;          // 任何状态锁存
    bool bsd_seen;             // STOP 阶段锁存

    // 缓存的车端参数
    float bms_max_voltage_v;
    float precharge_target_v;
    float bcl_voltage_demand_v;
    float bcl_current_demand_a;

    // PSU 控制
    float psu_setpoint_v;
    float psu_current_limit_a;
    bool  psu_on;
} charger_sm_t;
```

### 周期帧调度模式

```c
static void emit_if_due(uint32_t* next_at, uint32_t now,
                         uint32_t period_ms, void (*emit)(void)) {
    if ((int32_t)(now - *next_at) >= 0) {
        emit();
        *next_at = now + period_ms;
    }
}

void sm_tick(uint32_t now) {
    switch (sm.state) {
        case STATE_HANDSHAKE:
            emit_if_due(&sm.next_chm_ms, now, 250, emit_chm);
            if (now - sm.state_entered_ms > 5000) goto_error("BHM timeout");
            break;
        case STATE_CHARGING:
            emit_if_due(&sm.next_crm_ms, now, 250, emit_crm);
            emit_if_due(&sm.next_cml_ms, now, 500, emit_cml);
            emit_if_due(&sm.next_cts_ms, now, 500, emit_cts);
            emit_if_due(&sm.next_ccs_ms, now,  50, emit_ccs);
            if (now - sm.last_bcs_ms > 2500) goto_error("BCS timeout");
            if (now - sm.last_bcl_ms > 2500) goto_error("BCL timeout");
            break;
        case STATE_STOP:
            emit_if_due(&sm.next_cst_ms, now, 10, emit_cst);
            if (sm.bsd_seen) {
                emit_if_due(&sm.next_csd_ms, now, 250, emit_csd);
            }
            if (now - sm.state_entered_ms > 8000) sm_enter(STATE_IDLE);
            break;
        // ...
    }
}
```

### J1939 传输层 — CMDT 接收最小骨架

```c
typedef struct {
    uint32_t pgn;
    uint16_t total_len;
    uint8_t  n_packets;
    uint8_t  expected_seq;
    uint8_t  peer_addr;
    uint8_t  buf[1785];
    uint16_t buf_len;
    uint32_t deadline_ms;
    bool     is_cmdt;
} tp_rx_session_t;

void on_tp_cm(uint32_t cid, const uint8_t* d) {
    uint8_t src = cid & 0xFF;
    uint8_t ctrl = d[0];
    if (ctrl == TP_CM_RTS || ctrl == TP_CM_BAM) {
        tp_rx_session_t* s = &rx_state[src];
        s->total_len = d[1] | (d[2] << 8);
        s->n_packets = d[3];
        s->pgn = d[5] | (d[6] << 8) | (d[7] << 16);
        s->expected_seq = 1;
        s->buf_len = 0;
        s->is_cmdt = (ctrl == TP_CM_RTS);
        s->peer_addr = src;
        s->deadline_ms = now_ms + 750;
        if (s->is_cmdt) {
            send_tp_cm(src, TP_CM_CTS, s->n_packets, 1, 0xFF, 0xFF, s->pgn);
        }
    }
}

void on_tp_dt(uint32_t cid, const uint8_t* d) {
    uint8_t src = cid & 0xFF;
    tp_rx_session_t* s = &rx_state[src];
    if (d[0] != s->expected_seq) { /* abort + drop */ return; }
    memcpy(s->buf + s->buf_len, d + 1, 7);
    s->buf_len += 7;
    s->expected_seq++;
    s->deadline_ms = now_ms + 750;
    if (d[0] == s->n_packets) {
        if (s->is_cmdt) {
            send_tp_cm(src, TP_CM_EOM_ACK, ...);
        }
        j1939_on_pgn_complete(s->pgn, src, s->buf, s->total_len);
        s->total_len = 0;  // mark free
    }
}
```

---

## 9. 测试策略

Python 实现里 122 个 pytest 用例覆盖：

1. **协议编解码** (`test_protocol_codec.py`)：每个消息的 to_bytes/from_bytes 往返、字节布局、BCD/packed-bit 字段
2. **状态机各阶段** (`test_state_handshake.py` / `test_state_recognition_param.py` / `test_state_precharge_ready.py` / `test_state_charging.py` / `test_state_stop_operator.py`)：状态转移、周期帧节奏、超时、操作员命令
3. **J1939 传输** (`test_j1939_transport.py`)：BAM 发送/接收、CMDT 接收、超时、序号错乱
4. **CAN ID 编解码** (`test_can_bus.py`)：PDU1/PDU2 区分、源/目的字段位置

C99 移植时建议把同样的测试用例翻译成 Unity / Ceedling 框架，**特别是协议编解码层**（纯函数，最容易测）。

---

## 10. 已知遗留 / 未实现

- **真 PSU 驱动**：当前是 MockPowerSupply（线性爬坡 + 限流的纯软件模型）。C99 版需要对接真实可控直流电源（CAN/RS485/Modbus）
- **辅助电源 A+/A- 控制**：标准要求充电机能控制低压辅助电源开关，目前没实现
- **电子锁/绝缘检测**：GB/T 18487.1-2023 配套要求，本工程未涉及
- **充电统计**：Python 版 CSD 的 output_energy_kwh 写死 0（mock PSU 没有积分）。C99 版需要从真 PSU 读累计电量

---

## 11. 参考资料

- 标准全文：`doc/full.md`（GB/T 27930-2015 完整中文文本）
- Python 参考实现：`charger/state_machine.py` / `charger/protocol.py` / `charger/j1939_transport.py`
- 实测日志：`logs/frame_log_20260510_*.txt`（成功跑通的真实 BMS 通信记录，每帧带物理时间戳和原始字节）

---

## 12. 给 AI 助手的工作建议

1. **先把协议编解码层（无状态纯函数）实现完整**，配单元测试。这一层错了后面全错。
2. **状态机用查表/switch 的简单形式**，不要上面向对象层级。每个状态的"入场动作 / 周期帧 / 退出条件"列清楚。
3. **J1939 传输层先实现接收（CMDT + BAM），发送只做 BAM**，不要做 CMDT 发送。
4. **每加一个状态/消息，先抓一段实物日志对照**——本仓库 `logs/` 下有可用的真实数据。
5. **不要相信"标准这么写"就照做**，先看本文档第 6 节"实战踩坑表"。被坑过的地方都列出来了。
6. **超时阈值统一查本文档**，不要用标准里写的"1s"——那是绝对底线，实战要给 2.5x 余量。
