# 开源推广文案草稿

> 各场景的现成文案，发布到不同社区时挑对应版本复制即可。  
> 知乎/CSDN 长文版已独立成 `announcement_zhihu.md`，本文档保留其余短版本。

---

## 1. 知乎 / CSDN 长文版

**标题候选**：
- 《开源一个 GB/T 27930-2015 直流充电桩模拟器：不用真桩调 BMS》
- 《我用 Python 模拟充电桩骗 BMS 闭合继电器，实测出 392V 母线电压，代码开源》
- 《BMS 开发不用借真桩了：开源 GB/T 27930 充电桩模拟器（已实测验证）》

**正文模板**：

```markdown
做电动汽车 BMS 或者充电桩的同行可能都遇到过这个问题：

> 开发期间总不能天天借真充电桩跑回归测试吧？

借了第三方桩还有兼容性问题——人家是按自己理解实现的协议，跟你 BMS 对接出 bug 都不知道是谁的锅。

把自己写的 PC 端 GB/T 27930-2015 充电桩模拟器开源了：

**👉 https://github.com/MisakaMikoto128/GBT27930-Sim**

### 能做什么

- 通过 ZLG USB-CAN II 跟真车 BMS 完整跑一遍 GB/T 27930-2015 协议：握手 → 识别 → 参数协商 → 预充 → 充电 → 中止
- PC 端 PyQt5 界面，操作员可以暂停、单步、跳过、强制中止
- 实时日志（带 PGN 筛选 / 周期帧折叠 / 字节级解析）
- 122 个单元测试覆盖协议编解码、状态机、J1939 多帧传输

### 实测验证

不是纸上谈兵——已经在一台 LiFePO4 280Ah / 384V 实车 BMS 上跑通：

✅ 完整 6 阶段握手  
✅ BMS 闭合主继电器（实测 DC+/DC- 392V）  
✅ 操作员中止后 BMS 干净释放继电器  

调试过程中发现并记录了 **11 个真 BMS 偏离标准的"非标"行为**，比如：

- §11.2.2 标准说 "CTS 在 BCP 之后发"，**真 BMS 反着来**——不收 CTS 就不发 BCP（死锁）
- §11.3.9 标准说 CST 10ms 周期，早期实现单帧发完就完事 → BMS 不开继电器，DC+/DC- 持续 392V
- BMS 用 **CMDT** 发 BCS 不用 BAM
- BCS/BCL 看门狗标准说 1s，**实测要给 2.5s**——真 BMS 偶尔卡 1s

这些坑都写在 [`doc/c99_port_prompt.md`](https://github.com/MisakaMikoto128/GBT27930-Sim/blob/main/doc/c99_port_prompt.md) 里了，1660 行。

### 顺便：C99 移植 prompt

工程是 Python 写的（验证协议层够用），但实际产品要上嵌入式（STM32 / RT-Thread / 裸跑 MCU）。

`doc/c99_port_prompt.md` 是一份给 AI 助手用的完整 C99 移植 prompt，包含：

- 9 状态 × 14 事件穷举决策矩阵
- 每个状态的五段式严格规格
- **18 个 AI 写状态机最容易犯的错**（带 ❌/✅ 代码对比）
- **10 个 C99 嵌入式陷阱**（packed struct 在 M0 硬错、DMA + D-cache、位域不可移植……）
- **8 个 AI 特有反模式**（幻觉 API、删测试假装通过、过度抽象……）

把它整份贴给 Claude / GPT 当 system prompt，C99 移植可以一次性成功率高很多。

### License

MIT，想咋用咋用。如果对你有帮助，star 一下让更多 BMS 同行能找到 :)

欢迎贡献：
- 不同 BMS 厂商的"非标"行为记录
- PCAN-USB / Kvaser / 国产 USBCAN-II 的适配
- 真 PSU 驱动适配（科陆 / 欣锐 / 优科利尔 / 茂硕）
```

