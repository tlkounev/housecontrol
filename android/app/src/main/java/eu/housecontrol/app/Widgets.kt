package eu.housecontrol.app

import android.app.PendingIntent
import android.app.job.JobInfo
import android.app.job.JobParameters
import android.app.job.JobScheduler
import android.app.job.JobService
import android.appwidget.AppWidgetManager
import android.appwidget.AppWidgetProvider
import android.content.ComponentName
import android.content.Context
import android.content.Intent
import android.content.SharedPreferences
import android.content.res.Configuration
import android.graphics.Bitmap
import android.graphics.drawable.Icon
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.util.SizeF
import android.webkit.CookieManager
import android.widget.RemoteViews
import android.widget.Toast
import com.google.firebase.FirebaseApp
import com.google.firebase.messaging.FirebaseMessaging
import org.json.JSONArray
import org.json.JSONObject
import java.net.HttpURLConnection
import java.net.URL
import java.util.UUID
import java.util.concurrent.CountDownLatch
import java.util.concurrent.Executors
import java.util.concurrent.TimeUnit
import kotlin.math.roundToInt
import kotlin.math.sqrt

/**
 * Widgets on the home screen. What they look like is up to the backend (backend/app/widgets.py): it gets their sizes and sends
 * back shapes to paint and places that can be tapped, so a new kind of tile needs no new version of the app. The app signs in with
 * the login of its web UI.
 *
 * They are painted again after a tap, when the app goes off the screen, when the backend wakes the phone (something has changed) and
 * every half an hour.
 */
object Widgets {
    private const val PREFS = "widgets"
    private const val JOB_PERIODIC = 4715
    private const val JOB_ONCE = 4716
    const val ACTION_TAP = "eu.housecontrol.app.WIDGET_TAP"

    /** Types known to the backend and their entries in the list of widgets of the phone. */
    val PROVIDERS = linkedMapOf(
        "device" to DeviceWidget::class.java, "tiles" to TilesWidget::class.java, "tv" to TvWidget::class.java,
        "car" to CarWidget::class.java, "carmap" to CarMapWidget::class.java, "weather" to WeatherWidget::class.java,
    )
    private val worker = Executors.newSingleThreadExecutor()  // taps are carried out in their order
    private val painted = HashMap<Int, String>()              // what each widget shows now
    private var base = ""                                     // the address that answered last
    private var baseAt = 0L

    class SignedOut : Exception()
    class Refused(text: String) : Exception(text)

    private fun prefs(ctx: Context): SharedPreferences = ctx.getSharedPreferences(PREFS, Context.MODE_PRIVATE)

    /** Off the main thread, one after another. */
    fun bg(task: () -> Unit) = worker.execute {
        try {
            task()
        } catch (e: Throwable) {
            android.util.Log.w("Widgets", "failed", e)
        }
    }

    // --- what a widget shows -----------------------------------------------------------------
    fun config(ctx: Context, id: Int): JSONObject? = prefs(ctx).getString("w$id", null)?.let { JSONObject(it) }

    fun save(ctx: Context, id: Int, config: JSONObject) = prefs(ctx).edit().putString("w$id", config.toString()).apply()

    fun forget(ctx: Context, ids: IntArray) {
        val e = prefs(ctx).edit()
        ids.forEach { e.remove("w$it").remove("drawn$it"); synchronized(painted) { painted.remove(it) } }
        e.apply()
    }

    fun typeOf(ctx: Context, id: Int): String {
        val name = AppWidgetManager.getInstance(ctx).getAppWidgetInfo(id)?.provider?.className
        return PROVIDERS.entries.firstOrNull { it.value.name == name }?.key ?: "device"
    }

    /** Numbers of all placed widgets with their type. */
    private fun all(ctx: Context): List<Pair<Int, String>> {
        val m = AppWidgetManager.getInstance(ctx) ?: return emptyList()
        return PROVIDERS.flatMap { (type, c) -> m.getAppWidgetIds(ComponentName(ctx, c)).map { it to type } }
    }

