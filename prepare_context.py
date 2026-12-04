import sys
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(BASE_DIR))

from parser_1c import (
    parse_diff,
    extract_affected_procedures,
    find_reverse_dependencies,
    parse_object_metadata,
)

CONFIG_DIR = BASE_DIR / "config-dump"
DIFF_TXT = BASE_DIR / "input" / "diff.txt"
DIFF_GIT = BASE_DIR / "input" / "config.diff"
TASKS_DIR = BASE_DIR / "tasks"


def build_cards() -> None:
    TASKS_DIR.mkdir(exist_ok=True)
    for old_file in TASKS_DIR.glob("*.md"):
        old_file.unlink()

    diff_file = DIFF_TXT if (DIFF_TXT.exists() and DIFF_TXT.stat().st_size > 0) else DIFF_GIT
    diff_data, meta_changes = parse_diff(diff_file, CONFIG_DIR)

    if not diff_data and not meta_changes:
        print("ERROR: Изменения не найдены. Проверьте input/diff.txt и config-dump/.")
        raise SystemExit(1)

    rel_diff = diff_file.relative_to(BASE_DIR).as_posix()
    index_lines = [f"# Индекс изменений конфигурации для тестирования (источник: `{rel_diff}`)\n"]

    if meta_changes:
        index_lines.append("## Изменения метаданных и типов (без изменения модулей)")
        for mc in meta_changes:
            index_lines.append(f"- {mc}")
        index_lines.append("")

    index_lines.append("## Изменённые модули и объекты")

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
    print(f"SUCCESS: Сформировано карточек: {len(diff_data)}, изменений метаданных: {len(meta_changes)} в {TASKS_DIR.name}/")


if __name__ == "__main__":
    build_cards()
