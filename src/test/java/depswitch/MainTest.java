package depswitch;

import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertFalse;
import static org.junit.Assert.assertNull;
import static org.junit.Assert.assertTrue;

import java.io.ByteArrayOutputStream;
import java.io.PrintStream;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.Arrays;
import java.util.Collections;

import org.junit.Before;
import org.junit.Rule;
import org.junit.Test;
import org.junit.rules.TemporaryFolder;

public class MainTest {
    @Rule
    public TemporaryFolder tmp = new TemporaryFolder();

    private Path home;
    private final ByteArrayOutputStream out = new ByteArrayOutputStream();
    private final ByteArrayOutputStream err = new ByteArrayOutputStream();

    @Before
    public void setUp() throws Exception {
        home = tmp.getRoot().toPath().resolve("home");
    }

    @Test
    public void configCommandsRoundTripThroughTheFile() throws Exception {
        assertEquals(0, run("project", "set", "common", "--path", "D:\\code\\common", "--default-branch", "develop"));
        assertEquals(0, run("project", "set", "ods", "--path", "ods dir", "--deps", "common"));
        assertEquals(0, run("project", "set", "prc", "--path", "prc", "--deps", "ods, common",
                "--run", "mvn spring-boot:run -Dspring-boot.run.profiles=\"dev\""));
        assertEquals(0, run("req", "set", "需求A", "--target", "prc", "--branch", "common=feature/a", "--branch", "ods=feature/a"));

        Config c = Config.load(home);
        assertTrue(c.projects.get("common").path.endsWith("D:\\code\\common"));
        assertEquals("develop", c.projects.get("common").defaultBranch);
        assertEquals(Arrays.asList("ods", "common"), c.projects.get("prc").deps);
        assertEquals("mvn spring-boot:run -Dspring-boot.run.profiles=\"dev\"", c.projects.get("prc").runCommand());
        assertEquals(Config.DEFAULT_BUILD, c.projects.get("ods").buildCommand());
        assertEquals("prc", c.reqs.get("需求A").target);
        assertEquals("feature/a", c.reqs.get("需求A").branches.get("ods"));
        assertEquals(Arrays.asList("common", "ods", "prc"), c.order("prc"));

        assertEquals(0, run("list"));
        assertTrue(out.toString("UTF-8").contains("需求A"));
    }

    @Test
    public void setOnlyChangesGivenFieldsAndEmptyValueClears() throws Exception {
        run("project", "set", "common", "--path", "common", "--default-branch", "develop", "--build", "mvn install");
        run("project", "set", "ods", "--path", "ods", "--deps", "common");
        run("project", "set", "common", "--build", "");
        run("project", "set", "ods", "--deps", "");
        run("req", "set", "A", "--branch", "common=x", "--branch", "ods=y");
        run("req", "set", "A", "--branch", "common=");

        Config c = Config.load(home);
        assertEquals("develop", c.projects.get("common").defaultBranch);
        assertNull(c.projects.get("common").build);
        assertTrue(c.projects.get("ods").deps.isEmpty());
        assertEquals(Collections.singletonMap("ods", "y"), c.reqs.get("A").branches);
    }

    @Test
    public void removingProjectCleansReferences() throws Exception {
        run("project", "set", "common", "--path", "common");
        run("project", "set", "ods", "--path", "ods", "--deps", "common");
        run("req", "set", "A", "--target", "common", "--branch", "common=x");
        assertEquals(0, run("project", "rm", "common"));

        Config c = Config.load(home);
        assertFalse(c.projects.containsKey("common"));
        assertTrue(c.projects.get("ods").deps.isEmpty());
        assertNull(c.reqs.get("A").target);
        assertTrue(c.reqs.get("A").branches.isEmpty());
    }

    @Test
    public void rejectsMistakesInsteadOfSilentlyIgnoringThem() throws Exception {
        run("project", "set", "common", "--path", "common");
        assertEquals(1, run("project", "set", "ods"));
        assertEquals(1, run("req", "set", "A", "--branch", "comon=feature/a"));
        assertEquals(1, run("req", "set", "A", "--target", "nope"));
        assertEquals(1, run("req", "set", "A", "--branch", "feature/a"));
        assertEquals(1, run("project", "set", "common", "--branch", "x"));
        assertEquals(1, run("use", "不存在的需求"));
        assertEquals(1, run("frobnicate"));
        assertFalse(Config.load(home).reqs.containsKey("A"));
    }

    @Test
    public void toleratesHandEditedFileWithBom() throws Exception {
        run("project", "set", "common", "--path", "common");
        Path file = Config.file(home);
        String text = "\uFEFF" + new String(Files.readAllBytes(file), StandardCharsets.UTF_8);
        Files.write(file, text.getBytes(StandardCharsets.UTF_8));
        assertTrue(Config.load(home).projects.containsKey("common"));
    }

    @Test
    public void brokenConfigFileIsReportedWithLocation() throws Exception {
        Files.createDirectories(home);
        Files.write(Config.file(home), "{\n  \"projects\": {\"common\": {\"path\": \"D:\\code\"}}\n}".getBytes(StandardCharsets.UTF_8));
        assertEquals(1, run("list"));
        String message = err.toString("UTF-8");
        assertTrue(message, message.contains("config.json") && message.contains("line 2") && message.contains("Windows paths"));
    }

    @Test
    public void outputIsPlainEnglish() throws Exception {
        run("project", "set", "common", "--path", "common");
        run("req", "set", "A", "--target", "common");
        String[][] commands = {{"help"}, {"list"}, {"use", "A"}, {"use", "nope"}, {"frobnicate"}, {"req", "set"}};
        for (String[] command : commands) run(command);
        String text = out.toString("UTF-8") + err.toString("UTF-8");
        assertTrue(text, text.chars().allMatch(c -> c < 128));
    }

    private int run(String... args) throws Exception {
        return Main.run(home, args, new PrintStream(out, true, "UTF-8"), new PrintStream(err, true, "UTF-8"));
    }
}