    // --- talking to the backend ---------------------------------------------------------------
    /** The login belongs to an address of the backend; it has two of them and the user may have signed in at the other one. */
    private fun login(ctx: Context, at: String): String? = try {
        val cm = CookieManager.getInstance()
        val own = cm.getCookie(at)
        fun session(c: String?) = c?.split(";")?.map { it.trim() }?.firstOrNull { it.startsWith("hc_session=") }
        if (session(own) != null) own
        else listOf(ServerAddr.publicUrl(ctx), ServerAddr.local(ctx)).filter { it.isNotEmpty() && it != at }
            .firstNotNullOfOrNull { session(cm.getCookie(it)) }?.let { if (own.isNullOrEmpty()) it else "$own; $it" } ?: own
    } catch (_: Exception) {
        null
    }

    private fun open(ctx: Context, at: String, path: String, wait: Int): HttpURLConnection {
        val c = URL(at + path).openConnection() as HttpURLConnection
        c.connectTimeout = wait
        c.readTimeout = 12000
        c.instanceFollowRedirects = false
        c.setRequestProperty("Accept-Language", Lang.code(ctx))
        login(ctx, at)?.let { c.setRequestProperty("Cookie", it) }
        return c
    }

    /** Off the main thread. Null = the backend was not reached. */
    fun call(ctx: Context, path: String, body: JSONObject? = null): JSONObject? {
        val local = ServerAddr.local(ctx)
        val fresh = base.isNotEmpty() && (base == local || base == ServerAddr.publicUrl(ctx)) && System.currentTimeMillis() - baseAt < 60_000
        val order = (if (fresh) listOf(base) else emptyList()) + listOf(local, ServerAddr.publicUrl(ctx))
        for (at in order.filter { it.isNotEmpty() }.distinct()) {
            // the home address is the same in many networks, the login goes only to our backend
            if (!(fresh && at == base) && !ServerAddr.trusted(ctx, at)) continue
            var sent = false
            try {
                val c = open(ctx, at, path, if (at == local) 1500 else 6000)
                if (body != null) {
                    c.requestMethod = "POST"
                    c.doOutput = true
                    c.setRequestProperty("Content-Type", "application/json")
                    c.connect()
                    sent = true
                    c.outputStream.use { it.write(body.toString().toByteArray()) }
                }
                val code = c.responseCode
                val text = (if (code < 400) c.inputStream else c.errorStream)?.bufferedReader()?.use { it.readText() } ?: ""
                c.disconnect()
                if (code == 401) throw SignedOut()
                val json = try { JSONObject(text) } catch (_: Exception) { null }  // null: not ours, e.g. a login of a proxy
                if (code == 200 && json != null) {
                    base = at
                    baseAt = System.currentTimeMillis()
                    return json
                }
                if (json != null && code in 400..599) throw Refused(json.optString("error").ifEmpty { "HTTP $code" })
            } catch (e: SignedOut) {
                throw e
            } catch (e: Refused) {
                throw e
            } catch (e: Exception) {
                if (at == base) base = ""
                if (sent && body?.has("do") == true) return null  // it may have been carried out, never twice
            }
        }
        return null
    }

