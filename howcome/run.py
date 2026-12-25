"""Runs a program with recording on."""

import atexit
import builtins
import gc
import importlib.abc
import importlib.machinery
import importlib.util
import inspect
import logging
import os
import sys
import threading
import traceback
import types
import warnings

from . import models, rewrite, testing, text
from . import runtime as rt
from .models import FILES_IN, OUTF, StdinFile, Tee, stdin_source
from .runtime import ATTR, MODF, SH, ST, Frame, Source
from .trace import error_text

SKIP = (os.sep + "site-packages" + os.sep, os.sep + "dist-packages" + os.sep, os.sep + "lib" + os.sep + "python")


class Finder(importlib.abc.MetaPathFinder):
    """Records modules that live beside the program, and leaves installed ones alone."""

    def __init__(self, roots):
        self.roots = [os.path.realpath(r) + os.sep for r in roots]
        self.busy = False

    def mine(self, path):
        p = os.path.realpath(path)
        return any(p.startswith(r) for r in self.roots) and not any(s in p for s in SKIP)

    def find_spec(self, name, path, target=None):
        if name.partition(".")[0] == "howcome":
            return None
        if name == "_pytest.assertion.rewrite":
            return self.pytest(name, path)
        spec = importlib.machinery.PathFinder.find_spec(name, path, target)
        if spec is None or not isinstance(spec.loader, importlib.machinery.SourceFileLoader):
            return None
        if not spec.origin or not self.mine(spec.origin):
            return None
        spec.loader = Loader(spec.loader.name, spec.loader.path)
        return spec

    def pytest(self, name, path):
        spec = importlib.machinery.PathFinder.find_spec(name, path)
        if spec is not None and hasattr(spec.loader, "exec_module"):
            load = spec.loader.exec_module

            def exec_module(module):
                load(module)
                testing.join_pytest(module, self, install, LINES[0].ran)

            spec.loader.exec_module = exec_module
        return spec


class Loader(importlib.machinery.SourceFileLoader):
    """Python takes its own frames out of the traceback of a failed import, if nobody else's are between them.

    So everything is left as it is, except how source becomes code.
    """

    def path_stats(self, path):
        raise OSError  # neither read nor write the compiled file

    def source_to_code(self, data, path, **more):
        module = importing()
        if module is None:  # somebody only wants to have the code
            return super().source_to_code(data, path, **more)
        return importlib._bootstrap._call_with_frames_removed(recorded, module, data, self.path)

    source_to_code.__code__ = source_to_code.__code__.replace(co_filename="<frozen importlib._bootstrap_external>")


def importing():
    """The module that is being loaded, if source_to_code() was called for that."""
    f = rt.getframe(3)
    return f.f_locals.get("module") if f is not None and f.f_code.co_name == "exec_module" else None


def recorded(module, data, path):
    LINES[0].ran.setdefault(path, set())
    install(module)
    return rewrite.rewrite(importlib.util.decode_source(data), path, known=os.path.exists(importlib.util.cache_from_source(path)))


def install(module):
    """Gives a module the frame its rewritten code refers to."""
    f = Frame()
    module.__dict__["__hc0__"] = f
    for n in ("__name__", "__file__", "__doc__"):
        f.v[n] = [0, "python", (), None, module.__dict__.get(n), None, None, rt.tick(), None, None]
    MODF[id(module)] = f
    KEEP.append(module)
    return f


KEEP = []
ROOM = 7  # frames of the recorder and the program for one of the program's own
LINES = [None]


def hide_recorder():
    """Makes the traceback module leave out the recorder's frames, for programs that print tracebacks themselves."""
    undo = []
    for name in ("walk_tb", "_walk_tb_with_full_positions"):
        old = getattr(traceback, name, None)
        if old is None:
            continue

        def walk(tb, old=old):
            for item in old(tb):
                if not item[0].f_code.co_filename.startswith(rt.HERE):
                    yield item

        setattr(traceback, name, walk)
        undo.append((name, old))
    return lambda: [setattr(traceback, name, old) for name, old in undo]


