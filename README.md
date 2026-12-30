# Ладограф (Ladograf)

**Ладограф** — открытая российская десктопная платформа и универсальное ИИ-рабочее пространство — «палочка-выручалочка» для повседневных и рабочих задач. Платформа строится на базе открытого ядра **OpenCode (MIT)** и развивается от Windows-сборки «из коробки» к кроссплатформенной и мобильной экосистеме. Репозиторий `platform-core` содержит открытое ядро платформы.

> **Документы в порядке. Данные — под вашим контролем.**
>
> Ладограф работает локально, не требует ручной установки Python или GPU, а в облачные языковые модели отправляет только обезличенный текст.

## Официальные ресурсы

| Ресурс | Ссылка |
|---|---|
| Официальный сайт | https://ladograf.ru |
| Официальный домен в зоне `.рф` | https://ладограф.рф (`xn--80aaid7aup7a.xn--p1ai`) |
| GitHub Organization | https://github.com/ladograf |
| Открытое ядро платформы (Public) | https://github.com/ladograf/platform-core |
| Профессиональные навыки и шаблоны (Private) | https://github.com/ladograf/skills-pro |

## Миссия

**Ладограф** создаётся как открытое российское ИИ-рабочее пространство, которое помогает человеку решать повседневные и рабочие задачи без технической возни, привязки к одному поставщику ИИ и потери контроля над своими данными.

Три принципа платформы:

- **Открытость.** Ядро развивается под лицензией MIT на базе OpenCode; сообщество и пользователи могут изучать код, предлагать улучшения и создавать собственные навыки.
- **Безопасность данных.** Персональные данные обрабатываются локально и маскируются до отправки в облако; исходные значения остаются на компьютере пользователя.
- **Свобода выбора.** Пользователь сам выбирает российского LLM-провайдера, использует собственный API-ключ или локальный режим без сети. Обязательная подписка на платформу не требуется.

Перспектива развития — единая экосистема: Windows-десктоп сегодня, кроссплатформенный клиент для Linux и macOS и мобильный компаньон в следующих версиях.

## Ключевые возможности

### Уже в ядре — из коробки

- **Единый ИИ-центр для документов и файлов.** Обработка документов Word через безопасный пайплайн, библиотеки для Excel, PDF и презентаций, извлечение текста из `.docx` (абзацы, таблицы, колонтитулы), локальные файлы и рабочие материалы в одном пространстве.
- **Встроенный портативный Python.** Изолированное окружение Windows embeddable Python с `pip` и базовыми библиотеками (`python-docx`, `openpyxl`, `pypdf`, `python-pptx`, `requests`, `pydantic`). Не требует установки Python в систему и не использует GPU.
- **Локальное обезличивание ПДн.** Санитайзер находит и заменяет ФИО, телефоны, email, ИНН, СНИЛС и паспортные данные на маркеры до вызова LLM, а после ответа восстанавливает исходные значения локально. Это практическая основа для бережной работы с персональными данными в контуре **152-ФЗ**.
- **Свободный выбор российских LLM-провайдеров.** GigaChat, YandexGPT, Beget ИИ-Шлюз, ProxyAPI, VseGPT, GPTunneL, Cloud.ru Foundation Models и локальный `mock`. Без навязывания одного поставщика и без обязательной подписки на платформу.
- **Модульные навыки.** Бесплатные публичные (`skills-free`), расширенные профессиональные (`skills-pro`) и корпоративные (`org-custom`) навыки в формате `SKILL.md` с offline-first обновлением.
- **Интеграция с OpenCode.** Агент автоматически видит навыки проекта, подключает `opencode.json` и `AGENTS.md` и запускает Python только через встроенный `runtime\python\python.exe`.
- **Аудит без ПДн.** Журнал `workspace/audit.log` фиксирует только время, навык, провайдера, количество замаскированных сущностей и статус — без текста документов и персональных данных.

### В развитии

