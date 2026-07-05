"""Фаза 2: детекторы кандидатов на отбраковку (только archive, не immune).

- duplicates: байтовые дубли по sha256, авто-confirmed
- series: кластеры по времени + pHash, предложение выжившего, proposed
- bad: технический брак / случайные / скриншоты-мессенджеры / документы, proposed
"""
import collections
import datetime
import pathlib
import re
import uuid

from . import util

SCREENSHOT_NAME = re.compile(r"(screenshot|screen_|снимок экрана)", re.I)
MESSENGER_NAME = re.compile(r"(^IMG-\d{8}-WA\d+|^VID-\d{8}-WA\d+|viber|telegram)", re.I)
SCREEN_SIZES = {
    (750, 1334), (828, 1792), (1080, 1920), (1080, 2340), (1080, 2400), (1125, 2436),
    (1170, 2532), (1179, 2556), (1284, 2778), (1290, 2796), (1440, 2560), (1440, 3200),
}


def _upsert_decision(con, file_id, kind, group_id, action, status, reason, score=None):
    con.execute(
        """INSERT INTO decisions (file_id, kind, group_id, action, status, reason, score)
           VALUES (?, ?, ?, ?, ?, ?, ?)
           ON CONFLICT(file_id, kind) DO UPDATE SET
             group_id=excluded.group_id, action=excluded.action, reason=excluded.reason,
             score=excluded.score,
             status=CASE WHEN decisions.status='applied' THEN 'applied' ELSE excluded.status END""",
        (file_id, kind, group_id, action, status, reason, score),
    )


def _eligible(con):
    return con.execute(
        """SELECT * FROM files
           WHERE source='archive' AND immune=0 AND kind='image'
           ORDER BY taken_at"""
    ).fetchall()


def duplicates(con):
    """Выживает immune, затем файл с самым коротким именем/путём:
    'orig.jpg' каноничнее, чем 'orig - Copy.jpg' или копия в подпапке."""
    rows = con.execute("SELECT * FROM files WHERE source='archive'").fetchall()
    groups = collections.defaultdict(list)
    for r in rows:
        groups[r["sha256"]].append(r)
    for members in groups.values():
        members.sort(
            key=lambda r: (
                -r["immune"],
                len(pathlib.PurePath(r["relpath"]).name),
                len(r["relpath"]),
                r["relpath"],
            )
        )
    n_groups = n_files = 0
    for sha, members in groups.items():
        if len(members) < 2:
            continue
        n_groups += 1
        survivor = members[0]
        for loser in members[1:]:
            if loser["immune"]:
                continue
            _upsert_decision(
                con, loser["id"], "duplicate", sha[:12], "quarantine", "confirmed",
                f"дубль {survivor['relpath']}",
            )
            n_files += 1
    con.commit()
    print(f"[dupes] групп: {n_groups}, в карантин: {n_files} (auto-confirmed)")


def _score(row):
    """Качество кадра в серии: резкость с поправкой на вменяемость экспозиции."""
    sharp = row["sharpness"] or 0.0
    bright = row["brightness"] or 128.0
    penalty = 1.0
    if bright < 40 or bright > 220:
        penalty = 0.5
    return sharp * penalty


