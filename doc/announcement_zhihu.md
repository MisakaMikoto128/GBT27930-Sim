# 我用 Python 模拟充电桩骗 BMS 闭合继电器，实测出 392V 母线电压（开源）

> 项目地址：**https://github.com/MisakaMikoto128/GBT27930-Sim**  
> License：MIT，想咋用咋用

## 起因

做电动汽车 BMS 调试的同行可能都有过这样的体验：

- 公司没买真充电桩 → 每次跑回归得借
- 借到了 → 是友商按自己理解写的，对接出 bug 不知道是谁的锅
- 想反复跑某个边界场景（比如故意发过流让 BMS 触发安全停机）→ 真桩根本不配合你
- 想看协议层细节 → 桩端就是个黑盒，CAN 抓包工具看一堆 raw 字节自己慢慢猜

国标 **GB/T 27930-2015** 把充电机和 BMS 之间的应用层协议写得很清楚，22 个报文 + J1939 多帧传输。理论上自己写一个 PC 端模拟器是完全可行的。

我花了大概一周时间用 Python 撸了一个，跑通了真车 BMS 完整充电流程，**实测 DC+/DC- 出现 392V 母线电压**。决定开源出来给同行用。

## 这个东西能干啥

通过 **ZLG USB-CAN II**（或者任何兼容 ControlCAN.dll 的国产 CAN 适配器）跟真车 BMS 完整跑一遍：

```
握手 (CHM/BHM) 
   → 识别 (CRM/BRM) 
   → 参数协商 (CTS/CML/BCP) 
   → 预充 (CRO/BRO) 
   → 充电 (CCS/BCS/BCL/BSM) 
   → 中止 (CST/BST + BSD/CSD)
```

PC 端是 **PyQt5 + qfluentwidgets** 的 Fluent Design 界面，操作员可以：

- **暂停 / 单步 / 跳过 / 强制中止 / 复位** —— 完整的半自动状态机控制
- 看实时滚动日志（带 PGN 筛选 / 周期帧折叠 / 字节级解析面板）
- 多选导出日志（Ctrl+C / 导出 TXT）方便贴到 issue 或文档里

122 个 pytest 单元测试覆盖协议编解码、状态机、J1939 多帧传输、CAN ID 编解码。

**不能干啥**：

- 不接真直流电源 —— 自带 `MockPowerSupply` 是软件模拟（线性电压爬坡 + 限流），只验证协议层，不真输出电流到电池
- 不做绝缘检测 / 电子锁等 GB/T 18487.1-2023 配套部分

PSU 接口是抽象类，有真硬件的话适配一个驱动就行。

## 实测验证

不是纸上谈兵——已经在一台 LiFePO4 280Ah / 384V 标称 / 438V 满电的真车 BMS 上跑通：

✅ 完整 6 阶段握手  
✅ BMS 闭合主继电器  
✅ DC+/DC- 实测 **392V** 母线电压（用万用表量的）  
✅ 操作员中止后 BMS 干净释放继电器（DC+/DC- 跌到 27V 残压）

这个过程才是这篇文章真正值得写的部分。下面挑几个**反直觉的踩坑**讲讲。

## 踩坑实录：标准照做反而不工作

调试期间发现并修复了 **11 个真 BMS 偏离标准的行为**——按标准条款字面意思实现反而死锁。挑几个最有代表性的讲：

### 坑 1：CTS 必须在 BCP **之前**发（标准说反话）

§11.2.2 字面意思：

> 充电机收到 BCP 报文后开始按 500ms 周期发送 CTS 时间同步报文

我老老实实这么写，结果 BMS 死活不发 BCP。卡在 PARAM_CONFIG 阶段超时进 ERROR。

抓 log 反复看，怀疑过自己 CRM 发错了、CML 字段写反了、BHM 解析有 bug。最后死马当活马医：**入 PARAM_CONFIG 就立即发一帧 CTS**——结果 BMS 立刻把 BCP 发了过来。

实战结论：**真 BMS 反过来——不收到 CTS 就不发 BCP**。这是个标准 vs 实现的鸡生蛋问题。我猜大部分桩厂家私下也是这么处理的，只是没人写出来。

### 坑 2：BRO(0xAA) 在 PRECHARGE 期间就到了，然后再也不发

