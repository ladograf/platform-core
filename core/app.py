#!/usr/bin/env python3
"""Точка входа platform-core: проверка окружения и демонстрационный прогон.

``launcher/start.bat`` запускает модуль через встроенный
``runtime/python/python.exe``. Без аргументов выводится проверка готовности
каркаса. Команда ``demo-run`` выполняет сквозной PII-безопасный прогон на
демонстрационном ``.docx`` (по умолчанию в локальном режиме ``mock``).
"""

from __future__ import annotations

import argparse
import importlib.metadata
import json
import platform
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

DISTRIBUTIONS: tuple[str, ...] = (
    "python-docx",
    "openpyxl",
    "pypdf",
    "python-pptx",
    "requests",
    "pydantic",
)
SKILL_NAMESPACES: tuple[tuple[str, str], ...] = (
    ("free", "skills-free"),
    ("pro", "skills-pro"),
    ("custom", "org-custom"),
)

DEMO_SKILL = "docx-template-checker"
DEMO_PROVIDER = "mock"
DEMO_USER_TEXT = (
    "Проверь оформление приложенного документа по базовому чек-листу навыка "
    "и перечисли замечания. Верни краткий отчёт."
)
DEMO_DOCX_PARAGRAPHS: tuple[str, ...] = (
    "Прошу согласовать проект договора с ООО «Ромашка».",
    "Контактное лицо: Иванов Иван Иванович, телефон +7 (999) 123-45-67, "
    "email: ivanov@example.ru.",
    "ИНН 7700000000, СНИЛС 123-456-789 00, паспорт: 45 08 № 123456, "
    "код подразделения 770-001.",
)
DEMO_TABLE: tuple[tuple[str, str], ...] = (
    ("Реквизит", "Значение"),
    ("Ответственный", "Петрова Анна Сергеевна, +7 (999) 765-43-21"),
)
# Фиктивные значения для самопроверки демонстрационного прогона.
DEMO_SENSITIVE_VALUES: tuple[str, ...] = (
    "Иванов Иван Иванович",
    "Петрова Анна Сергеевна",
    "+7 (999) 123-45-67",
    "+7 (999) 765-43-21",
    "ivanov@example.ru",
    "7700000000",
    "123-456-789 00",
    "45 08 № 123456",
    "770-001",
)


def _distribution_version(name: str) -> str | None:
    try:
        return importlib.metadata.version(name)
    except importlib.metadata.PackageNotFoundError:
        return None


def _skills_in(directory: Path) -> list[str]:
    if not directory.is_dir():
        return []
    return [
        child.name
        for child in sorted(directory.iterdir(), key=lambda item: item.name.lower())
        if child.is_dir()
        and not child.name.startswith(".")
        and (child / "SKILL.md").is_file()
    ]


def collect_status() -> dict[str, Any]:
    executable = Path(sys.executable).resolve()
    expected = (ROOT / "runtime" / "python" / "python.exe").resolve()

    packages = {name: _distribution_version(name) for name in DISTRIBUTIONS}
    missing_packages = [name for name, version in packages.items() if version is None]
    skills = {
        label: _skills_in(ROOT / "skills" / local_name)
        for local_name, label in SKILL_NAMESPACES
    }

    example_path = ROOT / "config" / "providers.example.json"
    providers_example_ok = False
    providers: list[str] = []
    if example_path.is_file():
        try:
            data = json.loads(example_path.read_text(encoding="utf-8"))
            providers = sorted(data.get("providers", {}).keys())
            providers_example_ok = bool(providers)
        except (OSError, json.JSONDecodeError, AttributeError):
            providers_example_ok = False

    embedded_runtime = executable == expected
    ready = embedded_runtime and not missing_packages and providers_example_ok

    return {
        "ready": ready,
        "python_version": platform.python_version(),
        "architecture": platform.machine(),
        "executable": str(executable),
        "expected_executable": str(expected),
        "embedded_runtime": embedded_runtime,
        "packages": packages,
        "missing_packages": missing_packages,
        "skills": skills,
        "providers_example_ok": providers_example_ok,
        "providers": providers,
        "providers_json_exists": (ROOT / "config" / "providers.json").is_file(),
        "env_file_exists": (ROOT / ".env").is_file(),
        "secrets_json_exists": (ROOT / "config" / "secrets.json").is_file(),
        "opencode_json_exists": (ROOT / "opencode.json").is_file(),
    }


