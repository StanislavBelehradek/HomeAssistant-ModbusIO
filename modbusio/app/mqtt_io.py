"""MQTT discovery entities for a Modbus IO board.

Exposes inputs as `binary_sensor` entities and outputs as `switch` entities
using the built-in MQTT integration (no custom Home Assistant component
required - same approach as the uDMX add-on's `light.mqtt` entities).
"""
from __future__ import annotations

import json
import re
from typing import Any

from .const import BUTTON_STATES
from .io_board import IoBoard

_SLUG_RE = re.compile(r"[^a-z0-9]+")


def _slugify(name: str) -> str:
    return _SLUG_RE.sub("_", name.lower()).strip("_")


def dumps(payload: dict[str, Any]) -> str:
    return json.dumps(payload)


class BoardEntities:
    """Builds MQTT discovery configs and topics for one board's I/O points."""

    def __init__(self, board: IoBoard) -> None:
        self.board = board
        self.slug = _slugify(board.name)
        self.availability_topic = f"modbusio/{self.slug}/status"
        self.read_time_topic = f"modbusio/{self.slug}/read_time"
        self.write_time_topic = f"modbusio/{self.slug}/write_time"
        self.baudrate_topic = f"modbusio/{self.slug}/baudrate"

    def input_topic(self, index: int) -> str:
        return f"modbusio/{self.slug}/input/{index + 1}/state"

    def output_command_topic(self, index: int) -> str:
        return f"modbusio/{self.slug}/output/{index + 1}/set"

    def output_state_topic(self, index: int) -> str:
        return f"modbusio/{self.slug}/output/{index + 1}/state"

    def input_discovery(self, discovery_prefix: str, index: int) -> tuple[str, dict[str, Any]]:
        object_id = f"{self.slug}_input_{index + 1}"
        topic = f"{discovery_prefix}/binary_sensor/modbusio/{object_id}/config"
        payload = {
            "name": f"{self.board.name} Input {index + 1}",
            "unique_id": f"modbusio_{object_id}",
            "object_id": object_id,
            "state_topic": self.input_topic(index),
            "payload_on": "ON",
            "payload_off": "OFF",
            "availability_topic": self.availability_topic,
            "device": self.device_info(),
        }
        return topic, payload

    def output_discovery(self, discovery_prefix: str, index: int) -> tuple[str, dict[str, Any]]:
        object_id = f"{self.slug}_output_{index + 1}"
        topic = f"{discovery_prefix}/switch/modbusio/{object_id}/config"
        payload = {
            "name": f"{self.board.name} Output {index + 1}",
            "unique_id": f"modbusio_{object_id}",
            "object_id": object_id,
            "command_topic": self.output_command_topic(index),
            "state_topic": self.output_state_topic(index),
            "payload_on": "ON",
            "payload_off": "OFF",
            "availability_topic": self.availability_topic,
            "device": self.device_info(),
        }
        return topic, payload

    def input_button_topic(self, index: int) -> str:
        return f"modbusio/{self.slug}/input/{index + 1}/button"

    def input_button_discovery(
        self, discovery_prefix: str, index: int, name: str | None = None
    ) -> tuple[str, dict[str, Any]]:
        object_id = f"{self.slug}_input_{index + 1}_button"
        topic = f"{discovery_prefix}/sensor/modbusio/{object_id}/config"
        payload = {
            "name": name or f"{self.board.name} Input {index + 1} Button",
            "unique_id": f"modbusio_{object_id}",
            "object_id": object_id,
            "state_topic": self.input_button_topic(index),
            "device_class": "enum",
            "options": BUTTON_STATES,
            "availability_topic": self.availability_topic,
            "device": self.device_info(),
        }
        return topic, payload

    def output_light_discovery(
        self, discovery_prefix: str, index: int, name: str | None = None
    ) -> tuple[str, dict[str, Any]]:
        object_id = f"{self.slug}_output_{index + 1}_light"
        topic = f"{discovery_prefix}/light/modbusio/{object_id}/config"
        payload = {
            "name": name or f"{self.board.name} Output {index + 1}",
            "unique_id": f"modbusio_{object_id}",
            "object_id": object_id,
            "command_topic": self.output_command_topic(index),
            "state_topic": self.output_state_topic(index),
            "payload_on": "ON",
            "payload_off": "OFF",
            "availability_topic": self.availability_topic,
            "device": self.device_info(),
        }
        return topic, payload

    def io_time_discovery(self, discovery_prefix: str, kind: str, name: str, state_topic: str) -> tuple[str, dict[str, Any]]:
        object_id = f"{self.slug}_{kind}"
        topic = f"{discovery_prefix}/sensor/modbusio/{object_id}/config"
        payload = {
            "name": f"{self.board.name} {name}",
            "unique_id": f"modbusio_{object_id}",
            "object_id": object_id,
            "state_topic": state_topic,
            "unit_of_measurement": "ms",
            "device_class": "duration",
            "state_class": "measurement",
            "entity_category": "diagnostic",
            "availability_topic": self.availability_topic,
            "device": self.device_info(),
        }
        return topic, payload

    def read_time_discovery(self, discovery_prefix: str) -> tuple[str, dict[str, Any]]:
        return self.io_time_discovery(discovery_prefix, "read_time", "Modbus Read Time", self.read_time_topic)

    def write_time_discovery(self, discovery_prefix: str) -> tuple[str, dict[str, Any]]:
        return self.io_time_discovery(discovery_prefix, "write_time", "Modbus Write Time", self.write_time_topic)

    def baudrate_discovery(self, discovery_prefix: str) -> tuple[str, dict[str, Any]]:
        object_id = f"{self.slug}_baudrate"
        topic = f"{discovery_prefix}/sensor/modbusio/{object_id}/config"
        payload = {
            "name": f"{self.board.name} Modbus Baud Rate",
            "unique_id": f"modbusio_{object_id}",
            "object_id": object_id,
            "state_topic": self.baudrate_topic,
            "unit_of_measurement": "baud",
            "entity_category": "diagnostic",
            "availability_topic": self.availability_topic,
            "device": self.device_info(),
        }
        return topic, payload

    def device_info(self) -> dict[str, Any]:
        return {
            "identifiers": [f"modbusio_{self.slug}"],
            "name": self.board.name,
            "manufacturer": "Eletechsup",
            "model": self.board.board_type,
        }


