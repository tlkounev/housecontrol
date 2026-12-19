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
        if (p.contains("fixTs")) {  // last own position check – shown only on this phone's map, never sent to the backend
            o.put("fix", JSONObject()
                .put("lat", p.getFloat("fixLat", 0f).toDouble()).put("lon", p.getFloat("fixLon", 0f).toDouble())
                .put("acc", p.getFloat("fixAcc", 0f).toDouble()).put("ts", p.getLong("fixTs", 0))
                .put("dist", p.getFloat("fixDist", 0f).toDouble()).put("home", p.getBoolean("fixHome", false))
                .put("provider", p.getString("fixProvider", "")))
        }
        if (p.contains("radius")) o.put("radius", p.getInt("radius", 300))
        return o.toString()
    }

    /** Called from the web UI with the backend's registration answer (id, token, lat, lon, radius, server). */
    fun setup(ctx: Context, json: String) {
        val o = JSONObject(json)
        val e = prefs(ctx).edit()
            .putString("id", o.getString("id"))
            .putString("token", o.getString("token"))
            .putString("origin", o.optString("server"))
            .remove("lastHome")
        applyConfig(e, o)
        e.apply()
    }

    /** lat/lon may be missing until the house location is set in the web UI. */
    private fun applyConfig(e: SharedPreferences.Editor, o: JSONObject) {
        val lat = o.optDouble("lat", Double.NaN)
        val lon = o.optDouble("lon", Double.NaN)
        if (!lat.isNaN() && !lon.isNaN()) e.putFloat("lat", lat.toFloat()).putFloat("lon", lon.toFloat()).putBoolean("hasLoc", true)
        else e.remove("lat").remove("lon").putBoolean("hasLoc", false)
        if (o.optInt("radius", 0) > 0) e.putInt("radius", o.getInt("radius"))
    }

    private fun bases(ctx: Context): List<String> {
        val app = ctx.getSharedPreferences(MainActivity.PREFS, Context.MODE_PRIVATE)
        return listOfNotNull(
            app.getString(MainActivity.KEY_LOCAL, "")?.takeIf { it.isNotEmpty() },
            app.getString(MainActivity.KEY_SERVER, "")?.takeIf { it.isNotEmpty() },
            prefs(ctx).getString("origin", "")?.takeIf { it.isNotEmpty() },
        ).distinct()
    }

    private fun open(base: String, path: String, token: String): HttpURLConnection {
        val c = URL("$base$path").openConnection() as HttpURLConnection
        c.connectTimeout = 4000
        c.readTimeout = 8000
        c.instanceFollowRedirects = false
        c.setRequestProperty("Authorization", "Bearer $token")
        // Cloudflare Access session from the app's WebView, if the public address is behind Access
        try {
            CookieManager.getInstance().getCookie(base)?.let { c.setRequestProperty("Cookie", it) }
        } catch (_: Exception) {
        }
        return c
    }

    /** Fresh house location / radius from the backend (they can change in the web UI). Runs off the main thread. */
    private fun refreshConfig(ctx: Context): Boolean {
        val token = prefs(ctx).getString("token", null) ?: return false
        for (base in bases(ctx)) {
            try {
                val c = open(base, "/api/presence/config", token)
                val code = c.responseCode
                if (code == 200) {
                    val o = JSONObject(c.inputStream.bufferedReader().use { it.readText() })
                    c.disconnect()
                    val e = prefs(ctx).edit()
                    applyConfig(e, o)
                    e.apply()
                    return true
                }
                c.disconnect()
                if (code == 401) {
                    disable(ctx)
                    return false
                }
            } catch (_: Exception) {
            }
        }
        return false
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

    /** Refresh the config, (re-)register the proximity alert and report the current position once. */
    fun register(ctx: Context) {
        if (!configured(ctx)) return
        val app = ctx.applicationContext
        thread {
            try {
                refreshConfig(app)
            } catch (_: Exception) {
            }
            android.os.Handler(android.os.Looper.getMainLooper()).post {
                try {
                    registerAlert(app)
                } catch (e: Exception) {
                    android.util.Log.w("Presence", "register failed", e)
                }
            }
        }
    }

    @SuppressLint("MissingPermission")
    private fun registerAlert(ctx: Context) {
        if (!configured(ctx) || permission(ctx) == "none") return
        val p = prefs(ctx)
        if (!p.getBoolean("hasLoc", p.contains("lat"))) return  // house location not set yet
        val lm = ctx.getSystemService(LocationManager::class.java) ?: return
        unregister(ctx)
        try {
            // the platform alert gets at least 100 m (smaller circles flap indoors); leaving is then confirmed by checkNow()
            lm.addProximityAlert(p.getFloat("lat", 0f).toDouble(), p.getFloat("lon", 0f).toDouble(),
                maxOf(p.getInt("radius", 300), 100).toFloat(), -1, alertIntent(ctx))
        } catch (_: Exception) {
        }
        checkNow(ctx)
    }

    /** Current position against the radius (foreground or with background permission). */
    @SuppressLint("MissingPermission")
    fun checkNow(ctx: Context, fallbackHome: Boolean? = null, onDone: (() -> Unit)? = null) {
        if (!configured(ctx) || permission(ctx) == "none" || !prefs(ctx).getBoolean("hasLoc", prefs(ctx).contains("lat"))) {
            onDone?.invoke()
            return
        }
        val lm = ctx.getSystemService(LocationManager::class.java) ?: return run { onDone?.invoke() }
        val done = { loc: Location? ->
            onDone?.invoke()
            try {
                val l = loc ?: lastKnown(lm)
                if (l != null) report(ctx, isHome(ctx, l)) else if (fallbackHome != null) report(ctx, fallbackHome)
            } catch (e: Exception) {
                android.util.Log.w("Presence", "check failed", e)
            }
        }
        try {
            if (Build.VERSION.SDK_INT >= 31 && lm.hasProvider(LocationManager.FUSED_PROVIDER) && lm.isProviderEnabled(LocationManager.FUSED_PROVIDER)) {
                // fused = GPS + Wi-Fi + cell, the most accurate answer indoors
                lm.getCurrentLocation(LocationManager.FUSED_PROVIDER, null, ctx.mainExecutor) { done(it) }
            } else if (Build.VERSION.SDK_INT >= 30) {
                val provider = if (lm.isProviderEnabled(LocationManager.NETWORK_PROVIDER)) LocationManager.NETWORK_PROVIDER else LocationManager.GPS_PROVIDER
                lm.getCurrentLocation(provider, null, ctx.mainExecutor) { done(it) }
            } else {
                done(null)
            }
        } catch (_: Exception) {
            done(null)
        }
    }

    @SuppressLint("MissingPermission")
    private fun lastKnown(lm: LocationManager): Location? =
        listOf(LocationManager.GPS_PROVIDER, LocationManager.NETWORK_PROVIDER, LocationManager.PASSIVE_PROVIDER)
            .mapNotNull { try { lm.getLastKnownLocation(it) } catch (_: Exception) { null } }
            .maxByOrNull { it.time }

    /**
     * Home when the position is inside the radius, counting its accuracy (up to 200 m): indoors a phone often
     * reports a point 50–150 m off, so a small radius alone would flip to "away" at home.
     */
    private fun isHome(ctx: Context, loc: Location): Boolean {
        val p = prefs(ctx)
        val d = FloatArray(1)
        Location.distanceBetween(loc.latitude, loc.longitude, p.getFloat("lat", 0f).toDouble(), p.getFloat("lon", 0f).toDouble(), d)
        val acc = if (loc.hasAccuracy()) loc.accuracy else 0f
        val home = d[0] <= p.getInt("radius", 300) + minOf(acc, 200f)
        p.edit().putFloat("fixLat", loc.latitude.toFloat()).putFloat("fixLon", loc.longitude.toFloat()).putFloat("fixAcc", acc)
            .putLong("fixTs", System.currentTimeMillis()).putFloat("fixDist", d[0]).putBoolean("fixHome", home)
            .putString("fixProvider", loc.provider ?: "").apply()
        return home
    }

    /** Remember the new state and let JobScheduler deliver it as soon as there is a network. */
    fun report(ctx: Context, home: Boolean) {
        if (!configured(ctx)) return
        prefs(ctx).edit().putBoolean("pendingHome", home).putBoolean("pending", true).apply()
        val js = ctx.getSystemService(JobScheduler::class.java) ?: return
        // never let presence take the app down (e.g. a refused job must not crash the start of the app)
        try {
            js.schedule(
                JobInfo.Builder(JOB_ID, ComponentName(ctx, ReportJob::class.java))
                    .setRequiredNetworkType(JobInfo.NETWORK_TYPE_ANY)
                    .setBackoffCriteria(30_000, JobInfo.BACKOFF_POLICY_EXPONENTIAL)
                    .build()
            )
        } catch (e: Exception) {
            android.util.Log.w("Presence", "report job not scheduled", e)
        }
    }

    /** Sends the pending state; tries the home address first, then the public one. Returns false to retry. */
    fun send(ctx: Context): Boolean {
        val p = prefs(ctx)
        if (!p.getBoolean("pending", false)) return true
        val token = p.getString("token", null) ?: return true
        val home = p.getBoolean("pendingHome", true)
        for (base in bases(ctx)) {
            try {
                val c = open(base, "/api/presence/report", token)
                c.requestMethod = "POST"
                c.doOutput = true
                c.setRequestProperty("Content-Type", "application/json")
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
                    if (changed) {  // radius or house location changed in the web UI
                        p.edit().putBoolean("hasLoc", !r.optDouble("lat", Double.NaN).isNaN()).apply()
                        android.os.Handler(android.os.Looper.getMainLooper()).post { registerAlert(ctx) }
                    }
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
        if (intent.getBooleanExtra(LocationManager.KEY_PROXIMITY_ENTERING, false)) {
            Presence.report(ctx, true)
            return
        }
        // "leaving": confirm with a fresh, accuracy-aware position (the alert alone flaps indoors with small radii)
        val pending = goAsync()
        var finished = false
        val finish = {
            if (!finished) {
                finished = true
                pending.finish()
            }
        }
        android.os.Handler(android.os.Looper.getMainLooper()).postDelayed({
            if (!finished) {
                Presence.report(ctx, false)  // no position in time: trust the alert
                finish()
            }
        }, 8000)
        Presence.checkNow(ctx, fallbackHome = false) { android.os.Handler(android.os.Looper.getMainLooper()).post { finish() } }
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
            val ok = try {
                Presence.send(applicationContext)
            } catch (_: Exception) {
                false
            }
            jobFinished(params, !ok)
        }
        return true
    }

    override fun onStopJob(params: JobParameters): Boolean = true
}
