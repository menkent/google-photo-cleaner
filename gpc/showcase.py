"""Фаза 3: сборка Витрины — сжатые копии для заливки в Google Photos.

Берётся: archive минус карантин минус immune минус видео.
≤16 Мп и JPEG q82; EXIF переносится; файлам без даты дописывается
DateTimeOriginal из каталога (иначе Google поставит дату загрузки).
"""
import io
import multiprocessing
import pathlib

MP_ARGS = None  # (root, out_root, max_pixels, quality) для инициализации воркеров


def _init(args):
    global MP_ARGS
    MP_ARGS = args


def _process(item):
    import piexif
    from PIL import Image

    from . import util  # noqa: F401  (регистрирует HEIF-декодер)

    root, out_root, max_pixels, quality = MP_ARGS
    relpath, taken_at = item
    src = pathlib.Path(root) / relpath
    dst = pathlib.Path(out_root) / pathlib.PurePath(relpath).with_suffix(".jpg")
    if dst.exists():
        return dst.stat().st_size  # уже собрано прошлым запуском
    dst.parent.mkdir(parents=True, exist_ok=True)
    try:
        with Image.open(src) as img:
            exif_bytes = img.info.get("exif")
            pixels = img.width * img.height
            plain_jpeg = src.suffix.lower() in (".jpg", ".jpeg")
            if plain_jpeg and pixels <= max_pixels and src.stat().st_size < 2_000_000:
                dst.write_bytes(src.read_bytes())  # мелкий JPEG не пережимаем
                return dst.stat().st_size
            if pixels > max_pixels:
                scale = (max_pixels / pixels) ** 0.5
                img = img.resize(
                    (max(1, int(img.width * scale)), max(1, int(img.height * scale))),
                    Image.LANCZOS,
                )
            img = img.convert("RGB")
            try:
                exif_dict = piexif.load(exif_bytes) if exif_bytes else {"0th": {}, "Exif": {}, "GPS": {}, "1st": {}, "thumbnail": None}
            except Exception:
                exif_dict = {"0th": {}, "Exif": {}, "GPS": {}, "1st": {}, "thumbnail": None}
            if not exif_dict["Exif"].get(piexif.ExifIFD.DateTimeOriginal) and taken_at:
                stamp = taken_at.replace("-", ":").replace("T", " ")[:19]
                exif_dict["Exif"][piexif.ExifIFD.DateTimeOriginal] = stamp.encode()
            # размеры в EXIF после resize неверны — уберём, Google возьмёт фактические
            exif_dict["Exif"].pop(piexif.ExifIFD.PixelXDimension, None)
            exif_dict["Exif"].pop(piexif.ExifIFD.PixelYDimension, None)
            buf = io.BytesIO()
            img.save(buf, "JPEG", quality=quality, exif=piexif.dump(exif_dict), optimize=True)
            data = buf.getvalue()
            if plain_jpeg and len(data) >= src.stat().st_size and pixels <= max_pixels:
                dst.write_bytes(src.read_bytes())  # «сжатое» вышло не меньше — берём оригинал
            else:
                dst.write_bytes(data)
        return dst.stat().st_size
    except Exception as exc:
        return f"{relpath}: {exc}"


def run(con, cfg, workers=None):
    root = cfg.paths["archive"]
    out_root = cfg.paths["showcase"]
    quarantined = {
        r["file_id"] for r in con.execute("SELECT file_id FROM decisions WHERE status='applied'")
    }
    items = [
        (r["relpath"], r["taken_at"])
        for r in con.execute(
            "SELECT id, relpath, taken_at FROM files WHERE source='archive' AND kind='image' AND immune=0"
        )
        if r["id"] not in quarantined and (root / r["relpath"]).exists()
    ]
    print(f"[showcase] к сборке: {len(items)}")
    workers = workers or max(1, multiprocessing.cpu_count() - 1)
    total = errors = done = 0
    args = (str(root), str(out_root), cfg["showcase"]["max_pixels"], cfg["showcase"]["jpeg_quality"])
    with multiprocessing.Pool(workers, initializer=_init, initargs=(args,)) as pool:
        for res in pool.imap_unordered(_process, items, chunksize=8):
            if isinstance(res, str):
                errors += 1
                print(f"  ! {res}")
            else:
                total += res
            done += 1
            if done % 1000 == 0:
                print(f"  {done}/{len(items)}")
    print(f"[showcase] готово: {done - errors}, ошибок: {errors}, размер: {total / 1e9:.2f} ГБ")
