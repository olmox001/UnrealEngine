"""Cross-check every active pixel in NaniteGate's official GPU readbacks.

This verifier is deliberately limited to the single-material, no-VRS SM5
diagnostic fixture. The metadata header is one 16-byte group followed by
one 32-byte bin. Unknown layouts must not accidentally pass.
"""
import argparse
import collections
import json
from pathlib import Path
import struct
import sys

from ValidateNaniteReadback import inspect, objects, viewport


WIDTH, HEIGHT = 1280, 720
AREA = WIDTH * HEIGHT
HEADER_WORDS = 12


def require(expression, reason):
    if not expression:
        raise ValueError(reason)


def check_coordinates(words, pixel_mode, expected, width=WIDTH, height=HEIGHT):
    """Unpack PackShadingPixel/PackShadingQuad from NaniteShadeCommon.ush."""
    step = 1 if pixel_mode else 2
    require(len(words) % step == 0, "truncated quad")
    actual, tiles = set(), set()
    for i in range(0, len(words), step):
        word = words[i]
        x, y = word & 0x3fff, (word >> 14) & 0x3fff
        require(x < width and y < height, "coordinate outside viewport")
        pos = y * WIDTH + x
        if pixel_mode:
            require(word >> 28 == 1, "invalid no-VRS pixel mask")
            require(pos not in actual, "duplicate pixel")
            actual.add(pos)
        else:
            require(word >> 28 == 0 and not ((x | y) & 1), "invalid quad origin")
            require(pos not in tiles, "duplicate quad")
            tiles.add(pos)
            coverage = words[i+1]
            require(coverage and not (coverage & ~0x1111), "invalid quad mask")
            for j in range(4):
                if coverage & (1 << (4*j)):
                    actual.add(pos + (j >> 1)*WIDTH + (j & 1))
    require(expected and actual == expected,
            "coordinate mismatch: missing=%d unexpected=%d" %
            (len(expected-actual), len(actual-expected)))
    edges = sum(1 for p in actual if p % WIDTH in (0, WIDTH-1) or
                not all(q in actual for q in (p-1, p+1, p-WIDTH, p+WIDTH)))
    return len(actual), edges


