package eu.housecontrol.app

import android.Manifest
import android.annotation.SuppressLint
import android.app.Activity
import android.app.AlertDialog
import android.app.DownloadManager
import android.app.UiModeManager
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
import android.os.Environment
import android.provider.Settings
import android.text.InputType
import android.view.Gravity
import android.view.View
import android.view.WindowInsets
import android.view.WindowInsetsController
import android.webkit.CookieManager
import android.webkit.URLUtil
import android.webkit.JavascriptInterface
import android.webkit.ValueCallback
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
open class WebActivity : Activity() {
    private lateinit var prefs: SharedPreferences
    private lateinit var web: WebView
    private var tv = false                // Google TV: a remote with arrows instead of touch, no presence
    private val car get() = this is CarActivity
    private lateinit var errorBox: LinearLayout
    private lateinit var errorText: TextView
    private lateinit var retryButton: Button
    lateinit var updater: Updater
        private set
    private var active = ""       // address loaded now (home network or public)
    private var lastPick = 0L
    private var fileCallback: ValueCallback<Array<Uri>>? = null
    private var serverDlg: AlertDialog? = null  // address form or invitation on screen
    private var netCallback: ConnectivityManager.NetworkCallback? = null
    @Volatile private var pageTrusted = false  // the main frame shows the backend (not e.g. the Cloudflare Access login)

    @SuppressLint("SetJavaScriptEnabled")
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        prefs = getSharedPreferences(PREFS, MODE_PRIVATE)
        updater = Updater(this)
        tv = getSystemService(UiModeManager::class.java)?.currentModeType == Configuration.UI_MODE_TYPE_TELEVISION
        AppIcon.dropOldShortcut(this)

        val root = FrameLayout(this)
        web = WebView(this)
        root.addView(web, FrameLayout.LayoutParams(-1, -1))
        errorBox = buildErrorBox()
        root.addView(errorBox, FrameLayout.LayoutParams(-1, -1))
        setContentView(root)
        edgeToEdge(root)