- **Режим рабочего пространства / лаунчера ярлыков и команд поверх Windows** — быстрый доступ к сценариям, документам, папкам и командам из единой панели Ладограф.
- **Автоматизация действий в браузере** — сценарии работы с сайтами и веб-сервисами под управлением пользователя.
- **Кроссплатформенный клиент (Linux / macOS)** и **мобильный компаньон** для синхронизации сценариев и задач.

## Дорожная карта (Roadmap)

### Этап 1. Windows-сборка «из коробки»

- Готовая Windows-сборка с портативным Python и лаунчерами без ручной настройки окружения.
- Работа с документами и локальными файлами: чтение, проверка оформления, обработка через ИИ-пайплайн.
- Локальный санитайзер ПДн с обязательным маскированием до облака и восстановлением после ответа.
- Быстрое подключение российских облачных провайдеров и единых OpenAI-совместимых LLM-шлюзов (включая GPTunneL и Cloud.ru Foundation Models), свободный выбор провайдера и собственного ключа.
- Модульные навыки, аудит без ПДн и интеграция с OpenCode.

### Этап 2. Рабочее пространство и автоматизация

- Режим рабочего пространства / лаунчера ярлыков и команд поверх ОС: сценарии, быстрые действия, доступ к документам и инструментам из одного окна.
- Автоматизация действий в браузере: повторяемые операции, заполнение форм и работа с веб-сервисами под контролем пользователя.

### Этап 3. Кроссплатформенная и мобильная экосистема

- Кроссплатформенный клиент для Linux и macOS.
- Мобильный компаньон: доступ к сценариям, задачам и результатам обработки документов с телефона.

## Архитектура

```text
launcher/*.bat   OpenCode (opencode.json + AGENTS.md)
        │                     │
        └──────────┬──────────┘
                   ▼  только runtime\python\python.exe
runtime/python/  — изолированный embeddable Python + pip + базовые библиотеки
                   │
                   ▼
core/  — открытое ядро платформы Ладограф (Open Core, MIT)
 ├─ app.py                       проверка окружения + CLI demo-run
 ├─ llm/client.py                OpenAI-compatible / YandexGPT REST / GigaChat REST / mock
 ├─ sanitizer/pii_masker.py      локальное обратимое обезличивание ПДн
 ├─ pipeline/secure_runner.py    навык → маскирование → LLM → восстановление → аудит
 └─ skills_manager/sync.py       offline-first синхронизация навыков
                   │
         ┌─────────┴──────────┐
         ▼                    ▼
skills/free | pro | custom   workspace/audit.log (без ПДн и текста документов)
```

### 1. Open Core ядро

- **Открытая часть** (`core/`, лицензия MIT) — базовые продуктовые модули: локальная обработка документов, санитайзер ПДн, LLM-клиент, безопасный пайплайн, менеджер навыков, диагностика окружения и интеграционный слой с OpenCode.
- **OpenCode (MIT)** используется как открытая агентская и инструментальная основа. Продуктовая надстройка не скрывает открытое ядро и сохраняет уведомления об авторских правах и текст лицензии OpenCode при распространении сборки.
- **Профессиональные и корпоративные навыки** (`skills-pro`, `org-custom`) подключаются по желанию и не являются обязательными для работы открытого ядра.
- **Требования к рабочему месту**: Windows 10/11 x64, CPU. Ручная установка Python не нужна; GPU не требуется, так как тяжёлые модели не запускаются локально.

### 2. Встроенный портативный Python

- `scripts/build-portable-win.ps1` скачивает официальный Windows embeddable Python (по умолчанию 3.14.11, архитектура `amd64`), распаковывает его в `runtime/python/`, настраивает `._pth` (site-packages, `site` и корень проекта `..\..`), устанавливает `pip` и базовые библиотеки: `python-docx`, `openpyxl`, `pypdf`, `python-pptx`, `requests`, `pydantic`.
- Корень проекта в `._pth` позволяет запускать модули из встроенного runtime: `.\runtime\python\python.exe -m core.app demo-run ...`.
- Окружение изолировано от системного Python и не использует пользовательский `site-packages`.
- `launcher/start.bat` и `launcher/update-skills.bat` вызывают скрипты **строго через** `runtime\python\python.exe`. Если окружения ещё нет, launcher автоматически запускает сборку.
- `runtime/` и `runtime/python/` исключены из Git.

