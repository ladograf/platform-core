#!/usr/bin/env python3
"""Локальное обратимое обезличивание ПДн перед отправкой текста в облачный API.

Модуль работает только на стандартной библиотеке Python и не требует GPU.
Он находит типовые персональные данные регулярными выражениями и заменяет их
на нейтральные маркеры вида ``[[PII_PERSON_001]]``. Соответствие «маркер →
исходное значение» остаётся локально и позволяет восстановить текст в готовом
документе после ответа языковой модели.

Поддерживаются: ФИО (полное и с инициалами), телефоны, email, ИНН, СНИЛС,
паспортные данные (серия/номер и код подразделения), а также произвольный
словарь замен (например, названия организаций или адреса).

Важно: это базовый эвристический слой, а не сертифицированная DLP-система.
Он не гарантирует обнаружение всех ПДн (особенно в свободной форме, таблицах
и сканах) и не заменяет юридическую оценку и организационные меры защиты.
"""

from __future__ import annotations

import argparse
import re
import sys
from collections import Counter
from dataclasses import dataclass, field
from typing import Iterable, Mapping, Pattern

__all__ = [
    "CATEGORIES",
    "MaskResult",
    "PiiMasker",
    "mask_pii",
    "restore_pii",
]

CATEGORY_EMAIL = "EMAIL"
CATEGORY_PASSPORT = "PASSPORT"
CATEGORY_PHONE = "PHONE"
CATEGORY_SNILS = "SNILS"
CATEGORY_INN = "INN"
CATEGORY_PERSON = "PERSON"

CATEGORIES: tuple[str, ...] = (
    CATEGORY_EMAIL,
    CATEGORY_PASSPORT,
    CATEGORY_PHONE,
    CATEGORY_SNILS,
    CATEGORY_INN,
    CATEGORY_PERSON,
)


# ---------------------------------------------------------------------------
# Регулярные выражения
# ---------------------------------------------------------------------------

_EMAIL_RE = re.compile(
    r"(?<![\w.+-])"
    r"[A-Za-z0-9А-Яа-яЁё._%+-]+"
    r"@"
    r"(?:[A-Za-z0-9А-Яа-яЁё-]+\.)+"
    r"[A-Za-zА-Яа-яЁё]{2,}"
    r"(?![\w-])",
    re.IGNORECASE,
)

# «паспорт: 45 08 № 123456», «паспорт гражданина РФ серия 4508 123456».
# Заменяется только группа 1 (номер), слово «паспорт» остаётся для контекста.
_PASSPORT_LABELED_RE = re.compile(
    r"(?i:"
    r"паспорт(?:а|у|ом|е)?"
    r"(?:\s+гражданина\s+(?:рф|российской\s+федерации))?"
    r"\s*[:\-№]?\s*"
    r"(?:серия\s*)?"
    r")"
    r"(\d{2}[\s-]?\d{2}\s*(?:№|N|#|номер)?\s*\d{6})"
    r"(?!\d)"
)

# «45 08 123456», «45-08 № 123456» — формат с разделителем внутри серии.
_PASSPORT_SERIES_RE = re.compile(
    r"(?<!\d)(\d{2}[\s-]\d{2}\s*(?:№|N|#)?\s*\d{6})(?!\d)"
)

# «4508 № 123456» — слитная серия с явным знаком номера.
_PASSPORT_COMPACT_RE = re.compile(
    r"(?<!\d)(\d{4}\s*(?:№|N|#)\s*\d{6})(?!\d)"
)

# «код подразделения 770-001».
_PASSPORT_DEPARTMENT_RE = re.compile(
    r"(?i:код\s+подразделения\s*[:\-]?\s*)(\d{3}-\d{3})(?!\d)"
)

# Российские телефоны: +7 (999) 123-45-67, 8 999 123 45 67, +79991234567.
_PHONE_RE = re.compile(
    r"(?<![\d+])(?:\+7|8|7)(?:[\s().\-]*\d){10}(?!\d)"
)

# СНИЛС в типовом форматировании: 123-456-789 00.
_SNILS_FORMATTED_RE = re.compile(
    r"(?<!\d)\d{3}[-\s]\d{3}[-\s]\d{3}[-\s]?\d{2}(?!\d)"
)

# СНИЛС без разделителей (11 цифр). Применяется после телефонов, чтобы
# 11-значные номера, начинающиеся с 7/8, не классифицировались как СНИЛС.
_SNILS_BARE_RE = re.compile(r"(?<!\d)\d{11}(?!\d)")

# ИНН: 10 цифр (юрлицо) или 12 цифр (физлицо/ИП).
_INN_RE = re.compile(r"(?<!\d)(?:\d{12}|\d{10})(?!\d)")

_NAME_WORD = r"[А-ЯЁ][а-яё]+(?:-[А-ЯЁ][а-яё]+)?"
_PATRONYMIC = (
    r"[А-ЯЁ][а-яё]*(?:иничн|ович|евич|ичн|овн|евн|ич)"
    r"(?:а|я|у|ю|ем|ом|ой|ей|е|ы|и)?"
)

