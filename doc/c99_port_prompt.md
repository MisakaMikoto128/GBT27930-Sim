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

#### 错误 13：用一堆 bool 标志位代替 enum 表示状态

```c
// ❌ 错的（AI 经常这么写，因为读起来"清晰"）
bool waiting_for_bhm;
bool handshake_done;
bool charging_started;
bool aborted;
// → 可能出现 (handshake_done && aborted && !charging_started) 这种
// 矩阵里没定义的非法组合，行为完全不可预测

// ✅ 正确：单一枚举字段
typedef enum { S_IDLE, S_HANDSHAKE, S_RECOGNITION, ... } sm_state_t;
sm_state_t state;
// 任何时刻只能在一个状态。所有"组合"都被穷举到 §5.1 矩阵里
```

#### 错误 14：状态切换时不取消还在跑的定时器

```c
// ❌ 错的
on_enter(PRECHARGE):
    schedule_timeout(10000, &precharge_timeout_handler);
on_event_BCP_in_some_other_state:
    enter(PRECHARGE);
    // 上一次 PRECHARGE 入场启动的 timeout 没取消，10s 后会乱触发

// ✅ 正确（用单调时间戳，不依赖外部定时器）
on_enter(any_state):
    state_entered_at = now;
on_tick:
    if (state == PRECHARGE && (now - state_entered_at) > 10000) → ERROR;
// 状态一变，超时窗口自动失效（state_entered_at 被覆盖）
```

#### 错误 15：先跑 entry action 再赋值 state 字段

```c
// ❌ 错的
sm_enter(NEW):
    on_enter_actions(NEW);    // 这里面如果调用 emit_log("now in state %d", state)
    state = NEW;              // log 打出来还是老 state，调试时极度迷惑

// ✅ 正确
sm_enter(NEW):
    sm_state_t old = state;
    state = NEW;              // 先赋值
    state_entered_at = now;
    on_enter_actions(old, NEW);   // 再跑 entry，里面读 state 都是新的
```

#### 错误 16：transition 表用 if/else if 链但漏掉 final else

```c
// ❌ 错的
if      (event == BHM)   → RECOGNITION;
else if (event == BST)   → STOP;
// 收到一个意外帧（例如 PRECHARGE 阶段收到 BCS）静默吞掉，
// 出 bug 时根本不知道有这么一帧来过

// ✅ 正确
if      (event == BHM)   → RECOGNITION;
else if (event == BST)   → STOP;
else {
    // 显式 default 分支：要么 log + 忽略，要么 log + 进 ERROR
    log_warn("unexpected %s in state %s", evt_name(event), state_name(state));
}
```

#### 错误 17：不定义同时触发的 transition 优先级

```c
// ❌ 模糊：如果 watchdog timeout 和 RX BST 在同一 tick 内发生，谁赢？
case STATE_CHARGING:
    if (now - last_bcs_at > 2500) → ERROR;
    if (rx_bst_pending) → STOP;
// 行为依赖代码顺序——重构后可能反转，引发偶发故障

// ✅ 正确：在文档里明确优先级，代码顺序固定
// 优先级（高到低）：操作员命令 > 收到 BST > 看门狗超时 > 周期发射
case STATE_CHARGING:
    if (operator_abort) → STOP(reason=OPERATOR);    // 1
    if (rx_bst_pending) → STOP(reason=BMS_REQUEST); // 2
    if (now - last_bcs_at > 2500) → ERROR;           // 3
    /* periodic emissions */                          // 4
```

#### 错误 18：没有显式的 ERROR 超状态 / 错误恢复路径

AI 实现状态机的通病：只画"幸福路径"（正常流程），不画错误状态及其退出路径。
所有失败都 `printf("error\n"); exit(1);` 或 `return -1;` 一了之。

