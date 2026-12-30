from __future__ import annotations

import json
import ssl
import tempfile
import threading
import time
import unittest
from dataclasses import fields
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from core.llm.client import (
    LLMClient,
    LLMConfigError,
    LLMRequestError,
)
from core.pipeline.secure_runner import (
    SecureRunResult,
    SkillNotFoundError,
    load_skill,
    read_document_text,
    run_secure_task,
)


class LocalHTTPServer:
    """Мини-сервер для проверки HTTP-протоколов без выхода в интернет."""

    def __init__(self) -> None:
        self.routes: dict[str, list[tuple[int, dict[str, Any]]]] = {}
        self.requests: list[dict[str, Any]] = []
        owner = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self) -> None:  # noqa: N802
                length = int(self.headers.get("Content-Length", "0") or 0)
                raw = self.rfile.read(length) if length else b""
                try:
                    body: Any = json.loads(raw.decode("utf-8")) if raw else {}
                except (UnicodeDecodeError, json.JSONDecodeError):
                    body = raw.decode("utf-8", errors="replace")
                owner.requests.append(
                    {
                        "path": self.path,
                        "headers": {key.lower(): value for key, value in self.headers.items()},
                        "body": body,
                    }
                )
                queue = owner.routes.get(self.path)
                if not queue:
                    payload = json.dumps({"error": {"message": "not found"}}).encode("utf-8")
                    self.send_response(404)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(payload)))
                    self.end_headers()
                    self.wfile.write(payload)
                    return
                status, response = queue.pop(0) if len(queue) > 1 else queue[0]
                payload = json.dumps(response, ensure_ascii=False).encode("utf-8")
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)

            def log_message(self, *args: object) -> None:
                return

        self._httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.port = self._httpd.server_address[1]
        self._thread = threading.Thread(target=self._httpd.serve_forever, daemon=True)
        self._thread.start()

    def url(self, path: str) -> str:
        return f"http://127.0.0.1:{self.port}{path}"

    def add(self, path: str, response: dict[str, Any], status: int = 200) -> None:
        self.routes.setdefault(path, []).append((status, response))

    def requests_to(self, path: str) -> list[dict[str, Any]]:
        return [item for item in self.requests if item["path"] == path]

    def close(self) -> None:
        self._httpd.shutdown()
        self._httpd.server_close()
        self._thread.join(timeout=5)

    def __enter__(self) -> "LocalHTTPServer":
        return self

    def __exit__(self, *args: object) -> None:
        self.close()


def _write_config(tmp: Path, server: LocalHTTPServer) -> Path:
    config = {
        "schema_version": 2,
        "default_provider": "beget",
        "request_timeout_seconds": 5,
        "providers": {
            "beget": {
                "protocol": "openai_compatible",
                "base_url": server.url("/openai/v1"),
                "api_key_env": "TEST_BEGET_KEY",
                "default_model": "test-model",
                "extra_headers": {"X-Folder": "${TEST_FOLDER}"},
            },
            "yandexgpt": {
                "protocol": "yandexgpt_rest",
                "endpoint": server.url("/yandex/completion"),
                "folder_id_env": "TEST_FOLDER",
                "auth": {
                    "mode": "auto",
                    "iam_token_env": "TEST_IAM_TOKEN",
                    "api_key_env": "TEST_YANDEX_KEY",
                },
                "default_model": "yandexgpt/latest",
            },
            "gigachat": {
                "protocol": "gigachat_rest",
                "base_url": server.url("/giga/v1"),
                "auth": {
                    "token_url": server.url("/oauth"),
                    "authorization_key_env": "TEST_GIGA_KEY",
                    "auth_scheme": "Basic",
                    "scope_env": "TEST_GIGA_SCOPE",
                    "token_cache_ttl_seconds": 1800,
                },
                "tls": {"verify": True, "ca_bundle": None},
                "default_model": "GigaChat",
            },
        },
    }
    path = tmp / "providers.json"
    path.write_text(json.dumps(config, ensure_ascii=False), encoding="utf-8")
    return path


