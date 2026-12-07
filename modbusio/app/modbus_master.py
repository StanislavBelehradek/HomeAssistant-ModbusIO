"""Serialized Modbus RTU access and baud-rate detection for shared buses."""
from __future__ import annotations

import logging
import threading
import time
from dataclasses import dataclass
from typing import Callable, TypeVar

from pymodbus.client import ModbusSerialClient
from pymodbus.exceptions import ModbusException

_LOGGER = logging.getLogger(__name__)

BAUD_REGISTER = 0x00FE
TARGET_BAUDRATE = 115200
TARGET_BAUD_CODE = 7
BAUDRATES = (115200, 9600, 1200, 2400, 4800, 19200, 38400, 57600)
DETECTION_RETRY_S = 10
SETTINGS_CHECK_INTERVAL_S = 30
FAILURES_BEFORE_DETECTION = 3
_T = TypeVar("_T")


class ModbusMasterError(Exception):
    """Raised when the Modbus serial connection cannot be opened or used."""


@dataclass
class _BoardConnection:
    baudrate: int = TARGET_BAUDRATE
    detected: bool = False
    failures: int = 0
    retry_at: float = 0
    next_settings_check: float = 0


class ModbusMaster:
    """Owns one serial port and switches its settings under a bus-wide lock."""

    def __init__(self, port: str) -> None:
        self._port = port
        self._lock = threading.Lock()
        self._timeout = 0.1
        self._baudrate = TARGET_BAUDRATE
        self._client = self._new_client(TARGET_BAUDRATE)
        self._boards: dict[int, _BoardConnection] = {}

    def _new_client(self, baudrate: int) -> ModbusSerialClient:
        return ModbusSerialClient(
            port=self._port, baudrate=baudrate, parity="N", bytesize=8,
            stopbits=1, timeout=self._timeout, retry_on_empty=False,
            retry_on_invalid=False,
        )

    def open(self) -> None:
        if not self._client.connect():
            raise ModbusMasterError(f"Failed to open Modbus serial port {self._port}")

    def close(self) -> None:
        with self._lock:
            self._client.close()

    def add_board(self, address: int) -> None:
        if address in self._boards:
            raise ModbusMasterError(f"Duplicate board address {address} on serial port {self._port}")
        self._boards[address] = _BoardConnection()

    def detect_board(self, address: int) -> None:
        with self._lock:
            self._detect_board(address)

    def board_baudrate(self, address: int) -> int | None:
        """Return the last detected active speed, or None if communication is uncertain."""
        with self._lock:
            board = self._boards[address]
            return board.baudrate if board.detected and not board.failures else None

    def _set_serial(self, baudrate: int) -> None:
        if self._baudrate == baudrate and self._client.connected:
            return
        self._client.close()
        self._client = self._new_client(baudrate)
        self._baudrate = baudrate
        self.open()

    def _read(self, address: int, start: int, count: int) -> list[int]:
        try:
            result = self._client.read_holding_registers(start, count=count, slave=address)
        except (ModbusException, OSError) as err:
            raise ModbusMasterError(f"Read holding registers failed: {err}") from err
        if result.isError() or len(result.registers) != count:
            raise ModbusMasterError(f"Read holding registers failed: {result}")
        return result.registers

    def _write(self, address: int, start: int, values: list[int]) -> None:
        try:
            result = self._client.write_registers(start, values, slave=address)
        except (ModbusException, OSError) as err:
            raise ModbusMasterError(f"Write holding registers failed: {err}") from err
        if result.isError():
            raise ModbusMasterError(f"Write holding registers failed: {result}")

    def _detect_board(self, address: int) -> None:
        board = self._boards[address]
        board.detected = False
        try:
            for rate in BAUDRATES:
                self._set_serial(rate)
                try:
                    code = self._read(address, BAUD_REGISTER, 1)[0]
                except ModbusMasterError:
                    continue
                if code not in range(8):
                    raise ModbusMasterError(
                        f"Board {address} on {self._port} returned invalid baud rate code {code}"
                    )
                if code != TARGET_BAUD_CODE:
                    self._write(address, BAUD_REGISTER, [TARGET_BAUD_CODE])
                    if self._read(address, BAUD_REGISTER, 1) != [TARGET_BAUD_CODE]:
                        raise ModbusMasterError(
                            f"Board {address} on {self._port} did not store baud rate {TARGET_BAUDRATE}"
                        )
                board.baudrate = rate
                board.failures = 0
                board.detected = True
                board.next_settings_check = time.monotonic() + SETTINGS_CHECK_INTERVAL_S
                _LOGGER.info("Board %d on %s detected at %d baud", address, self._port, rate)
                if rate != TARGET_BAUDRATE:
                    _LOGGER.warning(
                        "Board %d on %s: 115200 baud is saved; power-cycle the board to apply it",
                        address, self._port,
                    )
                return
            raise ModbusMasterError(f"Could not detect baud rate for board {address} on {self._port}")
        finally:
            if not board.detected:
                board.retry_at = time.monotonic() + DETECTION_RETRY_S

    def set_timeout(self, timeout: float) -> None:
        """Update the serial timeout used for subsequent connections and requests."""
        with self._lock:
            self._timeout = timeout
            self._client.comm_params.timeout_connect = timeout
            if self._client.socket is not None:
                self._client.socket.timeout = timeout

    def _request(self, address: int, operation: Callable[[], _T]) -> _T:
        with self._lock:
            board = self._boards[address]
            if not board.detected:
                if time.monotonic() < board.retry_at:
                    raise ModbusMasterError(f"Waiting to retry baud detection for board {address} on {self._port}")
                self._detect_board(address)
            try:
                self._set_serial(board.baudrate)
                if time.monotonic() >= board.next_settings_check:
                    board.next_settings_check = time.monotonic() + SETTINGS_CHECK_INTERVAL_S
                    if self._read(address, BAUD_REGISTER, 1) != [TARGET_BAUD_CODE]:
                        self._detect_board(address)
                        self._set_serial(board.baudrate)
                result = operation()
            except ModbusMasterError:
                board.failures += 1
                if board.detected and board.failures >= FAILURES_BEFORE_DETECTION:
                    board.detected = False
                    board.retry_at = 0
                raise
            board.failures = 0
            return result

    def read_holding_registers(self, slave_address: int, start_address: int, count: int) -> list[int]:
        return self._request(slave_address, lambda: self._read(slave_address, start_address, count))

    def write_registers(self, slave_address: int, start_address: int, values: list[int]) -> None:
        self._request(slave_address, lambda: self._write(slave_address, start_address, values))
