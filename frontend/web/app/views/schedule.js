/**
 * OfferCabin 日程视图
 * -----------------------------------------
 * 基于 /applications/stats/followups 展示求职日程：
 *   待笔试（截止时间）、待面试、待AI面试、待回复Offer（截止时间）
 * 时间统一按北京时间渲染（OC_TIME），点击条目直达看板处理。
 */
(function (global) {
    'use strict';

    const API = global.OfferCabinAPI;
    const esc = API.esc ? API.esc.bind(API) : (s => s == null ? '' : String(s));
    const OC = global.OC_TIME || {};
    const Motion = global.Motion;

    const state = { followups: null, loading: true, error: null };
    let root = null;

    // ============ CSS ============
    const CSS_ID = 'schedule-styles';

    function injectStyles() {
        if (document.getElementById(CSS_ID)) return;
        const style = document.createElement('style');
        style.id = CSS_ID;
        style.textContent = `
.sc-view { padding-bottom: 0; height: 100%; display: flex; flex-direction: column; overflow-y: auto; }

.sc-datestamp {
    margin-left: auto; font-family: var(--font-mono); font-size: 0.72rem;
    color: var(--ink-soft); letter-spacing: 0.5px; display: flex; align-items: center; gap: 0.45rem;
}
.sc-datestamp::before { content: ''; width: 7px; height: 7px; background: var(--terra); border-radius: 2px; transform: rotate(-3deg); box-shadow: 1.5px 1.5px 0 var(--terra-soft); }

/* 汇总统计条 */
.sc-summary { display: grid; grid-template-columns: repeat(auto-fit, minmax(168px, 1fr)); gap: 0.8rem; margin-bottom: 1.1rem; }
.sc-chip {
    background: var(--card); border: 1px solid var(--line); border-radius: var(--radius, 14px);
    padding: 0.8rem 0.9rem; box-shadow: var(--shadow-sm); display: flex; align-items: center; gap: 0.6rem;
    transition: transform .18s ease, box-shadow .18s ease;
}
.sc-chip:hover { transform: translateY(-2px); box-shadow: var(--shadow-md); }
.sc-chip .sc-ico {
    width: 30px; height: 30px; border-radius: 9px; display: grid; place-items: center; font-size: 0.95rem; flex: none;
}
.sc-chip.p-assessment .sc-ico { background: var(--st-assessment-soft); color: var(--st-assessment-deep); }
.sc-chip.p-quiz      .sc-ico { background: var(--st-assessment-soft); color: var(--st-assessment-deep); }
.sc-chip.p-written   .sc-ico { background: var(--st-interview-soft);  color: var(--st-interview-deep); }
.sc-chip.p-interview  .sc-ico { background: var(--st-interview-soft);  color: var(--st-interview-deep); }
.sc-chip.p-ai         .sc-ico { background: color-mix(in srgb, #0ea5e9 12%, var(--paper-light)); color: #0c7bb4; }
.sc-chip.p-offer      .sc-ico { background: var(--st-offer-soft); color: var(--st-offer-deep); }
.sc-chip.p-done       .sc-ico { background: var(--st-offer-soft); color: var(--st-offer-deep); }
.sc-chip .sc-cnum { font-size: 1.25rem; font-weight: 700; line-height: 1; font-family: var(--font-mono, monospace); color: var(--ink); }
.sc-chip .sc-clabel { font-size: 0.75rem; color: var(--ink-soft); margin-top: 0.15rem; }
.sc-chip.zero { opacity: 0.55; }

/* 分组区块 */
.sc-group { margin-bottom: 1.1rem; }
.sc-group-head { display: flex; align-items: baseline; gap: 0.5rem; margin: 0 0 0.55rem; }
.sc-group-title { font-size: 0.95rem; font-weight: 700; color: var(--ink); letter-spacing: 0.2px; }
.sc-group-title::before { content: ''; display: inline-block; width: 8px; height: 8px; border-radius: 2px; margin-right: 0.45rem; transform: rotate(-3deg); }
.sc-group-title.g-assessment::before { background: var(--st-assessment); }
.sc-group-title.g-quiz::before        { background: var(--st-assessment); }
.sc-group-title.g-written::before     { background: var(--st-interview); }
.sc-group-title.g-interview::before  { background: var(--st-interview); }
.sc-group-title.g-ai::before         { background: #0ea5e9; }
.sc-group-title.g-offer::before      { background: var(--st-offer); }
.sc-group-title.g-offer { color: var(--ink-soft); }
.sc-group-count { font-size: 0.72rem; color: var(--ink-faint); font-family: var(--font-mono); }
.sc-group .sc-empty { font-size: 0.78rem; color: var(--ink-faint); padding: 0.25rem 0.1rem; }

/* 条目列表 */
.sc-card { background: var(--card); border: 1px solid var(--line); border-radius: var(--radius, 14px); overflow: hidden; box-shadow: var(--shadow-sm); }
.sc-item {
    display: flex; align-items: center; gap: 0.85rem; padding: 0.72rem 0.9rem;
    border-bottom: 1px solid var(--line-faint); cursor: pointer; transition: background .15s ease, transform .12s ease;
}
.sc-item:last-child { border-bottom: none; }
.sc-item:hover { background: var(--paper-light); transform: translateX(2px); }
.sc-item.overdue { background: linear-gradient(90deg, color-mix(in srgb, var(--warn) 6%, var(--card)), var(--card) 55%); }
.sc-item.unscheduled { opacity: 0.75; }

.sc-time {
    flex: none; min-width: 74px; text-align: center; padding: 0.3rem 0.45rem; border-radius: 9px;
    background: var(--paper-deep); border: 1px solid var(--line-soft);
}
.sc-time .sc-clock { font-size: 0.9rem; font-weight: 700; font-family: var(--font-mono); color: var(--ink); line-height: 1.15; }
.sc-time .sc-day { font-size: 0.62rem; color: var(--ink-faint); margin-top: 0.1rem; white-space: nowrap; }
.sc-item.overdue .sc-time { background: var(--st-assessment-soft); border-color: color-mix(in srgb, var(--st-assessment) 30%, transparent); }
.sc-item.overdue .sc-clock { color: var(--st-assessment-deep); }

.sc-body { flex: 1; min-width: 0; }
.sc-co { font-weight: 600; color: var(--ink); font-size: 0.87rem; display: flex; align-items: center; gap: 0.45rem; }
.sc-pos { color: var(--ink-soft); font-size: 0.78rem; margin-top: 0.15rem; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.sc-tag {
    flex: none; font-size: 0.62rem; padding: 0.14rem 0.45rem; border-radius: 999px; font-weight: 500;
    background: var(--paper-deep); color: var(--ink-soft); border: 1px solid var(--line);
}
.sc-tag.ai { background: color-mix(in srgb, #0ea5e9 13%, var(--paper-light)); color: #0c7bb4; border-color: color-mix(in srgb, #0ea5e9 30%, transparent); }
.sc-tag.urgent { background: var(--st-assessment-soft); color: var(--st-assessment-deep); border-color: color-mix(in srgb, var(--st-assessment) 35%, transparent); }
.sc-tag.gone { background: var(--st-rejected-soft, var(--paper-deep)); color: var(--st-rejected, var(--ink-soft)); }

.sc-right { flex: none; display: flex; flex-direction: column; align-items: flex-end; gap: 0.15rem; }
.sc-relative { font-size: 0.72rem; font-weight: 600; color: var(--st-interview-deep); }
.sc-right.overdue .sc-relative, .sc-relative.gone { color: var(--warn); }
.sc-relative.gone { color: var(--warn); }
.sc-meta { font-size: 0.68rem; color: var(--ink-faint); text-align: right; }

/* 完成勾选框与已完成态 */
.sc-check { flex: none; display: inline-flex; align-items: center; justify-content: center; width: 28px; height: 28px; position: relative; cursor: pointer; }
.sc-check input { position: absolute; inset: 0; opacity: 0; margin: 0; cursor: pointer; }
.sc-box { width: 18px; height: 18px; border-radius: 6px; border: 1.5px solid var(--line); background: var(--card); transition: all .15s ease; display: grid; place-items: center; }
.sc-toggle:checked + .sc-box { background: var(--st-offer); border-color: var(--st-offer); }
.sc-toggle:checked + .sc-box::after { content: '✓'; color: #fff; font-size: 12px; font-weight: 700; line-height: 1; }
.sc-item.done { opacity: .62; }
.sc-item.done .sc-co, .sc-item.done .sc-pos { text-decoration: line-through; text-decoration-color: color-mix(in srgb, var(--ink) 38%, transparent); }
.sc-item.done .sc-time { background: var(--paper-deep); }
.sc-item.done .sc-clock { color: var(--st-offer-deep); }
.sc-relative.done { color: var(--st-offer-deep); }
.sc-group-title.g-done::before { background: var(--st-offer); }
.sc-done-group { border-top: 1px dashed var(--line); padding-top: 0.6rem; }

.sc-error { text-align: center; padding: 3rem 1rem; color: var(--ink-soft); font-size: 0.85rem; }
.sc-empty-state { text-align: center; padding: 3.5rem 1rem; color: var(--ink-faint); }
.sc-empty-state .sc-big { font-size: 2rem; margin-bottom: 0.6rem; opacity: .5; }
@media (max-width: 760px) { .sc-summary { grid-template-columns: repeat(2, 1fr); } }
`;
        document.head.appendChild(style);
    }

    // ============ 数据工具 ============

    function bjNowStamp() {
        const b = OC.bjNow ? OC.bjNow() : new Date();
        const p = n => String(n).padStart(2, '0');
        const wk = '日一二三四五六'[b.getUTCDay()];
        return `${b.getUTCFullYear()}/${p(b.getUTCMonth() + 1)}/${p(b.getUTCDate())} · 周${wk}`;
    }

    function isAiInterview(a) {
        const t = a && a.interview_type;
        return !!t && /AI/i.test(t);
    }

    // 区分「笔试」与「测评」：带 笔试/编程/技术 字样归为笔试，其余（行测/性格/AI测评）归为测评
    function isWritten(a) {
        const t = ((a && a.assessment_type) || '').toLowerCase();
        return /笔试|编程|code|编码|技术/.test(t);
    }

    // 把 followups 条目规整为视图统一结构
    function norm(item) {
        const when = item.when || item.assessment_deadline || item.next_interview_at || item.offer_deadline || null;
        const hours = item.hours_until;
        return {
            id: item.id,
            company: item.company,
            position: item.position,
            type: item.assessment_type || item.offer_status_label || '',
            salary: item.offer_salary || item.salary_range || '',
            schedule: !!when,
            when: when || null,
            overdue: hours != null && hours < 0,
            hours: hours,
            staleDays: item.stale_days,
            completed: !!item.completed, // 阶段是否已完成（决定是否移入「已完成」分组）
        };
    }

    function sortItems(list) {
        // 有时间的按时间升序排前面；逾期置顶；无时间垫底
        const withTime = list.filter(x => x.schedule && x.when !== null);
        const noTime = list.filter(x => !(x.schedule && x.when !== null));
        withTime.sort((a, b) => new Date(a.when) - new Date(b.when));
        return withTime.concat(noTime);
    }

    function dayPart(iso) {
        const b = OC.toBJDate ? OC.toBJDate(iso) : new Date(iso);
        if (!b) return { day: '', clock: '' };
        const p = n => String(n).padStart(2, '0');
        const now = OC.bjNow ? OC.bjNow() : new Date();
        let day;
        if (b.getUTCFullYear() === now.getUTCFullYear() && b.getUTCMonth() === now.getUTCMonth() && b.getUTCDate() === now.getUTCDate()) {
            day = '今天';
        } else {
            day = `${b.getUTCMonth() + 1}/${b.getUTCDate()}`;
        }
        return { day, clock: `${p(b.getUTCHours())}:${p(b.getUTCMinutes())}` };
    }

    function relChip(it) {
        if (it.overdue) return { cls: 'gone', text: '已截止' };
        if (!it.schedule) return { cls: 'un', text: '未定时间' };
        const iso = it.when;
        const b = OC.toBJDate ? OC.toBJDate(iso) : new Date(iso);
        const now = OC.bjNow ? OC.bjNow() : new Date();
        // 用「日历日」差值而非时钟差，避免较近未来的一天内事件被 round 归零误报为已过去
        const dayOf = x => x.getTime() - (x.getTime() % 86400000);
        const days = Math.round((dayOf(b) - dayOf(now)) / 86400000);
        if (days === 0) return { cls: '', text: '今天' };
        if (days === 1) return { cls: 'urgent', text: '明天' };
        if (days === 2) return { cls: 'urgent', text: '后天' };
        if (days > 2 && days <= 7) return { cls: 'urgent', text: `${days} 天后` };
        if (days > 7) return { cls: '', text: `${days} 天后` };
        return { cls: 'gone', text: `${-days} 天前` };
    }

    function itemHtml(it, cfg) {
        const dp = it.when ? dayPart(it.when) : { day: '', clock: null };
        const rel = relChip(it);
        const overdueCls = it.overdue ? ' overdue' : '';
        const unschedCls = !it.schedule ? ' unscheduled' : '';
        const doneCls = it.completed ? ' done' : '';
        const metaParts = [];
        if (it.type) metaParts.push(it.type);
        if (it.salary) metaParts.push(it.salary);
        if (it.staleDays != null) metaParts.push(`等待${it.staleDays}天`);
        const relText = it.completed ? '已完成' : rel.text;
        const relCls = it.completed ? 'done' : rel.cls;
        return `
        <div class="sc-item${overdueCls}${unschedCls}${doneCls}" data-id="${esc(it.id)}">
            <span class="sc-check" title="标记／取消已完成">
                <input class="sc-toggle" type="checkbox" data-id="${esc(it.id)}" ${it.completed ? 'checked' : ''}>
                <span class="sc-box"></span>
            </span>
            <div class="sc-time">
                <div class="sc-clock">${it.completed ? '✓' : (it.overdue ? '已截止' : (dp.clock || '--:--'))}</div>
                <div class="sc-day">${dp.day}</div>
            </div>
            <div class="sc-body">
                <div class="sc-co">${esc(it.company)}${cfg.tag ? `<span class="sc-tag ${cfg.tag.cls || ''}">${esc(cfg.tag.text)}</span>` : ''}</div>
                <div class="sc-pos">${esc(it.position)}</div>
            </div>
            <div class="sc-right${overdueCls}">
                <span class="sc-relative ${relCls}">${esc(relText)}</span>
                ${metaParts.length ? `<span class="sc-meta">${esc(metaParts.join(' · '))}</span>` : ''}
            </div>
        </div>`;
    }

    // ============ 渲染 ============

    function renderSummary(pending, doneCount) {
        const orders = ['quiz', 'written', 'ai', 'interview', 'offer', 'done'];
        const labels = { quiz: '测评', written: '笔试', ai: 'AI面试', interview: '真人面试', offer: '待回复Offer', done: '已完成' };
        const icons = { quiz: '🧠', written: '✍', ai: '🤖', interview: '🎤', offer: '🎉', done: '✓' };
        return `<div class="sc-summary stagger">${orders.map(key => {
            const n = key === 'done' ? (doneCount || 0) : (pending[key] || 0);
            return `
            <div class="sc-chip p-${key} ${n === 0 ? 'zero' : ''}">
                <span class="sc-ico">${icons[key]}</span>
                <div>
                    <div class="sc-cnum">${n}</div>
                    <div class="sc-clabel">${labels[key]}</div>
                </div>
            </div>`;
        }).join('')}
        </div>`;
    }

    function splitDone(items) {
        const all = items.map(norm);
        return { pending: all.filter(x => !x.completed), done: all.filter(x => x.completed) };
    }

    function buildGroups(fu) {
        const aiTag = { text: 'AI 面', cls: 'ai' };
        const mianTag = { text: '真人' };
        return [
            { key: 'quiz', title: '测评', css: 'g-quiz', tag: null, ...splitDone(fu.assessments.filter(a => !isWritten(a))) },
            { key: 'written', title: '笔试', css: 'g-written', tag: null, ...splitDone(fu.assessments.filter(isWritten)) },
            { key: 'ai', title: 'AI面试', css: 'g-ai', tag: aiTag, ...splitDone(fu.interviews.filter(isAiInterview)) },
            { key: 'interview', title: '真人面试', css: 'g-interview', tag: mianTag, ...splitDone(fu.interviews.filter(i => !isAiInterview(i))) },
            { key: 'offer', title: '待回复 Offer', css: 'g-offer', tag: null, ...splitDone(fu.offers) },
        ];
    }

    function groupPendingHtml(g) {
        const items = sortItems(g.pending);
        const body = items.length
            ? `<div class="sc-card">${items.map(it => itemHtml(it, g)).join('')}</div>`
            : `<div class="sc-empty">暂无安排</div>`;
        return `
        <div class="sc-group stagger">
            <div class="sc-group-head">
                <span class="sc-group-title ${g.css}">${g.title}</span>
                <span class="sc-group-count">${items.length} 项待办</span>
            </div>
            ${body}
        </div>`;
    }

    function doneHtml(doneItems) {
        if (!doneItems.length) return '';
        const items = sortItems(doneItems);
        return `
        <div class="sc-group stagger sc-done-group">
            <div class="sc-group-head">
                <span class="sc-group-title g-done">已完成</span>
                <span class="sc-group-count">${items.length} 项 · 点勾选可恢复待办</span>
            </div>
            <div class="sc-card">${items.map(it => itemHtml(it, { tag: null })).join('')}</div>
        </div>`;
    }

    function render() {
        return `
        <div class="view-container sc-view">
            <div class="view-title-row" style="margin-bottom:1rem;">
                <span class="header-eyebrow">SCHEDULE</span>
                <h1>日程安排</h1>
                <p class="view-subtitle">我的求职日程：测评、笔试与面试提醒</p>
                <span class="sc-datestamp">${esc(bjNowStamp())}</span>
            </div>
            ${state.loading && !state.followups ? avatar() : (
                state.error && !state.followups ? `<div class="sc-error">${esc(state.error)}</div>` : renderBody()
            )}
        </div>`;
    }

    function avatar() {
        return `<div class="sc-empty-state"><div class="sc-big">🗓</div><div>加载日程中…</div></div>`;
    }

    function renderBody() {
        if (!state.followups) {
            return `<div class="sc-empty-state"><div class="sc-big">🗓</div><div>暂无日程数据</div></div>`;
        }
        const fu = {
            assessments: state.followups.pending_assessments || state.followups.assessments || [],
            interviews: state.followups.upcoming_interviews || state.followups.interviews || [],
            offers: state.followups.pending_offers || state.followups.offers || [],
        };
        const groups = buildGroups(fu);
        const pending = {};
        let doneAll = [];
        groups.forEach(g => { pending[g.key] = g.pending.length; doneAll = doneAll.concat(g.done); });
        const totalPending = pending.quiz + pending.written + pending.ai + pending.interview + pending.offer;
        let body = groups.map(groupPendingHtml).join('');
        if (totalPending === 0) {
            body = `<div class="sc-empty-state"><div class="sc-big">🎉</div><div>当前没有待办日程，好好休息一下～</div></div>`;
        }
        body += doneHtml(doneAll);
        return `
            ${renderSummary(pending, doneAll.length)}
            ${body}
        `;
    }

    // ============ 数据加载 / 事件 ============

    async function load() {
        state.loading = true;
        state.error = null;
        if (root) root.innerHTML = render();
        try {
            state.followups = await API.get('/applications/stats/followups');
        } catch (e) {
            state.error = e && e.message ? e.message : '加载失败，请检查网络或登录状态';
            state.followups = null;
        }
        state.loading = false;
        if (root && root.isConnected) {
            root.innerHTML = render();
            bindEvents();
            if (Motion && Motion.staggerIn) Motion.revealOnScroll();
        }
    }

    function bindEvents() {
        if (!root) return;
        root.querySelectorAll('.sc-item').forEach(item => {
            item.addEventListener('click', (ev) => {
                if (ev.target.closest('.sc-check')) return; // 勾选交给下面的逻辑
                const id = item.dataset.id;
                if (id) global.OfferCabinRouter.navigate('/kanban', { focus: id });
                else global.OfferCabinRouter.navigate('/kanban');
            });
        });
        // 勾选/取消勾选：持久化到后端后刷新
        root.querySelectorAll('.sc-check').forEach(chk => {
            chk.addEventListener('click', async (ev) => {
                ev.stopPropagation();
                const box = chk.querySelector('.sc-toggle');
                const id = box && box.dataset.id;
                if (!box || !id) return;
                const next = box.checked;
                box.disabled = true;
                try {
                    await API.put('/applications/' + encodeURIComponent(id), { completed: next });
                    state.followups = null; // 触发整页重绘，移入/移出「已完成」
                    await load();
                } catch (err) {
                    box.checked = !next;
                    box.disabled = false;
                    const msg = (err && err.message) || '操作失败';
                    if (API.toast) API.toast(msg, 'error');
                }
            });
        });
    }

    async function mount(container) {
        root = container;
        injectStyles();
        root.innerHTML = render();
        await load();
    }

    function cleanup() {
        root = null;
    }

    global.OfferCabinViews = global.OfferCabinViews || {};
    global.OfferCabinViews.schedule = { mount: mount, cleanup: cleanup, title: '日程安排' };
})(window);