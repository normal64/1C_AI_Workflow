import re
import xml.etree.ElementTree as ET
from pathlib import Path

PROC_START_RE = re.compile(
    r"^\s*(?:&[^\n]+\s+)*(Процедура|Функция)\s+([А-Яа-яA-Za-z0-9_]+)\s*\(",
    re.IGNORECASE,
)
PROC_END_RE = re.compile(r"^\s*Конец(Процедуры|Функции)", re.IGNORECASE)

META_FOLDER_MAP = {
    "ОбщийМодуль": "CommonModules",
    "Документ": "Documents",
    "Справочник": "Catalogs",
    "Обработка": "DataProcessors",
    "Отчет": "Reports",
    "РегистрСведений": "InformationRegisters",
    "РегистрНакопления": "AccumulationRegisters",
    "РегистрБухгалтерии": "AccountingRegisters",
    "РегистрРасчета": "CalculationRegisters",
    "ПланВидовХарактеристик": "ChartsOfCharacteristicTypes",
    "ПланСчетов": "ChartsOfAccounts",
    "ПланВидовРасчета": "ChartsOfCalculationTypes",
    "БизнесПроцесс": "BusinessProcesses",
    "Задача": "Tasks",
    "ПланОбмена": "ExchangePlans",
    "HTTPСервис": "HTTPServices",
    "WebСервис": "WebServices",
    "ПодпискаНаСобытие": "EventSubscriptions",
    "РегламентноеЗадание": "ScheduledJobs",
}

MODULE_FILE_MAP = {
    "Модуль": "Module.bsl",
    "Модуль объекта": "ObjectModule.bsl",
    "Модуль менеджера": "ManagerModule.bsl",
    "Модуль набора записей": "RecordSetModule.bsl",
    "Модуль команды": "CommandModule.bsl",
    "Модуль сеанса": "SessionModule.bsl",
    "Модуль внешнего соединения": "ExternalConnectionModule.bsl",
    "Модуль обычного приложения": "OrdinaryApplicationModule.bsl",
    "Модуль управляемого приложения": "ManagedApplicationModule.bsl",
}

STANDARD_SYNONYMS = {
    "Number": "Номер",
    "Code": "Код",
    "Date": "Дата",
    "Description": "Наименование",
    "Posted": "Проведён",
    "DeletionMark": "Пометка удаления",
    "Owner": "Владелец",
    "Parent": "Родитель",
    "IsFolder": "Это группа",
    "Ref": "Ссылка",
}


