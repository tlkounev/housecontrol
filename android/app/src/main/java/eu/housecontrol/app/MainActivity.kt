package eu.housecontrol.app

import android.annotation.SuppressLint
import android.app.Activity
import android.app.AlertDialog
import android.content.Intent
import android.content.SharedPreferences
import android.content.res.Configuration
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
                if (request.isForMainFrame) showError(error.description?.toString() ?: "chyba připojení")
            }

            override fun onPageFinished(view: WebView, url: String?) {
                CookieManager.getInstance().flush()
            }
        }

        if (savedInstanceState != null) {
            web.restoreState(savedInstanceState)
        } else if (server().isEmpty()) {
            askServer(first = true)
        } else {
            web.loadUrl(server())
        }
        updater.handleIntent(intent)
        updater.checkIfDue(manual = false)
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        updater.handleIntent(intent)
    }

    override fun onResume() {
        super.onResume()
        web.onResume()
        updater.onResume()
    }

    override fun onPause() {
        web.onPause()
        CookieManager.getInstance().flush()
        super.onPause()
    }

    override fun onSaveInstanceState(outState: Bundle) {
        super.onSaveInstanceState(outState)
        web.saveState(outState)
    }

    @Deprecated("Deprecated in Java")
    override fun onBackPressed() {
        if (errorBox.visibility != View.VISIBLE && web.canGoBack()) web.goBack()
        else @Suppress("DEPRECATION") super.onBackPressed()
    }

    // --- server address -----------------------------------------------------------------
    fun server(): String = prefs.getString(KEY_SERVER, "") ?: ""

    private fun allowed(url: Uri): Boolean {
        if (url.scheme != "https" && url.scheme != "http") return false
        val host = url.host ?: return false
        val own = Uri.parse(server()).host
        return host == own || host.endsWith(".cloudflareaccess.com")
    }

    fun askServer(first: Boolean) {
        val input = EditText(this)
        input.inputType = InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_VARIATION_URI
        input.setText(server().ifEmpty { DEFAULT_SERVER })
        input.setSelection(input.text.length)
        val pad = dp(20)
        val box = FrameLayout(this)
        box.setPadding(pad, dp(8), pad, 0)
        box.addView(input)
        val dlg = AlertDialog.Builder(this)
            .setTitle("Adresa serveru")
            .setMessage("Adresa backendu housecontrol, např. $DEFAULT_SERVER nebo http://10.0.0.205:8100")
            .setView(box)
            .setPositiveButton("Uložit", null)
            .setCancelable(!first)
        if (!first) dlg.setNegativeButton("Zrušit", null)
        val d = dlg.create()
        d.setOnShowListener {
            d.getButton(AlertDialog.BUTTON_POSITIVE).setOnClickListener {
                var url = input.text.toString().trim().trimEnd('/')
                if (!url.startsWith("http://") && !url.startsWith("https://")) url = "https://$url"
                if (Uri.parse(url).host.isNullOrEmpty()) {
                    input.error = "Neplatná adresa"
                    return@setOnClickListener
                }
                prefs.edit().putString(KEY_SERVER, url).apply()
                d.dismiss()
                errorBox.visibility = View.GONE
                web.clearHistory()
                web.loadUrl(url)
            }
        }
        d.show()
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
            web.reload()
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

    /** Exposed to the web UI as window.HCApp (Settings → Aplikace pro Android). */
    inner class Bridge {
        @JavascriptInterface
        fun version(): String = updater.currentVersion()

        @JavascriptInterface
        fun server(): String = this@MainActivity.server()

        @JavascriptInterface
        fun checkUpdate() = runOnUiThread { updater.checkIfDue(manual = true) }

        @JavascriptInterface
        fun serverSettings() = runOnUiThread { askServer(first = false) }
    }

    companion object {
        const val PREFS = "housecontrol"
        const val KEY_SERVER = "server"
        const val DEFAULT_SERVER = "https://housecontrol.eu"
    }
}