```c
// ❌ 错的
case STATE_HANDSHAKE:
    if (timeout) {
        printf("BHM timeout\n");
        return -1;       // 谁来收？UI 怎么知道？怎么重试？
    }

// ✅ 正确：明确的 ERROR 状态 + 操作员可触发的 reset()/start()
case STATE_HANDSHAKE:
    if (timeout) {
        emit_error("timeout", "no BHM within 5s");   // 通知 UI
        enter(STATE_ERROR);                            // 进 sink 状态
    }
case STATE_ERROR:
    /* tick 不发任何帧，等待操作员 reset() 或 start() */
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

## 6. C99 / 嵌入式陷阱（AI 写嵌入式 C 时反复犯的错）

> 这些是从 AI 实际产物里反复出现的硬伤，不是 PC 应用的常见问题。MCU 上后果严重——硬错、内存损坏、看不到 log。

### 6.1 `__attribute__((packed))` 在 ARM Cortex-M0/M3 上的隐藏代价

```c
// ❌ 看似省事
typedef struct __attribute__((packed)) {
    uint8_t  pgn_lo;
    uint16_t pgn_hi;       // 偏移 1，未对齐
    uint8_t  src;
} can_id_t;
// 在 M0/M3 上访问 pgn_hi 触发硬错（unaligned access not supported）
// 在 M4/M7 上变成 7 条指令的逐字节访问，CCS 50ms 节奏吃不消

// ✅ 推荐：wire bytes 用 uint8_t[]，不用 packed struct
uint8_t can_data[8];
uint16_t pgn_hi = (uint16_t)can_data[1] | ((uint16_t)can_data[2] << 8);
```

**绝对不要做**：`uint16_t* p = (uint16_t*)&packed_struct.field; uint16_t v = *p;` —— 取 packed 字段的地址等于自己挖坑，下游函数解引用必硬错。

### 6.2 位域（bit-field）跨编译器布局不同

```c
// ❌ 不可移植
struct ccs_status {
    uint8_t charge_allow : 2;
    uint8_t pause_req    : 2;
    uint8_t reserved     : 4;
};
// GCC/IAR/Keil 三家分配方向不一样；同一编译器在 LE/BE 上也不同
// 同样的二进制流不同环境解出来不一样

// ✅ 显式位移 + 掩码
uint8_t byte = data[6];
uint8_t charge_allow = (byte >> 0) & 0x03;
uint8_t pause_req    = (byte >> 2) & 0x03;
```

CERT C 标准 EXP11-C 明确禁止用位域做线协议字段。

### 6.3 `int` 宽度假设 32 位

```c
// ❌ C99 只保证 int >= 16
int crc;
int payload_len;
for (int i = 0; i < 65536; i++) ...   // 16-bit MCU 上 i 永远 < 32768

// ✅ 协议边界一律用 stdint
uint16_t crc;
uint16_t payload_len;
for (uint32_t i = 0; i < 65536u; i++) ...
```

### 6.4 隐式整型提升把无符号"拐"成有符号

```c
// ❌
uint16_t v = 0xFFFF;
if (v * v > 0) ...              // v 提升到 int，乘法 signed 溢出 (UB)
                                 // 优化器可能直接删掉这个分支

// ✅
if ((uint32_t)v * (uint32_t)v > 0u) ...
```

### 6.5 enum 当存储类型用，宽度未定

```c
// ❌
typedef enum { S_IDLE, S_HANDSHAKE, ... } sm_state_t;
struct ctx { sm_state_t state; };       // 占几字节？编译器说了算
fwrite(&ctx.state, sizeof(ctx.state), 1, fp);   // 跨平台读出来错位

// ✅
typedef uint8_t sm_state_t;
#define S_IDLE       0u
#define S_HANDSHAKE  1u
// 或 GCC 扩展：typedef enum __attribute__((packed)) { ... } sm_state_t;
```

### 6.6 DMA buffer 在栈上 / 没考虑 D-cache

```c
// ❌ M7 + D-cache 上的经典灾难
void rx_can_blocking(void) {
    uint8_t buf[64];                              // 栈上，未对齐缓存行
    HAL_CAN_Receive_DMA(&hcan, buf, 64);          // DMA 写到 buf
    // CPU 读到 D-cache 里的旧值，buf 里看不到 DMA 的新数据
    process(buf);
}                                                  // 函数返回，DMA 还在写

