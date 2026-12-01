# bluetooth_devices.py
"""Bluetooth devices: which are connected, their batteries, and connecting audio devices by name.

* Connected devices: WinRT, through the winrt packages bleak already brings in (about 0.1 s).
* Batteries: the level Windows stores on each device's node, read straight from cfgmgr32 (5 ms; asking PowerShell
  for the same thing took 83 s). Windows keeps the last level after a device disconnects, so only a connected
  device's level is ever reported.
* Connecting: Windows has no call for "connect this paired headset", but its Bluetooth audio driver documents a
  one-shot reconnect / disconnect request (KSPROPSETID_BtAudio), sent through the device's own audio endpoint. So
  this works for paired headphones, earbuds and speakers, not for phones, mice or watches.
"""
import asyncio
import ctypes
import re
import time
from concurrent.futures import ThreadPoolExecutor
from ctypes import wintypes

import comtypes

_CONNECT_WAIT = 12.0   # seconds a device gets to appear as connected before the next match is tried
# Kinds of device people name instead of the product, and what product names call them.
_KINDS = {"earbuds": "buds", "earbud": "buds", "earphones": "buds", "bud": "buds",
          "headphones": "buds", "headphone": "buds", "headset": "buds"}
_FILLER = {"my", "the", "to", "a", "bluetooth", "device", "connect", "disconnect", "please", "from", "with"}


# One thread for all of this, with its own COM apartment (the caller's may be one WinRT can't answer on), and it is
# never uninitialised: doing that while Python still held audio objects crashed the whole process.
_worker = ThreadPoolExecutor(1, initializer=lambda: comtypes.CoInitializeEx(comtypes.COINIT_MULTITHREADED))


def _own_thread(work):
    return _worker.submit(work).result(timeout=40)


def connected() -> dict:
    """{address (12 hex digits): name} of the devices connected right now."""
    from winrt.windows.devices.bluetooth import BluetoothConnectionStatus, BluetoothDevice, BluetoothLEDevice
    from winrt.windows.devices.enumeration import DeviceInformation

    async def find():
        found = {}
        for kind in (BluetoothDevice, BluetoothLEDevice):   # classic (audio) and low energy (mice, watches)
            selector = kind.get_device_selector_from_connection_status(BluetoothConnectionStatus.CONNECTED)
            for device in await DeviceInformation.find_all_async_aqs_filter(selector):
                if device.name:   # its id ends with the device's own address: ...-74:4f:c9:b4:cb:10
                    found[device.id.rsplit("-", 1)[-1].replace(":", "").lower()] = device.name
        return found
    return _own_thread(lambda: asyncio.run(asyncio.wait_for(find(), 8)))


# --------------------------------------------------------------------------- batteries
class _GUID(ctypes.Structure):
    _fields_ = [("a", wintypes.DWORD), ("b", wintypes.WORD), ("c", wintypes.WORD), ("d", ctypes.c_ubyte * 8)]


class _PropertyKey(ctypes.Structure):
    _fields_ = [("fmtid", _GUID), ("pid", wintypes.ULONG)]


# {104EA319-6EE2-4701-BD47-8DDBF425BBE5} 2: the battery percentage Windows shows in Settings > Bluetooth
_BATTERY = _PropertyKey(_GUID(0x104EA319, 0x6EE2, 0x4701,
                              (ctypes.c_ubyte * 8)(0xBD, 0x47, 0x8D, 0xDB, 0xF4, 0x25, 0xBB, 0xE5)), 2)


def _battery_nodes() -> list:
    """[(device node id, percent)] for every Bluetooth node Windows holds a battery level for."""
    cfgmgr = ctypes.WinDLL("cfgmgr32")
    out = []
    for bus in ("BTHENUM", "BTHLE"):
        size = wintypes.ULONG()
        if cfgmgr.CM_Get_Device_ID_List_SizeW(ctypes.byref(size), bus, 1):   # 1: only this bus's devices
            continue
        buffer = ctypes.create_unicode_buffer(size.value)
        if cfgmgr.CM_Get_Device_ID_ListW(bus, buffer, size, 1):
            continue
        for node_id in filter(None, buffer[:].split("\0")):
            node, kind = wintypes.DWORD(), wintypes.ULONG()
            level, length = ctypes.c_ubyte(), wintypes.ULONG(1)
            if cfgmgr.CM_Locate_DevNodeW(ctypes.byref(node), node_id, 0) == 0 and cfgmgr.CM_Get_DevNode_PropertyW(
                    node, ctypes.byref(_BATTERY), ctypes.byref(kind), ctypes.byref(level), ctypes.byref(length), 0) == 0:
                out.append((node_id, level.value))
    return out


