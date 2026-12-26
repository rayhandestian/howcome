"""The command line."""

import argparse
import contextlib
import importlib.util
import json
import os
import sys
import tempfile
import webbrowser

HELP = """Run a Python program, then click anything it printed and see where it came from.

  howcome shop.py --verbose          run shop.py --verbose, then open the report
  howcome -m shop                    the same for a module
  howcome --why 42.20 shop.py        answer in the terminal instead
  howcome --at 3:17 shop.py          the same for what is at line 3, column 17 of the output
"""


def parser():
    p = argparse.ArgumentParser(
        prog="howcome", description=HELP, formatter_class=argparse.RawDescriptionHelpFormatter, allow_abbrev=False
    )
    p.add_argument("-m", dest="module", action="store_true", help="the program is a module name, as with python -m")
    p.add_argument("-w", "--why", metavar="TEXT", help="explain the last place where the output says TEXT")
    p.add_argument("--at", metavar="LINE[:COLUMN]", help="explain what is at this place in the output")
    p.add_argument("-o", "--output", metavar="FILE", help="write the report here")
    p.add_argument("--json", metavar="FILE", help="write the recorded trace here as JSON")
    p.add_argument("--no-open", action="store_true", help="do not open the report in a browser")
    p.add_argument("-q", "--quiet", action="store_true", help="do not show what the program prints")
    p.add_argument("--memory", type=int, default=0, metavar="MB", help="stop recording at about this much memory (default 2000)")
    p.add_argument("program", help="a .py file, or a module name with -m")
    p.add_argument("args", nargs=argparse.REMAINDER, help="arguments for the program")
    return p


def main(argv=None):
    try:
        return ask(argv)
    except BrokenPipeError:  # such as `howcome --why x y.py | head`
        os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())
        return 1


def more_stack():
    """Deep recursion takes several times the stack when it is recorded, on Python 3.10 above all."""
    try:
        import resource

        soft, hard = resource.getrlimit(resource.RLIMIT_STACK)
        want = 120 << 20
        if 0 <= soft < want and (hard < 0 or hard >= want):
            resource.setrlimit(resource.RLIMIT_STACK, (want, hard))
    except (ImportError, OSError, ValueError):
        pass


@contextlib.contextmanager
def silence():
    """Nothing is shown, not even what other programs print that the program starts."""
    old = sys.stdout, sys.stderr
    sys.stdout.flush()
    sys.stderr.flush()
    fds = [(n, os.dup(n)) for n in (1, 2)]
    with open(os.devnull, "w", encoding="utf-8") as nowhere:
        for n, _ in fds:
            os.dup2(nowhere.fileno(), n)
        sys.stdout = sys.stderr = nowhere
        try:
            yield
        finally:
            sys.stdout, sys.stderr = old
            for n, fd in fds:
                os.dup2(fd, n)
                os.close(fd)


def ask(argv):
    p = parser()
    argv = list(sys.argv[1:] if argv is None else argv)
    for i, a in enumerate(argv[:-1]):  # argparse takes `--why "----"` for two options
        if a in ("-w", "--why") and argv[i + 1].startswith("-") and argv[i + 1] not in p._option_string_actions:
            argv[i : i + 2] = ["--why=" + argv[i + 1]]
            break
        if not a.startswith("-") and argv[i - 1] not in ("-w", "--why", "--at", "-o", "--output", "--json", "--memory"):
            break  # the program, and what follows is for the program
    o = p.parse_args(argv)
    from . import runtime
    from .report import page
    from .run import NoModule, run
    from .tell import Tale
    from .trace import error_text, pack

    place = None
    if o.at is not None:
        try:
            line, _, col = o.at.partition(":")
            place = (int(line), int(col) if col else None)
        except ValueError:
            p.error("--at takes a line, or a line and a column, such as 3 or 3:17")
    if o.why is not None and not o.why.strip():
        p.error("--why needs some text to look for in the output")
    if o.memory:
        runtime.ST.budget = o.memory * 20_000
    say = lambda s: print(s, file=sys.stderr)
    for file in (o.output, o.json):
        if file and (os.path.isdir(file) or not os.path.isdir(os.path.dirname(os.path.abspath(file)))):
            say(f"howcome: cannot write to {file}")
            return 2
    source = None
    if o.module:
        sys.path.insert(0, os.getcwd())
    else:
        if not os.path.isfile(o.program):
            say(f"howcome: there is no file {o.program}")
            return 2
        sys.path.insert(0, os.path.dirname(os.path.abspath(o.program)))
        with open(o.program, "rb") as f:
            source = importlib.util.decode_source(f.read())

    more_stack()

    def failed(result, stderr):
        if not result.reported and not isinstance(result.error[0], NoModule):
            stderr.write(error_text(result.error[0]))

    with silence() if o.quiet else contextlib.nullcontext():
        if o.module:
            result = run(None, None, o.args, roots=[os.getcwd()], module=o.program, failed=failed, last=True)
        else:
            result = run(source, o.program, o.args, failed=failed, last=True)
    if result.error is not None and isinstance(result.error[0], NoModule):
        say(f"howcome: there is no Python module {o.program}")
        return 2
    if result.error is not None and result.error[1] is None and isinstance(result.error[0], SyntaxError):
        sys.stderr.write(error_text(result.error[0]))
        return 1

    trace = pack(result, None)
    if o.json:
        with open(o.json, "w", encoding="utf-8", errors="replace") as f:
            json.dump(trace, f, ensure_ascii=False, separators=(",", ":"))
    if trace["lost"]:
        say("howcome: recording ran out of memory, so parts of the answers are missing; --memory sets how much it may use")
    elif trace["thin"]:
        say("howcome: this was a long run; its main causes were kept, and some of the weaker ones were not")
    if o.why or o.at:
        tale = Tale(trace)
        found = tale.find(line=place[0], col=place[1]) if place else tale.find(o.why)
        if found:
            found = tale.beside(found) or False
        if not o.quiet:
            print(flush=True)
        if not found:
            if place:
                say(f"howcome: there is nothing at {o.at} in the output" if found is None else f"howcome: where the output at {o.at} came from was not recorded")
            elif found is None:
                say(f"howcome: the output does not have “{o.why}”")
            else:
                say(f"howcome: the output does have “{o.why}”, but where it came from was not recorded")
            return 3
        print(tale.tell(found, color=sys.stdout.isatty() and "NO_COLOR" not in os.environ))
        if not o.output:
            return result.code
    if o.json and not o.output:
        return result.code

    out = o.output
    if not out:
        folder = os.path.join(tempfile.gettempdir(), "howcome")
        os.makedirs(folder, exist_ok=True)
        out = os.path.join(folder, os.path.splitext(os.path.basename(o.program))[0] + ".html")
    with open(out, "w", encoding="utf-8") as f:
        f.write(page(trace, o.why))
    say(f"howcome: {os.path.relpath(out) if o.output else out}")
    if not o.no_open and not o.output and sys.stdout.isatty():
        webbrowser.open("file://" + os.path.abspath(out))
    return result.code


if __name__ == "__main__":
    sys.exit(main())
