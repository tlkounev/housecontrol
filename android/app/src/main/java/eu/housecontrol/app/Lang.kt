package eu.housecontrol.app

import android.content.Context
import android.content.res.Configuration
import java.util.Locale

/** Texts of the app in the language chosen in the web UI; until something is chosen in the language of the phone. */
object Lang {
    private const val KEY = "lang"

    fun set(ctx: Context, code: String) {
        val p = ctx.getSharedPreferences(WebActivity.PREFS, Context.MODE_PRIVATE)
        if (!Regex("[a-z]{2}").matches(code) || p.getString(KEY, "") == code) return
        p.edit().putString(KEY, code).apply()
        if (Notify.configured(ctx)) Notify.channels(ctx)  // their names are shown in the system settings
    }

    /** For the backend: the chosen one, or the one of the phone. */
    fun code(ctx: Context): String = ctx.getSharedPreferences(WebActivity.PREFS, Context.MODE_PRIVATE).getString(KEY, "").orEmpty()
        .ifEmpty { ctx.resources.configuration.locales[0].toLanguageTag() }

    fun text(ctx: Context, id: Int, vararg args: Any): String {
        val code = ctx.getSharedPreferences(WebActivity.PREFS, Context.MODE_PRIVATE).getString(KEY, "") ?: ""
        if (code.isEmpty()) return ctx.getString(id, *args)
        val c = Configuration(ctx.resources.configuration)
        c.setLocale(Locale(code))
        return ctx.createConfigurationContext(c).getString(id, *args)
    }
}
