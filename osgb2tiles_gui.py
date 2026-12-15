#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""osgb2tiles_gui.py - OSGB→3D Tiles GUI v2.2"""
import tkinter as tk
from tkinter import ttk, filedialog, messagebox, scrolledtext
import copy, json, os, struct, sys, threading, subprocess, queue, tempfile, re, math, webbrowser
import xml.etree.ElementTree as ET
import http.server, socketserver
from pathlib import Path
from urllib.parse import unquote, urlsplit

APP_TITLE = "OSGB → 3D Tiles 转换工具  v2.2"
CONFIG_FILE = "osgb2tiles_config.json"
_HERE = Path(sys.executable).parent if getattr(sys,'frozen',False) else Path(__file__).parent
# exe 优先在 build\bin 目录（调试模式），其次在 GUI 同目录（发布模式）
_EXE_BUILD = _HERE / "build" / "bin" / "osgb2tiles.exe"
_EXE_LOCAL = _HERE / "osgb2tiles.exe"
EXE = str(_EXE_BUILD) if _EXE_BUILD.exists() else str(_EXE_LOCAL)
ICON  = str(_HERE / "osgb2tiles_gui.ico")

BG="#1e1e2e"; BG2="#181825"; SURF="#313244"; OVL="#45475a"
FG="#cdd6f4"; FGS="#a6adc8"; FGM="#585b70"
BLU="#89b4fa"; GRN="#a6e3a1"; RED="#f38ba8"; YLW="#f9e2af"; SKY="#89dceb"; TEA="#94e2d5"

_SOURCE_LOD_RE = re.compile(r"_L(\d+)(?:_|$)")

def _local_tile_asset(tileset_path, uri, output_root):
    if not isinstance(uri, str):
        return None
    parsed = urlsplit(uri)
    if parsed.scheme or parsed.netloc or not parsed.path:
        return None
    candidate = (tileset_path.parent / unquote(parsed.path)).resolve()
    try:
        candidate.relative_to(output_root)
    except ValueError:
        return None
    if candidate.suffix.lower() not in (".glb", ".b3dm"):
        return None
    return candidate

def _tile_source_lod(tile):
    content = tile.get("content")
    uri = content.get("uri") if isinstance(content, dict) else None
    if not isinstance(uri, str):
        return None
    name = Path(unquote(urlsplit(uri).path)).stem
    match = _SOURCE_LOD_RE.search(name)
    return int(match.group(1)) if match else None

def _collect_tile_assets(tile, tileset_path, output_root, assets):
    contents = []
    content = tile.get("content")
    if isinstance(content, dict):
        contents.append(content)
    extra_contents = tile.get("contents")
    if isinstance(extra_contents, list):
        contents.extend(item for item in extra_contents if isinstance(item, dict))
    for item in contents:
        asset = _local_tile_asset(tileset_path, item.get("uri"), output_root)
        if asset:
            assets.add(asset)
    for child in tile.get("children", []):
        if isinstance(child, dict):
            _collect_tile_assets(child, tileset_path, output_root, assets)

def _tile_count(tile):
    return 1 + sum(
        _tile_count(child)
        for child in tile.get("children", [])
        if isinstance(child, dict)
    )

def _prune_tile_children(tile, tileset_path, output_root, max_lod, assets):
    children = tile.get("children")
    if not isinstance(children, list):
        return 0

    kept = []
    pruned = 0
    for child in children:
        if not isinstance(child, dict):
            kept.append(child)
            continue
        lod = _tile_source_lod(child)
        if lod is not None and lod > max_lod:
            _collect_tile_assets(child, tileset_path, output_root, assets)
            pruned += _tile_count(child)
        else:
            pruned += _prune_tile_children(
                child, tileset_path, output_root, max_lod, assets
            )
            kept.append(child)

    if kept:
        tile["children"] = kept
    else:
        tile.pop("children", None)
        tile["geometricError"] = 0
    return pruned

def _write_json_atomically(path, data):
    temporary_path = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", newline="\n",
            dir=path.parent, prefix=path.name + ".", suffix=".tmp",
            delete=False
        ) as temporary:
            temporary_path = Path(temporary.name)
            json.dump(data, temporary, ensure_ascii=False, indent=2)
            temporary.write("\n")
        os.replace(temporary_path, path)
    finally:
        if temporary_path and temporary_path.exists():
            temporary_path.unlink()

def prune_generated_lods(output_dir, max_lod):
    if max_lod < 0:
        return 0, 0

    output_root = Path(output_dir).resolve()
    data_root = output_root / "Data"
    if not data_root.is_dir():
        return 0, 0

    tilesets = []
    candidate_assets = set()
    pruned_tiles = 0
    for path in data_root.rglob("tileset.json"):
        with path.open(encoding="utf-8") as source:
            data = json.load(source)
        root = data.get("root")
        if not isinstance(root, dict):
            raise ValueError(f"Invalid tileset root: {path}")
        removed = _prune_tile_children(
            root, path, output_root, max_lod, candidate_assets
        )
        pruned_tiles += removed
        tilesets.append((path, data, removed > 0))

    retained_assets = set()
    for path, data, _ in tilesets:
        _collect_tile_assets(data["root"], path, output_root, retained_assets)

    for path, data, changed in tilesets:
        if changed:
            _write_json_atomically(path, data)

    removed_assets = 0
    for asset in candidate_assets - retained_assets:
        if asset.is_file():
            asset.unlink()
            removed_assets += 1
    return pruned_tiles, removed_assets

_GLB_JSON_CHUNK = 0x4E4F534A
_GLB_BIN_CHUNK = 0x004E4942

def _read_glb(data):
    if len(data) < 20:
        raise ValueError("GLB 文件过短")
    magic, version, total_length = struct.unpack_from("<4sII", data, 0)
    if magic != b"glTF" or version != 2 or total_length != len(data):
        raise ValueError("不支持的 GLB 文件头")

    document = None
    binary = None
    offset = 12
    while offset < total_length:
        if offset + 8 > total_length:
            raise ValueError("GLB chunk 头不完整")
        chunk_length, chunk_type = struct.unpack_from("<II", data, offset)
        offset += 8
        end = offset + chunk_length
        if end > total_length:
            raise ValueError("GLB chunk 超出文件长度")
        chunk = data[offset:end]
        if chunk_type == _GLB_JSON_CHUNK:
            if document is not None:
                raise ValueError("GLB 包含多个 JSON chunk")
            document = json.loads(chunk.decode("utf-8"))
        elif chunk_type == _GLB_BIN_CHUNK:
            if binary is not None:
                raise ValueError("GLB 包含多个 BIN chunk")
            binary = chunk
        else:
            raise ValueError("GLB 包含无法安全合并的未知 chunk")
        offset = end

    if document is None:
        raise ValueError("GLB 缺少 JSON chunk")
    buffers = document.get("buffers", [])
    if len(buffers) != 1 or "uri" in buffers[0]:
        raise ValueError("仅支持单个内嵌 buffer 的 GLB")
    byte_length = buffers[0].get("byteLength")
    if not isinstance(byte_length, int) or byte_length < 0:
        raise ValueError("GLB buffer.byteLength 无效")
    binary = binary or b""
    if byte_length > len(binary):
        raise ValueError("GLB BIN chunk 小于 buffer.byteLength")
    return document, binary[:byte_length]

def _read_tile_glb(path):
    data = path.read_bytes()
    if path.suffix.lower() != ".b3dm":
        return data
    if len(data) < 28 or data[:4] != b"b3dm":
        raise ValueError(f"无效的 B3DM 文件: {path}")
    version, total, ft_json, ft_bin, bt_json, bt_bin = struct.unpack_from(
        "<6I", data, 4
    )
    glb_offset = 28 + ft_json + ft_bin + bt_json + bt_bin
    if version != 1 or total != len(data) or glb_offset >= len(data):
        raise ValueError(f"B3DM 头长度无效: {path}")
    return data[glb_offset:]

def _serialize_glb(document, binary):
    document["buffers"] = [{"byteLength": len(binary)}]
    json_chunk = json.dumps(
        document, ensure_ascii=False, separators=(",", ":")
    ).encode("utf-8")
    json_chunk += b" " * ((-len(json_chunk)) % 4)
    bin_chunk = binary + b"\0" * ((-len(binary)) % 4)
    total_length = 12 + 8 + len(json_chunk) + 8 + len(bin_chunk)
    if total_length > 0xFFFFFFFF:
        raise ValueError("合并后的 GLB 超过 4GB 限制")
    data = bytearray(struct.pack("<4sII", b"glTF", 2, total_length))
    data.extend(struct.pack("<II", len(json_chunk), _GLB_JSON_CHUNK))
    data.extend(json_chunk)
    data.extend(struct.pack("<II", len(bin_chunk), _GLB_BIN_CHUNK))
    data.extend(bin_chunk)
    return data

def _write_binary_atomically(path, data):
    temporary_path = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="wb", dir=path.parent, prefix=path.name + ".", suffix=".tmp",
            delete=False
        ) as temporary:
            temporary_path = Path(temporary.name)
            temporary.write(data)
        os.replace(temporary_path, path)
    finally:
        if temporary_path and temporary_path.exists():
            temporary_path.unlink()

def _write_glb(path, document, binary):
    _write_binary_atomically(path, _serialize_glb(document, binary))

def _offset_texture_infos(value, texture_offset, key=""):
    if isinstance(value, dict):
        if key.endswith("Texture") and isinstance(value.get("index"), int):
            value["index"] += texture_offset
        for child_key, child in value.items():
            _offset_texture_infos(child, texture_offset, child_key)
    elif isinstance(value, list):
        for child in value:
            _offset_texture_infos(child, texture_offset)

