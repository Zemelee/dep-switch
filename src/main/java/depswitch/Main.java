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
            "Usage:",
            "  ds project set <name> [--path DIR] [--deps A,B] [--default-branch BRANCH]",
            "                        [--build \"CMD\"] [--run \"CMD\"]",
            "      Add or update a project. Only the given options change; \"\" clears one.",
            "      Default build: " + Config.DEFAULT_BUILD,
            "      Default run:   " + Config.DEFAULT_RUN,
            "  ds project rm <name>",
            "  ds req set <name> [--target PROJECT] [--branch PROJECT=BRANCH]...",
            "      Add or update a req. \"PROJECT=\" removes that branch.",
            "      Projects without a branch use their default branch.",
            "  ds req rm <name>",
            "  ds list",
            "  ds use <req> [--target PROJECT] [--no-run] [--force]",
            "      Switch branches, build dependencies, start the target.",
            "      --no-run  do not start the target",
            "      --force   rebuild everything");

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
            err.println("error: " + e.getMessage());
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
                if (config.reqs.remove(a.need(2, "req name")) == null) throw new Fail("unknown req: " + a.pos(2));
                break;
            case "list":
                a.allow();
                list(config, home, out);
                return 0;
            case "use":
                a.allow("--target", "--no-run", "--force");
                return new Switcher(config, home, out)
                        .use(a.need(1, "req name"), a.opt("--target"), !a.has("--no-run"), a.has("--force"));
            default:
                throw new Fail("unknown command: " + String.join(" ", a.pos) + " (see: ds help)");
        }
        config.save(home);
        out.println("saved " + Config.file(home));
        return 0;
    }

    private static void projectSet(Config config, Args a) {
        a.allow("--path", "--deps", "--default-branch", "--build", "--run");
        String name = a.need(2, "project name");
        Config.Project p = config.projects.get(name);
        if (p == null) {
            if (blankToNull(a.opt("--path")) == null) throw new Fail("new project needs --path");
            p = new Config.Project();
            config.projects.put(name, p);
        }
        if (a.has("--path")) {
            if (blankToNull(a.opt("--path")) == null) throw new Fail("--path cannot be empty");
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
        String name = a.need(2, "project name");
        if (config.projects.remove(name) == null) throw new Fail("unknown project: " + name);
        for (Config.Project p : config.projects.values()) p.deps.remove(name);
        for (Config.Req r : config.reqs.values()) {
            r.branches.remove(name);
            if (name.equals(r.target)) r.target = null;
        }
    }

    private static void reqSet(Config config, Args a) {
        a.allow("--target", "--branch");
        String name = a.need(2, "req name");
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
            if (eq <= 0) throw new Fail("--branch expects PROJECT=BRANCH, got: " + pair);
            String project = pair.substring(0, eq).trim();
            String branch = pair.substring(eq + 1).trim();
            requireProject(config, project);
            if (branch.isEmpty()) r.branches.remove(project);
            else r.branches.put(project, branch);
        }
    }

    private static void requireProject(Config config, String name) {
        if (!config.projects.containsKey(name)) throw new Fail("unknown project: " + name);
    }

    private static void list(Config config, Path home, PrintStream out) {
        out.println("config: " + Config.file(home));
        out.println("projects:");
        if (config.projects.isEmpty()) out.println("  (none)");
        for (Map.Entry<String, Config.Project> e : config.projects.entrySet()) {
            Config.Project p = e.getValue();
            out.println("  " + e.getKey() + "  " + p.path);
            out.println("      branch: " + (p.defaultBranch != null ? p.defaultBranch : "-")
                    + "  deps: " + (p.deps.isEmpty() ? "-" : String.join(", ", p.deps)));
            if (p.build != null) out.println("      build: " + p.build);
            if (p.run != null) out.println("      run: " + p.run);
        }
        out.println("reqs:");
        if (config.reqs.isEmpty()) out.println("  (none)");
        for (Map.Entry<String, Config.Req> e : config.reqs.entrySet()) {
            Config.Req r = e.getValue();
            out.println("  " + e.getKey() + "  target: " + (r.target != null ? r.target : "-"));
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
                    if (i + 1 >= argv.length) throw new Fail("option " + arg + " needs a value");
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
            if (pos(index) == null) throw new Fail("missing " + what + " (see: ds help)");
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
                if (!allowed.contains(option)) throw new Fail("unknown option: " + option + " (see: ds help)");
            }
        }
    }
}