def _print_human(status: dict[str, Any]) -> None:
    print("platform-core - проверка готовности стартового каркаса")
    print("=" * 58)
    print(f"Python: {status['python_version']} ({status['architecture']})")
    print(f"Интерпретатор: {status['executable']}")
    embedded_label = "да" if status["embedded_runtime"] else "НЕТ (нужен запуск через launcher\\start.bat)"
    print(f"Встроенное окружение runtime/python: {embedded_label}")
    print()

    print("Базовые библиотеки:")
    for name, version in status["packages"].items():
        mark = "OK" if version else "НЕ УСТАНОВЛЕНА"
        print(f"  [{mark:<13}] {name}" + (f" {version}" if version else ""))
    print()

    print("Локальные навыки:")
    for label, names in status["skills"].items():
        print(f"  {label:<12}: {', '.join(names) if names else '-'}")
    print()

    print("Конфигурация:")
    example_label = "OK" if status["providers_example_ok"] else "ОШИБКА"
    providers = ", ".join(status["providers"]) if status["providers"] else "-"
    print(f"  config/providers.example.json: {example_label} ({providers})")
    print(
        "  config/providers.json       : "
        + ("найден" if status["providers_json_exists"] else "не создан (используется шаблон)")
    )
    print(
        "  .env                        : "
        + ("найден" if status["env_file_exists"] else "не создан (нужен для ключей и приватных навыков)")
    )
    print(
        "  config/secrets.json         : "
        + ("найден" if status["secrets_json_exists"] else "не создан")
    )
    print(
        "  opencode.json               : "
        + ("найден" if status["opencode_json_exists"] else "не создан")
    )
    print()

    if status["ready"]:
        print("Статус: каркас готов к работе.")
        print(
            "Демо-прогон: .\\runtime\\python\\python.exe -m core.app demo-run "
            "--skill docx-template-checker --provider mock"
        )
        return

    print("Статус: требуется настройка или пересборка окружения.")
    if not status["embedded_runtime"]:
        print("  - запуск выполнен не через встроенный runtime/python/python.exe")
    if status["missing_packages"]:
        print("  - не установлены библиотеки: " + ", ".join(status["missing_packages"]))
    if not status["providers_example_ok"]:
        print("  - config/providers.example.json отсутствует или содержит ошибку JSON")
    print()
    print(
        "Пересборка runtime: powershell -NoProfile -ExecutionPolicy Bypass "
        "-File .\\scripts\\build-portable-win.ps1 -Force"
    )


# ---------------------------------------------------------------------------
# Демонстрационный сквозной прогон
# ---------------------------------------------------------------------------


def create_demo_docx(path: Path) -> None:
    """Создаёт демонстрационный .docx с фиктивными ПДн."""
    try:
        from docx import Document
    except ImportError as exc:  # pragma: no cover - зависит от окружения
        raise RuntimeError(
            "Не установлен python-docx. Пересоберите окружение: "
            "scripts/build-portable-win.ps1 -Force"
        ) from exc

    document = Document()
    document.add_heading("Служебная записка (демонстрационный документ)", level=1)
    for paragraph in DEMO_DOCX_PARAGRAPHS:
        document.add_paragraph(paragraph)

    table = document.add_table(rows=len(DEMO_TABLE), cols=2)
    for row_index, (left, right) in enumerate(DEMO_TABLE):
        table.cell(row_index, 0).text = left
        table.cell(row_index, 1).text = right

    path.parent.mkdir(parents=True, exist_ok=True)
    document.save(str(path))


