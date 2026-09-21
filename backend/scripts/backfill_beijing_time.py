"""
修正历史时间数据（北京时间 +8h 偏移）
=====================================

背景
----
项目统一为「数据库存 UTC、前端按北京时间展示」后，历史数据中存在一批
由旧逻辑写入的错误记录：用户按【北京时间】录入的截止时间，被旧代码当作
UTC 原样存储，导致前端按北京时间展示时整体偏晚 8 小时。

例如：用户录入考试截止「9/17 10:00（北京）」，旧代码存为 10:00 UTC，
新前端展示为「9/17 18:00」。修正后应存为 02:00 UTC → 展示 10:00（北京）。

修正范围
--------
只调整以下三个【用户录入】的时间字段（统一减 8 小时，使其从「北京墙钟
被当成 UTC」的旧值纠正为正确的 UTC 值）：

  - applications.assessment_deadline  （笔试截止）
  - applications.next_interview_at     （面试时间）
  - applications.offer_deadline        （Offer 截止）

不动的字段
----------
  - applied_at / updated_at / created_at ：这些是系统或"投递发生时刻"，
    多数由服务端 func.now() 以真实 UTC 写入，整体位移会破坏它们，故跳过。

安全
----
默认【只预览不写入】（dry-run）。确认无误后加 `--apply` 才真正改动。
执行前请先备份数据库文件（见文件头部 command 段）。

用法
----
先预览（不改动）：
    python scripts/backfill_beijing_time.py
确认无误后真正修改：
    python scripts/backfill_beijing_time.py --apply
"""
import os
import sys
from datetime import datetime, timedelta

# 允许通过 DATABASE_URL 指定数据库（默认与后端一致）
DB_PATH = os.environ.get("DATABASE_URL", "backend/data/offercabin.db")
if DB_PATH.startswith("sqlite:///"):
    DB_PATH = DB_PATH[len("sqlite:///"):]

TARGET_COLS = ["assessment_deadline", "next_interview_at", "offer_deadline"]
SHIFT = timedelta(hours=-8)  # 北京墙钟存成了 UTC → 减去 8 小时回到正确 UTC


def _norm(v):
    """把 SQLite 取出的字符串/对象，规范成可计算的 datetime；异常返回 None"""
    if v is None or v == "":
        return None
    if isinstance(v, datetime):
        return v
    try:
        s = str(v).strip()
        if s.endswith("Z") or s.endswith("z"):
            s = s[:-1] + "+00:00"
        dt = datetime.fromisoformat(s)
        if dt.tzinfo is not None:
            dt = dt.replace(tzinfo=None)  # 以 naive UTC 统一处理
        return dt
    except ValueError:
        return None


def main(apply: bool) -> int:
    import sqlite3

    if not os.path.exists(DB_PATH):
        print(f"[错误] 未找到数据库: {DB_PATH}")
        print("请确认在项目 backend 目录运行，或设置 DATABASE_URL 指向真实数据库。")
        return 1

    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()
    cur.execute("PRAGMA table_info(applications)")
    cols = [r[1] for r in cur.fetchall()]
    missing = [c for c in TARGET_COLS if c not in cols]
    if missing:
        print(f"[错误] applications 表缺少字段: {missing}")
        conn.close()
        return 1

    plan = []  # (id, company, position, col, old, new)
    rows = cur.execute(
        "SELECT id, company, position FROM applications"
    ).fetchall()
    for cid, company, position in rows:
        for col in TARGET_COLS:
            old = _norm(cur.execute(
                f"SELECT {col} FROM applications WHERE id=?", (cid,)
            ).fetchone()[0])
            if old is None:
                continue
            new = old + SHIFT
            plan.append((cid, company, position, col, old, new))

    print(f"数据库: {DB_PATH}")
    print(f"待修正记录: {len(plan)} 条  (字段: {', '.join(TARGET_COLS)}，偏移 -8h)\n")
    for cid, co, pos, col, old, new in plan:
        print(f"  #{cid:<6} [{co}] {pos or ''}  {col:<22} {old}  ->  {new}")

    if not plan:
        print("没有需要修正的时间字段。")
        conn.close()
        return 0

    if not apply:
        print("\n[dry-run] 以上为预览，未做任何修改。确认无误后加 --apply 生效。")
        conn.close()
        return 0

    n = 0
    for cid, _, _, col, _, new in plan:
        cur.execute(f"UPDATE applications SET {col}=? WHERE id=?", (new.isoformat(), cid))
        n += 1
    conn.commit()
    conn.close()
    print(f"\n[完成] 已修正 {n} 条记录。建议重启一次服务端（SQLite 连接已刷新）。")
    return 0


if __name__ == "__main__":
    sys.exit(main(apply="--apply" in sys.argv))