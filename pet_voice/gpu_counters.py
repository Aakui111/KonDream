"""Windows GPU counters used by the offline benchmark."""
import ctypes as c
import re
from collections import defaultdict


class Value(c.Structure):
    _fields_ = [("status", c.c_uint32), ("value", c.c_double)]


class Item(c.Structure):
    _fields_ = [("name", c.c_wchar_p), ("data", Value)]


class Counters:
    """Use Windows per-process counters, including on WDDM."""
    def __init__(self):
        self.lib = c.WinDLL("pdh")
        self.query = c.c_void_p()
        self.handles = {}
        if self.lib.PdhOpenQueryW(None, 0, c.byref(self.query)):
            return
        for key, path in {
            "ded": r"\GPU Process Memory(*)\Dedicated Usage",
            "shared": r"\GPU Process Memory(*)\Shared Usage",
            "gpu": r"\GPU Engine(*)\Utilization Percentage",
        }.items():
            handle = c.c_void_p()
            if not self.lib.PdhAddEnglishCounterW(self.query, path, 0, c.byref(handle)):
                self.handles[key] = handle

    def close(self):
        if self.query:
            self.lib.PdhCloseQuery(self.query)

    def read(self, pids):
        if not self.handles or self.lib.PdhCollectQueryData(self.query):
            return {}
        results = {}
        for key, handle in self.handles.items():
            size, count = c.c_uint32(), c.c_uint32()
            args = (handle, 0x200, c.byref(size), c.byref(count))
            self.lib.PdhGetFormattedCounterArrayW(*args, None)
            if not size.value:
                continue
            buf = c.create_string_buffer(size.value)
            if self.lib.PdhGetFormattedCounterArrayW(*args, buf):
                continue
            values = defaultdict(dict)
            for item in c.cast(buf, c.POINTER(Item * count.value)).contents:
                match = re.match(r"pid_(\d+)_(.+)", item.name or "")
                if not match or int(match[1]) not in pids or item.data.status not in (0, 1):
                    continue
                values[int(match[1])][match[2]] = max(0, item.data.value)
            results[key] = values
        return results
