"""Entry point for the Modbus IO (Eletechsup) add-on.

Reads the add-on options, opens the shared Modbus RTU serial connection,
connects to the configured MQTT broker, publishes MQTT discovery configs for
each board's inputs (binary_sensor) and outputs (switch) - or `button`/`light`
for points overridden via the `entities` option - and polls each board on its
own background thread in parallel.
"""
from __future__ import annotations

import json
import logging
import os
import re
import signal
import sys
import threading
import time
from types import FrameType

import paho.mqtt.client as mqtt

from .button import ButtonDetector
from .const import ENTITY_TYPE_BUTTON, ENTITY_TYPE_LIGHT, OPTIONS_FILE
from .cover import CoverController
from .io_board import DUMMY_PORT, IoBoard
from .modbus_master import ModbusMaster, ModbusMasterError
from .mqtt_io import BoardEntities, CoverEntities, dumps

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
_LOGGER = logging.getLogger("modbusio")

_POINT_RE = re.compile(r"^(input|output)-(\d+)$")
_POLL_EXCEPTION_TIMEOUT = 2  # seconds to wait after an exception during polling


def _load_options() -> dict:
    with open(OPTIONS_FILE, encoding="utf-8") as handle:
        return json.load(handle)


def _log_serial_devices() -> None:
    """Log available stable serial device paths to help diagnose port config."""
    by_path_dir = "/dev/serial/by-path"
    try:
        devices = sorted(os.listdir(by_path_dir))
    except OSError as err:
        _LOGGER.info("No serial devices found in %s (%s)", by_path_dir, err)
        return
    if devices:
        _LOGGER.info("Available serial devices in %s: %s", by_path_dir, ", ".join(devices))
    else:
        _LOGGER.info("No serial devices found in %s", by_path_dir)


def _mqtt_settings(options: dict) -> tuple[str, int, str | None, str | None]:
    """MQTT connection info: env vars set by run.sh (Supervisor service or
    manual fallback) take precedence over the raw add-on options."""
    host = os.environ.get("MQTT_HOST") or options.get("mqtt_host")
    port = int(os.environ.get("MQTT_PORT") or options.get("mqtt_port") or 1883)
    username = os.environ.get("MQTT_USERNAME") or options.get("mqtt_username") or None
    password = os.environ.get("MQTT_PASSWORD") or options.get("mqtt_password") or None
    if not host:
        raise ModbusMasterError("No MQTT broker configured (Supervisor service unavailable and mqtt_host is empty)")
    _LOGGER.info(
        "MQTT broker: %s:%d (username=%s, password=%s)",
        host,
        port,
        username or "<none>",
        "<set>" if password else "<none>",
    )
    return host, port, username, password


def _parse_entity_overrides(
    options: dict,
) -> tuple[dict[tuple[str, int], str | None], dict[tuple[str, int], str | None]]:
    """Parse the `entities` option into per-point button/light overrides.

    Keys are (board_name, 0-based index); values are the custom entity name
    (or None for the default generated name). Unlisted points keep the
    default binary_sensor (input) / switch (output) entity.
    """
    button_overrides: dict[tuple[str, int], str | None] = {}
    light_overrides: dict[tuple[str, int], str | None] = {}
    for entity_config in options.get("entities", []):
        match = _POINT_RE.match(entity_config["point"])
        if not match:
            _LOGGER.warning("Ignoring entity %r: invalid point %r", entity_config.get("name"), entity_config["point"])
            continue
        kind = match.group(1)
        key = (entity_config["board"], int(match.group(2)) - 1)
        name = entity_config.get("name") or None
        entity_type = entity_config["type"]
        if entity_type == ENTITY_TYPE_BUTTON and kind == "input":
            button_overrides[key] = name
        elif entity_type == ENTITY_TYPE_LIGHT and kind == "output":
            light_overrides[key] = name
        else:
            _LOGGER.warning(
                "Ignoring entity %r: type %r is not valid for point %r",
                name, entity_type, entity_config["point"],
            )
    return button_overrides, light_overrides


