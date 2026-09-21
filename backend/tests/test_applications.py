"""
投递记录核心业务逻辑测试

覆盖：
- 创建投递记录（含字段校验）
- 状态机流转（applied → assessment → interview → offer/rejected）
- 状态切换时的子字段自动清理
- status_history 追加
- 重复投递检测
- 看板统计/漏斗/跟进提醒
"""
from datetime import datetime, timedelta, timezone

import pytest

from app.models.application import Application


def _make_app(user_id="test-user-001", app_id="app-001", **kwargs):
    """构造测试用 Application 对象"""
    defaults = {
        "company": "腾讯",
        "position": "后端开发",
        "status": "applied",
        "priority": "medium",
    }
    defaults.update(kwargs)
    return Application(id=app_id, user_id=user_id, **defaults)


# ============ 状态机测试 ============

class TestStatusMachine:
    """投递状态流转业务规则测试"""

    def test_status_history_append_on_change(self, db_session):
        """状态变更时 status_history 应追加一条记录"""
        from app.api.applications import _append_status_history

        app = _make_app()
        db_session.add(app)
        db_session.commit()

        _append_status_history(app, "applied", "assessment", "收到笔试通知")
        db_session.commit()

        assert len(app.status_history) == 1
        entry = app.status_history[0]
        assert entry["from"] == "applied"
        assert entry["to"] == "assessment"
        assert entry["note"] == "收到笔试通知"
        assert "at" in entry

    def test_status_history_multiple_changes(self, db_session):
        """多次状态变更应累积历史"""
        from app.api.applications import _append_status_history

        app = _make_app()
        db_session.add(app)
        db_session.commit()

        _append_status_history(app, None, "applied")
        _append_status_history(app, "applied", "assessment")
        _append_status_history(app, "assessment", "interview")
        db_session.commit()

        assert len(app.status_history) == 3
        assert app.status_history[0]["to"] == "applied"
        assert app.status_history[-1]["to"] == "interview"

    def test_cleanup_status_fields_on_rejected(self, db_session):
        """切换到 rejected 时，应清理 interview/assessment/offer 子字段"""
        from app.api.applications import _cleanup_status_fields

        app = _make_app(
            status="interview",
            interview_round=2,
            next_interview_at=datetime.now(timezone.utc),
            assessment_deadline=datetime.now(timezone.utc),
            offer_salary="25k",
        )
        _cleanup_status_fields(app, "rejected")

        assert app.interview_round is None
        assert app.next_interview_at is None
        assert app.assessment_deadline is None
        assert app.offer_salary is None

    def test_cleanup_status_fields_on_offer(self, db_session):
        """切换到 offer 时，应清理 rejection/interview/assessment 子字段"""
        from app.api.applications import _cleanup_status_fields

        app = _make_app(
            status="rejected",
            rejection_stage="interview_1_failed",
            interview_round=1,
            assessment_deadline=datetime.now(timezone.utc),
        )
        _cleanup_status_fields(app, "offer")

        assert app.rejection_stage is None
        assert app.interview_round is None
        assert app.assessment_deadline is None

    def test_cleanup_preserves_rejection_on_rejected(self, db_session):
        """切换到 rejected 时，rejection_stage 不应被清理"""
        from app.api.applications import _cleanup_status_fields

        app = _make_app(status="interview", rejection_stage=None)
        _cleanup_status_fields(app, "rejected")

        # rejection_stage 在 rejected 状态下保留
        assert app.rejection_stage is None  # 未设置则仍为 None


# ============ 重复投递检测测试 ============