    // --- refreshing -----------------------------------------------------------------------------
    /** Paints the widgets again; what = a tap to carry out first. Off the main thread. False = the backend was not reached. */
    fun refresh(ctx: Context, what: JSONObject? = null, draw: Boolean = true): Boolean {
        val m = AppWidgetManager.getInstance(ctx) ?: return true
        val list = all(ctx)
        val p = prefs(ctx)
        if (list.isEmpty() && !p.getBoolean("known", false)) return true
        if (ServerAddr.local(ctx).isEmpty() && ServerAddr.publicUrl(ctx).isEmpty()) {
            list.forEach { (id, _) -> message(ctx, m, id, R.string.w_signin) }
            return true
        }
        var phone = p.getString("phone", "") ?: ""
        if (phone.isEmpty()) {
            phone = UUID.randomUUID().toString()
            p.edit().putString("phone", phone).apply()
        }
        val body = JSONObject().put("phone", phone)
        val specs = JSONArray()
        if (draw) for ((id, type) in list) {
            val conf = config(ctx, id) ?: (if (type == "weather") JSONObject().put("items", JSONArray().put("outdoor")) else null) ?: continue
            specs.put(
                JSONObject().put("n", id).put("type", type).put("items", conf.getJSONArray("items"))
                    .put("opt", conf.optJSONObject("opt") ?: JSONObject()).put("sizes", sizes(ctx, m, id)).put("night", nights(ctx))
            )
        }
        body.put("widgets", specs).put("all", draw)
        p.getString("push", null)?.let { body.put("push", it) }
        ctx.getSharedPreferences(WebActivity.PREFS, Context.MODE_PRIVATE).getString("ui.hcWIcons", "")?.let { body.put("icons", it) }
        if (what != null) body.put("do", what)
        val r = try {
            call(ctx, "/api/widgets", body) ?: run {
                list.filter { (id, _) -> synchronized(painted) { id !in painted } && !p.getBoolean("drawn$id", false) }
                    .forEach { (id, _) -> message(ctx, m, id, R.string.w_offline) }
                return false
            }
        } catch (_: SignedOut) {
            list.forEach { (id, _) -> message(ctx, m, id, R.string.w_signin) }
            return true
        }
        if (!draw) return true
        p.edit().putBoolean("known", list.isNotEmpty()).apply()
        val again = r.optInt("again")
        if (again > 0) try {  // a question "Open?" ends, a gate arrives
            ctx.getSystemService(JobScheduler::class.java)?.schedule(
                JobInfo.Builder(JOB_ONCE, ComponentName(ctx, WidgetJob::class.java)).setMinimumLatency(again * 1000L)
                    .setOverrideDeadline(again * 1000L + 5000L).build()
            )
        } catch (_: Exception) {
        }
        val paint = WidgetPaint(ctx, r.optString("font")) { file(ctx, it) }
        val got = r.getJSONArray("widgets")
        for (i in 0 until got.length()) {
            val w = got.getJSONObject(i)
            val id = w.getInt("n")
            val look = r.optString("font") + w.toString()
            if (synchronized(painted) { painted[id] } == look) continue
            try {
                m.updateAppWidget(id, views(ctx, id, w.getJSONArray("views"), paint))
                synchronized(painted) {
                    if (paint.complete) painted.put(id, look) else painted.remove(id)
                }
                if (!p.getBoolean("drawn$id", false)) p.edit().putBoolean("drawn$id", true).apply()
            } catch (e: Exception) {
                android.util.Log.w("Widgets", "widget $id not painted", e)
            }
        }
        return true
    }

    private fun night(ctx: Context) =
        (ctx.resources.configuration.uiMode and Configuration.UI_MODE_NIGHT_MASK) == Configuration.UI_MODE_NIGHT_YES

    /** From Android 12 a widget holds both pictures and the phone switches them by itself. */
    private fun nights(ctx: Context): JSONArray =
        if (Build.VERSION.SDK_INT >= 31) JSONArray().put(false).put(true) else JSONArray().put(night(ctx))

    /** Sizes in dp: from Android 12 all the launcher uses, before it one for a phone held upright and one for a phone on its side. */
    private fun sizes(ctx: Context, m: AppWidgetManager, id: Int): JSONArray {
        val o: Bundle = m.getAppWidgetOptions(id) ?: Bundle()
        val out = LinkedHashSet<Pair<Int, Int>>()
        if (Build.VERSION.SDK_INT >= 31) {
            @Suppress("DEPRECATION")
            o.getParcelableArrayList<SizeF>(AppWidgetManager.OPTION_APPWIDGET_SIZES)?.forEach { out.add(it.width.roundToInt() to it.height.roundToInt()) }
        }
        if (out.isEmpty()) {
            val minW = o.getInt(AppWidgetManager.OPTION_APPWIDGET_MIN_WIDTH)
            val maxW = o.getInt(AppWidgetManager.OPTION_APPWIDGET_MAX_WIDTH)
            val minH = o.getInt(AppWidgetManager.OPTION_APPWIDGET_MIN_HEIGHT)
            val maxH = o.getInt(AppWidgetManager.OPTION_APPWIDGET_MAX_HEIGHT)
            if (minW > 0 && maxH > 0) out.add(minW to maxH)
            if (maxW > 0 && minH > 0) out.add(maxW to minH)
        }
        if (out.isEmpty()) {
            val d = ctx.resources.displayMetrics.density
            val info = m.getAppWidgetInfo(id)
            out.add(((info?.minWidth ?: 0) / d).roundToInt() to ((info?.minHeight ?: 0) / d).roundToInt())
        }
        return JSONArray().also { a ->
            out.take(4).forEach { (w, h) -> a.put(JSONArray().put(w.coerceIn(40, 2000)).put(h.coerceIn(40, 2000))) }
        }
    }

