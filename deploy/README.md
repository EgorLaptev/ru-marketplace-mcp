# Marketplace MCP в Docker

1. Соберите образ из корня репозитория командой `docker build -t marketplace-mcp .` или возьмите готовый образ `ghcr.io/egorlaptev/ru-marketplace-mcp:<SHA>`. Тег совпадает с полным хешем коммита из [сборки ветки main](https://github.com/EgorLaptev/ru-marketplace-mcp/actions/workflows/publish-image.yml).
2. Настройте внешний HTTPS-адрес для порта контейнера `8000`. Например, для обратного прокси на том же сервере опубликуйте порт на `127.0.0.1:8000`.
3. Создайте GitHub OAuth App. В поле Homepage URL укажите HTTPS-адрес приложения, а в Authorization callback URL — тот же адрес с путём `/auth/callback`.
4. Передайте переменные окружения при запуске контейнера. По умолчанию Docker запускает [deploy/server.py](server.py).

| Имя | Значение |
| --- | --- |
| `MARKETPLACE_OAUTH_BASE_URL` | HTTPS-адрес приложения без пути или завершающего слеша |
| `MARKETPLACE_GITHUB_CLIENT_ID` | Client ID нового GitHub OAuth App |
| `MARKETPLACE_GITHUB_CLIENT_SECRET` | Client secret нового GitHub OAuth App |
| `MARKETPLACE_GITHUB_USER_ID` | Числовой ID GitHub-аккаунта владельца |
| `MARKETPLACE_SOURCES` | Необязательно. Удалите переменную или оставьте пустой, чтобы включить все площадки. |

После деплоя `/health` должен вернуть `200`, а запрос к `/mcp` без входа — `401`. В веб-ChatGPT добавьте пользовательский MCP с URL `https://<домен>/mcp` и выберите OAuth → «Документ метаданных идентификатора клиента (CIMD)». Войдите в GitHub под аккаунтом, чей ID указан в переменных. Для поиска на Яндекс Маркете не нужно отдельно входить в Яндекс.

Детский мир и Циан доступны через отдельные инструменты `detmir_*` и `cian_*`. Полный профиль регистрирует инструменты всех площадок. Для некоторых из них нужен отдельный браузер на сервере. См. [требования площадок](../docs/CDP_SETUP.md).
