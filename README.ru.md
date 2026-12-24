# ![ZIMS — ZIM Maker Studio](assets/zims-header.png)

### Благодарности

Спасибо разработчикам и участникам этих проектов за возможность создавать офлайн-библиотеки из сайтов, книг и медиафайлов.

<table>
  <tr>
    <td align="center" width="140"><a href="https://github.com/yt-dlp/yt-dlp"><img src="https://avatars.githubusercontent.com/u/79589310?v=4" width="40" alt="yt-dlp"><br><b>yt-dlp</b></a><br><sub>Загрузка медиа</sub></td>
    <td align="center" width="140"><a href="https://ffmpeg.org/"><img src="https://avatars.githubusercontent.com/u/729418?v=4" width="40" alt="FFmpeg"><br><b>FFmpeg</b></a><br><sub>Аудио и видео</sub></td>
    <td align="center" width="140"><a href="https://github.com/openzim/libzim"><img src="assets/libzim-book.svg" width="40" alt="libzim"><br><b>libzim</b></a><br><sub>Чтение и запись ZIM</sub></td>
    <td align="center" width="140"><a href="https://kiwix.org/"><img src="https://avatars.githubusercontent.com/u/826219?v=4" width="40" alt="Kiwix"><br><b>Kiwix</b></a><br><sub>Чтение офлайн</sub></td>
    <td align="center" width="140"><a href="https://openzim.org/"><img src="https://avatars.githubusercontent.com/u/26540839?v=4" width="40" alt="openZIM"><br><b>openZIM</b></a><br><sub>Формат и инструменты ZIM</sub></td>
  </tr>
</table>

<details>
<summary>Также благодарим команды проектов</summary>

[Python](https://www.python.org/) · [python-libzim](https://github.com/openzim/python-libzim) · [lxml](https://lxml.de/) · [Pillow](https://python-pillow.org/) · [pypdf](https://github.com/py-pdf/pypdf) · [PyMuPDF](https://github.com/pymupdf/PyMuPDF) · [psutil](https://github.com/giampaolo/psutil) · [cryptography](https://cryptography.io/) · [prompt_toolkit](https://github.com/prompt-toolkit/python-prompt-toolkit) · [Termux](https://termux.dev/) · [AppImage](https://appimage.org/).

</details>

---

[English](README.md) · [Bahasa Indonesia](README.id.md) · [Español](README.es.md) · [简体中文](README.zh-CN.md) · [Русский](README.ru.md)

**[Новая предварительная версия · Windows + Linux + Termux · 2.3.3 Beta 2](https://github.com/tukangcode/ZIMS/releases/tag/v2.3.3-beta.2)** · **[Список изменений](CHANGELOG.md#ru)** · [Галерея](SHOWCASE.md) · [Устранение неполадок Linux](packaging/linux/README.md)

ZIMS создаёт архивы ZIM из видео, аудио, книг и сайтов для чтения без интернета в [Kiwix](https://kiwix.org/). **Версия исходного кода 2.3.3** · [История изменений](CHANGELOG.md#ru) · [Предыдущая версия](https://github.com/tukangcode/ZIMS/tree/backup/pre-v2.3.3)

## Установка

- **Windows x64**. Проверьте версию в [Releases](https://github.com/tukangcode/ZIMS/releases). Распакуйте весь переносимый комплект в доступную для записи папку. Оставьте `bin` и `runtime` рядом с `ZIM_Maker_Kit.exe` и запустите его. В ZIP с исходным кодом нет переносимой среды.
- **Linux, экспериментальная поддержка**. В Debian выполните следующие команды из папки проекта. Для первой установки нужен интернет.

```bash
sudo apt install python3 python3-venv ffmpeg kiwix-tools
sh run-linux.sh
```

## Первый архив

1. В Hub нажмите **Start** и **Open UI** у нужного модуля. Язык выбирается отдельно в каждом интерфейсе.
2. В **Lilith** вставьте ссылку на канал или `@имя`. Выберите видео, Shorts или обе вкладки. Если имя не найдено, вставьте ссылку на открытое видео автора и включите **Канал по ссылке на видео**.
3. Начните с режима **Одна страница**. Чтобы собрать 125 видео по 50 за раз, добавьте страницы 1–3 с удалением дубликатов и оставьте 25 записей с последней страницы. Режим **От новых до даты** включает выбранный день и останавливается на первом более старом видео каждой вкладки. Нарушение порядка публикаций может привести к пропускам. **Получить всё** собирает до 10 000 записей на вкладку. Фильтр меняет только отображение. Перед сборкой проверьте отмеченные записи.
4. Субтитры, дополнительные метаданные и до 100 комментариев верхнего уровня включаются отдельно. По умолчанию кэш сохраняется для повторной сборки без сети. После проверки ZIM его можно очистить сразу или через 30 секунд с возможностью отмены.
5. В **Luna → PDF и EPUB** выберите папку, оформление и обложки. Используется первая страница PDF или встроенная обложка EPUB. Для обложек PDF в Linux установите PyMuPDF в виртуальное окружение проекта.
6. Для сайтов начните с 20 страниц и глубины 2. Начальная страница имеет глубину 0, переход в категорию — 1, переход к статье — 2. Выборка учитывает только HTML. Для всего сайта включите карты сайта и проверьте ограничения. Luna читает robots.txt только для поиска карт сайта и не выполняет JavaScript.
7. Запустите **Archive Integrity Check** в Hub. Откройте архив в Kiwix или Terra. Общая библиотека доступна без пароля, поэтому включайте доступ только в доверенной локальной сети. После завершения задач нажмите **Stop all & exit**. Закрытие вкладки оставляет серверы запущенными.

## Запуск из исходного кода в Windows

Если опубликованный комплект старее, для запуска 2.3.3 установите Python 3.10 или новее. Поместите FFmpeg, yt-dlp, kiwix-serve и kiwix-manage в `bin` или добавьте их в PATH. Выполните следующие команды в PowerShell.

```powershell
git clone https://github.com/tukangcode/ZIMS.git
cd ZIMS
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -B -X utf8 zmk_main.py hub
```

Архивируйте только разрешённые материалы. Код распространяется по GPL-3.0-or-later без гарантий. См. [лицензии](LICENSES/) и [полное руководство на английском](README.md).
