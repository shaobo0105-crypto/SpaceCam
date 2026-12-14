package app.spacecam.local;

import android.app.Activity;
import android.content.ActivityNotFoundException;
import android.content.Intent;
import android.graphics.Color;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.view.View;
import android.view.WindowInsets;
import android.view.WindowInsetsController;
import android.webkit.ValueCallback;
import android.webkit.WebChromeClient;
import android.webkit.WebResourceRequest;
import android.webkit.WebResourceResponse;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.FrameLayout;
import android.widget.Toast;

import java.io.ByteArrayInputStream;
import java.io.FilterInputStream;
import java.io.IOException;
import java.io.InputStream;
import java.net.HttpURLConnection;
import java.net.Proxy;
import java.net.URI;
import java.util.HashMap;
import java.util.Map;

public final class MainActivity extends Activity {
    private static final int PICK_MODEL = 22;
    private static final int BACKGROUND = Color.rgb(12, 16, 21);
    private static final String HOST = "appassets.androidplatform.net";
    private FrameLayout root;
    private WebView web;
    private View fullscreen;
    private WebChromeClient.CustomViewCallback fullscreenCallback;
    private ValueCallback<Uri[]> picker;

    @Override public void onCreate(Bundle state) {
        super.onCreate(state);
        root = new FrameLayout(this);
        root.setBackgroundColor(BACKGROUND);
        root.setOnApplyWindowInsetsListener((view, insets) -> {
            if (fullscreen != null) view.setPadding(0, 0, 0, 0);
            else if (Build.VERSION.SDK_INT >= 30) {
                android.graphics.Insets bars = insets.getInsets(WindowInsets.Type.systemBars() |
                        WindowInsets.Type.displayCutout() | WindowInsets.Type.ime());
                view.setPadding(bars.left, bars.top, bars.right, bars.bottom);
            } else {
                view.setPadding(insets.getSystemWindowInsetLeft(), insets.getSystemWindowInsetTop(),
                        insets.getSystemWindowInsetRight(), insets.getSystemWindowInsetBottom());
            }
            return insets;
        });
        setContentView(root);
        web = new WebView(this);
        web.setBackgroundColor(BACKGROUND);
        web.getSettings().setJavaScriptEnabled(true);
        web.getSettings().setDomStorageEnabled(true);
        web.getSettings().setAllowFileAccess(false);
        web.getSettings().setAllowContentAccess(true);
        web.setWebViewClient(new WebViewClient() {
            @Override public boolean shouldOverrideUrlLoading(WebView view, WebResourceRequest request) {
                return true;
            }
            @Override public WebResourceResponse shouldInterceptRequest(WebView view, WebResourceRequest request) {
                Uri uri = request.getUrl();
                if (!"GET".equals(request.getMethod()) || !"https".equals(uri.getScheme())
                        || !HOST.equals(uri.getHost())) return failure(403);
                String path = uri.getPath();
                try {
                    if (path.startsWith("/pc/")) return fromPC(path);
                    if (!"/album.html".equals(path) && !path.matches("/[a-zA-Z0-9_-]+[.](css|js)"))
                        return failure(404);
                    String mime = path.endsWith(".js") ? "text/javascript" :
                        path.endsWith(".css") ? "text/css" : "text/html";
                    return new WebResourceResponse(mime, "UTF-8", getAssets().open(path.substring(1)));
                } catch (Exception error) { return failure(502); }
            }
        });
        web.setWebChromeClient(new WebChromeClient() {
            @Override public boolean onShowFileChooser(WebView view, ValueCallback<Uri[]> callback,
                                                       FileChooserParams params) {
                if (picker != null) picker.onReceiveValue(null);
                picker = callback;
                Intent pick = new Intent(Intent.ACTION_OPEN_DOCUMENT).addCategory(Intent.CATEGORY_OPENABLE);
                pick.setType("*/*");
                try { startActivityForResult(pick, PICK_MODEL); }
                catch (ActivityNotFoundException unavailable) {
                    picker.onReceiveValue(null);
                    picker = null;
                    Toast.makeText(MainActivity.this, "请安装系统文件选择器。", Toast.LENGTH_LONG).show();
                }
                return true;
            }
            @Override public void onShowCustomView(View view, CustomViewCallback callback) {
                if (fullscreen != null) {
                    callback.onCustomViewHidden();
                    return;
                }
                fullscreen = view;
                fullscreenCallback = callback;
                web.setVisibility(View.INVISIBLE);
                root.addView(view, new FrameLayout.LayoutParams(-1, -1));
                updateSystemBars(true);
            }

            @Override public void onHideCustomView() { hideFullscreen(); }
        });
        root.addView(web, new FrameLayout.LayoutParams(-1, -1));
        web.loadUrl("https://" + HOST + "/album.html");
    }

    private WebResourceResponse failure(int code) {
        return new WebResourceResponse("text/plain", "UTF-8", code, "Unavailable", null,
                new ByteArrayInputStream(new byte[0]));
    }

