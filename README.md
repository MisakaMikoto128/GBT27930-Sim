# GB/T 27930 直流充电桩模拟器

PC 上跑的简化版直流充电桩模拟器，通过 ZLG USB-CAN II 与车端 BMS 通信，
完整走 GB/T 27930-2015 握手 → 参数协商 → 预充 → 充电 → 中止 流程。
本项目不接真实直流电源；PowerSupply 是 Mock 哑对象，专门验证协议层。

## 安装

```bash
pip install -r requirements.txt
```

## 启动

确认 ZLG USB-CAN II 已插入、120Ω 终端已就位、BMS 12V 辅助电源已上电，
然后：

```bash
python main.py
```

电机控制器 HMI 仍可通过 `python main_motor.py` 启动。

## 调试操作

UI 上半部：日志表（带筛选 / 折叠周期帧 / 字节级解析）+ 最后一帧面板
下半部：开始 / 暂停 / 下一步 / 跳过 / 中止 / 复位

## 已知事项

- **PGN 值需要核对**：`charger/protocol_tables.py` 中的 PGN 数值（PGN_CHM/PGN_BCL/...）
  以及每条报文的字段布局是基于 GB/T 27930-2015 设计文档的占位值，**首次接真实
  BMS 之前**必须按标准 PDF 附录 A 逐条核对。文件中保留了 `VERIFICATION GATE`
  注释提示。占位值与真实标准的不一致主要表现为：PDU1/PDU2 编码 ↔ 解码不再
  幂等（worker 中的 PGN→帧名分发会出错）。一旦把占位 PGN 改成真实的
  PDU2 形式（PF≥0xF0），编解码会自动一致。

## 测试

```bash
pytest tests/ -v
```

## 设计与实现文档

- `docs/superpowers/specs/2026-05-09-gbt27930-charger-sim-design.md`
- `docs/superpowers/plans/2026-05-09-gbt27930-charger-sim.md`

## 手动测试清单

接上真 BMS 后逐项验证：

- [ ] 完整流程跑通（开 CAN → 开始 → 完成 HANDSHAKE → RECOGNITION → PARAM →
      PRECHARGE → READY → CHARGING → 操作员中止 → STOP）
- [ ] 暂停/下一步/跳过/复位 联动正确
- [ ] 1 万行日志滚动流畅、跟随尾部正确
- [ ] 断 BMS CAN-H 触发 BCS 1s 超时 → ERROR + 复位回 IDLE
- [ ] BMS 故意发过流 BCS（>110% × BCL）三次 → 进 STOP（safety）
- [ ] ERROR 后 CAN 仍开，能继续观察 BMS 帧
- [ ] `logs/charge_session_<timestamp>.log` 每帧一行 CSV
- [ ] `logs/charge_session_<timestamp>.events.log` 含状态转移与 `### ERROR ###`
