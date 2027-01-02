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
import android.graphics.drawable.GradientDrawable
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.os.Environment
import android.os.SystemClock
import android.provider.Settings
import android.text.InputType
import android.view.Gravity
import android.view.View
import android.view.ViewGroup
import android.view.WindowInsets
import android.view.WindowInsetsController
import android.view.WindowManager
import android.view.autofill.AutofillManager
import android.webkit.CookieManager
import android.webkit.URLUtil
import android.webkit.JavascriptInterface
import android.webkit.RenderProcessGoneDetail
import android.webkit.ValueCallback
import android.webkit.WebChromeClient
import android.webkit.WebResourceError
import android.webkit.WebResourceRequest
import android.webkit.WebResourceResponse
import android.webkit.WebView
import android.webkit.WebViewClient
import android.widget.Button
import android.widget.EditText
import android.widget.FrameLayout
import android.widget.LinearLayout
import android.widget.TextView
import android.widget.Toast
import org.json.JSONArray
import org.json.JSONObject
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
    private var pageReady = false                // it has loaded
    private var openKey: String? = null          // a tile to open then
    @Volatile private var demo = false           // the invented house from the assets is shown, see android/demo
    private var fresh = false                    // another address is being opened: nothing to go back to once it is there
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
        web.importantForAutofill = View.IMPORTANT_FOR_AUTOFILL_YES
        root.addView(web, FrameLayout.LayoutParams(-1, -1))
        errorBox = buildErrorBox()
        root.addView(errorBox, FrameLayout.LayoutParams(-1, -1))
        setContentView(root)
        edgeToEdge(root)
        barsBehind = root
        prefs.getString(barsKey(), null)?.split(",")?.let { if (it.size == 2) paintBars(it[0], it[1]) }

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
                    val pictures = params.acceptTypes?.singleOrNull() == "image/*"
                    startActivityForResult(
                        Intent(Intent.ACTION_GET_CONTENT).addCategory(Intent.CATEGORY_OPENABLE).setType(if (pictures) "image/*" else "*/*")
                            .putExtra(Intent.EXTRA_ALLOW_MULTIPLE, params.mode == FileChooserParams.MODE_OPEN_MULTIPLE), REQ_FILE
                    )
                } catch (_: Exception) {
                    fileCallback = null
                    toast(t(R.string.no_file_app))
                    return false
                }
                return true
            }
        }
        // a file from the backend (its backup) goes to Downloads
        web.setDownloadListener { url, agent, disposition, mime, _ -> download(url, agent, disposition, mime) }
        web.webViewClient = object : WebViewClient() {
            override fun shouldInterceptRequest(view: WebView, request: WebResourceRequest): WebResourceResponse? =
                if (request.url.host == DEMO_HOST) demoFile(request.url)
                else if (pageTrusted && request.url.path.orEmpty().startsWith(PHOTOS) && ownOrigin(request.url.toString()))
                    DevicePhotos.open(applicationContext, request.url.lastPathSegment?.toIntOrNull() ?: -1)
                else null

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
                    showError(error.description?.toString() ?: t(R.string.connection_error))
                }
            }

            // Android closed the process that draws the page (it happens when the memory runs out, mostly on a TV). Without this
            // it would close the whole app with it.
            override fun onRenderProcessGone(view: WebView, detail: RenderProcessGoneDetail): Boolean {
                android.util.Log.w("WebActivity", "page process gone, crashed: ${detail.didCrash()}")
                if (view !== web || isDestroyed) return true
                val now = SystemClock.elapsedRealtime()
                heldBack = lastGone != 0L && now - lastGone < 20_000  // again so soon: the user decides about the next try
                lastGone = now
                recreate()
                return true
            }

            override fun onPageStarted(view: WebView, url: String?, favicon: android.graphics.Bitmap?) {
                pageReady = false
                pageTrusted = ownOrigin(url)
            }

            override fun doUpdateVisitedHistory(view: WebView, url: String?, isReload: Boolean) {
                pageTrusted = ownOrigin(url)
            }

            override fun onPageFinished(view: WebView, url: String?) {
                pageTrusted = ownOrigin(url)
                pageReady = true
                // clearHistory() keeps the page that is shown, so it has to wait for the new one: back would end on an empty page
                if (fresh && active.isNotEmpty() && url.orEmpty().startsWith(active.trimEnd('/'))) {
                    fresh = false
                    web.clearHistory()
                }
                openTile()
                CookieManager.getInstance().flush()
            }
        }

        if (savedInstanceState == null) wantsOpen(intent)
        if (savedInstanceState != null) {
            active = savedInstanceState.getString("active", "")
            demo = active == DEMO
            if (heldBack) {
                demo = false
                active = ""
                lastPick = System.currentTimeMillis()
                showError(t(R.string.connection_error))
            } else if (web.restoreState(savedInstanceState) == null) {  // nothing was kept, see onRenderProcessGone
                if (demo) startDemo() else pickAndLoad(force = true)
            }
            heldBack = false
        } else if (!handleInvite(intent)) {
            pickAndLoad(force = true)
        }
        if (tv) web.requestFocus()
        watchNetwork()
        updater.handleIntent(intent)
        updater.checkIfDue(manual = false)
        Presence.register(this)  // keeps the alert alive and reports the current state
        Notify.start(this)
        if (!tv && !car) Widgets.start(this)
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        updater.handleIntent(intent)
        if (!handleInvite(intent) && wantsOpen(intent)) openTile()
    }

    /** A tap on a widget: the window of its tile opens as soon as the page is there. */
    private fun wantsOpen(from: Intent?): Boolean {
        val key = from?.getStringExtra(EXTRA_OPEN) ?: return false
        if ((from.flags and Intent.FLAG_ACTIVITY_LAUNCHED_FROM_HISTORY) != 0 || !Regex("[a-z]{2,10}(:[\\w.:-]{1,80})?").matches(key)) return false
        openKey = key
        return true
    }

    private fun openTile() {
        val key = openKey ?: return
        if (!pageTrusted || !pageReady) return
        openKey = null
        web.evaluateJavascript("window.hcOpen&&hcOpen('$key')", null)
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
        CookieManager.getInstance().flush()
        if (!tv && !car) Widgets.later(app)
    }

    override fun onPause() {
        voice.stop()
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
                if (demo) endDemo() else if (!pageTrusted && web.canGoBack()) web.goBack() else finish()
            }
            return
        }
        if (errorBox.visibility != View.VISIBLE && web.canGoBack()) web.goBack()
        else if (demo) endDemo()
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
        if (demo && !force) return
        demo = false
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
                if (isDestroyed) return@runOnUiThread
                if (force || chosen != active) {
                    active = chosen
                    ServerAddr.carryLogin(this, chosen)
                    errorBox.visibility = View.GONE
                    if (tv) web.requestFocus()
                    fresh = true
                    web.loadUrl(chosen)
                }
            }
        }
    }

    // --- demo -----------------------------------------------------------------------------
    // The web UI with an invented house, made by android/demo/make.py into the assets. It has its own origin, which does not exist
    // on the internet, so it never meets the login or the settings of a real backend.
    private val hasDemo by lazy { try { assets.list("demo")?.contains("demo.js") == true } catch (_: Exception) { false } }

    private fun startDemo() {
        if (!hasDemo) return
        serverDlg?.dismiss()
        demo = true
        fresh = true
        active = DEMO
        errorBox.visibility = View.GONE
        if (tv) web.requestFocus()
        web.loadUrl(DEMO)
    }

    private fun endDemo() {
        CookieManager.getInstance().setCookie(DEMO, "hc_lang=; Max-Age=0; Path=/")
        active = ""
        // the demo stays on the screen until the real page comes, finding the backend may take seconds
        if (localUrl().isEmpty() && publicUrl().isEmpty()) web.loadUrl("about:blank")
        prefs.getString(barsKey(), null)?.split(",")?.let { if (it.size == 2) paintBars(it[0], it[1]) }
        pickAndLoad(force = true)
    }

    /** Off the main thread. */
    private fun demoFile(url: Uri): WebResourceResponse {
        val path = url.path.orEmpty().trimStart('/')
        fun open(name: String) = try { assets.open("demo/$name") } catch (_: Exception) { null }
        val data = if (path.isNotEmpty()) (if (".." in path) null else open(path)) else {
            val chosen = CookieManager.getInstance().getCookie(DEMO)?.split(";")?.map { it.trim() }?.firstOrNull { it.startsWith("hc_lang=") }
            listOf(chosen?.removePrefix("hc_lang=").orEmpty(), Lang.code(this).take(2).let { if (it == "in") "id" else it }, "en")
                .filter { Regex("[a-z]{2}").matches(it) }.firstNotNullOfOrNull { open("$it.html") }
        }
        val type = when (path.substringAfterLast('.', "html")) {
            "jpg" -> "image/jpeg"; "html" -> "text/html"; "js" -> "text/javascript"; "css" -> "text/css"; "svg" -> "image/svg+xml"; "png" -> "image/png"
            else -> "application/octet-stream"
        }
        return WebResourceResponse(type, "utf-8", if (data != null) 200 else 404, if (data != null) "OK" else "Not Found",
            mapOf("Cache-Control" to "no-store"), data ?: java.io.ByteArrayInputStream(ByteArray(0)))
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
        serverDlg?.dismiss()
        // a page that is not destroyed stays in the memory and goes on asking the backend
        (web.parent as? ViewGroup)?.removeView(web)
        web.destroy()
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
        if (demo) return host == DEMO_HOST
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
            toast(t(R.string.bad_invitation))
            return false
        }
        val current = publicUrl().ifEmpty { if (localUrl().isEmpty()) "" else t(R.string.another_server) }
        if (url == publicUrl() || url == localUrl()) return false  // already set
        val text = if (current.isEmpty()) t(R.string.connect_question, url)
        else t(R.string.reconnect_question, current.removePrefix("https://"), url)
        showServerDialog(
            AlertDialog.Builder(this)
                .setTitle(t(R.string.invitation))
                .setMessage(text)
                .setCancelable(false)
                .setPositiveButton(t(R.string.connect)) { _, _ -> useServer(url) }
                .setNegativeButton(t(R.string.cancel)) { _, _ -> if (active.isEmpty()) web.post { pickAndLoad(force = true) } }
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
        e.hint = t(R.string.address_hint)
        e.setSelection(e.text.length)
        box.addView(e)
        val dlg = AlertDialog.Builder(this)
            .setTitle(t(R.string.server_address))
            .setMessage(
                if (tv) t(R.string.address_tv)
                else if (first) t(R.string.address_first)
                else t(R.string.address_change)
            )
            .setView(box)
            .setPositiveButton(t(R.string.save), null)
            .setCancelable(!first)
        if (!first) dlg.setNegativeButton(t(R.string.cancel), null)
        if (hasDemo) dlg.setNeutralButton(t(R.string.demo)) { _, _ -> startDemo() }
        val d = dlg.create()
        d.setOnShowListener {
            d.getButton(AlertDialog.BUTTON_POSITIVE).setOnClickListener {
                val url = ServerAddr.clean(e.text.toString())
                if (url == null) {
                    e.error = t(R.string.bad_address)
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
            toast(t(R.string.saving_to_downloads, name))
        } catch (_: Exception) {
            toast(t(R.string.download_failed))
        }
    }

    // --- location permission for presence ---------------------------------------------------
    private fun askLocation() {
        when (Presence.permission(this)) {
            "none" -> AlertDialog.Builder(this)
                .setTitle(t(R.string.phone_location))
                .setMessage(t(R.string.phone_location_text))
                .setPositiveButton(t(R.string.go_on)) { _, _ ->
                    requestPermissions(arrayOf(Manifest.permission.ACCESS_FINE_LOCATION, Manifest.permission.ACCESS_COARSE_LOCATION), REQ_LOCATION)
                }
                .setNegativeButton(t(R.string.cancel), null)
                .show()
            "foreground" -> AlertDialog.Builder(this)
                .setTitle(t(R.string.background_location))
                .setMessage(t(R.string.background_location_text))
                .setPositiveButton(t(R.string.go_on)) { _, _ ->
                    if (Build.VERSION.SDK_INT >= 29) requestPermissions(arrayOf(Manifest.permission.ACCESS_BACKGROUND_LOCATION), REQ_BACKGROUND)
                }
                .setNegativeButton(t(R.string.not_now)) { _, _ -> Presence.register(this); refreshPresence() }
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
        if (requestCode == REQ_PHOTOS) {
            data?.data?.takeIf { resultCode == RESULT_OK }?.let { DevicePhotos.picked(this, it) { photosChanged() } }
            return
        }
        if (requestCode != REQ_FILE) return
        val many = data?.clipData?.let { c -> List(c.itemCount) { c.getItemAt(it).uri }.filterNotNull() }.orEmpty()
        val uris = if (resultCode != RESULT_OK) emptyList() else many.ifEmpty { listOfNotNull(data?.data) }
        fileCallback?.onReceiveValue(uris.toTypedArray().takeIf { it.isNotEmpty() })
        fileCallback = null
    }

    override fun onRequestPermissionsResult(requestCode: Int, permissions: Array<String>, grantResults: IntArray) {
        super.onRequestPermissionsResult(requestCode, permissions, grantResults)
        val granted = grantResults.isNotEmpty() && grantResults.any { it == PackageManager.PERMISSION_GRANTED }
        when (requestCode) {
            REQ_LOCATION -> if (granted) askLocation() else toast(t(R.string.no_location))
            REQ_BACKGROUND -> {
                Presence.register(this)
                refreshPresence()
            }
            REQ_NOTIFY -> refreshNotify()
            REQ_VOICE -> if (granted) voice.start(voiceLang) else voiceSays("fail", "'perm'")
        }
    }

    // --- voice ------------------------------------------------------------------------------------
    private val voice by lazy {
        Voice(this, { voiceSays("part", JSONObject.quote(it)) }, { voiceSays("heard", JSONArray(it).toString()) }, { voiceSays("fail", "'$it'") })
    }
    private var voiceLang = ""          // waits for the permission

    private fun voiceSays(what: String, arg: String) {
        if (!isDestroyed && (pageTrusted || demo)) web.evaluateJavascript("window.hcVoice&&hcVoice.$what($arg)", null)
    }

    /** The system asks at most twice, then only its settings help and the page says so. */
    private fun listen(lang: String) {
        if (checkSelfPermission(Manifest.permission.RECORD_AUDIO) == PackageManager.PERMISSION_GRANTED) return voice.start(lang)
        voiceLang = lang
        requestPermissions(arrayOf(Manifest.permission.RECORD_AUDIO), REQ_VOICE)
    }

    // --- a finger or a face, see Bio ----------------------------------------------------------------
    private val bio by lazy {
        Bio(this) { key, value ->
            if (!isDestroyed && (pageTrusted || demo)) web.evaluateJavascript("window.hcBio&&hcBio(${JSONObject().put(key, value)})", null)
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

    /** The folder with photos for the screensaver has been looked through. */
    private fun photosChanged() {
        runOnUiThread { if (!isDestroyed && pageTrusted) web.evaluateJavascript("window.svPhotos&&svPhotos()", null) }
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
        title.text = t(R.string.server_unavailable)
        title.textSize = 20f
        title.gravity = Gravity.CENTER
        errorText = TextView(this)
        errorText.gravity = Gravity.CENTER
        errorText.setPadding(0, dp(8), 0, dp(20))
        val retry = Button(this)
        retryButton = retry
        retry.text = t(R.string.try_again)
        retry.setOnClickListener {
            box.visibility = View.GONE
            pickAndLoad(force = true)
        }
        val change = Button(this)
        change.text = t(R.string.server_address)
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
    private var barsBehind: View? = null
    private var wholeScreen = false      // the screensaver: without the bars of the system

    @Suppress("DEPRECATION")
    private fun wholeScreen(on: Boolean) {
        if (wholeScreen == on) return
        wholeScreen = on
        if (Build.VERSION.SDK_INT >= 28) window.attributes = window.attributes.apply {
            layoutInDisplayCutoutMode = if (on) WindowManager.LayoutParams.LAYOUT_IN_DISPLAY_CUTOUT_MODE_SHORT_EDGES
            else WindowManager.LayoutParams.LAYOUT_IN_DISPLAY_CUTOUT_MODE_DEFAULT
        }
        if (Build.VERSION.SDK_INT >= 30) window.insetsController?.let {
            if (on) {
                it.systemBarsBehavior = WindowInsetsController.BEHAVIOR_SHOW_TRANSIENT_BARS_BY_SWIPE
                it.hide(WindowInsets.Type.systemBars())
            } else it.show(WindowInsets.Type.systemBars())
        } else {
            val flags = View.SYSTEM_UI_FLAG_FULLSCREEN or View.SYSTEM_UI_FLAG_HIDE_NAVIGATION or View.SYSTEM_UI_FLAG_IMMERSIVE_STICKY
            window.decorView.systemUiVisibility = window.decorView.systemUiVisibility.let { if (on) it or flags else it and flags.inv() }
        }
        if (on) paintBars("#000000", "#000000")
        else prefs.getString(barsKey(), null)?.split(",")?.let { if (it.size == 2) paintBars(it[0], it[1]) }
        barsBehind?.requestApplyInsets()
    }

    private fun isNight() = (resources.configuration.uiMode and Configuration.UI_MODE_NIGHT_MASK) == Configuration.UI_MODE_NIGHT_YES

    private fun barsKey() = if (isNight()) "bars.night" else "bars.day"

    /** The look chosen in the web UI continues behind the bars of the system, from its top colour to the bottom one. */
    private fun paintBars(top: String, bottom: String) {
        try {
            barsBehind?.background = GradientDrawable(GradientDrawable.Orientation.TOP_BOTTOM, intArrayOf(Color.parseColor(top), Color.parseColor(bottom)))
        } catch (_: IllegalArgumentException) {
        }
    }

    @Suppress("DEPRECATION")
    private fun edgeToEdge(root: View) {
        val night = isNight()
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
            if (wholeScreen) {
                v.setPadding(0, 0, 0, 0)
                if (Build.VERSION.SDK_INT >= 30) WindowInsets.CONSUMED else insets.consumeSystemWindowInsets()
            } else if (Build.VERSION.SDK_INT >= 30) {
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

    private fun t(id: Int, vararg args: Any): String = Lang.text(this, id, *args)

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
        fun setBars(top: String, bottom: String) {
            if ((ok() || demo) && COLOR.matches(top) && COLOR.matches(bottom)) runOnUiThread {
                if (!demo) prefs.edit().putString(barsKey(), "$top,$bottom").apply()
                if (!wholeScreen) paintBars(top, bottom)
            }
        }

        /** The screen does not go off while the app is on it. */
        @JavascriptInterface
        fun keepOn(on: Boolean) {
            if (ok() || demo) runOnUiThread {
                if (on) window.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
                else window.clearFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
            }
        }

        /** The screensaver of the page has started or ended. */
        @JavascriptInterface
        fun saver(on: Boolean) {
            if (ok() || demo) runOnUiThread { wholeScreen(on) }
        }

        /** Photos from a folder on this device: see [DevicePhotos]; the page gets them as [PHOTOS] + number. */
        @JavascriptInterface
        fun photoCount(): Int = if (ok()) DevicePhotos.count(this@WebActivity) { photosChanged() } else -2

        @JavascriptInterface
        fun photoPick() {
            if (!ok()) return
            runOnUiThread {
                try {
                    @Suppress("DEPRECATION")
                    startActivityForResult(Intent(Intent.ACTION_OPEN_DOCUMENT_TREE), REQ_PHOTOS)
                } catch (_: Exception) {
                    toast(t(R.string.no_file_app))
                }
            }
        }

        /** From the sign-in page of a backend. */
        @JavascriptInterface
        fun demo() {
            if (ok()) runOnUiThread { startDemo() }
        }

        @JavascriptInterface
        fun demoEnd() {
            if (demo) runOnUiThread { if (demo) endDemo() }
        }

        @JavascriptInterface
        fun pref(key: String): String? = if (ok() && key in UI_PREFS) prefs.getString("ui.$key", "") else null

        @JavascriptInterface
        fun setPref(key: String, value: String) {
            if (ok() && key in UI_PREFS) prefs.edit().putString("ui.$key", value.take(4000)).apply()
        }
    }

    /** What only a phone has: presence and sharing. The web UI offers it when these functions exist. */
    inner class PhoneBridge : Bridge() {
        @JavascriptInterface
        fun deviceName(): String = if (!ok()) "" else listOf(Build.MANUFACTURER, Build.MODEL).filterNotNull().joinToString(" ")
            .split(" ").distinct().joinToString(" ").replaceFirstChar { it.uppercase() }

        /** Can this phone turn speech into text? */
        @JavascriptInterface
        fun voice(): Boolean = (ok() || demo) && Voice.possible(this@WebActivity)

        @JavascriptInterface
        fun listen(lang: String) {
            if ((ok() || demo) && lang in VOICE_LANGS) runOnUiThread { if (!isDestroyed) this@WebActivity.listen(lang) }
        }

        @JavascriptInterface
        fun listenStop() {
            runOnUiThread { voice.enough() }
        }

        /** "" = nothing here recognises its owner, "none" = not set up in the phone yet, "ok" */
        @JavascriptInterface
        fun bioState(): String = if (ok() || demo) bio.state() else ""

        /** Ids of the keys this phone has, separated by commas. */
        @JavascriptInterface
        fun bioKeys(): String = if (ok() || demo) bio.keys().joinToString(",") else ""

        /** A new key; hcBio({pub}) or hcBio({error}) */
        @JavascriptInterface
        fun bioMake(id: String) {
            if ((ok() || demo) && BIO_ID.matches(id)) runOnUiThread { bio.make(id) }
        }

        /** Asks for a finger or a face and signs; hcBio({sig}) or hcBio({error: "stop" | "changed" | "failed"}) */
        @JavascriptInterface
        fun bioSign(id: String, challenge: String, title: String) {
            if ((ok() || demo) && BIO_ID.matches(id)) runOnUiThread { if (!isDestroyed) bio.sign(id, challenge, title.take(60)) }
        }

        @JavascriptInterface
        fun bioDrop(id: String) {
            if ((ok() || demo) && BIO_ID.matches(id)) bio.drop(id)
        }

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

        /** The language chosen in the web UI also applies to the windows of the app and its notification channels. */
        @JavascriptInterface
        fun setLang(code: String) {
            if (ok()) Lang.set(applicationContext, code)
        }

        /** The login went well: the password manager of the phone (Google, Bitwarden …) may offer to save what was typed. */
        @JavascriptInterface
        fun saveLogin() {
            if (ok()) runOnUiThread { try { getSystemService(AutofillManager::class.java)?.commit() } catch (_: Exception) {} }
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
        private var lastGone = 0L        // when the process of the page ended last, see onRenderProcessGone
        private var heldBack = false     // it ended twice in a row, the page is not loaded by itself
        private val COLOR = Regex("#[0-9a-fA-F]{6}")
        private val UI_PREFS = setOf("hcCols", "hcWIcons", "hcFcSrc", "hcSaver")
        private const val DEMO_HOST = "demo.housecontrol.invalid"
        private const val DEMO = "https://$DEMO_HOST/"
        const val EXTRA_OPEN = "open"       // key of a tile, from a widget
        const val PREFS = "housecontrol"
        const val KEY_SERVER = "server"      // public address (kept from 0.1.x installs)
        const val KEY_LOCAL = "serverLocal"  // home-network address
        private const val REQ_LOCATION = 10
        private const val REQ_BACKGROUND = 11
        private const val REQ_FILE = 12
        private const val REQ_NOTIFY = 13
        private const val REQ_PHOTOS = 14
        private const val REQ_VOICE = 15
        private val VOICE_LANGS = setOf("cs-CZ", "en-US")
        private val BIO_ID = Regex("[a-z0-9]{8,64}")
        private const val PHOTOS = "/__hc/photo/"
    }
}
