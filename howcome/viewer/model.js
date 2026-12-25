// Reads a recorded trace (see docs/FORMAT.md) and answers questions about it.
// No drawing happens here, so this file also runs under Node for the tests.

const COPIES = new Set(["shape", "set", "param", "ret", "iter", "put", "sorted", "kept", "field", "yield", "caught", "default", "await"]);
const NOT_CODE = new Set(["def", "import", "lost", "const"]);

class Trace {
  constructor(d) {
    this.d = d;
    const c = d.events;
    this.n = c.n;
    this.p = c.p;
    this.s = c.s;
    this.c = c.c;
    this.x = c.x;
    this.e = c.e;
    this.w = c.w;
    this.t = c.t;
    this.v = c.v;
    this.k = c.k.map((i) => d.kinds[i]);
    this.size = c.n.length;
    this.nodes = d.nodes.map((a, id) => ({
      id, file: a[0], kind: a[1], l0: a[2], c0: a[3], l1: a[4], c1: a[5], label: a[6] || "", ch: a[7], stmt: a[8], op: a[9] || "",
    }));
    this.files = d.files.map((f) => ({ ...f, lines: f.text.split("\n") }));
    this.sources = d.sources.map((s) => ({ ...s, starts: lineStarts(s.text) }));
    this.outs = d.outs.map((o) => {
      const at = [];
      let n = 0;
      for (const [t] of o.chunks) {
        at.push(n);
        n += t.length;
      }
      const text = o.chunks.map((c) => c[0]).join("");
      return { name: o.name, text, at, evs: o.chunks.map((c) => c[1]), starts: lineStarts(text) };
    });
  }

  // -- values

  text(e) {
    return this.d.texts[this.v[e]] ?? "";
  }

  isText(e) {
    return this.t[e] === 1;
  }

  // The value the way Python would write it.
  show(e, max = 48) {
    let s = this.text(e);
    if (this.isText(e)) {
      if (s.length > max) s = s.slice(0, max - 8) + "…" + s.slice(-6);
      const q = s.includes("'") && !s.includes('"') ? '"' : "'";
      s = q + s.replace(/\\/g, "\\\\").replace(/\n/g, "\\n").replace(/\t/g, "\\t").replace(/\r/g, "\\r") + q;
      return s;
    }
    return s.length > max ? s.slice(0, max - 1) + "…" : s;
  }

  node(e) {
    return this.nodes[this.n[e]];
  }

  source(nd) {
    return slice(this.files[nd.file]?.lines ?? [], nd);
  }

  parts(e) {
    return Array.isArray(this.x[e]) ? this.x[e] : null;
  }

  input(e) {
    const x = this.x[e];
    return this.k[e] === "input" && x && x.in ? { src: x.in[0], a: x.in[1], b: x.in[2] } : null;
  }

  // -- finding what was clicked

  chunk(out, pos) {
    const at = out.at;
    let lo = 0, hi = at.length - 1;
    while (lo < hi) {
      const m = (lo + hi + 1) >> 1;
      if (at[m] <= pos) lo = m;
      else hi = m - 1;
    }
    return lo;
  }

  // The run of characters around pos that belongs together: {a, b, e, at} or null where nothing is known.
  token(oi, pos) {
    const out = this.outs[oi];
    if (!out || pos >= out.text.length || !out.evs.length) return null;
    const c = this.chunk(out, pos);
    const e0 = out.evs[c];
    if (e0 < 0) return null;
    const base = out.at[c];
    const end = c + 1 < out.at.length ? out.at[c + 1] : out.text.length;
    let a = base, b = end, e = e0, off = pos - base, literal = false;
    for (let guard = 0; guard < 500; guard++) {
      const ps = this.parts(e);
      if (ps) {
        const q = ps.find((q) => q[0] <= off && off < q[1]);
        if (!q) {
          if (this.k[e] === "print") return null;
          break;
        }
        a = Math.max(a, pos - (off - q[0]));
        b = Math.min(b, pos + (q[1] - off));
        if (q[2] < 0) break;
        if (q[3] < 0) return this.trim(out, oi, a, b, pos, e0, base);
        off = q[3] + off - q[0];
        e = q[2];
        continue;
      }
      if (this.s[e] >= 0 && this.k[e] !== "input") {
        e = this.s[e];
        continue;
      }
      break;
    }
    literal = this.k[e] === "const" || this.k[e] === "exc";
    if (!literal || (b - a > 60 && this.k[e] !== "exc")) {
      // Text that was copied from somewhere: the word under the pointer is enough.
      const word = /\S/.test(out.text[pos]) ? wordAt(out.text, pos, a, b) : null;
      if (!word) return null;
      [a, b] = word;
    }
    return this.trim(out, oi, a, b, pos, e0, base);
  }