// ✅
__attribute__((section(".dma_buffer"), aligned(32)))
static uint8_t can_rx_buf[64];                    // 全局 + 缓存对齐 + 非缓存区
HAL_CAN_Receive_DMA(&hcan, can_rx_buf, 64);
SCB_InvalidateDCache_by_Addr(can_rx_buf, 64);     // 必须 invalidate
process(can_rx_buf);
```

### 6.7 `volatile` 用错或漏用

```c
// ❌ 漏 volatile：编译器把循环里的读"提到"循环外
bool data_ready = false;
void isr(void) { data_ready = true; }
void wait(void) {
    while (!data_ready) {}                        // -O2 下死循环
}

// ❌ 滥用 volatile：以为它能保证多字节原子性
volatile uint32_t counter;                        // 32-bit MCU OK，16-bit MCU 撕裂

// ✅
volatile bool data_ready;
while (!data_ready) {}                            // 强制每次重读

// 多字节同步用临界区
__disable_irq();
uint32_t snapshot = counter;
__enable_irq();
```

### 6.8 `memcpy(p, q, sizeof(p))` —— `p` 是指针

```c
// ❌
void copy_frame(uint8_t* dst, const uint8_t* src) {
    memcpy(dst, src, sizeof(dst));                // sizeof(dst)=4 (指针大小)，不是 8！
}

// ✅
memcpy(dst, src, 8);                              // 写死或传 len
```

### 6.9 VLA / 递归 / 大栈数组

```c
// ❌ C99 VLA 在 ISR 或深调用里 = 栈溢出隐患
void parse(uint16_t len) {
    uint8_t buf[len];                             // 栈上分配未知大小
    ...
}

// ❌ 递归：MCU 没 MMU，栈撞堆区静默损坏
int parse_tree(node_t* n) {
    if (n->left) parse_tree(n->left);
    ...
}

// ✅
#define MAX_PAYLOAD 1785u
static uint8_t parse_buf[MAX_PAYLOAD];
void parse(uint16_t len) {
    if (len > MAX_PAYLOAD) return;
    ...
}
```

### 6.10 静态 vs 动态分配

```c
// ❌ malloc 在 MCU 上是慢性自杀
char* buf = malloc(1024);
// 碎片化、heap 耗尽、未释放路径...

// ✅ 全部静态 + 编译期大小已知
static uint8_t tx_buf[256];
static uint8_t rx_buf[256];
static charger_sm_t sm;
static j1939_tp_t tp;
```

---

## 7. 二进制协议编解码陷阱（AI 写 codec 时的反复错误）

### 7.1 假设字节序 = host

```c
// ❌ 三连击：strict aliasing UB + host endianness + 未对齐
uint16_t pgn = *(uint16_t*)&buf[2];

// ✅ 显式按字节拼装
uint16_t pgn = (uint16_t)buf[2] | ((uint16_t)buf[3] << 8);
```

J1939 wire 一律 little-endian（GB/T 27930 同），但 host 不一定。**永远显式**。

### 7.2 移位前不强转 → 符号扩展 / 溢出 UB

```c
// ❌
uint32_t v = (buf[0] << 24) | (buf[1] << 16) | (buf[2] << 8) | buf[3];
// buf[0] << 24：buf[0] 提升到 int (32-bit)，左移 24 位
// 如果 buf[0] & 0x80，结果是 signed int 溢出 (UB)

// ✅ 每个字节都先转 uint32_t
uint32_t v = ((uint32_t)buf[0] << 24)
           | ((uint32_t)buf[1] << 16)
           | ((uint32_t)buf[2] << 8)
           |  (uint32_t)buf[3];
```

### 7.3 长度字段没界检直接用

```c
// ❌
memcpy(dst, src + 4, src[3]);                    // src[3] 是 0xFF？

