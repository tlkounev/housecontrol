package eu.housecontrol.app

import android.annotation.TargetApi
import android.content.Context
import android.content.Intent
import android.graphics.Bitmap
import android.graphics.ImageDecoder
import android.net.Uri
import android.os.Build
import android.provider.DocumentsContract
import android.webkit.WebResourceResponse
import java.io.ByteArrayInputStream
import java.io.ByteArrayOutputStream
import java.io.InputStream
import kotlin.concurrent.thread
import kotlin.math.max

/**
 * Photos of the screensaver from a folder on this device, which the user picks in the system window. They are only shown by the
 * page on this device (see [WebActivity]) and never sent anywhere. Big ones are made smaller, which also turns HEIC into JPEG.
 */
object DevicePhotos {
    private class Photo(val uri: Uri, val type: String)

    private const val KEY = "photoTree"
    private const val MAX = 5000
    private const val SIDE = 2560
    private val AS_IS = setOf("image/gif", "image/webp")
    private val TYPES = AS_IS + setOf("image/jpeg", "image/png") + if (Build.VERSION.SDK_INT >= 28) setOf("image/heic", "image/heif") else emptySet()

    @Volatile private var found: List<Photo>? = null
    @Volatile private var scanning = false

    private fun prefs(context: Context) = context.getSharedPreferences(WebActivity.PREFS, Context.MODE_PRIVATE)

    private fun tree(context: Context): Uri? = prefs(context).getString(KEY, null)?.let { Uri.parse(it) }

    fun picked(context: Context, uri: Uri, done: () -> Unit) {
        val old = tree(context)
        try {
            context.contentResolver.takePersistableUriPermission(uri, Intent.FLAG_GRANT_READ_URI_PERMISSION)
            if (old != null && old != uri) context.contentResolver.releasePersistableUriPermission(old, Intent.FLAG_GRANT_READ_URI_PERMISSION)
        } catch (_: SecurityException) {
        }
        prefs(context).edit().putString(KEY, uri.toString()).apply()
        found = null
        scan(context, done)
    }

    /** How many there are; -1 = still looking, -2 = no folder has been picked. */
    fun count(context: Context, done: () -> Unit): Int {
        if (tree(context) == null) return -2
        found?.let { return it.size }
        scan(context, done)
        return -1
    }

    private fun scan(context: Context, done: () -> Unit) {
        if (scanning) return
        scanning = true
        val app = context.applicationContext
        thread {
            val out = ArrayList<Photo>()
            try {
                tree(app)?.let { walk(app, it, out) }
            } catch (_: Exception) {  // the folder is gone or the permission was taken back
            }
            found = out
            scanning = false
            done()
        }
    }

    private fun walk(context: Context, tree: Uri, out: MutableList<Photo>) {
        val todo = ArrayDeque<Pair<String, Int>>()
        todo.add(DocumentsContract.getTreeDocumentId(tree) to 0)
        val columns = arrayOf(DocumentsContract.Document.COLUMN_DOCUMENT_ID, DocumentsContract.Document.COLUMN_MIME_TYPE, DocumentsContract.Document.COLUMN_DISPLAY_NAME)
        while (todo.isNotEmpty() && out.size < MAX) {
            val (id, level) = todo.removeFirst()
            context.contentResolver.query(DocumentsContract.buildChildDocumentsUriUsingTree(tree, id), columns, null, null, null)?.use { c ->
                while (c.moveToNext() && out.size < MAX) {
                    val child = c.getString(0) ?: continue
                    val type = c.getString(1) ?: continue
                    if (c.getString(2)?.startsWith(".") == true) continue
                    if (type == DocumentsContract.Document.MIME_TYPE_DIR) {
                        if (level < 5) todo.add(child to level + 1)
                    } else if (type in TYPES) out.add(Photo(DocumentsContract.buildDocumentUriUsingTree(tree, child), type))
                }
            }
        }
    }

    /** Off the main thread. */
    fun open(context: Context, i: Int): WebResourceResponse {
        val p = found?.getOrNull(i) ?: return answer("text/plain", null)
        return try {
            if (p.type in AS_IS || Build.VERSION.SDK_INT < 28) answer(p.type, context.contentResolver.openInputStream(p.uri))
            else answer("image/jpeg", smaller(context, p.uri))
        } catch (_: Exception) {
            answer("text/plain", null)
        } catch (_: OutOfMemoryError) {
            answer("text/plain", null)
        }
    }

    @TargetApi(28)
    private fun smaller(context: Context, uri: Uri): InputStream {
        val bitmap = ImageDecoder.decodeBitmap(ImageDecoder.createSource(context.contentResolver, uri)) { decoder, info, _ ->
            decoder.allocator = ImageDecoder.ALLOCATOR_SOFTWARE
            val side = max(info.size.width, info.size.height)
            if (side > SIDE) decoder.setTargetSize(max(1, info.size.width * SIDE / side), max(1, info.size.height * SIDE / side))
        }
        val out = ByteArrayOutputStream()
        bitmap.compress(Bitmap.CompressFormat.JPEG, 88, out)
        bitmap.recycle()
        return ByteArrayInputStream(out.toByteArray())
    }

    private fun answer(type: String, data: InputStream?) = WebResourceResponse(
        type, null, if (data != null) 200 else 404, if (data != null) "OK" else "Not Found",
        mapOf("Cache-Control" to "no-store", "X-Content-Type-Options" to "nosniff"), data ?: ByteArrayInputStream(ByteArray(0))
    )
}