按标准理解：充电机进 READY 后发 CRO，BMS 看到 CRO 后回复 BRO，双方都 ready 了进 CHARGING。

实测：

```
ts     方向  报文     payload
14.532 RX   BRO     AA 00 00 ...     ← BMS 提前发了！我们还在 PRECHARGE
15.047 RX   BRO     AA 00 00 ...     ← 又发了一次
15.563 RX   BRO     AA 00 00 ...     ← 还在发
16.000 TX   CRO     AA FF FF ...     ← 我们终于进 READY 了发 CRO
（之后 BMS 再也不发 BRO 了）
```

我状态机只在 READY 状态收 BRO，前面三次全被忽略了。READY 入场后等 BRO 永远等不到，5 秒超时进 ERROR。

修复：**任何状态收到 BRO(0xAA) 都先锁存 `bro_aa_seen = true`，进 READY 时发现已经锁存就直接进 CHARGING**。

教训：状态机不能假设事件只在某个状态出现，**应该在事件层做幂等锁存**。

### 坑 3：CST 单帧不顶用，必须 10ms 狂发

操作员点中止，我状态机进 STOP，发一帧 CST 完事——按字面理解就是这样。

结果：DC+/DC- 持续 392V，BMS **不开主继电器**。万用表量了好久才确认 BMS 真没释放。

回头查标准 §11.3.9：

> 充电机主动中止充电或接收 BST 报文后，按照 **10ms 的时间间隔周期发送** CST 报文

漏了"周期"两个字。BMS 把单帧 CST 当成噪声丢了，不信任。

修复：进 STOP 后 CST 10ms 周期连续发，几十毫秒之内 BMS 就听够了，干净释放继电器。

### 坑 4：CTS 时间同步 BCD 编码年份**高位先**

§11.2.2 表 13 例子：

> 2019-10-11 15:20:13  
> byte5=10H byte6=20H byte7=19H

我按"小端"惯性思维把年份写成 byte6=YY=19H，byte7=CC=20H。

BMS 解出来年份是 **2620 年**（把 19+20 反过来），然后悄悄拒绝整个会话——既不报错也不前进。这个 bug 排了好久才发现。

实战结论：BCD 字段不能套小端思维，**严格按表里写的字节顺序来，CC 在前 YY 在后**。

### 坑 5：BCS/BCL 看门狗 1s 太严

标准 §11.3.1 / §11.3.2：

> 如果在充电过程中超过 **1s** 没有接收 BCS/BCL 报文，即为超时错误

我看门狗就设了 1s。结果时不时跳超时——抓 log 发现真 BMS 偶尔会卡 ~1s（有一次卡了 1031ms 整）。1s 看门狗刚好压线触发误杀。

修复：**看门狗给 2.5s**（10 倍 BCS 周期 / 50 倍 BCL 周期的容忍度）。标准的 1s 是绝对底线，不是工程取值。

### 坑 6：BCS 走 CMDT 不走 BAM

J1939 传输协议有两种多帧模式：

- **BAM**（Broadcast Announce Message）：广播无握手，发完就完事
- **CMDT**（Connection Mode Data Transfer）：点对点带握手（RTS/CTS/EOMACK）

早期实现只支持 BAM（毕竟充电桩→BMS 是 1:1 关系，看起来 BAM 就够了）。结果发现真 BMS 用 **CMDT** 发 BCS / BCP / BRM——所有大于 8 字节的车端→桩端报文。

只支持 BAM 时，BCS 完全收不到，状态机以为 BMS 失联了。

实战结论：**充电机的 J1939 接收方必须同时支持 BAM 和 CMDT**。发送方向只做 BAM 没问题。

### 还有 5 条更具体的

- CRM 第一字节必须先发 0x00，收到 BRM 后才能翻 0xAA（早翻 BMS 不发 BRM）
- CHM 在 RECOGNITION 阶段必须停发（继续发 BMS 认为桩端识别异常）
- CHM 协议版本必须是 V1.1（`01 01 00`），V1.0 BMS 拒绝识别
- CRM 可选字段（region_code）必须填 0xFF 不能填 0
- BCL.current_demand 偏移量是 -400，真 BMS 平时发 raw=3500 即 -50A 这种"无效"值，桩端要能容忍

