"""Built-in system-state providers for the mfutils reactive state store."""
import glob
import os
import time


def _cpu_sample(previous):
    try:
        fields = list(map(int, open("/proc/stat").readline().split()[1:]))
        idle, total = fields[3] + fields[4], sum(fields)
        if previous and total > previous[1]:
            value = round(100 * (1 - (idle - previous[0]) / (total - previous[1])))
        else:
            value = 0
        return value, (idle, total)
    except (OSError, ValueError, IndexError):
        return None, previous


def _memory():
    try:
        values = {line.split(":")[0]: int(line.split()[1]) for line in open("/proc/meminfo")}
        return round(100 * (1 - values["MemAvailable"] / values["MemTotal"]))
    except (OSError, ValueError, KeyError, IndexError):
        return None


def _battery():
    for path in glob.glob("/sys/class/power_supply/BAT*/capacity"):
        try:
            return int(open(path).read().strip())
        except (OSError, ValueError):
            pass
    return None


def _uptime():
    try:
        return int(float(open("/proc/uptime").read().split()[0]))
    except (OSError, ValueError, IndexError):
        return None


def _network():
    try:
        for name in os.listdir("/sys/class/net"):
            if name == "lo":
                continue
            with open(f"/sys/class/net/{name}/operstate") as stream:
                if stream.read().strip() == "up":
                    return {"connected": True, "interface": name}
        return {"connected": False, "interface": None}
    except OSError:
        return {"connected": None, "interface": None}


class ProviderManager:
    """Polls lightweight providers and publishes values under system.* keys."""
    def __init__(self, store):
        self.store = store
        self._sources = []
        self._cpu_previous = None
        self._running = False

    def start(self):
        if self._running:
            return
        from gi.repository import GLib
        self._running = True
        specs = [
            ("clock", 1, self._clock),
            ("cpu", 2, self._cpu),
            ("memory", 3, _memory),
            ("battery", 30, _battery),
            ("uptime", 30, _uptime),
            ("network", 10, _network),
        ]
        for name, interval, getter in specs:
            self._sources.append(GLib.timeout_add_seconds(interval, self._poll, name, getter))
            self._poll(name, getter)

    def _clock(self):
        return time.strftime("%a %d %b %H:%M:%S")

    def _cpu(self):
        value, self._cpu_previous = _cpu_sample(self._cpu_previous)
        return value

    def _poll(self, name, getter):
        try:
            value = getter()
            if value is not None:
                self.store.set(f"system.{name}", value)
        except Exception as exc:
            self.store.set(f"system.{name}.error", str(exc))
        return self._running

    def stop(self):
        if not self._running:
            return
        from gi.repository import GLib
        self._running = False
        for source in self._sources:
            try:
                GLib.source_remove(source)
            except Exception:
                pass
        self._sources.clear()
