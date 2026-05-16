# Tesla Streamer - High-performance screen streaming for Tesla browsers
# Copyright (C) 2026 Jaroslav Reznik
#
# This program is free software: you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation, either version 3 of the License, or
# (at your option) any later version.
#
# This program is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
# GNU General Public License for more details.
#
# You should have received a copy of the GNU General Public License
# along with this program.  If not, see <https://www.gnu.org/licenses/>.

import os
import subprocess
import json
import asyncio
import secrets
import string
import dbus
import requests
import decky

FLATPAK_ID = "io.github.jreznik.TeslaStreamer"
HOTSPOT_SSID = "TeslaHotspot"
_NM_BUS = "org.freedesktop.NetworkManager"
_NM_PATH = "/org/freedesktop/NetworkManager"
_NM_IFACE = "org.freedesktop.NetworkManager"
_NM_SETTINGS_PATH = "/org/freedesktop/NetworkManager/Settings"
_NM_SETTINGS_IFACE = "org.freedesktop.NetworkManager.Settings"
_NM_DEVICE_IFACE = "org.freedesktop.NetworkManager.Device"
_DEVICE_TYPE_WIFI = 2


def _load_or_create_hotspot_password() -> str:
    settings_dir = decky.DECKY_PLUGIN_SETTINGS_DIR
    os.makedirs(settings_dir, exist_ok=True)
    path = os.path.join(settings_dir, "hotspot.json")
    if os.path.exists(path):
        try:
            with open(path, "r") as f:
                data = json.load(f)
            pw = data.get("password", "")
            if len(pw) >= 8:
                return pw
        except Exception:
            pass
    alphabet = string.ascii_letters + string.digits
    password = "".join(secrets.choice(alphabet) for _ in range(16))
    with open(path, "w") as f:
        json.dump({"password": password}, f)
    return password


def _get_wifi_devices(bus: dbus.SystemBus) -> list:
    """Return list of (iface_name, object_path) for all WiFi devices."""
    nm = bus.get_object(_NM_BUS, _NM_PATH)
    nm_iface = dbus.Interface(nm, _NM_IFACE)
    devices = nm_iface.GetDevices()
    results = []
    for dev_path in devices:
        dev_obj = bus.get_object(_NM_BUS, dev_path)
        dev_props = dbus.Interface(dev_obj, "org.freedesktop.DBus.Properties")
        dev_type = dev_props.Get(_NM_DEVICE_IFACE, "DeviceType")
        if int(dev_type) == _DEVICE_TYPE_WIFI:
            iface_name = str(dev_props.Get(_NM_DEVICE_IFACE, "Interface"))
            results.append((iface_name, str(dev_path)))
    return results


