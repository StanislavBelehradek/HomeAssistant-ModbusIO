# ModbusIO Home Assistant Application

A Home Assistant **add-on** that talks Modbus RTU (RS485, e.g. via a
USB-to-RS485 adapter) to **Eletechsup M23IOxx** relay/opto-input boards
(M23IOA08, M23IOB16, M23IOC24, M23IOD32, M23IOE48, M23IOF64 - 8 to 64 digital
I/O points). Inputs and outputs are exposed to Home Assistant as regular
`binary_sensor`/`switch` entities through **MQTT discovery** (no custom
component required - just the built-in MQTT integration).

It runs as a standalone add-on (rather than a custom integration) so it can
own the serial port and poll the bus continuously without depending on Home
Assistant Core's Python environment.

## Features

- Talks Modbus RTU over a serial port (`pyserial`/`pymodbus`) to Eletechsup
  M23IOxx boards, one or more per bus (each board has its own slave address).
  Boards on the same `port` share one serial connection, with settings
  switched as necessary between requests.
- Publishes each board's digital inputs as `binary_sensor` entities and
  outputs as `switch` entities via MQTT discovery.
- Configurable per-board mode: `input`, `output`, or `input_output`.
- Detects each board's baud rate and configures it for 115200 baud.
- Configurable per-board poll interval and serial port; parity is always none.
- Individual input/output points can be exposed as a `button` or `light`
  entity instead of the default `binary_sensor`/`switch`, directly from the
  add-on's configuration (no separate custom component needed).
- Pairs of output points on the same board can instead be grouped into a
  `cover` entity (e.g. a roller shutter driven by two relays), with position
  simulated from a configured open/close time - see below.

## Installation

1. In Home Assistant, go to **Settings → Add-ons → Add-on Store → ⋮ →
   Repositories**, and add this repository's URL.
2. Install the **Modbus IO (Eletechsup)** add-on that appears in the store.
3. Configure the add-on: serial port, MQTT broker connection, and
   the list of boards (name, slave address, board type, mode).
4. Start the add-on. The configured inputs/outputs will appear in Home
   Assistant once MQTT discovery messages are published.

### Beta channel

To test upcoming versions before they reach the stable release, add this
repository URL with the `#beta` suffix in Home Assistant:

```text
https://github.com/StanislavBelehradek/HomeAssistant-ModbusIO#beta
```

The beta channel appears as **Home Assistant ModbusIO application (beta)** so
you can distinguish it from the stable repository.

## Configuration

| Option | Description |
| --- | --- |
| `mqtt_host` / `mqtt_port` / `mqtt_username` / `mqtt_password` | Fallback MQTT broker connection details, only used if the Supervisor-managed broker (see below) isn't available. |
| `discovery_prefix` | MQTT discovery prefix configured in the Home Assistant MQTT integration (default `homeassistant`). |
| `long_press_time_ms` / `double_click_time_ms` | Global timing (milliseconds) used by all `button` entities to detect a long press and to distinguish a single click from a double click. |
| `boards` | List of boards: `name`, `address` (Modbus slave address, 1-247, unique on each port), `type` (`M23IOA08`, `M23IOB16`, `M23IOC24`, `M23IOD32`, `M23IOE48`, `M23IOF64`), `mode` (`input`, `output`, `input_output`), `port` (serial device, e.g. `/dev/ttyUSB0`, or `dummy` - see below), `poll_interval_ms` (milliseconds between input polls). Boards sharing a port reuse the same serial connection. |
| `entities` | Optional list of per-point entity overrides: `name` (friendly name), `board` (must match a `boards[].name`), `point` (`input-N` or `output-N`, 1-based), `type` (`button` for an input, `light` for an output). Points not listed here keep the default `binary_sensor`/`switch` entity. |
| `covers` | Optional list of `cover` entities, each combining two of a board's output points: `name` (friendly name), `board` (must match a `boards[].name`), `output_first`/`output_second` (1-based output point numbers, claimed by this cover instead of getting the default `switch`/`light` entity), `control_mode` (`up_down` or `move_direction` - see below), `open_time_s` (seconds for a full open/close travel, used to simulate position). |