def _build_merged_glb(paths):
    documents = []
    binaries = []
    for path in paths:
        document, binary = _read_glb(_read_tile_glb(path))
        if document.get("extensions") or any(
            document.get(key) for key in ("animations", "cameras", "skins")
        ):
            raise ValueError(f"GLB 含有暂不支持合并的扩展数据: {path.name}")
        documents.append(document)
        binaries.append(binary)

    asset_version = documents[0].get("asset", {}).get("version")
    if any(doc.get("asset", {}).get("version") != asset_version for doc in documents):
        raise ValueError("同组 GLB 的 glTF 版本不一致")

    array_names = (
        "bufferViews", "accessors", "images", "samplers", "textures",
        "materials", "meshes", "nodes"
    )
    merged = copy.deepcopy(documents[0])
    for name in array_names:
        merged[name] = []
    merged["scenes"] = []
    merged["scene"] = 0
    merged["buffers"] = []
    merged["extensionsUsed"] = []
    merged["extensionsRequired"] = []
    binary_out = bytearray()
    scene_nodes = []
    for doc, source_binary in zip(documents, binaries):
        offsets = {name: len(merged[name]) for name in array_names}
        binary_base = (len(binary_out) + 3) & ~3
        binary_out.extend(b"\0" * (binary_base - len(binary_out)))
        binary_out.extend(source_binary)

        for view in doc.get("bufferViews", []):
            view = copy.deepcopy(view)
            if view.get("buffer", 0) != 0:
                raise ValueError("GLB bufferView 引用了非零 buffer")
            byte_offset = view.get("byteOffset", 0)
            byte_length = view.get("byteLength", -1)
            if (not isinstance(byte_offset, int) or not isinstance(byte_length, int)
                    or byte_offset < 0 or byte_length < 0
                    or byte_offset + byte_length > len(source_binary)):
                raise ValueError("GLB bufferView 超出 BIN chunk")
            view["buffer"] = 0
            view["byteOffset"] = binary_base + byte_offset
            merged["bufferViews"].append(view)

        for accessor in doc.get("accessors", []):
            accessor = copy.deepcopy(accessor)
            if "bufferView" in accessor:
                accessor["bufferView"] += offsets["bufferViews"]
            sparse = accessor.get("sparse", {})
            if sparse:
                sparse["indices"]["bufferView"] += offsets["bufferViews"]
                sparse["values"]["bufferView"] += offsets["bufferViews"]
            merged["accessors"].append(accessor)

        for image in doc.get("images", []):
            image = copy.deepcopy(image)
            if "uri" in image:
                raise ValueError("GLB 含有外部纹理，不能安全合并")
            if "bufferView" in image:
                image["bufferView"] += offsets["bufferViews"]
            merged["images"].append(image)

        for sampler in doc.get("samplers", []):
            merged["samplers"].append(copy.deepcopy(sampler))

        for texture in doc.get("textures", []):
            texture = copy.deepcopy(texture)
            if isinstance(texture.get("source"), int) and texture["source"] >= 0:
                texture["source"] += offsets["images"]
            if isinstance(texture.get("sampler"), int) and texture["sampler"] >= 0:
                texture["sampler"] += offsets["samplers"]
            for name in ("KHR_texture_basisu", "EXT_texture_webp"):
                extension = texture.get("extensions", {}).get(name)
                if isinstance(extension, dict) and isinstance(extension.get("source"), int):
                    extension["source"] += offsets["images"]
            merged["textures"].append(texture)

        for material in doc.get("materials", []):
            material = copy.deepcopy(material)
            _offset_texture_infos(material, offsets["textures"])
            merged["materials"].append(material)

        for mesh in doc.get("meshes", []):
            mesh = copy.deepcopy(mesh)
            if mesh.get("extensions"):
                raise ValueError("GLB mesh 含有暂不支持重映射的扩展")
            for primitive in mesh.get("primitives", []):
                unsupported = set(primitive.get("extensions", {})) - {
                    "KHR_draco_mesh_compression"
                }
                if unsupported:
                    raise ValueError(
                        "GLB primitive 含有暂不支持重映射的扩展: "
                        + ", ".join(sorted(unsupported))
                    )
                primitive["attributes"] = {
                    key: index + offsets["accessors"]
                    for key, index in primitive.get("attributes", {}).items()
                }
                if isinstance(primitive.get("indices"), int):
                    primitive["indices"] += offsets["accessors"]
                if isinstance(primitive.get("material"), int) and primitive["material"] >= 0:
                    primitive["material"] += offsets["materials"]
                for target in primitive.get("targets", []):
                    for key, index in target.items():
                        target[key] = index + offsets["accessors"]
                draco = primitive.get("extensions", {}).get(
                    "KHR_draco_mesh_compression"
                )
                if draco:
                    draco["bufferView"] += offsets["bufferViews"]
                    draco["attributes"] = {
                        key: index + offsets["accessors"]
                        for key, index in draco.get("attributes", {}).items()
                    }
            merged["meshes"].append(mesh)

        node_offset = offsets["nodes"]
        for node in doc.get("nodes", []):
            node = copy.deepcopy(node)
            if node.get("extensions"):
                raise ValueError("GLB node 含有暂不支持重映射的扩展")
            if isinstance(node.get("mesh"), int):
                node["mesh"] += offsets["meshes"]
            node["children"] = [
                child + node_offset for child in node.get("children", [])
            ]
            merged["nodes"].append(node)

        scenes = doc.get("scenes", [])
        if scenes:
            scene_index = doc.get("scene", 0)
            if scene_index < 0 or scene_index >= len(scenes):
                raise ValueError("GLB 默认 scene 索引无效")
            scene_nodes.extend(
                node + node_offset for node in scenes[scene_index].get("nodes", [])
            )
        else:
            child_nodes = {
                child
                for node in doc.get("nodes", [])
                for child in node.get("children", [])
            }
            scene_nodes.extend(
                node_offset + index
                for index in range(len(doc.get("nodes", [])))
                if index not in child_nodes
            )

        for key in ("extensionsUsed", "extensionsRequired"):
            for extension in doc.get(key, []):
                if extension not in merged[key]:
                    merged[key].append(extension)
    binary_out.extend(b"\0" * ((-len(binary_out)) % 4))
    merged["buffers"] = [{"byteLength": len(binary_out)}]
    merged["scenes"] = [{"nodes": scene_nodes}]
    merged.setdefault("asset", {})["generator"] = "osgb2tiles sibling LOD merge"
    return merged, bytes(binary_out)

def _merge_glb_files(paths, output_path):
    document, binary = _build_merged_glb(paths)
    _write_glb(output_path, document, binary)

def _merge_deep_lod_children(children, parent, tileset_path, output_root,
                             created_assets, obsolete_assets, stats):
    if not children:
        return children
    if any(not isinstance(child, dict) for child in children):
        return _merge_children_individually(
            children, tileset_path, output_root,
            created_assets, obsolete_assets, stats
        )
    lods = [_tile_source_lod(child) for child in children]
    if (len(children) < 2 or lods[0] is None or lods[0] < 21
            or any(level != lods[0] for level in lods)
            or any(not isinstance(child.get("content"), dict)
                   or "uri" not in child["content"] for child in children)):
        return _merge_children_individually(
            children, tileset_path, output_root,
            created_assets, obsolete_assets, stats
        )

    common_keys = set(children[0]) - {
        "boundingVolume", "content", "geometricError", "children"
    }
    if any(set(child) - {
        "boundingVolume", "content", "geometricError", "children"
    } != common_keys for child in children):
        return _merge_children_individually(
            children, tileset_path, output_root,
            created_assets, obsolete_assets, stats
        )
    if any(
        child.get(key) != children[0].get(key)
        for key in common_keys for child in children[1:]
    ):
        return _merge_children_individually(
            children, tileset_path, output_root,
            created_assets, obsolete_assets, stats
        )

    source_assets = []
    suffixes = set()
    for child in children:
        asset = _local_tile_asset(
            tileset_path, child["content"].get("uri"), output_root
        )
        if asset is None:
            raise ValueError("细层瓦片不是输出目录内的本地 GLB/B3DM")
        if asset.parent != tileset_path.parent.resolve():
            raise ValueError("细层瓦片引用跨出了当前 block 目录")
        source_assets.append(asset)
        suffixes.add(asset.suffix.lower())
    if len(suffixes) != 1:
        raise ValueError("同一细层组混用了 GLB 和 B3DM")

    parent_content = parent.get("content")
    parent_asset = (
        _local_tile_asset(tileset_path, parent_content.get("uri"), output_root)
        if isinstance(parent_content, dict) else None
    )
    base_name = parent_asset.stem if parent_asset else source_assets[0].stem
    output_path = tileset_path.parent / f"{base_name}_L{lods[0]}_siblings{suffixes.pop()}"
    uri = "./" + output_path.name

    grandchildren = []
    for child, asset in zip(children, source_assets):
        grandchildren.extend(child.get("children", []))
        obsolete_assets.add(asset)
    merged_node = {
        key: copy.deepcopy(children[0][key]) for key in common_keys
    }
    merged_node.update({
        "boundingVolume": _tile_bbox_box_for_group(children),
        "geometricError": max(
            float(child.get("geometricError", 0)) for child in children
        ),
        "content": {"uri": uri},
    })
    if grandchildren:
        merged_node["children"] = _merge_deep_lod_children(
            grandchildren, merged_node, tileset_path, output_root,
            created_assets, obsolete_assets, stats
        )

    _write_merged_tile_content(source_assets, output_path)
    created_assets.add(output_path)
    stats["groups"] += 1
    stats["tiles"] += len(source_assets)
    return [merged_node]

def _tile_bbox_box_for_group(tiles):
    corners = []
    for tile in tiles:
        box = tile.get("boundingVolume", {}).get("box")
        if not isinstance(box, list) or len(box) != 12:
            raise ValueError("细层瓦片缺少有效的 boundingVolume.box")
        center = box[:3]
        axes = (box[3:6], box[6:9], box[9:12])
        for x_sign in (-1, 1):
            for y_sign in (-1, 1):
                for z_sign in (-1, 1):
                    corners.append([
                        center[i] + x_sign * axes[0][i]
                        + y_sign * axes[1][i] + z_sign * axes[2][i]
                        for i in range(3)
                    ])
    minimum = [min(point[i] for point in corners) for i in range(3)]
    maximum = [max(point[i] for point in corners) for i in range(3)]
    midpoint = [(minimum[i] + maximum[i]) / 2 for i in range(3)]
    half = [(maximum[i] - minimum[i]) / 2 for i in range(3)]
    return {"box": [
        midpoint[0], midpoint[1], midpoint[2],
        half[0], 0, 0, 0, half[1], 0, 0, 0, half[2]
    ]}

def _merge_children_individually(children, tileset_path, output_root,
                                 created_assets, obsolete_assets, stats):
    for child in children:
        if isinstance(child, dict) and isinstance(child.get("children"), list):
            child["children"] = _merge_deep_lod_children(
                child["children"], child, tileset_path, output_root,
                created_assets, obsolete_assets, stats
            )
    return children

def _write_merged_tile_content(paths, output_path):
    if output_path.suffix.lower() == ".b3dm":
        ft_json = b'{"BATCH_LENGTH":0}'
        ft_json += b" " * ((-len(ft_json)) % 8)
        bt_json = b"{}"
        bt_json += b" " * ((-len(bt_json)) % 8)
        document, binary = _build_merged_glb(paths)
        glb = _serialize_glb(document, binary)
        total = 28 + len(ft_json) + len(bt_json) + len(glb)
        if total > 0xFFFFFFFF:
            raise ValueError("合并后的 B3DM 超过 4GB 限制")
        header = struct.pack("<4s6I", b"b3dm", 1, total, len(ft_json), 0,
                             len(bt_json), 0)
        _write_binary_atomically(output_path, header + ft_json + bt_json + glb)
    else:
        _merge_glb_files(paths, output_path)

