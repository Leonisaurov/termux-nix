#!/usr/bin/env python3
"""Benchmark determinista de Workstream E (PERF-001/002/004/005).

Uso:
  python3 tests/bench_workstream_e.py --root <checkout> --out <result.json> \
      [--sizes 10,50,100,250,500]

El mismo script se ejecuta contra el baseline (`main`) y contra la rama
candidata con los mismos fixtures sintéticos; mide conteos de operaciones
(consultas de cierre y raíces, aperturas del registro de alternativas,
mutaciones de perfil, bytes temporales) además de tiempo de pared/CPU y RSS.
"""
import argparse
import json
import os
import re
import resource
import shutil
import statistics
import subprocess
import sys
import tempfile
import time
from pathlib import Path

PREFIX = "/data/data/com.termux/files/usr"


def now():
    return time.monotonic()


def child_usage():
    r = resource.getrusage(resource.RUSAGE_CHILDREN)
    return (r.ru_utime, r.ru_stime, r.ru_maxrss)


def run_measured(cmd, env=None, timeout=600, cwd=None):
    """Ejecuta cmd y devuelve (proc, wall_s, cpu_s, maxrss_kb)."""
    u0, s0, _m0 = child_usage()
    t0 = now()
    proc = subprocess.run(cmd, env=env, cwd=cwd, capture_output=True,
                           text=True, timeout=timeout)
    wall = now() - t0
    u1, s1, m1 = child_usage()
    return proc, wall, (u1 - u0) + (s1 - s0), m1


def write_exec(path, content):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content)
    path.chmod(0o755)
    return path


# ---------------------------------------------------------------------------
# Fixture común del hook de perfil (nix/nix-store simulados y deterministas)
# ---------------------------------------------------------------------------