def _build_boards(options: dict) -> tuple[list[IoBoard], list[ModbusMaster]]:
    """Build boards, opening one shared bus per serial port.

    A `dummy` port never opens a bus at all - the board gets no master, so
    `IoBoard` runs it in simulation instead.
    """
    masters: dict[str, ModbusMaster] = {}
    boards: list[IoBoard] = []
    for board_config in options.get("boards", []):
        port = board_config["port"]
        master: ModbusMaster | None = None
        if port != DUMMY_PORT:
            if board_config.get("parity", "N") != "N":
                _LOGGER.warning("Board %s: configured parity is ignored; the add-on uses no parity", board_config["name"])
            master = masters.get(port)
            if master is None:
                master = ModbusMaster(port=port)
                master.open()
                masters[port] = master
            master.add_board(board_config["address"])
            try:
                master.detect_board(board_config["address"])
            except ModbusMasterError as err:
                _LOGGER.warning("Board %s: %s", board_config["name"], err)
        boards.append(
            IoBoard(
                board_config["name"],
                master,
                board_config["address"],
                board_config["type"],
                board_config["mode"],
                board_config["poll_interval_ms"],
            )
        )
    return boards, list(masters.values())


def _build_covers(
    options: dict, boards_by_name: dict[str, IoBoard]
) -> tuple[list[dict], dict[str, set[int]]]:
    """Parse the `covers` option, resolving each cover's board and claiming its
    two output points so they're skipped by the default switch/light entities."""
    covers: list[dict] = []
    claimed_outputs: dict[str, set[int]] = {}
    for cover_config in options.get("covers", []):
        board = boards_by_name.get(cover_config["board"])
        if board is None:
            _LOGGER.warning("Ignoring cover %r: unknown board %r", cover_config["name"], cover_config["board"])
            continue
        if board.mode not in ("output", "input_output"):
            _LOGGER.warning(
                "Ignoring cover %r: board %r mode %r cannot drive outputs",
                cover_config["name"], board.name, board.mode,
            )
            continue
        first_index = cover_config["output_first"] - 1
        second_index = cover_config["output_second"] - 1
        if not (0 <= first_index < board.io_count) or not (0 <= second_index < board.io_count):
            _LOGGER.warning(
                "Ignoring cover %r: output_first/output_second out of range for board %r (%d points)",
                cover_config["name"], board.name, board.io_count,
            )
            continue
        covers.append({"config": cover_config, "board": board, "first_index": first_index, "second_index": second_index})
        claimed_outputs.setdefault(board.name, set()).update({first_index, second_index})
    return covers, claimed_outputs


