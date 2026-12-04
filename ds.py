#!/usr/bin/env python3
"""按依赖顺序切分支、构建上游项目，最后启动目标项目。"""
import json
import os
import subprocess
import sys
from pathlib import Path

DEFAULT_BUILD = "mvn clean install"
DEFAULT_RUN = "mvn spring-boot:run"
WINDOWS = os.name == "nt"
FLAGS = {"--no-run", "--pull", "--skip-tests"}

FIELDS = """Config fields:
  projects.<name>.path           git repo directory, write / or \\\\ in Windows paths
  projects.<name>.defaultBranch  branch used when a req does not name one
  projects.<name>.deps           projects this one depends on
  projects.<name>.build          optional, default: {build}
  projects.<name>.run            optional, default: {run}
  reqs.<name>.target             project to start
  reqs.<name>.branches           project -> branch for this req""".format(build=DEFAULT_BUILD, run=DEFAULT_RUN)

USAGE = """Usage:
  ds config
      Print the config file path (click it in the VS Code terminal to open).
      Created with an example if missing. Edit projects and reqs by hand.
  ds list
      Show all projects, reqs, and the config file path. Reports config errors.
  ds use <req> [--target PROJECT] [--no-run] [--pull] [--skip-tests]
      Switch branches, build dependencies, start the target.
      --no-run      do not start the target
      --pull        git pull --ff-only after each checkout, before building/running
                    requires clean working trees; no fetch/pull by default
      --skip-tests  add -DskipTests to default builds (custom builds unchanged)

""" + FIELDS

EXAMPLE = """{
    "projects": {
        "ui": {
            "path": "C:/code/ocp/ocp-clm-web-ui-app",
            "defaultBranch": "master",
            "deps": []
        },
        "common": {
            "path": "C:/code/ocp/ocp-clm-wb-common-data-model",
            "defaultBranch": "main",
            "deps": []
        },
        "ods": {
            "path": "C:/code/ocp-clm-ods-prc-api",
            "defaultBranch": "master",
            "deps": [
                "common"
            ]
        },
        "prc": {
            "path": "C:/code/ocp-clm-web-prc-api",
            "defaultBranch": "master",
            "deps": [
                "ods"
            ]
        },
        "exp": {
            "path": "C:/code/ocp-clm-web-exp-api",
            "defaultBranch": "master",
            "deps": [
                "prc"
            ]
        }
    },
    "reqs": {
        "40863": {
            "target": "prc",
            "branches": {
                "common": "feature/sprint47-40863",
                "ods": "feature/sprint47-40863",
                "prc": "feature/sprint47-40863"
            }
        },
        "OCP-34215": {
            "target": "exp",
            "branches": {
                "common": "main",
                "exp": "feature/sprint45-34215"
            }
        }
    }
}
"""


class Fail(Exception):
    pass


class Project:
    def __init__(self, path, default_branch=None, deps=None, build=None, run=None):
        self.path = path
        self.default_branch = default_branch
        self.deps = deps or []
        self.build = build
        self.run = run

    @property
    def build_command(self):
        return self.build or DEFAULT_BUILD

    @property
    def run_command(self):
        return self.run or DEFAULT_RUN


class Req:
    def __init__(self, target=None, branches=None):
        self.target = target
        self.branches = branches or {}


class Config:
    def __init__(self):
        self.projects = {}
        self.reqs = {}

    @staticmethod
    def load(home):
        file = config_file(home)
        config = Config()
        try:
            root = read_json(file)
            for name, raw in as_object(root.get("projects")).items():
                m = as_object(raw)
                path = as_string(m.get("path"))
                if path is None:
                    raise Fail(f"project {name}: missing path")
                deps = m.get("deps")
                if deps is not None and not isinstance(deps, list):
                    raise Fail(f"project {name}: deps must be an array")
                config.projects[name] = Project(
                    path,
                    as_string(m.get("defaultBranch")),
                    [as_string(d) for d in deps or []],
                    as_string(m.get("build")),
                    as_string(m.get("run")),
                )
            for name, raw in as_object(root.get("reqs")).items():
                m = as_object(raw)
                branches = {k: as_string(v) for k, v in as_object(m.get("branches")).items()}
                config.reqs[name] = Req(as_string(m.get("target")), branches)
        except Fail as e:
            raise Fail(f"{file}: {e}")
        return config

    def order(self, target):
        """target 及其全部传递依赖，被依赖的排在前面，target 在最后。"""
        out = []
        self._visit(target, [], set(), out)
        return out

    def _visit(self, name, path, done, out):
        if name in done:
            return
        p = self.projects.get(name)
        if p is None:
            raise Fail(f"unknown project: {name}")
        if name in path:
            raise Fail("dependency cycle: " + " -> ".join(path + [name]))
        path.append(name)
        for dep in p.deps:
            self._visit(dep, path, done, out)
        path.pop()
        done.add(name)
        out.append(name)