FAKE_NIX_TEMPLATE = r'''#!/usr/bin/env python3
import json, os, re, sys
from pathlib import Path

store = Path(os.environ["FAKE_STORE"])
profile_dir = Path(os.environ["FAKE_PROFILE_DIR"])
default_profile = profile_dir / "default"
log_path = Path(os.environ["FAKE_NIX_LOG"])
args = sys.argv[1:]


def log(entry):
    entry["argv"] = args
    with open(log_path, "a", encoding="utf-8") as fh:
        fh.write(json.dumps(entry, sort_keys=True) + "\n")


def resolve(profile):
    link = Path(profile)
    for _ in range(40):
        if link.is_symlink():
            tgt = os.readlink(link)
            link = Path(os.path.normpath(str(link.parent / tgt)))
        else:
            break
    return link


def load(profile):
    cur = resolve(profile)
    mf = cur / "manifest.json"
    if mf.is_file():
        return json.loads(mf.read_text())
    return {"version": 3, "elements": {}}


def gen_links():
    out = []
    for p in profile_dir.glob("default-*-link"):
        m = re.match(r"default-(\d+)-link$", p.name)
        if m and p.is_symlink():
            out.append((int(m.group(1)), p))
    out.sort()
    return out


def build(manifest, profile):
    links = gen_links()
    num = (links[-1][0] + 1) if links else 1
    gen = store / ("fakegen-%d" % num)
    if gen.exists():
        import shutil
        shutil.rmtree(gen)
    gen.mkdir(parents=True)
    for el in manifest.get("elements", {}).values():
        if not el.get("active", True):
            continue
        for sp in el.get("storePaths", []):
            src = Path(sp)
            if not src.is_dir():
                continue
            for f in sorted(src.rglob("*")):
                rel = f.relative_to(src)
                if rel.parts and rel.parts[0] == "nix-support":
                    continue
                dst = gen / rel
                dst.parent.mkdir(parents=True, exist_ok=True)
                if f.is_dir():
                    dst.mkdir(parents=True, exist_ok=True)
                elif f.is_symlink() or f.is_file():
                    if dst.exists() or dst.is_symlink():
                        dst.unlink()
                    os.symlink(str(f), str(dst))
    (gen / "manifest.json").write_text(
        json.dumps(manifest, indent=2, sort_keys=True) + "\n")
    link = profile_dir / ("default-%d-link" % num)
    if link.exists() or link.is_symlink():
        link.unlink()
    os.symlink(str(gen), str(link))
    tmp = profile_dir / (".default.tmp.%d" % os.getpid())
    if tmp.exists() or tmp.is_symlink():
        tmp.unlink()
    os.symlink(link.name, str(tmp))
    os.replace(str(tmp), str(profile))
    return num


def name_for_path(path):
    base = Path(path).name
    parts = base.split("-", 1)
    name = parts[1] if len(parts) == 2 else base
    m = re.match(r"(.+?)(-\d.*)?$", name)
    return (m.group(1) if m else name) or base


cmd = args[0] if args else ""
if cmd == "profile" and len(args) >= 2:
    sub = args[1]
    profile = None
    rest = []
    remove_elements = []
    i = 2
    while i < len(args):
        a = args[i]
        if a == "--profile":
            profile = args[i + 1]; i += 2
        elif a == "--option":
            i += 3
        elif a == "--priority":
            i += 2
        elif a == "--remove-element":
            remove_elements.append(args[i + 1]); i += 2
        elif a == "--":
            i += 1
        elif a.startswith("-"):
            i += 1
        else:
            rest.append(a); i += 1
    profile = profile or str(default_profile)
    if sub == "list":
        log({"cmd": "profile list", "profile": profile})
        print(json.dumps(load(profile), sort_keys=True))
        sys.exit(0)
    if sub == "add":
        manifest = load(profile)
        elems = manifest.setdefault("elements", {})
        removed = []
        for spec in remove_elements:
            if spec in elems:
                del elems[spec]; removed.append(spec)
            else:
                for k, v in list(elems.items()):
                    if spec in v.get("storePaths", []):
                        del elems[k]; removed.append(k); break
        added = []
        for spec in rest:
            if spec.startswith("termux#"):
                attr = spec.split("#", 1)[1]
                path = json.loads(os.environ["FAKE_FLAKE_MAP"]).get(attr)
                if not path or not Path(path).is_dir():
                    sys.exit("fake nix: atributo desconocido " + spec)
                name = attr
                el = {"storePaths": [path], "active": True, "priority": 5,
                      "attrPath": "packages.x86_64-android." + attr,
                      "originalUrl": "flake:termux"}
            else:
                path = spec
                if not Path(path).is_dir():
                    sys.exit("fake nix: store path inexistente " + spec)
                name = name_for_path(path)
                el = {"storePaths": [path], "active": True, "priority": 5}
            old = elems.get(name)
            if old and old.get("storePaths") == el.get("storePaths") \
                    and old.get("attrPath") == el.get("attrPath") \
                    and old.get("originalUrl") == el.get("originalUrl"):
                continue
            elems[name] = el
            added.append(name)
        num = build(manifest, profile)
        log({"cmd": "profile add", "profile": profile,
             "installables": rest, "remove_elements": remove_elements,
             "removed_elements": removed, "added_elements": added,
             "generation": num})
        sys.exit(0)
    if sub == "remove":
        manifest = load(profile)
        elems = manifest.setdefault("elements", {})
        removed = []
        for spec in rest:
            if spec in elems:
                del elems[spec]; removed.append(spec)
            else:
                for k, v in list(elems.items()):
                    if spec in v.get("storePaths", []):
                        del elems[k]; removed.append(k); break
        num = build(manifest, profile)
        log({"cmd": "profile remove", "profile": profile,
             "elements": rest, "removed": sorted(set(removed)),
             "generation": num})
        sys.exit(0)
    if sub == "upgrade":
        log({"cmd": "profile upgrade", "profile": profile})
        sys.exit(0)
sys.exit("fake nix: orden no soportada " + " ".join(args))
'''

