package eu.housecontrol.app

import android.app.AlertDialog
import android.app.PendingIntent
import android.content.Intent
import android.content.pm.PackageInstaller
import android.net.Uri
import android.os.Build
import android.provider.Settings
import org.json.JSONObject
import java.io.File
import java.net.HttpURLConnection
import java.net.URL
import java.security.MessageDigest
import kotlin.concurrent.thread

/**
 * Self-update from GitHub: CI publishes android/manifest.json (version, versionCode, url, size, sha256)
 * after every release. The app checks it whenever it is opened or resumed (at most once a minute, or on demand from the web UI),
 * offers the update, downloads the APK, verifies SHA-256 and installs it with PackageInstaller.
 * The APK is signed with the same key, so it installs over the current version. On Android 12+ updates
 * after the first one usually install without a confirmation, because the app is then their installer.
 */
class Updater(private val act: WebActivity) {
    private val prefs = act.getSharedPreferences(WebActivity.PREFS, android.content.Context.MODE_PRIVATE)
    private var checking = false
    private var waitingForPermission: JSONObject? = null
    private var progress: AlertDialog? = null

    init {
        if (act !is CarActivity) current = this  // the latest activity's updater receives the install result
    }

    @Suppress("DEPRECATION")
    private fun info() = act.packageManager.getPackageInfo(act.packageName, 0)

    fun currentVersion(): String = info().versionName ?: "?"

    @Suppress("DEPRECATION")
    fun currentCode(): Long = if (Build.VERSION.SDK_INT >= 28) info().longVersionCode else info().versionCode.toLong()

    fun checkIfDue(manual: Boolean) {
        if (act is CarActivity) {  // the installer cannot be confirmed on the screen of a car
            if (manual) act.toast(Lang.text(act, R.string.update_on_phone))
            return
        }
        if (checking) return
        val now = System.currentTimeMillis()
        if (!manual && now - prefs.getLong(KEY_LAST_CHECK, 0) < CHECK_INTERVAL) return
        checking = true
        thread {
            try {
                val m = JSONObject(manifestText())
                prefs.edit().putLong(KEY_LAST_CHECK, now).apply()
                act.runOnUiThread {
                    checking = false
                    if (m.getLong("versionCode") > currentCode()) offer(m)
                    else if (manual) act.toast(Lang.text(act, R.string.up_to_date, currentVersion()))
                }
            } catch (e: Exception) {
                act.runOnUiThread {
                    checking = false
                    if (manual) act.toast(Lang.text(act, R.string.check_failed, e.message ?: ""))
                }
            }
        }
    }

    fun onResume() {
        val m = waitingForPermission
        if (m != null && act.packageManager.canRequestPackageInstalls()) {
            waitingForPermission = null
            download(m)
        } else {
            checkIfDue(manual = false)
        }
    }

    private fun offer(m: JSONObject) {
        if (act.isFinishing || act.isDestroyed) return
        AlertDialog.Builder(act)
            .setTitle(Lang.text(act, R.string.new_version, m.getString("version")))
            .setMessage(Lang.text(act, R.string.new_version_text, currentVersion()))
            .setPositiveButton(Lang.text(act, R.string.update)) { _, _ -> start(m) }
            .setNegativeButton(Lang.text(act, R.string.later), null)
            .show()
    }

    private fun start(m: JSONObject) {
        if (act.packageManager.canRequestPackageInstalls()) {
            download(m)
            return
        }
        AlertDialog.Builder(act)
            .setTitle(Lang.text(act, R.string.allow_install))
            .setMessage(Lang.text(act, R.string.allow_install_text))
            .setPositiveButton(Lang.text(act, R.string.open_settings)) { _, _ ->
                waitingForPermission = m
                try {
                    act.startActivity(Intent(Settings.ACTION_MANAGE_UNKNOWN_APP_SOURCES, Uri.parse("package:" + act.packageName)))
                } catch (_: Exception) {  // some TVs have only the list of all apps
                    try {
                        act.startActivity(Intent(Settings.ACTION_MANAGE_UNKNOWN_APP_SOURCES))
                    } catch (_: Exception) {
                        act.toast(Lang.text(act, R.string.allow_install_tv))
                    }
                }
            }
            .setNegativeButton(Lang.text(act, R.string.cancel), null)
            .show()
    }

    private fun download(m: JSONObject) {
        val version = m.getString("version")
        val dlg = AlertDialog.Builder(act).setTitle(Lang.text(act, R.string.updating_to, version)).setMessage(Lang.text(act, R.string.downloading)).setCancelable(false).create()
        dlg.show()
        progress = dlg
        thread {
            try {
                val file = File(act.cacheDir, "update.apk")
                val size = m.optLong("size", -1)
                val digest = MessageDigest.getInstance("SHA-256")
                val conn = URL(m.getString("url")).openConnection() as HttpURLConnection
                conn.connectTimeout = 15000
                conn.readTimeout = 30000
                if (conn.responseCode != 200) throw Exception("HTTP ${conn.responseCode}")
                var done = 0L
                var lastPct = -1
                conn.inputStream.use { input ->
                    file.outputStream().use { out ->
                        val buf = ByteArray(64 * 1024)
                        while (true) {
                            val n = input.read(buf)
                            if (n < 0) break
                            out.write(buf, 0, n)
                            digest.update(buf, 0, n)
                            done += n
                            val pct = if (size > 0) (done * 100 / size).toInt() else -1
                            if (pct != lastPct) {
                                lastPct = pct
                                act.runOnUiThread { dlg.setMessage(if (pct >= 0) "Stahuji… $pct %" else "Stahuji… ${done / 1024} kB") }
                            }
                        }
                    }
                }
                val sha = digest.digest().joinToString("") { "%02x".format(it) }
                if (size > 0 && done != size) throw Exception(Lang.text(act, R.string.wrong_size))
                if (m.has("sha256") && !sha.equals(m.getString("sha256"), ignoreCase = true)) throw Exception(Lang.text(act, R.string.wrong_sum))
                act.runOnUiThread { dlg.setMessage("Instaluji…") }
                install(file)
            } catch (e: Exception) {
                act.runOnUiThread {
                    dlg.dismiss()
                    act.toast(Lang.text(act, R.string.update_failed, e.message ?: ""))
                }
            }
        }
    }

