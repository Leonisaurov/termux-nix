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

    def test_primer_apply_fallido_no_deja_perfil_ni_tx(self):
        v1 = self.spec("v1.json", ["pkgA", "pkgB"], {"FOO": "one"})
        proc = self.run_cli(
            "apply", "--profile", "dev", "--spec", v1, "--yes", expect=1,
            env={"FAKE_NIX_FAIL_ON": f"add:{self.outs['pkgB']}"})
        # Re-propaga el error original, sin error de restauración.
        self.assertIn("add", proc.stderr)
        self.assertNotIn("no se pudo restaurar", proc.stderr)
        profile = self.nix_root / "var/nix/profiles/declarative/dev"
        self.assertFalse(os.path.lexists(profile))
        self.assertIsNone(self.profile_link("dev"))
        tx = self.nix_root / "var/lib/termux-nix/envs/dev/tx.json"
        self.assertFalse(tx.exists())
        show = json.loads(self.run_cli(
            "show", "--profile", "dev", "--json").stdout)
        self.assertEqual(show["historyGenerations"], 0)

    def test_apply_interrumpido_se_recupera_en_siguiente_apply(self):
        v1 = self.spec("v1.json", ["pkgA"], {"FOO": "one"})
        self.run_cli("apply", "--profile", "dev", "--spec", v1, "--yes")
        link1 = self.profile_link("dev")
        prof_dir = self.nix_root / "var/nix/profiles/declarative"
        state = self.nix_root / "var/lib/termux-nix/envs/dev"
        old_gen_file = prof_dir / "dev-1-link"
        old_gen_file.symlink_to(self.outs["pkgA"])
        hist_file = state / "history.json"
        spec_file = state / "spec.json"
        hist1 = json.loads(hist_file.read_text(encoding="utf-8"))
        spec1 = json.loads(spec_file.read_text(encoding="utf-8"))
        # Simula un apply interrumpido: tx.json presente, perfil apuntando a
        # una generación nueva y spec/history parcialmente actualizados.
        tx = {
            "schema": 1, "op": "apply",
            "before_link": link1,
            "before_links": [str(old_gen_file)],
            "before_spec": spec1,
            "before_history": hist1,
        }
        (state / "tx.json").write_text(json.dumps(tx), encoding="utf-8")
        new_gen_file = prof_dir / "dev-2-link"
        new_gen_file.symlink_to(self.outs["pkgB"])
        profile = prof_dir / "dev"
        profile.unlink()
        profile.symlink_to("dev-2-link")
        spec_file.write_text(json.dumps(dict(
            spec1, variables={"FOO": "interrupted"})), encoding="utf-8")
        hist_file.write_text(json.dumps(hist1 + [{
            "link": "dev-2-link", "paths": [self.outs["pkgB"]],
            "spec": spec1}]), encoding="utf-8")
        # El siguiente apply recupera antes de planificar (v1 ya coincide).
        out = self.run_cli("apply", "--profile", "dev", "--spec", v1, "--yes")
        self.assertIn("NO-OP", out.stdout)
        self.assertEqual(self.profile_link("dev"), link1)
        self.assertTrue(old_gen_file.is_symlink())
        self.assertFalse(os.path.lexists(new_gen_file))
        self.assertFalse((state / "tx.json").exists())
        show = json.loads(self.run_cli(
            "show", "--profile", "dev", "--json").stdout)
        self.assertEqual(show["historyGenerations"], 1)
        self.assertEqual(show["spec"]["variables"], {"FOO": "one"})

    def test_noop_con_spec_distinta_registra_historial_y_rollback(self):
        v1 = self.spec("v1.json", ["pkgA"], {"FOO": "one"})
        v1b = self.spec("v1b.json", ["pkgA"], {"FOO": "oneB"})
        self.run_cli("apply", "--profile", "dev", "--spec", v1, "--yes")
        link1 = self.profile_link("dev")
        out = self.run_cli("apply", "--profile", "dev", "--spec", v1b, "--yes")
        self.assertIn("NO-OP", out.stdout)
        self.assertEqual(self.profile_link("dev"), link1)
        show = json.loads(self.run_cli(
            "show", "--profile", "dev", "--json").stdout)
        self.assertEqual(show["historyGenerations"], 2)
        self.assertEqual(show["spec"]["variables"], {"FOO": "oneB"})
        self.run_cli("rollback", "--profile", "dev", "--yes")
        self.assertEqual(self.profile_link("dev"), link1)
        show2 = json.loads(self.run_cli(
            "show", "--profile", "dev", "--json").stdout)
        self.assertEqual(show2["historyGenerations"], 1)
        self.assertEqual(show2["spec"]["variables"], {"FOO": "one"})

    def test_rollback_mismatch_restaura_enlace_previo(self):
        v1 = self.spec("v1.json", ["pkgA"], {"FOO": "one"})
        v2 = self.spec("v2.json", ["pkgB"], {"FOO": "two"})
        self.run_cli("apply", "--profile", "dev", "--spec", v1, "--yes")
        self.run_cli("apply", "--profile", "dev", "--spec", v2, "--yes")
        link2 = self.profile_link("dev")
        state = self.nix_root / "var/lib/termux-nix/envs/dev"
        hist_file = state / "history.json"
        hist = json.loads(hist_file.read_text(encoding="utf-8"))
        hist[-2]["paths"] = [self.outs["pkgC"]]
        hist_file.write_text(json.dumps(hist), encoding="utf-8")
        proc = self.run_cli(
            "rollback", "--profile", "dev", "--yes", expect=1)
        self.assertIn("no coincide", proc.stderr)
        # El enlace pre-rollback debe quedar restaurado y el historial intacto.
        self.assertEqual(self.profile_link("dev"), link2)
        kept = json.loads(hist_file.read_text(encoding="utf-8"))
        self.assertEqual(len(kept), 2)
        self.assertEqual(kept[-1]["spec"]["variables"], {"FOO": "two"})
        self.assertEqual(
            json.loads((state / "spec.json").read_text(
                encoding="utf-8"))["variables"], {"FOO": "two"})
        self.assertFalse((state / "tx.json").exists())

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


    def test_spec_json_malformado_o_invalido_no_muta(self):
        cases = {
            "syntax": "{truncado",
            "top-level": "[]",
            "duplicate-key": (
                '{"schema": 1, "schema": 1, "flake": "x", "packages": ["pkgA"]}'),
            "schema-bool": (
                '{"schema": true, "flake": "x", "packages": ["pkgA"]}'),
            "nan": '{"schema": 1, "flake": NaN, "packages": ["pkgA"]}',
        }
        for label, body in cases.items():
            with self.subTest(label=label):
                bad = self.root / f"bad-{label}.json"
                bad.write_text(body, encoding="utf-8")
                proc = self.run_cli(
                    "apply", "--profile", "dev", "--spec", bad,
                    "--yes", expect=2)
                self.assertNotIn("Traceback", proc.stderr)
                self.assertIn("termux-nix env:", proc.stderr)
                self.assertIsNone(self.profile_link("dev"))
                self.assertFalse(
                    (self.nix_root / "var/lib/termux-nix/envs/dev/tx.json"
                     ).exists())

    def test_spec_invalid_utf8_o_ilegible_controlado(self):
        bad = self.root / "bad-utf8.json"
        bad.write_bytes(b'{"schema":1,"flake":"\xff","packages":["pkgA"]}')
        proc = self.run_cli(
            "apply", "--profile", "dev", "--spec", bad, "--yes", expect=2)
        self.assertNotIn("Traceback", proc.stderr)
        self.assertIn("UTF-8", proc.stderr)

        if os.geteuid() != 0:
            unreadable = self.root / "unreadable.json"
            unreadable.write_text(
                json.dumps({"schema": 1, "flake": "x",
                             "packages": ["pkgA"]}))
            unreadable.chmod(0)
            try:
                proc2 = self.run_cli(
                    "apply", "--profile", "dev", "--spec", unreadable,
                    "--yes", expect=2)
            finally:
                unreadable.chmod(0o644)
            self.assertNotIn("Traceback", proc2.stderr)
            self.assertIn("no se pudo leer", proc2.stderr)

    def test_show_y_apply_detectan_spec_guardada_corrupta(self):
        v1 = self.spec("v1.json", ["pkgA"], {"FOO": "one"})
        self.run_cli("apply", "--profile", "dev", "--spec", v1, "--yes")
        link1 = self.profile_link("dev")
        state = self.nix_root / "var/lib/termux-nix/envs/dev"
        (state / "spec.json").write_text("{corrupto", encoding="utf-8")
        proc = self.run_cli("show", "--profile", "dev", expect=2)
        self.assertNotIn("Traceback", proc.stderr)
        self.assertIn("JSON inválido", proc.stderr)
        self.assertEqual(self.profile_link("dev"), link1)

        # Aplicar una spec externa válida no puede sobrescribir en silencio
        # la spec guardada corrupta ni mutar el perfil.
        v2 = self.spec("v2.json", ["pkgB"], {"FOO": "two"})
        proc2 = self.run_cli(
            "apply", "--profile", "dev", "--spec", v2, "--yes", expect=2)
        self.assertNotIn("Traceback", proc2.stderr)
        self.assertEqual(self.profile_link("dev"), link1)
        self.assertEqual((state / "spec.json").read_text(), "{corrupto")

    def test_historial_corrupto_o_tipo_incorrecto_falla_controlado(self):
        v1 = self.spec("v1.json", ["pkgA"], {"FOO": "one"})
        self.run_cli("apply", "--profile", "dev", "--spec", v1, "--yes")
        state = self.nix_root / "var/lib/termux-nix/envs/dev"
        hist = state / "history.json"
        original = hist.read_text()
        for label, body in (
                ("syntax", "{truncado"),
                ("top-level", "{}"),
                ("entry", '[{"link": 5, "paths": [], "spec": null}]'),
                ("nested", '[{"link": "x", "paths": "no-lista", "spec": null}]'),
                ("spec", '[{"link": "x", "paths": [], "spec": {"schema": 9}}]')):
            with self.subTest(label=label):
                hist.write_text(body, encoding="utf-8")
                proc = self.run_cli("show", "--profile", "dev", expect=1)
                self.assertNotIn("Traceback", proc.stderr)
                proc2 = self.run_cli("list", "--json", expect=0)
                self.assertNotIn("Traceback", proc2.stderr)
        hist.write_text(original, encoding="utf-8")

    def test_tx_corrupto_se_conserva_como_evidencia_y_no_muta(self):
        v1 = self.spec("v1.json", ["pkgA"], {"FOO": "one"})
        self.run_cli("apply", "--profile", "dev", "--spec", v1, "--yes")
        link1 = self.profile_link("dev")
        state = self.nix_root / "var/lib/termux-nix/envs/dev"
        tx = state / "tx.json"
        tx.write_text("{truncado", encoding="utf-8")
        proc = self.run_cli(
            "apply", "--profile", "dev", "--spec", v1, "--yes", expect=1)
        self.assertNotIn("Traceback", proc.stderr)
        self.assertIn("transacción pendiente", proc.stderr)
        self.assertEqual(tx.read_text(), "{truncado")
        self.assertEqual(self.profile_link("dev"), link1)

    def test_profile_list_json_invalido_falla_sin_mutar(self):
        v1 = self.spec("v1.json", ["pkgA"], {"FOO": "one"})
        self.run_cli("apply", "--profile", "dev", "--spec", v1, "--yes")
        link1 = self.profile_link("dev")
        real = self.nix.with_name("nix.real")
        os.replace(self.nix, real)
        self.nix.write_text(
            "#!/bin/sh\n"
            "if [ \"$1 $2\" = \"profile list\" ]; then\n"
            "  printf '{malformado'\n"
            "  exit 0\n"
            "fi\n"
            f"exec {sys.executable} {real} \"$@\"\n",
            encoding="utf-8")
        self.nix.chmod(0o755)
        for args in (("show", "--profile", "dev"),
                      ("list", "--json"),
                      ("apply", "--profile", "dev", "--spec", v1, "--yes")):
            proc = self.run_cli(*args, expect=1)
            self.assertNotIn("Traceback", proc.stderr)
            self.assertIn("nix profile list", proc.stderr)
        self.assertEqual(self.profile_link("dev"), link1)
        self.assertFalse((self.nix_root / "var/lib/termux-nix/envs/dev/tx.json").exists())


if __name__ == "__main__":
    unittest.main()
