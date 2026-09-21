/**
 * OfferCabin 前端统一时间工具
 * -----------------------------------------
 * 时区约定：后端统一以 UTC 存储并以带时区 ISO 输出；
 * 前端展示一律按【北京时间 (UTC+8)】渲染，不依赖浏览器时区，
 * 避免用户/服务器分布在非东八区时显示偏差。
 *
 * 对外提供两类能力：
 *  1. fromUTC(iso) → { DateUTC, getBJ* }：把后端 iso 按北京时间读取各字段
 *  2. toISO(bjDateParts) → ISO：把用户输入的北京时间部分值转成 ISO 字符串
 *  3. 便捷格式化：bjClock / bjDate / bjDateTime / bjRelative
 */
(function (global) {
    'use strict';

    // 北京时间偏移：+8 小时（分钟）
    var BJ_OFFSET = 8 * 60;

    /**
     * 把后端返回的带时区 ISO 字符串（UTC 时刻）换算为「北京时间的 Date 视图」。
     * 通过 Date.UTC 构造一个表示北京时间的 Date，使其 getHours() 等返回北京时间。
     * @returns {Date|null} 用北京时间字段填充的 Date；非法输入返回 null
     */
    function toBJDate(iso) {
        if (!iso) return null;
        var d = new Date(iso);
        if (isNaN(d.getTime())) return null;
        // d 已代表一个绝对时刻；取其本地(m地点无关的) getUTC 字段 + 8h 偏移
        var bj = new Date(d.getTime());
        bj.setUTCMinutes(bj.getUTCMinutes() + BJ_OFFSET);
        return bj;
    }

    /**
     * 当前时间的北京时间视图
     */
    function bjNow() {
        var d = new Date();
        var bj = new Date(d.getTime());
        bj.setUTCMinutes(bj.getUTCMinutes() + BJ_OFFSET);
        return bj;
    }

    function pad(n) { return ('0' + n).slice(-2); }

    /** 时钟 HH:mm（北京时间） */
    function bjClock(iso) {
        var b = toBJDate(iso);
        if (!b) return '';
        return pad(b.getUTCHours()) + ':' + pad(b.getUTCMinutes());
    }

    /** 日期 M月D日 周X（北京时间） */
    function bjDayLabel(iso) {
        var b = toBJDate(iso);
        if (!b) return '';
        return (b.getUTCMonth() + 1) + '月' + b.getUTCDate() + '日 · 周' + '日一二三四五六'[b.getUTCDay()];
    }

    /** 完整 YYYY-MM-DD HH:mm（北京时间） */
    function bjDateTime(iso) {
        var b = toBJDate(iso);
        if (!b) return '';
        return b.getUTCFullYear() + '-' + pad(b.getUTCMonth() + 1) + '-' + pad(b.getUTCDate()) +
            ' ' + pad(b.getUTCHours()) + ':' + pad(b.getUTCMinutes());
    }

    /** 相对时间：X天前 / X小时前 / 今天（北京时间当前时间对比） */
    function bjRelative(iso) {
        var target = toBJDate(iso);
        if (!target) return '';
        var now = bjNow();
        var targetMS = target.getTime();
        // 由于两个 Date 都用同一偏移，比较毫秒差即真实时间差
        var diff = targetMS - now.getTime();
        var s = target.getTime() - (target.getTime() % 86400000);
        var d = now.getTime() - (now.getTime() % 86400000);
        if (s === d) return '今天';
        var days = Math.round(diff / 86400000);
        if (days > -30 && days < 0) return (-days) + '天前';
        if (days >= 0) return days === 0 ? '今天' : '还有' + days + '天';
        if (days > -365) return Math.round(-days / 30) + '个月前';
        return '很久以前';
    }

    /** 判断 iso 时刻是否为「北京时间」的今天 */
    function isBjToday(iso) {
        var b = toBJDate(iso);
        if (!b) return false;
        var n = bjNow();
        return b.getUTCFullYear() === n.getUTCFullYear() &&
            b.getUTCMonth() === n.getUTCMonth() &&
            b.getUTCDate() === n.getUTCDate();
    }

    /** 把北京时间字段转 ISO（供 datetime-local 用户输入），返回后端存储一致的 UTC ISO */
    function isoFromBJ(year, month, day, hour, minute, second) {
        // Date.UTC 会把输入当作 UTC，因此先转回"真实 UTC 时刻" = 北京时间 - 8h
        var bj = new Date(Date.UTC(year, (month - 1), day, hour, minute, second || 0));
        var real = new Date(bj.getTime() - BJ_OFFSET * 60000);
        return real.toISOString();
    }

    /**
     * datetime-local 输入的 value → ISO。value 格式 "YYYY-MM-DDTHH:mm"（浏览器按本地时区给出）。
     * 约定：视为北京时间，转成 UTC ISO。
     */
    function localInputToISO(localVal) {
        if (!localVal) return null;
        var m = /^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2})(?::(\d{2}))?$/.exec(localVal);
        if (!m) return null;
        return isoFromBJ(+m[1], +m[2], +m[3], +m[4], +m[5], m[6] ? +m[6] : 0);
    }

    /** 后端 iso → datetime-local value（北京时间展示） */
    function isoToLocalInput(iso) {
        var b = toBJDate(iso);
        if (!b) return '';
        return b.getUTCFullYear() + '-' + pad(b.getUTCMonth() + 1) + '-' + pad(b.getUTCDate()) +
            'T' + pad(b.getUTCHours()) + ':' + pad(b.getUTCMinutes());
    }

    global.OC_TIME = {
        BJ_OFFSET: BJ_OFFSET,
        toBJDate: toBJDate,
        bjNow: bjNow,
        bjClock: bjClock,
        bjDayLabel: bjDayLabel,
        bjDateTime: bjDateTime,
        bjRelative: bjRelative,
        isBjToday: isBjToday,
        isoFromBJ: isoFromBJ,
        localInputToISO: localInputToISO,
        isoToLocalInput: isoToLocalInput,
    };
})(window);