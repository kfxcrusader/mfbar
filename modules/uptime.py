# Example plugin. `module`, `Module`, `sh`, `run`, `GLib` are injected by mfutils.
@module("uptime")
class Uptime(Module):
    event_driven = True
    def __init__(self, cfg):
        super().__init__(cfg)
        self.watch("system.uptime", self.on_uptime)

    def on_uptime(self, key, seconds, version):
        self.set(f"up {int(seconds // 3600)}h{int(seconds % 3600 // 60):02d}m")

    def update(self): pass
