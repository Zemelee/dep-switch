import io
import os
import signal
import sys
import tempfile
import threading
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import ds  # noqa: E402

ALL = ["build-common", "build-ods", "run-prc"]


class TempCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.home = self.root / "home"


class SwitcherTest(TempCase):
    def setUp(self):
        super().setUp()
        self.log = self.root / "build.log"
        self.config = ds.Config()
        self.repo("common")
        self.repo("ods", "common")
        self.repo("prc", "ods")
        self.req("A", common="feature/a", ods="feature/a", prc="feature/a")
        self.req("B", common="feature/b", ods="feature/a", prc="feature/a")
        self.req("onlyPrc", prc="feature/a")

    def test_builds_dependencies_in_order_then_runs_target(self):
        self.assertEqual(0, self.use("A"))
        self.assertEqual(ALL, self.take_log())
        for name in ("common", "ods", "prc"):
            self.assertEqual("feature/a", self.branch(name))

    def test_rebuilds_everything_every_time(self):
        self.use("A")
        self.take_log()
        self.use("A")
        self.assertEqual(ALL, self.take_log())

    def test_switching_req_switches_branches_and_rebuilds(self):
        self.use("A")
        self.take_log()
        self.use("B")
        self.assertEqual(ALL, self.take_log())
        self.assertEqual("feature/b", self.branch("common"))

    def test_manual_branch_switch_is_corrected_and_rebuilt(self):
        self.use("A")
        self.take_log()
        self.git(self.dir("common"), "checkout", "-q", "feature/b")
        self.use("A")
        self.assertEqual(ALL, self.take_log())
        self.assertEqual("feature/a", self.branch("common"))

    def test_keeps_no_state_between_runs(self):
        self.use("A")
        self.assertFalse(self.home.exists())

    def test_falls_back_to_default_branch(self):
        self.use("A")
        self.use("onlyPrc")
        self.assertEqual("main", self.branch("common"))
        self.assertEqual("main", self.branch("ods"))
        self.assertEqual("feature/a", self.branch("prc"))

    def test_aborts_before_touching_anything_when_switch_needs_clean_tree(self):
        (self.dir("ods") / "file.txt").write_text("uncommitted", encoding="utf-8")
        self.assertIn("ods: uncommitted changes", self.use_expecting_failure("A"))
        self.assertEqual("main", self.branch("common"))
        self.assertEqual("main", self.branch("prc"))
        self.assertFalse(self.log.exists())

    def test_untracked_file_also_blocks_switch(self):
        (self.dir("common") / "new.txt").write_text("x", encoding="utf-8")
        self.assertIn("common: uncommitted changes", self.use_expecting_failure("A"))
        self.assertEqual("main", self.branch("common"))

    def test_dirty_tree_on_the_wanted_branch_does_not_abort(self):
        self.use("A")
        self.take_log()
        (self.dir("common") / "file.txt").write_text("uncommitted", encoding="utf-8")
        self.assertEqual(0, self.use("A"))
        self.assertEqual(ALL, self.take_log())

    def test_aborts_when_branch_does_not_exist(self):
        self.req("bad", common="feature/a", ods="no-such-branch", prc="feature/a")
        self.assertIn("ods: branch not found: no-such-branch", self.use_expecting_failure("bad"))
        self.assertEqual("main", self.branch("common"))
        self.assertFalse(self.log.exists())

    def test_finds_branch_that_only_exists_on_remote(self):
        clone = self.root / "common-clone"
        self.git(self.root, "clone", "-q", str(self.dir("common")), str(clone))
        self.config.projects["common"].path = str(clone)
        self.use("A")
        self.assertEqual("feature/a", self.branch("common"))

    def test_failed_build_stops_the_pipeline(self):
        self.config.projects["ods"].build = "exit 3"
        self.assertIn("ods: build failed (exit 3)", self.use_expecting_failure("A"))
        self.assertEqual(["build-common"], self.take_log())

    @unittest.skipIf(ds.WINDOWS, "Windows 上没法给自己发 Ctrl+C")
    def test_ctrl_c_waits_for_the_child_then_aborts(self):
        self.config.projects["common"].build = "sleep 1; " + self.config.projects["common"].build
        timer = threading.Timer(0.3, os.kill, (os.getpid(), signal.SIGINT))
        timer.start()
        self.addCleanup(timer.cancel)
        with self.assertRaises(KeyboardInterrupt):
            self.use("A")
        self.assertEqual(["build-common"], self.take_log())

    def test_no_run_builds_but_does_not_start(self):
        self.assertEqual(0, self.use("A", run=False))
        self.assertEqual(["build-common", "build-ods"], self.take_log())

    def test_target_override_limits_the_chain(self):
        self.use("A", target_override="ods")
        self.assertEqual(["build-common", "run-ods"], self.take_log())
        self.assertEqual("main", self.branch("prc"))

    def test_returns_exit_code_of_run_command(self):
        self.config.projects["prc"].run = "exit 7"
        self.assertEqual(7, self.use("A"))

    def test_shared_dependency_is_built_once(self):
        self.repo("util", "common")
        self.config.projects["prc"].deps = ["ods", "util"]
        self.use("A")
        self.assertEqual(["build-common", "build-ods", "build-util", "run-prc"], self.take_log())

    def test_reports_cycles_and_unknown_projects(self):
        self.config.projects["common"].deps = ["prc"]
        self.assertIn("dependency cycle: prc -> ods -> common -> prc", self.use_expecting_failure("A"))
        self.config.projects["common"].deps = ["ghost"]
        self.assertIn("unknown project: ghost", self.use_expecting_failure("A"))

    def repo(self, name, *deps):
        path = self.root / name
        path.mkdir()
        self.git(path, "init", "-q")
        self.git(path, "symbolic-ref", "HEAD", "refs/heads/main")
        self.commit(path, name + " init")
        for branch in ("feature/a", "feature/b"):
            self.git(path, "checkout", "-q", "-b", branch)
            self.commit(path, name + " " + branch)
            self.git(path, "checkout", "-q", "main")
        self.config.projects[name] = ds.Project(
            str(path),
            default_branch="main",
            deps=list(deps),
            build=f'echo build-{name}>>"{self.log}"',
            run=f'echo run-{name}>>"{self.log}"',
        )

    def req(self, name, **branches):
        self.config.reqs[name] = ds.Req("prc", dict(branches))

    def commit(self, path, content):
        (path / "file.txt").write_text(content, encoding="utf-8")
        self.git(path, "add", ".")
        self.git(path, "-c", "user.name=test", "-c", "user.email=test@example.com", "-c", "commit.gpgsign=false",
                 "commit", "-q", "-m", content)

    def git(self, path, *args):
        code, output = ds.git(path, *args)
        self.assertEqual(0, code, f"{args}: {output}")

    def dir(self, name):
        return Path(self.config.projects[name].path)

    def branch(self, name):
        return ds.git(self.dir(name), "rev-parse", "--abbrev-ref", "HEAD")[1]

    def use(self, req, **options):
        return ds.use(self.config, io.StringIO(), req, **options)

    def use_expecting_failure(self, req):
        with self.assertRaises(ds.Fail) as caught:
            self.use(req)
        return str(caught.exception)

    def take_log(self):
        if not self.log.exists():
            return []
        lines = [line.strip() for line in self.log.read_text(encoding="utf-8").splitlines()]
        self.log.unlink()
        return lines