def merge_deep_lod_siblings(output_dir):
    output_root = Path(output_dir).resolve()
    data_root = output_root / "Data"
    if not data_root.is_dir():
        return 0, 0, 0

    group_count = 0
    tile_count = 0
    deleted_count = 0
    for tileset_path in sorted(data_root.glob("*/tileset.json")):
        with tileset_path.open(encoding="utf-8") as source:
            data = json.load(source)
        root = data.get("root")
        if not isinstance(root, dict):
            raise ValueError(f"Invalid tileset root: {tileset_path}")

        created_assets = set()
        obsolete_assets = set()
        stats = {"groups": 0, "tiles": 0}
        try:
            children = root.get("children")
            if isinstance(children, list):
                root["children"] = _merge_deep_lod_children(
                    children, root, tileset_path, output_root,
                    created_assets, obsolete_assets, stats
                )
            if stats["groups"]:
                _write_json_atomically(tileset_path, data)
        except Exception:
            for asset in created_assets:
                if asset.is_file():
                    asset.unlink()
            raise
        if stats["groups"]:
            retained_assets = set()
            _collect_tile_assets(root, tileset_path, output_root, retained_assets)
            for asset in obsolete_assets - retained_assets:
                if asset.is_file():
                    asset.unlink()
                    deleted_count += 1
            group_count += stats["groups"]
            tile_count += stats["tiles"]

    return group_count, tile_count, deleted_count

