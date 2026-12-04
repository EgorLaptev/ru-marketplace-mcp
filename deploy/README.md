# Marketplace MCP в Timeweb App Platform

1. Создайте отдельное приложение. Для GitHub Container Registry укажите namespace `EgorLaptev`, образ `ru-marketplace-mcp` и тег из [сборки ветки timeweb](https://github.com/EgorLaptev/ru-marketplace-mcp/actions/workflows/publish-timeweb-image.yml). Для подключения реестра используйте GitHub PAT (classic) с правом `read:packages`. Если Timeweb подключён к GitHub как к источнику кода, можно выбрать репозиторий `EgorLaptev/ru-marketplace-mcp`, ветку `timeweb` и тип Dockerfile. Dockerfile лежит в корне. Порт контейнера — `8000`, путь проверки состояния — `/health`, если это поле доступно.
2. Возьмите адрес нового приложения с дашборда. В GitHub создайте отдельное OAuth App. В поле Homepage URL укажите HTTPS-адрес приложения, а в поле Authorization callback URL укажите этот же адрес с путём `/auth/callback`. Если Timeweb выдаёт адрес после попытки создания, сохраните переменные и повторите деплой после получения адреса.
3. Задайте переменные приложения в Timeweb.

| Имя | Значение |
| --- | --- |
| `MARKETPLACE_OAUTH_BASE_URL` | HTTPS-адрес приложения без пути или завершающего слеша |
| `MARKETPLACE_GITHUB_CLIENT_ID` | Client ID нового GitHub OAuth App |
| `MARKETPLACE_GITHUB_CLIENT_SECRET` | Client secret нового GitHub OAuth App |
| `MARKETPLACE_GITHUB_USER_ID` | Числовой ID GitHub-аккаунта владельца |
| `MARKETPLACE_SOURCES` | Необязательно. Удалите переменную или оставьте пустой, чтобы включить все площадки. |

После деплоя `/health` должен вернуть `200`, а запрос к `/mcp` без входа — `401`. В веб-ChatGPT добавьте пользовательский MCP с URL `https://<домен>/mcp` и выберите OAuth → «Документ метаданных идентификатора клиента (CIMD)». Войдите в GitHub под аккаунтом, чей ID указан в переменных. Для поиска на Яндекс Маркете не нужно отдельно входить в Яндекс.

Детский мир и Циан доступны через отдельные инструменты `detmir_*` и `cian_*`. Полный профиль регистрирует инструменты всех площадок. Для некоторых из них нужен отдельный браузер на сервере. См. [требования площадок](../docs/CDP_SETUP.md).
