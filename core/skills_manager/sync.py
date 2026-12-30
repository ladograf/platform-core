#!/usr/bin/env python3
"""Offline-first синхронизация модульных навыков Ладограф (platform-core).

Что делает скрипт
-----------------
* Публичные бесплатные навыки (``skills-free``) загружает из официального
  открытого репозитория https://github.com/ladograf/platform-core и
  устанавливает в ``skills/free/``.
* Приватные навыки (``skills-pro`` и ``org-custom``) загружает из официального
  приватного репозитория https://github.com/ladograf/skills-pro по
  индивидуальному токену из ``.env`` и устанавливает в ``skills/pro/`` и
  ``skills/custom/``.
* Работает без Git и сторонних библиотек: скачивает tar.gz-архив по HTTPS и
  безопасно распаковывает только обычные файлы и каталоги.
* Обновляет каждый каталог атомарно: при ошибке ранее установленные навыки
  сохраняются.

Режим offline-first
-------------------
Во время обычной работы продукт не обращается к сети: используются навыки,
уже лежащие в ``skills/``. Синхронизация запускается только явно
(``launcher/update-skills.bat``). При недоступности сети скрипт не удаляет
локальный набор и завершается успешно, продолжая работу с кэшем.

Переменные ``.env`` (реальные значения в репозиторий не коммитить)::

    PLATFORM_SKILLS_PUBLIC_REPO=ladograf/platform-core
    PLATFORM_SKILLS_PUBLIC_REF=main
    PLATFORM_SKILLS_PRIVATE_REPO=ladograf/skills-pro
    PLATFORM_SKILLS_PRIVATE_REF=main
    PLATFORM_SKILLS_TOKEN=

``*_REPO`` принимает ``owner/repo`` (GitHub) либо прямой HTTPS-URL архива
(для приватного репозитория можно указать шаблон с ``{ref}``).
"""

from __future__ import annotations

import argparse
import os
import re
import shutil
import sys
import tarfile
import tempfile
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import Iterable

PROJECT_ROOT = Path(__file__).resolve().parents[2]
SKILLS_DIR = PROJECT_ROOT / "skills"
ENV_FILE = PROJECT_ROOT / ".env"

DEFAULT_PUBLIC_REPO = "ladograf/platform-core"
DEFAULT_PRIVATE_REPO = "ladograf/skills-pro"
DEFAULT_PUBLIC_REF = "main"
DEFAULT_PRIVATE_REF = "main"
DEFAULT_TIMEOUT = 20.0

ENV_PUBLIC_REPO = "PLATFORM_SKILLS_PUBLIC_REPO"
ENV_PUBLIC_REF = "PLATFORM_SKILLS_PUBLIC_REF"
ENV_PRIVATE_REPO = "PLATFORM_SKILLS_PRIVATE_REPO"
ENV_PRIVATE_REF = "PLATFORM_SKILLS_PRIVATE_REF"
ENV_TOKEN = "PLATFORM_SKILLS_TOKEN"

# Соответствие «каталог в архиве → локальный каталог в skills/».
PUBLIC_SOURCES: tuple[tuple[str, str], ...] = (("skills/free", "free"),)
PRIVATE_SOURCES: tuple[tuple[str, str], ...] = (
    ("skills-pro", "pro"),
    ("org-custom", "custom"),
)
LOCAL_NAMESPACES: tuple[tuple[str, str], ...] = (
    ("free", "skills-free"),
    ("pro", "skills-pro"),
    ("custom", "org-custom"),
)
USER_AGENT = "platform-core-skills-sync/0.1"
_ENV_LINE_RE = re.compile(r"^(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.*)$")


class SyncError(RuntimeError):
    """Ошибка конфигурации, архива или установки навыков."""


class NetworkError(RuntimeError):
    """Сеть недоступна; используется локальный кэш навыков."""


@dataclass(frozen=True)
class Settings:
    public_repo: str
    public_ref: str
    private_repo: str
    private_ref: str
    private_token: str = field(default="", repr=False)


# ---------------------------------------------------------------------------
# Настройки и .env
# ---------------------------------------------------------------------------


