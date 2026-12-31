"""Exercise the MQTT bridge with python-dali and a simulated PRU peer.

Normally the peer uses a real Linux SOCK_SEQPACKET socket. Set
DALI2MQTT_TEST_IN_MEMORY=1 only in a sandbox that prohibits sockets.
That mode replaces SocketTransport but still uses the real dalibb driver.
"""

import json
import os
import socket
import struct
import threading
import time
from contextlib import contextmanager
from types import SimpleNamespace
from unittest import mock

import paho.mqtt.client as mqtt
import pytest
from dali.command import Command
from dali.frame import ForwardFrame
from dali.gear import general as gear

from dali2mqtt import dali2mqtt as bridge
from dali2mqtt.devicesnamesconfig import DevicesNamesConfig

dalibb = pytest.importorskip("dalibb")
from dalibb.protocol import decode_event


class SimulatedGear:
    """One addressed ballast; everything else gives no backward response."""

    def __init__(self):
        self.level = 100
        self.commands = []
        self.reject_next = False

    def handle(self, packet):
        code, bits, value = struct.unpack("<III", packet)
        assert (code, bits) == (8, 16)
        cmd = Command.from_frame(ForwardFrame(bits, value))
        self.commands.append(cmd)
        if self.reject_next:
            self.reject_next = False
            return [struct.pack("<I", 19)]  # eDaliTxCollision
        events = [struct.pack("<I", 18)]  # eDaliTxOk
        if cmd.destination.address != 63:
            assert isinstance(cmd, gear.QueryControlGearPresent)
            return events
        if isinstance(cmd, gear.DAPC):
            self.level = cmd.power
        elif isinstance(cmd, gear.Off):
            self.level = 0
        else:
            value = {
                gear.QueryControlGearPresent: 255,
                gear.QueryPhysicalMinimum: 1,
                gear.QueryMinLevel: 2,
                gear.QueryMaxLevel: 254,
                gear.QueryActualLevel: self.level,
                gear.QueryGroupsZeroToSeven: 0,
                gear.QueryGroupsEightToFifteen: 0,
            }[type(cmd)]
            events.append(struct.pack("<III", 23, 8, value))
        return events


@contextmanager
def simulated_pru(tmp_path, monkeypatch, model):
    """Use an identical binary response model for both transport modes."""
    path = str(tmp_path / "d.sock")
    if os.environ.get("DALI2MQTT_TEST_IN_MEMORY") == "1":
        class InMemoryTransport:
            def __init__(self, socket_path, timeout, on_event, on_error):
                assert socket_path == path
                self.on_event = on_event
                self.closed = False

            def start(self):
                pass

            def send(self, packet):
                for event in model.handle(packet):
                    self.on_event(self, decode_event(event), time.monotonic())

            def close(self):
                self.closed = True

            abort = close

        monkeypatch.setattr("dalibb.driver.SocketTransport", InMemoryTransport)
        yield path
        return

    listener = socket.socket(socket.AF_UNIX, socket.SOCK_SEQPACKET)
    listener.bind(path)
    listener.listen(1)
    listener.settimeout(5)
    errors = []

    def serve():
        try:
            with listener.accept()[0] as peer:
                peer.settimeout(10)
                while True:
                    packet = peer.recv(64)
                    if not packet:
                        break
                    for response in model.handle(packet):
                        assert peer.send(response) == len(response)
        except Exception as error:
            errors.append(error)

    thread = threading.Thread(target=serve, daemon=True)
    thread.start()
    try:
        yield path
    finally:
        listener.close()
        thread.join(12)
        assert not thread.is_alive()
        assert not errors


