"""Пофайловый анализ: хеш, EXIF, перцептивный хеш, резкость, яркость — за один декод."""
import datetime
import hashlib
import pathlib

import numpy as np
from PIL import Image, ImageOps

from .config import IMAGE_EXT, VIDEO_EXT

Image.MAX_IMAGE_PIXELS = None  # свои файлы, decompression-bomb-предохранитель мешает

try:  # HEIC/HEIF с айфонов
    from pillow_heif import register_heif_opener

    register_heif_opener()
    HEIF_OK = True
except ImportError:
    HEIF_OK = False

EXIF_DATETIME_ORIGINAL = 36867
EXIF_DATETIME = 306
EXIF_MAKE = 271
EXIF_MODEL = 272

ANALYZE_SIDE = 1024  # анализ на уменьшенной копии: быстрее и стабильнее пороги


def file_kind(path: pathlib.Path) -> str:
    ext = path.suffix.lower()
    if ext in IMAGE_EXT:
        return "image"
    if ext in VIDEO_EXT:
        return "video"
    return "other"


def sha256_of(path: pathlib.Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def parse_exif_dt(value: str):
    try:
        return datetime.datetime.strptime(value.strip()[:19], "%Y:%m:%d %H:%M:%S")
    except (ValueError, AttributeError):
        return None


_DCT_BASIS = None


def phash64(gray_img) -> str:
    """Классический pHash: 32x32 -> 2D DCT-II -> низкие частоты 8x8 -> медиана.

    Реализован на numpy (без scipy/imagehash): хеши сравниваются только между
    собой, внешняя совместимость не нужна.
    """
    global _DCT_BASIS
    if _DCT_BASIS is None:
        n = np.arange(32)
        _DCT_BASIS = np.cos(np.pi * (2 * n + 1) * n.reshape(-1, 1) / 64)
    g = np.asarray(gray_img.resize((32, 32), Image.LANCZOS), dtype=np.float64)
    dct = _DCT_BASIS @ g @ _DCT_BASIS.T
    block = dct[:8, :8].flatten()
    bits = block > np.median(block[1:])  # DC-компонента в медиану не входит
    bits[0] = False
    val = 0
    for b in bits:
        val = (val << 1) | int(b)
    return f"{val:016x}"


def sharpness_of(gray: np.ndarray) -> float:
    """Дисперсия лапласиана на уменьшенной ч/б копии."""
    g = gray.astype(np.float32)
    lap = g[:-2, 1:-1] + g[2:, 1:-1] + g[1:-1, :-2] + g[1:-1, 2:] - 4 * g[1:-1, 1:-1]
    return float(lap.var())


def analyze_file(args):
    """Вызывается в пуле процессов. Возвращает dict для upsert или {'error': ...}."""
    root, relpath = args
    path = pathlib.Path(root) / relpath
    row = {"relpath": relpath, "error": None}
    try:
        stat = path.stat()
        row["size"] = stat.st_size
        row["mtime"] = stat.st_mtime
        row["kind"] = file_kind(path)
        row["sha256"] = sha256_of(path)
        row.update(
            phash=None, taken_at=None, taken_src=None, width=None, height=None,
            camera=None, sharpness=None, brightness=None,
        )
        taken = None
        if row["kind"] == "image":
            try:
                with Image.open(path) as img:
                    exif = img.getexif()
                    dt_raw = exif.get(EXIF_DATETIME_ORIGINAL) or exif.get_ifd(0x8769).get(
                        EXIF_DATETIME_ORIGINAL
                    ) or exif.get(EXIF_DATETIME)
                    taken = parse_exif_dt(dt_raw) if dt_raw else None
                    make, model = exif.get(EXIF_MAKE), exif.get(EXIF_MODEL)
                    if make or model:
                        row["camera"] = " ".join(str(x).strip() for x in (make, model) if x)
                    img = ImageOps.exif_transpose(img)
                    row["width"], row["height"] = img.size
                    img.thumbnail((ANALYZE_SIDE, ANALYZE_SIDE))
                    gray_img = img.convert("L")
                    gray = np.asarray(gray_img)
                    row["phash"] = phash64(gray_img)
                    row["sharpness"] = sharpness_of(gray)
                    row["brightness"] = float(gray.mean())
            except Exception:
                pass  # битые/неподдерживаемые: остаются с хешем, без метрик
        if taken is not None:
            row["taken_at"], row["taken_src"] = taken.isoformat(), "exif"
        else:
            row["taken_at"] = datetime.datetime.fromtimestamp(row["mtime"]).isoformat()
            row["taken_src"] = "mtime"
    except OSError as exc:
        row["error"] = str(exc)
    return row


def walk_media(root: pathlib.Path, skip_dirs=()):
    """Все файлы под root, кроме скрытых и служебных папок (@eaDir у Synology)."""
    skip = {"@eadir", ".git", "#recycle"} | {s.lower() for s in skip_dirs}
    for path in sorted(root.rglob("*")):
        if not path.is_file():
            continue
        parts = {p.lower() for p in path.relative_to(root).parts[:-1]}
        if parts & skip or path.name.startswith("."):
            continue
        if path.suffix.lower() == ".json":  # сайдкары Takeout
            continue
        yield str(path.relative_to(root))


def hamming_hex(a: str, b: str) -> int:
    return bin(int(a, 16) ^ int(b, 16)).count("1")