    private fun install(file: File) {
        val installer = act.packageManager.packageInstaller
        val params = PackageInstaller.SessionParams(PackageInstaller.SessionParams.MODE_FULL_INSTALL)
        params.setAppPackageName(act.packageName)
        if (Build.VERSION.SDK_INT >= 31) params.setRequireUserAction(PackageInstaller.SessionParams.USER_ACTION_NOT_REQUIRED)
        val id = installer.createSession(params)
        installer.openSession(id).use { session ->
            session.openWrite("housecontrol.apk", 0, file.length()).use { out ->
                file.inputStream().use { it.copyTo(out) }
                session.fsync(out)
            }
            // explicit, non-exported receiver: no other app can fake an install result (and an intent to start)
            val intent = Intent(act, InstallReceiver::class.java).setAction(ACTION_INSTALL_STATUS).setPackage(act.packageName)
            var flags = PendingIntent.FLAG_UPDATE_CURRENT
            if (Build.VERSION.SDK_INT >= 31) flags = flags or PendingIntent.FLAG_MUTABLE  // the installer adds its extras
            val pending = PendingIntent.getBroadcast(act, id, intent, flags)
            session.commit(pending.intentSender)
        }
    }

    /** Result of the PackageInstaller session, delivered by [InstallReceiver] (in-app only). */
    fun handleIntent(intent: Intent?) {
        if (intent?.action != ACTION_INSTALL_STATUS || intent.component?.className != InstallReceiver::class.java.name) return
        when (val status = intent.getIntExtra(PackageInstaller.EXTRA_STATUS, PackageInstaller.STATUS_FAILURE)) {
            PackageInstaller.STATUS_PENDING_USER_ACTION -> {
                val confirm: Intent? = if (Build.VERSION.SDK_INT >= 33) {
                    intent.getParcelableExtra(Intent.EXTRA_INTENT, Intent::class.java)
                } else {
                    @Suppress("DEPRECATION")
                    intent.getParcelableExtra(Intent.EXTRA_INTENT)
                }
                // the intent comes from the system installer (InstallReceiver is not exported)
                if (confirm != null) act.startActivity(confirm)
            }
            PackageInstaller.STATUS_SUCCESS -> {
                progress?.dismiss()
            }
            else -> {
                progress?.dismiss()
                val text = intent.getStringExtra(PackageInstaller.EXTRA_STATUS_MESSAGE) ?: Lang.text(act, R.string.code, status)
                act.toast(Lang.text(act, R.string.install_failed, text))
            }
        }
    }

    /** GitHub contents API first (fresh), the raw CDN (cached ~5 min) as a fallback, e.g. when the API rate limit is hit. */
    private fun manifestText(): String = try {
        httpText(API_MANIFEST_URL, "application/vnd.github.raw+json")
    } catch (_: Exception) {
        httpText("$MANIFEST_URL?t=${System.currentTimeMillis()}")
    }

    private fun httpText(url: String, accept: String? = null): String {
        val conn = URL(url).openConnection() as HttpURLConnection
        conn.connectTimeout = 10000
        conn.readTimeout = 15000
        conn.setRequestProperty("Cache-Control", "no-cache")
        if (accept != null) conn.setRequestProperty("Accept", accept)
        if (conn.responseCode != 200) throw Exception("HTTP ${conn.responseCode}")
        return conn.inputStream.bufferedReader().use { it.readText() }
    }

    companion object {
        // N13: weak, so a closed or recreated activity (and its WebView) is not kept in memory
        @Volatile private var ref: java.lang.ref.WeakReference<Updater>? = null
        var current: Updater?
            get() = ref?.get()?.takeUnless { it.act.isFinishing || it.act.isDestroyed }
            set(v) { ref = v?.let { java.lang.ref.WeakReference(it) } }
        const val MANIFEST_URL = "https://raw.githubusercontent.com/tlkounev/housecontrol/main/android/manifest.json"
        const val API_MANIFEST_URL = "https://api.github.com/repos/tlkounev/housecontrol/contents/android/manifest.json?ref=main"
        const val ACTION_INSTALL_STATUS = "eu.housecontrol.app.INSTALL_STATUS"
        private const val KEY_LAST_CHECK = "lastUpdateCheck"
        // checked every time the app is opened or comes back to the foreground (at most once a minute)
        private const val CHECK_INTERVAL = 60 * 1000L
    }
}

/** Receives the PackageInstaller result; not exported, so only the system installer (via our PendingIntent) reaches it. */
class InstallReceiver : android.content.BroadcastReceiver() {
    override fun onReceive(ctx: android.content.Context, intent: Intent) {
        val u = Updater.current
        if (u != null) {
            u.handleIntent(intent)
        } else if (intent.getIntExtra(PackageInstaller.EXTRA_STATUS, PackageInstaller.STATUS_FAILURE) == PackageInstaller.STATUS_PENDING_USER_ACTION) {
            // app was closed meanwhile: open it, the update check runs again on start
            ctx.startActivity(Intent(ctx, WebActivity::class.java).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK))
        }
    }
}
