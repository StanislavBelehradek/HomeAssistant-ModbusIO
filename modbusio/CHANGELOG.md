# Changelog

All notable changes to the **Modbus IO (Eletechsup)** app will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).

## [0.1.17] - 2026-12-07

### Breaking Changes

- Removed `baudrate` and `parity` options from per-board configuration. Existing configurations must remove these fields from each entry under `boards`.
- Boards must use no parity (8N1); even and odd parity are no longer supported.

### Added

- Automatic baud-rate detection at startup and after consecutive communication failures, automatically configuring boards for 115200 baud.
- Diagnostic **Modbus Baud Rate** sensor for each board showing the active detected baud rate.

## [0.1.16] - 2026-10-18

### Changed

- Re-enabled dynamic per-request Modbus serial timeout handling and lowered initial timeout to `0.1` seconds.
- Removed fixed 10 ms inter-request sleeps in board polling and writes.

## [0.1.15] - 2026-10-18

### Changed

- Increased fixed Modbus serial timeout from `0.2` seconds to `1` second.

## [0.1.14] - 2026-10-18

### Changed

- Disabled dynamic Modbus serial timeout adjustments and disabled `pymodbus` `retry_on_empty` / `retry_on_invalid`.

## [0.1.13] - 2026-10-17

### Fixed

- Enabled `retry_on_empty` and `retry_on_invalid` in `pymodbus` to tolerate transient serial line noise.

## [0.1.12] - 2026-10-17

### Changed

- Added short delays between Modbus read and write requests to improve bus stability.

## [0.1.11] - 2026-10-17

### Added

- Dynamic Modbus serial timeout adjustment based on observed read durations.

## [0.1.10] - 2026-10-17

### Added

- Diagnostic **Modbus Read Time** and **Modbus Write Time** sensors per board.

### Changed

- Reduced default Modbus serial timeout from `1` second to `0.2` seconds.

## [0.1.9] - 2026-09-28

### Fixed

- Improved exception recovery in the polling loop so transient errors do not stop board polling.

## [0.1.8] - 2026-09-27

### Changed

- Simplified simulated (`dummy`) board handling directly inside `IoBoard` and removed the separate `dummy_master` module.

## [0.1.7] - 2026-09-27

### Fixed

- Fixed simulated (`dummy`) board mode and cover entity interaction with simulated boards.

## [0.1.6] - 2026-09-27

### Added

- Support for `cover` entities combining two output relays with `up_down` or `move_direction` control modes and timed position simulation (`open_time_s`).
- Support for simulated (`dummy`) boards by setting `port: "dummy"`.

## [0.1.5] - 2026-09-25

### Changed

- Shortened MQTT discovery `object_id` values for cleaner Home Assistant entity IDs.

## [0.1.4] - 2026-09-25

### Changed

- Faster single-press detection for `button` entities.

## [0.1.3] - 2026-09-25

### Added

- Support for per-point `entities` overrides: `button` (single/double/long press detection) for inputs and `light` (on/off) for outputs.
- Global `long_press_time_ms` and `double_click_time_ms` configuration options.

## [0.1.2] - 2026-09-25

### Added

- Additional startup and runtime logging for troubleshooting.

## [0.1.1] - 2026-09-25

### Breaking Changes

- Moved `port`, `baudrate`, `parity`, and `poll_interval_ms` from top-level options into each board's configuration under `boards`.

## [0.1.0] - 2026-09-25

### Added

- Initial release of the **Modbus IO (Eletechsup)** Home Assistant app.
- Modbus RTU communication for Eletechsup `M23IOA08` through `M23IOF64` boards.
- MQTT discovery for `binary_sensor` inputs and `switch` outputs, with automatic Supervisor MQTT broker discovery.
