package com.termux.nixprobe;

import android.app.Activity;
import android.os.Bundle;
import android.util.Log;
import android.widget.TextView;

import java.io.BufferedReader;
import java.io.InputStreamReader;

public class MainActivity extends Activity {
    private static final String TAG = "NIXPROBE";

    @Override
    public void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        final TextView view = new TextView(this);
        setContentView(view);

        new Thread(() -> {
            StringBuilder sb = new StringBuilder();
            try {
                String exe = getApplicationInfo().nativeLibraryDir + "/libprobe_exec.so";
                sb.append("EXE=").append(exe).append('\n');
                Process p = new ProcessBuilder(exe, getFilesDir().getAbsolutePath())
                        .redirectErrorStream(true)
                        .start();
                try (BufferedReader r = new BufferedReader(
                        new InputStreamReader(p.getInputStream()))) {
                    String line;
                    while ((line = r.readLine()) != null) {
                        sb.append(line).append('\n');
                    }
                }
                sb.append("EXIT=").append(p.waitFor()).append('\n');
            } catch (Exception e) {
                sb.append("EXCEPTION=").append(e).append('\n');
            }
            Log.i(TAG, sb.toString());
            runOnUiThread(() -> view.setText(sb.toString()));
        }).start();
    }
}