    // --- painting ---------------------------------------------------------------------------------
    private fun views(ctx: Context, id: Int, list: JSONArray, paint: WidgetPaint): RemoteViews {
        val dm = ctx.resources.displayMetrics
        val all = (0 until list.length()).map { list.getJSONObject(it) }
        val area = all.sumOf { it.getDouble("w") * it.getDouble("h") } * dm.density * dm.density
        // Android allows the pictures of one widget 1.5 screens together
        val scale = dm.density * minOf(1.0, sqrt(1.25 * dm.widthPixels * dm.heightPixels / area)).toFloat()
        val bySize = LinkedHashMap<Pair<Double, Double>, MutableList<JSONObject>>()
        all.forEach { bySize.getOrPut(it.getDouble("w") to it.getDouble("h")) { ArrayList() }.add(it) }
        val made = bySize.entries.mapIndexed { n, (size, pair) -> size to one(ctx, id, n, pair, paint, scale) }
        if (made.size == 1) return made[0].second
        if (Build.VERSION.SDK_INT >= 31) return RemoteViews(made.associate { (s, v) -> SizeF(s.first.toFloat(), s.second.toFloat()) to v })
        return RemoteViews(made[1].second, made[0].second)  // on its side, upright
    }

    private fun one(ctx: Context, id: Int, n: Int, pair: List<JSONObject>, paint: WidgetPaint, scale: Float): RemoteViews {
        val v = RemoteViews(ctx.packageName, R.layout.widget)
        val day: Bitmap = paint.bitmap(pair[0], scale)
        if (Build.VERSION.SDK_INT >= 31 && pair.size > 1)
            v.setIcon(R.id.w_img, "setImageIcon", Icon.createWithBitmap(day), Icon.createWithBitmap(paint.bitmap(pair[1], scale)))
        else v.setImageViewBitmap(R.id.w_img, day)
        v.removeAllViews(R.id.w_zones)
        val d = ctx.resources.displayMetrics.density
        val w = pair[0].getDouble("w")
        val h = pair[0].getDouble("h")
        val taps = pair[0].getJSONArray("taps")
        for (i in 0 until taps.length()) {
            val t = taps.getJSONArray(i)
            val z = RemoteViews(ctx.packageName, R.layout.widget_zone)
            fun px(x: Double) = (x * d).roundToInt().coerceAtLeast(0)
            z.setViewPadding(R.id.w_zone, px(t.getDouble(0)), px(t.getDouble(1)),
                px(w - t.getDouble(0) - t.getDouble(2)), px(h - t.getDouble(1) - t.getDouble(3)))
            z.setOnClickPendingIntent(R.id.w_hit, pending(ctx, id, "$n/$i", t.getJSONObject(4)))
            v.addView(R.id.w_zones, z)
        }
        return v
    }

