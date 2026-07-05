"""Сводные отчёты: состояние пайплайна и перцентили метрик для настройки порогов."""


def run(con, cfg):
    print("=== Каталог ===")
    for r in con.execute(
        """SELECT source, kind, COUNT(*) n, SUM(size)/1e9 gb
           FROM files GROUP BY source, kind ORDER BY source, kind"""
    ):
        print(f"  {r['source']:8} {r['kind']:6} {r['n']:>7}  {r['gb']:.2f} ГБ")
    immune = con.execute("SELECT COUNT(*) n FROM files WHERE immune=1 AND source='archive'").fetchone()
    print(f"  immune (неприкасаемые): {immune['n']}")

    print("=== Сверка ===")
    for r in con.execute("SELECT method, COUNT(*) n FROM matches GROUP BY method"):
        print(f"  {r['method']:10} {r['n']}")

    print("=== Решения ===")
    for r in con.execute(
        "SELECT kind, action, status, COUNT(*) n FROM decisions GROUP BY kind, action, status"
    ):
        print(f"  {r['kind']:16} {r['action']:10} {r['status']:10} {r['n']}")

    print("=== Прогноз Витрины ===")
    row = con.execute(
        """SELECT COUNT(*) n, SUM(size)/1e9 gb FROM files f
           WHERE source='archive' AND kind='image' AND immune=0
             AND id NOT IN (SELECT file_id FROM decisions WHERE action='quarantine'
                            AND status IN ('confirmed','applied'))"""
    ).fetchone()
    print(f"  фото к заливке: {row['n']}, оригиналы: {row['gb']:.2f} ГБ "
          f"(после сжатия ориентировочно ×0.35 = {row['gb'] * 0.35:.1f} ГБ)")


def metrics(con, cfg):
    """Перцентили резкости/яркости — чтобы осознанно выставить пороги в config.yaml."""
    rows = [
        (r["sharpness"], r["brightness"])
        for r in con.execute(
            "SELECT sharpness, brightness FROM files "
            "WHERE source='archive' AND sharpness IS NOT NULL"
        )
    ]
    if not rows:
        print("нет метрик — сначала gpc catalog archive")
        return
    for name, values in (("sharpness", sorted(v[0] for v in rows)),
                         ("brightness", sorted(v[1] for v in rows))):
        pct = {p: values[min(len(values) - 1, int(len(values) * p / 100))] for p in (1, 5, 10, 25, 50, 90, 99)}
        print(f"  {name:10} " + "  ".join(f"p{p}={v:.0f}" for p, v in pct.items()))
    print(f"  текущие пороги: blur<{cfg['bad']['blur_sharpness_below']}, "
          f"dark<{cfg['bad']['dark_brightness_below']}, bright>{cfg['bad']['bright_brightness_above']}")