def hide_from_callers():
    """Some library functions look at who called them: namedtuple, Enum, logging, warnings.

    Between them and the program stand the recorder's frames now, so while a program runs, asking for
    a frame skips those.
    """
    getframe, name_of = sys._getframe, getattr(sys, "_getframemodulename", None)

    def seen(depth):
        f = getframe(2)
        while f is not None and f.f_code.co_filename.startswith(rt.HERE):
            f = f.f_back
        while depth > 0 and f is not None:
            f = f.f_back
            if f is None or not f.f_code.co_filename.startswith(rt.HERE):
                depth -= 1
        return f

    def _getframe(depth=0, /):
        f = seen(depth)
        if f is None:
            raise ValueError("call stack is not deep enough")
        return f

    def getrecursionlimit():
        return ST.deepest

    def setrecursionlimit(limit, /):
        set_limit(max(limit * ROOM, limit + 1000) if limit < 200_000 else limit)
        ST.deepest = limit

    def walk_stack(f):
        for f in rt.user_frames(f or getframe(1)):
            yield f, f.f_lineno

    def getouterframes(frame, context=1):
        out = []
        for f in rt.user_frames(frame):
            info = inspect.getframeinfo(f, context)
            more = {"positions": info.positions} if hasattr(info, "positions") else {}
            out.append(inspect.FrameInfo(f, *info, **more))
        return out

    def _getframemodulename(depth=0):
        f = seen(depth)
        return None if f is None else f.f_globals.get("__name__")

    warn = warnings.warn

    def our_warn(message, category=None, stacklevel=1, source=None, **more):
        f = seen(0)
        if type(stacklevel) is not int or more:
            f = None
        inside = f is None or is_import(f)
        while f is not None and stacklevel > 1:
            f = f.f_back
            if f is None or not f.f_code.co_filename.startswith(rt.HERE) and (inside or not is_import(f)):
                stacklevel -= 1
        skip = more.get("skip_file_prefixes")
        if type(skip) is tuple and skip and type(stacklevel) is int and all(type(p) is str for p in skip):
            who = seen(0)
            here = who is not None and who.f_code.co_filename.startswith(skip)
            return warn(message, category, max(2, stacklevel) + (not here), source, skip_file_prefixes=(*skip, rt.HERE))
        if f is None:
            return warn(message, category, stacklevel, source, **more)
        g = f.f_globals
        return warnings.warn_explicit(
            message, None if isinstance(message, Warning) else category or UserWarning, f.f_code.co_filename,
            f.f_lineno, g.get("__name__") or "<sys>", g.setdefault("__warningregistry__", {}), None, source,
        )  # fmt: skip

    warnings.warn = our_warn
    internal = getattr(logging, "_is_internal_frame", None)
    if internal is not None:
        logging._is_internal_frame = lambda f: internal(f) or f.f_code.co_filename.startswith(rt.HERE)
    set_limit, limit = sys.setrecursionlimit, sys.getrecursionlimit
    set_pace, get_pace = sys.setswitchinterval, sys.getswitchinterval
    pace = get_pace()
    asked = [pace]

    def setswitchinterval(interval, /):
        set_pace(interval)  # it may have something to say about the number
        asked[0] = interval
        set_pace(3600)

    set_pace(3600)  # threads take turns in runtime.housekeep()
    sys.setswitchinterval, sys.getswitchinterval = setswitchinterval, lambda: asked[0]
    old = traceback.walk_stack, inspect.getouterframes
    ST.deepest = limit()
    sys.setrecursionlimit, sys.getrecursionlimit = setrecursionlimit, getrecursionlimit
    setrecursionlimit(ST.deepest)
    traceback.walk_stack, inspect.getouterframes = walk_stack, getouterframes
    sys._getframe = _getframe
    if name_of is not None:
        sys._getframemodulename = _getframemodulename

    tell = redirect_warnings(seen)
    ignored = sys.unraisablehook

    def unraisable(a, /):
        """An error that Python only reports, such as one in __del__()."""
        e, tb = a.exc_value, a.exc_traceback
        if e is not None and tb is not None:
            rt.clean_traceback(e)
            a = type(a)((a.exc_type, e, e.__traceback__, a.err_msg, a.object))
        return ignored(a)

    died = threading.excepthook

    def in_thread(a, /):
        if a.exc_value is not None:
            rt.clean_traceback(a.exc_value)
            a = type(a)((a.exc_type, a.exc_value, a.exc_value.__traceback__, a.thread))
        return died(a)

    sys.unraisablehook, threading.excepthook = unraisable, in_thread

    def undo():
        tell()
        if sys.unraisablehook is unraisable:
            sys.unraisablehook = ignored
        if threading.excepthook is in_thread:
            threading.excepthook = died
        sys.setswitchinterval, sys.getswitchinterval = set_pace, get_pace
        set_pace(pace)
        sys._getframe = getframe
        sys.setrecursionlimit, sys.getrecursionlimit = set_limit, limit
        traceback.walk_stack, inspect.getouterframes = old
        warnings.warn = warn
        if internal is not None:
            logging._is_internal_frame = internal
        if name_of is not None:
            sys._getframemodulename = name_of

    return undo


def is_import(f):
    """Whether this frame belongs to Python's import machinery, which warnings do not count."""
    name = f.f_code.co_filename
    return "importlib" in name and "_bootstrap" in name


