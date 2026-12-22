#!/usr/bin/env python3
"""Tests de perfiles declarativos (scripts/termux-nix-env.py) con nix falso."""
import json
import os
import stat
import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "termux-nix-env.py"

FAKE_NIX = r'''#!PYTHON
import json, os, sys
state_path = os.environ["FAKE_NIX_STATE"]
outs = json.loads(open(os.environ["FAKE_NIX_OUTS"], encoding="utf-8").read())
def load():
    if os.path.exists(state_path):
        return json.load(open(state_path, encoding="utf-8"))
    return {"profiles": {}}
def save(st):
    json.dump(st, open(state_path, "w", encoding="utf-8"), sort_keys=True)
def profile_state(st, prof):
    return st["profiles"].setdefault(prof, {"seq": 0, "history": [], "links": {}})
def current_link(st, prof):
    ps = st["profiles"].get(prof)
    if not ps or not ps["history"]:
        return None
    return ps["history"][-1]
def active(st, prof):
    link = current_link(st, prof)
    if link is None:
        return None
    return st["profiles"][prof]["links"][link]
def refresh_symlink(prof, link):
    try:
        os.unlink(prof)
    except FileNotFoundError:
        pass
    if link is not None:
        os.makedirs(os.path.dirname(prof), exist_ok=True)
        os.symlink(link, prof)
def fail_if(cmd, arg=""):
    spec = os.environ.get("FAKE_NIX_FAIL_ON", "")
    for part in spec.split(","):
        if not part:
            continue
        if part == cmd or part == f"{cmd}:{arg}":
            sys.stderr.write(f"fake nix fallo forzado en {cmd} {arg}\n")
            raise SystemExit(1)
args = sys.argv[1:]
if not args:
    raise SystemExit(2)
if args[0] == "build":
    inst = next(a for a in args[1:] if "#" in a)
    attr = inst.rsplit("#", 1)[1]
    if attr not in outs:
        sys.stderr.write(f"fake nix: attr desconocido {attr}\n")
        raise SystemExit(1)
    path = outs[attr]
    os.makedirs(path, exist_ok=True)
    print(path)
    raise SystemExit(0)
if args[0] == "profile":
    sub = args[1]
    if "--profile" not in args:
        raise SystemExit(2)
    prof = args[args.index("--profile") + 1]
    st = load()
    if sub == "list":
        paths = active(st, prof)
        if paths is None:
            sys.stderr.write("fake nix: perfil no existe\n")
            raise SystemExit(1)
        elems = {}
        for p in paths:
            if isinstance(p, dict):
                continue
            elems[os.path.basename(p)] = {
                "active": True, "storePaths": [p], "priority": 5}
        print(json.dumps({"version": 3, "elements": elems}))
        raise SystemExit(0)
    if sub in ("add", "remove"):
        paths = active(st, prof)
        if paths is None:
            if sub == "remove":
                raise SystemExit(1)
            paths = []
        target = args[-1]
        fail_if(sub, target)
        ps = profile_state(st, prof)
        cur = [p for p in paths if isinstance(p, str)]
        if sub == "add":
            if target not in cur:
                cur.append(target)
        else:
            if target not in cur:
                sys.stderr.write("fake nix: no está en el perfil\n")
                raise SystemExit(1)
            cur = [p for p in cur if p != target]
        ps["seq"] += 1
        link = f"{os.path.basename(prof)}-{ps['seq']}-link"
        ps["links"][link] = sorted(cur)
        ps["history"].append(link)
        save(st)
        refresh_symlink(prof, link)
        raise SystemExit(0)
    if sub == "rollback":
        fail_if("rollback", "")
        ps = st["profiles"].get(prof)
        if not ps or len(ps["history"]) < 2:
            sys.stderr.write("fake nix: sin generación anterior\n")
            raise SystemExit(1)
        ps["history"].pop()
        link = ps["history"][-1]
        save(st)
        refresh_symlink(prof, link)
        raise SystemExit(0)
sys.stderr.write(f"fake nix: comando no soportado {args}\n")
raise SystemExit(2)
'''


class DeclarativeEnvTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.bin = self.root / "bin"
        self.bin.mkdir()
        self.nix_root = self.root / "nix"
        self.prefix = self.root / "usr"
        self.store = self.root / "store"
        self.store.mkdir()
        self.nix = self.bin / "nix"
        self.nix.write_text(
            FAKE_NIX.replace("PYTHON", sys.executable), encoding="utf-8")
        self.nix.chmod(0o755)
        self.outs = {
            "pkgA": str(self.store / "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa-pkgA"),
            "pkgB": str(self.store / "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb-pkgB"),
            "pkgC": str(self.store / "cccccccccccccccccccccccccccccccc-pkgC"),
        }
        for path in self.outs.values():
            Path(path).mkdir()
        self.outs_file = self.root / "outs.json"
        self.outs_file.write_text(json.dumps(self.outs), encoding="utf-8")
        self.state_file = self.root / "nix-state.json"
        self.env = dict(os.environ)
        self.env.update({
            "PATH": str(self.bin) + ":" + os.environ.get("PATH", ""),
            "PREFIX": str(self.prefix),
            "NIX_ROOT": str(self.nix_root),
            "FAKE_NIX_STATE": str(self.state_file),
            "FAKE_NIX_OUTS": str(self.outs_file),
        })
        self.env.pop("NIX_CONF_DIR", None)
        self.env.pop("FAKE_NIX_FAIL_ON", None)

    def spec(self, name, packages, variables=None, flake="tarball+https://example.invalid/multiarch.tar.gz"):
        doc = {"schema": 1, "flake": flake, "packages": list(packages)}
        if variables is not None:
            doc["variables"] = variables
        path = self.root / name
        path.write_text(json.dumps(doc), encoding="utf-8")
        return path

    def run_cli(self, *args, env=None, expect=0):
        e = dict(self.env)
        if env:
            e.update(env)
        proc = subprocess.run(
            [sys.executable, str(SCRIPT), *map(str, args)],
            capture_output=True, text=True, env=e)
        self.assertEqual(proc.returncode, expect,
                         msg=f"args={args}\nstdout={proc.stdout}\nstderr={proc.stderr}")
        return proc

    def profile_link(self, name="dev"):
        p = self.nix_root / "var/nix/profiles/declarative" / name
        return os.readlink(p) if os.path.islink(p) else None

    def test_plan_apply_noop_rollback_y_aislamiento(self):
        v1 = self.spec("v1.json", ["pkgA"], {"FOO": "one"})
        # plan no muta el perfil
        plan = self.run_cli("plan", "--profile", "dev", "--spec", v1, "--json")
        doc = json.loads(plan.stdout)
        self.assertTrue(doc["changed"])
        self.assertEqual(doc["add"], [self.outs["pkgA"]])
        self.assertEqual(doc["remove"], [])
        self.assertIsNone(self.profile_link("dev"))
        # apply sin --yes no muta
        self.run_cli("apply", "--profile", "dev", "--spec", v1, expect=2)
        self.assertIsNone(self.profile_link("dev"))
        # apply v1
        self.run_cli("apply", "--profile", "dev", "--spec", v1, "--yes")
        first_link = self.profile_link("dev")
        self.assertIsNotNone(first_link)
        show = json.loads(self.run_cli(
            "show", "--profile", "dev", "--json").stdout)
        self.assertEqual(show["paths"], [self.outs["pkgA"]])
        self.assertEqual(show["historyGenerations"], 1)
        self.assertEqual(show["spec"]["variables"], {"FOO": "one"})
        # apply idéntico: NO-OP y sin nueva generación
        out = self.run_cli("apply", "--profile", "dev", "--spec", v1, "--yes")
        self.assertIn("NO-OP", out.stdout)
        self.assertEqual(self.profile_link("dev"), first_link)
        show2 = json.loads(self.run_cli(
            "show", "--profile", "dev", "--json").stdout)
        self.assertEqual(show2["historyGenerations"], 1)
        # plan v2 muestra ADD y REMOVE sin cambiar
        v2 = self.spec("v2.json", ["pkgB"], {"FOO": "two"})
        plan2 = json.loads(self.run_cli(
            "plan", "--profile", "dev", "--spec", v2, "--json").stdout)
        self.assertEqual(plan2["add"], [self.outs["pkgB"]])
        self.assertEqual(plan2["remove"], [self.outs["pkgA"]])
        self.assertEqual(self.profile_link("dev"), first_link)
        # aplicar v2 (add B + remove A => varias generaciones Nix)
        self.run_cli("apply", "--profile", "dev", "--spec", v2, "--yes")
        v2_link = self.profile_link("dev")
        self.assertNotEqual(v2_link, first_link)
        show3 = json.loads(self.run_cli(
            "show", "--profile", "dev", "--json").stdout)
        self.assertEqual(show3["paths"], [self.outs["pkgB"]])
        self.assertEqual(show3["historyGenerations"], 2)
        self.assertEqual(show3["spec"]["variables"], {"FOO": "two"})
        # segundo perfil aislado
        vc = self.spec("vc.json", ["pkgC"], {"FOO": "three"})
        self.run_cli("apply", "--profile", "other", "--spec", vc, "--yes")
        show_other = json.loads(self.run_cli(
            "show", "--profile", "other", "--json").stdout)
        self.assertEqual(show_other["paths"], [self.outs["pkgC"]])
        show_dev = json.loads(self.run_cli(
            "show", "--profile", "dev", "--json").stdout)
        self.assertEqual(show_dev["paths"], [self.outs["pkgB"]])
        # rollback declarativo vuelve a v1 aunque apply usara 2 generaciones
        self.run_cli("rollback", "--profile", "dev", expect=2)
        self.run_cli("rollback", "--profile", "dev", "--yes")
        self.assertEqual(self.profile_link("dev"), first_link)
        rb = json.loads(self.run_cli("show", "--profile", "dev", "--json").stdout)
        self.assertEqual(rb["paths"], [self.outs["pkgA"]])
        self.assertEqual(rb["spec"]["variables"], {"FOO": "one"})
        self.assertEqual(rb["historyGenerations"], 1)
        # rollback sin generación anterior falla
        self.run_cli("rollback", "--profile", "dev", "--yes", expect=1)
        # list
        listed = json.loads(self.run_cli("list", "--json").stdout)
        names = [p["name"] for p in listed["profiles"]]
        self.assertIn("dev", names)
        self.assertIn("other", names)

    def test_apply_fallido_restaura_generacion_previa(self):
        v1 = self.spec("v1.json", ["pkgA"], {"FOO": "one"})
        self.run_cli("apply", "--profile", "dev", "--spec", v1, "--yes")
        link1 = self.profile_link("dev")
        v2 = self.spec("v2.json", ["pkgB"], {"FOO": "two"})
        # add B ocurre, remove A falla -> debe volver a link1 y no guardar spec v2
        proc = self.run_cli(
            "apply", "--profile", "dev", "--spec", v2, "--yes", expect=1,
            env={"FAKE_NIX_FAIL_ON": f"remove:{self.outs['pkgA']}"})
        self.assertIn("remove", proc.stderr)
        self.assertEqual(self.profile_link("dev"), link1)
        show = json.loads(self.run_cli(
            "show", "--profile", "dev", "--json").stdout)
        self.assertEqual(show["paths"], [self.outs["pkgA"]])
        self.assertEqual(show["spec"]["variables"], {"FOO": "one"})
        self.assertEqual(show["historyGenerations"], 1)

    def test_run_aplica_variables_y_path_del_perfil(self):
        v1 = self.spec("v1.json", ["pkgA"], {"FOO": "bar"})
        self.run_cli("apply", "--profile", "dev", "--spec", v1, "--yes")
        profile = self.nix_root / "var/nix/profiles/declarative/dev"
        proc = self.run_cli(
            "run", "--profile", "dev", "--", "/bin/sh", "-c",
            'printf "%s|%s|%s" "$FOO" "$TERMUX_NIX_ENV" "$PATH"')
        self.assertTrue(proc.stdout.startswith(f"bar|dev|{profile}/bin:"),
                        proc.stdout)
        # spec inválida / nombre inválido
        bad = self.root / "bad.json"
        for doc in (
            {"schema": 1, "flake": "x", "packages": []},
            {"schema": 1, "flake": "x", "packages": ["a", "a"]},
            {"schema": 1, "flake": "x", "packages": ["a"], "raro": 1},
            {"schema": 1, "flake": "x", "packages": ["a"],
             "variables": {"1BAD": "v"}},
            {"schema": 2, "flake": "x", "packages": ["a"]},
        ):
            bad.write_text(json.dumps(doc), encoding="utf-8")
            self.run_cli("plan", "--profile", "dev", "--spec", bad, expect=2)
        self.run_cli("show", "--profile", "../x", expect=2)


if __name__ == "__main__":
    unittest.main()
