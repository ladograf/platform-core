# platform-core

Чистый стартовый каркас коммерческого продукта для автоматизации делопроизводства и работы с документами под Windows. Ядро развивается по модели **Open Core** на базе открытого проекта **OpenCode** (лицензия MIT), работает на CPU и не требует ручной установки Python или GPU: документы обрабатываются локально, а языковые модели подключаются по выбору через российские облачные шлюзы.

> Статус: начальный каркас. Реализованы портативная сборка окружения, локальный санитайзер ПДн, offline-first синхронизация навыков, шаблон конфигурации провайдеров, точки входа и первый демонстрационный навык. Прикладной UI и агентский слой подключаются на следующих этапах.

## Архитектура

```text
launcher/start.bat  launcher/update-skills.bat
              │  запуск только через runtime\python\python.exe
              ▼
runtime/python/  — изолированный embeddable Python + pip + базовые библиотеки
              │
              ▼
core/  — открытое ядро продукта (Open Core, MIT)
 ├─ app.py                   проверка готовности каркаса
 ├─ sanitizer/pii_masker.py  локальное обратимое обезличивание ПДн
 └─ skills_manager/sync.py   offline-first синхронизация навыков
              │                         │
              ▼                         ▼
skills/free | skills/pro | skills/custom   LLM-шлюзы (по выбору пользователя)
```

### 1. Open Core ядро

- **Открытая часть** (`core/`, лицензия MIT) — базовые продуктовые модули: локальная обработка документов, санитайзер ПДн, менеджер навыков, диагностика окружения и интеграционный слой с OpenCode.
- **OpenCode (MIT)** используется как открытая агентская и инструментальная основа. Продуктовая надстройка не скрывает открытое ядро и сохраняет уведомления об авторских правах и текст лицензии OpenCode при распространении сборки.
- **Коммерческая ценность** — платные и корпоративные навыки (`skills-pro`, `org-custom`), отраслевые шаблоны, поддержка и интеграции. Они подключаются модульно и не попадают в публичный репозиторий.
- **Требования к рабочему месту**: Windows 10/11 x64, CPU. Ручная установка Python не нужна; GPU не требуется, так как тяжёлые модели не запускаются локально.

### 2. Встроенный портативный Python

- `scripts/build-portable-win.ps1` скачивает официальный Windows embeddable Python (по умолчанию 3.14.11, архитектура `amd64`), распаковывает его в `runtime/python/`, включает `Lib\site-packages` и `site`, устанавливает `pip` и базовые библиотеки: `python-docx`, `openpyxl`, `pypdf`, `python-pptx`, `requests`, `pydantic`.
- Окружение изолировано от системного Python и не использует пользовательский `site-packages`.
- `launcher/start.bat` и `launcher/update-skills.bat` вызывают скрипты **строго через** `runtime\python\python.exe`. Если окружения ещё нет, launcher автоматически запускает сборку.
- `runtime/` и `runtime/python/` исключены из Git.

### 3. Модульная система навыков

Навык — это каталог с файлом `SKILL.md` (YAML frontmatter + инструкции агенту). Поддерживаются три пространства имён:

| Каталог | Назначение | Источник | Git |
|---|---|---|---|
| `skills/free/` | `skills-free`: бесплатные публичные навыки | каталог `skills/free/` публичного репозитория | отслеживается |
| `skills/pro/` | `skills-pro`: локальные платные навыки | каталог `skills-pro/` приватного репозитория | игнорируется, кроме `.gitkeep` |
| `skills/custom/` | `org-custom`: корпоративные навыки | каталог `org-custom/` приватного репозитория | игнорируется, кроме `.gitkeep` |

- **Offline-first**: во время работы продукт не обращается к сети за навыками — используются уже установленные файлы. Обновление запускается только явно через `launcher/update-skills.bat`.
- **Публичные навыки** загружаются без токена из `DimaNikolaevi4/platform-core` по умолчанию (переопределяется через `.env`).
- **Приватные навыки** загружаются по индивидуальному токену `PLATFORM_SKILLS_TOKEN` из `.env`; токен передаётся только приватному источнику по HTTPS. Без настроенного приватного репозитория или токена приватный шаг пропускается.
- **Устойчивость**: архив распаковывается с защитой от path traversal; каждый каталог заменяется атомарно. При недоступности сети скрипт завершается успешно и оставляет текущий локальный набор нетронутым.

Первый бесплатный навык — `skills/free/docx-template-checker/SKILL.md`: проверка оформления `.docx` по базовым требованиям ГОСТ Р 7.0.97-2025 (поля, шрифт, интервалы, отступы, выравнивание, нумерация).

### 4. Российские LLM-шлюзы

Шаблон `config/providers.example.json` содержит пять провайдеров без реальных ключей. Ключи задаются только через переменные окружения (`.env`) или игнорируемый `config/secrets.json`.

