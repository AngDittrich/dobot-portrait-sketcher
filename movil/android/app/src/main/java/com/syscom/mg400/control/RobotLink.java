package com.syscom.mg400.control;

import java.io.IOException;
import java.io.InputStream;
import java.net.Socket;
import java.net.SocketTimeoutException;
import java.nio.ByteBuffer;
import java.nio.ByteOrder;
import java.nio.charset.StandardCharsets;

/**
 * Los tres puertos del MG400: 29999 (estado), 30003 (movimiento) y 30004 (pose
 * cada 8 ms). Solo lleva texto de ida y vuelta: qué se manda y con qué límites
 * lo decide `src/movil/robot.ts`. No usa nada de Android, para probarla en la PC.
 */
public class RobotLink {

    /** Abre un socket por la red donde está el robot. */
    public interface Opener {
        Socket open(String host, int port, int timeoutMs) throws IOException;
    }

    /** Último paquete del 30004. */
    public static final class Feedback {
        public long at;
        public int mode;
        public final double[] pose = new double[4];
        public final double[] angles = new double[4];
    }

    private static final int DASHBOARD = 29999;
    private static final int MOVE = 30003;
    private static final int FEEDBACK = 30004;
    private static final int PACKET = 1440;
    private static final int CONNECT_MS = 3000;
    // Tras los primeros bytes, silencio que da por terminada una respuesta sin `;`.
    private static final int SILENCE_MS = 120;
    private static final String STOP = "EmergencyStop";

    private final String host;
    private final Opener opener;
    private final Object[] turns = { new Object(), new Object() };
    private final Socket[] sockets = new Socket[2];
    private final Object writing = new Object();
    private volatile boolean stopPending;
    private volatile boolean closed;
    private volatile Feedback latest;
    private volatile Socket listening;

    public RobotLink(String host, Opener opener) throws IOException {
        this.host = host;
        this.opener = opener;
        sockets[0] = connect(DASHBOARD);
        // El 30003 se abre con el primer movimiento: mudo, el controlador lo cierra.
        Thread reader = new Thread(this::listen, "mg400-feedback");
        reader.setDaemon(true);
        reader.start();
    }

    private Socket connect(int port) throws IOException {
        Socket socket = opener.open(host, port, CONNECT_MS);
        socket.setTcpNoDelay(true);
        return socket;
    }

    /** Manda una orden y espera su respuesta. Nunca la repite: podría mover dos veces. */
    public String ask(boolean move, String command, int timeoutMs) throws IOException {
        int channel = move ? 1 : 0;
        synchronized (turns[channel]) {
            if (closed) throw new IOException("sin conexión con el robot");
            try {
                if (sockets[channel] != null && !alive(channel)) drop(channel);
                if (sockets[channel] == null) sockets[channel] = connect(move ? MOVE : DASHBOARD);
                write(sockets[channel], command);
                return read(sockets[channel], command, timeoutMs);
            } catch (IOException error) {
                drop(channel);
                throw error;
            }
        }
    }

    /**
     * Paro. Se escribe sin esperar turno, aunque otra orden siga sin respuesta.
     * Si la conexión murió, abre otra.
     */
    public void stop() throws IOException {
        stopPending = true;
        boolean sent = false;
        Socket current = sockets[0];
        if (current != null) {
            try {
                write(current, STOP + "()");
                sent = true;
            } catch (IOException ignored) {
                // Se intenta con una conexión nueva.
            }
        }
        if (sent) {
            synchronized (turns[0]) {
                // Quien esperaba turno pudo haber leído ya la respuesta del paro.
                if (!stopPending) return;
                try {
                    if (sockets[0] == current) {
                        read(current, STOP, 1500);
                        return;
                    }
                } catch (IOException ignored) {
                    drop(0);
                }
            }
        }
        try (Socket fresh = connect(DASHBOARD)) {
            write(fresh, STOP + "()");
            read(fresh, STOP, 1500);
        }
    }

    public Feedback feedback() {
        return latest;
    }

    public void close() {
        closed = true;
        for (Socket socket : new Socket[] { sockets[0], sockets[1], listening }) quiet(socket);
    }