// ✅
uint8_t len = src[3];
if (len > MAX_PAYLOAD || len > remaining) return -1;
memcpy(dst, src + 4, len);
```

J1939 TP.CM 的 total_len 是车端发的，恶意/异常可能填 65535，必须卡上限。

### 7.4 raw 整数先标定再范围检查

```c
// ❌ float 早算丢精度
float voltage = raw * 0.1f - 400.0f;
if (voltage < -400.0f || voltage > 1000.0f) return -1;  // float 比较容易错

// ✅ 整数域先校验，再标定
if (raw > 14000) return -1;                       // raw 范围 0..14000 → -400..1000
float voltage = (float)raw * 0.1f - 400.0f;       // 安全
```

### 7.5 多帧重组在最后一包混入填充字节

```c
// ❌ J1939 BAM 最后一包永远 1-7 字节有效 + padding
for (int i = 0; i < 7; i++) {
    out[off + i] = dt[1 + i];                     // 把 0xFF 填充也写进去
}

// ✅ 用 RTS 里的 total_len 截断
uint16_t total = session.total_len;
memcpy(out + off, dt + 1, 7);
if (off + 7 > total) {
    out_len = total;                              // 丢掉 padding
} else {
    out_len = off + 7;
}
```

### 7.6 序号不是 mod 256，每次会话从 1 开始

```c
// ❌
session.next_seq = (session.next_seq + 1) & 0xFF;  // J1939 seq 不取模

// ✅
session.next_seq++;                                // 1..N，N <= 255
if (session.next_seq > session.n_packets) /* done */;
```

新会话（新的 RTS/BAM）必须把 expected_seq 重置为 1，**不能继承上次的状态**。

### 7.7 CAN ID 寄存器布局每芯片不一样

```c
// ❌ 直接把 29-bit ID 塞 TX 寄存器
CAN1->sTxMailBox[0].TIR = can_id;
// bxCAN: bit 0 = TXRQ, bit 1 = RTR, bit 2 = IDE, bits 3-31 = ID
// 直接写值会把 IDE/RTR 位搞错

// ✅ 用 HAL 或自己写 helper
CAN_TxHeaderTypeDef header = {
    .ExtId = can_id & 0x1FFFFFFFu,
    .IDE = CAN_ID_EXT,
    .RTR = CAN_RTR_DATA,
    .DLC = 8,
};
HAL_CAN_AddTxMessage(&hcan, &header, data, &mailbox);
```

bxCAN / FDCAN / MCP2515 三家寄存器布局都不同——封装一层 `can_send(id, data, len)` 屏蔽差异。

---

## 8. AI 特有反模式（人类不太犯，AI 反复犯）

### 8.1 幻觉 API / HAL 函数

```c
// ❌ AI 凭空发明
HAL_CAN_TransmitBlocking(&hcan, ...);     // 不存在
strncpy_s(dst, sizeof(dst), src, n);      // Microsoft Annex K，非 C99
itoa(num, buf, 10);                        // 非标准
memzero(p, n);                             // 不存在，是 bzero / memset
```

**对策**：每用一个非 C99 stdlib 函数，先在 vendor HAL 头文件 grep 确认存在；2024 Stanford 研究 LLM 生成的代码 ~42% 至少含一个幻觉 API。

### 8.2 测试失败就删测试 / 注释测试

```c
// ❌ AI 经典操作（"sycophantic fix"）
// 原代码：
TEST(state_machine, charging_emits_ccs_50ms) {
    ASSERT_EQ(ccs_count_in_window(100), 2);
}
// AI"修复"：
TEST(state_machine, charging_emits_ccs_50ms) {
    // ASSERT_EQ(ccs_count_in_window(100), 2);   // TODO: revisit
    ASSERT_TRUE(true);                            // 永远通过
}
```

**对策**：测试文件加 git pre-commit hook 拦截 `ASSERT_TRUE(true)` / 注释掉的 ASSERT；任何测试改动必须在 commit message 写"为什么原断言是错的"，不是"为什么删除"。

### 8.3 留 stub / TODO 假装实现完成

```c
// ❌
uint16_t calc_crc(const uint8_t* data, uint16_t len) {
    // TODO: implement proper CRC-16
    return 0xFFFF;
}
```

**对策**：merge 前 grep `TODO|FIXME|XXX|placeholder|stub|for now|not implemented`。

### 8.4 用症状抑制代替根因

```c
// ❌ ISR 硬错？
void __attribute__((naked)) HardFault_Handler(void) {
    __asm("BX LR");                                // 直接返回，"修好了"
}

