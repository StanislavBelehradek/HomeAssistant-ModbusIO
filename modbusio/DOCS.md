# Home Assistant App: Modbus IO (Eletechsup)

Control and monitor **Eletechsup M23IOxx** Modbus RTU relay and opto-input boards (`M23IOA08`, `M23IOB16`, `M23IOC24`, `M23IOD32`, `M23IOE48`, `M23IOF64`) over RS485 and expose their inputs and outputs to Home Assistant via **MQTT discovery**.

## Prerequisites

Before starting this app, ensure the following external requirements are in place:

1. **MQTT Integration & Broker**: The Home Assistant **MQTT** integration must be configured and connected to a broker (such as the official **Mosquitto broker** app).
2. **RS485 Hardware**: Connect a USB-to-RS485 adapter (or other serial interface) to the Home Assistant host and wire it to your Eletechsup Modbus RTU board(s).
3. **Board Parity**: All boards must be configured for **no parity (8N1)**. Boards previously using even or odd parity must be switched to no parity before they can communicate with this app.

## Installation & Setup

1. Install the **Modbus IO (Eletechsup)** app from the repository.
2. Open the **Configuration** tab and configure at least one board under `boards` (and optional `entities` / `covers`).
3. If you are using an external MQTT broker instead of a Supervisor-managed broker (like Mosquitto), fill in `mqtt_host`, `mqtt_port`, `mqtt_username`, and `mqtt_password`.
4. Start the app and check the **Log** tab to verify that the serial port opened, each board was detected, and MQTT discovery messages were published.
5. Your boards will appear as devices under **Settings → Devices & services → MQTT**.

## Configuration

### Example Configuration

```yaml
mqtt_host: ""
mqtt_port: 1883
mqtt_username: ""
mqtt_password: ""
discovery_prefix: "homeassistant"
long_press_time_ms: 1000
double_click_time_ms: 300
boards:
  - name: "ModbusIO-1"
    port: "/dev/ttyUSB0"
    address: 1
    poll_interval_ms: 20
    type: "M23IOD32"
    mode: "input_output"
entities:
  - name: "Hallway Button"
    board: "ModbusIO-1"
    point: "input-11"
    type: "button"
  - name: "Living Room Light"
    board: "ModbusIO-1"
    point: "output-4"
    type: "light"
covers:
  - name: "Living Room Blind"
    board: "ModbusIO-1"
    output_first: 5
    output_second: 6
    control_mode: "up_down"
    open_time_s: 25
```

### Top-Level Options

| Option | Type | Default | Description |
| --- | --- | --- | --- |
| `mqtt_host` | `str` (optional) | `""` | Fallback MQTT broker hostname or IP. Only used when no Supervisor MQTT service is available. |
| `mqtt_port` | `port` (optional) | `1883` | Fallback MQTT broker port. |
| `mqtt_username` | `str` (optional) | `""` | Fallback MQTT username. |
| `mqtt_password` | `password` (optional) | `""` | Fallback MQTT password. |
| `discovery_prefix` | `str` | `"homeassistant"` | MQTT discovery prefix configured in the Home Assistant MQTT integration. |
| `long_press_time_ms` | `int` (`100`–`10000`) | `1000` | Global hold duration (in milliseconds) required to trigger a `long` press on `button` entities. |
| `double_click_time_ms` | `int` (`100`–`5000`) | `300` | Global window (in milliseconds) to distinguish a `single` click from a `double` click on `button` entities. |
| `boards` | `list` | `[]` | List of Eletechsup Modbus RTU boards to manage. |
| `entities` | `list` | `[]` | Optional list of per-point entity overrides (`button` for inputs, `light` for outputs). |
| `covers` | `list` | `[]` | Optional list of `cover` entities combining two relay outputs on the same board. |

### `boards` Options

| Option | Type | Description |
| --- | --- | --- |
| `name` | `str` | Friendly name of the board (also used to reference the board in `entities` and `covers`). |
| `port` | `str` | Serial device path (e.g., `/dev/ttyUSB0` or `/dev/serial/by-id/...`), or `dummy` to run a simulated board without hardware. Boards sharing the same `port` reuse one serial connection. |
| `address` | `int` (`1`–`247`) | Modbus slave address. Must be unique per `port`. |
| `poll_interval_ms` | `int` (`0`–`60000`) | Delay in milliseconds between input polls. |
| `type` | `str` | Board model: `M23IOA08` (8 I/O), `M23IOB16` (16 I/O), `M23IOC24` (24 I/O), `M23IOD32` (32 I/O), `M23IOE48` (48 I/O), or `M23IOF64` (64 I/O). |
| `mode` | `str` | Operating mode: `input` (inputs only), `output` (outputs only), or `input_output` (both). |