def _base_env() -> dict[str, str]:
    return {
        "TEST_BEGET_KEY": "beget-secret-key",
        "TEST_FOLDER": "folder-test",
        "TEST_GIGA_KEY": "giga-auth-key",
        "TEST_GIGA_SCOPE": "GIGACHAT_API_PERS",
        "TEST_YANDEX_KEY": "yandex-api-key",
        "TEST_IAM_TOKEN": "",
    }


def _client(tmp: Path, config_path: Path, env: dict[str, str] | None = None) -> LLMClient:
    merged = _base_env()
    if env:
        merged.update(env)
    return LLMClient(
        config_path=config_path,
        env_path=tmp / "missing.env",
        secrets_path=tmp / "missing-secrets.json",
        env=merged,
        timeout=5,
    )


class LLMClientTests(unittest.TestCase):
    def test_mock_needs_no_config_keys_or_network(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_raw:
            tmp = Path(tmp_raw)
            client = LLMClient(
                provider="mock",
                config_path=tmp / "missing-providers.json",
                env_path=tmp / "missing.env",
                secrets_path=tmp / "missing-secrets.json",
            )
            response = client.complete(
                [
                    {"role": "system", "content": "system"},
                    {"role": "user", "content": "Проверь [[PII_PERSON_001]]"},
                ]
            )
            self.assertTrue(response.mocked)
            self.assertEqual(response.provider, "mock")
            self.assertIn("[[PII_PERSON_001]]", response.text)

            custom = client.complete([{"role": "user", "content": "x"}], mock_response="готово")
            self.assertEqual(custom.text, "готово")

    def test_env_file_and_literal_api_key_sources(self) -> None:
        with LocalHTTPServer() as server, tempfile.TemporaryDirectory() as tmp_raw:
            tmp = Path(tmp_raw)
            server.add(
                "/openai/v1/chat/completions",
                {"choices": [{"message": {"role": "assistant", "content": "ok"}}]},
            )
            config_path = _write_config(tmp, server)
            config = json.loads(config_path.read_text(encoding="utf-8"))
            config["providers"]["beget"]["api_key_env"] = "TEST_FROM_DOTENV"
            config["providers"]["literal"] = {
                "protocol": "openai_compatible",
                "base_url": server.url("/openai/v1"),
                "api_key_env": "TEST_MISSING_ENV",
                "api_key": "literal-key-value",
                "default_model": "literal-model",
            }
            config_path.write_text(json.dumps(config, ensure_ascii=False), encoding="utf-8")
            (tmp / "test.env").write_text(
                'TEST_FROM_DOTENV="dotenv-key-value"\n', encoding="utf-8"
            )
            env = {key: value for key, value in _base_env().items() if key != "TEST_BEGET_KEY"}
            client = LLMClient(
                config_path=config_path,
                env_path=tmp / "test.env",
                secrets_path=tmp / "missing-secrets.json",
                env=env,
                timeout=5,
            )

            client.complete([{"role": "user", "content": "1"}], provider="beget")
            client.complete([{"role": "user", "content": "2"}], provider="literal")
            requests = server.requests_to("/openai/v1/chat/completions")
            self.assertEqual(requests[0]["headers"]["authorization"], "Bearer dotenv-key-value")
            self.assertEqual(requests[1]["headers"]["authorization"], "Bearer literal-key-value")
            self.assertEqual(requests[1]["body"]["model"], "literal-model")

    def test_openai_compatible_custom_path_and_raw_auth(self) -> None:
        with LocalHTTPServer() as server, tempfile.TemporaryDirectory() as tmp_raw:
            tmp = Path(tmp_raw)
            server.add(
                "/gptunnel/v1/chat/completions",
                {"choices": [{"message": {"role": "assistant", "content": "Ответ GPTunneL"}}]},
            )
            config_path = _write_config(tmp, server)
            config = json.loads(config_path.read_text(encoding="utf-8"))
            config["providers"]["gptunnel_like"] = {
                "protocol": "openai_compatible",
                "base_url": server.url("/gptunnel"),
                "chat_completions_path": "/v1/chat/completions",
                "auth_scheme": "raw",
                "api_key_env": "TEST_GPTUNNEL_KEY",
                "default_model": "gpt-6-luna",
            }
            config_path.write_text(json.dumps(config, ensure_ascii=False), encoding="utf-8")
            client = _client(tmp, config_path, env={"TEST_GPTUNNEL_KEY": "gptunnel-secret"})
            response = client.complete(
                [{"role": "user", "content": "Привет"}], provider="gptunnel_like"
            )
            self.assertEqual(response.text, "Ответ GPTunneL")
            self.assertEqual(response.model, "gpt-6-luna")
            request = server.requests_to("/gptunnel/v1/chat/completions")[0]
            self.assertEqual(request["headers"]["authorization"], "gptunnel-secret")
            self.assertEqual(request["body"]["model"], "gpt-6-luna")

    def test_example_providers_config_contains_ladograf_providers(self) -> None:
        config_path = (
            Path(__file__).resolve().parents[1] / "config" / "providers.example.json"
        )
        config = json.loads(config_path.read_text(encoding="utf-8"))
        providers = config["providers"]
        gptunnel = providers["gptunnel"]
        self.assertEqual(gptunnel["base_url"], "https://gptunnel.ru")
        self.assertEqual(gptunnel["api_key_env"], "GPTUNNEL_API_KEY")
        self.assertTrue(gptunnel["capabilities"]["streaming"])
        self.assertTrue(gptunnel["capabilities"]["tool_calling"])
        cloudru = providers["cloudru"]
        self.assertEqual(cloudru["base_url"], "https://foundation-models.api.cloud.ru/v1")
        self.assertEqual(cloudru["protocol"], "openai_compatible")
        for name in ("beget", "proxyapi", "vsegpt", "gptunnel", "cloudru", "gigachat", "yandexgpt"):
            self.assertTrue(providers[name]["onboarding_url"].startswith("https://"), name)

    def test_openai_compatible_gateway(self) -> None:
        with LocalHTTPServer() as server, tempfile.TemporaryDirectory() as tmp_raw:
            tmp = Path(tmp_raw)
            server.add(
                "/openai/v1/chat/completions",
                {
                    "choices": [{"message": {"role": "assistant", "content": "Ответ шлюза"}}],
                    "usage": {"total_tokens": 42},
                },
            )
            config_path = _write_config(tmp, server)
            client = _client(tmp, config_path)
            response = client.complete(
                [{"role": "user", "content": "Привет"}],
                provider="beget",
                temperature=0.1,
                max_tokens=100,
            )
            self.assertEqual(response.text, "Ответ шлюза")
            self.assertEqual(response.provider, "beget")
            self.assertEqual(response.model, "test-model")
            self.assertFalse(response.mocked)
            self.assertEqual(response.usage, {"total_tokens": 42})

            request = server.requests_to("/openai/v1/chat/completions")[0]
            self.assertEqual(request["headers"]["authorization"], "Bearer beget-secret-key")
            self.assertEqual(request["headers"]["x-folder"], "folder-test")
            self.assertEqual(request["body"]["model"], "test-model")
            self.assertEqual(request["body"]["max_tokens"], 100)
            self.assertFalse(request["body"]["stream"])

    def test_yandexgpt_direct_rest_api_key_and_iam(self) -> None:
        with LocalHTTPServer() as server, tempfile.TemporaryDirectory() as tmp_raw:
            tmp = Path(tmp_raw)
            server.add(
                "/yandex/completion",
                {
                    "result": {
                        "alternatives": [
                            {"message": {"role": "assistant", "text": "Ответ YandexGPT"}}
                        ],
                        "usage": {"totalTokens": "12"},
                    }
                },
            )
            config_path = _write_config(tmp, server)

            client = _client(tmp, config_path)
            response = client.complete(
                [
                    {"role": "system", "content": "Системная инструкция"},
                    {"role": "user", "content": "Вопрос"},
                ],
                provider="yandexgpt",
                max_tokens=500,
            )
            self.assertEqual(response.text, "Ответ YandexGPT")
            self.assertEqual(response.provider, "yandexgpt")

            first = server.requests_to("/yandex/completion")[0]
            self.assertEqual(first["headers"]["authorization"], "Bearer yandex-api-key")
            self.assertEqual(first["headers"]["x-folder-id"], "folder-test")
            self.assertEqual(first["body"]["modelUri"], "gpt://folder-test/yandexgpt/latest")
            self.assertEqual(first["body"]["messages"][0], {"role": "system", "text": "Системная инструкция"})
            self.assertEqual(first["body"]["completionOptions"]["maxTokens"], "500")
            self.assertFalse(first["body"]["completionOptions"]["stream"])

            # При наличии обоих секретов режим auto выбирает IAM-токен.
            iam_client = _client(tmp, config_path, env={"TEST_IAM_TOKEN": "iam-token-value"})
            iam_client.complete([{"role": "user", "content": "Вопрос"}], provider="yandexgpt")
            second = server.requests_to("/yandex/completion")[1]
            self.assertEqual(second["headers"]["authorization"], "Bearer iam-token-value")

    def test_gigachat_oauth_token_is_cached_and_reused(self) -> None:
        with LocalHTTPServer() as server, tempfile.TemporaryDirectory() as tmp_raw:
            tmp = Path(tmp_raw)
            server.add(
                "/oauth",
                {"access_token": "access-token-1", "expires_at": int(time.time()) + 1800},
            )
            server.add(
                "/giga/v1/chat/completions",
                {
                    "choices": [
                        {"message": {"role": "assistant", "content": "Ответ GigaChat"}}
                    ]
                },
            )
            config_path = _write_config(tmp, server)
            client = _client(tmp, config_path)
            messages = [{"role": "user", "content": "Привет"}]

            first = client.complete(messages, provider="gigachat")
            second = client.complete(messages, provider="gigachat")
            self.assertEqual(first.text, "Ответ GigaChat")
            self.assertEqual(second.text, "Ответ GigaChat")

            oauth_requests = server.requests_to("/oauth")
            self.assertEqual(len(oauth_requests), 1)
            self.assertEqual(oauth_requests[0]["headers"]["authorization"], "Basic giga-auth-key")
            self.assertTrue(oauth_requests[0]["headers"]["rquid"])
            self.assertEqual(oauth_requests[0]["body"], "scope=GIGACHAT_API_PERS")

            chat_requests = server.requests_to("/giga/v1/chat/completions")
            self.assertEqual(len(chat_requests), 2)
            for request in chat_requests:
                self.assertEqual(request["headers"]["authorization"], "Bearer access-token-1")
                self.assertEqual(request["body"]["model"], "GigaChat")

    def test_gigachat_refreshes_token_after_401(self) -> None:
        with LocalHTTPServer() as server, tempfile.TemporaryDirectory() as tmp_raw:
            tmp = Path(tmp_raw)
            server.add(
                "/oauth",
                {"access_token": "expired-token", "expires_at": int(time.time()) + 1800},
            )
            server.add(
                "/oauth",
                {"access_token": "fresh-token", "expires_at": int(time.time()) + 1800},
            )
            server.add(
                "/giga/v1/chat/completions",
                {"error": {"message": "token expired"}},
                status=401,
            )
            server.add(
                "/giga/v1/chat/completions",
                {"choices": [{"message": {"role": "assistant", "content": "После обновления"}}]},
            )
            config_path = _write_config(tmp, server)
            client = _client(tmp, config_path)
            response = client.complete([{"role": "user", "content": "Привет"}], provider="gigachat")
            self.assertEqual(response.text, "После обновления")
            self.assertEqual(len(server.requests_to("/oauth")), 2)
            chat_requests = server.requests_to("/giga/v1/chat/completions")
            self.assertEqual(chat_requests[0]["headers"]["authorization"], "Bearer expired-token")
            self.assertEqual(chat_requests[1]["headers"]["authorization"], "Bearer fresh-token")

    def test_gigachat_tls_settings_are_configurable(self) -> None:
        with LocalHTTPServer() as server, tempfile.TemporaryDirectory() as tmp_raw:
            tmp = Path(tmp_raw)
            config_path = _write_config(tmp, server)
            client = _client(tmp, config_path)
            context, fingerprint = client._gigachat_tls({"tls": {"verify": False}}, "gigachat")
            self.assertEqual(context.verify_mode, ssl.CERT_NONE)
            self.assertFalse(context.check_hostname)
            self.assertIn("False", fingerprint)

            with self.assertRaises(LLMConfigError):
                client._gigachat_tls(
                    {"tls": {"verify": True, "ca_bundle": str(tmp / "missing-ca.pem")}},
                    "gigachat",
                )

    def test_missing_api_key_raises_config_error_without_secret_value(self) -> None:
        with LocalHTTPServer() as server, tempfile.TemporaryDirectory() as tmp_raw:
            tmp = Path(tmp_raw)
            config_path = _write_config(tmp, server)
            client = _client(tmp, config_path, env={"TEST_BEGET_KEY": ""})
            with self.assertRaises(LLMConfigError) as ctx:
                client.complete([{"role": "user", "content": "x"}], provider="beget")
            self.assertIn("TEST_BEGET_KEY", str(ctx.exception))

    def test_http_error_has_status_code(self) -> None:
        with LocalHTTPServer() as server, tempfile.TemporaryDirectory() as tmp_raw:
            tmp = Path(tmp_raw)
            server.add(
                "/openai/v1/chat/completions",
                {"error": {"message": "unauthorized"}},
                status=401,
            )
            config_path = _write_config(tmp, server)
            client = _client(tmp, config_path)
            with self.assertRaises(LLMRequestError) as ctx:
                client.complete([{"role": "user", "content": "x"}], provider="beget")
            self.assertEqual(ctx.exception.status_code, 401)
            self.assertNotIn("beget-secret-key", str(ctx.exception))


class PipelineTests(unittest.TestCase):
    SENSITIVE = (
        "Иванов Иван Иванович",
        "+7 (999) 123-45-67",
        "ivanov@example.ru",
        "7700000000",
        "123-456-789 00",
        "45 08 № 123456",
        "770-001",
    )
    DOCUMENT_TEXT = (
        "Иванов Иван Иванович, телефон +7 (999) 123-45-67, "
        "email: ivanov@example.ru. ИНН 7700000000, СНИЛС 123-456-789 00, "
        "паспорт: 45 08 № 123456, код подразделения 770-001."
    )

    @staticmethod
    def _make_skill(skills: Path, namespace: str, name: str, marker: str) -> None:
        folder = skills / namespace / name
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "SKILL.md").write_text(
            "---\n"
            f"name: {name}\n"
            "description: Тестовый навык\n"
            "---\n\n"
            f"# Инструкция {marker}\n\n"
            "Проверь текст и верни краткий отчёт.\n",
            encoding="utf-8",
        )

    def test_load_skill_priority_and_validation(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_raw:
            skills = Path(tmp_raw) / "skills"
            self._make_skill(skills, "free", "demo-skill", "FREE")
            self._make_skill(skills, "pro", "demo-skill", "PRO")
            self._make_skill(skills, "custom", "demo-skill", "CUSTOM")

            loaded = load_skill("demo-skill", skills_dir=skills)
            self.assertEqual(loaded.namespace, "custom")
            self.assertIn("CUSTOM", loaded.instructions)
            self.assertNotIn("description:", loaded.instructions)

            import shutil

            shutil.rmtree(skills / "custom" / "demo-skill")
            self.assertEqual(load_skill("demo-skill", skills_dir=skills).namespace, "pro")
            shutil.rmtree(skills / "pro" / "demo-skill")
            self.assertEqual(load_skill("demo-skill", skills_dir=skills).namespace, "free")

            with self.assertRaises(SkillNotFoundError):
                load_skill("../demo-skill", skills_dir=skills)
            with self.assertRaises(SkillNotFoundError):
                load_skill("missing-skill", skills_dir=skills)

    def test_pipeline_masks_before_llm_restores_after_and_audits_safely(self) -> None:
        class RecordingClient(LLMClient):
            def __init__(self, **kwargs: Any) -> None:
                super().__init__(provider="mock", **kwargs)
                self.calls: list[list[dict[str, str]]] = []

            def complete(self, messages: Any, **kwargs: Any) -> Any:
                self.calls.append([dict(item) for item in messages])
                return super().complete(messages, **kwargs)

        with tempfile.TemporaryDirectory() as tmp_raw:
            tmp = Path(tmp_raw)
            skills = tmp / "skills"
            self._make_skill(skills, "free", "demo-skill", "TEST-SKILL")
            workspace = tmp / "workspace"
            recorder = RecordingClient(
                env_path=tmp / "missing.env",
                secrets_path=tmp / "missing-secrets.json",
            )

            result = run_secure_task(
                skill="demo-skill",
                user_text="Проверь приложенный документ.",
                document_text=self.DOCUMENT_TEXT,
                client=recorder,
                skills_dir=skills,
                workspace_dir=workspace,
            )

            self.assertEqual(result.status, "ok")
            self.assertEqual(result.provider, "mock")
            self.assertTrue(result.mocked)
            self.assertEqual(result.masked_entities, len(self.SENSITIVE))
            self.assertEqual(result.restored_replacements, len(self.SENSITIVE))
            self.assertEqual(len(recorder.calls), 1)

            messages = recorder.calls[0]
            self.assertEqual([item["role"] for item in messages], ["system", "user"])
            self.assertIn("TEST-SKILL", messages[0]["content"])
            self.assertIn("[[PII_", messages[0]["content"])
            self.assertEqual(messages[1]["content"], result.masked_context)

            for secret in self.SENSITIVE:
                self.assertNotIn(secret, messages[1]["content"])
                self.assertNotIn(secret, result.masked_context)
                self.assertNotIn(secret, result.masked_response)
                self.assertIn(secret, result.restored_response)

            audit_path = workspace / "audit.log"
            self.assertEqual(result.audit_path, audit_path)
            raw_audit = audit_path.read_text(encoding="utf-8")
            lines = [line for line in raw_audit.splitlines() if line.strip()]
            self.assertEqual(len(lines), 1)
            entry = json.loads(lines[0])
            self.assertEqual(
                set(entry),
                {"timestamp", "skill", "provider", "masked_entities", "status"},
            )
            self.assertEqual(entry["skill"], "demo-skill")
            self.assertEqual(entry["provider"], "mock")
            self.assertEqual(entry["masked_entities"], len(self.SENSITIVE))
            self.assertEqual(entry["status"], "ok")
            self.assertTrue(entry["timestamp"].endswith("Z"))
            for secret in self.SENSITIVE:
                self.assertNotIn(secret, raw_audit)
            self.assertNotIn("Проверь приложенный документ", raw_audit)
            self.assertNotIn("[[PII_", raw_audit)

            # Карта замен не должна возвращаться из пайплайна наружу.
            self.assertNotIn("mapping", {item.name for item in fields(SecureRunResult)})

    def test_pipeline_docx_table_and_error_audit(self) -> None:
        from docx import Document

        class FailingClient(LLMClient):
            def __init__(self, **kwargs: Any) -> None:
                super().__init__(provider="mock", **kwargs)
                self.calls = 0

            def complete(self, messages: Any, **kwargs: Any) -> Any:
                self.calls += 1
                raise LLMRequestError("HTTP 500: тестовая ошибка без данных документа")

        with tempfile.TemporaryDirectory() as tmp_raw:
            tmp = Path(tmp_raw)
            skills = tmp / "skills"
            self._make_skill(skills, "free", "demo-skill", "DOCX")
            workspace = tmp / "workspace"

            docx_path = tmp / "document.docx"
            document = Document()
            document.add_paragraph("Контакт: Иванов Иван Иванович, +7 (999) 123-45-67.")
            table = document.add_table(rows=1, cols=2)
            table.cell(0, 0).text = "Email"
            table.cell(0, 1).text = "ivanov@example.ru"
            document.save(str(docx_path))

            extracted = read_document_text(docx_path)
            self.assertIn("Иванов Иван Иванович", extracted)
            self.assertIn("ivanov@example.ru", extracted)

            client = FailingClient(
                env_path=tmp / "missing.env",
                secrets_path=tmp / "missing-secrets.json",
            )
            with self.assertRaises(LLMRequestError):
                run_secure_task(
                    skill="demo-skill",
                    user_text="Проверь документ.",
                    document_path=docx_path,
                    client=client,
                    skills_dir=skills,
                    workspace_dir=workspace,
                )
            self.assertEqual(client.calls, 1)

            raw_audit = (workspace / "audit.log").read_text(encoding="utf-8")
            entry = json.loads(raw_audit.splitlines()[0])
            self.assertEqual(entry["status"], "error")
            self.assertEqual(entry["masked_entities"], 3)
            for secret in ("Иванов Иван Иванович", "+7 (999) 123-45-67", "ivanov@example.ru"):
                self.assertNotIn(secret, raw_audit)
            self.assertNotIn("[[PII_", raw_audit)


if __name__ == "__main__":
    unittest.main()