def _gauss_inv(x,y,z=0):
    a=6378137.;f=1/298.257222101;e2=2*f-f*f;ep2=e2/(1-e2)
    east,north=x,y
    if y>x and y>1e7: east,north=y,x
    zone=int(east//1e6)
    if 13<=zone<=45: CM=zone*3.; east-=zone*1e6
    else: return None,None,z
    N0=north;E0=east-5e5
    A0=1-e2/4-3*e2**2/64-5*e2**3/256;A2=3/8*(e2+e2**2/4+15*e2**3/128)
    A4=15/256*(e2**2+3*e2**3/4);A6=35*e2**3/3072
    phi=N0/a
    for _ in range(10):
        M=a*(A0*phi-A2*math.sin(2*phi)+A4*math.sin(4*phi)-A6*math.sin(6*phi))
        dM=a*(A0-2*A2*math.cos(2*phi)+4*A4*math.cos(4*phi)-6*A6*math.cos(6*phi))
        phi+=(N0-M)/dM
    sn=math.sin(phi);cn=math.cos(phi);tn=sn/cn
    N=a/math.sqrt(1-e2*sn*sn);T=tn*tn;C=ep2*cn*cn
    R=a*(1-e2)/(1-e2*sn*sn)**1.5;D=E0/N
    lat=phi-(N*tn/R)*(D**2/2-(5+3*T+10*C-4*C*C-9*ep2)*D**4/24+(61+90*T+298*C+45*T*T-252*ep2-3*C*C)*D**6/720)
    lon=math.radians(CM)+(D-(1+2*T+C)*D**3/6+(5-2*C+28*T-3*C*C+8*ep2+24*T*T)*D**5/120)/cn
    return math.degrees(lon),math.degrees(lat),z

def try_meta(d):
    for fp in [str(Path(d)/f) for f in ("metadata.xml","production_meta.xml","doc.xml","Data/metadata.xml")]:
        if not os.path.exists(fp): continue
        try:
            root=ET.parse(fp).getroot()
            se=root.find(".//SRS"); oe=root.find(".//SRSOrigin")
            if se is None or oe is None: continue
            srs=(se.text or "").strip()
            pts=[(v.strip()) for v in (oe.text or "0,0,0").split(",")]
            x,y=float(pts[0]),float(pts[1]); z=float(pts[2]) if len(pts)>2 else 0.
            m=re.search(r'EPSG:(\d+)',srs); epsg=int(m.group(1)) if m else 0
            if not srs or epsg==4326 or 'WGS' in srs.upper():
                if -180<=x<=180 and -90<=y<=90:
                    return dict(lon=x,lat=y,h=z,srs=srs,epsg=epsg,rx=x,ry=y,src=os.path.basename(fp),mth="WGS84-直接")
            lo,la,z2=_gauss_inv(x,y,z)
            if lo: return dict(lon=lo,lat=la,h=z2,srs=srs,epsg=epsg,rx=x,ry=y,src=os.path.basename(fp),mth="高斯逆算(仅预览)")
        except: pass
    return None

def L(p,t,fg=None,sz=9,**kw): return tk.Label(p,text=t,fg=fg or FGS,bg=p.cget("bg"),font=("Microsoft YaHei UI",sz),**kw)
def E(p,v,w=20,**kw): return tk.Entry(p,textvariable=v,width=w,bg=SURF,fg=FG,insertbackground=FG,relief="flat",font=("Consolas",10),highlightthickness=1,highlightcolor=BLU,highlightbackground=OVL,**kw)
def C(p,t,v,**kw): return tk.Checkbutton(p,text=t,variable=v,bg=p.cget("bg"),fg=FG,selectcolor=SURF,activebackground=p.cget("bg"),font=("Microsoft YaHei UI",9),**kw)
def B(p,t,c,w=10,bg=OVL,fg=FG,**kw):
    b=tk.Button(p,text=t,command=c,width=w,bg=bg,fg=fg,activebackground=BLU,activeforeground=BG2,relief="flat",font=("Microsoft YaHei UI",9),cursor="hand2",**kw)
    b.bind("<Enter>",lambda e:b.configure(bg=BLU,fg=BG2)); b.bind("<Leave>",lambda e:b.configure(bg=bg,fg=fg)); return b
def SEC(p,t,ic=""):
    f=tk.Frame(p,bg=BG2); tk.Label(f,text=f" {ic}  {t} ",fg=SKY,bg=BG2,font=("Microsoft YaHei UI",10,"bold")).pack(side="left")
    tk.Frame(f,bg=FGM,height=1).pack(side="left",fill="x",expand=True,padx=4,pady=10); return f
def CB(p,v,vals,w=8): return ttk.Combobox(p,textvariable=v,values=vals,width=w,state="readonly")

_srv=None; _srv_port=0
_data_srv=None; _data_port=0

class _CORSHandler(http.server.SimpleHTTPRequestHandler):
    """带 CORS 的静态文件处理器，允许跨端口加载 B3DM/KTX2 资源"""
    def log_message(self,*a): pass
    def end_headers(self):
        self.send_header('Access-Control-Allow-Origin','*')
        self.send_header('Access-Control-Allow-Methods','GET,OPTIONS')
        super().end_headers()
    def do_OPTIONS(self):
        self.send_response(204); self.end_headers()

def start_srv(folder):
    """启动/重启静态资源服务器（服务 folder 目录）"""
    global _srv,_srv_port
    if _srv:
        try: _srv.shutdown()
        except: pass
        _srv=None
    os.chdir(folder)
    _srv=socketserver.TCPServer(("127.0.0.1",0),_CORSHandler)
    _srv.allow_reuse_address=True
    _srv_port=_srv.server_address[1]
    threading.Thread(target=_srv.serve_forever,daemon=True).start()
    return _srv_port

def start_data_srv(folder):
    """启动/重启数据服务器（服务 3D Tiles 输出目录）"""
    global _data_srv,_data_port
    if _data_srv:
        try: _data_srv.shutdown()
        except: pass
        _data_srv=None

    class H(_CORSHandler):
        def __init__(self,*a,**kw):
            super().__init__(*a, directory=folder, **kw)

    _data_srv=socketserver.TCPServer(("127.0.0.1",0),H)
    _data_srv.allow_reuse_address=True
    _data_port=_data_srv.server_address[1]
    threading.Thread(target=_data_srv.serve_forever,daemon=True).start()
    return _data_port


OSGB_HTML=r"""<!DOCTYPE html><html><head><meta charset="utf-8"><style>body{margin:0;background:#0d1117;overflow:hidden}#info{position:fixed;top:8px;left:50%;transform:translateX(-50%);color:#89b4fa;font:12px/1.5 monospace;background:rgba(0,0,0,.6);padding:4px 12px;border-radius:4px;pointer-events:none}</style></head><body><div id="info">🏔 OSGB 根节点预览（仅粗模，用于确认位置外观）| 鼠标左键旋转 | 滚轮缩放 | 右键平移</div>
<script type="importmap">{"imports":{"three":"https://cdn.jsdelivr.net/npm/three@0.165/build/three.module.js","three/addons/":"https://cdn.jsdelivr.net/npm/three@0.165/examples/jsm/"}}</script>
<script type="module">
import*as T from'three';import{OrbitControls}from'three/addons/controls/OrbitControls.js';import{GLTFLoader}from'three/addons/loaders/GLTFLoader.js';
const r=new T.WebGLRenderer({antialias:true});r.setSize(innerWidth,innerHeight);r.setPixelRatio(devicePixelRatio);r.outputColorSpace=T.SRGBColorSpace;document.body.appendChild(r.domElement);
const s=new T.Scene();s.background=new T.Color(0x0d1117);
const c=new T.PerspectiveCamera(45,innerWidth/innerHeight,.1,1e7);
const oc=new OrbitControls(c,r.domElement);oc.enableDamping=true;oc.dampingFactor=.05;
s.add(new T.AmbientLight(0xffffff,1.5));const dl=new T.DirectionalLight(0xffffff,2);dl.position.set(1,2,1);s.add(dl);
const url=new URLSearchParams(location.search).get('u');
if(url){new GLTFLoader().load(url,g=>{const m=g.scene;const box=new T.Box3().setFromObject(m);const ctr=box.getCenter(new T.Vector3());m.position.sub(ctr);s.add(m);const sz=box.getSize(new T.Vector3()).length();c.position.set(0,sz*.4,sz*1.2);oc.update();document.getElementById('info').textContent='✅ 加载完成 | 左键旋转 | 滚轮缩放 | 右键平移';},xhr=>{document.getElementById('info').textContent='⏳ 加载中... '+Math.round(xhr.loaded/xhr.total*100)+'%';},e=>document.getElementById('info').textContent='❌ 加载失败: '+e);}
window.addEventListener('resize',()=>{c.aspect=innerWidth/innerHeight;c.updateProjectionMatrix();r.setSize(innerWidth,innerHeight);});
(function a(){requestAnimationFrame(a);oc.update();r.render(s,c);})();
</script></body></html>"""

TILES_HTML=r"""<!DOCTYPE html>
<html><head><meta charset="utf-8"><title>3D Tiles Preview</title>
<script>window.CESIUM_BASE_URL='/cesium/';</script>
<script src="/cesium/Cesium.js"></script>
<link href="/cesium/Widgets/widgets.css" rel="stylesheet">
<style>
html,body,#c{margin:0;padding:0;width:100%;height:100%;overflow:hidden;background:#0d1117}
#tip{position:fixed;top:8px;left:50%;transform:translateX(-50%);color:#89b4fa;
  font:12px monospace;background:rgba(0,0,0,.75);padding:4px 14px;border-radius:6px;z-index:999;pointer-events:none}
#panel{position:fixed;top:8px;right:8px;background:rgba(20,20,30,.88);color:#cdd6f4;
  font:12px/1.6 monospace;padding:10px 14px;border-radius:8px;z-index:999;min-width:210px}
#panel h3{margin:0 0 6px;font-size:13px;color:#89dceb;border-bottom:1px solid #313244;padding-bottom:4px}
.row{display:flex;align-items:center;justify-content:space-between;gap:6px;margin:3px 0}
.row label{flex:1;color:#a6adc8;font-size:11px;white-space:nowrap}
.row input[type=range]{width:80px}
.row span{width:32px;text-align:right;color:#f9e2af;font-weight:bold;font-size:11px}
#stats{margin-top:6px;padding-top:5px;border-top:1px solid #313244;font-size:11px;color:#a6adc8;line-height:1.7}
/* 完全屏蔽 Cesium 底部版权栏和 Ion logo */
.cesium-viewer-bottom,.cesium-credit-logoContainer,
.cesium-credit-textContainer,.cesium-viewer-toolbar{display:none!important}
</style></head><body>
<div id="c"></div><div id="tip">🌍 正在加载 3D Tiles...</div>
<div id="panel">
  <h3>⚡ 渲染性能控制</h3>
  <div class="row"><label>瓦片误差(SSE)</label><input type="range" id="sse" min="1" max="64" step="1" value="8"><span id="sseVal">8</span></div>
  <div class="row"><label>最大内存(MB)</label><input type="range" id="mem" min="256" max="4096" step="128" value="1024"><span id="memVal">1024</span></div>
  <div class="row"><label>最大请求数</label><input type="range" id="req" min="4" max="64" step="4" value="18"><span id="reqVal">18</span></div>
  <div class="row"><label>全局球误差</label><input type="range" id="gsse" min="1" max="16" step="1" value="4"><span id="gsseVal">4</span></div>
  <div id="stats">📊 等待加载...</div>
</div>
<script>
Cesium.Ion.defaultAccessToken='';
const v=new Cesium.Viewer('c',{
  baseLayerPicker:false,geocoder:false,homeButton:true,
  sceneModePicker:false,navigationHelpButton:false,
  animation:false,timeline:false,fullscreenButton:true,
  imageryProvider:false,   /* 不加载外网底图 */
  terrainProvider:new Cesium.EllipsoidTerrainProvider(),  /* 用椭球面代替地形服务 */
  creditContainer:document.createElement('div')  /* 隐藏版权容器 */
});
v.scene.globe.enableLighting=false;
v.scene.globe.baseColor=new Cesium.Color(0.06,0.06,0.1,1.0);  /* 深色底色，无底图 */
v.scene.globe.depthTestAgainstTerrain=false;  /* 关键：禁止地形深度测试，否则建筑被地球剪裁 */
v.scene.globe.maximumScreenSpaceError=4;
v.scene.skyBox.show=false;
v.scene.sun.show=false;
v.scene.moon.show=false;
v.scene.skyAtmosphere.show=false;
v.scene.backgroundColor=new Cesium.Color(0.05,0.05,0.08,1.0);
Cesium.RequestScheduler.maximumRequestsPerServer=18;
const tip=document.getElementById('tip'),stats=document.getElementById('stats');
let ts=null;
function bind(id,vid,fn){const i=document.getElementById(id),s=document.getElementById(vid);
  s.textContent=i.value;i.addEventListener('input',()=>{s.textContent=i.value;fn(Number(i.value));});}
bind('sse','sseVal',val=>{if(ts)ts.maximumScreenSpaceError=val;});
bind('mem','memVal',val=>{if(ts)ts.maximumMemoryUsage=val;});
bind('req','reqVal',val=>{Cesium.RequestScheduler.maximumRequestsPerServer=val;});
bind('gsse','gsseVal',val=>{v.scene.globe.maximumScreenSpaceError=val;});
const url=new URLSearchParams(location.search).get('u');
if(url){(async()=>{try{
  ts=await Cesium.Cesium3DTileset.fromUrl(url,{
    maximumScreenSpaceError:8,maximumMemoryUsage:1024,
    skipLevelOfDetail:false,cullRequestsWhileMoving:true,
    cullRequestsWhileMovingMultiplier:10,foveatedScreenSpaceError:true,
    foveatedTimeDelay:0.2,loadSiblings:false,progressiveResolutionHeightFraction:0.3});
  ts.maximumScreenSpaceError=Number(document.getElementById('sse').value);
  ts.maximumMemoryUsage=Number(document.getElementById('mem').value);
  v.scene.primitives.add(ts);await v.zoomTo(ts);
  tip.style.color='#a6e3a1';tip.textContent='✅ 3D Tiles 加载完成';
  setTimeout(()=>tip.style.display='none',3000);
  v.scene.postRender.addEventListener(()=>{if(!ts)return;
    const s=ts.statistics;if(!s)return;
    stats.innerHTML=`📦 渲染: <b>${s.numberOfFeaturesRendered??'–'}</b> tiles<br>`+
      `📥 加载中: <b>${s.numberOfPendingRequests??'–'}</b><br>`+
      `💾 内存: <b>${Math.round((ts.totalMemoryUsageInBytes??0)/1048576)}</b> MB`;});
}catch(e){tip.style.color='#f38ba8';tip.textContent='❌ 加载失败: '+(e.message||e);}
})();}else{tip.textContent='❌ 未提供 tileset URL';}
</script></body></html>"""

class App(tk.Tk):
    def __init__(self):
        super().__init__(); self.title(APP_TITLE); self.configure(bg=BG)
        self.resizable(True,True)
        self.state('zoomed')  # 最大化，兼容 DPI 缩放
        if os.path.isfile(ICON):
            try: self.iconbitmap(ICON)
            except: pass
        self._q=queue.Queue(); self._running=False; self._proc=None
        self._init_vars(); self._build_ui(); self._load_config(); self._poll()
        self.minsize(900,640)
        # 窗口首次显示（Map）后设置分隔条，此时 winfo_width 已有真实值
        self.bind("<Map>", self._on_map_sash)

    def _init_vars(self):
        self.v_in=tk.StringVar(); self.v_out=tk.StringVar()
        self.v_lon=tk.StringVar(value="0.0"); self.v_lat=tk.StringVar(value="0.0"); self.v_alt=tk.StringVar(value="0.0")
        self.v_srs=tk.StringVar(value="选择 OSGB 目录后自动读取")
        self.v_7p=tk.BooleanVar(value=False)
        self.v_dx,self.v_dy,self.v_dz=[tk.StringVar(value="0.0") for _ in range(3)]
        self.v_rx,self.v_ry,self.v_rz=[tk.StringVar(value="0.0") for _ in range(3)]
        self.v_sc=tk.StringVar(value="0.0")
        self.v_7p_result=tk.StringVar(value="")
        self.v_fmt=tk.StringVar(value="b3dm"); self.v_thr=tk.StringVar(value="8")  # 默认 8（0 = 自动=满核）
        self.v_sim=tk.BooleanVar(value=False); self.v_srt=tk.DoubleVar(value=0.5)
        # 默认 jpg：最快且所有 Cesium 版本/查看器都支持
        self.v_tex=tk.StringVar(value="jpg"); self.v_tsz=tk.StringVar(value="2048")
        self.v_jq=tk.StringVar(value="85"); self.v_wq=tk.StringVar(value="80"); self.v_wl=tk.BooleanVar(value=False)
        # KTX2 sub-options
        self.v_ktx2_mode=tk.StringVar(value="uastc")   # uastc(快) / etc1s(最小但慢)
        self.v_ktx2_quality=tk.IntVar(value=2)           # 1-5
        self.v_vrb=tk.BooleanVar(value=False)
        self.v_draco=tk.BooleanVar(value=False)
        self.v_draco_bits=tk.StringVar(value="14")
        self.v_geo_err=tk.DoubleVar(value=0.5)
        self.v_max_lod=tk.StringVar(value="-1")
        self.v_merge_fine=tk.BooleanVar(value=True)
        self.v_merge_root=tk.BooleanVar(value=False)
        self.v_cfg=tk.StringVar(value=str(Path.cwd()/CONFIG_FILE))
        # 七参数纠正后锁定的坐标（None表示未锁定）
        self._corr_lon=None; self._corr_lat=None; self._corr_alt=None
        self._tiles_preview_url=None  # 缓存已挂载目录的预览URL

    def _build_ui(self):
        hdr=tk.Frame(self,bg=BG2); hdr.pack(fill="x")
        hi=tk.Frame(hdr,bg=BG2); hi.pack(fill="x",padx=12,pady=7)
        tk.Label(hi,text="⬡",fg=SKY,bg=BG2,font=("Segoe UI Emoji",16)).pack(side="left")
        tk.Label(hi,text="  OSGB → 3D Tiles 转换工具",fg=FG,bg=BG2,font=("Microsoft YaHei UI",14,"bold")).pack(side="left")
        tk.Label(hi,text="  v2.2  |  GDAL/PROJ · JPEG/PNG/WebP/KTX2· 支持七参数精准坐标转换 · 三维预览",fg=FGM,bg=BG2,font=("Microsoft YaHei UI",9)).pack(side="left",pady=4)
        B(hi,"📂 打开输出目录",self._open_out,w=13).pack(side="right",padx=4)

        body=tk.PanedWindow(self,orient="horizontal",bg=BG,sashwidth=6,sashrelief="flat")
        body.pack(fill="both",expand=True)
        self._body=body

        # ── 左：双Tab参数区（主体1/2）──
        lf=tk.Frame(body,bg=BG); body.add(lf,minsize=420)
        self._lf=lf  # 保留引用以便后续 paneconfigure
        self._tabs=ttk.Notebook(lf); self._tabs.pack(fill="both",expand=True,padx=4,pady=4)

        # Tab1：转换任务
        t1=tk.Frame(self._tabs,bg=BG); self._tabs.add(t1,text="  ⚙ 转换任务  ")
        lp=tk.Frame(t1,bg=BG); lp.pack(fill="both",expand=True,padx=10,pady=6)

        # § 路径配置（带预览按钮）
        SEC(lp,"路径配置","📁").pack(fill="x",pady=(0,2))
        pf=tk.Frame(lp,bg=BG2,padx=10,pady=8); pf.pack(fill="x")
        self._prow_preview(pf,"OSGB 输入目录:",self.v_in,self._browse_in,
                           "🏔 OSGB预览",self._preview_osgb,"_btn_osgb_prev")
        self._prow_preview(pf,"3DTiles 输出目录:",self.v_out,self._browse_out,
                           "🌍 预览",self._preview_tiles,"_btn_tiles_prev")
        self._btn_tiles_prev.configure(state="disabled")

        # § 坐标原点
        SEC(lp,"地理坐标原点（WGS84）","🌐").pack(fill="x",pady=(8,2))
        cf=tk.Frame(lp,bg=BG2,padx=10,pady=8); cf.pack(fill="x")
        sr=tk.Frame(cf,bg=BG2); sr.pack(fill="x",pady=(0,5))
        L(sr,"坐标系:").pack(side="left")
        tk.Label(sr,textvariable=self.v_srs,fg=GRN,bg=BG2,font=("Microsoft YaHei UI",9),wraplength=560,justify="left").pack(side="left",padx=4)
        cr=tk.Frame(cf,bg=BG2); cr.pack(fill="x")
        for lb,var,tip in [("经度 lon (°)",self.v_lon,"原点十进制度"),("纬度 lat (°)",self.v_lat,"原点十进制度"),("高程 alt (m)",self.v_alt,"WGS84 椭球高")]:
            blk=tk.Frame(cr,bg=BG2); blk.pack(side="left",padx=(0,24))
            L(blk,lb,fg=BLU).pack(anchor="w"); E(blk,var,w=15).pack(anchor="w"); L(blk,tip,sz=8).pack(anchor="w")

        # § 七参数
        SEC(lp,"七参数坐标转换（可选）","🔄").pack(fill="x",pady=(8,2))
        tf=tk.Frame(lp,bg=BG2,padx=10,pady=6); tf.pack(fill="x")
        th=tk.Frame(tf,bg=BG2); th.pack(fill="x",pady=(0,2))
        C(th,"启用 Bursa-Wolf 七参数转换",self.v_7p,command=self._tog7p).pack(side="left")
        # 详细内容框：未勾选时整体隐藏
        self._f7_detail=tk.Frame(tf,bg=BG2)  # 不 pack，由 _tog7p 控制
        tk.Label(self._f7_detail,text="转换方向：原始 OSGB 地方坐标 → WGS84（3DTiles 目标坐标系）\n仅当 OSGB 数据以地方独立坐标系存储、且已知精确转换参数时启用",
                 fg=YLW,bg=BG2,font=("Microsoft YaHei UI",8),justify="left").pack(anchor="w",pady=(0,4))
        self._f7=tk.Frame(self._f7_detail,bg=SURF,padx=8,pady=6); self._f7.pack(fill="x")
        p7=[("ΔX (m)",self.v_dx),("ΔY (m)",self.v_dy),("ΔZ (m)",self.v_dz),
            ("Rx (\")",self.v_rx),("Ry (\")",self.v_ry),("Rz (\")",self.v_rz),("m (ppm)",self.v_sc)]
        tips=["X轴平移","Y轴平移","Z轴平移","X轴旋转(角秒)","Y轴旋转(角秒)","Z轴旋转(角秒)","比例因子(ppm)"]
        for i,((lb,var),tip) in enumerate(zip(p7,tips)):
            blk=tk.Frame(self._f7,bg=SURF); blk.grid(row=i//4,column=i%4,padx=(0,10),pady=(0,4),sticky="w")
            L(blk,lb,fg=BLU).pack(anchor="w"); E(blk,var,w=11).pack(anchor="w"); L(blk,tip,sz=7).pack(anchor="w")
        # 更新按钮放在第1行第3列（m(ppm)同行右侧）
        btn_blk=tk.Frame(self._f7,bg=SURF); btn_blk.grid(row=1,column=3,padx=(0,4),pady=(0,4),sticky="sw")
        L(btn_blk," ",sz=9).pack(anchor="w")  # 占位对齐
        self._btn_7p_apply=B(btn_blk,"🔄 更新坐标",self._apply_7p_update,w=10,bg=OVL); 
        self._btn_7p_apply.pack(anchor="w")
        self._btn_7p_apply.configure(state="disabled")
        # 纠正后坐标显示行
        rr=tk.Frame(self._f7_detail,bg=BG2); rr.pack(fill="x",pady=(4,0))
        tk.Label(rr,textvariable=self.v_7p_result,fg=GRN,bg=BG2,font=("Microsoft YaHei UI",9)).pack(side="left")
        # 参数变化时清除已锁定的纠正坐标（提示用户重新点更新）
        for v in [self.v_dx,self.v_dy,self.v_dz,self.v_rx,self.v_ry,self.v_rz,self.v_sc]:
            v.trace_add("write", self._on_7p_param_change)
        self._tog7p()

        # ─ Tab2：转换选项 ─
        t2=tk.Frame(self._tabs,bg=BG); self._tabs.add(t2,text="  🛠 转换选项  ")
        lp2=tk.Frame(t2,bg=BG); lp2.pack(fill="both",expand=True,padx=10,pady=6)
        lp=lp2  # 后续 of/r1..r6/配置文件 都挂到 lp2

        # § 输出格式
        SEC(lp,"输出格式 & 线程","📄").pack(fill="x",pady=(0,2))
        of=tk.Frame(lp,bg=BG2,padx=10,pady=8); of.pack(fill="x")
        # 行1：格式/线程/日志
        r1=tk.Frame(of,bg=BG2); r1.pack(fill="x",pady=(0,6))
        L(r1,"输出格式:",fg=BLU).pack(side="left")
        for f in ("b3dm","glb"):
            tk.Radiobutton(r1,text=f,variable=self.v_fmt,value=f,bg=BG2,fg=FG,selectcolor=SURF,activebackground=BG2,font=("Microsoft YaHei UI",9)).pack(side="left",padx=5)
        L(r1,"   线程数:",fg=BLU).pack(side="left")
        CB(r1,self.v_thr,["1","2","4","8","12","16","0"],w=4).pack(side="left",padx=4)
        L(r1,"(0=自动)",fg=FGM,sz=8).pack(side="left")
        C(r1,"  详细日志",self.v_vrb).pack(side="left",padx=12)
        # 行2：网格简化
        r2=tk.Frame(of,bg=BG2); r2.pack(fill="x",pady=(0,6))
        C(r2,"启用网格简化",self.v_sim).pack(side="left")
        L(r2,"  简化比例:",fg=BLU).pack(side="left")
        sl=ttk.Scale(r2,from_=0.1,to=1.0,orient="horizontal",variable=self.v_srt,length=180); sl.pack(side="left",padx=4)
        self._sll=tk.Label(r2,text="0.50",fg=TEA,bg=BG2,font=("Consolas",9),width=4); self._sll.pack(side="left")
        sl.configure(command=lambda v:self._sll.configure(text=f"{float(v):.2f}"))
        # 行3：纹理格式选择
        r3=tk.Frame(of,bg=BG2); r3.pack(fill="x",pady=(0,4))
        L(r3,"纹理格式:",fg=BLU).pack(side="left")
        CB(r3,self.v_tex,["jpg","webp","ktx2","png"],w=7).pack(side="left",padx=4)
        L(r3,"  最大尺寸:",fg=BLU).pack(side="left")
        CB(r3,self.v_tsz,["512","1024","2048","4096"],w=6).pack(side="left",padx=4)
        L(r3,"px",fg=FGM).pack(side="left")
        # 行4：纹理参数（动态）
        self._rtex=tk.Frame(of,bg=BG2); self._rtex.pack(fill="x",pady=(0,2))
        self.v_tex.trace_add("write",lambda *_:self._upd_tex())
        self.v_ktx2_mode.trace_add("write",lambda *_:self._upd_tex())  # ETC1S/UASTC 提示随选择刷新
        self._upd_tex()
        # 行5：Draco 几何压缩
        r5=tk.Frame(of,bg=BG2); r5.pack(fill="x",pady=(0,2))
        C(r5,"启用 Draco 几何压缩（体积可减~70%）",self.v_draco).pack(side="left")
        L(r5,"  量化位数:",fg=BLU).pack(side="left")
        CB(r5,self.v_draco_bits,["8","10","12","14","16"],w=4).pack(side="left",padx=4)
        L(r5,"bit",fg=FGM).pack(side="left")
        # 行6：几何误差系数
        r6=tk.Frame(of,bg=BG2); r6.pack(fill="x",pady=(0,4))
        L(r6,"LOD 误差系数:",fg=BLU).pack(side="left")
        sl2=ttk.Scale(r6,from_=0.1,to=2.0,orient="horizontal",variable=self.v_geo_err,length=140); sl2.pack(side="left",padx=4)
        self._gell=tk.Label(r6,text="0.50",fg=TEA,bg=BG2,font=("Consolas",9),width=4); self._gell.pack(side="left")
        sl2.configure(command=lambda v:self._gell.configure(text=f"{float(v):.2f}"))
        L(r6," (越大加载越激进)",fg=FGM).pack(side="left")
        # 行7：限制最深源 LOD，避免生成过多极小瓦片
        r6b=tk.Frame(of,bg=BG2); r6b.pack(fill="x",pady=(0,4))
        L(r6b,"最高源 LOD:",fg=BLU).pack(side="left")
        ttk.Spinbox(r6b,from_=-1,to=30,textvariable=self.v_max_lod,width=5).pack(side="left",padx=4)
        L(r6b,"-1 保留全部；20 清理 L21+（近景细节减少）",fg=FGM).pack(side="left")
        r6c=tk.Frame(of,bg=BG2); r6c.pack(fill="x",pady=(0,4))
        C(r6c,"合并 L21+ 同父细层瓦片（减少请求，保留几何）",self.v_merge_fine).pack(side="left")
        L(r6c,"同组邻近区域会一起下载；支持 GLB/B3DM",fg=FGM).pack(side="left",padx=6)
        # 根节点合并
        SEC(lp,"根节点合并","🔗").pack(fill="x",pady=(8,2))
        r7f=tk.Frame(lp,bg=BG2,padx=10,pady=8); r7f.pack(fill="x")
        r7=tk.Frame(r7f,bg=BG2); r7.pack(fill="x")
        C(r7,"启用真正的根节点合并（生成简化几何体，提升大面积远景加载效率）",self.v_merge_root).pack(side="left")
        L(r7f,"合并所有 Block 的根节点几何体，生成多层级简化模型（top/ 目录），远景只需加载一个粗模即可渲染全场景",fg=FGM,sz=8).pack(anchor="w",pady=(4,0))

        # § 配置文件
        SEC(lp,"配置文件","💾").pack(fill="x",pady=(8,2))
        gf=tk.Frame(lp,bg=BG2,padx=10,pady=8); gf.pack(fill="x")
        gr=tk.Frame(gf,bg=BG2); gr.pack(fill="x")
        E(gr,self.v_cfg,w=52).pack(side="left",padx=(0,6))
        B(gr,"保存",self._save_cfg,w=6).pack(side="left",padx=2)
        B(gr,"加载",self._load_cfg_dlg,w=6).pack(side="left")

        # ── 右：转换日志（1/2）──
        rf=tk.Frame(body,bg=BG2); body.add(rf,minsize=260)
        lh=tk.Frame(rf,bg=BG2); lh.pack(fill="x",padx=8,pady=(8,2))
        L(lh,"📋 转换日志",fg=SKY,sz=10).pack(side="left")
        B(lh,"清空",self._clear_log,w=5,bg=SURF).pack(side="right")
        self._log=scrolledtext.ScrolledText(rf,bg=BG2,fg=FG,font=("Consolas",9),
            wrap="word",state="disabled",relief="flat",padx=6,pady=4)
        self._log.pack(fill="both",expand=True,padx=4,pady=4)
        for tag,fg_c in [("ok",GRN),("err",RED),("info",BLU),("warn",YLW),("dim",FGM),("hd",SKY)]:
            self._log.tag_configure(tag,foreground=fg_c)
        # 保留兼容字段（_log2/_log3 指向同一 log）
        self._log2=self._log; self._log3=self._log
        self._nb=self._tabs  # 兼容旧引用

        # 底部工具栏
        bot=tk.Frame(self,bg=BG2,pady=7); bot.pack(fill="x",side="bottom")
        bl=tk.Frame(bot,bg=BG2); bl.pack(side="left",fill="x",expand=True,padx=12)
        self._prog=ttk.Progressbar(bl,mode="determinate",maximum=100,length=100)
        self._prog.pack(fill="x",expand=True)
        self._stat=L(bl,"就绪",fg=FGM); self._stat.pack(anchor="w",pady=(2,0))
        br=tk.Frame(bot,bg=BG2); br.pack(side="right",padx=10)
        B(br,"⬛ 停止",self._stop,w=8,bg="#5c2828",fg=RED).pack(side="left",padx=4)
        B(br,"▶ 开始转换",self._start,w=14,bg="#1a4d36",fg=GRN).pack(side="left",padx=4)

        s=ttk.Style(self); s.theme_use("clam")
        s.configure("Horizontal.TProgressbar",troughcolor=SURF,background=GRN,lightcolor=GRN,darkcolor=GRN,bordercolor=BG2,thickness=8)
        s.configure("TCombobox",fieldbackground=SURF,background=OVL,foreground=FG,arrowcolor=BLU)
        s.map("TCombobox",fieldbackground=[("readonly",SURF)])
        s.configure("TScale",background=BG2,troughcolor=SURF)
        s.configure("TNotebook",background=BG,borderwidth=0)
        s.configure("TNotebook.Tab",background=SURF,foreground=FGS,font=("Microsoft YaHei UI",9),padding=[8,4])
        s.map("TNotebook.Tab",background=[("selected",BG2)],foreground=[("selected",SKY)])

    def _on_map_sash(self, event=None):
        """窗口首次显示后解绑，延迟200ms让布局稳定后再设分隔条。"""
        self.unbind("<Map>")
        self.after(200, self._set_sash)

    def _set_sash(self):
        """用 paneconfigure 直接设置左侧面板宽度为 body 的50%。"""
        bw = self._body.winfo_width()
        rw = self.winfo_width()
        # 写调试文件
        try:
            import pathlib
            debug_f = pathlib.Path(__file__).parent / "sash_debug.txt"
            with open(debug_f, "a", encoding="utf-8") as f:
                f.write(f"_set_sash: body.winfo_width={bw}, root.winfo_width={rw}\n")
        except:
            pass
        # body 或 root 任一宽度合法则设置
        w = bw if bw >= 400 else rw
        if w < 400:
            self.after(100, self._set_sash)  # 未就绪，100ms 后重试
            return
        half = w // 2
        try:
            self._body.paneconfigure(self._lf, width=half)
        except:
            try:
                self._body.sashpos(0, half)
            except:
                pass

    def _prow(self,p,label,var,cmd):
        row=tk.Frame(p,bg=BG2); row.pack(fill="x",pady=3)
        tk.Label(row,text=label,fg=BLU,bg=BG2,width=16,anchor="e",font=("Microsoft YaHei UI",9)).pack(side="left")
        E(row,var,w=40).pack(side="left",padx=(6,4))
        B(row,"📂 选择",cmd,w=8).pack(side="left")

    def _prow_preview(self,p,label,var,cmd,prev_text,prev_cmd,btn_attr):
        row=tk.Frame(p,bg=BG2); row.pack(fill="x",pady=3)
        tk.Label(row,text=label,fg=BLU,bg=BG2,width=16,anchor="e",font=("Microsoft YaHei UI",9)).pack(side="left")
        E(row,var,w=36).pack(side="left",padx=(6,4))
        B(row,"📂 选择",cmd,w=8).pack(side="left",padx=(0,4))
        btn=B(row,prev_text,prev_cmd,w=10,bg=SURF); btn.pack(side="left")
        setattr(self,btn_attr,btn)

    def _upd_tex(self):
        for w in self._rtex.winfo_children(): w.destroy()
        fmt=self.v_tex.get()
        if fmt=="ktx2":
            # 行一：ETC1S / UASTC 模式
            a=tk.Frame(self._rtex,bg=BG2); a.pack(fill="x",pady=(0,2))
            L(a,"KTX2 压缩模式:",fg=BLU).pack(side="left")
            CB(a,self.v_ktx2_mode,["uastc","etc1s"],w=8).pack(side="left",padx=4)
            L(a,"(UASTC= 快、GPU 直读；ETC1S= 体积最小但极慢)",fg=FGM).pack(side="left")
            tip=("ETC1S 体积最小但编码最慢（330MB 数据约 33 分钟）；追求速度请改用 jpg/webp"
                 if self.v_ktx2_mode.get()!="uastc" else
                 "UASTC 编码快、体积较大（自动 zstd 二次压缩）")
            L(self._rtex,tip,fg=YLW,sz=8).pack(anchor="w")
            # 行二：压缩级别
            b=tk.Frame(self._rtex,bg=BG2); b.pack(fill="x",pady=(0,2))
            L(b,"压缩质量:",fg=BLU).pack(side="left")
            sl3=ttk.Scale(b,from_=1,to=5,orient="horizontal",variable=self.v_ktx2_quality,length=120); sl3.pack(side="left",padx=4)
            self._kqll=tk.Label(b,text=str(self.v_ktx2_quality.get()),fg=TEA,bg=BG2,font=("Consolas",9),width=2); self._kqll.pack(side="left")
            sl3.configure(command=lambda v:self._kqll.configure(text=str(int(float(v)))))
            L(b,"[1-5]（越大压缩越慢）",fg=FGM).pack(side="left")

        elif fmt=="jpg":
            L(self._rtex,"JPEG 品质:",fg=BLU).pack(side="left")
            E(self._rtex,self.v_jq,w=4).pack(side="left",padx=(4,2))
            L(self._rtex,"[1-100]",fg=FGM).pack(side="left")
        elif fmt=="png":
            L(self._rtex,"PNG 无损压缩，体积较大，无需额外参数",fg=FGM).pack(side="left")
        elif fmt=="webp":
            C(self._rtex,"无损模式",self.v_wl).pack(side="left",padx=(0,8))
            L(self._rtex,"Lossy 品质:",fg=BLU).pack(side="left")
            E(self._rtex,self.v_wq,w=4).pack(side="left",padx=(4,2))
            L(self._rtex,"[1-100]（无损时忽略）",fg=FGM).pack(side="left")

    def _tog7p(self, *_):
        enabled = self.v_7p.get()
        if enabled:
            self._f7_detail.pack(fill="x", pady=(2,0))
            self._btn_7p_apply.configure(state="normal")
        else:
            self._f7_detail.pack_forget()
            self._btn_7p_apply.configure(state="disabled")
            # 取消七参数时清除锁定坐标
            self._corr_lon=None; self._corr_lat=None; self._corr_alt=None
            self.v_7p_result.set("")

    def _on_7p_param_change(self, *_):
        """七参数输入变化时，清除已锁定的纠正坐标，提示用户重新点更新。"""
        if self._corr_lon is not None:
            self._corr_lon=None; self._corr_lat=None; self._corr_alt=None
            self.v_7p_result.set("⚠ 参数已变更，请重新点击【更新坐标】")

    def _apply_7p_update(self):
        """点击【更新坐标】：用七参数计算纠正后的WGS84坐标并锁定。"""
        try:
            lon=float(self.v_lon.get() or 0)
            lat=float(self.v_lat.get() or 0)
            alt=float(self.v_alt.get() or 0)
        except:
            messagebox.showerror("错误","请先填写地理坐标原点（经纬度/高程）")
            return
        r=self._calc7p(lon, lat, alt)
        if r[0] is None:
            messagebox.showerror("错误","七参数计算失败，请检查 pyproj 是否正常安装")
            return
        self._corr_lon, self._corr_lat, self._corr_alt = r
        self.v_7p_result.set(
            f"✅ 已锁定 WGS84 坐标：lon={r[0]:.6f}°  lat={r[1]:.6f}°  alt={r[2]:.1f}m\n"
            f"   （原始输入：lon={lon:.6f}°  lat={lat:.6f}°  alt={alt:.1f}m）")
        self._log_msg(
            f"[7P] 七参数纠正完成：{lon:.6f}°,{lat:.6f}° → {r[0]:.6f}°,{r[1]:.6f}° alt:{r[2]:.1f}m\n","ok")

    def _upd_7p_result(self, *_):
        """兼容旧逻辑（不再自动触发，仅供显式调用）。"""
        if not self.v_7p.get():
            self.v_7p_result.set("")

    def _browse_in(self):
        d=filedialog.askdirectory(title="选择 OSGB 输入目录")
        if d:
            self.v_in.set(d); self._auto_coord(d)
            self._btn_osgb_prev.configure(state="normal")

    def _browse_out(self):
        d=filedialog.askdirectory(title="选择 3DTiles 输出目录")
        if d:
            self.v_out.set(d)
            self._mount_tiles_dir(d)

    def _mount_tiles_dir(self, out_dir):
        """后台启动/重启数据服务，挂载 out_dir 为 3DTiles 根，更新预览按钮状态。"""
        if not out_dir or not os.path.isdir(out_dir):
            self._tiles_preview_url = None
            self._btn_tiles_prev.configure(state="disabled")
            return
        # 有 tileset.json 才启用按钮
        has_ts = os.path.exists(os.path.join(out_dir, "tileset.json"))
        self._btn_tiles_prev.configure(state="normal" if has_ts else "disabled")
        self._log_msg(f"[INFO] 挂载 3DTiles 目录: {out_dir}\n", "info")

        def _do():
            try:
                stat_port = start_srv(str(_HERE))
                html_p = str(_HERE / "viewer.html")
                with open(html_p, "w", encoding="utf-8") as f:
                    f.write(TILES_HTML)
                data_port = start_data_srv(out_dir)
                tiles_url = f"http://127.0.0.1:{data_port}/tileset.json"
                import time as _time
                ts_stamp = int(_time.time())
                url = f"http://127.0.0.1:{stat_port}/viewer.html?t={ts_stamp}&u={tiles_url}"
                self._tiles_preview_url = url
                self._q.put(("tiles_mounted", url, has_ts))
            except Exception as e:
                self._q.put(("log", f"[ERR] 挂载数据服务失败: {e}\n", "err"))

        threading.Thread(target=_do, daemon=True).start()

    def _open_out(self):
        d=self.v_out.get()
        if d and os.path.isdir(d): os.startfile(d)
        else: messagebox.showwarning("提示","输出目录不存在")

    def _clear_log(self):
        self._log.configure(state="normal"); self._log.delete("1.0","end"); self._log.configure(state="disabled")

    def _auto_coord(self,d):
        self.v_srs.set("正在读取元数据…"); self.update_idletasks()
        meta=try_meta(d)
        if meta:
            self.v_lon.set(f"{meta['lon']:.6f}"); self.v_lat.set(f"{meta['lat']:.6f}"); self.v_alt.set(f"{meta['h']:.3f}")
            self.v_srs.set(f"✔ EPSG:{meta['epsg']}  方式:{meta['mth']}  来源:{meta['src']}  原始:X={meta['rx']:.2f} Y={meta['ry']:.2f}")
            self._log_msg(f"[AUTO] lon={meta['lon']:.6f}° lat={meta['lat']:.6f}° alt={meta['h']:.1f}m\n","ok")
        else:
            self.v_srs.set("⚠ 未找到元数据，请手动输入坐标")
            self._log_msg("[WARN] 未能自动读取坐标，请手动填写\n","warn")

    def _build_cfg(self):
        cfg={"inputPath":self.v_in.get(),"outputPath":self.v_out.get(),
             "longitude":float(self.v_lon.get() or 0),"latitude":float(self.v_lat.get() or 0),"height":float(self.v_alt.get() or 0),
             "tileFormat":self.v_fmt.get(),"threads":int(self.v_thr.get() or 8),
             "simplifyMesh":self.v_sim.get(),"simplifyRatio":round(self.v_srt.get(),2),
             "textureFormat":self.v_tex.get(),"compressTexture":True,
             "ktx2Mode":self.v_ktx2_mode.get(),
             "ktx2Quality":self.v_ktx2_quality.get(),
             "maxTextureSize":int(self.v_tsz.get() or 2048),
             "jpegQuality":int(self.v_jq.get() or 85),
             "webpQuality":int(self.v_wq.get() or 80),"webpLossless":self.v_wl.get(),
             "verbose":self.v_vrb.get(),
             "compressGeometry":self.v_draco.get(),
             "dracoQuantBits":int(self.v_draco_bits.get() or 14),
             "geometricErrorScale":round(self.v_geo_err.get(),2),
             "maxSourceLodLevel":int(self.v_max_lod.get() or -1),
             "mergeFineLods":self.v_merge_fine.get(),
             "mergeLevel":-1,  # -1=自动（由CLI根据瓦片数量智能计算）
             "mergeRoot":self.v_merge_root.get()}
        if self.v_7p.get():
            cfg["transform7p"]={"enabled":True,
                "dx":float(self.v_dx.get() or 0),"dy":float(self.v_dy.get() or 0),"dz":float(self.v_dz.get() or 0),
                "rx":float(self.v_rx.get() or 0),"ry":float(self.v_ry.get() or 0),"rz":float(self.v_rz.get() or 0),
                "scale":float(self.v_sc.get() or 0)}
        return cfg


    def _eff_coords(self):
        """返回实际传给主程序的 (lon, lat, alt)：
        若七参数已点击更新并锁定，返回锁定的纠正坐标；
        否则返回原始坐标。"""
        lon=float(self.v_lon.get() or 0)
        lat=float(self.v_lat.get() or 0)
        alt=float(self.v_alt.get() or 0)
        if self.v_7p.get() and self._corr_lon is not None:
            return self._corr_lon, self._corr_lat, self._corr_alt
        return lon, lat, alt

    def _calc7p(self, lon, lat, alt):
        """用 pyproj 做 Bursa-Wolf 七参数转换，返回 (lon84, lat84, alt)"""
        try:
            from pyproj import CRS, Transformer
            dx=float(self.v_dx.get() or 0); dy=float(self.v_dy.get() or 0)
            dz=float(self.v_dz.get() or 0); rx=float(self.v_rx.get() or 0)
            ry=float(self.v_ry.get() or 0); rz=float(self.v_rz.get() or 0)
            sc=float(self.v_sc.get() or 0)
            p4=f"+proj=longlat +ellps=GRS80 +towgs84={dx},{dy},{dz},{rx},{ry},{rz},{sc} +no_defs"
            t=Transformer.from_crs(CRS.from_proj4(p4), CRS.from_epsg(4326), always_xy=True)
            lon84,lat84=t.transform(lon, lat)
            return lon84, lat84, alt
        except Exception as e:
            return None, None, None

    def _save_cfg(self):
        try:
            p=self.v_cfg.get()
            with open(p,"w",encoding="utf-8") as f: json.dump(self._build_cfg(),f,ensure_ascii=False,indent=2)
            self._log_msg(f"[INFO] 配置已保存: {p}\n","info"); self._set_stat("配置已保存 ✔")
        except Exception as e: messagebox.showerror("保存失败",str(e))

    def _load_config(self):
        p=str(Path.cwd()/CONFIG_FILE)
        if os.path.exists(p): self._load_from(p)

    def _load_cfg_dlg(self):
        f=filedialog.askopenfilename(title="选择配置文件",filetypes=[("JSON","*.json"),("所有","*")])
        if f: self._load_from(f)

    def _load_from(self,path):
        try:
            with open(path,encoding="utf-8") as f: c=json.load(f)
            self.v_in.set(c.get("inputPath","")); self.v_out.set(c.get("outputPath",""))
            self.v_lon.set(str(c.get("longitude",0))); self.v_lat.set(str(c.get("latitude",0))); self.v_alt.set(str(c.get("height",0)))
            self.v_fmt.set(c.get("tileFormat","b3dm")); self.v_thr.set(str(c.get("threads",8)))
            self.v_sim.set(c.get("simplifyMesh",False)); self.v_srt.set(c.get("simplifyRatio",0.5))
            self.v_tex.set(c.get("textureFormat","jpg")); self.v_tsz.set(str(c.get("maxTextureSize",2048)))
            self.v_ktx2_mode.set(c.get("ktx2Mode","uastc"))
            self.v_ktx2_quality.set(c.get("ktx2Quality",2))
            self.v_jq.set(str(c.get("jpegQuality",85))); self.v_wq.set(str(c.get("webpQuality",80))); self.v_wl.set(c.get("webpLossless",False))
            self.v_vrb.set(c.get("verbose",False))
            self.v_draco.set(c.get("compressGeometry",False))
            self.v_draco_bits.set(str(c.get("dracoQuantBits",14)))
            self.v_geo_err.set(c.get("geometricErrorScale",0.5))
            self.v_max_lod.set(str(c.get("maxSourceLodLevel",-1)))
            self.v_merge_fine.set(c.get("mergeFineLods",True))
            self.v_merge_root.set(c.get("mergeRoot",False))
            self._gell.configure(text=f"{self.v_geo_err.get():.2f}")
            self._upd_tex()  # refresh KTX2 sub-panel
            if "transform7p" in c:
                t=c["transform7p"]; self.v_7p.set(bool(t.get("enabled",False)))
                for k,v in [("dx",self.v_dx),("dy",self.v_dy),("dz",self.v_dz),("rx",self.v_rx),("ry",self.v_ry),("rz",self.v_rz),("scale",self.v_sc)]:
                    v.set(str(t.get(k,0)))
                self._tog7p()
            self.v_cfg.set(path); self._log_msg(f"[INFO] 配置已加载: {path}\n","info")
            # 自动挂载输出目录（恢复配置时立即启动数据服务）
            out = c.get("outputPath","")
            if out and os.path.isdir(out):
                self._tiles_preview_url = None
                self._mount_tiles_dir(out)
        except Exception as e: self._log_msg(f"[ERR] 加载配置失败: {e}\n","err")

    def _start(self):
        if self._running: messagebox.showinfo("提示","转换进行中…"); return
        if not self.v_in.get(): messagebox.showerror("错误","请选择 OSGB 输入目录"); return
        if not self.v_out.get(): messagebox.showerror("错误","请选择输出目录"); return
        if not os.path.isfile(EXE):
            messagebox.showerror("错误",f"找不到 osgb2tiles.exe:\n{EXE}\n请将 exe 与 GUI 放在同一目录"); return
        self._save_cfg()
        cfg=self._build_cfg()
        lon,lat,alt = self._eff_coords()
        cmd=[EXE,"-i",cfg["inputPath"],"-o",cfg["outputPath"],
             "--lon",str(lon),"--lat",str(lat),"--alt",str(alt),
             "--format",cfg["tileFormat"],"--threads",str(cfg["threads"]),
             "--simplify-ratio",str(cfg["simplifyRatio"]),
             "--tex-format",cfg["textureFormat"],
             "--tex-size",str(cfg["maxTextureSize"]),
             "--jpeg-quality",str(cfg["jpegQuality"]),
             "--webp-quality",str(cfg["webpQuality"])]
        if cfg["simplifyMesh"]: cmd.append("--simplify")
        if cfg["compressTexture"]: cmd.append("--compress-tex")
        if cfg.get("webpLossless"): cmd.append("--webp-lossless")
        if cfg.get("compressGeometry"):
            cmd.extend(["--draco","--draco-bits",str(cfg.get("dracoQuantBits",14))])
        if cfg.get("textureFormat") == "ktx2":
            cmd.extend(["--ktx2-mode", cfg.get("ktx2Mode","etc1s"),
                        "--ktx2-quality", str(cfg.get("ktx2Quality",2))])
        if cfg.get("geometricErrorScale",0.5) != 0.5:
            cmd.extend(["--geo-error",str(cfg.get("geometricErrorScale",0.5))])
        cmd.extend(["--merge-level", str(cfg.get("mergeLevel", -1))])
        if cfg.get("mergeRoot"): cmd.append("--merge-root")
        if cfg.get("verbose"): cmd.append("--verbose")  # 详细日志由用户勾选控制（默认关闭，避免大量 DEBUG 输出拖慢转换）
        self._log_msg(f"\n{'═'*46}\n开始转换\n命令: {' '.join(cmd)}\n{'═'*46}\n","hd")
        self._set_stat("⏳ 转换中…"); self._prog.configure(mode="indeterminate"); self._prog.start(12)
        self._running=True
        threading.Thread(
            target=self._run,
            args=(cmd, cfg["outputPath"], cfg["maxSourceLodLevel"],
                  cfg["mergeFineLods"]),
            daemon=True
        ).start()

    def _run(self,cmd,output_dir,max_lod_level,merge_fine_lods):
        env=os.environ.copy()
        exe_dir=Path(EXE).parent

        # ── PATH：exe目录（含所有DLL）──────────────────────────
        env["PATH"] = str(exe_dir) + os.pathsep + env.get("PATH","")

        # ── OSG 插件：exe_dir/osgPlugins-x.x.x ──────────────
        for d in exe_dir.iterdir() if exe_dir.exists() else []:
            if d.is_dir() and d.name.startswith("osgPlugins"):
                env["OSG_PLUGIN_PATH"] = str(d)
                break

        # ── PROJ 数据库 ──────────────────────────────────────
        proj_d = exe_dir / "proj"
        if proj_d.exists():
            env["PROJ_DATA"] = str(proj_d)
            env["PROJ_LIB"]  = str(proj_d)

        # ── GDAL 数据 ────────────────────────────────────────
        gdal_d = exe_dir / "gdal-data"
        if gdal_d.exists():
            env["GDAL_DATA"] = str(gdal_d)

        try:
            self._proc=subprocess.Popen(cmd,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True,encoding="utf-8",errors="replace",env=env)
            total=0; done=0
            for line in self._proc.stdout:
                line=line.rstrip(); tag="dim"
                # 过滤 [DEBUG] 行：不显示在 GUI（避免卡死），但关键信息保留
                if "[DEBUG]" in line:
                    # 仅显示关键 DEBUG：纹理警告相关的上下文
                    continue
                if "OK" in line and "fail" in line: tag="ok"
                elif "ERROR" in line: tag="err"
                elif "[INFO]" in line or "[INFO " in line: tag="info"
                elif "[WARN]" in line or "[WARN " in line: tag="warn"
                m=re.search(r'\[Block (\d+)/(\d+)\]',line)
                if m: done=int(m.group(1)); total=int(m.group(2)); self._q.put(("prog",done*100//total,done,total))
                self._q.put(("log",line+"\n",tag))
            self._proc.wait(); rc=self._proc.returncode
            if rc == 0 and max_lod_level >= 0:
                try:
                    pruned, deleted = prune_generated_lods(output_dir, max_lod_level)
                    self._q.put((
                        "log",
                        f"[INFO] LOD 截止 L{max_lod_level}：移除 {pruned} 个深层瓦片节点、"
                        f"{deleted} 个未引用瓦片文件\n",
                        "info"
                    ))
                except Exception as e:
                    self._q.put(("log", f"[ERR] 转换完成，但 LOD 后处理失败: {e}\n", "err"))
                    rc = 1
            if rc == 0 and merge_fine_lods:
                try:
                    groups, merged_tiles, deleted = merge_deep_lod_siblings(output_dir)
                    self._q.put((
                        "log",
                        f"[INFO] 细层合并：合并 {groups} 组、涉及 {merged_tiles} 个瓦片，"
                        f"删除 {deleted} 个旧文件\n",
                        "info"
                    ))
                except Exception as e:
                    self._q.put(("log", f"[ERR] 转换完成，但细层合并失败: {e}\n", "err"))
                    rc = 1
            self._q.put(("log",f"\n{'═'*46}\n转换{'完成' if rc==0 else '失败'}，返回码: {rc}\n{'═'*46}\n","ok" if rc==0 else "err"))
            self._q.put(("done",rc))
        except Exception as e:
            self._q.put(("log",f"[ERR] 启动失败: {e}\n","err")); self._q.put(("done",-1))

    def _stop(self):
        if self._proc and self._running: self._proc.terminate(); self._log_msg("[STOP] 用户已停止\n","warn")



    def _log_msg(self,text,tag="dim"):
        self._log.configure(state="normal"); self._log.insert("end",text,tag); self._log.see("end"); self._log.configure(state="disabled")

    def _set_stat(self,text): self._stat.configure(text=text)

    def _log2_msg(self,text):
        self._log2.configure(state="normal"); self._log2.insert("end",text); self._log2.see("end"); self._log2.configure(state="disabled")

    def _log3_msg(self,text):
        self._log3.configure(state="normal"); self._log3.insert("end",text); self._log3.see("end"); self._log3.configure(state="disabled")

    def _preview_osgb(self):
        in_dir=self.v_in.get()
        if not in_dir or not os.path.isdir(in_dir):
            messagebox.showwarning("提示","请先选择 OSGB 输入目录"); return

        # 优先使用 osgb_viewer.exe（OSG 原生，直接加载 OSGB，无需转换）
        viewer_exe = None
        for candidate in [
            _HERE / "build" / "bin" / "osgb_viewer.exe",
            _HERE / "osgb_viewer.exe",
        ]:
            if candidate.exists():
                viewer_exe = str(candidate)
                break

        if viewer_exe:
            self._log2_msg(f"[INFO] 使用 OSG 原生浏览器（支持 PagedLOD 流式加载）\n{viewer_exe}\n")
            self._log2_msg(f"[INFO] 加载: {in_dir}\n")
            self._log2_msg("[TIP]  F=飞到全局 | H=切换HUD | W=线框 | L=灯光 | ESC=退出\n")
            try:
                exe_dir = Path(viewer_exe).parent
                env = os.environ.copy()
                env["PATH"] = str(exe_dir) + os.pathsep + env.get("PATH","")
                # OSG 插件目录
                for d in exe_dir.iterdir() if exe_dir.exists() else []:
                    if d.is_dir() and d.name.startswith("osgPlugins"):
                        env["OSG_PLUGIN_PATH"] = str(d); break
                subprocess.Popen([viewer_exe, in_dir], env=env)
                self._log2_msg("[OK] OSG 浏览器窗口已启动\n")
            except Exception as e:
                self._log2_msg(f"[ERR] 启动失败: {e}\n")
            return

        # ── 回退方案：转换根节点为 GLB 后用 Three.js 预览 ──
        if not os.path.isfile(EXE):
            messagebox.showwarning("提示", f"找不到 osgb2tiles.exe 且未找到 osgb_viewer.exe"); return
        self._log2_msg("[INFO] 未找到 osgb_viewer.exe，回退到 GLB 转换预览（约10-30秒）...\n")
        threading.Thread(target=self._do_osgb_preview, args=(in_dir,), daemon=True).start()



    def _do_osgb_preview(self,in_dir):
        try:
            tmp=tempfile.mkdtemp(prefix="osgb_prev_")
            cfg_p=os.path.join(tmp,"prev.json")
            prev_cfg={"inputPath":in_dir,"outputPath":tmp,"longitude":float(self.v_lon.get() or 0),
                      "latitude":float(self.v_lat.get() or 0),"height":float(self.v_alt.get() or 0),
                      "tileFormat":"glb","threads":1,"textureFormat":"jpg","maxTextureSize":1024,"jpegQuality":70}
            with open(cfg_p,"w") as f: json.dump(prev_cfg,f)
            env=os.environ.copy()
            exe_dir=Path(EXE).parent
            env["PATH"]=str(exe_dir)+os.pathsep+env.get("PATH","")
            proj_d=str(exe_dir/"proj")
            if os.path.isdir(proj_d): env["PROJ_DATA"]=proj_d; env["PROJ_LIB"]=proj_d
            cmd=[EXE,"-i",in_dir,"-o",tmp,"--config",cfg_p,
                 "--lon",str(prev_cfg["longitude"]),"--lat",str(prev_cfg["latitude"]),
                 "--format","glb","--threads","1"]
            r=subprocess.run(cmd,capture_output=True,text=True,env=env,timeout=120)
            glbs=list(Path(tmp).rglob("*.glb"))
            if not glbs:
                self._q.put(("log2","[ERR] 未生成 GLB 文件\n"))
                return
            port=start_srv(tmp)
            html_p=os.path.join(tmp,"v.html")
            with open(html_p,"w",encoding="utf-8") as f: f.write(OSGB_HTML)
            glb_rel=str(glbs[0].relative_to(tmp)).replace("\\","/")
            url=f"http://127.0.0.1:{port}/v.html?u={glb_rel}"
            self._q.put(("log2",f"[OK] 预览就绪，正在浏览器中打开...\n{url}\n"))
            self._q.put(("osgb_url",url))
        except Exception as e:
            self._q.put(("log2",f"[ERR] {e}\n"))

    def _preview_tiles(self):
        out = self.v_out.get()
        if not out or not os.path.isdir(out):
            messagebox.showwarning("提示", "请先选择输出目录"); return
        ts = os.path.join(out, "tileset.json")
        if not os.path.exists(ts):
            messagebox.showwarning("提示", "未找到 tileset.json，请先完成转换"); return
        # 若已有缓存 URL（目录未变），直接打开；否则重新挂载后再打开
        if self._tiles_preview_url:
            import time as _time
            ts_stamp = int(_time.time())
            # 只刷新时间戳，防止浏览器缓存
            url = re.sub(r't=\d+', f't={ts_stamp}', self._tiles_preview_url)
            self._log_msg(f"[OK] 3DTiles 预览: {url}\n", "ok")
            self._open_in_browser(url, self._log)
        else:
            # 尚未挂载（如手动粘贴路径），先挂载再打开
            self._mount_tiles_dir(out)
            self._log_msg("[INFO] 正在挂载数据服务，请稍候再点预览...\n", "info")



    def _open_in_browser(self,url,frame_log):
        try:
            import webview
            webview.create_window("预览",url)
            threading.Thread(target=webview.start,daemon=True).start()
        except ImportError:
            webbrowser.open(url)
            self._q.put(("log",f"[提示] 已在系统浏览器打开预览（安装 pywebview 可内嵌显示）\n","info"))

    def _poll(self):
        """每 50ms 轮询子进程队列，限速处理日志，避免 ScrolledText 批量写入阻塞主线程。"""
        # log/log2/log3 每轮最多渲染 30 条，超出直接丢弃（日志量大时不影响进度更新）
        # prog/done/url 消息不限速，始终处理
        log_count = 0
        MAX_LOG_PER_POLL = 30
        try:
            while True:
                msg = self._q.get_nowait()
                kind = msg[0]
                if kind in ("log", "log2", "log3"):
                    if log_count < MAX_LOG_PER_POLL:
                        if kind == "log":    self._log_msg(msg[1], msg[2])
                        elif kind == "log2": self._log2_msg(msg[1])
                        else:               self._log3_msg(msg[1])
                        log_count += 1
                    # 超限条目直接丢弃，避免积压导致主线程卡死
                elif kind == "prog":
                    _, pct, done, total = msg
                    self._prog.stop()
                    self._prog.configure(mode="determinate", value=pct)
                    self._set_stat(f"⏳ 转换中... {done}/{total} 块 ({pct}%)")
                elif kind == "done":
                    self._running = False
                    self._prog.stop()
                    ok = msg[1] == 0
                    self._prog.configure(mode="determinate", value=100 if ok else 0)
                    self._set_stat("✅ 转换完成！" if ok else "❌ 转换失败")
                    if ok:
                        # after() 延迟弹出，避免在 _poll 事件循环内同步阻塞
                        def _on_done():
                            out = self.v_out.get()
                            # 重新挂载（新生成的 tileset.json 已存在），然后自动预览
                            self._tiles_preview_url = None
                            self._mount_tiles_dir(out)
                            messagebox.showinfo("完成", f"3D Tiles 已生成至:\n{out}")
                            # 延迟0.5s后预览（等挂载完成）
                            self.after(500, self._preview_tiles)
                        self.after(50, _on_done)
                elif kind == "osgb_url":
                    self._open_in_browser(msg[1], self._log2)
                elif kind == "tiles_url":
                    self._open_in_browser(msg[1], self._log3)
                elif kind == "tiles_mounted":
                    _, url, has_ts = msg
                    self._tiles_preview_url = url
                    self._btn_tiles_prev.configure(state="normal" if has_ts else "disabled")
                    self._log_msg(f"[INFO] 数据服务已就绪: {url}\n", "info")
        except queue.Empty:
            pass
        self.after(50, self._poll)

if __name__=="__main__":
    try:
        from ctypes import windll; windll.shcore.SetProcessDpiAwareness(1)
    except: pass
    App().mainloop()
