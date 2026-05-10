# GB/T 27930-2015 直流充电桩模拟器

> PC 端跑的电动汽车直流充电桩**协议模拟器**，让你不用真桩就能跟车端 BMS 全流程对话调试。已用真车 BMS 实测**跑通 392V 充电** + **干净走完中止流程**。

[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](https://opensource.org/licenses/MIT)
[![Python 3.8+](https://img.shields.io/badge/python-3.8+-blue.svg)](https://www.python.org/downloads/)
[![Tests: 122 passing](https://img.shields.io/badge/tests-122%20passing-brightgreen.svg)](#测试)
[![Real BMS Validated](https://img.shields.io/badge/real%20BMS-validated-success.svg)](#实测验证)

![Single-page Fluent UI: scrolling frame log + last-frame inspector + state timeline + operator controls]

## 这个项目能做什么

通过 ZLG USB-CAN II（或兼容 CAN 适配器）模拟充电桩，跟真车 BMS 完整跑一遍 GB/T 27930-2015 的：

```
握手 (CHM/BHM) → 识别 (CRM/BRM) → 参数协商 (CTS/CML/BCP) → 预充 (CRO/BRO)
       → 充电 (CCS/BCS/BCL) → 中止 (CST/BST + BSD/CSD)
```

**适用场景**：

- BMS 厂商研发期间不想总借真充电桩
- EV 整车厂验证 BMS 协议合规性
- GB/T 27930 协议教学 / 学习
- 充电桩固件移植到嵌入式平台前的 PC 端原型验证（参见 [C99 移植指南](#c99-移植到嵌入式)）

**不能做什么**：

- 不接真直流电源 —— 自带的 `MockPowerSupply` 是软件模拟（线性电压爬坡 + 限流），只验证协议层，不输出真电流
- 不做绝缘检测 / 电子锁等 GB/T 18487.1-2023 配套部分

## 实测验证

工程在以下真车上跑通完整充电流程：

- BMS 厂商：（已隐去）
- 电池：LiFePO4 280Ah / 384V 标称 / 438V 满电
- 实测：BMS 闭合主继电器、DC+/DC- 出现 392V 母线电压、操作员中止后 BMS 干净释放继电器

调试过程中发现并修复了 **11 个真 BMS 的"非标"行为**（标准条款照做反而不工作），全部记录在 [`doc/c99_port_prompt.md`](doc/c99_port_prompt.md) §9 实战踩坑表。

## 快速开始

### 硬件需要

- ZLG USB-CAN II（或兼容的 ControlCAN.dll 设备）
- 一根带 120Ω 终端的 CAN 线
- 真车 BMS（已通电；A+/A- 辅助电源**可不接**——大部分 BMS 用主电池给自己 CPU 供电）

### 软件安装

```bash
git clone https://github.com/MisakaMikoto128/GBT27930-Sim.git
cd GBT27930-Sim
pip install -r requirements.txt
```

### 跑起来

```bash
python main.py
```

UI 操作：
1. 点 **打开 CAN** 连上设备
2. 点 **▶ 开始 / 发 CHM** 启动握手
3. 看日志区滚动；最后一帧面板会实时解析当前选中的字节
4. 充电中点 **中止** 干净退出

## 项目结构

```
charger/                 # 协议层 + 状态机（业务核心）
  ├─ protocol.py            # 22 个 GB/T 27930 消息的编解码
  ├─ protocol_tables.py     # PGN 表 + 字段布局 (FieldSpec)
  ├─ j1939_transport.py     # BAM/CMDT 多帧传输
  ├─ state_machine.py       # 充电状态机（9 状态，操作员命令）
  ├─ worker.py              # PyQt 后台线程
  ├─ can_bus.py             # ZLG ControlCAN 适配
  └─ power_supply.py        # MockPowerSupply
ui/                      # PyQt5 + qfluentwidgets 界面
HDL_CAN/                 # ZLG ControlCAN.dll Python 封装
tests/                   # 122 个 pytest 用例
doc/
  ├─ full.md                # GB/T 27930-2015 标准全文（中文）
  └─ c99_port_prompt.md     # 1660 行 C99 移植 prompt（含 33 个 AI 易错反模式）
```

## 测试

```bash
pytest tests/ -v
```

122 个用例覆盖：协议编解码（含 BCD/打包位字段）、状态机各阶段、J1939 传输、CAN ID 编解码、操作员命令。

## C99 移植到嵌入式

如果你要把这个工程移植到 STM32/RT-Thread/裸跑 MCU：

**[`doc/c99_port_prompt.md`](doc/c99_port_prompt.md)（1660 行）** 是给 AI 助手用的完整移植 prompt，包含：

- 完整的状态 × 事件决策矩阵（9 状态 × 14 事件穷举）
- 每个状态的五段式规格：入场 / 周期 tick / 输入事件 / 退出 / 不变量
- **18 个状态机最容易犯的错**（每个带 ❌/✅ 代码对比）
- **10 个 C99/嵌入式陷阱**（packed struct 硬错、DMA + D-cache、位域不可移植…）
- **7 个二进制协议编解码陷阱**
- **8 个 AI 特有反模式**（幻觉 API、删测试假装通过、过度抽象…）
- 11 个真 BMS 实测踩坑记录
- 关键消息的字节布局表
- 推荐的 C99 架构骨架代码

把它整份贴给 Claude / GPT / Gemini 当 system prompt，再加一句"严格按 §15.1 工作流走"就能起手 C99 移植。

## 已知限制 / TODO

- 真 PSU 驱动未实现（当前 MockPowerSupply）
- 辅助电源 A+/A- 时序控制未实现
- 绝缘检测、电子锁等 GB/T 18487.1-2023 配套部分未涉及

## 许可证

MIT — 想做啥都行。如果对你有帮助，star 一下让更多人能找到 :)

## 贡献

欢迎 issue / PR。**特别欢迎**：

- 不同 BMS 厂商的"非标"行为记录（补充 §9 实战踩坑表）
- 其他 CAN 适配器适配（PCAN-USB / Kvaser / 国产 USBCAN-II）
- 真 PSU 驱动适配（科陆 / 欣锐 / 优科利尔 / 茂硕 等）

## 致谢

- GB/T 27930-2015 / GB/T 18487.1-2023 标准制定组
- ZLG 周立功 ControlCAN SDK
- qfluentwidgets / PyQt-Fluent-Widgets
