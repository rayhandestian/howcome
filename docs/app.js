// The website: examples, and a playground that runs a program of your own.

const EXAMPLES = [
  { id: "bill", name: "A bill that is wrong", ask: "42.20" },
  { id: "crash", name: "A crash" },
  { id: "life", name: "Game of Life" },
  { id: "sphere", name: "A lit ball" },
  { id: "log", name: "A log summary" },
  { id: "interpreter", name: "An interpreter" },
];
const LIMIT = 40; // seconds before a program is stopped

const $ = (id) => document.getElementById(id);
let view = null;
let current = null; // { program, files } of what is shown
let files = {}, program = "main.py", tab = "main.py", typed = "";
let worker = null;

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
  for (const b of $("examples").children) b.setAttribute("aria-selected", String(b.dataset.id === id));
}

async function example(id, ask) {
  const x = EXAMPLES.find((e) => e.id === id) ?? EXAMPLES[0];
  select(x.id);
  const trace = await unpack(`examples/${x.id}.json.gz`);
  current = { program: trace.playground.program, files: trace.playground.files };
  show(trace, ask);
}

for (const x of EXAMPLES) {
  const b = document.createElement("button");
  b.textContent = x.name;
  b.dataset.id = x.id;
  b.setAttribute("role", "tab");
  b.onclick = () => {
    history.replaceState(null, "", "#" + x.id);
    example(x.id);
  };
  $("examples").append(b);
}

// -- the playground

function edit(from) {
  files = { ...from.files };
  program = from.program;
  typed = from.typed ?? "";
  tab = program;
  select(null);
  $("viewer").hidden = true;
  $("editor").hidden = false;
  drawTabs();
  $("code").focus();
}

function drawTabs() {
  $("tabs").textContent = "";
  const tabs = [...Object.keys(files), "typed input"];
  for (const name of tabs) {
    const b = document.createElement("button");
    b.type = "button";
    b.textContent = name;
    b.setAttribute("role", "tab");
    b.setAttribute("aria-selected", String(name === tab));
    b.onclick = () => {
      tab = name;
      drawTabs();
    };
    $("tabs").append(b);
  }
  $("code").value = tab === "typed input" ? typed : files[tab];
  $("code").placeholder = tab === "typed input" ? "What the program gets from input() or sys.stdin, one line each" : "";
}

$("code").oninput = () => {
  if (tab === "typed input") typed = $("code").value;
  else files[tab] = $("code").value;
};

$("code").onkeydown = (ev) => {
  const el = ev.target;
  if (ev.key === "Enter" && (ev.ctrlKey || ev.metaKey)) {
    ev.preventDefault();
    $("editor").requestSubmit();
  } else if (ev.key === "Tab" && !ev.shiftKey && !ev.altKey && !ev.ctrlKey && !ev.metaKey) {
    ev.preventDefault();
    el.setRangeText("    ", el.selectionStart, el.selectionEnd, "end");
    el.oninput();
  } else if (ev.key === "Escape") $("run").focus(); // so that Tab can leave the text
};

$("add").onclick = () => {
  const name = prompt("Name of the file, such as data.csv or helper.py")?.trim();
  if (!name) return;
  files[name] ??= "";
  tab = name;
  drawTabs();
  $("code").focus();
};

$("own").onclick = () => edit(current ?? { program: "main.py", files: { "main.py": "" } });
$("back").onclick = () => {
  $("editor").hidden = true;
  $("viewer").hidden = false;
};

const status = (t) => ($("status").textContent = t);

function run() {
  worker ??= new Worker("worker.js", { type: "module" });
  $("run").disabled = true;
  let timer = 0;
  const stop = (text) => {
    clearTimeout(timer);
    $("run").disabled = false;
    status(text);
  };
  worker.onmessage = ({ data }) => {
    if (data.status) {
      status(data.status);
      if (data.running)
        timer = setTimeout(() => {
          worker.terminate();
          worker = null;
          stop(`Stopped after ${LIMIT} seconds. Recording makes a program much slower; try it with less data.`);
        }, LIMIT * 1000);
    } else if (data.error) stop(data.error.split("\n").slice(-3).join(" "));
    else {
      stop("");
      const trace = JSON.parse(new TextDecoder().decode(data.trace));
      if (trace.syntax) return status(trace.syntax);
      current = { program, files: { ...files }, typed };
      show(trace);
    }
  };
  worker.onerror = (e) => {
    worker = null;
    stop("Python could not be loaded: " + (e.message ?? "no connection?"));
  };
  worker.postMessage({ files, program, typed });
}

$("editor").onsubmit = (ev) => {
  ev.preventDefault();
  run();
};

// -- links that carry a program

const b64 = (bytes) => btoa(Array.from(bytes, (c) => String.fromCharCode(c)).join("")).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
const unb64 = (s) => Uint8Array.from(atob(s.replace(/-/g, "+").replace(/_/g, "/")), (c) => c.charCodeAt(0));

async function squeeze(text, how) {
  const s = new Blob([text]).stream().pipeThrough(how);
  return new Uint8Array(await new Response(s).arrayBuffer());
}

$("share").onclick = async () => {
  const z = await squeeze(JSON.stringify({ program, files, typed }), new CompressionStream("deflate-raw"));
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
      if (typeof p.program === "string" && typeof p.files?.[p.program] === "string") {
        // Somebody else's program: show it, and leave running it to the reader.
        edit(p);
        status("This program came with the link. Read it, then run it.");
        return;
      }
    } catch {
      status("The link is damaged.");
    }
  }
  const x = EXAMPLES.find((e) => e.id === hash);
  example(x ? x.id : EXAMPLES[0].id, x ? undefined : EXAMPLES[0].ask);
}

addEventListener("hashchange", open);
open();
