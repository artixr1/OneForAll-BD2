package com.bd2.pyembed;

import android.app.Activity;
import android.os.Bundle;
import android.util.Log;
import com.chaquo.python.PyObject;
import com.chaquo.python.Python;
import com.chaquo.python.android.AndroidPlatform;

public class MainActivity extends Activity {
    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        try {
            if (!Python.isStarted()) {
                Python.start(new AndroidPlatform(this));
            }
            PyObject mod = Python.getInstance().getModule("bd2boot");
            mod.callAttr("start", getPackageCodePath(), getFilesDir().getAbsolutePath());
            Log.i("BD2PyProbe", "bd2boot.start returned");
        } catch (Throwable t) {
            Log.e("BD2PyProbe", "start failed", t);
        }
    }
}