    private fun pending(ctx: Context, id: Int, place: String, what: JSONObject): PendingIntent {
        val flags = PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE
        val uri = Uri.parse("hcwidget://$id/$place")  // makes the intents of all places different
        val action = what.optJSONObject("do")
        if (action != null) return PendingIntent.getBroadcast(
            ctx, 0, Intent(ctx, WidgetTap::class.java).setAction(ACTION_TAP).setData(uri).putExtra("do", action.toString())
                .addFlags(Intent.FLAG_RECEIVER_FOREGROUND), flags
        )
        return PendingIntent.getActivity(
            ctx, 0, Intent(ctx, WebActivity::class.java).setAction(Intent.ACTION_MAIN).setData(uri)
                .putExtra(WebActivity.EXTRA_OPEN, what.optString("open")).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK), flags
        )
    }

    /** Instead of the picture: the user is not signed in, or the backend has never been reached. */
    private fun message(ctx: Context, m: AppWidgetManager, id: Int, text: Int) {
        val v = RemoteViews(ctx.packageName, R.layout.widget_message)
        v.setTextViewText(R.id.w_text, Lang.text(ctx, text))
        v.setOnClickPendingIntent(R.id.w_text, pending(ctx, id, "message", JSONObject().put("open", "")))
        synchronized(painted) { painted.remove(id) }
        m.updateAppWidget(id, v)
    }

    /** A picture or a font, kept for a month. Null = it cannot be had now. */
    private fun file(ctx: Context, src: String): ByteArray? {
        val dir = java.io.File(ctx.cacheDir, "widget").apply { mkdirs() }
        val f = java.io.File(dir, src.replace(Regex("[^A-Za-z0-9._-]"), "_").takeLast(120))
        val old = System.currentTimeMillis() - 30L * 24 * 3600 * 1000
        if (f.exists() && f.lastModified() > old) return f.readBytes()
        dir.listFiles()?.filter { it.lastModified() < old }?.forEach { it.delete() }
        return try {
            val c = if (src.startsWith("/")) open(ctx, base.ifEmpty { ServerAddr.publicUrl(ctx) }, src, 6000)
            else (URL(src).openConnection() as HttpURLConnection).apply { connectTimeout = 6000; readTimeout = 10000 }
            // the rules of OpenStreetMap ask for the name of the app
            c.setRequestProperty("User-Agent", "HousecontrolApp/" + ctx.packageManager.getPackageInfo(ctx.packageName, 0).versionName +
                " (+https://github.com/tlkounev/housecontrol)")
            val data = if (c.responseCode == 200) c.inputStream.use { it.readBytes() } else null
            c.disconnect()
            data?.also { f.writeBytes(it) }
        } catch (_: Exception) {
            null
        }
    }

    // --- when to refresh --------------------------------------------------------------------------
    /** After a widget was added, a reboot, an update or a start of the app. */
    fun start(ctx: Context, done: (() -> Unit)? = null) {
        val app = ctx.applicationContext
        val js = app.getSystemService(JobScheduler::class.java)
        if (all(app).isEmpty()) {
            js?.cancel(JOB_PERIODIC)
            bg {
                try { refresh(app) } finally { done?.invoke() }
            }  // tells the backend that there are none
            return
        }
        try {
            if (js != null && js.getPendingJob(JOB_PERIODIC) == null) js.schedule(
                JobInfo.Builder(JOB_PERIODIC, ComponentName(app, WidgetJob::class.java)).setRequiredNetworkType(JobInfo.NETWORK_TYPE_ANY)
                    .setPeriodic(30 * 60 * 1000L).setPersisted(true).build()
            )
        } catch (e: Exception) {
            android.util.Log.w("Widgets", "periodic job not scheduled", e)
        }
        try {
            if (FirebaseApp.getApps(app).isNotEmpty()) FirebaseMessaging.getInstance().token.addOnSuccessListener { newAddress(app, it) }
        } catch (_: Exception) {  // no Google services on the phone
        }
        later(app, done)
    }

    /** The phone was woken up by the backend; returns when it is done. Off the main thread. */
    fun woken(ctx: Context) {
        val done = CountDownLatch(1)
        later(ctx) { done.countDown() }
        done.await(15, TimeUnit.SECONDS)
    }

    fun newAddress(ctx: Context, push: String) {
        if (all(ctx).isEmpty() || prefs(ctx).getString("push", "") == push) return
        prefs(ctx).edit().putString("push", push).apply()
        later(ctx)
    }

    /** Refresh now, or as soon as there is a network. */
    fun later(ctx: Context, done: (() -> Unit)? = null) {
        val app = ctx.applicationContext
        bg {
            val ok = try { refresh(app) } catch (_: Refused) { true } catch (e: Exception) {
                android.util.Log.w("Widgets", "not refreshed", e)
                true
            } finally {
                done?.invoke()
            }
            if (!ok) try {
                app.getSystemService(JobScheduler::class.java)?.schedule(
                    JobInfo.Builder(JOB_ONCE, ComponentName(app, WidgetJob::class.java)).setRequiredNetworkType(JobInfo.NETWORK_TYPE_ANY)
                        .setBackoffCriteria(60_000, JobInfo.BACKOFF_POLICY_EXPONENTIAL).build()
                )
            } catch (_: Exception) {
            }
        }
    }

    fun tap(ctx: Context, what: JSONObject, done: () -> Unit) = bg {
        try {
            // buttons of a television change nothing on the widgets
            val ok = refresh(ctx, what, draw = what.optString("a") != "key" || what.optString("v") == "power")
            if (!ok) toast(ctx, Lang.text(ctx, R.string.w_offline))
        } catch (e: Refused) {
            toast(ctx, e.message ?: "")
        } finally {
            done()
        }
    }

    private fun toast(ctx: Context, text: String) {
        Handler(Looper.getMainLooper()).post { Toast.makeText(ctx.applicationContext, text, Toast.LENGTH_LONG).show() }
    }

    /** The app's process was started only for this job or a message: keep it until the widgets are painted. */
    fun job(service: JobService, params: JobParameters) = bg {
        val ok = try { refresh(service.applicationContext) } catch (_: Refused) { true } catch (_: Exception) { false }
        service.jobFinished(params, !ok && params.jobId == JOB_ONCE)
    }
}

