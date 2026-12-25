// The website: examples, and a playground that runs a program of your own.

const EXAMPLES = [
  {
    id: "bill", name: "A bill that is wrong", ask: "42.20",
    story: "The mug costs 9.00 and was charged as 0. Follow the trail to the end: its quantity in orders.csv is the letter l, not the number 1.",
  },
  {
    id: "test", name: "A failing test", ask: "20.2",
    story: "Two mugs cost 17.00, and the test got 20.2. Step 2 knows why: all carts share the same items, so the tea from the test before is still in there.",
  },
  { id: "crash", name: "A crash", ask: "ZeroDivisionError", story: "The trail of an error goes back to the data that led to it. One team has not played yet." },
  { id: "life", name: "Game of Life", ask: [39, 9], story: "Why is this cell empty? The lit cells of the earlier generations are the ones that decided it." },
  { id: "sphere", name: "A lit ball", ask: [10, 17], story: "Each character was picked by how bright the ball is there. Click another one." },
  { id: "log", name: "A log summary", ask: "86.3", story: "86.3 kB is the sum of three requests. Each of them can be found in the log." },
  { id: "interpreter", name: "An interpreter", ask: "H", story: "This Python program runs a program in another language. The trail goes through both." },
];
const LIMIT = 40; // seconds before a program is stopped
const START = `prices = {"tea": 3.20, "mug": 8.50}

total = 0
for line in open("order.txt"):
    name, n = line.split()
    total += prices[name] * int(n)

print("to pay:", total)
`;

const $ = (id) => document.getElementById(id);
const copyOf = (d) => ({ program: d.program, files: { ...d.files }, typed: d.typed ?? "" });
let view = null;
let shown = null; // the program whose output is shown: { program, files, typed }
let draft = null; // the program in the editor
let mine = null; // the last program of one's own, kept for the next visit
let tab = "";
let worker = null, stop = null;
let turn = 0; // what was asked for last; answers that come later than that are dropped

try {
  mine = JSON.parse(localStorage.getItem("howcome") ?? "null");
} catch {}

async function unpack(url) {
  const r = await fetch(url);
  if (!r.ok) throw new Error(`${url}: ${r.status}`);
  return new Response(r.body.pipeThrough(new DecompressionStream("gzip"))).json();
}

function show(trace, ask) {
  view?.destroy();
  $("editor").hidden = true;
  $("viewer").hidden = false;
  view = mount($("viewer"), trace);
  if (ask) view.find(ask);
}

function select(id) {
  for (const b of $("examples").children) b.setAttribute("aria-pressed", String(b.dataset.id === id));
}

function story(text, link) {
  $("story").textContent = text ? text + " " : "";
  if (!link) return;
  const b = document.createElement("button");
  b.textContent = link[0];
  b.onclick = link[1];
  $("story").append(b);
}

async function example(id, before = "") {
  const x = EXAMPLES.find((e) => e.id === id) ?? EXAMPLES[0];
  const my = ++turn;
  select(x.id);
  let trace;
  try {
    trace = await unpack(`examples/${x.id}.json.gz`);
  } catch {
    if (my === turn) story("This example could not be loaded.", ["Try again", () => example(id)]);
    return;
  }
  if (my !== turn) return;
  shown = trace.playground ? copyOf(trace.playground) : null;
  show(trace, x.ask);
  story(before + x.story, shown && ["Change this program", () => edit(copyOf(shown))]);
}

for (const x of EXAMPLES) {
  const b = document.createElement("button");
  b.textContent = x.name;
  b.dataset.id = x.id;
  b.onclick = () => {
    history.replaceState(null, "", "#" + x.id);
    example(x.id);
  };
  $("examples").append(b);
}

$("copy").onclick = async () => {
  const say = (t) => ($("copy").lastElementChild.textContent = t);
  try {
    await navigator.clipboard.writeText($("copy").firstElementChild.textContent);
    say("Copied");
  } catch {
    getSelection().selectAllChildren($("copy").firstElementChild);
    say("Marked");
  }
  setTimeout(() => say("Copy"), 1600);
};

// -- the playground

function edit(from) {
  turn++;
  draft = from;
  tab = draft.program;
  select(null);
  story("");
  $("viewer").hidden = true;
  $("editor").hidden = false;
  drawTabs();
  $("code").focus();
}

function keep() {
  mine = copyOf(draft);
  try {
    localStorage.setItem("howcome", JSON.stringify(mine));
  } catch {}
}

const TYPED = "typed input";

function drawTabs() {
  $("tabs").textContent = "";
  for (const name of [...Object.keys(draft.files), TYPED]) {
    const b = document.createElement("button");
    b.type = "button";
    b.textContent = name;
    b.setAttribute("aria-pressed", String(name === tab));
    b.onclick = () => {
      tab = name;
      drawTabs();
      $("code").focus();
    };
    $("tabs").append(b);
  }
  $("rename").hidden = tab === TYPED;
  $("remove").hidden = tab === TYPED || tab === draft.program;
  $("code").value = tab === TYPED ? draft.typed : draft.files[tab];
  $("code").placeholder = tab === TYPED ? "What the program gets from input() or sys.stdin, one line each" : "";
}