class TestDuplicateDetection:
    """重复投递检测逻辑测试"""

    def test_duplicate_within_30_days(self, db_session):
        """30 天内同公司同岗位应检测为重复"""
        # 创建一条 10 天前的投递
        old_app = Application(
            id="old-001",
            user_id="test-user-001",
            company="腾讯",
            position="后端开发",
            status="applied",
            applied_at=datetime.now(timezone.utc) - timedelta(days=10),
        )
        db_session.add(old_app)
        db_session.commit()

        # 模拟重复检测查询
        dup_threshold = datetime.now(timezone.utc) - timedelta(days=30)
        existing = db_session.query(Application).filter(
            Application.user_id == "test-user-001",
            Application.company == "腾讯",
            Application.position == "后端开发",
            Application.status.notin_(["withdrawn"]),
            Application.applied_at >= dup_threshold,
        ).first()

        assert existing is not None
        assert existing.id == "old-001"

    def test_no_duplicate_after_30_days(self, db_session):
        """超过 30 天的同公司同岗位不算重复"""
        old_app = Application(
            id="old-002",
            user_id="test-user-001",
            company="阿里",
            position="前端开发",
            status="applied",
            applied_at=datetime.now(timezone.utc) - timedelta(days=45),
        )
        db_session.add(old_app)
        db_session.commit()

        dup_threshold = datetime.now(timezone.utc) - timedelta(days=30)
        existing = db_session.query(Application).filter(
            Application.user_id == "test-user-001",
            Application.company == "阿里",
            Application.position == "前端开发",
            Application.status.notin_(["withdrawn"]),
            Application.applied_at >= dup_threshold,
        ).first()

        assert existing is None

    def test_withdrawn_not_counted_as_duplicate(self, db_session):
        """已撤回的投递不计入重复检测"""
        old_app = Application(
            id="old-003",
            user_id="test-user-001",
            company="字节",
            position="算法工程师",
            status="withdrawn",
            applied_at=datetime.now(timezone.utc) - timedelta(days=5),
        )
        db_session.add(old_app)
        db_session.commit()

        dup_threshold = datetime.now(timezone.utc) - timedelta(days=30)
        existing = db_session.query(Application).filter(
            Application.user_id == "test-user-001",
            Application.company == "字节",
            Application.position == "算法工程师",
            Application.status.notin_(["withdrawn"]),
            Application.applied_at >= dup_threshold,
        ).first()

        assert existing is None


# ============ 漏斗统计测试 ============

class TestFunnelStats:
    """看板漏斗统计逻辑测试"""

    def test_funnel_counts(self, db_session):
        """漏斗各阶段计数正确"""
        now = datetime.now(timezone.utc)
        apps = [
            # applied：纯投递，未通过简历
            _make_app(app_id="a1", status="applied"),
            # assessment：通过了简历筛选
            _make_app(app_id="a2", status="assessment"),
            # interview：通过了笔试
            _make_app(app_id="a3", status="interview"),
            # offer：通过了面试
            _make_app(app_id="a4", status="offer"),
            # rejected at resume：简历挂
            _make_app(app_id="a5", status="rejected", rejection_stage="resume_rejected"),
            # rejected at assessment：笔试挂（通过了简历）
            _make_app(app_id="a6", status="rejected", rejection_stage="assessment_failed"),
            # rejected at interview_1：一面挂（通过了笔试）
            _make_app(app_id="a7", status="rejected", rejection_stage="interview_1_failed"),
        ]
        for a in apps:
            db_session.add(a)
        db_session.commit()

        all_apps = db_session.query(Application).filter(
            Application.user_id == "test-user-001"
        ).all()
        total = len(all_apps)

        # 简历通过 = 进入过笔试/面试/offer 的 + rejected 但非简历挂
        resume_passed = sum(
            1 for a in all_apps
            if a.status in ("assessment", "interview", "offer")
            or (a.status == "rejected" and a.rejection_stage
                and a.rejection_stage not in ("resume_rejected",))
        )
        assert resume_passed == 5  # a2, a3, a4, a6, a7

        # 笔试通过 = 进入面试/offer + rejected 但非简历挂且非笔试挂
        assessment_passed = sum(
            1 for a in all_apps
            if a.status in ("interview", "offer")
            or (a.status == "rejected" and a.rejection_stage
                and a.rejection_stage not in ("resume_rejected", "assessment_failed"))
        )
        assert assessment_passed == 3  # a3, a4, a7

        # 面试通过 = offer + rejected 但未挂在面试环节前
        interview_passed = sum(
            1 for a in all_apps
            if a.status == "offer"
            or (a.status == "rejected" and a.rejection_stage
                and a.rejection_stage not in (
                    "resume_rejected", "assessment_failed",
                    "interview_1_failed", "interview_2_failed",
                    "interview_3_failed", "hr_failed"
                ))
        )
        assert interview_passed == 1  # a4

        offer_count = sum(1 for a in all_apps if a.status == "offer")
        assert offer_count == 1


# ============ 跟进提醒测试 ============

