"""Audit an Epic DumpGPU frame of the isolated NaniteGate fixture.

This proves only that nonempty visibility and shading results reached GPU
readback, not visual equivalence. Run ValidateNaniteGeometry.swift as well.
"""
import argparse
import collections
import json
from pathlib import Path
import struct
import sys


def objects(text):
    """UE writes a stream of adjacent JSON objects, not a JSON array."""
    decoder = json.JSONDecoder()
    offset = 0
    while offset < len(text):
        if text[offset].isspace():
            offset += 1
            continue
        item, offset = decoder.raw_decode(text, offset)
        yield item


def viewport(root, entry):
    """Derive the active rectangle from Epic's actual FShadingBinBuildCS parameter block.

    High-res screenshot frames and the regular viewport may be present in
    the same dump. Both can use larger padded textures.
    """
    base = root / "StructuresMetadata"
    metadata = json.loads((base/(entry["ParametersMetadata"]+".json")).read_text())
    block = (root/"Structures"/(entry["Parameters"]+".bin")).read_bytes()
    if (not metadata["FileName"].endswith("/Nanite/NaniteShading.cpp")
            or metadata["Size"] != len(block)):
        raise ValueError("unexpected shading pass metadata")
    fields = {m["Name"]: m for m in metadata["Members"]}

    def read(name, count):
        field = fields[name]
        if (field["BaseType"] != "UBMT_UINT32" or field["NumRows"] != 1
                or field["NumColumns"] != count or field["NumElements"] != 0):
            raise ValueError("unexpected type for " + name)
        return struct.unpack_from("<%dI" % count, block, field["Offset"])

    x, y, w, h = read("ViewRect", 4)
    if x or y or read("DispatchOffsetTL", 2) != (0, 0) or not w or not h:
        raise ValueError("unexpected isolated viewport")
    return w, h, read("ShadingBinCount", 1)[0], read("ShadingGroupCount", 1)[0]