def redirect_warnings(seen):
    """Warnings that C code gives, such as the one of datetime.utcnow(), name the line that called it.

    That line is one of the recorder's now, and most warnings are only shown for a line of the main module.
    So these modules pass for the main module as long as the program runs. What gets through is then given
    a second time, for the line of the program that made the call.
    """
    show = warnings._showwarnmsg
    ours = [m.__dict__ for m in (rt, models, text)]
    names = [g["__name__"] for g in ours]
    for g in ours:
        g["__name__"] = "__main__"
        g["__warningregistry__"] = None  # so that nothing is held back as a repetition

    def again(msg):
        f = seen(0) if msg.filename.startswith(rt.HERE) else None
        if f is None:
            return show(msg)
        g = f.f_globals
        warnings.onceregistry.pop((str(msg.message), msg.category), None)
        warnings.warn_explicit(
            msg.message, msg.category, f.f_code.co_filename, f.f_lineno, g.get("__name__") or "<sys>",
            g.setdefault("__warningregistry__", {}), None, msg.source,
        )  # fmt: skip

    warnings._showwarnmsg = again

    def undo():
        if warnings._showwarnmsg is again:
            warnings._showwarnmsg = show
        for g, name in zip(ours, names):
            g["__name__"] = name
            del g["__warningregistry__"]

    return undo


class Lines:
    """Which lines ran. sys.monitoring reports each line once and is then as good as free (Python 3.12 and later)."""

    TOOL = 4

    def __init__(self):
        self.ran = {}
        self.on = False

    def start(self):
        m = getattr(sys, "monitoring", None)
        if m is None or m.get_tool(self.TOOL) is not None:
            return
        m.use_tool_id(self.TOOL, "howcome")

        def line(code, n):
            if code.co_filename in self.ran:
                self.ran[code.co_filename].add(n)
            return m.DISABLE

        m.register_callback(self.TOOL, m.events.LINE, line)
        m.set_events(self.TOOL, m.events.LINE)
        self.on = True

    def stop(self):
        if self.on:
            m = sys.monitoring
            m.set_events(self.TOOL, 0)
            m.register_callback(self.TOOL, m.events.LINE, None)
            m.free_tool_id(self.TOOL)
            m.restart_events()


class Result:
    """What a recorded run left behind."""

    def __init__(self):
        self.title = None
        self.outs = {}
        self.srcs = []
        self.error = None  # (exception, its event)
        self.code = 0
        self.exited = False  # by sys.exit()
        self.reported = False  # whether an excepthook of the program has dealt with the error
        self.events = 0
        self.lost_at = None
        self.thin = False


def reset():
    from .nodes import reset as reset_nodes

    reset_nodes()
    rewrite.GUARDS.clear()
    for d in (SH, ATTR, MODF, FILES_IN, OUTF, rt.STARTS, rt.CACHES, rt.GENS, rt.DONE, rt.DICTS_OF, rt.NAMES_AT, models.BUFS, models.WR, models.SOURCES):
        d.clear()
    KEEP.clear()
    models.Stdin.src = None
    old = ST.budget
    ST.__init__()
    ST.budget = old
    ST.check = rt.tick() + rt.EVERY
    ST.argv = None


def setup_argv(argv):
    es = []
    for i, a in enumerate(argv):
        src = Source("command line" if i else "program name", a)
        if i:
            src.name = f"argument {i}"
        es.append([0, "input", (), None, a, None, ("in", src.id, 0, len(a)), rt.tick(), None, None])
    ST.argv = [0, "argv", tuple(es), None, rt.snap(sys.argv), None, None, rt.tick(), None, None]
    rt.new_list(sys.argv, es, ST.argv)


def find_module(name):
    """(path, package) of what `python -m name` would run. Imports the packages it is in, like python does."""
    spec = importlib.util.find_spec(name)
    if spec is not None and spec.submodule_search_locations:
        spec = importlib.util.find_spec(name + ".__main__")
    if spec is None or not spec.origin or not spec.origin.endswith(".py"):
        raise NoModule(name)
    return spec.origin, spec.parent


class NoModule(Exception):
    pass


def own_report(result, to):
    e = result.error[0]
    result.reported = True
    try:
        sys.excepthook(type(e), e, e.__traceback__)
    except BaseException as x:
        rt.clean_traceback(x)
        to.write(f"Error in sys.excepthook:\n{error_text(x)}\nOriginal exception was:\n{error_text(e)}")


