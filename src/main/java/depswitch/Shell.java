package depswitch;

import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.List;
import java.util.Locale;

final class Shell {
    static final boolean WINDOWS = System.getProperty("os.name").toLowerCase(Locale.ROOT).startsWith("windows");

    static final class Result {
        final int code;
        final String out;

        Result(int code, String out) {
            this.code = code;
            this.out = out;
        }

        boolean ok() {
            return code == 0;
        }
    }

    /** 在 dir 下通过系统 shell 执行一条命令，输出直接显示在当前终端，返回退出码。 */
    static int run(Path dir, String command) {
        // mvn 在 Windows 上是 mvn.cmd，必须经过 cmd 才能执行；/s 让 cmd 只去掉最外层这一对引号，命令自带的引号原样保留
        ProcessBuilder pb = WINDOWS
                ? new ProcessBuilder("cmd", "/s", "/c", "\"" + command + "\"")
                : new ProcessBuilder("sh", "-c", command);
        try {
            return pb.directory(dir.toFile()).inheritIO().start().waitFor();
        } catch (IOException e) {
            throw new Fail("cannot run: " + command + " (" + e.getMessage() + ")");
        } catch (InterruptedException e) {
            Thread.currentThread().interrupt();
            throw new Fail("interrupted");
        }
    }

    static Result git(Path dir, String... args) {
        List<String> cmd = new ArrayList<>();
        cmd.add("git");
        cmd.addAll(Arrays.asList(args));
        try {
            Process p = new ProcessBuilder(cmd).directory(dir.toFile()).redirectErrorStream(true).start();
            p.getOutputStream().close();
            ByteArrayOutputStream buf = new ByteArrayOutputStream();
            byte[] chunk = new byte[4096];
            try (InputStream in = p.getInputStream()) {
                for (int n; (n = in.read(chunk)) > 0; ) buf.write(chunk, 0, n);
            }
            return new Result(p.waitFor(), buf.toString("UTF-8").trim());
        } catch (IOException e) {
            throw new Fail("cannot run git (is it on PATH?): " + e.getMessage());
        } catch (InterruptedException e) {
            Thread.currentThread().interrupt();
            throw new Fail("interrupted");
        }
    }
}