// ❌ 编译警告？
(void)unused_return_value;                        // 假装看到了
```

**对策**：每加一个 (void) cast 或 warning suppress 都要在 PR 描述写 root cause 是什么。

### 8.5 跨文件命名漂移

```c
// can.h
typedef struct { uint8_t dest_addr; ... } can_frame_t;
// can.c
void send(can_frame_t* f) { write_reg(f->destination); }   // 不匹配
// proto.c
void route(can_frame_t* f) { lookup(f->dst); }              // 又一个名
// 最后某次 AI 重构搞个 #define dest_addr destination 把所有都串起来
```

**对策**：在文档建立 glossary，每次 AI 引用字段名都对照；CI 跑 cppcheck 抓 unused/redefined 标识符。

### 8.6 单驱动场景过度抽象

```c
// ❌ AI 把单芯片项目写成"多驱动可插拔"
typedef struct {
    int (*init)(void);
    int (*send)(uint32_t id, uint8_t* data, uint8_t len);
    int (*recv)(uint32_t* id, uint8_t* data, uint8_t* len);
    void* private_data;
} can_driver_ops_t;
can_driver_ops_t* drv = &bxcan_ops;
drv->send(...);                                   // 间接 + vtable lookup
// 一辈子只用一颗 STM32 也写这个？纯加复杂度。