    // Only the packaged UI runs in this WebView. The desktop supplies read-only data.
    private WebResourceResponse fromPC(String path) throws IOException {
        int end = path.indexOf('/', 4);
        if (end < 0) return failure(403);
        URI target = parseAddress(path.substring(4, end));
        String route = path.substring(end);
        if (!"/api/album".equals(route) && !route.matches(
                "/api/projects/[a-f0-9]{32}/(model[.]ply|view[.]json|thumbnail[.]jpg)")) return failure(403);
        final HttpURLConnection connection = (HttpURLConnection)target.resolve(route).toURL().openConnection(Proxy.NO_PROXY);
        connection.setInstanceFollowRedirects(false);
        connection.setUseCaches(false);
        connection.setConnectTimeout(4500);
        connection.setReadTimeout(30000);
        connection.setRequestProperty("Accept-Encoding", "identity");
        try {
            if (connection.getResponseCode() != 200) {
                connection.disconnect();
                return failure(502);
            }
            String mime = route.endsWith(".ply") ? "application/octet-stream" :
                    route.endsWith(".jpg") ? "image/jpeg" : "application/json";
            Map<String,String> headers = new HashMap<>();
            headers.put("Cache-Control", "no-store");
            if (connection.getContentLengthLong() >= 0)
                headers.put("Content-Length", Long.toString(connection.getContentLengthLong()));
            return new WebResourceResponse(mime, mime.equals("application/json") ? "UTF-8" : null,
                    200, "OK", headers, new FilterInputStream(connection.getInputStream()) {
                        @Override public void close() throws IOException {
                            try { super.close(); } finally { connection.disconnect(); }
                        }
                    });
        } catch (IOException e) {
            connection.disconnect();
            throw e;
        }
    }

    private static URI parseAddress(String input) {
        String text = input.trim();
        URI uri = URI.create(text.contains("://") ? text : "http://" + text);
        String scheme = uri.getScheme();
        String host = uri.getHost();
        if (!("http".equals(scheme) || "https".equals(scheme)) || host == null ||
                uri.getUserInfo() != null || uri.getQuery() != null || uri.getFragment() != null ||
                !(uri.getPath().isEmpty() || "/".equals(uri.getPath())) || !isPrivateIPv4(host))
            throw new IllegalArgumentException();
        int port = uri.getPort() == -1 ? 8765 : uri.getPort();
        if (port < 1 || port > 65535) throw new IllegalArgumentException();
        return URI.create(scheme + "://" + host + ":" + port);
    }

    private static boolean isPrivateIPv4(String host) {
        String[] parts = host.split("\\.", -1);
        if (parts.length != 4) return false;
        int[] octets = new int[4];
        for (int i = 0; i < 4; i++) {
            if (!parts[i].matches("0|[1-9][0-9]{0,2}")) return false;
            octets[i] = Integer.parseInt(parts[i]);
            if (octets[i] > 255) return false;
        }
        return octets[0] == 10 || (octets[0] == 172 && octets[1] >= 16 && octets[1] <= 31) ||
                (octets[0] == 192 && octets[1] == 168);
    }

    @Override protected void onActivityResult(int request, int result, Intent data) {
        super.onActivityResult(request, result, data);
        if (request != PICK_MODEL || picker == null) return;
        Uri uri = result == RESULT_OK && data != null ? data.getData() : null;
        picker.onReceiveValue(uri != null && "content".equals(uri.getScheme()) ? new Uri[]{uri} : null);
        picker = null;
    }

    private void hideFullscreen() {
        if (fullscreen == null) return;
        root.removeView(fullscreen);
        fullscreen = null;
        web.setVisibility(View.VISIBLE);
        updateSystemBars(false);
        fullscreenCallback.onCustomViewHidden();
        fullscreenCallback = null;
    }

    private void updateSystemBars(boolean hide) {
        if (Build.VERSION.SDK_INT >= 30) {
            WindowInsetsController bars = getWindow().getInsetsController();
            if (bars != null) {
                if (hide) bars.hide(WindowInsets.Type.systemBars());
                else bars.show(WindowInsets.Type.systemBars());
            }
        } else {
            getWindow().getDecorView().setSystemUiVisibility(hide ? (View.SYSTEM_UI_FLAG_FULLSCREEN |
                    View.SYSTEM_UI_FLAG_HIDE_NAVIGATION | View.SYSTEM_UI_FLAG_IMMERSIVE_STICKY) : 0);
        }
        root.requestApplyInsets();
    }

    @Override public void onBackPressed() {
        if (fullscreen != null) hideFullscreen();
        else web.evaluateJavascript("window.albumBack && window.albumBack()", result -> {
            if (!"true".equals(result)) finish();
        });
    }

    @Override protected void onDestroy() {
        if (picker != null) picker.onReceiveValue(null);
        root.removeView(web);
        web.destroy();
        super.onDestroy();
    }
}
