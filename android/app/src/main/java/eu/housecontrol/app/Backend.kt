package eu.housecontrol.app

import android.content.Context
import org.json.JSONObject
import java.net.HttpURLConnection
import java.net.URL

/** Calls to the backend with the login of the app, home address first. Blocking, off the main thread. */
object Backend {
    /** The message is for the user. */
    class Failure(message: String) : Exception(message)

    @Volatile
    private var good: String? = null  // the address that answered last is asked first

    fun get(ctx: Context, path: String): JSONObject = call(ctx, path, null)

    fun post(ctx: Context, path: String, body: JSONObject): JSONObject = call(ctx, path, body)

    private fun call(ctx: Context, path: String, body: JSONObject?): JSONObject {
        val bases = listOf(ServerAddr.local(ctx), ServerAddr.publicUrl(ctx)).filter { it.isNotEmpty() }.distinct()
            .sortedBy { if (it == good) 0 else 1 }
        var failure = Failure("Backend neodpovídá")
        for (base in bases) {
            if (!ServerAddr.trusted(ctx, base)) continue
            var sent = false
            val c = URL(base + path).openConnection() as HttpURLConnection
            try {
                c.connectTimeout = 4000
                c.readTimeout = 45000  // a command waits until the device answers
                c.instanceFollowRedirects = false
                ServerAddr.cookies(ctx, base)?.let { c.setRequestProperty("Cookie", it) }
                if (body != null) {
                    c.requestMethod = "POST"
                    c.doOutput = true
                    c.setRequestProperty("Content-Type", "application/json")
                }
                c.connect()
                body?.let { b ->
                    sent = true
                    c.outputStream.use { it.write(b.toString().toByteArray()) }
                }
                val code = c.responseCode
                if (code == 200) {
                    good = base
                    return JSONObject(c.inputStream.bufferedReader().use { it.readText() })
                }
                if (code == 401 || code in 300..399 || code == 403) {  // 3xx/403: Cloudflare Access wants its login
                    failure = Failure("Přihlas se v telefonu")
                    continue
                }
                val text = c.errorStream?.bufferedReader()?.use { it.readText() } ?: ""
                val detail = try { JSONObject(text).optString("detail") } catch (_: Exception) { "" }
                if (detail.isNotEmpty()) throw Failure(detail)
                failure = Failure("Backend neodpovídá")
            } catch (e: Failure) {
                throw e
            } catch (_: Exception) {
                // a command that may have got through is not repeated through the other address
                if (sent) throw Failure("Backend neodpovídá")
            } finally {
                c.disconnect()
            }
        }
        good = null
        throw failure
    }
}
