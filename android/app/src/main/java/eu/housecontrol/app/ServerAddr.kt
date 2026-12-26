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
 * Addresses of the backend. The first one comes from the administrator's invitation (or is typed in as a fallback); the
 * public address and the one in the home network then come from the backend itself (web UI -> HCApp.setLan), the latter
 * together with a key. Private addresses repeat in every network, so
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

    /**
     * From the backend's page: {"url", "key", "public"}. The administrator's public address replaces the one in the
     * phone, the login moves along. Returns true when something changed.
     */
    fun setLan(ctx: Context, json: String): Boolean {
        val o = JSONObject(json)
        val url = if (o.isNull("url")) "" else o.optString("url")
        val key = o.optString("key")
        val pub = if (o.isNull("public")) "" else o.optString("public")
        val p = prefs(ctx)
        val last = p.getString(KEY_LAST, "") ?: ""
        val e = p.edit()
        var changed = false
        if (key.length >= 32 && Regex("http://[0-9.]{7,15}(:[0-9]{1,5})?").matches(url)) {
            if (p.getString(KEY_AUTO, "") != url || p.getString(KEY_AUTO_KEY, "") != key) {
                e.putString(KEY_AUTO, url).putString(KEY_AUTO_KEY, key)
                changed = true
            }
            if (manual(ctx).isNotEmpty()) {  // typed in by hand in older versions, no longer needed
                e.remove(WebActivity.KEY_LOCAL)
                copySession(last, url)
                changed = true
            }
        }
        if (Regex("https://[a-z0-9.-]{4,253}(:[0-9]{1,5})?").matches(pub) && pub != publicUrl(ctx)) {
            e.putString(WebActivity.KEY_SERVER, pub)
            copySession(last, pub)
            Presence.forgetOrigin(ctx)
            changed = true
        }
        if (changed) e.apply()
        return changed
    }

    /** Address from an invitation or typed in: https anywhere, http only for a private IPv4 address. Null = not usable. */
    fun clean(raw: String): String? {
        val t = raw.trim()
        if (t.isEmpty()) return null
        val privateIp = Regex("(10\\.|192\\.168\\.|172\\.(1[6-9]|2[0-9]|3[01])\\.)[0-9.]+(:[0-9]{1,5})?/?")
        val u = android.net.Uri.parse(if (t.contains("://")) t else (if (privateIp.matches(t)) "http://" else "https://") + t)
        val host = u.host?.lowercase() ?: return null
        val scheme = u.scheme?.lowercase()
        if (host.isEmpty() || !u.userInfo.isNullOrEmpty()) return null
        if (scheme != "https" && !(scheme == "http" && privateIp.matches(host))) return null
        return "$scheme://$host" + if (u.port > 0) ":${u.port}" else ""
    }

    /** Another backend: nothing of the previous one (home address, login, this phone's presence token) may go there. */
    fun switchTo(ctx: Context, url: String) {
        prefs(ctx).edit().putString(WebActivity.KEY_SERVER, url)
            .remove(WebActivity.KEY_LOCAL).remove(KEY_AUTO).remove(KEY_AUTO_KEY).remove(KEY_LAST).apply()
        if (Presence.configured(ctx)) Presence.disable(ctx)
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
        copySession(from, to)
    }

    /** Cookies for a call to one of the two addresses; the login is taken from the address the app used last, it is the newest one. */
    fun cookies(ctx: Context, base: String): String? {
        val cm = CookieManager.getInstance()
        fun of(url: String) = cm.getCookie(url)?.split(";")?.map { it.trim() }?.filter { it.isNotEmpty() } ?: emptyList()
        val last = prefs(ctx).getString(KEY_LAST, "") ?: ""
        val own = of(base)
        val login = (if (last.isNotEmpty() && (last == local(ctx) || last == publicUrl(ctx))) of(last) else emptyList())
            .firstOrNull { it.startsWith("$SESSION=") } ?: own.firstOrNull { it.startsWith("$SESSION=") }
        return (own.filterNot { it.startsWith("$SESSION=") } + listOfNotNull(login)).joinToString("; ").ifEmpty { null }
    }

    private fun copySession(from: String, to: String) {
        if (from.isEmpty() || from == to) return
        val cm = CookieManager.getInstance()
        val v = cm.getCookie(from)?.split(";")?.map { it.trim() }?.firstOrNull { it.startsWith("$SESSION=") }?.substringAfter("=") ?: return
        if (v.isEmpty()) return
        cm.setCookie(to, "$SESSION=$v; Path=/; Max-Age=7776000; HttpOnly; SameSite=Lax" + if (to.startsWith("https://")) "; Secure" else "")
        cm.flush()
    }
}