def parse_dotenv(text: str) -> dict[str, str]:
    """Разбирает простое содержимое ``.env`` без изменения окружения."""
    values: dict[str, str] = {}
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        match = _ENV_LINE_RE.match(line)
        if not match:
            continue
        key = match.group(1)
        raw_value = match.group(2).strip()
        if raw_value[:1] in ('"', "'"):
            quote = raw_value[0]
            closing = raw_value.find(quote, 1)
            value = raw_value[1:] if closing == -1 else raw_value[1:closing]
            if quote == '"':
                value = value.replace('\\"', '"').replace("\\\\", "\\")
        else:
            # Комментарий в конце строки отделяется пробелом: KEY=value # комментарий
            value = re.split(r"\s+#", raw_value, maxsplit=1)[0].strip()
        values[key] = value
    return values


def read_dotenv(path: Path = ENV_FILE) -> dict[str, str]:
    try:
        text = path.read_text(encoding="utf-8-sig")
    except FileNotFoundError:
        return {}
    except OSError as exc:
        raise SyncError(f"Не удалось прочитать {path}: {exc}") from exc
    return parse_dotenv(text)


def read_settings(env_path: Path = ENV_FILE) -> Settings:
    """Читает настройки из окружения процесса и ``.env``.

    Приоритет у переменных окружения процесса; ``.env`` используется как
    локальный файл конфигурации и не перезаписывает уже заданные переменные.
    """
    file_values = read_dotenv(env_path)

    def pick(name: str, default: str = "") -> str:
        env_value = os.environ.get(name)
        if env_value is not None and env_value.strip():
            return env_value.strip()
        return str(file_values.get(name, default)).strip()

    return Settings(
        public_repo=pick(ENV_PUBLIC_REPO, DEFAULT_PUBLIC_REPO) or DEFAULT_PUBLIC_REPO,
        public_ref=pick(ENV_PUBLIC_REF, DEFAULT_PUBLIC_REF) or DEFAULT_PUBLIC_REF,
        private_repo=pick(ENV_PRIVATE_REPO, DEFAULT_PRIVATE_REPO) or DEFAULT_PRIVATE_REPO,
        private_ref=pick(ENV_PRIVATE_REF, DEFAULT_PRIVATE_REF) or DEFAULT_PRIVATE_REF,
        private_token=pick(ENV_TOKEN, ""),
    )


# ---------------------------------------------------------------------------
# Загрузка и безопасная распаковка
# ---------------------------------------------------------------------------


def build_archive_url(repo: str, ref: str) -> str:
    """Строит URL tar.gz-архива для GitHub-репозитория или прямого URL."""
    value = repo.strip()
    if not value:
        raise SyncError("Не указан репозиторий-источник навыков.")

    ref_value = urllib.parse.quote((ref or "main").strip(), safe="/")
    if value.startswith(("https://", "http://")):
        return value.replace("{ref}", ref_value)

    if value.endswith(".git"):
        value = value[:-4]
    parts = value.split("/")
    if len(parts) != 2 or not all(parts):
        raise SyncError(
            "Репозиторий должен быть указан как owner/repo или как полный URL архива."
        )
    owner, name = parts
    return (
        f"https://github.com/{urllib.parse.quote(owner, safe='')}/"
        f"{urllib.parse.quote(name, safe='')}/archive/{ref_value}.tar.gz"
    )


def _display_url(url: str) -> str:
    """Скрывает query и userinfo, чтобы токены не попадали в логи."""
    parts = urllib.parse.urlsplit(url)
    host = parts.hostname or ""
    try:
        port = parts.port
    except ValueError:
        port = None
    if port:
        host = f"{host}:{port}"
    return urllib.parse.urlunsplit((parts.scheme, host, parts.path, "", ""))


def download_archive(
    url: str,
    destination: Path,
    *,
    token: str | None = None,
    timeout: float = DEFAULT_TIMEOUT,
) -> None:
    if not url.lower().startswith(("https://", "http://")):
        raise SyncError("Поддерживаются только http(s)-источники архивов.")
    parsed = urllib.parse.urlsplit(url)
    if token and parsed.scheme == "http":
        if (parsed.hostname or "").lower() not in {"localhost", "127.0.0.1", "::1"}:
            raise SyncError("Отказ отправлять токен по незащищённому HTTP.")

    headers = {
        "User-Agent": USER_AGENT,
        "Accept": "application/gzip, application/octet-stream, */*",
    }
    if token:
        headers["Authorization"] = f"Bearer {token}"
    request = urllib.request.Request(url, headers=headers)

    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            with destination.open("wb") as output:
                shutil.copyfileobj(response, output)
    except urllib.error.HTTPError as exc:
        if exc.code in (401, 403):
            reason = "проверьте токен и права доступа"
        elif exc.code == 404:
            reason = "репозиторий, ветка или архив не найдены"
        else:
            reason = "ошибка HTTP"
        raise SyncError(
            f"Не удалось скачать архив (HTTP {exc.code}: {reason})."
        ) from exc
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise NetworkError(f"Сетевой ресурс недоступен: {exc}") from exc

    if destination.stat().st_size == 0:
        raise SyncError("Скачан пустой архив.")


