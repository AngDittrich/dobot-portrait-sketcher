package com.syscom.mg400.control;

import android.content.Context;
import android.net.ConnectivityManager;
import android.net.LinkProperties;
import android.net.Network;
import android.net.RouteInfo;

import com.getcapacitor.JSArray;
import com.getcapacitor.JSObject;
import com.getcapacitor.Plugin;
import com.getcapacitor.PluginCall;
import com.getcapacitor.PluginMethod;
import com.getcapacitor.annotation.CapacitorPlugin;

import java.io.IOException;
import java.net.InetAddress;
import java.net.InetSocketAddress;
import java.net.Socket;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;

/** Puente entre `src/movil/socket.ts` y `RobotLink`. */
@CapacitorPlugin(name = "Mg400")
public class RobotPlugin extends Plugin {

    private interface Job {
        JSObject run() throws Exception;
    }

    private final ExecutorService workers = Executors.newCachedThreadPool();
    private volatile RobotLink link;

    private void answer(PluginCall call, Job job) {
        workers.execute(() -> {
            try {
                JSObject result = job.run();
                call.resolve(result == null ? new JSObject() : result);
            } catch (Exception error) {
                String text = error.getMessage();
                call.reject(text == null ? "sin conexión con el robot" : text);
            }
        });
    }

    private RobotLink current() throws IOException {
        RobotLink now = link;
        if (now == null) throw new IOException("sin conexión con el robot");
        return now;
    }

    @PluginMethod
    public void open(PluginCall call) {
        String host = call.getString("host", "");
        answer(call, () -> {
            shut();
            link = new RobotLink(host, this::connect);
            return null;
        });
    }

    @PluginMethod
    public void ask(PluginCall call) {
        boolean move = Boolean.TRUE.equals(call.getBoolean("move", false));
        String command = call.getString("command", "");
        int timeout = call.getInt("timeoutMs", 5000);
        answer(call, () -> new JSObject().put("reply", current().ask(move, command, timeout)));
    }

    @PluginMethod
    public void stop(PluginCall call) {
        answer(call, () -> {
            current().stop();
            return null;
        });
    }

    @PluginMethod
    public void feedback(PluginCall call) {
        answer(call, () -> {
            RobotLink.Feedback now = current().feedback();
            if (now == null) return null;
            return new JSObject()
                .put("ageMs", (System.nanoTime() - now.at) / 1_000_000L)
                .put("mode", now.mode)
                .put("pose", new JSArray(now.pose))
                .put("angles", new JSArray(now.angles));
        });
    }

    @PluginMethod
    public void close(PluginCall call) {
        answer(call, () -> {
            shut();
            return null;
        });
    }

    private void shut() {
        RobotLink old = link;
        link = null;
        if (old != null) old.close();
    }

    @Override
    protected void handleOnDestroy() {
        shut();
        workers.shutdownNow();
    }

    /**
     * El router del robot no tiene internet y Android prefiere los datos del
     * celular: se busca la red (Wi-Fi o cable) que tiene al robot al lado.
     */
    private Socket connect(String host, int port, int timeoutMs) throws IOException {
        InetAddress address = InetAddress.getByName(host);
        Network network = networkOf(address);
        if (network == null) throw new IOException("el celular no está en la red del robot");
        Socket socket = network.getSocketFactory().createSocket();
        try {
            socket.connect(new InetSocketAddress(address, port), timeoutMs);
        } catch (IOException error) {
            socket.close();
            throw new IOException("el robot no contesta en " + host);
        }
        return socket;
    }

    @SuppressWarnings("deprecation")
    private Network networkOf(InetAddress address) {
        ConnectivityManager manager =
            (ConnectivityManager) getContext().getSystemService(Context.CONNECTIVITY_SERVICE);
        for (Network network : manager.getAllNetworks()) {
            LinkProperties properties = manager.getLinkProperties(network);
            if (properties == null) continue;
            for (RouteInfo route : properties.getRoutes()) {
                if (!route.isDefaultRoute() && route.matches(address)) return network;
            }
        }
        return null;
    }
}
