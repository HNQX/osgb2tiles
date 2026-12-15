import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from osgb2tiles_gui import prune_generated_lods


class PruneGeneratedLodsTests(unittest.TestCase):
    def test_removes_deep_lod_subtrees_and_unreferenced_assets(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            output = Path(temp_dir)
            block = output / "Data" / "Tile_001"
            block.mkdir(parents=True)

            for name in (
                "Tile_001.glb",
                "Tile_001_L20_abc.glb",
                "Tile_001_L21_def.glb",
                "Tile_001_L22_ghi.glb",
            ):
                (block / name).write_bytes(b"tile")

            tileset = {
                "asset": {"version": "1.1"},
                "root": {
                    "geometricError": 10,
                    "content": {"uri": "./Tile_001.glb"},
                    "children": [
                        {
                            "geometricError": 5,
                            "content": {"uri": "./Tile_001_L20_abc.osgb.glb"},
                            "children": [
                                {
                                    "geometricError": 2,
                                    "content": {"uri": "./Tile_001_L21_def.glb"},
                                    "children": [
                                        {
                                            "geometricError": 1,
                                            "content": {"uri": "./Tile_001_L22_ghi.glb"},
                                        }
                                    ],
                                }
                            ],
                        }
                    ],
                },
            }
            tileset_path = block / "tileset.json"
            tileset_path.write_text(json.dumps(tileset), encoding="utf-8")

            pruned, deleted = prune_generated_lods(output, 20)

            self.assertEqual((pruned, deleted), (2, 2))
            result = json.loads(tileset_path.read_text(encoding="utf-8"))
            root = result["root"]
            self.assertEqual(root["children"][0]["geometricError"], 0)
            self.assertNotIn("children", root["children"][0])
            self.assertTrue((block / "Tile_001_L20_abc.glb").exists())
            self.assertFalse((block / "Tile_001_L21_def.glb").exists())
            self.assertFalse((block / "Tile_001_L22_ghi.glb").exists())

    def test_negative_cutoff_preserves_existing_tileset(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            output = Path(temp_dir)
            block = output / "Data" / "Tile_001"
            block.mkdir(parents=True)
            tileset_path = block / "tileset.json"
            original = {
                "root": {
                    "geometricError": 1,
                    "children": [
                        {"content": {"uri": "./Tile_001_L21_abc.glb"}}
                    ],
                }
            }
            tileset_path.write_text(json.dumps(original), encoding="utf-8")

            self.assertEqual(prune_generated_lods(output, -1), (0, 0))
            self.assertEqual(json.loads(tileset_path.read_text(encoding="utf-8")), original)


if __name__ == "__main__":
    unittest.main()