class MainTest(TempCase):
    def setUp(self):
        super().setUp()
        self.out = io.StringIO()
        self.err = io.StringIO()
        self.saved_env = {name: os.environ.get(name) for name in ("VISUAL", "EDITOR")}
        self.addCleanup(self.restore_env)
        os.environ.pop("VISUAL", None)
        os.environ.pop("EDITOR", None)

    def restore_env(self):
        for name, value in self.saved_env.items():
            if value is None:
                os.environ.pop(name, None)
            else:
                os.environ[name] = value

    def fake_editor(self, text=None, exit_code=0):
        script = self.root / "editor.py"
        lines = ["import sys", "from pathlib import Path"]
        if text is not None:
            lines.append("Path(sys.argv[1]).write_text(%r, encoding='utf-8')" % text)
        lines.append("sys.exit(%d)" % exit_code)
        script.write_text("\n".join(lines) + "\n", encoding="utf-8")
        os.environ["EDITOR"] = f'"{sys.executable}" "{script}"'

    def write_config(self, text):
        self.home.mkdir(parents=True, exist_ok=True)
        ds.config_file(self.home).write_text(text, encoding="utf-8")

    def test_reads_hand_written_config(self):
        self.write_config(
            '{\n'
            '  "projects": {\n'
            '    "common": {"path": "D:/code/common", "defaultBranch": "develop"},\n'
            '    "ods": {"path": "D:/code/ods", "deps": ["common"]},\n'
            '    "prc": {"path": "D:/code/prc", "deps": ["ods"],\n'
            '            "run": "mvn spring-boot:run -Dspring-boot.run.profiles=dev"}\n'
            '  },\n'
            '  "reqs": {\n'
            '    "需求A": {"target": "prc", "branches": {"common": "feature/a", "ods": "feature/a"}}\n'
            '  }\n'
            '}\n'
        )
        c = ds.Config.load(self.home)
        self.assertEqual("develop", c.projects["common"].default_branch)
        self.assertEqual(["common"], c.projects["ods"].deps)
        self.assertEqual(ds.DEFAULT_BUILD, c.projects["ods"].build_command)
        self.assertEqual("mvn spring-boot:run -Dspring-boot.run.profiles=dev", c.projects["prc"].run_command)
        self.assertEqual({"common": "feature/a", "ods": "feature/a"}, c.reqs["需求A"].branches)
        self.assertEqual(["common", "ods", "prc"], c.order("prc"))

        self.assertEqual(0, self.run_ds("list"))
        out = self.out.getvalue()
        self.assertIn(str(ds.config_file(self.home)), out)
        self.assertIn("需求A", out)

    def test_rejects_unknown_commands_and_reqs(self):
        self.write_config('{"projects": {}, "reqs": {}}')
        self.assertEqual(1, self.run_ds("use", "不存在的需求"))
        self.assertEqual(1, self.run_ds("project", "set", "common", "--path", "common"))
        self.assertEqual(1, self.run_ds("req", "set", "A", "--target", "common"))
        self.assertEqual(1, self.run_ds("frobnicate"))
        self.assertEqual(1, self.run_ds("project"))
        self.assertIn("unknown command", self.err.getvalue())

    def test_edit_creates_the_file_and_loads_what_the_editor_wrote(self):
        self.fake_editor(
            '{\n  "projects": {\n    "ods": {"path": "/x/ods", "defaultBranch": "develop"}\n  },\n'
            '  "reqs": {\n    "需求A": {"target": "ods", "branches": {"ods": "feature/a"}}\n  }\n}\n'
        )
        self.assertEqual(0, self.run_ds("edit"))
        file = ds.config_file(self.home)
        self.assertIn(str(file), self.out.getvalue())
        self.assertIn("config OK", self.out.getvalue())
        c = ds.Config.load(self.home)
        self.assertEqual("develop", c.projects["ods"].default_branch)
        self.assertEqual({"ods": "feature/a"}, c.reqs["需求A"].branches)

    def test_edit_writes_a_usable_example_when_nothing_exists(self):
        self.fake_editor()
        self.assertEqual(0, self.run_ds("edit"))
        self.assertEqual(ds.EXAMPLE, ds.config_file(self.home).read_text(encoding="utf-8"))
        c = ds.Config.load(self.home)
        self.assertEqual(["ui", "common", "ods", "prc", "exp"], list(c.projects))
        for req in c.reqs.values():
            self.assertTrue(set(req.branches) <= set(c.order(req.target)))
        self.assertEqual(["common", "ods", "prc", "exp"], c.order(c.reqs["OCP-34215"].target))
        out = self.out.getvalue()
        self.assertIn("with an example", out)
        self.assertIn("projects.<name>.path", out)
        self.assertTrue(out.isascii())

    def test_edit_does_not_overwrite_an_existing_file_with_the_example(self):
        mine = '{"projects": {"mine": {"path": "/x/mine"}}, "reqs": {}}\n'
        self.write_config(mine)
        self.fake_editor()
        self.assertEqual(0, self.run_ds("edit"))
        self.assertEqual(mine, ds.config_file(self.home).read_text(encoding="utf-8"))
        self.assertNotIn("with an example", self.out.getvalue())

    def test_edit_opens_a_broken_file_instead_of_failing_first(self):
        self.home.mkdir()
        ds.config_file(self.home).write_text('{"projects": {"common": {}}}', encoding="utf-8")
        self.fake_editor('{"projects": {"common": {"path": "/x/common"}}, "reqs": {}}\n')
        self.assertEqual(0, self.run_ds("edit"))
        self.assertEqual("/x/common", ds.Config.load(self.home).projects["common"].path)

    def test_edit_reports_a_broken_file_left_by_the_editor(self):
        self.fake_editor('{\n  "projects": {"common": {"path": "D:\\code"}}\n}\n')
        self.assertEqual(1, self.run_ds("edit"))
        self.assertIn("line 2", self.err.getvalue())
        self.assertIn("Windows paths", self.err.getvalue())

    def test_edit_keeps_the_file_when_the_editor_fails(self):
        self.home.mkdir()
        before = '{"projects": {}, "reqs": {}}\n'
        ds.config_file(self.home).write_text(before, encoding="utf-8")
        self.fake_editor(exit_code=3)
        self.assertEqual(1, self.run_ds("edit"))
        self.assertIn("editor exited with code 3", self.err.getvalue())
        self.assertEqual(before, ds.config_file(self.home).read_text(encoding="utf-8"))

    def test_tolerates_hand_edited_file_with_bom(self):
        self.write_config('{"projects": {"common": {"path": "common"}}, "reqs": {}}\n')
        file = ds.config_file(self.home)
        file.write_bytes(b"\xef\xbb\xbf" + file.read_bytes())
        self.assertIn("common", ds.Config.load(self.home).projects)

    def test_broken_config_file_is_reported_with_location(self):
        self.home.mkdir()
        ds.config_file(self.home).write_text('{\n  "projects": {"common": {"path": "D:\\code"}}\n}', encoding="utf-8")
        self.assertEqual(1, self.run_ds("list"))
        self.assertIn("config.json", self.err.getvalue())
        self.assertIn("line 2", self.err.getvalue())
        self.assertIn("Windows paths", self.err.getvalue())

    def test_non_utf8_config_file_is_reported(self):
        self.home.mkdir()
        ds.config_file(self.home).write_bytes('{"reqs": {"需求A": {}}}'.encode("gbk"))
        self.assertEqual(1, self.run_ds("list"))
        self.assertIn("UTF-8", self.err.getvalue())

    def test_wrong_shapes_in_config_are_reported(self):
        self.home.mkdir()
        ds.config_file(self.home).write_text('{"projects": {"common": {"path": "x", "deps": "ods"}}}', encoding="utf-8")
        self.assertEqual(1, self.run_ds("list"))
        self.assertIn("deps must be an array", self.err.getvalue())

    def test_output_is_plain_english(self):
        self.write_config(
            '{"projects": {"common": {"path": "common"}}, "reqs": {"A": {"target": "common"}}}\n'
        )
        for args in (["help"], ["list"], ["use", "A"], ["use", "nope"], ["frobnicate"], ["req", "set"]):
            self.run_ds(*args)
        self.assertTrue((self.out.getvalue() + self.err.getvalue()).isascii())

    def test_reads_config_written_by_the_java_version(self):
        self.home.mkdir()
        ds.config_file(self.home).write_text(
            '{\n  "projects": {\n    "ods": {\n      "path": "/x/ods",\n      "defaultBranch": "develop",\n'
            '      "deps": ["common"],\n      "run": "echo \\"prc\\""\n    }\n  },\n'
            '  "reqs": {\n    "需求A": {\n      "target": "ods",\n      "branches": {\n        "ods": "feature/a"\n'
            "      }\n    }\n  }\n}\n",
            encoding="utf-8",
        )
        c = ds.Config.load(self.home)
        self.assertEqual(["common"], c.projects["ods"].deps)
        self.assertEqual('echo "prc"', c.projects["ods"].run_command)
        self.assertEqual({"ods": "feature/a"}, c.reqs["需求A"].branches)

    def run_ds(self, *args):
        return ds.run(self.home, list(args), self.out, self.err)


if __name__ == "__main__":
    unittest.main()
