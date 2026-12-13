"""Thread-safe reactive state store shared by bars, modules, widgets and providers."""
from collections import defaultdict
from threading import RLock


class StateStore:
    """A small observable key/value store.

    Subscribers receive (key, value, version). Subscribe to an exact key or to
    "*" for every update. Callbacks should be quick; GTK users should marshal
    work onto GLib's main loop when publishing from worker threads.
    """
    def __init__(self):
        self._values = {}
        self._subscribers = defaultdict(dict)
        self._lock = RLock()
        self._next_token = 1
        self._version = 0

    def get(self, key, default=None):
        with self._lock:
            return self._values.get(key, default)

    def snapshot(self):
        with self._lock:
            return dict(self._values)

    @property
    def version(self):
        with self._lock:
            return self._version

    def set(self, key, value):
        callbacks = []
        with self._lock:
            if key in self._values and self._values[key] == value:
                return False
            self._values[key] = value
            self._version += 1
            version = self._version
            callbacks.extend(self._subscribers.get(key, {}).values())
            callbacks.extend(self._subscribers.get("*", {}).values())
        for callback in callbacks:
            try:
                callback(key, value, version)
            except Exception:
                # One broken subscriber must never prevent other listeners updating.
                pass
        return True

    def update(self, values, prefix=""):
        changed = 0
        for key, value in values.items():
            changed += bool(self.set(f"{prefix}{key}", value))
        return changed

    def subscribe(self, key, callback, immediate=False):
        with self._lock:
            token = self._next_token
            self._next_token += 1
            self._subscribers[key][token] = callback
            current = self._values.get(key)
            version = self._version
        if immediate and key != "*" and key in self._values:
            try:
                callback(key, current, version)
            except Exception:
                pass
        return (key, token)

    def unsubscribe(self, subscription):
        if not subscription:
            return False
        key, token = subscription
        with self._lock:
            listeners = self._subscribers.get(key)
            if not listeners or token not in listeners:
                return False
            del listeners[token]
            if not listeners:
                self._subscribers.pop(key, None)
            return True