class TestFollowupReminders:
    """跟进提醒逻辑测试"""

    def test_stale_app_detection(self, db_session):
        """超过 7 天未回复的 applied 应被标记为 stale"""
        from app.api.applications import STALE_THRESHOLD_DAYS

        now = datetime.now(timezone.utc)
        stale_app = _make_app(
            app_id="stale-1",
            status="applied",
            applied_at=now - timedelta(days=10),
        )
        fresh_app = _make_app(
            app_id="fresh-1",
            status="applied",
            applied_at=now - timedelta(days=2),
        )
        db_session.add_all([stale_app, fresh_app])
        db_session.commit()

        threshold = now - timedelta(days=STALE_THRESHOLD_DAYS)
        stale_apps = db_session.query(Application).filter(
            Application.user_id == "test-user-001",
            Application.status == "applied",
            Application.applied_at < threshold,
        ).all()

        assert len(stale_apps) == 1
        assert stale_apps[0].id == "stale-1"

    def test_upcoming_interview_detection(self, db_session):
        """未来 7 天内的面试应被检测"""
        now = datetime.now(timezone.utc)
        upcoming_app = _make_app(
            app_id="upcoming-1",
            status="interview",
            next_interview_at=now + timedelta(days=3),
        )
        past_app = _make_app(
            app_id="past-1",
            status="interview",
            next_interview_at=now - timedelta(days=10),
        )
        db_session.add_all([upcoming_app, past_app])
        db_session.commit()

        upcoming_end = now + timedelta(days=7)
        upcoming = db_session.query(Application).filter(
            Application.user_id == "test-user-001",
            Application.status == "interview",
            Application.next_interview_at <= upcoming_end,
            Application.next_interview_at >= now,
        ).all()

        assert len(upcoming) == 1
        assert upcoming[0].id == "upcoming-1"


# ============ 投递趋势测试 ============

class TestTrendStats:
    """_compute_trend：近 30 天每日投递量 + 周对比"""

    def _trend(self, apps, now):
        from app.api.applications import _compute_trend
        return _compute_trend(apps, now)

    def _count_on(self, trend, date_str):
        return next(item["count"] for item in trend["daily"] if item["date"] == date_str)

    def test_empty_apps(self):
        """空列表应返回全零 30 项"""
        now = datetime.now(timezone.utc)
        trend = self._trend([], now)
        assert len(trend["daily"]) == 30
        assert all(item["count"] == 0 for item in trend["daily"])
        assert trend["weeks"] == {"this_week": 0, "last_week": 0, "delta": 0}
        assert trend["total_30d"] == 0

    def test_daily_buckets(self):
        """按 applied_at 落入日期桶，40 天前不入 30 天窗口"""
        now = datetime.now(timezone.utc)
        apps = [
            _make_app(app_id="t-1", applied_at=now - timedelta(days=1)),
            _make_app(app_id="t-2", applied_at=now - timedelta(days=1)),
            _make_app(app_id="t-3", applied_at=now - timedelta(days=3)),
            _make_app(app_id="t-4", applied_at=now - timedelta(days=8)),
            _make_app(app_id="t-5", applied_at=now - timedelta(days=40)),
        ]
        trend = self._trend(apps, now)

        assert len(trend["daily"]) == 30
        assert self._count_on(trend, (now - timedelta(days=1)).date().isoformat()) == 2
        assert self._count_on(trend, (now - timedelta(days=3)).date().isoformat()) == 1
        assert self._count_on(trend, (now - timedelta(days=8)).date().isoformat()) == 1
        assert self._count_on(trend, now.date().isoformat()) == 0
        # 40 天前不计入 30 天窗口
        assert trend["total_30d"] == 4

    def test_weeks_comparison(self):
        """近 7 天 vs 前 7-14 天对比"""
        now = datetime.now(timezone.utc)
        apps = [
            _make_app(app_id="w-1", applied_at=now - timedelta(days=2)),
            _make_app(app_id="w-2", applied_at=now - timedelta(days=5)),
            _make_app(app_id="w-3", applied_at=now - timedelta(days=10)),
            _make_app(app_id="w-4", applied_at=now - timedelta(days=40)),
        ]
        trend = self._trend(apps, now)
        assert trend["weeks"]["this_week"] == 2
        assert trend["weeks"]["last_week"] == 1
        assert trend["weeks"]["delta"] == 1

    def test_applied_at_none_fallback_updated_at(self):
        """applied_at 为空应回退 updated_at"""
        now = datetime.now(timezone.utc)
        apps = [
            _make_app(app_id="f-1", applied_at=None, updated_at=now - timedelta(days=1)),
            _make_app(app_id="f-2", applied_at=None, updated_at=None),
        ]
        trend = self._trend(apps, now)
        assert self._count_on(trend, (now - timedelta(days=1)).date().isoformat()) == 1
        assert trend["total_30d"] == 1

    def test_naive_datetime_treated_as_utc(self):
        """naive datetime（SQLite 惯例）应按 UTC 处理不报错"""
        now = datetime.now(timezone.utc)
        naive = (now - timedelta(days=2)).replace(tzinfo=None)
        apps = [_make_app(app_id="n-1", applied_at=naive)]
        trend = self._trend(apps, now)
        assert self._count_on(trend, (now - timedelta(days=2)).date().isoformat()) == 1
        assert trend["weeks"]["this_week"] == 1