class WidgetTap : android.content.BroadcastReceiver() {
    override fun onReceive(ctx: Context, intent: Intent) {
        val what = intent.getStringExtra("do") ?: return
        val pending = goAsync()
        Widgets.tap(ctx.applicationContext, JSONObject(what)) { pending.finish() }
    }
}

class WidgetJob : JobService() {
    override fun onStartJob(params: JobParameters): Boolean {
        Widgets.job(this, params)
        return true
    }

    override fun onStopJob(params: JobParameters): Boolean = false
}

/** One entry in the list of widgets of the phone; they differ only in what they show. */
abstract class HomeWidget : AppWidgetProvider() {
    override fun onUpdate(ctx: Context, manager: AppWidgetManager, ids: IntArray) = keep { Widgets.start(ctx, it) }

    override fun onAppWidgetOptionsChanged(ctx: Context, manager: AppWidgetManager, id: Int, options: Bundle) = keep { Widgets.later(ctx, it) }

    override fun onDeleted(ctx: Context, ids: IntArray) {
        Widgets.forget(ctx, ids)
        keep { Widgets.start(ctx, it) }
    }

    /** The app may have been started only for this message, it must live until the widgets are painted. */
    private fun keep(work: (() -> Unit) -> Unit) {
        val pending: PendingResult? = goAsync()
        work { pending?.finish() }
    }
}

class DeviceWidget : HomeWidget()
class TilesWidget : HomeWidget()
class TvWidget : HomeWidget()
class CarWidget : HomeWidget()
class CarMapWidget : HomeWidget()
class WeatherWidget : HomeWidget()

/** A button that opens the app already listening. It shows nothing of the house, so nobody has to sign in for it or paint it again. */
class VoiceWidget : AppWidgetProvider() {
    override fun onUpdate(ctx: Context, manager: AppWidgetManager, ids: IntArray) {
        val tap = PendingIntent.getActivity(ctx, 7000, Intent(ctx, WebActivity::class.java).putExtra(WebActivity.EXTRA_OPEN, "voice")
            .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK), PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE)
        for (id in ids) manager.updateAppWidget(id, RemoteViews(ctx.packageName, R.layout.widget_voice).apply { setOnClickPendingIntent(R.id.voice, tap) })
    }
}
