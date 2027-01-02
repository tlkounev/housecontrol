package eu.housecontrol.app

import android.Manifest
import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.job.JobInfo
import android.app.job.JobParameters
import android.app.job.JobScheduler
import android.app.job.JobService
import android.content.ComponentName
import android.content.Context
import android.content.Intent
import android.content.SharedPreferences
import android.content.pm.PackageManager
import android.graphics.Bitmap
import android.graphics.BitmapFactory
import android.net.Uri
import android.os.Build
import com.google.firebase.FirebaseApp
import com.google.firebase.messaging.FirebaseMessaging
import com.google.firebase.messaging.FirebaseMessagingService
import com.google.firebase.messaging.RemoteMessage
import org.json.JSONObject
import kotlin.concurrent.thread

/**
 * Notifications. The messages wait in the backend and the phone picks them up with its own token (/api/notify/pull), so
 * their text goes straight from the backend to the phone. Firebase only wakes the phone up when there is something new.
 * Without Firebase (no Google services, or a build without its values in firebase.properties) a periodic job asks every 15 minutes.
 */
object Notify {
    private const val PREFS = "notify"
    const val PERIODIC_ID = 4713
    private const val PULL_ID = 4714
    private const val CH_NORMAL = "notify"
    private const val CH_QUIET = "notify_quiet"

    private fun prefs(ctx: Context): SharedPreferences = ctx.getSharedPreferences(PREFS, Context.MODE_PRIVATE)

    fun configured(ctx: Context): Boolean = prefs(ctx).getString("token", null) != null

    fun allowed(ctx: Context): Boolean {
        if (Build.VERSION.SDK_INT >= 33 && ctx.checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED) return false
        return ctx.getSystemService(NotificationManager::class.java)?.areNotificationsEnabled() ?: false
    }

    fun status(ctx: Context): String = JSONObject()
        .put("deviceId", prefs(ctx).getString("id", "")).put("allowed", allowed(ctx)).toString()

    /** Called from the web UI with the backend's registration answer (id, token). */
    fun setup(ctx: Context, json: String) {
        val o = JSONObject(json)
        prefs(ctx).edit().clear().putString("id", o.getString("id")).putString("token", o.getString("token")).apply()
        start(ctx)
    }

    fun disable(ctx: Context) {
        try {
            ctx.getSystemService(JobScheduler::class.java)?.run { cancel(PERIODIC_ID); cancel(PULL_ID) }
        } catch (_: Exception) {
        }
        prefs(ctx).edit().clear().apply()
    }

    /** After a start of the app, a reboot or an update: the periodic job, the address in Firebase, what is waiting. */
    fun start(ctx: Context) {
        if (!configured(ctx)) return
        val app = ctx.applicationContext
        channels(app)
        try {
            app.getSystemService(JobScheduler::class.java)?.let { js ->
                if (js.getPendingJob(PERIODIC_ID) == null) js.schedule(
                    JobInfo.Builder(PERIODIC_ID, ComponentName(app, NotifyJob::class.java))
                        .setRequiredNetworkType(JobInfo.NETWORK_TYPE_ANY)
                        .setPeriodic(15 * 60 * 1000L)
                        .setPersisted(true)
                        .build()
                )
            }
        } catch (e: Exception) {
            android.util.Log.w("Notify", "periodic job not scheduled", e)
        }
        try {
            if (FirebaseApp.getApps(app).isNotEmpty()) FirebaseMessaging.getInstance().token.addOnSuccessListener { newAddress(app, it) }
        } catch (e: Exception) {  // no Google services on the phone
            android.util.Log.w("Notify", "Firebase not available", e)
        }
        thread { pull(app) }
    }

    fun newAddress(ctx: Context, push: String) {
        if (!configured(ctx) || prefs(ctx).getString("push", "") == push) return
        prefs(ctx).edit().putString("push", push).apply()
        thread { if (!pull(ctx)) retry(ctx) }  // tells the backend
    }

    /** As soon as there is a network. */
    fun retry(ctx: Context) {
        try {
            ctx.getSystemService(JobScheduler::class.java)?.schedule(
                JobInfo.Builder(PULL_ID, ComponentName(ctx, NotifyJob::class.java))
                    .setRequiredNetworkType(JobInfo.NETWORK_TYPE_ANY)
                    .setBackoffCriteria(30_000, JobInfo.BACKOFF_POLICY_EXPONENTIAL)
                    .build()
            )
        } catch (_: Exception) {
        }
    }

