"""Применение подтверждённых решений: перемещение в Карантин с undo-журналом."""
import pathlib
import shutil


def run(con, cfg):
    root = cfg.paths["archive"]
    quarantine = cfg.paths["quarantine"]
    rows = con.execute(
        """SELECT d.id AS did, d.kind, f.id AS fid, f.relpath
           FROM decisions d JOIN files f ON f.id=d.file_id
           WHERE d.status='confirmed' AND d.action='quarantine' AND f.source='archive'"""
    ).fetchall()
    moved = missing = 0
    for r in rows:
        src = root / r["relpath"]
        sub = r["kind"].replace("bad:", "bad/")
        dst = quarantine / sub / r["relpath"]
        if not src.exists():
            missing += 1
            continue
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(src), str(dst))
        con.execute(
            "INSERT INTO moves (file_id, from_path, to_path) VALUES (?, ?, ?)",
            (r["fid"], str(src), str(dst)),
        )
        con.execute("UPDATE decisions SET status='applied' WHERE id=?", (r["did"],))
        moved += 1
    con.commit()
    print(f"[apply] перемещено в карантин: {moved}, не найдено на диске: {missing}")


def undo(con):
    rows = con.execute("SELECT * FROM moves ORDER BY id DESC").fetchall()
    restored = 0
    for r in rows:
        dst, src = pathlib.Path(r["to_path"]), pathlib.Path(r["from_path"])
        if dst.exists():
            src.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(dst), str(src))
            restored += 1
        con.execute("DELETE FROM moves WHERE id=?", (r["id"],))
        con.execute(
            "UPDATE decisions SET status='confirmed' WHERE file_id=? AND status='applied'",
            (r["file_id"],),
        )
    con.commit()
    print(f"[apply --undo] возвращено из карантина: {restored}")
