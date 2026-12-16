<div align="center">
  <img src="static/gprs.svg" width="142" alt="GPRS club">
  <h1>GPRS club</h1>
  <p>Русскоязычный WAP-портал для кнопочных телефонов, смартфонов и ПК</p>
  <p><a href="docs/vds.md">VDS с Nginx</a> · <a href="docs/deploy.md">Автономный VPS</a> · <a href="docs/phones.md">Настройка телефонов</a> · <a href="docs/import.md">Загрузка контента</a></p>
</div>

| Siemens ME45 · WML | Sony Ericsson K790 · XHTML-MP | HTML |
| :---: | :---: | :---: |
| <img src="docs/gprs-club/me45.png" width="240" alt="Монохромное меню с иконками"><br><br><img src="docs/gprs-club/me45-picture.png" width="240" alt="Генератор логотипов оператора"> | <img src="docs/gprs-club/k790-home.png" width="240" alt="Главная WAP 2.0 в вишнёвой теме"> | <img src="docs/gprs-club/modern.png" width="240" alt="Каталог загрузок в HTML"> |
| `/?v=w` | `/?v=x` | `/?v=h` |

[Основной сайт](https://gprs-club.ru/) открывается в HTML, [мобильный](http://wap.gprs-club.ru/) — в WAP 2.0. Для Kannel используйте [WML](http://wap.gprs-club.ru/?v=w). Переключатель версий находится внизу страницы.

WML показан по реальной разметке и WBMP в области 96×54. XHTML-MP снят в браузере при ширине 240 пикселей. [Тёмная CMS](docs/gprs-club/cms-dark-categories.png) · [Пять тем WAP 2](docs/gprs-club/wap-skins.png) · [Ещё экраны и проверка на телефонах](docs/phones.md)

## В клубе

- **Загрузки** — Java, Symbian, мелодии, обои, темы и видео. Подбор по телефону, формату и экрану.
- **Общение** — форум, [комнаты чата и анкеты с фото](docs/chat.md), гостевые книги, личные сообщения и избранное. Для регистрации достаточно ника и пароля.
- **Чтение** — [библиотека TXT и FB2](docs/import.md#книги) в разделе загрузок с выдачей исходного FB2, TXT и приложения Java ME, журнал, новости, погода, гороскопы и анекдоты.
- **Мастерская** — [400 логотипов оператора](docs/import.md#логотипы-оператора), счётчик SMS, транслит, QR-коды и заметки между устройствами.

[Энциклопедия телефонов](docs/gprs-club/k790-phones.png) · [Список приложений](docs/gprs-club/k790-list.png) · [Карточка игры](docs/gprs-club/k790-card.png) · [Логотипы](docs/gprs-club/k790-logos.png) · [Тёмная тема](docs/gprs-club/night.png) · [Ночной режим K790](docs/gprs-club/k790-night.png)

| Жанры | Карточка и сборки | Картинки |
| :---: | :---: | :---: |
| ![Каталог игр](docs/gprs-club/games-home.png) | ![Игра](docs/gprs-club/k790-card.png) | ![Превью и форматы](docs/gprs-club/pictures.png) |

## Управление контентом

[API каталога для агента](docs/catalog-api.md) · [Перенос файла в папку](docs/gprs-club/move-file.png) · [Боковое меню CMS](docs/gprs-club/cms-sidebar.png) · [Карточка темы WAP 2.0](docs/gprs-club/k790-theme.png)

В админке **Ctrl+K** или **⌘K** открывает поиск по разделам, файлам и книгам. В меню «Загрузка» выберите тип контента, в «Папках загрузок» можно сразу выбрать каталог назначения.

[Обзор CMS](docs/gprs-club/overview.png) · [Плитки с превью](docs/gprs-club/tiles.png) · [Редактор 72×14](docs/gprs-club/operators.png) · [Смена логотипа](docs/studios.md#логотип-клуба)

| Выбор типа загрузки | Импорт Java-игр |
| :---: | :---: |
| ![Типы контента](docs/gprs-club/upload.png) | ![Параметры архива игр](docs/gprs-club/upload-games.png) |

| Менеджер файлов | Студия обоев |
| :---: | :---: |
| ![Файлы и пакетные операции](docs/gprs-club/cms.png) | ![Кадрирование для ME45 и K790](docs/gprs-club/wall.png) |

[Папки загрузок](docs/import.md#папки-загрузок) · [Программы и темы](docs/import.md#программы-и-темы) · [Обновление версии](docs/import.md#обновление-версии) · [Карточка MIDI](docs/gprs-club/music-card.png) · [Мониторинг](docs/import.md#мониторинг)

Шапка WAP 2.0 в браузере · [240×320](docs/gprs-club/e52-portrait.png) · [320×240](docs/gprs-club/e52-landscape.png)

[Карточки MobyGames](docs/gprs-club/java-manager.png) · [Импорт MIDI и MMF](docs/gprs-club/midi-upload.png) · [Ленты](docs/gprs-club/channels.png) · [Подкатегории и сортировка](docs/gprs-club/sorting.png)

[Обои, мелодии и карточки игр](docs/studios.md) · [Как разделить и загрузить музыку](docs/import.md#коллекция-midi-и-mmf) · [Архивы Java-игр](docs/import.md#java-игры)

## Библиотека

[Карточка книги в HTML](docs/gprs-club/book-downloads.png)

| Каталог · Море | WAP 2.0 · Лето | Java ME · без сети |
| :---: | :---: | :---: |
| <img src="docs/gprs-club/library.png" width="240" alt="Авторы, названия и последние поступления"> | <img src="docs/gprs-club/e72.png" width="320" alt="Установка книги по JAD на экране 320×240"> | <img src="docs/gprs-club/reader.png" width="320" alt="Руслан и Людмила в MicroEmulator"> |

Для снимков использованы отрывки классики в тестовой базе. Справа показан запуск скачанного JAR в MicroEmulator. [Импорт коллекции](docs/import.md#загрузка) · [Клавиши читалки](reader/README.md#управление) · [Выбор темы](docs/import.md#оформление)

## Запуск

**Уже работают Nginx и Certbot?** Используйте [профиль VDS](docs/vds.md). На хосте ему нужен только `127.0.0.1:8091`.

### Автономный сервер со свободными портами 80 и 443

Направьте `gprs-club.ru` и `wap.gprs-club.ru` на сервер с Docker Compose. В корне проекта при первом запуске выполните

```sh
umask 077
test -e .env || {
  echo "SECRET_KEY=$(openssl rand -hex 32)"
  echo "ADMIN_PASSWORD=$(openssl rand -hex 24)"
} > .env
docker compose --profile wap up -d --build
```

**Админка** открывается по HTTPS на `/admin`. Пароль хранится в `.env`. Для старых телефонов предусмотрен HTTP и разовый код из кабинета. Kannel по умолчанию слушает только локальный интерфейс.

[Домены, обновление и копии](docs/deploy.md) · [ZIP, 3GP и книги](docs/import.md) · [История оформления](docs/portals.md)