def read_text_auto(path: Path) -> str:
    raw = path.read_bytes()
    for enc in ("utf-8-sig", "utf-16", "utf-16-le", "cp1251"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")


def clean_bsl(text: str) -> str:
    return text.replace("\t", "    ")


def parse_diff(diff_path: Path, config_dir: Path = Path("config-dump")) -> dict[str, list[int]]:
    changes: dict[str, list[int]] = {}
    if not diff_path.exists() or diff_path.stat().st_size == 0:
        return changes

    text = read_text_auto(diff_path)
    lines = text.splitlines()

    if any(line.startswith("+++ ") for line in lines):
        return _parse_unified_diff(lines)

    return _parse_1c_report_diff(lines, config_dir)


def _parse_unified_diff(lines: list[str]) -> dict[str, list[int]]:
    changes: dict[str, list[int]] = {}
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

    return {k: sorted(set(v)) for k, v in changes.items() if v}


def _resolve_1c_object_dir(meta_type: str, obj_name: str, config_dir: Path) -> Path | None:
    folder = META_FOLDER_MAP.get(meta_type)
    if not folder:
        return None

    direct = config_dir / folder / obj_name
    if direct.exists():
        return direct

    ext_root = config_dir / "Extensions"
    if ext_root.exists():
        for ext_dir in ext_root.iterdir():
            candidate = ext_dir / folder / obj_name
            if candidate.exists():
                return candidate
    return None


def _parse_1c_report_diff(lines: list[str], config_dir: Path) -> dict[str, list[int]]:
    changes: dict[str, list[int]] = {}
    stack: list[tuple[int, str]] = []
    current_bsl_rel: str | None = None
    ignore_section = False

    obj_node_re = re.compile(r"^(\s*)-\s+(?:\*\*\*|<--|-->|\^)\s*(.+)$")
    module_node_re = re.compile(
        r"^(\s*)-\s+(Модуль(?:\s+[а-яА-Я]+)*)\s+-\s+Различаются значения",
        re.IGNORECASE,
    )
    range_re = re.compile(
        r"^\s*(?:Изменено|Объект присутствует только во второй конфигурации|Объект присутствует только в первой конфигурации):\s*(\d+)\s*-\s*(\d+)",
        re.IGNORECASE,
    )

    for line in lines:
        if not line.strip():
            continue

        m_obj = obj_node_re.match(line)
        if m_obj:
            indent = len(m_obj.group(1))
            label = m_obj.group(2).strip()
            current_bsl_rel = None

            while stack and stack[-1][0] >= indent:
                stack.pop()
            stack.append((indent, label))

            ignore_section = any("Справочная информация" in item[1] for item in stack)
            if ignore_section:
                continue

            if line.lstrip().startswith("- <--") and "." in label:
                parts = label.split(".")
                if len(parts) == 2 and parts[0] in META_FOLDER_MAP:
                    obj_dir = _resolve_1c_object_dir(parts[0], parts[1], config_dir)
                    if obj_dir and obj_dir.exists():
                        for bsl in obj_dir.rglob("*.bsl"):
                            rel = bsl.relative_to(config_dir).as_posix()
                            line_count = len(read_text_auto(bsl).splitlines())
                            if line_count > 0:
                                changes[rel] = list(range(1, line_count + 1))
            continue

        if ignore_section:
            continue

        m_mod = module_node_re.match(line)
        if m_mod and stack:
            mod_title = m_mod.group(2).strip()
            mod_file = MODULE_FILE_MAP.get(mod_title)
            if not mod_file:
                continue

            last_node = stack[-1][1]
            parts = last_node.split(".")
            if len(parts) >= 2 and parts[0] in META_FOLDER_MAP:
                obj_dir = _resolve_1c_object_dir(parts[0], parts[1], config_dir)
                if obj_dir:
                    if len(parts) >= 4 and parts[2] == "Форма":
                        bsl_path = obj_dir / "Forms" / parts[3] / "Ext" / "Form" / mod_file
                    else:
                        bsl_path = obj_dir / "Ext" / mod_file
                    if bsl_path.exists():
                        current_bsl_rel = bsl_path.relative_to(config_dir).as_posix()
                        changes.setdefault(current_bsl_rel, [])
            continue

        if current_bsl_rel:
            m_rng = range_re.match(line)
            if m_rng:
                start_l = int(m_rng.group(1))
                end_l = int(m_rng.group(2))
                changes[current_bsl_rel].extend(range(start_l, end_l + 1))

    return {k: sorted(set(v)) for k, v in changes.items() if v}


def extract_affected_procedures(bsl_path: Path, changed_lines: list[int]) -> list[dict]:
    if not bsl_path.exists():
        return []

    lines = clean_bsl(read_text_auto(bsl_path)).splitlines()
    total_lines = len(lines)
    if not lines:
        return []

    if len(changed_lines) == total_lines and total_lines <= 180:
        code_slice = "\n".join(f"> {i}: {lines[i - 1]}" for i in range(1, total_lines + 1))
        return [{"name": "НовыйМодульЦеликом", "start": 1, "end": total_lines, "code": code_slice}]

    blocks = []
    in_proc = False
    proc_name = ""
    proc_start = 0

    for idx, line in enumerate(lines, start=1):
        m_start = PROC_START_RE.match(line)
        if m_start and not in_proc:
            in_proc = True
            proc_name = m_start.group(2)
            proc_start = idx
            if proc_start > 1 and lines[proc_start - 2].strip().startswith("&"):
                proc_start -= 1
        elif PROC_END_RE.match(line) and in_proc:
            proc_end = idx
            if any(proc_start <= cl <= proc_end for cl in changed_lines):
                actual_end = min(proc_end, proc_start + 350)
                code_slice = "\n".join(
                    f"{'>' if i in changed_lines else ' '} {i}: {lines[i - 1]}"
                    for i in range(proc_start, actual_end + 1)
                )
                if actual_end < proc_end:
                    code_slice += f"\n... (обрезано, всего строк до КонецПроцедуры: {proc_end})"
                blocks.append(
                    {"name": proc_name, "start": proc_start, "end": actual_end, "code": code_slice}
                )
            in_proc = False

    if not blocks and changed_lines:
        s = max(1, min(changed_lines) - 18)
        e = min(total_lines, max(changed_lines) + 18)
        code_slice = "\n".join(
            f"{'>' if i in changed_lines else ' '} {i}: {lines[i - 1]}" for i in range(s, e + 1)
        )
        blocks.append({"name": "МодульВнеПроцедур", "start": s, "end": e, "code": code_slice})

    return blocks


def find_reverse_dependencies(
    procs: list, exclude_file: Path, config_dir: Path, limit: int = 25
) -> list[str]:
    if not procs or not exclude_file.exists():
        return []

    proc_names = [p["name"] if isinstance(p, dict) else str(p) for p in procs]
    source_text = read_text_auto(exclude_file)
    exported_names = []
    for p in proc_names:
        if p in ("МодульВнеПроцедур", "НовыйМодульЦеликом"):
            continue
        if re.search(rf"(Процедура|Функция)\s+{re.escape(p)}\s*\([^)]*\)\s*Экспорт", source_text, re.IGNORECASE):
            exported_names.append(p)

    if not exported_names:
        return []

    rel_parts = exclude_file.relative_to(config_dir).parts
    base_idx = 2 if len(rel_parts) > 2 and rel_parts[0] == "Extensions" else 0
    prefix_re = ""
    if len(rel_parts) > base_idx + 1 and rel_parts[base_idx] == "CommonModules":
        prefix_re = re.escape(rel_parts[base_idx + 1]) + r"\."

    pattern = re.compile(
        rf"(?:{prefix_re}|\b)(" + "|".join(re.escape(p) for p in exported_names) + r")\s*\(",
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

    attr_synonyms: dict[str, str] = dict(STANDARD_SYNONYMS)

    if obj_xml.exists():
        try:
            root = ET.parse(obj_xml).getroot()
            for elem in root.iter():
                tag = elem.tag.split("}")[-1]
                if tag == "Synonym" and not meta["synonym"]:
                    content = elem.find(".//{*}content")
                    if content is not None and content.text:
                        meta["synonym"] = content.text.strip()
                elif tag in ("Attribute", "Dimension", "Resource"):
                    name_el = elem.find(".//{*}Name")
                    syn_el = elem.find(".//{*}Synonym//{*}content")
                    fill_el = elem.find(".//{*}FillChecking")
                    types = [t.text.strip() for t in elem.findall(".//{*}Type") if t.text and t.text.strip()]
                    f_name = name_el.text.strip() if name_el is not None and name_el.text else ""
                    f_syn = syn_el.text.strip() if syn_el is not None and syn_el.text else f_name
                    if f_name:
                        attr_synonyms[f_name] = f_syn
                    if fill_el is not None and fill_el.text == "ShowError":
                        meta["required_fields"].append(
                            f"{f_syn} (`{f_name}`, типы: {', '.join(types)})"
                        )
                elif tag == "RegisterRecords":
                    for item in elem.findall(".//{*}Item"):
                        if item.text and item.text.strip():
                            meta["registers"].append(item.text.strip())
        except ET.ParseError:
            pass

    target_forms = []
    if "Forms" in parts:
        f_idx = parts.index("Forms")
        if len(parts) > f_idx + 1:
            specific_form = obj_dir / "Forms" / parts[f_idx + 1] / "Ext" / "Form.xml"
            if specific_form.exists():
                target_forms.append(specific_form)
    if not target_forms:
        target_forms = list(obj_dir.rglob("Form.xml"))[:3]

    for f_xml in target_forms:
        try:
            for elem in ET.parse(f_xml).getroot().iter():
                tag = elem.tag.split("}")[-1]
                if tag in ("InputField", "CheckBoxField", "Button", "RadioButtonField"):
                    name_attr = elem.attrib.get("name", "")
                    title_el = elem.find(".//{*}Title//{*}content")
                    data_el = elem.find(".//{*}DataPath")
                    title = title_el.text.strip() if title_el is not None and title_el.text else ""
                    dpath = data_el.text.strip() if data_el is not None and data_el.text else ""

                    if not title and dpath:
                        last_seg = dpath.split(".")[-1]
                        title = attr_synonyms.get(last_seg, "")

                    if title or dpath:
                        disp_title = f"«{title}»" if title else "«(без заголовка)»"
                        meta["form_elements"].append(
                            f"{tag}: {disp_title} (Путь: `{dpath}`, Имя: `{name_attr}`)"
                        )
        except ET.ParseError:
            pass
    meta["form_elements"] = list(dict.fromkeys(meta["form_elements"]))[:40]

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
                    r"Если\s+([^\n]+).*?(?:Отказ\s*=\s*Истина|СообщитьПользователю)",
                    m.group(0),
                    re.IGNORECASE | re.DOTALL,
                ):
                    cond = " ".join(chk.group(1).split())
                    meta["validation_checks"].append(f"[{proc_name}] Условие проверки: `{cond}`")

    return meta