def series(con, cfg):
    scfg = cfg["series"]
    max_gap = datetime.timedelta(seconds=scfg["max_gap_s"])
    link_dist = scfg["phash_link_distance"]

    dupes_out = {
        r["file_id"]
        for r in con.execute("SELECT file_id FROM decisions WHERE kind='duplicate'")
    }
    photos = [
        r for r in _eligible(con)
        if r["id"] not in dupes_out and r["phash"] and r["taken_src"] == "exif"
    ]
    clusters, current = [], []
    prev_dt = None
    for row in photos:
        dt = datetime.datetime.fromisoformat(row["taken_at"])
        if current and (dt - prev_dt > max_gap):
            clusters.append(current)
            current = []
        current.append(row)
        prev_dt = dt
    if current:
        clusters.append(current)

    n_groups = n_quarantine = 0
    for cluster in clusters:
        if len(cluster) < scfg["min_group"]:
            continue
        # связность по pHash внутри временного кластера (union-find по цепочке)
        parent = list(range(len(cluster)))

        def find(i):
            while parent[i] != i:
                parent[i] = parent[parent[i]]
                i = parent[i]
            return i

        for i in range(len(cluster)):
            for j in range(i + 1, len(cluster)):
                if util.hamming_hex(cluster[i]["phash"], cluster[j]["phash"]) <= link_dist:
                    parent[find(i)] = find(j)
        comps = collections.defaultdict(list)
        for i, row in enumerate(cluster):
            comps[find(i)].append(row)
        for members in comps.values():
            if len(members) < scfg["min_group"]:
                continue
            n_groups += 1
            gid = uuid.uuid4().hex[:12]
            keep = scfg["keep_top_large"] if len(members) > scfg["large_group"] else scfg["keep_top"]
            ranked = sorted(members, key=_score, reverse=True)
            for pos, row in enumerate(ranked):
                action = "keep" if pos < keep else "quarantine"
                _upsert_decision(
                    con, row["id"], "series", gid, action, "proposed",
                    f"серия из {len(members)}, ранг {pos + 1}", _score(row),
                )
                n_quarantine += action == "quarantine"
    con.commit()
    print(f"[series] групп: {n_groups}, кандидатов в карантин: {n_quarantine} (proposed)")


def bad(con, cfg):
    bcfg = cfg["bad"]
    taken = {
        r["file_id"]
        for r in con.execute("SELECT file_id FROM decisions WHERE action='quarantine'")
    }
    counts = collections.Counter()
    for row in _eligible(con):
        if row["id"] in taken:
            continue
        name = pathlib.PurePath(row["relpath"]).name
        no_camera = row["camera"] is None
        # порядок = приоритет: определённые категории раньше общего «мыла»
        cats = []
        dims = tuple(sorted(filter(None, (row["width"], row["height"]))))
        if no_camera and (
            SCREENSHOT_NAME.search(name)
            or name.lower().endswith(".png")
            or dims in {tuple(sorted(s)) for s in SCREEN_SIZES}
        ):
            cats.append(("screenshot", "нет EXIF камеры + имя/размер экрана", None))
        if MESSENGER_NAME.search(name) and no_camera:
            cats.append(("messenger", "имя в стиле WhatsApp/мессенджера", None))
        if row["clip_label"] in ("document", "receipt") and (row["clip_score"] or 0) > 0.6:
            cats.append((row["clip_label"], f"CLIP {row['clip_score']:.2f}", row["clip_score"]))
        if row["clip_label"] == "accidental" and (row["clip_score"] or 0) > 0.7:
            cats.append(("accidental", f"CLIP {row['clip_score']:.2f}", row["clip_score"]))
        if row["brightness"] is not None and not no_camera:
            if row["brightness"] < bcfg["dark_brightness_below"]:
                cats.append(("dark", f"яркость {row['brightness']:.0f}", row["brightness"]))
            elif row["brightness"] > bcfg["bright_brightness_above"]:
                cats.append(("bright", f"яркость {row['brightness']:.0f}", row["brightness"]))
        if row["sharpness"] is not None and row["sharpness"] < bcfg["blur_sharpness_below"]:
            cats.append(("blur", f"резкость {row['sharpness']:.0f}", row["sharpness"]))
        for cat, reason, score in cats[:1]:  # одна ведущая категория на файл
            _upsert_decision(
                con, row["id"], f"bad:{cat}", None, "quarantine", "proposed", reason, score
            )
            counts[cat] += 1
    con.commit()
    print(f"[bad] кандидаты: {dict(counts) or 0} (proposed)")