def safe_extract_tar(archive: Path, destination: Path) -> None:
    """Распаковывает только обычные файлы/каталоги и блокирует path traversal."""
    destination.mkdir(parents=True, exist_ok=True)
    root = destination.resolve()
    try:
        with tarfile.open(archive, mode="r:*") as tar:
            for member in tar.getmembers():
                # Символические и жёсткие ссылки, устройства и FIFO не распаковываем.
                if not (member.isdir() or member.isfile()):
                    continue

                pure = PurePosixPath(member.name.replace("\\", "/"))
                if pure.is_absolute() or ".." in pure.parts:
                    raise SyncError(f"Небезопасный путь в архиве: {member.name!r}")

                target = (root / Path(*pure.parts)).resolve()
                try:
                    target.relative_to(root)
                except ValueError as exc:
                    raise SyncError(
                        f"Путь архива выходит за пределы каталога распаковки: {member.name!r}"
                    ) from exc

                if member.isdir():
                    target.mkdir(parents=True, exist_ok=True)
                    continue

                source = tar.extractfile(member)
                if source is None:
                    continue
                target.parent.mkdir(parents=True, exist_ok=True)
                with source, target.open("wb") as output:
                    shutil.copyfileobj(source, output)
    except SyncError:
        raise
    except (tarfile.TarError, OSError) as exc:
        raise SyncError(f"Повреждённый или неподдерживаемый архив: {exc}") from exc


def locate_archive_root(extracted: Path) -> Path:
    """Находит корень архива (GitHub добавляет один верхний каталог)."""
    entries = list(extracted.iterdir())
    directories = [item for item in entries if item.is_dir()]
    files = [item for item in entries if item.is_file()]
    if len(directories) == 1 and not files:
        return directories[0]
    return extracted


# ---------------------------------------------------------------------------
# Локальные навыки и атомарная установка
# ---------------------------------------------------------------------------


def find_skills(category_dir: Path) -> list[str]:
    """Возвращает имена навыков (подпапок с ``SKILL.md``) в каталоге."""
    if not category_dir.is_dir():
        return []
    return [
        child.name
        for child in sorted(category_dir.iterdir(), key=lambda item: item.name.lower())
        if child.is_dir()
        and not child.name.startswith(".")
        and (child / "SKILL.md").is_file()
    ]


def _validate_source_category(source_dir: Path, label: str) -> list[str]:
    if not source_dir.is_dir():
        raise SyncError(f"В архиве нет каталога {label}/.")

    names: list[str] = []
    for child in sorted(source_dir.iterdir(), key=lambda item: item.name.lower()):
        if not child.is_dir() or child.name.startswith("."):
            continue
        if not (child / "SKILL.md").is_file():
            raise SyncError(f"Навык {label}/{child.name} не содержит SKILL.md.")
        names.append(child.name)

    return names


def _remove_path(path: Path) -> None:
    if path.is_dir() and not path.is_symlink():
        shutil.rmtree(path)
    elif path.exists() or path.is_symlink():
        path.unlink()


def recover_interrupted_installs(skills_dir: Path) -> None:
    """Убирает временные каталоги и восстанавливает backup после сбоя."""
    staging = skills_dir / ".staging"
    backup_root = skills_dir / ".backup"

    if staging.is_dir():
        shutil.rmtree(staging, ignore_errors=True)

    if backup_root.is_dir():
        for backup in list(backup_root.iterdir()):
            target = skills_dir / backup.name
            if not target.exists():
                try:
                    os.replace(backup, target)
                except OSError:
                    # Оставим backup до следующего запуска; не рискуем данными.
                    continue
            else:
                _remove_path(backup)


def cleanup_transient_dirs(skills_dir: Path) -> None:
    for name in (".staging", ".backup"):
        path = skills_dir / name
        if path.is_dir():
            try:
                path.rmdir()
            except OSError:
                pass


