/**
 * 刷题练习视图 — 北森测评题库
 * 分类刷题（言语理解/图形推理/图表分析）→ 作答即时判分 + 解析 → 错题本 + 统计
 * 图片题目（图形推理）：题干图片竖排展示，选项按最后一张长图从上往下 A-E 对应
 * 设计：复用全局 Design System（.view-container/.settings-section/.btn）
 */
(function (global) {
    'use strict';

    const API = global.OfferCabinAPI;
    const esc = API.esc.bind(API);

    const CSS_ID = 'practice-styles';
    const LETTERS = ['A', 'B', 'C', 'D', 'E'];
    const PAGE_SIZE = 5;
    const PROGRESS_KEY = 'oc_practice_progress';

    const state = {
        view: 'home',          // home | quiz | wrong
        stats: null,
        categories: [],
        // 刷题态
        category: '',
        categoryTotal: 0,
        questions: [],         // 当前批次（无答案）
        idx: 0,                // 当前题号（batch 内）
        offset: 0,             // 全局 offset
        hasMore: true,
        loading: false,
        answered: null,        // 当前题判分结果
        submitting: false,
        // 错题本
        wrongList: [],
        wrongTotal: 0,
        wrongOffset: 0,
        wrongLoading: false,
        // 图片 blob 缓存
        blobCache: {},
        loadingImages: false,
    };

    let root = null;
    let keyHandler = null;

    // ============ 样式 ============

    function injectStyles() {
        if (document.getElementById(CSS_ID)) return;
        const style = document.createElement('style');
        style.id = CSS_ID;
        style.textContent = `
.pr-view { max-width: 860px; }
.pr-stats-bar { display:flex; gap:.8rem; flex-wrap:wrap; margin-bottom:1.2rem; }
.pr-stat { flex:1; min-width:140px; background:var(--card); border:1px solid var(--line-soft); border-radius:12px; padding:.85rem 1rem; }
.pr-stat-num { font-size:1.4rem; font-weight:700; color:var(--ink); font-family:var(--font-serif); }
.pr-stat-num.good { color:#059669; }
.pr-stat-num.warn { color:#d97706; }
.pr-stat-label { font-size:.72rem; color:var(--ink-soft); margin-top:.15rem; }
.pr-cat-grid { display:grid; grid-template-columns:repeat(auto-fill,minmax(240px,1fr)); gap:.8rem; }
.pr-cat-card { background:var(--card); border:1px solid var(--line-soft); border-radius:12px; padding:1rem 1.2rem; display:flex; align-items:center; gap:.9rem; transition:all .18s var(--ease); }
.pr-cat-card:hover { border-color:var(--olive); box-shadow:0 2px 10px rgba(0,0,0,.05); }
.pr-cat-icon { width:40px; height:40px; border-radius:10px; background:var(--paper-deep); display:flex; align-items:center; justify-content:center; font-size:1.2rem; flex-shrink:0; }
.pr-cat-name { font-size:.9rem; font-weight:600; color:var(--ink); }
.pr-cat-meta { font-size:.74rem; color:var(--ink-soft); margin-top:.15rem; }
.pr-progress { height:6px; background:var(--paper-deep); border-radius:999px; overflow:hidden; margin:.6rem 0 1.2rem; }
.pr-progress-fill { height:100%; background:var(--olive); border-radius:999px; transition:width .3s var(--ease); }
.pr-quiz-card { background:var(--card); border:1px solid var(--line-soft); border-radius:14px; padding:1.4rem 1.5rem; }
.pr-q-head { display:flex; align-items:center; gap:.6rem; margin-bottom:1rem; flex-wrap:wrap; }
.pr-q-no { font-size:.78rem; color:var(--ink-soft); font-family:var(--font-mono); }
.pr-badge { display:inline-block; padding:.15rem .55rem; border-radius:999px; font-size:.72rem; font-weight:600; background:var(--paper-deep); color:var(--ink-soft); }
.pr-stem { font-size:.92rem; line-height:1.8; color:var(--ink); white-space:pre-wrap; word-break:break-word; margin-bottom:1rem; }
.pr-img-box { display:flex; flex-direction:column; gap:.6rem; margin-bottom:1rem; align-items:flex-start; }
.pr-img-box img { max-width:100%; max-height:380px; border:1px solid var(--line-soft); border-radius:8px; background:#fff; }
.pr-opt { display:flex; align-items:flex-start; gap:.7rem; padding:.7rem .9rem; border:1px solid var(--line); border-radius:10px; margin-bottom:.6rem; cursor:pointer; transition:all .15s var(--ease); font-size:.86rem; line-height:1.6; color:var(--ink); background:var(--paper); }
.pr-opt:hover { border-color:var(--olive); }
.pr-opt .opt-letter { font-weight:700; font-family:var(--font-mono); color:var(--ink-soft); flex-shrink:0; }
.pr-opt.selected { border-color:var(--olive); background:var(--olive-glow); }
.pr-opt.correct { border-color:#059669; background:#05966914; }
.pr-opt.correct .opt-letter { color:#059669; }
.pr-opt.wrong { border-color:#dc2626; background:#dc262614; }
.pr-opt.wrong .opt-letter { color:#dc2626; }
.pr-opt.disabled { pointer-events:none; opacity:.92; }
.pr-analysis { margin-top:1rem; padding:.9rem 1rem; border-radius:10px; background:var(--paper-deep); font-size:.82rem; line-height:1.8; color:var(--ink-soft); white-space:pre-wrap; word-break:break-word; }
.pr-analysis b { color:var(--ink); }
.pr-result-line { margin-top:1rem; font-size:.88rem; font-weight:600; }
.pr-result-line.ok { color:#059669; }
.pr-result-line.no { color:#dc2626; }
.pr-actions { display:flex; gap:.7rem; margin-top:1.2rem; justify-content:flex-end; flex-wrap:wrap; }
.pr-empty { text-align:center; padding:2.5rem 1rem; color:var(--ink-soft); font-size:.85rem; }
.pr-loading { text-align:center; padding:2rem; color:var(--ink-soft); font-size:.84rem; }
.pr-quota-warn { font-size:.76rem; color:var(--ink-soft); background:var(--paper-deep); border-radius:8px; padding:.55rem .8rem; margin-bottom:1rem; line-height:1.6; }
.pr-upgrade { display:flex; align-items:center; gap:.9rem; background:linear-gradient(135deg,var(--olive-glow),var(--paper-deep)); border:1px solid var(--olive); border-radius:12px; padding:.9rem 1.1rem; margin-bottom:1rem; font-size:.82rem; line-height:1.6; }
.pr-kbd-hint { font-size:.72rem; color:var(--ink-soft); margin-top:.5rem; }
.pr-kbd-hint kbd { display:inline-block; padding:.05rem .4rem; border:1px solid var(--line); border-bottom-width:2px; border-radius:4px; font-family:var(--font-mono); font-size:.7rem; background:var(--card); color:var(--ink-soft); }
`;
        document.head.appendChild(style);
    }

    // ============ 工具 ============

    async function loadImageBlobs(q) {
        // img 无法带 Authorization → fetch blob 后以 objectURL 展示（带缓存）
        for (const url of q.images || []) {
            if (state.blobCache[url]) continue;
            try {
                const resp = await fetch(url, { headers: { Authorization: 'Bearer ' + API.token() } });
                if (!resp.ok) continue;
                const blob = await resp.blob();
                state.blobCache[url] = URL.createObjectURL(blob);
            } catch (e) { /* 图片加载失败静默跳过 */ }
        }
    }

    function fmtPct(n) { return (Math.round(n * 10) / 10).toFixed(1); }

    // ============ 进度记忆（刷新/切页恢复） ============

    function saveProgress(no) {
        try {
            localStorage.setItem(PROGRESS_KEY, JSON.stringify({ category: state.category, no, ts: Date.now() }));
        } catch (e) {}
    }

    function clearProgress() {
        try { localStorage.removeItem(PROGRESS_KEY); } catch (e) {}
    }

    async function resumeQuiz() {
        let saved = null;
        try { saved = JSON.parse(localStorage.getItem(PROGRESS_KEY) || 'null'); } catch (e) {}
        if (!saved || !saved.category || !saved.no) return false;
        const batchStart = Math.floor((saved.no - 1) / PAGE_SIZE) * PAGE_SIZE;
        const idxInBatch = (saved.no - 1) % PAGE_SIZE;
        try {
            const data = await API.get(`/practice/questions?category=${encodeURIComponent(saved.category)}&offset=${batchStart}&limit=${PAGE_SIZE}`);
            const qs = data.questions || [];
            if (idxInBatch >= qs.length) { clearProgress(); return false; }
            state.view = 'quiz';
            state.category = saved.category;
            state.categoryTotal = data.total;
            state.questions = qs;
            state.idx = idxInBatch;
            state.offset = batchStart;
            state.hasMore = data.has_more;
            state.answered = null;
            const q = state.questions[idxInBatch];
            if (q && (q.images || []).length) {
                state.loadingImages = true; render();
                await loadImageBlobs(q);
                state.loadingImages = false;
            }
            render();
            API.toast(`已恢复「${saved.category}」刷题进度（第 ${saved.no} 题）`, 'info');
            return true;
        } catch (e) { return false; }
    }

    // ============ AI 讲题 ============

    function askAI() {
        const q = state.questions[state.idx];
        if (!q) return;
        const a = state.answered;
        const optTexts = q.image_based
            ? LETTERS.slice(0, 5).map(L => `${L}.（见长图第 ${LETTERS.indexOf(L) + 1} 行）`).join('  ')
            : (q.options || []).map(o => `${o.letter}. ${o.text || ''}`).join('\n');
        const lines = [
            `请讲解这道${q.category}题（北森测评题库）：`,
            ``,
            `【题干】${q.stem}`,
            `【选项】${optTexts}`,
        ];
        if ((q.images || []).length) lines.push(`【配图】本题含 ${q.images.length} 张图片：图形推理题的选项按最后一张长图从上往下对应 A-E。`);
        if (a) {
            lines.push(`【我的答案】${a.chosen}（${a.correct ? '正确' : '错误，正确答案是 ' + a.answer}）`);
            lines.push(`【官方解析】${a.analysis || '（无）'}`);
            lines.push(``, `请结合解析逐步拆解推理过程，并总结这类题的解题技巧。`);
        } else {
            lines.push(``, `请分析这道题并给出答案与推理过程。`);
        }
        try { localStorage.setItem('oc_chat_draft_new', lines.join('\n')); } catch (e) {}
        global.OfferCabinRouter.navigate('/chat');
    }

    // ============ 渲染 ============

    function renderShell() {
        return `<div class="view-container pr-view"><div id="pr-body"></div></div>`;
    }

    function renderHome() {
        const s = state.stats || {};
        const quotaUsed = s.practice_today || 0;
        const quotaLimit = s.practice_limit || 20;
        const quotaPct = Math.min(100, Math.round(quotaUsed / quotaLimit * 100));
        const catIcons = { '言语理解': '📝', '图形推理': '🧩', '图表分析': '📊', '数字推理': '🔢', '逻辑推理': '🔎', '常识判断': '📚', '资料分析': '📈' };

        return `
        <div class="view-header" style="display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:1rem;">
            <div>
                <h1 style="margin:0;font-size:1.3rem;">刷题练习</h1>
                <p style="margin:.2rem 0 0;font-size:.82rem;color:var(--ink-soft);">北森测评题库 · 笔试备考</p>
            </div>
            ${s.wrong_count ? `<button class="btn btn-ghost" id="pr-wrong-btn">📕 错题本（${s.wrong_count}）</button>` : ''}
        </div>
        <div class="pr-stats-bar">
            <div class="pr-stat"><div class="pr-stat-num">${quotaUsed}<span style="font-size:.8rem;color:var(--ink-soft)"> / ${quotaLimit}</span></div><div class="pr-stat-label">今日已刷（${esc(s.plan === 'pro' ? 'Pro' : '免费版')}）</div>
                <div class="pr-progress" style="margin:.5rem 0 0;"><div class="pr-progress-fill" style="width:${quotaPct}%"></div></div>
            </div>
            <div class="pr-stat"><div class="pr-stat-num ${s.accuracy >= 70 ? 'good' : (s.total_answered ? 'warn' : '')}">${s.total_answered ? fmtPct(s.accuracy) + '%' : '—'}</div><div class="pr-stat-label">累计正确率（${s.total_answered || 0} 题）</div></div>
            <div class="pr-stat"><div class="pr-stat-num warn">${s.wrong_count || 0}</div><div class="pr-stat-label">待消灭错题</div></div>
        </div>
        <div class="pr-quota-warn">💡 免费版每日 ${quotaLimit} 题；图形推理题的选项在题干图片<b>最后一张长图</b>中从上往下依次对应 A / B / C / D / E。</div>
        ${quotaUsed >= quotaLimit ? `
        <div class="pr-upgrade">
            <span style="font-size:1.3rem;">⚡</span>
            <div style="flex:1"><b>今日额度已用完</b><br>升级 Pro 每日可刷 500 题，错题本与全部题库不受限制。</div>
            <button class="btn btn-primary btn-sm" id="pr-go-plan">升级 Pro</button>
        </div>` : ''}
        <div class="pr-cat-grid" id="pr-cats">
            ${state.categories.map(c => `
            <div class="pr-cat-card" data-cat="${esc(c.category)}">
                <div class="pr-cat-icon">${catIcons[c.category] || '📋'}</div>
                <div style="flex:1">
                    <div class="pr-cat-name">${esc(c.category)}</div>
                    <div class="pr-cat-meta">${c.total} 题可刷</div>
                </div>
                <button class="btn btn-primary btn-sm">开始</button>
            </div>`).join('') || '<div class="pr-loading">题库加载中…</div>'}
        </div>`;
    }

    function renderQuiz() {
        const q = state.questions[state.idx];
        if (!q) return `<div class="pr-loading">加载中…</div>`;
        const answered = state.answered;
        const no = state.offset + state.idx + 1;
        const batchProgress = Math.round(((state.offset + state.idx + 1) / state.categoryTotal) * 100);

        const optsHtml = q.image_based
            ? LETTERS.slice(0, 5).map(L => `
              <div class="pr-opt ${answered ? 'disabled' : ''} ${answered && answered.chosen === L ? 'selected' : ''} ${answered && L === q._correct ? 'correct' : ''} ${answered && answered.chosen === L && L !== q._correct ? 'wrong' : ''}" data-letter="${L}">
                  <span class="opt-letter">${L}</span>
                  <span>选项 ${L}（见长图第 ${LETTERS.indexOf(L) + 1} 行）</span>
              </div>`).join('')
            : (q.options || []).map(o => `
              <div class="pr-opt ${answered ? 'disabled' : ''} ${answered && answered.chosen === o.letter ? 'selected' : ''} ${answered && o.letter === q._correct ? 'correct' : ''} ${answered && answered.chosen === o.letter && o.letter !== q._correct ? 'wrong' : ''}" data-letter="${o.letter}">
                  <span class="opt-letter">${esc(o.letter)}</span>
                  <span>${esc(o.text || '(空选项)')}</span>
              </div>`).join('');

        const imgsHtml = (q.images || []).length && state.loadingImages
            ? `<div class="pr-loading">图片加载中…</div>`
            : `<div class="pr-img-box">${(q.images || []).map(u =>
                state.blobCache[u] ? `<img src="${state.blobCache[u]}" alt="题目配图">` : ''
            ).join('') || ''}</div>`;

        return `
        <div class="view-header" style="display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:1rem;">
            <div>
                <h1 style="margin:0;font-size:1.3rem;">${esc(state.category)}</h1>
                <p style="margin:.2rem 0 0;font-size:.82rem;color:var(--ink-soft);">第 ${no} / ${state.categoryTotal} 题</p>
            </div>
            <button class="btn btn-ghost btn-sm" id="pr-quit">← 退出刷题</button>
        </div>
        <div class="pr-progress"><div class="pr-progress-fill" style="width:${batchProgress}%"></div></div>
        <div class="pr-quiz-card">
            <div class="pr-q-head">
                <span class="pr-badge">${esc(q.category)}</span>
                <span class="pr-q-no">#${no}</span>
                ${q.image_based ? '<span class="pr-badge">图片题 · 选项按最后一张长图从上往下 A-E</span>' : ''}
            </div>
            <div class="pr-stem">${esc(q.stem)}</div>
            ${imgsHtml}
            <div id="pr-opts">${optsHtml}</div>
            <div class="pr-kbd-hint">快捷键：<kbd>1</kbd>-<kbd>5</kbd> 或 <kbd>A</kbd>-<kbd>E</kbd> 选择 · <kbd>Enter</kbd> 提交 / 下一题</div>
            ${answered ? `
            <div class="pr-result-line ${answered.correct ? 'ok' : 'no'}">
                ${answered.correct ? '✅ 回答正确' : `❌ 回答错误，正确答案是 ${esc(answered.answer)}`}
                ${answered.wrong_times > 1 ? `（本题已答错 ${answered.wrong_times} 次）` : ''}
            </div>
            ${answered.analysis ? `<div class="pr-analysis"><b>解析</b>
${esc(answered.analysis)}</div>` : ''}
            <div class="pr-actions">
                <button class="btn btn-ghost" id="pr-ask-ai">🤖 AI 讲题</button>
                <button class="btn btn-primary" id="pr-next">${state.hasMore || state.idx < state.questions.length - 1 ? '下一题 →' : '完成 ✨'}</button>
            </div>` : `
            <div class="pr-actions">
                <button class="btn btn-primary" id="pr-submit" ${state.submitting ? 'disabled' : ''}>${state.submitting ? '判分中…' : '提交答案'}</button>
            </div>`}
        </div>`;
    }

    function renderWrong() {
        return `
        <div class="view-header" style="display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:1rem;">
            <div>
                <h1 style="margin:0;font-size:1.3rem;">错题本</h1>
                <p style="margin:.2rem 0 0;font-size:.82rem;color:var(--ink-soft);">共 ${state.wrongTotal} 题 · 答对一次即移出</p>
            </div>
            <button class="btn btn-ghost btn-sm" id="pr-back">← 返回</button>
        </div>
        ${state.wrongList.map((q, i) => `
        <div class="pr-quiz-card" style="margin-bottom:1rem;">
            <div class="pr-q-head">
                <span class="pr-badge">${esc(q.category)}</span>
                <span class="pr-q-no">#${state.wrongOffset + i + 1}</span>
            </div>
            <div class="pr-stem">${esc(q.stem)}</div>
            ${(q.images || []).map(u => state.blobCache[u] ? `<div class="pr-img-box"><img src="${state.blobCache[u]}" alt="配图"></div>` : '').join('')}
            ${(q.options || []).map(o => `
            <div class="pr-opt ${o.letter === q.answer ? 'correct' : ''}" style="cursor:default">
                <span class="opt-letter">${esc(o.letter)}</span><span>${esc(o.text)}</span>
            </div>`).join('')}
            ${q.image_based ? `<div class="pr-analysis"><b>正确答案 ${esc(q.answer)}</b>（见长图第 ${LETTERS.indexOf(q.answer) + 1} 行）</div>` : ''}
            ${q.analysis ? `<div class="pr-analysis"><b>解析</b>
${esc(q.analysis)}</div>` : ''}
        </div>`).join('') || '<div class="pr-empty">🎉 错题本是空的，继续保持！</div>'}
        ${state.wrongList.length < state.wrongTotal ? `<div style="text-align:center;margin:1rem 0;"><button class="btn btn-ghost" id="pr-wrong-more" ${state.wrongLoading ? 'disabled' : ''}>${state.wrongLoading ? '加载中…' : '加载更多'}</button></div>` : ''}`;
    }

    function render() {
        if (!root) return;
        const body = root.querySelector('#pr-body');
        if (state.view === 'home') body.innerHTML = renderHome();
        else if (state.view === 'quiz') body.innerHTML = renderQuiz();
        else body.innerHTML = renderWrong();
    }

    // ============ 数据 ============

    async function loadHome() {
        try {
            const [cats, stats] = await Promise.all([
                API.get('/practice/categories'),
                API.get('/practice/stats'),
            ]);
            state.categories = cats.categories || [];
            state.stats = stats;
            render();
        } catch (e) { API.toast(e.message || '加载失败', 'error'); }
    }

    async function startQuiz(category) {
        state.view = 'quiz';
        state.category = category;
        state.questions = [];
        state.idx = 0;
        state.offset = 0;
        state.answered = null;
        state.loading = true;
        render();
        try {
            const data = await API.get(`/practice/questions?category=${encodeURIComponent(category)}&offset=0&limit=${PAGE_SIZE}`);
            state.categoryTotal = data.total;
            state.questions = data.questions || [];
            state.hasMore = data.has_more;
            state.loading = false;
            saveProgress(1);
            // 预取图片
            const batch = state.questions[0];
            if (batch && (batch.images || []).length) {
                state.loadingImages = true; render();
                await loadImageBlobs(batch);
                state.loadingImages = false;
            }
            render();
        } catch (e) {
            state.loading = false;
            API.toast(e.message || '拉题失败', 'error');
            state.view = 'home';
            render();
        }
    }

    async function submitAnswer() {
        const q = state.questions[state.idx];
        if (!q || state.answered) return;
        // 图片题与文本题统一通过选中态收集
        const sel = root.querySelector('.pr-opt.selected');
        if (!sel) { API.toast('请先选择一个选项', 'info'); return; }
        const chosen = sel.dataset.letter;
        state.submitting = true; render();
        try {
            const data = await API.post('/practice/answer', { question_id: q.id, chosen });
            q._correct = data.answer;
            state.answered = { chosen, correct: data.correct, answer: data.answer, analysis: data.analysis, wrong_times: data.wrong_times };
            state.submitting = false;
            if (data.correct) API.toast('回答正确', 'success');
            // 进度指向下一题，避免刷新后重复作答本题
            saveProgress(state.offset + state.idx + 2);
            // 刷新统计（低成本）
            API.get('/practice/stats').then(s => { state.stats = s; }).catch(() => {});
            render();
        } catch (e) {
            state.submitting = false;
            API.toast(e.message || '提交失败', 'error');
            if (e.code === 40310) { state.view = 'home'; await loadHome(); }
            else render();
        }
    }

    async function nextQuestion() {
        if (state.idx < state.questions.length - 1) {
            state.idx += 1;
            state.answered = null;
            saveProgress(state.offset + state.idx + 1);
            const q = state.questions[state.idx];
            if ((q.images || []).length && !q.images.every(u => state.blobCache[u])) {
                state.loadingImages = true; render();
                await loadImageBlobs(q);
                state.loadingImages = false;
            }
            render();
            // 批次用尽前预取下一批
            if (state.idx === state.questions.length - 1 && state.hasMore) prefetchNextBatch();
            return;
        }
        if (state.hasMore) {
            await prefetchNextBatch();
            if (state.questions.length > state.idx + 1) { state.idx += 1; state.answered = null; saveProgress(state.offset + state.idx + 1); render(); }
            return;
        }
        // 刷完
        clearProgress();
        API.toast('该分类已全部刷完，可进入错题本复盘', 'success');
        await loadHome();
        state.view = 'home';
        render();
    }

    async function prefetchNextBatch() {
        try {
            const nextOffset = state.offset + PAGE_SIZE;
            const data = await API.get(`/practice/questions?category=${encodeURIComponent(state.category)}&offset=${nextOffset}&limit=${PAGE_SIZE}`);
            state.offset = nextOffset;
            state.questions = state.questions.slice(state.idx + 1).concat(data.questions || []);
            state.idx = -1; // nextQuestion 中 +1 后从 0 开始
            state.hasMore = data.has_more;
            // 预取新批图片
            for (const q of (data.questions || [])) await loadImageBlobs(q);
        } catch (e) { /* 预取失败不打断 */ }
    }

    async function openWrongBook() {
        state.view = 'wrong';
        state.wrongList = [];
        state.wrongTotal = 0;
        state.wrongOffset = 0;
        state.wrongLoading = true;
        render();
        try {
            const data = await API.get('/practice/wrong?offset=0&limit=10');
            state.wrongList = data.questions || [];
            state.wrongTotal = data.total;
            state.wrongLoading = false;
            for (const q of state.wrongList) await loadImageBlobs(q);
            render();
        } catch (e) {
            state.wrongLoading = false;
            API.toast(e.message || '加载错题本失败', 'error');
            render();
        }
    }

    async function loadMoreWrong() {
        state.wrongLoading = true;
        const next = state.wrongOffset + 10;
        try {
            const data = await API.get(`/practice/wrong?offset=${next}&limit=10`);
            for (const q of (data.questions || [])) await loadImageBlobs(q);
            state.wrongList = state.wrongList.concat(data.questions || []);
            state.wrongTotal = data.total;
            state.wrongOffset = next;
        } catch (e) { API.toast(e.message || '加载失败', 'error'); }
        state.wrongLoading = false;
        render();
    }

    // ============ 事件 ============

    function onRootClick(e) {
        const catCard = e.target.closest('.pr-cat-card');
        if (catCard) { startQuiz(catCard.dataset.cat); return; }
        if (e.target.closest('#pr-wrong-btn')) { openWrongBook(); return; }
        if (e.target.closest('#pr-back') || e.target.closest('#pr-quit')) { clearProgress(); state.view = 'home'; loadHome(); return; }
        if (e.target.closest('#pr-wrong-more')) { loadMoreWrong(); return; }
        if (e.target.closest('#pr-ask-ai')) { askAI(); return; }
        if (e.target.closest('#pr-go-plan')) { global.OfferCabinRouter.navigate('/settings'); return; }

        const opt = e.target.closest('.pr-opt');
        if (opt && !state.answered) {
            root.querySelectorAll('.pr-opt').forEach(el => el.classList.remove('selected'));
            opt.classList.add('selected');
            return;
        }
        if (e.target.closest('#pr-submit')) { submitAnswer(); return; }
        if (e.target.closest('#pr-next')) { nextQuestion(); return; }
    }

    function onKeydown(e) {
        if (state.view !== 'quiz' || !root) return;
        const tag = (e.target && e.target.tagName) || '';
        if (tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT') return;
        const q = state.questions[state.idx];
        if (!q) return;
        const key = e.key;
        if (!state.answered && !state.submitting) {
            let letter = null;
            if (/^[1-5]$/.test(key)) letter = LETTERS[Number(key) - 1];
            else if (/^[a-eA-E]$/.test(key)) letter = key.toUpperCase();
            if (letter) {
                const opt = root.querySelector(`.pr-opt[data-letter="${letter}"]`);
                if (opt) {
                    e.preventDefault();
                    root.querySelectorAll('.pr-opt').forEach(el => el.classList.remove('selected'));
                    opt.classList.add('selected');
                }
                return;
            }
        }
        if (key === 'Enter') {
            e.preventDefault();
            if (state.answered) nextQuestion();
            else if (!state.submitting) submitAnswer();
        }
    }

    // ============ 挂载 / 清理 ============

    async function mount(container) {
        root = container;
        injectStyles();
        root.innerHTML = renderShell();
        root.addEventListener('click', onRootClick);
        document.addEventListener('keydown', onKeydown);
        await loadHome();
        // 恢复上次刷题进度（保存了未答完的位置时自动续刷）
        await resumeQuiz();
    }

    function cleanup() {
        document.removeEventListener('keydown', onKeydown);
        root = null;
    }

    global.OfferCabinViews = global.OfferCabinViews || {};
    global.OfferCabinViews.practice = { mount, cleanup, title: '刷题练习' };
})(window);
