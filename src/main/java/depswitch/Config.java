package depswitch;

import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.Collections;
import java.util.HashSet;
import java.util.LinkedHashMap;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.TreeMap;

final class Config {
    static final String DEFAULT_BUILD = "mvn clean install -DskipTests";
    static final String DEFAULT_RUN = "mvn spring-boot:run";

    static final class Project {
        String path;
        String defaultBranch;
        String build;
        String run;
        List<String> deps = new ArrayList<>();

        String buildCommand() {
            return build != null ? build : DEFAULT_BUILD;
        }

        String runCommand() {
            return run != null ? run : DEFAULT_RUN;
        }
    }

    static final class Req {
        String target;
        final Map<String, String> branches = new TreeMap<>();
    }

    final Map<String, Project> projects = new LinkedHashMap<>();
    final Map<String, Req> reqs = new LinkedHashMap<>();

    static Path file(Path home) {
        return home.resolve("config.json");
    }

    static Config load(Path home) {
        Path file = file(home);
        Config c = new Config();
        try {
            Map<String, Object> root = readObject(file);
            for (Map.Entry<String, Object> e : object(root.get("projects")).entrySet()) {
                Map<String, Object> m = object(e.getValue());
                Project p = new Project();
                p.path = string(m.get("path"));
                if (p.path == null) throw new Fail("project " + e.getKey() + ": missing path");
                p.defaultBranch = string(m.get("defaultBranch"));
                p.build = string(m.get("build"));
                p.run = string(m.get("run"));
                Object deps = m.get("deps");
                if (deps != null && !(deps instanceof List)) throw new Fail("project " + e.getKey() + ": deps must be an array");
                if (deps != null) for (Object d : (List<?>) deps) p.deps.add(string(d));
                c.projects.put(e.getKey(), p);
            }
            for (Map.Entry<String, Object> e : object(root.get("reqs")).entrySet()) {
                Map<String, Object> m = object(e.getValue());
                Req r = new Req();
                r.target = string(m.get("target"));
                for (Map.Entry<String, Object> b : object(m.get("branches")).entrySet()) {
                    r.branches.put(b.getKey(), string(b.getValue()));
                }
                c.reqs.put(e.getKey(), r);
            }
        } catch (Fail e) {
            throw new Fail(file + ": " + e.getMessage());
        }
        return c;
    }

    void save(Path home) {
        Map<String, Object> ps = new LinkedHashMap<>();
        for (Map.Entry<String, Project> e : projects.entrySet()) {
            Project p = e.getValue();
            Map<String, Object> m = new LinkedHashMap<>();
            m.put("path", p.path);
            if (p.defaultBranch != null) m.put("defaultBranch", p.defaultBranch);
            if (!p.deps.isEmpty()) m.put("deps", p.deps);
            if (p.build != null) m.put("build", p.build);
            if (p.run != null) m.put("run", p.run);
            ps.put(e.getKey(), m);
        }
        Map<String, Object> rs = new LinkedHashMap<>();
        for (Map.Entry<String, Req> e : reqs.entrySet()) {
            Map<String, Object> m = new LinkedHashMap<>();
            if (e.getValue().target != null) m.put("target", e.getValue().target);
            m.put("branches", e.getValue().branches);
            rs.put(e.getKey(), m);
        }
        Map<String, Object> root = new LinkedHashMap<>();
        root.put("projects", ps);
        root.put("reqs", rs);
        writeObject(file(home), root);
    }

    /** target 及其全部传递依赖，被依赖的排在前面，target 在最后。 */
    List<String> order(String target) {
        List<String> out = new ArrayList<>();
        visit(target, new LinkedHashSet<String>(), new HashSet<String>(), out);
        return out;
    }

    private void visit(String name, Set<String> path, Set<String> done, List<String> out) {
        if (done.contains(name)) return;
        Project p = projects.get(name);
        if (p == null) throw new Fail("unknown project: " + name);
        if (!path.add(name)) throw new Fail("dependency cycle: " + String.join(" -> ", path) + " -> " + name);
        for (String d : p.deps) visit(d, path, done, out);
        path.remove(name);
        done.add(name);
        out.add(name);
    }

    static Map<String, Object> readObject(Path file) {
        if (!Files.exists(file)) return new LinkedHashMap<>();
        try {
            String text = new String(Files.readAllBytes(file), StandardCharsets.UTF_8);
            // 记事本保存的 UTF-8 文件开头会带 BOM
            if (text.startsWith("\uFEFF")) text = text.substring(1);
            return object(Json.parse(text));
        } catch (IOException e) {
            throw new Fail("cannot read: " + e.getMessage());
        }
    }

    static void writeObject(Path file, Map<String, Object> root) {
        try {
            Files.createDirectories(file.getParent());
            Files.write(file, Json.write(root).getBytes(StandardCharsets.UTF_8));
        } catch (IOException e) {
            throw new Fail("cannot write " + file + ": " + e.getMessage());
        }
    }

    @SuppressWarnings("unchecked")
    static Map<String, Object> object(Object o) {
        if (o == null) return Collections.emptyMap();
        if (!(o instanceof Map)) throw new Fail("expected an object, got: " + o);
        return (Map<String, Object>) o;
    }

    private static String string(Object o) {
        if (o != null && !(o instanceof String)) throw new Fail("expected a string, got: " + o);
        return (String) o;
    }
}
