import sqlite3

SCHEMA = """
CREATE TABLE IF NOT EXISTS files (
    id INTEGER PRIMARY KEY,
    source TEXT NOT NULL,            -- 'archive' | 'takeout'
    relpath TEXT NOT NULL,
    size INTEGER,
    mtime REAL,
    sha256 TEXT,
    phash TEXT,                      -- 64-bit hex, NULL если не декодируется
    taken_at TEXT,                   -- ISO-8601
    taken_src TEXT,                  -- 'exif' | 'mtime'
    width INTEGER,
    height INTEGER,
    camera TEXT,
    kind TEXT,                       -- 'image' | 'video' | 'other'
    sharpness REAL,
    brightness REAL,
    clip_label TEXT,
    clip_score REAL,
    immune INTEGER NOT NULL DEFAULT 0,
    UNIQUE(source, relpath)
);
CREATE INDEX IF NOT EXISTS idx_files_sha ON files(sha256);
CREATE INDEX IF NOT EXISTS idx_files_src ON files(source);

CREATE TABLE IF NOT EXISTS albums (
    album TEXT NOT NULL,
    takeout_relpath TEXT NOT NULL,
    UNIQUE(album, takeout_relpath)
);

CREATE TABLE IF NOT EXISTS matches (
    takeout_id INTEGER NOT NULL UNIQUE,
    archive_id INTEGER,
    method TEXT NOT NULL             -- 'sha256' | 'name_time' | 'phash' | 'none'
);

CREATE TABLE IF NOT EXISTS decisions (
    id INTEGER PRIMARY KEY,
    file_id INTEGER NOT NULL,
    kind TEXT NOT NULL,              -- 'duplicate' | 'series' | 'bad:<категория>'
    group_id TEXT,
    action TEXT NOT NULL,            -- 'quarantine' | 'keep'
    status TEXT NOT NULL,            -- 'proposed' | 'confirmed' | 'applied' | 'rejected'
    reason TEXT,
    score REAL,
    UNIQUE(file_id, kind)
);
CREATE INDEX IF NOT EXISTS idx_dec_status ON decisions(status);

CREATE TABLE IF NOT EXISTS moves (
    id INTEGER PRIMARY KEY,
    file_id INTEGER NOT NULL,
    from_path TEXT NOT NULL,
    to_path TEXT NOT NULL,
    moved_at TEXT NOT NULL DEFAULT (datetime('now'))
);
"""


def connect(db_path):
    db_path.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(db_path)
    con.row_factory = sqlite3.Row
    con.executescript(SCHEMA)
    con.execute("PRAGMA journal_mode=WAL")
    return con