def inspect(root):
    passes = root / "Base" / "Passes.json"
    files = root / "Resources"
    counters = collections.Counter()
    events = collections.Counter()
    values = collections.defaultdict(collections.Counter)
    visibility = set()
    shading = set()
    dispatched = set()
    issue = []
    status = (root / "Base" / "Status.txt").read_text().strip()
    if status != "ok":
        issue.append("incomplete DumpGPU: " + status)
    descs = {obj["UniqueResourceName"]: obj for obj in
             objects((root / "Base" / "ResourceDescs.json").read_text())}
    clears = {}
    pixels = {}
    masks = {}
    raster = collections.defaultdict(list)
    # Screenshot and editor views can coexist within the same GPU dump.
    # Both use padded resources; never include uninitialized tail texels.
    entries = list(objects(passes.read_text()))
    views = {}
    for entry in entries:
        if entry["EventName"] != "ShadingScatter":
            continue
        frame = tuple(s for s in entry["ParentEventScopes"] if s.startswith("Frame "))
        try:
            rect = viewport(root, entry)[:2]
        except (ValueError, KeyError, TypeError, OSError, struct.error) as error:
            issue.append("invalid viewport metadata: " + str(error))
            continue
        if not frame or frame in views:
            issue.append("missing or ambiguous main viewport: " + " ".join(frame))
            continue
        views[frame] = rect
    for p in entries:
        event = p["EventName"]
        pointer = p["Pointer"]
        frame = tuple(s for s in p["ParentEventScopes"] if s.startswith("Frame "))
        for resource in p["OutputResources"]:
            key = resource.split(".")
            if len(key) < 3 or key[0] != "Nanite":
                continue
            name = key[1]
            if name not in ("MainRasterizeArgsSWHW", "PostRasterizeArgsSWHW",
                            "VisBuffer64", "ShadingMask", "RasterGroupIndirectArgs",
                            "MainRasterBinBuildArgs", "PostRasterBinBuildArgs"):
                continue
            path = files / (resource + ".v" + pointer + ".bin")
            if not path.is_file():
                if name in ("VisBuffer64", "ShadingMask", "MainRasterizeArgsSWHW"):
                    counters["missing_" + name] += 1
                continue
            data = path.read_bytes()
            counters[name] += 1
            if name in ("VisBuffer64", "ShadingMask"):
                desc = descs.get(".".join(key[:3]), {})
                expected = 8 if name == "VisBuffer64" else 4
                if frame not in views:
                    issue.append("no ViewRect for " + " ".join(frame))
                    continue
                width, height = views[frame]
                stride = desc.get("ExtentX", 0)
                if (stride != 1280 or width > stride or desc.get("ExtentY", 0) < height
                        or len(data) != stride * desc.get("ExtentY", 0) * expected
                        or desc.get("Format") != ("PF_R32G32_UINT" if expected == 8 else "PF_R32_UINT")):
                    issue.append("unexpected fixture dimensions or format: " + path.name)
                    continue
                events[event] += 1
                view = memoryview(data)[:stride*height*expected]
                if stride != width:
                    view = memoryview(b"".join(view[row*stride*expected:(row*stride+width)*expected]
                                               for row in range(height)))
                if name == "VisBuffer64" and event == "RasterClear":
                    clears[(frame, key[2])] = bytes(view)
                    if view.tobytes().count(0) != len(view):
                        issue.append("nonempty viewport after RasterClear: " + path.name)
                elif name == "VisBuffer64" and "Rasterize (Triangles)" in event:
                    if "Nanite::VisBuffer" not in p["ParentEventScopes"]:
                        continue
                    clear = clears.get((frame, key[2]))
                    if clear is None:
                        issue.append("missing RasterClear for " + path.name)
                        continue
                    if view == clear:
                        counters[event + " empty"] += 1
                        continue
                    # NaniteDataDecode.ush: PackVisPixelX packs (cluster+1)
                    # in bits [31:8]; upper DWORD is reversed-Z float depth.
                    words = memoryview(bytes(view)).cast("Q")
                    actual = {i for i, word in enumerate(words) if word and
                              (word & 0xFFFFFF00) and 0 < (word >> 32) <= 0x3F800000}
                    if len(actual) != sum(bool(word) for word in words):
                        issue.append("invalid Nanite cluster/depth: " + path.name)
                    if actual and frame:
                        pixels[frame] = actual
                        counters[name + "_nonzero"] += 1
                        values[event][str(len(actual)) + " viewport pixels"] += 1
                        visibility.add(frame)
                elif name == "ShadingMask" and "Emit Scene Depth" in event:
                    # Only bit zero denotes a Nanite pixel, per UnpackShadingMask.
                    actual = {i for i, word in enumerate(view.cast("I")) if word & 1}
                    if actual and frame:
                        masks[frame] = actual
                        counters[name + "_nonzero"] += 1
                        values[event][str(len(actual)) + " viewport pixels"] += 1
                        shading.add(frame)
                    else:
                        counters[event + " empty"] += 1
                continue
            if len(data) == 0 or len(data) % 4:
                issue.append("invalid arguments " + path.name)
                continue
            words = struct.unpack("<%dI" % (len(data)//4), data)
            if name == "RasterGroupIndirectArgs":
                if event == "RasterBinFinalize" and "Nanite::VisBuffer" in p["ParentEventScopes"]:
                    sw, hw = sum(words[0::8]), sum(words[5::8])
                    if sw or hw:
                        raster[frame].append({"compute": sw, "hardware": hw})
                values[name + " " + event][str(tuple((i, x) for i, x in enumerate(words) if x))] += 1
            elif "ClusterCull" in event:
                values[name + " " + event][str(words)] += 1
                if (frame and "Nanite::VisBuffer" in p["ParentEventScopes"]
                        and len(words) == 8 and (words[0] or words[5])):
                    dispatched.add(frame)
    if not dispatched:
        issue.append("no non-empty cluster culling output")
    if not visibility:
        issue.append("no non-empty triangle visibility readback")
    if not shading:
        issue.append("no non-empty shading mask after depth resolve")
    frames = {}
    matched = set()
    for frame in sorted(dispatched | visibility | shading | set(views)):
        a, b = pixels.get(frame, set()), masks.get(frame, set())
        frames[" ".join(frame)] = dict(viewport=views.get(frame), visibility=len(a), shading=len(b),
                                          matching=len(a & b), mismatch=len(a ^ b),
                                          main_raster=raster[frame])
        if frame in dispatched and a and a == b and raster[frame]:
            matched.add(frame)
        else:
            issue.append("empty or inconsistent main-view visibility/shading: " + " ".join(frame))
    if not matched:
        issue.append("no single frame with clusters, raster, matching visibility and shading")
    for name in counters:
        if name.startswith("missing_"):
            issue.append("incomplete readback: " + name)
    return dict(passed=not issue, issues=issue, resources=dict(counters),
                passes=dict(events), frames_with_all_results=len(matched),
                frames=frames, status=status,
                values={key: dict(value) for key, value in values.items()})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dump", type=Path)
    args = parser.parse_args()
    try:
        result = inspect(args.dump)
    except (ValueError, KeyError, TypeError, OSError, struct.error) as error:
        result = dict(passed=False, issues=[str(error)])
    print(json.dumps(result, indent=2))
    return 0 if result["passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
