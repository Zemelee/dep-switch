#!/usr/bin/env python3
"""按依赖顺序切分支、构建上游项目，最后启动目标项目。"""
import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

DEFAULT_BUILD = "mvn clean install -DskipTests"
DEFAULT_RUN = "mvn spring-boot:run"
WINDOWS = os.name == "nt"
FLAGS = {"--no-run", "--force"}

USAGE = """Usage:
  ds project set <name> [--path DIR] [--deps A,B] [--default-branch BRANCH]
                        [--build "CMD"] [--run "CMD"]
      Add or update a project. Only the given options change; "" clears one.
      Default build: {build}
      Default run:   {run}
  ds project rm <name>
  ds req set <name> [--target PROJECT] [--branch PROJECT=BRANCH]...
      Add or update a req. "PROJECT=" removes that branch.
      Projects without a branch use their default branch.
  ds req rm <name>
  ds list
  ds use <req> [--target PROJECT] [--no-run] [--force]
      Switch branches, build dependencies, start the target.
      --no-run  do not start the target
      --force   rebuild everything""".format(build=DEFAULT_BUILD, run=DEFAULT_RUN)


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

    def save(self, home):
        projects = {}
        for name, p in self.projects.items():
            m = {"path": p.path}
            if p.default_branch is not None:
                m["defaultBranch"] = p.default_branch
            if p.deps:
                m["deps"] = p.deps
            if p.build is not None:
                m["build"] = p.build
            if p.run is not None:
                m["run"] = p.run
            projects[name] = m
        reqs = {}
        for name, r in self.reqs.items():
            m = {}
            if r.target is not None:
                m["target"] = r.target
            m["branches"] = dict(sorted(r.branches.items()))
            reqs[name] = m
        write_json(config_file(home), {"projects": projects, "reqs": reqs})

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


