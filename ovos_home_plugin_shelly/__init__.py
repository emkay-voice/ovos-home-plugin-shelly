"""ovos-home-plugin-shelly: Shelly devices as a brand of the home.

Shelly relays, plugs, dimmers, covers and sensors – the ones people put
behind the switches they already have – in the one home of
ovos-PHAL-plugin-home. Shelly's own local API (RPC over the LAN, Gen2 and
newer), through Home Assistant's own Shelly library, aioshelly. No cloud,
no hub: every device is on the LAN by itself.

Shelly devices have no rooms. Put them in rooms in the control panel's page
*Home* ("A new room" and "Move a device"); the home keeps it.
"""
from __future__ import annotations

import asyncio
import time
from typing import Any, Callable, Optional

from ovos_phal_plugin_home import BrandError, BrandHome, Device, FoundHub, HomeBrand, Result
from ovos_utils.log import LOG

PUSH = {"single_push": "press", "double_push": "double", "triple_push": "double", "long_push": "long",
        "btn_up": "release"}


def _num(v) -> Optional[float]:
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def component_state(key: str, st: dict) -> dict:
    """The contract's state for one Shelly component's status."""
    kind = key.split(":")[0]
    out: dict[str, Any] = {}
    if kind in ("switch", "light"):
        if "output" in st:
            out["on"] = bool(st["output"])
        if kind == "light" and st.get("brightness") is not None:
            out["brightness"] = int(st["brightness"])
        if _num(st.get("apower")) is not None:
            out["power"] = round(float(st["apower"]), 1)
        total = (st.get("aenergy") or {}).get("total")
        if _num(total) is not None:
            out["energy"] = round(float(total) / 1000, 3)       # Wh -> kWh
    elif kind == "cover":
        if st.get("current_pos") is not None:
            out["position"] = int(st["current_pos"])
    elif kind == "temperature":
        if _num(st.get("tC")) is not None:
            out["temperature"] = round(float(st["tC"]), 1)
    elif kind == "humidity":
        if _num(st.get("rh")) is not None:
            out["humidity"] = round(float(st["rh"]), 1)
    elif kind == "devicepower":
        pct = (st.get("battery") or {}).get("percent")
        if pct is not None:
            out["battery"] = pct
    elif kind == "smoke":
        out["smoke"] = bool(st.get("alarm"))
    return out


#: component kind -> the capability it gives a sensor device
SENSOR_CAPS = {"temperature": "temperature", "humidity": "humidity", "devicepower": "battery", "smoke": "smoke"}


def devices_of(uid: str, name: str, status: dict, config: dict) -> list[Device]:
    """The contract's devices for one Shelly: one per switch, light or cover,
    and one sensor device for its readings."""
    out: list[Device] = []
    sensor: Optional[Device] = None
    for key, st in sorted(status.items()):
        if not isinstance(st, dict) or ":" not in key:
            continue
        kind, idx = key.split(":", 1)
        cname = (config.get(key) or {}).get("name")
        state = component_state(key, st)
        if kind in ("switch", "light", "cover"):
            caps: dict[str, dict] = {}
            if kind == "cover":
                caps["position"] = {}
                dkind = "blind"
            else:
                caps["on_off"] = {}
                if kind == "light":
                    caps["brightness"] = {}
                for c in ("power", "energy"):
                    if c in state:
                        caps[c] = {}
                # a relay that runs a lamp is a light ("consumption type" light in the Shelly app)
                light = kind == "light" or (config.get(key) or {}).get("appliance_type") == "light"
                dkind = "light" if light else "switch"
            label = cname or (name if idx == "0" and not any(
                k.startswith(kind + ":") and k != key for k in status) else f"{name} {int(idx) + 1}")
            out.append(Device(f"{uid}:{key}", label, dkind, caps, state, None))
        elif kind in SENSOR_CAPS:
            if sensor is None:
                sensor = Device(f"{uid}:sensor", name, "sensor", {}, {}, None)
            sensor.capabilities[SENSOR_CAPS[kind]] = {}
            sensor.state.update(state)
        elif kind == "input" and (config.get(key) or {}).get("type") == "button":
            out.append(Device(f"{uid}:{key}", cname or f"{name} {int(idx) + 1}", "button", {"button": {}}, {}, None))
    if sensor is not None:
        out.append(sensor)
    return out


def rpc_calls(device_key: str, values: dict) -> list[tuple[str, dict]]:
    kind, idx = device_key.split(":", 1)
    n = int(idx)
    if kind == "switch" and "on" in values:
        return [("Switch.Set", {"id": n, "on": bool(values["on"])})]
    if kind == "light":
        params: dict[str, Any] = {"id": n}
        if "on" in values:
            params["on"] = bool(values["on"])
        if "brightness" in values:
            params["brightness"] = int(values["brightness"])
        return [("Light.Set", params)]
    if kind == "cover" and "position" in values:
        p = int(values["position"])
        if p == 100:
            return [("Cover.Open", {"id": n})]
        if p == 0:
            return [("Cover.Close", {"id": n})]
        return [("Cover.GoToPosition", {"id": n, "pos": p})]
    raise BrandError("not_supported", f"{device_key}: {sorted(values)}")


