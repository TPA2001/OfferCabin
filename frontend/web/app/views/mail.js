/**
 * 邮件中心视图 — 邮箱绑定 + 智能识别 + 自动关联投递
 * 绑定 QQ/163/126 邮箱（IMAP 授权码）→ 拉取邮件 → LLM 分类（面试邀请/Offer/拒信等）
 * → 自动关联看板投递并推进状态；未匹配邮件可手动关联
 * 设计：复用全局 Design System（.view-header/.btn/.form-field/.empty-card）
 */
(function (global) {
    'use strict';

    const API = global.OfferCabinAPI;
    const esc = API.esc.bind(API);

    const CSS_ID = 'mail-styles';

    const CAT_COLORS = {
        '面试邀请': '#2563eb',
        'Offer录用': '#059669',
        'HR回复': '#7c3aed',
        '测评笔试': '#d97706',
        '拒信': '#dc2626',
        '其他': '#6d6a61',
    };
    const CAT_ICONS = {
        '面试邀请': '📅',
        'Offer录用': '🎉',
        'HR回复': '💬',
        '测评笔试': '📝',
        '拒信': '🧊',
        '其他': '📬',
    };

    const state = {
        accounts: [],
        providers: [],
        limits: null,
        messages: [],
        total: 0,
        page: 1,
        category: '',
        categoryCounts: {},
        loading: false,
        loadingMore: false,
        syncing: false,
        appsCache: null,       // 手动关联用的投递列表
        linkTarget: null,      // 待关联的邮件 id
        expanded: null,        // 展开正文的邮件 id
    };

    let root = null;

    // ============ 局部样式 ============

    function injectStyles() {
        if (document.getElementById(CSS_ID)) return;
        const style = document.createElement('style');
        style.id = CSS_ID;
        style.textContent = `
.em-view > .view-header { display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:1rem; margin-bottom:1.2rem; }
.em-badge { display:inline-block; padding:.15rem .55rem; border-radius:999px; font-size:.72rem; font-weight:600; }

/* 账户状态条（绑定入口在设置页） */
.em-acct-bar {
    display: flex;
    align-items: center;
    gap: 0.8rem;
    flex-wrap: wrap;
    background: var(--card);
    border: 1px solid var(--line-soft);
    border-radius: 12px;
    padding: 0.7rem 1rem;
    margin-bottom: 1.2rem;
    font-size: 0.8rem;
    color: var(--ink-soft);
}
.em-acct-chips { display: flex; gap: 0.5rem; flex-wrap: wrap; flex: 1; min-width: 200px; }
.em-acct-chip {
    display: inline-flex;
    align-items: center;
    font-family: var(--font-mono);
    font-size: 0.78rem;
    color: var(--ink);
    background: var(--paper-deep);
    border-radius: 999px;
    padding: 0.25rem 0.7rem;
}
.em-acct-chip.ok { box-shadow: 0 0 0 1px #05966933 inset; }
.em-acct-chip.err { box-shadow: 0 0 0 1px #dc262655 inset; }
.em-acct-manage a { color: var(--olive); font-weight: 600; text-decoration: none; }
.em-acct-manage a:hover { text-decoration: underline; }
.em-empty-acct {
    background: var(--card);
    border: 1px dashed var(--line);
    border-radius: 12px;
    padding: 1rem 1.2rem;
    margin-bottom: 1.2rem;
    font-size: 0.84rem;
    color: var(--ink-soft);
    line-height: 1.7;
}
.em-empty-acct a { color: var(--olive); font-weight: 600; text-decoration: none; }
.em-empty-acct a:hover { text-decoration: underline; }

/* 分类 tab */
.em-tabs { display:flex; gap:.5rem; flex-wrap:wrap; margin-bottom:1rem; }
.em-tab { padding:.4rem .9rem; border:1px solid var(--line); border-radius:999px; background:var(--card); font-size:.8rem; color:var(--ink-soft); cursor:pointer; transition:all .18s var(--ease); }
.em-tab:hover { border-color:var(--olive); color:var(--ink); }
.em-tab.active { background:var(--olive); border-color:var(--olive); color:#fff; font-weight:600; }

/* 邮件卡 */
.em-list { display:flex; flex-direction:column; gap:.65rem; }
.em-card { background:var(--card); border:1px solid var(--line-soft); border-radius:10px; padding:.85rem 1rem; cursor:pointer; transition:all .18s var(--ease); }
.em-card:hover { border-color:var(--olive); box-shadow:0 2px 10px rgba(0,0,0,.05); }
.em-card-top { display:flex; align-items:center; gap:.6rem; flex-wrap:wrap; }
.em-card-subject { font-size:.88rem; font-weight:600; color:var(--ink); flex:1; min-width:200px; }
.em-card-meta { font-size:.74rem; color:var(--ink-soft); margin-top:.3rem; display:flex; gap:.9rem; flex-wrap:wrap; }
.em-card-summary { font-size:.8rem; color:var(--ink-soft); margin-top:.4rem; line-height:1.55; }
.em-interview { display:inline-flex; align-items:center; gap:.3rem; font-size:.76rem; color:#2563eb; background:#2563eb14; border-radius:6px; padding:.2rem .5rem; margin-top:.4rem; font-weight:600; }
.em-related { display:inline-flex; align-items:center; gap:.3rem; font-size:.74rem; color:#059669; background:#05966914; border-radius:6px; padding:.2rem .5rem; margin-top:.4rem; }
.em-unlinked { display:inline-flex; align-items:center; gap:.4rem; font-size:.74rem; color:var(--ink-soft); background:var(--paper-deep); border-radius:6px; padding:.2rem .5rem; margin-top:.4rem; }
.em-body { margin-top:.6rem; padding:.7rem .8rem; background:var(--paper-deep); border-radius:8px; font-size:.78rem; line-height:1.7; white-space:pre-wrap; word-break:break-word; max-height:260px; overflow-y:auto; color:var(--ink-soft); font-family:var(--font-mono); }
.em-link-select { margin-top:.5rem; display:flex; gap:.5rem; align-items:center; flex-wrap:wrap; }
.em-link-select select { padding:.45rem .6rem; border:1px solid var(--line); border-radius:6px; font-size:.8rem; font-family:inherit; color:var(--ink); background:var(--paper); max-width:340px; }
.em-hint-card { font-size:.78rem; color:var(--ink-soft); background:var(--paper-deep); border-radius:8px; padding:.7rem .9rem; margin-bottom:1rem; line-height:1.6; }
`;
        document.head.appendChild(style);
    }

    // ============ 工具 ============

    function fmtTime(iso) {
        if (!iso) return '';
        try {
            const d = new Date(iso);
            return `${d.getMonth() + 1}/${d.getDate()} ${String(d.getHours()).padStart(2, '0')}:${String(d.getMinutes()).padStart(2, '0')}`;
        } catch (e) { return iso; }
    }

    function catBadge(cat) {
        const color = CAT_COLORS[cat] || CAT_COLORS['其他'];
        return `<span class="em-badge" style="background:${color}14;color:${color}">${CAT_ICONS[cat] || '📬'} ${esc(cat)}</span>`;
    }

    // ============ 渲染 ============

    function renderShell() {
        return `
        <div class="view-container em-view">
        <div class="view-header">
            <div>
                <h1 style="margin:0;font-size:1.3rem;">邮件中心</h1>
                <p style="margin:.2rem 0 0;font-size:.82rem;color:var(--ink-soft);">自动识别面试邀请 / Offer / 拒信并关联投递</p>
            </div>
            <button class="btn btn-primary" id="em-sync-all" ${state.syncing ? 'disabled' : ''}>${state.syncing ? '同步中…' : '🔄 立即同步全部'}</button>
        </div>
        <div class="em-hint-card">
            📮 支持QQ邮箱 / 腾讯企业邮箱 / 163 / 126。邮箱绑定与授权码管理在 <a href="#/settings" style="color:var(--olive);font-weight:600;text-decoration:none;">设置 → 邮箱绑定</a> 中进行。
            每日 08:10 自动同步；识别出的面试邀请 / Offer / 拒信会自动关联到看板投递并推进状态。
        </div>
        <div id="em-accounts"></div>
        <div class="em-tabs" id="em-tabs"></div>
        <div class="em-list" id="em-list"></div>
        <div id="em-more" style="text-align:center;margin:1rem 0;"></div>
        </div>`;
    }

    function renderAccounts() {
        const box = root.querySelector('#em-accounts');
        if (!box) return;
        const l = state.limits || { max_accounts: 1 };
        const n = state.accounts.length;

        if (!n) {
            box.innerHTML = `
            <div class="em-empty-acct">
                📭 还没有绑定邮箱。到 <a href="#/settings">设置 → 邮箱绑定</a> 添加你的 QQ / 163 / 126 邮箱（IMAP 授权码），即可自动拉取并识别求职邮件。
            </div>`;
            return;
        }

        const chips = state.accounts.map(a => {
            const st = a.last_sync_status === 'ok' ? 'ok' : (a.last_sync_status && a.last_sync_status !== 'none' ? 'err' : '');
            const title = a.last_sync_msg ? `title="${esc(a.last_sync_msg)}"` : 'title="尚未同步"';
            return `<span class="em-acct-chip ${st}" ${title}>📧 ${esc(a.email)}</span>`;
        }).join('');

        box.innerHTML = `
        <div class="em-acct-bar">
            <div class="em-acct-chips">${chips}</div>
            <span class="em-acct-manage">
                ${n} / ${l.max_accounts || 1} 个邮箱
                <a href="#/settings">在设置中管理</a>
            </span>
        </div>`;
    }

    function renderTabs() {
        const tabs = root.querySelector('#em-tabs');
        const cats = ['全部'].concat(Object.keys(CAT_COLORS));
        const counts = state.categoryCounts || {};
        const totalAll = Object.values(counts).reduce((s, v) => s + (v || 0), 0);
        tabs.innerHTML = cats.map(c => {
            const key = c === '全部' ? '' : c;
            const n = c === '全部' ? totalAll : (counts[c] || 0);
            return `<button class="em-tab ${state.category === key ? 'active' : ''}" data-cat="${esc(key)}">${esc(c)}${n ? ` (${n})` : ''}</button>`;
        }).join('');
    }

    function renderList() {
        const box = root.querySelector('#em-list');
        if (state.loading) {
            box.innerHTML = '<div class="empty-card"><div class="empty-icon">⏳</div><p>加载中…</p></div>';
            return;
        }
        if (!state.messages.length) {
            box.innerHTML = `<div class="empty-card"><div class="empty-icon">📭</div><p>${state.category ? '该分类下暂无邮件' : '暂无识别结果，绑定邮箱后点「立即同步」拉取最近邮件'}</p></div>`;
            return;
        }
        box.innerHTML = state.messages.map(m => {
            const rel = m.related_application
                ? `<span class="em-related">✅ 已关联：${esc(m.related_application.company)} · ${esc(m.related_application.position)}${m.related_note ? '（' + esc(m.related_note) + '）' : ''}</span>`
                : (m.company ? `<span class="em-unlinked">未匹配投递 <button class="btn btn-ghost btn-sm" data-act="link" data-id="${esc(m.id)}">关联投递</button></span>` : '');
            const interview = m.interview_at ? `<span class="em-interview">📅 ${esc(m.interview_at)}</span>` : '';
            const expanded = state.expanded === m.id;
            return `
            <div class="em-card" data-id="${esc(m.id)}">
                <div class="em-card-top">
                    ${catBadge(m.category)}
                    <span class="em-card-subject">${esc(m.subject || '(无主题)')}</span>
                    <span class="em-card-meta"><span>${esc(m.from_name || m.from_addr || '')}</span><span>${fmtTime(m.mail_date)}</span></span>
                </div>
                <div class="em-card-meta">
                    ${m.company ? `<span>🏢 ${esc(m.company)}${m.position ? ' · ' + esc(m.position) : ''}</span>` : ''}
                    ${m.action_hint ? `<span>💡 ${esc(m.action_hint)}</span>` : ''}
                </div>
                ${m.summary ? `<div class="em-card-summary">${esc(m.summary)}</div>` : ''}
                ${interview}
                ${rel}
                ${expanded && m.body_text ? `<div class="em-body">${esc(m.body_text)}</div>` : ''}
                ${expanded ? `<div class="em-link-select" data-link="${esc(m.id)}"></div>` : ''}
            </div>`;
        }).join('');

        const more = root.querySelector('#em-more');
        more.innerHTML = state.messages.length < state.total
            ? `<button class="btn btn-ghost" id="em-load-more" ${state.loadingMore ? 'disabled' : ''}>${state.loadingMore ? '加载中…' : '加载更多'}</button>`
            : '';
    }

    // ============ 数据加载 ============

    async function loadAccounts() {
        const data = await API.get('/mail/accounts');
        state.accounts = data.accounts || [];
        state.providers = data.providers || [];
        state.limits = data.limits || null;
        renderAccounts();
    }

    async function loadMessages(reset) {
        if (reset) { state.page = 1; state.messages = []; renderTabs(); renderList(); }
        state.loading = reset !== false;
        if (reset) renderList();
        try {
            const params = [`page=${state.page}`, `page_size=20`];
            if (state.category) params.push(`category=${encodeURIComponent(state.category)}`);
            const data = await API.get('/mail/messages?' + params.join('&'));
            state.messages = reset ? (data.messages || []) : state.messages.concat(data.messages || []);
            state.total = data.total || 0;
            state.categoryCounts = data.category_counts || {};
            state.loading = false;
            state.loadingMore = false;
            renderTabs();
            renderList();
        } catch (e) {
            state.loading = false;
            state.loadingMore = false;
            API.toast(e.message || '加载失败', 'error');
        }
    }

    async function syncAll() {
        if (state.syncing) return;
        if (!state.accounts.length) { API.toast('请先到 设置 → 邮箱绑定 添加邮箱', 'info'); return; }
        state.syncing = true;
        renderShellRefresh();
        let okCount = 0, failMsg = '';
        for (const a of state.accounts) {
            try {
                await API.post(`/mail/accounts/${encodeURIComponent(a.id)}/sync`);
                okCount++;
            } catch (e) {
                failMsg = e.message || failMsg;
            }
        }
        state.syncing = false;
        if (okCount) API.toast(`同步完成（${okCount}/${state.accounts.length} 个邮箱）`, 'success');
        if (failMsg) API.toast(failMsg, 'error');
        await Promise.all([loadAccounts(), loadMessages(true)]);
    }

    function renderShellRefresh() {
        const btn = root.querySelector('#em-sync-all');
        if (btn) { btn.disabled = state.syncing; btn.textContent = state.syncing ? '同步中…' : '🔄 立即同步全部'; }
    }

    // ============ 手动关联 ============

    async function openLinkSelect(msgId, container) {
        if (!state.appsCache) {
            try {
                state.appsCache = await API.get('/applications?limit=200');
            } catch (e) { API.toast(e.message || '获取投递列表失败', 'error'); return; }
        }
        const apps = (state.appsCache || []).filter(a => a.status !== 'withdrawn');
        state.linkTarget = msgId;
        container.innerHTML = `
            <span style="font-size:.76rem;color:var(--ink-soft)">关联到：</span>
            <select id="em-link-app">
                <option value="">请选择投递记录…</option>
                ${apps.map(a => `<option value="${esc(a.id)}">${esc(a.company)} · ${esc(a.position)}（${esc(a.status_label || a.status)}）</option>`).join('')}
            </select>
            <button class="btn btn-primary btn-sm" id="em-link-confirm">确认关联</button>
            <button class="btn btn-ghost btn-sm" id="em-link-cancel">取消</button>`;
        container.querySelector('#em-link-confirm').addEventListener('click', async () => {
            const appId = container.querySelector('#em-link-app').value;
            if (!appId) { API.toast('请选择投递记录', 'info'); return; }
            try {
                await API.post(`/mail/messages/${encodeURIComponent(msgId)}/link`, { application_id: appId });
                API.toast('关联成功', 'success');
                state.appsCache = null;
                await loadMessages(true);
            } catch (e) { API.toast(e.message || '关联失败', 'error'); }
        });
        container.querySelector('#em-link-cancel').addEventListener('click', () => {
            container.innerHTML = '';
            state.linkTarget = null;
        });
    }

    // ============ 事件 ============

    function onRootClick(e) {
        const tab = e.target.closest('.em-tab');
        if (tab) {
            state.category = tab.dataset.cat || '';
            loadMessages(true);
            return;
        }
        const syncAllBtn = e.target.closest('#em-sync-all');
        if (syncAllBtn) { syncAll(); return; }
        const loadMore = e.target.closest('#em-load-more');
        if (loadMore) { state.page++; state.loadingMore = true; renderList(); loadMessages(false); return; }

        const act = e.target.closest('[data-act]');
        if (act) {
            e.stopPropagation();
            if (act.dataset.act === 'link') {
                const card = act.closest('.em-card');
                if (state.expanded !== card.dataset.id) {
                    state.expanded = card.dataset.id;
                    renderList();
                }
                const sel = card.querySelector('.em-link-select') || root.querySelector(`[data-link="${act.dataset.id}"]`);
                if (sel) openLinkSelect(act.dataset.id, sel);
            }
            return;
        }
        // 点击卡片展开/收起正文
        const card = e.target.closest('.em-card');
        if (card && state.linkTarget !== card.dataset.id) {
            state.expanded = state.expanded === card.dataset.id ? null : card.dataset.id;
            renderList();
        }
    }

    // ============ 挂载 / 清理 ============

    async function mount(container) {
        root = container;
        injectStyles();
        root.innerHTML = renderShell();
        root.addEventListener('click', onRootClick);
        state.loading = true;
        renderList();
        try {
            await Promise.all([loadAccounts(), loadMessages(true)]);
        } catch (e) {
            API.toast(e.message || '加载失败', 'error');
        }
    }

    function cleanup() { root = null; }

    global.OfferCabinViews = global.OfferCabinViews || {};
    global.OfferCabinViews.mail = { mount, cleanup, title: '邮件中心' };
})(window);
