// Reads a recorded trace (see docs/FORMAT.md) and answers questions about it.
// No drawing happens here, so this file also runs under Node for the tests.

const STILL = new Set(["set", "now", "kept", "default"]); // a constant that was only given a name is still one
const CHOOSERS = new Set(["max", "min", "heappop", "heapreplace", "heappushpop", "popitem", "choice", "nlargest", "nsmallest", "popleft"]);
const COPIES = new Set(["alias", "twin", "inside", "shape", "now", "set", "param", "ret", "iter", "put", "sorted", "kept", "field", "yield", "caught", "default", "await"]);
const PLAIN_CALLS = new Set("len strip lstrip rstrip upper lower title split join replace str int float bool repr abs round sum min max sorted set list dict tuple frozenset deque defaultdict OrderedDict Counter".split(" "));
const EMPTY = new Set("set list dict tuple frozenset deque defaultdict OrderedDict Counter str int float bool bytes".split(" "));
const PARTS = new Set(["sum", "count", "index", "prod", "fsum"]); // calls that are about certain elements
const COMPARED = new Set(["==", "!=", "<", "<=", ">", ">=", "in", "not in", "is", "is not"]);
const COMPS = ["listcomp", "setcomp", "dictcomp"];
const NOT_CODE = new Set(["def", "import", "lost", "const"]);

// Positions in a trace count characters, as Python does. To JavaScript an emoji is two. So in here each of
// those is swapped for a single character that means nothing, and swapped back when it is shown.
const STANDS = new Map(), REAL = new Map();
const single = (t) =>
  /[\ud800-\udbff]/.test(t)
    ? t.replace(/[\ud800-\udbff][\udc00-\udfff]/g, (c) => {
        if (!STANDS.has(c)) {
          const s = String.fromCharCode(0xe000 + (STANDS.size % 6400));
          STANDS.set(c, s);
          REAL.set(s, c);
        }
        return STANDS.get(c);
      })
    : t;
const real = (t) => (REAL.size && /[\ue000-\uf8ff]/.test(t) ? t.replace(/[\ue000-\uf8ff]/g, (c) => REAL.get(c) ?? c) : t);

class Trace {
  constructor(d) {
    this.d = d;
    this.texts = d.texts.map(single);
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
    this.base = new Map(); // what a note is about that something was not changed, where that is an element
    this.nodes = d.nodes.map((a, id) => ({
      id, file: a[0], kind: a[1], l0: a[2], c0: a[3], l1: a[4], c1: a[5], label: a[6] || "", ch: a[7], stmt: a[8], op: single(a[9] || ""),
    }));
    this.files = d.files.map((f) => ({ ...f, text: single(f.text), lines: single(f.text).split("\n") }));
    this.sources = d.sources.map((s) => ({ ...s, text: single(s.text), starts: lineStarts(single(s.text)) }));
    this.outs = d.outs.map((o) => {
      const at = [];
      const texts = o.chunks.map((c) => single(c[0]));
      let n = 0;
      for (const t of texts) {
        at.push(n);
        n += t.length;
      }
      const text = texts.join("");
      return { name: o.name, text, at, evs: o.chunks.map((c) => c[1]), starts: lineStarts(text) };
    });
    // What was shown is looked through before the files that were written.
    const shown = (i) => ["stdout", "stderr", "error"].includes(this.outs[i].name);
    this.order = this.outs.map((_, i) => i).sort((i, j) => shown(j) - shown(i) || i - j);
  }

  // -- values