class ShellyBrand(HomeBrand):
    name = "shelly"
    display_name = "Shelly"
    pairs = True       # "pairing" is finding them on the network: there's no button

    def __init__(self, config: Optional[dict] = None, storage=None, device_factory=None):
        super().__init__(config, storage)
        self._factory = device_factory or self._real_device
        self.shellies: dict[str, Any] = {}      # uid -> RpcDevice
        self.devices: dict[str, Device] = {}
        self._session = None
        self._found: list[str] = []

    @property
    def addresses(self) -> list[str]:
        own = self.storage.get("devices", []) if self.storage else []
        return list(dict.fromkeys([*self.config.get("devices", []), *own]))

    @property
    def paired(self) -> bool:
        return bool(self.addresses)

    @property
    def hosts(self) -> list[str]:
        return self.addresses

    async def _real_device(self, ip):
        import aiohttp
        from aioshelly.common import ConnectionOptions
        from aioshelly.rpc_device import RpcDevice
        if self._session is None:
            self._session = aiohttp.ClientSession()
        opts = ConnectionOptions(ip, self.config.get("username"), self.config.get("password"))
        dev = await RpcDevice.create(self._session, None, opts)
        await dev.initialize()
        return dev

    # ---- finding them ---------------------------------------------------------

    async def discover(self) -> list[FoundHub]:
        found = await asyncio.get_running_loop().run_in_executor(None, self._browse)
        new = [ip for ip in found if ip not in self.addresses]
        self._found = new
        if not new:
            return []
        return [FoundHub("*", f"{len(new)} Shelly", ", ".join(new))]

    def _browse(self) -> list[str]:
        """Shelly Gen2+ devices announce themselves on mDNS as _shelly._tcp."""
        try:
            from zeroconf import ServiceBrowser, Zeroconf
        except ImportError:
            return []
        found: set[str] = set()

        class Listener:
            def add_service(self, zc, type_, name):
                info = zc.get_service_info(type_, name, 3000)
                if info and info.parsed_addresses():
                    found.add(info.parsed_addresses()[0])

            def update_service(self, *a):
                pass

            def remove_service(self, *a):
                pass

        zc = Zeroconf()
        try:
            ServiceBrowser(zc, "_shelly._tcp.local.", Listener())
            time.sleep(4)
        finally:
            zc.close()
        return sorted(found)

    async def pair(self, hub_id: str, progress: Callable[[str], None]) -> None:
        new = self._found if hub_id == "*" else [hub_id]
        if not new:
            raise BrandError("home.err.nohub", "no Shelly found")
        self.storage.set("devices", list(dict.fromkeys([*self.storage.get("devices", []), *new])))

    async def unpair(self, hub_id: str) -> None:
        await self.stop()
        if self.storage:
            self.storage.delete("devices")
        self.shellies = {}

    # ---- the devices --------------------------------------------------------

    async def start(self) -> None:
        for ip in self.addresses:
            try:
                dev = await self._factory(ip)
            except Exception as e:  # noqa: BLE001 - one Shelly away mustn't stop the rest
                LOG.warning(f"shelly: {ip} can't be reached: {e}")
                continue
            uid = (dev.status.get("sys") or {}).get("mac") or ip
            self.shellies[uid] = dev
            dev.subscribe_updates(lambda d, kind, uid=uid: self._update(uid, d, kind))

    async def stop(self) -> None:
        for dev in self.shellies.values():
            try:
                await dev.shutdown()
            except Exception:  # noqa: BLE001
                pass
        if self._session is not None:
            await self._session.close()
            self._session = None

    async def get_home(self) -> BrandHome:
        devices = []
        for uid, dev in self.shellies.items():
            name = dev.name or ((dev.config.get("sys") or {}).get("device") or {}).get("name") or uid
            devices += devices_of(uid, name, dev.status, dev.config)
        self.devices = {d.id: d for d in devices}
        return BrandHome([], devices, [])

    async def set(self, changes, transition_ms=None):
        results = []
        for did, values in changes.items():
            uid, _, key = did.partition(":")
            dev = self.shellies.get(uid)
            if dev is None:
                results.append(Result(did, False, "unavailable"))
                continue
            try:
                for method, params in rpc_calls(key, values):
                    await dev.call_rpc(method, params)
                results.append(Result(did))
            except BrandError as e:
                results.append(Result(did, False, e.code))
            except Exception as e:  # noqa: BLE001
                LOG.error(f"shelly: {did}: {e}")
                results.append(Result(did, False, "brand_error"))
        return results

    # ---- what the devices tell us ---------------------------------------------

    def _update(self, uid: str, dev, update_type) -> None:
        kind = getattr(update_type, "name", str(update_type))
        if kind == "DISCONNECTED":
            for did in [d for d in self.devices if d.startswith(uid + ":")]:
                self.update(did, available=False)
            return
        if kind in ("ONLINE", "INITIALIZED"):
            for did in [d for d in self.devices if d.startswith(uid + ":")]:
                self.update(did, available=True)
            return
        if kind == "EVENT":
            for ev in (getattr(dev, "event", None) or {}).get("events", []):
                comp, what = ev.get("component", ""), ev.get("event", "")
                if comp.startswith("input:") and what in PUSH:
                    self.event("button.pressed", f"{uid}:{comp}", {"button": comp.split(":")[1], "action": PUSH[what]})
                elif comp.startswith("smoke:") and what == "alarm":
                    self.event("smoke.detected", f"{uid}:sensor")
            return
        # STATUS: what changed, per device
        for key, st in (dev.status or {}).items():
            if not isinstance(st, dict) or ":" not in key:
                continue
            ckind = key.split(":")[0]
            did = f"{uid}:sensor" if ckind in SENSOR_CAPS else f"{uid}:{key}"
            d = self.devices.get(did)
            if d is None:
                continue
            state = component_state(key, st)
            changed = {k: v for k, v in state.items() if d.state.get(k) != v}
            if not changed:
                continue
            before = dict(d.state)
            d.state.update(changed)
            self.update(did, changed)
            if changed.get("smoke") and not before.get("smoke"):
                self.event("smoke.detected", did)
            if "battery" in changed and changed["battery"] <= 10 < (before.get("battery") or 100):
                self.event("battery.low", did, {"battery": changed["battery"]})
