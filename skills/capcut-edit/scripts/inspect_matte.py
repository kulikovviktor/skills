#!/usr/bin/env python3
"""Check one fixed, full-length Filmstrip track in a saved CapCut project. Read-only."""
import argparse
import json
import math
from pathlib import Path

from inspect_grade import local_resource, read_timeline


def inspect(root, track_name, stock_id, speed):
    file, draft, skipped = read_timeline(root)
    tracks = [t for t in draft["tracks"] if t.get("name") == track_name and t.get("type") == "video"]
    if len(tracks) != 1:
        raise ValueError(f"Expected one video track named {track_name!r}, found {len(tracks)}")
    track = tracks[0]
    materials = {m["id"]: (kind, m) for kind, group in draft["materials"].items()
                 if isinstance(group, list) for m in group if isinstance(m, dict) and "id" in m}
    segments = sorted(track.get("segments", []), key=lambda s: s["target_timerange"]["start"])
    issues = []
    if not segments or track.get("attribute", 0) & 2:
        issues.append("The matte track is empty or hidden")
    end = 0
    reference = None
    for segment in segments:
        span = segment["target_timerange"]
        start, duration = span["start"], span["duration"]
        errors = []
        if abs(start - end) > 1:
            errors.append("gap" if start > end else "overlap")
        if duration <= 0 or segment.get("visible") is False:
            errors.append("empty or hidden segment")
        end = max(end, start + duration)
        _, video = materials.get(segment["material_id"], ("", {}))
        if (video.get("type") != "video" or str(video.get("material_id")) != stock_id
                or 1 not in (video.get("source"), video.get("source_platform"))):
            errors.append("expected the selected CapCut library video")
        source = local_resource(root, video.get("path"))
        if not source or not source["available"]:
            errors.append("source file unavailable")
        if not math.isclose(segment.get("speed", 1), speed, abs_tol=0.000001):
            errors.append("clip speed differs from requested constant speed")
        refs = [materials.get(key, ("", {})) for key in segment.get("extra_material_refs", [])]
        if any(m.get("curve_speed") for kind, m in refs if kind == "speeds"):
            errors.append("speed curve present")
        if (segment.get("common_keyframes") or segment.get("keyframe_refs")
                or any(m.get("animations") for kind, m in refs if kind == "material_animations")):
            errors.append("keyframes or clip animation present")
        masks = [m for kind, m in refs if kind == "common_mask"]
        if len(masks) != 1:
            errors.append(f"expected one native mask, found {len(masks)}")
        else:
            mask = masks[0]
            config = mask.get("config") or {}
            if (mask.get("resource_type") != "mirror" or config.get("invert") is not True
                    or segment.get("enable_video_mask") is False):
                errors.append("expected an enabled, inverted Filmstrip mask")
            resource = local_resource(root, mask.get("path"), directory=True)
            if resource and not resource["available"]:
                errors.append("saved mask resource unavailable")
            settings = (config, mask.get("resource_id"), mask.get("is_old_version"), resource,
                        segment.get("clip"), segment.get("uniform_scale"))
            if reference is None:
                reference = settings
            elif settings != reference:
                errors.append("mask or clip transform differs from the first masked segment")
        if errors:
            issues.append(f"{start / 1_000_000:.3f}s: {', '.join(errors)}")
    if abs(end - draft["duration"]) > 1:
        issues.append("coverage does not end at the last frame of the timeline")
    return {"scope": "saved_fixed_matte_structure_only", "file": str(file.relative_to(root)),
            "skipped_unreadable_timeline_files": skipped, "track": track_name,
            "segments": len(segments), "end_s": end / 1_000_000, "issues": issues}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("draft", type=Path, help="CapCut project folder")
    parser.add_argument("--track", required=True, help="Exact name of the fixed matte track")
    parser.add_argument("--stock-id", default="7242541245686467845", help="Expected black library video ID")
    parser.add_argument("--speed", type=float, default=0.1, help="Expected constant speed (default 0.1)")
    args = parser.parse_args()
    if not math.isfinite(args.speed) or args.speed <= 0:
        parser.error("--speed must be positive and finite")
    try:
        report = inspect(args.draft.expanduser().resolve(), args.track, args.stock_id, args.speed)
    except (OSError, ValueError, KeyError, TypeError) as error:
        parser.exit(2, f"Could not inspect matte: {error}\n")
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return int(bool(report["issues"]))


if __name__ == "__main__":
    raise SystemExit(main())