  trim(out, oi, a, b, pos, e, base) {
    if (!/\S/.test(out.text[pos])) return null;
    while (a < pos && /\s/.test(out.text[a])) a++;
    while (b > pos + 1 && /\s/.test(out.text[b - 1])) b--;
    const nl = out.text.lastIndexOf("\n", pos - 1) + 1;
    a = Math.max(a, nl);
    const nx = out.text.indexOf("\n", pos);
    if (nx >= 0) b = Math.min(b, nx);
    return { out: oi, a, b, e, ea: a - base, eb: b - base };
  }

  // -- everything behind a value

  // Marks every event that a value came from (2) or that otherwise mattered (1).
  closure(e, a = 0, b = Infinity) {
    const mark = new Uint8Array(this.size);
    const seen = new Map();
    const inputs = new Map();
    let level = 2;
    const todo = [];
    const later = [];
    const push = (q, a, b) => {
      if (q < 0) return;
      const has = this.x[q] !== 0 && (Array.isArray(this.x[q]) || this.k[q] === "input");
      if (!has && this.s[q] < 0) {
        if (mark[q]) return;
        mark[q] = level;
        todo.push([q, 0, Infinity]);
        return;
      }
      const old = seen.get(q);
      if (old) {
        for (const r of old) if (r[0] <= a && b <= r[1]) return;
        old.push([a, b]);
        if (old.length > 12) {
          const lo = Math.min(...old.map((r) => r[0])), hi = Math.max(...old.map((r) => r[1]));
          old.length = 0;
          old.push([lo, hi]);
          a = lo;
          b = hi;
        }
      } else seen.set(q, [[a, b]]);
      if (!mark[q]) mark[q] = level;
      todo.push([q, a, b]);
    };
    const all = (list) => {
      if (list) for (const q of list) push(q, 0, Infinity);
    };
    const strong = (q, a, b) => {
      const ps = this.parts(q);
      if (ps) {
        const by = this.picker(q);
        if (by >= 0 && ps.length && this.isLiteral(ps[0][2])) push(by, 0, Infinity);
        for (const [s, t, r, o] of ps) if (s < b && a < t) o < 0 ? push(r, 0, Infinity) : push(r, o + Math.max(a, s) - s, o + Math.min(b, t) - s);
        return;
      }
      const x = this.x[q];
      if (this.k[q] === "input") {
        if (x && x.in && x.in[1] >= 0) {
          const [src, sa, sb] = x.in;
          if (!inputs.has(src)) inputs.set(src, []);
          inputs.get(src).push([sa + a, Math.min(sb, sa + b), level]);
        }
        return;
      }
      if (this.s[q] >= 0) {
        push(this.s[q], a, b);
        const by = this.picker(q);
        if (by >= 0 && this.isLiteral(this.s[q])) push(by, 0, Infinity);
        return;
      }
      all(this.p[q]);
      if (x && x.el) all(x.el);
      if (this.w[q]) for (const r of this.w[q]) if (this.k[r] === "whole") push(r, 0, Infinity);
    };
    push(e, a, b);
    while (todo.length) {
      const [q, a, b] = todo.pop();
      later.push([q, a, b]);
      strong(q, a, b);
    }
    level = 1;
    const rest = (q) => {
      push(this.c[q], 0, Infinity);
      all(this.w[q]);
      const x = this.x[q];
      // Finding a cell in a file does depend on the rest of the file, but to say so would mark all of it.
      if (!["input", "parsed", "row"].includes(this.k[q]) && !Array.isArray(x)) all(this.p[q]);
      if (x && x.el) all(x.el);
    };
    for (const [q] of later) rest(q);
    while (todo.length) {
      const [q, a, b] = todo.pop();
      strong(q, a, b);
      rest(q);
    }
    const lines = this.files.map(() => new Map());
    for (let i = 0; i < this.size; i++) {
      if (!mark[i]) continue;
      const nd = this.node(i);
      if (!nd.l0 || (NOT_CODE.has(this.k[i]) && this.k[i] !== "const")) continue;
      const m = lines[nd.file];
      if (!m) continue;
      if ((m.get(nd.l0) ?? 0) < mark[i]) m.set(nd.l0, mark[i]);
    }
    return { mark, lines, inputs };
  }

