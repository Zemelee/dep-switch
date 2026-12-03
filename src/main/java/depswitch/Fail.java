package depswitch;

final class Fail extends RuntimeException {
    Fail(String message) {
        super(message);
    }
}
