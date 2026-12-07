import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from pymodbus.factory import ClientDecoder
from pymodbus.framer.rtu_framer import ModbusRtuFramer
from pymodbus.register_read_message import ReadHoldingRegistersResponse
from pymodbus.register_write_message import WriteMultipleRegistersResponse

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "modbusio"))

from app.modbus_master import (  # noqa: E402
    BAUDRATES,
    BAUD_REGISTER,
    FAILURES_BEFORE_DETECTION,
    SETTINGS_CHECK_INTERVAL_S,
    ModbusMaster,
    ModbusMasterError,
)


class FakeResult:
    def __init__(self, registers=None, error=False):
        self.registers = registers
        self.error = error

    def isError(self):
        return self.error


class FakeSerialClient:
    boards = {}
    requests = []
    parities = []
    fail_writes = False
    ignore_writes = False

    def __init__(self, port, baudrate, parity, **kwargs):
        self.baudrate = baudrate
        self.parity = parity
        self.parities.append(parity)
        self.socket = None
        self.comm_params = SimpleNamespace(timeout_connect=kwargs["timeout"])

    @property
    def connected(self):
        return self.socket is not None

    def connect(self):
        self.socket = SimpleNamespace(timeout=0.1)
        return True

    def close(self):
        self.socket = None

    def read_holding_registers(self, start, count, slave):
        self.requests.append(("read", slave, self.baudrate, start))
        board = self.boards.get(slave)
        if board is None or (board["rate"], board["parity"]) != (self.baudrate, self.parity):
            return FakeResult(error=True)
        if start == BAUD_REGISTER:
            return FakeResult([board["code"]])
        return FakeResult([0] * count)

    def write_registers(self, start, values, slave):
        self.requests.append(("write", slave, self.baudrate, start, values))
        board = self.boards.get(slave)
        if self.fail_writes or board is None or (board["rate"], board["parity"]) != (self.baudrate, self.parity):
            return FakeResult(error=True)
        if start == BAUD_REGISTER and not self.ignore_writes:
            board["code"] = values[0]
        return FakeResult()


