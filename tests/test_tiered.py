"""Contract and failure-path tests for the manually controlled state tiers."""
from pathlib import Path
import random
import tempfile
import unittest
from unittest.mock import patch

from csm.registry import StateKey
from csm.tiered import (StateBusyError, StateCapacityError, StateIntegrityError,
                        TieredStore)


class TieredStoreTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.store = TieredStore(self.temp.name)
        self.key = StateKey("tenant-a", "prefix", "model-v1", ("tokens-v1",))
        self.args = {"tenant": "tenant-a", "dependencies": ("tokens-v1",), "now": 1}

    def tearDown(self):
        self.store.close()
        self.temp.cleanup()

    def test_lossless_lifecycle_for_compressible_random_and_empty_payloads(self):
        payloads = [b"a" * 4096, random.Random(42).randbytes(4096), b""]
        for index, original in enumerate(payloads):
            key = StateKey("tenant-a", str(index), "v1", ("tokens-v1",))
            self.store.register(key, original, recipe=lambda p=original: p)
            for codec in ("raw", "zlib"):
                self.store.demote(key, codec=codec, **self.args)
                desc = self.store.describe(key, tenant="tenant-a")
                self.assertEqual((desc["tier"], desc["ram_bytes"]), ("file", 0))
                self.assertEqual(Path(desc["path"]).stat().st_size, desc["file_bytes"])
                with self.store.acquire(key, **self.args) as restored:
                    self.assertEqual(restored, original)
            self.store.drop_to_recipe(key, **self.args)
            desc = self.store.describe(key, tenant="tenant-a")
            self.assertEqual((desc["tier"], desc["ram_bytes"], desc["file_bytes"]),
                             ("recipe", 0, 0))
            with self.store.acquire(key, **self.args) as rebuilt:
                self.assertEqual(rebuilt, original)
        self.assertEqual(self.store.stats()["rebuilds"], 3)
        self.assertEqual(self.store.stats()["file_restores"], 6)

    def test_exact_version_dependency_and_tenant_checked_before_rebuild(self):
        calls = []
        self.store.register(self.key, b"data", recipe=lambda: calls.append(1) or b"data")
        self.store.drop_to_recipe(self.key, **self.args)
        with self.assertRaises(PermissionError):
            self.store.acquire(self.key, **{**self.args, "tenant": "tenant-b"})
        with self.assertRaises(ValueError):
            self.store.acquire(self.key, **{**self.args, "dependencies": ("tokens-v2",)})
        missing = StateKey("tenant-a", "prefix", "model-v2", ("tokens-v1",))
        with self.assertRaises(KeyError):
            self.store.acquire(missing, **self.args)
        self.assertEqual(calls, [])

    def test_expiry_and_nonfinite_time_do_not_run_recipe(self):
        calls = []
        self.store.register(self.key, b"data", expires_at=2,
                            recipe=lambda: calls.append(1) or b"data")
        self.store.drop_to_recipe(self.key, **self.args)
        with self.assertRaises(KeyError):
            self.store.acquire(self.key, **{**self.args, "now": 2})
        with self.assertRaises(ValueError):
            self.store.acquire(self.key, **{**self.args, "now": float("nan")})
        self.assertEqual(calls, [])

    def test_leases_prevent_drop_and_migration_and_close(self):
        self.store.register(self.key, b"data", recipe=lambda: b"data")
        first = self.store.acquire(self.key, **self.args)
        second = self.store.acquire(self.key, **self.args)
        self.assertEqual(self.store.stats()["active_leases"], 2)
        for action in (lambda: self.store.demote(self.key, **self.args),
                       lambda: self.store.drop_to_recipe(self.key, **self.args),
                       self.store.close):
            with self.assertRaises(StateBusyError):
                action()
        first.release()
        first.release()  # Idempotent; cannot release another borrower's pin.
        self.assertEqual(self.store.stats()["active_leases"], 1)
        with self.assertRaises(RuntimeError):
            _ = first.data
        second.release()
        self.store.demote(self.key, **self.args)

    def test_context_exception_releases_lease(self):
        self.store.register(self.key, b"data")
        with self.assertRaisesRegex(RuntimeError, "consumer"):
            with self.store.acquire(self.key, **self.args):
                raise RuntimeError("consumer")
        self.assertEqual(self.store.stats()["active_leases"], 0)

    def test_nested_reentry_cannot_release_outer_borrow(self):
        self.store.register(self.key, b"data")
        lease = self.store.acquire(self.key, **self.args)
        with lease:
            with self.assertRaises(RuntimeError):
                with lease:
                    pass
            self.assertEqual(self.store.stats()["active_leases"], 1)
            with self.assertRaises(StateBusyError):
                self.store.demote(self.key, **self.args)
        self.assertEqual(self.store.stats()["active_leases"], 0)

    def test_nonreconstructible_state_moves_but_cannot_be_dropped(self):
        self.store.register(self.key, b"committed", reconstructible=False,
                            recipe=lambda: b"committed")
        self.store.demote(self.key, **self.args)
        with self.assertRaises(ValueError):
            self.store.drop_to_recipe(self.key, **self.args)
        with self.store.acquire(self.key, **self.args) as data:
            self.assertEqual(data, b"committed")

    def test_no_recipe_does_not_mean_reconstructible(self):
        self.store.register(self.key, b"data")
        with self.assertRaises(ValueError):
            self.store.drop_to_recipe(self.key, **self.args)

    def test_invalidation_preserves_existing_lease_and_blocks_future_acquire(self):
        self.store.register(self.key, b"data", reconstructible=False)
        with self.store.acquire(self.key, **self.args) as borrowed:
            self.store.invalidate(self.key, tenant="tenant-a")
            self.assertEqual(borrowed, b"data")
            with self.assertRaises(KeyError):
                self.store.acquire(self.key, **self.args)
        desc = self.store.describe(self.key, tenant="tenant-a")
        self.assertFalse(desc["valid"])
        self.assertEqual(desc["ram_bytes"], 4)

    def test_failed_file_replace_keeps_previous_representation_and_cleans_temporary(self):
        self.store.register(self.key, b"a" * 512)
        self.store.demote(self.key, codec="raw", **self.args)
        before = self.store.describe(self.key, tenant="tenant-a")
        with patch("csm.tiered.os.replace", side_effect=OSError("disk failure")):
            with self.assertRaises(OSError):
                self.store.demote(self.key, codec="zlib", **self.args)
        self.assertEqual(self.store.describe(self.key, tenant="tenant-a"), before)
        self.assertEqual(Path(before["path"]).read_bytes(), b"a" * 512)
        self.assertEqual(list(self.store.directory.glob(".pending-*")), [])

    def test_failed_ram_to_file_write_keeps_ram(self):
        self.store.register(self.key, b"data")
        with patch.object(self.store, "_write", side_effect=OSError("disk full")):
            with self.assertRaises(OSError):
                self.store.demote(self.key, **self.args)
        with self.store.acquire(self.key, **self.args) as data:
            self.assertEqual(data, b"data")

    def test_successful_replace_has_no_fallible_post_publication_cleanup(self):
        self.store.register(self.key, b"a" * 512)
        self.store.demote(self.key, codec="raw", **self.args)
        with patch("csm.tiered.Path.unlink", side_effect=PermissionError("cleanup denied")):
            self.store.demote(self.key, codec="zlib", **self.args)
        desc = self.store.describe(self.key, tenant="tenant-a")
        self.assertEqual((desc["tier"], desc["codec"]), ("file", "zlib"))
        with self.store.acquire(self.key, **self.args) as restored:
            self.assertEqual(restored, b"a" * 512)

    def test_failed_cleanup_does_not_mask_publication_error(self):
        self.store.register(self.key, b"data")
        with patch("csm.tiered.os.replace", side_effect=OSError("publication failed")):
            with patch("csm.tiered.Path.unlink", side_effect=PermissionError("cleanup denied")):
                with self.assertRaisesRegex(OSError, "publication failed"):
                    self.store.demote(self.key, **self.args)
        with self.store.acquire(self.key, **self.args) as restored:
            self.assertEqual(restored, b"data")

    def test_corruption_does_not_promote_bad_data(self):
        self.store.register(self.key, b"same length")
        self.store.demote(self.key, codec="raw", **self.args)
        desc = self.store.describe(self.key, tenant="tenant-a")
        path = Path(desc["path"])
        path.write_bytes(b"bad! length")
        with self.assertRaises(StateIntegrityError):
            self.store.acquire(self.key, **self.args)
        self.assertEqual(self.store.describe(self.key, tenant="tenant-a")["tier"], "file")
        self.assertTrue(path.exists())
        self.assertEqual(self.store.stats()["active_leases"], 0)

    def test_truncated_zlib_rejected(self):
        self.store.register(self.key, b"a" * 1000)
        self.store.demote(self.key, **self.args)
        path = Path(self.store.describe(self.key, tenant="tenant-a")["path"])
        data = path.read_bytes()
        path.write_bytes(data[:-1])
        with self.assertRaises(StateIntegrityError):
            self.store.acquire(self.key, **self.args)

    def test_rebuild_mismatch_or_exception_keeps_recipe(self):
        for result in (b"other", bytearray(b"data"), RuntimeError("rebuild failed")):
            key = StateKey("tenant-a", repr(result), "v1", ("tokens-v1",))
            def rebuild(value=result):
                if isinstance(value, Exception):
                    raise value
                return value
            self.store.register(key, b"data", recipe=rebuild)
            self.store.drop_to_recipe(key, **self.args)
            with self.assertRaises((StateIntegrityError, RuntimeError)):
                self.store.acquire(key, **self.args)
            desc = self.store.describe(key, tenant="tenant-a")
            self.assertEqual((desc["tier"], desc["pins"]), ("recipe", 0))

    def test_capacity_refusal_preserves_source(self):
        self.store.close()
        self.store = TieredStore(self.temp.name, max_ram_bytes=5, max_file_bytes=5)
        self.store.register(self.key, b"data")
        self.store.demote(self.key, codec="raw", **self.args)
        other = StateKey("tenant-a", "other", "v1")
        self.store.register(other, b"xx")
        with self.assertRaises(StateCapacityError):
            self.store.acquire(self.key, **self.args)
        self.assertEqual(self.store.describe(self.key, tenant="tenant-a")["tier"], "file")
        self.assertEqual(self.store.stats()["ram_bytes"], 2)
        with self.assertRaises(StateCapacityError):
            self.store.demote(other, tenant="tenant-a", dependencies=(), now=1, codec="raw")
        self.assertEqual(self.store.describe(other, tenant="tenant-a")["tier"], "ram")

    def test_key_paths_confined_and_store_owns_only_its_subdirectory(self):
        sibling = Path(self.temp.name) / "keep.txt"
        sibling.write_text("keep")
        key = StateKey("tenant-a", "../../outside", "../v", ("tokens-v1",))
        self.store.register(key, b"data")
        self.store.demote(key, **self.args)
        path = Path(self.store.describe(key, tenant="tenant-a")["path"])
        self.assertEqual(path.parent, self.store.directory)
        owned = self.store.directory
        self.store.close()
        self.assertFalse(owned.exists())
        self.assertEqual(sibling.read_text(), "keep")

    def test_immutable_registration_and_argument_validation(self):
        self.store.register(self.key, b"data")
        with self.assertRaises(ValueError):
            self.store.register(self.key, b"replacement")
        with self.assertRaises(ValueError):
            self.store.demote(self.key, codec="unknown", **self.args)
        with self.assertRaises(TypeError):
            self.store.register(StateKey("a", "x", "v"), bytearray(b"x"))
        with self.assertRaises(ValueError):
            TieredStore(self.temp.name, max_ram_bytes=-1)


if __name__ == "__main__":
    unittest.main()
