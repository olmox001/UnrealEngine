"""Verify VSM page mapping, actual depth writes and consumers vs classic shadows."""
import argparse
import collections
import json
from pathlib import Path
import sys

from ValidateNaniteReadback import objects


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def frames(path):
    roots = list(path.glob("NaniteGate-MacEditor-*"))
    require(len(roots) == 1, "expected one capture per control")
    root = roots[0]
    require((root/"Base"/"Status.txt").read_text().strip() == "ok", "incomplete dump")
    entries = collections.defaultdict(list)
    for p in objects((root/"Base"/"Passes.json").read_text()):
        key = " ".join(x for x in p["ParentEventScopes"] if x.startswith("Frame "))
        if key and "Scene" in p["ParentEventScopes"]:
            entries[key].append(p)
    require(entries, "no scene frames")
    return root, entries


def inspect(root, passes):
    """Use Epic VirtualShadowMapPageAccessCommon.ush and VirtualShadowMapDefinitions.h."""
    files = root/"Resources"

    def binary(event, prefix):
        found = [(p, r) for p in passes if p["EventName"] == event
                 for r in p["OutputResources"] if r.startswith("Shadow.Virtual."+prefix+".")]
        require(len(found) == 1, "missing or ambiguous " + prefix)
        p, resource = found[0]
        f = files/(resource+".v"+p["Pointer"]+".bin")
        return resource, memoryview(f.read_bytes()).cast("I")

    names = [p["EventName"] for p in passes]
    for event in ("GeneratePageFlagsFromPixels", "UpdatePhysicalPages",
                  "AllocateNewPageMappings", "PropagateMappedMips"):
        require(any(x.startswith(event) for x in names), "no "+event)
    tid, table = binary("PropagateMappedMips", "PageTable")
    _, meta = binary("UpdateAndClearDirtyFlags", "PhysicalPageMetaData")
    require(len(meta) == 256*6, "unexpected physical page metadata size")
    # 16K by 256 texels, two slices, 128x128 texels/page in this diagnostic.
    mapped = set()
    any_lod, this_lod, writable = 0, 0, 0
    for v in table:
        if not v & 0x80000000:
            continue
        x, y = v & 0x3ff, (v >> 10) & 0x3ff
        require(x < 128 and y < 2, "out-of-range physical page")
        page = y*128 + x
        require(meta[page*6] & 1, "mapping points at an unallocated page")
        any_lod += 1
        if not (v >> 20) & 0x3f:
            mapped.add(page)
            this_lod += 1
        if v & 0x40000000:
            writable += 1
    require(this_lod and this_lod == len(mapped), "unmapped or aliased page")
    require(writable <= this_lod <= any_lod, "invalid mapping counts")
    pools = {}
    changed = collections.Counter()
    consumers = []
    for p in passes:
        event = p["EventName"]
        for r in p["OutputResources"]:
            if not r.startswith("Shadow.Virtual.PhysicalPagePool."):
                continue
            path = files/(r+".v"+p["Pointer"]+".bin")
            raw = path.read_bytes()
            require(len(raw) == 16384*256*4, "unexpected page pool")
            if r in pools and pools[r] != raw:
                changed[event] += 1
            pools[r] = raw
        if event.startswith("VirtualShadowMapProjection("):
            require(tid in p["InputResources"] and len(pools) == 2 and
                    set(pools) <= set(p["InputResources"]), "unbound VSM projection")
            consumers.append(event)
    require(consumers, "no projection")
    depth_written = {}
    for r, raw in pools.items():
        words = memoryview(raw).cast("I")
        covered = set()
        texels = 0
        for page in mapped:
            x, y = (page % 128)*128, (page//128)*128
            for row in range(y, y+128):
                offset = row*16384+x
                for value in words[offset:offset+128]:
                    if not value:
                        continue
                    require(value <= 0x3f800000, "invalid shadow depth")
                    covered.add(page)
                    texels += 1
        depth_written[r.split(".")[-2]] = dict(pages=len(covered), nonzero=texels)
    require(any(x["pages"] for x in depth_written.values()), "no mapped depth")
    return dict(allocated=sum(bool(x & 1) for x in meta[::6]),
                mapped=this_lod, hierarchical=any_lod-this_lod,
                writable=writable, writes=dict(changed), depth=depth_written,
                projection=consumers)


def validate(path):
    root, on = frames(path/"Compare_vsm_lit")
    _, off = frames(path/"Compare_classic_shadow")
    active = {key:inspect(root, values) for key, values in on.items()}
    for key, values in off.items():
        names = [p["EventName"] for p in values]
        require(not any(x.startswith(("VirtualShadowMapProjection(", "AllocateNewPageMappings"))
                        for x in names), "unexpected VSM pass in classic mode")
        require(any(x.startswith("ShadowProjection WholeScene") for x in names)
                and any(x.startswith("ShadowDepthPass") for x in names),
                "missing classic passes in "+key)
    return dict(passed=True, vsm=active, classic_frames=len(off))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("fixture", type=Path)
    try:
        args = parser.parse_args()
        print(json.dumps(validate(args.fixture), indent=2))
    except (ValueError, KeyError, TypeError, OSError) as exc:
        print(json.dumps(dict(passed=False, error=str(exc))))
        sys.exit(1)
