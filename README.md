# 250kW Motor Controller HMI

A single-page desktop GUI for controlling and monitoring a 250kW motor
drive over CAN 2.0B (extended frame, 500 kbps) using a USB-CAN II adapter.

## Features

- Speed display + setting via input + Set button
- Start / Stop with safe stop sequence (two zero-speed frames)
- Bus voltage / current, phase current Ia/Ib, motor temperature T1/T2
- 28 fault bits live grid + InfoBar alerts on rising edge
- Real-time speed chart (actual + setpoint, 60-second window)

## Configuration

`config.json` is auto-created on first launch. See
`docs/superpowers/specs/2026-05-09-motor-controller-rewrite-design.md`
section 5 for field reference.

## Build

```
build.bat            # build dist/MotorController/MotorController.exe
build.bat --debug    # keep console window
```

## Run (development)

```
start.bat
```

## Tests

```
pip install -r requirements-dev.txt
pytest tests/
```

## Manual Test

1. Plug in USB-CAN, launch the executable.
2. Click "打开 CAN" — CAN1 badge turns green.
3. Click Start — speed reading goes from 0 to ~10 r/min; chart shows the solid line.
4. Type 1500, click Set — setpoint dashed line jumps to 1500, actual line follows.
5. Click Stop — actual line returns to 0; CAN sniff should show two adjacent `00 00` frames.
6. Unplug USB-CAN — link badge greys out, InfoBar warns, controls return to disconnected state.
7. Edit `config.json` to set heartbeat_interval_ms to 1000, restart — heartbeat period changes.

## License

MIT.
