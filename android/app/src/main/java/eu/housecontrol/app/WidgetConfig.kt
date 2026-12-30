package eu.housecontrol.app

import android.app.Activity
import android.appwidget.AppWidgetManager
import android.content.Intent
import android.os.Build
import android.os.Bundle
import android.view.Gravity
import android.view.View
import android.view.WindowInsets
import android.widget.Button
import android.widget.CheckBox
import android.widget.CompoundButton
import android.widget.LinearLayout
import android.widget.ProgressBar
import android.widget.RadioButton
import android.widget.ScrollView
import android.widget.TextView
import org.json.JSONArray
import org.json.JSONObject

/** Opened by the phone when a widget is added (and by its settings later): what should it show. The offer and its texts are the backend's. */
class WidgetConfig : Activity() {
    private var id = AppWidgetManager.INVALID_APPWIDGET_ID
    private lateinit var box: LinearLayout
    private val picked = LinkedHashSet<String>()  // in the order they were picked
    private var show = "range"
    private var busy = false                      // buttons are being set by the program

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        id = intent.getIntExtra(AppWidgetManager.EXTRA_APPWIDGET_ID, AppWidgetManager.INVALID_APPWIDGET_ID)
        setResult(RESULT_CANCELED, Intent().putExtra(AppWidgetManager.EXTRA_APPWIDGET_ID, id))
        if (id == AppWidgetManager.INVALID_APPWIDGET_ID) return finish()
        Widgets.config(this, id)?.let { c ->
            val a = c.getJSONArray("items")
            for (i in 0 until a.length()) picked.add(a.getString(i))
            show = c.optJSONObject("opt")?.optString("show") ?: show
        }
        val scroll = ScrollView(this)
        scroll.setBackgroundColor(getColor(R.color.page_bg))
        scroll.isFillViewport = true
        box = LinearLayout(this)
        box.orientation = LinearLayout.VERTICAL
        box.setPadding(dp(22), dp(18), dp(22), dp(22))
        scroll.addView(box)
        scroll.setOnApplyWindowInsetsListener { v, insets ->
            if (Build.VERSION.SDK_INT >= 30) {
                val b = insets.getInsets(WindowInsets.Type.systemBars() or WindowInsets.Type.displayCutout())
                v.setPadding(b.left, b.top, b.right, b.bottom)
            } else @Suppress("DEPRECATION") v.setPadding(insets.systemWindowInsetLeft, insets.systemWindowInsetTop, insets.systemWindowInsetRight, insets.systemWindowInsetBottom)
            insets
        }
        setContentView(scroll)
        load()
    }

    private fun load() {
        box.removeAllViews()
        box.gravity = Gravity.CENTER
        box.addView(ProgressBar(this))
        val type = Widgets.typeOf(this, id)
        Widgets.bg {
            var error = 0
            val r = try {
                Widgets.call(applicationContext, "/api/widgets/choices?type=$type").also { if (it == null) error = R.string.w_offline }
            } catch (_: Widgets.SignedOut) {
                error = R.string.w_signin
                null
            } catch (_: Exception) {
                error = R.string.w_offline
                null
            }
            runOnUiThread { if (!isDestroyed) if (r != null) offer(r) else problem(error) }
        }
    }

    private fun problem(text: Int) {
        box.removeAllViews()
        box.addView(label(Lang.text(this, text), 17f).apply { gravity = Gravity.CENTER })
        if (text == R.string.w_signin) box.addView(button("Housecontrol") {
            startActivity(Intent(this, WebActivity::class.java).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK))
            finish()
        }) else box.addView(button(Lang.text(this, R.string.try_again)) { load() })
    }

    private fun offer(r: JSONObject) {
        val items = r.getJSONArray("items")
        val shows = r.getJSONArray("show")
        val multi = r.getBoolean("multi")
        if (items.length() == 1 && shows.length() == 0) {
            picked.clear()
            picked.add(items.getJSONObject(0).getString("id"))
            return done()
        }
        box.removeAllViews()
        box.gravity = Gravity.TOP
        if (items.length() == 0) {
            box.gravity = Gravity.CENTER
            box.addView(label(r.getString("none"), 17f).apply { gravity = Gravity.CENTER })
            box.addView(button(Lang.text(this, R.string.cancel)) { finish() })
            return
        }
        box.addView(label(r.getString("title"), 23f).apply { setPadding(0, 0, 0, dp(6)) })
        val known = (0 until items.length()).map { items.getJSONObject(it).getString("id") }
        picked.retainAll(known.toSet())
        if (picked.isEmpty() && !multi) picked.add(known[0])
        val add = button(r.getString("add")) { done() }
        add.isEnabled = picked.isNotEmpty()
        val radios = ArrayList<CompoundButton>()
        var group = ""
        for (i in 0 until items.length()) {
            val o = items.getJSONObject(i)
            if (o.getString("group") != group) {
                group = o.getString("group")
                box.addView(label(group, 14f).apply { alpha = .7f; setPadding(0, dp(16), 0, dp(2)) })
            }
            val key = o.getString("id")
            box.addView(choice(if (multi) CheckBox(this) else RadioButton(this).also { radios.add(it) }, o.getString("name"), key in picked) { me, on ->
                if (!multi && on) {
                    picked.clear()
                    radios.forEach { if (it !== me) it.isChecked = false }
                }
                if (on) picked.add(key) else picked.remove(key)
                add.isEnabled = picked.isNotEmpty()
            })
        }
        val ways = ArrayList<CompoundButton>()
        for (i in 0 until shows.length()) {
            val o = shows.getJSONArray(i)
            if (i == 0) box.addView(View(this), LinearLayout.LayoutParams(-1, dp(18)))
            box.addView(choice(RadioButton(this).also { ways.add(it) }, o.getString(1), o.getString(0) == show) { me, on ->
                if (on) {
                    show = o.getString(0)
                    ways.forEach { if (it !== me) it.isChecked = false }
                }
            })
        }
        box.addView(add)
    }

    private fun choice(b: CompoundButton, text: String, on: Boolean, change: (CompoundButton, Boolean) -> Unit): View {
        b.text = text
        b.textSize = 17f
        b.isChecked = on
        b.setTextColor(ink())
        b.minHeight = dp(48)
        b.setOnCheckedChangeListener { me, now ->
            if (busy) return@setOnCheckedChangeListener
            busy = true  // the others being switched off are not a choice of the user
            change(me, now)
            busy = false
        }
        b.layoutParams = LinearLayout.LayoutParams(-1, -2)
        return b
    }

    private fun done() {
        val opt = JSONObject().put("show", show)
        Widgets.save(this, id, JSONObject().put("items", JSONArray(picked.toList())).put("opt", opt))
        setResult(RESULT_OK, Intent().putExtra(AppWidgetManager.EXTRA_APPWIDGET_ID, id))
        Widgets.start(this)
        finish()
    }

    private fun ink() = getColor(R.color.widget_ink)

    private fun label(text: String, size: Float) = TextView(this).apply {
        this.text = text
        textSize = size
        setTextColor(ink())
    }

    private fun button(text: String, click: () -> Unit) = Button(this).apply {
        this.text = text
        isAllCaps = false
        textSize = 17f
        setOnClickListener { click() }
        layoutParams = LinearLayout.LayoutParams(-1, dp(56)).apply { topMargin = dp(22) }
    }

    private fun dp(v: Int): Int = (v * resources.displayMetrics.density).toInt()
}
