"""Shelly as a brand: Gen2+ devices' status and config, through the real manager."""
import json
import threading
import time
from types import SimpleNamespace as NS

import pytest
from ovos_bus_client.message import Message

from ovos_home_plugin_shelly import ShellyBrand, devices_of, rpc_calls
from ovos_phal_plugin_home import BrandStorage, HomePlugin

PRO2 = {"status": {"sys": {"mac": "A1"}, "switch:0": {"output": True, "apower": 12.5, "aenergy": {"total": 1500}},
                   "switch:1": {"output": False, "apower": 0, "aenergy": {"total": 0}}, "input:0": {"state": False}},
        "config": {"sys": {"device": {"name": "Køkken relæ"}}, "switch:0": {"name": "Spots", "appliance_type": "light"},
                   "switch:1": {"name": None}, "input:0": {"type": "switch"}}}
HT = {"status": {"sys": {"mac": "B2"}, "temperature:0": {"tC": 21.37}, "humidity:0": {"rh": 48.2},
                 "devicepower:0": {"battery": {"percent": 70}}},
      "config": {"sys": {"device": {"name": "H&T"}}}}
COVER = {"status": {"sys": {"mac": "C3"}, "cover:0": {"current_pos": 40}, "input:0": {}, "input:1": {}},
         "config": {"sys": {"device": {"name": "Rullegardin"}}, "input:0": {"type": "button", "name": "Knap"}, "input:1": {"type": "switch"}}}
BY_IP = {"10.0.0.2": PRO2, "10.0.0.3": HT, "10.0.0.4": COVER}


class FakeShelly:
    def __init__(self, data):
        self.status, self.config = data["status"], data["config"]
        self.name = data["config"]["sys"]["device"]["name"]
        self.calls, self.listener, self.event = [], None, None

    def subscribe_updates(self, cb):
        self.listener = cb

    async def call_rpc(self, method, params=None, timeout=15):
        self.calls.append((method, params))
        return {}

    async def shutdown(self):
        pass


class Bus:
    def __init__(self):
        self.handlers, self.emitted, self.lock = {}, [], threading.Lock()

    def on(self, t, h):
        self.handlers.setdefault(t, []).append(h)

    def once(self, t, h):
        self.on(t, h)

    def remove(self, t, h):
        pass

    def emit(self, m):
        json.dumps(m.data)
        with self.lock:
            self.emitted.append(m)
        for h in list(self.handlers.get(m.msg_type, [])):
            h(m)

    def last(self, t):
        with self.lock:
            return next((m for m in reversed(self.emitted) if m.msg_type == t), None)


def ask(bus, t, data=None):
    bus.emit(Message(t, data or {}))
    return bus.last(t + ".response").data


@pytest.fixture
def home(tmp_path):
    bus = Bus()
    storage = BrandStorage(tmp_path, "shelly")
    storage.set("devices", list(BY_IP))
    made = {}

    async def factory(ip):
        made[ip] = FakeShelly(BY_IP[ip])
        return made[ip]
    brand = ShellyBrand({}, storage, device_factory=factory)
    p = HomePlugin(bus=bus, config={"data_dir": str(tmp_path)}, brands={"shelly": brand})
    end = time.time() + 3
    while p.status.get("shelly") != "ok" and time.time() < end:
        time.sleep(0.02)
    yield bus, brand, made
    p.shutdown()


def test_devices_of_a_shelly():
    pro = {d.id: d for d in devices_of("A1", "Køkken relæ", PRO2["status"], PRO2["config"])}
    assert set(pro) == {"A1:switch:0", "A1:switch:1"}, "an input in switch mode is not a button"
    spots = pro["A1:switch:0"]
    assert (spots.name, spots.kind, spots.state) == ("Spots", "light", {"on": True, "power": 12.5, "energy": 1.5})
    assert pro["A1:switch:1"].name == "Køkken relæ 2" and pro["A1:switch:1"].kind == "switch"
    ht, = devices_of("B2", "H&T", HT["status"], HT["config"])
    assert ht.state == {"temperature": 21.4, "humidity": 48.2, "battery": 70} and ht.room is None
    cover = {d.id: d for d in devices_of("C3", "Rullegardin", COVER["status"], COVER["config"])}
    assert cover["C3:cover:0"].state == {"position": 40} and cover["C3:input:0"].kind == "button"


def test_rpc_calls():
    assert rpc_calls("switch:1", {"on": True}) == [("Switch.Set", {"id": 1, "on": True})]
    assert rpc_calls("light:0", {"on": True, "brightness": 30}) == [("Light.Set", {"id": 0, "on": True, "brightness": 30})]
    assert rpc_calls("cover:0", {"position": 0}) == [("Cover.Close", {"id": 0})]
    assert rpc_calls("cover:0", {"position": 55}) == [("Cover.GoToPosition", {"id": 0, "pos": 55})]


def test_no_rooms_until_you_give_them(home):
    bus, brand, made = home
    got = ask(bus, "ovos.home.get")
    assert got["rooms"] == [] and all(d["room"] is None for d in got["devices"])
    rid = ask(bus, "ovos.home.panel.room.add", {"name": "Køkken"})["id"]
    ask(bus, "ovos.home.panel.device.room", {"device": "shelly:A1:switch:0", "room": rid})
    assert ask(bus, "ovos.home.find", {"text": "køkkenet", "kind": "light"})["match"] == "home:køkken"
    assert ask(bus, "ovos.home.set", {"target": {"rooms": ["home:køkken"], "kind": "light"}, "set": {"on": False}})["ok"]
    assert made["10.0.0.2"].calls == [("Switch.Set", {"id": 0, "on": False})]


def test_status_and_events(home):
    bus, brand, made = home
    pro = made["10.0.0.2"]
    pro.status["switch:1"] = {"output": True, "apower": 900.0, "aenergy": {"total": 10}}
    pro.listener(pro, NS(name="STATUS"))
    st = ask(bus, "ovos.home.device.get", {"id": "shelly:A1:switch:1"})["device"]["state"]
    assert st["on"] is True and st["power"] == 900.0
    cover = made["10.0.0.4"]
    cover.event = {"events": [{"component": "input:0", "event": "double_push"}]}
    cover.listener(cover, NS(name="EVENT"))
    ev = bus.last("ovos.home.event").data
    assert (ev["type"], ev["device"], ev["data"]["action"]) == ("button.pressed", "shelly:C3:input:0", "double")
    pro.listener(pro, NS(name="DISCONNECTED"))
    assert ask(bus, "ovos.home.device.get", {"id": "shelly:A1:switch:0"})["device"]["available"] is False


def test_finding_them(tmp_path, monkeypatch):
    bus = Bus()

    async def factory(ip):
        return FakeShelly(BY_IP[ip])
    brand = ShellyBrand({}, BrandStorage(tmp_path, "shelly"), device_factory=factory)
    monkeypatch.setattr(brand, "_browse", lambda: ["10.0.0.2", "10.0.0.3"])
    p = HomePlugin(bus=bus, config={"data_dir": str(tmp_path)}, brands={"shelly": brand})
    time.sleep(0.3)
    assert p.status["shelly"] == "not_paired"
    assert ask(bus, "ovos.home.panel.pair", {"id": "shelly"})["ok"]
    end = time.time() + 3
    while p.status.get("shelly") != "ok" and time.time() < end:
        time.sleep(0.02)
    assert len(ask(bus, "ovos.home.get")["devices"]) == 3
    p.shutdown()