def check_frame(root, events):
    files = root / "Resources"

    def read(event, name):
        p = events[event]
        found = [s for s in p["OutputResources"] if s.startswith("Nanite." + name + ".")]
        require(len(found) == 1, "ambiguous or missing " + name)
        file = files / (found[0] + ".v" + p["Pointer"] + ".bin")
        data = file.read_bytes()
        require(data and len(data) % 4 == 0, "bad size: " + name)
        return memoryview(data).cast("I"), found[0]

    mask, mask_id = read("Emit", "ShadingMask")
    width, height, bins, groups = viewport(root, events["ShadingScatter"])
    require((bins, groups) == (1, 1), "expected single group and bin")
    require(width <= WIDTH and len(mask) >= height * WIDTH, "truncated mask")
    occupied = {i for i, v in enumerate(mask[:height * WIDTH]) if v & 1 and i % WIDTH < width}
    require(occupied and not any((mask[i] >> 4) & 0xffff or (mask[i] >> 23) & 15
                                 for i in occupied), "expected single material and no VRS")
    count, cid = read("ShadingCount", "ShadingBinScatterCounters")
    before, bid = read("ShadingReserve", "ShadingBinData")
    reserve, rid = read("ShadingReserve", "ShadingBinScatterRanges")
    allocated, _ = read("ShadingReserve", "ShadingBinAllocator")
    reset, reset_id = read("ShadingReserve", "ShadingBinScatterCounters")
    args, aid = read("ShadingReserve", "ShadingDispatchArgs")
    written, wid = read("ShadingScatter", "ShadingBinData")
    done, did = read("ShadingScatter", "ShadingBinScatterCounters")
    require(cid == did == reset_id and bid == wid, "different buffer versions")
    require(mask_id in events["ShadingCount"]["InputResources"] and
            {mask_id, rid} <= set(events["ShadingScatter"]["InputResources"]) and
            {mask_id, wid, aid} <= set(events["ShadeGBufferCS"]["InputResources"]),
            "broken readback dependency chain")
    require(len(before) == len(written) == 2*width*height + HEADER_WORDS,
            "unsupported group/bin layout")
    require(len(count) == len(reset) == len(done) == 32 and
            len(reserve) == 2 and len(allocated) == 1 and len(args) == 4,
            "unexpected counter, range or dispatch allocation")
    n, start, flags = written[4:7]
    pixel_mode = bool(flags & 0x100)
    threads = n if pixel_mode else 4*n
    size = n if pixel_mode else 2*n
    require(0 < n <= width*height and start == reserve[0] == 0 and
            reserve[1] == allocated[0] == size, "range or allocation mismatch")
    require(count[0] == reset[0] == reset[1] == 0 and
            count[1] == n == done[0] + done[1], "counter mismatch")
    require(tuple(args) == ((threads+63)//64, 1, 1, 0), "indirect dispatch mismatch")
    end = HEADER_WORDS + size
    require(before[:HEADER_WORDS] == written[:HEADER_WORDS] and
            before[end:] == written[end:], "out-of-range write")
    pixels, edges = check_coordinates(written[HEADER_WORDS:end], pixel_mode, occupied, width, height)
    require(edges and done[0] and done[1], "missing full or edge coverage")
    return dict(viewport=[width, height], pixels=pixels, edges=edges, duplicates=0, mismatch=0,
                mode="pixel" if pixel_mode else "quad", full=done[0], loose=done[1],
                groups=args[0], header_unchanged=True, tail_unchanged=True,
                consumed_by="ShadeGBufferCS")


def validate(root):
    base = inspect(root)
    require(base["passed"], "invalid raster readback: " + str(base["issues"]))
    grouped = collections.defaultdict(dict)
    order = ["Emit", "ShadingCount", "ShadingReserve", "ShadingScatter", "ShadeGBufferCS"]
    for entry in objects((root/"Base"/"Passes.json").read_text()):
        event = entry["EventName"]
        if "Emit Scene Depth" in event and any(
                n.startswith("Nanite.ShadingMask.") for n in entry["OutputResources"]):
            event = "Emit"
        if event not in order:
            continue
        frame = " ".join(x for x in entry["ParentEventScopes"] if x.startswith("Frame "))
        if frame not in base["frames"]:
            continue
        require(event not in grouped[frame], "multiple " + event + " in " + frame)
        grouped[frame][event] = entry
    report = {}
    for frame, raster in base["frames"].items():
        require(raster["matching"] > 0 and raster["mismatch"] == 0 and
                all(x["compute"] > 0 and x["hardware"] == 0 for x in raster["main_raster"]),
                "not a pure compute raster frame: " + frame)
        require(list(grouped[frame]) == order, "missing or reordered GPU passes: " + frame)
        result = check_frame(root, grouped[frame])
        require(result["pixels"] == raster["matching"], "raster vs scatter count mismatch")
        report[frame] = result
    require(report, "empty report")
    return report


def self_test():
    p = lambda x, y: (1 << 28) | (y << 14) | x
    a, b = p(0, 0), p(1, 0)
    require(check_coordinates([a, b], True, {0, 1}) == (2, 2), "pixel positive control")
    require(check_coordinates([0, 0x11], False, {0, 1}) == (2, 2), "quad positive control")
    cases = [([a, a], True), ([a], True), ([a, p(WIDTH, 0)], True),
             ([a, 1], True), ([a, b, p(2, 0)], True), ([0], False),
             ([0, 0x11, 0, 0x11], False), ([1, 0x11], False), ([0, 0x21], False)]
    for words, mode in cases:
        try:
            check_coordinates(words, mode, {0, 1})
        except ValueError:
            continue
        raise ValueError("invalid input accepted: " + str(words))
    return dict(positive=2, negative=len(cases))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dump", type=Path)
    try:
        args = parser.parse_args()
        tests = self_test()
        checks = validate(args.dump)
        print(json.dumps(dict(passed=True, controls=tests, frames=checks), indent=2))
    except (ValueError, KeyError, TypeError, OSError, struct.error) as error:
        print(json.dumps(dict(passed=False, error=str(error))))
        sys.exit(1)