$("code").oninput = () => {
  if (tab === TYPED) draft.typed = $("code").value;
  else draft.files[tab] = $("code").value;
  keep();
};

$("code").onkeydown = (ev) => {
  const el = ev.target;
  if (ev.key === "Enter" && (ev.ctrlKey || ev.metaKey)) {
    ev.preventDefault();
    if (!stop) $("editor").requestSubmit();
  } else if (ev.key === "Tab" && !ev.shiftKey && !ev.altKey && !ev.ctrlKey && !ev.metaKey) {
    ev.preventDefault();
    el.setRangeText("    ", el.selectionStart, el.selectionEnd, "end");
    el.oninput();
  } else if (ev.key === "Escape") $("run").focus(); // so that Tab can leave the text
};

function askName(old = "") {
  const name = prompt("Name of the file, such as data.csv or helper.py", old)?.trim().replace(/^\/+/, "");
  if (!name || name === old) return null;
  if (name in draft.files || name === TYPED || name.split("/").includes("..")) {
    status(`There is a problem with the name ${name}. Pick another one.`);
    return null;
  }
  return name;
}

$("add").onclick = () => {
  const name = askName();
  if (!name) return;
  draft.files[name] = "";
  tab = name;
  keep();
  drawTabs();
  $("code").focus();
};

$("rename").onclick = () => {
  const name = askName(tab);
  if (!name) return;
  draft.files = Object.fromEntries(Object.entries(draft.files).map(([k, v]) => [k === tab ? name : k, v]));
  if (draft.program === tab) draft.program = name;
  tab = name;
  keep();
  drawTabs();
};

$("remove").onclick = () => {
  delete draft.files[tab];
  tab = draft.program;
  keep();
  drawTabs();
};

$("own").onclick = () => edit(copyOf(mine ?? { program: "main.py", files: { "main.py": START, "order.txt": "tea 2\nmug 1\n" } }));
$("back").onclick = () => {
  if (!view) return example(EXAMPLES[0].id);
  turn++;
  $("editor").hidden = true;
  $("viewer").hidden = false;
  story("This is what ran last.", shown && ["Change the program", () => edit(copyOf(shown))]);
};

const status = (t) => ($("status").textContent = t);

function run() {
  const my = ++turn;
  const ran = copyOf(draft);
  worker ??= new Worker("worker.js", { type: "module" });
  let timer = 0;
  $("run").textContent = "Stop";
  const done = (text, quit) => {
    clearTimeout(timer);
    if (quit) {
      worker?.terminate();
      worker = null;
    }
    stop = null;
    $("run").textContent = "Run it";
    status(text);
  };
  stop = () => done("Stopped.", true);
  worker.onmessage = ({ data }) => {
    if (data.status) {
      status(data.status);
      if (data.running)
        timer = setTimeout(() => done(`Stopped after ${LIMIT} seconds. Recording makes a program much slower. Try it with less data.`, true), LIMIT * 1000);
    } else if (/MemoryError/.test(data.error)) done("It ran out of memory. Everything it does is recorded, so an endless loop fills it up quickly.", true);
    else if (data.error) done(data.error.trim().split("\n").at(-1), true);
    else {
      done("");
      const trace = JSON.parse(new TextDecoder().decode(data.trace));
      if (trace.syntax) return status(trace.syntax);
      if (my !== turn) return;
      shown = ran;
      show(trace);
      story("Your program ran.", ["Change it", () => edit(copyOf(shown))]);
    }
  };
  worker.onerror = () => done("Python could not be loaded. Check the connection and try again.", true);
  worker.postMessage(ran);
}

$("editor").onsubmit = (ev) => {
  ev.preventDefault();
  if (stop) stop();
  else run();
};

// -- links that carry a program

const b64 = (bytes) => btoa(Array.from(bytes, (c) => String.fromCharCode(c)).join("")).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
const unb64 = (s) => Uint8Array.from(atob(s.replace(/-/g, "+").replace(/_/g, "/")), (c) => c.charCodeAt(0));

async function squeeze(text, how) {
  const s = new Blob([text]).stream().pipeThrough(how);
  return new Uint8Array(await new Response(s).arrayBuffer());
}

$("share").onclick = async () => {
  const z = await squeeze(JSON.stringify(draft), new CompressionStream("deflate-raw"));
  const url = location.href.split("#")[0] + "#run=" + b64(z);
  history.replaceState(null, "", url);
  try {
    await navigator.clipboard.writeText(url);
    status("Link copied. The program is in the link itself.");
  } catch {
    status("The link is in the address bar.");
  }
};

async function open() {
  const hash = location.hash.slice(1);
  if (hash.startsWith("run=")) {
    try {
      const t = new TextDecoder().decode(await squeeze(unb64(hash.slice(4)), new DecompressionStream("deflate-raw")));
      const p = JSON.parse(t);
      if (typeof p.program !== "string" || typeof p.files?.[p.program] !== "string") throw new Error("not a program");
      // Somebody else's program: show it, and leave running it to the reader.
      edit(copyOf(p));
      status("This program came with the link. Read it, then run it.");
    } catch {
      example(EXAMPLES[0].id, "The link is damaged, so here is an example. ");
    }
    return;
  }
  example(hash);
}

addEventListener("hashchange", open);
open();
