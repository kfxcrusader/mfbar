import unittest

from state import StateStore


class StateStoreTests(unittest.TestCase):
    def test_set_get_and_snapshot(self):
        store = StateStore()
        self.assertTrue(store.set("system.cpu", 42))
        self.assertEqual(store.get("system.cpu"), 42)
        self.assertEqual(store.snapshot(), {"system.cpu": 42})

    def test_unchanged_value_does_not_notify(self):
        store = StateStore()
        calls = []
        store.subscribe("value", lambda *args: calls.append(args))
        self.assertTrue(store.set("value", 1))
        self.assertFalse(store.set("value", 1))
        self.assertEqual(len(calls), 1)

    def test_exact_and_wildcard_subscribers(self):
        store = StateStore()
        calls = []
        store.subscribe("cpu", lambda key, value, version: calls.append(("cpu", value)))
        store.subscribe("*", lambda key, value, version: calls.append(("*", key)))
        store.set("cpu", 10)
        self.assertEqual(calls, [("cpu", 10), ("*", "cpu")])

    def test_immediate_subscription(self):
        store = StateStore()
        store.set("ready", True)
        calls = []
        store.subscribe("ready", lambda key, value, version: calls.append(value), immediate=True)
        self.assertEqual(calls, [True])

    def test_unsubscribe(self):
        store = StateStore()
        calls = []
        token = store.subscribe("value", lambda *args: calls.append(args))
        self.assertTrue(store.unsubscribe(token))
        self.assertFalse(store.unsubscribe(token))
        store.set("value", 2)
        self.assertEqual(calls, [])


if __name__ == "__main__":
    unittest.main()