### `entities` Options

By default, inputs are exposed as `binary_sensor` entities and outputs as `switch` entities. You can override individual points:

| Option | Type | Description |
| --- | --- | --- |
| `name` | `str` | Friendly name for the entity in Home Assistant. |
| `board` | `str` | Must match an entry's `name` in `boards`. |
| `point` | `str` | 1-based point identifier: `input-N` (for `button`) or `output-N` (for `light`). |
| `type` | `str` | `button` (for an input; publishes a `sensor` pulsing `single`, `double`, or `long` then returning to `none`) or `light` (for an output; on/off light entity). |

### `covers` Options

Group two output points on the same board into a single `cover` entity (e.g., a roller shutter or blind). Claimed outputs will not create separate `switch` or `light` entities.

| Option | Type | Description |
| --- | --- | --- |
| `name` | `str` | Friendly name for the cover entity. |
| `board` | `str` | Must match an entry's `name` in `boards`. |
| `output_first` | `int` (`1`–`64`) | 1-based output number for the first relay. |
| `output_second` | `int` (`1`–`64`) | 1-based output number for the second relay. |
| `control_mode` | `str` | `up_down` (`output_first` = up, `output_second` = down, mutually exclusive) or `move_direction` (`output_first` = move/enable, `output_second` = direction: closed = up, open = down). |
| `open_time_s` | `float` (`1`–`600`) | Seconds for a full open or close travel, used to simulate cover position (`0` = closed, `100` = open). |

### MQTT Broker Discovery

This app requests the Supervisor `mqtt` service (`mqtt:want`). If you run the official **Mosquitto broker** app (or another app providing the MQTT service), connection details are detected automatically and `mqtt_host` / `mqtt_port` / `mqtt_username` / `mqtt_password` can be left blank.

### Automatic Baud-Rate Detection & Diagnostics

- At startup, each board is probed at `115200`, `9600`, `1200`, `2400`, `4800`, `19200`, `38400`, and `57600` baud (8N1).
- If a board is not already configured for `115200` baud, the app writes and verifies the `115200` baud setting on the board.
- After three consecutive communication failures, the app re-probes the board so power-cycled or replaced boards are recovered automatically.
- Each board exposes diagnostic sensors in Home Assistant: **Modbus Baud Rate**, **Modbus Read Time**, and **Modbus Write Time**.

### Simulated (`dummy`) Boards

Setting `port: "dummy"` runs a board in simulation without opening a serial device. Written outputs are looped back onto matching inputs on the next poll interval. No baud-rate probing is performed for simulated boards.

## Permissions & Hardware Access

- **Serial / UART access (`uart: true`)**: Required to communicate with the USB-to-RS485 adapter or serial port wired to the Modbus RTU boards.
- **MQTT service (`services: ["mqtt:want"]`)**: Used to automatically discover credentials for the Supervisor-managed MQTT broker.

## Known Limitations

- **Power cycle required for baud-rate changes**: Per the Eletechsup 23IO Modbus RTU protocol, changing a board's saved baud rate to `115200` only takes effect after the board is power-cycled. Until then, the app continues communicating at the currently active baud rate and logs a warning.
- **No parity only**: Boards must use 8N1 (no parity). Even and odd parity are not supported.
- **Simulated cover position**: Because relay boards do not provide physical position feedback, cover positions are estimated by timing movement against `open_time_s` and may drift if moved manually or interrupted.

## Beta Channel

If you want to test upcoming changes before they are released to the stable channel, you can add the beta repository in Home Assistant:

1. Go to **Settings → Apps → App Store → ⋮ → Repositories**.
2. Add the beta repository URL:
   `https://github.com/StanislavBelehradek/HomeAssistant-ModbusIO#beta`
3. Install the app from the **Home Assistant ModbusIO application (beta)** repository.

> **Note:** Beta versions may contain unfinished or breaking changes. Always back up your configuration before switching.

## Support

If you run into issues, check the app's **Log** tab first for serial communication or MQTT errors.

For bug reports and feature requests, please open an issue on GitHub:
<https://github.com/StanislavBelehradek/HomeAssistant-ModbusIO/issues>