def run_demo(
    *,
    skill: str = DEMO_SKILL,
    provider: str = DEMO_PROVIDER,
    model: str | None = None,
    output_dir: str | Path | None = None,
    config_path: str | Path | None = None,
) -> int:
    """Выполняет сквозной прогон на демонстрационном .docx и сохраняет результат."""
    from core.pipeline.secure_runner import run_secure_task

    if output_dir is None:
        output = ROOT / "workspace" / "demo-run"
    else:
        candidate = Path(output_dir)
        output = candidate if candidate.is_absolute() else ROOT / candidate
    output.mkdir(parents=True, exist_ok=True)

    input_docx = output / "demo-input.docx"
    create_demo_docx(input_docx)

    result = run_secure_task(
        skill=skill,
        user_text=DEMO_USER_TEXT,
        document_path=input_docx,
        provider=provider,
        model=model,
        config_path=config_path,
        workspace_dir=ROOT / "workspace",
    )

    # Самопроверка: в обезличенном контексте и ответе нет фиктивных ПДн.
    leaked = [
        value
        for value in DEMO_SENSITIVE_VALUES
        if value in result.masked_context or value in result.masked_response
    ]
    if leaked:
        raise RuntimeError(
            "Самопроверка не пройдена: в обезличенном контексте или ответе "
            "обнаружены незамаскированные демонстрационные ПДн."
        )

    # В mock-режиме ответ повторяет обезличенный контекст, поэтому после
    # восстановления все исходные значения обязаны присутствовать.
    missing_restored: list[str] = []
    if result.mocked:
        missing_restored = [
            value
            for value in DEMO_SENSITIVE_VALUES
            if value not in result.restored_response
        ]
        if missing_restored:
            raise RuntimeError(
                "Самопроверка не пройдена: после восстановления найдены не все ПДн."
            )

    restored_path = output / "restored-response.txt"
    restored_path.write_text(result.restored_response, encoding="utf-8")

    categories = ", ".join(
        f"{name}={count}" for name, count in sorted(result.masked_by_category.items())
    )
    print("platform-core: демонстрационный PII-безопасный прогон")
    print("=" * 58)
    print(f"Навык            : {result.skill} ({result.skill_namespace})")
    print(f"Провайдер        : {result.provider}" + (" (mock, без сети)" if result.mocked else ""))
    print(f"Модель           : {result.model}")
    print(f"Входной документ : {input_docx}")
    print(f"Замаскировано ПДн: {result.masked_entities} ({categories or 'нет'})")
    print(f"Восстановлено    : {result.restored_replacements} вхождений маркеров")
    print("Проверка ПДн     : в обезличенном запросе/ответе ПДн нет; восстановление выполнено")
    print(f"Журнал аудита    : {result.audit_path}")
    print(f"Итоговый файл    : {restored_path}")
    print("Статус           : ok")
    return 0


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="platform-core: проверка окружения и безопасный демо-прогон."
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="вывести результат проверки готовности в формате JSON",
    )
    subparsers = parser.add_subparsers(dest="command")

    demo = subparsers.add_parser(
        "demo-run",
        help="сквозной прогон на демонстрационном .docx (по умолчанию mock)",
    )
    demo.add_argument("--skill", default=DEMO_SKILL, help="имя навыка из skills/")
    demo.add_argument("--provider", default=DEMO_PROVIDER, help="провайдер LLM или mock")
    demo.add_argument("--model", default=None, help="переопределить модель провайдера")
    demo.add_argument(
        "--config",
        default=None,
        help="путь к providers.json (по умолчанию config/providers.json или шаблон)",
    )
    demo.add_argument(
        "--output-dir",
        default=None,
        help="каталог для demo-input.docx и restored-response.txt (по умолчанию workspace/demo-run)",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if callable(reconfigure):
            try:
                reconfigure(errors="replace")
            except (OSError, ValueError):
                pass

    parser = build_parser()
    args = parser.parse_args(argv)

    if args.command == "demo-run":
        try:
            return run_demo(
                skill=args.skill,
                provider=args.provider,
                model=args.model,
                output_dir=args.output_dir,
                config_path=args.config,
            )
        except Exception as exc:
            print(f"Ошибка demo-run: {exc}", file=sys.stderr)
            return 1

    status = collect_status()
    if args.json:
        print(json.dumps(status, ensure_ascii=False, indent=2))
    else:
        _print_human(status)
    return 0 if status["ready"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
