import re
import xml.etree.ElementTree as ET
from pathlib import Path

PROC_START_RE = re.compile(
    r"^\s*(?:&[^\n]+\s+)*(Процедура|Функция)\s+([А-Яа-яA-Za-z0-9_]+)\s*\(",
    re.IGNORECASE,
)
PROC_END_RE = re.compile(r"^\s*Конец(Процедуры|Функции)", re.IGNORECASE)

META_TYPE_MAP = {
    "Справочник": "Catalogs",
    "Документ": "Documents",
    "Обработка": "DataProcessors",
    "Отчет": "Reports",
    "РегистрСведений": "InformationRegisters",
    "РегистрНакопления": "AccumulationRegisters",
    "РегистрБухгалтерии": "AccountingRegisters",
    "РегистрРасчета": "CalculationRegisters",
    "ПланВидовХарактеристик": "ChartsOfCharacteristicTypes",
    "ПланСчетов": "ChartsOfAccounts",
    "ПланВидовРасчета": "ChartsOfCalculationTypes",
    "ПланОбмена": "ExchangePlans",
    "БизнесПроцесс": "BusinessProcesses",
    "Задача": "Tasks",
    "ОбщийМодуль": "CommonModules",
    "ЖурналДокументов": "DocumentJournals",
    "Перечисление": "Enums",
    "Константа": "Constants",
}

STANDARD_SYNONYMS = {
    "Number": "Номер",
    "Date": "Дата",
    "Posted": "Проведён",
    "DeletionMark": "Пометка удаления",
    "Code": "Код",
    "Description": "Наименование",
    "Parent": "Родитель",
    "Owner": "Владелец",
    "IsFolder": "Это группа",
    "LineNumber": "Номер строки",
    "Period": "Период",
    "Recorder": "Регистратор",
    "Active": "Активность",
}


def clean_bsl(text: str) -> str:
    return text.replace("\t", "    ")