### 3. Модульная система навыков

Навык — это каталог с файлом `SKILL.md` (YAML frontmatter + инструкции агенту). Поддерживаются три пространства имён:

| Каталог | Назначение | Источник | Git |
|---|---|---|---|
| `skills/free/` | `skills-free`: бесплатные публичные навыки | каталог `skills/free/` репозитория https://github.com/ladograf/platform-core | отслеживается |
| `skills/pro/` | `skills-pro`: расширенные профессиональные навыки | каталог `skills-pro/` репозитория https://github.com/ladograf/skills-pro | игнорируется, кроме `.gitkeep` |
| `skills/custom/` | `org-custom`: корпоративные и пользовательские навыки | каталог `org-custom/` репозитория https://github.com/ladograf/skills-pro | игнорируется, кроме `.gitkeep` |

- **Offline-first**: во время работы продукт не обращается к сети за навыками — используются уже установленные файлы. Обновление запускается только явно через `launcher/update-skills.bat`.
- **Публичные навыки** загружаются без токена из `ladograf/platform-core` (официальный репозиторий по умолчанию, переопределяется через `.env`).
- **Приватные навыки** загружаются из `ladograf/skills-pro` по индивидуальному токену `PLATFORM_SKILLS_TOKEN` из `.env`; токен передаётся только приватному источнику по HTTPS. Без токена приватный шаг пропускается.
- **Устойчивость**: архив распаковывается с защитой от path traversal; каждый каталог заменяется атомарно. При недоступности сети скрипт завершается успешно и оставляет текущий локальный набор нетронутым.
- **Приоритет при совпадении имён** в пайплайне и OpenCode: `skills/custom` → `skills/pro` → `skills/free`.

Первый бесплатный навык — `skills/free/docx-template-checker/SKILL.md`: проверка оформления `.docx` по базовым требованиям ГОСТ Р 7.0.97-2025 (поля, шрифт, интервалы, отступы, выравнивание, нумерация).

### 4. Единый слой российских LLM API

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

Особенности клиента:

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

Пример использования:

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

### 5. Встроенный локальный санитайзер ПДн

`core/sanitizer/pii_masker.py` — модуль без внешних зависимостей для обратимого обезличивания текста **до** отправки в облачный API:

- находит регулярными выражениями email, телефоны, ИНН, СНИЛС, паспортные данные (серия/номер и код подразделения), ФИО в полном формате и с инициалами;
- поддерживает произвольный словарь замен для организаций, адресов и иных сущностей (`custom_terms`);
- заменяет значения на маркеры вида `[[PII_PERSON_001]]`, `[[PII_PHONE_001]]`, `[[PII_EMAIL_001]]`, `[[PII_PASSPORT_001]]`, `[[PII_ORG_001]]`;
- возвращает карту `маркер → исходное значение`, которая остаётся локально и позволяет восстановить ответ модели в готовом документе.

```python
from core.sanitizer.pii_masker import PiiMasker

masker = PiiMasker(custom_terms={"ООО «Ромашка»": "ORG"})
result = masker.mask(text)

# В облачный API отправляем только result.masked_text.
# result.mapping остаётся на локальной машине.
answer_from_llm = "..."
final_text = result.restore(answer_from_llm)  # или masker.restore(answer, result.mapping)
```

Демонстрация: `runtime\python\python.exe core\sanitizer\pii_masker.py --demo`.

Санитайзер — базовый эвристический слой, а не сертифицированная DLP-система. Он не гарантирует обнаружение всех ПДн в свободной форме, таблицах и сканах; для чувствительных документов используйте локальную обработку, инструкции организации и дополнительный контроль. Инструменты платформы помогают выстроить бережную работу с ПДн, но не заменяют юридическую оценку и организационные меры по 152-ФЗ.

### 6. Сквозной PII-безопасный пайплайн

