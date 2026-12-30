package eu.housecontrol.app

import android.content.Context
import android.graphics.Bitmap
import android.graphics.BitmapFactory
import android.graphics.Canvas
import android.graphics.Color
import android.graphics.ColorMatrix
import android.graphics.ColorMatrixColorFilter
import android.graphics.LinearGradient
import android.graphics.Paint
import android.graphics.Path
import android.graphics.RectF
import android.graphics.Shader
import android.graphics.Typeface
import android.os.Build
import android.text.TextPaint
import android.text.TextUtils
import org.json.JSONArray
import org.json.JSONObject

/** Paints the shapes from the backend, see the beginning of backend/app/widgets.py for their list. */
class WidgetPaint(private val ctx: Context, private val font: String, private val load: (String) -> ByteArray?) {
    /** False = a picture could not be loaded, the widget has to be painted again later. */
    var complete = true
        private set
    private val fonts = HashMap<Int, Typeface>()
    private val pictures = HashMap<String, Bitmap?>()

    fun bitmap(view: JSONObject, scale: Float): Bitmap {
        val w = (view.getDouble("w") * scale).toInt().coerceAtLeast(1)
        val h = (view.getDouble("h") * scale).toInt().coerceAtLeast(1)
        val b = Bitmap.createBitmap(w, h, Bitmap.Config.ARGB_8888)
        val c = Canvas(b)
        c.scale(scale, scale)
        draw(c, view.getJSONArray("ops"))
        return b
    }

    private fun draw(c: Canvas, ops: JSONArray) {
        for (i in 0 until ops.length()) {
            val o = ops.getJSONArray(i)
            fun f(n: Int) = o.getDouble(n).toFloat()
            when (o.getString(0)) {
                "r" -> {
                    val r = RectF(f(1), f(2), f(1) + f(3), f(2) + f(4))
                    val p = Paint(Paint.ANTI_ALIAS_FLAG)
                    if (color(p, o.get(6))) c.drawRoundRect(r, f(5), f(5), p)
                    p.shader = null
                    if (color(p, o.get(7))) {
                        p.style = Paint.Style.STROKE
                        p.strokeWidth = f(8)
                        c.drawRoundRect(r, f(5), f(5), p)
                    }
                }
                "t" -> text(c, o)
                "p" -> {
                    val path = path(o.getString(6))
                    val p = Paint(Paint.ANTI_ALIAS_FLAG)
                    val col = Color.parseColor(o.getString(4))
                    c.save()
                    c.translate(f(1), f(2))
                    c.scale(f(3), f(3))
                    p.color = col
                    if (f(7) > 0) {
                        p.alpha = (Color.alpha(col) * f(7)).toInt()
                        c.drawPath(path, p)
                        p.color = col
                    }
                    p.style = Paint.Style.STROKE
                    p.strokeWidth = f(5)
                    p.strokeCap = Paint.Cap.ROUND
                    p.strokeJoin = Paint.Join.ROUND
                    c.drawPath(path, p)
                    c.restore()
                }
                "i" -> {
                    val src = o.getString(5)
                    val b = pictures.getOrPut(src) { load(src)?.let { BitmapFactory.decodeByteArray(it, 0, it.size) } }
                    if (b == null) complete = false
                    else {
                        val p = Paint(Paint.FILTER_BITMAP_FLAG)
                        o.optJSONArray(6)?.let { m -> p.colorFilter = ColorMatrixColorFilter(ColorMatrix(FloatArray(20) { m.getDouble(it).toFloat() })) }
                        c.drawBitmap(b, null, RectF(f(1), f(2), f(1) + f(3), f(2) + f(4)), p)
                    }
                }
                "c" -> {
                    val r = o.getJSONArray(5)
                    val path = Path()
                    path.addRoundRect(RectF(f(1), f(2), f(1) + f(3), f(2) + f(4)), FloatArray(8) { r.getDouble(it / 2).toFloat() }, Path.Direction.CW)
                    c.save()
                    c.clipPath(path)
                    draw(c, o.getJSONArray(6))
                    c.restore()
                }
            }
        }
    }

    /** A colour or a gradient; false = nothing to paint. */
    private fun color(p: Paint, v: Any): Boolean {
        if (v is String) p.color = Color.parseColor(v)
        else if (v is JSONObject) {
            val g = v.getJSONArray("g")
            val s = v.getJSONArray("s")
            val n = s.length()
            p.color = Color.BLACK
            p.shader = LinearGradient(
                g.getDouble(0).toFloat(), g.getDouble(1).toFloat(), g.getDouble(2).toFloat(), g.getDouble(3).toFloat(),
                IntArray(n) { Color.parseColor(s.getJSONArray(it).getString(1)) }, FloatArray(n) { s.getJSONArray(it).getDouble(0).toFloat() },
                Shader.TileMode.CLAMP
            )
        } else return false
        return true
    }

    private fun text(c: Canvas, o: JSONArray) {
        val w = o.getDouble(3).toFloat()
        val size = o.getDouble(4).toFloat()
        val p = TextPaint(Paint.ANTI_ALIAS_FLAG or Paint.SUBPIXEL_TEXT_FLAG)
        p.typeface = typeface(o.getInt(5))
        p.color = Color.parseColor(o.getString(6))
        p.textSize = size
        var s = o.getString(8)
        while (p.measureText(s) > w && p.textSize > size * .72f) p.textSize -= .5f
        if (p.measureText(s) > w) s = TextUtils.ellipsize(s, p, w, TextUtils.TruncateAt.END).toString()
        val x = o.getDouble(1).toFloat()
        p.textAlign = when (o.getString(7)) { "c" -> Paint.Align.CENTER; "r" -> Paint.Align.RIGHT; else -> Paint.Align.LEFT }
        val cap = android.graphics.Rect().also { p.getTextBounds("H", 0, 1, it) }.height()
        c.drawText(s, when (p.textAlign) { Paint.Align.CENTER -> x + w / 2; Paint.Align.RIGHT -> x + w; else -> x }, o.getDouble(2).toFloat() + cap / 2f, p)
    }

    private fun typeface(weight: Int): Typeface = fonts.getOrPut(weight) {
        if (font.matches(Regex("[a-z-]{1,30}"))) try {
            val name = "/widget/$font-${if (weight >= 600) 700 else if (weight >= 400) 500 else 300}.ttf"
            val data = load(name)
            if (data == null) complete = false
            else {
                val f = java.io.File.createTempFile("font", ".ttf", ctx.cacheDir)
                try {
                    f.writeBytes(data)
                    return@getOrPut Typeface.createFromFile(f)
                } finally {
                    f.delete()
                }
            }
        } catch (_: Exception) {
        }
        if (Build.VERSION.SDK_INT >= 28) Typeface.create(Typeface.DEFAULT, weight, false)
        else Typeface.create(if (weight >= 600) "sans-serif" else "sans-serif-medium", if (weight >= 600) Typeface.BOLD else Typeface.NORMAL)
    }

    /** M, L, C and Z with absolute numbers. */
    private fun path(d: String): Path {
        val out = Path()
        for (m in Regex("([MLCZ])([^MLCZ]*)").findAll(d)) {
            val a = m.groupValues[2].trim().split(' ').filter { it.isNotEmpty() }.map { it.toFloat() }
            when (m.groupValues[1]) {
                "M" -> out.moveTo(a[0], a[1])
                "L" -> out.lineTo(a[0], a[1])
                "C" -> out.cubicTo(a[0], a[1], a[2], a[3], a[4], a[5])
                else -> out.close()
            }
        }
        return out
    }
}
