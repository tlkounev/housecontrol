package eu.housecontrol.app

import android.content.Context
import android.webkit.CookieManager
import org.json.JSONObject
import java.net.HttpURLConnection
import java.net.URL
import java.security.SecureRandom
import javax.crypto.Mac
import javax.crypto.spec.SecretKeySpec

/**
 * Addresses of the backend. The user enters one (usually the public one); the address in the home network comes from
 * the backend itself (web UI -> HCApp.setLan) together with a key. Private addresses repeat in every network, so
 * before the app uses that address – and sends its login there – the backend must prove it knows the key.
 */
object ServerAddr {
    private const val KEY_AUTO = "lanAuto"
    private const val KEY_AUTO_KEY = "lanAutoKey"
    private const val KEY_LAST = "lastActive"
    private const val SESSION = "hc_session"

    private fun prefs(ctx: Context) = ctx.getSharedPreferences(WebActivity.PREFS, Context.MODE_PRIVATE)

    fun manual(ctx: Context): String = prefs(ctx).getString(WebActivity.KEY_LOCAL, "") ?: ""
    fun auto(ctx: Context): String = prefs(ctx).getString(KEY_AUTO, "") ?: ""
    fun local(ctx: Context): String = manual(ctx).ifEmpty { auto(ctx) }
    fun publicUrl(ctx: Context): String = prefs(ctx).getString(WebActivity.KEY_SERVER, "") ?: ""

    /** From the backend's page: {"url", "key"}. Returns true when something changed. */
    fun setLan(ctx: Context, json: String): Boolean {
        val o = JSONObject(json)
        val url = if (o.isNull("url")) "" else o.optString("url")
        val key = o.optString("key")
        if (key.length < 32 || !Regex("http://[0-9.]{7,15}(:[0-9]{1,5})?").matches(url)) return false
        val p = prefs(ctx)
        if (p.getString(KEY_AUTO, "") == url && p.getString(KEY_AUTO_KEY, "") == key) return false
        p.edit().putString(KEY_AUTO, url).putString(KEY_AUTO_KEY, key).apply()
        return true
    }

    /** May the app send its login to this address now? Only the address learned from the backend needs the proof.
     *  Blocking, off the main thread. */
    fun trusted(ctx: Context, base: String): Boolean {
        if (base != auto(ctx) || base == manual(ctx) || base == publicUrl(ctx)) return true
        val key = prefs(ctx).getString(KEY_AUTO_KEY, "") ?: ""
        if (key.isEmpty()) return false
        return try {
            val n = ByteArray(16).also { SecureRandom().nextBytes(it) }.joinToString("") { "%02x".format(it) }
            val c = URL("$base/api/lan/proof?n=$n").openConnection() as HttpURLConnection
            c.connectTimeout = 2000
            c.readTimeout = 2500
            c.instanceFollowRedirects = false
            val got = if (c.responseCode == 200) JSONObject(c.inputStream.bufferedReader().use { it.readText() }).optString("proof") else ""
            c.disconnect()
            val mac = Mac.getInstance("HmacSHA256")
            mac.init(SecretKeySpec(key.toByteArray(), "HmacSHA256"))
            mac.doFinal("lan:$n".toByteArray()).joinToString("") { "%02x".format(it) } == got
        } catch (_: Exception) {
            false
        }
    }

    /** Both addresses are the same backend, but cookies belong to an address: take the login along. */
    fun carryLogin(ctx: Context, to: String) {
        val p = prefs(ctx)
        val from = p.getString(KEY_LAST, "") ?: ""
        p.edit().putString(KEY_LAST, to).apply()
        if (from.isEmpty() || from == to || (from != local(ctx) && from != publicUrl(ctx))) return
        val cm = CookieManager.getInstance()
        val v = cm.getCookie(from)?.split(";")?.map { it.trim() }?.firstOrNull { it.startsWith("$SESSION=") }?.substringAfter("=") ?: return
        if (v.isEmpty()) return
        cm.setCookie(to, "$SESSION=$v; Path=/; Max-Age=7776000; HttpOnly; SameSite=Lax" + if (to.startsWith("https://")) "; Secure" else "")
        cm.flush()
    }
}
