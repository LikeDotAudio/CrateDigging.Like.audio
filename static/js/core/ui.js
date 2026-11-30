// core/ui.js: shared UI helpers (self-contained module).
// Exposes window.App.ui = { toast, pill, stateBlock, fmtTime, fmtNum, fmtBytes, escapeHtml, onAction }
// plus compatibility globals: showToast, showShelfToast, fmtTime, fmtNum, fmtBytes.
// Loaded before every other app script; depends on nothing.
(function () {
    'use strict';
    const App = window.App = window.App || {};

    function escapeHtml(str) {
        if (str === null || str === undefined || str === '') return '';
        return String(str)
            .replace(/&/g, '&amp;')
            .replace(/</g, '&lt;')
            .replace(/>/g, '&gt;')
            .replace(/"/g, '&quot;')
            .replace(/'/g, '&#039;');
    }

    // ---- Toast: stacked bottom-right above the docked player; errors stay until clicked ----
    let stack = null;
    function getStack() {
        if (stack && document.body.contains(stack)) return stack;
        stack = document.createElement('div');
        stack.id = 'uiToastStack';
        stack.className = 'ui-toast-stack';
        stack.setAttribute('aria-live', 'polite');
        stack.setAttribute('role', 'status');
        document.body.appendChild(stack);
        return stack;
    }
    const TOAST_TYPES = { info: 1, ok: 1, warn: 1, error: 1 };
    function toast(msg, opts) {
        opts = opts || {};
        let type = TOAST_TYPES[opts.type] ? opts.type : 'info';
        if (!document.body) { console.log('[toast]', msg); return null; }
        const el = document.createElement('div');
        el.className = 'ui-toast ui-toast-' + type;
        if (type === 'error') el.setAttribute('role', 'alert');
        el.textContent = String(msg == null ? '' : msg);
        el.title = type === 'error' ? 'Click to dismiss' : '';
        const remove = () => { el.classList.remove('show'); setTimeout(() => el.remove(), 200); };
        el.addEventListener('click', remove);
        const s = getStack();
        s.appendChild(el);
        while (s.children.length > 5) s.firstChild.remove();
        requestAnimationFrame(() => el.classList.add('show'));
        const ms = opts.ms !== undefined ? opts.ms : (type === 'error' ? 0 : 3500);
        if (ms > 0) setTimeout(remove, ms);
        return el;
    }

    // ---- StatusPill: one vocabulary ----
    // state: ok | running | idle | warn | error | off | local | drive | both
    const PILL_LABELS = { ok: 'OK', running: 'Running', idle: 'Idle', warn: 'Warning', error: 'Error', off: 'Off',
        local: 'Local', drive: 'Drive', both: 'Both' };
    const PILL_CLASS = {
        // location pills reuse the existing storage colours
        local: 'status-hdd', drive: 'status-gdrive', both: 'status-both', off: 'pill-off'
    };
    function pill(state, text) {
        const s = PILL_LABELS[state] ? state : 'idle';
        const cls = 'status-tag ui-pill ui-pill-' + s + (PILL_CLASS[s] ? ' ' + PILL_CLASS[s] : '');
        const label = text === undefined || text === null ? PILL_LABELS[s] : text;
        return `<span class="${cls}" data-state="${s}">${escapeHtml(label)}</span>`;
    }

    // ---- Formatters ----
    function fmtTime(sec) {
        sec = Number(sec);
        if (!isFinite(sec) || sec < 0) return '0:00';
        sec = Math.floor(sec);
        const h = Math.floor(sec / 3600), m = Math.floor((sec % 3600) / 60), s = sec % 60;
        const ss = String(s).padStart(2, '0');
        return h > 0 ? `${h}:${String(m).padStart(2, '0')}:${ss}` : `${m}:${ss}`;
    }
    function fmtNum(n) {
        const v = Number(n);
        if (n === null || n === undefined || n === '' || !isFinite(v)) return '–';
        return v.toLocaleString();
    }
    function fmtBytes(b) {
        let v = Number(b);
        if (!isFinite(v) || v < 0) return '–';
        const u = ['B', 'KB', 'MB', 'GB', 'TB'];
        let i = 0;
        while (v >= 1024 && i < u.length - 1) { v /= 1024; i++; }
        return (i === 0 ? v : v.toFixed(v >= 100 ? 0 : 1)) + ' ' + u[i];
    }

    // ---- StateBlock: empty / loading / error inside a table (colspan) or a plain div ----
    function stateBlock(kind, msg, colspan) {
        const k = { empty: 1, loading: 1, error: 1 }[kind] ? kind : 'empty';
        const def = { empty: 'Nothing to show.', loading: 'Loading…', error: 'Something went wrong.' }[k];
        const inner = `<div class="ui-state ui-state-${k}"${k === 'error' ? ' role="alert"' : ''}>${escapeHtml(msg || def)}</div>`;
        if (colspan) return `<tr class="ui-state-row"><td colspan="${Number(colspan) || 1}">${inner}</td></tr>`;
        return inner;
    }

    // ---- Delegated actions: onAction(container, {play: (el, data, ev) => ..., ...}) ----
    // Elements inside container with data-action="name" call handlers[name](el, el.dataset, event).
    function onAction(container, handlers, eventName) {
        const root = typeof container === 'string' ? document.querySelector(container) : container;
        if (!root) return null;
        const ev = eventName || 'click';
        const listener = (e) => {
            const el = e.target.closest('[data-action]');
            if (!el || !root.contains(el)) return;
            const fn = handlers[el.dataset.action];
            if (typeof fn !== 'function') return;
            fn(el, el.dataset, e);
        };
        root.addEventListener(ev, listener);
        return () => root.removeEventListener(ev, listener);
    }

    // ---- callAttrs: safe replacement for onclick="fn('${escapeHtml(x)}')" (F-03) ----
    // Returns attributes for data-action="call": the global function name is fixed by our code,
    // the arguments travel as escaped JSON in data-args (never parsed as JS).
    // '$this' in args becomes the clicked element, '$event' the event.
    // opts: {stop: true} stops propagation, {prevent: true} prevents default, {on: 'input'} for inputs.
    function callAttrs(fnName, args, opts) {
        opts = opts || {};
        let s = `data-action="${opts.on === 'input' ? 'call-input' : 'call'}" data-fn="${escapeHtml(fnName)}" data-args="${escapeHtml(JSON.stringify(args || []))}"`;
        if (opts.stop) s += ' data-stop="1"';
        if (opts.prevent) s += ' data-prevent="1"';
        return s;
    }
    function runCall(el, d, e) {
        if (d.prevent) e.preventDefault();
        if (d.stop) e.stopPropagation();
        const fn = window[d.fn];
        if (typeof fn !== 'function') { console.warn('[ui] no function', d.fn); return; }
        let args = [];
        try { args = JSON.parse(d.args || '[]'); } catch (err) { console.warn('[ui] bad data-args', err); return; }
        args = args.map(a => a === '$this' ? el : (a === '$event' ? e : a));
        return fn.apply(el, args);
    }
    function installCallDelegation() {
        onAction(document, { call: runCall });
        onAction(document, { 'call-input': runCall }, 'input');
    }

    App.ui = { toast, pill, stateBlock, fmtTime, fmtNum, fmtBytes, escapeHtml, onAction, callAttrs };
    installCallDelegation();
    window.callAttrs = callAttrs;

    // Compatibility globals
    window.toast = toast;
    window.showToast = (m, t) => toast(m, { type: t });
    window.showShelfToast = (m, t) => toast(m, { type: t });
    window.fmtTime = fmtTime;
    window.fmtNum = fmtNum;
    window.fmtBytes = fmtBytes;
})();