| Провайдер | Протокол в шаблоне | Базовый URL | Переменные окружения |
|---|---|---|---|
| **GigaChat** | `gigachat_oauth`: получение access token по ключу авторизации, затем OpenAI-совместимый Chat Completions | `https://api.giga.chat/v1` | `GIGACHAT_AUTH_KEY`, `GIGACHAT_SCOPE` |
| **YandexGPT** (Yandex AI Studio) | `openai_compatible` | `https://ai.api.cloud.yandex.net/v1` | `YANDEXGPT_API_KEY`, `YANDEXGPT_FOLDER_ID` |
| **Beget ИИ-Шлюз** | `openai_compatible` | `https://api-llm.beget.com/v1` | `BEGET_API_KEY` |
| **ProxyAPI** | `openai_compatible` | `https://api.proxyapi.ru/v1` | `PROXYAPI_API_KEY` |
| **VseGPT** | `openai_compatible` | `https://api.vsegpt.ru/v1` | `VSEGPT_API_KEY` |

- Для GigaChat в шаблоне указан OAuth-адрес `https://ngw.devices.sberbank.ru:9443/api/v2/oauth` и scope по умолчанию `GIGACHAT_API_PERS`.
- Для YandexGPT идентификатор каталога подставляется в заголовок `x-folder-id` через `${YANDEXGPT_FOLDER_ID}`; адаптер должен раскрывать такие подстановки из окружения.
- Идентификаторы моделей в шаблоне — примеры. Проверяйте актуальные названия и условия доступа в кабинете провайдера.
- `config/providers.example.json` — только шаблон. Рабочая копия `config/providers.json` создаётся пользователем; секреты в неё записывать не нужно.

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

Санитайзер — базовый эвристический слой, а не сертифицированная DLP-система. Он не гарантирует обнаружение всех ПДн в свободной форме, таблицах и сканах; для чувствительных документов используйте локальную обработку, инструкции организации и дополнительный контроль.

## Структура репозитория

```text
platform-core/
├─ .gitignore
├─ LICENSE
├─ README.md
├─ config/
│  └─ providers.example.json
├─ core/
│  ├─ __init__.py
│  ├─ app.py
│  ├─ sanitizer/
│  │  ├─ __init__.py
│  │  └─ pii_masker.py
│  └─ skills_manager/
│     ├─ __init__.py
│     └─ sync.py
├─ launcher/
│  ├─ start.bat
│  └─ update-skills.bat
├─ scripts/
│  └─ build-portable-win.ps1
└─ skills/
   ├─ free/
   │  └─ docx-template-checker/
   │     └─ SKILL.md
   ├─ pro/
   │  └─ .gitkeep
   └─ custom/
      └─ .gitkeep
```

Локально после сборки и настройки появляются игнорируемые Git каталоги и файлы: `runtime/python/`, `.env`, `config/secrets.json`, `workspace/`, содержимое `skills/pro/` и `skills/custom/`.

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

3. **Создать рабочую конфигурацию:**

   ```bat
   copy config\providers.example.json config\providers.json
   ```

   Создайте в корне `.env` (не коммитится) с нужными ключами и настройками синхронизации. Для запуска только локальных проверок документов ключи не обязательны.

4. **Обновить навыки** (явный выход в сеть):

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
PLATFORM_SKILLS_PUBLIC_REPO=DimaNikolaevi4/platform-core
PLATFORM_SKILLS_PUBLIC_REF=main

# Приватный репозиторий с каталогами skills-pro/ и org-custom/
PLATFORM_SKILLS_PRIVATE_REPO=
PLATFORM_SKILLS_PRIVATE_REF=main
# Индивидуальный токен только для приватного репозитория
PLATFORM_SKILLS_TOKEN=

# --- Ключи LLM-провайдеров (примеры имён из providers.example.json) ---
BEGET_API_KEY=
PROXYAPI_API_KEY=
VSEGPT_API_KEY=
GIGACHAT_AUTH_KEY=
GIGACHAT_SCOPE=GIGACHAT_API_PERS
YANDEXGPT_API_KEY=
YANDEXGPT_FOLDER_ID=
```

- Переменные окружения процесса имеют приоритет над значениями из `.env`.
- Если публичный репозиторий ещё не опубликован или расположен в другом месте, укажите собственный `owner/repo` либо URL архива.
- Для приватного архива с шаблоном URL можно использовать `{ref}`, например `https://git.example.ru/skills/archive/{ref}.tar.gz`.

## Безопасность и лицензирование

- В репозиторий не попадают секреты (`.env`, `config/secrets.json`), пользовательские документы (`workspace/`), портативное окружение (`runtime/`) и локальные платные/корпоративные навыки (`skills/pro/*`, `skills/custom/*`).
- Токен синхронизации не печатается в логах и не отправляется по незащищённому HTTP (кроме локального `localhost` для отладки).
- Лицензия ядра — MIT, copyright © 2026 Independent Developer (см. `LICENSE`). При распространении сборок, включающих OpenCode или иные MIT-компоненты, сохраняйте их тексты лицензий и уведомления об авторских правах.