        web.settings.javaScriptEnabled = true
        web.settings.domStorageEnabled = true
        web.settings.userAgentString = web.settings.userAgentString + " HousecontrolApp/" + updater.currentVersion() + if (tv) " TV" else if (car) " CAR" else ""
        CookieManager.getInstance().setAcceptCookie(true)
        web.addJavascriptInterface(if (tv || car) Bridge() else PhoneBridge(), "HCApp")
        web.webChromeClient = object : WebChromeClient() { // enables alert/confirm/prompt of the web UI
            // <input type="file">: a plugin uploaded by the administrator
            override fun onShowFileChooser(view: WebView, callback: ValueCallback<Array<Uri>>, params: FileChooserParams): Boolean {
                fileCallback?.onReceiveValue(null)
                fileCallback = callback
                try {
                    // any type: phones do not know .js as one, the backend checks the content
                    startActivityForResult(Intent(Intent.ACTION_GET_CONTENT).addCategory(Intent.CATEGORY_OPENABLE).setType("*/*"), REQ_FILE)
                } catch (_: Exception) {
                    fileCallback = null
                    toast("V telefonu není aplikace pro výběr souboru")
                    return false
                }
                return true
            }
        }
        // a file from the backend (its backup) goes to Downloads
        web.setDownloadListener { url, agent, disposition, mime, _ -> download(url, agent, disposition, mime) }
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
                    ServerAddr.carryLogin(this@WebActivity, active)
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
        } else if (!handleInvite(intent)) {
            pickAndLoad(force = true)
        }
        if (tv) web.requestFocus()
        watchNetwork()
        updater.handleIntent(intent)
        updater.checkIfDue(manual = false)
        Presence.register(this)  // keeps the alert alive and reports the current state
        Notify.start(this)
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        updater.handleIntent(intent)
        handleInvite(intent)
    }

    override fun onResume() {
        super.onResume()
        web.onResume()
        updater.onResume()
        refreshNotify()  // the user may be back from the system settings
        if (serverDlg == null && System.currentTimeMillis() - lastPick > 60_000) pickAndLoad(force = false)
    }

    override fun onStart() {
        super.onStart()
        AppIcon.shown++
    }

    override fun onStop() {
        super.onStop()
        AppIcon.shown--
        val app = applicationContext
        thread { AppIcon.refresh(app) }  // the icon changes only while the app is not on screen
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
        if (tv && errorBox.visibility != View.VISIBLE) {
            // Back on the remote closes a window or returns to the tiles; on the tiles (or a page that is not ours) it leaves the app
            web.evaluateJavascript("!!(window.tvBack&&tvBack())") { handled ->
                if (handled == "true") return@evaluateJavascript
                if (!pageTrusted && web.canGoBack()) web.goBack() else finish()
            }
            return
        }
        if (errorBox.visibility != View.VISIBLE && web.canGoBack()) web.goBack()
        else @Suppress("DEPRECATION") super.onBackPressed()
    }

    // --- server addresses -----------------------------------------------------------------
    // The public address and the one in the home network, both learned from the backend (ServerAddr). At home the home address is used, elsewhere the public one, so routers
    // without NAT loopback / DNS doctoring are no problem.
    fun publicUrl(): String = ServerAddr.publicUrl(this)
    fun localUrl(): String = ServerAddr.local(this)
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
            val chosen = if (local.isNotEmpty() && (pub.isEmpty() || (reachable(local) && ServerAddr.trusted(this, local)))) local else pub
            runOnUiThread {
                if (force || chosen != active) {
                    active = chosen
                    ServerAddr.carryLogin(this, chosen)
                    errorBox.visibility = View.GONE
                    if (tv) web.requestFocus()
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

    private fun showServerDialog(d: AlertDialog) {
        serverDlg?.dismiss()
        serverDlg = d
        d.setOnDismissListener { if (serverDlg === d) serverDlg = null }
        d.show()
    }

    /** Invitation opened from the backend's page. Any web page could send such a link, so the user always confirms it. */
    private fun handleInvite(from: Intent?): Boolean {
        val i = from ?: return false
        val data = i.data ?: return false
        if (i.action != Intent.ACTION_VIEW || data.scheme != "housecontrol" || data.host != "server") return false
        if ((i.flags and Intent.FLAG_ACTIVITY_LAUNCHED_FROM_HISTORY) != 0) return false
        val url = ServerAddr.clean(data.getQueryParameter("u") ?: "")
        if (url == null) {
            toast("Neplatná pozvánka")
            return false
        }
        val current = publicUrl().ifEmpty { if (localUrl().isEmpty()) "" else "jinému serveru" }
        if (url == publicUrl() || url == localUrl()) return false  // already set
        val text = if (current.isEmpty()) "Připojit aplikaci k serveru $url?"
        else "Aplikace je připojená k ${current.removePrefix("https://")}. Přepojit ji na $url? Bude potřeba nové přihlášení a znovu zapnout hlášení polohy."
        showServerDialog(
            AlertDialog.Builder(this)
                .setTitle("Pozvánka")
                .setMessage(text)
                .setCancelable(false)
                .setPositiveButton("Připojit") { _, _ -> useServer(url) }
                .setNegativeButton("Zrušit") { _, _ -> if (active.isEmpty()) web.post { pickAndLoad(force = true) } }
                .create()
        )
        return true
    }

    private fun useServer(url: String) {
        ServerAddr.switchTo(this, url)
        active = ""
        watchNetwork()
        pickAndLoad(force = true)
    }

    /** Typing the address in is only the fallback for somebody without an invitation. */
    fun askServer(first: Boolean) {
        val box = LinearLayout(this)
        box.orientation = LinearLayout.VERTICAL
        box.setPadding(dp(20), 0, dp(20), 0)
        val old = publicUrl()  // never offers the address in the home network
        val e = EditText(this)
        e.inputType = InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_VARIATION_URI
        e.setText(old)
        e.hint = "např. dum.example.com"
        e.setSelection(e.text.length)
        box.addView(e)
        val dlg = AlertDialog.Builder(this)
            .setTitle("Adresa serveru")
            .setMessage(
                if (tv) "Zadej adresu, na které Housecontrol otevíráš v telefonu nebo v prohlížeči."
                else if (first) "Máš pozvánku? Otevři ji v telefonu a klepni na „Otevřít v aplikaci“, adresa se vyplní sama. Jinak ji zadej tady."
                else "Adresu nastavuje administrátor a aplikace si ji bere sama. Měň ji jen pro připojení k jinému serveru."
            )
            .setView(box)
            .setPositiveButton("Uložit", null)
            .setCancelable(!first)
        if (!first) dlg.setNegativeButton("Zrušit", null)
        val d = dlg.create()
        d.setOnShowListener {
            d.getButton(AlertDialog.BUTTON_POSITIVE).setOnClickListener {
                val url = ServerAddr.clean(e.text.toString())
                if (url == null) {
                    e.error = "Neplatná adresa"
                    return@setOnClickListener
                }
                d.dismiss()
                if (url == old) pickAndLoad(force = true) else useServer(url)
            }
        }
        showServerDialog(d)
    }

    private fun download(url: String, agent: String?, disposition: String?, mime: String?) {
        if (!pageTrusted || !allowed(Uri.parse(url))) return
        try {
            val name = Regex("filename=\"([A-Za-z0-9._-]{1,100})\"").find(disposition ?: "")?.groupValues?.get(1)
                ?: URLUtil.guessFileName(url, disposition, mime)
            val r = DownloadManager.Request(Uri.parse(url))
                .addRequestHeader("Cookie", CookieManager.getInstance().getCookie(url) ?: "")
                .addRequestHeader("User-Agent", agent ?: "")
                .setMimeType("application/octet-stream")
                .setTitle(name)
                .setNotificationVisibility(DownloadManager.Request.VISIBILITY_VISIBLE_NOTIFY_COMPLETED)
            // before Android 10 the shared folder needs a permission, the app's own one does not
            if (Build.VERSION.SDK_INT >= 29) r.setDestinationInExternalPublicDir(Environment.DIRECTORY_DOWNLOADS, name)
            else r.setDestinationInExternalFilesDir(this, Environment.DIRECTORY_DOWNLOADS, name)
            getSystemService(DownloadManager::class.java).enqueue(r)
            toast("Ukládám do Stažených souborů: $name")
        } catch (_: Exception) {
            toast("Soubor se nepodařilo stáhnout")
        }
    }

    // --- location permission for presence ---------------------------------------------------
    private fun askLocation() {
        when (Presence.permission(this)) {
            "none" -> AlertDialog.Builder(this)
                .setTitle("Poloha telefonu")
                .setMessage("Aby backend poznal, že nikdo není doma, potřebuje aplikace polohu. Posílá „doma / pryč“ a při zapnutém sdílení i polohu, kterou vidí administrátor. Sdílení jde kdykoli vypnout v Nastavení.")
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

    @Deprecated("Deprecated in Java")
    override fun onActivityResult(requestCode: Int, resultCode: Int, data: Intent?) {
        @Suppress("DEPRECATION")
        super.onActivityResult(requestCode, resultCode, data)
        if (requestCode != REQ_FILE) return
        val uri = if (resultCode == RESULT_OK) data?.data else null
        fileCallback?.onReceiveValue(if (uri != null) arrayOf(uri) else null)
        fileCallback = null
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
            REQ_NOTIFY -> refreshNotify()
        }
    }

    // --- permission for notifications --------------------------------------------------------
    /** The system asks at most twice, then only its settings help. */
    private fun askNotify(settings: Boolean) {
        if (Notify.allowed(this)) return refreshNotify()
        val asked = prefs.getBoolean("notifyAsked", false)
        if (Build.VERSION.SDK_INT >= 33 && (!asked || shouldShowRequestPermissionRationale(Manifest.permission.POST_NOTIFICATIONS))) {
            prefs.edit().putBoolean("notifyAsked", true).apply()
            requestPermissions(arrayOf(Manifest.permission.POST_NOTIFICATIONS), REQ_NOTIFY)
        } else if (settings) try {
            startActivity(Intent(Settings.ACTION_APP_NOTIFICATION_SETTINGS).putExtra(Settings.EXTRA_APP_PACKAGE, packageName))
        } catch (_: Exception) {
        }
    }

    private fun refreshNotify() {
        if (pageTrusted) web.evaluateJavascript("window.ntChanged&&ntChanged()", null)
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
        retryButton = retry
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
        // only the domain: the address in the home network is nothing for the user
        errorText.text = listOf(publicUrl().removePrefix("https://").removePrefix("http://"), text).filter { it.isNotEmpty() }.joinToString("\n")
        errorBox.visibility = View.VISIBLE
        if (tv) retryButton.requestFocus()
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
    open inner class Bridge {
        protected fun ok(): Boolean = pageTrusted

        @JavascriptInterface
        fun version(): String = if (ok()) updater.currentVersion() else ""

        @JavascriptInterface
        fun server(): String = if (ok()) this@WebActivity.server() else ""

        @JavascriptInterface
        fun checkUpdate() {
            if (ok()) runOnUiThread { updater.checkIfDue(manual = true) }
        }

        @JavascriptInterface
        fun serverSettings() {
            if (ok()) runOnUiThread { askServer(first = false) }
        }

        /** The backend's address in the home network and the key to recognize it ({"url", "key"} from /api/lan). */
        @JavascriptInterface
        fun setLan(json: String) {
            if (!ok()) return
            try {
                if (!ServerAddr.setLan(applicationContext, json)) return
            } catch (_: Exception) {
                return
            }
            runOnUiThread {
                watchNetwork()
                pickAndLoad(force = false)
            }
            thread { try { Presence.beat(applicationContext) } catch (_: Exception) {} }
        }

        /** Look of the web UI chosen on this device. The page's own storage is separate for the home and the public address.
         *  null = the page is not trusted (yet), "" = not set. */
        @JavascriptInterface
        fun pref(key: String): String? = if (ok() && key in UI_PREFS) prefs.getString("ui.$key", "") else null

        @JavascriptInterface
        fun setPref(key: String, value: String) {
            if (ok() && key in UI_PREFS) prefs.edit().putString("ui.$key", value.take(40)).apply()
        }
    }

    /** What only a phone has: presence and sharing. The web UI offers it when these functions exist. */
    inner class PhoneBridge : Bridge() {
        @JavascriptInterface
        fun deviceName(): String = if (!ok()) "" else listOf(Build.MANUFACTURER, Build.MODEL).filterNotNull().joinToString(" ")
            .split(" ").distinct().joinToString(" ").replaceFirstChar { it.uppercase() }

        @JavascriptInterface
        fun presenceStatus(): String = if (ok()) Presence.status(this@WebActivity) else "{}"

        @JavascriptInterface
        fun presenceSetup(json: String) {
            if (!ok()) return
            runOnUiThread {
                Presence.setup(this@WebActivity, json)
                askLocation()
            }
        }

        @JavascriptInterface
        fun presenceDisable() {
            if (ok()) runOnUiThread { Presence.disable(this@WebActivity) }
        }

        /** Check this phone's position now (result appears in presenceStatus().fix after a few seconds). */
        @JavascriptInterface
        fun presenceCheck() {
            if (ok()) runOnUiThread { Presence.checkNow(this@WebActivity) }
        }

        /** This version can save a file the page offers. */
        @JavascriptInterface
        fun canDownload(): Boolean = ok()

        @JavascriptInterface
        fun notifyStatus(): String = if (ok()) Notify.status(this@WebActivity) else "{}"

        @JavascriptInterface
        fun notifySetup(json: String) {
            if (!ok()) return
            runOnUiThread {
                Notify.setup(this@WebActivity, json)
                askNotify(settings = false)
            }
        }

        @JavascriptInterface
        fun notifyDisable() {
            if (ok()) Notify.disable(applicationContext)
        }

        @JavascriptInterface
        fun notifyAllow() {
            if (ok()) runOnUiThread { askNotify(settings = true) }
        }

        /** Pick up what is waiting now. */
        @JavascriptInterface
        fun notifyCheck() {
            if (ok()) thread { Notify.pull(applicationContext) }
        }

        /** The system share sheet (invitation for another user). */
        @JavascriptInterface
        fun share(text: String) {
            if (!ok()) return
            runOnUiThread {
                try {
                    startActivity(Intent.createChooser(Intent(Intent.ACTION_SEND).setType("text/plain").putExtra(Intent.EXTRA_TEXT, text.take(1000)), null))
                } catch (_: Exception) {
                }
            }
        }

        /** Share this phone's position with administrators (shown on the house map). */
        @JavascriptInterface
        fun presenceShare(on: Boolean) {
            if (ok()) Presence.setShare(this@WebActivity, on)
        }
    }

    companion object {
        private val UI_PREFS = setOf("hcCols", "hcWIcons", "hcFcSrc")
        const val PREFS = "housecontrol"
        const val KEY_SERVER = "server"      // public address (kept from 0.1.x installs)
        const val KEY_LOCAL = "serverLocal"  // home-network address
        private const val REQ_LOCATION = 10
        private const val REQ_BACKGROUND = 11
        private const val REQ_FILE = 12
        private const val REQ_NOTIFY = 13
    }
}