def install_category(source_dir: Path, target_dir: Path) -> list[str]:
    """Атомарно заменяет ``target_dir`` содержимым ``source_dir``."""
    skills_dir = target_dir.parent
    staging_root = skills_dir / ".staging"
    backup_root = skills_dir / ".backup"
    stage = staging_root / target_dir.name
    backup = backup_root / target_dir.name

    staging_root.mkdir(parents=True, exist_ok=True)
    backup_root.mkdir(parents=True, exist_ok=True)
    if stage.exists():
        _remove_path(stage)
    if backup.exists():
        if target_dir.exists():
            _remove_path(backup)
        else:
            os.replace(backup, target_dir)

    try:
        shutil.copytree(source_dir, stage, copy_function=shutil.copy2)
        installed = _validate_source_category(stage, target_dir.name)
        if not installed:
            raise SyncError(f"В каталоге {target_dir.name}/ нет навыков для установки.")

        had_target = target_dir.exists()
        if had_target:
            os.replace(target_dir, backup)
        try:
            os.replace(stage, target_dir)
        except OSError:
            if target_dir.exists():
                _remove_path(target_dir)
            if had_target and backup.exists():
                os.replace(backup, target_dir)
            raise

        # .gitkeep для pro/custom отслеживается Git и должен сохраняться.
        if target_dir.name in {"pro", "custom"}:
            (target_dir / ".gitkeep").touch(exist_ok=True)
        if backup.exists():
            _remove_path(backup)
        return installed
    finally:
        cleanup_transient_dirs(skills_dir)


def _sync_from_repo(
    *,
    repo: str,
    ref: str,
    token: str | None,
    source_map: Iterable[tuple[str, str]],
    require_all: bool,
    timeout: float,
    skills_dir: Path,
    label: str,
) -> list[str]:
    url = build_archive_url(repo, ref)
    with tempfile.TemporaryDirectory(prefix="platform-core-skills-") as temp:
        temp_path = Path(temp)
        archive = temp_path / "skills.tar.gz"
        extracted = temp_path / "extracted"

        print(f"[{label}] Загрузка: {_display_url(url)}")
        download_archive(url, archive, token=token, timeout=timeout)
        safe_extract_tar(archive, extracted)
        root = locate_archive_root(extracted)

        installed: list[str] = []
        found_category = False
        for source_rel, local_name in source_map:
            source_dir = root / source_rel
            if not source_dir.is_dir():
                if require_all:
                    raise SyncError(f"В архиве нет обязательного каталога {source_rel}/.")
                continue
            names = _validate_source_category(source_dir, source_rel)
            if not names:
                if require_all:
                    raise SyncError(
                        f"В каталоге {source_rel}/ нет ни одного навыка с SKILL.md."
                    )
                print(f"[{label}] Каталог {source_rel}/ не содержит навыков — пропущено.")
                continue
            found_category = True
            install_category(source_dir, skills_dir / local_name)
            installed.extend(names)
            print(f"[{label}] Обновлён {local_name}: {', '.join(names)}")

        if require_all and not found_category:
            raise SyncError(f"В архиве не найдено каталогов для {label}.")
        return installed


def sync_public(
    settings: Settings,
    *,
    timeout: float = DEFAULT_TIMEOUT,
    skills_dir: Path = SKILLS_DIR,
) -> list[str]:
    """Синхронизирует публичные бесплатные навыки (без токена)."""
    return _sync_from_repo(
        repo=settings.public_repo,
        ref=settings.public_ref,
        token=None,
        source_map=PUBLIC_SOURCES,
        require_all=True,
        timeout=timeout,
        skills_dir=skills_dir,
        label="skills-free",
    )