FAKE_NIX_STORE = r'''#!/usr/bin/env python3
import json, os, sys
from pathlib import Path

args = sys.argv[1:]
paths = [a for a in args if a.startswith("/")]
log_path = Path(os.environ["FAKE_STORE_QUERY_LOG"])
with open(log_path, "a", encoding="utf-8") as fh:
    fh.write(json.dumps(paths) + "\n")
if os.environ.get("FAKE_STORE_FAIL") == "1":
    sys.exit(1)
graph_path = Path(os.environ["FAKE_CLOSURE_GRAPH"])
graph = json.loads(graph_path.read_text()) if graph_path.is_file() else {}
out = []
seen = set()


def visit(p):
    if p in seen:
        return
    seen.add(p)
    out.append(p)
    for dep in graph.get(p, []):
        visit(dep)


for p in paths:
    visit(p)
print("\n".join(out))
'''


class HookFixture:
    def __init__(self, repo_root, base):
        self.repo = Path(repo_root)
        self.base = Path(base)
        self.prefix = self.base / "usr"
        self.nix_root = self.prefix / "nix"
        self.store = self.nix_root / "store"
        self.conf = self.nix_root / "etc"
        self.state = self.nix_root / "var" / "lib" / "termux-nix"
        self.profiles = self.nix_root / "var" / "nix" / "profiles"
        self.nix_bin = self.nix_root / "bin"
        for d in (self.store, self.conf, self.state, self.profiles,
                  self.prefix / "bin", self.nix_bin):
            d.mkdir(parents=True, exist_ok=True)
        (self.conf / "nix.conf").write_text(
            "experimental-features = nix-command flakes\n")
        (self.conf / "catalog.tsv").write_text(
            "catalog\t1.0\t/old\n")
        self.nix_log = self.base / "nix.log"
        self.store_log = self.base / "nix-store.log"
        self.graph = self.base / "closure.json"
        self.graph.write_text("{}")
        write_exec(self.prefix / "bin" / "nix", FAKE_NIX_TEMPLATE)
        write_exec(self.prefix / "bin" / "nix-store", FAKE_NIX_STORE)
        write_exec(self.nix_bin / "termux-nix-activate",
                   "#!/bin/sh\nexit 0\n")
        shutil.copy2(self.repo / "scripts" / "termux-nix-closure.py",
                     self.nix_bin / "termux-nix-closure.py")
        shutil.copy2(self.repo / "scripts" / "termux-nix-profile-hook",
                     self.nix_bin / "termux-nix-profile-hook")
        (self.nix_bin / "termux-nix-profile-hook").chmod(0o755)
        self.journal = self.state / "activation.tsv"
        self.journal.write_text("kind\tpath\tsource\tsha256\tbackup\n")
        self.gen1 = self.store / "fakegen-1"
        self.gen1.mkdir(parents=True, exist_ok=True)
        (self.gen1 / "manifest.json").write_text(
            json.dumps({"version": 3, "elements": {}}))
        (self.profiles / "default-1-link").symlink_to(self.gen1)
        (self.profiles / "default").symlink_to("default-1-link")
        (self.state / "activation.current").write_text(str(self.gen1) + "\n")
        self.env = {
            **os.environ,
            "PREFIX": str(self.prefix),
            "FAKE_STORE": str(self.store),
            "FAKE_PROFILE_DIR": str(self.profiles),
            "FAKE_NIX_LOG": str(self.nix_log),
            "FAKE_STORE_QUERY_LOG": str(self.store_log),
            "FAKE_CLOSURE_GRAPH": str(self.graph),
            "FAKE_FLAKE_MAP": json.dumps({}),
        }
        self._gen_num = 1
        self._pkg_num = 0

    def pkg(self, name, version="1.0", *, depends=None, files=None):
        self._pkg_num += 1
        path = self.store / ("%032x-termux-%s-%s-x86_64"
                              % (self._pkg_num, name, version))
        (path / "nix-support").mkdir(parents=True, exist_ok=True)
        (path / "nix-support" / "termux-meta").write_text(
            "pkg=%s\nversion=%s\narch=x86_64\n" % (name, version))
        if depends:
            (path / "nix-support" / "control").mkdir(
                parents=True, exist_ok=True)
            (path / "nix-support" / "control" / "depends").write_text(
                depends)
        for rel, body in (files or {name: "#!/bin/sh\\necho %s\\n" % name}).items():
            f = path / rel
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_text(body)
        return path

    def write_generation(self, elements):
        self._gen_num += 1
        gen = self.store / ("fakegen-%d" % self._gen_num)
        (gen / "bin").mkdir(parents=True, exist_ok=True)
        manifest = {"version": 3, "elements": {}}
        for key, (path, extra) in elements.items():
            el = {"storePaths": [str(path)], "active": True, "priority": 5}
            el.update(extra or {})
            manifest["elements"][key] = el
        (gen / "manifest.json").write_text(json.dumps(manifest))
        link = self.profiles / ("default-%d-link" % self._gen_num)
        link.symlink_to(gen)
        if (self.profiles / "default").is_symlink() or \
                (self.profiles / "default").exists():
            (self.profiles / "default").unlink()
        (self.profiles / "default").symlink_to(link.name)
        return gen

    def run_hook(self, cmd="add", env_extra=None):
        env = {**self.env, **(env_extra or {})}
        proc = subprocess.run(
            ["bash", str(self.nix_bin / "termux-nix-profile-hook"),
             str(self.profiles / "default"), cmd],
            env=env, capture_output=True, text=True, timeout=300)
        if proc.returncode != 0:
            raise RuntimeError(
                "hook falló rc=%d stderr=%s" % (proc.returncode,
                                                  proc.stderr[:2000]))
        return proc

    def clear_logs(self):
        for p in (self.nix_log, self.store_log):
            if p.exists():
                p.unlink()

    def nix_entries(self):
        if not self.nix_log.exists():
            return []
        return [json.loads(l) for l in self.nix_log.read_text().splitlines()
                if l.strip()]

    def store_queries(self):
        if not self.store_log.exists():
            return []
        return [json.loads(l) for l in self.store_log.read_text().splitlines()
                if l.strip()]


