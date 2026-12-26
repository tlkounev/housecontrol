package eu.housecontrol.app

import android.content.pm.ApplicationInfo
import android.media.MediaDescription
import android.media.MediaMetadata
import android.media.browse.MediaBrowser.MediaItem
import android.media.session.MediaSession
import android.media.session.PlaybackState
import android.net.Uri
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.os.SystemClock
import android.service.media.MediaBrowserService
import org.json.JSONObject
import java.util.concurrent.ExecutorService
import java.util.concurrent.Executors

/**
 * Android Auto: rooms, lights and the vacuum cleaner as a menu ([CarMenu]) the car draws itself, so it works while driving.
 * Android Auto accepts from outside Google Play (with "Unknown sources" on) only apps of some kinds, a media player is one of
 * them; the app therefore looks like a player whose "songs" are commands. It plays nothing and takes no audio focus.
 * Google Play would not accept this, an app for it has to use the templates of the Car App Library.
 */
class CarService : MediaBrowserService() {
    private lateinit var session: MediaSession
    private val main = Handler(Looper.getMainLooper())
    private val worker: ExecutorService = Executors.newSingleThreadExecutor()  // commands in the order of the taps
    private val loader: ExecutorService = Executors.newFixedThreadPool(2)

    override fun onCreate() {
        super.onCreate()
        session = MediaSession(this, "Housecontrol")
        session.setCallback(object : MediaSession.Callback() {
            override fun onPlayFromMediaId(mediaId: String?, extras: Bundle?) = run(mediaId)
            override fun onCustomAction(action: String, extras: Bundle?) = run(action)
        })
        session.setPlaybackState(playback(PlaybackState.STATE_NONE).build())
        session.isActive = true
        sessionToken = session.sessionToken
    }

    override fun onDestroy() {
        worker.shutdownNow()
        loader.shutdownNow()
        main.removeCallbacksAndMessages(null)
        session.release()
        super.onDestroy()
    }

    /** Whoever gets in can control the house: only Android Auto itself, installed as a part of the system. */
    override fun onGetRoot(clientPackageName: String, clientUid: Int, rootHints: Bundle?): BrowserRoot? {
        val known = clientPackageName == ANDROID_AUTO && packageManager.getPackagesForUid(clientUid)?.contains(ANDROID_AUTO) == true
        val system = known && try {
            packageManager.getApplicationInfo(ANDROID_AUTO, 0).flags and (ApplicationInfo.FLAG_SYSTEM or ApplicationInfo.FLAG_UPDATED_SYSTEM_APP) != 0
        } catch (_: Exception) {
            false
        }
        if (!system) return null
        val extras = Bundle()
        extras.putBoolean("android.media.browse.CONTENT_STYLE_SUPPORTED", true)
        extras.putInt("android.media.browse.CONTENT_STYLE_BROWSABLE_HINT", STYLE_LIST)
        extras.putInt("android.media.browse.CONTENT_STYLE_PLAYABLE_HINT", STYLE_LIST)
        return BrowserRoot(CarMenu.ROOT, extras)
    }

    override fun onLoadChildren(parentId: String, result: Result<MutableList<MediaItem>>) {
        result.detach()
        loader.execute {
            val items = try {
                CarMenu.children(Backend.get(this, OVERVIEW), parentId).ifEmpty { listOf(note("Nic k ovládání")) }
            } catch (e: Exception) {
                listOf(note((e as? Backend.Failure)?.message ?: "Backend neodpovídá"))
            }
            val list = items.map { mediaItem(it) }.toMutableList()
            main.post { result.sendResult(list) }
        }
    }

    private fun note(text: String) = CarMenu.Item("note", text, "", "room")

    private fun mediaItem(i: CarMenu.Item): MediaItem {
        val d = MediaDescription.Builder().setMediaId(i.id).setTitle(i.title)
            .setIconUri(Uri.parse("android.resource://$packageName/drawable/car_${i.icon}"))
        if (i.subtitle.isNotEmpty()) d.setSubtitle(i.subtitle)
        return MediaItem(d.build(), if (i.folder) MediaItem.FLAG_BROWSABLE else MediaItem.FLAG_PLAYABLE)
    }

    /** A tap in the menu or on a button of the screen the car opens after it. */
    private fun run(id: String?) {
        val p = (id ?: "").split("|")
        if (p.size != 4 || p[0] != "do") return
        val (_, kind, thing, what) = p
        worker.execute {
            try {
                val ov = Backend.get(this, OVERVIEW)
                CarMenu.command(ov, kind, thing, what)?.let { Backend.post(this, it.path, it.body) }
                show(Backend.get(this, OVERVIEW), kind, thing)
                main.postDelayed({ refresh(kind, thing) }, 2500)  // devices report their new state a moment later
            } catch (e: Exception) {
                val text = (e as? Backend.Failure)?.message ?: "Backend neodpovídá"
                main.post { session.setPlaybackState(playback(PlaybackState.STATE_ERROR).setErrorMessage(text).build()) }
            }
        }
    }

    private fun refresh(kind: String, thing: String) {
        if (worker.isShutdown) return
        worker.execute {
            try {
                show(Backend.get(this, OVERVIEW), kind, thing)
            } catch (_: Exception) {
            }
        }
    }

    /** The screen after a tap: what was controlled, its state and its commands as buttons; the open menus are read again. */
    private fun show(ov: JSONObject, kind: String, thing: String) {
        val name = CarMenu.name(ov, kind, thing)
        val state = CarMenu.state(ov, kind, thing)
        val buttons = CarMenu.commands(ov, kind, thing)
        main.post {
            session.setMetadata(MediaMetadata.Builder()
                .putString(MediaMetadata.METADATA_KEY_MEDIA_ID, "do|$kind|$thing")
                .putString(MediaMetadata.METADATA_KEY_TITLE, name).putString(MediaMetadata.METADATA_KEY_DISPLAY_TITLE, name)
                .putString(MediaMetadata.METADATA_KEY_ARTIST, state).putString(MediaMetadata.METADATA_KEY_DISPLAY_SUBTITLE, state)
                .build())
            val b = playback(PlaybackState.STATE_PAUSED)
            for (x in buttons) {
                val icon = when (x.icon) {
                    "plus" -> R.drawable.car_plus
                    "minus" -> R.drawable.car_minus
                    "play" -> R.drawable.car_play
                    "pause" -> R.drawable.car_pause
                    "dock" -> R.drawable.car_dock
                    else -> R.drawable.car_power
                }
                b.addCustomAction(PlaybackState.CustomAction.Builder(x.id, x.title, icon).build())
            }
            session.setPlaybackState(b.build())
            for (parent in listOf(CarMenu.ROOMS, CarMenu.LIGHTS, CarMenu.VACUUMS, "$kind|$thing")) notifyChildrenChanged(parent)
        }
    }

    private fun playback(state: Int): PlaybackState.Builder = PlaybackState.Builder()
        .setActions(PlaybackState.ACTION_PLAY_FROM_MEDIA_ID)
        .setState(state, 0L, 0f, SystemClock.elapsedRealtime())

    private companion object {
        const val ANDROID_AUTO = "com.google.android.projection.gearhead"
        const val OVERVIEW = "/api/overview"
        const val STYLE_LIST = 1
    }
}
