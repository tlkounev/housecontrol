package eu.housecontrol.app

import android.content.Context
import android.content.Intent
import android.content.pm.ShortcutInfo
import android.content.pm.ShortcutManager
import android.graphics.BitmapFactory
import android.graphics.drawable.Icon

/**
 * Home-screen shortcut whose icon shows whether this phone is home: the app icon with a small green house badge
 * at home, the plain app icon when away (or when presence is off).
 *
 * The launcher icon itself cannot change at runtime (switching activity aliases drops it from the home screen on
 * most launchers), so the user pins this shortcut once (Settings → Aplikace pro Android) and the app updates its
 * icon through ShortcutManager, which keeps it in place.
 */
object StatusIcon {
    private const val ID = "status"
    private const val PREFS = "statusIcon"

    private fun manager(ctx: Context): ShortcutManager? = ctx.getSystemService(ShortcutManager::class.java)

    fun supported(ctx: Context): Boolean = try {
        manager(ctx)?.isRequestPinShortcutSupported == true
    } catch (_: Exception) {
        false
    }

    fun pinned(ctx: Context): Boolean = try {
        manager(ctx)?.pinnedShortcuts?.any { it.id == ID } == true
    } catch (_: Exception) {
        false
    }

    /** Home according to the last confirmed position check; null = unknown / presence off. */
    private fun home(ctx: Context): Boolean {
        val p = ctx.getSharedPreferences("presence", Context.MODE_PRIVATE)
        return p.getString("token", null) != null && p.getBoolean("lastHome", false)
    }

    private fun info(ctx: Context, home: Boolean): ShortcutInfo {
        val bmp = BitmapFactory.decodeResource(ctx.resources, if (home) R.drawable.status_home else R.drawable.status_away)
        val launch = Intent(Intent.ACTION_MAIN)
            .setClass(ctx, MainActivity::class.java)
            .addCategory(Intent.CATEGORY_LAUNCHER)
            .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_RESET_TASK_IF_NEEDED)
        val name = ctx.getString(R.string.app_name)
        return ShortcutInfo.Builder(ctx, ID)
            .setShortLabel(name)
            .setLongLabel(if (home) "$name – doma" else name)
            .setIcon(Icon.createWithAdaptiveBitmap(bmp))
            .setIntent(launch)
            .build()
    }

    /** Asks the launcher to add the shortcut (the user confirms in a system dialog). */
    fun pin(ctx: Context): Boolean = try {
        val home = home(ctx)
        val ok = manager(ctx)?.requestPinShortcut(info(ctx, home), null) == true
        if (ok) ctx.getSharedPreferences(PREFS, Context.MODE_PRIVATE).edit().putBoolean("home", home).apply()
        ok
    } catch (e: Exception) {
        android.util.Log.w("StatusIcon", "pin failed", e)
        false
    }

    /** Updates the pinned shortcut when the state differs from what it shows (background updates are rate-limited). */
    fun refresh(ctx: Context, force: Boolean = false) {
        try {
            if (!pinned(ctx)) return
            val home = home(ctx)
            val p = ctx.getSharedPreferences(PREFS, Context.MODE_PRIVATE)
            if (!force && p.contains("home") && p.getBoolean("home", false) == home) return
            if (manager(ctx)?.updateShortcuts(listOf(info(ctx, home))) == true) p.edit().putBoolean("home", home).apply()
        } catch (e: Exception) {
            android.util.Log.w("StatusIcon", "update failed", e)
        }
    }
}
