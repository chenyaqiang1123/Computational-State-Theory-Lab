import unittest
from csm.registry import Registry, StateKey

class RegistryTests(unittest.TestCase):
    def setUp(self):
        self.r=Registry()
        self.k=StateKey("a","kv","v1",("dep1",))
        self.r.register(self.k,b"state",expires_at=10,reconstructible=False)
    def test_valid(self):
        self.assertEqual(self.r.acquire(self.k,tenant="a",now=9,dependencies=("dep1",)),b"state")
    def test_tenant(self):
        with self.assertRaises(PermissionError):
            self.r.acquire(self.k,tenant="b",now=9,dependencies=("dep1",))
    def test_expired(self):
        with self.assertRaises(KeyError):
            self.r.acquire(self.k,tenant="a",now=10,dependencies=("dep1",))
    def test_dependency(self):
        with self.assertRaises(ValueError):
            self.r.acquire(self.k,tenant="a",now=9,dependencies=("dep2",))
    def test_durable(self):
        with self.assertRaises(ValueError):
            self.r.evict(self.k)
    def test_immutable(self):
        with self.assertRaises(ValueError):
            self.r.register(self.k,b"other")
