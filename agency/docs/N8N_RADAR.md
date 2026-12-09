# Подключение Радара (n8n) к Agency

Нужен токен: `DASHBOARD_TOKEN` из `.env` сервера. Храни его в **Credential** n8n (Header Auth: `Authorization` = `Bearer <токен>`), не в нодах.

## 1. Подтянуть реестр и факты в промпт Gemini-специалиста
Две ноды HTTP Request (GET) перед специалистом:
- `https://<сервер>/api/services?format=prompt` → поле `prompt` вставить в системный промпт как «что мы умеем».
- `https://<сервер>/api/facts` → поле `prompt` вставить как «что можно утверждать в отклике».

Это закрывает выдумки в откликах и откликов на то, чего мы не делаем.

## 2. Отправить найденный проект в Agency
HTTP Request, POST, JSON на `https://<сервер>/api/jobs`:
```json
{"source":"freelancehunt","ext_id":"{{$json.id}}","title":"{{$json.name}}","description":"{{$json.description}}","budget":"{{$json.budget}} {{$json.currency}}"}
```
Ответ: `status` = `not_our_profile` (пропустить) или `triage` (главный агент оценивает; результат смотри на дашборде). Повторная отправка того же `ext_id` дубль не создаёт.

## Что делать с автоотправкой
Пока не проверены вручную 20–30 живых откликов, держи Auto Bid Gate выключенным: только карточки в Telegram на ручную проверку. Правила автоматизации площадок (Freelancehunt, Upwork) проверь отдельно: я их не читал.