  // The other pieces of output that show something a value was made from: per output [a, b].
  shownIn(mark, limit = 30000) {
    const memo = new Map();
    let n = 0;
    return this.outs.map((out, oi) => {
      const res = [];
      for (let pos = 0; pos < out.text.length && n < limit; pos++) {
        if (/\s/.test(out.text[pos])) continue;
        const t = this.token(oi, pos);
        if (!t) continue;
        n++;
        const key = t.e + ":" + t.ea;
        let hit = memo.get(key);
        if (hit === undefined) memo.set(key, (hit = this.stands(t.e, t.ea, t.eb, mark)));
        if (hit) res.push([t.a, t.b]);
        pos = Math.max(pos, t.b - 1);
      }
      return res;
    });
  }

  // Whether some output shows a value that is marked: a number itself, or what a character was picked by.
  stands(e, a, b, mark) {
    for (let i = 0; i < 300; i++) {
      const n = this.back(e, a, b);
      const by = n && this.isLiteral(n.e) ? this.picker(e) : -1;
      if (by >= 0) {
        for (let q = by; q >= 0; q = this.s[q]) if (mark[q] === 2 && this.k[q] !== "const") return true;
        return false;
      }
      if (n) {
        if (mark[e] === 2 && !this.isText(e) && this.k[e] !== "const") return true;
        ({ e, a, b } = n);
        continue;
      }
      return mark[e] === 2 && !["const", "input", "print"].includes(this.k[e]) && !this.isText(e);
    }
    return false;
  }

  // -- the trail

  // Where a value goes one step back: the same value elsewhere, or null when it was made here.
  back(e, a, b) {
    const ps = this.parts(e);
    if (ps) {
      let best = null, most = 0;
      for (const [s, t, q, o] of ps) {
        const len = Math.min(b, t) - Math.max(a, s);
        if (q >= 0 && len > most) {
          most = len;
          best = o < 0 ? { e: q, a: 0, b: Infinity } : { e: q, a: o + Math.max(a, s) - s, b: o + Math.min(b, t) - s };
        }
      }
      return best;
    }
    if (this.k[e] === "input" || this.k[e] === "const") return null;
    if (this.s[e] >= 0) return { e: this.s[e], a, b };
    return null;
  }

  // The operand to look at next when a value was computed from several.
  choice(e) {
    const ops = [...this.p[e]].map((q, i) => ({ q, i })).filter((o) => o.q >= 0);
    const x = this.x[e];
    if (x && x.el) for (const q of x.el) ops.push({ q, i: 99 });
    if (!ops.length) return null;
    const k = this.k[e];
    const error = k === "exc" ? this.text(e) : "";
    const score = ({ q, i }) => {
      let s = 0;
      if (this.k[q] === "const") s -= 8;
      if (this.k[q] === "def" || this.k[q] === "import") s -= 20;
      if (this.k[q] === "argv") s -= 5;
      if (this.nodes[this.n[e]].kind === "aug") {
        if (i === 0) s -= 4;
        else if (this.node(e).op === "+" && Number(this.text(q)) === 0) s -= 6; // it added nothing
      }
      if (this.sameLoop(e, q)) s -= 3;
      const t = this.text(q);
      if (/^[-\d.]+$/.test(this.text(e)) && /^-?[\d.]+(e[-+]?\d+)?$/.test(t)) s += 2;
      if (k === "call" && i === 0) s -= 1;
      // A division by zero is about the divisor, a missing key about the key.
      if (i === 1 && /^(ZeroDivision|Key|Index)Error/.test(error)) s += 6;
      return s - i * 0.01;
    };
    ops.sort((a, b) => score(b) - score(a));
    return this.k[ops[0].q] === "def" ? null : ops[0].q;
  }