# ---------------------------------------------------------------------------
# PERF-001
# ---------------------------------------------------------------------------

def bench_perf1(repo, workdir, sizes):
    results = []
    for size in sizes:
        base = Path(tempfile.mkdtemp(
            prefix="perf1-%d-" % size, dir=workdir))
        fx = HookFixture(repo, base)
        elements = {}
        for i in range(size):
            p = fx.pkg("p%03d" % i)
            elements["p%03d" % i] = (p, {
                "originalUrl": "flake:termux",
                "attrPath": "packages.x86_64-android.p%03d" % i})
        fx.write_generation(elements)
        fx.clear_logs()
        # Calienta la caché inmutable del conjunto previo (si el root la soporta).
        fx.run_hook("add")
        newpkg = fx.pkg("newpkg")
        elements2 = dict(elements)
        elements2["newpkg"] = (newpkg, {
            "originalUrl": "flake:termux",
            "attrPath": "packages.x86_64-android.newpkg"})
        fx.write_generation(elements2)
        fx.clear_logs()
        stats_file = base / "stats.json"
        proc, wall, cpu, rss = run_measured(
            ["bash", str(fx.nix_bin / "termux-nix-profile-hook"),
             str(fx.profiles / "default"), "add"],
            env={**fx.env,
                 "TERMUX_NIX_CLOSURE_STATS_FILE": str(stats_file)})
        if proc.returncode != 0:
            raise RuntimeError("perf1 hook falló: " + proc.stderr[:2000])
        queries = fx.store_queries()
        roots_submitted = sum(
            len([a for a in q if a.startswith("/")]) for q in queries)
        stats = (json.loads(stats_file.read_text())
                 if stats_file.exists() else {})
        # Operación repetida sin cambios (no-op): debe reutilizar caché.
        fx.clear_logs()
        proc2, wall2, cpu2, rss2 = run_measured(
            ["bash", str(fx.nix_bin / "termux-nix-profile-hook"),
             str(fx.profiles / "default"), "add"],
            env={**fx.env})
        if proc2.returncode != 0:
            raise RuntimeError("perf1 noop falló: " + proc2.stderr[:2000])
        queries2 = fx.store_queries()
        roots_submitted2 = sum(
            len([a for a in q if a.startswith("/")]) for q in queries2)
        results.append({
            "entries": size,
            "profile_roots": size + 1,
            "operation": "small_addition_to_large_profile",
            "closure_query_invocations": len(queries),
            "roots_submitted": roots_submitted,
            "mode": stats.get("mode"),
            "wall_s": round(wall, 6),
            "cpu_s": round(cpu, 6),
            "maxrss_kb": rss,
            "repeated_noop_closure_query_invocations": len(queries2),
            "repeated_noop_roots_submitted": roots_submitted2,
            "repeated_noop_wall_s": round(wall2, 6),
        })
        shutil.rmtree(base, ignore_errors=True)
    return results


