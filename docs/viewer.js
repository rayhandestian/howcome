/* Built by tools/build_site.py from howcome/viewer. */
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

// Draws a trace: the printout, the trail, the program and what it read.
// mount(element, data, options) returns {explain(outIndex, position), clear(), destroy()}.

const KEYWORDS = new Set(
  "and as assert async await break class continue def del elif else except finally for from global if import in is lambda match case nonlocal not or pass raise return try while with yield None True False".split(" "),
);
const PAGE = 1500;

function h(tag, attrs, ...kids) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs ?? {})) {
    if (v === false || v == null) continue;
    if (k.startsWith("on")) el.addEventListener(k.slice(2), v);
    else if (k === "class") el.className = v;
    else el.setAttribute(k, v === true ? "" : v);
  }
  for (const c of kids.flat(Infinity)) if (c != null && c !== false) el.append(typeof c === "string" ? real(c) : c);
  return el;
}

const plural = (n, one, many = one + "s") => `${n.toLocaleString("en")} ${n === 1 ? one : many}`;
const ordinal = (n) => n + (n % 100 > 10 && n % 100 < 14 ? "th" : (["th", "st", "nd", "rd"][n % 10] ?? "th"));

function mount(root, data, options = {}) {
  const T = new Trace(data);
  const still = matchMedia("(prefers-reduced-motion: reduce)");
  root.classList.add("hc");
  root.textContent = "";

  // -- the frame of the page

  const hint = h("span", { class: "hint" }, "Click any word");
  const outTabs = h("div", { class: "tabs" });
  const paper = h("div", { class: "paper", tabindex: 0, role: "group", "aria-label": "What the program printed. Use the arrow keys to move and Enter to ask." });
  const outPane = h("section", { class: "pane out" }, h("div", { class: "bar" }, h("h2", {}, "It printed"), outTabs, hint), h("div", { class: "scroll" }, paper));
  const trail = h("section", { class: "pane trail", "aria-live": "polite", "aria-label": "How come", tabindex: -1 });
  const codeTabs = h("div", { class: "tabs" });
  const listing = h("div", { class: "listing", tabindex: 0, role: "group", "aria-label": "The program. Use the up and down arrow keys to move between lines and Enter to ask what a line did." });
  const codePane = h("section", { class: "pane code" }, h("div", { class: "bar" }, h("h2", {}, "The program"), codeTabs), h("div", { class: "scroll" }, listing));
  const srcTabs = h("div", { class: "tabs" });
  const input = h("div", { class: "listing input", tabindex: 0, role: "group", "aria-label": "What the program read. Use the arrow keys to move between words and Enter to ask where one went." });
  const srcPane = h("section", { class: "pane src" }, h("div", { class: "bar" }, h("h2", {}, "It read"), srcTabs), h("div", { class: "scroll" }, input));
  const wires = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  wires.setAttribute("class", "wires");
  wires.setAttribute("aria-hidden", "true");
  const right = h("div", { class: "right" }, codePane, srcPane);
  const grid = h("div", { class: "grid" }, outPane, trail, right);
  root.append(grid, wires);

  const S = { out: 0, file: 0, src: -1, token: null, path: null, steps: [], closure: null, forward: null, line: null, hover: null, open: new Set() };
  // Arguments are shown if the program looked at them.
  const wasRead = new Set(T.x.map((x) => (x && x.in ? x.in[0] : -1)));
  const shownSources = T.sources.map((s, i) => i).filter((i) => T.sources[i].text && T.sources[i].name !== "program name" && (wasRead.has(i) || !/^argument/.test(T.sources[i].name)));
  if (!shownSources.length) srcPane.hidden = true;
  else S.src = shownSources.find((i) => !/^argument/.test(T.sources[i].name)) ?? shownSources[0];
  const crash = T.outs.findIndex((o) => o.name === "error");
  if (crash >= 0) S.out = crash; // the first thing to ask about
  const oneColumn = matchMedia("(max-width: 700px)");
  if (!T.outs.length) T.outs.push({ name: "stdout", text: "", at: [], evs: [], starts: [0] });

  // -- the printout

  const outName = (n) => ({ stdout: "screen", stderr: "errors", error: "crash" })[n] ?? n;

  function drawOut() {
    outTabs.textContent = "";
    if (T.outs.length > 1)
      T.outs.forEach((o, i) =>
        outTabs.append(h("button", { class: o.name === "error" ? "bad" : null, "aria-pressed": String(i === S.out), onclick: () => ((S.out = i), drawOut(), paint()) }, outName(o.name))),
      );
    const o = T.outs[S.out];
    paper.textContent = "";
    paper.classList.toggle("crash", o.name === "error");
    const n = o.text.endsWith("\n") ? o.starts.length - 1 : o.starts.length;
    if (!o.text) paper.append(h("p", { class: "empty" }, "The program printed nothing."));
    let i = 0;
    const more = () => {
      const f = document.createDocumentFragment();
      const end = Math.min(n, i + PAGE);
      for (; i < end; i++) f.append(outLine(o, i));
      paper.querySelector(".more")?.remove();
      paper.append(f);
      if (i < n) paper.append(h("button", { class: "more", onclick: more }, `Show ${Math.min(PAGE, n - i).toLocaleString("en")} more of ${n.toLocaleString("en")} lines`));
    };
    drawOut.until = (line) => {
      while (i <= line && i < n) more();
    };
    if (o.text) more();
  }

  function outLine(o, i) {
    const el = h("div", { class: "l" });
    el.dataset.i = i;
    el.textContent = real(lineText(o, i)) || "\u200b";
    return el;
  }

  const lineText = (o, i) => o.text.slice(o.starts[i], i + 1 < o.starts.length ? o.starts[i + 1] - 1 : undefined);

  // Redraws one line with the given marks: [a, b, class] in positions of the whole text.
  function markLine(o, el, marks) {
    const i = +el.dataset.i;
    const from = o.starts[i], t = lineText(o, i);
    if (!marks.length) {
      if (el.firstElementChild) el.textContent = real(t) || "\u200b";
      return;
    }
    fillMarked(el, t, marks.map(([a, b, c]) => [a - from, b - from, c]));
  }

  function fillMarked(el, t, marks) {
    el.textContent = "";
    const cuts = new Set([0, t.length]);
    for (const [a, b] of marks) {
      if (a > 0 && a < t.length) cuts.add(a);
      if (b > 0 && b < t.length) cuts.add(b);
    }
    const at = [...cuts].sort((a, b) => a - b);
    for (let i = 0; i + 1 < at.length; i++) {
      const cls = [...new Set(marks.filter(([a, b]) => a <= at[i] && b >= at[i + 1]).map((m) => m[2]))];
      const s = t.slice(at[i], at[i + 1]);
      el.append(cls.length ? h("mark", { class: cls.join(" ") }, s) : real(s));
    }
    if (!t) el.append("\u200b");
  }

  function posAt(ev) {
    let node, off;
    if (document.caretPositionFromPoint) {
      const p = document.caretPositionFromPoint(ev.clientX, ev.clientY);
      if (!p) return -1;
      node = p.offsetNode;
      off = p.offset;
    } else if (document.caretRangeFromPoint) {
      const r = document.caretRangeFromPoint(ev.clientX, ev.clientY);
      if (!r) return -1;
      node = r.startContainer;
      off = r.startOffset;
    }
    const el = (node?.nodeType === 3 ? node.parentElement : node)?.closest?.(".l");
    if (!el || node.nodeType !== 3) return { el: null, pos: -1 };
    let n = off;
    const w = document.createTreeWalker(el, NodeFilter.SHOW_TEXT);
    while (w.nextNode() && w.currentNode !== node) n += w.currentNode.length;
    // The caret sits between characters; take the character that is under the pointer.
    const r = document.createRange();
    if (off > 0) {
      r.setStart(node, off - 1);
      r.setEnd(node, off);
      const b = r.getBoundingClientRect();
      if (ev.clientX < b.right && ev.clientX >= b.left) n--;
      else if (off >= node.length && ev.clientX > b.right + 2) return { el, pos: -1 };
    }
    return { el, pos: REAL.size ? [...el.textContent.slice(0, n + 1)].length - 1 : n };
  }

  function outPos(ev) {
    const { el, pos } = posAt(ev);
    if (!el || pos < 0 || !paper.contains(el)) return -1;
    return T.outs[S.out].starts[+el.dataset.i] + pos;
  }

  let frame = 0;
  paper.addEventListener("pointermove", (ev) => {
    if (ev.pointerType === "touch") return;
    cancelAnimationFrame(frame);
    frame = requestAnimationFrame(() => {
      const p = outPos(ev);
      const t = p < 0 ? null : T.token(S.out, p);
      if (t?.a === S.hover?.a && t?.b === S.hover?.b) return;
      S.hover = t;
      paper.classList.toggle("can", !!t);
      paintOut();
    });
  });
  paper.addEventListener("pointerleave", () => {
    cancelAnimationFrame(frame);
    if (S.hover) {
      S.hover = null;
      paintOut();
    }
  });
  paper.addEventListener("click", (ev) => {
    if (String(getSelection())) return;
    const p = outPos(ev);
    if (p >= 0) explain(S.out, p, true);
  });
  paper.addEventListener("keydown", (ev) => {
    const d = { ArrowRight: 1, ArrowLeft: -1 }[ev.key];
    const o = T.outs[S.out];
    if (d) {
      let p = S.hover ? (d > 0 ? S.hover.b : S.hover.a - 1) : S.token?.out === S.out ? (d > 0 ? S.token.b : S.token.a - 1) : d > 0 ? 0 : o.text.length - 1;
      let t = null;
      while (p >= 0 && p < o.text.length && !(t = T.token(S.out, p))) p += d;
      if (t) {
        S.hover = t;
        paintOut();
        reveal(paper.querySelector("mark.hover"));
      }
      ev.preventDefault();
    } else if (ev.key === "Enter" && S.hover) {
      explain(S.out, S.hover.a, true);
      ev.preventDefault();
    } else if (ev.key === "Escape") clear();
  });

  function paintOut() {
    const o = T.outs[S.out];
    const marks = [];
    if (S.forward) for (const [a, b, l] of S.forward.outs[S.out] ?? []) marks.push([a, b, l === 2 ? "got" : "maybe"]);
    for (const [a, b] of S.shown?.[S.out] ?? []) marks.push([a, b, "came"]);
    if (S.token && S.token.out === S.out) marks.push([S.token.a, S.token.b, "asked"]);
    if (S.hover) marks.push([S.hover.a, S.hover.b, "hover"]);
    const fresh = !S.path && !S.forward && !S.line;
    if (fresh) for (const t of tips()) if (t.out === S.out) marks.push([t.a, t.b, "try"]);
    hint.hidden = !fresh;
    const by = new Map();
    for (const m of marks) {
      for (let i = lineOf(o.starts, m[0]); i < o.starts.length && o.starts[i] < m[1]; i++) {
        if (!by.has(i)) by.set(i, []);
        by.get(i).push(m);
      }
    }
    for (const el of paper.querySelectorAll(".l")) markLine(o, el, by.get(+el.dataset.i) ?? []);
  }

  // -- the program

  // Comments and keywords of a file: per line a list of [a, b, class].
  function tint(f) {
    if (f.tint) return f.tint;
    const out = (f.tint = f.lines.map(() => []));
    const starts = lineStarts(f.text);
    const re = /(#[^\n]*)|(?:\b[rbfuRBFU]{1,2})?(?:"""[^]*?(?:"""|$)|'''[^]*?(?:'''|$)|"(?:[^"\\\n]|\\.)*"|'(?:[^'\\\n]|\\.)*')|([A-Za-z_]\w*)/g;
    for (const m of f.text.matchAll(re)) {
      const c = m[1] ? "com" : m[2] && KEYWORDS.has(m[2]) ? "kw" : null;
      if (!c) continue;
      const l = lineOf(starts, m.index);
      out[l].push([m.index - starts[l], m.index - starts[l] + m[0].length, c]);
    }
    return out;
  }

  function drawCode() {
    codeTabs.textContent = "";
    const files = T.files.map((f, i) => i).filter((i) => T.files[i].text);
    if (files.length > 1)
      for (const i of files) codeTabs.append(h("button", { "aria-pressed": String(i === S.file), onclick: () => ((S.file = i), drawCode(), paint()) }, T.files[i].name.split("/").pop()));
    listing.textContent = "";
    const f = T.files[S.file];
    if (!f) return;
    const cold = new Set(f.cold ?? []);
    const lines = f.lines.at(-1) === "" ? f.lines.slice(0, -1) : f.lines;
    lines.forEach((t, i) => {
      const code = h("span", { class: "t" });
      const row = h("div", { class: "row" + (cold.has(i + 1) ? " cold" : "") }, h("button", { class: "no", tabindex: -1, "aria-label": `Line ${i + 1}` }, String(i + 1)), h("span", { class: "tag" }), code);
      row.dataset.l = i + 1;
      listing.append(row);
    });
  }

  listing.addEventListener("click", (ev) => {
    const row = ev.target.closest(".row");
    if (!row || String(getSelection())) return;
    askLine(S.file, +row.dataset.l);
  });

  listing.addEventListener("keydown", (ev) => {
    const d = { ArrowDown: 1, ArrowUp: -1 }[ev.key];
    if (d) {
      S.cursor = Math.min(listing.children.length, Math.max(1, (S.cursor ?? S.line?.line ?? 1 - d) + d));
      paintCode();
      reveal(listing.children[S.cursor - 1]);
      ev.preventDefault();
    } else if (ev.key === "Enter" && S.cursor) askLine(S.file, S.cursor);
    else if (ev.key === "Escape") clear();
  });
  listing.addEventListener("blur", () => {
    S.cursor = null;
    paintCode();
  });

  function paintCode() {
    const f = T.files[S.file];
    if (!f) return;
    const m = S.closure?.lines[S.file];
    const tags = new Map(), spans = new Map();
    S.steps.forEach((s, i) => {
      if (s.kind === "input") return;
      const nd = T.node(s.root);
      if (nd.file !== S.file) return;
      if (!tags.has(nd.l0)) tags.set(nd.l0, []);
      tags.get(nd.l0).push(i + 1);
      for (let l = nd.l0; l <= nd.l1; l++) {
        if (!spans.has(l)) spans.set(l, []);
        spans.get(l).push([l === nd.l0 ? nd.c0 : 0, l === nd.l1 ? nd.c1 : 1e9, (s.because ? "why" : "came") + (S.active === i ? " now" : "")]);
      }
    });
    listing.classList.toggle("lit", !!(S.closure || S.forward || S.line));
    for (const row of listing.children) {
      const l = +row.dataset.l;
      const lev = S.forward ? S.forward.lines?.[S.file]?.get(l) : m?.get(l);
      row.classList.toggle("main", lev === 2);
      row.classList.toggle("side", lev === 1);
      row.classList.toggle("here", S.line?.file === S.file && S.line.line === l);
      row.classList.toggle("cursor", S.cursor === l);
      const t = f.lines[l - 1] ?? "";
      const marks = [...(tint(f)[l - 1] ?? [])];
      for (const [a, b, c] of spans.get(l) ?? []) marks.push([a, Math.min(b, t.length), c]);
      const ind = t.length - t.trimStart().length;
      fillMarked(row.lastChild, t, marks.map(([a, b, c]) => [Math.max(a, ind), b, c]));
      const tag = row.children[1];
      const ns = tags.get(l);
      tag.textContent = ns ? (ns.length > 2 ? `${ns[0]}…` : ns.join(" ")) : "";
    }
  }

  // -- what it read

  function drawSrc() {
    srcTabs.textContent = "";
    if (S.src < 0) return;
    if (shownSources.length > 1)
      for (const i of shownSources) srcTabs.append(h("button", { "aria-pressed": String(i === S.src), onclick: () => ((S.src = i), drawSrc(), paint()) }, T.sources[i].name.split("/").pop()));
    else srcTabs.append(h("span", { class: "only" }, T.sources[S.src].name));
    input.textContent = "";
    const s = T.sources[S.src];
    const n = s.text.endsWith("\n") ? s.starts.length - 1 : s.starts.length;
    let i = 0;
    const more = () => {
      const f = document.createDocumentFragment();
      const end = Math.min(n, i + PAGE);
      for (; i < end; i++) {
        const row = h("div", { class: "row" }, h("span", { class: "no" }, String(i + 1)), h("span", { class: "t l" }));
        row.lastChild.dataset.i = i;
        row.lastChild.textContent = real(lineText(s, i)) || "\u200b";
        f.append(row);
      }
      input.querySelector(".more")?.remove();
      input.append(f);
      if (i < n) input.append(h("button", { class: "more", onclick: () => (more(), paintSrc()) }, `Show more of ${n.toLocaleString("en")} lines`));
    };
    drawSrc.until = (line) => {
      while (i <= line && i < n) more();
    };
    more();
  }

  input.addEventListener("click", (ev) => {
    if (String(getSelection())) return;
    const { el, pos } = posAt(ev);
    if (!el || pos < 0) return;
    const s = T.sources[S.src];
    const p = s.starts[+el.dataset.i] + pos;
    const w = p < s.text.length ? wordAt(s.text, p, 0, s.text.length) : null;
    if (w) askInput(S.src, w[0], w[1]);
  });

  input.addEventListener("keydown", (ev) => {
    const d = { ArrowRight: 1, ArrowLeft: -1 }[ev.key];
    if (d) {
      const t = T.sources[S.src].text;
      let p = S.word ? (d > 0 ? S.word[1] : S.word[0] - 1) : S.from?.src === S.src ? (d > 0 ? S.from.b : S.from.a - 1) : d > 0 ? 0 : t.length - 1;
      while (p >= 0 && p < t.length && /\s/.test(t[p])) p += d;
      if (p >= 0 && p < t.length) {
        S.word = wordAt(t, p, 0, t.length);
        drawSrc.until(lineOf(T.sources[S.src].starts, p));
        paintSrc();
        reveal(input.querySelector("mark.hover"));
      }
      ev.preventDefault();
    } else if (ev.key === "Enter" && S.word) askInput(S.src, ...S.word);
    else if (ev.key === "Escape") clear();
  });
  input.addEventListener("blur", () => {
    S.word = null;
    paintSrc();
  });

  function paintSrc() {
    if (S.src < 0) return;
    const s = T.sources[S.src];
    const marks = [];
    for (const [a, b, l] of S.closure?.inputs.get(S.src) ?? []) marks.push([a, b, l === 2 ? "read" : "maybe"]);
    S.steps.forEach((st, i) => {
      if (st.kind === "input" && st.input.src === S.src && st.input.a >= 0) {
        const { a, b } = st.path[0];
        marks.push([st.input.a + a, Math.min(st.input.b, st.input.a + b), "read now"]);
      }
    });
    if (S.from && S.from.src === S.src) marks.push([S.from.a, S.from.b, "asked"]);
    if (S.word) marks.push([...S.word, "hover"]);
    const by = new Map();
    for (const m of marks)
      for (let i = lineOf(s.starts, m[0]); i < s.starts.length && s.starts[i] < m[1]; i++) {
        if (!by.has(i)) by.set(i, []);
        by.get(i).push(m);
      }
    input.classList.toggle("lit", !!S.closure);
    for (const el of input.querySelectorAll(".l")) {
      const ms = by.get(+el.dataset.i) ?? [];
      markLine(s, el, ms);
      el.parentElement.classList.toggle("main", ms.some((m) => m[2] !== "maybe"));
      el.parentElement.classList.toggle("side", ms.some((m) => m[2] === "maybe"));
    }
  }

  // -- the trail

  // A value that can be asked about. A span, because a button would not wrap like the text around it.
  function chip(q, cls, onclick, text) {
    const press = (ev) => {
      if (ev.key !== "Enter" && ev.key !== " ") return;
      ev.preventDefault();
      onclick();
    };
    return h("span", { class: "chip " + (cls ?? ""), role: "button", tabindex: 0, onclick, onkeydown: press, title: "Ask how come" }, text ?? T.show(q));
  }

  function values(step, i, e = step.root) {
    // The statement, or a part of it, with its values filled in; the one that the next step explains is marked.
    const ps = T.pieces(e);
    const follow = nextOf(i);
    const out = [];
    let marked = false;
    let any = false;
    for (const p of ps) {
      if (p.e === undefined) {
        out.push(p.text);
        continue;
      }
      any = true;
      const on = !marked && leads(p.e, follow, step);
      marked ||= on;
      out.push(chip(p.e, on ? "on" : "", () => turn(i, p.e), p.text));
    }
    return { any, marked, el: h("code", { class: "vals" }, out) };
  }

  // The events that come after step i on the path.
  function nextOf(i) {
    const s = S.steps[i];
    const set = new Set(s.path.slice(1).map((p) => p.e));
    const n = S.steps[i + 1];
    if (n && !n.because) for (const p of n.path) set.add(p.e);
    return set;
  }

  function leads(q, follow, step) {
    if (q === step.root) return false;
    for (let i = 0; i < 60 && q >= 0; i++) {
      if (follow.has(q)) return true;
      if (T.k[q] !== "kept") return false;
      q = T.s[q];
    }
    return false;
  }

  const where = (nd) => (T.files.filter((f) => f.text).length > 1 ? `${T.files[nd.file].name.split("/").pop()} line ${nd.l0}` : `Line ${nd.l0}`);

  function condition(c, mixed) {
    // How a test is put into words. For a loop, `where` goes before the rest, and it is empty otherwise.
    const nd = T.node(c);
    if (T.k[c] === "caught") return { text: T.show(c, 90), tail: `was caught on line ${nd.l0}` };
    if (T.k[c] === "end") return { text: T.source(nd).replace(/\s+/g, " "), tail: T.text(c) === "0" ? "had nothing to go through" : `came to its end after ${plural(T.text(c), "round")}`, loop: true };
    if (nd.kind === "assert") return { text: "assert " + T.source(T.nodes[nd.ch[0]]).replace(/\s+/g, " "), tail: "held" };
    if (nd.kind === "call") return { text: T.source(nd).replace(/\s+/g, " "), tail: "let it through" }; // filter(), takewhile()
    if (T.asserts(c)) return { text: T.source(nd).replace(/\s+/g, " "), tail: "held" }; // pytest's version of one
    if (nd.kind === "case") return { text: "case " + T.source(nd), tail: "matched" };
    if (nd.kind === "match") return { text: "match " + T.source(nd).replace(/\s+/g, " "), tail: "found no case for it" };
    if (mixed) return { text: T.source(nd).replace(/\s+/g, " "), tail: "was not true" }; // it was not always the same
    return { text: T.source(nd).replace(/\s+/g, " "), tail: `${T.wasBool(c) ? "was" : "counted as"} ${T.text(c)}` };
  }

  // That something was not found where it was looked for, if e is about that.
  function missing(e, i) {
    const key = T.x[e] && T.x[e].absent ? T.asked(e)[1] : -1;
    if (key < 0) return "";
    const attr = T.node(e).label === "getattr";
    return h("p", { class: "note" }, attr ? "It has no " : "There is no ", chip(key, "", () => turn(i, key), T.show(key)), attr ? "" : T.x[e].gone ? " in it any more" : " in it", T.x[e].absent === 1 ? "." : [", but there is ", h("code", {}, T.x[e].absent), "."]);
  }

  // An error and its message. Of a long one, as pytest makes them, the first line.
  const said = (e) => T.show(e, 200).replace(/\n[^]*/, " …");

  function under(step, i, picked = -1) {
    // The conditions a step ran under, leaving out the one the trail is about to go through.
    const seen = new Set(S.steps.filter((s) => s.because).map((s) => s.path[0].e));
    const said = picked < 0 ? -1 : T.n[picked];
    const list = T.under(step.root);
    const st = T.nodes[T.node(step.root).stmt];
    const out = [];
    for (const c of list) {
      if (T.k[c] === "test" && T.node(c).l0 === st.l0 && T.node(c).c0 === st.c0) continue; // an assert that pytest took apart
      const k = T.k[c];
      if (k === "called") break;
      if (k === "iter") {
        if (T.node(c).l0 === T.node(step.root).l0) continue;
        if (T.round(c) !== null && T.within(st, c) && !out.some((o) => o.round)) out.push({ round: T.round(c), line: T.node(c).l0 });
      } else if (T.isCondition(c) && !seen.has(c) && T.n[c] !== said) out.push({ c });
      if (out.length >= 3) break;
    }
    // The nearest one, and what it was inside of; the failed tests of an elif before it say little.
    const conds = out.filter((o) => o.c !== undefined).filter((o, j) => !j || T.text(o.c) !== "False").slice(0, 2).map((o) => {
      const { text, tail } = condition(o.c);
      return h("p", { class: "because" }, T.isPast(o.c) ? "could have been skipped, but " : "only because ", chip(o.c, "why", () => turn(i, o.c, true), text), " " + tail);
    });
    const r = out.find((o) => o.round);
    return { conds, round: r && T.node(step.root).l0 !== r.line ? `round ${r.round} of the loop on line ${r.line}` : "" };
  }

  function rounds(step, i) {
    const e = step.path.find((p) => ["aug", "set"].includes(T.k[p.e]) && T.node(p.e).stmt === step.stmt)?.e;
    if (e === undefined) return null;
    if (S.steps.slice(0, i).some((s) => s.path.some((p) => T.k[p.e] === T.k[e] && T.n[p.e] === T.n[e]))) return null; // told above
    const rs = T.rounds(e);
    if (rs.length < 2) return null;
    const name = T.node(e).label;
    const head = T.k[e] === "aug" ? { "+": "Added up", "*": "Multiplied up" }[T.node(e).op] ?? "Built up" : "Built up";
    const next = nextOf(i);
    const row = (r, j) => {
      const own = r.own.filter((q) => T.k[q] !== "const");
      return h("tr", { class: r.own.some((q) => leads(q, next, step)) && r.e === e ? "this" : "" },
        h("td", {}, rs.whole ? String(j + 1) : ""),
        h("td", {}, (own.length ? own : r.own).map((q) => chip(q, "", () => turnRound(i, r.e, q)))),
        h("td", {}, T.show(r.e, 30)),
      );
    };
    const most = 8;
    const body = h("tbody", {}, rs.length <= most ? rs.map(row) : [...rs.slice(0, 3).map(row), h("tr", { class: "gap" }, h("td", { colspan: 3 }, h("button", { onclick: (ev) => { body.textContent = ""; body.append(...rs.slice(0, 2000).map(row)); wire(); } }, `${rs.length - 6} more`))), ...rs.slice(-3).map((r, j) => row(r, rs.length - 3 + j))]);
    return h("details", { class: "rounds", open: rs.length <= 12, ontoggle: wire },
      h("summary", {}, rs.whole ? `${head} in ${plural(rs.length, "step")}` : `${head}: the last ${plural(rs.length, "step")}`),
      h("table", {}, h("thead", {}, h("tr", {}, h("th", {}), h("th", {}, T.node(e).op ? { "+": "added" }[T.node(e).op] ?? "used" : "used"), h("th", {}, name || "value"))), body),
    );
  }

  function keptNote(step, i) {
    if (!step.kept || S.steps.slice(i + 1).some((s) => s.left && step.kept.includes(s.of))) return null;
    const by = new Map();
    for (const k of step.kept) {
      const g = T.c[k];
      if (g < 0) continue;
      const key = [T.n[k], T.n[g], T.v[g], T.wasBool(g)].join(":");
      if (!by.has(key)) by.set(key, { k, g, n: 0 });
      by.get(key).n++;
    }
    const told = new Set(); // one test can be the reason for several notes
    return [...by.values()].filter(({ g }) => !told.has(g) && told.add(g)).slice(0, 3).map(({ k, g, n }) => {
      const nd = T.node(k);
      const { text, tail } = condition(g);
      const name = nd.label ? h("code", {}, nd.label) : "it";
      if (nd.kind === "after" && T.k[g] === "test") return h("p", { class: "because" }, "the loop was left after this, because ", chip(g, "why", () => turn(i, g, true), text), ` ${tail} on ${where(T.node(g)).replace(/^Line/, "line")}`);
      return h("p", { class: "because" }, `${where(nd)} could have changed `, name, " after this, but ", chip(g, "why", () => turn(i, g, true), text), ` ${tail}${n > 1 ? `, ${n} times` : ""}`);
    });
  }

  function stepEl(step, i) {
    const li = h("li", { class: "step" + (step.because ? " cause" : "") + (step.kind === "input" ? " read" : ""), onpointerenter: () => point(i), onpointerleave: () => point(null) });
    li.dataset.i = i;
    const num = h("span", { class: "n" }, String(i + 1));
    if (step.kind === "input") {
      const s = T.sources[step.input.src];
      const p = step.path[0];
      if (step.input.a < 0) {
        li.append(num, h("p", { class: "at" }, `Read from ${s.name}`), h("code", { class: "vals" }, h("mark", { class: "read" }, T.show(p.e, 80))));
        return li;
      }
      const a = step.input.a + p.a, b = Math.min(step.input.b, step.input.a + p.b);
      const l = lineOf(s.starts, a);
      const t = lineText(s, l);
      const lo = a - s.starts[l], hi = Math.min(t.length, b - s.starts[l]);
      const from = Math.max(0, lo - 30), to = Math.min(t.length, Math.max(hi + 30, from + 60));
      const arg = /^argument/.test(s.name);
      li.append(num,
        h("p", { class: "at" }, arg ? `Given on the command line, ${s.name}` : `Read from ${s.name}, line ${l + 1}`),
        h("code", { class: "vals" }, from ? "…" : "", t.slice(from, lo), h("mark", { class: "read" }, t.slice(lo, hi) || "(empty)"), t.slice(hi, to), to < t.length ? "…" : ""),
      );
      return li;
    }
    const nd = T.node(step.root);
    const st = T.nodes[nd.stmt];
    const k = T.k[step.path[0].e];
    if (step.because) {
      const c = step.path[0].e;
      const { text, tail, loop } = condition(c);
      const { how, of } = T.reason(step, S.steps[i - 1]);
      const again = step.left && T.again(step.of) ? " again" : "";
      const about = of >= 0 ? T.node(step.left ? step.of : of) : null;
      const head = { left: about && [where(about), ` did not change it${again}, because`], out: ["The loop was left there, because"], end: ["Nothing ended it early, because"], fell: ["It came that far because"], absent: ["It was left out there, because"], picked: ["It was picked because"], past: about && [where(about), " could have been skipped, but"], ran: about && [where(about), " ran because"] }[how];
      li.append(num, h("p", { class: "at" }, head ?? "That happened because"));
      if (T.k[c] === "caught") li.append(h("p", { class: "cond" }, h("mark", { class: "why" }, text), " " + tail));
      else {
        const n = step.left ? T.often(S.steps.slice(0, i + 1), step) : how === "end" || how === "fell" ? T.times(c) : 1;
        const there = ` on ${where(nd).replace(/^Line/, "line")}`;
        li.append(h("p", { class: "cond" }, h("code", {}, text), loop ? there : "", " ", h("mark", { class: "why" }, tail), n > 1 ? `, ${n} times` : "", loop ? "" : there));
        const v = values(step, i);
        if (v.any && !["True", "False"].includes(v.el.textContent)) li.append(v.el);
      }
      li.append(...step.path.map(({ e }) => missing(e, i)));
      const z = T.broke(S.steps.slice(0, i), step);
      if (z >= 0) {
        const { text, tail } = condition(z);
        li.append(h("p", { class: "because" }, "after that the loop was left, because ", chip(z, "why", () => turn(i, z, true), text), ` ${tail} on ${where(T.node(z)).replace(/^Line/, "line")}`));
      }
      return li;
    }
    if (step.kind === "param") {
      const call = T.c[step.path[0].e];
      const by = call >= 0 && T.k[call] === "called" && T.node(call).l0 ? where(T.node(call)).replace(/^Line/, "line") : "";
      if (T.byDefault(step.path[0].e) && T.x[step.path[0].e].rest) li.append(num, h("p", { class: "at" }, `${where(nd)} has nothing for `, h("code", {}, nd.label), by ? `, because the call on ${by} gives nothing more` : ""));
      else if (T.byDefault(step.path[0].e)) li.append(num, h("p", { class: "at" }, `${where(nd)} has it as the default of `, h("code", {}, nd.label), by ? `, because the call on ${by} does not give it` : ""));
      else li.append(num, h("p", { class: "at" }, `${where(nd)} was given it as `, h("code", {}, nd.label), by ? `, by the call on ${by}` : ""));
      li.append(h("code", { class: "vals" }, `${nd.label} = `, chip(step.path[0].e, "on", () => {}, T.show(step.path[0].e))));
      const { conds } = under(step, i);
      li.append(...conds);
      return li;
    }
    const v = values(step, i);
    const f = T.filter(step);
    const u = under(step, i, f);
    const code = T.brief(st);
    li.append(num, h("p", { class: "at" }, where(nd), u.round ? h("span", { class: "round" }, `, ${u.round}`) : k === "iter" || T.k[step.root] === "iter" ? h("span", { class: "round" }, `, round ${T.round(step.root)}`) : ""), h("code", { class: "stmt" }, code));
    if (T.k[step.root] === "iter" || k === "iter") {
      const e = step.path[0].e;
      const name = T.k[e] === "iter" ? T.node(e).label : T.node(e).label || T.node(step.root).label;
      li.append(h("code", { class: "vals" }, `${name} = `, chip(e, "on", () => {}, T.show(e, 70))));
    } else if (k === "fell") {
      li.append(h("p", { class: "note" }, h("code", {}, nd.label + "()"), " came to its end without returning anything."));
    } else if (k === "idle") {
      const n = T.idles(step.path[0].e);
      li.append(h("p", { class: "note" }, `There was nothing to add${n > 1 ? `, ${n} times` : ""}.`));
    } else if (T.k[step.root] === "raise") {
      if (v.any) li.append(v.el);
    } else if (k === "str" && T.p[step.path[0].e][0] >= 0 && T.k[T.p[step.path[0].e][0]] === "exc" && ["sub", "attr", "call", "op"].includes(nd.kind)) {
      const x = T.p[step.path[0].e][0]; // its message, as a test runner shows it
      const w = values(step, i, x);
      li.append(h("code", { class: "vals" }, ...(w.any ? w.el.childNodes : [T.source(nd)]), h("i", {}, " raised "), h("mark", { class: "why" }, said(x))));
    } else if (k === "exc") {
      const w = v.any ? v.el : h("code", { class: "vals" }, T.source(nd));
      // Right after "ran because X was caught", X need not be said again.
      const again = S.steps[i - 1]?.because;
      if (!again) w.append(h("i", {}, " raised "), h("mark", { class: "why" }, said(step.path[0].e)));
      if (!again || w.textContent !== code) li.append(w);
    } else if (nd.kind === "sub" || nd.kind === "attr") {
      const e = step.path[0].e;
      if (!["mut", "put"].includes(k) && T.source(nd) !== T.show(e, 70)) li.append(h("code", { class: "vals" }, T.source(nd).replace(/\s+/g, " "), h("i", {}, " gave "), chip(e, "on", () => {}, T.show(e, 70))));
    } else if (v.any) {
      if (T.k[step.root] === "call" && nd.id !== nd.stmt && !v.marked) v.el.append(h("i", {}, " gave "), chip(step.root, "on", () => {}, T.show(step.root, 50)));
      li.append(v.el);
    } else if (k !== "const" && (nd.id !== nd.stmt || k === "call")) {
      const e = step.path[0].e;
      const t = T.source(nd).replace(/\s+/g, " ");
      if (t !== code && t.length < 90) li.append(h("code", { class: "vals" }, t, h("i", {}, " gave "), chip(e, "on", () => {}, T.show(e, 60))));
    }
    const sieved = T.sieved(step);
    if (sieved) {
      const [these, more] = sieved;
      const words = more ? "nothing more got through" : "nothing got through";
      const said = these.map(([g, n, mixed]) => {
        const { text, tail } = condition(g, mixed);
        const there = T.node(g).l0 === nd.l0 ? "" : ` on ${where(T.node(g)).replace(/^Line/, "line")}`;
        const by = chip(g, "why", () => turn(i, g, true), text);
        if (T.node(g).kind === "call") return [by, `${there} kept ${n > 1 ? `all ${n}` : "it"} out`]; // filter() and the like
        return [by, ` ${tail}${there}${n > 1 ? `, ${n} times` : ""}`];
      });
      if (T.node(these[0][0]).kind === "call") li.append(h("p", { class: "because" }, words, ": ", ...said[0]));
      else li.append(h("p", { class: "because" }, words, ", because ", ...said.flatMap((s, j) => (j ? [" and ", ...s] : s))));
    }
    let nothing = false;
    for (const [j, { e }] of step.path.entries()) {
      li.append(missing(e, i));
      const made = T.k[e] === "sub" ? T.s[e] : -1;
      if (made >= 0 && T.k[made] === "default" && T.n[made] === T.n[e] && T.p[e][1] >= 0) li.append(h("p", { class: "note" }, "There was no ", chip(T.p[e][1], "", () => turn(i, T.p[e][1]), T.show(T.p[e][1])), " in it, so that was made.")); // defaultdict
      const used = T.used(e, j ? step.path[j - 1].e : step.came);
      const comp = ["listcomp", "setcomp", "dictcomp"].includes(T.k[e]) && T.isEmpty(e) && used < 0;
      if (!sieved && !nothing && (comp || (T.x[e] && T.x[e].el && !T.x[e].el.length))) {
        li.append(h("p", { class: "note" }, "There was nothing to go through."));
        nothing = true;
      }
      if (used >= 0) li.append(h("p", { class: "note" }, "It was used up by then: ", where(T.node(used)).replace(/^Line/, "line"), " had gone through all of it."));
    }
    li.append(...origins(step, i));
    const mut = step.path.find((p) => T.k[p.e] === "mut");
    if (mut) {
      const { n, lines } = T.fills(mut.e);
      const what = T.x[mut.e] && T.x[mut.e].foreign ? "changes to it" : "changes of its size";
      if (n > 1 && !(T.x[mut.e] && T.x[mut.e].bytes)) li.append(h("p", { class: "note" }, `The last of ${n} ${what} by then, on ${lines.size > 1 ? "lines" : "line"} ${[...lines.keys()].sort((a, b) => a - b).join(", ")}.`));
    }
    const written = new Map(step.path.map(({ e, made }) => [e, T.written(e, made)]).filter(([, q]) => q >= 0));
    const inner = T.inner(step);
    for (const q of [...inner, ...[...written.keys()].filter((q) => !inner.includes(q))]) {
      if (written.has(q)) {
        const there = T.node(written.get(q));
        li.append(h("p", { class: "note" }, h("code", {}, T.show(written.get(q))), ` is written on ${where(there).replace(/^Line/, "line")}: `, h("code", {}, T.brief(T.nodes[there.stmt]))));
        continue;
      }
      const v = values(step, i, q);
      v.el.append(h("i", {}, " gave "), chip(q, "", () => turn(i, q), T.show(q, 50)));
      li.append(v.el);
    }
    const part = T.excerpt(step);
    if (part) li.append(h("code", { class: "vals" }, part[0], h("mark", { class: "came now" }, part[1]), part[2]));
    const kept = keptNote(step, i);
    if (kept) li.append(...kept);
    const r = rounds(step, i);
    if (r) li.append(r);
    li.append(...u.conds);
    if (f >= 0 && !S.steps.some((s) => s.because && s.path[0].e === f)) {
      const { text, tail } = condition(f);
      li.append(h("p", { class: "because" }, "picked because ", chip(f, "why", () => turn(i, f, true), text), " " + tail));
    }
    return li;
  }

  // Who sorted, picked or shared the object that a value was read from.
  function origins(step, i) {
    const told = new Set();
    for (const s of S.steps.slice(0, i)) T.origins(s, told);
    const next = S.steps[i + 1];
    const shown = (q) => next && !next.because && next.stmt === T.node(q).stmt; // that comes next
    return T.origins(step, told).filter(({ q }) => !shown(q)).map(({ how, q, who }) => {
      if (how === "class") {
        let made = T.s[q];
        while (made >= 0 && ["now", "kept", "twin"].includes(T.k[made])) made = T.s[made];
        const nd = T.node(made >= 0 ? made : q);
        return h("p", { class: "note" }, h("code", {}, who), " belongs to the class, and all its objects share it: ", where(nd).replace(/^Line/, "line"), ": ", chip(made, "", () => turn(i, made), T.brief(T.nodes[nd.stmt])));
      }
      const nd = T.node(q);
      const at = where(nd), name = h("code", {}, who);
      const code = chip(q, "", () => turn(i, q), T.brief(T.nodes[nd.stmt]));
      const c = how === "set" ? condition(T.c[q]) : null;
      return h("p", { class: "note" }, ...{
        sorted: [at, " put ", name, " there: ", code],
        chosen: [at, " chose ", name, ": ", code],
        set: c && [at, " set ", name, ": ", code, ", because ", chip(T.c[q], "why", () => turn(i, T.c[q], true), c.text), " " + c.tail],
        moved: [at, " moved it to ", name, ": ", code],
        twin: [name, " is in both: ", at.replace(/^Line/, "line"), " made a copy, but not of what is in it: ", code],
        alias: nd.kind === "param" ? [name, ` is the default on ${at.replace(/^Line/, "line")}, which was made once and is shared by all calls.`] : [name, " is shared: ", at.replace(/^Line/, "line"), " put the same one in several places: ", code],
      }[how]);
    });
  }

  function drawTrail(jump) {
    const held = trail.contains(document.activeElement);
    const top = trail.querySelector(".scroll")?.scrollTop ?? 0;
    writeTrail();
    if (!jump) trail.querySelector(".scroll").scrollTop = top;
    if (held) trail.focus({ preventScroll: true }); // what was pressed is gone now
  }

  function writeTrail() {
    trail.textContent = "";
    if (S.line) return drawLine();
    if (S.forward) return drawForward();
    if (!S.path) return drawWelcome();
    const t = S.token;
    const said = t ? T.outs[t.out].text.slice(t.a, t.b) : T.show(S.path[0].e, 60);
    trail.append(
      h("div", { class: "bar" }, h("h2", {}, "How come ", h("mark", { class: "asked" }, said.length > 34 ? said.slice(0, 32) + "…" : said), "?"), h("button", { class: "plain", onclick: clear }, "Clear")),
    );
    const ol = h("ol", { class: "steps" });
    const all = S.steps;
    const most = 24;
    const fold = new Map(S.all ? [] : T.runs(all).map(([a, b]) => [a + 2, b - 1]).filter(([a]) => !S.open.has(a)));
    let shown = 0, i = 0;
    for (; i < all.length && (S.all || shown < most); i++) {
      if (fold.has(i)) {
        const to = fold.get(i);
        const lines = [...new Set(all.slice(i, to + 1).map((s) => T.node(s.root).l0))].sort((a, b) => a - b);
        const from = i;
        const li = h("li", { class: "step fold" }, h("button", { class: "link", onclick: () => { const els = all.slice(from, to + 1).map((s, j) => stepEl(s, from + j)); S.open.add(from); li.replaceWith(...els); els[0].querySelector(".chip")?.focus({ preventScroll: true }); wire(); } }, `${to - from + 1} more steps round ${lines.length === 1 ? "line" : "lines"} ${lines.join(", ")}`));
        ol.append(li);
        i = to;
        continue;
      }
      ol.append(stepEl(all[i], i));
      shown++;
    }
    const cut = i < all.length;
    trail.append(h("div", { class: "scroll", onscroll: wire }, gist(all), ol, cut ? h("button", { class: "more", onclick: () => ((S.all = true), drawTrail(), wire()) }, `${all.length - i} more steps`) : ending(all)));
  }

  trail.addEventListener("keydown", (ev) => {
    if (ev.key !== "Escape") return;
    clear();
    paper.focus();
  });

  // Where the trail ends, for the top of it.
  function gist(steps) {
    const last = steps.at(-1);
    if (!last || steps.length < 4 || S.all === undefined) return null;
    const down = () => trail.querySelector(".step:last-child")?.scrollIntoView({ block: "center", behavior: still.matches ? "auto" : "smooth" });
    if (last.kind !== "input" || last.input.a < 0) return null;
    const s = T.sources[last.input.src];
    const a = last.input.a + last.path[0].a, b = Math.min(last.input.b, last.input.a + last.path[0].b);
    const t = s.text.slice(a, b).trim();
    if (!t || t.includes("\n")) return null;
    return h("p", { class: "gist" }, "This trail ends at ", h("button", { onclick: down }, h("mark", { class: "read now" }, t.length > 30 ? t.slice(0, 28) + "…" : t)), /^argument/.test(s.name) ? ` in ${s.name}.` : ` in ${s.name}, line ${lineOf(s.starts, a) + 1}.`);
  }

  function ending(steps) {
    const last = steps.at(-1);
    if (!last) return null;
    if (last.kind === "input") return h("p", { class: "end" }, "That is where it came in.");
    const e = last.path.at(-1).e;
    if (T.k[e] === "const") {
      const nd = T.node(e), text = T.text(e), { a } = last.path.at(-1);
      const part = T.excerpt(last);
      // In a text of several lines, the line that it is on.
      const down = T.t[e] === 1 && text.split("\n").length - 1 === nd.l1 - nd.l0 ? text.slice(0, a).split("\n").length - 1 : 0;
      return h("p", { class: "end" }, h("code", {}, part ? part[1] : T.show(e, 40)), ` is written in the program, on line ${nd.l0 + down}.`);
    }
    if (T.k[e] === "argv") return h("p", { class: "end" }, "That came from the command line.");
    if (T.k[e] === "call" && T.isOpaque(e)) return h("p", { class: "end" }, "The trail ends here: howcome does not see inside ", h("code", {}, (T.node(e).label || "the call") + "()"), ".");
    return null;
  }

  function drawWelcome() {
    trail.append(
      h("div", { class: "bar" }, h("h2", {}, "How come?")),
      h("div", { class: "scroll welcome" },
        h("p", { class: "lead" }, "Click anything it printed."),
        h("p", {}, "You get the steps that made it, back to where it began. Every value in a step can be asked about too."),
        tips().length ? h("div", { class: "tips" }, h("p", {}, "Try"), tips().map((t) => h("button", { class: "chip", onclick: () => explain(t.out, t.a, true) }, T.outs[t.out].text.slice(t.a, t.b)))) : null,
        h("p", { class: "also" }, "It works from the other side as well: click a line of the program to see what it did, or a word in a file to see where it ended up."),
        data.lost ? h("p", { class: "also" }, "This run was too long to keep in full. Some trails will stop early.") : data.thin ? h("p", { class: "also" }, "This was a long run. Its main causes were kept, and some of the weaker ones were not.") : null,
      ),
    );
  }

  const tips = () => (S.tips ??= suggestions());

  function suggestions() {
    const out = [];
    const add = (oi, re, last) => {
      const text = T.outs[oi].text;
      const all = [...text.slice(-20000).matchAll(re)];
      for (const m of last ? all.reverse() : all) {
        const t = T.token(oi, Math.max(0, text.length - 20000) + m.index);
        if (t && t.b - t.a < 40 && !out.some((x) => x.out === t.out && x.a === t.a)) return out.push(t);
      }
    };
    T.outs.forEach((o, i) => {
      if (o.name === "error") add(i, /^\w[\w.]*(?=:|$)/gm, true);
    });
    const so = T.outs.findIndex((o) => o.name === "stdout");
    if (so >= 0) {
      add(so, /\d[\d.,]*/g, true);
      add(so, /[A-Za-z]{3,}/g, false);
      if (!out.length) add(so, /[^\s.]/g, true);
    }
    return out.slice(0, 3);
  }

  // -- asking

  function clear() {
    Object.assign(S, { token: null, path: null, steps: [], closure: null, shown: null, forward: null, line: null, from: null, all: false, active: null });
    S.open.clear();
    drawTrail(true);
    paint();
    options.onclear?.();
  }

  function explain(oi, pos, byHand) {
    const t = T.token(oi, pos);
    if (!t) return false;
    if (S.out !== oi) {
      S.out = oi;
      drawOut();
    }
    drawOut.until(lineOf(T.outs[oi].starts, t.a));
    S.open.clear();
    Object.assign(S, { token: t, line: null, forward: null, from: null, all: false, hover: null });
    follow(T.path(t.e, t.ea, t.eb));
    S.closure = T.closure(t.e, t.ea, t.eb);
    S.shown = T.shownIn(S.closure.mark);
    settle(byHand);
    options.onexplain?.(T.outs[oi].text.slice(t.a, t.b), t);
    return true;
  }

  function ask(e) {
    S.open.clear();
    Object.assign(S, { token: null, line: null, forward: null, from: null, all: false });
    follow(T.path(e));
    S.closure = T.closure(e);
    S.shown = T.shownIn(S.closure.mark);
    settle(true);
  }

  function follow(path) {
    S.path = path;
    S.steps = T.steps(path);
  }

  // Takes another turn at step i: explains q from there on.
  function turn(i, q, because) {
    const s = S.steps[i];
    const at = S.path.indexOf(s.path[0]);
    const own = new Set(s.path.map((p) => p.e));
    const head = S.path.slice(0, at + 1);
    // Keep the part of the step that leads up to the value that was clicked.
    if (!because) for (const p of s.path.slice(1)) if (p.e !== q && T.node(p.e).stmt === s.stmt && own.has(p.e) && holds(p.e, q)) head.push(p);
    const tail = T.path(q);
    if (because && tail.length) tail[0] = { ...tail[0], because: true };
    follow([...head, ...tail]);
    settle(false, i + 1);
  }

  function holds(p, q) {
    return T.p[p].includes(q);
  }

  function turnRound(i, e, q) {
    const s = S.steps[i];
    const at = S.path.indexOf(s.path[0]);
    follow([...S.path.slice(0, at), ...S.path.slice(at, at + 1), { e, a: 0, b: Infinity, made: true }, ...T.path(q)]);
    settle(false, i + 1);
  }

  function settle(top, from = 0) {
    // Show the file and the input that the trail visits.
    const input = S.steps.findLast((s) => s.kind === "input" && shownSources.includes(s.input.src));
    if (input && input.input.src !== S.src) {
      S.src = input.input.src;
      drawSrc();
    } else if (!input && S.closure) {
      const lit = [...S.closure.inputs.keys()].find((k) => shownSources.includes(k));
      if (lit !== undefined && !S.closure.inputs.has(S.src)) {
        S.src = lit;
        drawSrc();
      }
    }
    const files = S.steps.filter((s) => s.kind !== "input").map((s) => T.node(s.root).file);
    if (files.length && !files.includes(S.file)) {
      S.file = files[0];
      drawCode();
    }
    for (const a of S.open) if (a >= from && from) S.open.delete(a);
    drawTrail(!from);
    paint();
    lookAt();
    if (from) {
      const box = trail.querySelector(".scroll"), el = trail.querySelector(`.step[data-i="${from}"]`);
      if (el && !oneColumn.matches) {
        const r = el.getBoundingClientRect(), b = box.getBoundingClientRect();
        if (r.top < b.top || r.top > b.bottom - 90) box.scrollTop += r.top - b.top - b.height / 3;
      }
    } else if (top) bring();
    draw(from);
  }

  // On a phone the answer is above or below what was tapped.
  function bring(line) {
    if (!oneColumn.matches) return;
    const r = trail.getBoundingClientRect();
    if (line || r.top < 0 || r.top > innerHeight * 0.6) trail.scrollIntoView({ block: "start", behavior: still.matches ? "auto" : "smooth" });
  }

  const goBack = (text, el) => (oneColumn.matches ? h("button", { class: "plain", onclick: () => el()?.scrollIntoView({ block: "center" }) }, text) : null);

  function paint() {
    paintOut();
    paintCode();
    paintSrc();
    wire();
  }

  // Scrolls the listing and the input so that the marked places can be seen.
  function lookAt() {
    const mine = S.steps.filter((s) => s.kind !== "input" && T.node(s.root).file === S.file).map((s) => T.node(s.root).l0);
    if (mine.length) fit(codePane.querySelector(".scroll"), listing.children[Math.min(...mine) - 1], listing.children[Math.max(...mine) - 1], listing.children[mine[0] - 1]);
    const inp = S.steps.findLast((s) => s.kind === "input" && s.input.src === S.src && s.input.a >= 0);
    if (inp) {
      const l = lineOf(T.sources[S.src].starts, inp.input.a + inp.path[0].a);
      drawSrc.until(l);
      paintSrc();
      const row = input.children[l];
      fit(srcPane.querySelector(".scroll"), row, row, row);
    }
    const mk = paper.querySelector("mark.asked");
    if (mk) reveal(mk);
  }

  function fit(box, first, last, main) {
    if (!first || !box.clientHeight) return;
    const top = first.offsetTop, bottom = last.offsetTop + last.offsetHeight;
    const pad = 40;
    let to;
    if (bottom - top + pad <= box.clientHeight) {
      if (top >= box.scrollTop && bottom <= box.scrollTop + box.clientHeight) return;
      to = (top + bottom - box.clientHeight) / 2;
    } else to = main.offsetTop - box.clientHeight / 2;
    box.scrollTo({ top: Math.max(0, to), behavior: still.matches ? "auto" : "smooth" });
  }

  function reveal(el) {
    if (!el) return;
    const box = el.closest(".scroll");
    const r = el.getBoundingClientRect(), b = box.getBoundingClientRect();
    if (r.top < b.top || r.bottom > b.bottom) box.scrollTop += r.top - b.top - b.height / 2;
    if (r.left < b.left || r.right > b.right) box.scrollLeft += r.left - b.left - b.width / 3;
  }

  function point(i) {
    S.active = i;
    for (const p of wires.children) p.classList.toggle("now", +p.dataset.i === i);
    for (const m of listing.querySelectorAll("mark.now")) m.classList.remove("now");
    if (i == null) return;
    const s = S.steps[i];
    if (!s || s.kind === "input") return;
    const nd = T.node(s.root);
    if (nd.file !== S.file) return;
    const row = listing.children[nd.l0 - 1];
    for (const m of row?.querySelectorAll("mark.came, mark.why") ?? []) m.classList.add("now");
  }

  // -- asking from the other side

  function askLine(file, line) {
    const f = T.files[file];
    Object.assign(S, { token: null, path: null, steps: [], closure: null, shown: null, forward: null, from: null, line: { file, line, events: T.onLine(file, line), cold: (f.cold ?? []).includes(line) } });
    drawTrail(true);
    paint();
    bring(true);
  }

  function whyNot(file, line) {
    // The innermost block around a line that never ran whose own first line did.
    const f = T.files[file];
    const cold = new Set(f.cold);
    let best = null;
    for (const g of f.guards ?? []) {
      const [a, b, l] = g;
      if (a <= line && line <= b && !cold.has(l) && (!best || a >= best[0])) best = g;
    }
    if (!best) return null;
    const [, , l, how, src, kind] = best;
    const at = h("button", { class: "link", onclick: () => askLine(file, l) }, `line ${l}`);
    const code = h("code", {}, src);
    if (how === "true") return ["Because ", code, " on ", at, " was never true."];
    if (how === "false") return ["Because ", code, " on ", at, " was always true."];
    if (how === "round") return ["Because the loop on ", at, " had nothing to go through."];
    if (how === "call") return ["Because nothing called ", h("code", {}, src.replace(/^(async )?def /, "").replace(/\(.*$/s, "") + "()"), "."];
    if (how === "raise") return ["Because nothing raised what ", at, " catches."];
    if (how === "match") return ["Because ", code, " on ", at, " never matched."];
    return null;
  }

  function drawLine() {
    const { file, line, events, cold } = S.line;
    const src = (T.files[file].lines[line - 1] ?? "").trim();
    trail.append(h("div", { class: "bar" }, h("h2", {}, `Line ${line}`), goBack("Back to the line", () => listing.children[line - 1]), h("button", { class: "plain", onclick: clear }, "Clear")));
    const box = h("div", { class: "scroll welcome" }, h("code", { class: "stmt big" }, src));
    if (cold) {
      box.append(h("p", { class: "lead" }, "This line never ran."));
      const why = whyNot(file, line);
      if (why) box.append(h("p", {}, why));
    } else if (!events.length) {
      box.append(h("p", {}, src ? "Nothing this line did can be seen in the output." : "There is nothing on this line."));
    } else {
      box.append(h("p", { class: "lead" }, `It ran ${events.length === 1 ? "once" : plural(events.length, "time")} on the way to the output.`));
      const list = h("ol", { class: "runs" });
      const show = (from, to) =>
        events.slice(from, to).forEach((e) => {
          const ps = T.pieces(e);
          const val = T.k[e] === "param" ? [`${T.node(e).label} = `, chip(e, "", () => ask(e), T.show(e, 70))] : T.k[e] === "iter" ? [`round ${T.round(e)}: `, chip(e, "", () => ask(e), T.show(e, 70))] : [ps.map((p) => (p.e === undefined ? p.text : chip(p.e, "", () => ask(p.e), p.text)))];
          list.append(h("li", {}, h("code", { class: "vals" }, val), T.k[e] === "aug" ? [h("span", { class: "gave" }, " made it "), chip(e, "", () => ask(e))] : T.k[e] === "test" ? h("span", { class: "gave" }, ` was ${T.text(e)}`) : T.k[e] === "exc" ? h("span", { class: "gave" }, " raised ", chip(e, "why", () => ask(e), T.show(e, 90))) : null));
        });
      show(0, 60);
      box.append(list);
      if (events.length > 60) box.append(h("button", { class: "more", onclick: (ev) => (ev.target.remove(), show(60, 2000)) }, `${events.length - 60} more`));
    }
    trail.append(box);
  }

  function askInput(src, a, b) {
    const starts = T.readers(src, a, b);
    const f = T.forward(starts);
    f.outs = f.outs.map((list) => {
      const seen = new Set();
      return list.filter(([x, y, l]) => l === 2 && !seen.has(x + ":" + y) && seen.add(x + ":" + y));
    });
    f.lines = T.files.map(() => new Map());
    for (let i = 0; i < T.size; i++) {
      if (f.mark[i] !== 2) continue;
      const nd = T.node(i);
      if (nd.l0) f.lines[nd.file]?.set(nd.l0, 2);
    }
    Object.assign(S, { token: null, path: null, steps: [], closure: null, shown: null, line: null, forward: f, from: { src, a, b } });
    const hit = f.outs.findIndex((o) => o.length);
    if (hit >= 0 && !f.outs[S.out].length) {
      S.out = hit;
      drawOut();
    }
    if (hit >= 0) drawOut.until(lineOf(T.outs[S.out].starts, f.outs[S.out][0][0]));
    drawTrail(true);
    paint();
    reveal(paper.querySelector("mark.got"));
    bring(true);
  }

  function drawForward() {
    const { src, a, b } = S.from;
    const said = T.sources[src].text.slice(a, b);
    trail.append(h("div", { class: "bar" }, h("h2", {}, "Where did ", h("mark", { class: "asked" }, said.length > 30 ? said.slice(0, 28) + "…" : said), " go?"), goBack("Back to the word", () => input.querySelector("mark.asked")), h("button", { class: "plain", onclick: clear }, "Clear")));
    const box = h("div", { class: "scroll welcome" });
    const list = h("ul", { class: "runs" });
    let n = 0;
    S.forward.outs.forEach((spans, oi) => {
      const o = T.outs[oi];
      const seen = new Set();
      for (const [x] of spans) {
        let p = x;
        while (p < o.text.length && /\s/.test(o.text[p])) p++;
        const t = T.token(oi, p);
        if (!t || seen.has(t.a)) continue;
        seen.add(t.a);
        if (n++ < 80) list.append(h("li", {}, chip(-1, "", () => explain(oi, t.a, true), o.text.slice(t.a, t.b)), h("span", { class: "gave" }, ` ${oi === S.out && T.outs.length === 1 ? "" : outName(o.name) + ", "}line ${lineOf(o.starts, t.a) + 1}`)));
      }
    });
    if (n) box.append(h("p", { class: "lead" }, `Into ${plural(n, "place")} in the output.`), list);
    else if (S.forward.mark.some((m) => m)) box.append(h("p", { class: "lead" }, "It decided things, but its value is not in the output."));
    else box.append(h("p", { class: "lead" }, "Nowhere."), h("p", {}, "Nothing in the output depends on it."));
    trail.append(box);
  }

  // -- the pen lines between the panes

  function wire() {
    cancelAnimationFrame(wire.f);
    wire.f = requestAnimationFrame(() => drawWires());
  }

  function visible(el, box) {
    const r = el.getBoundingClientRect(), b = box.getBoundingClientRect();
    const y = r.top + r.height / 2;
    return y > b.top + 2 && y < b.bottom - 2 ? r : null;
  }

  function drawWires() {
    wires.textContent = "";
    if (!S.path || getComputedStyle(wires).display === "none") return;
    const R = root.getBoundingClientRect();
    wires.setAttribute("viewBox", `0 0 ${R.width} ${R.height}`);
    const line = (x0, y0, x1, y1, i, cls) => {
      const d = Math.max(24, Math.abs(x1 - x0) * 0.45);
      const p = document.createElementNS("http://www.w3.org/2000/svg", "path");
      p.setAttribute("d", `M${x0 - R.left} ${y0 - R.top} C${x0 - R.left + d} ${y0 - R.top} ${x1 - R.left - d} ${y1 - R.top} ${x1 - R.left} ${y1 - R.top}`);
      p.setAttribute("class", cls);
      p.dataset.i = i;
      wires.append(p);
    };
    const box = trail.querySelector(".scroll");
    const steps = [...trail.querySelectorAll(".step[data-i]")];
    const mk = paper.querySelector("mark.asked");
    if (mk && steps[0]) {
      const a = visible(mk, outPane.querySelector(".scroll")), b = visible(steps[0].querySelector(".n"), box);
      if (a && b) {
        // From the end of the line of output, so that it does not cross out what follows the word.
        const all = document.createRange();
        all.selectNodeContents(mk.closest(".l"));
        const end = Math.max(a.right, all.getBoundingClientRect().right);
        line(Math.min(end + 3, outPane.getBoundingClientRect().right), a.top + a.height / 2, b.left - 1, b.top + b.height / 2, 0, "first");
      }
    }
    if (codePane.getBoundingClientRect().left < trail.getBoundingClientRect().right - 20) return; // the program is not to the right of it
    steps.forEach((el) => {
      const i = +el.dataset.i;
      const s = S.steps[i];
      const at = visible(el.querySelector(".at"), box);
      if (!at) return;
      const edge = trail.getBoundingClientRect().right - 6;
      if (s.kind === "input") {
        if (s.input.src !== S.src) return;
        const m = input.querySelector("mark.now");
        const r = m && visible(m, srcPane.querySelector(".scroll"));
        if (r) line(edge, at.top + at.height / 2, r.left - 2, r.top + r.height / 2, i, "read");
        return;
      }
      const nd = T.node(s.root);
      if (nd.file !== S.file) return;
      const row = listing.children[nd.l0 - 1];
      const r = row && visible(row, codePane.querySelector(".scroll"));
      if (r) line(edge, at.top + at.height / 2, r.left + 2, r.top + r.height / 2, i, s.because ? "why" : "");
    });
  }

  // Draws the lines in, in order, after a question.
  function draw(from) {
    if (still.matches) return;
    requestAnimationFrame(() =>
      requestAnimationFrame(() => {
        drawWires();
        const order = new Map([...trail.querySelectorAll(".step")].map((el, j) => [el.dataset.i ?? "", j]));
        const first = order.get(String(from)) ?? 0;
        const wait = (i) => Math.min(420, Math.max(0, (order.get(String(i)) ?? 0) - first) * 60);
        for (const p of wires.children) {
          const i = +p.dataset.i;
          if (i < from) continue;
          const n = p.getTotalLength();
          p.animate([{ strokeDasharray: `${n} ${n}`, strokeDashoffset: n }, { strokeDasharray: `${n} ${n}`, strokeDashoffset: 0 }], { duration: 260, delay: wait(i) + (p.classList.contains("first") ? 0 : 40), fill: "backwards", easing: "ease-out" });
        }
        trail.querySelectorAll(".step").forEach((el) => {
          const i = +(el.dataset.i ?? el.previousElementSibling?.dataset.i ?? 0);
          if (i >= from) el.animate([{ opacity: 0 }, { opacity: 1 }], { duration: 160, delay: wait(i), fill: "backwards" });
        });
      }),
    );
  }

  const boxes = [outPane, codePane, srcPane].map((p) => p.querySelector(".scroll"));
  for (const b of boxes) b.addEventListener("scroll", wire, { passive: true });
  const seen = new ResizeObserver(wire);
  seen.observe(root);

  drawOut();
  drawCode();
  drawSrc();
  drawTrail();
  paint();

  return {
    trace: T,
    explain,
    ask,
    clear,
    state: S,
    // Explains the last place where the output says `text`, or what is at [line, column] of the first output.
    find(text) {
      const at = Array.isArray(text) ? { out: S.out, pos: T.outs[S.out].starts[text[0] - 1] + text[1] - 1 } : T.find(text);
      return at ? explain(at.out, at.pos, false) : false;
    },
    destroy() {
      seen.disconnect();
      root.textContent = "";
    },
  };
}
