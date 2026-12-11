/* pipetriage in the browser: a line-by-line port of the Python package (src/pipetriage).
   tests/test_demo.py runs it under node and checks it produces exactly what Python produces. */
(function (root) {
  'use strict';
  var VERSION = '0.1.0';

  function InputError(message) { this.name = 'InputError'; this.message = message; }
  InputError.prototype = Object.create(Error.prototype);
  InputError.prototype.constructor = InputError;

  // ---- util ------------------------------------------------------------------------------
  function isObj(v) { return v !== null && typeof v === 'object' && !Array.isArray(v); }
  function isNumber(v) { return typeof v === 'number' && isFinite(v); }
  function isWhole(v) { return isNumber(v) && Number.isInteger(v); }
  function given(v) { return v !== undefined && v !== null; }
  function truthy(v) {
    if (!given(v) || v === false || v === 0 || v === '') return false;
    if (Array.isArray(v)) return v.length > 0;
    if (isObj(v)) return Object.keys(v).length > 0;
    return true;
  }
  function get(o, k) { return given(o[k]) ? o[k] : null; }
  function r4(x) { return Math.floor(x * 10000 + 0.5) / 10000; }
  function pad(n, w) { var s = String(n); while (s.length < w) s = '0' + s; return s; }
  function fmtNum(x) {
    if (!given(x)) return 'n/a';
    if (Number.isInteger(x) && Math.abs(x) < 1e15) return String(x);
    return String(Math.floor(x * 100 + 0.5) / 100);
  }
  function fmtCount(x) {
    if (!given(x)) return 'n/a';
    if (!(Number.isInteger(x) && Math.abs(x) < 1e15)) return fmtNum(x);
    var digits = String(Math.abs(x)), groups = [];
    while (digits.length > 3) { groups.unshift(digits.slice(-3)); digits = digits.slice(0, -3); }
    groups.unshift(digits);
    return (x < 0 ? '-' : '') + groups.join(',');
  }
  function fmtPct(x, signed) {
    var t = Math.floor(Math.abs(x) * 1000 + 0.5), sign = '';
    if (t > 0 && x < 0) sign = '-'; else if (t > 0 && signed) sign = '+';
    return sign + Math.floor(t / 10) + '.' + (t % 10) + '%';
  }
  function fmt2(x) { var t = Math.floor(x * 100 + 0.5); return Math.floor(t / 100) + '.' + pad(t % 100, 2); }
  function plural(n, word) { return n + ' ' + word + (n === 1 ? '' : 's'); }
  function daysFromCivil(y, m, d) {
    y -= m <= 2 ? 1 : 0;
    var era = Math.floor(y / 400), yoe = y - era * 400;
    var doy = Math.floor((153 * (m + (m > 2 ? -3 : 9)) + 2) / 5) + d - 1;
    var doe = yoe * 365 + Math.floor(yoe / 4) - Math.floor(yoe / 100) + doy;
    return era * 146097 + doe - 719468;
  }
  function isDate(v) {
    if (typeof v !== 'string' || !/^[0-9]{4}-[0-9]{2}-[0-9]{2}$/.test(v)) return false;
    var y = +v.slice(0, 4), m = +v.slice(5, 7), d = +v.slice(8, 10);
    if (m < 1 || m > 12 || d < 1) return false;
    var nxt = daysFromCivil(y + (m === 12 ? 1 : 0), m === 12 ? 1 : m + 1, 1);
    return d <= nxt - daysFromCivil(y, m, 1);
  }
  function checkDate(v, what) { if (!isDate(v)) throw new InputError(what + ' must be a date like 2026-12-07'); return v; }
  function dayNumber(v) { return daysFromCivil(+v.slice(0, 4), +v.slice(5, 7), +v.slice(8, 10)); }
  function daysInclusive(a, b) { return dayNumber(b) - dayNumber(a) + 1; }
  function dateRange(a, b) { return a === b ? a : a + '..' + b; }
  function sortedStr(list) { return list.slice().sort(function (a, b) { return a < b ? -1 : a > b ? 1 : 0; }); }
  function copy(o) { return Object.assign({}, o); }

  // ---- bundle ----------------------------------------------------------------------------
  var STATUSES = {
    success: 'success', succeeded: 'success', ok: 'success', passed: 'success',
    failed: 'failed', failure: 'failed', error: 'failed',
    timeout: 'timeout', timed_out: 'timeout', timedout: 'timeout',
    upstream_failed: 'upstream_failed', upstream_skipped: 'upstream_failed', skipped: 'upstream_failed',
    running: 'running', queued: 'running'
  };

  function parseBundleText(text) {
    try { return JSON.parse(text); } catch (e) { throw new InputError('not valid JSON: ' + e.message); }
  }
  function isStr(v) { return typeof v === 'string' && v.trim() !== ''; }
  function nonneg(v, what) {
    if (!given(v)) return null;
    if (!isNumber(v) || v < 0) throw new InputError(what + ' must be a non-negative number');
    return v;
  }
  function rates(v, what) {
    if (!given(v)) return {};
    if (!isObj(v)) throw new InputError(what + ' must be an object of column: rate');
    var out = {};
    Object.keys(v).forEach(function (col) {
      var r = v[col];
      if (!isNumber(r) || !(r >= 0 && r <= 1)) throw new InputError(what + '.' + col + ' must be a number from 0 to 1');
      out[col] = r;
    });
    return out;
  }
  function schema(v, what) {
    if (!given(v)) return null;
    if (!isObj(v)) throw new InputError(what + ' must be an object of column: type');
    var out = {};
    Object.keys(v).forEach(function (col) {
      if (!isStr(v[col])) throw new InputError(what + '.' + col + ' must be a type string');
      out[col] = v[col];
    });
    return out;
  }
  function edge(raw, i) {
    var a = null, b = null;
    if (isObj(raw)) { a = raw.from; b = raw.to; }
    else if (Array.isArray(raw) && raw.length === 2) { a = raw[0]; b = raw[1]; }
    else if (typeof raw === 'string' && raw.indexOf('->') >= 0) {
      var at = raw.indexOf('->'); a = raw.slice(0, at).trim(); b = raw.slice(at + 2).trim();
    }
    if (!isStr(a) || !isStr(b)) throw new InputError('edges[' + i + '] must be {"from": ..., "to": ...}, [from, to] or "from -> to"');
    return [a.trim(), b.trim()];
  }
  function topoOrder(ids, parents) {
    var remaining = {}, children = {};
    ids.forEach(function (n) { remaining[n] = parents[n].length; children[n] = []; });
    ids.forEach(function (n) { parents[n].forEach(function (p) { children[p].push(n); }); });
    var ready = sortedStr(ids.filter(function (n) { return remaining[n] === 0; })), order = [];
    while (ready.length) {
      var n = ready.shift();
      order.push(n);
      children[n].forEach(function (c) { remaining[c] -= 1; if (remaining[c] === 0) ready.push(c); });
      ready = sortedStr(ready);
    }
    if (order.length !== ids.length) {
      var stuck = sortedStr(ids.filter(function (n) { return remaining[n] > 0; }));
      throw new InputError('the lineage has a cycle through: ' + stuck.join(', '));
    }
    return order;
  }

  function normalizeBundle(bundle) {
    if (!isObj(bundle)) throw new InputError('the bundle must be a JSON object');
    var warnings = [];
    var inc = truthy(bundle.incident) ? bundle.incident : {};
    if (!isObj(inc)) throw new InputError('incident must be an object');
    var incident = {
      id: String(truthy(inc.id) ? inc.id : 'incident'),
      title: String(truthy(inc.title) ? inc.title : 'untitled incident'),
      run_date: checkDate(inc.run_date, 'incident.run_date')
    };
    var rawNodes = bundle.nodes;
    if (!Array.isArray(rawNodes) || !rawNodes.length) throw new InputError('the bundle needs a non-empty "nodes" list');
    var nodes = {}, ids = [];
    rawNodes.forEach(function (raw, i) {
      if (!isObj(raw) || !isStr(raw.id)) throw new InputError('nodes[' + i + '] needs an "id" string');
      var nid = raw.id.trim();
      if (Object.prototype.hasOwnProperty.call(nodes, nid)) throw new InputError('duplicate node id "' + nid + '"');
      var tier = raw.tier === undefined ? 3 : raw.tier;
      if (!isWhole(tier) || [1, 2, 3].indexOf(tier) < 0) throw new InputError('node "' + nid + '": tier must be 1, 2 or 3');
      nodes[nid] = {
        id: nid, task: isStr(raw.task) ? raw.task.trim() : nid, kind: isStr(raw.kind) ? raw.kind.trim() : '',
        owner: isStr(raw.owner) ? raw.owner.trim() : 'unowned', tier: tier,
        sla_hours: nonneg(raw.sla_hours, 'node "' + nid + '": sla_hours'),
        parents: [], children: [], run: null, metrics: null
      };
      ids.push(nid);
    });
    var rawEdges = truthy(bundle.edges) ? bundle.edges : [];
    if (!Array.isArray(rawEdges)) throw new InputError('edges must be a list');
    rawEdges.forEach(function (raw, i) {
      var e = edge(raw, i), a = e[0], b = e[1];
      [a, b].forEach(function (x) {
        if (!Object.prototype.hasOwnProperty.call(nodes, x)) throw new InputError('edge ' + a + ' -> ' + b + ' names an unknown node "' + x + '"');
      });
      if (nodes[b].parents.indexOf(a) < 0) { nodes[b].parents.push(a); nodes[a].children.push(b); }
    });
    var par = {};
    ids.forEach(function (n) { par[n] = nodes[n].parents; });
    var order = topoOrder(ids, par), pos = {};
    order.forEach(function (n, i) { pos[n] = i; });
    var byPos = function (a, b) { return pos[a] - pos[b]; };
    order.forEach(function (n) {
      var node = nodes[n];
      node.parents.sort(byPos); node.children.sort(byPos);
      var lvl = -1;
      node.parents.forEach(function (p) { if (nodes[p].level > lvl) lvl = nodes[p].level; });
      node.level = 1 + lvl;
      if (!node.kind) node.kind = node.parents.length ? 'model' : 'source';
    });

    var runs = truthy(bundle.runs) ? bundle.runs : [];
    if (!Array.isArray(runs)) throw new InputError('runs must be a list');
    var counts = {};
    runs.forEach(function (raw, i) {
      if (!isObj(raw) || !isStr(raw.node)) throw new InputError('runs[' + i + '] needs a "node" string');
      var nid = raw.node.trim();
      if (!Object.prototype.hasOwnProperty.call(nodes, nid)) { warnings.push('runs[' + i + ']: unknown node "' + nid + '" ignored'); return; }
      var status = typeof raw.status === 'string' ? raw.status : '';
      var key = status.trim().toLowerCase().split('-').join('_').split(' ').join('_');
      if (!Object.prototype.hasOwnProperty.call(STATUSES, key)) {
        throw new InputError('runs[' + i + ']: unknown status "' + status + '"; use success, failed, timeout, upstream_failed, skipped or running');
      }
      var attempts = get(raw, 'attempts');
      if (attempts !== null && (!isWhole(attempts) || attempts < 1)) throw new InputError('runs[' + i + '].attempts must be a whole number of at least 1');
      var log = truthy(raw.log) ? raw.log : '';
      if (Array.isArray(log)) log = log.map(function (x) { return typeof x === 'string' ? x : JSON.stringify(x); }).join('\n');
      else if (typeof log !== 'string') log = JSON.stringify(log);
      counts[nid] = (counts[nid] || 0) + 1;
      nodes[nid].run = {
        status: STATUSES[key],
        attempts: Math.max(attempts !== null ? attempts : 1, counts[nid]),
        duration_min: nonneg(raw.duration_min, 'runs[' + i + '].duration_min'),
        timeout_min: nonneg(raw.timeout_min, 'runs[' + i + '].timeout_min'),
        log: log
      };
    });

    var metrics = truthy(bundle.metrics) ? bundle.metrics : [];
    if (!Array.isArray(metrics)) throw new InputError('metrics must be a list');
    metrics.forEach(function (raw, i) {
      if (!isObj(raw) || !isStr(raw.node)) throw new InputError('metrics[' + i + '] needs a "node" string');
      var nid = raw.node.trim();
      if (!Object.prototype.hasOwnProperty.call(nodes, nid)) { warnings.push('metrics[' + i + ']: unknown node "' + nid + '" ignored'); return; }
      var w = 'metrics[' + i + ']';
      var since = get(raw, 'bad_since');
      if (since !== null) {
        checkDate(since, w + '.bad_since');
        if (since > incident.run_date) throw new InputError(w + '.bad_since is after the incident run date');
      }
      nodes[nid].metrics = {
        rows: nonneg(raw.rows, w + '.rows'),
        baseline_rows: nonneg(raw.baseline_rows, w + '.baseline_rows'),
        freshness_hours: nonneg(raw.freshness_hours, w + '.freshness_hours'),
        null_rates: rates(raw.null_rates, w + '.null_rates'),
        baseline_null_rates: rates(raw.baseline_null_rates, w + '.baseline_null_rates'),
        schema: schema(raw.schema, w + '.schema'),
        baseline_schema: schema(raw.baseline_schema, w + '.baseline_schema'),
        bad_since: since
      };
    });
    var out = {}, edges = 0;
    order.forEach(function (n) { out[n] = nodes[n]; edges += nodes[n].parents.length; });
    return { incident: incident, order: order, nodes: out, edges: edges, warnings: warnings };
  }

  function descendants(lineage, nid) {
    var nodes = lineage.nodes, seen = {}, stack = nodes[nid].children.slice();
    while (stack.length) {
      var n = stack.pop();
      if (!seen[n]) { seen[n] = true; stack = stack.concat(nodes[n].children); }
    }
    return lineage.order.filter(function (n) { return seen[n]; });
  }

  // ---- detect ----------------------------------------------------------------------------
  var KINDS = ['task_failure', 'upstream_failed', 'schema_drift', 'freshness_breach', 'volume_drop', 'volume_spike', 'null_spike'];
  var CAUSES = [
    ['oom', 'out ?of ?memory|outofmemoryerror|\\boom\\b|exit code 137|container killed|memory limit'],
    ['connection', 'connection (?:refused|reset|timed out)|could not connect|name resolution|unreachable'],
    ['timeout', 'timed? ?out\\b|timeout|deadline exceeded|execution time limit'],
    ['permission', 'permission denied|access ?denied|not authorized|insufficient privileges|forbidden'],
    ['missing_column', 'invalid identifier|column \\S+ (?:does not exist|not found)|cannot resolve|no such column|unknown column'],
    ['syntax', 'syntax error|parse ?exception|sql compilation error|unexpected token'],
    ['data_quality', 'assertion failed|test failed|constraint violat|duplicate key|not[_ ]null']
  ];
  var TIER_SEVERITY = { 1: 'high', 2: 'medium', 3: 'low' };
  var INT_SIZES = { tinyint: 1, smallint: 2, int: 4, integer: 4, bigint: 8, long: 8 };
  var FLOAT_SIZES = { float: 4, real: 4, float32: 4, double: 8, 'double precision': 8, float64: 8 };
  var STRING_TYPES = ['varchar', 'char', 'string', 'text', 'nvarchar'];
  var TIME_SIZES = { date: 1, timestamp: 2, datetime: 2, timestamp_ntz: 2, timestamp_tz: 2, timestamptz: 2 };
  var SIZED = /^([a-z_ ]+?)\s*\(\s*([0-9]+)\s*(?:,\s*([0-9]+)\s*)?\)$/;
  function has(o, k) { return Object.prototype.hasOwnProperty.call(o, k); }

  function causePattern(cause) {
    for (var i = 0; i < CAUSES.length; i++) if (CAUSES[i][0] === cause) return CAUSES[i][1];
    return null;
  }
  function classifyLog(status, log) {
    if (status === 'timeout') return 'timeout';
    for (var i = 0; i < CAUSES.length; i++) if (new RegExp(CAUSES[i][1], 'i').test(log)) return CAUSES[i][0];
    return 'unknown';
  }
  function logExcerpt(cause, log) {
    var lines = log.split('\n').map(function (x) { return x.trim(); }).filter(Boolean);
    var pattern = causePattern(cause), pick = '';
    if (pattern) {
      var re = new RegExp(pattern, 'i');
      for (var i = 0; i < lines.length; i++) if (re.test(lines[i])) { pick = lines[i]; break; }
    }
    if (!pick && lines.length) pick = lines[0];
    return pick.length <= 160 ? pick : pick.slice(0, 157) + '...';
  }
  function typeInfo(raw) {
    var t = raw.trim().toLowerCase().split(/\s+/).filter(Boolean).join(' ');
    var m = SIZED.exec(t), base = t, size = -1, scale = 0;
    if (m) { base = m[1].trim(); size = +m[2]; scale = m[3] ? +m[3] : 0; }
    if (has(INT_SIZES, base)) return ['int', INT_SIZES[base], 0];
    if (has(FLOAT_SIZES, base)) return ['float', FLOAT_SIZES[base], 0];
    if (base === 'decimal' || base === 'numeric' || base === 'number') return ['decimal', size < 0 ? 38 : size, scale];
    if (STRING_TYPES.indexOf(base) >= 0) return ['string', size < 0 ? 1 << 30 : size, 0];
    if (has(TIME_SIZES, base)) return ['time', TIME_SIZES[base], 0];
    if (base === 'bool' || base === 'boolean') return ['bool', 1, 0];
    return [t, 0, 0];
  }
  function sameType(a, b) { return a[0] === b[0] && a[1] === b[1] && a[2] === b[2]; }
  function compareTypes(oldT, newT) {
    var a = typeInfo(oldT), b = typeInfo(newT);
    if (sameType(a, b)) return null;
    if (a[0] !== b[0]) return 'changed';
    if (b[1] < a[1] || b[2] < a[2]) return 'narrowed';
    return 'widened';
  }
  function tokens(name) { return name.toLowerCase().split('_').filter(Boolean); }
  function shareToken(a, b) { var tb = tokens(b); return tokens(a).some(function (t) { return tb.indexOf(t) >= 0; }); }
  function schemaChanges(baseline, current) {
    var dropped = sortedStr(Object.keys(baseline).filter(function (c) { return !has(current, c); }));
    var added = sortedStr(Object.keys(current).filter(function (c) { return !has(baseline, c); }));
    var changes = [];
    dropped.forEach(function (col) {
      var match = null;
      for (var i = 0; i < added.length; i++) {
        if (sameType(typeInfo(current[added[i]]), typeInfo(baseline[col])) && shareToken(added[i], col)) { match = added[i]; break; }
      }
      if (match === null) changes.push({ change: 'dropped', column: col, from: baseline[col], to: null });
      else { added.splice(added.indexOf(match), 1); changes.push({ change: 'renamed', column: col, from: col, to: match }); }
    });
    sortedStr(Object.keys(baseline).filter(function (c) { return has(current, c); })).forEach(function (col) {
      var how = compareTypes(baseline[col], current[col]);
      if (how !== null) changes.push({ change: how, column: col, from: baseline[col], to: current[col] });
    });
    added.forEach(function (col) { changes.push({ change: 'added', column: col, from: null, to: current[col] }); });
    return changes;
  }
  var BREAKING = ['dropped', 'renamed', 'narrowed', 'changed'];
  function describeChange(c) {
    if (c.change === 'dropped') return 'dropped ' + c.column;
    if (c.change === 'renamed') return 'renamed ' + c.from + ' to ' + c.to;
    if (c.change === 'added') return 'added ' + c.column + ' ' + c.to;
    return c.change + ' ' + c.column + ' from ' + c.from + ' to ' + c.to;
  }

  function detect(lineage, options) {
    var anomalies = [], notes = [];
    function add(node, kind, severity, detail, evidence) {
      anomalies.push({ id: '', node: node.id, kind: kind, severity: severity, detail: detail, evidence: evidence, explained_by: [] });
    }
    lineage.order.forEach(function (nid) {
      var node = lineage.nodes[nid], sev = TIER_SEVERITY[node.tier], run = node.run, m = node.metrics;
      if (run !== null) {
        var st = run.status;
        if (st === 'failed' || st === 'timeout') {
          var cause = classifyLog(st, run.log), excerpt = logExcerpt(cause, run.log);
          var d = run.duration_min, t = run.timeout_min, tries = plural(run.attempts, 'attempt'), detail;
          if (cause === 'timeout' && d !== null && t !== null) {
            detail = node.task + ' timed out after ' + fmtNum(d) + ' min (limit ' + fmtNum(t) + ' min), ' + tries;
          } else {
            detail = node.task + ' failed (' + cause + ') after ' + tries;
            if (excerpt) detail += ': ' + excerpt;
          }
          add(node, 'task_failure', sev, detail, { status: st, cause: cause, attempts: run.attempts, duration_min: d, timeout_min: t, log_excerpt: excerpt });
        } else if (st === 'upstream_failed') {
          add(node, 'upstream_failed', sev, node.task + ' did not run: an upstream task failed', { status: st });
        } else if (st === 'success' && run.attempts > 1) {
          notes.push(nid + ': succeeded after ' + run.attempts + ' attempts');
        }
      }
      if (m === null) return;
      if (m.schema !== null && m.baseline_schema !== null) {
        var changes = schemaChanges(m.baseline_schema, m.schema);
        var breaking = changes.filter(function (c) { return BREAKING.indexOf(c.change) >= 0; });
        if (breaking.length) add(node, 'schema_drift', 'high', breaking.map(describeChange).join('; '), { changes: changes, breaking: true });
        else if (changes.length) notes.push(nid + ': schema ' + changes.map(describeChange).join('; ') + ' (not breaking)');
      }
      var h = m.freshness_hours, sla = node.sla_hours;
      if (h !== null && sla !== null && h > sla) {
        add(node, 'freshness_breach', sev, 'data is ' + fmtNum(h) + ' h old; the SLA is ' + fmtNum(sla) + ' h', { freshness_hours: h, sla_hours: sla });
      }
      var rows = m.rows, base = m.baseline_rows;
      if (rows !== null && base !== null && base > 0) {
        var change = rows / base - 1, kind = null;
        if (rows < base * (1 - options.row_drop)) kind = 'volume_drop';
        else if (rows > base * (1 + options.row_spike)) kind = 'volume_spike';
        if (kind) {
          add(node, kind, sev, fmtCount(rows) + ' rows vs a baseline of ' + fmtCount(base) + ' (' + fmtPct(change, true) + ')',
            { rows: rows, baseline_rows: base, change: r4(change) });
        }
      }
      var cols = [];
      sortedStr(Object.keys(m.null_rates)).forEach(function (col) {
        var rate = m.null_rates[col], was = has(m.baseline_null_rates, col) ? m.baseline_null_rates[col] : 0;
        if (r4(rate - was) >= options.null_delta) cols.push({ column: col, rate: rate, baseline: was, delta: r4(rate - was) });
      });
      if (cols.length) {
        add(node, 'null_spike', sev, cols.map(function (c) {
          return c.column + ' null rate ' + fmtPct(c.rate) + ' vs ' + fmtPct(c.baseline) + ' baseline';
        }).join('; '), { columns: cols });
      }
    });
    anomalies.forEach(function (a, i) { a.id = 'A' + pad(i + 1, 2); });
    return { anomalies: anomalies, notes: notes };
  }

  // ---- lineage ---------------------------------------------------------------------------
  var EXPLAINED_BY = {
    upstream_failed: ['task_failure', 'upstream_failed'],
    freshness_breach: ['task_failure', 'upstream_failed', 'freshness_breach'],
    volume_drop: ['task_failure', 'upstream_failed', 'freshness_breach', 'volume_drop', 'schema_drift'],
    volume_spike: ['volume_spike'],
    null_spike: ['null_spike', 'schema_drift'],
    schema_drift: [],
    task_failure: []
  };
  function causesOf(a) {
    if (a.kind === 'task_failure' && a.evidence.cause === 'missing_column') return ['schema_drift'];
    return EXPLAINED_BY[a.kind];
  }
  function trace(lineage, anomalies) {
    var nodes = lineage.nodes, byNode = {}, outAnoms = [];
    lineage.order.forEach(function (n) { byNode[n] = []; });
    anomalies.forEach(function (a) { a = copy(a); byNode[a.node].push(a); outAnoms.push(a); });
    lineage.order.forEach(function (nid) {
      byNode[nid].forEach(function (a) {
        var kinds = causesOf(a);
        a.explained_by = nodes[nid].parents.filter(function (p) {
          return byNode[p].some(function (b) { return kinds.indexOf(b.kind) >= 0; });
        });
      });
    });
    var role = {}, rootsOf = {};
    lineage.order.forEach(function (nid) {
      var anoms = byNode[nid];
      if (!anoms.length) role[nid] = 'healthy';
      else if (anoms.some(function (a) { return !a.explained_by.length; })) role[nid] = 'root_cause';
      else role[nid] = 'victim';
      var found = {};
      if (role[nid] === 'root_cause') found[nid] = true;
      anoms.forEach(function (a) { a.explained_by.forEach(function (p) { rootsOf[p].forEach(function (r) { found[r] = true; }); }); });
      rootsOf[nid] = lineage.order.filter(function (n) { return found[n]; });
    });
    var outNodes = lineage.order.map(function (nid) {
      var n = nodes[nid];
      return {
        id: nid, task: n.task, kind: n.kind, owner: n.owner, tier: n.tier, level: n.level,
        parents: n.parents.slice(), children: n.children.slice(), status: n.run ? n.run.status : 'no_run',
        role: role[nid], anomalies: byNode[nid].map(function (a) { return a.id; }),
        caused_by: rootsOf[nid].filter(function (r) { return r !== nid; })
      };
    });
    var roots = [];
    lineage.order.forEach(function (nid) {
      if (role[nid] !== 'root_cause') return;
      var desc = descendants(lineage, nid), scope = [nid].concat(desc);
      roots.push({
        node: nid,
        anomalies: byNode[nid].map(function (a) { return a.id; }),
        unexplained: byNode[nid].filter(function (a) { return !a.explained_by.length; }).map(function (a) { return a.id; }),
        descendants: desc,
        impacted: outNodes.filter(function (x) { return x.caused_by.indexOf(nid) >= 0; }).map(function (x) { return x.id; }),
        blast_radius: desc.length,
        tier1_in_scope: scope.filter(function (x) { return nodes[x].tier === 1; })
      });
    });
    return { anomalies: outAnoms, nodes: outNodes, roots: roots };
  }

  // ---- analyze (rules) -------------------------------------------------------------------
  var PRIORITY = ['schema_drift', 'task_failure', 'freshness_breach', 'null_spike', 'volume_drop', 'volume_spike', 'upstream_failed'];
  function primaryAnomaly(ctx) {
    var open = ctx.anomalies.filter(function (a) { return !a.explained_by.length; });
    return open.slice().sort(function (a, b) { return PRIORITY.indexOf(a.kind) - PRIORITY.indexOf(b.kind); })[0];
  }
  function failure(node, a) {
    var task = node.task, owner = node.owner, ev = a.evidence, cause = ev.cause, tries = plural(ev.attempts, 'attempt');
    if (cause === 'oom') return ['resource_exhaustion', task + ' ran out of memory (' + tries + ').',
      'Rerun ' + task + ' with more executor memory or more, smaller partitions; check for a skewed join key.', 0.85];
    if (cause === 'timeout') {
      var spent = '';
      if (ev.duration_min !== null && ev.timeout_min !== null) spent = ' (' + fmtNum(ev.duration_min) + ' min against a ' + fmtNum(ev.timeout_min) + ' min limit)';
      return ['timeout', task + ' hit its time limit' + spent + '.',
        'Raise the timeout for ' + task + ' above the observed run time or find what slowed it down (data volume, locks, a queue), then rerun.', 0.8];
    }
    if (cause === 'permission') return ['permissions', task + ' was refused access.',
      'Restore the grant ' + task + ' needs (ask ' + owner + ' or the platform team), then rerun.', 0.85];
    if (cause === 'missing_column') return ['sql_error', task + ' references a column that does not exist.',
      'Fix the column reference in ' + task + ' or in the table it reads, then rerun.', 0.75];
    if (cause === 'syntax') return ['sql_error', task + ' failed to compile its SQL.', 'Revert or fix the last change to ' + task + ', then rerun.', 0.8];
    if (cause === 'connection') return ['source_connectivity', task + ' could not reach its source.',
      'Check the connection and credentials for the source of ' + task + ' with ' + owner + ', then rerun.', 0.75];
    if (cause === 'data_quality') return ['data_quality_test', task + ' failed a data test.',
      'Inspect the failing rows in ' + node.id + ' before rerunning; do not skip the test.', 0.7];
    return ['unknown_failure', task + ' failed and the log did not match a known pattern.',
      'Read the full log of ' + task + '; rerun once if the failure looks transient.', 0.4];
  }
  function diagnose(ctx) {
    var node = ctx.node, nid = node.id, task = node.task, owner = node.owner, a = primaryAnomaly(ctx);
    var kind = a.kind, detail = a.detail, cat, summary, fix, conf, r;
    if (kind === 'schema_drift') {
      var broken = ctx.broken_children;
      fix = broken.length
        ? 'Update the SQL in ' + broken.join(', ') + ' to the new schema, or ask ' + owner + ' to restore the old columns, then backfill.'
        : 'Check every consumer of ' + nid + ' against the new schema, or ask ' + owner + ' to restore the old columns.';
      cat = 'schema_change'; summary = 'Breaking schema change in ' + nid + ': ' + detail + '.'; conf = 0.9;
    } else if (kind === 'task_failure') {
      r = failure(node, a); cat = r[0]; summary = r[1]; fix = r[2]; conf = r[3];
    } else if (kind === 'freshness_breach' && !node.parents.length) {
      cat = 'source_stall'; conf = 0.8;
      summary = nid + ' stopped receiving data: ' + detail + '.';
      fix = 'Check the ' + task + ' connector and the upstream delivery with ' + owner + ', restart ingestion and load the missed partitions.';
    } else if (kind === 'freshness_breach') {
      cat = 'stale_data'; conf = 0.6;
      summary = nid + ' is stale with no failing upstream: ' + detail + '.';
      fix = 'Check the schedule of ' + task + '; it may be paused or stuck.';
    } else if (kind === 'null_spike') {
      cat = 'data_quality'; conf = 0.8;
      summary = 'Null spike in ' + nid + ': ' + detail + '.';
      fix = 'Quarantine the affected partitions, ask ' + owner + ' to fix the feed, and add a not-null test on the affected columns.';
    } else if (kind === 'volume_drop' || kind === 'volume_spike') {
      cat = 'volume_anomaly'; conf = 0.6;
      summary = 'Row count anomaly in ' + nid + ': ' + detail + '.';
      fix = 'Compare the load with the source with ' + owner + ' before anything downstream is rebuilt.';
    } else {
      cat = 'incomplete_lineage'; conf = 0.5;
      summary = task + ' was skipped for an upstream failure, but no failing parent is in the bundle.';
      fix = 'Add the missing upstream tasks to the lineage export and triage again.';
    }
    return { category: cat, summary: summary, suggestion: fix, confidence: conf, primary: a.id, analyzer: 'rules' };
  }

  // ---- plan ------------------------------------------------------------------------------
  var RISKS = ['low', 'medium', 'high'];
  var APPROVE_RISKS = ['low', 'medium', 'high', 'none'];
  var FIX_ACTIONS = {
    schema_change: 'schema_fix', resource_exhaustion: 'rerun_with_more_resources', timeout: 'rerun_with_longer_timeout',
    permissions: 'restore_access', sql_error: 'fix_sql', source_connectivity: 'restore_source_connection',
    data_quality_test: 'investigate_failed_test', unknown_failure: 'investigate_failure', source_stall: 'restart_ingestion',
    stale_data: 'restart_schedule', data_quality: 'quarantine_and_fix_source', volume_anomaly: 'investigate_volume',
    incomplete_lineage: 'complete_lineage'
  };
  var GO = ['approved', 'modified', 'auto_approved'];
  var APPROVE = ['approve', 'approved', 'yes', 'y', 'ok'], REJECT = ['reject', 'rejected', 'no', 'n'], MODIFY = ['modify', 'modified', 'change'];
  function needsApproval(risk, approveRisk) { return approveRisk !== 'none' && RISKS.indexOf(risk) >= RISKS.indexOf(approveRisk); }
  function listing(items, limit) {
    limit = limit || 3;
    return items.slice(0, limit).join(', ') + (items.length > limit ? ' and ' + (items.length - limit) + ' more' : '');
  }
  function planActions(lineage, roots, diagnoses, broken, options) {
    var nodes = lineage.nodes, runDate = lineage.incident.run_date, actions = [];
    function add(kw) {
      var req = needsApproval(kw.risk, options.approve_risk);
      actions.push({
        id: 'R' + pad(actions.length + 1, 2), root: kw.root, kind: kw.kind, target: kw.target, risk: kw.risk,
        requires_approval: req, status: req ? 'pending' : 'auto_approved', decided_by: req ? null : 'policy',
        reasons: kw.reasons, summary: kw.summary, scope: kw.scope, partitions: kw.partitions, note: ''
      });
    }
    roots.forEach(function (root, i) {
      var diag = diagnoses[i], nid = root.node, node = nodes[nid], kind = FIX_ACTIONS[diag.category], risk, reasons, target;
      if (kind === 'schema_fix') { risk = 'high'; reasons = ['schema-breaking change']; target = (broken[nid] && broken[nid].length) ? broken[nid] : [nid]; }
      else if (node.tier === 1) { risk = 'medium'; reasons = ['tier-1 table ' + nid]; target = [nid]; }
      else { risk = 'low'; reasons = []; target = [nid]; }
      add({ root: nid, kind: kind, target: target, risk: risk, reasons: reasons, summary: diag.suggestion, scope: [], partitions: null });

      var scope = [nid].concat(root.descendants);
      reasons = [];
      var tier1 = scope.filter(function (x) { return nodes[x].tier === 1; });
      if (tier1.length) reasons.push('tier-1 tables in scope: ' + listing(tier1));
      if (root.blast_radius >= options.wide_blast) reasons.push('wide blast radius: ' + plural(root.blast_radius, 'downstream table'));
      if (reasons.length) risk = 'high';
      else if (scope.some(function (x) { return nodes[x].tier === 2; })) { risk = 'medium'; reasons = ['tier-2 tables in scope']; }
      else risk = 'low';
      var since = (node.metrics && node.metrics.bad_since) || runDate;
      var parts = { start: since, end: runDate, days: daysInclusive(since, runDate) };
      var summary = 'Backfill ' + nid + ' and ' + plural(root.descendants.length, 'downstream table') + ' for ' +
        dateRange(since, runDate) + ' (' + plural(parts.days, 'day') + ') in topological order.';
      add({ root: nid, kind: 'backfill', target: [nid], risk: risk, reasons: reasons, summary: summary, scope: scope, partitions: parts });
    });
    return actions;
  }
  function oneDecision(key, value) {
    var extra = {};
    if (isObj(value)) { extra = value; value = get(value, 'decision'); }
    var word = typeof value === 'string' ? value.trim().toLowerCase() : '', out;
    if (APPROVE.indexOf(word) >= 0) out = { decision: 'approve' };
    else if (REJECT.indexOf(word) >= 0) out = { decision: 'reject' };
    else if (MODIFY.indexOf(word) >= 0) out = { decision: 'modify' };
    else throw new InputError('decision for "' + key + '" must be approve, reject or modify');
    ['start', 'end'].forEach(function (f) {
      var v = get(extra, f);
      if (v !== null && !isDate(v)) throw new InputError('decision for "' + key + '": ' + f + ' must be a date like 2026-12-07');
      out[f] = v;
    });
    out.note = typeof extra.note === 'string' ? extra.note.trim() : '';
    if (out.start && out.end && out.start > out.end) throw new InputError('decision for "' + key + '": start is after end');
    return out;
  }
  function normalizeDecisions(raw) {
    if (!given(raw)) return {};
    if (isObj(raw) && has(raw, 'decisions')) raw = raw.decisions;
    var out = {};
    if (isObj(raw)) { Object.keys(raw).forEach(function (k) { out[k] = oneDecision(k, raw[k]); }); return out; }
    if (Array.isArray(raw)) {
      raw.forEach(function (item, i) {
        if (!isObj(item) || typeof item.action !== 'string') throw new InputError('decisions[' + i + '] needs an "action" id');
        out[item.action] = oneDecision(item.action, item);
      });
      return out;
    }
    throw new InputError('decisions must be an object or a list');
  }
  function applyDecisions(actions, decisions, by, warnings) {
    var index = {};
    actions.forEach(function (a, i) { index[a.id] = i; });
    var out = actions.map(copy), log = [];
    Object.keys(decisions).forEach(function (key) {
      var d = decisions[key];
      if (!has(index, key)) { warnings.push('decision for unknown action "' + key + '" ignored'); return; }
      var a = out[index[key]];
      a.status = { approve: 'approved', reject: 'rejected', modify: 'modified' }[d.decision];
      a.decided_by = by;
      a.note = d.note;
      if (d.decision === 'modify' && a.partitions && (d.start || d.end)) {
        var start = d.start || a.partitions.start, end = d.end || a.partitions.end;
        if (start > end) throw new InputError('decision for "' + key + '": start is after end');
        a.partitions = { start: start, end: end, days: daysInclusive(start, end) };
      }
      log.push({ action: key, decision: d.decision, by: by, note: d.note });
    });
    return [out, log];
  }
  function finalize(lineage, actions) {
    var nodes = lineage.nodes, pos = {}, fixes = {}, held = [], ranges = {}, rangeOrder = [];
    lineage.order.forEach(function (n, i) { pos[n] = i; });
    actions.forEach(function (a) { if (a.kind !== 'backfill') fixes[a.root] = a; });
    actions.forEach(function (a) {
      if (a.kind !== 'backfill') {
        if (GO.indexOf(a.status) < 0) held.push({ action: a.id, root: a.root, reason: a.status === 'rejected' ? 'rejected' : 'waiting for approval' });
        return;
      }
      var fix = fixes[a.root];
      if (a.status === 'rejected') { held.push({ action: a.id, root: a.root, reason: 'backfill rejected' }); return; }
      if (GO.indexOf(a.status) < 0) { held.push({ action: a.id, root: a.root, reason: 'backfill waiting for approval' }); return; }
      if (GO.indexOf(fix.status) < 0) {
        held.push({ action: a.id, root: a.root, reason: 'fix ' + fix.id + ' ' + (fix.status === 'rejected' ? 'was rejected' : 'is waiting for approval') });
        return;
      }
      var p = a.partitions;
      a.scope.forEach(function (n) {
        if (!has(ranges, n)) { ranges[n] = { start: p.start, end: p.end, roots: [] }; rangeOrder.push(n); }
        var r = ranges[n];
        if (p.start < r.start) r.start = p.start;
        if (p.end > r.end) r.end = p.end;
        r.roots.push(a.root);
      });
    });
    var wave = {}, maxWave = 0;
    lineage.order.forEach(function (n) {
      if (!has(ranges, n)) return;
      var w = 0;
      nodes[n].parents.forEach(function (p) { if (has(wave, p) && wave[p] > w) w = wave[p]; });
      wave[n] = 1 + w;
      if (wave[n] > maxWave) maxWave = wave[n];
    });
    var rerun = rangeOrder.slice().sort(function (a, b) { return wave[a] - wave[b] || pos[a] - pos[b]; }).map(function (n) {
      var r = ranges[n], seen = {}, roots = [];
      r.roots.forEach(function (x) { if (!seen[x]) { seen[x] = true; roots.push(x); } });
      roots.sort(function (a, b) { return pos[a] - pos[b]; });
      return { node: n, task: nodes[n].task, wave: wave[n], tier: nodes[n].tier, start: r.start, end: r.end, days: daysInclusive(r.start, r.end), roots: roots };
    });
    return {
      fixes: actions.filter(function (a) { return a.kind !== 'backfill' && GO.indexOf(a.status) >= 0; }).map(function (a) { return a.id; }),
      rerun: rerun, waves: maxWave, held: held
    };
  }

  // ---- graph -----------------------------------------------------------------------------
  var DEFAULT_OPTIONS = { row_drop: 0.5, row_spike: 1.0, null_delta: 0.05, wide_blast: 5, approve_risk: 'high', fail_on: 'any', review: 'none', analyzer: 'rules' };
  var NODES = ['load_bundle', 'detect_anomalies', 'trace_lineage', 'diagnose', 'plan_remediation', 'human_review', 'finalize_plan', 'report'];
  function optionsWithDefaults(options) {
    var out = copy(DEFAULT_OPTIONS);
    Object.keys(options || {}).forEach(function (k) { if (given(options[k])) out[k] = options[k]; });
    ['row_drop', 'null_delta'].forEach(function (k) {
      var v = out[k];
      if (!isNumber(v) || !(v > 0 && v <= 1)) throw new InputError(k + ' must be a number above 0 and at most 1');
    });
    if (!isNumber(out.row_spike) || out.row_spike <= 0) throw new InputError('row_spike must be a positive number');
    if (!isWhole(out.wide_blast) || out.wide_blast < 1) throw new InputError('wide_blast must be a whole number of at least 1');
    if (APPROVE_RISKS.indexOf(out.approve_risk) < 0) throw new InputError('approve_risk must be low, medium, high or none');
    if (['any', 'high', 'never'].indexOf(out.fail_on) < 0) throw new InputError('fail_on must be any, high or never');
    if (['none', 'interrupt'].indexOf(out.review) < 0) throw new InputError('review must be none or interrupt');
    return out;
  }
  function diagnosisContext(st, root) {
    var nid = root.node;
    return {
      node: st.nodes.filter(function (n) { return n.id === nid; })[0],
      anomalies: st.anomalies.filter(function (a) { return a.node === nid; }),
      broken_children: st.anomalies.filter(function (a) {
        return a.kind === 'task_failure' && a.evidence.cause === 'missing_column' && a.explained_by.indexOf(nid) >= 0;
      }).map(function (a) { return a.node; }),
      descendants: root.descendants,
      impacted: root.impacted
    };
  }
  function reviewPayload(st, actions, waiting) {
    return {
      question: 'Approve, reject or modify each high-impact action',
      incident: st.lineage.incident,
      approve_risk: st.options.approve_risk,
      pending: waiting.map(function (a) {
        return { action: a.id, kind: a.kind, root: a.root, target: a.target, risk: a.risk, reasons: a.reasons, summary: a.summary, scope: a.scope, partitions: a.partitions };
      })
    };
  }
  function buildReport(st) {
    var opts = st.options, lineage = st.lineage, anomalies = st.anomalies || [];
    var nodes = st.nodes || trace(lineage, []).nodes, roots = st.roots || [], diagnoses = st.diagnoses || [];
    var actions = st.actions || [], plan = st.plan || { fixes: [], rerun: [], waves: 0, held: [] };
    var byKind = {};
    KINDS.forEach(function (k) { byKind[k] = 0; });
    anomalies.forEach(function (a) { byKind[a.kind] += 1; });
    var roles = { root_cause: 0, victim: 0, healthy: 0 };
    nodes.forEach(function (n) { roles[n.role] += 1; });
    var pending = actions.filter(function (a) { return a.status === 'pending'; }).length;
    var status = !anomalies.length ? 'healthy' : pending ? 'awaiting_approval' : 'ready';
    var fail = opts.fail_on === 'any' ? roots.length > 0 : opts.fail_on === 'high' ? actions.some(function (a) { return a.risk === 'high'; }) : false;
    var rootOut = roots.map(function (r, i) {
      var d = diagnoses[i], n = lineage.nodes[r.node];
      return {
        node: r.node, task: n.task, owner: n.owner, tier: n.tier, category: d.category, summary: d.summary,
        suggestion: d.suggestion, confidence: d.confidence, analyzer: d.analyzer, primary: d.primary,
        anomalies: r.anomalies, unexplained: r.unexplained, blast_radius: r.blast_radius, descendants: r.descendants,
        impacted: r.impacted, tier1_in_scope: r.tier1_in_scope
      };
    });
    var count = function (f) { return actions.filter(f).length; };
    var options = {};
    Object.keys(DEFAULT_OPTIONS).forEach(function (k) { if (k !== 'review') options[k] = opts[k]; });
    return {
      tool: 'pipetriage', version: VERSION, incident: lineage.incident,
      summary: {
        nodes: lineage.order.length, edges: lineage.edges, anomalies: anomalies.length, by_kind: byKind,
        root_causes: roles.root_cause, victims: roles.victim, healthy: roles.healthy, actions: actions.length,
        approval_required: count(function (a) { return a.requires_approval; }), pending: pending,
        approved: count(function (a) { return GO.indexOf(a.status) >= 0; }), rejected: count(function (a) { return a.status === 'rejected'; }),
        rerun_tables: plan.rerun.length, waves: plan.waves, status: status, fail: fail
      },
      options: options, root_causes: rootOut, actions: actions, review: st.review || [], plan: plan,
      anomalies: anomalies, nodes: nodes, notes: st.notes || [], warnings: st.warnings || []
    };
  }

  // Run the graph up to the review gate (or to the end). Mirrors build_graph() in graph.py.
  function start(bundle, options, decisions) {
    var st = { options: optionsWithDefaults(options), trace: [], waiting: [], paused: false };
    st.decisions = normalizeDecisions(decisions);
    st.trace.push('load_bundle');
    st.lineage = normalizeBundle(bundle);
    st.warnings = st.lineage.warnings.slice();
    st.trace.push('detect_anomalies');
    var found = detect(st.lineage, st.options);
    st.anomalies = found.anomalies; st.notes = found.notes;
    if (!st.anomalies.length) { st.trace.push('report'); st.report = buildReport(st); return st; }
    st.trace.push('trace_lineage');
    var t = trace(st.lineage, st.anomalies);
    st.anomalies = t.anomalies; st.nodes = t.nodes; st.roots = t.roots;
    st.trace.push('diagnose');
    st.diagnoses = st.roots.map(function (r) { return diagnose(diagnosisContext(st, r)); });
    st.trace.push('plan_remediation');
    var broken = {};
    st.roots.forEach(function (r) { broken[r.node] = diagnosisContext(st, r).broken_children; });
    st.actions = planActions(st.lineage, st.roots, st.diagnoses, broken, st.options);
    if (Object.keys(st.decisions).length || st.actions.some(function (a) { return a.status === 'pending'; })) {
      var warnings = st.warnings.slice();
      var res = applyDecisions(st.actions, st.decisions, 'decisions file', warnings);
      var waiting = res[0].filter(function (a) { return a.status === 'pending'; });
      if (waiting.length && st.options.review === 'interrupt') {
        st.paused = true;
        st.gate = { actions: res[0], log: res[1], warnings: warnings };
        st.payload = reviewPayload(st, res[0], waiting);
        st.waiting = waiting.map(function (a) { return a.id; });
        return st;
      }
      st.trace.push('human_review');
      st.actions = res[0]; st.review = res[1]; st.warnings = warnings;
    }
    return complete(st);
  }
  function complete(st) {
    st.trace.push('finalize_plan');
    st.plan = finalize(st.lineage, st.actions);
    st.trace.push('report');
    st.report = buildReport(st);
    return st;
  }
  // Resume a paused run with the reviewer's answer, like Command(resume={"decisions": answer}).
  function finish(st, answer) {
    if (!st.paused) return st.report;
    st.paused = false;
    st.trace.push('human_review');
    var warnings = st.gate.warnings.slice();
    var res = applyDecisions(st.gate.actions, normalizeDecisions({ decisions: truthy(answer) ? answer : {} }), 'reviewer', warnings);
    st.actions = res[0]; st.review = st.gate.log.concat(res[1]); st.warnings = warnings;
    complete(st);
    return st.report;
  }

  // ---- report ----------------------------------------------------------------------------
  function kindsText(byKind) {
    var parts = KINDS.filter(function (k) { return byKind[k]; }).map(function (k) { return byKind[k] + ' ' + k; });
    return parts.length ? ' (' + parts.join(', ') + ')' : '';
  }
  function statusText(a) {
    var t = a.status.split('_').join('-');
    if (a.decided_by === 'decisions file' || a.decided_by === 'reviewer') t += ' by ' + a.decided_by;
    return t;
  }
  function statusLine(report) {
    var s = report.summary, head = s.fail ? 'FAIL' : 'PASS';
    if (s.status === 'healthy') return head + ': no anomalies found';
    return head + ': ' + plural(s.root_causes, 'root cause') + ', ' + plural(s.victims, 'downstream victim') + ', ' +
      plural(s.actions, 'action') + ' (' + s.pending + ' waiting for approval)';
  }
  function waves(plan) {
    var out = [];
    plan.rerun.forEach(function (r) {
      if (!out.length || out[out.length - 1][0] !== r.wave) out.push([r.wave, []]);
      out[out.length - 1][1].push(r);
    });
    return out;
  }
  function renderText(report) {
    var s = report.summary, inc = report.incident;
    var lines = [
      'pipetriage ' + report.version,
      'Incident ' + inc.id + ': ' + inc.title + ' (run date ' + inc.run_date + ')',
      'Lineage: ' + s.nodes + ' nodes, ' + s.edges + ' edges; ' + plural(s.root_causes, 'root cause') + ', ' + plural(s.victims, 'victim') + ', ' + s.healthy + ' healthy',
      'Anomalies: ' + s.anomalies + kindsText(s.by_kind)
    ];
    if (report.root_causes.length) {
      lines.push('', 'Root causes');
      report.root_causes.forEach(function (r) {
        lines.push('  ' + r.node + ' [' + r.category + '] tier ' + r.tier + ', owner ' + r.owner + ', confidence ' + fmt2(r.confidence));
        lines.push('    ' + r.summary);
        lines.push('    fix: ' + r.suggestion);
        lines.push('    blast radius: ' + plural(r.blast_radius, 'downstream table') + '; ' + r.impacted.length + ' failing or degraded now');
      });
    }
    if (report.actions.length) {
      lines.push('', 'Actions');
      report.actions.forEach(function (a) {
        lines.push('  ' + a.id + ' ' + a.kind + ' ' + a.target.join(', ') + ' [' + a.risk + ' risk] ' + statusText(a));
        lines.push('      ' + a.summary);
        if (a.partitions && a.status === 'modified') lines.push('      partitions: ' + dateRange(a.partitions.start, a.partitions.end));
        if (a.reasons.length) lines.push('      why: ' + a.reasons.join('; '));
        if (a.note) lines.push('      note: ' + a.note);
      });
    }
    var plan = report.plan;
    if (plan.rerun.length) {
      lines.push('', 'Rerun plan: ' + plural(plan.rerun.length, 'table') + ' in ' + plural(plan.waves, 'wave'));
      waves(plan).forEach(function (w) {
        lines.push('  wave ' + w[0] + ': ' + w[1].map(function (r) { return r.node + ' (' + dateRange(r.start, r.end) + ')'; }).join(', '));
      });
    }
    if (plan.held.length) {
      lines.push('', 'Held');
      plan.held.forEach(function (h) { lines.push('  ' + h.action + ' (' + h.root + '): ' + h.reason); });
    }
    [['Notes', report.notes], ['Warnings', report.warnings]].forEach(function (pair) {
      if (pair[1].length) { lines.push('', pair[0]); pair[1].forEach(function (x) { lines.push('  - ' + x); }); }
    });
    lines.push('', statusLine(report));
    return lines.join('\n') + '\n';
  }
  function md(t) { return String(t).split('|').join('\\|').split('\n').join(' '); }
  var BT = String.fromCharCode(96);
  function code(t) { return BT + md(t) + BT; }
  function renderMarkdown(report) {
    var s = report.summary, inc = report.incident;
    var out = [
      '## pipetriage: ' + md(inc.id), '',
      '**' + md(inc.title) + '**, run date ' + inc.run_date + ', status **' + s.status + '**', '',
      s.nodes + ' nodes, ' + s.edges + ' edges, ' + s.anomalies + ' anomalies: ' + plural(s.root_causes, 'root cause') + ', ' +
        plural(s.victims, 'victim') + ', ' + s.healthy + ' healthy.'
    ];
    if (report.root_causes.length) {
      out.push('', '### Root causes', '', '| Root cause | Category | Tier | Owner | Blast radius | Diagnosis |', '| --- | --- | --- | --- | --- | --- |');
      report.root_causes.forEach(function (r) {
        out.push('| ' + code(r.node) + ' | ' + r.category + ' | ' + r.tier + ' | ' + md(r.owner) + ' | ' + r.blast_radius + ' | ' + md(r.summary) + ' |');
      });
    }
    if (report.actions.length) {
      out.push('', '### Actions', '', '| Id | Action | Target | Risk | Status | Summary |', '| --- | --- | --- | --- | --- | --- |');
      report.actions.forEach(function (a) {
        out.push('| ' + a.id + ' | ' + a.kind + ' | ' + md(a.target.join(', ')) + ' | ' + a.risk + ' | ' + statusText(a) + ' | ' + md(a.summary) + ' |');
      });
    }
    var plan = report.plan;
    if (plan.rerun.length) {
      out.push('', '### Rerun plan', '', '| Wave | Table | Tier | Partitions | Root causes |', '| --- | --- | --- | --- | --- |');
      plan.rerun.forEach(function (r) {
        out.push('| ' + r.wave + ' | ' + code(r.node) + ' | ' + r.tier + ' | ' + dateRange(r.start, r.end) + ' | ' + md(r.roots.join(', ')) + ' |');
      });
    }
    if (plan.held.length) {
      out.push('', '### Held', '');
      plan.held.forEach(function (h) { out.push('- ' + h.action + ' (' + md(h.root) + '): ' + h.reason); });
    }
    [['Notes', report.notes], ['Warnings', report.warnings]].forEach(function (pair) {
      if (pair[1].length) { out.push('', '### ' + pair[0], ''); pair[1].forEach(function (x) { out.push('- ' + md(x)); }); }
    });
    out.push('', '**' + statusLine(report) + '**');
    return out.join('\n') + '\n';
  }
  function renderJson(report) { return JSON.stringify(report, null, 2) + '\n'; }

  var api = {
    VERSION: VERSION, InputError: InputError, KINDS: KINDS, NODES: NODES, DEFAULT_OPTIONS: DEFAULT_OPTIONS,
    parseBundleText: parseBundleText, normalizeBundle: normalizeBundle, detect: detect, trace: trace, diagnose: diagnose,
    normalizeDecisions: normalizeDecisions, optionsWithDefaults: optionsWithDefaults, start: start, finish: finish,
    renderText: renderText, renderMarkdown: renderMarkdown, renderJson: renderJson, statusLine: statusLine,
    classifyLog: classifyLog, typeInfo: typeInfo, compareTypes: compareTypes, schemaChanges: schemaChanges,
    fmtNum: fmtNum, fmtCount: fmtCount, fmtPct: fmtPct, fmt2: fmt2, isDate: isDate, daysInclusive: daysInclusive
  };
  if (typeof module !== 'undefined' && module.exports) module.exports = api; else root.PipeTriage = api;
})(this);