# ---------------------------------------------------------------------------
# PERF-002
# ---------------------------------------------------------------------------

def materialize_alt_shim(repo, workdir):
    base = Path(tempfile.mkdtemp(prefix="alt-shim-", dir=workdir))
    prefix = base / "prefix"
    (prefix / "bin").mkdir(parents=True)
    store = prefix / "nix" / "store"
    store.mkdir(parents=True)
    pkg = store / "pkg"
    (pkg / "bin").mkdir(parents=True)
    (pkg / "bin" / "tool").write_text("x")
    (pkg / "nix-support" / "control").mkdir(parents=True)
    (pkg / "nix-support" / "control" / "postinst").write_text("#!/bin/sh\ntrue\n")
    gen = store / "gen"
    (gen / "bin").mkdir(parents=True)
    (gen / "bin" / "tool").symlink_to(pkg / "bin" / "tool")
    env = {**os.environ, "PREFIX": str(prefix)}
    proc = subprocess.run(
        ["bash", str(Path(repo) / "scripts" / "termux-nix-activate"),
         "--prefix", str(prefix), "--journal", str(base / "activation.tsv"),
         "--generation", str(gen)],
        env=env, capture_output=True, text=True, timeout=300)
    if proc.returncode != 0:
        raise RuntimeError("no se pudo materializar shim: " + proc.stderr[:2000])
    shim = (prefix / "bin" / "update-alternatives").read_text()
    (prefix / "bin" / "update-alternatives").chmod(0o755)
    shutil.rmtree(base, ignore_errors=True)
    return shim


def parse_reg_open_count(strace_log):
    count = 0
    try:
        text = Path(strace_log).read_text(errors="replace")
    except OSError:
        return 0
    for line in text.splitlines():
        m = re.search(r'openat\([^,]+, "([^"]*)"', line)
        if not m:
            continue
        path = m.group(1)
        if path.endswith("/alternatives.tsv"):
            count += 1
    return count