Existing configurations should remove `baudrate` and `parity` from each board.
Boards previously using even or odd parity must be changed to no parity before
they can communicate with the add-on.

### Baud-rate detection

At startup the add-on probes each board at 115200, then 9600, then
1200, 2400, 4800, 19200, 38400 and 57600 baud. The configured address must
match the board, and the board must use no parity (8N1).
After three consecutive communication failures the add-on probes again,
allowing a replacement or power-cycled board to be found. An unreachable board
is retried periodically; its port and address remain in the configuration.
The saved baud setting is also checked every 30 seconds during polling, so a
replacement already using the same speed can be configured.

If needed, the add-on writes and verifies the board's 115200 baud setting.
The [23IO protocol](https://forum.iobroker.net/assets/uploads/files/1776068755688-23ioxxx-modbus-rtu-command-1-default.pdf)
requires a board power cycle for that setting to take effect. Until then the
add-on continues at the detected speed and logs a warning. A shared bus can
temporarily contain boards running at different speeds; each request uses the
corresponding board's detected speed.
Each board has a diagnostic **Modbus Baud Rate** sensor showing its active
detected speed, not the saved speed awaiting a power cycle. It reports
`unknown` for simulated boards and when communication is uncertain.

### Button and light entities

An input's point can be overridden to a `button` entity instead of a plain
`binary_sensor`. It's reported as a `sensor` entity whose state is one of
`none` (idle), `single`, `double`, or `long` - pulsing to the detected press
pattern and resetting back to `none` shortly after, so automations can
trigger on the state changing to `single`/`double`/`long`. Timing is
controlled by the global `long_press_time_ms`/`double_click_time_ms` options.

An output's point can be overridden to a `light` entity instead of a plain
`switch` - useful when the relay actually drives a light, for a nicer UI. It
only supports on/off (no dimming/color), using the same command/state topics
as the switch would.

```yaml
entities:
  - name: "Hallway Button"
    board: "ModbusIO-1"
    point: "input-11"
    type: "button"
  - name: "Living Room Light"
    board: "ModbusIO-1"
    point: "output-4"
    type: "light"
```

### Cover entities

Two of a board's output points can be grouped into a `cover` entity (e.g. a
roller shutter/blind driven by a pair of relays) instead of each getting the
default `switch` entity. The board has no real position feedback, so the
cover's position (0 = closed, 100 = open) is simulated by timing the move
against `open_time_s`, publishing an interpolated position a few times a
second while moving, and settling into `open`/`closed`/`stopped` once done or
manually stopped.

`control_mode` selects how `output_first`/`output_second` are driven:
- `up_down`: two exclusive relays, one per direction - `output_first` closes
  to move up, `output_second` closes to move down (never both at once).
- `move_direction`: one enable/move relay plus one direction relay -
  `output_first` closes whenever moving (either direction), `output_second`
  selects the direction (closed = up, open = down).

```yaml
covers:
  - name: "Living Room Blind"
    board: "ModbusIO-1"
    output_first: 5
    output_second: 6
    control_mode: "up_down"
    open_time_s: 25
```

### Simulated (`dummy`) boards

Setting a board's `port` to `dummy` runs it in simulation instead of opening
a real serial connection - useful for testing the MQTT entities without any
hardware attached. No Modbus traffic is sent; instead, whatever is written to
an output is looped back and reported on the matching input, so an
`input_output` board mirrors its outputs onto its inputs one poll interval
later. No baud-rate detection or board configuration is performed for
simulated boards.

### MQTT broker discovery

This add-on requests the `mqtt` Supervisor service (`services: ["mqtt:want"]`),
so if you have the official Mosquitto broker add-on (or another add-on
providing the MQTT service) installed, the broker host/port/credentials are
picked up automatically - no manual configuration needed. The `mqtt_host` /
`mqtt_port` / `mqtt_username` / `mqtt_password` options are only used as a
fallback when no such service is available (e.g. an external broker).

## Requirements

- The Home Assistant **MQTT integration**, backed by a broker (e.g. the
  official Mosquitto add-on), must already be set up.
- A USB-to-RS485 adapter (or other serial interface) wired to the Modbus IO
  board(s); the add-on requests serial/UART access (`uart: true`)
  automatically.


