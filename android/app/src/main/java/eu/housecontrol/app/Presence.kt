package eu.housecontrol.app

import android.Manifest
import android.annotation.SuppressLint
import android.app.PendingIntent
import android.app.job.JobInfo
import android.app.job.JobParameters
import android.app.job.JobScheduler
import android.app.job.JobService
import android.content.BroadcastReceiver
import android.content.ComponentName
import android.content.Context
import android.content.Intent
import android.content.SharedPreferences
import android.content.pm.PackageManager
import android.location.Location
import android.location.LocationManager
import android.os.Build
import android.webkit.CookieManager
import org.json.JSONObject
import java.net.HttpURLConnection
import java.net.URL
import kotlin.concurrent.thread

/**
 * Presence for the backend: a proximity alert (platform LocationManager, no Google services) around the house
 * fires when the phone enters or leaves the radius; the result is sent to /api/presence/report with this
 * phone's own token. Sending runs as a JobScheduler job with a network constraint, so it is retried until it
 * gets through (e.g. right after leaving home Wi-Fi). The alert is re-registered after a reboot or an update.
 */
object Presence {
    private const val PREFS = "presence"
    private const val JOB_ID = 4711
    const val ACTION_PROXIMITY = "eu.housecontrol.app.PROXIMITY"

    private fun prefs(ctx: Context): SharedPreferences = ctx.getSharedPreferences(PREFS, Context.MODE_PRIVATE)

    fun configured(ctx: Context): Boolean = prefs(ctx).getString("token", null) != null

    fun permission(ctx: Context): String {
        val fine = ctx.checkSelfPermission(Manifest.permission.ACCESS_FINE_LOCATION) == PackageManager.PERMISSION_GRANTED
        if (!fine) return "none"
        if (Build.VERSION.SDK_INT >= 29 &&
            ctx.checkSelfPermission(Manifest.permission.ACCESS_BACKGROUND_LOCATION) != PackageManager.PERMISSION_GRANTED
        ) return "foreground"
        return "background"
    }

    fun status(ctx: Context): String {
        val p = prefs(ctx)
        val o = JSONObject()
        o.put("configured", configured(ctx))
        o.put("deviceId", p.getString("id", null) ?: JSONObject.NULL)
        o.put("permission", permission(ctx))
        o.put("lastHome", if (p.contains("lastHome")) p.getBoolean("lastHome", false) else JSONObject.NULL)
        o.put("lastSent", p.getLong("lastSent", 0))
        return o.toString()
    }

    /** Called from the web UI with the backend's registration answer (id, token, lat, lon, radius, server). */
    fun setup(ctx: Context, json: String) {
        val o = JSONObject(json)
        prefs(ctx).edit()
            .putString("id", o.getString("id"))
            .putString("token", o.getString("token"))
            .putString("origin", o.optString("server"))
            .putFloat("lat", o.getDouble("lat").toFloat())
            .putFloat("lon", o.getDouble("lon").toFloat())
            .putInt("radius", o.getInt("radius"))
            .remove("lastHome")
            .apply()
    }

    fun disable(ctx: Context) {
        unregister(ctx)
        prefs(ctx).edit().clear().apply()
    }

    private fun alertIntent(ctx: Context): PendingIntent {
        val i = Intent(ctx, ProximityReceiver::class.java).setAction(ACTION_PROXIMITY)
        var flags = PendingIntent.FLAG_UPDATE_CURRENT
        if (Build.VERSION.SDK_INT >= 31) flags = flags or PendingIntent.FLAG_MUTABLE // the system adds KEY_PROXIMITY_ENTERING
        return PendingIntent.getBroadcast(ctx, 1, i, flags)
    }

    private fun unregister(ctx: Context) {
        try {
            ctx.getSystemService(LocationManager::class.java)?.removeProximityAlert(alertIntent(ctx))
        } catch (_: SecurityException) {
        }
    }

    /** (Re-)register the proximity alert and report the current position once. */
    @SuppressLint("MissingPermission")
    fun register(ctx: Context) {
        if (!configured(ctx) || permission(ctx) == "none") return
        val p = prefs(ctx)
        val lm = ctx.getSystemService(LocationManager::class.java) ?: return
        unregister(ctx)
        try {
            lm.addProximityAlert(p.getFloat("lat", 0f).toDouble(), p.getFloat("lon", 0f).toDouble(), p.getInt("radius", 300).toFloat(), -1, alertIntent(ctx))
        } catch (_: Exception) {
        }
        checkNow(ctx)
    }

    /** Current position against the radius (foreground or with background permission). */
    @SuppressLint("MissingPermission")
    fun checkNow(ctx: Context) {
        if (!configured(ctx) || permission(ctx) == "none") return
        val lm = ctx.getSystemService(LocationManager::class.java) ?: return
        val done = { loc: Location? -> if (loc != null) report(ctx, isHome(ctx, loc)) }
        try {
            if (Build.VERSION.SDK_INT >= 30) {
                val provider = if (lm.isProviderEnabled(LocationManager.NETWORK_PROVIDER)) LocationManager.NETWORK_PROVIDER else LocationManager.GPS_PROVIDER
                lm.getCurrentLocation(provider, null, ctx.mainExecutor) { done(it) }
            } else {
                done(lm.getLastKnownLocation(LocationManager.NETWORK_PROVIDER) ?: lm.getLastKnownLocation(LocationManager.GPS_PROVIDER))
            }
        } catch (_: Exception) {
        }
    }