`core/pipeline/secure_runner.py` выполняет задачу по циклу:

1. Загружает инструкции выбранного навыка из `skills/custom`, `skills/pro` или `skills/free` (`load_skill`).
2. Извлекает текст `.docx` (абзацы, таблицы, колонтитулы) и объединяет с задачей пользователя.
3. Локально маскирует весь контекст через `PiiMasker`; карта замен остаётся только в памяти сессии и не возвращается из функции.
4. Отправляет в `LLMClient` строго обезличенный контекст вместе с инструкциями навыка и служебным требованием не изменять маркеры.
5. Локально восстанавливает исходные значения в ответе модели.
6. Пишет в `workspace/audit.log` JSON-строку только с полями `timestamp`, `skill`, `provider`, `masked_entities`, `status`.

```python
from core.pipeline.secure_runner import run_secure_task

result = run_secure_task(
    skill="docx-template-checker",
    user_text="Проверь оформление документа.",
    document_path="workspace/incoming/prikaz.docx",
    provider="beget",  # или "mock" для локального теста
)
# result.masked_context / result.masked_response — без ПДн;
# result.restored_response — итог с восстановленными ПДн (хранить локально).
```

Пример строки аудита (без ПДн и текста документа):

```json
{"timestamp": "2026-12-28T17:38:44Z", "skill": "docx-template-checker", "provider": "mock", "masked_entities": 9, "status": "ok"}
```

- `masked_entities` — количество уникальных замаскированных сущностей (маркеров) в контексте.
- `status` — `"ok"` или `"error"`; при ошибке LLM в журнал также не попадают текст исключения и данные документа.
- Каталог `workspace/` полностью игнорируется Git, включая `audit.log` и результаты демо-прогона.

### 7. Интеграция с OpenCode

- В корне репозитория создан `opencode.json` (схема OpenCode V2), который подключает каталоги навыков `./skills/free`, `./skills/pro`, `./skills/custom`. Агент автоматически видит и может загружать `docx-template-checker` и остальные навыки.
- `AGENTS.md` в корне автоматически загружается OpenCode и требует запускать Python-скрипты только через `.\runtime\python\python.exe`, использовать `core.pipeline.secure_runner.run_secure_task` для документов с ПДн и не коммитить секреты и `workspace/`.
- `launcher/start.bat` и `launcher/update-skills.bat` остаются точками входа для пользователя Windows.

## Структура репозитория

```text
platform-core/
├─ .gitignore
├─ AGENTS.md
├─ LICENSE
├─ README.md
├─ opencode.json
├─ config/
│  └─ providers.example.json
├─ core/
│  ├─ __init__.py
│  ├─ app.py
│  ├─ llm/
│  │  ├─ __init__.py
│  │  └─ client.py
│  ├─ sanitizer/
│  │  ├─ __init__.py
│  │  └─ pii_masker.py
│  ├─ pipeline/
│  │  ├─ __init__.py
│  │  └─ secure_runner.py
│  └─ skills_manager/
│     ├─ __init__.py
│     └─ sync.py
├─ launcher/
│  ├─ start.bat
│  └─ update-skills.bat
├─ scripts/
│  └─ build-portable-win.ps1
├─ skills/
│  ├─ free/
│  │  └─ docx-template-checker/
│  │     └─ SKILL.md
│  ├─ pro/
│  │  └─ .gitkeep
│  └─ custom/
│     └─ .gitkeep
└─ tests/
   └─ test_llm_pipeline.py
```

Локально после сборки, настройки и прогонов появляются игнорируемые Git файлы и каталоги: `runtime/python/`, `.env`, `config/providers.json`, `config/secrets.json`, `workspace/`, содержимое `skills/pro/` и `skills/custom/`.

## Быстрый старт

Требования: Windows 10/11 x64, PowerShell 5.1+ и доступ в интернет только на этапе первой сборки/обновления. Системный Python не нужен.

