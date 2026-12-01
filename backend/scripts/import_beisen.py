"""北森题库导入脚本（容器内运行）

用法（容器内）:
    python /app/scripts/import_beisen.py --dir /tmp/practice_import

- 读取 <dir>/questions_<slug>.json（parse_beisen.py 产出）
- 图片复制到 <DATA_DIR>/practice_images/<slug>/（挂载卷，持久化）
- 幂等：按 fingerprint（sha256 of category+stem+answer+analysis）去重，重复跳过
"""
import argparse
import glob
import hashlib
import json
import os
import shutil
import sys
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.core.database import SessionLocal, data_dir
from app.models.practice import Question


def img_dir() -> Path:
    """与 app.api.practice._practice_img_dir 保持一致：
    OFFERCABIN_PRACTICE_IMG_DIR > DATABASE_URL 所在目录 > data_dir"""
    env = os.getenv("OFFERCABIN_PRACTICE_IMG_DIR", "").strip()
    if env:
        return Path(env)
    url = os.getenv("DATABASE_URL", "").strip()
    if url.startswith("sqlite:///") and ":memory:" not in url:
        return Path(url[len("sqlite:///"):]).parent / "practice_images"
    return data_dir() / "practice_images"


IMG_DIR = img_dir()


def fingerprint(q: dict) -> str:
    raw = json.dumps(
        [q.get("category"), q.get("stem"), q.get("answer"), q.get("analysis")],
        ensure_ascii=False,
    )
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True, help="导入目录（含 questions_*.json 与 images/）")
    args = ap.parse_args()

    db = SessionLocal()
    total, added, skipped = 0, 0, 0
    existing = {f[0] for f in db.query(Question.fingerprint).all()}

    for path in sorted(glob.glob(os.path.join(args.dir, "questions_*.json"))):
        slug = os.path.basename(path)[len("questions_"):-len(".json")]
        with open(path, encoding="utf-8") as f:
            questions = json.load(f)

        img_src = os.path.join(args.dir, "images", slug)
        img_dst = IMG_DIR / slug
        img_dst.mkdir(parents=True, exist_ok=True)

        for q in questions:
            total += 1
            fp = fingerprint(q)
            if fp in existing:
                skipped += 1
                continue
            existing.add(fp)

            # 复制该题图片（已存在则覆盖为同文件，幂等）
            imgs = []
            for fname in q.get("images", []):
                src = os.path.join(img_src, fname)
                if os.path.isfile(src):
                    shutil.copyfile(src, img_dst / fname)
                    imgs.append(fname)
                else:
                    print(f"  WARN missing image {slug}/{fname}")

            db.add(Question(
                category=q.get("category") or "其他",
                source=slug,
                fingerprint=fp,
                stem=q.get("stem") or "",
                options=q.get("options") or [],
                answer=(q.get("answer") or "A")[:1],
                analysis=q.get("analysis") or "",
                images=imgs,
            ))
            added += 1
        print(f"[{slug}] file_total={len(questions)}")

    db.commit()
    print(f"DONE total={total} added={added} skipped_dup={skipped}")
    print(f"images dir: {IMG_DIR}")


if __name__ == "__main__":
    main()
