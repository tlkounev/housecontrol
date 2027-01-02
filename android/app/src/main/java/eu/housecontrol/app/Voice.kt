package eu.housecontrol.app

import android.app.Activity
import android.content.Intent
import android.os.Bundle
import android.speech.RecognitionListener
import android.speech.RecognizerIntent
import android.speech.SpeechRecognizer

/**
 * One spoken sentence turned into text by the speech service of the phone. Only the text goes on, to the page
 * (`part` while speaking, then `heard` with what it may have been, or `fail`: perm | none | net).
 */
class Voice(private val activity: Activity, private val part: (String) -> Unit, private val heard: (List<String>) -> Unit, private val fail: (String) -> Unit) {
    private var rec: SpeechRecognizer? = null

    fun start(lang: String) {
        stop()
        try {
            rec = SpeechRecognizer.createSpeechRecognizer(activity).also {
                it.setRecognitionListener(Listener(it))
                it.startListening(
                    Intent(RecognizerIntent.ACTION_RECOGNIZE_SPEECH)
                        .putExtra(RecognizerIntent.EXTRA_LANGUAGE_MODEL, RecognizerIntent.LANGUAGE_MODEL_FREE_FORM)
                        .putExtra(RecognizerIntent.EXTRA_LANGUAGE, lang)
                        .putExtra(RecognizerIntent.EXTRA_CALLING_PACKAGE, activity.packageName)
                        .putExtra(RecognizerIntent.EXTRA_PARTIAL_RESULTS, true)
                        .putExtra(RecognizerIntent.EXTRA_MAX_RESULTS, 5)
                )
            }
        } catch (_: Exception) {  // the service does not want to work for us
            stop()
            fail("net")
        }
    }

    /** What has been said so far is enough. */
    fun enough() {
        try { rec?.stopListening() } catch (_: Exception) {}
    }

    fun stop() {
        val r = rec ?: return
        rec = null
        try { r.destroy() } catch (_: Exception) {}
    }

    private inner class Listener(private val of: SpeechRecognizer) : RecognitionListener {
        private fun texts(b: Bundle?): List<String> = b?.getStringArrayList(SpeechRecognizer.RESULTS_RECOGNITION)?.filter { it.isNotBlank() }.orEmpty()

        override fun onPartialResults(partial: Bundle?) {
            if (rec === of) texts(partial).firstOrNull()?.let(part)
        }

        override fun onResults(results: Bundle?) {
            if (rec !== of) return
            stop()
            val got = texts(results)
            if (got.isEmpty()) fail("none") else heard(got)
        }

        override fun onError(error: Int) {
            if (rec !== of) return
            stop()
            fail(
                when (error) {
                    SpeechRecognizer.ERROR_INSUFFICIENT_PERMISSIONS -> "perm"
                    SpeechRecognizer.ERROR_NO_MATCH, SpeechRecognizer.ERROR_SPEECH_TIMEOUT -> "none"
                    else -> "net"
                }
            )
        }

        override fun onReadyForSpeech(params: Bundle?) {}
        override fun onBeginningOfSpeech() {}
        override fun onRmsChanged(rmsdB: Float) {}
        override fun onBufferReceived(buffer: ByteArray?) {}
        override fun onEndOfSpeech() {}
        override fun onEvent(eventType: Int, params: Bundle?) {}
    }

    companion object {
        fun possible(activity: Activity): Boolean = try { SpeechRecognizer.isRecognitionAvailable(activity) } catch (_: Exception) { false }
    }
}