  // For a count such as n += 1, going through the earlier rounds one by one says nothing.
  // What was counted does: the key, the condition, or the round of the loop.
  counted(e) {
    if (this.k[e] !== "aug" || !this.p[e].every((q) => q < 0 || this.k[q] === "const" || this.sameLoop(e, q) || this.k[q] === "default")) return null;
    const key = this.w[e] ? this.w[e].find((q) => q >= 0 && this.k[q] !== "whole" && this.k[q] !== "mut") : undefined;
    if (key !== undefined && this.k[key] !== "const") return { e: key, a: 0, b: Infinity };
    const c = this.c[e];
    if (this.isCondition(c)) return { e: c, a: 0, b: Infinity, because: true };
    if (c >= 0 && this.k[c] === "iter") return { e: c, a: 0, b: Infinity };
    return null;
  }

  // Whether q is an earlier round of the same accumulation as e.
  sameLoop(e, q) {
    const st = this.node(e).stmt;
    for (let i = 0; i < 40 && q >= 0; i++) {
      if (this.node(q).id === st && q !== e) return true;
      if (!COPIES.has(this.k[q])) return false;
      q = this.s[q];
    }
    return false;
  }

  // The events from a value back to where it began: [{e, a, b, made, because}].
  // A literal explains little by itself. When one is reached, the trail goes on through
  // the condition that picked it.
  path(e, a = 0, b = Infinity, max = 400) {
    const out = [];
    const been = new Set();
    let cur = { e, a, b };
    let guard = -1, left = false;
    while (cur && out.length < max) {
      const key = cur.e + ":" + cur.a;
      if (been.has(key)) break;
      been.add(key);
      const k = this.k[cur.e];
      if (k === "kept") {
        if (!left && this.k[this.c[cur.e]] === "test") {
          guard = this.c[cur.e];
          left = true;
        }
      } else if (k !== "const" && k !== "iter" && !(left && COPIES.has(k))) {
        guard = this.isCondition(this.c[cur.e]) ? this.c[cur.e] : -1;
        left = false;
      }
      const nxt = this.back(cur.e, cur.a, cur.b);
      // SHADES[i], with SHADES a literal: what matters is i.
      const by = nxt && this.isLiteral(nxt.e) ? this.picker(cur.e) : -1;
      if (by >= 0) {
        out.push({ ...cur, made: true });
        cur = { e: by, a: 0, b: Infinity };
        continue;
      }
      if (nxt) {
        // Text that was already there when something was added after it.
        const carried = this.parts(cur.e) && ((k === "aug" && nxt.e === this.p[cur.e][0]) || (k === "op" && this.sameLoop(cur.e, nxt.e)));
        out.push({ ...cur, made: false, carried });
        cur = { ...nxt };
        continue;
      }
      out.push({ ...cur, made: true });
      if (k === "input") break;
      const count = this.counted(cur.e);
      const q = count ? null : this.choice(cur.e);
      if (count) cur = count;
      else if (q !== null) cur = { e: q, a: 0, b: Infinity };
      else if (guard >= 0) {
        cur = { e: guard, a: 0, b: Infinity, because: true, left };
        guard = -1;
        left = false;
      } else cur = null;
    }
    return out;
  }

  // What chose one of several literals: the index into a string, the test of "a" if x else "b".
  picker(e) {
    const k = this.k[e];
    const q = k === "sub" && this.parts(e) ? this.p[e][1] : k === "ifexp" ? this.p[e][0] : k === "bool" && this.p[e].length > 1 ? this.p[e][0] : -1;
    return q >= 0 && this.k[q] !== "const" ? q : -1;
  }

  isLiteral(q) {
    for (let i = 0; i < 40 && q >= 0; i++) {
      if (this.k[q] === "const") return true;
      if (!COPIES.has(this.k[q])) return false;
      q = this.s[q];
    }
    return false;
  }

  isCondition(e) {
    return e >= 0 && (this.k[e] === "test" || this.k[e] === "caught");
  }

  // The path cut into steps, one per statement that ran.
  steps(path) {
    const out = [];
    let kept = [];
    for (const p of path) {
      const k = this.k[p.e];
      const nd = this.node(p.e);
      const last = out[out.length - 1];
      if (p.carried) continue;
      if (k === "kept") {
        if (this.k[this.c[p.e]] !== "end") kept.push(p.e);
        continue;
      }
      const start = (kind) => {
        out.push({ kind, stmt: nd.stmt, root: this.main(p.e), path: [p], because: !!p.because });
        if (kept.length) out[out.length - 1].kept = kept;
        kept = [];
      };
      if (k === "input") {
        start("input");
        out[out.length - 1].input = this.input(p.e);
      } else if (!nd.l0) {
        if (last) last.path.push(p);
      } else if (!p.because && last && last.kind === "code" && last.stmt === nd.stmt && k !== "param" && this.inside(last, p.e)) {
        last.path.push(p);
      } else start(k === "param" || k === "given" ? "param" : "code");
    }
    return out;
  }