def test_discovery_and_light_commands(tmp_path, monkeypatch):
    """Real commands, responses, MQTT callback behavior; no physical bus."""
    model = SimulatedGear()
    names_path = tmp_path / "devices.yaml"
    names_path.write_text('63:\n  friendly_name: "Kitchen Lamp"\n')
    names = DevicesNamesConfig("debug", str(names_path))
    client = mock.Mock()
    with simulated_pru(tmp_path, monkeypatch, model) as path:
        config = SimpleNamespace(dali_driver="dalibb", dali_socket=path)
        driver = bridge.create_dali_driver(config)
        try:
            assert driver.connected
            data = {
                "driver": driver,
                "base_topic": "test",
                "ha_prefix": "homeassistant",
                "devices_names_config": names,
                "log_level": "debug",
                "all_lamps": {},
                "reject_retained_commands": True,
            }
            bridge.on_connect(client, data, {}, 0, "homeassistant")
            assert data["initialized"]
            assert list(data["all_lamps"]) == ["kitchen-lamp"]
            lamp = data["all_lamps"]["kitchen-lamp"]
            assert lamp.level == 100
            # Scan all 64 addresses, including the last one, without writing.
            assert [c.destination.address for c in model.commands[:64]] == list(range(64))
            assert all(c.response is not None for c in model.commands)
            discovery_call = next(
                c for c in client.publish.call_args_list
                if c.args[0] == "homeassistant/light/kitchen-lamp/config"
            )
            assert discovery_call.kwargs == {"retain": True}
            discovery = json.loads(discovery_call.args[1])
            assert discovery["cmd_t"] == "test/kitchen-lamp/light/switch"
            assert discovery["bri_cmd_t"] == "test/kitchen-lamp/light/brightness/set"
            assert discovery["def_ent_id"] == "light.dali_light_kitchen_lamp"
            assert discovery["bri_scl"] == 254
            client.publish.assert_any_call(discovery["bri_stat_t"], 100, retain=True)
            client.publish.assert_any_call(discovery["stat_t"], b"ON", retain=True)
            client.publish.assert_called_with("test/status", "online", retain=True)

            msg = SimpleNamespace(topic=discovery["bri_cmd_t"], payload=b"123")
            bridge.on_message_brightness_cmd(client, data, msg)
            assert (lamp.level, model.level) == (123, 123)
            assert isinstance(model.commands[-1], gear.DAPC)
            client.publish.assert_called_with(discovery["bri_stat_t"], 123, retain=True)

            # A failed transmission does not update the cache or report success.
            model.reject_next = True
            client.publish.reset_mock()
            msg.payload = b"200"
            bridge.on_message_brightness_cmd(client, data, msg)
            assert (lamp.level, model.level) == (123, 123)
            client.publish.assert_not_called()

            # Old broker-retained control messages must not actuate gear.
            count = len(model.commands)
            msg.retain = True
            bridge.on_message_brightness_cmd(client, data, msg)
            bridge.on_message_cmd(client, data, SimpleNamespace(topic=discovery["cmd_t"], payload=b"OFF", retain=True))
            assert len(model.commands) == count
            client.publish.assert_not_called()

            model.level = 42  # Simulate another source changing brightness.
            bridge.on_message_brightness_get_cmd(
                client, data, SimpleNamespace(topic="test/kitchen-lamp/light/brightness/get", payload=b"")
            )
            assert lamp.level == 42
            client.publish.assert_any_call(discovery["bri_stat_t"], 42, retain=True)

            bridge.on_message_cmd(client, data, SimpleNamespace(topic=discovery["cmd_t"], payload=b"OFF"))
            assert (lamp.level, model.level) == (0, 0)
            assert isinstance(model.commands[-1], gear.Off)
            client.publish.assert_any_call(discovery["stat_t"], b"OFF", retain=True)
            client.publish.assert_called_with(discovery["bri_stat_t"], 0, retain=True)
        finally:
            driver.close()
        assert not driver.connected


def test_factory_closes_on_failed_connect():
    config = SimpleNamespace(dali_driver="dalibb", dali_socket="/tmp/test.sock")
    with mock.patch("dalibb.DaliBBDriver") as cls:
        cls.return_value.connect.side_effect = OSError("connection failed")
        with pytest.raises(OSError, match="connection failed"):
            bridge.create_dali_driver(config)
        cls.assert_called_once_with("/tmp/test.sock")
        cls.return_value.close.assert_called_once_with()


def test_idle_socket_disconnect_detected():
    driver = SimpleNamespace(connected=True)
    client = mock.Mock()

    def loop(timeout):
        assert timeout == 1.0
        driver.connected = False
        return mqtt.MQTT_ERR_SUCCESS

    client.loop.side_effect = loop
    with pytest.raises(ConnectionError, match="DALI socket disconnected"):
        bridge.loop_dalibb_mqtt(client, driver)
    client.loop.assert_called_once()


def test_reconnect_closes_socket_and_publishes_offline():
    config = SimpleNamespace(
        dali_driver="dalibb", dali_socket="/tmp/test.sock", log_level="info",
        log_color=False, devices_names_file="unused.yaml",
        mqtt_conf=("localhost", 1883, None, None, "test"),
        ha_discovery_prefix="homeassistant",
    )
    drivers = [mock.Mock(), mock.Mock()]
    clients = [mock.Mock(), mock.Mock()]
    for client in clients:
        client.user_data_get.return_value = {"base_topic": "test", "initialized": True}
        client.is_connected.return_value = True

    with mock.patch.object(bridge, "Config", return_value=config), \
            mock.patch.object(bridge, "DevicesNamesConfig"), \
            mock.patch.object(bridge, "create_dali_driver", side_effect=drivers) as factory, \
            mock.patch.object(bridge, "create_mqtt_client", side_effect=clients), \
            mock.patch.object(bridge, "loop_dalibb_mqtt", side_effect=[ConnectionError("lost"), KeyboardInterrupt]), \
            mock.patch.object(bridge.time, "sleep"):
        with pytest.raises(KeyboardInterrupt):
            bridge.main(None)
    assert factory.call_count == 2
    for driver, client in zip(drivers, clients):
        driver.close.assert_called_once_with()
        client.publish.assert_called_once_with("test/status", "offline", retain=True)
        client.disconnect.assert_called_once_with()
