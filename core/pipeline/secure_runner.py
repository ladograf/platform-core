#!/usr/bin/env python3
"""Сквозной PII-безопасный пайплайн обработки документов.

Порядок выполнения задачи:

1. Загружаются инструкции выбранного навыка из ``skills/custom``,
   ``skills/pro`` или ``skills/free`` (приоритет: custom → pro → free).
2. Входной текст пользователя и извлечённый текст документа объединяются в
   один контекст и обезличиваются локально через :class:`PiiMasker`. Карта
   замен «маркер → исходное значение» остаётся только в оперативной памяти
   на время выполнения функции и никогда не записывается на диск.
3. В LLM отправляется строго обезличенный контекст вместе с инструкциями
   навыка.
4. Маркеры в ответе модели заменяются исходными значениями локально.
5. В ``workspace/audit.log`` добавляется строка аудита, содержащая только
   дату/время, имя навыка, провайдера, количество замаскированных сущностей
   и статус. Текст документа, ПДн и карта замен в журнал не попадают.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping

from core.llm.client import LLMClient
from core.sanitizer.pii_masker import PiiMasker

__all__ = [
    "DocumentReadError",
    "LoadedSkill",
    "PipelineError",
    "SecureRunResult",
    "SkillNotFoundError",
    "append_audit_record",
    "load_skill",
    "read_document_text",
    "run_secure_task",
]

PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_SKILLS_DIR = PROJECT_ROOT / "skills"
DEFAULT_WORKSPACE_DIR = PROJECT_ROOT / "workspace"
DEFAULT_AUDIT_PATH = DEFAULT_WORKSPACE_DIR / "audit.log"

# Приоритет при совпадении имён: корпоративный навык перекрывает платный,
# платный — бесплатный.
SKILL_NAMESPACES: tuple[str, ...] = ("custom", "pro", "free")
_SKILL_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")

_SERVICE_RULES = (
    "СЛУЖЕБНАЯ ИНСТРУКЦИЯ PLATFORM-CORE:\n"
    "Текст пользователя и документа ниже уже обезличен локально. "
    "Маркеры вида [[PII_...]] — это защищённые заполнители персональных данных. "
    "Не изменяй, не удаляй, не сокращай, не переводи и не переставляй их; "
    "используй каждый маркер дословно в ответе там, где нужно сослаться на "
    "соответствующие данные. Не пытайся угадать скрытые значения."
)


class PipelineError(RuntimeError):
    """Базовая ошибка безопасного пайплайна."""


class SkillNotFoundError(PipelineError):
    """Навык не найден или его имя некорректно."""


class DocumentReadError(PipelineError):
    """Не удалось прочитать содержимое документа."""


@dataclass(frozen=True)
class LoadedSkill:
    """Загруженный навык."""

    name: str
    namespace: str
    path: Path
    instructions: str


@dataclass(frozen=True)
class SecureRunResult:
    """Результат выполнения задачи.

    ``masked_context`` и ``masked_response`` не содержат ПДн и пригодны для
    диагностики. ``restored_response`` содержит восстановленные ПДн и должен
    оставаться локально. Карта замен в результат намеренно не включается.
    """

    skill: str
    skill_namespace: str
    provider: str
    model: str
    status: str
    masked_entities: int
    masked_by_category: dict[str, int]
    restored_replacements: int
    masked_context: str
    masked_response: str
    restored_response: str
    mocked: bool
    audit_path: Path


# ---------------------------------------------------------------------------
# Загрузка навыка и документа
# ---------------------------------------------------------------------------


def _strip_frontmatter(text: str) -> str:
    """Удаляет YAML frontmatter из SKILL.md, оставляя тело инструкции."""
    lines = text.splitlines()
    if lines and lines[0].strip() == "---":
        for index in range(1, len(lines)):
            if lines[index].strip() in {"---", "..."}:
                return "\n".join(lines[index + 1 :]).strip()
    return text.strip()


def load_skill(
    skill_name: str,
    skills_dir: str | Path | None = None,
) -> LoadedSkill:
    """Загружает инструкции навыка из skills/custom, skills/pro или skills/free."""
    if not isinstance(skill_name, str) or not _SKILL_NAME_RE.fullmatch(skill_name):
        raise SkillNotFoundError(
            f"Некорректное имя навыка: {skill_name!r}. "
            "Допустимы буквы, цифры, точка, дефис и подчёркивание."
        )

    root = Path(skills_dir) if skills_dir is not None else DEFAULT_SKILLS_DIR
    searched: list[str] = []
    for namespace in SKILL_NAMESPACES:
        namespace_dir = (root / namespace).resolve()
        candidate = (namespace_dir / skill_name).resolve()
        try:
            candidate.relative_to(namespace_dir)
        except ValueError:
            continue
        skill_file = candidate / "SKILL.md"
        searched.append(f"{namespace}/{skill_name}")
        if not skill_file.is_file():
            continue
        try:
            raw = skill_file.read_text(encoding="utf-8-sig")
        except OSError as exc:
            raise PipelineError(f"Не удалось прочитать {skill_file}: {exc}") from exc
        instructions = _strip_frontmatter(raw)
        if not instructions:
            raise PipelineError(f"Файл {skill_file} не содержит инструкций навыка.")
        return LoadedSkill(
            name=skill_name,
            namespace=namespace,
            path=candidate,
            instructions=instructions,
        )

    raise SkillNotFoundError(
        f"Навык {skill_name!r} не найден в skills/custom, skills/pro или skills/free. "
        f"Проверены пути: {', '.join(searched)}."
    )


def _table_to_text(table: Any) -> str:
    lines: list[str] = []
    for row in table.rows:
        cells: list[str] = []
        for cell in row.cells:
            parts = [p.text.strip() for p in cell.paragraphs if p.text.strip()]
            for nested in cell.tables:
                nested_text = _table_to_text(nested)
                if nested_text:
                    parts.append(nested_text)
            if parts:
                cells.append(" ".join(parts))
        if cells:
            lines.append(" | ".join(cells))
    return "\n".join(lines)


def _read_docx(path: Path) -> str:
    try:
        from docx import Document
    except ImportError as exc:  # pragma: no cover - зависит от окружения
        raise DocumentReadError(
            "Для чтения .docx не установлен python-docx. "
            "Пересоберите окружение: scripts/build-portable-win.ps1 -Force."
        ) from exc

    try:
        document = Document(str(path))
    except Exception as exc:
        raise DocumentReadError(
            f"Не удалось открыть документ {path.name}: {type(exc).__name__}."
        ) from exc

    parts: list[str] = []

    def add_text(text: str) -> None:
        cleaned = text.strip()
        if cleaned:
            parts.append(cleaned)

    for paragraph in document.paragraphs:
        add_text(paragraph.text)
    for table in document.tables:
        add_text(_table_to_text(table))

    for section in document.sections:
        containers = (
            section.header,
            section.footer,
            section.first_page_header,
            section.first_page_footer,
            section.even_page_header,
            section.even_page_footer,
        )
        for container in containers:
            for paragraph in container.paragraphs:
                add_text(paragraph.text)
            for table in container.tables:
                add_text(_table_to_text(table))

    return "\n".join(parts)


def read_document_text(document_path: str | Path) -> str:
    """Извлекает текст из .docx или текстового файла для локального маскирования."""
    path = Path(document_path)
    if not path.is_file():
        raise DocumentReadError(f"Файл документа не найден: {path}")

    suffix = path.suffix.lower()
    if suffix == ".docx":
        return _read_docx(path)
    if suffix in {".txt", ".md", ".markdown", ".csv"}:
        try:
            return path.read_text(encoding="utf-8-sig")
        except UnicodeDecodeError:
            try:
                return path.read_text(encoding="cp1251")
            except (OSError, UnicodeDecodeError) as exc:
                raise DocumentReadError(
                    f"Не удалось определить кодировку текстового файла {path.name}."
                ) from exc
        except OSError as exc:
            raise DocumentReadError(f"Не удалось прочитать {path.name}: {exc}") from exc

    raise DocumentReadError(
        f"Неподдерживаемый формат {suffix or 'без расширения'}. "
        "Поддерживаются .docx, .txt, .md и .csv."
    )


# ---------------------------------------------------------------------------
# Аудит
# ---------------------------------------------------------------------------


def append_audit_record(
    audit_path: str | Path,
    *,
    skill: str,
    provider: str,
    masked_entities: int,
    status: str,
) -> None:
    """Добавляет в audit.log только разрешённые поля (JSON Lines).

    Запрещено добавлять сюда текст документа, значения ПДн, карту замен,
    промпты или сообщения об ошибках, которые могут содержать данные.
    """
    entry = {
        "timestamp": datetime.now(timezone.utc)
        .isoformat(timespec="seconds")
        .replace("+00:00", "Z"),
        "skill": str(skill),
        "provider": str(provider),
        "masked_entities": max(0, int(masked_entities)),
        "status": str(status),
    }
    path = Path(audit_path)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8", newline="\n") as handle:
            handle.write(json.dumps(entry, ensure_ascii=False) + "\n")
    except OSError as exc:
        raise PipelineError(f"Не удалось записать журнал аудита {path}: {exc}") from exc


# ---------------------------------------------------------------------------
# Основной сценарий
# ---------------------------------------------------------------------------


def _build_payload(user_text: str, document_text: str) -> str:
    parts: list[str] = []
    if user_text.strip():
        parts.append("ЗАДАЧА ПОЛЬЗОВАТЕЛЯ:\n" + user_text.strip())
    if document_text.strip():
        parts.append("СОДЕРЖИМОЕ ДОКУМЕНТА:\n" + document_text.strip())
    return "\n\n".join(parts)


def run_secure_task(
    *,
    skill: str,
    user_text: str = "",
    document_path: str | Path | None = None,
    document_text: str | None = None,
    provider: str | None = None,
    model: str | None = None,
    client: LLMClient | None = None,
    config_path: str | Path | None = None,
    env_path: str | Path | None = None,
    temperature: float = 0.2,
    max_tokens: int = 2000,
    custom_terms: Mapping[str, str] | None = None,
    skills_dir: str | Path | None = None,
    workspace_dir: str | Path | None = None,
    audit_path: str | Path | None = None,
) -> SecureRunResult:
    """Выполняет задачу через LLM, не отправляя ПДн за пределы машины."""
    if not isinstance(user_text, str):
        raise PipelineError("user_text должен быть строкой.")
    if document_text is not None and not isinstance(document_text, str):
        raise PipelineError("document_text должен быть строкой.")

    # 1. Инструкции навыка.
    loaded_skill = load_skill(skill, skills_dir=skills_dir)

    # 2. Текст пользователя + документа -> единый контекст -> локальное маскирование.
    extracted_document = ""
    if document_path is not None:
        extracted_document = read_document_text(document_path)
    if document_text:
        extracted_document = (
            extracted_document.rstrip() + "\n\n" + document_text.strip()
            if extracted_document.strip()
            else document_text
        )

    raw_payload = _build_payload(user_text, extracted_document)
    if not raw_payload.strip():
        raise PipelineError(
            "Нет входных данных для обработки: передайте user_text и/или документ."
        )

    masker = PiiMasker(custom_terms=custom_terms)
    mask_result = masker.mask(raw_payload)
    masked_context = mask_result.masked_text
    # Карта замен остаётся только в памяти этой функции/сессии.
    mapping = mask_result.mapping
    masked_entities = len(mapping)
    masked_by_category = dict(mask_result.counts)

    system_prompt = f"{loaded_skill.instructions}\n\n---\n{_SERVICE_RULES}"
    messages = [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": masked_context},
    ]

    llm_client = client or LLMClient(
        provider=provider,
        config_path=config_path,
        env_path=env_path,
    )
    resolved_provider = llm_client.resolve_provider(provider)

    if audit_path is not None:
        audit_file = Path(audit_path)
    elif workspace_dir is not None:
        audit_file = Path(workspace_dir) / "audit.log"
    else:
        audit_file = DEFAULT_AUDIT_PATH

    # 3–4. Запрос к LLM со строго обезличенным контекстом и локальное восстановление.
    try:
        llm_response = llm_client.complete(
            messages,
            provider=resolved_provider,
            model=model,
            temperature=temperature,
            max_tokens=max_tokens,
        )
        masked_response = llm_response.text
        restored_replacements = sum(
            masked_response.count(token) for token in mapping
        )
        restored_response = masker.restore(masked_response, mapping)
    except Exception:
        # В журнал попадает только факт ошибки, без текста исключения и данных.
        append_audit_record(
            audit_file,
            skill=loaded_skill.name,
            provider=resolved_provider,
            masked_entities=masked_entities,
            status="error",
        )
        raise

    # 5. Аудит: только timestamp, skill, provider, masked_entities, status.
    append_audit_record(
        audit_file,
        skill=loaded_skill.name,
        provider=llm_response.provider,
        masked_entities=masked_entities,
        status="ok",
    )

    return SecureRunResult(
        skill=loaded_skill.name,
        skill_namespace=loaded_skill.namespace,
        provider=llm_response.provider,
        model=llm_response.model,
        status="ok",
        masked_entities=masked_entities,
        masked_by_category=masked_by_category,
        restored_replacements=restored_replacements,
        masked_context=masked_context,
        masked_response=masked_response,
        restored_response=restored_response,
        mocked=llm_response.mocked,
        audit_path=audit_file,
    )
