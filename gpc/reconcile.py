"""Фаза 1b: Сверка — матчинг Слепка (takeout) с Архивом каскадом
sha256 -> имя+время -> pHash, затем доливка несматченного в inbox.
Плюс разметка Неприкасаемых альбомов (immune)."""
import collections
import datetime
import pathlib
import re
import shutil

from . import util

# служебные папки сырого Takeout и вывода GPTH Neo — не альбомы
NOT_ALBUM = re.compile(
    r"^(photos from |фото за |all_photos$|all photos$|photos$|output$|\d{4}([-_.]\d{2})?$)", re.I
)


def _album_of(relpath: str):
    """Имя альбома по структуре Takeout (сырого или после GPTH Neo)."""
    parts = pathlib.PurePath(relpath).parts
    for i, part in enumerate(parts[:-1]):
        if part.lower() in ("google photos", "google фото"):
            folder = parts[i + 1] if i + 2 <= len(parts) - 1 else None
            break
    else:
        folder = parts[0] if len(parts) > 1 else None
    if folder is None or NOT_ALBUM.match(folder):
        return None
    return folder


def scan_albums(con):
    con.execute("DELETE FROM albums")
    rows = con.execute("SELECT relpath FROM files WHERE source='takeout'").fetchall()
    count = 0
    for r in rows:
        album = _album_of(r["relpath"])
        if album:
            con.execute(
                "INSERT OR IGNORE INTO albums (album, takeout_relpath) VALUES (?, ?)",
                (album, r["relpath"]),
            )
            count += 1
    con.commit()
    names = [r["album"] for r in con.execute("SELECT DISTINCT album FROM albums ORDER BY album")]
    print(f"[albums] файлов в альбомах: {count}; альбомы: {', '.join(names) or '—'}")
    return names


def run(con, cfg):
    tol = datetime.timedelta(seconds=cfg["match"]["time_tolerance_s"])
    max_dist = cfg["match"]["phash_max_distance"]

    archive = con.execute("SELECT * FROM files WHERE source='archive'").fetchall()
    takeout = con.execute("SELECT * FROM files WHERE source='takeout'").fetchall()
    if not takeout:
        raise SystemExit("reconcile: каталог takeout пуст — сначала `gpc catalog takeout`")

    by_sha = collections.defaultdict(list)
    by_name = collections.defaultdict(list)
    by_band = collections.defaultdict(list)  # 8 полос по 8 бит: кандидаты для pHash
    for a in archive:
        by_sha[a["sha256"]].append(a)
        by_name[pathlib.PurePath(a["relpath"]).name.lower()].append(a)
        if a["phash"]:
            for band in range(8):
                by_band[(band, a["phash"][band * 2 : band * 2 + 2])].append(a)

    con.execute("DELETE FROM matches")
    stats = collections.Counter()
    unmatched = []
    for t in takeout:
        match, method = None, "none"
        if t["sha256"] in by_sha:
            match, method = by_sha[t["sha256"]][0], "sha256"
        else:
            t_dt = datetime.datetime.fromisoformat(t["taken_at"]) if t["taken_at"] else None
            for cand in by_name.get(pathlib.PurePath(t["relpath"]).name.lower(), []):
                if t_dt and cand["taken_at"] and cand["taken_src"] == "exif" == t["taken_src"]:
                    if abs(datetime.datetime.fromisoformat(cand["taken_at"]) - t_dt) <= tol:
                        match, method = cand, "name_time"
                        break
            if match is None and t["phash"]:
                cands = {
                    c["id"]: c
                    for band in range(8)
                    for c in by_band.get((band, t["phash"][band * 2 : band * 2 + 2]), [])
                }
                best = min(
                    (c for c in cands.values()),
                    key=lambda c: util.hamming_hex(c["phash"], t["phash"]),
                    default=None,
                )
                if best is not None and util.hamming_hex(best["phash"], t["phash"]) <= max_dist:
                    match, method = best, "phash"
        con.execute(
            "INSERT INTO matches (takeout_id, archive_id, method) VALUES (?, ?, ?)",
            (t["id"], match["id"] if match else None, method),
        )
        stats[method] += 1
        if match is None:
            unmatched.append(t)
    con.commit()
    print(f"[reconcile] {dict(stats)}")
    return unmatched


def fill_inbox(con, cfg, unmatched):
    """Доливка: несматченные файлы Слепка -> inbox/YYYY/MM/, регистрация в archive."""
    root_t, root_a = cfg.paths["takeout"], cfg.paths["archive"]
    inbox = cfg.paths["inbox"]
    copied = 0
    for t in unmatched:
        taken = datetime.datetime.fromisoformat(t["taken_at"])
        dst_dir = inbox / f"{taken.year:04d}" / f"{taken.month:02d}"
        dst_dir.mkdir(parents=True, exist_ok=True)
        dst = dst_dir / pathlib.PurePath(t["relpath"]).name
        n = 1
        while dst.exists():
            if util.sha256_of(dst) == t["sha256"]:
                break  # уже долит прошлым запуском
            dst = dst_dir / f"{dst.stem}_{n}{dst.suffix}"
            n += 1
        else:
            shutil.copy2(root_t / t["relpath"], dst)
            copied += 1
        rel = str(dst.relative_to(root_a))
        con.execute(
            """INSERT OR IGNORE INTO files (source, relpath, size, mtime, sha256, phash,
               taken_at, taken_src, width, height, camera, kind, sharpness, brightness)
               SELECT 'archive', ?, size, mtime, sha256, phash, taken_at, taken_src,
                      width, height, camera, kind, sharpness, brightness
               FROM files WHERE id=?""",
            (rel, t["id"]),
        )
        row = con.execute(
            "SELECT id FROM files WHERE source='archive' AND relpath=?", (rel,)
        ).fetchone()
        con.execute("UPDATE matches SET archive_id=?, method='inbox' WHERE takeout_id=?",
                    (row["id"], t["id"]))
    con.commit()
    print(f"[reconcile] долито в inbox: {copied} (из {len(unmatched)} несматченных)")


def mark_immune(con, cfg):
    """immune=1 такеут-файлам Неприкасаемых альбомов и их archive-паре."""
    con.execute("UPDATE files SET immune=0")
    total = 0
    for album in cfg["immune_albums"]:
        rows = con.execute(
            """SELECT f.id AS tid, m.archive_id AS aid
               FROM albums al
               JOIN files f ON f.source='takeout' AND f.relpath=al.takeout_relpath
               LEFT JOIN matches m ON m.takeout_id=f.id
               WHERE al.album=?""",
            (album,),
        ).fetchall()
        if not rows:
            print(f"[immune] ВНИМАНИЕ: альбом '{album}' не найден в Слепке")
            continue
        ids = [r["tid"] for r in rows] + [r["aid"] for r in rows if r["aid"]]
        con.executemany("UPDATE files SET immune=1 WHERE id=?", [(i,) for i in ids])
        # одинаковый контент вне альбома тоже бережём
        con.execute(
            """UPDATE files SET immune=1 WHERE sha256 IN
               (SELECT sha256 FROM files WHERE immune=1)"""
        )
        total += len(rows)
        print(f"[immune] '{album}': {len(rows)} файлов")
    con.commit()
    if cfg["immune_albums"] and not total:
        raise SystemExit("[immune] ни один неприкасаемый альбом не найден — проверьте имена")
