package eu.housecontrol.app

import android.Manifest
import android.annotation.SuppressLint
import android.app.Activity
import android.app.AlertDialog
import android.content.Intent
import android.content.SharedPreferences
import android.content.pm.PackageManager
import android.content.res.Configuration
import android.net.ConnectivityManager
import android.net.Network
import android.graphics.Color
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.text.InputType
import android.view.Gravity
import android.view.View
import android.view.WindowInsets
import android.view.WindowInsetsController
import android.webkit.CookieManager
import android.webkit.JavascriptInterface
import android.webkit.WebChromeClient
import android.webkit.WebResourceError
import android.webkit.WebResourceRequest
import android.webkit.WebView
import android.webkit.WebViewClient
import android.widget.Button
import android.widget.EditText
import android.widget.FrameLayout
import android.widget.LinearLayout
import android.widget.TextView
import android.widget.Toast
import java.net.HttpURLConnection
import java.net.URL
import kotlin.concurrent.thread

/**
 * Housecontrol for Android: the backend's web UI in a WebView (works through Cloudflare Access and the
 * backend login, which both keep their cookies), plus a self-update from GitHub releases (see [Updater]).
 */
class MainActivity : Activity() {
    private lateinit var prefs: SharedPreferences
    private lateinit var web: WebView
    private lateinit var errorBox: LinearLayout
    private lateinit var errorText: TextView
    lateinit var updater: Updater
        private set
    private var active = ""       // address loaded now (home network or public)
    private var lastPick = 0L
    private var netCallback: ConnectivityManager.NetworkCallback? = null
    @Volatile private var pageTrusted = false  // the main frame shows the backend (not e.g. the Cloudflare Access login)

    @SuppressLint("SetJavaScriptEnabled")
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        prefs = getSharedPreferences(PREFS, MODE_PRIVATE)
        updater = Updater(this)

        val root = FrameLayout(this)
        web = WebView(this)
        root.addView(web, FrameLayout.LayoutParams(-1, -1))
        errorBox = buildErrorBox()
        root.addView(errorBox, FrameLayout.LayoutParams(-1, -1))
        setContentView(root)
        edgeToEdge(root)

        web.settings.javaScriptEnabled = true
        web.settings.domStorageEnabled = true
        web.settings.userAgentString = web.settings.userAgentString + " HousecontrolApp/" + updater.currentVersion()
        CookieManager.getInstance().setAcceptCookie(true)
        web.addJavascriptInterface(Bridge(), "HCApp")
        web.webChromeClient = WebChromeClient() // enables alert/confirm/prompt of the web UI
        web.webViewClient = object : WebViewClient() {
            override fun shouldOverrideUrlLoading(view: WebView, request: WebResourceRequest): Boolean {
                val url = request.url
                if (allowed(url)) return false
                try {
                    startActivity(Intent(Intent.ACTION_VIEW, url))
                } catch (_: Exception) {
                }
                return true
            }

            override fun onReceivedError(view: WebView, request: WebResourceRequest, error: WebResourceError) {
                if (!request.isForMainFrame) return
                if (active == localUrl() && publicUrl().isNotEmpty()) {
                    active = publicUrl()  // home address not reachable (left the home network) -> public one
                    view.loadUrl(active)
                } else {
                    showError(error.description?.toString() ?: "chyba připojení")
                }
            }

            override fun onPageStarted(view: WebView, url: String?, favicon: android.graphics.Bitmap?) {
                pageTrusted = ownOrigin(url)
            }

            override fun doUpdateVisitedHistory(view: WebView, url: String?, isReload: Boolean) {
                pageTrusted = ownOrigin(url)
            }

            override fun onPageFinished(view: WebView, url: String?) {
                pageTrusted = ownOrigin(url)
                CookieManager.getInstance().flush()
            }
        }