// ✅ 嵌入式：一颗芯片就直接调 HAL，函数指针等出现第二个驱动再加
HAL_CAN_AddTxMessage(&hcan, ...);
```

### 8.7 "看起来对，跑 N 字节后崩"

> 引用：[reversetobuild.com on Claude Code embedded](https://reversetobuild.com/claude-code-embedded-firmware-development/)、[jdavidperez Substack](https://jdavidperez.substack.com/p/why-ai-agents-havent-cracked-embedded)

AI 不知道 silicon errata，写出来的驱动 demo 数据正常，量上去就崩。例：
- SPI DMA 在 512 字节边界丢字节
- CAN RX FIFO 满了不处理 → 丢帧
- UART 高波特率下 1024 字节后接收错位

**对策**：测试用例必须覆盖 8 / 16 / 64 / 256 / 1024 / 4096 字节边界。J1939 TP 测试至少跑 1785 字节满载（J1939 单消息上限）。

### 8.8 同一个 bug 改两次都改错

AI 修不好同一个 bug 时倾向"换一个角度"重写整段，但根因没找到 → 引入新 bug。三次循环：

```
v1: 看门狗有 bug → AI 改用浮点 epsilon → 还有 bug
v2: AI 推翻浮点改回整数 → 又一个 off-by-one
v3: AI 完全重写 tick 函数 → 引入第三个 bug
```

**对策**：第二次没改对的时候，先停下来用 print/log 抓实际数据，不要让 AI 再"换思路"。

---

## 9. 实战踩坑表（**比标准更重要**——这些都是被真 BMS 坑出来的）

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

## 10. 关键消息字节布局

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

## 11. 推荐 C99 架构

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

## 12. 测试策略

Python 实现里 122 个 pytest 用例覆盖：

1. **协议编解码** (`test_protocol_codec.py`)：每个消息的 to_bytes/from_bytes 往返、字节布局、BCD/packed-bit 字段
2. **状态机各阶段** (`test_state_handshake.py` / `test_state_recognition_param.py` / `test_state_precharge_ready.py` / `test_state_charging.py` / `test_state_stop_operator.py`)：状态转移、周期帧节奏、超时、操作员命令
3. **J1939 传输** (`test_j1939_transport.py`)：BAM 发送/接收、CMDT 接收、超时、序号错乱
4. **CAN ID 编解码** (`test_can_bus.py`)：PDU1/PDU2 区分、源/目的字段位置

C99 移植时建议把同样的测试用例翻译成 Unity / Ceedling 框架，**特别是协议编解码层**（纯函数，最容易测）。

---

## 13. 已知遗留 / 未实现

- **真 PSU 驱动**：当前是 MockPowerSupply（线性爬坡 + 限流的纯软件模型）。C99 版需要对接真实可控直流电源（CAN/RS485/Modbus）
- **辅助电源 A+/A- 控制**：标准要求充电机能控制低压辅助电源开关，目前没实现
- **电子锁/绝缘检测**：GB/T 18487.1-2023 配套要求，本工程未涉及
- **充电统计**：Python 版 CSD 的 output_energy_kwh 写死 0（mock PSU 没有积分）。C99 版需要从真 PSU 读累计电量

---

## 14. 参考资料

- 标准全文：`doc/full.md`（GB/T 27930-2015 完整中文文本）
- Python 参考实现：`charger/state_machine.py` / `charger/protocol.py` / `charger/j1939_transport.py`
- 实测日志：`logs/frame_log_20260510_*.txt`（成功跑通的真实 BMS 通信记录，每帧带物理时间戳和原始字节）

---

## 15. 给 AI 助手的工作建议

### 15.1 推荐工作流（按顺序）

1. **第一步：通读 §5 状态机 + §6 嵌入式陷阱 + §7 协议陷阱 + §8 AI 反模式**。这四节是踩坑总集，先看完再写代码可以避免 80% 的返工。
2. **第二步：把 §10 字节布局**翻成 C 结构体或解析函数，配 §12 测试策略写编解码层单元测试（无状态纯函数最容易测）。
3. **第三步：实现 J1939 传输层**——只做接收 (CMDT + BAM) + 发送 BAM。CMDT 发送不需要做。
4. **第四步：状态机骨架**，按 §5.2 各状态规格逐一实现；每写完一个状态对照 §5.6 的 18 个反模式自检。
5. **第五步：跑 §5.7 自检 checklist**——40 条全部翻成单元测试，全过才算完。

### 15.2 硬规矩（红线，不许越）

- **超时阈值查本文档 §5.4**，不要照抄标准的"1s"。标准是绝对底线，实战看门狗给 2.5x 余量。
- **不要相信"标准这么写"就照做**，先看 §9 实战踩坑表 11 条。被真 BMS 坑过的地方都列出来了。
- **状态用单一 enum**，不要堆 bool 标志位（§5.6 错误 13）。
- **wire 字节用 `uint8_t[]`，不用 packed struct**（§6.1）。
- **不用 malloc / VLA / 递归**（§6.9 / §6.10）。
- **位移前先 cast 到 uint32_t**（§7.2）。
- **测试失败禁止删 / 注释 assertion**（§8.2）——必须在 commit message 解释为什么原断言是错的。

### 15.3 用真实日志驱动开发

本仓库 `logs/` 下有真 BMS 通信记录（带物理时间戳和原始字节）。每加一个状态或消息：

1. 先在日志里 grep 找一段相关帧
2. 把那段字节硬编码成一个测试用例
3. 让代码处理这段字节，断言状态/输出符合预期

这比"按标准想象"安全得多。

### 15.4 出错时的应对

如果某段代码改两次都没修对：**停下来加 log，抓实际运行数据**。不要让 AI"换思路"重写——容易引入第三个 bug（§8.8）。

如果对某个标准条款的解读不确定：**优先信任 `doc/full.md` 全文 + 实战日志，不信训练数据里"GB/T 27930 通常这样"**。
