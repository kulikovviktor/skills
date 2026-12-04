#!/usr/bin/env python3
"""Inspect source media and native LUT references at one position on a saved CapCut main timeline."""
import argparse
from collections import Counter
from decimal import Decimal
import json
from pathlib import Path
import re


def read_timeline(root):
    names = ("draft_content.json", "draft_info.json")
    timelines = root / "Timelines"
    if timelines.exists():
        manifest = read_object(timelines / "project.json")
        key = manifest.get("main_timeline_id")
        if not isinstance(key, str) or not re.fullmatch(r"[a-zA-Z0-9_-]+", key):
            raise ValueError("Invalid main_timeline_id")
        candidates = [timelines / key / name for name in (*names, "template-2.tmp")]
    else:
        candidates = sorted((root / name for name in names if (root / name).is_file()),
                            key=lambda p: p.stat().st_mtime_ns, reverse=True)

    skipped = []
    for file in candidates:
        if not file.is_file():
            continue
        try:
            draft = read_object(file)
            if isinstance(draft.get("tracks"), list) and isinstance(draft.get("materials"), dict):
                return file, draft, skipped
        except (OSError, ValueError):
            pass
        skipped.append(str(file.relative_to(root)))
    raise ValueError("No readable active timeline. Checked: " + ", ".join(str(p) for p in candidates))


def read_object(file):
    data = json.loads(file.read_text(encoding="utf-8-sig"))
    if not isinstance(data, dict):
        raise ValueError(f"Expected a JSON object in {file.name}")
    return data


def local_resource(root, raw, *, directory=False):
    if not raw:
        return None
    # CapCut can save media relative to its draft using a placeholder with a per-project ID.
    raw = re.sub(r"^##_draftpath_placeholder_[a-zA-Z0-9_-]+_##[/\\]", "", raw)
    path = Path(raw)
    if not path.is_absolute():
        path = root / path
    return {"path": str(path), "available": path.is_dir() if directory else path.is_file()}


def lut_info(root, effect):
    file, _, bundle = (effect.get("path") or "").partition(";")
    value = effect.get("value")
    return {"name": effect.get("name"), "intensity_pct": round(value * 100, 3) if isinstance(value, (int, float)) else None,
            "effect_visible": effect.get("visible"), "file": local_resource(root, file),
            "bundle": local_resource(root, bundle, directory=True)}


def inspect(root, seconds):
    file, draft, skipped = read_timeline(root)
    tracks, materials = draft["tracks"], draft["materials"]
    total = draft.get("duration")
    if not isinstance(total, int) or not seconds.is_finite() or not 0 <= seconds < Decimal(total) / 1_000_000:
        raise ValueError("Time must fall inside the saved timeline, before its end")
    position = int(seconds * 1_000_000)
    by_id = {m["id"]: m for group in materials.values() if isinstance(group, list)
             for m in group if isinstance(m, dict) and "id" in m}
    uses = Counter()
    for track in tracks:
        for segment in track.get("segments", []):
            refs = set(segment.get("extra_material_refs") or [])
            refs.add(segment["material_id"])
            uses.update(refs)
    active = []
    for track in tracks:
        kind = track.get("type")
        if kind not in {"video", "adjust"}:
            continue
        for segment in track.get("segments", []):
            span = segment["target_timerange"]
            if not span["start"] <= position < span["start"] + span["duration"]:
                continue
            primary = by_id.get(segment["material_id"], {})
            ids = [segment["material_id"], *(segment.get("extra_material_refs") or [])]
            luts = [lut_info(root, by_id[i]) for i in ids if by_id.get(i, {}).get("type") == "lut"]
            shared = [{"id": ref, "type": by_id.get(ref, {}).get("type"), "segments": uses[ref]}
                      for ref in dict.fromkeys(ids[1:]) if uses[ref] > 1]
            active.append({"track": track.get("name"), "type": kind, "track_attribute": track.get("attribute"),
                           "segment_visible": segment.get("visible"), "lut_enabled": segment.get("enable_lut"),
                           "material_type": primary.get("type"), "source": local_resource(root, primary.get("path")),
                           "unresolved_material_ids": [i for i in ids if i not in by_id], "shared_extra_refs": shared, "luts": luts})
    return {"scope": "main_timeline_only", "file": str(file.relative_to(root)), "at_s": str(seconds),
            "skipped_unreadable_timeline_files": skipped, "active": active}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("draft", type=Path, help="CapCut project folder")
    parser.add_argument("--at", required=True, help="Timeline position in seconds")
    args = parser.parse_args()
    try:
        result = inspect(args.draft.expanduser().resolve(), Decimal(args.at))
    except (OSError, ValueError, KeyError, TypeError, ArithmeticError) as error:
        parser.exit(2, f"Could not inspect the saved timeline: {error}\n")
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