def finish(threads, last):
    """What Python does when a program has come to its end: waits for its threads, and calls what atexit has.

    The latter only if nothing else is to run in this process.
    """
    pools = sys.modules.get("concurrent.futures.thread")
    if pools is not None:  # their threads wait for more work until they are told that there is none
        pools._python_exit()
        pools._shutdown = False
    for t in threading.enumerate():
        if t not in threads and not t.daemon and t is not threading.current_thread():
            t.join()
    if last:
        atexit._run_exitfuncs()


def run(source, path, argv=(), roots=None, module=None, failed=None, last=False):
    """Runs source as a program. Output goes to the real sys.stdout as usual, and is recorded.

    With `module`, runs that module instead, and source and path are not used. `failed` is called with the
    result and sys.stderr if the program ends with an error. `last` tells that this process has nothing else to run.
    """
    reset()
    first = rt.tick()
    name = module
    where = os.path.abspath(path or name)  # as python itself has it, for __file__ and tracebacks
    result = Result()
    hook = sys.excepthook
    stdout, stderr, old_argv, old_main = sys.stdout, sys.stderr, sys.argv, sys.modules.get("__main__")
    limit = sys.getrecursionlimit()
    finder = Finder(roots or [os.path.dirname(where)])
    lines = LINES[0] = Lines()
    module = types.ModuleType("__main__")
    module.__loader__ = importlib.machinery.SourceFileLoader("__main__", where)
    if sys.version_info < (3, 14):
        module.__annotations__ = {}
    module.__builtins__ = builtins
    module.__file__ = where
    module.__cached__ = None
    result.module = module
    sys.argv = [path or where, *argv]
    setup_argv(sys.argv)
    code = None
    if not name:
        try:
            lines.ran[where] = set()
            code = rewrite.rewrite(source, where)
        except SyntaxError as e:
            sys.argv = old_argv
            e.__traceback__ = None  # it is about the program, not about how it was read
            result.error = (e, None)
            result.code = 1
            return result
    f = rt.MAIN = install(module)
    sys.stdout, sys.stderr = Tee(stdout, "stdout"), Tee(stderr, "stderr")
    OUTF.clear()
    if sys.stdin is not None and sys.stdin is sys.__stdin__:
        try:
            FILES_IN[id(sys.stdin)] = StdinFile(sys.stdin, stdin_source())
            stdin_source()
        except TypeError:
            pass
    sys.modules["__main__"] = module
    sys.meta_path.insert(0, finder)
    show_recorder = hide_recorder()
    show_callers = hide_from_callers()
    deaf = testing.listen()
    collecting = gc.isenabled()
    threads = set(threading.enumerate())
    gc.disable()
    lines.start()
    try:
        try:
            if name:
                where, module.__package__ = find_module(name)
                module.__file__ = sys.argv[0] = where
                with open(where, "rb") as s:
                    source = importlib.util.decode_source(s.read())
                if finder.mine(where):
                    lines.ran[where] = set()
                    code = rewrite.rewrite(source, where)
                else:  # an installed program, such as pytest; only what it runs of ours is recorded
                    code = compile(source, where, "exec", dont_inherit=True)
            result.title = name or path
            exec(code, module.__dict__)
        except SystemExit as e:
            c = e.code
            result.exited = True
            result.code = c if isinstance(c, int) else 0 if c is None else 1
            if c is not None and not isinstance(c, int):
                text = str(c) + "\n"
                ev = rt.exception_event(e)
                stderr.write(text)
                models.emit("stderr", text, ev)
        except BaseException as e:
            ev = rt.exception_event(e)
            rt.clean_traceback(e)
            if e.__traceback__ is not None and e.__traceback__.tb_frame.f_code.co_filename == __file__:
                e.__traceback__ = e.__traceback__.tb_next
            result.error = (e, ev)
            result.code = 1
        if result.error is not None:
            to = stderr if type(sys.stderr) is Tee else sys.stderr
            if sys.excepthook is not hook:  # the program wants to report errors its own way
                own_report(result, to)
            if failed is not None:
                failed(result, to)
        finish(threads, last)
    finally:
        lines.stop()
        if collecting:
            gc.enable()
        sys.meta_path.remove(finder)
        deaf()
        show_recorder()
        show_callers()
        sys.setrecursionlimit(limit)
        for g in (sys.stdout, sys.stderr):
            try:
                g.flush()
            except (OSError, ValueError):
                pass
        sys.stdout, sys.stderr, sys.argv = stdout, stderr, old_argv
        if old_main is not None:
            sys.modules["__main__"] = old_main
    result.frame = f
    result.ran = lines.ran if lines.on else None
    if ST.ly is not None:
        rt.fed()
    result.outs = ST.outs
    result.srcs = ST.srcs
    result.events = rt.tick() - first
    result.lost_at = ST.lost_at
    result.thin = ST.thin
    return result