def sync_private(
    settings: Settings,
    *,
    timeout: float = DEFAULT_TIMEOUT,
    skills_dir: Path = SKILLS_DIR,
) -> list[str]:
    """Синхронизирует skills-pro и org-custom по индивидуальному токену."""
    if not settings.private_repo:
        return []
    if not settings.private_token:
        raise SyncError("Не задан токен приватного репозитория в .env.")
    return _sync_from_repo(
        repo=settings.private_repo,
        ref=settings.private_ref,
        token=settings.private_token,
        source_map=PRIVATE_SOURCES,
        require_all=False,
        timeout=timeout,
        skills_dir=skills_dir,
        label="skills-pro/org-custom",
    )


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def print_local_skills(skills_dir: Path = SKILLS_DIR) -> None:
    total = 0
    print("Локальный набор навыков:")
    for local_name, label in LOCAL_NAMESPACES:
        names = find_skills(skills_dir / local_name)
        total += len(names)
        print(f"  {label:<12}: {', '.join(names) if names else '—'}")
    print(f"  Всего       : {total}")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Offline-first обновление навыков Ладограф (platform-core). "
            "Без флага --offline скрипт явно обращается к сети; "
            "при недоступности сети уже установленные навыки сохраняются."
        )
    )
    parser.add_argument(
        "--offline",
        action="store_true",
        help="не обращаться к сети и только показать локально установленные навыки",
    )
    parser.add_argument(
        "--scope",
        choices=("all", "public", "private"),
        default="all",
        help="что обновлять: public (skills-free), private (skills-pro/org-custom) или all",
    )
    parser.add_argument(
        "--timeout",
        type=float,
        default=DEFAULT_TIMEOUT,
        help=f"таймаут сетевых операций в секундах (по умолчанию {DEFAULT_TIMEOUT:g})",
    )
    parser.add_argument(
        "--env-file",
        type=Path,
        default=ENV_FILE,
        help="путь к .env (по умолчанию — .env в корне проекта)",
    )
    return parser


def _configure_stdio() -> None:
    """Не падать на символах, которых нет в кодовой странице консоли."""
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if callable(reconfigure):
            try:
                reconfigure(errors="replace")
            except (OSError, ValueError):
                pass


def main(argv: list[str] | None = None) -> int:
    _configure_stdio()
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.timeout <= 0:
        parser.error("--timeout должен быть больше нуля.")

    skills_dir = SKILLS_DIR
    if not args.env_file.is_absolute():
        env_path = PROJECT_ROOT / args.env_file
    else:
        env_path = args.env_file

    recover_interrupted_installs(skills_dir)

    try:
        if args.offline:
            print(
                "Офлайн-режим: сетевые запросы не выполняются, "
                "используются уже установленные навыки."
            )
            print_local_skills(skills_dir)
            return 0

        try:
            settings = read_settings(env_path)
        except SyncError as exc:
            print(f"Ошибка настроек: {exc}", file=sys.stderr)
            return 1

        failures = 0
        network_down = False

        if args.scope in ("all", "public"):
            try:
                sync_public(settings, timeout=args.timeout, skills_dir=skills_dir)
            except NetworkError as exc:
                network_down = True
                print(
                    f"[skills-free] Сеть недоступна — оставляем текущие навыки. {exc}",
                    file=sys.stderr,
                )
            except SyncError as exc:
                failures += 1
                print(f"[skills-free] Ошибка синхронизации: {exc}", file=sys.stderr)

        if args.scope in ("all", "private"):
            if network_down:
                print(
                    "[skills-pro/org-custom] Пропущено: нет сети.",
                    file=sys.stderr,
                )
            elif not settings.private_repo:
                print(
                    "[skills-pro/org-custom] Приватный репозиторий не настроен "
                    f"({ENV_PRIVATE_REPO}) — пропущено."
                )
            elif not settings.private_token:
                print(
                    "[skills-pro/org-custom] Не задан "
                    f"{ENV_TOKEN} в .env — приватные навыки пропущены."
                )
            else:
                try:
                    installed = sync_private(
                        settings, timeout=args.timeout, skills_dir=skills_dir
                    )
                    if not installed:
                        print(
                            "[skills-pro/org-custom] В приватном архиве нет навыков в "
                            "каталогах skills-pro/ или org-custom/ — пропущено."
                        )
                except NetworkError as exc:
                    print(
                        "[skills-pro/org-custom] Сеть недоступна — оставляем текущие "
                        f"навыки. {exc}",
                        file=sys.stderr,
                    )
                except SyncError as exc:
                    failures += 1
                    print(
                        f"[skills-pro/org-custom] Ошибка синхронизации: {exc}",
                        file=sys.stderr,
                    )

        print()
        print_local_skills(skills_dir)
        if failures:
            print(
                f"\nСинхронизация завершена с ошибками: {failures}. "
                "Ранее установленные навыки сохранены.",
                file=sys.stderr,
            )
            return 1
        return 0
    finally:
        cleanup_transient_dirs(skills_dir)


if __name__ == "__main__":
    raise SystemExit(main())