def config_file(home):
    return Path(home) / "config.json"


def read_json(file):
    if not file.exists():
        return {}
    try:
        # utf-8-sig 兼容记事本保存时加在开头的 BOM
        text = file.read_text(encoding="utf-8-sig")
    except UnicodeDecodeError:
        raise Fail("not UTF-8")
    except OSError as e:
        raise Fail(f"cannot read: {e}")
    try:
        return as_object(json.loads(text))
    except json.JSONDecodeError as e:
        hint = " (write \\\\ or / in Windows paths)" if "escape" in e.msg else ""
        raise Fail(f"line {e.lineno}: {e.msg}{hint}")


def write_file(file, text):
    try:
        file.parent.mkdir(parents=True, exist_ok=True)
        # 先写临时文件再替换，中途被 Ctrl+C 打断也不会留下半截文件
        tmp = file.with_name(file.name + ".tmp")
        tmp.write_text(text, encoding="utf-8")
        os.replace(str(tmp), str(file))
    except OSError as e:
        raise Fail(f"cannot write {file}: {e}")


def as_object(value):
    if value is None:
        return {}
    if not isinstance(value, dict):
        raise Fail(f"expected an object, got: {value}")
    return value


def as_string(value):
    if value is not None and not isinstance(value, str):
        raise Fail(f"expected a string, got: {value}")
    return value


def say(out, text):
    # 立即刷新，否则输出被重定向时会和子进程的输出顺序错乱
    print(text, file=out, flush=True)


def run_shell(cwd, command):
    """在 cwd 下通过系统 shell 执行一条命令，输出直接显示在当前终端，返回退出码。"""
    try:
        if WINDOWS:
            # 以字符串形式原样交给 cmd；/s 让 cmd 只去掉最外层这一对引号，命令自带的引号原样保留
            process = subprocess.Popen(f'cmd /s /c "{command}"', cwd=str(cwd))
        else:
            process = subprocess.Popen(["sh", "-c", command], cwd=str(cwd))
    except OSError as e:
        raise Fail(f"cannot run: {command} ({e})")
    interrupted = False
    while True:
        try:
            code = process.wait()
            break
        except KeyboardInterrupt:
            # Ctrl+C 同时也发给了子进程，等它自己收尾退出，避免留下还在运行的 mvn/java
            interrupted = True
    if interrupted:
        raise KeyboardInterrupt
    return code


def git(cwd, *args):
    """返回 (退出码, 输出)。"""
    try:
        result = subprocess.run(
            ["git"] + list(args),
            cwd=str(cwd),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
        )
    except OSError as e:
        raise Fail(f"cannot run git (is it on PATH?): {e}")
    return result.returncode, result.stdout.decode("utf-8", "replace").strip()


def branch_exists(cwd, branch):
    if git(cwd, "rev-parse", "--verify", "--quiet", "refs/heads/" + branch)[0] == 0:
        return True
    return bool(git(cwd, "for-each-ref", "--format=%(refname)", "refs/remotes/*/" + branch)[1])


def use(config, out, req_name, target_override=None, run=True, pull=False, skip_tests=False):
    req = config.reqs.get(req_name)
    if req is None:
        raise Fail(f"unknown req: {req_name}")
    for name in req.branches:
        if name not in config.projects:
            raise Fail(f"req {req_name}: unknown project {name}")
    target = target_override or req.target
    if target is None:
        raise Fail(f"req {req_name}: no target, pass --target")
    order = config.order(target)

    wanted = {}
    current = {}
    problems = []
    say(out, f"req {req_name}, target {target}")
    for name in order:
        p = config.projects[name]
        if not os.path.isdir(p.path) or git(p.path, "rev-parse", "--git-dir")[0] != 0:
            problems.append(f"{name}: not a git repo: {p.path}")
            continue
        want = req.branches.get(name) or p.default_branch
        if want is None:
            problems.append(f"{name}: no branch in req and no default branch")
            continue
        cur = git(p.path, "rev-parse", "--abbrev-ref", "HEAD")[1]
        is_dirty = bool(git(p.path, "status", "--porcelain")[1])
        wanted[name] = want
        current[name] = cur
        if cur == want:
            say(out, f"  {name}: {want}" + (" (uncommitted changes)" if is_dirty else ""))
            if pull and is_dirty:
                problems.append(f"{name}: uncommitted changes, cannot pull {want}")
            continue
        say(out, f"  {name}: {cur} -> {want}")
        if is_dirty:
            problems.append(f"{name}: uncommitted changes, cannot switch {cur} -> {want}")
        elif not branch_exists(p.path, want):
            problems.append(f"{name}: branch not found: {want} (try git fetch)")
    if problems:
        raise Fail("aborted, nothing switched:" + "".join("\n  - " + problem for problem in problems))

    for name in order:
        p = config.projects[name]
        want = wanted[name]
        if current[name] != want:
            code, output = git(p.path, "checkout", want)
            if code != 0:
                raise Fail(f"{name}: checkout {want} failed\n{output}")
        if pull:
            say(out, f"==> {name}: git pull --ff-only")
            code, output = git(p.path, "pull", "--ff-only")
            if code != 0:
                raise Fail(f"{name}: pull failed (exit {code})\n{output}")
            if output:
                say(out, output)
        if name == target:
            continue
        command = p.build_command
        if skip_tests and not p.build:
            command += " -DskipTests"
        say(out, f"==> {name}: {command}")
        code = run_shell(p.path, command)
        if code != 0:
            raise Fail(f"{name}: build failed (exit {code})")

    t = config.projects[target]
    if not run:
        say(out, f"dependencies ready, {target} not started (--no-run)")
        return 0
    say(out, f"==> {target}: {t.run_command}")
    return run_shell(t.path, t.run_command)


