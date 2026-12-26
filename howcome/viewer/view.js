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
