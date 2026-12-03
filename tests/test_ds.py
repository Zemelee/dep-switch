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
        self.req("C", common="feature/a", ods="feature/b", prc="feature/a")
        self.req("onlyPrc", prc="feature/a")

    def test_builds_dependencies_in_order_then_runs_target(self):
        self.assertEqual(0, self.use("A"))
        self.assertEqual(ALL, self.take_log())
        for name in ("common", "ods", "prc"):
            self.assertEqual("feature/a", self.branch(name))

    def test_skips_builds_when_nothing_changed(self):
        self.use("A")
        self.take_log()
        self.use("A")
        self.assertEqual(["run-prc"], self.take_log())

    def test_rebuilds_dependents_when_a_dependency_changes(self):
        self.use("A")
        self.take_log()
        self.use("B")
        self.assertEqual(ALL, self.take_log())
        self.assertEqual("feature/b", self.branch("common"))
        self.use("A")
        self.assertEqual(ALL, self.take_log())

    def test_rebuilds_only_from_the_changed_project_downwards(self):
        self.use("A")
        self.take_log()
        self.use("C")
        self.assertEqual(["build-ods", "run-prc"], self.take_log())

    def test_new_commit_on_same_branch_triggers_rebuild(self):
        self.use("A")
        self.take_log()
        self.commit(self.dir("common"), "more work")
        self.use("A")
        self.assertEqual(ALL, self.take_log())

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

    def test_dirty_tree_on_same_branch_always_rebuilds_and_never_gets_recorded(self):
        self.use("A")
        self.take_log()
        (self.dir("common") / "file.txt").write_text("uncommitted", encoding="utf-8")
        for _ in range(2):
            self.use("A")
            self.assertEqual(ALL, self.take_log())
        self.git(self.dir("common"), "checkout", "--", "file.txt")
        self.use("A")
        self.assertEqual(ALL, self.take_log())
        self.use("A")
        self.assertEqual(["run-prc"], self.take_log())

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

    def test_failed_build_stops_the_pipeline_and_is_retried_next_time(self):
        good_build = self.config.projects["ods"].build
        self.config.projects["ods"].build = "exit 3"
        self.assertIn("ods: build failed (exit 3)", self.use_expecting_failure("A"))
        self.assertEqual(["build-common"], self.take_log())

        self.config.projects["ods"].build = good_build
        self.use("A")
        self.assertEqual(["build-ods", "run-prc"], self.take_log())

    def test_failed_rebuild_forgets_the_previous_successful_build(self):
        self.use("A")
        self.take_log()
        good_build = self.config.projects["common"].build
        self.config.projects["common"].build = "exit 1"
        self.use_expecting_failure("A")
        self.config.projects["common"].build = good_build
        self.use("A")
        # ods 的输入（common 的提交和构建命令）没有变，所以只需要重建 common
        self.assertEqual(["build-common", "run-prc"], self.take_log())

    @unittest.skipIf(ds.WINDOWS, "Windows 上没法给自己发 Ctrl+C")
    def test_ctrl_c_waits_for_the_child_then_aborts(self):
        good_build = self.config.projects["common"].build
        self.config.projects["common"].build = "sleep 1; " + good_build
        timer = threading.Timer(0.3, os.kill, (os.getpid(), signal.SIGINT))
        timer.start()
        self.addCleanup(timer.cancel)
        with self.assertRaises(KeyboardInterrupt):
            self.use("A")
        self.assertEqual(["build-common"], self.take_log())

        self.config.projects["common"].build = good_build
        self.use("A")
        self.assertEqual(ALL, self.take_log())

    def test_force_rebuilds_everything(self):
        self.use("A")
        self.take_log()
        self.use("A", force=True)
        self.assertEqual(ALL, self.take_log())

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
        return ds.use(self.config, self.home, io.StringIO(), req, **options)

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

    def test_config_commands_round_trip_through_the_file(self):
        self.assertEqual(0, self.run_ds("project", "set", "common", "--path", "D:\\code\\common", "--default-branch", "develop"))
        self.assertEqual(0, self.run_ds("project", "set", "ods", "--path", "ods dir", "--deps", "common"))
        self.assertEqual(0, self.run_ds("project", "set", "prc", "--path", "prc", "--deps", "ods, common",
                                        "--run", 'mvn spring-boot:run -Dspring-boot.run.profiles="dev"'))
        self.assertEqual(0, self.run_ds("req", "set", "需求A", "--target", "prc",
                                        "--branch", "common=feature/a", "--branch", "ods=feature/a"))

        c = ds.Config.load(self.home)
        self.assertTrue(c.projects["common"].path.endswith("D:\\code\\common"))
        self.assertEqual("develop", c.projects["common"].default_branch)
        self.assertEqual(["ods", "common"], c.projects["prc"].deps)
        self.assertEqual('mvn spring-boot:run -Dspring-boot.run.profiles="dev"', c.projects["prc"].run_command)
        self.assertEqual(ds.DEFAULT_BUILD, c.projects["ods"].build_command)
        self.assertEqual("prc", c.reqs["需求A"].target)
        self.assertEqual("feature/a", c.reqs["需求A"].branches["ods"])
        self.assertEqual(["common", "ods", "prc"], c.order("prc"))

        self.assertEqual(0, self.run_ds("list"))
        self.assertIn("需求A", self.out.getvalue())

    def test_set_only_changes_given_fields_and_empty_value_clears(self):
        self.run_ds("project", "set", "common", "--path", "common", "--default-branch", "develop", "--build", "mvn install")
        self.run_ds("project", "set", "ods", "--path", "ods", "--deps", "common")
        self.run_ds("project", "set", "common", "--build", "")
        self.run_ds("project", "set", "ods", "--deps", "")
        self.run_ds("req", "set", "A", "--branch", "common=x", "--branch", "ods=y")
        self.run_ds("req", "set", "A", "--branch", "common=")

        c = ds.Config.load(self.home)
        self.assertEqual("develop", c.projects["common"].default_branch)
        self.assertIsNone(c.projects["common"].build)
        self.assertEqual([], c.projects["ods"].deps)
        self.assertEqual({"ods": "y"}, c.reqs["A"].branches)

    def test_removing_project_cleans_references(self):
        self.run_ds("project", "set", "common", "--path", "common")
        self.run_ds("project", "set", "ods", "--path", "ods", "--deps", "common")
        self.run_ds("req", "set", "A", "--target", "common", "--branch", "common=x")
        self.assertEqual(0, self.run_ds("project", "rm", "common"))

        c = ds.Config.load(self.home)
        self.assertNotIn("common", c.projects)
        self.assertEqual([], c.projects["ods"].deps)
        self.assertIsNone(c.reqs["A"].target)
        self.assertEqual({}, c.reqs["A"].branches)

    def test_rejects_mistakes_instead_of_silently_ignoring_them(self):
        self.run_ds("project", "set", "common", "--path", "common")
        self.assertEqual(1, self.run_ds("project", "set", "ods"))
        self.assertEqual(1, self.run_ds("req", "set", "A", "--branch", "comon=feature/a"))
        self.assertEqual(1, self.run_ds("req", "set", "A", "--target", "nope"))
        self.assertEqual(1, self.run_ds("req", "set", "A", "--branch", "feature/a"))
        self.assertEqual(1, self.run_ds("project", "set", "common", "--branch", "x"))
        self.assertEqual(1, self.run_ds("project", "set", "common", "--build"))
        self.assertEqual(1, self.run_ds("use", "不存在的需求"))
        self.assertEqual(1, self.run_ds("frobnicate"))
        self.assertEqual(1, self.run_ds("project"))
        c = ds.Config.load(self.home)
        self.assertNotIn("A", c.reqs)
        self.assertEqual(["common"], list(c.projects))

    def test_tolerates_hand_edited_file_with_bom(self):
        self.run_ds("project", "set", "common", "--path", "common")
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
        self.run_ds("project", "set", "common", "--path", "common")
        self.run_ds("req", "set", "A", "--target", "common")
        for args in (["help"], ["list"], ["use", "A"], ["use", "nope"], ["frobnicate"], ["req", "set"]):
            self.run_ds(*args)
        self.assertTrue((self.out.getvalue() + self.err.getvalue()).isascii())

    def test_reads_config_and_state_written_by_the_java_version(self):
        self.home.mkdir()
        ds.config_file(self.home).write_text(
            '{\n  "projects": {\n    "ods": {\n      "path": "/x/ods",\n      "defaultBranch": "develop",\n'
            '      "deps": ["common"],\n      "run": "echo \\"prc\\""\n    }\n  },\n'
            '  "reqs": {\n    "需求A": {\n      "target": "ods",\n      "branches": {\n        "ods": "feature/a"\n'
            "      }\n    }\n  }\n}\n",
            encoding="utf-8",
        )
        (self.home / "state.json").write_text('{\n  "built": {\n    "ods": "9c5be335"\n  }\n}\n', encoding="utf-8")
        c = ds.Config.load(self.home)
        self.assertEqual(["common"], c.projects["ods"].deps)
        self.assertEqual('echo "prc"', c.projects["ods"].run_command)
        self.assertEqual({"ods": "feature/a"}, c.reqs["需求A"].branches)
        self.assertEqual({"ods": "9c5be335"}, ds.load_built(self.home, self.out))

    def run_ds(self, *args):
        return ds.run(self.home, list(args), self.out, self.err)


if __name__ == "__main__":
    unittest.main()
