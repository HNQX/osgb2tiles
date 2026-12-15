import json
import struct
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from osgb2tiles_gui import (
    _read_glb,
    _read_tile_glb,
    _serialize_glb,
    merge_deep_lod_siblings,
)


def make_glb(seed):
    document = {
        "asset": {"version": "2.0"},
        "buffers": [{"byteLength": 8}],
        "bufferViews": [
            {"buffer": 0, "byteOffset": 0, "byteLength": 4},
            {"buffer": 0, "byteOffset": 4, "byteLength": 4},
        ],
        "accessors": [
            {"componentType": 5126, "count": 3, "type": "VEC3"},
            {"componentType": 5126, "count": 3, "type": "VEC2"},
            {"componentType": 5125, "count": 3, "type": "SCALAR"},
        ],
        "images": [{"bufferView": 0, "mimeType": "image/ktx2"}],
        "samplers": [{}],
        "textures": [
            {"extensions": {"KHR_texture_basisu": {"source": 0}}, "sampler": 0}
        ],
        "materials": [
            {"pbrMetallicRoughness": {"baseColorTexture": {"index": 0}}}
        ],
        "meshes": [{
            "primitives": [{
                "attributes": {"POSITION": 0, "TEXCOORD_0": 1},
                "indices": 2,
                "material": 0,
                "extensions": {
                    "KHR_draco_mesh_compression": {
                        "bufferView": 1,
                        "attributes": {"POSITION": 0, "TEXCOORD_0": 1},
                    }
                },
            }]
        }],
        "nodes": [{"mesh": 0}],
        "scenes": [{"nodes": [0]}],
        "scene": 0,
        "extensionsUsed": [
            "KHR_texture_basisu",
            "KHR_draco_mesh_compression",
        ],
        "extensionsRequired": [
            "KHR_texture_basisu",
            "KHR_draco_mesh_compression",
        ],
    }
    return _serialize_glb(document, bytes([seed]) * 8)


def write_b3dm(path, glb):
    feature_json = b'{"BATCH_LENGTH":0}'
    feature_json += b" " * ((-len(feature_json)) % 8)
    batch_json = b"{}"
    batch_json += b" " * ((-len(batch_json)) % 8)
    total = 28 + len(feature_json) + len(batch_json) + len(glb)
    header = struct.pack(
        "<4s6I", b"b3dm", 1, total, len(feature_json), 0, len(batch_json), 0
    )
    path.write_bytes(header + feature_json + batch_json + glb)


def tile(name, lod, x, extension=".glb"):
    return {
        "boundingVolume": {
            "box": [x, 0, 0, 1, 0, 0, 0, 1, 0, 0, 0, 1]
        },
        "geometricError": 12 if lod == 21 else 0,
        "refine": "REPLACE",
        "content": {"uri": f"./{name}{extension}"},
    }