1. **Собрать портативное окружение** (или просто запустить `launcher\start.bat` — он сделает это сам):

   ```powershell
   powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\build-portable-win.ps1
   ```

   Пересборка: добавьте `-Force`. Другая версия Python: `-PythonVersion 3.13.12` (при наличии официального embeddable-архива).

2. **Проверить готовность каркаса:**

   ```bat
   launcher\start.bat
   ```

   Или напрямую: `.\runtime\python\python.exe -m core.app`.

3. **Выполнить демонстрационный сквозной прогон (mock, без сети и ключей):**

   ```powershell
   .\runtime\python\python.exe -m core.app demo-run --skill docx-template-checker --provider mock
   ```

   Команда создаёт `workspace/demo-run/demo-input.docx`, маскирует ПДн, получает mock-ответ, локально восстанавливает данные, сохраняет `workspace/demo-run/restored-response.txt` и добавляет запись в `workspace/audit.log`. В консоль выводятся только метаданные, без ПДн.

4. **Создать рабочую конфигурацию провайдеров:**

   ```bat
   copy config\providers.example.json config\providers.json
   ```

   Создайте в корне `.env` (не коммитится) с нужными ключами и настройками синхронизации. Для запуска только локальных проверок и `mock` ключи не обязательны.

5. **Обновить навыки** (явный выход в сеть):

   ```bat
   launcher\update-skills.bat
   ```

   Только посмотреть локальный набор без сети:

   ```bat
   launcher\update-skills.bat --offline
   ```

## Настройка `.env`

```dotenv
# --- Синхронизация навыков ---
# Публичный источник: owner/repo или прямой URL tar.gz-архива (можно с {ref})
PLATFORM_SKILLS_PUBLIC_REPO=ladograf/platform-core
PLATFORM_SKILLS_PUBLIC_REF=main

# Приватный репозиторий с каталогами skills-pro/ и org-custom/
PLATFORM_SKILLS_PRIVATE_REPO=ladograf/skills-pro
PLATFORM_SKILLS_PRIVATE_REF=main
# Индивидуальный токен только для приватного репозитория
PLATFORM_SKILLS_TOKEN=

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

- Переменные окружения процесса имеют приоритет над значениями из `.env`; `config/secrets.json` (JSON-объект `{"ENV_NAME": "value"}`) используется как локальный fallback и игнорируется Git.
- Официальные репозитории организации `ladograf` используются по умолчанию; при необходимости их можно переопределить в `.env`.
- Для приватного архива с шаблоном URL можно использовать `{ref}`, например `https://git.example.ru/skills/archive/{ref}.tar.gz`.
- Ссылки `onboarding_url` в `config/providers.example.json` ведут на официальные страницы провайдеров, где можно зарегистрироваться и получить собственный API-ключ.

## Проверка

```powershell
# Модульные тесты LLM-клиента и безопасного пайплайна (локальные HTTP-заглушки, без интернета)
.\runtime\python\python.exe -m unittest discover -s tests -v

# Демонстрационный прогон
.\runtime\python\python.exe -m core.app demo-run --skill docx-template-checker --provider mock

# Проверка, что в audit.log нет ПДн и текста документа
Get-Content .\workspace\audit.log
```

## Безопасность и лицензирование

- В репозиторий не попадают секреты (`.env`, `config/secrets.json`, локальный `config/providers.json` с ключами), пользовательские документы (`workspace/`), портативное окружение (`runtime/`) и локальные профессиональные/корпоративные навыки (`skills/pro/*`, `skills/custom/*`).
- Токен синхронизации не печатается в логах и не отправляется по незащищённому HTTP (кроме локального `localhost` для отладки).
- В облачные LLM уходит только обезличенный контекст; карта замен не сохраняется на диск и не записывается в `audit.log`.
- Лицензия ядра — MIT, copyright © 2026 Independent Developer (см. `LICENSE`). При распространении сборок, включающих OpenCode или иные MIT-компоненты, сохраняйте их тексты лицензий и уведомления об авторских правах.

---

**Ладограф (Ladograf)** · https://ladograf.ru · https://ладограф.рф · https://github.com/ladograf
