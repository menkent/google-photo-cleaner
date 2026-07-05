"""Фаза 1a: каталог файлов (хеши, EXIF, метрики) для archive и takeout."""
import multiprocessing
import sys

from . import util

UPSERT = """
INSERT INTO files (source, relpath, size, mtime, sha256, phash, taken_at, taken_src,
                   width, height, camera, kind, sharpness, brightness)
VALUES (:source, :relpath, :size, :mtime, :sha256, :phash, :taken_at, :taken_src,
        :width, :height, :camera, :kind, :sharpness, :brightness)
ON CONFLICT(source, relpath) DO UPDATE SET
    size=excluded.size, mtime=excluded.mtime, sha256=excluded.sha256,
    phash=excluded.phash, taken_at=excluded.taken_at, taken_src=excluded.taken_src,
    width=excluded.width, height=excluded.height, camera=excluded.camera,
    kind=excluded.kind, sharpness=excluded.sharpness, brightness=excluded.brightness
"""


def run(con, cfg, source, workers=None):
    root = cfg.paths[source]
    if not root.is_dir():
        raise SystemExit(f"catalog: нет папки {root}")
    known = {
        r["relpath"]: (r["size"], r["mtime"])
        for r in con.execute("SELECT relpath, size, mtime FROM files WHERE source=?", (source,))
    }
    todo = []
    seen = set()
    for relpath in util.walk_media(root):
        seen.add(relpath)
        stat = (root / relpath).stat()
        if known.get(relpath) == (stat.st_size, stat.st_mtime):
            continue  # инкрементальность: не перечитываем неизменённое
        todo.append((str(root), relpath))
    gone = set(known) - seen
    if gone:
        con.executemany(
            "DELETE FROM files WHERE source=? AND relpath=?", [(source, g) for g in gone]
        )
    print(f"[catalog:{source}] всего {len(seen)}, новых/изменённых {len(todo)}, исчезло {len(gone)}")

    workers = workers or max(1, multiprocessing.cpu_count() - 1)
    done = errors = 0
    with multiprocessing.Pool(workers) as pool:
        for row in pool.imap_unordered(util.analyze_file, todo, chunksize=16):
            if row.pop("error"):
                errors += 1
                continue
            row["source"] = source
            con.execute(UPSERT, row)
            done += 1
            if done % 500 == 0:
                con.commit()
                print(f"  {done}/{len(todo)}", file=sys.stderr)
    con.commit()
    print(f"[catalog:{source}] обработано {done}, ошибок {errors}")
