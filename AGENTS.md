# Инструкции для агента OpenCode в platform-core

Этот файл загружается OpenCode автоматически при работе в папке `platform-core`.
Он задаёт обязательные правила запуска скриптов и обработки документов.

## Среда выполнения

- Запускай Python-код только встроенным интерпретатором из корня репозитория:
  `.\runtime\python\python.exe` (PowerShell) или `runtime\python\python.exe` (cmd).
- Не используй системные `python`, `python3`, `py`, не создавай `venv` и не
  устанавливай пакеты в глобальное окружение.
- Если `runtime\python\python.exe` отсутствует, собери окружение:
  `powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\build-portable-win.ps1`.
- Проверка готовности: `.\runtime\python\python.exe -m core.app`.
- Демонстрационный сквозной прогон:
  `.\runtime\python\python.exe -m core.app demo-run --skill docx-template-checker --provider mock`.
- Обновление навыков: `.\launcher\update-skills.bat` (или `--offline` без сети).

## Навыки

- Навыки лежат в `skills/free/` (публичные), `skills/pro/` (платные) и
  `skills/custom/` (корпоративные). Каждый навык — каталог с `SKILL.md`.
- `opencode.json` уже подключает эти каталоги; при необходимости загружай
  подходящий навык через инструмент `skill` по его ID.
- При совпадении имён в пайплайне действует приоритет: `custom` → `pro` → `free`.

## Персональные данные и безопасность

- Не отправляй содержимое документов и персональные данные в облачные LLM
  напрямую. Для задач с документами используй
  `core.pipeline.secure_runner.run_secure_task` или CLI `demo-run`.
- Если пишешь собственный сценарий, маскируй входной текст и документ через
  `core.sanitizer.pii_masker.PiiMasker` до вызова LLM и восстанавливай ответ
  локально. Карту замен нельзя записывать на диск или печатать в чат.
- В `workspace/audit.log` разрешено писать только `timestamp`, `skill`,
  `provider`, `masked_entities`, `status`. Текст документов, ПДн, промпты и
  карту замен в журнал не добавляй.
- Не читай, не печатай и не коммить `.env`, `config/secrets.json`,
  `config/providers.json` с ключами и содержимое `workspace/`.
- `config/providers.example.json` — шаблон без секретов; ключи задаются через
  переменные окружения, `.env` или игнорируемый `config/secrets.json`.

## Проверка изменений

- После изменения Python-кода запускай:
  `.\runtime\python\python.exe -m unittest discover -s tests -v`.
