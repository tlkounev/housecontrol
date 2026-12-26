package eu.housecontrol.app

import android.content.ComponentName
import android.content.Context
import android.content.pm.PackageManager
import android.content.pm.ShortcutManager

/**
 * The launcher icon shows whether this phone is home: two launcher entries (activity aliases in the manifest),
 * ".MainActivity" with the plain icon and ".MainActivityHome" with a small green house badge; exactly one is
 * enabled. ".MainActivity" keeps the name of the launcher entry of older versions, so the icon already on the home
 * screen stays.
 *
 * Switching a launcher entry can close the app, so it happens only while the app is not in the foreground
 * (after a report in the background, or when the app goes to the background).
 */
object AppIcon {
    private const val PLAIN = "eu.housecontrol.app.MainActivity"
    private const val HOME = "eu.housecontrol.app.MainActivityHome"

    /** How many screens of the app are visible (the phone and the car have their own). */
    @Volatile
    var shown = 0

    /** Home as the backend sees this phone: inside the radius at the last position check, or on the home network
     *  within the last 25 minutes. False when presence is off. */
    private fun home(ctx: Context): Boolean {
        val p = ctx.getSharedPreferences("presence", Context.MODE_PRIVATE)
        if (p.getString("token", null) == null) return false
        return p.getBoolean("lastHome", false) || System.currentTimeMillis() - p.getLong("lanTs", 0L) < 25 * 60_000L
    }

    private fun enabled(pm: PackageManager, c: ComponentName, byDefault: Boolean): Boolean =
        when (pm.getComponentEnabledSetting(c)) {
            PackageManager.COMPONENT_ENABLED_STATE_ENABLED -> true
            PackageManager.COMPONENT_ENABLED_STATE_DEFAULT -> byDefault
            else -> false
        }

    /** Switches the icon when it differs from the state; never while the app is on screen. */
    fun refresh(ctx: Context) {
        if (shown > 0) return
        try {
            val pm = ctx.packageManager
            val plain = ComponentName(ctx.packageName, PLAIN)
            val home = ComponentName(ctx.packageName, HOME)
            val want = home(ctx)
            if (enabled(pm, home, false) == want && enabled(pm, plain, true) == !want) return
            // enable the new entry first, so there is always one launcher entry
            pm.setComponentEnabledSetting(if (want) home else plain, PackageManager.COMPONENT_ENABLED_STATE_ENABLED, PackageManager.DONT_KILL_APP)
            pm.setComponentEnabledSetting(if (want) plain else home, PackageManager.COMPONENT_ENABLED_STATE_DISABLED, PackageManager.DONT_KILL_APP)
        } catch (e: Exception) {
            android.util.Log.w("AppIcon", "switch failed", e)
        }
    }

    /** The home-screen shortcut of 0.1.14 is no longer needed: disabled, with a note to remove it. */
    fun dropOldShortcut(ctx: Context) {
        try {
            val sm = ctx.getSystemService(ShortcutManager::class.java) ?: return
            if (sm.pinnedShortcuts.any { it.id == "status" && it.isEnabled }) {
                sm.disableShortcuts(listOf("status"), "Odeber tohoto zástupce – stav teď ukazuje ikona aplikace")
            }
        } catch (_: Exception) {
        }
    }
}
