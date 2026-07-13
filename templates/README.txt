Папка templates/ — шаблоны для автозалития Google Play Console.

Структура:
  templates/<packageName>/automation_config.json  — конфиг для кнопки «Загрузить шаблон»
  templates/<packageName>/CHECKLIST.md            — что проверить перед запуском

Создание шаблона через Cursor:
  1. Откройте новый чат в Cursor.
  2. Прикрепите Android-проект (@папка) и этот репозиторий (gplay_automation_suite-main).
  3. Вставьте текст из PROMPT-autozaliv-template.txt.
  4. Дождитесь создания папки templates/<packageName>/.
