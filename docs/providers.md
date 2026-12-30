# Подключение LLM-провайдеров в Ладограф

Техническая инструкция по настройке облачных моделей и API-шлюзов в открытом ядре **Ладограф (Ladograf)**. Обзор продукта, миссия и дорожная карта находятся в [README.md](../README.md).

## Единый слой российских LLM API

`core/llm/client.py` реализован только на стандартной библиотеке Python (без тяжёлых SDK). Конфигурация берётся из `config/providers.json`, а если его нет — из `config/providers.example.json`.

| Провайдер | Протокол | Адрес | Секреты и параметры |
|---|---|---|---|
| **Beget ИИ-Шлюз** | `openai_compatible` | `https://api-llm.beget.com/v1` | `BEGET_API_KEY` |
| **ProxyAPI** | `openai_compatible` | `https://api.proxyapi.ru/v1` | `PROXYAPI_API_KEY` |
| **VseGPT** | `openai_compatible` | `https://api.vsegpt.ru/v1` | `VSEGPT_API_KEY` |
| **GPTunneL** | `openai_compatible` | `https://gptunnel.ru` (чат: `/v1/chat/completions`) | `GPTUNNEL_API_KEY`; поддерживает streaming и tool calling |
| **Cloud.ru Foundation Models** | `openai_compatible` | `https://foundation-models.api.cloud.ru/v1` | `CLOUDRU_API_KEY` |
| **YandexGPT** | `yandexgpt_rest` — прямой REST | `https://llm.api.cloud.yandex.net/foundationModels/v1/completion` | `YANDEXGPT_FOLDER_ID`, `YANDEX_IAM_TOKEN` или `YANDEXGPT_API_KEY` |
| **GigaChat** | `gigachat_rest` — OAuth + REST | `https://api.giga.chat/v1`, OAuth: `https://ngw.devices.sberbank.ru:9443/api/v2/oauth` | `GIGACHAT_AUTH_KEY`, `GIGACHAT_SCOPE`, `GIGACHAT_CA_BUNDLE` |
| **mock** | локальный | без сети | не требует ключей и конфигурации |

### Особенности клиента

- **OpenAI-compatible**: настраиваемые `base_url`, `api_key_env` (или явное поле `api_key` в локальном `providers.json`), `chat_completions_path` (нестандартный путь, например `/v1/chat/completions`), `auth_scheme` (`Bearer` по умолчанию или `raw` — ключ без префикса, как у GPTunneL), `default_model`, `extra_headers` с подстановкой `${ENV_VAR}`. Запрос по умолчанию идёт на `{base_url}/chat/completions`.
- **GPTunneL**: базовый URL `https://gptunnel.ru`, путь чата `/v1/chat/completions`, ключ `GPTUNNEL_API_KEY`; в шаблоне отмечены возможности `streaming` и `tool_calling`.
- **Cloud.ru Foundation Models**: OpenAI-совместимый endpoint `https://foundation-models.api.cloud.ru/v1`, ключ `CLOUDRU_API_KEY`; примеры моделей — `ai-sage/GigaChat3-10B-A1.8B`, `GigaChat/GigaChat-3-Pro`.
- **`onboarding_url`**: необязательное поле у каждого облачного провайдера — официальная ссылка на регистрацию или получение ключа в кабинете. Помогает интерфейсу быстро довести пользователя до подключения выбранного сервиса.
- **YandexGPT**: прямой REST-запрос с `modelUri = gpt://<folder_id>/<model>`, `x-folder-id` и `Authorization: Bearer <токен>`. Режим `auth.mode`:
  - `auto` — использовать IAM-токен, если он задан, иначе API-ключ;
  - `iam_token` — только `YANDEX_IAM_TOKEN`;
  - `api_key` — только `YANDEXGPT_API_KEY`.
