import argparse, logging, sys, pathlib, tempfile, os
ap = argparse.ArgumentParser(prog="tool")
ap.add_argument("names", nargs="*", default=["x", "yy"])
ap.add_argument("--times", type=int, default=2)
ap.add_argument("--loud", action="store_true")
a = ap.parse_args(["bob", "al", "--times", "3"])
for n in a.names:
    print((n + " ") * a.times, a.loud)
logging.basicConfig(stream=sys.stdout, format="%(levelname)s:%(message)s", level=logging.INFO)
logging.info("n=%d of %s", len(a.names), "all")
logging.debug("hidden")
log = logging.getLogger("app"); log.warning("low %s", 5 * 3)
p = pathlib.Path(tempfile.mkdtemp()) / "conf.txt"
p.write_text("k=1\nj=22\n")
conf = dict(l.split("=") for l in p.read_text().splitlines())
print(conf["j"], p.suffix, p.stem.upper(), p.with_suffix(".md").name, p.stat().st_size)
print(os.path.join("a", "b" + "c"), os.path.splitext("f.tar.gz")[1], os.path.basename("/x/y.z"))
