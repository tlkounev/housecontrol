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
 *
 * Heartbeat: every 15 minutes a periodic job sends the last state again, home address first. A report that
 * reaches the backend through the home network counts as "home" there (phone on the home Wi-Fi); when only the
 * public address works, the report says lan=false. A phone that stops reporting is left out after 12 h.
 */
object Presence {
    private const val PREFS = "presence"
    private const val JOB_ID = 4711
    private const val HEARTBEAT_ID = 4712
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
        o.put("share", p.getBoolean("share", false))
        if (p.contains("fixTs")) {  // last own position check – for this phone's map
            o.put("fix", JSONObject()
                .put("lat", p.getFloat("fixLat", 0f).toDouble()).put("lon", p.getFloat("fixLon", 0f).toDouble())
                .put("acc", p.getFloat("fixAcc", 0f).toDouble()).put("ts", p.getLong("fixTs", 0))
                .put("dist", p.getFloat("fixDist", 0f).toDouble())
                .put("home", p.getBoolean("fixHome", false))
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
            .putString("origin", ownOrigin(ctx, o.optString("server")))
            .remove("lastHome")
        applyConfig(e, o)
        e.apply()
        AppIcon.refresh(ctx)
    }

    /** N14: the server sent from the page is kept only when it is one of the addresses set in the app (same scheme,
     *  host and port); anything else would send this phone's reports and token elsewhere. */
    private fun ownOrigin(ctx: Context, server: String): String {
        fun origin(u: String): String? = try {
            val x = android.net.Uri.parse(u.trim())
            if (x.scheme.isNullOrEmpty() || x.host.isNullOrEmpty()) null
            else "${x.scheme!!.lowercase()}://${x.host!!.lowercase()}${if (x.port > 0) ":" + x.port else ""}"
        } catch (_: Exception) {
            null
        }
        val want = origin(server) ?: return ""
        val own = listOf(ServerAddr.local(ctx), ServerAddr.publicUrl(ctx))
            .filter { it.isNotEmpty() }.mapNotNull { origin(it) }
        return if (want in own) want else ""
    }

    /** The public address changed: the old one may belong to somebody else later, never send the token there again. */
    fun forgetOrigin(ctx: Context) {
        prefs(ctx).edit().remove("origin").apply()
    }

    /** lat/lon may be missing until the house location is set in the web UI. */
    private fun applyConfig(e: SharedPreferences.Editor, o: JSONObject) {
        val lat = o.optDouble("lat", Double.NaN)
        val lon = o.optDouble("lon", Double.NaN)
        if (!lat.isNaN() && !lon.isNaN()) e.putFloat("lat", lat.toFloat()).putFloat("lon", lon.toFloat()).putBoolean("hasLoc", true)
        else e.remove("lat").remove("lon").putBoolean("hasLoc", false)
        if (o.optInt("radius", 0) > 0) e.putInt("radius", o.getInt("radius"))
        e.putInt("far", o.optInt("far", 0))  // second radius, for planned cleaning; 0 = none
    }

    private fun localBase(ctx: Context): String = ServerAddr.local(ctx)

    private fun bases(ctx: Context): List<String> {
        return listOfNotNull(
            ServerAddr.local(ctx).takeIf { it.isNotEmpty() },
            ServerAddr.publicUrl(ctx).takeIf { it.isNotEmpty() },
            prefs(ctx).getString("origin", "")?.takeIf { it.isNotEmpty() },
        ).distinct()
    }

    fun open(base: String, path: String, token: String): HttpURLConnection {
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
            if (!ServerAddr.trusted(ctx, base)) continue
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
        try {
            ctx.getSystemService(JobScheduler::class.java)?.cancel(HEARTBEAT_ID)
        } catch (_: Exception) {
        }
        prefs(ctx).edit().clear().apply()
        AppIcon.refresh(ctx)
    }

    private fun alertIntent(ctx: Context, id: Int): PendingIntent {
        val i = Intent(ctx, ProximityReceiver::class.java).setAction(ACTION_PROXIMITY).putExtra("far", id == 2)
        var flags = PendingIntent.FLAG_UPDATE_CURRENT
        if (Build.VERSION.SDK_INT >= 31) flags = flags or PendingIntent.FLAG_MUTABLE // the system adds KEY_PROXIMITY_ENTERING
        return PendingIntent.getBroadcast(ctx, id, i, flags)
    }

    private fun unregister(ctx: Context) {
        for (id in listOf(1, 2)) try {
            ctx.getSystemService(LocationManager::class.java)?.removeProximityAlert(alertIntent(ctx, id))
        } catch (_: SecurityException) {
        }
    }

    /** Periodic heartbeat (15 min, survives reboots); replaces an existing one with the same id. */
    private fun scheduleHeartbeat(ctx: Context) {
        try {
            ctx.getSystemService(JobScheduler::class.java)?.schedule(
                JobInfo.Builder(HEARTBEAT_ID, ComponentName(ctx, HeartbeatJob::class.java))
                    .setRequiredNetworkType(JobInfo.NETWORK_TYPE_ANY)
                    .setPeriodic(15 * 60 * 1000L)
                    .setPersisted(true)
                    .build()
            )
        } catch (e: Exception) {
            android.util.Log.w("Presence", "heartbeat not scheduled", e)
        }
    }

    /** Heartbeat: the last confirmed state once more (home address first). Runs off the main thread. The periodic
     *  job measures a fresh position first ([checkNow]); this only re-sends what that or an earlier check found. */
    fun beat(ctx: Context): Boolean {
        if (!configured(ctx)) return true
        // never re-send a stored home/away – only a ping (backend sees whether it came through the home network);
        // home/away itself is sent only right after a fresh position check (report)
        return send(ctx, pingOnly = !prefs(ctx).getBoolean("pending", false))
    }

    /** Refresh the config, (re-)register the proximity alert and report the current position once. */
    fun register(ctx: Context) {
        if (!configured(ctx)) return
        val app = ctx.applicationContext
        scheduleHeartbeat(app)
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
        for ((id, radius) in listOf(1 to p.getInt("radius", 300), 2 to p.getInt("far", 0))) if (radius > 0) try {
            lm.addProximityAlert(p.getFloat("lat", 0f).toDouble(), p.getFloat("lon", 0f).toDouble(),
                radius.toFloat(), -1, alertIntent(ctx, id))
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
            try {
                val l = loc ?: lastKnown(lm)?.takeIf { ageSeconds(it) < 120 }  // never decide by an old position
                val home = if (l != null) decide(ctx, l) else null
                when {
                    home != null -> report(ctx, home)
                    fallbackHome != null -> report(ctx, fallbackHome)
                    // no fresh position: keep the previous state, the next check decides
                }
            } catch (e: Exception) {
                android.util.Log.w("Presence", "check failed", e)
            }
            onDone?.invoke()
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

    private fun ageSeconds(loc: Location): Long =
        (android.os.SystemClock.elapsedRealtimeNanos() - loc.elapsedRealtimeNanos) / 1_000_000_000L

    /** Home when the position is inside the radius, otherwise away (its accuracy is stored and shown on the map, not used). */
    private fun decide(ctx: Context, loc: Location): Boolean {
        val p = prefs(ctx)
        val d = FloatArray(1)
        Location.distanceBetween(loc.latitude, loc.longitude, p.getFloat("lat", 0f).toDouble(), p.getFloat("lon", 0f).toDouble(), d)
        val acc = if (loc.hasAccuracy()) loc.accuracy else 0f
        val home = d[0] <= p.getInt("radius", 300)
        p.edit().putFloat("fixLat", loc.latitude.toFloat()).putFloat("fixLon", loc.longitude.toFloat()).putFloat("fixAcc", acc)
            .putLong("fixTs", System.currentTimeMillis()).putFloat("fixDist", d[0]).putBoolean("fixHome", home)
            .remove("fixUnsure").putString("fixProvider", loc.provider ?: "").apply()
        return home
    }

    /** Remember the new state and let JobScheduler deliver it as soon as there is a network. */
    fun report(ctx: Context, home: Boolean) {
        if (!configured(ctx)) return
        prefs(ctx).edit().putBoolean("geoHome", home).putBoolean("pendingHome", home).putBoolean("pending", true).apply()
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

    /** Position sharing with administrators (offered as on when the phone is named; the phone's owner can turn it off any time). */
    fun setShare(ctx: Context, on: Boolean) {
        prefs(ctx).edit().putBoolean("share", on).apply()
        val app = ctx.applicationContext
        thread { send(app, pingOnly = true) }  // tell the backend now (position, or that sharing is off)
    }

    private fun sharedLoc(p: SharedPreferences): JSONObject? {
        if (!p.getBoolean("share", false) || !p.contains("fixTs")) return null
        return JSONObject().put("lat", p.getFloat("fixLat", 0f).toDouble()).put("lon", p.getFloat("fixLon", 0f).toDouble())
            .put("acc", p.getFloat("fixAcc", 0f).toDouble()).put("ts", p.getLong("fixTs", 0))
    }

    /** Sends the pending state; tries the home address first, then the public one. Returns false to retry. */
    fun send(ctx: Context, pingOnly: Boolean = false): Boolean {
        val p = prefs(ctx)
        if (!pingOnly && !p.getBoolean("pending", false)) return true
        val token = p.getString("token", null) ?: return true
        val home = p.getBoolean("pendingHome", true)
        val local = localBase(ctx)
        var localFailed = false
        for (base in bases(ctx)) {
            if (!ServerAddr.trusted(ctx, base)) {  // not our backend: another network with the same private address
                if (base == local) localFailed = true
                continue
            }
            try {
                // through the public address after the home one failed: tell the backend we are not on the home network
                val o = JSONObject()
                if (!pingOnly) o.put("home", home)
                // only whether the phone is outside the second radius, and only from a position measured just now
                val far = p.getInt("far", 0)
                if (far > 0 && p.contains("fixDist") && System.currentTimeMillis() - p.getLong("fixTs", 0) < 5 * 60_000L)
                    o.put("far", JSONObject().put("r", far).put("out", p.getFloat("fixDist", 0f) > far))
                if (local.isNotEmpty() && base != local && localFailed) o.put("lan", false)
                // position for administrators only when this phone's owner turned sharing on; null turns it off there
                val loc = sharedLoc(p)
                if (loc != null) o.put("loc", loc) else if (p.getBoolean("locSent", false)) o.put("loc", JSONObject.NULL)
                val body = o.toString()
                val c = open(base, "/api/presence/report", token)
                c.connectTimeout = if (base == local) 2500 else 4000
                c.requestMethod = "POST"
                c.doOutput = true
                c.setRequestProperty("Content-Type", "application/json")
                c.outputStream.use { it.write(body.toByteArray()) }
                val code = c.responseCode
                if (code == 200) {
                    val r = JSONObject(c.inputStream.bufferedReader().use { it.readText() })
                    c.disconnect()
                    val changed = r.optInt("radius", -1).let { it > 0 && it != p.getInt("radius", 0) } ||
                        r.optInt("far", 0) != p.getInt("far", 0) ||
                        r.optDouble("lat", Double.NaN).let { !it.isNaN() && it.toFloat() != p.getFloat("lat", 0f) } ||
                        r.optDouble("lon", Double.NaN).let { !it.isNaN() && it.toFloat() != p.getFloat("lon", 0f) }
                    if (o.has("loc")) p.edit().putBoolean("locSent", loc != null).apply()
                    // reached the backend through the home address = on the home network (as the backend sees it)
                    p.edit().putLong("lanTs", if (base == local) System.currentTimeMillis() else 0L).apply()
                    if (!pingOnly) p.edit().putBoolean("pending", false).putBoolean("lastHome", home).apply()
                    if (base == local) p.edit().putBoolean("lastHome", true).apply()  // whatever the position says, like the backend
                    AppIcon.refresh(ctx)
                    p.edit().putLong("lastSent", System.currentTimeMillis())
                        .putInt("radius", r.optInt("radius", p.getInt("radius", 300)))
                        .putInt("far", r.optInt("far", 0))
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
                if (base == local) localFailed = true
            } catch (_: Exception) {
                if (base == local) localFailed = true
            }
        }
        return false
    }
}

/** Fired by the proximity alert when the phone enters or leaves the radius. */
class ProximityReceiver : BroadcastReceiver() {
    override fun onReceive(ctx: Context, intent: Intent) {
        if (!intent.hasExtra(LocationManager.KEY_PROXIMITY_ENTERING)) return
        val entering = intent.getBooleanExtra(LocationManager.KEY_PROXIMITY_ENTERING, false)
        // the alert of the second radius says nothing about being home: it only asks for a new position
        val far = intent.getBooleanExtra("far", false)
        // both directions are confirmed with a fresh, accuracy-aware position (the alert alone flaps with small radii);
        // an unconfirmed "entering" is ignored – coming home is also noticed through the home network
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
                if (!entering && !far) Presence.report(ctx, false)  // leaving, no position in time: trust the alert
                finish()
            }
        }, 8000)
        Presence.checkNow(ctx, fallbackHome = if (entering || far) null else false) {
            android.os.Handler(android.os.Looper.getMainLooper()).post { finish() }
        }
    }
}

/** Re-registers the proximity alert after a reboot or an app update (alerts do not survive either). */
class BootReceiver : BroadcastReceiver() {
    override fun onReceive(ctx: Context, intent: Intent) {
        if (intent.action == Intent.ACTION_BOOT_COMPLETED || intent.action == Intent.ACTION_MY_PACKAGE_REPLACED) {
            Presence.register(ctx)
            Notify.start(ctx)
            Widgets.start(ctx)
        }
    }
}

class HeartbeatJob : JobService() {
    override fun onStartJob(params: JobParameters): Boolean {
        var finished = false
        val finish = {
            if (!finished) {
                finished = true
                thread {
                    try {
                        Presence.beat(applicationContext)
                    } catch (_: Exception) {
                    }
                    jobFinished(params, false)  // periodic: the next run comes anyway
                }
            }
        }
        // a fresh position every 15 minutes (not just the last state again); at most 30 s, then send what we have
        android.os.Handler(android.os.Looper.getMainLooper()).postDelayed({ finish() }, 30_000)
        try {
            Presence.checkNow(applicationContext) { android.os.Handler(android.os.Looper.getMainLooper()).post { finish() } }
        } catch (_: Exception) {
            finish()
        }
        return true
    }

    override fun onStopJob(params: JobParameters): Boolean = false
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
