package depswitch;

import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertFalse;
import static org.junit.Assert.assertTrue;
import static org.junit.Assert.fail;

import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.io.PrintStream;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.Paths;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.Collections;
import java.util.List;

import org.junit.Before;
import org.junit.Rule;
import org.junit.Test;
import org.junit.rules.TemporaryFolder;

public class SwitcherTest {
    @Rule
    public TemporaryFolder tmp = new TemporaryFolder();

    private Path home;
    private Path log;
    private Config config;

    @Before
    public void setUp() throws Exception {
        home = tmp.newFolder("home").toPath();
        log = tmp.getRoot().toPath().resolve("build.log");
        config = new Config();
        repo("common");
        repo("ods", "common");
        repo("prc", "ods");
        req("A", "common=feature/a", "ods=feature/a", "prc=feature/a");
        req("B", "common=feature/b", "ods=feature/a", "prc=feature/a");
        req("C", "common=feature/a", "ods=feature/b", "prc=feature/a");
        req("onlyPrc", "prc=feature/a");
    }

    @Test
    public void buildsDependenciesInOrderThenRunsTarget() throws Exception {
        assertEquals(0, use("A"));
        assertEquals(Arrays.asList("build-common", "build-ods", "run-prc"), takeLog());
        for (String name : Arrays.asList("common", "ods", "prc")) assertEquals("feature/a", branch(name));
    }

    @Test
    public void skipsBuildsWhenNothingChanged() throws Exception {
        use("A");
        takeLog();
        use("A");
        assertEquals(Collections.singletonList("run-prc"), takeLog());
    }

    @Test
    public void rebuildsDependentsWhenADependencyChanges() throws Exception {
        use("A");
        takeLog();
        use("B");
        assertEquals(Arrays.asList("build-common", "build-ods", "run-prc"), takeLog());
        assertEquals("feature/b", branch("common"));
        use("A");
        assertEquals(Arrays.asList("build-common", "build-ods", "run-prc"), takeLog());
    }

    @Test
    public void rebuildsOnlyFromTheChangedProjectDownwards() throws Exception {
        use("A");
        takeLog();
        use("C");
        assertEquals(Arrays.asList("build-ods", "run-prc"), takeLog());
    }

    @Test
    public void newCommitOnSameBranchTriggersRebuild() throws Exception {
        use("A");
        takeLog();
        commit(dir("common"), "more work");
        use("A");
        assertEquals(Arrays.asList("build-common", "build-ods", "run-prc"), takeLog());
    }

    @Test
    public void fallsBackToDefaultBranch() throws Exception {
        use("A");
        use("onlyPrc");
        assertEquals("main", branch("common"));
        assertEquals("main", branch("ods"));
        assertEquals("feature/a", branch("prc"));
    }

    @Test
    public void abortsBeforeTouchingAnythingWhenSwitchNeedsCleanTree() throws Exception {
        Files.write(dir("ods").resolve("file.txt"), "uncommitted".getBytes(StandardCharsets.UTF_8));
        String message = useExpectingFailure("A");
        assertTrue(message, message.contains("ods: uncommitted changes"));
        assertEquals("main", branch("common"));
        assertEquals("main", branch("prc"));
        assertFalse(Files.exists(log));
    }

    @Test
    public void untrackedFileAlsoBlocksSwitch() throws Exception {
        Files.write(dir("common").resolve("new.txt"), "x".getBytes(StandardCharsets.UTF_8));
        assertTrue(useExpectingFailure("A").contains("common: uncommitted changes"));
        assertEquals("main", branch("common"));
    }

    @Test
    public void dirtyTreeOnSameBranchAlwaysRebuildsAndNeverGetsRecorded() throws Exception {
        use("A");
        takeLog();
        Files.write(dir("common").resolve("file.txt"), "uncommitted".getBytes(StandardCharsets.UTF_8));
        for (int i = 0; i < 2; i++) {
            use("A");
            assertEquals(Arrays.asList("build-common", "build-ods", "run-prc"), takeLog());
        }
        git(dir("common"), "checkout", "--", "file.txt");
        use("A");
        assertEquals(Arrays.asList("build-common", "build-ods", "run-prc"), takeLog());
        use("A");
        assertEquals(Collections.singletonList("run-prc"), takeLog());
    }

    @Test
    public void abortsWhenBranchDoesNotExist() throws Exception {
        req("bad", "common=feature/a", "ods=no-such-branch", "prc=feature/a");
        String message = useExpectingFailure("bad");
        assertTrue(message, message.contains("ods: branch not found: no-such-branch"));
        assertEquals("main", branch("common"));
        assertFalse(Files.exists(log));
    }

    @Test
    public void findsBranchThatOnlyExistsOnRemote() throws Exception {
        Path clone = tmp.getRoot().toPath().resolve("common-clone");
        git(tmp.getRoot().toPath(), "clone", "-q", dir("common").toString(), clone.toString());
        config.projects.get("common").path = clone.toString();
        use("A");
        assertEquals("feature/a", Shell.git(clone, "rev-parse", "--abbrev-ref", "HEAD").out);
    }