def bench_perf2(repo, workdir, sizes):
    shim = materialize_alt_shim(repo, workdir)
    has_strace = shutil.which("strace") is not None
    results = []
    scenarios = ("slaves", "masters")
    for scenario in scenarios:
        scenario_results = []
        for size in sizes:
            base = Path(tempfile.mkdtemp(
                prefix="perf2-%s-%d-" % (scenario, size), dir=workdir))
            prefix = base / "prefix"
            (prefix / "bin").mkdir(parents=True)
            (prefix / "var" / "lib" / "termux-nix").mkdir(parents=True)
            etc = prefix / "etc" / "alternatives"
            etc.mkdir(parents=True)
            write_exec(prefix / "bin" / "update-alternatives", shim)
            lines = []
            if scenario == "slaves":
                for ci, cand in enumerate(("a", "b")):
                    cp = prefix / "bin" / cand
                    cp.write_text(cand)
                    lines.append("editor\t%s/bin/editor\t%s\t%d\n"
                                 % (prefix, cp, 10 if ci == 0 else 20))
                    for i in range(size):
                        lines.append(
                            "@slave\teditor\t%s\ts%03d.1.gz\t"
                            "%s/slaves/%s%03d.1.gz\t%s/targets/%s%03d\n"
                            % (cp, i, prefix, cand, i, prefix, cand, i))
            else:
                for i in range(size):
                    for ci, cand in enumerate(("a", "b")):
                        cp = prefix / "bin" / ("m%03d%s" % (i, cand))
                        cp.write_text(cand)
                        lines.append(
                            "m%03d\t%s/bin/m%03d-link\t%s\t%d\n"
                            % (i, prefix, i, cp, 10 + ci))
            (prefix / "var" / "lib" / "termux-nix" /
             "alternatives.tsv").write_text("".join(lines))
            (prefix / "var" / "lib" / "termux-nix" /
             "alternatives.current").write_text("")
            env = {**os.environ, "PREFIX": str(prefix)}
            strace_log = base / "strace.log"
            cmd = [str(prefix / "bin" / "update-alternatives"),
                   "--refresh-all"]
            if has_strace:
                cmd = ["strace", "-f", "-e", "trace=openat",
                       "-o", str(strace_log)] + cmd
            proc, wall, cpu, rss = run_measured(cmd, env=env, timeout=300)
            if proc.returncode != 0:
                raise RuntimeError(
                    "perf2 %s/%d falló: %s"
                    % (scenario, size, proc.stderr[:2000]))
            scenario_results.append({
                "entries": size,
                "registry_rows": len(lines),
                "operation": "--refresh-all",
                "registry_open_count": (
                    parse_reg_open_count(strace_log) if has_strace else None),
                "wall_s": round(wall, 6),
                "cpu_s": round(cpu, 6),
                "maxrss_kb": rss,
            })
            # Operación ordinaria de consulta sobre el mismo registro.
            if scenario == "slaves":
                qcmd = [str(prefix / "bin" / "update-alternatives"),
                        "--query", "editor"]
                qproc, qwall, qcpu, qrss = run_measured(
                    qcmd, env=env, timeout=120)
                if qproc.returncode != 0:
                    raise RuntimeError("perf2 query falló: "
                                       + qproc.stderr[:2000])
                scenario_results[-1]["query_wall_s"] = round(qwall, 6)
                scenario_results[-1]["query_cpu_s"] = round(qcpu, 6)
            shutil.rmtree(base, ignore_errors=True)
        results.extend(scenario_results)
    return results


# ---------------------------------------------------------------------------
# PERF-004
# ---------------------------------------------------------------------------

def extract_capture_helper(repo):
    """Extrae el helper Python embebido de termux-nix-activate (si existe)."""
    text = (Path(repo) / "scripts" / "termux-nix-activate").read_text()
    start = text.find("cat > \"$TOOL_DIR/_nix_activate.py\" <<'PYHELPER'")
    if start < 0:
        return None
    start = text.find("\n", start) + 1
    end = text.find("\nPYHELPER\n", start)
    if end < 0:
        return None
    body = text[start:end]
    if "def mode_capture" not in body:
        return None
    return body


def poll_temp_peak(base, stop_event):
    peak = 0
    while not stop_event.is_set():
        total = 0
        for p in base.rglob("maint-out.*"):
            try:
                total += p.stat().st_size
            except OSError:
                pass
        for p in base.rglob("maint-status.*"):
            try:
                total += p.stat().st_size
            except OSError:
                pass
        if total > peak:
            peak = total
        time.sleep(0.002)
    return peak


