/**
 * OfferCabin Markdown 渲染器 v2
 *
 * 对齐主流对话工具的渲染能力：
 *   - 代码块（含未闭合围栏兜底——流式输出不闪原始 ```）+ 轻量语法高亮 + 复制按钮
 *   - 标题 / 粗斜体 / 删除线 / 分隔线 / 引用块
 *   - 无序 / 有序（保留编号）/ 任务清单（checkbox）
 *   - 表格（单元格内渲染行内格式）
 *   - 链接 [text](url) + 裸 URL 自动识别（外链新开页，安全 rel）
 *   - 全程 HTML 转义，防注入
 */
(function (global) {
    'use strict';

    // ============ 轻量语法高亮 ============

    // 关键字集合（按语言微调，共用于常见语言）
    const KEYWORDS = {
        js: 'const let var function return if else for while class new this async await try catch finally throw import export from default extends super typeof instanceof null undefined true false switch case break continue do in of yield static get set delete void',
        python: 'def return if elif else for while class import from as pass break continue try except finally raise with lambda yield global nonlocal assert del in is not and or None True False async await match case self print len range',
        sql: 'select from where insert into values update set delete create table drop alter join left right inner outer on group by order having limit offset as and or not null primary key foreign references index distinct count sum avg min max',
        bash: 'if then else elif fi for while do done case esac function return exit echo cd ls export local read set shift trap',
        json: 'true false null',
        go: 'func package import return if else for range while switch case break continue type struct interface map chan go defer select var const nil true false',
    };
    // 语言别名归一
    const LANG_ALIAS = {
        javascript: 'js', js: 'js', jsx: 'js', typescript: 'js', ts: 'js', tsx: 'js',
        node: 'js', python: 'python', py: 'python', python3: 'python',
        sql: 'sql', mysql: 'sql', sqlite: 'sql', postgres: 'sql', postgresql: 'sql',
        bash: 'bash', sh: 'bash', shell: 'bash', zsh: 'bash', console: 'bash',
        json: 'json', go: 'go', golang: 'go',
    };

    /**
     * 对已转义（& < > 已处理）的代码做轻量高亮
     * 单次正则交替扫描：注释 → 字符串 → 关键字 → 数字，避免嵌套替换
     */
    function highlight(escaped, lang) {
        const norm = LANG_ALIAS[(lang || '').toLowerCase()] || '';
        const kw = KEYWORDS[norm];
        if (!kw) return escaped; // 无高亮方案的语言保持原样

        const kwRe = kw.split(' ').filter(Boolean).map(k => k.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')).join('|');
        // 注：输入已转义，引号仍是原字符；&xxx; 实体要避开
        const re = new RegExp(
            '(#[^\\n]*|//[^\\n]*|/\\*[\\s\\S]*?\\*/|--[^\\n]*)' +   // 1 注释
            '|("(?:[^"\\\\\\n]|\\\\.)*"|\'(?:[^\'\\\\\\n]|\\\\.)*\'|`(?:[^`\\\\]|\\\\.)*`)' + // 2 字符串
            '|\\b(' + kwRe + ')\\b' +                                // 3 关键字
            '|\\b(\\d+(?:\\.\\d+)?)\\b',                             // 4 数字
            'g'
        );
        return escaped.replace(re, function (m, comment, str, keyword, num) {
            if (comment) return '<span class="hl-c">' + comment + '</span>';
            if (str) return '<span class="hl-s">' + str + '</span>';
            if (keyword) return '<span class="hl-k">' + keyword + '</span>';
            if (num) return '<span class="hl-n">' + num + '</span>';
            return m;
        });
    }

    // ============ 行内格式 ============

    /**
     * 行内渲染：行内代码 → 链接 → 粗/斜/删除线
     * 注意：输入已在主流程中完成 HTML 转义，这里不再重复转义
     * 供段落、标题、表格单元格、列表项、引用块复用
     */
    function inline(raw) {
        let s = String(raw);

        // 行内代码优先保护
        const codes = [];
        s = s.replace(/`([^`]+)`/g, function (_, c) {
            codes.push('<code class="md-code-inline">' + c + '</code>');
            return '\u0000IC' + (codes.length - 1) + '\u0000';
        });

        // 链接 [text](url) —— 拒绝 javascript: 伪协议，href 内引号转义防属性逃逸
        s = s.replace(/\[([^\]]+)\]\(([^)\s]+)(?:\s+"[^"]*")?\)/g, function (_, text, url) {
            const u = url.trim();
            if (/^\s*(javascript|data|vbscript):/i.test(u)) return text;
            return '<a class="md-link" href="' + u.replace(/"/g, '%22') + '" target="_blank" rel="noopener noreferrer">' + text + '</a>';
        });
        // 裸 URL 自动识别（避免误伤已渲染的 href="..."）
        s = s.replace(/(^|[\s(（])(https?:\/\/[^\s<>"'）)]+)/g, function (_, pre, url) {
            return pre + '<a class="md-link" href="' + url + '" target="_blank" rel="noopener noreferrer">' + url + '</a>';
        });

        // 粗体 / 斜体（前后不贴空格，避免误伤 "2 * 3 * 4"）/ 删除线
        s = s.replace(/\*\*([^*]+)\*\*/g, '<strong>$1</strong>');
        s = s.replace(/\*([^\s*][^*\n]*[^\s*]|[^\s*])\*/g, '<em>$1</em>');
        s = s.replace(/~~([^~]+)~~/g, '<del>$1</del>');

        // 还原行内代码
        s = s.replace(/\u0000IC(\d+)\u0000/g, function (_, i) { return codes[+i]; });
        return s;
    }

    // ============ 代码块渲染 ============

    function codeBlockHTML(lang, rawCode) {
        const escaped = String(rawCode).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
        const langLabel = lang ? '<span class="md-code-lang">' + lang + '</span>' : '';
        const code = highlight(escaped, lang);
        return '<div class="md-code-block"><div class="md-code-head">' + langLabel +
            '<button class="md-copy-btn" type="button" data-code="' +
            escaped.replace(/"/g, '&quot;') + '">复制</button></div>' +
            '<pre><code>' + code + '</code></pre></div>';
    }

    // ============ 主渲染流程 ============

    function render(text) {
        if (text === null || text === undefined || text === '') return '';
        let md = String(text);

        // 1. 提取代码块（未闭合围栏兜底：流式中段不闪原始 ``` 标记）
        const codeBlocks = [];
        md = md.replace(/```([\w+#-]*)[^\S\n]*\n?([\s\S]*?)(?:```|$)/g, function (_, lang, code) {
            const idx = codeBlocks.length;
            codeBlocks.push({ lang: lang || '', code: code.replace(/\n$/, '') });
            return '\u0000CODE' + idx + '\u0000';
        });

        // 2. 全局转义（代码块已隔离）
        md = md.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');

        // 3. 表格（先于列表，避免 | 被误处理；单元格内做行内渲染）
        md = md.replace(/^\|(.+)\|[ \t]*\n\|[\s:|-]+\|[ \t]*\n((?:\|.*\|[ \t]*\n?)*)/gm, function (_, header, body) {
            const heads = header.split('|').map(s => s.trim()).filter(Boolean);
            const rows = body.trim().split('\n').map(row =>
                row.split('|').map(s => s.trim()).filter(Boolean)
            );
            let html = '<div class="md-table-wrap"><table class="md-table"><thead><tr>';
            heads.forEach(h => { html += '<th>' + inline(h) + '</th>'; });
            html += '</tr></thead><tbody>';
            rows.forEach(row => {
                html += '<tr>';
                for (let i = 0; i < heads.length; i++) html += '<td>' + inline(row[i] || '') + '</td>';
                html += '</tr>';
            });
            html += '</tbody></table></div>';
            return html;
        });

        // 4. 引用块（连续 > 行合并；输出保持单行，避免被后续段落步骤二次加工）
        md = md.replace(/^(?:&gt;[ \t]?)(.+)(?:\n(?:&gt;[ \t]?)(.*))*/gm, function (block) {
            const inner = block.split('\n')
                .map(l => l.replace(/^&gt;[ \t]?/, '').trim())
                .filter(Boolean)
                .map(inline)
                .join('<br>');
            return '<blockquote class="md-quote">' + inner + '</blockquote>';
        });

        // 5. 标题
        md = md.replace(/^####\s+(.+)$/gm, '<h4 class="md-h4">$1</h4>');
        md = md.replace(/^###\s+(.+)$/gm, '<h3 class="md-h3">$1</h3>');
        md = md.replace(/^##\s+(.+)$/gm, '<h2 class="md-h2">$1</h2>');
        md = md.replace(/^#\s+(.+)$/gm, '<h1 class="md-h1">$1</h1>');

        // 6. 分隔线
        md = md.replace(/^ {0,3}(?:-{3,}|\*{3,})[ \t]*$/gm, '<hr class="md-hr">');

        // 7. 任务清单（- [ ] / - [x]）
        md = md.replace(/^(\s*)[-*]\s+\[([ xX])\]\s+(.+)$/gm, function (_, indent, mark, item) {
            const checked = mark.toLowerCase() === 'x';
            return indent + '<li class="md-task">' +
                '<input type="checkbox" class="md-task-box" disabled' + (checked ? ' checked' : '') + '>' +
                '<span>' + inline(item) + '</span></li>';
        });

        // 8. 无序列表（含任务清单项 <li class="md-task"> 一并包入 ul）
        md = md.replace(/^(\s*)[-*]\s+(.+)$/gm, '$1<li>$2</li>');
        md = md.replace(/(<li(?:\s[^>]*)?>[\s\S]*?<\/li>\n?)+/g, function (m) {
            return '<ul class="md-ul">' + m.replace(/\n/g, '') + '</ul>';
        });

        // 9. 有序列表 —— 保留原始编号（修复旧版重新从 1 计数的 bug）
        md = md.replace(/^(\s*)(\d+)[.)]\s+(.+)$/gm, function (_, indent, num, item) {
            return indent + '<li data-num="' + num + '">' + item + '</li>';
        });
        md = md.replace(/(<li data-num="[\s\S]*?<\/li>\n?)+/g, function (m) {
            const first = m.match(/data-num="(\d+)"/);
            const start = first ? parseInt(first[1], 10) || 1 : 1;
            return '<ol class="md-ol" start="' + start + '">' +
                m.replace(/\n/g, '').replace(/ data-num="\d+"/g, '') + '</ol>';
        });

        // 10. 段落 + 行内渲染（跳过已是块级标签/占位符的行）
        md = md.replace(/^(?!<[a-z/])(.+)$/gm, function (m) {
            if (m.trim() === '' || m.startsWith('\u0000CODE')) return m;
            return '<p class="md-p">' + inline(m) + '</p>';
        });

        // 11. 还原代码块（含语法高亮与复制按钮）
        md = md.replace(/\u0000CODE(\d+)\u0000/g, function (_, idx) {
            const block = codeBlocks[parseInt(idx, 10)];
            return codeBlockHTML(block.lang, block.code);
        });

        return md;
    }

    global.OfferCabinMarkdown = { render };
})(window);