  // Long stretches that go round and round in the same few statements: [[first, last]], to be folded.
  runs(steps) {
    const out = [];
    for (let i = 0; i < steps.length; ) {
      const seen = new Set();
      let j = i;
      while (j < steps.length && steps[j].kind !== "input" && (seen.has(steps[j].stmt) || seen.size < 5)) seen.add(steps[j++].stmt);
      while (j > i && steps.slice(i, j).filter((s) => s.stmt === steps[j - 1].stmt).length < 2) j--;
      const kinds = new Set(steps.slice(i, j).map((s) => s.stmt)).size;
      if (j - i >= 8 && j - i >= 4 * kinds) {
        out.push([i, j - 1]);
        i = j;
      } else i++;
    }
    return out;
  }

  // The event that stands for the whole statement, for events that are only a detail of it.
  main(e) {
    const c = this.c[e];
    if (this.k[e] === "set" && c >= 0 && this.k[c] === "iter" && this.node(c).id === this.node(e).stmt) return c;
    if (this.k[e] === "put" && this.s[e] >= 0 && this.n[this.s[e]] === this.n[e]) return this.s[e];
    return e;
  }

  // Whether event q is part of the statement of a step, rather than an earlier run of the same statement.
  inside(step, q) {
    const prev = step.path[step.path.length - 1].e;
    const nq = this.node(q), np = this.node(prev);
    if (["aug", "set", "ret", "iter", "test"].includes(this.k[q]) && nq.stmt === nq.id) return false;
    return nq.id !== np.id || this.k[q] !== this.k[prev] || this.k[q] === "str";
  }

  // -- how a statement looked when it ran

  // The source of an event's node with its operands replaced by their values:
  // a list of {text} and {e, text, name}.
  pieces(e) {
    const out = [];
    const nd = this.node(e);
    const lines = this.files[nd.file]?.lines ?? [];
    const put = (t) => {
      if (!t) return;
      const last = out[out.length - 1];
      if (last && last.e === undefined) last.text += t;
      else out.push({ text: t });
    };
    const chip = (q, src) => out.push({ e: q, text: this.show(q), name: src });
    const walk = (q, depth) => {
      const nd = this.node(q);
      const kids = [];
      if (this.aligned(q)) nd.ch.forEach((c, i) => {
        const cn = this.nodes[c];
        const r = this.p[q][i];
        if (r === undefined || !cn || !cn.l0) return;
        kids.push([cn, r]);
      });
      // The object whose attribute or item is set reads better by its name.
      if (this.k[q] === "set" && kids.length > 1) kids[1][1] = -1;
      kids.sort((a, b) => a[0].l0 - b[0].l0 || a[0].c0 - b[0].c0);
      let at = [nd.l0, nd.c0];
      for (const [cn, r] of kids) {
        if (cn.l0 < at[0] || (cn.l0 === at[0] && cn.c0 < at[1])) continue;
        put(between(lines, at, [cn.l0, cn.c0]));
        const src = slice(lines, cn);
        if (r < 0) put(src);
        else if (this.k[r] === "const") put(src);
        else if (this.n[r] === cn.id && depth < 6 && INLINE.has(this.k[r])) walk(r, depth + 1);
        else if (this.k[r] === "def" || this.k[r] === "import") put(src);
        else chip(r, src);
        at = [cn.l1, cn.c1];
      }
      put(between(lines, at, [nd.l1, nd.c1]));
    };
    walk(e, 0);
    for (const p of out) if (p.e === undefined) p.text = p.text.replace(/\s*\n\s*/g, " ");
    return out;
  }

  // Whether an event's operands correspond one by one to the pieces of its source.
  aligned(e) {
    const nd = this.node(e);
    const k = this.k[e];
    if (k === "bool") return true; // the operands after the last one shown were never looked at
    if (this.p[e].length !== nd.ch.length) return false;
    if (k === "op" || k === "bool" || k === "fstring" || k === "format" || k === "exc") return true;
    return ALIGNED[k] === nd.kind || (k === "test" && nd.kind !== "case");
  }

