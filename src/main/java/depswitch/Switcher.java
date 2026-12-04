package depswitch;

import java.io.PrintStream;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.Paths;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.util.ArrayList;
import java.util.HashMap;
import java.util.HashSet;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.TreeMap;

final class Switcher {
    private final Config config;
    private final Path home;
    private final PrintStream out;

    Switcher(Config config, Path home, PrintStream out) {
        this.config = config;
        this.home = home;
        this.out = out;
    }

    int use(String reqName, String targetOverride, boolean run, boolean force) {
        Config.Req req = config.reqs.get(reqName);
        if (req == null) throw new Fail("unknown req: " + reqName);
        for (String name : req.branches.keySet()) {
            if (!config.projects.containsKey(name)) throw new Fail("req " + reqName + ": unknown project " + name);
        }
        String target = targetOverride != null ? targetOverride : req.target;
        if (target == null) throw new Fail("req " + reqName + ": no target, pass --target");
        List<String> order = config.order(target);

        Map<String, String> wanted = new HashMap<>();
        Map<String, String> current = new HashMap<>();
        Set<String> dirty = new HashSet<>();
        List<String> problems = new ArrayList<>();
        out.println("req " + reqName + ", target " + target);
        for (String name : order) {
            Config.Project p = config.projects.get(name);
            Path dir = Paths.get(p.path);
            if (!Files.isDirectory(dir) || !Shell.git(dir, "rev-parse", "--git-dir").ok()) {
                problems.add(name + ": not a git repo: " + p.path);
                continue;
            }
            String want = req.branches.containsKey(name) ? req.branches.get(name) : p.defaultBranch;
            if (want == null) {
                problems.add(name + ": no branch in req and no default branch");
                continue;
            }
            String cur = Shell.git(dir, "rev-parse", "--abbrev-ref", "HEAD").out;
            boolean isDirty = !Shell.git(dir, "status", "--porcelain").out.isEmpty();
            wanted.put(name, want);
            current.put(name, cur);
            if (isDirty) dirty.add(name);
            if (cur.equals(want)) {
                out.println("  " + name + ": " + want + (isDirty ? " (uncommitted changes)" : ""));
                continue;
            }
            out.println("  " + name + ": " + cur + " -> " + want);
            if (isDirty) problems.add(name + ": uncommitted changes, cannot switch " + cur + " -> " + want);
            else if (!branchExists(dir, want)) problems.add(name + ": branch not found: " + want + " (try git fetch)");
        }
        if (!problems.isEmpty()) {
            StringBuilder sb = new StringBuilder("aborted, nothing switched:");
            for (String problem : problems) sb.append("\n  - ").append(problem);
            throw new Fail(sb.toString());
        }

        Map<String, String> built = loadBuilt();
        Map<String, String> prints = new HashMap<>();
        for (String name : order) {
            Config.Project p = config.projects.get(name);
            Path dir = Paths.get(p.path);
            String want = wanted.get(name);
            if (!current.get(name).equals(want)) {
                Shell.Result r = Shell.git(dir, "checkout", want);
                if (!r.ok()) throw new Fail(name + ": checkout " + want + " failed\n" + r.out);
            }
            if (name.equals(target)) continue;

            String print = dirty.contains(name) ? null : fingerprint(p, dir, prints);
            prints.put(name, print);
            if (!force && print != null && print.equals(built.get(name))) {
                out.println("==> " + name + ": up to date, skipped");
                continue;
            }
            out.println("==> " + name + ": " + p.buildCommand());
            built.remove(name);
            saveBuilt(built);
            int code = Shell.run(dir, p.buildCommand());
            if (code != 0) throw new Fail(name + ": build failed (exit " + code + ")");
            if (print != null) {
                built.put(name, print);
                saveBuilt(built);
            }
        }

        Config.Project t = config.projects.get(target);
        if (!run) {
            out.println("dependencies ready, " + target + " not started (--no-run)");
            return 0;
        }
        out.println("==> " + target + ": " + t.runCommand());
        return Shell.run(Paths.get(t.path), t.runCommand());
    }

    private static boolean branchExists(Path dir, String branch) {
        return Shell.git(dir, "rev-parse", "--verify", "--quiet", "refs/heads/" + branch).ok()
                || !Shell.git(dir, "for-each-ref", "--format=%(refname)", "refs/remotes/*/" + branch).out.isEmpty();
    }

    /** 构建产物由“自身提交 + 构建命令 + 各依赖的指纹”决定；任一环节有未提交改动则返回 null，表示每次都要重新构建。 */
    private static String fingerprint(Config.Project p, Path dir, Map<String, String> prints) {
        StringBuilder sb = new StringBuilder(Shell.git(dir, "rev-parse", "HEAD").out).append('\n').append(p.buildCommand());
        for (String dep : p.deps) {
            String depPrint = prints.get(dep);
            if (depPrint == null) return null;
            sb.append('\n').append(dep).append('=').append(depPrint);
        }
        try {
            StringBuilder hex = new StringBuilder();
            for (byte b : MessageDigest.getInstance("SHA-1").digest(sb.toString().getBytes(StandardCharsets.UTF_8))) {
                hex.append(String.format("%02x", b));
            }
            return hex.toString();
        } catch (NoSuchAlgorithmException e) {
            throw new IllegalStateException(e);
        }
    }

    private Map<String, String> loadBuilt() {
        Map<String, String> built = new TreeMap<>();
        Path file = home.resolve("state.json");
        try {
            for (Map.Entry<String, Object> e : Config.object(Config.readObject(file).get("built")).entrySet()) {
                if (e.getValue() instanceof String) built.put(e.getKey(), (String) e.getValue());
            }
        } catch (Fail e) {
            out.println("warning: ignoring unreadable " + file + ", rebuilding everything");
        }
        return built;
    }

    private void saveBuilt(Map<String, String> built) {
        Map<String, Object> root = new LinkedHashMap<>();
        root.put("built", built);
        Config.writeObject(home.resolve("state.json"), root);
    }
}