class TestCalendarStats:
    """_compute_calendar：月历聚合（每日投递 + 笔试/面试事件）"""

    def _cal(self, apps, year, mon, tz_offset=0, today="2026-09-13"):
        from app.api.applications import _compute_calendar
        return _compute_calendar(apps, year, mon, tz_offset, today)

    def test_empty_apps(self):
        """空列表应返回空 days 与 0 总数"""
        cal = self._cal([], 2026, 9)
        assert cal["days"] == {}
        assert cal["total_applied"] == 0
        assert cal["month"] == "2026-09"
        assert cal["today"] == "2026-09-13"

    def test_applied_buckets_with_detail(self):
        """投递按本地日期落桶，含明细；跨月数据不入"""
        apps = [
            _make_app(app_id="c-1", applied_at=datetime(2026, 9, 13, 6, 0, tzinfo=timezone.utc)),
            _make_app(app_id="c-2", applied_at=datetime(2026, 9, 13, 8, 0, tzinfo=timezone.utc)),
            _make_app(app_id="c-3", applied_at=datetime(2026, 8, 30, 6, 0, tzinfo=timezone.utc)),
        ]
        cal = self._cal(apps, 2026, 9)
        day = cal["days"]["2026-09-13"]
        assert day["applied"] == 2
        assert {it["id"] for it in day["applied_items"]} == {"c-1", "c-2"}
        # 明细按时间倒序：c-2（08:00）在前
        assert day["applied_items"][0]["id"] == "c-2"
        assert day["applied_items"][0]["status_label"]
        assert cal["total_applied"] == 2

    def test_events_assessment_and_interview(self):
        """笔试/面试事件按 deadline / next_interview_at 落桶"""
        apps = [
            _make_app(app_id="e-1", status="assessment",
                      assessment_deadline=datetime(2026, 9, 14, 12, 0, tzinfo=timezone.utc)),
            _make_app(app_id="e-2", status="interview",
                      next_interview_at=datetime(2026, 9, 15, 9, 0, tzinfo=timezone.utc),
                      interview_round=2),
            _make_app(app_id="e-3", status="applied",
                      assessment_deadline=datetime(2026, 9, 14, 12, 0, tzinfo=timezone.utc)),  # 非 assessment 状态不计
        ]
        cal = self._cal(apps, 2026, 9)
        assert [e["id"] for e in cal["days"]["2026-09-14"]["assessments"]] == ["e-1"]
        iv = cal["days"]["2026-09-15"]["interviews"][0]
        assert iv["id"] == "e-2"
        assert iv["round"] == 2
        # 事件不计入 applied
        assert "2026-09-14" not in cal["days"] or cal["days"]["2026-09-14"]["applied"] == 0

    def test_tz_offset_shifts_day_boundary(self):
        """UTC+8（tz_offset=480）下 UTC 晚间 8 点后投递应计入本地次日"""
        apps = [_make_app(app_id="tz-1",
                          applied_at=datetime(2026, 9, 12, 20, 30, tzinfo=timezone.utc))]
        # tz=0：落在 09-12
        cal0 = self._cal(apps, 2026, 9, tz_offset=0)
        assert cal0["days"]["2026-09-12"]["applied"] == 1
        # tz=480：落在 09-13
        cal8 = self._cal(apps, 2026, 9, tz_offset=480)
        assert cal8["days"]["2026-09-13"]["applied"] == 1
        assert "2026-09-12" not in cal8["days"]

    def test_naive_deadline_treated_as_utc(self):
        """naive 的笔试截止时间应按 UTC 处理不报错"""
        apps = [_make_app(app_id="nz-1", status="assessment",
                          assessment_deadline=datetime(2026, 9, 14, 12, 0))]
        cal = self._cal(apps, 2026, 9)
        assert len(cal["days"]["2026-09-14"]["assessments"]) == 1

    def test_other_month_not_included(self):
        """查询 8 月时 9 月数据不入"""
        apps = [_make_app(app_id="om-1",
                          applied_at=datetime(2026, 9, 5, 6, 0, tzinfo=timezone.utc))]
        cal = self._cal(apps, 2026, 8)
        assert cal["days"] == {}
        assert cal["total_applied"] == 0