    private void write(Socket socket, String command) throws IOException {
        synchronized (writing) {
            socket.getOutputStream().write((command + "\n").getBytes(StandardCharsets.US_ASCII));
            socket.getOutputStream().flush();
        }
    }

    /** El controlador cierra los sockets sin uso. Se nota antes de mandar, no después. */
    private boolean alive(int channel) {
        Socket socket = sockets[channel];
        byte[] rest = new byte[2048];
        try {
            socket.setSoTimeout(1);
            int count = socket.getInputStream().read(rest);
            if (count < 0) return false;
            if (new String(rest, 0, count, StandardCharsets.UTF_8).contains(STOP)) stopPending = false;
            return true;
        } catch (SocketTimeoutException nothing) {
            return true;
        } catch (IOException error) {
            return false;
        }
    }

    private String read(Socket socket, String command, int timeoutMs) throws IOException {
        InputStream input = socket.getInputStream();
        String name = command.contains("(") ? command.substring(0, command.indexOf('(')) : command;
        StringBuilder text = new StringBuilder();
        byte[] chunk = new byte[2048];
        long limit = System.nanoTime() + timeoutMs * 1_000_000L;
        while (true) {
            // Una por una: la del paro puede venir pegada a la que se espera.
            int end;
            while ((end = text.indexOf(";")) >= 0) {
                String reply = text.substring(0, end + 1).trim();
                text.delete(0, end + 1);
                if (reply.contains(STOP)) {
                    stopPending = false;
                    if (!name.equals(STOP)) continue;
                }
                return reply;
            }
            long left = (limit - System.nanoTime()) / 1_000_000L;
            if (left <= 0) throw new IOException("el robot no responde");
            boolean started = text.toString().trim().length() > 0;
            socket.setSoTimeout((int) Math.max(1, started ? Math.min(left, SILENCE_MS) : left));
            int count;
            try {
                count = input.read(chunk);
            } catch (SocketTimeoutException silence) {
                if (started) return text.toString().trim();
                continue;
            }
            if (count < 0) throw new IOException("el robot cerró la conexión");
            text.append(new String(chunk, 0, count, StandardCharsets.UTF_8));
        }
    }

    /**
     * Abandona una conexión rota. Sin esto, el sistema seguiría reintentando la
     * orden pendiente y el brazo podría moverse al volver el Wi-Fi.
     */
    private void drop(int channel) {
        Socket socket = sockets[channel];
        sockets[channel] = null;
        if (socket == null) return;
        try {
            socket.setSoLinger(true, 0);
        } catch (IOException ignored) {
            // Ya estaba cerrado.
        }
        quiet(socket);
    }

    private void listen() {
        byte[] packet = new byte[PACKET];
        while (!closed) {
            try (Socket socket = connect(FEEDBACK)) {
                listening = socket;
                socket.setSoTimeout(3000);
                InputStream input = socket.getInputStream();
                while (!closed) {
                    int have = 0;
                    while (have < PACKET) {
                        int count = input.read(packet, have, PACKET - have);
                        if (count < 0) throw new IOException("feedback cerrado");
                        have += count;
                    }
                    Feedback parsed = parse(packet);
                    // Llegó corrido: se vuelve a conectar para sincronizar.
                    if (parsed == null) break;
                    latest = parsed;
                }
            } catch (IOException retry) {
                // Sin este puerto la pose se pregunta por el 29999.
            }
            try {
                if (!closed) Thread.sleep(2000);
            } catch (InterruptedException done) {
                return;
            }
        }
    }

    static Feedback parse(byte[] packet) {
        ByteBuffer data = ByteBuffer.wrap(packet).order(ByteOrder.LITTLE_ENDIAN);
        if (data.getShort(0) != PACKET) return null;
        Feedback result = new Feedback();
        result.at = System.nanoTime();
        result.mode = (int) data.getLong(24);
        for (int i = 0; i < 4; i++) result.angles[i] = data.getDouble(432 + 8 * i);
        for (int i = 0; i < 3; i++) result.pose[i] = data.getDouble(624 + 8 * i);
        result.pose[3] = data.getDouble(624 + 40);
        return result;
    }

    private static void quiet(Socket socket) {
        if (socket == null) return;
        try {
            socket.close();
        } catch (IOException ignored) {
            // Ya estaba cerrado.
        }
    }
}
