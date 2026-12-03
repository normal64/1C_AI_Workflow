import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from parser_1c import (
    parse_diff,
    extract_affected_procedures,
    find_reverse_dependencies,
    parse_object_metadata,
)

CONFIG_DIR = Path("config-dump")
TASKS_DIR = Path("tasks")


def get_diff_file() -> Path:
    for candidate in (Path("input/diff.txt"), Path("input/config.diff")):
        if candidate.exists() and candidate.stat().st_size > 0:
            return candidate
    return Path("input/diff.txt")


def build_cards() -> None:
    TASKS_DIR.mkdir(exist_ok=True)
    for old_file in TASKS_DIR.glob("*.md"):
        old_file.unlink()

    diff_file = get_diff_file()
    diff_data = parse_diff(diff_file, CONFIG_DIR)
    index_lines = [f"# Индекс изменений конфигурации для тестирования (источник: `{diff_file.as_posix()}`)\n"]

    for idx, (rel_path, changed_lines) in enumerate(diff_data.items(), start=1):
        full_path = CONFIG_DIR / rel_path
        procs = extract_affected_procedures(full_path, changed_lines)
        refs = find_reverse_dependencies(procs, full_path, CONFIG_DIR)
        meta = parse_object_metadata(rel_path, CONFIG_DIR)

        card_name = f"change_{idx:02d}.md"
        index_lines.append(
            f"- `{card_name}` — **{rel_path}** ({meta['synonym'] or 'Модуль'}), "
            f"процедур: {len(procs)}, вызовов: {len(refs)}"
        )

        card_md = [
            f"# Карточка изменения #{idx:02d}: `{rel_path}`",
            f"**Синоним объекта:** {meta['synonym'] or 'Не определён'}",
            f"**Движения по регистрам:** {', '.join(meta['registers']) if meta['registers'] else 'Нет / Не применимо'}\n",
            "## 1. Обязательные реквизиты (FillChecking = ShowError)",
            "\n".join(f"- {r}" for r in meta["required_fields"])
            or "- Нет обязательных реквизитов на уровне метаданных",
            "\n## 2. Бизнес-проверки в модуле объекта (условия отказа)",
            "\n".join(f"- {c}" for c in meta["validation_checks"])
            or "- Явных проверок отказа не найдено",
            "\n## 3. Элементы формы (русские заголовки для инструкций)",
            "\n".join(f"- {e}" for e in meta["form_elements"]) or "- Формы не найдены",
            "\n## 4. Точки вызова (для проверки регресса)",
            "\n".join(f"- {r}" for r in refs) or "- Вызовов в конфигурации не найдено",
            "\n## 5. Изменённые процедуры и код (строки с `>` изменены)",
        ]

        for p in procs:
            card_md.append(
                f"\n### `{p['name']}` (строки {p['start']}–{p['end']})\n```bsl\n{p['code']}\n```"
            )

        (TASKS_DIR / card_name).write_text("\n".join(card_md), encoding="utf-8")

    (TASKS_DIR / "INDEX.md").write_text("\n".join(index_lines), encoding="utf-8")
    print(f"Готово! Сформировано карточек: {len(diff_data)} в папке {TASKS_DIR}/")


if __name__ == "__main__":
    build_cards()