def batteries(addresses) -> dict:
    """{address: percent} for those of the given (connected) devices that report a battery."""
    nodes = _battery_nodes()
    found = {}
    for address in addresses:
        level = next((percent for node_id, percent in nodes if address in node_id.lower()), None)
        if level is not None and level <= 100:
            found[address] = level
    return found


def describe_connected() -> str:
    """"Stone 352 (battery 50%) and Mouse", or "" when nothing is connected. Raises if it can't be read."""
    devices = connected()
    try:
        levels = batteries(devices)
    except OSError:
        levels = {}
    # One product can be listed as classic and low energy: say it once, with whichever entry knows its battery.
    names = {}
    for address, name in devices.items():
        if levels.get(address) is not None or name not in names:
            names[name] = levels.get(address)
    return " and ".join(name + (f" (battery {level}%)" if level is not None else "") for name, level in names.items())


# --------------------------------------------------------------------------- connecting
def _interfaces():
    """The three Core Audio interfaces pycaw doesn't declare."""
    from comtypes import COMMETHOD, GUID, HRESULT, IUnknown
    text = ctypes.POINTER(wintypes.LPWSTR)

    class IConnector(IUnknown):
        _iid_ = GUID("{9C2C4058-23F5-41DE-877A-DF3AF236A09E}")
        _methods_ = [COMMETHOD([], HRESULT, "GetType", (["out"], ctypes.POINTER(ctypes.c_int))),
                     COMMETHOD([], HRESULT, "GetDataFlow", (["out"], ctypes.POINTER(ctypes.c_int))),
                     COMMETHOD([], HRESULT, "ConnectTo", (["in"], ctypes.c_void_p)),
                     COMMETHOD([], HRESULT, "Disconnect"),
                     COMMETHOD([], HRESULT, "IsConnected", (["out"], ctypes.POINTER(wintypes.BOOL))),
                     COMMETHOD([], HRESULT, "GetConnectedTo", (["out"], ctypes.POINTER(ctypes.c_void_p))),
                     COMMETHOD([], HRESULT, "GetConnectorIdConnectedTo", (["out"], text)),
                     COMMETHOD([], HRESULT, "GetDeviceIdConnectedTo", (["out"], text))]

    class IDeviceTopology(IUnknown):
        _iid_ = GUID("{2A07407E-6497-4A18-9787-32F79BD0D98F}")
        _methods_ = [COMMETHOD([], HRESULT, "GetConnectorCount", (["out"], ctypes.POINTER(wintypes.UINT))),
                     COMMETHOD([], HRESULT, "GetConnector", (["in"], wintypes.UINT),
                               (["out"], ctypes.POINTER(ctypes.POINTER(IConnector))))]

    class IKsControl(IUnknown):
        _iid_ = GUID("{28F54685-06FD-11D2-B27A-00A0C9223196}")
        _methods_ = [COMMETHOD([], HRESULT, "KsProperty", (["in"], ctypes.c_void_p), (["in"], wintypes.ULONG),
                               (["in"], ctypes.c_void_p), (["in"], wintypes.ULONG),
                               (["out"], ctypes.POINTER(wintypes.ULONG)))]
    return IDeviceTopology, IKsControl


def _endpoints():
    """Yields (name, address, filter device) for each paired Bluetooth audio endpoint, connected or not."""
    from pycaw.api.mmdeviceapi import IMMDeviceEnumerator
    from pycaw.constants import CLSID_MMDeviceEnumerator
    from pycaw.pycaw import AudioUtilities
    topology, _ks = _interfaces()
    enumerator = comtypes.CoCreateInstance(CLSID_MMDeviceEnumerator, IMMDeviceEnumerator, comtypes.CLSCTX_INPROC_SERVER)
    devices = enumerator.EnumAudioEndpoints(2, 0xF)   # speakers and mics, in every state (unplugged included)
    for i in range(devices.GetCount()):
        try:
            device = devices.Item(i)
            connector = device.Activate(topology._iid_, 1, None).QueryInterface(topology).GetConnector(0)
            filter_id = connector.GetDeviceIdConnectedTo()
            address = re.search(r"&([0-9a-f]{12})_c", filter_id.lower()) if "bth" in filter_id.lower() else None
            if address:
                label = AudioUtilities.CreateDevice(device).FriendlyName or ""   # "Headphones (OnePlus Nord Buds 3)"
                name = re.search(r"\((.+)\)\s*$", label)
                yield (name.group(1) if name else label), address.group(1), enumerator.GetDevice(filter_id)
        except (comtypes.COMError, OSError):
            continue   # an endpoint with nothing behind it


def audio_devices() -> dict:
    """{address: name} of the paired Bluetooth headphones, earbuds and speakers."""
    return _own_thread(lambda: {address: name for name, address, _device in _endpoints()})