  text(e) {
    return this.texts[this.v[e]] ?? "";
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
      s = q + s.replace(/\\/g, "\\\\").replace(/\n/g, "\\n").replace(/\t/g, "\\t").replace(/\r/g, "\\r").replace(/'/g, q === "'" ? "\\'" : "'") + q;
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
        if (q[3] < 0) {
          // Neighbouring pieces of the same value belong together, such as a string and its quotes.
          const i = ps.indexOf(q);
          for (let j = i - 1; j >= 0 && ps[j][2] === q[2] && ps[j][1] === ps[j + 1][0]; j--) a -= ps[j][1] - ps[j][0];
          for (let j = i + 1; j < ps.length && ps[j][2] === q[2] && ps[j][0] === ps[j - 1][1]; j++) b += ps[j][1] - ps[j][0];
          return this.trim(out, oi, a, b, pos, e0, base);
        }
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
      if (this.w[q]) for (const r of this.w[q]) if (this.k[r] === "whole" || this.k[r] === "fed") push(r, 0, Infinity);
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
    let ps = this.parts(e);
    if (ps) {
      if (["aug", "op"].includes(this.k[e]) && (b === Infinity || (this.k[e] === "aug" && a <= 0 && b >= this.text(e).length))) {
        // Of a text as a whole, what was added last.
        const last = ps.filter(([, , q]) => q >= 0 && !(this.k[e] === "aug" ? q === this.p[e][0] : this.sameLoop(e, q)));
        if (last.length) ps = last;
      }
      let best = null, most = 0;
      for (const [s, t, q, o] of ps) {
        // Of several parts, one that was worked out says more than one that is written in the program.
        const len = (Math.min(b, t) - Math.max(a, s)) * (q >= 0 && this.isLiteral(q) ? 0.001 : 1);
        if (q >= 0 && len > most) {
          most = len;
          best = o < 0 ? { e: q, a: 0, b: Infinity } : { e: q, a: o + Math.max(a, s) - s, b: o + Math.min(b, t) - s };
        }
      }
      return best;
    }
    if (this.k[e] === "input" || this.k[e] === "const") return null;
    if (this.k[e] === "now" && this.w[e] && this.w[e][0] >= 0) return { e: this.w[e][0], a: 0, b: Infinity }; // what changed it last
    if (this.s[e] >= 0) return { e: this.s[e], a, b };
    return null;
  }

  // Where to go from a value that was made here: {e, a, b, because}, or null.
  // `by` is the event that the trail came from.
  onward(e, by = -1) {
    const k = this.k[e];
    const to = (q, more) => ({ e: q, a: 0, b: Infinity, ...more });
    const count = this.counted(e);
    if (count) return count;
    const w = (this.w[e] || []).filter((q) => q >= 0);
    if (this.used(e, by) >= 0) return null;
    const [left] = this.sieve(e);
    if (left.length) return this.onward(left.at(-1)); // what is not there has no trail, but the test that kept it out has
    if (COMPS.includes(k) && this.isEmpty(e)) {
      // There was nothing to go through; why?
      const q = w.find((q) => this.k[q] === "mut") ?? w.find((q) => this.noneIn(q));
      return q === undefined ? null : to(q);
    }
    if (k === "idle") {
      // What was to be added; why was it empty?
      const q = this.p[e][0];
      return q >= 0 && !this.isConstant(q) ? to(q) : null;
    }
    if (k === "mut") {
      // A container grew or shrank: why, or with what.
      if (this.isCondition(this.c[e])) return to(this.c[e], { because: true, of: e });
      const q = this.p[e].find((q) => q >= 0 && !this.isConstant(q));
      return q === undefined ? null : to(q);
    }
    if (k === "end") {
      // A loop ran out. If it could have been left early, what kept that from happening?
      const t = w.find((q) => ["test", "end", "caught"].includes(this.k[q]) && this.isCondition(q));
      if (t !== undefined) return to(t, { because: true, of: e });
      const m = w.find((q) => this.k[q] === "mut");
      if (m !== undefined) return to(m);
    }
    const nd = this.node(e);
    if (this.x[e] && this.x[e].gone) return to(w[0]); // what took it out
    if (this.x[e] && this.x[e].absent && this.p[e].length > 1) {
      let [q, key] = this.asked(e);
      if (key >= 0 && this.k[key] !== "const") return to(key);
      while (q >= 0 && ["now", "kept"].includes(this.k[q])) q = this.s[q]; // where did it get what it has?
      return q >= 0 && !["const", "def", "import"].includes(this.k[q]) ? to(q) : null;
    }
    if (k === "exc") {
      const q = w.find((q) => this.k[q] === "callback" || this.k[q] === "exc");
      if (q !== undefined) return to(q);
    }
    const sized = (k === "call" && (nd.label === "len" || nd.label === "bool")) || (k === "op" && (nd.label === "in" || nd.label === "not in" || nd.label === "not ")) || k === "test";
    if (sized) {
      const key = k === "op" && this.text(e) === { in: "True", "not in": "False" }[nd.label] ? w.find((q) => !["mut", "whole", "fed"].includes(this.k[q])) ?? w.find((q) => this.k[q] === "fed") : undefined;
      if (key !== undefined) return to(key);
      const m = w.find((q) => this.k[q] === "mut");
      if (m === undefined && k === "op" && ["in", "not in"].includes(nd.label) && this.p[e][1] >= 0) {
        // It is not in there.
        const out = this.leftOut(...this.p[e].slice(0, 2));
        return out >= 0 ? to(out, { because: true, out: true, of: this.p[e][1] }) : to(this.p[e][1]);
      }
      if (m !== undefined) return to(m);
    }
    if (k === "op" && ["is", "is not"].includes(nd.label)) {
      // Where the object came from, not what happened to it.
      let q = this.p[e].find((q) => q >= 0 && !["const", "def", "import"].includes(this.k[q])) ?? -1;
      while (q >= 0 && (this.k[q] === "now" || COPIES.has(this.k[q]) || ["sub", "attr"].includes(this.k[q])) && this.s[q] >= 0) q = this.s[q];
      return q >= 0 ? to(q) : null;
    }
    if (k === "op") {
      // A comparison that a method of the program answered.
      const r = w.find((q) => this.k[q] === "ret");
      if (r !== undefined) return to(r);
      if ((nd.label === "==" || nd.label === "!=") && w.length === 2 && w.every((q) => this.k[q] === "whole")) {
        // Two containers: where do they differ?
        const [a, b] = w.map((q) => this.p[q]);
        if (a.length === b.length)
          for (let i = 0; i < a.length; i++)
            if (a[i] >= 0 && b[i] >= 0 && this.text(a[i]) !== this.text(b[i])) return to(this.isLiteral(a[i]) && !this.isLiteral(b[i]) ? b[i] : a[i]);
      }
    }
    if (k === "fed") return to(this.p[e][0]);
    if (k === "whole" && w.length && ![...this.p[e], ...w].some((q) => this.k[q] === "mut")) {
      let o = w[0];
      for (let i = 0; i < 60 && o >= 0 && (COPIES.has(this.k[o]) || this.s[o] >= 0); i++) o = this.s[o];
      const put = this.p[e].filter((q) => o >= 0 && q > o && this.k[q] === "set" && this.p[q].length > 2);
      return to(put.length ? Math.max(...put) : w[0]); // what was put into it last, if it was made with other things in it
    }
    // Any one of the elements of a display would be a guess.
    if (["list", "tuple", "set", "dict", "shape"].includes(k) && this.p[e].filter((q) => q >= 0).length > 1) return null;
    const q = this.choice(e, w);
    return q === null ? null : to(q);
  }

  // The event of what went through all of e before `by` did, or -1.
  used(e, by) {
    return (this.w[e] || []).find((q) => q >= 0 && this.k[q] === "used" && (by < 0 || q < by)) ?? -1;
  }

  // Of d[key], d.get(key) and getattr(o, name): what was asked, and for what.
  asked(e) {
    return this.k[e] === "call" && this.node(e).label === "getattr" && this.p[e].length > 2 ? this.p[e].slice(1, 3) : this.p[e].slice(0, 2);
  }

  // Whether nothing is in it, as far as one can see.
  noneIn(q) {
    return !["used", "drop"].includes(this.k[q]) && (this.isEmpty(q) || (this.t[q] === 0 && /^(<|dict_|odict_|range\()/.test(this.text(q))));
  }

  // The test in a comprehension that kept something out that was looked for, or -1.
  leftOut(key, q) {
    for (let i = 0; i < 60 && q >= 0 && !COMPS.includes(this.k[q]); i++) q = this.s[q];
    if (q < 0 || key < 0) return -1;
    const same = (r) => r >= 0 && this.v[r] === this.v[key] && this.t[r] === this.t[key];
    for (const t of this.w[q] || []) {
      if (t < 0 || this.k[t] !== "test") continue;
      let c = t;
      while (c >= 0 && this.k[c] === "test") c = this.c[c];
      let r = c >= 0 && this.k[c] === "iter" ? c : -1;
      for (let i = 0; i < 20 && r >= 0; i++, r = this.s[r]) if (same(r) || (this.e[r] || []).some(same)) return t;
    }
    return -1;
  }

  // The operand to look at next when a value was computed from several.
  choice(e, w = []) {
    let ops = [...this.p[e]].map((q, i) => ({ q, i })).filter((o) => o.q >= 0);
    const x = this.x[e];
    const k = this.k[e];
    if (x && x.el) for (const q of x.el) if (q >= 0) ops.push({ q, i: 99 });
    // What a generator gave is told by the call that took it.
    if (k !== "whole") for (const q of w) if (this.k[q] === "whole" || (this.k[q] === "fed" && this.n[q] !== this.n[e])) ops.push({ q, i: 98 });
    if (!ops.length) return null;
    if (k === "call" && ["any", "all"].includes(this.node(e).label) && x && x.el && x.el.length) return x.el.at(-1); // the one that decided it
    if (k === "call" && this.node(e).label === "sum" && x && x.el && x.el.length > 1 && this.p[e].length > 1 && x.el.every((q) => q >= 0 && this.isLiteral(q) && this.v[q] === this.v[x.el[0]])) return this.p[e][1]; // sum(1 for ...) counts
    if (k === "whole") {
      const m = ops.findLast((o) => this.k[o.q] === "mut") ?? w.map((q) => ({ q })).find((o) => this.k[o.q] === "mut");
      if (m) return m.q;
    }
    if (k === "exc" && this.node(e).label.startsWith("assert") && ops.some((o) => o.i > 0 && o.i < 90)) ops = ops.filter((o) => o.i > 0 && o.i < 90); // self.assertTrue(x) is about x
    const error = k === "exc" ? this.text(e) : "";
    const sign = k === "aug" ? this.node(e).op : this.node(e).label;
    const blame = !["eval", "exec"].includes(sign) && (this.node(e).kind === "call" ? /^(Key|Index)Error/ : /^(ZeroDivision|Key|Index)Error/).test(error);
    const nothing = number(this.text(e)) === 0 && (((k === "aug" || k === "op") && (sign === "*" || sign === "/")) || (k === "call" && sign === "prod"));
    const score = ({ q, i }) => {
      const t = this.text(q);
      let s = 0;
      if (this.k[q] === "const") s -= 8;
      else if (this.k[q] === "def" || this.k[q] === "import") s -= 20;
      else if (this.k[q] === "argv") s -= 5;
      else if (this.isConstant(q)) s -= 7;
      if (this.node(e).kind === "aug") {
        if (i === 0) s -= 4;
        else if (this.node(e).op === "+" && number(t) === 0 && number(this.text(this.p[e][0])) !== 0) s -= 6; // it added nothing
      }
      if (k === "op" && sign === "+" && number(t) === 0 && this.p[e].some((r) => r !== q && r >= 0 && number(this.text(r)) !== 0)) s -= 6;
      if (this.sameLoop(e, q)) s -= s > -7 ? 3 : 0.5;
      else if (this.k[q] === "call" && this.x[q] && this.x[q].absent && k === "op") s += COMPARED.has(sign) ? 3 : i === 0 ? -4 : -3; // the 0 in d.get(name, 0) + x
      if (this.k[q] === "param" && this.node(q).label === "self") s -= 6;
      if (/^[-\d.]+$/.test(plain(this.text(e))) && /^-?[\d.]+(e[-+]?\d+)?$/.test(plain(t))) s += 2;
      if (i === 99 && PARTS.has(sign)) s += 12;
      if (nothing && number(t) === 0) s += 20; // times zero is zero, whatever the rest was
      else if (i === 99) s += number(t) === 0 ? -6 : Math.min(1, Math.log10(1 + Math.abs(number(t) || 0)) / 20); // of a sum, the largest
      if (this.k[q] === "whole" || this.k[q] === "fed") s += 1;
      // A division by zero is about the divisor, a missing key about the key.
      if (i === 1 && blame) s += 9;
      return s - Math.min(i, 90) * 0.01;
    };
    ops.sort((a, b) => score(b) - score(a));
    return ["def", "import"].includes(this.k[ops[0].q]) ? null : ops[0].q;
  }

  // Whether a value was made from literals alone, like timedelta(days=1), or belongs to a library, like math.pi.
  isConstant(q, depth = 0) {
    for (let i = 0; i < 40 && q >= 0; i++) {
      const k = this.k[q];
      if (k === "const" || k === "import" || k === "def" || k === "python") return true;
      if (this.s[q] >= 0) {
        if (!STILL.has(k)) return false;
        q = this.s[q];
        continue;
      }
      const x = this.x[q];
      if (!["op", "call", "attr", "tuple", "format", "fstring", "slice"].includes(k) || (x && (x.el || x.file !== undefined))) return false;
      const ps = this.p[q].filter((r) => r >= 0);
      return ps.length > 0 && depth < 6 && ps.every((r) => this.isConstant(r, depth + 1));
    }
    return false;
  }

  // For x += something fixed, going through the earlier rounds one by one says nothing.
  // What it started from does, or what was counted: the key, the condition, or the round of the loop.
  counted(e) {
    if (this.k[e] !== "aug" || !this.p[e].every((q, i) => q < 0 || i === 0 || this.isConstant(q))) return null;
    const own = this.node(e).id;
    let q = this.p[e][0];
    for (let i = 0; i < 1e6 && q >= 0; i++) {
      if (["kept", "now", "sub", "attr"].includes(this.k[q]) && this.s[q] >= 0) q = this.s[q];
      else if (this.node(q).id === own && this.k[q] === "aug") q = this.p[q][0];
      else break;
    }
    if (q >= 0 && this.k[q] !== "default" && !this.isLiteral(q) && !this.isConstant(q)) return { e: q, a: 0, b: Infinity };
    const key = this.w[e] ? this.w[e].find((q) => q >= 0 && !["whole", "mut", "fed"].includes(this.k[q])) : undefined;
    if (key !== undefined && !this.isConstant(key)) return { e: key, a: 0, b: Infinity };
    const c = this.c[e];
    if (this.isCondition(c)) return { e: c, a: 0, b: Infinity, because: true, of: e };
    if (c >= 0 && this.k[c] === "iter") return { e: c, a: 0, b: Infinity };
    return null;
  }

  // The changes that made a container as long as it is, before and including this one: {n, lines: Map}.
  fills(e) {
    const lines = new Map();
    let n = 0, last = "";
    while (e !== undefined && e >= 0 && n < 100000) {
      if (this.k[e] !== "mut") break;
      const it = this.n[e] + ":" + this.c[e];
      if (it !== last) {
        // d.update() is one change, however much it adds.
        last = it;
        n++;
        const l = this.node(e).l0;
        lines.set(l, (lines.get(l) ?? 0) + 1);
      }
      e = (this.w[e] || []).find((q) => q >= 0 && this.k[q] === "mut");
    }
    return { n, lines };
  }

  // Where the output says some text, the last place whose origin is known: {out, pos}. A word that was worked out
  // is taken before one that is written out in the statement that put the text together.
  find(text) {
    text = single(text);
    for (const out of this.order) {
      let best = 0, found = null;
      for (let i = this.outs[out].text.lastIndexOf(text); i >= 0 && !found; i = i ? this.outs[out].text.lastIndexOf(text, i - 1) : -1)
      for (let pos = i; pos < i + text.length && best < 1000; pos++) {
        const t = this.token(out, pos);
        const n = t ? this.rank(this.outs[out].text, pos, t) : 0;
        if (n > best) (best = n), (found = { out, pos });
      }
      if (found) return found;
    }
    return null;
  }

  // Prefers what was worked out over what is written in the program, and numbers over words.
  rank(text, pos, t) {
    if (!/[\p{L}\p{N}.-]/u.test(text[pos])) return 1;
    const far = this.fixed(t);
    return far ? far + 1 : /^[-\d.]+$/.test(text.slice(t.a, t.b)) ? 1000 : 999;
  }

  // For a piece of output that is written out like that: how far away. Otherwise 0.
  fixed({ e, ea: a, eb: b }) {
    let put = false;
    for (let i = 0; i < 500; i++) {
      const n = this.back(e, a, b);
      if (!n) return (this.k[e] === "const" && put) || (this.parts(e) && this.k[e] !== "print") ? i + 1 : 0; // or what a function wrote round its arguments
      put = !!this.parts(e);
      ({ e, a, b } = n);
    }
    return 0;
  }

  // How often a test came out like this in a loop. 1 as well if that cannot be said.
  times(c) {
    let n = 0;
    for (let q = c, far = 0; q !== undefined && q >= 0; far++) {
      if (far >= 50 || (this.n[q] === this.n[c] && !this.alike(q, c))) return 1;
      if (this.n[q] === this.n[c]) {
        n++;
        far = -1;
      }
      const up = this.c[q] >= 0 && this.k[this.c[q]] === "iter" ? this.c[q] : undefined;
      q = (this.w[q] || []).find((r) => r >= 0 && (this.k[r] === "test" || this.k[r] === "iter")) ?? up;
    }
    return n;
  }

  // Whether the same can be said of two conditions.
  alike(c, d) {
    return this.n[c] === this.n[d] && this.k[c] === this.k[d] && this.v[c] === this.v[d] && this.wasBool(c) === this.wasBool(d);
  }

  // Whether a test was of True or False itself, and not of something that counts as one of them.
  wasBool(c) {
    const q = this.k[c] === "test" ? this.p[c][0] ?? -1 : -1;
    return q < 0 || this.text(q) === "True" || this.text(q) === "False";
  }

  // Why a condition is told: how: left, again, out, end, picked or ran, and the event of what it decided about.
  reason(step, before) {
    const c = step.path[0].e;
    const how = step.left ? (this.node(step.of).kind !== "after" || this.node(c).kind === "while" || this.k[c] === "end" ? "left" : "out") : step.path[0].out ? "absent" : step.of >= 0 && this.k[step.of] === "end" ? "end" : step.of >= 0 && this.k[step.of] === "fell" ? "fell" : this.isPast(c) ? "past" : ["test", "call"].includes(this.node(c).kind) ? (before && this.sieved(before) ? "fell" : "picked") : "ran";
    return { how, of: step.of >= 0 ? this.main(step.of) : -1 };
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
    let guard = -1, left = false, of = -1, weak = false;
    while (cur && out.length < max) {
      if (this.k[cur.e] === "kept" && (this.node(cur.e).op || this.p[cur.e].length)) {
        cur = { ...cur, e: this.s[cur.e] }; // about something in it, and not about itself
        continue;
      }
      const came = out.length ? out.at(-1).e : -1;
      const key = cur.e + ":" + cur.a;
      if (been.has(key)) break;
      been.add(key);
      const k = this.k[cur.e];
      if (k === "kept") {
        const c = this.c[cur.e];
        if ((!left || weak) && this.stops(c)) {
          guard = c;
          of = cur.e;
          left = true;
          weak = this.node(cur.e).kind === "after"; // that a loop was over, or left, is the least of reasons
        }
      } else if (k !== "iter" && !this.isBlank(cur.e) && !(left && COPIES.has(k)) && !(k === "param" && this.byDefault(cur.e))) {
        guard = this.isCondition(this.c[cur.e]) && !this.asserts(this.c[cur.e]) ? this.c[cur.e] : -1;
        of = cur.e;
        left = false;
      }
      const nxt = this.back(cur.e, cur.a, cur.b);
      // SHADES[i], with SHADES a literal: what matters is i.
      const literal = nxt && this.isLiteral(nxt.e);
      const asked = this.x[cur.e] && this.x[cur.e].absent;
      if ((literal && (asked || this.sieve(cur.e)[0].length)) || (nxt && asked && this.isBlank(nxt.e))) {
        // It was the default.
        const next = this.onward(cur.e, came);
        if (next) {
          out.push({ ...cur, made: true });
          cur = next;
          continue;
        }
      }
      const by = literal ? this.picker(cur.e) : -1;
      if (by >= 0) {
        out.push({ ...cur, made: true });
        cur = { e: by, a: 0, b: Infinity };
        continue;
      }
      if (nxt) {
        // Text that was already there when something was added after it.
        const carried = this.parts(cur.e) && ((k === "aug" && nxt.e === this.p[cur.e][0]) || (k === "op" && this.sameLoop(cur.e, nxt.e)));
        out.push({ ...cur, made: false, carried });
        for (const z of this.passed(cur.e, nxt.e)) {
          out.push({ e: z, a: 0, b: Infinity, made: false });
          const c = this.c[z];
          this.base.set(z, nxt.e);
          if ((!left || weak) && this.stops(c)) {
            [guard, left, of] = [c, true, z];
            weak = this.node(z).kind === "after";
          }
        }
        if (guard < 0 && this.isBlank(nxt.e)) {
          [guard, of] = this.over(cur.e, nxt.e);
          left = false;
        }
        cur = { ...nxt };
        continue;
      }
      out.push({ ...cur, made: true });
      if (k === "input") break;
      const next = this.onward(cur.e, came);
      // What could have changed a container since.
      if (next && this.k[next.e] === "mut") for (const q of this.p[cur.e]) for (const z of this.since(q, next.e)) this.base.set(z, next.e), out.push({ e: z, a: 0, b: Infinity, made: false });
      const idle = !next && !left && this.isBlank(cur.e) ? this.idle(out, cur.e) : -1;
      if (next) cur = next;
      else if (idle >= 0) {
        cur = { e: idle, a: 0, b: Infinity };
        guard = -1;
      } else if (guard >= 0) {
        cur = { e: guard, a: 0, b: Infinity, because: of >= 0, left: of >= 0 && left, of };
        guard = -1;
        left = false;
      } else cur = null;
    }
    return out;
  }

  // Whether c kept something from being changed: a test, or a loop that had nothing to go through.
  stops(c) {
    return (this.k[c] === "test" && this.isCondition(c)) || (this.k[c] === "end" && this.text(c) === "0");
  }

  // Whether an event is a literal, or something empty and new, which says as little.
  isBlank(e) {
    const k = this.k[e], p = this.p[e];
    if (k === "const" || (["list", "dict", "set", "tuple"].includes(k) && this.s[e] < 0 && !p.some((q) => q >= 0))) return true;
    return k === "call" && EMPTY.has(this.node(e).label) && this.s[e] < 0 && p.slice(1).every((q) => q < 0 || ["def", "import"].includes(this.k[q]));
  }

  // The condition over a literal q that got into e by way of a call or a container, and what it decided about.
  over(e, q) {
    let d = -1, via = -1;
    if (this.k[e] === "param") d = this.c[e];
    else if (!this.p[e].includes(q) || this.k[e] === "set") {
      for (let o of [...(this.w[e] || []).slice(0, 1), ...this.p[e]]) {
        via = -1;
        for (let i = 0; i < 60 && o >= 0; i++) {
          if (this.k[o] === "ifexp" || this.k[o] === "bool") via = this.picker(o);
          if (["tuple", "list", "dict"].includes(this.k[o]) && (this.p[o].includes(q) || (this.e[o] || []).includes(q))) {
            d = o;
            break;
          }
          o = this.s[o];
        }
        if (d >= 0) break;
      }
    }
    if (d < 0) return [-1, -1];
    if (via >= 0) return [via, -1]; // return a, b if c else (None, None)
    if (this.k[d] !== "called" && this.c[d] >= 0 && this.k[this.c[d]] === "called" && this.n[this.c[d]] === this.n[d]) d = this.c[d]; // the *args of a call
    const c = this.c[d];
    return this.isCondition(c) && !this.asserts(c) ? [c, d] : [-1, -1];
  }

  // Whether the statement that did not change something here had changed it before.
  again(z) {
    const at = (a, b) => a.file === b.file && a.l0 === b.l0 && a.c0 === b.c0;
    let q = this.base.get(z) ?? this.s[z];
    for (let i = 0; i < 1000 && q >= 0; i++, q = this.s[q]) {
      if (this.k[q] === "now" && this.w[q] && this.w[q][0] >= 0) q = this.w[q][0];
      if (this.k[q] !== "kept" && this.k[q] !== "now") return at(this.nodes[this.node(q).stmt], this.node(z));
    }
    return false;
  }

  // The last time that something was to be added to e, an empty container, and there was nothing to add. Or -1.
  idle(path, e) {
    for (const p of path)
      for (const q of this.w[p.e] || []) {
        let r = q;
        while (r >= 0 && this.k[r] === "idle") r = (this.w[r] || [])[0] ?? -1;
        if (r === e && q !== e) return q;
      }
    return -1;
  }

  // How often that line had nothing to add.
  idles(q) {
    let n = 0;
    for (const at = this.n[q]; q >= 0 && this.k[q] === "idle"; q = (this.w[q] || [])[0] ?? -1) n += this.n[q] === at ? 1 : 0;
    return n;
  }

  // The notes that a container could have been changed after m, latest first.
  since(q, m) {
    const out = [];
    for (; q > m && (COPIES.has(this.k[q]) || this.k[q] === "attr"); q = this.s[q]) if (this.k[q] === "kept" && !this.node(q).op && !this.p[q].length) out.push(q);
    return out;
  }

  // For d["key"]: the notes that this item could have been set after `since`, latest first.
  passed(e, since) {
    const p = this.p[e];
    if ((this.k[e] !== "sub" && !(this.k[e] === "call" && this.node(e).label === "get")) || p.length < 2 || p[1] < 0) return [];
    const key = (this.t[p[1]] === 1 ? "s:" : "i:") + this.text(p[1]);
    const out = [];
    for (let q = p[0]; q > since && (COPIES.has(this.k[q]) || this.k[q] === "attr"); q = this.s[q]) if (this.k[q] === "kept" && (this.node(q).op === key || (this.p[q].length && this.p[q][0] >= 0 && this.v[this.p[q][0]] === this.v[p[1]]))) out.push(q);
    return out;
  }

  // What chose one of several literals: the index into a string, the test of "a" if x else "b".
  picker(e) {
    const k = this.k[e];
    const ps = this.parts(e);
    if ((k === "sub" || (k === "call" && this.node(e).label === "get")) && !ps && this.s[e] >= 0 && this.k[this.s[e]] === "const" && this.p[e].length > 1) {
      // {1: "gold", 2: "silver"}[place], unless place goes through all of them.
      const q = this.p[e][1];
      for (let o = q; o >= 0 && COPIES.has(this.k[o]); o = this.s[o]) if (this.k[o] === "iter") return -1;
      return q >= 0 && this.k[q] !== "const" ? q : -1;
    }
    if (k === "call" && ["min", "max"].includes(this.node(e).label) && this.s[e] >= 0 && this.p[e].indexOf(this.s[e], 1) > 0) return this.p[e].slice(1).find((q) => q >= 0 && q !== this.s[e] && !this.isConstant(q)) ?? -1; // min(x, 60)
    if (k === "op" && this.node(e).label === "*" && ps && ps.length) {
      // "-" * n
      const q = this.p[e][ps[0][2] === this.p[e][0] ? 1 : 0];
      return q >= 0 && this.k[q] !== "const" ? q : -1;
    }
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

  // Whether a test is that of an assert, or of the `if not ...: raise` that pytest makes of one.
  asserts(c) {
    const nd = this.node(c);
    return nd.kind === "assert" || (nd.kind === "if" && /^assert\b/.test(this.source(nd)));
  }

  isCondition(e) {
    if (e < 0 || (this.x[e] && this.x[e].inner)) return false; // what is inside it matters, and not this
    if (this.k[e] === "caught" || this.k[e] === "end") return true;
    if (this.k[e] !== "test") return false;
    const nd = this.node(e), q = this.p[e][0];
    // Of what pytest makes of an assert, only the last test says anything, and only if it held.
    if (nd.kind === "if" && this.asserts(e)) return this.text(e) === "False" && nd.ch.length > 0 && this.nodes[nd.ch[0]].label === "not ";
    return !(q >= 0 && this.k[q] === "const"); // not `while True`
  }

  // Whether a test led past a place where the program may have jumped away, and not for certain.
  isPast(c) {
    return !!(this.x[c] && this.x[c].past);
  }

  // The path cut into steps, one per statement that ran.
  steps(path) {
    const out = [];
    let kept = [], held = [], later = false;
    for (const [i, p] of path.entries()) {
      const k = this.k[p.e];
      const nd = this.node(p.e);
      const last = out[out.length - 1];
      if (p.carried) {
        [kept, held, later] = [[], [], true]; // it was changed again after what comes next
        continue;
      }
      if (last && (k === "now" || (k === "shape" && nd.stmt !== last.stmt))) continue;
      if (k === "twin" && this.x[p.e] && this.x[p.e].lent) continue; // somebody made a copy of this one
      if (k === "param" && nd.label === "self") continue;
      if (k === "kept") {
        const c = this.c[p.e];
        if (!later && (this.k[c] === "end" ? this.text(c) === "0" : nd.kind !== "after" || (this.k[c] === "test" && this.node(c).kind !== "while"))) kept.push(p.e);
        if (!later) held.push(p.e);
        continue;
      }
      const start = (kind) => {
        out.push({ kind, stmt: nd.stmt, root: this.main(p.e), path: [p], because: !!p.because, left: !!p.left, of: p.of ?? -1, held, came: i ? path[i - 1].e : -1 });
        if (kept.length) out[out.length - 1].kept = kept;
        [kept, held, later] = [[], [], false];
      };
      if (last && last.kind === "param" && this.byDefault(last.path[0].e) && this.plainDefault(p.e)) last.path.push(p); // which has been said
      else if (k === "input") {
        start("input");
        out[out.length - 1].input = this.input(p.e);
      } else if (!nd.l0) {
        if (last) last.path.push(p);
      } else if (!p.because && last && last.kind === "code" && last.stmt === nd.stmt && k !== "param" && this.inside(last, p.e)) {
        last.path.push(p);
      } else if (!p.because && last && last.kind === "code" && last.stmt === nd.stmt && k === "set" && nd.id === nd.stmt && this.node(last.root).kind === "target" && this.p[last.root].includes(p.e)) {
        last.root = p.e; // all of a, b = x
        last.path.push(p);
      } else start(k === "param" || k === "given" ? "param" : "code");
    }
    return out;
  }

  plainDefault(e) {
    return ["const", "alias"].includes(this.k[e]) || this.isConstant(e) || (["list", "dict", "set", "tuple"].includes(this.k[e]) && !this.p[e].length);
  }

  byDefault(e) {
    return !!(this.x[e] && (this.x[e].default || this.x[e].rest));
  }

  // What the statement of e hung on when it ran, such as the round of a loop. It tells one run from another.
  turn(e) {
    const st = this.node(e).stmt;
    let c = this.c[e];
    for (let i = 0; i < 50 && c >= 0 && this.node(c).stmt === st; i++) c = this.c[c];
    return c;
  }

  // The literal that was picked by a key, where that is written in another statement than e. Or -1.
  written(e, made) {
    let q = this.s[e];
    if (!made || this.picker(e) < 0 || !this.isLiteral(q)) return -1;
    while (this.k[q] !== "const") q = this.s[q];
    return this.node(q).l0 && this.node(q).stmt !== this.node(e).stmt ? q : -1;
  }

  // How often a test kept something from being changed, for a step that says so.
  often(before, step) {
    const held = before.findLast((t) => t.held.includes(step.of))?.held ?? [];
    return new Set(held.filter((z) => this.n[z] === this.n[step.of] && this.alike(this.c[z], step.path[0].e))).size;
  }

  // The test that ended a loop early, after the last chance to change something had been passed over. Or -1.
  broke(before, step) {
    if (!step.because || !step.left) return -1;
    const of = this.node(step.of);
    for (const z of before.flatMap((t) => t.held)) {
      if (z === step.of) break;
      const nd = this.node(z), c = this.c[z];
      if (nd.kind === "after" && nd.l0 === of.l0 && nd.file === of.file && c >= 0 && this.k[c] === "test" && this.node(c).kind !== "while" && c !== step.path[0].e) return c;
    }
    return -1;
  }

  // Long stretches that go round and round in the same few statements: [[first, last]], to be folded.
  runs(steps) {
    const out = [];
    for (let i = 0; i < steps.length; ) {
      const seen = new Set();
      let j = i;
      while (j < steps.length && steps[j].kind !== "input" && (seen.has(steps[j].stmt) || seen.size < 5)) seen.add(steps[j++].stmt);
      while (j > i && steps.slice(i, j).filter((s) => s.stmt === steps[j - 1].stmt).length < 2) j--;
      let a = i;
      while (a < j && steps.slice(a, j).filter((s) => s.stmt === steps[a].stmt).length < 2) a++;
      const kinds = new Set(steps.slice(a, j).map((s) => s.stmt)).size;
      if (j - a >= 8 && j - a >= 4 * kinds) {
        out.push([a, j - 1]);
        i = j;
      } else i++;
    }
    return out;
  }

  // The event that stands for the whole statement, for events that are only a detail of it.
  main(e) {
    const c = this.c[e];
    if (this.k[e] === "set" && c >= 0 && this.k[c] === "iter" && this.node(c).id === this.node(e).stmt) return c;
    if (this.k[e] === "mut" && this.p[e][0] >= 0 && this.k[this.p[e][0]] === "set" && this.n[this.p[e][0]] === this.n[e]) return this.p[e][0];
    if (this.k[e] === "exc" && ["raise", "assert"].includes(this.node(e).kind) && this.s[e] >= 0) return this.s[e];
    if (this.k[e] === "put" && this.s[e] >= 0 && this.n[this.s[e]] === this.n[e]) return this.s[e];
    return e;
  }

  // Whether event q is part of the statement of a step, rather than an earlier run of the same statement.
  inside(step, q) {
    const nq = this.node(q);
    if (step.root === q || nq.label.startsWith("@py")) return true; // pytest makes several statements of an assert
    if (["aug", "set", "ret", "iter", "test"].includes(this.k[q]) && nq.stmt === nq.id) return false;
    const a = this.turn(step.root), b = this.turn(q);
    if (a >= 0 && b >= 0 && a !== b && this.k[q] !== "iter") return false; // a, b = b, a + b in the round before
    return this.k[q] === "str" || !step.path.some((p) => this.n[p.e] === nq.id && this.k[p.e] === this.k[q]);
  }

  // -- how a statement looked when it ran

  // The source of an event's node with its operands replaced by their values:
  // a list of {text} and {e, text, name}. What was written out in full on the way is added to `walked`.
  pieces(e, walked = new Set()) {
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
    // With `name`, what is changed is shown by its name and not by its value, but its index is filled in.
    const walk = (q, depth, name = false) => {
      const nd = this.node(q);
      walked.add(q);
      const kids = [];
      if (this.aligned(q)) nd.ch.forEach((c, i) => {
        const cn = this.nodes[c];
        const r = this.p[q][i];
        if (r === undefined || !cn || !cn.l0) return;
        kids.push([cn, r]);
      });
      const old = this.x[q] && this.x[q].stale; // it had changed since it got its name
      const named = (name || old) && kids.length ? kids[0][0] : this.k[q] === "set" && kids.length > 1 ? kids[1][0] : null;
      kids.sort((a, b) => a[0].l0 - b[0].l0 || a[0].c0 - b[0].c0);
      let at = [nd.l0, nd.c0];
      for (const [cn, r] of kids) {
        if (cn.l0 < at[0] || (cn.l0 === at[0] && cn.c0 < at[1])) continue;
        const before = between(lines, at, [cn.l0, cn.c0]);
        put(before);
        let src = slice(lines, cn);
        let star = null;
        if (cn.kind === "star" && cn.ch.length) {
          const inner = this.nodes[cn.ch[0]];
          put(between(lines, [cn.l0, cn.c0], [inner.l0, inner.c0]));
          src = slice(lines, inner);
          star = inner;
        }
        const minus = nd.kind === "op" && ((nd.label === "**" && cn.id === nd.ch[0]) || (nd.label === "-" && nd.ch.length === 1)) && this.text(r).startsWith("-") && !before.endsWith("(");
        if (minus) put("(");
        if (cn === named) {
          if (r >= 0 && this.k[r] === "sub" && this.n[r] === cn.id && this.aligned(r) && depth < 6) walk(r, depth + 1, true);
          else put(src);
        } else if (r < 0) put(src);
        else if (this.k[r] === "const") put(src);
        else if (this.n[r] === (star ?? cn).id && depth < 6 && (INLINE.has(this.k[r]) || nd.kind === "raise")) walk(r, depth + 1);
        else if (["def", "import", "gen"].includes(this.k[r]) || (cn.kind === "genexp" && this.text(r) === "<generator>")) put(src);
        else chip(r, src);
        if (minus) put(")");
        if (star) put(between(lines, [star.l1, star.c1], [cn.l1, cn.c1]));
        at = [cn.l1, cn.c1];
      }
      put(between(lines, at, [nd.l1, nd.c1]));
    };
    walk(e, 0);
    const held = { quote: "" };
    if (out.some((p) => p.e === undefined && p.text.includes("\n"))) for (const p of out) if (p.e === undefined) p.text = flat(p.text, held);
    return out;
  }

  // The source of a statement on one line.
  brief(st) {
    const src = ["const", "name"].includes(st.kind) && st.l0 ? this.files[st.file].lines[st.l0 - 1].trim() : this.source(st); // as in a decorator
    const lines = src.split("\n");
    const code = lines.length > 5 ? lines[0] + " …" : flat(src);
    return code.length > 160 ? code.slice(0, 158) + " …" : code;
  }

  // The condition in a comprehension, or the filter(), that a value of this step went through.
  filter(step) {
    for (const { e } of step.path) {
      const c = this.c[e];
      if (["put", "yield"].includes(this.k[e]) && c >= 0 && this.k[c] === "test" && ["test", "call"].includes(this.node(c).kind) && this.isCondition(c)) return c;
    }
    return -1;
  }

  // The tests that let nothing through, if that is why something in this step came out empty:
  // [[test, how often, whether it was also something else that counts as False]], and whether something had
  // got through before.
  sieved(step) {
    for (const { e } of step.path) {
      const [left, more] = this.sieve(e);
      if (!left.length) continue;
      const out = [];
      for (const t of [...left].reverse()) {
        if (out.length >= 3 || out.some((o) => this.n[o[0]] === this.n[t])) continue;
        const same = left.filter((r) => this.n[r] === this.n[t]);
        out.push([t, same.length, !same.every((r) => this.alike(r, t))]);
      }
      return [out, more];
    }
    return null;
  }

  // The tests that let nothing through, if that is why e is empty, and whether something had got through before.
  sieve(e) {
    const empty = this.isEmpty(e);
    for (let [i, q] of [e, ...this.p[e]].entries()) {
      if (q < 0) continue;
      if (COMPS.includes(this.k[q])) {
        const left = this.isEmpty(q) ? (this.w[q] || []).filter((r) => r >= 0 && this.k[r] === "test") : [];
        if (left.length) return [left, false];
        continue;
      }
      for (let n = 0; empty && n < 20; n++) {
        const d = (this.w[q] || []).find((r) => r >= 0 && this.k[r] === "drop") ?? -1;
        if (d >= 0) {
          const last = this.p[d].lastIndexOf(-1);
          const left = this.p[d].slice(last + 1).filter((r) => this.k[r] === "test");
          if (left.length) return [left, last >= 0];
        }
        if (d >= 0 || !i || !COPIES.has(this.k[q]) || this.s[q] < 0) break;
        q = this.s[q];
      }
    }
    return [[], false];
  }

  // Whether nothing is in it, or it is what was asked for in case there is nothing.
  isEmpty(e) {
    const x = this.x[e], t = this.text(e);
    if (this.k[e] === "idle" || (x && x.el && !x.el.length)) return true;
    if (this.k[e] === "call" && ["next", "max", "min"].includes(this.node(e).label) && this.s[e] >= 0) return this.p[e].slice(2).includes(this.s[e]);
    return this.isText(e) ? t === "" : ["[]", "()", "{}", "set()", "frozenset()", "deque([])"].includes(t);
  }

  // Where the object came from that a value was read from: who sorted, picked or shared it. [{how, q, who}]
  origins(step, told = new Set()) {
    const out = [];
    const on = step.path.map((p) => p.e);
    const whole = (q) => (this.k[q] === "set" && this.w[q] && this.w[q][0] >= 0 ? this.w[q][0] : q); // for a, b in x
    const beside = on.flatMap((e) => this.p[e].filter((q) => q >= 0 && !on.includes(q)).map(whole)); // of these only what is shared
    // What was changed there, and is in several places.
    for (const e of on) {
      const nd = this.node(e), k = this.k[e];
      let them, ch;
      if (k === "put" && nd.ch.length) [them, ch] = [this.w[e] || [], nd.ch[0]];
      else if (k === "set" && this.p[e].length > 1 && nd.ch.length > 1) [them, ch] = [[this.twin(this.p[e][1])], nd.ch[1]];
      else if (k === "op" && ["is", "is not"].includes(nd.label)) [them, ch] = [this.p[e].map((q) => this.twin(q)), nd.ch[0]];
      else continue;
      const t = them.find((q) => q >= 0 && this.shares(q)) ?? -1;
      if (t < 0 || told.has(t) || ["self", "cls"].includes(this.source(this.nodes[ch]))) continue;
      told.add(t);
      out.push({ how: this.k[t] === "alias" ? "alias" : this.k[t] === "twin" ? "twin" : "class", q: t, who: this.source(this.nodes[ch]).replace(/\s+/g, " ") });
    }
    for (const e of [...on, ...beside]) {
      const k = this.k[e];
      const aside = beside.includes(e);
      if (!["sub", "attr", "call", "iter"].includes(k) || (k === "call" && aside)) continue;
      const moved = k === "sub" && this.s[e] >= 0 ? (this.w[e] || []).find((q) => q >= 0 && this.k[q] === "mut") : undefined;
      if (moved !== undefined && !aside && !told.has(moved)) {
        told.add(moved);
        out.push({ how: "moved", q: moved, who: this.source(this.node(e)).replace(/\s+/g, " ") });
      }
      this.p[e].forEach((q, i) => {
        if ((i === 0) === (k === "call") || i >= this.node(e).ch.length) return;
        let who = this.nodes[this.node(e).ch[i]];
        // a.b.c: b may always have been there, and a have been picked.
        for (let n = 0; n < 4 && q >= 0; n++) {
          const [how, o] = this.origin(q);
          if (how) {
            if (this.node(o).stmt === this.node(e).stmt) break; // the step shows it
            if (!told.has(o) && (how === "alias" || (k !== "call" && !aside)) && !["self", "cls"].includes(this.source(who))) {
              told.add(o);
              out.push({ how, q: o, who: this.source(who).replace(/\.(items|values|keys)\(\)$/, "").replace(/\s+/g, " ") });
            }
            break;
          }
          if (!["sub", "attr"].includes(this.k[q]) || !this.p[q].length || !this.node(q).ch.length) break;
          who = this.nodes[this.node(q).ch[0]];
          q = this.p[q][0];
        }
      });
    }
    return out.slice(0, 2);
  }

  shares(q) {
    return this.k[q] === "twin" || this.k[q] === "alias" || !!(this.x[q] && this.x[q].class);
  }

  // The event that put this object in several places, if there is one.
  twin(q) {
    for (let i = 0; i < 8 && q >= 0 && !this.shares(q); i++) q = this.s[q];
    return q;
  }

  origin(q, deep = true) {
    let there = true, at = null; // whether it is still where sorting put it
    for (let n = 0; n < 40 && q >= 0; n++) {
      const k = this.k[q], x = this.x[q] || {};
      if (k === "alias" || (k === "sorted" && there && (at === null || at === (x.i ?? null)))) return [k, q];
      if (x.elsewhere || k === "put" || (k === "set" && this.p[q].length > 2)) there = false;
      if (k === "iter") at = x.i ?? null;
      if (k === "call" && CHOOSERS.has(this.node(q).label) && this.s[q] >= 0) return ["chosen", q];
      if (k === "set") {
        const t = this.s[q];
        if (t >= 0 && this.k[t] === "call" && CHOOSERS.has(this.node(t).label)) return ["chosen", t];
        const c = this.c[q];
        if (t >= 0 && this.isCondition(c) && !this.asserts(c) && this.node(c).l0 !== this.node(q).l0) return ["set", q];
        if (deep && this.w[q] && this.w[q][0] >= 0) {
          // a, b = something: how was the something chosen?
          const r = this.origin(this.w[q][0], false);
          if (r[0]) return r;
        }
      }
      if (k === "call" && ["items", "values", "keys"].includes(this.node(q).label) && this.p[q].length) {
        q = this.p[q][0];
        if (q >= 0 && this.k[q] === "attr" && this.s[q] < 0) break;
        continue;
      }
      q = this.s[q];
    }
    return ["", -1];
  }

  // Whether a call is of a function or class of the program itself.
  isOurs(e) {
    for (let i = 0, q = this.p[e][0] ?? -1; i < 20 && q >= 0; i++, q = this.s[q]) if (this.k[q] === "def") return true;
    return false;
  }

  // Whether there is more to a call than the constants it was given.
  isOpaque(e) {
    if ((this.w[e] || []).some((q) => q >= 0 && this.k[q] === "drop")) return false; // a generator of the program itself
    if (PLAIN_CALLS.has(this.node(e).label) || this.node(e).label[0] === "_" || this.isOurs(e)) return false;
    const given = this.p[e].slice(1).filter((q) => q >= 0);
    return !given.length || !given.every((q) => this.isConstant(q) && this.k[q] !== "def" && this.k[q] !== "import");
  }

  // Where a step ends in something that its statement, cut short, does not show: [before, piece, after].
  excerpt(step) {
    let { e, a, b } = step.path[step.path.length - 1];
    if (this.k[e] !== "const") return null;
    const nd = this.node(e);
    let text = this.text(e);
    if (this.t[e] !== 1 || b === Infinity || (!text.includes("\n") && text.length <= 60)) {
      const st = this.nodes[nd.stmt];
      if (st.l1 - st.l0 <= 4 || nd.l0 === st.l0 || nd.l0 !== nd.l1) return null;
      text = this.files[nd.file].lines[nd.l0 - 1];
      [a, b] = [nd.c0, nd.c1];
    }
    let lo = text.lastIndexOf("\n", a - 1) + 1;
    if (a === 0) lo = 0;
    let hi = text.indexOf("\n", a);
    if (hi < 0) hi = text.length;
    b = Math.min(b, hi);
    lo = Math.max(lo, a - 40);
    hi = Math.min(hi, b + 40);
    if (!text.slice(a, b).trim()) return null;
    const line = a ? text.lastIndexOf("\n", a - 1) + 1 : 0;
    const end = text.indexOf("\n", a);
    const before = text.slice(line, lo).trim() ? "…" + text.slice(lo, a) : text.slice(lo, a).trimStart();
    return [before, text.slice(a, b), text.slice(b, hi).trimEnd() + (text.slice(hi, end < 0 ? text.length : end).trim() ? "…" : "")];
  }

  // What was computed on the way inside a statement, where the statement's own line does not show it.
  inner(step) {
    const root = step.root;
    if (["iter", "exc", "raise"].includes(this.k[root])) return [];
    const walked = new Set([root]);
    if (!["sub", "attr"].includes(this.node(root).kind)) walked.delete(root), this.pieces(root, walked);
    const sieved = this.sieved(step);
    if (sieved) for (const [t] of sieved[0]) walked.add(this.p[t][0]); // that these were False is said already
    const out = [];
    for (const { e, made } of step.path) {
      if (!made || walked.has(e) || !["op", "call", "bool", "ifexp", "sub"].includes(this.k[e]) || !this.node(e).l0) continue;
      const vals = this.pieces(e, walked).filter((q) => q.e !== undefined);
      const t = this.text(e);
      if (vals.length && !t.startsWith("range(") && !(this.k[e] === "call" && vals.length === 1 && this.text(vals[0].e) === t)) out.push(e);
    }
    return out.slice(0, 3);
  }

  // Whether an event's operands correspond one by one to the pieces of its source.
  aligned(e) {
    const nd = this.node(e);
    const k = this.k[e];
    if (k === "bool") return true; // the operands after the last one shown were never looked at
    if (this.p[e].length !== nd.ch.length || (k === "print" && this.p[e][0] >= 0)) return false; // the latter by a csv.writer
    if (k === "op" || k === "bool" || k === "fstring" || k === "format" || k === "exc") return true;
    return ALIGNED[k] === nd.kind || (k === "test" && nd.kind !== "case");
  }

  // Whether a statement is in the loop that c is a round of. What comes after a loop can depend on its last round.
  within(st, c) {
    const loop = this.node(c);
    return loop.kind !== "for" || st.l0 === loop.l0 || st.c0 > loop.c0;
  }

  // The rounds of an accumulation such as `total += x`, oldest first: [{e, prev, parts}].
  // Whether these are all of them is in `whole`.
  rounds(e, max = 5000) {
    const nd = this.node(e);
    const out = [];
    let cur = e;
    out.whole = !(this.d.thin || this.d.lost);
    while (cur >= 0) {
      if (out.length >= max) {
        out.whole = false;
        break;
      }
      const k = this.k[cur];
      if (k === "kept" || k === "now" || (["iter", "sub", "attr"].includes(k) && this.s[cur] >= 0 && out.length)) {
        cur = this.s[cur];
        continue;
      }
      if (this.node(cur).id !== nd.id) {
        out.whole = k !== "aug" || this.node(cur).label !== nd.label; // or another line changed it before
        break;
      }
      let prev = -1, own = [];
      if (k === "aug") {
        prev = this.p[cur][0];
        own = [this.p[cur][1]];
        if (own[0] < 0) break; // not kept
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
        if (this.w[i]) for (const r of this.w[i]) go(r, (this.k[r] === "whole" || this.k[r] === "fed") && !copied ? 1 : 0);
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
      const k = this.k[i];
      const whole = nd.id === st.id ? nodeKind(nd.kind) === k : k === "param" || (k === "exc" && nd.kind !== "raise") || (st.kind === "expr" && st.ch[0] === nd.id && (k === "call" || k === "print"));
      if (whole) out.push(i);
    }
    return out;
  }
}

const ALIGNED = {
  set: "set", aug: "aug", ret: "return", iter: "for", call: "call", print: "call", put: "call", attr: "attr", sub: "sub", slice: "slice",
  tuple: "tuple", list: "list", set_: "set", dict: "dict", ifexp: "ifexp", raise: "raise", assert: "assert", exc: "call", mut: "del",
};
const INLINE = new Set(["op", "bool", "format", "fstring", "ifexp", "tuple", "list", "set", "dict", "str"]);

function nodeKind(k) {
  return { set: "set", aug: "aug", return: "ret", if: "test", while: "test", for: "iter", call: "call" }[k] ?? k;
}

// Decimal('1.50') as 1.50
const plain = (text) => (text.startsWith("Decimal('") ? text.slice(9, -2) : text);
const number = (text) => (text === "True" ? 1 : text === "False" ? 0 : /^\s*[-+]?(\d|\.\d)(?![xXbBoO])/.test(plain(text)) ? Number(plain(text)) : NaN); // True counts as 1 in a sum

// Source on one line, without the comments. For one in pieces, `held` keeps the quotes that are still open.
function flat(src, held) {
  if (!src.includes("\n") && !held) return src;
  if (held || /#|"""|'''/.test(src)) {
    let out = "", quote = held ? held.quote : "";
    for (let i = 0; i < src.length; ) {
      let c = src[i];
      if (quote) {
        if (c === "\\") c = src.slice(i, i + 2);
        else if (src.startsWith(quote, i)) [c, quote] = [quote, ""];
        else if (c === "\n") {
          out += "\\n";
          i++;
          continue;
        }
      } else if (c === '"' || c === "'") c = quote = src.startsWith(c.repeat(3), i) ? c.repeat(3) : c;
      else if (c === "#") {
        const end = src.indexOf("\n", i);
        i = end < 0 ? src.length : end;
        continue;
      }
      out += c;
      i += c.length;
    }
    src = out;
    if (held) held.quote = quote;
  }
  return src.replace(/\s*\n\s*/g, " ");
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

const cut = (line, a, b) => (line === undefined ? "" : line.slice(a, b));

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

if (typeof module !== "undefined") module.exports = { Trace, lineOf, lineStarts, real };
