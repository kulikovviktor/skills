"""Проверка блока ручных глав перед вставкой в описание YouTube."""

import argparse
import re
import sys


def seconds(value):
    match = re.fullmatch(r"(?:([0-9]+):)?([0-5][0-9]):([0-5][0-9])", value)
    if not match:
        raise ValueError(f"Ожидается ММ:СС или Ч:ММ:СС, получено {value!r}")
    hours, minutes, secs = map(int, match.groups("0"))
    return hours * 3600 + minutes * 60 + secs


def check_chapters(lines, duration):
    starts = []
    for number, line in enumerate(lines, 1):
        fields = line.split(maxsplit=1)
        if not fields:
            continue
        if len(fields) != 2:
            raise ValueError(f"Строка {number} без названия главы")
        try:
            start = seconds(fields[0])
        except ValueError as error:
            raise ValueError(f"Строка {number}. {error}") from error
        if not starts and start != 0:
            raise ValueError("Начни с отметки 00:00")
        if starts and start <= starts[-1]:
            raise ValueError(f"Строка {number} нарушает порядок меток")
        if start >= duration:
            raise ValueError(f"Строка {number} выходит за пределы выпуска")
        starts.append(start)

    if len(starts) < 3:
        raise ValueError("Нужно хотя бы три главы")
    for index, (start, end) in enumerate(zip(starts, starts[1:] + [duration]), 1):
        if end - start < 10:
            raise ValueError(f"Глава {index} длится {end - start} с. Минимум 10 с")
    return len(starts)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--duration", required=True, help="Длительность выпуска, ММ:СС или Ч:ММ:СС")
    args = parser.parse_args()
    try:
        count = check_chapters(sys.stdin, seconds(args.duration))
    except ValueError as error:
        parser.exit(1, f"{error}\n")
    print(f"Проверены интервалы глав ({count})")


if __name__ == "__main__":
    main()