def bench_perf4(repo, workdir, sizes):
    import threading
    helper_body = extract_capture_helper(repo)
    cases = []
    for raw_kb in (1, 64, 1024):
        for budget in (4096, 65536):
            cases.append({
                "case": "output_%dKiB_budget_%d" % (raw_kb, budget),
                "raw_size": raw_kb * 1024,
                "budget": budget,
                "late_error": True,
                "exit_code": 0,
            })
    cases.append({
        "case": "output_1024KiB_budget_4096_exit7",
        "raw_size": 1024 * 1024,
        "budget": 4096,
        "late_error": False,
        "exit_code": 7,
    })
    results = []
    for case in cases:
        base = Path(tempfile.mkdtemp(
            prefix="perf4-%s-" % case["case"], dir=workdir))
        prefix = base / "prefix"
        (prefix / "bin").mkdir(parents=True)
        store = prefix / "nix" / "store"
        store.mkdir(parents=True)
        journal = base / "activation.tsv"
        # sleep propio en el PATH de mantenimiento para observar el pico
        # temporal mientras el script sigue vivo tras emitir la salida.
        sleep_bin = prefix / "bin" / "sleep"
        sleep_bin.write_text("#!/bin/sh\nexec /bin/sleep \"$@\"\n")
        sleep_bin.chmod(0o755)
        pkg = store / ("%032x-termux-pkg1-1.0-x86_64" % 1)
        (pkg / "bin").mkdir(parents=True)
        (pkg / "bin" / "tool").write_text("x")
        ctl = pkg / "nix-support" / "control"
        ctl.mkdir(parents=True)
        n_lines = max(1, case["raw_size"] // 101)
        body = (
            "#!/bin/sh\n"
            "export LC_ALL=C\n"
            "i=0\n"
            "while [ $i -lt %d ]; do\n"
            "  printf '%%0100d\\n' \"$i\"\n"
            "  i=$((i + 1))\n"
            "done\n"
            "sleep 0.2\n" % n_lines)
        if case["late_error"]:
            body += "printf 'Traceback (most recent call last):\\n' >&2\n"
        body += "exit %d\n" % case["exit_code"]
        (ctl / "postinst").write_text(body)
        (pkg / "nix-support" / "termux-meta").write_text(
            "pkg=pkg1\nversion=1.0\narch=x86_64\n")
        gen = store / "gen-a"
        (gen / "bin").mkdir(parents=True)
        (gen / "bin" / "tool").symlink_to(pkg / "bin" / "tool")
        env = {**os.environ, "PREFIX": str(prefix),
               "TERMUX_NIX_MAINT_OUTPUT_BUDGET": str(case["budget"])}
        cmd = ["bash", str(Path(repo) / "scripts" / "termux-nix-activate"),
               "--prefix", str(prefix), "--journal", str(journal),
               "--generation", str(gen)]
        stop = threading.Event()
        holder = {}
        t = threading.Thread(
            target=lambda: holder.setdefault(
                "peak", poll_temp_peak(base, stop)))
        t.start()
        proc, wall, cpu, rss = run_measured(cmd, env=env, timeout=300)
        stop.set()
        t.join()
        observed_peak = holder.get("peak", 0)
        deterministic_temp = None
        if helper_body is not None:
            helper = base / "capture_helper.py"
            helper.write_text(helper_body)
            out = base / "direct-out.txt"
            status = base / "direct-status.txt"
            raw = (b"linea de salida controlada\n" * (case["raw_size"] // 31))
            d = subprocess.run(
                [sys.executable, str(helper), "capture", str(out),
                 str(case["budget"]), str(status)],
                input=raw, capture_output=True, timeout=120)
            if d.returncode != 0:
                raise RuntimeError("capture directo falló: "
                                   + d.stderr.decode("utf-8", "replace"))
            deterministic_temp = out.stat().st_size + status.stat().st_size
        results.append({
            "case": case["case"],
            "raw_output_bytes_approx": case["raw_size"],
            "budget_bytes": case["budget"],
            "exit_code_expected": case["exit_code"],
            "late_masked_error": case["late_error"],
            "engine_rc": proc.returncode,
            "replay_bytes_stderr": len(proc.stderr.encode("utf-8")),
            "truncation_reported": "truncada" in proc.stderr,
            "masked_error_reported": "error enmascarado" in proc.stderr,
            "failed_logged": "\tfailed\tpkg1\t" in (
                (base / "maintenance.log.tsv").read_text()
                if (base / "maintenance.log.tsv").exists() else ""),
            "failed_masked_logged": "failed-masked" in (
                (base / "maintenance.log.tsv").read_text()
                if (base / "maintenance.log.tsv").exists() else ""),
            "temp_peak_observed_bytes": observed_peak,
            "temp_file_deterministic_bytes": deterministic_temp,
            "leftover_temp_files": len(
                list(base.rglob("maint-out.*"))
                + list(base.rglob("maint-status.*"))),
            "wall_s": round(wall, 6),
            "cpu_s": round(cpu, 6),
            "maxrss_kb": rss,
        })
        shutil.rmtree(base, ignore_errors=True)
    return results


# ---------------------------------------------------------------------------
# PERF-005
# ---------------------------------------------------------------------------

def bench_perf5(repo, workdir, sizes):
    results = []
    for size in sizes:
        base = Path(tempfile.mkdtemp(
            prefix="perf5-%d-" % size, dir=workdir))
        fx = HookFixture(repo, base)
        app = fx.pkg("app", "1.0")
        old_dep = fx.pkg("libdep", "1.0", files={"libdep.so": "old"})
        new_dep = fx.pkg("libdep", "2.0", files={"libdep.so": "new"})
        new_app = fx.pkg("newapp", "1.0",
                          depends="libdep (>= 2.0)\n")
        elements = {"app": (app, {"originalUrl": "flake:termux"}),
                    "libdep": (old_dep, {})}
        for i in range(size):
            p = fx.pkg("base%03d" % i)
            elements["base%03d" % i] = (
                p, {"originalUrl": "flake:termux",
                    "attrPath": "packages.x86_64-android.base%03d" % i})
        fx.write_generation(elements)
        fx.graph.write_text(json.dumps({
            str(old_dep): [], str(new_app): [str(new_dep)],
            str(new_dep): []}))
        fx.clear_logs()
        fx.run_hook("add")  # calienta caché de cierre si existe
        elements2 = dict(elements)
        elements2["newapp"] = (new_app, {
            "originalUrl": "flake:termux",
            "attrPath": "packages.x86_64-android.newapp"})
        fx.write_generation(elements2)
        fx.clear_logs()
        proc, wall, cpu, rss = run_measured(
            ["bash", str(fx.nix_bin / "termux-nix-profile-hook"),
             str(fx.profiles / "default"), "add"],
            env=fx.env)
        if proc.returncode != 0:
            raise RuntimeError("perf5 hook falló: " + proc.stderr[:2000])
        entries = fx.nix_entries()
        mutations = [e for e in entries if e.get("cmd") in (
            "profile add", "profile remove", "profile upgrade")]
        removes = [e for e in entries if e.get("cmd") == "profile remove"]
        adds = [e for e in entries if e.get("cmd") == "profile add"]
        generations = sorted({
            e.get("generation") for e in mutations
            if e.get("generation") is not None})
        manifest = json.loads(
            (Path(os.path.realpath(str(fx.profiles / "default")))
             / "manifest.json").read_text())
        paths = [p for el in manifest.get("elements", {}).values()
                 for p in el.get("storePaths", [])]
        results.append({
            "entries": size,
            "operation": "reconciliation_with_remove_and_add",
            "profile_mutations": len(mutations),
            "profile_remove_calls": len(removes),
            "profile_add_calls": len(adds),
            "generations_created": len(generations),
            "remove_elements_seen": [
                x for e in adds for x in e.get("remove_elements", [])],
            "final_has_new_dep": str(new_dep) in paths,
            "final_has_old_dep": str(old_dep) in paths,
            "final_has_new_app": str(new_app) in paths,
            "wall_s": round(wall, 6),
            "cpu_s": round(cpu, 6),
            "maxrss_kb": rss,
        })
        shutil.rmtree(base, ignore_errors=True)
    return results


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--sizes", default="10,50,100,250,500")
    args = ap.parse_args()
    root = Path(args.root).resolve()
    sizes = [int(x) for x in args.sizes.split(",") if x.strip()]
    workdir = Path(tempfile.mkdtemp(prefix="bench-workstream-e-"))
    try:
        head = subprocess.run(
            ["git", "-C", str(root), "rev-parse", "HEAD"],
            capture_output=True, text=True).stdout.strip()
        result = {
            "root": str(root),
            "git_head": head,
            "sizes": sizes,
            "perf001": bench_perf1(root, workdir, sizes),
            "perf002": bench_perf2(root, workdir, sizes),
            "perf004": bench_perf4(root, workdir, sizes),
            "perf005": bench_perf5(root, workdir, sizes),
        }
        Path(args.out).write_text(
            json.dumps(result, indent=2, sort_keys=True) + "\n")
        print(json.dumps(result, indent=2, sort_keys=True))
    finally:
        shutil.rmtree(workdir, ignore_errors=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
