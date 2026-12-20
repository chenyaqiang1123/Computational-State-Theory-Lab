"""Check real round trips; timing values never gate correctness."""
from functools import partial
import tempfile
import unittest

from experiments.exp003 import MODES, RecipeSpec, materialize, one_sample, percentile


class MeasuredStateTests(unittest.TestCase):
    def test_recipe_is_deterministic_and_has_no_original_payload(self):
        spec = RecipeSpec(4096, "entropy", 64, 123)
        recipe = partial(materialize, spec)
        self.assertEqual(recipe(), materialize(spec))
        self.assertEqual(recipe.args, (spec,))
        self.assertFalse(any(isinstance(v, bytes) for v in vars(spec).values()))

    def test_all_real_storage_paths_restore_and_release(self):
        with tempfile.TemporaryDirectory() as root:
            for shape in ("periodic", "entropy"):
                spec = RecipeSpec(4096, shape, 64, 123)
                for mode in MODES:
                    with self.subTest(shape=shape, mode=mode):
                        row = one_sample(root, spec, mode, 0)
                        self.assertTrue(row["verified"])
                        self.assertGreaterEqual(row["restore_ns"], 0)
                        self.assertGreaterEqual(row["transition_ns"], 0)
                        if mode == "recipe":
                            self.assertEqual(row["stored_payload_bytes"], 0)
                            self.assertEqual(row["rebuilds"], 1)
                        elif mode == "file_raw":
                            self.assertEqual(row["file_bytes_before_restore"], 4096)
                            self.assertEqual(row["file_restores"], 1)
                        elif mode == "file_zlib":
                            self.assertGreater(row["file_bytes_before_restore"], 0)
                            self.assertEqual(row["file_restores"], 1)
                        else:
                            self.assertEqual(row["ram_bytes_before_restore"], 4096)

    def test_quantile_definition_and_bad_recipe(self):
        self.assertEqual(percentile(list(range(1, 13)), .95), 12)
        self.assertEqual(percentile(list(range(1, 13)), .5), 6)
        with self.assertRaises(ValueError):
            materialize(RecipeSpec(0, "entropy", 64, 1))


if __name__ == "__main__":
    unittest.main()