def _request(address: str, connect: bool) -> None:
    """Sends the driver's one-shot reconnect (0) or disconnect (1) to every endpoint of one device."""
    def send():
        from comtypes import GUID

        class KsProperty(ctypes.Structure):
            _fields_ = [("Set", GUID), ("Id", wintypes.ULONG), ("Flags", wintypes.ULONG)]
        _topology, ks_control = _interfaces()
        wanted = KsProperty(GUID("{7FA06C40-B8F6-4C7E-8556-E8C33A12E54D}"), 0 if connect else 1, 1)   # 1: GET
        for _name, found, device in _endpoints():
            if found == address:
                try:
                    control = device.Activate(ks_control._iid_, 1, None).QueryInterface(ks_control)
                    control.KsProperty(ctypes.byref(wanted), ctypes.sizeof(wanted), None, 0)
                except (comtypes.COMError, OSError):
                    pass   # one endpoint refusing is normal; whether the device connected is checked afterwards
    _own_thread(send)


def match(query: str, devices: dict) -> list:
    """Addresses of the devices that fit what was said, best first: "oneplus" is one device, "my earbuds" can be
    two. Only the best-fitting ones, so naming a product never touches a different one."""
    words = [_KINDS.get(w, w) for w in re.findall(r"\w+", query.lower()) if w not in _FILLER]
    scores = {}
    for address, name in devices.items():
        have = set(re.findall(r"\w+", name.lower()))
        joined = "".join(re.findall(r"\w+", name.lower()))
        # a whole word, or a longer word inside the name ("one plus" heard for "OnePlus")
        scores[address] = sum(1 for w in words if w in have or (len(w) >= 3 and w in joined))
    best = max(scores.values(), default=0)
    return [address for address, score in scores.items() if score == best] if best else []


def _wait_until(address: str, want: bool, seconds: float = _CONNECT_WAIT) -> bool:
    deadline = time.monotonic() + seconds
    while True:
        if (address in connected()) == want:
            return True
        if time.monotonic() >= deadline:
            return False
        time.sleep(0.7)


def connect_device(args, cfg=None) -> str:
    """Tool: connect (or disconnect) a paired Bluetooth audio device by name, checked before saying it worked."""
    import radio_control
    query = str((args or {}).get("name", "")).strip()
    connect = (args or {}).get("connect", True) is not False
    if not query:
        return "which Bluetooth device, sir?"
    turned_on = ""
    try:
        if connect and "bluetooth is off" in radio_control.radio_status().lower():
            result = radio_control.set_radio("bluetooth", True)
            if "is on" not in result:
                return result
            turned_on = "Bluetooth was off, so I turned it on. "
            time.sleep(3)   # the radio needs a moment before it can reach anything
        devices, now = audio_devices(), connected()
    except Exception as exc:
        return f"I couldn't read the Bluetooth devices, sir ({type(exc).__name__})"
    found = match(query, devices)
    if not found:
        known = ", ".join(sorted(set(devices.values())))
        return (f'{turned_on}no paired Bluetooth audio device matches "{query}", sir. Paired: {known or "none"}. '
                "Only headphones, earbuds and speakers can be connected this way; a new device has to be paired in "
                "Windows Settings first")
    already = [a for a in found if a in now]
    if connect and already:
        return f"{devices[already[0]]} is already connected, sir"
    if not connect:
        if not already:
            return f"{devices[found[0]]} isn't connected, sir"
        if len(already) > 1:
            return f"which one, sir: {' or '.join(devices[a] for a in already)}?"
        found = already
    for address in found:   # more than one fits "my earbuds": try each until one answers
        try:
            _request(address, connect)
            if _wait_until(address, connect):
                return f"{turned_on}{devices[address]} is {'connected' if connect else 'disconnected'}, sir"
        except Exception:
            continue
    names = " or ".join(devices[a] for a in found)
    if not connect:
        return f"I couldn't disconnect {names}, sir"
    return (f"{turned_on}I couldn't connect {names}, sir. Check it's switched on (out of its case), nearby, and not "
            "connected to your phone")


DECLARATION = {
    "name": "connect_device",
    "description": "Connect or disconnect a paired Bluetooth headphone, earbud or speaker by name, e.g. 'connect my "
                   "OnePlus buds', 'connect my earbuds', 'disconnect the speaker'. It turns Bluetooth on if needed, "
                   "tries each match, and checks it worked. So never ask which earbuds or whether to go ahead, in any "
                   "language: call it at once with the words they used, without set_radio first. For what's "
                   "connected now, or a battery level, use radio_status.",
    "parameters": {"type": "object", "properties": {
        "name": {"type": "string", "description": "the device as the user said it"},
        "connect": {"type": "boolean", "description": "false to disconnect"}}, "required": ["name"]},
}
