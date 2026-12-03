package depswitch;

import java.io.PrintStream;
import java.nio.file.Path;
import java.nio.file.Paths;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.Collections;
import java.util.HashSet;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Set;

public final class Main {
    private static final String USAGE = String.join("\n",
            "用法:",
            "  dep-switch project set <项目> [--path 目录] [--deps 项目1,项目2] [--default-branch 分支]",
            "                               [--build \"构建命令\"] [--run \"启动命令\"]",
            "      新增或修改项目。只改写出现的选项；选项值传 \"\" 表示清空。",
            "      构建命令默认: " + Config.DEFAULT_BUILD,
            "      启动命令默认: " + Config.DEFAULT_RUN,
            "  dep-switch project rm <项目>",
            "  dep-switch req set <需求> [--target 启动项目] [--branch 项目=分支]...",
            "      新增或修改需求。--branch 可以写多次；\"项目=\" 表示删除该项目的分支设置。",
            "      需求里没写分支的项目，使用该项目的默认分支。",
            "  dep-switch req rm <需求>",
            "  dep-switch list",
            "      查看全部项目和需求。",
            "  dep-switch use <需求> [--target 启动项目] [--no-run] [--force]",
            "      按依赖顺序切分支、构建依赖，最后启动目标项目。",
            "      --no-run  只切分支和构建，不启动",
            "      --force   忽略“无变化则跳过”的判断，全部重新构建");

    private static final Set<String> FLAGS = new HashSet<>(Arrays.asList("--no-run", "--force"));

    public static void main(String[] args) {
        String env = System.getenv("DEP_SWITCH_HOME");
        Path home = env != null && !env.isEmpty()
                ? Paths.get(env)
                : Paths.get(System.getProperty("user.home"), ".dep-switch");
        System.exit(run(home, args, System.out, System.err));
    }

    static int run(Path home, String[] argv, PrintStream out, PrintStream err) {
        try {
            return dispatch(home, new Args(argv), out);
        } catch (Fail e) {
            err.println("错误: " + e.getMessage());
            return 1;
        }
    }

    private static int dispatch(Path home, Args a, PrintStream out) {
        String cmd = a.pos(0);
        if (cmd == null || cmd.equals("help")) {
            out.println(USAGE);
            return 0;
        }
        Config config = Config.load(home);
        switch (cmd.equals("project") || cmd.equals("req") ? cmd + " " + a.pos(1) : cmd) {
            case "project set":
                projectSet(config, a);
                break;
            case "project rm":
                projectRemove(config, a);
                break;
            case "req set":
                reqSet(config, a);
                break;
            case "req rm":
                a.allow();
                if (config.reqs.remove(a.need(2, "需求名")) == null) throw new Fail("没有这个需求: " + a.pos(2));
                break;
            case "list":
                a.allow();
                list(config, home, out);
                return 0;
            case "use":
                a.allow("--target", "--no-run", "--force");
                return new Switcher(config, home, out)
                        .use(a.need(1, "需求名"), a.opt("--target"), !a.has("--no-run"), a.has("--force"));
            default:
                throw new Fail("不认识的命令: " + String.join(" ", a.pos) + "\n" + USAGE);
        }
        config.save(home);
        out.println("已保存到 " + Config.file(home));
        return 0;
    }

    private static void projectSet(Config config, Args a) {
        a.allow("--path", "--deps", "--default-branch", "--build", "--run");
        String name = a.need(2, "项目名");
        Config.Project p = config.projects.get(name);
        if (p == null) {
            if (blankToNull(a.opt("--path")) == null) throw new Fail("新项目必须用 --path 指定目录");
            p = new Config.Project();
            config.projects.put(name, p);
        }
        if (a.has("--path")) {
            if (blankToNull(a.opt("--path")) == null) throw new Fail("--path 不能为空");
            p.path = Paths.get(a.opt("--path")).toAbsolutePath().normalize().toString();
        }
        if (a.has("--deps")) {
            p.deps = new ArrayList<>();
            for (String dep : a.opt("--deps").split(",")) {
                if (!dep.trim().isEmpty()) p.deps.add(dep.trim());
            }
        }
        if (a.has("--default-branch")) p.defaultBranch = blankToNull(a.opt("--default-branch"));
        if (a.has("--build")) p.build = blankToNull(a.opt("--build"));
        if (a.has("--run")) p.run = blankToNull(a.opt("--run"));
    }