    /** Picks up the waiting messages and shows them; false = the backend was not reached. Runs off the main thread. */
    @Synchronized
    fun pull(ctx: Context): Boolean {
        val p = prefs(ctx)
        val token = p.getString("token", null) ?: return true
        val bases = listOf(ServerAddr.local(ctx), ServerAddr.publicUrl(ctx)).filter { it.isNotEmpty() }.distinct()
        for (base in bases) {
            if (!ServerAddr.trusted(ctx, base)) continue
            try {
                val c = Presence.open(base, "/api/notify/pull", token)
                c.requestMethod = "POST"
                c.doOutput = true
                c.setRequestProperty("Content-Type", "application/json")
                val body = JSONObject().put("ack", p.getLong("ack", 0)).put("push", p.getString("push", ""))
                c.outputStream.use { it.write(body.toString().toByteArray()) }
                val code = c.responseCode
                if (code == 401) {  // removed in the web UI
                    c.disconnect()
                    if (p.getString("token", null) == token) disable(ctx)
                    return true
                }
                if (code != 200) {
                    c.disconnect()
                    continue
                }
                val items = JSONObject(c.inputStream.bufferedReader().use { it.readText() }).getJSONArray("items")
                c.disconnect()
                if (p.getString("token", null) != token) return true  // turned off meanwhile
                for (i in 0 until items.length()) {
                    val m = items.getJSONObject(i)
                    show(ctx, m, null)
                    p.edit().putLong("ack", m.getLong("id")).commit()
                }
                // somebody rings: the message does not wait for the picture, it comes into it
                for (i in 0 until items.length()) {
                    val m = items.getJSONObject(i)
                    if (m.optString("picture").isNotEmpty()) picture(base, token, m.getString("picture"))?.let { show(ctx, m, it) }
                }
                return true
            } catch (_: Exception) {
            }
        }
        return false
    }

    fun channels(ctx: Context) {
        ctx.getSystemService(NotificationManager::class.java)?.createNotificationChannels(listOf(
            NotificationChannel(CH_NORMAL, Lang.text(ctx, R.string.ch_normal), NotificationManager.IMPORTANCE_HIGH),
            NotificationChannel(CH_QUIET, Lang.text(ctx, R.string.ch_quiet), NotificationManager.IMPORTANCE_LOW),
        ))
    }

    private fun picture(base: String, token: String, key: String): Bitmap? = try {
        val c = Presence.open(base, "/api/notify/picture/" + Uri.encode(key), token)
        c.readTimeout = 12_000  // the camera may be just taking it
        val bytes = if (c.responseCode == 200) c.inputStream.use { it.readBytes() } else null
        c.disconnect()
        bytes?.let {
            val size = BitmapFactory.Options().apply { inJustDecodeBounds = true }
            BitmapFactory.decodeByteArray(it, 0, it.size, size)
            var step = 1
            while (size.outWidth / step > 1440) step *= 2
            BitmapFactory.decodeByteArray(it, 0, it.size, BitmapFactory.Options().apply { inSampleSize = step })
        }
    } catch (_: Exception) {
        null
    }

    /** With a picture it replaces the same message without it, silently. */
    private fun show(ctx: Context, m: JSONObject, picture: Bitmap?) {
        if (!allowed(ctx)) return
        val manager = ctx.getSystemService(NotificationManager::class.java) ?: return
        channels(ctx)
        val id = (m.getLong("id") % 1_000_000_000L).toInt()
        if (picture != null) Thread.sleep(400)  // until the system shows the first one
        if (picture != null && manager.activeNotifications.none { it.id == id }) return  // dismissed meanwhile
        val tile = m.optString("open")
        val what = Intent(ctx, WebActivity::class.java).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
        if (tile.isNotEmpty()) what.putExtra(WebActivity.EXTRA_OPEN, tile)
        val open = PendingIntent.getActivity(ctx, if (tile.isEmpty()) 0 else id, what,
            PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE)
        val text = m.getString("text")
        val n = Notification.Builder(ctx, if (m.optBoolean("quiet")) CH_QUIET else CH_NORMAL)
            .setSmallIcon(R.drawable.ic_notify)
            .setColor(ctx.getColor(R.color.accent))
            .setContentTitle(m.getString("title"))
            .setContentText(text)
            .setStyle(if (picture == null) Notification.BigTextStyle().bigText(text)
                else Notification.BigPictureStyle().bigPicture(picture).bigLargeIcon(null as Bitmap?).setSummaryText(text))
            .setLargeIcon(picture)
            .setOnlyAlertOnce(picture != null)
            .setWhen((m.getDouble("ts") * 1000).toLong())
            .setShowWhen(true)
            .setAutoCancel(true)
            .setContentIntent(open)
            .build()
        manager.notify(id, n)
    }
}

/** Woken by the relay: "there is something new". */
class PushService : FirebaseMessagingService() {
    override fun onMessageReceived(message: RemoteMessage) {  // off the main thread
        if (!Notify.pull(applicationContext)) Notify.retry(applicationContext)
        Widgets.woken(applicationContext)
    }

    override fun onNewToken(token: String) {
        Notify.newAddress(applicationContext, token)
        Widgets.newAddress(applicationContext, token)
    }
}

class NotifyJob : JobService() {
    override fun onStartJob(params: JobParameters): Boolean {
        thread {
            val ok = try { Notify.pull(applicationContext) } catch (_: Exception) { false }
            jobFinished(params, !ok && !params.isPeriodicPull())
        }
        return true
    }

    override fun onStopJob(params: JobParameters): Boolean = false

    private fun JobParameters.isPeriodicPull() = jobId == Notify.PERIODIC_ID  // the next run comes anyway
}