class BaudDetectionTests(unittest.TestCase):
    def setUp(self):
        FakeSerialClient.boards = {}
        FakeSerialClient.requests = []
        FakeSerialClient.parities = []
        FakeSerialClient.fail_writes = False
        FakeSerialClient.ignore_writes = False
        self.client_patch = patch("app.modbus_master.ModbusSerialClient", FakeSerialClient)
        self.client_patch.start()
        self.addCleanup(self.client_patch.stop)
        self.master = ModbusMaster("test")
        self.master.open()
        self.addCleanup(self.master.close)

    def test_detects_9600_and_uses_it_until_power_cycle(self):
        FakeSerialClient.boards[1] = {"rate": 9600, "parity": "N", "code": 3}
        self.master.add_board(1)
        self.assertIsNone(self.master.board_baudrate(1))
        self.master.detect_board(1)
        self.assertEqual(self.master.board_baudrate(1), 9600)
        self.assertEqual(FakeSerialClient.requests[:3], [
            ("read", 1, 115200, BAUD_REGISTER),
            ("read", 1, 9600, BAUD_REGISTER),
            ("write", 1, 9600, BAUD_REGISTER, [7]),
        ])
        self.assertEqual(self.master.read_holding_registers(1, 192, 1), [0])
        self.assertEqual(FakeSerialClient.requests[-1][2], 9600)

        FakeSerialClient.boards[1]["rate"] = 115200
        for _ in range(FAILURES_BEFORE_DETECTION):
            with self.assertRaises(ModbusMasterError):
                self.master.read_holding_registers(1, 192, 1)
            self.assertIsNone(self.master.board_baudrate(1))
        self.assertEqual(self.master.read_holding_registers(1, 192, 1), [0])
        self.assertEqual(self.master.board_baudrate(1), 115200)
        self.assertEqual(FakeSerialClient.requests[-1][2], 115200)
        self.assertEqual(sum(r[0] == "write" for r in FakeSerialClient.requests), 1)

    def test_shared_bus_replacement(self):
        FakeSerialClient.boards = {
            1: {"rate": 115200, "parity": "N", "code": 7},
            2: {"rate": 38400, "parity": "N", "code": 5},
        }
        self.master.add_board(1)
        self.master.add_board(2)
        self.master.detect_board(1)
        self.master.detect_board(2)
        self.master.read_holding_registers(1, 192, 1)
        self.master.read_holding_registers(2, 192, 1)
        self.assertEqual([r[2] for r in FakeSerialClient.requests[-2:]], [115200, 38400])
        FakeSerialClient.boards[1] = {"rate": 9600, "parity": "N", "code": 3}
        for _ in range(FAILURES_BEFORE_DETECTION):
            with self.assertRaises(ModbusMasterError):
                self.master.read_holding_registers(1, 192, 1)
        self.master.read_holding_registers(1, 192, 1)
        self.master.read_holding_registers(2, 192, 1)
        self.assertEqual(FakeSerialClient.boards[1]["code"], 7)
        self.assertEqual(FakeSerialClient.requests[-1][2], 38400)

    def test_no_response_does_not_write_and_retries_are_throttled(self):
        self.master.add_board(1)
        with self.assertRaises(ModbusMasterError):
            self.master.detect_board(1)
        self.assertEqual([r[2] for r in FakeSerialClient.requests], list(BAUDRATES))
        with self.assertRaises(ModbusMasterError):
            self.master.read_holding_registers(1, 192, 1)
        self.assertEqual(len(FakeSerialClient.requests), len(BAUDRATES))

    def test_rejects_bad_code_and_write_failure(self):
        FakeSerialClient.boards[1] = {"rate": 115200, "parity": "N", "code": 8}
        self.master.add_board(1)
        with self.assertRaisesRegex(ModbusMasterError, "invalid baud rate code"):
            self.master.detect_board(1)
        self.assertFalse(any(r[0] == "write" for r in FakeSerialClient.requests))
        FakeSerialClient.boards[1]["code"] = 3
        FakeSerialClient.fail_writes = True
        with self.assertRaisesRegex(ModbusMasterError, "Write holding registers failed"):
            self.master.detect_board(1)

    def test_unstored_setting_is_not_treated_as_success(self):
        FakeSerialClient.boards[1] = {"rate": 9600, "parity": "N", "code": 3}
        FakeSerialClient.ignore_writes = True
        self.master.add_board(1)
        with self.assertRaisesRegex(ModbusMasterError, "did not store"):
            self.master.detect_board(1)
        with self.assertRaisesRegex(ModbusMasterError, "Waiting to retry"):
            self.master.read_holding_registers(1, 192, 1)

    def test_no_parity_is_used_for_all_rates(self):
        FakeSerialClient.boards[1] = {"rate": 38400, "parity": "N", "code": 5}
        self.master.add_board(1)
        self.master.detect_board(1)
        self.assertEqual(self.master.board_baudrate(1), 38400)
        self.assertTrue(FakeSerialClient.parities)
        self.assertTrue(all(parity == "N" for parity in FakeSerialClient.parities))

    def test_pending_setting_still_warns_after_restart(self):
        FakeSerialClient.boards[1] = {"rate": 9600, "parity": "N", "code": 7}
        self.master.add_board(1)
        with self.assertLogs("app.modbus_master", level="WARNING") as logs:
            self.master.detect_board(1)
        self.assertIn("power-cycle", logs.output[0])
        self.assertFalse(any(r[0] == "write" for r in FakeSerialClient.requests))

    def test_replacement_at_same_speed_is_configured(self):
        FakeSerialClient.boards[1] = {"rate": 9600, "parity": "N", "code": 7}
        self.master.add_board(1)
        with patch("app.modbus_master.time.monotonic", return_value=100) as clock:
            self.master.detect_board(1)
            FakeSerialClient.boards[1] = {"rate": 9600, "parity": "N", "code": 3}
            clock.return_value += SETTINGS_CHECK_INTERVAL_S
            self.master.read_holding_registers(1, 192, 1)
        self.assertEqual(FakeSerialClient.boards[1]["code"], 7)

    def test_duplicate_address_rejected(self):
        self.master.add_board(1)
        with self.assertRaisesRegex(ModbusMasterError, "Duplicate"):
            self.master.add_board(1)


class PymodbusIntegrationTests(unittest.TestCase):
    def test_real_client_frames_detection_and_configuration(self):
        state = {"code": 3, "writes": []}

        class SerialPort:
            is_open = True

            def __init__(self, baudrate, timeout):
                self.baudrate = baudrate
                self.timeout = timeout
                self.incoming = b""

            @property
            def in_waiting(self):
                return len(self.incoming)

            def close(self):
                self.is_open = False

            def read(self, size):
                result, self.incoming = self.incoming[:size], self.incoming[size:]
                return result

            def write(self, data):
                if self.baudrate == 9600:
                    address = int.from_bytes(data[2:4], "big")
                    if data[1] == 3:
                        values = [state["code"]] if address == BAUD_REGISTER else [0]
                        response = ReadHoldingRegistersResponse(values, slave=data[0])
                    else:
                        values = [int.from_bytes(data[7:9], "big")]
                        state["writes"].append((address, values))
                        state["code"] = values[0]
                        response = WriteMultipleRegistersResponse(address, 1, slave=data[0])
                    self.incoming = ModbusRtuFramer(ClientDecoder()).buildPacket(response)
                return len(data)

        def open_port(_port, **kwargs):
            return SerialPort(kwargs["baudrate"], kwargs["timeout"])

        with patch("serial.serial_for_url", side_effect=open_port):
            master = ModbusMaster("test")
            master.open()
            try:
                master.add_board(1)
                master.detect_board(1)
                self.assertEqual(state["writes"], [(BAUD_REGISTER, [7])])
                self.assertEqual(master.read_holding_registers(1, 192, 1), [0])
            finally:
                master.close()


if __name__ == "__main__":
    unittest.main()
