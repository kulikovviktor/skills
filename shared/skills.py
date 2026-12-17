"""Discover repository skills and prepare their learning instructions and user guides."""

import argparse
import json
from pathlib import Path
import re
import sys


ROOT = Path(__file__).resolve().parents[1] / "skills"
HEADING = "## Память и самообучение"


def learning_block(name):
    return f"""{HEADING}

В начале задачи прочитай [правила обучения](../../shared/learning.md) и выполни из каталога скилла `python3 ../../shared/lessons.py --skill {name} list`. Учти только применимые записи. После проверки результата сохрани новый воспроизводимый приём через `remember`, отметь фактическое применение через `record`.

В конце работы выполни `python3 ../../shared/lessons.py suggest`. Следуй [порядку показа](../../shared/learning.md#когда-предложить-обновление). При `claimed=true` предложи автору обновить инструкции и репозиторий отдельно от результата. Для самих изменений нужно поручение автора.
"""


def valid_name(name):
    return 0 < len(name) <= 64 and bool(re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", name))


def manifest(name):
    if not valid_name(name):
        raise ValueError(f"Недопустимое имя скилла {name!r}")
    folder = ROOT / name
    path = folder / "SKILL.md"
    if ROOT.is_symlink() or folder.is_symlink() or path.is_symlink():
        raise ValueError(f"{name} — ожидается обычный каталог с файлом SKILL.md внутри репозитория")
    return path


def read_manifest(name):
    path = manifest(name)
    if not path.is_file():
        raise ValueError(f"{name} — нужен обычный файл SKILL.md")
    text = path.read_text(encoding="utf-8-sig")
    # Inspect only the top-level name. Never use a value from the YAML as a path.
    header = re.match(r"\A---[ \t]*\n(.*?)\n---[ \t]*(?:\n|$)", text, re.S)
    names = re.findall(r"^name[ \t]*:[ \t]*(.*)$", header[1], re.M) if header else []
    if len(names) != 1 or not re.fullmatch(
            rf"""(["']?){re.escape(name)}\1(?:[ \t]+#.*)?[ \t]*""", names[0]):
        raise ValueError(f"{name} — поле name в SKILL.md должно совпадать с именем каталога")
    return text


def readme_path(name):
    path = manifest(name).with_name("README.md")
    if path.is_symlink() or (path.exists() and not path.is_file()):
        raise ValueError(f"{name} — нужен обычный файл README.md в папке скилла")
    return path


def guide_description(text):
    # Reuse the generator's quoted string or a plain/folded description from an import.
    header = text.partition("\n---")[0]
    match = re.search(r"^description:[ \t]*(.*(?:\n[ \t]+.*)*)", header, re.M)
    if match:
        value = match[1].strip()
        if value.startswith('"'):
            try:
                return json.loads(value)
            except json.JSONDecodeError:
                pass
        elif value:
            lines = value.splitlines()
            if lines[0] in (">", ">-", "|", "|-"):
                return " ".join(line.strip() for line in lines[1:])
            return value
    return "Назначение и возможности описаны в [SKILL.md](SKILL.md)."


def ensure_readme(name, title, description):
    path = readme_path(name)
    if path.exists():
        return
    with path.open("x", encoding="utf-8") as out:
        out.write(f"""# {title}

{description}

## Что подготовить

Укажи цель, приложи нужные материалы и опиши ожидаемый результат.

## Примеры запросов

```text
${name} Посмотри приложенные материалы. Предложи план работы и скажи,
каких данных не хватает. Пока ничего не меняй.
```

```text
${name} Выполни согласованный план. Проверь результат по моим требованиям
и отдельно укажи, что осталось проверить.
```

[Подключение скилла](../../README.md#подключение) · [Инструкции для агента](SKILL.md) · [Самообучение](../../shared/learning.md)
""")


def check_readme(name):
    path = readme_path(name)
    if not path.exists():
        raise ValueError(f"{name} — нет README.md. Создай заготовку через python3 shared/skills.py enable {name}")
    text = path.read_text(encoding="utf-8-sig")
    if not re.search(rf"\${re.escape(name)}[ \t]+\S", text):
        raise ValueError(f"{name} — добавь в README.md пример запроса с ${name}")


def has_learning_block(name, text):
    return text.count(HEADING) == 1 and learning_block(name).rstrip() in text


def catalog(*, check=False):
    found, errors = [], []
    if ROOT.is_symlink() or not ROOT.is_dir():
        raise ValueError("Ожидается каталог skills в корне репозитория")
    for folder in sorted(ROOT.iterdir()):
        if folder.name.startswith(".") or folder.name == "__pycache__":
            continue
        if not (folder.is_symlink() or folder.is_dir()):
            continue
        name = folder.name
        try:
            text = read_manifest(name)
            if check and not has_learning_block(name, text):
                raise ValueError(f"{name} — проверь блок обучения. Для подключения выполни "
                                 f"python3 shared/skills.py enable {name}")
            if check:
                check_readme(name)
        except (ValueError, OSError) as exc:
            errors.append(str(exc))
        else:
            found.append(name)
    if check and errors:
        raise ValueError("\n".join(errors))
    return found


def create(name, description, title):
    path = manifest(name)
    description = description.strip()
    if not description or len(description) > 1024 or "<" in description or ">" in description:
        raise ValueError("Укажи описание длиной до 1024 символов без угловых скобок")
    title = title.strip() if title else name
    if not title or len(title.splitlines()) != 1:
        raise ValueError("Заголовок должен занимать одну строку")
    header = (f"---\nname: {json.dumps(name)}\n"
              f"description: {json.dumps(description, ensure_ascii=False)}\n---\n\n")
    path.parent.mkdir()
    with path.open("x", encoding="utf-8") as out:
        out.write(f"{header}# {title}\n\n{learning_block(name)}")
    ensure_readme(name, title, description)


def enable(name):
    text = read_manifest(name)
    if HEADING in text and not has_learning_block(name, text):
        raise ValueError(f"{name} — блок обучения уже изменён. Сверь его вручную перед заменой")
    title = re.search(r"^#[ \t]+(.+)$", text, re.M)
    ensure_readme(name, title[1] if title else name, guide_description(text))
    if HEADING in text:
        return
    path = manifest(name)
    newline = "\r\n" if b"\r\n" in path.read_bytes() else "\n"
    with path.open("a", encoding="utf-8", newline=newline) as out:
        out.write(("\n" if text.endswith("\n") else "\n\n") + learning_block(name))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("list", help="Имена скиллов, доступных общей памяти")
    commands.add_parser("check", help="Проверить самообучение и README без изменения файлов")
    new = commands.add_parser("new", help="Создать основу скилла с самообучением и README")
    new.add_argument("name")
    new.add_argument("--description", required=True)
    new.add_argument("--title")
    commands.add_parser("enable", help="Добавить недостающие блок обучения и README").add_argument("name")
    args = parser.parse_args()
    if args.command == "new":
        create(args.name, args.description, args.title)
    elif args.command == "enable":
        enable(args.name)
    else:
        print(json.dumps(catalog(check=args.command == "check"), ensure_ascii=False))


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError) as error:
        sys.exit(str(error))