class Plugin:
    _process = None
    _hotspot_active = False
    _hotspot_active_conn = None
    _hotspot_password = None

    async def is_installed(self):
        try:
            res = subprocess.run(["flatpak", "info", FLATPAK_ID], capture_output=True, text=True)
            return res.returncode == 0
        except Exception as e:
            decky.logger.error(f"Error checking flatpak installation: {e}")
            return False

    async def start_server(self, profile="latency"):
        if self._process:
            return {"success": False, "error": "Server already running"}
        try:
            cmd = ["flatpak", "run", FLATPAK_ID, "--profile", profile]
            self._process = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            return {"success": True}
        except Exception as e:
            decky.logger.error(f"Error starting server: {e}")
            return {"success": False, "error": str(e)}

    async def stop_server(self):
        if not self._process:
            return {"success": True}
        try:
            self._process.terminate()
            self._process = None
            return {"success": True}
        except Exception as e:
            decky.logger.error(f"Error stopping server: {e}")
            return {"success": False, "error": str(e)}

    async def update_config(self, config):
        try:
            res = requests.post("http://localhost:8080/api/config", json=config, timeout=2)
            return {"success": res.status_code == 200}
        except Exception as e:
            decky.logger.error(f"Error updating config: {e}")
            return {"success": False, "error": str(e)}

    async def reselect_source(self):
        try:
            res = requests.get("http://localhost:8080/api/reselect", timeout=2)
            return {"success": res.status_code == 200}
        except Exception as e:
            decky.logger.error(f"Error requesting reselection: {e}")
            return {"success": False, "error": str(e)}

    async def get_wifi_interfaces(self):
        try:
            bus = dbus.SystemBus()
            devices = _get_wifi_devices(bus)
            return [iface for iface, _ in devices]
        except Exception as e:
            decky.logger.error(f"Error enumerating WiFi interfaces: {e}")
            return []

    async def start_hotspot(self, interface=None):
        try:
            password = _load_or_create_hotspot_password()
            bus = dbus.SystemBus()
            devices = _get_wifi_devices(bus)
            if not devices:
                return {"success": False, "error": "No WiFi devices found"}

            if interface:
                match = [(n, p) for n, p in devices if n == interface]
                if not match:
                    return {"success": False, "error": f"Interface '{interface}' not found"}
                _, dev_path = match[0]
            else:
                _, dev_path = devices[0]

            ssid_bytes = dbus.Array([dbus.Byte(c) for c in HOTSPOT_SSID.encode()], signature="y")
            conn_dict = dbus.Dictionary({
                dbus.String("connection"): dbus.Dictionary({
                    dbus.String("id"):          dbus.String(HOTSPOT_SSID),
                    dbus.String("type"):        dbus.String("802-11-wireless"),
                    dbus.String("autoconnect"): dbus.Boolean(False),
                }, signature="sv"),
                dbus.String("802-11-wireless"): dbus.Dictionary({
                    dbus.String("ssid"): ssid_bytes,
                    dbus.String("mode"): dbus.String("ap"),
                    dbus.String("band"): dbus.String("bg"),
                }, signature="sv"),
                dbus.String("802-11-wireless-security"): dbus.Dictionary({
                    dbus.String("key-mgmt"): dbus.String("wpa-psk"),
                    dbus.String("psk"):      dbus.String(password),
                }, signature="sv"),
                dbus.String("ipv4"): dbus.Dictionary({
                    dbus.String("method"): dbus.String("shared"),
                }, signature="sv"),
                dbus.String("ipv6"): dbus.Dictionary({
                    dbus.String("method"): dbus.String("ignore"),
                }, signature="sv"),
            }, signature="sa{sv}")

            nm_obj = bus.get_object(_NM_BUS, _NM_PATH)
            nm_iface = dbus.Interface(nm_obj, _NM_IFACE)
            _conn_path, active_conn_path = nm_iface.AddAndActivateConnection(
                conn_dict, dbus.ObjectPath(dev_path), dbus.ObjectPath("/")
            )

            self._hotspot_active_conn = str(active_conn_path)
            self._hotspot_active = True
            self._hotspot_password = password
            decky.logger.info(f"Hotspot '{HOTSPOT_SSID}' started on {dev_path}")
            return {"success": True, "ssid": HOTSPOT_SSID, "password": password}
        except Exception as e:
            decky.logger.error(f"Hotspot start error: {e}")
            return {"success": False, "error": str(e)}

    async def stop_hotspot(self):
        try:
            if self._hotspot_active_conn:
                bus = dbus.SystemBus()
                nm_obj = bus.get_object(_NM_BUS, _NM_PATH)
                nm_iface = dbus.Interface(nm_obj, _NM_IFACE)
                nm_iface.DeactivateConnection(dbus.ObjectPath(self._hotspot_active_conn))
        except Exception as e:
            decky.logger.error(f"Hotspot stop error: {e}")
        finally:
            self._hotspot_active = False
            self._hotspot_active_conn = None
            self._hotspot_password = None
        return {"success": True}

    async def get_status(self):
        installed = await self.is_installed()
        wifi_interfaces = await self.get_wifi_interfaces()
        return {
            "installed": installed,
            "server_running": self._process is not None and self._process.poll() is None,
            "hotspot_active": self._hotspot_active,
            "hotspot_ssid": HOTSPOT_SSID if self._hotspot_active else None,
            "hotspot_password": self._hotspot_password if self._hotspot_active else None,
            "wifi_interfaces": wifi_interfaces,
        }

    async def _main(self):
        decky.logger.info("Tesla Streamer plugin started")

    async def _unload(self):
        await self.stop_server()
        decky.logger.info("Tesla Streamer plugin unloaded")