def write_json(file, root):
    try:
        file.parent.mkdir(parents=True, exist_ok=True)
        # 先写临时文件再替换，中途被 Ctrl+C 打断也不会留下半截文件
        tmp = file.with_name(file.name + ".tmp")
        tmp.write_text(json.dumps(root, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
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


def fingerprint(project, prints):
    """构建产物由“自身提交 + 构建命令 + 各依赖的指纹”决定；任一依赖有未提交改动则返回 None，表示每次都要重新构建。"""
    parts = [git(project.path, "rev-parse", "HEAD")[1], project.build_command]
    for dep in project.deps:
        if prints.get(dep) is None:
            return None
        parts.append(f"{dep}={prints[dep]}")
    return hashlib.sha1("\n".join(parts).encode("utf-8")).hexdigest()


def load_built(home, out):
    file = Path(home) / "state.json"
    try:
        built = as_object(read_json(file).get("built"))
    except Fail:
        say(out, f"warning: ignoring unreadable {file}, rebuilding everything")
        return {}
    return {name: value for name, value in built.items() if isinstance(value, str)}


def save_built(home, built):
    write_json(Path(home) / "state.json", {"built": dict(sorted(built.items()))})


def use(config, home, out, req_name, target_override=None, run=True, force=False):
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
    dirty = set()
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
        if is_dirty:
            dirty.add(name)
        if cur == want:
            say(out, f"  {name}: {want}" + (" (uncommitted changes)" if is_dirty else ""))
            continue
        say(out, f"  {name}: {cur} -> {want}")
        if is_dirty:
            problems.append(f"{name}: uncommitted changes, cannot switch {cur} -> {want}")
        elif not branch_exists(p.path, want):
            problems.append(f"{name}: branch not found: {want} (try git fetch)")
    if problems:
        raise Fail("aborted, nothing switched:" + "".join("\n  - " + problem for problem in problems))

    built = load_built(home, out)
    prints = {}
    for name in order:
        p = config.projects[name]
        want = wanted[name]
        if current[name] != want:
            code, output = git(p.path, "checkout", want)
            if code != 0:
                raise Fail(f"{name}: checkout {want} failed\n{output}")
        if name == target:
            continue

        prints[name] = None if name in dirty else fingerprint(p, prints)
        if not force and prints[name] is not None and prints[name] == built.get(name):
            say(out, f"==> {name}: up to date, skipped")
            continue
        say(out, f"==> {name}: {p.build_command}")
        # 先删掉旧记录，构建中途失败或被打断时下次一定会重新构建
        if built.pop(name, None) is not None:
            save_built(home, built)
        code = run_shell(p.path, p.build_command)
        if code != 0:
            raise Fail(f"{name}: build failed (exit {code})")
        if prints[name] is not None:
            built[name] = prints[name]
            save_built(home, built)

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


def blank_to_none(value):
    return value.strip() if value and value.strip() else None


def require_project(config, name):
    if name not in config.projects:
        raise Fail(f"unknown project: {name}")


def project_set(config, a):
    a.allow("--path", "--deps", "--default-branch", "--build", "--run")
    name = a.need(2, "project name")
    p = config.projects.get(name)
    if p is None:
        if blank_to_none(a.opt("--path")) is None:
            raise Fail("new project needs --path")
        p = config.projects[name] = Project(None)
    if a.has("--path"):
        if blank_to_none(a.opt("--path")) is None:
            raise Fail("--path cannot be empty")
        p.path = os.path.abspath(a.opt("--path"))
    if a.has("--deps"):
        p.deps = [dep.strip() for dep in a.opt("--deps").split(",") if dep.strip()]
    if a.has("--default-branch"):
        p.default_branch = blank_to_none(a.opt("--default-branch"))
    if a.has("--build"):
        p.build = blank_to_none(a.opt("--build"))
    if a.has("--run"):
        p.run = blank_to_none(a.opt("--run"))


def project_remove(config, a):
    a.allow()
    name = a.need(2, "project name")
    if config.projects.pop(name, None) is None:
        raise Fail(f"unknown project: {name}")
    for p in config.projects.values():
        p.deps = [dep for dep in p.deps if dep != name]
    for r in config.reqs.values():
        r.branches.pop(name, None)
        if r.target == name:
            r.target = None


def req_set(config, a):
    a.allow("--target", "--branch")
    name = a.need(2, "req name")
    r = config.reqs.get(name) or Req()
    if a.has("--target"):
        r.target = blank_to_none(a.opt("--target"))
        if r.target is not None:
            require_project(config, r.target)
    for pair in a.all("--branch"):
        project, eq, branch = pair.partition("=")
        project, branch = project.strip(), branch.strip()
        if not eq or not project:
            raise Fail(f"--branch expects PROJECT=BRANCH, got: {pair}")
        require_project(config, project)
        if branch:
            r.branches[project] = branch
        else:
            r.branches.pop(project, None)
    config.reqs[name] = r


def req_remove(config, a):
    a.allow()
    name = a.need(2, "req name")
    if config.reqs.pop(name, None) is None:
        raise Fail(f"unknown req: {name}")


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


def dispatch(home, a, out):
    cmd = a.get(0)
    if cmd is None or cmd == "help":
        say(out, USAGE)
        return 0
    config = Config.load(home)
    if cmd in ("project", "req"):
        cmd = f"{cmd} {a.get(1)}"
    if cmd == "list":
        a.allow()
        show_list(config, home, out)
        return 0
    if cmd == "use":
        a.allow("--target", "--no-run", "--force")
        return use(config, home, out, a.need(1, "req name"), a.opt("--target"), not a.has("--no-run"), a.has("--force"))
    edits = {"project set": project_set, "project rm": project_remove, "req set": req_set, "req rm": req_remove}
    if cmd not in edits:
        raise Fail("unknown command: " + " ".join(a.pos) + " (see: ds help)")
    edits[cmd](config, a)
    config.save(home)
    say(out, f"saved {config_file(home)}")
    return 0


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