  // The rounds of an accumulation such as `total += x`, oldest first: [{e, prev, parts}].
  rounds(e, max = 5000) {
    const nd = this.node(e);
    const out = [];
    let cur = e;
    while (cur >= 0 && out.length < max) {
      const k = this.k[cur];
      if (k === "kept" || (k === "iter" && this.s[cur] >= 0)) {
        cur = this.s[cur];
        continue;
      }
      if (this.node(cur).id !== nd.id) break;
      let prev = -1, own = [];
      if (k === "aug") {
        prev = this.p[cur][0];
        own = [this.p[cur][1]];
      } else if (k === "set") {
        // x = x op something
        const op = this.s[cur];
        if (op < 0 || (this.k[op] !== "op" && this.k[op] !== "call")) break;
        const i = this.p[op].findIndex((q) => q >= 0 && this.sameLoop(cur, q));
        if (i < 0) {
          if (!out.length) return [];
          own = this.p[op].filter((q) => q >= 0);
        } else {
          prev = this.p[op][i];
          own = this.p[op].filter((q, j) => q >= 0 && j !== i);
        }
      } else break;
      out.push({ e: cur, own });
      cur = prev;
    }
    return out.reverse();
  }

  // What an event happened under, innermost first: tests, loop rounds and calls.
  under(e, max = 12) {
    const out = [];
    let c = this.c[e];
    while (c >= 0 && out.length < max) {
      if (out.length && this.n[out[out.length - 1]] === this.n[c] && this.k[c] !== "called") {
        c = this.c[c];
        continue;
      }
      out.push(c);
      c = this.c[c];
    }
    return out;
  }

  // How many rounds of its loop a loop event was: {i, of}.
  round(e) {
    const x = this.x[e];
    return x && x.i !== undefined ? x.i + 1 : null;
  }

  // -- the other direction

  users() {
    if (this.rev) return this.rev;
    const n = this.size;
    const count = new Uint32Array(n + 1);
    const each = (f) => {
      for (let i = 0; i < n; i++) {
        const go = (q, w) => q >= 0 && f(i, q, w);
        const x = this.x[i];
        if (Array.isArray(x)) for (const r of x) go(r[2], 1);
        else if (x && x.el) for (const r of x.el) go(r, 1);
        const copied = this.s[i] >= 0 || Array.isArray(x);
        for (const r of this.p[i]) go(r, copied ? 0 : 1);
        go(this.s[i], 1);
        go(this.c[i], 0);
        if (this.w[i]) for (const r of this.w[i]) go(r, this.k[r] === "whole" && !copied ? 1 : 0);
        if (this.e[i]) for (const r of this.e[i]) go(r, 0);
      }
    };
    each((i, q) => count[q + 1]++);
    for (let i = 0; i < n; i++) count[i + 1] += count[i];
    const fill = count.slice();
    const to = new Uint32Array(count[n]), how = new Uint8Array(count[n]);
    each((i, q, w) => {
      how[fill[q]] = w;
      to[fill[q]++] = i;
    });
    return (this.rev = { count, to, how });
  }

  // What some characters of an input, or some events, went into: per output a list of [a, b, level].
  forward(starts) {
    const { count, to, how } = this.users();
    const res = this.outs.map(() => []);
    const chunks = new Map();
    this.outs.forEach((o, oi) =>
      o.evs.forEach((e, i) => {
        if (e < 0) return;
        if (!chunks.has(e)) chunks.set(e, []);
        chunks.get(e).push([oi, o.at[i], o.chunks ? 0 : (i + 1 < o.at.length ? o.at[i + 1] : o.text.length) - o.at[i]]);
      }),
    );
    const seen = new Map();
    const mark = new Uint8Array(this.size);
    for (const level of [2, 1]) {
      const todo = level === 2 ? starts.map((s) => [...s]) : [...seen].flatMap(([e, rs]) => rs.map((r) => [e, r[0], r[1]]));
      const push = (e, a, b) => {
        const old = seen.get(e);
        if (old) {
          for (const r of old) if (r[0] <= a && b <= r[1]) return;
          if (old.length > 12) return;
          old.push([a, b]);
        } else seen.set(e, [[a, b]]);
        todo.push([e, a, b]);
      };
      while (todo.length) {
        const [e, a, b] = todo.pop();
        if (!mark[e]) mark[e] = level;
        for (const [oi, at, len] of chunks.get(e) ?? []) {
          const lo = Math.max(0, a), hi = Math.min(len, b);
          if (hi > lo && level === 2) res[oi].push([at + lo, at + hi, level]);
          else if (level === 1) res[oi].push([at, at + len, level]);
        }
        for (let i = count[e]; i < count[e + 1]; i++) {
          const u = to[i];
          const ps = this.parts(u);
          if (ps) {
            for (const [s, t, q, o] of ps) {
              if (q !== e) continue;
              if (o < 0) push(u, s, t);
              else if (a < o + t - s && o < b) push(u, s + Math.max(a, o) - o, s + Math.min(b, o + t - s) - o);
            }
            if (level === 1 && !how[i]) push(u, 0, Infinity);
          } else if (this.s[u] === e) push(u, a, b);
          else if (how[i] || level === 1) push(u, 0, Infinity);
        }
      }
    }
    return { outs: res, mark };
  }

