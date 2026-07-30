# UI Redesign — Single Window (design references)

## Что сделано

Полная переработка интерфейса по семи референсам в `design/`:

- единый app shell: sidebar + topbar + page host + status bar
- палитра и токены в `ui/theme.py`
- векторные line-иконки через Pillow в `ui/icons.py`
- отдельные страницы: Дашборд, Консоли, Статистика, Автоматизация, Импорт/экспорт, Логи, Настройки
- бизнес-логика CRM / Octo / CSV / automation / logs сохранена

## Запуск

```bat
python app.py
```

или `run.bat`.

## Скриншоты

`design/screenshots/*.png` — снимок каждой страницы при ~1672×941.