# «Иванов Иван Иванович», в том числе в косвенных падежах.
_FIO_FULL_RE = re.compile(
    rf"(?<![А-Яа-яЁёA-Za-z]){_NAME_WORD}\s+{_NAME_WORD}\s+{_PATRONYMIC}"
    r"(?![А-Яа-яЁёA-Za-z])"
)

_INITIALS = r"[А-ЯЁ]\.\s?[А-ЯЁ]\."

# «Иванов И. И.»
_FIO_INITIALS_AFTER_RE = re.compile(
    rf"(?<![А-Яа-яЁёA-Za-z]){_NAME_WORD}\s+{_INITIALS}"
    r"(?![А-Яа-яЁёA-Za-z])"
)

# «И. И. Иванов»
_FIO_INITIALS_BEFORE_RE = re.compile(
    rf"(?<![А-Яа-яЁёA-Za-z]){_INITIALS}\s+{_NAME_WORD}"
    r"(?![А-Яа-яЁёA-Za-z])"
)


@dataclass(frozen=True)
class _Rule:
    category: str
    pattern: Pattern[str]
    group: int = 0


# Порядок важен: паспорт обрабатывается раньше ИНН, телефон — раньше
# «голого» СНИЛС, а словарные замены применяются до всех regex-правил.
_RULES: tuple[_Rule, ...] = (
    _Rule(CATEGORY_EMAIL, _EMAIL_RE),
    _Rule(CATEGORY_PASSPORT, _PASSPORT_LABELED_RE, 1),
    _Rule(CATEGORY_PASSPORT, _PASSPORT_SERIES_RE, 1),
    _Rule(CATEGORY_PASSPORT, _PASSPORT_COMPACT_RE, 1),
    _Rule(CATEGORY_PASSPORT, _PASSPORT_DEPARTMENT_RE, 1),
    _Rule(CATEGORY_PHONE, _PHONE_RE),
    _Rule(CATEGORY_SNILS, _SNILS_FORMATTED_RE),
    _Rule(CATEGORY_SNILS, _SNILS_BARE_RE),
    _Rule(CATEGORY_INN, _INN_RE),
    _Rule(CATEGORY_PERSON, _FIO_FULL_RE),
    _Rule(CATEGORY_PERSON, _FIO_INITIALS_AFTER_RE),
    _Rule(CATEGORY_PERSON, _FIO_INITIALS_BEFORE_RE),
)


def _normalize_category(label: str) -> str:
    """Приводит метку категории к безопасному виду для маркера."""
    cleaned = re.sub(r"[^\w]+", "_", str(label).strip().upper(), flags=re.UNICODE).strip("_")
    if not cleaned:
        raise ValueError("Категория в custom_terms должна содержать буквы или цифры.")
    if cleaned[0].isdigit():
        cleaned = f"C_{cleaned}"
    return cleaned


@dataclass(frozen=True)
class MaskResult:
    """Результат обезличивания.

    ``mapping`` хранит соответствие «маркер → исходное значение» и должен
    оставаться только на локальной машине: отправлять в облако нужно лишь
    ``masked_text``.
    """

    masked_text: str
    mapping: dict[str, str] = field(default_factory=dict)
    counts: dict[str, int] = field(default_factory=dict)

    def restore(self, text: str | None = None) -> str:
        """Подставляет исходные значения вместо маркеров в ``text``.

        Если ``text`` не передан, восстанавливается сам ``masked_text``.
        """
        return restore_pii(self.masked_text if text is None else text, self.mapping)


