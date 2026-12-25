// Runs a Python program with howcome recording it, in a web worker, and posts the trace back.

const PYODIDE = "https://cdn.jsdelivr.net/npm/pyodide@314.0.8/";

let ready;

async function start() {
  postMessage({ status: "Fetching Python…" });
  const { loadPyodide } = await import(PYODIDE + "pyodide.mjs");
  const py = await loadPyodide({ indexURL: PYODIDE });
  const zip = await (await fetch("howcome.zip")).arrayBuffer();
  py.FS.mkdirTree("/lib/howcome-src");
  py.unpackArchive(zip, "zip", { extractDir: "/lib/howcome-src" });
  py.runPython(`
import sys, io, os, json, shutil
sys.path.insert(0, "/lib/howcome-src")
sys.setrecursionlimit(1200)
from howcome import runtime
from howcome.run import run
from howcome.trace import pack

def go(program, files, typed):
    os.makedirs("/home/work", exist_ok=True)
    os.chdir("/home/work")
    for name in os.listdir("."):
        shutil.rmtree(name) if os.path.isdir(name) else os.remove(name)
    for name, text in files.items():
        if os.path.dirname(name):
            os.makedirs(os.path.dirname(name), exist_ok=True)
        with open(name, "w", encoding="utf-8", newline="") as f:
            f.write(text)
    for name in [n for n, m in sys.modules.items() if (getattr(m, "__file__", None) or "").startswith("/home/work")]:
        del sys.modules[name]
    runtime.ST.budget = 9_000_000
    stdin, stdout = sys.stdin, sys.stdout
    sys.stdin = sys.__stdin__ = io.TextIOWrapper(io.BytesIO(typed.encode()), encoding="utf-8")
    sys.stdout = io.StringIO()
    try:
        r = run(files[program], program)
    finally:
        sys.stdin, sys.stdout = stdin, stdout
    if isinstance(r.error and r.error[0], SyntaxError) and r.error[1] is None:
        e = r.error[0]
        return json.dumps({"syntax": f"{type(e).__name__}: {e.msg}, line {e.lineno} of {program}"}).encode()
    return json.dumps(pack(r), ensure_ascii=False).encode("utf-8", "replace")
`);
  return py;
}

onmessage = async ({ data }) => {
  try {
    ready ??= start();
    const py = await ready.catch(() => {
      ready = undefined;
      throw new Error("Python could not be fetched. Check the connection and try again.");
    });
    postMessage({ status: "Running…", running: true });
    const files = py.toPy(data.files);
    const bytes = py.globals.get("go")(data.program, files, data.typed ?? "").toJs();
    postMessage({ trace: bytes }, [bytes.buffer]);
  } catch (e) {
    postMessage({ error: String(e.message ?? e) });
  }
};
