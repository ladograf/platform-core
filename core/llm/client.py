#!/usr/bin/env python3
"""Единый клиент российских LLM API для platform-core.

Поддерживаются три протокола без тяжёлых SDK (только стандартная библиотека):

* ``openai_compatible`` — Beget ИИ-Шлюз, ProxyAPI, VseGPT, GPTunneL,
  Cloud.ru Foundation Models и другие OpenAI-совместимые шлюзы
  (``POST {base_url}/chat/completions``; путь и схема авторизации настраиваются
  через ``chat_completions_path`` и ``auth_scheme``);
* ``yandexgpt_rest`` — прямой REST API YandexGPT
  (``POST .../foundationModels/v1/completion``) с передачей ``folder_id`` и
  IAM-токена или API-ключа;
* ``gigachat_rest`` — прямой REST API GigaChat: получение и кэширование
  ``access_token`` по Authorization Key, затем ``POST {base_url}/chat/completions``
  с Bearer-токеном и настраиваемой проверкой TLS-сертификатов (включая
  сертификаты Минцифры через собственный CA-bundle).

Особый режим ``mock`` работает полностью локально: без сети, ключей и расхода
токенов. Он полезен для тестов и демонстрационного прогона пайплайна.

Ключи и токены не хранятся в коде и не выводятся в сообщениях об ошибках.
Источники секретов (в порядке приоритета): переменные окружения процесса,
``.env``, ``config/secrets.json``, затем явное поле в конфиге провайдера.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import ssl
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Mapping, Sequence

__all__ = [
    "LLMClient",
    "LLMConfigError",
    "LLMError",
    "LLMRequestError",
    "LLMResponse",
]

PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_CONFIG_FILE = PROJECT_ROOT / "config" / "providers.json"
EXAMPLE_CONFIG_FILE = PROJECT_ROOT / "config" / "providers.example.json"
DEFAULT_ENV_FILE = PROJECT_ROOT / ".env"
DEFAULT_SECRETS_FILE = PROJECT_ROOT / "config" / "secrets.json"

DEFAULT_TIMEOUT = 120.0
USER_AGENT = "platform-core-llm/0.2"

_ENV_LINE_RE = re.compile(r"^(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.*)$")
_ENV_VAR_RE = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}")


class LLMError(RuntimeError):
    """Базовая ошибка LLM-слоя."""


class LLMConfigError(LLMError):
    """Ошибка конфигурации, окружения или выбора провайдера."""


class LLMRequestError(LLMError):
    """Ошибка сетевого запроса или неожиданного ответа провайдера."""

    def __init__(self, message: str, *, status_code: int | None = None) -> None:
        super().__init__(message)
        self.status_code = status_code


@dataclass(frozen=True)
class LLMResponse:
    """Унифицированный ответ LLM."""

    text: str
    provider: str
    model: str
    mocked: bool = False
    usage: Mapping[str, Any] = field(default_factory=dict)


@dataclass
class _CachedToken:
    value: str
    expires_at: float


# ---------------------------------------------------------------------------
# Вспомогательные функции
# ---------------------------------------------------------------------------


def _parse_dotenv(text: str) -> dict[str, str]:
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
            value = re.split(r"\s+#", raw_value, maxsplit=1)[0].strip()
        values[key] = value
    return values


def _load_env_file(path: Path) -> dict[str, str]:
    try:
        text = path.read_text(encoding="utf-8-sig")
    except FileNotFoundError:
        return {}
    except OSError as exc:
        raise LLMConfigError(f"Не удалось прочитать {path}: {exc}") from exc
    return _parse_dotenv(text)


def _load_secrets_file(path: Path) -> dict[str, str]:
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, json.JSONDecodeError) as exc:
        raise LLMConfigError(
            f"Не удалось прочитать {path.name}: файл должен содержать корректный JSON-объект."
        ) from exc
    if not isinstance(data, dict):
        raise LLMConfigError(f"{path.name} должен содержать JSON-объект вида {{\"ENV_NAME\": \"value\"}}.")
    result: dict[str, str] = {}
    for key, value in data.items():
        if isinstance(value, (str, int, float)) and not isinstance(value, bool):
            result[str(key)] = str(value)
    return result


def _safe_url(url: str) -> str:
    """Скрывает query и userinfo в URL для сообщений об ошибках."""
    parts = urllib.parse.urlsplit(url)
    host = parts.hostname or ""
    if parts.port:
        host = f"{host}:{parts.port}"
    return urllib.parse.urlunsplit((parts.scheme, host, parts.path, "", ""))


def _join_endpoint(base_url: str, path: str) -> str:
    base = base_url.strip()
    if not base:
        raise LLMConfigError("Не задан base_url/endpoint провайдера.")
    clean = base.rstrip("/")
    suffix = "/" + path.lstrip("/")
    if clean.endswith(suffix):
        return clean
    return clean + suffix


def _authorization_header(scheme: str, key: str) -> str:
    value = key.strip()
    if value.lower().startswith(("basic ", "bearer ")):
        return value
    scheme_value = (scheme or "Basic").strip() or "Basic"
    return f"{scheme_value} {value}"


def _extract_openai_text(data: Mapping[str, Any]) -> str:
    choices = data.get("choices")
    if not isinstance(choices, list) or not choices:
        raise LLMRequestError("В ответе API не найден список choices.")
    first = choices[0]
    if not isinstance(first, Mapping):
        raise LLMRequestError("В ответе API элемент choices[0] имеет неожиданный формат.")

    message = first.get("message")
    if isinstance(message, Mapping):
        content = message.get("content")
        if isinstance(content, str):
            return content
        if isinstance(content, list):
            parts: list[str] = []
            for part in content:
                if isinstance(part, Mapping) and isinstance(part.get("text"), str):
                    parts.append(part["text"])
            if parts:
                return "".join(parts)

    legacy_text = first.get("text")
    if isinstance(legacy_text, str):
        return legacy_text

    raise LLMRequestError("В ответе API не найден текст ответа модели.")


def _http_error_detail(exc: urllib.error.HTTPError) -> str:
    try:
        raw = exc.read(4096)
    except Exception:
        raw = b""
    text = raw.decode("utf-8", errors="replace").strip()
    if text:
        try:
            data = json.loads(text)
            candidates: list[Any] = []
            if isinstance(data, Mapping):
                error = data.get("error")
                if isinstance(error, Mapping):
                    candidates.append(error.get("message"))
                    candidates.append(error.get("code"))
                elif isinstance(error, str):
                    candidates.append(error)
                candidates.append(data.get("message"))
                candidates.append(data.get("error_description"))
                candidates.append(data.get("detail"))
            for candidate in candidates:
                if candidate is not None and str(candidate).strip():
                    text = str(candidate)
                    break
        except json.JSONDecodeError:
            pass
    text = " ".join(text.split())[:300]
    if not text:
        text = str(exc.reason) if exc.reason else "ошибка запроса"
    return text


def _normalize_messages(messages: Sequence[Mapping[str, Any]]) -> list[dict[str, str]]:
    if isinstance(messages, (str, bytes)) or not isinstance(messages, Sequence) or not messages:
        raise ValueError("messages должен быть непустым списком сообщений {role, content}.")
    normalized: list[dict[str, str]] = []
    for item in messages:
        if not isinstance(item, Mapping):
            raise ValueError("Каждое сообщение должно быть объектом {role, content}.")
        role = str(item.get("role", "")).strip().lower()
        if role not in {"system", "user", "assistant"}:
            raise ValueError(f"Недопустимая роль сообщения: {role!r}.")
        content = item.get("content")
        if not isinstance(content, str):
            raise ValueError("Поле content каждого сообщения должно быть строкой.")
        normalized.append({"role": role, "content": content})
    return normalized


def _default_mock_text(messages: Sequence[Mapping[str, str]]) -> str:
    user_messages = [item["content"] for item in messages if item["role"] == "user"]
    source = user_messages[-1] if user_messages else messages[-1]["content"]
    return (
        "[MOCK] Ответ сформирован локально, без обращения к сети и без расхода токенов.\n"
        f"Получено сообщений: {len(messages)}.\n"
        "Полученный обезличенный контекст (маркеры ПДн сохранены без изменений):\n\n"
        f"{source}"
    )


# ---------------------------------------------------------------------------
# Клиент
# ---------------------------------------------------------------------------


class LLMClient:
    """Единый клиент LLM с выбором провайдера и режимом ``mock``.

    Пример::

        client = LLMClient(provider="beget")
        response = client.complete([
            {"role": "system", "content": "Ты помощник делопроизводителя."},
            {"role": "user", "content": "Проверь обезличенный текст."},
        ])
        print(response.text)

    Для локального тестирования без сети::

        client = LLMClient(provider="mock")
    """

    def __init__(
        self,
        provider: str | None = None,
        *,
        config_path: str | Path | None = None,
        env_path: str | Path | None = None,
        secrets_path: str | Path | None = None,
        env: Mapping[str, str] | None = None,
        timeout: float | None = None,
    ) -> None:
        self._requested_provider = provider
        self._config_path_override = Path(config_path) if config_path is not None else None
        self._env_path = Path(env_path) if env_path is not None else DEFAULT_ENV_FILE
        self._secrets_path = (
            Path(secrets_path) if secrets_path is not None else DEFAULT_SECRETS_FILE
        )
        self._env_override = {
            str(key): str(value) for key, value in (env or {}).items()
        }
        self._timeout_override = timeout
        self._config: dict[str, Any] | None = None
        self._config_path: Path | None = None
        self._secrets: dict[str, str] | None = None
        self._env = self._build_env()

        self._token_lock = threading.Lock()
        self._gigachat_tokens: dict[tuple[str, ...], _CachedToken] = {}

        self._active_provider = self.resolve_provider(provider)

    # -- окружение и конфигурация -----------------------------------------

    def _build_env(self) -> dict[str, str]:
        values = _load_env_file(self._env_path)
        values.update({str(key): str(value) for key, value in os.environ.items()})
        values.update(self._env_override)
        return values

    def _get_secrets(self) -> dict[str, str]:
        if self._secrets is None:
            self._secrets = _load_secrets_file(self._secrets_path)
        return self._secrets

    def _load_config(self) -> dict[str, Any]:
        if self._config is not None:
            return self._config

        path = self._config_path_override
        if path is None:
            path = (
                DEFAULT_CONFIG_FILE
                if DEFAULT_CONFIG_FILE.is_file()
                else EXAMPLE_CONFIG_FILE
            )
        if not path.is_file():
            raise LLMConfigError(
                f"Не найден файл конфигурации провайдеров: {path}. "
                "Скопируйте config/providers.example.json в config/providers.json."
            )
        try:
            data = json.loads(path.read_text(encoding="utf-8-sig"))
        except (OSError, json.JSONDecodeError) as exc:
            raise LLMConfigError(
                f"Не удалось прочитать конфигурацию провайдеров {path.name}: {exc}"
            ) from exc
        if not isinstance(data, dict):
            raise LLMConfigError("Конфигурация провайдеров должна быть JSON-объектом.")
        providers = data.get("providers")
        if not isinstance(providers, dict) or not providers:
            raise LLMConfigError("В конфигурации отсутствует непустой раздел providers.")
        self._config = data
        self._config_path = path
        return data

    def _provider_config(self, name: str) -> dict[str, Any]:
        config = self._load_config()
        providers = config["providers"]
        for key, value in providers.items():
            if str(key).lower() == name:
                if not isinstance(value, dict):
                    raise LLMConfigError(f"Описание провайдера {name!r} должно быть объектом.")
                return value
        raise LLMConfigError(f"Провайдер {name!r} не найден в конфигурации.")

    def available_providers(self) -> tuple[str, ...]:
        """Возвращает имена доступных провайдеров (включая ``mock``)."""
        names = {"mock"}
        try:
            config = self._load_config()
            names.update(str(key).lower() for key in config.get("providers", {}))
        except LLMConfigError:
            pass
        return tuple(sorted(names))

    @property
    def default_provider(self) -> str:
        return self._active_provider

    def resolve_provider(self, provider: str | None = None) -> str:
        """Приводит имя провайдера к каноническому виду и проверяет его наличие."""
        requested = provider if provider is not None else self._requested_provider
        name = str(requested or "").strip().lower()
        if name == "mock":
            return "mock"

        if not name:
            try:
                config = self._load_config()
            except LLMConfigError:
                return "mock"
            name = str(config.get("default_provider") or "mock").strip().lower()
            if name == "mock" or not name:
                return "mock"

        config = self._load_config()
        providers = config["providers"]
        canonical = {str(key).lower(): str(key) for key in providers}
        aliases = {"yandex": "yandexgpt"}
        lookup = aliases.get(name, name)
        if lookup not in canonical:
            raise LLMConfigError(
                f"Провайдер {name!r} не найден. Доступны: "
                + ", ".join(sorted(set(canonical) | {"mock"}))
                + "."
            )
        return canonical[lookup]

    # -- секреты и параметры ----------------------------------------------

    def _secret(self, env_name: Any, literal: Any = None) -> str | None:
        if env_name:
            key = str(env_name).strip()
            if key:
                env_value = self._env.get(key)
                if env_value is not None and str(env_value).strip():
                    return str(env_value).strip()
                secret_value = self._get_secrets().get(key)
                if secret_value is not None and str(secret_value).strip():
                    return str(secret_value).strip()
        if literal is not None:
            value = str(literal).strip()
            if value:
                return value
        return None

    def _required_secret(
        self,
        env_name: Any,
        literal: Any,
        provider: str,
        what: str,
    ) -> str:
        value = self._secret(env_name, literal)
        if value:
            return value
        env_key = str(env_name).strip() if env_name else ""
        if env_key:
            hint = (
                f" Задайте переменную окружения {env_key} в .env "
                f"или в config/secrets.json."
            )
        else:
            hint = " Укажите env-переменную или поле в config/providers.json."
        raise LLMConfigError(
            f"Для провайдера {provider} не задан {what}.{hint}"
        )

    def _resolve_model(
        self,
        model: str | None,
        provider_cfg: Mapping[str, Any],
        provider: str,
    ) -> str:
        value = str(model or provider_cfg.get("default_model") or "").strip()
        if not value:
            raise LLMConfigError(f"Для провайдера {provider} не задана модель.")
        return value

    def _resolve_timeout(self, provider_cfg: Mapping[str, Any]) -> float:
        if self._timeout_override is not None:
            timeout = float(self._timeout_override)
        elif provider_cfg.get("timeout_seconds") is not None:
            timeout = float(provider_cfg["timeout_seconds"])
        else:
            config = self._load_config()
            timeout = float(config.get("request_timeout_seconds", DEFAULT_TIMEOUT))
        if timeout <= 0:
            raise LLMConfigError("Таймаут запроса должен быть больше нуля.")
        return timeout

    def _expand_headers(
        self,
        headers_config: Any,
        provider: str,
    ) -> dict[str, str]:
        if headers_config is None:
            return {}
        if not isinstance(headers_config, Mapping):
            raise LLMConfigError(
                f"Поле extra_headers провайдера {provider} должно быть объектом."
            )

        result: dict[str, str] = {}
        for raw_key, raw_value in headers_config.items():
            key = str(raw_key)

            def replace(match: re.Match[str], header_name: str = key) -> str:
                var_name = match.group(1)
                value = self._env.get(var_name)
                if value is None or value == "":
                    raise LLMConfigError(
                        f"Для заголовка {header_name!r} провайдера {provider} "
                        f"не задана переменная окружения {var_name}."
                    )
                return value

            result[key] = _ENV_VAR_RE.sub(replace, str(raw_value))
        return result

    # -- HTTP --------------------------------------------------------------

    def _request_json(
        self,
        url: str,
        *,
        body: bytes,
        headers: Mapping[str, str],
        timeout: float,
        ssl_context: ssl.SSLContext | None = None,
    ) -> dict[str, Any]:
        request = urllib.request.Request(url, data=body, headers=dict(headers), method="POST")
        try:
            with urllib.request.urlopen(
                request, timeout=timeout, context=ssl_context
            ) as response:
                raw = response.read()
        except urllib.error.HTTPError as exc:
            try:
                detail = _http_error_detail(exc)
            finally:
                exc.close()
            raise LLMRequestError(
                f"HTTP {exc.code} от {_safe_url(url)}: {detail}",
                status_code=exc.code,
            ) from exc
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            raise LLMRequestError(
                f"Сетевая ошибка при обращении к {_safe_url(url)}: {exc}"
            ) from exc

        try:
            data = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise LLMRequestError(
                f"Ответ {_safe_url(url)} не является корректным JSON."
            ) from exc
        if not isinstance(data, dict):
            raise LLMRequestError(
                f"Ответ {_safe_url(url)} имеет неожиданный формат (ожидался JSON-объект)."
            )
        return data

    def _post_json(
        self,
        url: str,
        payload: Mapping[str, Any],
        headers: Mapping[str, str],
        timeout: float,
        ssl_context: ssl.SSLContext | None = None,
    ) -> dict[str, Any]:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        return self._request_json(
            url, body=body, headers=headers, timeout=timeout, ssl_context=ssl_context
        )

    @staticmethod
    def _base_headers(extra_headers: Mapping[str, str]) -> dict[str, str]:
        headers = {
            "User-Agent": USER_AGENT,
            "Accept": "application/json",
            "Content-Type": "application/json",
        }
        headers.update(extra_headers)
        return headers

    # -- публичный вызов ---------------------------------------------------

    def complete(
        self,
        messages: Sequence[Mapping[str, Any]],
        *,
        provider: str | None = None,
        model: str | None = None,
        temperature: float = 0.2,
        max_tokens: int = 2000,
        mock_response: str | None = None,
    ) -> LLMResponse:
        """Отправляет сообщения выбранному провайдеру и возвращает текст ответа."""
        if max_tokens <= 0:
            raise ValueError("max_tokens должен быть больше нуля.")
        if temperature < 0:
            raise ValueError("temperature не может быть отрицательной.")

        normalized = _normalize_messages(messages)
        name = self.resolve_provider(provider)

        if name == "mock":
            text = (
                str(mock_response)
                if mock_response is not None
                else _default_mock_text(normalized)
            )
            return LLMResponse(
                text=text,
                provider="mock",
                model=model or "mock-local",
                mocked=True,
            )

        provider_cfg = self._provider_config(name)
        protocol = str(provider_cfg.get("protocol") or "").strip().lower()
        if protocol == "openai_compatible":
            return self._complete_openai_compatible(
                name, provider_cfg, normalized, model, temperature, max_tokens
            )
        if protocol in {"yandexgpt_rest", "yandexgpt"}:
            return self._complete_yandexgpt(
                name, provider_cfg, normalized, model, temperature, max_tokens
            )
        if protocol in {"gigachat_rest", "gigachat_oauth", "gigachat"}:
            return self._complete_gigachat(
                name, provider_cfg, normalized, model, temperature, max_tokens
            )
        raise LLMConfigError(
            f"Неподдерживаемый протокол {protocol!r} у провайдера {name!r}. "
            "Доступны: openai_compatible, yandexgpt_rest, gigachat_rest, mock."
        )

    # -- OpenAI-compatible -------------------------------------------------

    def _complete_openai_compatible(
        self,
        provider: str,
        provider_cfg: Mapping[str, Any],
        messages: list[dict[str, str]],
        model: str | None,
        temperature: float,
        max_tokens: int,
    ) -> LLMResponse:
        base_url = str(provider_cfg.get("base_url") or "").strip()
        if not base_url:
            raise LLMConfigError(f"Для провайдера {provider} не задан base_url.")
        api_key = self._required_secret(
            provider_cfg.get("api_key_env"),
            provider_cfg.get("api_key"),
            provider,
            "API-ключ",
        )
        model_name = self._resolve_model(model, provider_cfg, provider)
        timeout = self._resolve_timeout(provider_cfg)
        extra_headers = self._expand_headers(provider_cfg.get("extra_headers"), provider)

        # Провайдер может использовать нестандартный путь (например, GPTunneL:
        # base_url https://gptunnel.ru + путь /v1/chat/completions) и свою схему
        # авторизации ("raw" — ключ без префикса Bearer).
        chat_path = str(
            provider_cfg.get("chat_completions_path") or "chat/completions"
        ).strip()
        if chat_path.lower().startswith(("http://", "https://")):
            url = chat_path
        else:
            url = _join_endpoint(base_url, chat_path.lstrip("/"))

        auth_scheme = str(provider_cfg.get("auth_scheme") or "Bearer").strip()
        headers = self._base_headers(extra_headers)
        if auth_scheme.lower() in {"raw", "none", "api_key", "apikey"}:
            headers["Authorization"] = api_key
        else:
            headers["Authorization"] = f"{auth_scheme} {api_key}"

        payload = {
            "model": model_name,
            "messages": messages,
            "temperature": float(temperature),
            "max_tokens": int(max_tokens),
            "stream": False,
        }
        data = self._post_json(url, payload, headers, timeout)
        usage = data.get("usage") if isinstance(data.get("usage"), Mapping) else {}
        return LLMResponse(
            text=_extract_openai_text(data),
            provider=provider,
            model=model_name,
            mocked=False,
            usage=dict(usage),
        )

    # -- YandexGPT REST ----------------------------------------------------

    def _resolve_yandex_folder_id(
        self, provider_cfg: Mapping[str, Any], provider: str
    ) -> str:
        env_name = provider_cfg.get("folder_id_env")
        if env_name:
            value = self._env.get(str(env_name))
            if value is not None and str(value).strip():
                return str(value).strip()
        literal = provider_cfg.get("folder_id")
        if literal is not None and str(literal).strip():
            return str(literal).strip()
        env_hint = str(env_name) if env_name else "YANDEXGPT_FOLDER_ID"
        raise LLMConfigError(
            f"Для провайдера {provider} не задан folder_id. "
            f"Укажите переменную окружения {env_hint} в .env или config/secrets.json."
        )

    def _resolve_yandex_token(
        self,
        provider_cfg: Mapping[str, Any],
        provider: str,
    ) -> str:
        auth = provider_cfg.get("auth")
        auth_cfg: Mapping[str, Any] = auth if isinstance(auth, Mapping) else {}
        mode = str(auth_cfg.get("mode") or "auto").strip().lower()
        iam_env = auth_cfg.get("iam_token_env") or "YANDEX_IAM_TOKEN"
        api_env = auth_cfg.get("api_key_env") or "YANDEXGPT_API_KEY"
        iam_token = self._secret(iam_env, auth_cfg.get("iam_token"))
        api_key = self._secret(api_env, auth_cfg.get("api_key"))

        if mode in {"iam", "iam_token"}:
            if not iam_token:
                raise LLMConfigError(
                    f"Для YandexGPT не задан IAM-токен. Укажите {iam_env} в .env "
                    "или config/secrets.json."
                )
            return iam_token
        if mode in {"api_key", "apikey", "api"}:
            if not api_key:
                raise LLMConfigError(
                    f"Для YandexGPT не задан API-ключ. Укажите {api_env} в .env "
                    "или config/secrets.json."
                )
            return api_key
        if mode == "auto":
            if iam_token:
                return iam_token
            if api_key:
                return api_key
            raise LLMConfigError(
                "Для YandexGPT не задан ни IAM-токен, ни API-ключ. "
                f"Укажите {iam_env} или {api_env} в .env / config/secrets.json."
            )
        raise LLMConfigError(
            f"Неизвестный режим auth.mode={mode!r} для YandexGPT. "
            "Допустимы: auto, iam_token, api_key."
        )

    def _complete_yandexgpt(
        self,
        provider: str,
        provider_cfg: Mapping[str, Any],
        messages: list[dict[str, str]],
        model: str | None,
        temperature: float,
        max_tokens: int,
    ) -> LLMResponse:
        endpoint = str(provider_cfg.get("endpoint") or "").strip()
        if not endpoint:
            base_url = str(provider_cfg.get("base_url") or "").strip()
            if not base_url:
                raise LLMConfigError(
                    f"Для провайдера {provider} не задан endpoint (или base_url)."
                )
            endpoint = _join_endpoint(base_url, "completion")

        folder_id = self._resolve_yandex_folder_id(provider_cfg, provider)
        token = self._resolve_yandex_token(provider_cfg, provider)
        model_name = self._resolve_model(model, provider_cfg, provider)
        timeout = self._resolve_timeout(provider_cfg)
        extra_headers = self._expand_headers(provider_cfg.get("extra_headers"), provider)

        model_uri = (
            model_name if model_name.startswith("gpt://") else f"gpt://{folder_id}/{model_name}"
        )
        payload = {
            "modelUri": model_uri,
            "completionOptions": {
                "stream": False,
                "temperature": float(temperature),
                "maxTokens": str(int(max_tokens)),
            },
            "messages": [
                {"role": message["role"], "text": message["content"]}
                for message in messages
            ],
        }
        headers = self._base_headers(extra_headers)
        headers["Authorization"] = f"Bearer {token}"
        headers["x-folder-id"] = folder_id

        data = self._post_json(endpoint, payload, headers, timeout)
        result = data.get("result")
        alternatives = result.get("alternatives") if isinstance(result, Mapping) else None
        if not isinstance(alternatives, list) or not alternatives:
            raise LLMRequestError(
                "В ответе YandexGPT не найден result.alternatives[0].message.text."
            )
        first = alternatives[0]
        message = first.get("message") if isinstance(first, Mapping) else None
        text = message.get("text") if isinstance(message, Mapping) else None
        if not isinstance(text, str):
            raise LLMRequestError(
                "В ответе YandexGPT не найден result.alternatives[0].message.text."
            )
        usage = result.get("usage") if isinstance(result, Mapping) else {}
        return LLMResponse(
            text=text,
            provider=provider,
            model=model_name,
            mocked=False,
            usage=dict(usage) if isinstance(usage, Mapping) else {},
        )

    # -- GigaChat REST -----------------------------------------------------

    @staticmethod
    def _gigachat_scope(auth_cfg: Mapping[str, Any], env: Mapping[str, str]) -> str:
        scope_env = auth_cfg.get("scope_env")
        if scope_env:
            value = env.get(str(scope_env))
            if value is not None and str(value).strip():
                return str(value).strip()
        for key in ("scope", "default_scope"):
            value = auth_cfg.get(key)
            if value is not None and str(value).strip():
                return str(value).strip()
        return "GIGACHAT_API_PERS"

    def _gigachat_tls(
        self, provider_cfg: Mapping[str, Any], provider: str
    ) -> tuple[ssl.SSLContext, str]:
        """Создаёт SSL-контекст и его текстовый отпечаток для ключа кэша токена."""
        tls_cfg = provider_cfg.get("tls")
        if tls_cfg is None:
            tls_cfg = {}
        if not isinstance(tls_cfg, Mapping):
            raise LLMConfigError(f"Поле tls провайдера {provider} должно быть объектом.")

        verify_raw = tls_cfg.get("verify", True)
        ca_bundle: str | None = None

        ca_bundle_env = tls_cfg.get("ca_bundle_env")
        if ca_bundle_env:
            env_value = self._env.get(str(ca_bundle_env))
            if env_value is not None and str(env_value).strip():
                ca_bundle = str(env_value).strip()
        if ca_bundle is None and tls_cfg.get("ca_bundle"):
            ca_bundle = str(tls_cfg["ca_bundle"]).strip() or None

        verify = True
        if isinstance(verify_raw, bool):
            verify = verify_raw
        elif isinstance(verify_raw, str):
            lowered = verify_raw.strip().lower()
            if lowered in {"false", "0", "no", "off"}:
                verify = False
            elif lowered in {"true", "1", "yes", "on", ""}:
                verify = True
            else:
                # Строка с путём — это удобный способ задать CA-bundle.
                verify = True
                if not ca_bundle:
                    ca_bundle = verify_raw.strip()
        else:
            verify = bool(verify_raw)

        fingerprint = f"{verify}|{ca_bundle or ''}"
        if not verify:
            context = ssl.create_default_context()
            context.check_hostname = False
            context.verify_mode = ssl.CERT_NONE
            return context, fingerprint

        try:
            if ca_bundle:
                context = ssl.create_default_context(cafile=ca_bundle)
            else:
                context = ssl.create_default_context()
        except (OSError, ssl.SSLError, ValueError) as exc:
            raise LLMConfigError(
                f"Не удалось настроить TLS для {provider} с CA-bundle {ca_bundle!r}: {exc}"
            ) from exc
        return context, fingerprint

    def _invalidate_gigachat_token(self, cache_key: tuple[str, ...]) -> None:
        with self._token_lock:
            self._gigachat_tokens.pop(cache_key, None)

    def _get_gigachat_token(
        self,
        *,
        provider: str,
        auth_key: str,
        auth_scheme: str,
        token_url: str,
        scope: str,
        ttl_seconds: float,
        timeout: float,
        ssl_context: ssl.SSLContext,
        cache_key: tuple[str, ...],
    ) -> str:
        with self._token_lock:
            cached = self._gigachat_tokens.get(cache_key)
            if cached is not None and time.time() < cached.expires_at:
                return cached.value

            headers = {
                "User-Agent": USER_AGENT,
                "Accept": "application/json",
                "Content-Type": "application/x-www-form-urlencoded",
                "RqUID": str(uuid.uuid4()),
                "Authorization": _authorization_header(auth_scheme, auth_key),
            }
            body = urllib.parse.urlencode({"scope": scope}).encode("utf-8")
            data = self._request_json(
                token_url,
                body=body,
                headers=headers,
                timeout=timeout,
                ssl_context=ssl_context,
            )

            token = data.get("access_token")
            if not isinstance(token, str) or not token.strip():
                raise LLMRequestError(
                    f"GigaChat OAuth не вернул access_token для провайдера {provider}."
                )

            now = time.time()
            expires_raw = data.get("expires_at")
            epoch: float | None = None
            if isinstance(expires_raw, (int, float)) and not isinstance(expires_raw, bool):
                epoch = float(expires_raw)
                # Некоторые ответы приходят в миллисекундах.
                if epoch > 10_000_000_000:
                    epoch /= 1000.0

            if epoch is not None:
                margin = min(60.0, max(0.0, (epoch - now) / 2.0))
                expires_at = epoch - margin
            else:
                ttl = max(60.0, float(ttl_seconds))
                expires_at = now + max(1.0, ttl - min(60.0, ttl / 2.0))

            self._gigachat_tokens[cache_key] = _CachedToken(
                value=token.strip(), expires_at=expires_at
            )
            return token.strip()

    def _complete_gigachat(
        self,
        provider: str,
        provider_cfg: Mapping[str, Any],
        messages: list[dict[str, str]],
        model: str | None,
        temperature: float,
        max_tokens: int,
    ) -> LLMResponse:
        base_url = str(provider_cfg.get("base_url") or "").strip()
        if not base_url:
            raise LLMConfigError(f"Для провайдера {provider} не задан base_url.")

        auth = provider_cfg.get("auth")
        auth_cfg: Mapping[str, Any] = auth if isinstance(auth, Mapping) else {}
        token_url = str(
            auth_cfg.get("token_url")
            or "https://ngw.devices.sberbank.ru:9443/api/v2/oauth"
        ).strip()
        auth_key = self._required_secret(
            auth_cfg.get("authorization_key_env"),
            auth_cfg.get("authorization_key"),
            provider,
            "Authorization Key",
        )
        auth_scheme = str(auth_cfg.get("auth_scheme") or "Basic")
        scope = self._gigachat_scope(auth_cfg, self._env)
        try:
            ttl_seconds = float(auth_cfg.get("token_cache_ttl_seconds", 1800))
        except (TypeError, ValueError) as exc:
            raise LLMConfigError(
                "auth.token_cache_ttl_seconds должен быть числом."
            ) from exc

        model_name = self._resolve_model(model, provider_cfg, provider)
        timeout = self._resolve_timeout(provider_cfg)
        extra_headers = self._expand_headers(provider_cfg.get("extra_headers"), provider)
        ssl_context, tls_fingerprint = self._gigachat_tls(provider_cfg, provider)

        key_hash = hashlib.sha256(auth_key.encode("utf-8")).hexdigest()[:16]
        cache_key = (
            token_url,
            scope,
            auth_scheme.lower(),
            key_hash,
            tls_fingerprint,
        )

        url = _join_endpoint(base_url, "chat/completions")
        payload = {
            "model": model_name,
            "messages": messages,
            "temperature": float(temperature),
            "max_tokens": int(max_tokens),
            "stream": False,
        }

        data: dict[str, Any] | None = None
        for attempt in range(2):
            access_token = self._get_gigachat_token(
                provider=provider,
                auth_key=auth_key,
                auth_scheme=auth_scheme,
                token_url=token_url,
                scope=scope,
                ttl_seconds=ttl_seconds,
                timeout=timeout,
                ssl_context=ssl_context,
                cache_key=cache_key,
            )
            headers = self._base_headers(extra_headers)
            headers["Authorization"] = f"Bearer {access_token}"
            try:
                data = self._post_json(
                    url, payload, headers, timeout, ssl_context=ssl_context
                )
                break
            except LLMRequestError as exc:
                # Токен мог быть отозван или истечь раньше срока — обновляем один раз.
                if exc.status_code == 401 and attempt == 0:
                    self._invalidate_gigachat_token(cache_key)
                    continue
                raise

        if data is None:  # pragma: no cover - защита от неполного цикла
            raise LLMRequestError("Не удалось получить ответ GigaChat.")

        usage = data.get("usage") if isinstance(data.get("usage"), Mapping) else {}
        return LLMResponse(
            text=_extract_openai_text(data),
            provider=provider,
            model=model_name,
            mocked=False,
            usage=dict(usage),
        )