  // The events that read some characters of an input.
  readers(src, a, b) {
    const out = [];
    for (let i = 0; i < this.size; i++) {
      const r = this.input(i);
      if (r && r.src === src && r.a < b && a < r.b) out.push([i, Math.max(a, r.a) - r.a, Math.min(b, r.b) - r.a]);
    }
    return out;
  }

  // Each time a line ran, as the event of its statement, in the order they happened.
  onLine(file, line) {
    const out = [];
    for (let i = 0; i < this.size; i++) {
      const nd = this.node(i);
      if (nd.file !== file || !nd.l0) continue;
      const st = this.nodes[nd.stmt];
      if (st.l0 !== line) continue;
      const whole = nd.id === st.id ? nodeKind(nd.kind) === this.k[i] : st.kind === "expr" && st.ch[0] === nd.id && (this.k[i] === "call" || this.k[i] === "print");
      if (whole) out.push(i);
    }
    return out;
  }
}

const ALIGNED = {
  set: "set", aug: "aug", ret: "return", iter: "for", call: "call", print: "call", put: "call", attr: "attr", sub: "sub", slice: "slice",
  tuple: "tuple", list: "list", set_: "set", dict: "dict", ifexp: "ifexp", raise: "raise", assert: "assert", exc: "call",
};
const INLINE = new Set(["op", "bool", "format", "fstring", "ifexp", "tuple", "list", "set", "dict", "str"]);

function nodeKind(k) {
  return { set: "set", aug: "aug", return: "ret", if: "test", while: "test", for: "iter", call: "call" }[k] ?? k;
}

function lineStarts(t) {
  const out = [0];
  for (let i = t.indexOf("\n"); i >= 0; i = t.indexOf("\n", i + 1)) out.push(i + 1);
  return out;
}

function lineOf(starts, pos) {
  let lo = 0, hi = starts.length - 1;
  while (lo < hi) {
    const m = (lo + hi + 1) >> 1;
    if (starts[m] <= pos) lo = m;
    else hi = m - 1;
  }
  return lo;
}

function wordAt(t, pos, a, b) {
  const edge = /[\s,;|"'()[\]{}<>]/;
  if (edge.test(t[pos])) return /\s/.test(t[pos]) ? null : [pos, pos + 1];
  let i = pos, j = pos + 1;
  while (i > a && !edge.test(t[i - 1])) i--;
  while (j < b && !edge.test(t[j])) j++;
  return [i, j];
}

// Positions count characters, JavaScript counts UTF-16 units. They differ only beyond the BMP.
function cut(line, a, b) {
  if (line === undefined) return "";
  return /[\ud800-\udbff]/.test(line) ? Array.from(line).slice(a, b).join("") : line.slice(a, b);
}

function between(lines, [l0, c0], [l1, c1]) {
  if (l0 === l1) return cut(lines[l0 - 1], c0, c1);
  const out = [cut(lines[l0 - 1], c0)];
  for (let l = l0 + 1; l < l1; l++) out.push(lines[l - 1]);
  out.push(cut(lines[l1 - 1], 0, c1));
  return out.join("\n");
}

function slice(lines, nd) {
  return nd.l0 ? between(lines, [nd.l0, nd.c0], [nd.l1, nd.c1]) : "";
}

if (typeof module !== "undefined") module.exports = { Trace, lineOf, lineStarts };