class Args:
    def __init__(self, argv):
        self.pos = []
        self.opts = {}
        i = 0
        while i < len(argv):
            arg = argv[i]
            if not arg.startswith("--"):
                self.pos.append(arg)
            elif arg in FLAGS:
                self.opts[arg] = []
            else:
                if i + 1 >= len(argv):
                    raise Fail(f"option {arg} needs a value")
                i += 1
                self.opts.setdefault(arg, []).append(argv[i])
            i += 1

    def get(self, index):
        return self.pos[index] if index < len(self.pos) else None

    def need(self, index, what):
        if self.get(index) is None:
            raise Fail(f"missing {what} (see: ds help)")
        return self.pos[index]

    def has(self, option):
        return option in self.opts

    def all(self, option):
        return self.opts.get(option, [])

    def opt(self, option):
        values = self.all(option)
        return values[-1] if values else None

    def allow(self, *options):
        for option in self.opts:
            if option not in options:
                raise Fail(f"unknown option: {option} (see: ds help)")


def show_list(config, home, out):
    say(out, f"config: {config_file(home)}")
    say(out, "projects:")
    if not config.projects:
        say(out, "  (none)")
    for name, p in config.projects.items():
        say(out, f"  {name}  {p.path}")
        say(out, f"      branch: {p.default_branch or '-'}  deps: {', '.join(p.deps) or '-'}")
        if p.build is not None:
            say(out, f"      build: {p.build}")
        if p.run is not None:
            say(out, f"      run: {p.run}")
    say(out, "reqs:")
    if not config.reqs:
        say(out, "  (none)")
    for name, r in config.reqs.items():
        say(out, f"  {name}  target: {r.target or '-'}")
        for project, branch in sorted(r.branches.items()):
            say(out, f"      {project} = {branch}")


def show_config(home, out):
    file = config_file(home)
    if not file.exists():
        write_file(file, EXAMPLE)
        say(out, "created an example config, replace it with your own projects and reqs")
        say(out, FIELDS)
    say(out, str(file))
    return 0


def dispatch(home, a, out):
    cmd = a.get(0)
    if cmd is None or cmd == "help":
        say(out, USAGE)
        return 0
    if cmd == "config":
        a.allow()
        return show_config(home, out)
    config = Config.load(home)
    if cmd == "list":
        a.allow()
        show_list(config, home, out)
        return 0
    if cmd == "use":
        a.allow("--target", "--no-run", "--pull", "--skip-tests")
        return use(
            config, out, a.need(1, "req name"),
            target_override=a.opt("--target"), run=not a.has("--no-run"),
            pull=a.has("--pull"), skip_tests=a.has("--skip-tests"),
        )
    raise Fail("unknown command: " + " ".join(a.pos) + " (see: ds help)")


def run(home, argv, out, err):
    try:
        return dispatch(Path(home), Args(argv), out)
    except Fail as e:
        say(err, f"error: {e}")
        return 1
    except KeyboardInterrupt:
        say(err, "interrupted")
        return 130


def main():
    # 输出被重定向到 GBK 文件时，遇到编不了的字符用 ? 代替而不是崩溃
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(errors="replace")
    home = os.environ.get("DEP_SWITCH_HOME") or Path.home() / ".dep-switch"
    sys.exit(run(home, sys.argv[1:], sys.stdout, sys.stderr))


if __name__ == "__main__":
    main()
