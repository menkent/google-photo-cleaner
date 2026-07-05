import pathlib

import yaml

DEFAULTS = {
    "immune_albums": [],
    "match": {"time_tolerance_s": 2, "phash_max_distance": 6},
    "series": {
        "max_gap_s": 60,
        "phash_link_distance": 10,
        "min_group": 3,
        "keep_top": 1,
        "keep_top_large": 2,
        "large_group": 6,
    },
    "bad": {
        "blur_sharpness_below": 25.0,
        "dark_brightness_below": 28,
        "bright_brightness_above": 232,
    },
    "showcase": {"max_pixels": 16_000_000, "jpeg_quality": 82},
    "review": {"host": "127.0.0.1", "port": 8878},
}

IMAGE_EXT = {".jpg", ".jpeg", ".png", ".heic", ".heif", ".webp", ".gif", ".bmp", ".tif", ".tiff"}
VIDEO_EXT = {".mp4", ".mov", ".avi", ".m4v", ".3gp", ".mkv", ".wmv", ".mts", ".webm"}


class Config:
    def __init__(self, path):
        self.path = pathlib.Path(path)
        raw = yaml.safe_load(self.path.read_text(encoding="utf-8"))
        data = dict(DEFAULTS)
        for key, val in raw.items():
            if isinstance(val, dict) and isinstance(data.get(key), dict):
                merged = dict(data[key])
                merged.update(val)
                data[key] = merged
            else:
                data[key] = val
        if "paths" not in data:
            raise SystemExit("config: missing 'paths' section")
        self.data = data
        self.paths = {k: pathlib.Path(v) for k, v in data["paths"].items()}
        for required in ("archive", "takeout", "quarantine", "showcase", "state"):
            if required not in self.paths:
                raise SystemExit(f"config: missing paths.{required}")
        self.paths.setdefault("inbox", self.paths["archive"] / "_from_google")

    def __getitem__(self, key):
        return self.data[key]

    @property
    def db_path(self):
        return self.paths["state"] / "gpc.db"