---

## 2. 微信群 / QQ 群短文版

```
开源一个 GB/T 27930 充电桩模拟器，PC 上跑，跟真车 BMS 走完整协议流程。
真机实测可以骗 BMS 闭合继电器、测出 392V 母线电压。

适合：BMS 厂商研发期间不想总借真桩的同行
特色：1660 行 C99 移植 prompt（含 AI 易错反模式），方便后续上嵌入式

GitHub: https://github.com/MisakaMikoto128/GBT27930-Sim
MIT License
```

---

## 3. Hacker News / Reddit r/embedded 英文版

**Title**: `Show HN: GB/T 27930-2015 EV charger simulator (Python+PyQt5, validated against real BMS)`

```markdown
GB/T 27930 is the Chinese national standard for DC fast charging communication
between an EV charger and a vehicle's BMS — analogous to CHAdeMO's CAN-based
handshake or the application layer of ISO 15118-3.

I built a PC-side charger simulator so I could iterate on BMS firmware without
borrowing a real charging station every day. After fixing 11 spec deviations
that my real test BMS exhibited, I got it to:

- complete the full 6-stage handshake
- convince the BMS to close its main contactor
- measure 392 V on DC+/DC- (mock PSU; protocol is the point)
- cleanly release the contactor on operator abort

The repo also includes a 1660-line C99 port handoff document — a system prompt
for AI assistants doing the embedded port. The interesting part is §5.6/§6/§7/§8:
33 concrete anti-patterns I extracted from web research on AI failure modes
(state machine bugs from Archimetric/SEI, embedded C traps from Memfault/CERT,
LLM hallucination patterns from Stanford studies). Each comes with ❌/✅ code
pairs.

The 11 real-BMS quirks are particularly annoying — the standard says "CTS after
BCP" but real BMSes won't send BCP until they see CTS first. Stuff like that.

MIT, written in Python+PyQt5, uses ZLG USB-CAN II (Chinese USB-CAN dongle).

Repo: https://github.com/MisakaMikoto128/GBT27930-Sim
```

---

## 4. Twitter / X 推文

```
Open-sourced a GB/T 27930-2015 EV charger simulator I built to debug
BMS firmware without borrowing real charging stations.

Validated end-to-end on real hardware (392V DC bus from mock PSU 🤝
real BMS contactor close).

Bonus: 1660-line C99 port prompt with 33 AI anti-patterns I extracted
from web research on LLM coding failure modes.

MIT. https://github.com/MisakaMikoto128/GBT27930-Sim
```

---

## 5. 哪里发布最有效

按预期 ROI 排序：

1. **知乎"汽车电子"/"新能源汽车"话题** — 国内最对口，BMS 工程师密度高
2. **CSDN 博客** — 国内开发者搜索"GB 27930"必中
3. **微信群** —"新能源汽车测试"/"BMS 开发"等行业群
4. **Gitee 同步发布** — 国内访问 GitHub 不便，可以镜像一份过去
5. **Hacker News (Show HN)** — 偶尔上首页能带来很多 star
6. **Reddit r/embedded / r/electricvehicles** — 海外 EV/嵌入式群体
7. **EEVblog 论坛 → Other Equipment 分版** — 海外硬件爱好者
8. **凯思公社 (kicad.club) / 立创 EDA 社区** — 国内硬件圈

知乎话题建议先选 1 个主话题 + 3 个相关话题：
- 主：新能源汽车
- 相关：电动汽车、电池管理系统(BMS)、CAN通信、Python

---

## 6. 后续可考虑

- 录一个 5 分钟 demo 视频上 B 站 / YouTube（用 OBS 录界面 + 旁白）
- 写一篇"踩坑实录"长文重点讲那 11 个 BMS 非标行为，单独发知乎
- 翻译 README 成英文（当前是双语混合，对国际用户略不友好）
- 给 Gitee 同步建镜像，README 加上 Gitee badge
