"""Notifies the capture thread when the default Windows playback device changes."""

from __future__ import annotations

import atexit
import sys
from collections.abc import Callable
from importlib import import_module
from typing import Any, Protocol


class DeviceMonitor(Protocol):
    """What `watch_default_output` returns. `close()` stops the notifications."""

    def close(self) -> None: ...


class _Registration:
    """Holds the COM pointers as plain attributes so dropping it releases them at once."""

    def __init__(self, enumerator: Any, client: Any) -> None:
        self._enumerator = enumerator
        self._client = client

    def close(self) -> None:
        self._enumerator.UnregisterEndpointNotificationCallback(self._client)


def watch_default_output(on_change: Callable[[], None]) -> DeviceMonitor:
    """Register an IMMNotificationClient. Call from a thread that already joined the MTA."""
    # comtypes initialises COM for the importing thread, so tell it to use the MTA as well.
    sys.coinit_flags = 0  # type: ignore[attr-defined]
    comtypes: Any = import_module("comtypes")
    # At exit comtypes would shut COM down on the main thread, where Qt still uses it.
    atexit.unregister(comtypes._shutdown)
    COMMETHOD, GUID = comtypes.COMMETHOD, comtypes.GUID
    IUnknown: Any = comtypes.IUnknown
    COMObject: Any = comtypes.COMObject
    from ctypes import HRESULT, POINTER, c_int, c_void_p
    from ctypes.wintypes import DWORD, LPCWSTR

    class IMMNotificationClient(IUnknown):  # type: ignore[misc]
        """The calls that Windows makes. Their order and types must match `mmdeviceapi.h`."""

        _iid_ = GUID("{7991EEC9-7E89-4D85-8390-6C703CEC60C0}")
        _methods_ = (
            COMMETHOD([], HRESULT, "OnDeviceStateChanged", (["in"], LPCWSTR), (["in"], DWORD)),
            COMMETHOD([], HRESULT, "OnDeviceAdded", (["in"], LPCWSTR)),
            COMMETHOD([], HRESULT, "OnDeviceRemoved", (["in"], LPCWSTR)),
            COMMETHOD(
                [],
                HRESULT,
                "OnDefaultDeviceChanged",
                (["in"], c_int),
                (["in"], c_int),
                (["in"], LPCWSTR),
            ),
            # The real second argument is a PROPERTYKEY by value; on x64 it arrives as a pointer.
            COMMETHOD([], HRESULT, "OnPropertyValueChanged", (["in"], LPCWSTR), (["in"], c_void_p)),
        )

    class IMMDeviceEnumerator(IUnknown):  # type: ignore[misc]
        """Only the last two are used, but COM finds a method by its place in the list."""

        _iid_ = GUID("{A95664D2-9614-4F35-A746-DE8DB63617E6}")
        _methods_ = (
            COMMETHOD([], HRESULT, "EnumAudioEndpoints"),
            COMMETHOD([], HRESULT, "GetDefaultAudioEndpoint"),
            COMMETHOD([], HRESULT, "GetDevice"),
            COMMETHOD(
                [],
                HRESULT,
                "RegisterEndpointNotificationCallback",
                (["in"], POINTER(IMMNotificationClient)),
            ),
            COMMETHOD(
                [],
                HRESULT,
                "UnregisterEndpointNotificationCallback",
                (["in"], POINTER(IMMNotificationClient)),
            ),
        )

    class Client(COMObject):  # type: ignore[misc]
        """Answers all five calls. Only another default device matters."""

        _com_interfaces_ = (IMMNotificationClient,)

        def OnDefaultDeviceChanged(self, flow: int, role: int, _device_id: str) -> int:
            if flow == 0 and role == 0:  # eRender, eConsole
                on_change()
            return 0

        def OnDeviceStateChanged(self, _device_id: str, _state: int) -> int:
            return 0

        def OnDeviceAdded(self, _device_id: str) -> int:
            return 0

        def OnDeviceRemoved(self, _device_id: str) -> int:
            return 0

        def OnPropertyValueChanged(self, _device_id: str, _key: Any) -> int:
            return 0

    enumerator = comtypes.CoCreateInstance(
        GUID("{BCDE0395-E52F-467C-8E3D-C4579291692E}"),
        interface=IMMDeviceEnumerator,
        clsctx=comtypes.CLSCTX_INPROC_SERVER,
    )
    client = Client()
    enumerator.RegisterEndpointNotificationCallback(client)
    return _Registration(enumerator, client)