class MergeDeepLodSiblingsTests(unittest.TestCase):
    def _create_output(self, extension=".glb", with_l22=True):
        temp_dir = tempfile.TemporaryDirectory()
        output = Path(temp_dir.name)
        block = output / "Data" / "Tile_001"
        block.mkdir(parents=True)

        root = tile("Tile_001_L20_root", 20, 0, extension)
        source_paths = []
        for i in range(2):
            l21 = tile(f"Tile_001_L21_{i}", 21, i * 10, extension)
            if with_l22:
                l21["children"] = []
                for j in range(2):
                    l22 = tile(f"Tile_001_L22_{i}{j}", 22, i * 10 + j, extension)
                    l21["children"].append(l22)
                    source_paths.append(block / l22["content"]["uri"][2:])
            root.setdefault("children", []).append(l21)
            source_paths.append(block / l21["content"]["uri"][2:])

        root_path = block / root["content"]["uri"][2:]
        source_paths.append(root_path)
        for index, path in enumerate(source_paths):
            glb = make_glb(index + 1)
            if extension == ".b3dm":
                write_b3dm(path, glb)
            else:
                path.write_bytes(glb)
        tileset_path = block / "tileset.json"
        original = {"asset": {"version": "1.1"}, "root": root}
        tileset_path.write_text(json.dumps(original), encoding="utf-8")
        return temp_dir, output, block, tileset_path, original, source_paths

    def test_merges_l21_and_l22_siblings_and_preserves_glb_references(self):
        temp_dir, output, block, tileset_path, _, source_paths = self._create_output()
        with temp_dir:
            groups, tiles, deleted = merge_deep_lod_siblings(output)

            self.assertEqual((groups, tiles, deleted), (2, 6, 6))
            result = json.loads(tileset_path.read_text(encoding="utf-8"))
            root = result["root"]
            l21 = root["children"][0]
            l22 = l21["children"][0]
            self.assertEqual(len(root["children"]), 1)
            self.assertEqual(len(l21["children"]), 1)
            self.assertEqual(l21["geometricError"], 12)
            self.assertEqual(l21["boundingVolume"]["box"][0], 5)
            self.assertEqual(l21["boundingVolume"]["box"][3], 6)

            merged_l21 = block / l21["content"]["uri"][2:]
            merged_l22 = block / l22["content"]["uri"][2:]
            for path, expected_meshes in ((merged_l21, 2), (merged_l22, 4)):
                document, binary = _read_glb(path.read_bytes())
                self.assertEqual(len(document["meshes"]), expected_meshes)
                self.assertEqual(len(document["nodes"]), expected_meshes)
                self.assertEqual(len(document["images"]), expected_meshes)
                self.assertEqual(len(binary), expected_meshes * 8)
                self.assertEqual(len(document["bufferViews"]), expected_meshes * 2)

            document, binary = _read_glb(merged_l22.read_bytes())
            self.assertEqual(
                binary,
                bytes([1]) * 8 + bytes([2]) * 8
                + bytes([4]) * 8 + bytes([5]) * 8,
            )
            self.assertEqual(document["scenes"][0]["nodes"], [0, 1, 2, 3])
            self.assertEqual(
                document["meshes"][1]["primitives"][0]["attributes"]["POSITION"], 3
            )
            self.assertEqual(
                document["meshes"][1]["primitives"][0]["extensions"]
                ["KHR_draco_mesh_compression"]["bufferView"], 3
            )
            self.assertEqual(
                document["textures"][1]["extensions"]
                ["KHR_texture_basisu"]["source"], 1
            )
            self.assertTrue(all(not path.exists() for path in source_paths[:-1]))
            self.assertTrue(source_paths[-1].exists())

    def test_merges_b3dm_payloads(self):
        temp_dir, output, block, tileset_path, _, source_paths = self._create_output(
            extension=".b3dm", with_l22=False
        )
        with temp_dir:
            groups, tiles, deleted = merge_deep_lod_siblings(output)
            self.assertEqual((groups, tiles, deleted), (1, 2, 2))
            result = json.loads(tileset_path.read_text(encoding="utf-8"))
            merged_path = block / result["root"]["children"][0]["content"]["uri"][2:]
            document, _ = _read_glb(_read_tile_glb(merged_path))
            self.assertEqual(len(document["meshes"]), 2)
            self.assertEqual(merged_path.suffix, ".b3dm")

    def test_invalid_glb_does_not_replace_tileset_or_remove_sources(self):
        temp_dir, output, _, tileset_path, original, source_paths = self._create_output(
            with_l22=False
        )
        with temp_dir:
            source_paths[1].write_bytes(b"not a GLB")
            with self.assertRaises(ValueError):
                merge_deep_lod_siblings(output)
            self.assertEqual(json.loads(tileset_path.read_text(encoding="utf-8")), original)
            self.assertTrue(all(path.exists() for path in source_paths))


if __name__ == "__main__":
    unittest.main()
