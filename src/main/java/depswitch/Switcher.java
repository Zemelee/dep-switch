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
        if (req == null) throw new Fail("没有这个需求: " + reqName + "（用 list 查看已配置的需求）");
        for (String name : req.branches.keySet()) {
            if (!config.projects.containsKey(name)) throw new Fail("需求 " + reqName + " 给未配置的项目 " + name + " 指定了分支");
        }
        String target = targetOverride != null ? targetOverride : req.target;
        if (target == null) throw new Fail("需求 " + reqName + " 没有设置启动项目，请用 --target 指定");
        List<String> order = config.order(target);

        Map<String, String> wanted = new HashMap<>();
        Map<String, String> current = new HashMap<>();
        Set<String> dirty = new HashSet<>();
        List<String> problems = new ArrayList<>();
        out.println("需求 " + reqName + "，启动项目 " + target);
        for (String name : order) {
            Config.Project p = config.projects.get(name);
            Path dir = Paths.get(p.path);
            if (!Files.isDirectory(dir) || !Shell.git(dir, "rev-parse", "--git-dir").ok()) {
                problems.add(name + ": " + p.path + " 不是 git 仓库");
                continue;
            }
            String want = req.branches.containsKey(name) ? req.branches.get(name) : p.defaultBranch;
            if (want == null) {
                problems.add(name + ": 需求里没有指定分支，项目也没有设置默认分支");
                continue;
            }
            String cur = Shell.git(dir, "rev-parse", "--abbrev-ref", "HEAD").out;
            boolean isDirty = !Shell.git(dir, "status", "--porcelain").out.isEmpty();
            wanted.put(name, want);
            current.put(name, cur);
            if (isDirty) dirty.add(name);
            if (cur.equals(want)) {
                out.println("  " + name + ": " + want + (isDirty ? "（有未提交改动）" : ""));
                continue;
            }
            out.println("  " + name + ": " + cur + " -> " + want);
            if (isDirty) problems.add(name + ": 有未提交改动，不能从 " + cur + " 切到 " + want);
            else if (!branchExists(dir, want)) problems.add(name + ": 找不到分支 " + want + "（本地和远程都没有，可能需要先 git fetch）");
        }
        if (!problems.isEmpty()) {
            StringBuilder sb = new StringBuilder("检查未通过，没有切换任何项目:");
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
                if (!r.ok()) throw new Fail(name + ": 切换到 " + want + " 失败，已中止\n" + r.out);
            }
            if (name.equals(target)) continue;

            String print = dirty.contains(name) ? null : fingerprint(p, dir, prints);
            prints.put(name, print);
            if (!force && print != null && print.equals(built.get(name))) {
                out.println("==> " + name + ": 自上次构建后没有变化，跳过构建");
                continue;
            }
            out.println("==> " + name + ": " + p.buildCommand());
            built.remove(name);
            saveBuilt(built);
            int code = Shell.run(dir, p.buildCommand());
            if (code != 0) throw new Fail(name + ": 构建失败（退出码 " + code + "），已中止");
            if (print != null) {
                built.put(name, print);
                saveBuilt(built);
            }
        }

        Config.Project t = config.projects.get(target);
        if (!run) {
            out.println("依赖已就绪，按 --no-run 的要求没有启动 " + target);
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
            out.println("提示: " + file + " 无法解析，已忽略，本次会全部重新构建");
        }
        return built;
    }

    private void saveBuilt(Map<String, String> built) {
        Map<String, Object> root = new LinkedHashMap<>();
        root.put("built", built);
        Config.writeObject(home.resolve("state.json"), root);
    }
}