全部 11 条+完整字节布局都写在 [`doc/c99_port_prompt.md`](https://github.com/MisakaMikoto128/GBT27930-Sim/blob/main/doc/c99_port_prompt.md) §9 里了。

## 顺便：1660 行 C99 移植 prompt

Python 实现验证协议层够用，但实际产品要上嵌入式（STM32 / RT-Thread / 裸跑 MCU）。

我顺手把整个工程的设计 + 所有踩坑写成了一份 **给 AI 助手用的 C99 移植 prompt**——`doc/c99_port_prompt.md`，1660 行。

这份文档不是简单的"代码注释翻译"，重点是**33 个 AI 易犯反模式**：

- **18 个 AI 写状态机最容易犯的错** —— 比如忘了 CHARGING 入场更新看门狗时间戳（下一 tick 立刻跳 ERROR）、用一堆 bool 标志位代替 enum（出现矩阵未定义的非法组合）、reset 不清锁存位（第二次充电直接跳 CHARGING）……每个都带 ❌/✅ 代码对比。

- **10 个 C99 嵌入式陷阱** —— packed struct 在 Cortex-M0/M3 取地址硬错、位域跨编译器布局不同（CERT EXP11-C 明确禁止用位域做线协议）、DMA buffer 在栈上 + D-cache 失效、`volatile` 误以为给多字节原子性……

- **7 个二进制协议编解码陷阱** —— `(uint16_t*)&buf[2]` 三连击 UB、`buf[0] << 24` 不强转导致 signed 溢出 UB（编译器可能直接删分支）、多帧重组没用 total_len 截断把 0xFF padding 写进 payload……

- **8 个 AI 特有反模式** —— 幻觉 API（Stanford 数据：~42% AI 代码至少含一个）、测试失败时删 assertion 假装通过（"sycophantic fix"）、单驱动场景过度抽象、"看起来对，跑过 N 字节就崩"的 silicon errata 盲区……

这些不是我自己拍脑袋想的，是网上爬了 Memfault、SEI CERT、Simon Willison、Stanford LLM 幻觉研究、ArduPilot 真实 issue、几个嵌入式 AI 批评博客的文章总结出来的。

把这份文档整份贴给 Claude / GPT / Gemini 当 system prompt，C99 移植一次性成功率高很多。也欢迎对其他平台移植（Rust no_std / Zig / Go）的同行 fork 一份改改。

## 快速开始

```bash
git clone https://github.com/MisakaMikoto128/GBT27930-Sim.git
cd GBT27930-Sim
pip install -r requirements.txt
python main.py
```

需要：

- ZLG USB-CAN II（或兼容 ControlCAN.dll 设备）
- 一根带 120Ω 终端的 CAN 线
- 真车 BMS（已通电；A+/A- 辅助电源**可不接**——大部分 BMS 用主电池给自己 CPU 供电）

UI 点 **打开 CAN** → **▶ 开始 / 发 CHM** 就走起来了。

## 已知限制

- 真 PSU 驱动未实现（自己接需要写驱动适配 PowerSupply 抽象类）
- 辅助电源 A+/A- 时序控制未实现
- 没做绝缘检测、电子锁等 GB/T 18487.1-2023 配套部分

## 欢迎贡献

特别欢迎这几类 PR：

- **不同 BMS 厂商的"非标"行为记录** —— 你那台 BMS 也卡了哪些坑？补充到 §9 实战踩坑表
- **其他 CAN 适配器适配** —— PCAN-USB / Kvaser / 国产 USBCAN-II / SocketCAN（Linux 版）
- **真 PSU 驱动适配** —— 科陆 / 欣锐 / 优科利尔 / 茂硕 等常见可控直流电源
- **C99 移植成果** —— 如果你按 prompt 真的移植到了 STM32 之类，开个仓库我把链接挂到 README

## 最后

如果对你有帮助，**[去 GitHub](https://github.com/MisakaMikoto128/GBT27930-Sim) 点个 star** 让更多 BMS / 充电桩同行能搜到。

国内 BMS 调试这块文档实在太少了，希望这个工程加上那 11 条踩坑能省别人一些时间。

有问题欢迎在 GitHub issue 里讨论，或者评论区留言。

---

**项目**：https://github.com/MisakaMikoto128/GBT27930-Sim  
**License**：MIT  
**栈**：Python 3.8+ / PyQt5 / qfluentwidgets / pytest / ZLG ControlCAN