def read_text_auto(path: Path) -> str:
    raw = path.read_bytes()
    for enc in ("utf-8-sig", "utf-16", "cp1251"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")


def _meta_to_bsl_path(obj_stack: list[str], module_type: str) -> str | None:
    if not obj_stack:
        return None

    root_parts = obj_stack[0].split(".")
    if len(root_parts) < 2:
        return None

    ru_type, obj_name = root_parts[0], root_parts[1]
    en_folder = META_TYPE_MAP.get(ru_type)
    if not en_folder:
        return None

    if en_folder == "CommonModules":
        return f"{en_folder}/{obj_name}/Ext/Module.bsl"

    form_name = None
    command_name = None
    for item in obj_stack[1:]:
        if ".Форма." in item:
            form_name = item.split(".Форма.")[-1].split(".")[0]
        elif ".Команда." in item:
            command_name = item.split(".Команда.")[-1].split(".")[0]

    if form_name:
        return f"{en_folder}/{obj_name}/Forms/{form_name}/Ext/Form/Module.bsl"
    if command_name:
        return f"{en_folder}/{obj_name}/Commands/{command_name}/Ext/CommandModule.bsl"

    m_low = module_type.lower()
    if "модуль объекта" in m_low:
        return f"{en_folder}/{obj_name}/Ext/ObjectModule.bsl"
    if "модуль менеджера" in m_low:
        return f"{en_folder}/{obj_name}/Ext/ManagerModule.bsl"
    if "модуль набора записей" in m_low:
        return f"{en_folder}/{obj_name}/Ext/RecordSetModule.bsl"
    if "модуль" in m_low:
        return f"{en_folder}/{obj_name}/Ext/Module.bsl"

    return None


def _collect_new_object_modules(obj_spec: str, config_dir: Path) -> list[str]:
    parts = obj_spec.split(".")
    if len(parts) < 2:
        return []
    ru_type, obj_name = parts[0], parts[1]
    en_folder = META_TYPE_MAP.get(ru_type)
    if not en_folder:
        return []

    obj_dir = config_dir / en_folder / obj_name
    if not obj_dir.exists():
        return []

    return [p.relative_to(config_dir).as_posix() for p in sorted(obj_dir.rglob("*.bsl"))]


def _is_meaningful_diff_block(diff_lines: list[str]) -> bool:
    if not diff_lines:
        return True
    old_c, new_c = [], []
    for dl in diff_lines:
        s = dl.strip()
        if s.startswith("< "):
            val = s[2:].strip('"').replace("·", "").strip()
            if val:
                old_c.append(val)
        elif s.startswith("> "):
            val = s[2:].strip('"').replace("·", "").strip()
            if val:
                new_c.append(val)
        elif s.startswith('"'):
            val = s.strip('"').replace("·", "").strip()
            if val:
                new_c.append(val)
    return old_c != new_c


def parse_diff(diff_path: Path, config_dir: Path) -> tuple[dict[str, list[int]], list[str]]:
    changes: dict[str, list[int]] = {}
    meta_changes: list[str] = []
    if not diff_path.exists():
        return changes, meta_changes

    text = read_text_auto(diff_path)
    lines = text.splitlines()

    if any(line.startswith("+++ ") for line in lines[:50]):
        current_file = None
        new_line_num = 0
        for line in lines:
            if line.startswith("+++ "):
                raw_path = line[4:].strip().split("\t")[0]
                raw_path = re.sub(r"^(b/|config-dump/)", "", raw_path)
                current_file = raw_path.replace("\\", "/")
                if current_file.endswith(".bsl"):
                    changes.setdefault(current_file, [])
                else:
                    current_file = None
            elif line.startswith("@@ ") and current_file:
                m = re.search(r"\+(\d+)", line)
                if m:
                    new_line_num = int(m.group(1))
            elif current_file:
                if line.startswith("+") and not line.startswith("+++"):
                    changes[current_file].append(new_line_num)
                    new_line_num += 1
                elif line.startswith("-") and not line.startswith("---"):
                    changes[current_file].append(new_line_num)
                else:
                    new_line_num += 1
        return {k: sorted(set(v)) for k, v in changes.items() if v}, meta_changes

    stack: list[tuple[int, str]] = []
    current_bsl: str | None = None
    in_help = False
    pending_meta_node: str | None = None
    pending_meta_indent: int = -1
    pending_meta_details: list[str] = []
    pending_range: tuple[int, int] | None = None
    pending_range_lines: list[str] = []

    def flush_range() -> None:
        nonlocal pending_range, pending_range_lines
        if pending_range and current_bsl:
            if _is_meaningful_diff_block(pending_range_lines):
                s_l, e_l = pending_range
                changes[current_bsl].extend(range(s_l, e_l + 1))
        pending_range = None
        pending_range_lines = []

    def flush_meta() -> None:
        nonlocal pending_meta_node, pending_meta_indent, pending_meta_details
        if pending_meta_node:
            if pending_meta_details:
                meta_changes.append(f"`{pending_meta_node}`: " + " | ".join(pending_meta_details))
            else:
                meta_changes.append(f"`{pending_meta_node}`")
        pending_meta_node = None
        pending_meta_indent = -1
        pending_meta_details = []

    node_re = re.compile(r"^(\t*)\-\s+(\*\*\*|\-\->|<\-\-|\^)\s*(.+)$")
    mod_re = re.compile(r"^(\t*)\-\s+(Модуль(?:\s+[А-Яа-яA-Za-z]+)*)\s+\-\s+Различаются значения", re.IGNORECASE)
    range_re = re.compile(
        r"^\t*(?:Изменено|Объект присутствует только во второй конфигурации|Объект присутствует только в первой конфигурации):\s*(\d+)\s*\-\s*(\d+)"
    )
    meta_diff_val_re = re.compile(r"^\t*(<\-\-|\-\->)\s*(.+)$")

    for line in lines:
        if not line.strip():
            continue

        m_node = node_re.match(line)
        if m_node:
            flush_range()
            indent = len(m_node.group(1))
            marker = m_node.group(2)
            label = m_node.group(3).strip()

            if pending_meta_node and indent <= pending_meta_indent:
                flush_meta()

            while stack and stack[-1][0] >= indent:
                stack.pop()
            stack.append((indent, label))

            current_bsl = None
            in_help = any("Справочная информация" in item[1] for item in stack)
            if in_help:
                continue

            if pending_meta_node and indent > pending_meta_indent:
                if marker in ("-->", "<--"):
                    pending_meta_details.append(f"{marker} {label}")
                elif marker == "***":
                    pending_meta_details.append(f"[{label}]")
                continue

            if marker == "<--":
                root_obj = label.split(".")[0]
                if root_obj in META_TYPE_MAP and len(label.split(".")) == 2:
                    for bsl_rel in _collect_new_object_modules(label, config_dir):
                        changes[bsl_rel] = [-1]
                elif any(x in label for x in (".Реквизит.", ".Измерение.", ".Ресурс.", ".ТабличнаяЧасть.")):
                    meta_changes.append(f"Добавлен элемент метаданных: `{label}`")
                elif label.startswith("Реквизит - ") and len(stack) >= 3:
                    parent_ctx = " -> ".join(x[1] for x in stack[1:-1] if "Конфигурация." not in x[1])
                    meta_changes.append(f"Добавлен реквизит формы ({parent_ctx}): `{label}`")
            elif marker == "***":
                if any(x in label for x in (".Реквизит.", ".Измерение.", ".Ресурс.", ".ТабличнаяЧасть.")) or label.startswith("Реквизит - "):
                    pending_meta_node = label
                    pending_meta_indent = indent
            continue

        m_mod = mod_re.match(line)
        if m_mod:
            flush_range()
            flush_meta()
            indent = len(m_mod.group(1))
            mod_name = m_mod.group(2)
            while stack and stack[-1][0] >= indent:
                stack.pop()

            obj_stack = [
                item[1]
                for item in stack
                if not item[1].startswith("Конфигурация.") and item[1] != "Справочная информация"
            ]
            current_bsl = _meta_to_bsl_path(obj_stack, mod_name)
            if current_bsl:
                changes.setdefault(current_bsl, [])
            continue

        if pending_meta_node:
            m_val = meta_diff_val_re.match(line)
            if m_val:
                pending_meta_details.append(f"{m_val.group(1)} {m_val.group(2).strip()}")
                continue

        if current_bsl and not in_help:
            m_rng = range_re.match(line)
            if m_rng:
                flush_range()
                pending_range = (int(m_rng.group(1)), int(m_rng.group(2)))
            elif pending_range is not None:
                pending_range_lines.append(line)

    flush_range()
    flush_meta()
    cleaned_changes = {
        k: ([-1] if -1 in v else sorted(set(v)))
        for k, v in changes.items()
        if v
    }
    dedup_meta = list(dict.fromkeys(meta_changes))
    return cleaned_changes, dedup_meta


def extract_affected_procedures(bsl_path: Path, changed_lines: list[int]) -> list[dict]:
    if not bsl_path.exists():
        return []

    lines = clean_bsl(read_text_auto(bsl_path)).splitlines()

    if changed_lines == [-1]:
        preview_lines = lines[:250]
        code_slice = "\n".join(f"> {i}: {line}" for i, line in enumerate(preview_lines, start=1))
        if len(lines) > 250:
            code_slice += f"\n... (ещё {len(lines) - 250} строк нового модуля)"
        return [{"name": "НовыйМодульЦеликом", "start": 1, "end": len(preview_lines), "code": code_slice, "is_export": True}]

    blocks = []
    in_proc = False
    proc_name = ""
    proc_start = 0
    is_export = False

    for idx, line in enumerate(lines, start=1):
        m_start = PROC_START_RE.match(line)
        if m_start and not in_proc:
            in_proc = True
            proc_name = m_start.group(2)
            proc_start = idx
            is_export = bool(re.search(r"\)\s*Экспорт\b", line, re.IGNORECASE))
            if proc_start > 1 and lines[proc_start - 2].strip().startswith("&"):
                proc_start -= 1
        elif PROC_END_RE.match(line) and in_proc:
            proc_end = idx
            if any(proc_start <= cl <= proc_end for cl in changed_lines):
                total_len = proc_end - proc_start + 1
                if total_len > 120:
                    first_chg = min(cl for cl in changed_lines if proc_start <= cl <= proc_end)
                    last_chg = max(cl for cl in changed_lines if proc_start <= cl <= proc_end)
                    s = max(proc_start, first_chg - 25)
                    e = min(proc_end, last_chg + 35)
                    header_end = min(proc_start + 14, s - 1)
                    code_parts = []
                    if header_end >= proc_start:
                        code_parts.extend(f"  {i}: {lines[i - 1]}" for i in range(proc_start, header_end + 1))
                        code_parts.append(f"  ... [пропущено {s - header_end - 1} строк] ...")
                    code_parts.extend(
                        f"{'>' if i in changed_lines else ' '} {i}: {lines[i - 1]}"
                        for i in range(s, e + 1)
                    )
                    code_slice = "\n".join(code_parts)
                else:
                    s, e = proc_start, proc_end
                    code_slice = "\n".join(
                        f"{'>' if i in changed_lines else ' '} {i}: {lines[i - 1]}"
                        for i in range(proc_start, proc_end + 1)
                    )
                blocks.append({
                    "name": proc_name,
                    "start": s,
                    "end": e,
                    "code": code_slice,
                    "is_export": is_export,
                })
            in_proc = False

    if not blocks and changed_lines:
        s = max(1, min(changed_lines) - 18)
        e = min(len(lines), max(changed_lines) + 18)
        code_slice = "\n".join(
            f"{'>' if i in changed_lines else ' '} {i}: {lines[i - 1]}" for i in range(s, e + 1)
        )
        blocks.append({"name": "МодульВнеПроцедур", "start": s, "end": e, "code": code_slice, "is_export": False})

    return blocks


def find_reverse_dependencies(
    procs: list, exclude_file: Path, config_dir: Path, limit: int = 25
) -> list[str]:
    valid_names = []
    for p in procs:
        if isinstance(p, dict):
            if p.get("is_export") and p.get("name") not in ("МодульВнеПроцедур", "НовыйМодульЦеликом"):
                valid_names.append(p["name"])
        elif isinstance(p, str) and p not in ("МодульВнеПроцедур", "НовыйМодульЦеликом"):
            valid_names.append(p)

    if not valid_names:
        return []

    parts = exclude_file.relative_to(config_dir).parts
    prefix = f"{parts[1]}\\." if len(parts) >= 2 and parts[0] == "CommonModules" else ""

    pattern = re.compile(
        r"\b" + prefix + r"(" + "|".join(re.escape(n) for n in valid_names) + r")\s*\(",
        re.IGNORECASE,
    )
    refs = []

    for bsl_file in config_dir.rglob("*.bsl"):
        if bsl_file.resolve() == exclude_file.resolve():
            continue
        content = read_text_auto(bsl_file)
        for line_no, line in enumerate(content.splitlines(), start=1):
            if line.strip().startswith("//"):
                continue
            if pattern.search(line) and not PROC_START_RE.match(line):
                rel = bsl_file.relative_to(config_dir).as_posix()
                refs.append(f"`{rel}:{line_no}` -> `{line.strip()}`")
                if len(refs) >= limit:
                    return refs
    return refs


def parse_object_metadata(bsl_rel_path: str, config_dir: Path) -> dict:
    meta = {
        "synonym": "",
        "required_fields": [],
        "registers": [],
        "form_elements": [],
        "validation_checks": [],
    }
    parts = Path(bsl_rel_path).parts
    base_idx = 2 if len(parts) > 2 and parts[0] == "Extensions" else 0
    if len(parts) <= base_idx + 1:
        return meta

    obj_name = parts[base_idx + 1]
    obj_dir = config_dir.joinpath(*parts[: base_idx + 2])
    obj_xml = config_dir.joinpath(*parts[: base_idx + 1], f"{obj_name}.xml")

    field_synonyms: dict[str, str] = dict(STANDARD_SYNONYMS)

    if obj_xml.exists():
        try:
            root = ET.parse(obj_xml).getroot()
            for elem in root.iter():
                tag = elem.tag.split("}")[-1]
                if tag == "Synonym" and not meta["synonym"]:
                    content = elem.find(".//{*}content")
                    if content is not None and content.text:
                        meta["synonym"] = content.text.strip()
                elif tag in ("Attribute", "Dimension", "Resource", "TabularSection"):
                    name_el = elem.find(".//{*}Name")
                    syn_el = elem.find(".//{*}Synonym//{*}content")
                    fill_el = elem.find(".//{*}FillChecking")
                    types = [t.text.strip() for t in elem.findall(".//{*}Type") if t.text and t.text.strip()]

                    f_name = name_el.text.strip() if name_el is not None and name_el.text else ""
                    f_syn = syn_el.text.strip() if syn_el is not None and syn_el.text else f_name
                    if f_name:
                        field_synonyms[f_name] = f_syn

                    if tag == "Attribute" and fill_el is not None and fill_el.text == "ShowError":
                        meta["required_fields"].append(
                            f"{f_syn} (`{f_name}`, типы: {', '.join(types)})"
                        )
                elif tag == "RegisterRecords":
                    for item in elem.findall(".//{*}Item"):
                        if item.text and item.text.strip():
                            meta["registers"].append(item.text.strip())
        except ET.ParseError:
            pass

    target_form_dir = None
    if "Forms" in parts:
        f_idx = parts.index("Forms")
        if len(parts) > f_idx + 1:
            target_form_dir = config_dir.joinpath(*parts[: f_idx + 2])

    form_xmls = list(target_form_dir.rglob("Form.xml")) if target_form_dir else list(obj_dir.rglob("Form.xml"))[:3]

    tracked_tags = ("InputField", "CheckBoxField", "Button", "RadioButtonField", "Table", "SpreadSheetDocumentField")
    for f_xml in form_xmls:
        try:
            f_root = ET.parse(f_xml).getroot()
            cmd_titles: dict[str, str] = {}
            for elem in f_root.iter():
                tag = elem.tag.split("}")[-1]
                if tag == "Attribute":
                    a_name = elem.attrib.get("name", "")
                    title_el = elem.find(".//{*}Title//{*}content")
                    if a_name and title_el is not None and title_el.text:
                        field_synonyms[a_name] = title_el.text.strip()
                elif tag == "Command":
                    c_name = elem.attrib.get("name", "")
                    title_el = elem.find(".//{*}Title//{*}content")
                    if c_name and title_el is not None and title_el.text:
                        cmd_titles[c_name] = title_el.text.strip()

            for elem in f_root.iter():
                tag = elem.tag.split("}")[-1]
                if tag in tracked_tags:
                    name_attr = elem.attrib.get("name", "")
                    title_el = elem.find(".//{*}Title//{*}content")
                    data_el = elem.find(".//{*}DataPath")
                    cmd_el = elem.find(".//{*}CommandName")
                    title = title_el.text.strip() if title_el is not None and title_el.text else ""
                    dpath = data_el.text.strip() if data_el is not None and data_el.text else ""
                    cmd_name = cmd_el.text.strip() if cmd_el is not None and cmd_el.text else ""

                    if not title and cmd_name:
                        title = cmd_titles.get(cmd_name.split(".")[-1], "")
                    if not title and dpath:
                        title = field_synonyms.get(dpath.split(".")[-1], "")

                    ro_el = elem.find(".//{*}ReadOnly")
                    is_ro = ro_el is not None and ro_el.text and ro_el.text.strip().lower() == "true"
                    ro_mark = " [Только просмотр]" if is_ro else ""

                    if title or dpath or cmd_name:
                        disp_title = f"«{title}»" if title else "«(без заголовка)»"
                        ref = f"Путь: `{dpath}`" if dpath else (f"Команда: `{cmd_name}`" if cmd_name else "")
                        suffix = f"{ref}, Имя: `{name_attr}`" if ref else f"Имя: `{name_attr}`"
                        meta["form_elements"].append(f"{tag}: {disp_title}{ro_mark} ({suffix})")
        except ET.ParseError:
            pass
    meta["form_elements"] = list(dict.fromkeys(meta["form_elements"]))[:60]

    obj_module = obj_dir / "Ext" / "ObjectModule.bsl"
    if obj_module.exists():
        mod_text = clean_bsl(read_text_auto(obj_module))
        for proc_name in ("ОбработкаПроверкиЗаполнения", "ПередЗаписью", "ОбработкаПроведения"):
            m = re.search(
                rf"Процедура\s+{proc_name}\s*\(.*?КонецПроцедуры",
                mod_text,
                re.IGNORECASE | re.DOTALL,
            )
            if m:
                for chk in re.finditer(
                    r"Если\s+([^\n]+).*?(?:Отказ\s*=\s*Истина|СообщитьПользователю\([^;]+Отказ)",
                    m.group(0),
                    re.IGNORECASE | re.DOTALL,
                ):
                    cond = " ".join(chk.group(1).split())
                    meta["validation_checks"].append(f"[{proc_name}] Условие проверки: `{cond}`")

    return meta