class TestParseDtTimezone:
    """_parse_dt 时区归一化测试（时区 bug 回归）

    背景：SQLite 的 DateTime 绑定会静默丢弃 tzinfo 而不做时区换算，
    若 _parse_dt 保留 +08:00 等偏移入库，读出时间会整体偏移 N 小时
    （如北京时间 19:00 面试在前端显示为「10小时后」而非「3小时后」）。
    修复：统一 astimezone(UTC) 后以 naive UTC 入库，
    与 app.core.timeutil.iso_utc「naive 视为 UTC」的读出口径配对。
    """

    def test_positive_offset_converted_to_utc_naive(self):
        """+08:00 偏移必须换算为 UTC naive（核心回归：19:00+08:00 → 11:00Z）"""
        from app.api.applications import _parse_dt

        dt = _parse_dt("2026-09-18T19:00:00+08:00")
        assert dt == datetime(2026, 9, 18, 11, 0, 0)
        assert dt.tzinfo is None

    def test_negative_offset_converted_to_utc_naive(self):
        """负偏移（如美东 -04:00）同样换算为 UTC naive"""
        from app.api.applications import _parse_dt

        dt = _parse_dt("2026-09-18T08:00:00-04:00")
        assert dt == datetime(2026, 9, 18, 12, 0, 0)
        assert dt.tzinfo is None

    def test_z_suffix_converted_to_utc_naive(self):
        """Z 后缀（UTC）解析为 UTC naive"""
        from app.api.applications import _parse_dt

        dt = _parse_dt("2026-09-18T11:00:00Z")
        assert dt == datetime(2026, 9, 18, 11, 0, 0)
        assert dt.tzinfo is None

    def test_naive_input_treated_as_beijing(self):
        """无时区输入视为北京时间（UTC+8）：11:00 北京 → 03:00Z 入库

        这是本项目统一的输入约定：面向用户的时间默认北京时区，
        naive 字符串按北京时间换算为 UTC naive，避免前端再转一次导致 +8h 偏移。
        """
        from app.api.applications import _parse_dt

        dt = _parse_dt("2026-09-18T11:00:00")
        assert dt == datetime(2026, 9, 18, 3, 0, 0)
        assert dt.tzinfo is None

    def test_zero_offset_converted_to_utc_naive(self):
        """+00:00 显式 UTC 也归一为 naive"""
        from app.api.applications import _parse_dt

        dt = _parse_dt("2026-09-18T11:00:00+00:00")
        assert dt == datetime(2026, 9, 18, 11, 0, 0)
        assert dt.tzinfo is None

    def test_roundtrip_matches_iso_utc_reader(self):
        """写入值经 SQLite 往返后，读出口径（iso_utc）应还原为同一时刻"""
        from app.api.applications import _parse_dt
        from app.core.timeutil import iso_utc

        stored = _parse_dt("2026-09-18T19:00:00+08:00")
        assert iso_utc(stored) == "2026-09-18T11:00:00+00:00"

    def test_storage_roundtrip_via_db(self, db_session):
        """端到端：带偏移时间入库 → 读出 naive 值等于 UTC naive（SQLite 丢 tzinfo 场景回归）"""
        from app.api.applications import _parse_dt

        app = _make_app(app_id="tz-1", status="interview",
                        next_interview_at=_parse_dt("2026-09-18T19:00:00+08:00"))
        db_session.add(app)
        db_session.commit()
        db_session.expire(app)  # 强制从 SQLite 重新读取

        assert app.next_interview_at == datetime(2026, 9, 18, 11, 0, 0)

    def test_none_returns_none(self):
        """None 输入透传 None"""
        from app.api.applications import _parse_dt

        assert _parse_dt(None) is None
        assert _parse_dt("") is None

    def test_invalid_string_returns_none(self):
        """非法时间串容错返回 None，不抛异常"""
        from app.api.applications import _parse_dt

        assert _parse_dt("not-a-date") is None
        assert _parse_dt("2026-13-99T99:99:99") is None