- **GigaChat**: получает `access_token` по Authorization Key (заголовки `Authorization`, `RqUID`, тело `scope=...`), кэширует токен в памяти до истечения срока (с запасом) и переиспользует его между запросами. При HTTP 401 токен сбрасывается и запрашивается один раз заново. Схема (`auth_scheme`, по умолчанию `Basic`) настраивается; ключ с готовым префиксом `Basic ...` или `Bearer ...` передаётся как есть.
- **TLS-сертификаты Минцифры для GigaChat**: блок `tls` в конфиге провайдера:
  - `verify: true` — проверять TLS (по умолчанию, системные корни);
  - `ca_bundle_env: "GIGACHAT_CA_BUNDLE"` или `ca_bundle: "C:\\certs\\minsifry-ca.pem"` — использовать PEM-файл с корневыми сертификатами Минцифры (при необходимости вместе с системными) для OAuth и API-запросов;
  - `verify: false` — отключить проверку сертификата (только для отладки или доверенного контура, снижает безопасность).
- **mock**: возвращает детерминированный ответ с полученным обезличенным контекстом, не обращается к сети и не требует ключей. Используется для тестов и `demo-run`.
- Ключи не выводятся в сообщениях об ошибках. Источники секретов: переменные окружения процесса → `.env` → `config/secrets.json` → явное поле в локальном `config/providers.json`.

### Пример использования

```python
from core.llm.client import LLMClient

client = LLMClient(provider="beget")  # или "gigachat", "yandexgpt", "proxyapi", "vsegpt", "gptunnel", "cloudru", "mock"
response = client.complete([
    {"role": "system", "content": "Ты помощник делопроизводителя."},
    {"role": "user", "content": "Проверь обезличенный текст."},
])
print(response.text)
```

Идентификаторы моделей в `config/providers.example.json` — примеры. Проверяйте актуальные названия и условия доступа в кабинете провайдера. Секреты в `config/providers.json` записывать не рекомендуется.

### Пример для YandexGPT и GigaChat

```python
from core.llm.client import LLMClient

yandex = LLMClient(provider="yandexgpt")
answer_yandex = yandex.complete([
    {"role": "user", "content": "Сделай краткое резюме обезличенного текста."},
])

gigachat = LLMClient(provider="gigachat")
answer_gigachat = gigachat.complete([
    {"role": "system", "content": "Ты помощник делопроизводителя."},
    {"role": "user", "content": "Проверь обезличенный текст."},
])
```

Перед реальными запросами убедитесь, что в `.env` или `config/secrets.json` заданы ключи выбранного провайдера, а для YandexGPT — `YANDEXGPT_FOLDER_ID`. Для первого локального запуска без ключей используйте `provider="mock"`.

## Переменные окружения провайдеров

Создайте `.env` в корне проекта (файл игнорируется Git) или используйте переменные окружения процесса. Для локального fallback можно применять `config/secrets.json` в формате `{"ENV_NAME": "value"}`.

```dotenv
# --- OpenAI-compatible шлюзы ---
BEGET_API_KEY=
PROXYAPI_API_KEY=
VSEGPT_API_KEY=
GPTUNNEL_API_KEY=
CLOUDRU_API_KEY=

# --- YandexGPT (прямой REST) ---
YANDEXGPT_FOLDER_ID=
YANDEXGPT_API_KEY=
# IAM-токен имеет приоритет над API-ключом при auth.mode=auto
YANDEX_IAM_TOKEN=

# --- GigaChat (OAuth + REST) ---
GIGACHAT_AUTH_KEY=
GIGACHAT_SCOPE=GIGACHAT_API_PERS
# Путь к PEM-файлу с корневыми сертификатами Минцифры (необязательно)
GIGACHAT_CA_BUNDLE=
```

- Переменные окружения процесса имеют приоритет над значениями из `.env`; `config/secrets.json` используется как локальный fallback и игнорируется Git.
- Ссылки `onboarding_url` в `config/providers.example.json` ведут на официальные страницы провайдеров, где можно зарегистрироваться и получить собственный API-ключ.
- Для настройки рабочей копии конфигурации скопируйте `config/providers.example.json` в `config/providers.json` и при необходимости измените модели или список провайдеров.

## См. также

- [README.md](../README.md) — обзор платформы, миссия и дорожная карта.
- [config/providers.example.json](../config/providers.example.json) — шаблон конфигурации без секретов.
- [core/llm/client.py](../core/llm/client.py) — реализация единого клиента.

---

**Ладограф (Ladograf)** · https://ladograf.ru · https://ладограф.рф · https://github.com/ladograf
