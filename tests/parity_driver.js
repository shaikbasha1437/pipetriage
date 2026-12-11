// Runs docs/pipetriage.js under node and prints the results as JSON
// (used by tests/test_demo.py to check the browser demo against the Python package).
const fs = require('fs');
const path = require('path');
const DOCS = path.join(__dirname, '..', 'docs');
const P = require(path.join(DOCS, 'pipetriage.js'));
const DATA = require(path.join(DOCS, 'data.js'));

function err(e) { return e instanceof P.InputError ? { error: e.message } : { error: 'UNEXPECTED ' + (e.stack || e) }; }

const job = JSON.parse(fs.readFileSync(process.argv[2], 'utf8'));
const out = { version: P.VERSION, sample: DATA.files, expected: DATA.expected, runs: [], helpers: {} };
for (const run of job.runs || []) {
  try {
    const bundle = P.parseBundleText(run.bundle);
    const state = P.start(bundle, Object.assign({}, run.options || {}, { review: 'interrupt' }), run.decisions === undefined ? null : run.decisions);
    const waiting = state.waiting.slice();
    const payload = state.payload || null;
    const report = P.finish(state, run.reviewer === undefined ? null : run.reviewer);
    out.runs.push({ waiting, payload, trace: state.trace, report, text: P.renderText(report),
      markdown: P.renderMarkdown(report), json: P.renderJson(report) });
  } catch (e) {
    out.runs.push(err(e));
  }
}
const h = job.helpers || {};
out.helpers.num = (h.num || []).map((x) => [P.fmtNum(x), P.fmtCount(x), P.fmtPct(x, false), P.fmtPct(x, true), P.fmt2(x)]);
out.helpers.dates = (h.dates || []).map((d) => P.isDate(d));
out.helpers.types = (h.types || []).map((p) => [P.typeInfo(p[0]), P.compareTypes(p[0], p[1])]);
out.helpers.logs = (h.logs || []).map((l) => P.classifyLog(l[0], l[1]));
process.stdout.write(JSON.stringify(out));
