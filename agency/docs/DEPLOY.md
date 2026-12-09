# Развёртывание на VPS
1. `cp .env.example .env` → впиши `GEMINI_API_KEY`, длинный случайный `DASHBOARD_TOKEN`.
2. `docker compose up -d --build` (порт слушает только 127.0.0.1).
3. Поставь Caddy или nginx с HTTPS (Let's Encrypt) и проксируй домен на `127.0.0.1:8000`. Без HTTPS токен идёт открытым текстом.
4. Проверка: `curl -H "Authorization: Bearer <токен>" https://<домен>/api/state`.
5. В n8n: Credential «Header Auth» (`Authorization: Bearer <токен>`), переменная окружения `AGENCY_URL=https://<домен>`, импорт `docs/n8n_bridge.json`.
Статус: Dockerfile и compose НЕ собирались и НЕ запускались здесь (в этой среде установлен только клиент Docker, демон не запущен); сам сервис без Docker проверен тестами и локальным запуском.
