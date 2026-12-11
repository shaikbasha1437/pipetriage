/* The interactive page around docs/pipetriage.js. */
(function () {
  'use strict';
  var P = window.PipeTriage, SAMPLE = window.PIPETRIAGE_SAMPLE;
  var $ = function (id) { return document.getElementById(id); };
  var state = null, report = null, fmt = 'text', usingSample = true, selected = null;

  function el(tag, attrs, kids) {
    var e = document.createElement(tag);
    Object.keys(attrs || {}).forEach(function (k) {
      if (k === 'text') e.textContent = attrs[k];
      else if (k === 'cls') e.className = attrs[k];
      else if (k.slice(0, 2) === 'on') e.addEventListener(k.slice(2), attrs[k]);
      else e.setAttribute(k, attrs[k]);
    });
    (kids || []).forEach(function (c) { if (c !== null && c !== undefined) e.appendChild(typeof c === 'string' ? document.createTextNode(c) : c); });
    return e;
  }
  function svg(tag, attrs) {
    var e = document.createElementNS('http://www.w3.org/2000/svg', tag);
    Object.keys(attrs || {}).forEach(function (k) { e.setAttribute(k, attrs[k]); });
    return e;
  }
  function clear(node) { while (node.firstChild) node.removeChild(node.firstChild); return node; }
  function show(id, on) { $(id).hidden = !on; }

  function loadSample() {
    $('editor').value = SAMPLE.files['incident.json'];
    usingSample = true;
    run();
  }

  function options() {
    return { approve_risk: $('approve-risk').value, wide_blast: Number($('wide-blast').value), review: 'interrupt' };
  }

  function run() {
    $('error').hidden = true;
    usingSample = $('editor').value === SAMPLE.files['incident.json'];
    try {
      var bundle = P.parseBundleText($('editor').value);
      state = P.start(bundle, options(), null);
    } catch (e) {
      $('error').textContent = (e instanceof P.InputError ? 'Input problem: ' : 'Error: ') + e.message;
      $('error').hidden = false;
      ['summary-card', 'dag-card', 'review-card', 'plan-card', 'report-card'].forEach(function (id) { show(id, false); });
      drawTrace(null);
      return;
    }
    report = state.paused ? null : state.report;
    drawTrace(state);
    drawSummary();
    drawDag();
    if (state.paused) { drawReview(); show('plan-card', false); show('report-card', false); }
    else { show('review-card', false); drawPlan(); }
  }

  function drawTrace(st) {
    var ol = clear($('trace'));
    P.NODES.forEach(function (name, i) {
      var cls = '';
      if (st) {
        if (st.trace.indexOf(name) >= 0) cls = 'done';
        else if (st.paused && name === 'human_review') cls = 'paused';
        else if (!st.paused) cls = 'skipped';
      }
      ol.appendChild(el('li', { cls: cls, title: cls || 'not run yet' }, [el('span', { cls: 'n', text: String(i + 1) }), name + (cls === 'paused' ? ' (waiting)' : '')]));
    });
  }

  function current() {
    // Before the review the state holds everything except the plan; after it, use the report.
    return report || { summary: null, nodes: state.nodes || [], anomalies: state.anomalies || [], root_causes: [] };
  }

  function stat(n, label) { return el('div', { cls: 'stat' }, [el('b', { text: String(n) }), el('span', { text: label })]); }

  function drawSummary() {
    show('summary-card', true);
    var nodes = state.nodes || [], anomalies = state.anomalies || [], roots = state.roots || [];
    var count = function (role) { return nodes.filter(function (n) { return n.role === role; }).length; };
    var pending = state.paused ? state.waiting.length : report.summary.pending;
    clear($('stats'));
    [[state.lineage.order.length, 'tables and tasks'], [state.lineage.edges, 'lineage edges'], [anomalies.length, 'anomalies'],
      [roots.length, 'root causes'], [count('victim'), 'downstream victims'], [nodes.length ? count('healthy') : state.lineage.order.length, 'healthy'],
      [(state.actions || []).length, 'actions'], [pending, 'waiting for approval']].forEach(function (s) { $('stats').appendChild(stat(s[0], s[1])); });
    var by = {};
    anomalies.forEach(function (a) { by[a.kind] = (by[a.kind] || 0) + 1; });
    var max = Math.max.apply(null, [1].concat(P.KINDS.map(function (k) { return by[k] || 0; })));
    clear($('kinds'));
    P.KINDS.forEach(function (k) {
      var n = by[k] || 0;
      var fill = el('div', { cls: 'fill' }); fill.style.width = (100 * n / max) + '%';
      $('kinds').appendChild(el('div', { cls: 'bar' }, [el('span', { text: k }), el('div', { cls: 'track' }, [fill]), el('b', { text: String(n) })]));
    });
    clear($('roots'));
    if (!roots.length) { $('roots').appendChild(el('p', { cls: 'muted', text: 'No anomalies: the graph went straight from detect_anomalies to report.' })); return; }
    roots.forEach(function (r, i) {
      var d = state.diagnoses[i], node = state.lineage.nodes[r.node];
      $('roots').appendChild(el('div', { cls: 'rc' }, [
        el('div', { cls: 'head' }, [r.node, el('span', { cls: 'cat', text: d.category }), el('span', { cls: 'muted small', text: ' tier ' + node.tier + ' · ' + node.owner + ' · confidence ' + P.fmt2(d.confidence) })]),
        el('p', { text: d.summary }),
        el('p', { cls: 'muted', text: 'Fix: ' + d.suggestion }),
        el('p', { cls: 'muted small', text: 'Blast radius: ' + r.blast_radius + ' downstream; failing or degraded now: ' + (r.impacted.join(', ') || 'none') })
      ]));
    });
  }

  function drawDag() {
    show('dag-card', true);
    var nodes = state.nodes || P.trace(state.lineage, []).nodes;
    var byLevel = {}, pos = {}, maxRows = 0, levels = 0;
    nodes.forEach(function (n) { (byLevel[n.level] = byLevel[n.level] || []).push(n); levels = Math.max(levels, n.level + 1); });
    var colW = 215, rowH = 40, boxW = 186, boxH = 28, pad = 14;
    Object.keys(byLevel).forEach(function (l) {
      byLevel[l].forEach(function (n, i) { pos[n.id] = { x: pad + l * colW, y: pad + i * rowH }; });
      maxRows = Math.max(maxRows, byLevel[l].length);
    });
    var g = clear($('dag'));
    g.setAttribute('width', pad * 2 + (levels - 1) * colW + boxW);
    g.setAttribute('height', pad * 2 + (maxRows - 1) * rowH + boxH);
    var edges = [];
    nodes.forEach(function (n) {
      n.parents.forEach(function (p) {
        var a = pos[p], b = pos[n.id], x1 = a.x + boxW, y1 = a.y + boxH / 2, x2 = b.x, y2 = b.y + boxH / 2, mx = (x1 + x2) / 2;
        var path = svg('path', { d: 'M' + x1 + ',' + y1 + ' C' + mx + ',' + y1 + ' ' + mx + ',' + y2 + ' ' + x2 + ',' + y2, 'class': 'edge' });
        path.dataset.from = p; path.dataset.to = n.id;
        edges.push(path); g.appendChild(path);
      });
    });
    var groups = {};
    nodes.forEach(function (n) {
      var p = pos[n.id], grp = svg('g', { 'class': 'node ' + n.role, transform: 'translate(' + p.x + ',' + p.y + ')', tabindex: '0' });
      grp.appendChild(svg('rect', { width: boxW, height: boxH, rx: 7 }));
      var label = n.id.length > 24 ? n.id.slice(0, 23) + '…' : n.id;
      var t = svg('text', { x: 8, y: 18 }); t.textContent = label; grp.appendChild(t);
      var tier = svg('text', { x: boxW - 22, y: 18, 'class': 'tier' }); tier.textContent = 'T' + n.tier; grp.appendChild(tier);
      var title = svg('title', {}); title.textContent = n.id + ' (' + n.role.replace('_', ' ') + ', status ' + n.status + ')'; grp.appendChild(title);
      grp.addEventListener('mouseenter', function () { highlight(n, nodes, groups, edges); });
      grp.addEventListener('mouseleave', function () { highlight(selected, nodes, groups, edges); });
      grp.addEventListener('click', function () { selected = n; highlight(n, nodes, groups, edges); detail(n); });
      grp.addEventListener('keydown', function (e) { if (e.key === 'Enter') { selected = n; highlight(n, nodes, groups, edges); detail(n); } });
      groups[n.id] = grp; g.appendChild(grp);
    });
    selected = null;
    clear($('node-detail')).textContent = 'Click a node to see its anomalies.';
  }

  function scopeOf(n, nodes) {
    if (!n) return null;
    var seen = {}; seen[n.id] = true;
    var byId = {}; nodes.forEach(function (x) { byId[x.id] = x; });
    var stack = [n.id];
    while (stack.length) { byId[stack.pop()].children.forEach(function (c) { if (!seen[c]) { seen[c] = true; stack.push(c); } }); }
    // and the roots that explain this node
    (n.caused_by || []).forEach(function (r) { seen[r] = true; });
    return seen;
  }
  function highlight(n, nodes, groups, edges) {
    var scope = scopeOf(n, nodes);
    Object.keys(groups).forEach(function (id) {
      groups[id].classList.toggle('dim', !!scope && !scope[id]);
      groups[id].classList.toggle('sel', !!n && n.id === id);
    });
    edges.forEach(function (e) { e.classList.toggle('hot', !!scope && scope[e.dataset.from] && scope[e.dataset.to] && n.role === 'root_cause'); });
  }
  function detail(n) {
    var box = clear($('node-detail'));
    var anomalies = (state.anomalies || []).filter(function (a) { return a.node === n.id; });
    box.appendChild(el('div', {}, [el('b', { text: n.id }), ' · task ' + n.task + ' · tier ' + n.tier + ' · owner ' + n.owner + ' · status ' + n.status + ' · ' + n.role.replace('_', ' ')]));
    if (n.caused_by.length) box.appendChild(el('div', { text: 'Explained by root cause(s): ' + n.caused_by.join(', ') }));
    if (!anomalies.length) { box.appendChild(el('div', { cls: 'muted', text: 'No anomalies.' })); return; }
    box.appendChild(el('ul', {}, anomalies.map(function (a) {
      var why = a.explained_by.length ? ' (explained by ' + a.explained_by.join(', ') + ')' : ' (nothing upstream explains it)';
      return el('li', {}, [el('code', { text: a.id + ' ' + a.kind }), ' ' + a.detail + why]);
    })));
  }

  function drawReview() {
    show('review-card', true);
    var box = clear($('pending'));
    state.payload.pending.forEach(function (p) {
      var name = 'd-' + p.action;
      var radio = function (value, label, checked) {
        var input = el('input', { type: 'radio', name: name, value: value });
        input.checked = !!checked;
        return el('label', {}, [input, ' ' + label]);
      };
      var kids = [radio('approve', 'approve', true), radio('reject', 'reject'), radio('skip', 'leave pending')];
      if (p.partitions) {
        kids.push(radio('modify', 'modify range:'));
        kids.push(el('input', { type: 'date', id: name + '-start', value: p.partitions.start, 'aria-label': p.action + ' start' }));
        kids.push(el('input', { type: 'date', id: name + '-end', value: p.partitions.end, 'aria-label': p.action + ' end' }));
      }
      box.appendChild(el('div', { cls: 'pa' }, [
        el('div', { cls: 'head' }, [p.action + ' ' + p.kind + ' · ' + p.target.join(', '), el('span', { cls: 'risk', text: p.risk + ' risk' })]),
        el('div', { text: p.summary }),
        el('div', { cls: 'why', text: 'Why it needs a person: ' + p.reasons.join('; ') }),
        p.scope.length ? el('div', { cls: 'scope', text: 'Scope: ' + p.scope.join(' → ') }) : null,
        el('div', { cls: 'choices' }, kids)
      ]));
    });
    $('use-sample-decisions').hidden = !usingSample;
  }
  function setAll(value) {
    state.payload.pending.forEach(function (p) {
      var r = document.querySelector('input[name="d-' + p.action + '"][value="' + value + '"]');
      if (r) r.checked = true;
    });
  }
  function collect() {
    var out = {};
    state.payload.pending.forEach(function (p) {
      var r = document.querySelector('input[name="d-' + p.action + '"]:checked');
      if (!r || r.value === 'skip') return;
      if (r.value === 'modify') out[p.action] = { decision: 'modify', start: $('d-' + p.action + '-start').value || null, end: $('d-' + p.action + '-end').value || null };
      else out[p.action] = r.value;
    });
    return out;
  }
  function resume(answer) {
    try { report = P.finish(state, answer); }
    catch (e) { $('error').textContent = 'Input problem: ' + e.message; $('error').hidden = false; $('input').scrollIntoView(); return; }
    $('error').hidden = true;
    show('review-card', false);
    drawTrace(state);
    drawSummary();
    drawPlan();
    $('plan-card').scrollIntoView({ behavior: 'smooth', block: 'start' });
  }

  function drawPlan() {
    show('plan-card', true);
    var a = clear($('actions'));
    if (!report.actions.length) a.appendChild(el('p', { cls: 'muted', text: 'Nothing to do: the run is healthy.' }));
    else {
      var rows = report.actions.map(function (x) {
        var st = x.status.replace('_', '-') + (x.decided_by && x.decided_by !== 'policy' ? ' (' + x.decided_by + ')' : '');
        var range = x.partitions ? ' ' + (x.partitions.start === x.partitions.end ? x.partitions.start : x.partitions.start + '..' + x.partitions.end) : '';
        return el('tr', {}, [el('td', { text: x.id }), el('td', {}, [el('code', { text: x.kind })]), el('td', { text: x.target.join(', ') + range }),
          el('td', { text: x.risk }), el('td', { cls: 'st-' + x.status, text: st }), el('td', { text: x.summary })]);
      });
      a.appendChild(el('table', {}, [el('thead', {}, [el('tr', {}, ['Id', 'Action', 'Target', 'Risk', 'Status', 'Summary'].map(function (h) { return el('th', { text: h }); }))]), el('tbody', {}, rows)]));
    }
    var w = clear($('waves'));
    if (!report.plan.rerun.length) w.appendChild(el('p', { cls: 'muted', text: 'No reruns are approved yet.' }));
    var byWave = {};
    report.plan.rerun.forEach(function (r) { (byWave[r.wave] = byWave[r.wave] || []).push(r); });
    Object.keys(byWave).forEach(function (k) {
      w.appendChild(el('div', { cls: 'wave' }, [el('b', { text: 'wave ' + k })].concat(byWave[k].map(function (r) {
        return el('span', { cls: 'chip' + (r.tier === 1 ? ' t1' : ''), title: 'tier ' + r.tier + ', root causes: ' + r.roots.join(', '),
          text: r.node + ' ' + (r.start === r.end ? r.start : r.start + '..' + r.end) });
      }))));
    });
    var h = clear($('held'));
    if (report.plan.held.length) {
      h.appendChild(el('h3', { text: 'Held back' }));
      h.appendChild(el('ul', {}, report.plan.held.map(function (x) { return el('li', { text: x.action + ' (' + x.root + '): ' + x.reason }); })));
    }
    drawAnswerKey();
    show('report-card', true);
    drawReport();
  }

  function drawAnswerKey() {
    var box = clear($('answer-key'));
    if (!usingSample) return;
    var found = {}, roles = {};
    report.root_causes.forEach(function (r) { found[r.node] = r.category; });
    report.nodes.forEach(function (n) { roles[n.id] = n.role; });
    var hits = SAMPLE.expected.filter(function (e) { return found[e.node] === e.category; }).length;
    var victims = SAMPLE.victims.filter(function (v) { return roles[v] === 'victim'; }).length;
    box.appendChild(el('h3', { text: 'Answer key for the sample' }));
    box.appendChild(el('p', {}, ['Planted root causes found with the right category: ', el('b', { cls: hits === SAMPLE.expected.length ? 'ok' : 'bad', text: hits + ' of ' + SAMPLE.expected.length }),
      '. Victims attributed downstream: ', el('b', { cls: victims === SAMPLE.victims.length ? 'ok' : 'bad', text: victims + ' of ' + SAMPLE.victims.length }), '.']));
    box.appendChild(el('ul', {}, SAMPLE.expected.map(function (e) {
      var ok = found[e.node] === e.category;
      return el('li', {}, [el('span', { cls: ok ? 'ok' : 'bad', text: ok ? '✓ ' : '✗ ' }), el('code', { text: e.node }), ' ' + e.category + ': ' + e.why]);
    })));
    box.appendChild(el('p', { cls: 'muted small', text: 'Decoys that must stay healthy: ' + SAMPLE.decoys.join(' ') }));
  }

  function drawReport() {
    var text = fmt === 'json' ? P.renderJson(report) : fmt === 'markdown' ? P.renderMarkdown(report) : P.renderText(report);
    $('report').textContent = text;
    Array.prototype.forEach.call(document.querySelectorAll('.tabs [data-fmt]'), function (b) { b.classList.toggle('on', b.dataset.fmt === fmt); });
  }

  $('ver').textContent = 'v' + P.VERSION;
  $('load-sample').addEventListener('click', loadSample);
  $('run').addEventListener('click', run);
  $('approve-risk').addEventListener('change', run);
  $('wide-blast').addEventListener('change', run);
  $('approve-all').addEventListener('click', function () { setAll('approve'); });
  $('reject-all').addEventListener('click', function () { setAll('reject'); });
  $('use-sample-decisions').addEventListener('click', function () { resume(JSON.parse(SAMPLE.files['decisions.json']).decisions); });
  $('resume').addEventListener('click', function () { resume(collect()); });
  Array.prototype.forEach.call(document.querySelectorAll('.tabs [data-fmt]'), function (b) {
    b.addEventListener('click', function () { fmt = b.dataset.fmt; drawReport(); });
  });
  $('copy').addEventListener('click', function () {
    if (navigator.clipboard) navigator.clipboard.writeText($('report').textContent);
  });
  loadSample();
})();