    private static void projectRemove(Config config, Args a) {
        a.allow();
        String name = a.need(2, "项目名");
        if (config.projects.remove(name) == null) throw new Fail("没有这个项目: " + name);
        for (Config.Project p : config.projects.values()) p.deps.remove(name);
        for (Config.Req r : config.reqs.values()) {
            r.branches.remove(name);
            if (name.equals(r.target)) r.target = null;
        }
    }

    private static void reqSet(Config config, Args a) {
        a.allow("--target", "--branch");
        String name = a.need(2, "需求名");
        Config.Req r = config.reqs.get(name);
        if (r == null) {
            r = new Config.Req();
            config.reqs.put(name, r);
        }
        if (a.has("--target")) {
            r.target = blankToNull(a.opt("--target"));
            if (r.target != null) requireProject(config, r.target);
        }
        for (String pair : a.all("--branch")) {
            int eq = pair.indexOf('=');
            if (eq <= 0) throw new Fail("--branch 的格式是 项目=分支，实际是: " + pair);
            String project = pair.substring(0, eq).trim();
            String branch = pair.substring(eq + 1).trim();
            requireProject(config, project);
            if (branch.isEmpty()) r.branches.remove(project);
            else r.branches.put(project, branch);
        }
    }

    private static void requireProject(Config config, String name) {
        if (!config.projects.containsKey(name)) throw new Fail("项目 " + name + " 没有配置，请先用 project set 添加");
    }

    private static void list(Config config, Path home, PrintStream out) {
        out.println("配置文件: " + Config.file(home));
        out.println("项目:");
        if (config.projects.isEmpty()) out.println("  （无）");
        for (Map.Entry<String, Config.Project> e : config.projects.entrySet()) {
            Config.Project p = e.getValue();
            out.println("  " + e.getKey() + "  " + p.path);
            out.println("      默认分支: " + (p.defaultBranch != null ? p.defaultBranch : "（未设置）")
                    + "    依赖: " + (p.deps.isEmpty() ? "（无）" : String.join(", ", p.deps)));
            if (p.build != null) out.println("      构建命令: " + p.build);
            if (p.run != null) out.println("      启动命令: " + p.run);
        }
        out.println("需求:");
        if (config.reqs.isEmpty()) out.println("  （无）");
        for (Map.Entry<String, Config.Req> e : config.reqs.entrySet()) {
            Config.Req r = e.getValue();
            out.println("  " + e.getKey() + "  启动: " + (r.target != null ? r.target : "（未设置）"));
            for (Map.Entry<String, String> b : r.branches.entrySet()) {
                out.println("      " + b.getKey() + " = " + b.getValue());
            }
        }
    }

    private static String blankToNull(String s) {
        return s == null || s.trim().isEmpty() ? null : s.trim();
    }

    private static final class Args {
        final List<String> pos = new ArrayList<>();
        final Map<String, List<String>> opts = new LinkedHashMap<>();

        Args(String[] argv) {
            for (int i = 0; i < argv.length; i++) {
                String arg = argv[i];
                if (!arg.startsWith("--")) {
                    pos.add(arg);
                } else if (FLAGS.contains(arg)) {
                    opts.put(arg, Collections.<String>emptyList());
                } else {
                    if (i + 1 >= argv.length) throw new Fail("选项 " + arg + " 后面缺少值");
                    List<String> values = opts.get(arg);
                    if (values == null) opts.put(arg, values = new ArrayList<>());
                    values.add(argv[++i]);
                }
            }
        }

        String pos(int index) {
            return index < pos.size() ? pos.get(index) : null;
        }

        String need(int index, String what) {
            if (pos(index) == null) throw new Fail("缺少" + what + "\n" + USAGE);
            return pos(index);
        }

        boolean has(String option) {
            return opts.containsKey(option);
        }

        List<String> all(String option) {
            return has(option) ? opts.get(option) : Collections.<String>emptyList();
        }

        String opt(String option) {
            List<String> values = all(option);
            return values.isEmpty() ? null : values.get(values.size() - 1);
        }

        void allow(String... options) {
            List<String> allowed = Arrays.asList(options);
            for (String option : opts.keySet()) {
                if (!allowed.contains(option)) throw new Fail("这个命令不支持选项 " + option + "\n" + USAGE);
            }
        }
    }
}