def main() -> None:
    options = _load_options()
    _log_serial_devices()

    try:
        boards, masters = _build_boards(options)
    except ModbusMasterError as err:
        _LOGGER.error("%s", err)
        sys.exit(1)

    entities = {board.name: BoardEntities(board) for board in boards}
    discovery_prefix = options.get("discovery_prefix", "homeassistant")
    button_overrides, light_overrides = _parse_entity_overrides(options)
    covers, claimed_outputs = _build_covers(options, {board.name: board for board in boards})

    try:
        mqtt_host, mqtt_port, mqtt_username, mqtt_password = _mqtt_settings(options)
    except ModbusMasterError as err:
        _LOGGER.error("%s", err)
        sys.exit(1)

    client = mqtt.Client()
    if mqtt_username:
        client.username_pw_set(mqtt_username, mqtt_password)

    output_topics: dict[str, tuple[IoBoard, int]] = {}

    cover_entities: list[CoverEntities] = []
    cover_command_topics: dict[str, CoverController] = {}
    cover_set_position_topics: dict[str, CoverController] = {}
    for cover in covers:
        cover_config = cover["config"]
        board_entities = entities[cover["board"].name]
        cover_ent = CoverEntities(board_entities, cover_config["name"])

        def _on_state(state: str, cover_ent: CoverEntities = cover_ent) -> None:
            client.publish(cover_ent.state_topic, state, retain=False)

        def _on_position(position: int, cover_ent: CoverEntities = cover_ent) -> None:
            client.publish(cover_ent.position_topic, str(position), retain=False)

        controller = CoverController(
            cover_config["name"],
            cover["board"],
            cover["first_index"],
            cover["second_index"],
            cover_config["control_mode"],
            cover_config["open_time_s"],
            _on_state,
            _on_position,
        )
        cover_entities.append(cover_ent)
        cover_command_topics[cover_ent.command_topic] = controller
        cover_set_position_topics[cover_ent.set_position_topic] = controller

    long_press_s = options.get("long_press_time_ms", 1000) / 1000
    double_click_s = options.get("double_click_time_ms", 300) / 1000
    button_detectors: dict[tuple[str, int], ButtonDetector] = {}
    for board_name, index in button_overrides:
        board_entities = entities[board_name]

        def _on_state(state: str, board_entities: BoardEntities = board_entities, index: int = index) -> None:
            client.publish(board_entities.input_button_topic(index), state, retain=False)

        button_detectors[(board_name, index)] = ButtonDetector(long_press_s, double_click_s, _on_state)

    discovery_wildcard = f"{discovery_prefix}/+/modbusio/+/config"
    sync_topic = "modbusio/_discovery_sync"
    active_discovery_topics: set[str] = set()
    for board in boards:
        board_entities = entities[board.name]
        active_discovery_topics.add(board_entities.read_time_discovery(discovery_prefix)[0])
        active_discovery_topics.add(board_entities.write_time_discovery(discovery_prefix)[0])
        active_discovery_topics.add(board_entities.baudrate_discovery(discovery_prefix)[0])
        if board.mode in ("input", "input_output"):
            for index in range(board.io_count):
                if (board.name, index) in button_overrides:
                    active_discovery_topics.add(
                        board_entities.input_button_discovery(
                            discovery_prefix, index, button_overrides[(board.name, index)]
                        )[0]
                    )
                else:
                    active_discovery_topics.add(board_entities.input_discovery(discovery_prefix, index)[0])
        if board.mode in ("output", "input_output"):
            claimed = claimed_outputs.get(board.name, set())
            for index in range(board.io_count):
                if index in claimed:
                    continue
                if (board.name, index) in light_overrides:
                    active_discovery_topics.add(
                        board_entities.output_light_discovery(
                            discovery_prefix, index, light_overrides[(board.name, index)]
                        )[0]
                    )
                else:
                    active_discovery_topics.add(board_entities.output_discovery(discovery_prefix, index)[0])
    for cover_ent in cover_entities:
        active_discovery_topics.add(cover_ent.discovery(discovery_prefix)[0])

    state_lock = threading.Lock()
    stale_discovery_topics: set[str] = set()
    discovery_published = False
    discovery_timer: threading.Timer | None = None

    def _is_discovery_topic(topic: str) -> bool:
        return (
            topic.startswith(f"{discovery_prefix}/")
            and "/modbusio/" in topic
            and topic.endswith("/config")
        )

    def finish_discovery() -> None:
        nonlocal discovery_published, discovery_timer
        with state_lock:
            if discovery_published:
                return
            discovery_published = True
            if discovery_timer is not None:
                discovery_timer.cancel()
                discovery_timer = None
            client.unsubscribe(discovery_wildcard)
            client.unsubscribe(sync_topic)
            for stale_topic in sorted(stale_discovery_topics):
                _LOGGER.info("Removing stale MQTT discovery topic: %s", stale_topic)
                client.publish(stale_topic, "", retain=True)
            stale_discovery_topics.clear()

            _LOGGER.info("Connected to MQTT broker, publishing %d board(s)", len(boards))
            for board in boards:
                board_entities = entities[board.name]
                client.publish(board_entities.availability_topic, "online", retain=True)

                topic, payload = board_entities.read_time_discovery(discovery_prefix)
                client.publish(topic, dumps(payload), retain=True)
                topic, payload = board_entities.write_time_discovery(discovery_prefix)
                client.publish(topic, dumps(payload), retain=True)
                topic, payload = board_entities.baudrate_discovery(discovery_prefix)
                client.publish(topic, dumps(payload), retain=True)
                baudrate = board.baudrate
                client.publish(board_entities.baudrate_topic, str(baudrate) if baudrate is not None else "unknown", retain=True)

                if board.mode in ("input", "input_output"):
                    for index in range(board.io_count):
                        button_name = button_overrides.get((board.name, index))
                        if (board.name, index) in button_overrides:
                            topic, payload = board_entities.input_button_discovery(discovery_prefix, index, button_name)
                            client.publish(topic, dumps(payload), retain=True)
                            client.publish(board_entities.input_button_topic(index), "none", retain=True)
                        else:
                            topic, payload = board_entities.input_discovery(discovery_prefix, index)
                            client.publish(topic, dumps(payload), retain=True)
                            client.publish(board_entities.input_topic(index), "OFF", retain=True)

                if board.mode in ("output", "input_output"):
                    claimed = claimed_outputs.get(board.name, set())
                    for index in range(board.io_count):
                        if index in claimed:
                            continue
                        light_name = light_overrides.get((board.name, index))
                        if (board.name, index) in light_overrides:
                            topic, payload = board_entities.output_light_discovery(discovery_prefix, index, light_name)
                        else:
                            topic, payload = board_entities.output_discovery(discovery_prefix, index)
                        client.publish(topic, dumps(payload), retain=True)
                        client.publish(board_entities.output_state_topic(index), "OFF", retain=True)
                        command_topic = board_entities.output_command_topic(index)
                        output_topics[command_topic] = (board, index)
                        client.subscribe(command_topic)

            for cover_ent in cover_entities:
                topic, payload = cover_ent.discovery(discovery_prefix)
                client.publish(topic, dumps(payload), retain=True)
                client.subscribe(cover_ent.command_topic)
                client.subscribe(cover_ent.set_position_topic)

    def on_connect(client: mqtt.Client, _userdata, _flags, _rc) -> None:
        nonlocal discovery_published, discovery_timer
        if _rc != 0:
            _LOGGER.error("MQTT connection failed with code %s", _rc)
            return
        with state_lock:
            discovery_published = False
            stale_discovery_topics.clear()
            if discovery_timer is not None:
                discovery_timer.cancel()
            discovery_timer = threading.Timer(1.0, finish_discovery)
            discovery_timer.daemon = True
            discovery_timer.start()
        client.subscribe(discovery_wildcard)
        client.subscribe(sync_topic)
        client.publish(sync_topic, "1", retain=False)

    def on_message(client: mqtt.Client, _userdata, message: mqtt.MQTTMessage) -> None:
        if message.topic == sync_topic:
            finish_discovery()
            return
        if _is_discovery_topic(message.topic):
            with state_lock:
                if (
                    not discovery_published
                    and message.retain
                    and message.payload
                    and message.topic not in active_discovery_topics
                ):
                    stale_discovery_topics.add(message.topic)
            return

        payload = message.payload.decode("utf-8")

        cover_controller = cover_command_topics.get(message.topic)
        if cover_controller is not None:
            cover_controller.handle_command(payload)
            return
        cover_controller = cover_set_position_topics.get(message.topic)
        if cover_controller is not None:
            cover_controller.handle_set_position(payload)
            return

        target = output_topics.get(message.topic)
        if target is None:
            return
        board, index = target
        value = payload.strip().upper() == "ON"
        board.set_output(index, value)
        client.publish(entities[board.name].output_state_topic(index), "ON" if value else "OFF", retain=True)

    client.on_connect = on_connect
    client.on_message = on_message

    stop_event = threading.Event()

    def poll_loop(board: IoBoard) -> None:
        board_entities = entities[board.name]
        last_io_time_publish = 0.0
        last_baudrate_publish = 0.0
        while not stop_event.is_set():
            previous_inputs = list(board.inputs)
            try:
                changed = board.poll()
            except ModbusMasterError as err:
                _LOGGER.warning("Board %s poll failed: %s", board.name, err)
            except Exception as err:
                _LOGGER.error("Unexpected error while polling board %s: %s", board.name, err, exc_info=True)
                stop_event.wait(_POLL_EXCEPTION_TIMEOUT)
            else:
                if changed:
                    for index, value in enumerate(board.inputs):
                        detector = button_detectors.get((board.name, index))
                        if detector is not None:
                            if value != previous_inputs[index]:
                                detector.handle_edge(value)
                        else:
                            client.publish(board_entities.input_topic(index), "ON" if value else "OFF", retain=True)
                now = time.monotonic()
                if now - last_io_time_publish >= 1:
                    client.publish(board_entities.read_time_topic, f"{board.average_read_time_ms:.1f}", retain=False)
                    client.publish(board_entities.write_time_topic, f"{board.average_write_time_ms:.1f}", retain=False)
                    last_io_time_publish = now
            now = time.monotonic()
            if now - last_baudrate_publish >= 1:
                baudrate = board.baudrate
                client.publish(board_entities.baudrate_topic, str(baudrate) if baudrate is not None else "unknown", retain=True)
                last_baudrate_publish = now
            stop_event.wait(board.poll_interval)

    def handle_shutdown(_signum: int, _frame: FrameType | None) -> None:
        _LOGGER.info("Shutting down")
        stop_event.set()
        if discovery_timer is not None:
            discovery_timer.cancel()
        for board_entities in entities.values():
            client.publish(board_entities.availability_topic, "offline", retain=True)
        client.disconnect()
        for master in masters:
            master.close()
        sys.exit(0)

    signal.signal(signal.SIGTERM, handle_shutdown)
    signal.signal(signal.SIGINT, handle_shutdown)

    client.connect(mqtt_host, mqtt_port)

    # One thread per board so a slow/unresponsive board can't delay the others;
    # actual bus access is still serialized by the ModbusMaster's lock.
    for board in boards:
        threading.Thread(target=poll_loop, name=f"modbusio_poll_{board.name}", args=(board,), daemon=True).start()

    client.loop_forever()


if __name__ == "__main__":
    main()