    @Test
    public void failedBuildStopsThePipelineAndIsRetriedNextTime() throws Exception {
        String goodBuild = config.projects.get("ods").build;
        config.projects.get("ods").build = "exit 3";
        String message = useExpectingFailure("A");
        assertTrue(message, message.contains("ods: build failed (exit 3)"));
        assertEquals(Collections.singletonList("build-common"), takeLog());

        config.projects.get("ods").build = goodBuild;
        use("A");
        assertEquals(Arrays.asList("build-ods", "run-prc"), takeLog());
    }

    @Test
    public void forceRebuildsEverything() throws Exception {
        use("A");
        takeLog();
        switcher().use("A", null, true, true);
        assertEquals(Arrays.asList("build-common", "build-ods", "run-prc"), takeLog());
    }

    @Test
    public void noRunBuildsButDoesNotStart() throws Exception {
        assertEquals(0, switcher().use("A", null, false, false));
        assertEquals(Arrays.asList("build-common", "build-ods"), takeLog());
    }

    @Test
    public void targetOverrideLimitsTheChain() throws Exception {
        switcher().use("A", "ods", true, false);
        assertEquals(Arrays.asList("build-common", "run-ods"), takeLog());
        assertEquals("main", branch("prc"));
    }

    @Test
    public void returnsExitCodeOfRunCommand() throws Exception {
        config.projects.get("prc").run = "exit 7";
        assertEquals(7, use("A"));
    }

    @Test
    public void sharedDependencyIsBuiltOnce() throws Exception {
        repo("util", "common");
        config.projects.get("prc").deps = Arrays.asList("ods", "util");
        use("A");
        assertEquals(Arrays.asList("build-common", "build-ods", "build-util", "run-prc"), takeLog());
    }

    @Test
    public void reportsCyclesAndUnknownProjects() throws Exception {
        config.projects.get("common").deps = Collections.singletonList("prc");
        assertTrue(useExpectingFailure("A").contains("dependency cycle: prc -> ods -> common -> prc"));
        config.projects.get("common").deps = Collections.singletonList("ghost");
        assertTrue(useExpectingFailure("A").contains("unknown project: ghost"));
    }

    private void repo(String name, String... deps) throws IOException {
        Path dir = tmp.newFolder(name).toPath();
        git(dir, "init", "-q");
        git(dir, "symbolic-ref", "HEAD", "refs/heads/main");
        commit(dir, name + " init");
        for (String branch : Arrays.asList("feature/a", "feature/b")) {
            git(dir, "checkout", "-q", "-b", branch);
            commit(dir, name + " " + branch);
            git(dir, "checkout", "-q", "main");
        }
        Config.Project p = new Config.Project();
        p.path = dir.toString();
        p.defaultBranch = "main";
        p.deps = new ArrayList<>(Arrays.asList(deps));
        p.build = "echo build-" + name + ">>\"" + log + "\"";
        p.run = "echo run-" + name + ">>\"" + log + "\"";
        config.projects.put(name, p);
    }

    private void req(String name, String... branches) {
        Config.Req r = new Config.Req();
        r.target = "prc";
        for (String pair : branches) r.branches.put(pair.split("=")[0], pair.split("=")[1]);
        config.reqs.put(name, r);
    }

    private static void commit(Path dir, String content) throws IOException {
        Files.write(dir.resolve("file.txt"), content.getBytes(StandardCharsets.UTF_8));
        git(dir, "add", ".");
        git(dir, "-c", "user.name=test", "-c", "user.email=test@example.com", "-c", "commit.gpgsign=false",
                "commit", "-q", "-m", content);
    }

    private static void git(Path dir, String... args) {
        Shell.Result r = Shell.git(dir, args);
        assertTrue(Arrays.toString(args) + ": " + r.out, r.ok());
    }

    private Path dir(String name) {
        return Paths.get(config.projects.get(name).path);
    }

    private String branch(String name) {
        return Shell.git(dir(name), "rev-parse", "--abbrev-ref", "HEAD").out;
    }

    private Switcher switcher() throws IOException {
        return new Switcher(config, home, new PrintStream(new ByteArrayOutputStream(), true, "UTF-8"));
    }

    private int use(String req) throws IOException {
        return switcher().use(req, null, true, false);
    }

    private String useExpectingFailure(String req) throws IOException {
        try {
            use(req);
        } catch (Fail e) {
            return e.getMessage();
        }
        fail("expected a failure but use() succeeded");
        return null;
    }

    private List<String> takeLog() throws IOException {
        if (!Files.exists(log)) return Collections.emptyList();
        List<String> lines = new ArrayList<>();
        for (String line : Files.readAllLines(log, StandardCharsets.UTF_8)) lines.add(line.trim());
        Files.delete(log);
        return lines;
    }
}
