"""Проверка локального плана новых публикаций. Никаких запросов к YouTube."""

import argparse
from datetime import date, datetime, timezone
import json
import math
from pathlib import PurePosixPath
import sys
import unicodedata
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError


def text(item, key):
    if not isinstance(item, dict) or not isinstance(item.get(key), str) or not item[key].strip():
        raise ValueError(f"Нужно непустое поле {key}")
    return item[key].strip()


def items(data, key):
    rows = data.get(key)
    if not isinstance(rows, list) or (not rows and key != "busy"):
        raise ValueError(f"Проверь список {key}")
    return rows


def signature(row):
    filename = text(row, "file").replace("\\", "/").split("/")[-1]
    if PurePosixPath(filename).suffix.lower() in {".mp4", ".mov", ".mkv", ".webm", ".m4v"}:
        filename = PurePosixPath(filename).stem
    stem = " ".join(unicodedata.normalize("NFC", filename).casefold().split())
    kind = text(row, "format")
    seconds = row.get("seconds")
    if not stem or kind not in {"video", "short"}:
        raise ValueError("Проверь имя и формат video или short")
    if type(seconds) not in (int, float) or not 0 < seconds < math.inf:
        raise ValueError("Нужна положительная длительность в секундах")
    return kind, stem, seconds


def instant(value):
    if not isinstance(value, str):
        raise ValueError("Нужна строка ISO 8601")
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        raise ValueError("Для даты и времени укажи смещение UTC")
    return parsed


def match(row, draft_index):
    kind, stem, seconds = signature(row)
    target_id = text(row, "id") if "id" in row else None
    ids = [video_id for video_id, length in draft_index.get((kind, stem), [])
           if abs(length - seconds) <= 1 and (target_id is None or video_id == target_id)]
    if len(ids) != 1:
        raise ValueError(f"{stem} — совпадений {len(ids)}. Сверь исходник и ID в Studio")
    return ids[0]


def check(data, now):
    channel = text(data, "channel")
    zone = ZoneInfo(text(data, "timezone"))
    start = date.fromisoformat(text(data, "from"))
    end = date.fromisoformat(text(data, "to"))
    if start > end:
        raise ValueError("Период заканчивается раньше начала")
    draft_index = {}
    seen = set()
    for draft in items(data, "drafts"):
        video_id = text(draft, "id")
        if text(draft, "channel") != channel or video_id in seen:
            raise ValueError("Другой канал или повтор ID в списке черновиков")
        seen.add(video_id)
        kind, stem, length = signature(draft)
        draft_index.setdefault((kind, stem), []).append((video_id, length))

    busy = {instant(v).astimezone(timezone.utc).replace(second=0, microsecond=0)
            for v in items(data, "busy")}
    days = {dt.astimezone(zone).date() for dt in busy}
    used = set()
    results = []
    for row in items(data, "plan"):
        video_id = match(row, draft_index)
        if video_id in used:
            raise ValueError("Один черновик назначен дважды")
        when = instant(text(row, "publish_at"))
        utc = when.astimezone(timezone.utc)
        local = utc.astimezone(zone)
        if when.utcoffset() != local.utcoffset():
            raise ValueError("Смещение не соответствует часовому поясу в день публикации")
        if utc <= now or when.second or when.microsecond:
            raise ValueError("Публикация должна быть в будущем с точностью до минуты")
        if not start <= local.date() <= end:
            raise ValueError("Дата вне согласованного периода")
        if utc in busy:
            raise ValueError(f"Время уже занято — {local.isoformat()}")
        results.append({"id": video_id, "file": row["file"], "local": local.isoformat(),
                        "utc": utc.isoformat(), "other_release_same_day": local.date() in days})
        used.add(video_id)
        busy.add(utc)
        days.add(local.date())
    return {"channel": channel, "plan": results}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.parse_args()
    try:
        result = check(json.load(sys.stdin), datetime.now(timezone.utc))
        print(json.dumps(result, ensure_ascii=False))
    except (ValueError, ZoneInfoNotFoundError, OverflowError) as error:
        parser.exit(1, f"План требует проверки. {error}\n")
