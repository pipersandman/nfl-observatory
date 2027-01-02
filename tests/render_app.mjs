// Draws app.js's cards, pop-ups and charts in Node, without a browser, and prints their HTML and labels as JSON.
// Used by test_same_rates.py. Arguments: app.js, the data folder.
import fs from 'node:fs';
import path from 'node:path';
import vm from 'node:vm';

const [app, data] = process.argv.slice(2);
const els = {};
const element = () => {
    const own = { innerHTML: '', textContent: '', value: '', dataset: {}, style: { setProperty() {}, removeProperty() {} },
                  classList: { add() {}, remove() {}, toggle() {}, contains: () => false } };
    return new Proxy(own, { get: (t, k) => (k in t ? t[k] : k === 'querySelectorAll' ? () => [] : k === 'getContext' ? () => ({ canvas: {} }) : k === 'parentElement' ? { style: {}, clientWidth: 800 }
        : typeof k === 'string' && /^(query|closest|get|parent|next|first)/.test(k) ? () => null : () => undefined) });
};
const byId = id => (els[id] ??= element());
const store = { getItem: () => null, setItem() {}, removeItem() {} };
class Chart { constructor(ctx, config) { Object.assign(this, config); } destroy() {} update() {} }
Chart.defaults = { font: {}, plugins: {}, color: '' };
Chart.register = () => {};
const ctx = {
    track() {}, Chart, URL, URLSearchParams, localStorage: store, sessionStorage: store,
    console: { ...console, log() {} }, performance: { getEntriesByType: () => [], now: () => 0 },
    setTimeout: () => 0, clearTimeout() {}, setInterval: () => 0, requestAnimationFrame: () => 0,
    innerWidth: 1280, innerHeight: 900, addEventListener() {}, matchMedia: () => ({ matches: false, addEventListener() {} }),
    getComputedStyle: () => ({ getPropertyValue: () => '' }), navigator: {},
    location: { hash: '', pathname: '/', search: '', href: 'http://localhost/', origin: 'http://localhost' },
    history: { replaceState() {}, pushState() {} },
    document: { getElementById: byId, querySelector: () => null, querySelectorAll: () => [], addEventListener() {},
                createElement: element, body: element(), documentElement: element(), head: element(), title: '' },
    fetch: async u => {
        const f = path.join(data, u.replace(/^.*?data\//, '').split('?')[0]);
        return { ok: fs.existsSync(f), status: 404, json: async () => JSON.parse(fs.readFileSync(f, 'utf-8')) };
    }
};
ctx.window = ctx.globalThis = ctx;
vm.createContext(ctx);
vm.runInContext(fs.readFileSync(app, 'utf-8'), ctx, { filename: 'app.js' });

ctx.els = els;
const out = await vm.runInContext(`(async () => {
    const html = id => els[id]?.innerHTML ?? '';
    const tips = c => c ? c.data.datasets.flatMap((ds, datasetIndex) => ds.data.map((raw, dataIndex) => raw == null ? null
        : { set: datasetIndex, label: String(c.data.labels?.[dataIndex] ?? raw.name), bar: ds._valueLabel?.(raw, dataIndex) ?? null,
            tip: c.options.plugins.tooltip?.callbacks?.label?.({ datasetIndex, dataIndex, raw, dataset: ds, label: String(c.data.labels?.[dataIndex]), chart: c }) ?? null })).filter(Boolean) : [];
    await loadAllData();
    const out = { teamCards: {}, teams: {}, crews: {} };
    const keys = state.teamsIndex.baselines.map(b => b.key);
    for (const key of keys) {
        state.teamBaseline = key;
        out.teamCards[key] = state.teamsIndex.divisions.map(d => { state.selectedDivision = d.name; renderTeams(); return html('divisionTeams'); }).join('');
        for (const t of state.teamsIndex.divisions.flatMap(d => d.teams)) {
            state.showAllOpponents = true;
            await openTeamModal(t.abbr);
            (out.teams[t.abbr] ??= {})[key] = html('modalBody');
        }
    }
    state.showFormerCrews = true;
    renderRefereeCards();
    out.crewCards = html('refereeGrid');
    for (const r of state.referees) { await openRefereeModal(r.slug); out.crews[r.slug] = html('modalBody'); }
    out.crewStyles = Object.fromEntries(state.crewStyles.crews.map(c => { (state.crewStyleView ??= {})[c.slug] = 'career'; return [c.slug, crewStyleHtml(c.slug)]; }));
    renderSeasonTrendChart();
    out.seasonChart = tips(state.charts.season);
    out.crewChart = {};
    for (const scope of ['all', 'current']) { setCrewScope(scope); out.crewChart[scope] = tips(state.charts.bias); }
    out.rising = {};
    for (const c of state.typeTrends.comparisons) { state.typeTrendsCompare = c.key; renderTypeTrends(); out.rising[c.key] = html('typeTrends'); }
    out.quarterChart = {};
    for (const scope of ['current', 'all']) { setQuarterScope(scope); out.quarterChart[scope] = tips(state.charts.quarter); }
    const thisSeason = String(state.crewStyles.season);
    setStyleScope(thisSeason);
    out.styleMap = tips(state.charts.style);
    out.styleYears = {};
    for (const c of state.crewStyles.crews) { drawCrewTrajectory(c); out.styleYears[c.slug] = tips(state.charts.crewTraj).map(x => x.tip); }
    return JSON.stringify(out);
})()`, ctx);
process.stdout.write(out);
