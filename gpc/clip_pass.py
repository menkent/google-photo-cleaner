"""Опциональный CLIP-прогон (нужны torch + open_clip, на 3080 — минуты).

Zero-shot метка каждой фотографии: обычное фото / скриншот / документ / чек /
случайный кадр. Метки пишутся в files.clip_label|clip_score, их подхватывает
`gpc detect bad`.
"""
import pathlib

LABELS = {
    "a normal photo of people, a place, an animal or an event": "photo",
    "a screenshot of a phone or computer screen": "screenshot",
    "a photo of a paper document, schedule or text page": "document",
    "a photo of a shop receipt or price tag": "receipt",
    "an accidental photo: floor, pocket, blur, finger over lens": "accidental",
}


def run(con, cfg, batch_size=64):
    try:
        import open_clip
        import torch
        from PIL import Image
    except ImportError as exc:
        raise SystemExit(
            f"clip: нет зависимости ({exc}). Установите: pip install torch open_clip_torch\n"
            "(на Windows: setup.ps1 -Clip, либо вручную "
            "pip install torch --index-url https://download.pytorch.org/whl/cu126)"
        )
    device = "cuda" if torch.cuda.is_available() else (
        "mps" if getattr(torch.backends, "mps", None) and torch.backends.mps.is_available() else "cpu"
    )
    print(f"[clip] устройство: {device}")
    model, _, preprocess = open_clip.create_model_and_transforms(
        "ViT-B-32", pretrained="laion2b_s34b_b79k", device=device
    )
    tokenizer = open_clip.get_tokenizer("ViT-B-32")
    with torch.no_grad():
        text_feat = model.encode_text(tokenizer(list(LABELS)).to(device))
        text_feat /= text_feat.norm(dim=-1, keepdim=True)

    rows = con.execute(
        """SELECT id, relpath FROM files
           WHERE source='archive' AND kind='image' AND immune=0 AND clip_label IS NULL"""
    ).fetchall()
    root = cfg.paths["archive"]
    names = list(LABELS.values())
    done = 0
    for start in range(0, len(rows), batch_size):
        chunk = rows[start : start + batch_size]
        imgs, ids = [], []
        for r in chunk:
            try:
                with Image.open(root / r["relpath"]) as img:
                    imgs.append(preprocess(img.convert("RGB")))
                    ids.append(r["id"])
            except Exception:
                continue
        if not imgs:
            continue
        with torch.no_grad():
            feat = model.encode_image(torch.stack(imgs).to(device))
            feat /= feat.norm(dim=-1, keepdim=True)
            probs = (100.0 * feat @ text_feat.T).softmax(dim=-1).cpu()
        for i, fid in enumerate(ids):
            score, idx = probs[i].max(dim=0)
            con.execute(
                "UPDATE files SET clip_label=?, clip_score=? WHERE id=?",
                (names[int(idx)], float(score), fid),
            )
        done += len(ids)
        con.commit()
        print(f"  {done}/{len(rows)}")
    print(f"[clip] готово: {done}")
