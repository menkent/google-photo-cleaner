"""CLI: python -m gpc <команда>. Порядок команд = порядок фаз."""
import argparse

from . import apply as apply_mod
from . import catalog, db, detect, report, showcase
from . import reconcile as rec
from .config import Config


def main():
    p = argparse.ArgumentParser(prog="gpc", description="Google Photo Cleaner")
    p.add_argument("-c", "--config", default="config.yaml")
    sub = p.add_subparsers(dest="cmd", required=True)

    sp = sub.add_parser("catalog", help="каталог файлов (хеши, EXIF, метрики)")
    sp.add_argument("source", choices=["archive", "takeout"])
    sp.add_argument("-w", "--workers", type=int)

    sub.add_parser("reconcile", help="Сверка: матчинг Слепка с Архивом + доливка + immune")
    sub.add_parser("dupes", help="байтовые дубликаты -> карантин (auto)")
    sub.add_parser("series", help="серии одной сцены -> кандидаты")
    sub.add_parser("bad", help="плохие фото -> кандидаты")
    sub.add_parser("clip", help="опционально: CLIP-метки (скриншот/документ/чек)")
    sub.add_parser("review", help="веб-интерфейс подтверждения кандидатов")

    sp = sub.add_parser("apply", help="подтверждённое -> карантин (с журналом)")
    sp.add_argument("--undo", action="store_true", help="вернуть всё из карантина")

    sp = sub.add_parser("showcase", help="сборка Витрины (сжатые копии)")
    sp.add_argument("-w", "--workers", type=int)

    sub.add_parser("report", help="сводка состояния")
    sub.add_parser("metrics", help="перцентили метрик для настройки порогов")

    args = p.parse_args()
    cfg = Config(args.config)
    con = db.connect(cfg.db_path)

    if args.cmd == "catalog":
        catalog.run(con, cfg, args.source, args.workers)
    elif args.cmd == "reconcile":
        rec.scan_albums(con)
        unmatched = rec.run(con, cfg)
        rec.fill_inbox(con, cfg, unmatched)
        rec.mark_immune(con, cfg)
    elif args.cmd == "dupes":
        detect.duplicates(con)
    elif args.cmd == "series":
        detect.series(con, cfg)
    elif args.cmd == "bad":
        detect.bad(con, cfg)
    elif args.cmd == "clip":
        from . import clip_pass

        clip_pass.run(con, cfg)
    elif args.cmd == "review":
        from . import review_app

        review_app.run(con, cfg)
    elif args.cmd == "apply":
        apply_mod.undo(con) if args.undo else apply_mod.run(con, cfg)
    elif args.cmd == "showcase":
        showcase.run(con, cfg, args.workers)
    elif args.cmd == "report":
        report.run(con, cfg)
    elif args.cmd == "metrics":
        report.metrics(con, cfg)


if __name__ == "__main__":
    main()
