/**
 * 投递总览视图 — 今日日程 + 统计概览 + 趋势折线 + 投递日历（详情右栏分页） + 流程状态/拒绝 + 跟进提醒
 * Editorial 数据版面：栏目编号 + 折线图 + 日历 + staggered 入场
 */
(function (global) {
    'use strict';

    const API = global.OfferCabinAPI;
    const Motion = global.OfferCabinMotion;
    const esc = API.esc.bind(API);

    // ============ 状态 ============

    const state = {
        stats: null,
        followups: null,
        trend: null,
        calendar: null,        // { month, today, days }
        calMonth: null,        // 当前查看的月份 YYYY-MM
        calSelected: null,     // 选中的日期 YYYY-MM-DD
        calPage: 1,            // 日历详情投递列表当前页
        calPageDate: null,     // 分页所属日期（切换日期时重置页码）
        loading: true,
    };

    let root = null;
    let _resizeHandler = null;
    let _resizeTimer = null;

    // ============ CSS ============

    const CSS_ID = 'overview-styles';

    function injectStyles() {
        if (document.getElementById(CSS_ID)) return;
        const style = document.createElement('style');
        style.id = CSS_ID;
        style.textContent = `
.ov-view { padding-bottom: 0; height: 100%; display: flex; flex-direction: column; overflow-y: auto; }

/* --- 标题行：日期戳（报纸日期栏） --- */
.ov-datestamp {
    margin-left: auto;
    font-family: var(--font-mono);
    font-size: 0.72rem;
    color: var(--ink-soft);
    letter-spacing: 0.5px;
    display: flex;
    align-items: center;
    gap: 0.45rem;
}
.ov-datestamp::before {
    content: '';
    width: 7px;
    height: 7px;
    background: var(--terra);
    border-radius: 2px;
    transform: rotate(-3deg);
    box-shadow: 1.5px 1.5px 0 var(--terra-soft);
}

/* --- 今日日程置顶条 --- */
.ov-today { margin-bottom: 1rem; flex-shrink: 0; }
.ov-today-inner {
    display: flex;
    align-items: stretch;
    gap: 0.7rem;
    overflow-x: auto;
    padding: 2px;
}
.ov-today-chip {
    flex: 0 0 auto;
    display: flex;
    align-items: center;
    gap: 0.55rem;
    background: var(--card);
    border: 1px solid var(--line);
    border-left: 3px solid var(--ink-faint);
    border-radius: 8px;
    padding: 0.55rem 0.85rem;
    font-size: 0.78rem;
    color: var(--ink);
    cursor: pointer;
    white-space: nowrap;
    transition: box-shadow 0.2s var(--ease), transform 0.2s var(--ease);
}
.ov-today-chip:hover { box-shadow: var(--shadow-md); transform: translateY(-1px); }
.ov-today-chip.interview { border-left-color: var(--st-interview); }
.ov-today-chip.assessment { border-left-color: var(--st-assessment); }
.ov-today-chip.overdue {
    border-left-color: var(--warn);
    background: linear-gradient(135deg, color-mix(in srgb, var(--warn) 8%, var(--card)), var(--card) 60%);
}
.ov-today-time {
    font-family: var(--font-mono);
    font-size: 0.72rem;
    font-weight: 700;
    color: var(--olive-dark);
    background: var(--olive-soft);
    padding: 0.12rem 0.45rem;
    border-radius: 6px;
}
.ov-today-chip.interview .ov-today-time {
    color: var(--st-interview-deep);
    background: var(--st-interview-soft);
}
.ov-today-chip.assessment .ov-today-time {
    color: var(--st-assessment-deep);
    background: var(--st-assessment-soft);
}
.ov-today-chip.overdue .ov-today-time {
    color: color-mix(in srgb, var(--warn) 75%, var(--ink));
    background: color-mix(in srgb, var(--warn) 15%, transparent);
}
.ov-today-label { font-weight: 600; }
.ov-today-co { color: var(--ink-soft); }

/* --- 统计栏：编辑数据卡 --- */
.ov-stats-bar {
    display: grid;
    grid-template-columns: repeat(4, 1fr);
    gap: 0.9rem;
    margin-bottom: 1rem;
    flex-shrink: 0;
}
.ov-stat-card {
    background: var(--card);
    border: 1px solid var(--line);
    border-radius: 10px;
    padding: 0.95rem 1.2rem 0.85rem;
    position: relative;
    overflow: hidden;
    transition: box-shadow 0.25s var(--ease), transform 0.25s var(--ease);
}
.ov-stat-card::after {
    content: '';
    position: absolute;
    top: 1.15rem;
    left: 0;
    width: 3px;
    height: 1.35rem;
    background: var(--olive);
    border-radius: 0 3px 3px 0;
    transition: height 0.3s var(--ease-out);
}
.ov-stat-card.accent-info::after { background: var(--info); }
.ov-stat-card.accent-success::after { background: var(--success); }
.ov-stat-card.accent-warn::after { background: var(--warn); }
.ov-stat-card:hover { box-shadow: var(--shadow-md); transform: translateY(-2px); }
.ov-stat-card:hover::after { height: calc(100% - 2.3rem); }
.ov-stat-head {
    display: flex;
    justify-content: space-between;
    align-items: baseline;
    margin-bottom: 0.35rem;
}
.ov-stat-label {
    font-size: 0.76rem;
    color: var(--ink-soft);
    font-family: var(--font-mono);
    letter-spacing: 0.5px;
    text-transform: uppercase;
}
.ov-stat-no {
    font-family: var(--font-mono);
    font-size: 0.68rem;
    font-weight: 500;
    color: var(--ink-ghost);
    letter-spacing: 1px;
}
.ov-stat-value {
    font-family: var(--font-serif);
    font-size: 2.15rem;
    font-weight: 900;
    color: var(--ink);
    line-height: 1.05;
    letter-spacing: -0.5px;
}
.ov-stat-sub {
    font-size: 0.72rem;
    color: var(--ink-faint);
    margin-top: 0.45rem;
    padding-top: 0.45rem;
    border-top: 1px solid var(--line-faint);
}
.ov-stat-card.accent-info .ov-stat-value { color: color-mix(in srgb, var(--info) 82%, var(--ink)); }
.ov-stat-card.accent-success .ov-stat-value { color: color-mix(in srgb, var(--success) 82%, var(--ink)); }
.ov-stat-card.accent-warn .ov-stat-value { color: color-mix(in srgb, var(--warn) 82%, var(--ink)); }

/* --- 通用分析面板：栏目编号风格 --- */
.ov-panel {
    background: var(--card);
    border: 1px solid var(--line);
    border-radius: 10px;
    padding: 1rem 1.2rem 1.1rem;
    margin-bottom: 1rem;
    flex-shrink: 0;
}
.ov-panel-head {
    display: flex;
    justify-content: space-between;
    align-items: baseline;
    margin-bottom: 0.85rem;
    gap: 0.5rem;
    padding-bottom: 0.55rem;
    border-bottom: 1px solid var(--line-faint);
}
.ov-panel-title {
    font-size: 0.86rem;
    font-weight: 700;
    color: var(--ink);
    white-space: nowrap;
    display: flex;
    align-items: baseline;
    gap: 0.5rem;
}
.ov-panel-no {
    font-family: var(--font-mono);
    font-size: 0.7rem;
    font-weight: 500;
    color: var(--olive);
    letter-spacing: 1px;
}
.ov-panel-sub {
    font-size: 0.72rem;
    color: var(--ink-faint);
    font-family: var(--font-mono);
    text-align: right;
}
.ov-panel-sub strong { color: var(--terra-deep); font-weight: 500; }

/* --- 投递趋势：折线图 + hover tooltip --- */
.ov-trend-wrap { position: relative; }
.ov-trend-chart { width: 100%; height: 190px; display: block; }
.ov-trend-grid { stroke: var(--line-faint); stroke-width: 1; }
.ov-trend-area { fill: url(#ovAreaGrad); }
.ov-trend-line {
    fill: none;
    stroke: var(--olive);
    stroke-width: 2;
    stroke-linejoin: round;
    stroke-linecap: round;
}
.ov-trend-dot {
    fill: var(--card);
    stroke: var(--olive);
    stroke-width: 1.6;
    transition: r 0.15s var(--ease);
}
.ov-trend-dot.zero { stroke: var(--ink-ghost); }
.ov-trend-dot.today { stroke: var(--terra); fill: var(--terra-soft); }
.ov-trend-dot.hover { r: 4.5; }
.ov-trend-guide { stroke: var(--olive); stroke-width: 1; stroke-dasharray: 3 3; opacity: 0; }
.ov-trend-guide.on { opacity: 0.5; }
.ov-trend-tick { font-family: var(--font-mono); font-size: 9px; fill: var(--ink-faint); }
.ov-trend-ytick { font-family: var(--font-mono); font-size: 9px; fill: var(--ink-ghost); }
.ov-trend-tip {
    position: absolute;
    top: 0;
    left: 0;
    transform: translate(-50%, -110%);
    background: var(--ink);
    color: var(--paper-light);
    font-family: var(--font-mono);
    font-size: 0.7rem;
    line-height: 1.45;
    padding: 0.3rem 0.55rem;
    border-radius: 6px;
    white-space: nowrap;
    pointer-events: none;
    opacity: 0;
    transition: opacity 0.12s var(--ease);
    z-index: 5;
    box-shadow: var(--shadow-md);
}
.ov-trend-tip.on { opacity: 1; }
.ov-trend-tip b { font-size: 0.78rem; }

/* --- 投递日历：左网格 + 右详情 --- */
.ov-cal-body {
    display: grid;
    grid-template-columns: minmax(0, 1.5fr) minmax(0, 1fr);
    gap: 1.1rem;
    align-items: start;
}
.ov-cal-nav {
    display: flex;
    align-items: center;
    gap: 0.4rem;
}
.ov-cal-nav-btn {
    width: 22px;
    height: 22px;
    display: grid;
    place-items: center;
    border: 1px solid var(--line);
    border-radius: 5px;
    background: var(--card);
    color: var(--ink-soft);
    cursor: pointer;
    font-size: 0.7rem;
    line-height: 1;
    transition: border-color 0.15s var(--ease), color 0.15s var(--ease);
}
.ov-cal-nav-btn:hover { border-color: var(--olive); color: var(--olive); }
.ov-cal-month {
    font-family: var(--font-mono);
    font-size: 0.78rem;
    font-weight: 700;
    color: var(--ink);
    letter-spacing: 1px;
}
.ov-cal-grid {
    display: grid;
    grid-template-columns: repeat(7, 1fr);
    gap: 4px;
}
.ov-cal-dow {
    font-family: var(--font-mono);
    font-size: 0.62rem;
    color: var(--ink-faint);
    text-align: center;
    padding: 0.2rem 0 0.3rem;
}
.ov-cal-cell {
    position: relative;
    min-height: 48px;
    border: 1px solid transparent;
    border-radius: 6px;
    padding: 0.3rem 0.4rem;
    cursor: pointer;
    transition: background 0.15s var(--ease), border-color 0.15s var(--ease);
    display: flex;
    flex-direction: column;
    gap: 1px;
}
.ov-cal-cell:hover { background: var(--paper-deep); }
.ov-cal-cell.dim { opacity: 0.35; cursor: default; }
.ov-cal-cell.dim:hover { background: transparent; }
/* 投递量热力底色（1-2 / 3-4 / 5+ 三档） */
.ov-cal-cell.heat-1 { background: color-mix(in srgb, var(--olive) 8%, transparent); }
.ov-cal-cell.heat-2 { background: color-mix(in srgb, var(--olive) 16%, transparent); }
.ov-cal-cell.heat-3 { background: color-mix(in srgb, var(--olive) 26%, transparent); }
.ov-cal-cell.heat-1:hover { background: color-mix(in srgb, var(--olive) 13%, transparent); }
.ov-cal-cell.heat-2:hover { background: color-mix(in srgb, var(--olive) 21%, transparent); }
.ov-cal-cell.heat-3:hover { background: color-mix(in srgb, var(--olive) 31%, transparent); }
.ov-cal-cell.selected { background: var(--olive-soft); border-color: color-mix(in srgb, var(--olive) 35%, transparent); }
.ov-cal-cell.has-today { border-color: var(--terra); }
.ov-cal-day {
    font-family: var(--font-mono);
    font-size: 0.7rem;
    color: var(--ink-soft);
    line-height: 1.2;
}
/* 有投递的日期：日期号弱化为角标，投递数成为主角 */
.ov-cal-cell.has-applied .ov-cal-day { font-size: 0.58rem; color: var(--ink-ghost); }
.ov-cal-cell.selected .ov-cal-day { color: var(--olive-dark); font-weight: 700; }
.ov-cal-count {
    font-family: var(--font-serif);
    font-size: 1.02rem;
    font-weight: 900;
    color: var(--olive-dark);
    line-height: 1.1;
    letter-spacing: -0.5px;
}
.ov-cal-cell.heat-3 .ov-cal-count { color: color-mix(in srgb, var(--olive-dark) 80%, #000 6%); }
.ov-cal-count.zero { color: var(--ink-ghost); font-weight: 400; }
.ov-cal-dots { display: flex; gap: 3px; margin-top: auto; }
.ov-cal-dot {
    width: 6px;
    height: 6px;
    border-radius: 50%;
}
.ov-cal-dot.assessment { background: var(--st-assessment); }
.ov-cal-dot.interview { background: var(--st-interview); }
/* 图例：随月份导航行右侧排布 */
.ov-cal-legend {
    display: flex;
    gap: 0.9rem;
    margin-left: auto;
    font-size: 0.68rem;
    color: var(--ink-faint);
    font-family: var(--font-mono);
}
.ov-cal-legend span { display: inline-flex; align-items: center; gap: 0.3rem; }
.ov-cal-legend i {
    width: 7px;
    height: 7px;
    border-radius: 50%;
    display: inline-block;
}
.ov-cal-legend i.applied { background: var(--olive); border-radius: 2px; }
.ov-cal-legend i.assessment { background: var(--st-assessment); }
.ov-cal-legend i.interview { background: var(--st-interview); }

/* 日历详情：右栏展示某日投递 + 安排 */
.ov-cal-detail {
    padding-left: 1.1rem;
    border-left: 1px solid var(--line-faint);
    max-height: 352px;
    overflow-y: auto;
    scrollbar-width: thin;
}
.ov-cal-detail-title {
    font-size: 0.78rem;
    font-weight: 700;
    color: var(--ink);
    margin-bottom: 0.5rem;
    display: flex;
    align-items: baseline;
    gap: 0.45rem;
}
.ov-cal-detail-title .ov-cal-detail-sub {
    font-family: var(--font-mono);
    font-size: 0.68rem;
    font-weight: 400;
    color: var(--ink-faint);
}
/* 当日统计行 */
.ov-cal-stats {
    display: flex;
    gap: 0.4rem;
    margin-bottom: 0.55rem;
    font-family: var(--font-mono);
    font-size: 0.66rem;
    color: var(--ink-faint);
}
.ov-cal-stats span {
    background: var(--paper-deep);
    border: 1px solid var(--line-faint);
    border-radius: 6px;
    padding: 0.1rem 0.5rem;
    white-space: nowrap;
}
.ov-cal-stats b {
    color: var(--olive-dark);
    font-size: 0.76rem;
    font-family: var(--font-serif);
    font-weight: 900;
    margin-left: 1px;
}
/* 当日无记录空状态 */
.ov-cal-empty {
    display: flex;
    flex-direction: column;
    align-items: center;
    gap: 0.3rem;
    margin-top: 1.2rem;
    padding: 1.4rem 0.6rem;
    border: 1px dashed var(--line-faint);
    border-radius: 8px;
    font-size: 0.72rem;
    color: var(--ink-ghost);
    font-family: var(--font-mono);
}
.ov-cal-empty-mark {
    font-size: 1.2rem;
    color: var(--line);
    line-height: 1;
    letter-spacing: 2px;
}
.ov-cal-ev {
    display: flex;
    align-items: center;
    gap: 0.45rem;
    font-size: 0.75rem;
    color: var(--ink-soft);
    padding: 0.3rem 0.45rem;
    border-radius: 5px;
    cursor: pointer;
    transition: background 0.15s var(--ease);
    overflow: hidden;
    white-space: nowrap;
    text-overflow: ellipsis;
}
.ov-cal-ev:hover { background: var(--olive-soft); color: var(--olive-dark); }
.ov-cal-ev .ev-tag {
    flex: 0 0 auto;
    font-family: var(--font-mono);
    font-size: 0.64rem;
    font-weight: 700;
    padding: 0.05rem 0.4rem;
    border-radius: 4px;
}
.ov-cal-ev.ev-applied .ev-tag { color: var(--olive-dark); background: var(--olive-soft); }
.ov-cal-ev.ev-assessment .ev-tag { color: var(--st-assessment-deep); background: var(--st-assessment-soft); }
.ov-cal-ev.ev-interview .ev-tag { color: var(--st-interview-deep); background: var(--st-interview-soft); }
.ov-cal-ev.ev-past .ev-tag { color: var(--ink-faint); background: var(--paper-deep); text-decoration: line-through; }
.ov-cal-ev .ev-co { color: var(--ink); font-weight: 600; }
/* 日历详情投递列表分页 */
.ov-cal-pager {
    display: flex;
    align-items: center;
    justify-content: center;
    gap: 0.5rem;
    margin-top: 0.5rem;
    padding-top: 0.55rem;
    border-top: 1px dashed var(--line-faint);
}
.ov-cal-pager-btn {
    width: 22px;
    height: 22px;
    display: grid;
    place-items: center;
    border: 1px solid var(--line);
    border-radius: 5px;
    background: var(--card);
    color: var(--ink-soft);
    cursor: pointer;
    font-size: 0.7rem;
    line-height: 1;
    transition: border-color 0.15s var(--ease), color 0.15s var(--ease);
}
.ov-cal-pager-btn:hover:not(:disabled) { border-color: var(--olive); color: var(--olive); }
.ov-cal-pager-btn:disabled { opacity: 0.35; cursor: default; }
.ov-cal-pager-info {
    font-family: var(--font-mono);
    font-size: 0.68rem;
    color: var(--ink-faint);
    letter-spacing: 0.5px;
}
/* 格子 hover 浮出的「详情」入口 + 右栏标题旁弹窗按钮 */
.ov-cal-view {
    position: absolute;
    top: 3px;
    right: 3px;
    border: 1px solid color-mix(in srgb, var(--olive) 30%, transparent);
    background: var(--card);
    color: var(--olive-dark);
    font-family: var(--font-mono);
    font-size: 0.56rem;
    line-height: 1;
    padding: 0.12rem 0.28rem;
    border-radius: 4px;
    cursor: pointer;
    opacity: 0;
    transform: translateY(-2px);
    transition: opacity 0.15s var(--ease), transform 0.15s var(--ease), background 0.15s var(--ease);
}
.ov-cal-cell:hover .ov-cal-view { opacity: 1; transform: translateY(0); }
.ov-cal-view:hover { background: var(--olive-soft); }
.ov-cal-expand {
    margin-left: auto;
    width: 20px;
    height: 20px;
    display: grid;
    place-items: center;
    border: 1px solid var(--line);
    border-radius: 5px;
    background: var(--card);
    color: var(--ink-faint);
    cursor: pointer;
    font-size: 0.68rem;
    line-height: 1;
    transition: border-color 0.15s var(--ease), color 0.15s var(--ease);
}
.ov-cal-expand:hover { border-color: var(--olive); color: var(--olive); }

/* 当日投递详情弹窗 */
.ov-cal-modal-overlay {
    position: fixed;
    inset: 0;
    background: rgba(45, 42, 38, 0.5);
    display: flex;
    align-items: center;
    justify-content: center;
    z-index: 500;
    padding: 1rem;
}
.ov-cal-modal {
    background: var(--card);
    border-radius: 12px;
    width: 100%;
    max-width: 560px;
    max-height: 86vh;
    display: flex;
    flex-direction: column;
    box-shadow: var(--shadow-lg);
    overflow: hidden;
}
.ov-cal-modal-header {
    padding: 0.85rem 1.2rem;
    border-bottom: 1px solid var(--line);
    display: flex;
    justify-content: space-between;
    align-items: center;
}
.ov-cal-modal-title {
    font-family: var(--font-serif);
    font-size: 1.05rem;
    font-weight: 800;
    color: var(--ink);
    display: flex;
    align-items: baseline;
    gap: 0.5rem;
}
.ov-cal-modal-title .ov-cal-detail-sub {
    font-family: var(--font-mono);
    font-size: 0.68rem;
    font-weight: 400;
    color: var(--ink-faint);
}
.ov-cal-modal-title .today-badge {
    font-family: var(--font-mono);
    font-size: 0.6rem;
    color: var(--terra);
    border: 1px solid color-mix(in srgb, var(--terra) 40%, transparent);
    border-radius: 4px;
    padding: 0.06rem 0.3rem;
}
.ov-cal-modal-close {
    background: none;
    border: none;
    font-size: 1.4rem;
    line-height: 1;
    cursor: pointer;
    color: var(--ink-faint);
    padding: 0.15rem 0.45rem;
    border-radius: 5px;
    transition: all 0.15s var(--ease);
}
.ov-cal-modal-close:hover { background: var(--paper-deep); color: var(--ink); }
.ov-cal-modal-body { padding: 1rem 1.2rem 1.2rem; overflow-y: auto; scrollbar-width: thin; }
.ov-cal-modal-body .ov-cal-stats { margin-bottom: 0.7rem; }
.ov-cal-modal-section {
    font-family: var(--font-mono);
    font-size: 0.66rem;
    color: var(--ink-ghost);
    letter-spacing: 1px;
    margin: 0.75rem 0 0.4rem;
}
.ov-cal-modal-section:first-child { margin-top: 0; }

/* --- 流程状态：互斥状态分布 + 填充动画 --- */
.ov-funnel-rows { display: flex; flex-direction: column; gap: 0.5rem; }
.ov-funnel-row {
    display: grid;
    grid-template-columns: 64px 1fr 150px;
    align-items: center;
    gap: 0.55rem;
}
.ov-funnel-row.is-total { margin-bottom: 0.15rem; }
.ov-funnel-row.is-total .ov-funnel-label { color: var(--ink); font-weight: 700; }
.ov-funnel-label { font-size: 0.74rem; color: var(--ink-soft); text-align: right; }
.ov-funnel-track { height: 20px; background: var(--paper-deep); border-radius: 5px; overflow: hidden; }
.ov-funnel-fill {
    height: 100%;
    border-radius: 5px;
    min-width: 2px;
    background: linear-gradient(90deg, var(--olive), var(--olive-dark));
}
.ov-funnel-fill.lv-total { background: linear-gradient(90deg, var(--olive-dark), color-mix(in srgb, var(--olive-dark) 75%, #000)); }
.ov-funnel-fill.lv-applied { background: linear-gradient(90deg, color-mix(in srgb, var(--info) 88%, transparent), var(--info)); }
.ov-funnel-fill.lv-assess { background: linear-gradient(90deg, color-mix(in srgb, var(--st-assessment) 88%, transparent), var(--st-assessment)); }
.ov-funnel-fill.lv-interview { background: linear-gradient(90deg, color-mix(in srgb, var(--st-interview) 88%, transparent), var(--st-interview)); }
.ov-funnel-fill.lv-offer { background: linear-gradient(90deg, color-mix(in srgb, var(--success) 88%, transparent), var(--success)); }
.ov-funnel-fill.lv-rejected { background: linear-gradient(90deg, color-mix(in srgb, var(--st-rejected) 80%, transparent), color-mix(in srgb, var(--st-rejected) 92%, #000)); }
.ov-funnel-fill.lv-withdrawn { background: linear-gradient(90deg, color-mix(in srgb, var(--ink-ghost) 55%, transparent), var(--ink-faint)); }
.ov-funnel-meta { font-size: 0.72rem; color: var(--ink-faint); font-family: var(--font-mono); white-space: nowrap; }
.ov-funnel-meta strong { color: var(--ink); font-size: 0.82rem; font-family: var(--font-serif); font-weight: 900; }
.ov-funnel-row.is-total .ov-funnel-meta strong { font-size: 0.92rem; }

/* --- 拒绝环节 --- */
.ov-charts {
    display: grid;
    grid-template-columns: 1.2fr 1fr;
    gap: 0.9rem;
    margin-bottom: 1rem;
    flex-shrink: 0;
}
.ov-charts .ov-panel { margin-bottom: 0; }

.ov-rej-rows { display: flex; flex-direction: column; gap: 0.55rem; }
.ov-rej-row {
    display: grid;
    grid-template-columns: 84px 1fr 34px;
    align-items: center;
    gap: 0.5rem;
    padding: 0.1rem 0.3rem;
    border-radius: 6px;
    transition: background 0.15s var(--ease);
}
.ov-rej-row:hover { background: color-mix(in srgb, var(--st-rejected) 5%, transparent); }
.ov-rej-label {
    font-size: 0.74rem;
    color: var(--ink-soft);
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
}
.ov-rej-track { height: 10px; background: var(--paper-deep); border-radius: 3px; overflow: hidden; }
.ov-rej-fill {
    height: 100%;
    border-radius: 3px;
    background: linear-gradient(90deg, color-mix(in srgb, var(--st-rejected) 55%, transparent), color-mix(in srgb, var(--st-rejected) 85%, var(--ink)));
}
.ov-rej-count { font-size: 0.74rem; font-family: var(--font-mono); color: var(--ink-soft); text-align: right; }
.ov-empty-hint {
    font-size: 0.76rem;
    color: var(--ink-faint);
    border: 1px dashed var(--line);
    border-radius: 8px;
    text-align: center;
    padding: 0.9rem 0.5rem;
    background: color-mix(in srgb, var(--paper-light) 60%, transparent);
}

/* --- 跟进提醒 --- */
.ov-followups {
    display: grid;
    grid-template-columns: repeat(4, 1fr);
    gap: 0.9rem;
    margin-bottom: 1rem;
    flex-shrink: 0;
}
.ov-followup-card {
    background: var(--card);
    border: 1px solid var(--line);
    border-left: 3px solid var(--ink-faint);
    border-radius: 8px;
    padding: 0.8rem 0.95rem;
    transition: box-shadow 0.2s var(--ease), border-color 0.2s var(--ease), transform 0.2s var(--ease);
}
.ov-followup-card:hover { box-shadow: var(--shadow-md); transform: translateY(-1px); }
.ov-followup-card.stale { border-left-color: var(--warn); }
.ov-followup-card.assessment { border-left-color: var(--st-assessment); }
.ov-followup-card.interview { border-left-color: var(--st-interview); }
.ov-followup-card.offer { border-left-color: var(--st-offer); }
.ov-followup-card.stale:not(.empty) { background: linear-gradient(135deg, color-mix(in srgb, var(--warn) 7%, var(--card)), var(--card) 60%); }
.ov-followup-card.assessment:not(.empty) { background: linear-gradient(135deg, color-mix(in srgb, var(--st-assessment) 7%, var(--card)), var(--card) 60%); }
.ov-followup-card.interview:not(.empty) { background: linear-gradient(135deg, color-mix(in srgb, var(--st-interview) 7%, var(--card)), var(--card) 60%); }
.ov-followup-card.offer:not(.empty) { background: linear-gradient(135deg, color-mix(in srgb, var(--st-offer) 8%, var(--card)), var(--card) 60%); }
.ov-followup-card.empty { opacity: 0.55; }
.ov-fu-head {
    display: flex;
    justify-content: space-between;
    align-items: center;
    margin-bottom: 0.5rem;
}
.ov-fu-title {
    font-size: 0.8rem;
    font-weight: 600;
    color: var(--ink);
    display: flex;
    align-items: center;
    gap: 0.35rem;
}
.ov-fu-count {
    font-family: var(--font-mono);
    font-size: 0.85rem;
    font-weight: 700;
    color: var(--olive-dark);
    background: var(--olive-soft);
    border: 1px solid color-mix(in srgb, var(--olive) 22%, transparent);
    padding: 0 0.5rem;
    border-radius: 10px;
    min-width: 26px;
    text-align: center;
    line-height: 1.45;
}
.ov-followup-card.stale .ov-fu-count { color: color-mix(in srgb, var(--warn) 72%, var(--ink)); background: color-mix(in srgb, var(--warn) 12%, transparent); border-color: color-mix(in srgb, var(--warn) 30%, transparent); }
.ov-followup-card.assessment .ov-fu-count { color: var(--st-assessment-deep); background: var(--st-assessment-soft); border-color: color-mix(in srgb, var(--st-assessment) 30%, transparent); }
.ov-followup-card.interview .ov-fu-count { color: var(--st-interview-deep); background: var(--st-interview-soft); border-color: color-mix(in srgb, var(--st-interview) 30%, transparent); }
.ov-followup-card.offer .ov-fu-count { color: var(--st-offer-deep); background: var(--st-offer-soft); border-color: color-mix(in srgb, var(--st-offer) 30%, transparent); }
.ov-followup-card.empty .ov-fu-count { background: var(--paper-deep); color: var(--ink-faint); border-color: var(--line); }
.ov-fu-list { display: flex; flex-direction: column; gap: 0.3rem; }
.ov-fu-item {
    font-size: 0.76rem;
    color: var(--ink-soft);
    padding: 0.35rem 0.5rem;
    border-radius: 5px;
    cursor: pointer;
    transition: background 0.15s var(--ease);
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
}
.ov-fu-item:hover { background: var(--olive-soft); color: var(--olive-dark); }
.ov-fu-item.overdue { color: var(--danger); font-weight: 600; }
.ov-fu-item.unscheduled { opacity: 0.6; }
.ov-fu-empty {
    font-size: 0.74rem;
    color: var(--ink-faint);
    padding: 0.3rem 0;
}
.ov-fu-more {
    font-size: 0.72rem;
    color: var(--ink-faint);
    padding: 0.2rem 0.5rem;
}

@media (max-width: 1080px) {
    .ov-cal-body { grid-template-columns: 1fr; }
    .ov-cal-detail { border-left: none; padding-left: 0; border-top: 1px solid var(--line-faint); padding-top: 0.7rem; max-height: 260px; }
}
@media (max-width: 900px) {
    .ov-stats-bar, .ov-followups { grid-template-columns: repeat(2, 1fr); }
    .ov-charts { grid-template-columns: 1fr; }
    .ov-datestamp { display: none; }
}
@media (prefers-reduced-motion: reduce) {
    .ov-stat-card, .ov-followup-card, .ov-today-chip, .ov-fu-item, .ov-rej-row { transition: none; }
    .ov-stat-card::after, .ov-funnel-fill, .bar-fill-animate { transition: none; }
}
`;
        document.head.appendChild(style);
    }

    // ============ 工具函数 ============

    function parseRate(v) {
        if (v == null) return 0;
        if (typeof v === 'number') return v;
        const n = parseFloat(String(v).replace('%', '').trim());
        return isNaN(n) ? 0 : n;
    }

    function rateDecimals(v) {
        if (typeof v === 'string' && v.indexOf('.') >= 0) return 1;
        return 0;
    }

    /**
     * 面试/测评专用的阶段化时间文案（与看板 formatStageCountdown 口径一致）
     * - 未来：X小时后 / X天后
     * - 过去 <=48h：已面完/已截止（中性，等结果）
     * - 过去 >48h：追加「· 待推进」，提醒更新状态
     */
    function fmtHoursStage(h, kind) {
        if (h == null) return '';
        if (h < 0) {
            const a = Math.abs(h);
            const done = kind === 'assessment' ? '已截止' : '已面完';
            let text;
            if (a < 24) text = done + ' ' + Math.max(1, Math.round(a)) + ' 小时';
            else text = done + ' ' + Math.round(a / 24) + ' 天';
            if (a >= 48) text += ' · 待推进';
            return text;
        }
        if (h < 24) return Math.round(h) + '小时后';
        return Math.round(h / 24) + '天后';
    }

    function fmtDelta(n) {
        return (n >= 0 ? '+' : '') + n;
    }

    function isToday(iso) {
        if (!iso) return false;
        return global.OC_TIME.isBjToday(iso);
    }

    function fmtClock(iso) {
        if (!iso) return '';
        return global.OC_TIME.bjClock(iso);
    }

    function normalizeFollowups(f) {
        if (!f) return { stale: [], assessments: [], interviews: [], offers: [] };
        return {
            stale: f.stale || [],
            assessments: f.assessments || f.pending_assessments || [],
            interviews: f.interviews || f.upcoming_interviews || [],
            offers: f.offers || f.pending_offers || [],
        };
    }

    function pick(obj) {
        if (!obj) return null;
        for (let i = 1; i < arguments.length; i++) {
            const v = obj[arguments[i]];
            if (v !== null && v !== undefined && v !== '') return v;
        }
        return null;
    }

    function todayStamp() {
        const b = global.OC_TIME.bjNow();
        const p = n => String(n).padStart(2, '0');
        const wk = '日一二三四五六'[b.getUTCDay()];
        return `${b.getUTCFullYear()}/${p(b.getUTCMonth() + 1)}/${p(b.getUTCDate())} · 周${wk}`;
    }

    const WD = '日一二三四五六';
    function fmtDayLabel(iso) {
        // dateKey 形如 YYYY-MM-DD，直接拆解，避免 new Date('YYYY-MM-DD') 的 UTC/本地歧义
        const m = /^(\d{4})-(\d{2})-(\d{2})/.exec(iso || '');
        if (!m) return iso;
        // 以"构造出的中午时刻"求星期，规避日界偏移：得到的是该日历日的真实星期
        const b = new Date(Date.UTC(+m[1], +m[2] - 1, +m[3], 12, 0, 0));
        return `${+m[2]}月${+m[3]}日 · 周${WD[b.getUTCDay()]}`;
    }

    function p2(n) { return String(n).padStart(2, '0'); }

    // ============ 今日日程 ============

    function collectTodayItems() {
        const fu = normalizeFollowups(state.followups);
        const items = [];
        const push = (a, kind) => {
            if (!a) return;
            const overdue = a.hours_until != null && a.hours_until < 0;
            if (!a.when) return;                          // 未安排时间的不进今日条
            if (!isToday(a.when) && !overdue) return;      // 非今日且未逾期
            if (overdue && a.hours_until < -48) return;    // 逾期超 2 天不上条
            items.push({
                id: a.id,
                kind: kind,
                cls: kind + (overdue ? ' overdue' : ''),
                // 已结束的面/笔试用阶段文案，而非「已过期」
                time: overdue ? fmtHoursStage(a.hours_until, kind) : fmtClock(a.when),
                label: kind === 'interview' ? (overdue ? '已面完' : '面试') : (overdue ? '笔试已截止' : '笔试截止'),
                company: a.company,
                position: a.position,
            });
        };
        fu.interviews.forEach(a => push(a, 'interview'));
        fu.assessments.forEach(a => push(a, 'assessment'));
        return items.slice(0, 8);
    }

    function renderTodayStrip() {
        const items = collectTodayItems();
        if (!items.length) return '';
        return `
        <div class="ov-today">
            <div class="ov-today-inner">
                ${items.map(it => `
                <div class="ov-today-chip ${it.cls}" data-id="${esc(it.id)}" title="点击处理">
                    <span class="ov-today-time">${esc(it.time)}</span>
                    <span class="ov-today-label">${esc(it.label)}</span>
                    <span class="ov-today-co">${esc(it.company)} · ${esc(it.position)}</span>
                </div>`).join('')}
            </div>
        </div>`;
    }

    // ============ 渲染 ============

    function renderSkeleton() {
        return `
        <div class="view-container ov-view">
            <div class="view-title-row" style="margin-bottom:1rem;">
                <span class="header-eyebrow">OVERVIEW</span>
                <h1>投递总览</h1>
                <p class="view-subtitle">求职投递数据概览与跟进提醒</p>
                <span class="ov-datestamp">${esc(todayStamp())}</span>
            </div>
            <div id="ov-today"></div>
            <div id="ov-stats"></div>
            <div id="ov-trend"></div>
            <div id="ov-calendar"></div>
            <div class="ov-charts">
                <div id="ov-funnel"></div>
                <div id="ov-rejection"></div>
            </div>
            <div id="ov-followups"></div>
        </div>`;
    }

    function renderStatsBar() {
        const s = state.stats || {};
        const total = s.total || 0;
        const replyStr = s.reply_rate || '0';
        const offerStr = s.offer_rate || '0';
        const stale = s.stale_count || 0;
        const replyRate = parseRate(replyStr);
        const offerRate = parseRate(offerStr);
        const offerCount = s.offer_count != null ? s.offer_count :
            ((s.by_status && (s.by_status['已录用'] || s.by_status['offer'])) || 0);
        const w = state.trend && state.trend.weeks;
        const cal = state.calendar;
        const todayKey = cal && cal.today;
        const todayApplied = (todayKey && cal.days[todayKey]) ? cal.days[todayKey].applied : 0;
        const totalSub = w
            ? `本周 +${w.this_week || 0} · 较上周 ${fmtDelta(w.delta || 0)} · 今日 +${todayApplied}`
            : `共 ${total} 条记录 · 今日 +${todayApplied}`;

        const card = (no, label, valueHtml, sub, accent) => `
        <div class="ov-stat-card${accent ? ' ' + accent : ''}">
            <div class="ov-stat-head">
                <span class="ov-stat-label">${label}</span>
                <span class="ov-stat-no">${no}</span>
            </div>
            <div class="ov-stat-value">${valueHtml}</div>
            <div class="ov-stat-sub">${sub}</div>
        </div>`;

        return `
        <div class="ov-stats-bar stagger">
            ${card('01', '投递总数', `<span class="count-up" data-target="${total}">0</span>`, esc(totalSub), '')}
            ${card('02', '回复率', `<span class="count-up" data-target="${replyRate}" data-decimals="${rateDecimals(replyStr)}" data-suffix="%">0%</span>`, '已投递中获得回复', 'accent-info')}
            ${card('03', 'Offer 率', `<span class="count-up" data-target="${offerRate}" data-decimals="${rateDecimals(offerStr)}" data-suffix="%">0%</span>`, `${offerCount} 个 offer`, 'accent-success')}
            ${card('04', '停滞投递', `<span class="count-up" data-target="${stale}">0</span>`, '超过 7 天未回复', 'accent-warn')}
        </div>`;
    }

    // ============ 投递趋势：折线图 ============

    function renderTrend() {
        const t = state.trend;
        if (!t || !Array.isArray(t.daily)) return '';
        const data = t.daily;
        const w = t.weeks || {};
        const cal = state.calendar;
        const todayApplied = (cal && cal.today && cal.days[cal.today]) ? cal.days[cal.today].applied : null;
        const todayPart = todayApplied != null ? ` · 今日 +${todayApplied}` : '';
        const sub = `本周 ${w.this_week || 0} 条 · 较上周 ${fmtDelta(w.delta || 0)}${todayPart} · 近 30 天共 ${t.total_30d || 0} 条`;

        return `
        <div class="ov-panel">
            <div class="ov-panel-head">
                <span class="ov-panel-title"><span class="ov-panel-no">01</span>投递趋势</span>
                <span class="ov-panel-sub">${esc(sub)}</span>
            </div>
            <div class="ov-trend-wrap" id="ov-trend-wrap">
                <svg class="ov-trend-chart" id="ov-trend-svg" role="img" aria-label="近30天投递趋势折线图"></svg>
                <div class="ov-trend-tip" id="ov-trend-tip"></div>
            </div>
        </div>`;
    }

    function drawTrendChart() {
        const svg = root.querySelector('#ov-trend-svg');
        const tip = root.querySelector('#ov-trend-tip');
        const wrap = root.querySelector('#ov-trend-wrap');
        if (!svg || !state.trend || !Array.isArray(state.trend.daily)) return;
        const data = state.trend.daily;
        const n = data.length;

        const wrapW = wrap ? wrap.clientWidth : 860;
        const W = Math.max(320, wrapW - 2);
        const H = 190, padL = 34, padR = 14, padT = 12, padB = 24;
        const innerW = W - padL - padR;
        const innerH = H - padT - padB;

        const maxCount = Math.max(1, ...data.map(d => d.count));
        // 纵轴取整刻度：nice上限（max 的 1.15 倍向上取整）
        const yMax = Math.max(1, Math.ceil(maxCount * 1.15));

        const x = i => padL + (n === 1 ? innerW / 2 : (i / (n - 1)) * innerW);
        const y = v => padT + innerH - (v / yMax) * innerH;

        // 网格 + y 轴刻度（0 / 中点 / 顶）
        const yMid = Math.round(yMax / 2);
        let grid = '';
        [[0, 0], [yMid, yMid], [yMax, yMax]].forEach(([v]) => {
            grid += `<line class="ov-trend-grid" x1="${padL}" y1="${y(v).toFixed(1)}" x2="${W - padR}" y2="${y(v).toFixed(1)}"></line>`;
            grid += `<text class="ov-trend-ytick" x="${padL - 5}" y="${(y(v) + 3).toFixed(1)}" text-anchor="end">${v}</text>`;
        });

        // 面积 + 折线
        const pts = data.map((d, i) => [x(i), y(d.count)]);
        const lineD = pts.map((p, i) => (i === 0 ? 'M' : 'L') + p[0].toFixed(1) + ' ' + p[1].toFixed(1)).join(' ');
        const areaD = lineD + ` L ${pts[n - 1][0].toFixed(1)} ${(padT + innerH).toFixed(1)} L ${pts[0][0].toFixed(1)} ${(padT + innerH).toFixed(1)} Z`;

        // 数据点：今天高亮
        const dots = data.map((d, i) => {
            const cls = 'ov-trend-dot' + (d.count === 0 ? ' zero' : '') + (i === n - 1 ? ' today' : '');
            return `<circle class="${cls}" cx="${x(i).toFixed(1)}" cy="${y(d.count).toFixed(1)}" r="3"></circle>`;
        }).join('');

        // x 轴日期标注：首、尾 + 每 5 天
        const ticks = data.map((d, i) => ({ d, i }))
            .filter(o => o.i % 5 === 0 || o.i === n - 1)
            .map(o => {
                const anchor = o.i === 0 ? 'start' : (o.i === n - 1 && o.i !== 0 ? 'end' : 'middle');
                return `<text class="ov-trend-tick" x="${x(o.i).toFixed(1)}" y="${H - 6}" text-anchor="${anchor}">${esc(o.d.date.slice(5).replace('-', '/'))}</text>`;
            }).join('');

        svg.setAttribute('viewBox', `0 0 ${W} ${H}`);
        svg.innerHTML = `
            <defs>
                <linearGradient id="ovAreaGrad" x1="0" y1="0" x2="0" y2="1">
                    <stop offset="0%" stop-color="var(--olive)" stop-opacity="0.18"></stop>
                    <stop offset="100%" stop-color="var(--olive)" stop-opacity="0"></stop>
                </linearGradient>
            </defs>
            ${grid}
            <path class="ov-trend-area" d="${areaD}"></path>
            <path class="ov-trend-line" d="${lineD}"></path>
            ${dots}
            ${ticks}
            <line class="ov-trend-guide" id="ov-trend-guide" x1="0" y1="${padT}" x2="0" y2="${padT + innerH}"></line>`;

        // hover 交互：guide + tooltip
        if (tip && wrap) {
            const guide = svg.querySelector('#ov-trend-guide');
            const dotsEls = svg.querySelectorAll('.ov-trend-dot');
            const onMove = ev => {
                const rect = wrap.getBoundingClientRect();
                const px = ev.clientX - rect.left;
                // 最近数据点（按像素比例反推 index）
                const ratio = (px - padL) / innerW;
                const idx = Math.max(0, Math.min(n - 1, Math.round(ratio * (n - 1))));
                const cx = x(idx);
                const d = data[idx];
                dotsEls.forEach((el, i) => el.classList.toggle('hover', i === idx && data[idx].count > 0));
                if (guide) {
                    guide.setAttribute('x1', cx.toFixed(1));
                    guide.setAttribute('x2', cx.toFixed(1));
                    guide.classList.add('on');
                }
                const label = d.date.slice(5).replace('-', '/');
                tip.innerHTML = `${esc(label)} · <b>${d.count}</b> 条投递`;
                const leftPx = (cx / W) * rect.width;
                tip.style.left = Math.max(46, Math.min(rect.width - 46, leftPx)) + 'px';
                tip.style.top = Math.max(18, (y(d.count) / H) * rect.height) + 'px';
                tip.classList.add('on');
            };
            const onLeave = () => {
                tip.classList.remove('on');
                if (guide) guide.classList.remove('on');
                dotsEls.forEach(el => el.classList.remove('hover'));
            };
            wrap.onmousemove = onMove;
            wrap.onmouseleave = onLeave;
        }
    }

    // ============ 投递日历 ============

    async function loadCalendar(month) {
        try {
            // 统一北京时间（UTC+8）：日界按北京时间切分，不随浏览器时区变化
            const off = 480;
            const q = month ? `month=${encodeURIComponent(month)}&` : '';
            state.calendar = await API.get(`/applications/stats/calendar?${q}tz_offset=${off}`);
            state.calMonth = state.calendar.month;
            if (!state.calSelected || !state.calendar.days[state.calSelected]) {
                state.calSelected = state.calendar.today;
            }
        } catch (e) {
            state.calendar = state.calendar || null;
        }
    }

    function shiftMonth(ym, delta) {
        const y = parseInt(ym.slice(0, 4), 10);
        const m = parseInt(ym.slice(5, 7), 10) + delta;
        const ny = m < 1 ? y - 1 : (m > 12 ? y + 1 : y);
        const nm = m < 1 ? 12 : (m > 12 ? 1 : m);
        return `${ny}-${p2(nm)}`;
    }

    function renderCalendar() {
        if (!state.calendar) return '';
        const cal = state.calendar;
        const todayApplied = cal.days[cal.today] ? cal.days[cal.today].applied : 0;
        const sub = cal.month === cal.today.slice(0, 7)
            ? `本月 ${cal.total_applied} 条 · 今日 ${todayApplied} 条`
            : `该月共 ${cal.total_applied} 条`;

        // 网格：周一起始
        const [yy, mm] = cal.month.split('-').map(Number);
        const first = new Date(yy, mm - 1, 1);
        const daysInMonth = new Date(yy, mm, 0).getDate();
        const lead = (first.getDay() + 6) % 7;   // 周一=0
        const cells = [];
        for (let i = 0; i < lead; i++) cells.push(null);
        for (let d = 1; d <= daysInMonth; d++) cells.push(`${cal.month}-${p2(d)}`);
        while (cells.length % 7 !== 0) cells.push(null);   // 只补齐到整周，不强制 6 行

        const dow = ['一', '二', '三', '四', '五', '六', '日'].map(w =>
            `<div class="ov-cal-dow">${w}</div>`).join('');

        const cellHtml = cells.map(key => {
            if (!key) return '<div class="ov-cal-cell dim"></div>';
            const info = cal.days[key];
            const dayNum = parseInt(key.slice(8), 10);
            const isToday = key === cal.today;
            const selected = key === state.calSelected;
            const applied = info ? info.applied : 0;
            const dots = [];
            if (info && info.assessments.length) dots.push('<i class="ov-cal-dot assessment"></i>');
            if (info && info.interviews.length) dots.push('<i class="ov-cal-dot interview"></i>');
            // 投递量热力：1-2 / 3-4 / 5+ 三档
            const heat = applied >= 5 ? ' heat-3' : applied >= 3 ? ' heat-2' : applied > 0 ? ' heat-1' : '';
            const cls = 'ov-cal-cell' + heat
                + (applied ? ' has-applied' : '')
                + (selected ? ' selected' : '')
                + (isToday ? ' has-today' : '');
            const hasRecords = info && (info.applied_items.length || info.assessments.length || info.interviews.length);
            return `
            <div class="${cls}" data-date="${key}" title="${applied ? applied + ' 条投递' : dayNum + ' 日'}">
                <span class="ov-cal-day">${dayNum}</span>
                ${applied ? `<span class="ov-cal-count">${applied}</span>` : ''}
                ${dots.length ? `<span class="ov-cal-dots">${dots.join('')}</span>` : ''}
                ${hasRecords ? `<button class="ov-cal-view" data-view="${key}" title="查看当日详情">详情</button>` : ''}
            </div>`;
        }).join('');

        return `
        <div class="ov-panel">
            <div class="ov-panel-head">
                <span class="ov-panel-title"><span class="ov-panel-no">02</span>投递日历</span>
                <span class="ov-panel-sub">${esc(sub)}</span>
            </div>
            <div class="ov-cal-body">
                <div class="ov-cal-main">
                    <div class="ov-cal-nav">
                        <button class="ov-cal-nav-btn" id="ov-cal-prev" title="上个月">‹</button>
                        <span class="ov-cal-month">${esc(cal.month.replace('-', '/'))}</span>
                        <button class="ov-cal-nav-btn" id="ov-cal-next" title="下个月">›</button>
                        <div class="ov-cal-legend">
                            <span><i class="applied"></i>投递</span>
                            <span><i class="assessment"></i>笔试</span>
                            <span><i class="interview"></i>面试</span>
                        </div>
                    </div>
                    <div class="ov-cal-grid" style="margin-top:0.55rem;">
                        ${dow}${cellHtml}
                    </div>
                </div>
                <div class="ov-cal-detail" id="ov-cal-detail"></div>
            </div>
        </div>`;
    }

    // 日历条目渲染（右栏详情与弹窗共用）
    function calEventHtml(ev, kind, past) {
        const when = ev.when ? fmtClock(ev.when) : '';
        const label = kind === 'assessment'
            ? (past ? '笔试·已截止' : '笔试' + (when ? ' ' + when : ''))
            : (past ? '面试·已进行' : '面试' + (when ? ' ' + when : '') + (ev.round ? ' · 第' + ev.round + '轮' : ''));
        return `
        <div class="ov-cal-ev ev-${kind}${past ? ' ev-past' : ''}" data-id="${esc(ev.id)}" title="点击处理">
            <span class="ev-tag">${esc(label)}</span>
            <span class="ev-co">${esc(ev.company)}</span>
            <span>${esc(ev.position || '')}</span>
        </div>`;
    }
    function calAppliedHtml(it) {
        return `
        <div class="ov-cal-ev ev-applied" data-id="${esc(it.id)}" title="点击查看">
            <span class="ev-tag">${esc(it.status_label || it.status || '投递')}</span>
            <span class="ev-co">${esc(it.company)}</span>
            <span>${esc(it.position || '')}</span>
        </div>`;
    }
    function calDayStatsHtml(info) {
        return `
        <div class="ov-cal-stats">
            <span>投递 <b>${info.applied}</b></span>
            <span>笔试 <b>${info.assessments.length}</b></span>
            <span>面试 <b>${info.interviews.length}</b></span>
        </div>`;
    }
    function dayLabelLong(key) {
        const [y, m, d] = key.split('-').map(Number);
        const dow = '日一二三四五六'[new Date(y, m - 1, d).getDay()];
        return `${m}月${d}日 · 周${dow}`;
    }

    function renderCalendarDetail() {
        const el = root.querySelector('#ov-cal-detail');
        if (!el || !state.calendar) return;
        const cal = state.calendar;
        const key = state.calSelected || cal.today;
        const info = cal.days[key];
        const isToday = key === cal.today;

        const title = `
            <div class="ov-cal-detail-title">
                ${esc(fmtDayLabel(key))}
                <span class="ov-cal-detail-sub">${isToday ? '今天' : esc(key)}</span>
                <button class="ov-cal-expand" id="ov-cal-expand" title="弹窗查看当日详情">⤢</button>
            </div>`;

        if (!info || (!info.applied_items.length && !info.assessments.length && !info.interviews.length)) {
            el.innerHTML = title + `
            <div class="ov-cal-empty">
                <span class="ov-cal-empty-mark">—</span>
                <span>当天暂无投递与安排</span>
            </div>`;
        } else {
            // 当日统计行
            const stats = calDayStatsHtml(info);
            // 过去日期的笔试/面试显示为已过期
            const past = key < cal.today;
            const assessments = info.assessments.map(e => calEventHtml(e, 'assessment', past)).join('');
            const interviews = info.interviews.map(e => calEventHtml(e, 'interview', past)).join('');
            const items = info.applied_items;

            // 投递记录全量分页（每页 5 条），切换日期时回到第一页
            const PAGE_SIZE = 5;
            if (state.calPageDate !== key) {
                state.calPageDate = key;
                state.calPage = 1;
            }
            const totalPages = Math.max(1, Math.ceil(items.length / PAGE_SIZE));
            if (state.calPage > totalPages) state.calPage = totalPages;
            const pageStart = (state.calPage - 1) * PAGE_SIZE;
            const appliedShow = items.slice(pageStart, pageStart + PAGE_SIZE).map(calAppliedHtml).join('');
            const pager = totalPages > 1 ? `
                <div class="ov-cal-pager">
                    <button class="ov-cal-pager-btn" id="ov-cal-page-prev" ${state.calPage <= 1 ? 'disabled' : ''} title="上一页">‹</button>
                    <span class="ov-cal-pager-info">${state.calPage} / ${totalPages} 页 · 共 ${items.length} 条</span>
                    <button class="ov-cal-pager-btn" id="ov-cal-page-next" ${state.calPage >= totalPages ? 'disabled' : ''} title="下一页">›</button>
                </div>` : '';

            el.innerHTML = title + stats +
                (assessments || interviews ? assessments + interviews : '') +
                (items.length ? `<div style="margin-top:${(assessments || interviews) ? '0.4rem' : '0'};">${appliedShow}${pager}</div>` : '') +
                (!assessments && !interviews && !items.length ? '<div class="ov-fu-empty">当天暂无投递与安排</div>' : '');

            el.querySelectorAll('.ov-cal-ev').forEach(item => {
                item.addEventListener('click', () => gotoKanbanFocus(item.dataset.id));
            });
            const pagePrev = el.querySelector('#ov-cal-page-prev');
            const pageNext = el.querySelector('#ov-cal-page-next');
            if (pagePrev) pagePrev.addEventListener('click', () => { state.calPage -= 1; renderCalendarDetail(); });
            if (pageNext) pageNext.addEventListener('click', () => { state.calPage += 1; renderCalendarDetail(); });
        }
        const expandBtn = el.querySelector('#ov-cal-expand');
        if (expandBtn) expandBtn.addEventListener('click', () => openCalDetailModal(key));
    }

    // ============ 日历当日详情弹窗 ============

    let calModalOverlay = null;

    function openCalDetailModal(key) {
        const cal = state.calendar;
        if (!cal) return;
        if (calModalOverlay) closeCalDetailModal();   // 已有弹窗先关旧的，避免监听器残留
        const info = cal.days[key];
        const isToday = key === cal.today;
        const past = key < cal.today;

        let body;
        if (!info || (!info.applied_items.length && !info.assessments.length && !info.interviews.length)) {
            body = `
            <div class="ov-cal-empty">
                <span class="ov-cal-empty-mark">—</span>
                <span>当天暂无投递与安排</span>
            </div>`;
        } else {
            const assessments = info.assessments.map(e => calEventHtml(e, 'assessment', past)).join('');
            const interviews = info.interviews.map(e => calEventHtml(e, 'interview', past)).join('');
            // 弹窗空间充足，投递记录全量滚动展示，不分页
            const applied = info.applied_items.map(calAppliedHtml).join('');
            body = calDayStatsHtml(info) +
                (assessments || interviews ? `<div class="ov-cal-modal-section">当日安排</div>${assessments}${interviews}` : '') +
                (info.applied_items.length ? `<div class="ov-cal-modal-section">当日投递 · ${info.applied_items.length} 条</div>${applied}` : '');
        }

        const wrapper = document.createElement('div');
        wrapper.innerHTML = `
        <div class="ov-cal-modal-overlay">
            <div class="ov-cal-modal" role="dialog" aria-modal="true">
                <div class="ov-cal-modal-header">
                    <span class="ov-cal-modal-title">${esc(dayLabelLong(key))}
                        ${isToday ? '<span class="today-badge">今天</span>' : ''}
                        <span class="ov-cal-detail-sub">${esc(key)}</span>
                    </span>
                    <button class="ov-cal-modal-close" data-action="close" aria-label="关闭">&times;</button>
                </div>
                <div class="ov-cal-modal-body">${body}</div>
            </div>
        </div>`;
        calModalOverlay = wrapper.firstElementChild;
        document.body.appendChild(calModalOverlay);
        requestAnimationFrame(() => calModalOverlay && calModalOverlay.classList.add('show'));

        const close = skipEvent => closeCalDetailModal(skipEvent);
        calModalOverlay.addEventListener('click', e => {
            if (e.target === calModalOverlay) close();
        });
        calModalOverlay.querySelectorAll('[data-action]').forEach(btn => {
            btn.addEventListener('click', () => close());
        });
        calModalOverlay.querySelectorAll('.ov-cal-ev').forEach(item => {
            item.addEventListener('click', () => {
                close();
                gotoKanbanFocus(item.dataset.id);
            });
        });
        document.addEventListener('keydown', calModalKeydown);
    }

    function calModalKeydown(e) {
        if (e.key === 'Escape') closeCalDetailModal();
    }

    function closeCalDetailModal(skipEvent) {
        if (!calModalOverlay) return;
        const el = calModalOverlay;
        calModalOverlay = null;
        el.classList.remove('show');
        setTimeout(() => el.remove(), 220);
        if (!skipEvent) document.removeEventListener('keydown', calModalKeydown);
    }

    function bindCalendarEvents() {
        const prev = root.querySelector('#ov-cal-prev');
        const next = root.querySelector('#ov-cal-next');
        if (prev) prev.addEventListener('click', async () => {
            await loadCalendar(shiftMonth(state.calMonth, -1));
            renderCalendarSection();
        });
        if (next) next.addEventListener('click', async () => {
            await loadCalendar(shiftMonth(state.calMonth, 1));
            renderCalendarSection();
        });
        const grid = root.querySelector('.ov-cal-grid');
        if (grid) grid.addEventListener('click', ev => {
            // "详情"按钮：选中该日并打开当日详情弹窗（委托绑定，避免重渲染丢失）
            const viewBtn = ev.target.closest('.ov-cal-view');
            if (viewBtn && viewBtn.dataset.view) {
                state.calSelected = viewBtn.dataset.view;
                openCalDetailModal(viewBtn.dataset.view);
                return;
            }
            const cell = ev.target.closest('.ov-cal-cell');
            if (!cell || !cell.dataset.date) return;
            state.calSelected = cell.dataset.date;
            grid.querySelectorAll('.ov-cal-cell.selected').forEach(c => c.classList.remove('selected'));
            cell.classList.add('selected');
            renderCalendarDetail();
        });
    }

    function renderCalendarSection() {
        const el = root.querySelector('#ov-calendar');
        if (!el) return;
        el.innerHTML = renderCalendar();
        renderCalendarDetail();
        bindCalendarEvents();
    }

    // ============ 流程状态 / 拒绝 ============

    function renderFunnel() {
        const s = state.stats;
        if (!s || !s.by_status_raw) return '';
        const st = s.by_status_raw || {};
        const total = s.total || 0;
        if (!total) {
            return `
            <div class="ov-panel">
                <div class="ov-panel-head">
                    <span class="ov-panel-title"><span class="ov-panel-no">03</span>流程状态</span>
                    <span class="ov-panel-sub">各环节实时分布</span>
                </div>
                <div class="ov-empty-hint">暂无投递记录，去投递看板添加第一份投递吧</div>
            </div>`;
        }
        // 互斥状态分布：各行相加 = 总投递
        const rowsDef = [
            { label: '总投递', v: total, cls: 'lv-total', total: true },
            { label: '筛选中', v: st.applied || 0, cls: 'lv-applied' },
            { label: '笔试中', v: st.assessment || 0, cls: 'lv-assess' },
            { label: '面试中', v: st.interview || 0, cls: 'lv-interview' },
            { label: '已录用', v: st.offer || 0, cls: 'lv-offer' },
            { label: '已拒绝', v: (s.rejected_count != null ? s.rejected_count : st.rejected) || 0, cls: 'lv-rejected' },
            { label: '已撤回', v: st.withdrawn || 0, cls: 'lv-withdrawn' },
        ];
        const rows = rowsDef.map((l, idx) => {
            const pct = Math.round((l.v / total) * 100);
            return `<div class="ov-funnel-row${l.total ? ' is-total' : ''}">
                <span class="ov-funnel-label">${l.label}</span>
                <div class="ov-funnel-track"><div class="ov-funnel-fill bar-fill-animate${l.cls ? ' ' + l.cls : ''}" data-target-width="${Math.max(pct, 1.5)}%" style="--fill-delay:${idx * 70}ms"></div></div>
                <span class="ov-funnel-meta"><strong>${l.v}</strong> · ${pct}%</span>
            </div>`;
        }).join('');

        return `
        <div class="ov-panel">
            <div class="ov-panel-head">
                <span class="ov-panel-title"><span class="ov-panel-no">03</span>流程状态</span>
                <span class="ov-panel-sub">各环节实时分布 · 合计 = 总投递 ${total}</span>
            </div>
            <div class="ov-funnel-rows">${rows}</div>
        </div>`;
    }

    function renderRejection() {
        const s = state.stats;
        if (!s) return '';
        const entries = Object.entries(s.by_rejection_stage || {}).sort((a, b) => b[1] - a[1]);
        const rejectedTotal = s.rejected_count || 0;
        let body;
        if (!entries.length) {
            body = '<div class="ov-empty-hint">暂无拒绝记录，继续保持</div>';
        } else {
            const max = entries[0][1];
            body = `<div class="ov-rej-rows">${entries.map(([label, count], idx) => `
                <div class="ov-rej-row">
                    <span class="ov-rej-label" title="${esc(label)}">${esc(label)}</span>
                    <div class="ov-rej-track"><div class="ov-rej-fill bar-fill-animate" data-target-width="${((count / max) * 100).toFixed(1)}%" style="--fill-delay:${idx * 60}ms"></div></div>
                    <span class="ov-rej-count">${count}</span>
                </div>`).join('')}</div>`;
        }
        return `
        <div class="ov-panel">
            <div class="ov-panel-head">
                <span class="ov-panel-title"><span class="ov-panel-no">04</span>拒绝环节</span>
                <span class="ov-panel-sub">共 ${rejectedTotal} 条被拒</span>
            </div>
            ${body}
        </div>`;
    }

    function renderFollowups() {
        const fu = normalizeFollowups(state.followups);
        const timeCls = a => a.hours_until == null ? 'unscheduled' : (a.hours_until < 0 ? 'overdue' : '');
        const cards = [
            {
                cls: 'stale', title: '停滞投递', icon: '⏰',
                items: fu.stale,
                render: a => `${esc(a.company)} · ${esc(a.position)} — 等待${a.stale_days || 0}天`,
            },
            {
                cls: 'assessment', title: '笔试进行中', icon: '✍',
                items: fu.assessments,
                render: a => `${esc(a.company)} · ${esc(a.position)} — ${a.hours_until == null ? '未设置截止时间' : esc(fmtHoursStage(a.hours_until, 'assessment'))}`,
                itemCls: timeCls,
            },
            {
                cls: 'interview', title: '面试安排', icon: '🎤',
                items: fu.interviews,
                render: a => `${esc(a.company)} · ${esc(a.position)} — ${a.hours_until == null ? '未安排时间' : esc(fmtHoursStage(a.hours_until, 'interview'))}`,
                itemCls: timeCls,
            },
            {
                cls: 'offer', title: '待回复 Offer', icon: '🎉',
                items: fu.offers,
                render: a => `${esc(a.company)} · ${esc(a.position)}${pick(a, 'offer_salary', 'salary_range') ? ' — ' + esc(pick(a, 'offer_salary', 'salary_range')) : ''}`,
            },
        ];

        return `<div class="ov-followups stagger">${cards.map(c => {
            const empty = c.items.length === 0;
            let list;
            if (empty) {
                list = '<div class="ov-fu-empty">暂无提醒</div>';
            } else {
                list = c.items.slice(0, 4).map(a => {
                    const extra = c.itemCls ? c.itemCls(a) : '';
                    return `<div class="ov-fu-item ${extra}" data-id="${esc(a.id)}" title="点击处理">${c.render(a)}</div>`;
                }).join('');
                if (c.items.length > 4) {
                    list += `<div class="ov-fu-more">还有 ${c.items.length - 4} 项，点击项直达处理</div>`;
                }
            }
            return `
                <div class="ov-followup-card ${c.cls} ${empty ? 'empty' : ''}">
                    <div class="ov-fu-head">
                        <span class="ov-fu-title">${c.icon} ${c.title}</span>
                        <span class="ov-fu-count">${c.items.length}</span>
                    </div>
                    <div class="ov-fu-list">${list}</div>
                </div>`;
        }).join('')}</div>`;
    }

    function animateStats() {
        if (Motion && Motion.countUpAll) {
            Motion.countUpAll('#ov-stats .count-up');
            return;
        }
        root.querySelectorAll('.ov-stat-value .count-up').forEach(el => {
            const target = parseFloat(el.dataset.target || '0');
            const decimals = el.dataset.decimals ? parseInt(el.dataset.decimals, 10) : 0;
            const suffix = el.dataset.suffix || '';
            Motion.countUp(el, target, { duration: 900, decimals: decimals, suffix: suffix });
        });
    }

    // ============ 数据加载 ============

    async function loadStats() {
        try {
            state.stats = await API.get('/applications/stats/overview');
        } catch (e) {
            state.stats = state.stats || null;
        }
    }

    async function loadFollowups() {
        try {
            state.followups = await API.get('/applications/stats/followups');
        } catch (e) {
            state.followups = null;
        }
    }

    async function loadTrend() {
        try {
            state.trend = await API.get('/applications/stats/trend');
        } catch (e) {
            state.trend = null;
        }
    }

    async function loadAll() {
        state.loading = true;
        await Promise.all([loadStats(), loadFollowups(), loadTrend(), loadCalendar()]);
        state.loading = false;
        renderTopSections();
    }

    function renderTopSections() {
        const todayEl = root.querySelector('#ov-today');
        const statsEl = root.querySelector('#ov-stats');
        const trendEl = root.querySelector('#ov-trend');
        const funnelEl = root.querySelector('#ov-funnel');
        const rejEl = root.querySelector('#ov-rejection');
        const fuEl = root.querySelector('#ov-followups');
        if (todayEl) todayEl.innerHTML = renderTodayStrip();
        if (statsEl) {
            statsEl.innerHTML = renderStatsBar();
            animateStats();
        }
        if (trendEl) trendEl.innerHTML = renderTrend();
        if (funnelEl) funnelEl.innerHTML = renderFunnel();
        if (rejEl) rejEl.innerHTML = renderRejection();
        if (fuEl) {
            fuEl.innerHTML = renderFollowups();
            bindFollowupEvents();
        }
        drawTrendChart();
        renderCalendarSection();
        if (Motion && Motion.fillBars) Motion.fillBars(root);
        if (Motion && Motion.revealOnScroll) Motion.revealOnScroll();
        bindTodayEvents();
    }

    // ============ 事件：点击提醒直达看板并打开编辑 ============

    function gotoKanbanFocus(id) {
        if (!id) {
            global.OfferCabinRouter.navigate('/kanban');
            return;
        }
        global.OfferCabinRouter.navigate('/kanban', { focus: id });
    }

    function bindTodayEvents() {
        const el = root.querySelector('#ov-today');
        if (!el) return;
        el.querySelectorAll('.ov-today-chip').forEach(chip => {
            chip.addEventListener('click', () => gotoKanbanFocus(chip.dataset.id));
        });
    }

    function bindFollowupEvents() {
        const fuEl = root.querySelector('#ov-followups');
        if (!fuEl) return;
        fuEl.querySelectorAll('.ov-fu-item').forEach(item => {
            item.addEventListener('click', () => gotoKanbanFocus(item.dataset.id));
        });
    }

    // ============ 挂载 / 清理 ============

    async function mount(container) {
        root = container;
        injectStyles();
        root.innerHTML = renderSkeleton();
        await loadAll();

        // 窗口尺寸变化时重绘折线图（保持 1:1 不变形）
        _resizeHandler = () => {
            if (_resizeTimer) clearTimeout(_resizeTimer);
            _resizeTimer = setTimeout(() => {
                if (root && root.isConnected) drawTrendChart();
            }, 200);
        };
        global.addEventListener('resize', _resizeHandler);
    }

    function cleanup() {
        if (_resizeHandler) {
            global.removeEventListener('resize', _resizeHandler);
            _resizeHandler = null;
        }
        root = null;
    }

    global.OfferCabinViews = global.OfferCabinViews || {};
    global.OfferCabinViews.overview = { mount: mount, cleanup: cleanup, title: '投递总览' };
})(window);