class CoverEntities:
    """Builds MQTT discovery config and topics for one `cover` entity."""

    def __init__(self, board_entities: BoardEntities, name: str) -> None:
        self._board_entities = board_entities
        self.name = name
        self.slug = _slugify(name)

    @property
    def command_topic(self) -> str:
        return f"modbusio/{self._board_entities.slug}/cover/{self.slug}/set"

    @property
    def state_topic(self) -> str:
        return f"modbusio/{self._board_entities.slug}/cover/{self.slug}/state"

    @property
    def position_topic(self) -> str:
        return f"modbusio/{self._board_entities.slug}/cover/{self.slug}/position"

    @property
    def set_position_topic(self) -> str:
        return f"modbusio/{self._board_entities.slug}/cover/{self.slug}/set_position"

    def discovery(self, discovery_prefix: str) -> tuple[str, dict[str, Any]]:
        object_id = f"{self._board_entities.slug}_cover_{self.slug}"
        topic = f"{discovery_prefix}/cover/modbusio/{object_id}/config"
        payload = {
            "name": self.name,
            "unique_id": f"modbusio_{object_id}",
            "object_id": object_id,
            "command_topic": self.command_topic,
            "state_topic": self.state_topic,
            "position_topic": self.position_topic,
            "set_position_topic": self.set_position_topic,
            "payload_open": "OPEN",
            "payload_close": "CLOSE",
            "payload_stop": "STOP",
            "position_open": 100,
            "position_closed": 0,
            "optimistic": True,
            "availability_topic": self._board_entities.availability_topic,
            "device": self._board_entities.device_info(),
        }
        return topic, payload
