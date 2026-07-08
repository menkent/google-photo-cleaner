# google-photo-cleaner

Разовая чистка переполненного Google Photos (~50 ГБ → бесплатные 15 ГБ) с Synology NAS в роли архива оригиналов. Считается на обычном ПК (Windows/Mac/Linux), NAS — только хранилище.

Замысел, глоссарий и решения — в локальной (вне git) папке `docs-agents/`: PLAN.md, CONTEXT.md, adr/.

**Схема:** Takeout + копия библиотеки NAS → сверка и доливка → отбраковка (дубли автоматом; серии и «плохие» — через веб-review) → карантин → сжатая «витрина» (≤16 Мп, JPEG q82) → ручная очистка Google Photos → заливка витрины через rclone. Видео в Google не заливаются. Выбранные альбомы неприкасаемы.

## Установка (Windows)

Нужен только Python 3.10+ ([python.org](https://www.python.org/downloads/), галочка "Add to PATH"). Остальное — одной командой:

```powershell
git clone <repo> && cd google-photo-cleaner
powershell -ExecutionPolicy Bypass -File setup.ps1
```

`setup.ps1` сам создаёт venv, ставит зависимости и скачивает в `tools\` преднастроенные
GPTH Neo (+ портативный exiftool рядом с ним) и rclone — ничего вручную ставить не надо.
Скрипт идемпотентен, повторный запуск ничего не ломает.

Для `gpc clip` на видеокарте (качает ~3 ГБ torch с CUDA):

```powershell
powershell -ExecutionPolicy Bypass -File setup.ps1 -Clip
```

## Порядок работы

### 0. Подготовка

1. **Выключить автобэкап Google Photos на телефоне** — до заказа Takeout, иначе Слепок устареет, а после очистки телефон перезальёт всё обратно.
2. Заказать [Google Takeout](https://takeout.google.com) (только Google Photos, части по 50 ГБ), дождаться, скачать.
3. Скопировать библиотеку фото с NAS на локальный SSD:
   `robocopy \\NAS\photo D:\photo-work\archive /E /DCOPY:DAT`
4. Прогнать Takeout через [GPTH Neo](https://github.com/Xentraxx/GooglePhotosTakeoutHelper_Neo)
   (пишет даты/GPS из JSON-сайдкаров в EXIF; режим альбомов duplicate-copy уже зашит):
   `.\run-gpth.ps1 D:\Downloads\Takeout` — на вход папка со скачанными zip'ами
   (распаковывать не обязательно), результат кладётся в `paths.takeout` из config.yaml.
5. **Тест rclone** (см. ниже) на 5–10 файлах — до любых удалений.

### 1. Сверка

```powershell
python -m gpc catalog archive
python -m gpc catalog takeout
python -m gpc reconcile     # матчинг: sha256 -> имя+время -> pHash; доливка; immune
python -m gpc report
```

В выводе `reconcile` будут имена найденных альбомов — впишите неприкасаемые в `immune_albums` в config.yaml и перезапустите `reconcile`. Ворота: `method=none` быть не должно (всё либо сматчено, либо долито).

### 2. Отбраковка

```powershell
python -m gpc metrics       # перцентили резкости/яркости -> подстроить пороги в config.yaml
python -m gpc dupes         # байтовые дубли: авто
python -m gpc series        # серии одной сцены: кандидаты
python -m gpc clip          # опционально (нужен torch): скриншоты/документы точнее
python -m gpc bad           # плохие: кандидаты
python -m gpc review        # -> http://127.0.0.1:8878 : подтвердить пачками
python -m gpc apply         # подтверждённое -> D:\photo-work\quarantine (обратимо: --undo)
```

### 3. Витрина

```powershell
python -m gpc showcase      # сжатые копии в D:\photo-work\showcase + итоговый размер
python -m gpc report
```

Ворота: размер витрины + неприкасаемые альбомы + Gmail/Drive ≤ ~12 ГБ.

### 4. Очистка Google Photos (руками, по чеклисту)

1. Ещё раз: бэкап телефона выключен; NAS-бэкап свежий; ворота 1–3 пройдены.
2. В каждом неприкасаемом альбоме: выделить всё → **Архивировать** (пропадут из ленты, останутся в альбоме).
3. Лента photos.google.com: выделять и удалять (Shift-клик по чекбоксам постранично).
4. **Очистить корзину** — иначе квота не освободится.
5. Разархивировать альбомные фото обратно.

### 5. Заливка

```powershell
tools\rclone\rclone.exe copy D:\photo-work\showcase gphotos:upload --transfers 4 -P --log-file=upload.log
```

Настройка rclone (уже скачан setup-скриптом): `tools\rclone\rclone.exe config` → `google photos` → свой OAuth client
([Google Cloud Console](https://console.cloud.google.com): включить Photos Library API,
создать OAuth client Desktop). Лимит API — 10 000 запросов/день: при десятках тысяч
фото заливка растянется на 2–3 дня, rclone можно перезапускать — уже залитое он пропустит.

### 6. Возврат на NAS

```powershell
robocopy D:\photo-work\archive \\NAS\photo /MIR /DCOPY:DAT     # зеркалим вычищенный архив
robocopy D:\photo-work\quarantine \\NAS\photo-quarantine /E    # карантин храним до конца года
```

`/MIR` удаляет на NAS то, чего нет в источнике — выполнять только после ворот и при живом NAS-бэкапе. Затем в Synology Photos дождаться переиндексации.

## Команды

| Команда | Что делает |
|---|---|
| `catalog archive\|takeout` | хеши, EXIF, pHash, резкость/яркость → SQLite (инкрементально) |
| `reconcile` | сверка Слепка с архивом, доливка в `_from_google/`, разметка immune |
| `dupes` / `series` / `bad` | детекторы; дубли auto-confirmed, остальное proposed |
| `clip` | опционально: CLIP-метки (скриншот/документ/чек/случайный) на GPU |
| `review` | веб-подтверждение кандидатов |
| `apply` / `apply --undo` | перемещение в карантин и полный откат (журнал moves) |
| `showcase` | сборка витрины: ≤16 Мп, JPEG q82, EXIF сохраняется, даты дописываются |
| `report` / `metrics` | сводка пайплайна / перцентили для настройки порогов |

Все операции идемпотентны: повторный запуск доделывает недоделанное, ничего не портит. Файлы удаляются с диска только командой `apply` и только в карантин.
