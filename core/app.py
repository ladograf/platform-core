#!/usr/bin/env python3
"""Минимальная точка входа стартового каркаса platform-core.

В этом каркасе ``launcher/start.bat`` запускает данный модуль через встроенный
``runtime/python/python.exe``. Модуль проверяет готовность портативного
окружения, базовых библиотек, локальных навыков и шаблона провайдеров.
Прикладной интерфейс и агентский слой подключаются сюда на следующих этапах.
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
        + ("найден" if status["providers_json_exists"] else "не создан (скопируйте шаблон)")
    )
    print(
        "  .env                        : "
        + ("найден" if status["env_file_exists"] else "не создан (нужен для приватных навыков и ключей)")
    )
    print(
        "  config/secrets.json         : "
        + ("найден" if status["secrets_json_exists"] else "не создан")
    )
    print()

    if status["ready"]:
        print("Статус: каркас готов к работе.")
        print("Дальше: настройте config/providers.json и .env, затем подключайте навыки и LLM-адаптеры.")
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


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if callable(reconfigure):
            try:
                reconfigure(errors="replace")
            except (OSError, ValueError):
                pass

    parser = argparse.ArgumentParser(
        description="Проверка готовности стартового каркаса platform-core."
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="вывести результат проверки в формате JSON",
    )
    args = parser.parse_args(argv)

    status = collect_status()
    if args.json:
        print(json.dumps(status, ensure_ascii=False, indent=2))
    else:
        _print_human(status)
    return 0 if status["ready"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