        if (savedInstanceState != null) {
            active = savedInstanceState.getString("active", "")
            web.restoreState(savedInstanceState)
        } else {
            pickAndLoad(force = true)
        }
        watchNetwork()
        updater.handleIntent(intent)
        updater.checkIfDue(manual = false)
        Presence.register(this)  // keeps the alert alive and reports the current state
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        updater.handleIntent(intent)
    }

    override fun onResume() {
        super.onResume()
        web.onResume()
        updater.onResume()
        if (System.currentTimeMillis() - lastPick > 60_000) pickAndLoad(force = false)
        thread { StatusIcon.refresh(applicationContext) }
    }

    override fun onPause() {
        web.onPause()
        CookieManager.getInstance().flush()
        super.onPause()
    }

    override fun onSaveInstanceState(outState: Bundle) {
        super.onSaveInstanceState(outState)
        outState.putString("active", active)
        web.saveState(outState)
    }

    @Deprecated("Deprecated in Java")
    override fun onBackPressed() {
        if (errorBox.visibility != View.VISIBLE && web.canGoBack()) web.goBack()
        else @Suppress("DEPRECATION") super.onBackPressed()
    }

    // --- server addresses -----------------------------------------------------------------
    // Two optional addresses: one for the home network (e.g. http://192.168.1.10:8000) and a public one
    // (domain or public IP). At home the home address is used, elsewhere the public one, so routers
    // without NAT loopback / DNS doctoring are no problem.
    fun publicUrl(): String = prefs.getString(KEY_SERVER, "") ?: ""
    fun localUrl(): String = prefs.getString(KEY_LOCAL, "") ?: ""
    fun server(): String = active.ifEmpty { localUrl().ifEmpty { publicUrl() } }

    private fun reachable(base: String): Boolean = try {
        val c = URL("$base/api/auth/status").openConnection() as HttpURLConnection
        c.connectTimeout = 1500
        c.readTimeout = 2000
        c.instanceFollowRedirects = false
        val code = c.responseCode
        c.disconnect()
        code in 200..499
    } catch (_: Exception) {
        false
    }

    private fun pickAndLoad(force: Boolean) {
        val local = localUrl()
        val pub = publicUrl()
        if (local.isEmpty() && pub.isEmpty()) {
            askServer(first = true)
            return
        }
        lastPick = System.currentTimeMillis()
        thread {
            val chosen = if (local.isNotEmpty() && (pub.isEmpty() || reachable(local))) local else pub
            runOnUiThread {
                if (force || chosen != active) {
                    active = chosen
                    errorBox.visibility = View.GONE
                    web.clearHistory()
                    web.loadUrl(chosen)
                }
            }
        }
    }

    /** Re-check which address to use when the phone switches networks (home Wi-Fi <-> mobile data). */
    private fun watchNetwork() {
        if (localUrl().isEmpty() || publicUrl().isEmpty() || netCallback != null) return
        val cm = getSystemService(ConnectivityManager::class.java) ?: return
        val cb = object : ConnectivityManager.NetworkCallback() {
            override fun onAvailable(network: Network) {
                runOnUiThread { if (System.currentTimeMillis() - lastPick > 5000) pickAndLoad(force = false) }
                // new network (e.g. home Wi-Fi): report at once, the home address tells the backend we are home
                thread { try { Presence.beat(applicationContext) } catch (_: Exception) {} }
            }
        }
        try {
            cm.registerDefaultNetworkCallback(cb)
            netCallback = cb
        } catch (_: Exception) {
        }
    }

    override fun onDestroy() {
        netCallback?.let { cb -> try { getSystemService(ConnectivityManager::class.java)?.unregisterNetworkCallback(cb) } catch (_: Exception) {} }
        super.onDestroy()
    }

    /** Same scheme, host and port as the configured home or public address of the backend. */
    private fun ownOrigin(url: String?): Boolean {
        if (url.isNullOrEmpty()) return false
        fun origin(u: Uri): String {
            val port = if (u.port != -1) u.port else if (u.scheme == "https") 443 else 80
            return "${u.scheme}://${u.host?.lowercase()}:$port"
        }
        val o = origin(Uri.parse(url))
        return listOf(localUrl(), publicUrl()).filter { it.isNotEmpty() }.any { origin(Uri.parse(it)) == o }
    }

    private fun allowed(url: Uri): Boolean {
        if (url.scheme != "https" && url.scheme != "http") return false
        val host = url.host ?: return false
        val own = setOf(Uri.parse(localUrl()).host, Uri.parse(publicUrl()).host)
        return host in own || host.endsWith(".cloudflareaccess.com")
    }

    private fun normalize(raw: String, defaultScheme: String): String? {
        var url = raw.trim().trimEnd('/')
        if (url.isEmpty()) return ""
        if (!url.startsWith("http://") && !url.startsWith("https://")) url = "$defaultScheme://$url"
        return if (Uri.parse(url).host.isNullOrEmpty()) null else url
    }

    fun askServer(first: Boolean) {
        fun field(label: String, value: String, hint: String, box: LinearLayout): EditText {
            val t = TextView(this)
            t.text = label
            t.setPadding(0, dp(12), 0, 0)
            val e = EditText(this)
            e.inputType = InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_VARIATION_URI
            e.setText(value)
            e.hint = hint
            e.setSelection(e.text.length)
            box.addView(t)
            box.addView(e)
            return e
        }
        val box = LinearLayout(this)
        box.orientation = LinearLayout.VERTICAL
        box.setPadding(dp(20), 0, dp(20), 0)
        val local = field("V domácí síti (IP adresa, nepovinné)", localUrl(), "např. 192.168.1.10:8000", box)
        val pub = field("Veřejná adresa (doména nebo veřejná IP, nepovinné)", publicUrl(), "např. https://example.com", box)
        val dlg = AlertDialog.Builder(this)
            .setTitle("Adresa serveru")
            .setMessage("Doma se použije adresa v domácí síti, jinde veřejná. Stačí vyplnit jednu.")
            .setView(box)
            .setPositiveButton("Uložit", null)
            .setCancelable(!first)
        if (!first) dlg.setNegativeButton("Zrušit", null)
        val d = dlg.create()
        d.setOnShowListener {
            d.getButton(AlertDialog.BUTTON_POSITIVE).setOnClickListener {
                val l = normalize(local.text.toString(), "http")
                val p = normalize(pub.text.toString(), "https")
                if (l == null) { local.error = "Neplatná adresa"; return@setOnClickListener }
                if (p == null) { pub.error = "Neplatná adresa"; return@setOnClickListener }
                if (l.isEmpty() && p.isEmpty()) { pub.error = "Vyplň aspoň jednu adresu"; return@setOnClickListener }
                prefs.edit().putString(KEY_LOCAL, l).putString(KEY_SERVER, p).apply()
                d.dismiss()
                active = ""
                watchNetwork()
                pickAndLoad(force = true)
            }
        }
        d.show()
    }

    // --- location permission for presence ---------------------------------------------------
    private fun askLocation() {
        when (Presence.permission(this)) {
            "none" -> AlertDialog.Builder(this)
                .setTitle("Poloha telefonu")
                .setMessage("Aby backend poznal, že nikdo není doma, potřebuje aplikace polohu. Posílá jen „doma / pryč“, žádné souřadnice.")
                .setPositiveButton("Pokračovat") { _, _ ->
                    requestPermissions(arrayOf(Manifest.permission.ACCESS_FINE_LOCATION, Manifest.permission.ACCESS_COARSE_LOCATION), REQ_LOCATION)
                }
                .setNegativeButton("Zrušit", null)
                .show()
            "foreground" -> AlertDialog.Builder(this)
                .setTitle("Poloha i na pozadí")
                .setMessage("Odchod a příchod se pozná i se zavřenou aplikací jen s povolením polohy „Povolit vždy“. V dalším okně ho vyber.")
                .setPositiveButton("Pokračovat") { _, _ ->
                    if (Build.VERSION.SDK_INT >= 29) requestPermissions(arrayOf(Manifest.permission.ACCESS_BACKGROUND_LOCATION), REQ_BACKGROUND)
                }
                .setNegativeButton("Teď ne") { _, _ -> Presence.register(this); refreshPresence() }
                .show()
            else -> {
                Presence.register(this)
                refreshPresence()
            }
        }
    }

    override fun onRequestPermissionsResult(requestCode: Int, permissions: Array<String>, grantResults: IntArray) {
        super.onRequestPermissionsResult(requestCode, permissions, grantResults)
        val granted = grantResults.isNotEmpty() && grantResults.any { it == PackageManager.PERMISSION_GRANTED }
        when (requestCode) {
            REQ_LOCATION -> if (granted) askLocation() else toast("Bez polohy se nepřítomnost nepozná")
            REQ_BACKGROUND -> {
                Presence.register(this)
                refreshPresence()
            }
        }
    }

    private fun refreshPresence() {
        web.postDelayed({ web.evaluateJavascript("window.loadPres&&loadPres()", null) }, 1500)
    }

    // --- error screen ---------------------------------------------------------------------
    private fun buildErrorBox(): LinearLayout {
        val box = LinearLayout(this)
        box.orientation = LinearLayout.VERTICAL
        box.gravity = Gravity.CENTER
        box.setPadding(dp(32), dp(32), dp(32), dp(32))
        box.setBackgroundColor(getColor(R.color.page_bg))
        box.visibility = View.GONE
        box.isClickable = true
        val title = TextView(this)
        title.text = "Server je nedostupný"
        title.textSize = 20f
        title.gravity = Gravity.CENTER
        errorText = TextView(this)
        errorText.gravity = Gravity.CENTER
        errorText.setPadding(0, dp(8), 0, dp(20))
        val retry = Button(this)
        retry.text = "Zkusit znovu"
        retry.setOnClickListener {
            box.visibility = View.GONE
            pickAndLoad(force = true)
        }
        val change = Button(this)
        change.text = "Adresa serveru"
        change.setOnClickListener { askServer(first = false) }
        box.addView(title)
        box.addView(errorText)
        box.addView(retry)
        box.addView(change)
        return box
    }

    private fun showError(text: String) {
        errorText.text = "${server()}\n$text"
        errorBox.visibility = View.VISIBLE
    }

    // --- system bars ----------------------------------------------------------------------
    @Suppress("DEPRECATION")
    private fun edgeToEdge(root: View) {
        val night = (resources.configuration.uiMode and Configuration.UI_MODE_NIGHT_MASK) == Configuration.UI_MODE_NIGHT_YES
        window.statusBarColor = Color.TRANSPARENT
        window.navigationBarColor = Color.TRANSPARENT
        if (Build.VERSION.SDK_INT >= 30) {
            window.setDecorFitsSystemWindows(false)
            val light = if (night) 0 else WindowInsetsController.APPEARANCE_LIGHT_STATUS_BARS or WindowInsetsController.APPEARANCE_LIGHT_NAVIGATION_BARS
            window.insetsController?.setSystemBarsAppearance(
                light,
                WindowInsetsController.APPEARANCE_LIGHT_STATUS_BARS or WindowInsetsController.APPEARANCE_LIGHT_NAVIGATION_BARS
            )
        } else {
            var flags = View.SYSTEM_UI_FLAG_LAYOUT_STABLE or View.SYSTEM_UI_FLAG_LAYOUT_FULLSCREEN or View.SYSTEM_UI_FLAG_LAYOUT_HIDE_NAVIGATION
            if (!night) flags = flags or View.SYSTEM_UI_FLAG_LIGHT_STATUS_BAR or View.SYSTEM_UI_FLAG_LIGHT_NAVIGATION_BAR
            window.decorView.systemUiVisibility = flags
        }
        root.setOnApplyWindowInsetsListener { v, insets ->
            if (Build.VERSION.SDK_INT >= 30) {
                val b = insets.getInsets(WindowInsets.Type.systemBars() or WindowInsets.Type.ime() or WindowInsets.Type.displayCutout())
                v.setPadding(b.left, b.top, b.right, b.bottom)
                WindowInsets.CONSUMED
            } else {
                v.setPadding(insets.systemWindowInsetLeft, insets.systemWindowInsetTop, insets.systemWindowInsetRight, insets.systemWindowInsetBottom)
                insets.consumeSystemWindowInsets()
            }
        }
    }

    fun dp(v: Int): Int = (v * resources.displayMetrics.density).toInt()

    fun toast(text: String) = Toast.makeText(this, text, Toast.LENGTH_LONG).show()

    /** Exposed to the web UI as window.HCApp (Settings → Aplikace pro Android) – only while the page is the backend's. */
    inner class Bridge {
        private fun ok(): Boolean = pageTrusted

        @JavascriptInterface
        fun version(): String = if (ok()) updater.currentVersion() else ""

        @JavascriptInterface
        fun server(): String = if (ok()) this@MainActivity.server() else ""

        @JavascriptInterface
        fun checkUpdate() {
            if (ok()) runOnUiThread { updater.checkIfDue(manual = true) }
        }

        @JavascriptInterface
        fun serverSettings() {
            if (ok()) runOnUiThread { askServer(first = false) }
        }

        @JavascriptInterface
        fun deviceName(): String = if (!ok()) "" else listOf(Build.MANUFACTURER, Build.MODEL).filterNotNull().joinToString(" ")
            .split(" ").distinct().joinToString(" ").replaceFirstChar { it.uppercase() }

        @JavascriptInterface
        fun presenceStatus(): String = if (ok()) Presence.status(this@MainActivity) else "{}"

        /** Home-screen shortcut showing home / away ({"supported", "pinned"}). */
        @JavascriptInterface
        fun statusIcon(): String = if (!ok()) "{}" else org.json.JSONObject()
            .put("supported", StatusIcon.supported(this@MainActivity))
            .put("pinned", StatusIcon.pinned(this@MainActivity)).toString()

        @JavascriptInterface
        fun pinStatusIcon(): Boolean = ok() && StatusIcon.pin(this@MainActivity)

        @JavascriptInterface
        fun presenceSetup(json: String) {
            if (!ok()) return
            runOnUiThread {
                Presence.setup(this@MainActivity, json)
                askLocation()
            }
        }

        @JavascriptInterface
        fun presenceDisable() {
            if (ok()) runOnUiThread { Presence.disable(this@MainActivity) }
        }

        /** Check this phone's position now (result appears in presenceStatus().fix after a few seconds). */
        @JavascriptInterface
        fun presenceCheck() {
            if (ok()) runOnUiThread { Presence.checkNow(this@MainActivity) }
        }

        /** Share this phone's position with administrators (shown on the house map). */
        @JavascriptInterface
        fun presenceShare(on: Boolean) {
            if (ok()) Presence.setShare(this@MainActivity, on)
        }
    }

    companion object {
        const val PREFS = "housecontrol"
        const val KEY_SERVER = "server"      // public address (kept from 0.1.x installs)
        const val KEY_LOCAL = "serverLocal"  // home-network address
        private const val REQ_LOCATION = 10
        private const val REQ_BACKGROUND = 11
    }
}
