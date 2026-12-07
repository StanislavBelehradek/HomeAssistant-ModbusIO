import importlib
import json
import sys
import types
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "modbusio"))

from app.io_board import IoBoard
from app.modbus_master import ModbusMasterError
from app.mqtt_io import BoardEntities


def import_main():
    paho = types.ModuleType("paho")
    paho.__path__ = []
    mqtt_package = types.ModuleType("paho.mqtt")
    mqtt_package.__path__ = []
    mqtt_client = types.ModuleType("paho.mqtt.client")
    paho.mqtt = mqtt_package
    mqtt_package.client = mqtt_client
    with patch.dict(sys.modules, {
        "paho": paho, "paho.mqtt": mqtt_package, "paho.mqtt.client": mqtt_client,
    }):
        return importlib.import_module("app.main")


class BaudrateSensorTests(unittest.TestCase):
    def test_dummy_board_is_unknown_and_discovery_is_diagnostic(self):
        board = IoBoard("Test Board", None, 1, "M23IOA08", "input_output", 100)
        entities = BoardEntities(board)
        topic, payload = entities.baudrate_discovery("homeassistant")
        self.assertIsNone(board.baudrate)
        self.assertEqual(topic, "homeassistant/sensor/modbusio/test_board_baudrate/config")
        self.assertEqual(payload["state_topic"], "modbusio/test_board/baudrate")
        self.assertEqual(payload["unit_of_measurement"], "baud")
        self.assertEqual(payload["entity_category"], "diagnostic")
        self.assertEqual(payload["device"]["identifiers"], ["modbusio_test_board"])

    def test_mqtt_publishes_speed_changes_failure_and_reconnect(self):
        main = import_main()

        class Board:
            name = "Test Board"
            board_type = "M23IOA08"
            mode = "output"
            io_count = 0
            inputs = []
            poll_interval = 0.1
            average_read_time_ms = 0.0
            average_write_time_ms = 0.0
            baudrate = 9600

            def poll(self):
                if self.baudrate == 9600:
                    self.baudrate = 115200
                    return False
                self.baudrate = None
                raise ModbusMasterError("connection lost")

        board = Board()
        client = Mock()
        event = Mock()
        event.is_set.side_effect = [False, False, True]
        threads = []

        def thread_factory(*, target, args, **_kwargs):
            threads.append((target, args))
            return Mock()

        def run_loop():
            client.on_connect(client, None, None, 0)
            target, args = threads[0]
            target(*args)
            client.on_connect(client, None, None, 0)

        client.loop_forever.side_effect = run_loop
        with patch.object(main, "_load_options", return_value={}), \
                patch.object(main, "_log_serial_devices"), \
                patch.object(main, "_build_boards", return_value=([board], [])), \
                patch.object(main, "_mqtt_settings", return_value=("broker", 1883, None, None)), \
                patch.object(main.mqtt, "Client", return_value=client, create=True), \
                patch.object(main.threading, "Event", return_value=event), \
                patch.object(main.threading, "Thread", side_effect=thread_factory), \
                patch.object(main.signal, "signal"), \
                patch.object(main.time, "monotonic", side_effect=[100, 100, 102]):
            main.main()

        state_calls = [
            call for call in client.publish.call_args_list
            if call.args[0] == "modbusio/test_board/baudrate"
        ]
        self.assertEqual([call.args[1] for call in state_calls], ["9600", "115200", "unknown", "unknown"])
        self.assertTrue(all(call.kwargs["retain"] for call in state_calls))
        discovery = [
            json.loads(call.args[1]) for call in client.publish.call_args_list
            if call.args[0] == "homeassistant/sensor/modbusio/test_board_baudrate/config"
        ]
        self.assertEqual(len(discovery), 2)
        self.assertEqual(discovery[0]["state_topic"], "modbusio/test_board/baudrate")

    def test_build_boards_without_baud_or_parity_configuration(self):
        main = import_main()
        board_config = {
            "name": "First", "port": "serial", "address": 1,
            "type": "M23IOA08", "mode": "input_output", "poll_interval_ms": 100,
        }
        second = dict(board_config, name="Second", address=2, baudrate=4800, parity="E")
        simulated = dict(board_config, name="Dummy", port="dummy")
        with patch.object(main, "ModbusMaster") as master_type:
            with self.assertLogs("modbusio", level="WARNING") as logs:
                boards, masters = main._build_boards({"boards": [board_config, second, simulated]})
        master_type.assert_called_once_with(port="serial")
        master = master_type.return_value
        self.assertEqual([call.args for call in master.add_board.call_args_list], [(1,), (2,)])
        self.assertEqual([call.args for call in master.detect_board.call_args_list], [(1,), (2,)])
        self.assertEqual(masters, [master])
        self.assertEqual([board.address for board in boards], [1, 2, 1])
        self.assertIn("uses no parity", logs.output[0])


if __name__ == "__main__":
    unittest.main()