class PiiMasker:
    """Локальный обезличиватель с обратимыми маркерами.

    Пример::

        masker = PiiMasker(custom_terms={"ООО «Ромашка»": "ORG"})
        result = masker.mask(text)
        cloud_answer = send_to_llm(result.masked_text)
        final_text = masker.restore(cloud_answer, result.mapping)
    """

    def __init__(
        self,
        custom_terms: Mapping[str, str] | None = None,
        *,
        categories: Iterable[str] | None = None,
    ) -> None:
        if categories is None:
            self._enabled = frozenset(CATEGORIES)
        else:
            enabled = frozenset(str(item).strip().upper() for item in categories)
            unknown = enabled - frozenset(CATEGORIES)
            if unknown:
                raise ValueError(
                    "Неизвестные категории: "
                    + ", ".join(sorted(unknown))
                    + ". Доступны: "
                    + ", ".join(CATEGORIES)
                    + "."
                )
            self._enabled = enabled

        items: list[tuple[str, str]] = []
        lookup: dict[str, str] = {}
        for term, category in (custom_terms or {}).items():
            if not isinstance(term, str) or not term.strip():
                raise ValueError("Ключ в custom_terms должен быть непустой строкой.")
            cat = _normalize_category(category)
            folded = term.casefold()
            previous = lookup.get(folded)
            if previous is not None and previous != cat:
                raise ValueError(
                    f"Термин {term!r} указан в custom_terms с разными категориями."
                )
            lookup[folded] = cat
            items.append((term, cat))

        # Более длинные термины проверяются первыми, чтобы «Иванов Иван»
        # срабатывал раньше, чем отдельное «Иванов».
        items.sort(key=lambda item: len(item[0]), reverse=True)
        self._custom_lookup = lookup
        self._custom_pattern: Pattern[str] | None = None
        if items:
            alternatives: list[str] = []
            for term, _ in items:
                prefix = r"(?<!\w)" if re.match(r"\w", term[0], re.UNICODE) else ""
                suffix = r"(?!\w)" if re.match(r"\w", term[-1], re.UNICODE) else ""
                alternatives.append(prefix + re.escape(term) + suffix)
            self._custom_pattern = re.compile("|".join(alternatives), re.IGNORECASE)

    def mask(self, text: str) -> MaskResult:
        """Заменяет найденные ПДн маркерами и возвращает карту восстановления."""
        if not isinstance(text, str):
            raise TypeError("text должен быть строкой.")

        token_to_original: dict[str, str] = {}
        original_to_token: dict[tuple[str, str], str] = {}
        counts: Counter[str] = Counter()

        def placeholder(category: str, value: str) -> str:
            key = (category, value)
            existing = original_to_token.get(key)
            if existing is not None:
                return existing

            counts[category] += 1
            while True:
                candidate = f"[[PII_{category}_{counts[category]:03d}]]"
                if candidate not in token_to_original:
                    break
                counts[category] += 1

            token_to_original[candidate] = value
            original_to_token[key] = candidate
            return candidate

        masked = text

        if self._custom_pattern is not None:

            def replace_custom(match: re.Match[str]) -> str:
                category = self._custom_lookup[match.group(0).casefold()]
                return placeholder(category, match.group(0))

            masked = self._custom_pattern.sub(replace_custom, masked)

        def replace_rule(match: re.Match[str], rule: _Rule) -> str:
            # Заменяем только целевую группу, сохраняя контекст вокруг неё
            # (например, слова «паспорт:» или «код подразделения»).
            value = match.group(rule.group)
            token = placeholder(rule.category, value)
            if rule.group == 0:
                return token
            full = match.group(0)
            start, end = match.span(rule.group)
            offset = match.start(0)
            return full[: start - offset] + token + full[end - offset :]

        for rule in _RULES:
            if rule.category not in self._enabled:
                continue
            masked = rule.pattern.sub(
                lambda match, current_rule=rule: replace_rule(match, current_rule),
                masked,
            )

        return MaskResult(
            masked_text=masked,
            mapping=token_to_original,
            counts=dict(counts),
        )

    @staticmethod
    def restore(text: str, mapping: Mapping[str, str]) -> str:
        """Восстанавливает исходные значения по карте ``маркер → значение``."""
        return restore_pii(text, mapping)


def restore_pii(text: str, mapping: Mapping[str, str]) -> str:
    """Подставляет исходные значения вместо маркеров в произвольный текст."""
    if not isinstance(text, str):
        raise TypeError("text должен быть строкой.")
    restored = text
    for token in sorted(mapping, key=len, reverse=True):
        if token:
            restored = restored.replace(token, str(mapping[token]))
    return restored


def mask_pii(
    text: str,
    custom_terms: Mapping[str, str] | None = None,
    *,
    categories: Iterable[str] | None = None,
) -> MaskResult:
    """Удобная обёртка над :class:`PiiMasker` для разового вызова."""
    return PiiMasker(custom_terms, categories=categories).mask(text)


_DEMO_TEXT = (
    "Прошу согласовать договор с ООО «Ромашка». Контактное лицо: "
    "Иванов Иван Иванович, телефон +7 (999) 123-45-67, "
    "email: ivanov@example.ru. ИНН 7700000000, СНИЛС 123-456-789 00, "
    "паспорт: 45 08 № 123456, код подразделения 770-001."
)


def _run_demo() -> int:
    masker = PiiMasker(custom_terms={"ООО «Ромашка»": "ORG"})
    result = masker.mask(_DEMO_TEXT)

    print("Исходный текст (демонстрационные данные):")
    print(_DEMO_TEXT)
    print("\nТекст, подготовленный для облачного API:")
    print(result.masked_text)

    print("\nЛокальная карта замен (не отправлять во внешние сервисы):")
    for token, original in result.mapping.items():
        print(f"  {token} -> {original}")

    simulated_answer = f"Документ проверен: {result.masked_text}"
    restored = masker.restore(simulated_answer, result.mapping)
    expected = f"Документ проверен: {_DEMO_TEXT}"

    print("\nОтвет после локальной подстановки:")
    print(restored)

    if restored != expected:
        print("\nОШИБКА: обратное восстановление не совпало с исходным текстом.")
        return 1

    print("\nОбратимость подтверждена: текст восстановлен без искажений.")
    return 0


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
    parser = argparse.ArgumentParser(
        description="Локальное обратимое обезличивание ПДн (регулярные выражения и словарь замен)."
    )
    parser.add_argument(
        "--demo",
        action="store_true",
        help="запустить демонстрационный пример маскирования и восстановления",
    )
    args = parser.parse_args(argv)
    if not args.demo:
        parser.print_help()
        return 0
    return _run_demo()


if __name__ == "__main__":
    raise SystemExit(main())