    private fun isHome(ctx: Context, loc: Location): Boolean {
        val p = prefs(ctx)
        val d = FloatArray(1)
        Location.distanceBetween(loc.latitude, loc.longitude, p.getFloat("lat", 0f).toDouble(), p.getFloat("lon", 0f).toDouble(), d)
        return d[0] <= p.getInt("radius", 300)
    }

    /** Remember the new state and let JobScheduler deliver it as soon as there is a network. */
    fun report(ctx: Context, home: Boolean) {
        if (!configured(ctx)) return
        prefs(ctx).edit().putBoolean("pendingHome", home).putBoolean("pending", true).apply()
        val js = ctx.getSystemService(JobScheduler::class.java) ?: return
        js.schedule(
            JobInfo.Builder(JOB_ID, ComponentName(ctx, ReportJob::class.java))
                .setRequiredNetworkType(JobInfo.NETWORK_TYPE_ANY)
                .setBackoffCriteria(30_000, JobInfo.BACKOFF_POLICY_EXPONENTIAL)
                .build()
        )
    }

    /** Sends the pending state; tries the home address first, then the public one. Returns false to retry. */
    fun send(ctx: Context): Boolean {
        val p = prefs(ctx)
        if (!p.getBoolean("pending", false)) return true
        val token = p.getString("token", null) ?: return true
        val home = p.getBoolean("pendingHome", true)
        val app = ctx.getSharedPreferences(MainActivity.PREFS, Context.MODE_PRIVATE)
        val bases = listOfNotNull(
            app.getString(MainActivity.KEY_LOCAL, "")?.takeIf { it.isNotEmpty() },
            app.getString(MainActivity.KEY_SERVER, "")?.takeIf { it.isNotEmpty() },
            p.getString("origin", "")?.takeIf { it.isNotEmpty() },
        ).distinct()
        for (base in bases) {
            try {
                val c = URL("$base/api/presence/report").openConnection() as HttpURLConnection
                c.connectTimeout = 4000
                c.readTimeout = 8000
                c.instanceFollowRedirects = false
                c.requestMethod = "POST"
                c.doOutput = true
                c.setRequestProperty("Content-Type", "application/json")
                c.setRequestProperty("Authorization", "Bearer $token")
                // Cloudflare Access session from the app's WebView, if the public address is behind Access
                try {
                    CookieManager.getInstance().getCookie(base)?.let { c.setRequestProperty("Cookie", it) }
                } catch (_: Exception) {
                }
                c.outputStream.use { it.write("{\"home\":$home}".toByteArray()) }
                val code = c.responseCode
                if (code == 200) {
                    val r = JSONObject(c.inputStream.bufferedReader().use { it.readText() })
                    c.disconnect()
                    val changed = r.optInt("radius", -1).let { it > 0 && it != p.getInt("radius", 0) } ||
                        r.optDouble("lat", Double.NaN).let { !it.isNaN() && it.toFloat() != p.getFloat("lat", 0f) } ||
                        r.optDouble("lon", Double.NaN).let { !it.isNaN() && it.toFloat() != p.getFloat("lon", 0f) }
                    p.edit().putBoolean("pending", false).putBoolean("lastHome", home).putLong("lastSent", System.currentTimeMillis())
                        .putInt("radius", r.optInt("radius", p.getInt("radius", 300)))
                        .putFloat("lat", r.optDouble("lat", p.getFloat("lat", 0f).toDouble()).toFloat())
                        .putFloat("lon", r.optDouble("lon", p.getFloat("lon", 0f).toDouble()).toFloat())
                        .apply()
                    if (changed) register(ctx)  // radius or house location changed in the web UI
                    return true
                }
                c.disconnect()
                if (code == 401) {  // phone removed in the web UI
                    disable(ctx)
                    return true
                }
            } catch (_: Exception) {
            }
        }
        return false
    }
}

/** Fired by the proximity alert when the phone enters or leaves the radius. */
class ProximityReceiver : BroadcastReceiver() {
    override fun onReceive(ctx: Context, intent: Intent) {
        if (!intent.hasExtra(LocationManager.KEY_PROXIMITY_ENTERING)) return
        Presence.report(ctx, intent.getBooleanExtra(LocationManager.KEY_PROXIMITY_ENTERING, false))
    }
}

/** Re-registers the proximity alert after a reboot or an app update (alerts do not survive either). */
class BootReceiver : BroadcastReceiver() {
    override fun onReceive(ctx: Context, intent: Intent) {
        if (intent.action == Intent.ACTION_BOOT_COMPLETED || intent.action == Intent.ACTION_MY_PACKAGE_REPLACED) {
            Presence.register(ctx)
        }
    }
}

class ReportJob : JobService() {
    override fun onStartJob(params: JobParameters): Boolean {
        thread {
            val ok = Presence.send(applicationContext)
            jobFinished(params, !ok)
        }
        return true
    }

    override fun onStopJob(params: JobParameters): Boolean = true
}
