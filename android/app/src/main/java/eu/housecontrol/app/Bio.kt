package eu.housecontrol.app

import android.app.Activity
import android.content.pm.PackageManager
import android.hardware.biometrics.BiometricManager
import android.hardware.biometrics.BiometricPrompt
import android.os.Build
import android.os.CancellationSignal
import android.security.keystore.KeyGenParameterSpec
import android.security.keystore.KeyPermanentlyInvalidatedException
import android.security.keystore.KeyProperties
import android.util.Base64
import java.security.KeyPairGenerator
import java.security.KeyStore
import java.security.PrivateKey
import java.security.Signature
import java.security.spec.ECGenParameterSpec

/**
 * A finger or a face that confirms the opening of a gate. The key never leaves the secure part of the phone, which signs with it only
 * after it has recognised its owner (a class of biometrics Android calls strong; weaker ones are not given to apps). The backend keeps
 * the public half. A finger added later in the phone makes the key useless on purpose.
 */
class Bio(private val activity: Activity, private val say: (String, String) -> Unit) {
    private var prompt: CancellationSignal? = null

    private fun store() = KeyStore.getInstance(STORE).apply { load(null) }

    fun state(): String = try {
        when {
            Build.VERSION.SDK_INT >= 30 -> word(
                activity.getSystemService(BiometricManager::class.java).canAuthenticate(BiometricManager.Authenticators.BIOMETRIC_STRONG)
            )
            Build.VERSION.SDK_INT == 29 -> @Suppress("DEPRECATION") word(activity.getSystemService(BiometricManager::class.java).canAuthenticate())
            Build.VERSION.SDK_INT == 28 -> if (activity.packageManager.hasSystemFeature(PackageManager.FEATURE_FINGERPRINT)) "ok" else ""
            else -> ""
        }
    } catch (_: Exception) {
        ""
    }

    private fun word(can: Int) = when (can) {
        0 -> "ok"     // BIOMETRIC_SUCCESS
        11 -> "none"  // BIOMETRIC_ERROR_NONE_ENROLLED
        else -> ""
    }

    fun keys(): List<String> = try {
        store().aliases().toList().filter { it.startsWith(PREFIX) }.map { it.removePrefix(PREFIX) }
    } catch (_: Exception) {
        emptyList()
    }

    fun make(id: String) {
        try {
            val spec = KeyGenParameterSpec.Builder(PREFIX + id, KeyProperties.PURPOSE_SIGN)
                .setAlgorithmParameterSpec(ECGenParameterSpec("secp256r1"))
                .setDigests(KeyProperties.DIGEST_SHA256)
                .setUserAuthenticationRequired(true)
                .setInvalidatedByBiometricEnrollment(true)
            if (Build.VERSION.SDK_INT >= 30) spec.setUserAuthenticationParameters(0, KeyProperties.AUTH_BIOMETRIC_STRONG)
            val pair = KeyPairGenerator.getInstance(KeyProperties.KEY_ALGORITHM_EC, STORE).run {
                initialize(spec.build())
                generateKeyPair()
            }
            say("pub", Base64.encodeToString(pair.public.encoded, Base64.NO_WRAP))
        } catch (_: Exception) {
            drop(id)
            say("error", "failed")
        }
    }

    fun drop(id: String) {
        try { store().deleteEntry(PREFIX + id) } catch (_: Exception) {}
    }

    fun sign(id: String, challenge: String, title: String) {
        if (Build.VERSION.SDK_INT < 28) return say("error", "failed")
        prompt?.cancel()
        try {
            val key = store().getKey(PREFIX + id, null) as? PrivateKey ?: return say("error", "changed")
            val data = Base64.decode(challenge, Base64.URL_SAFE or Base64.NO_WRAP)
            val signer = Signature.getInstance("SHA256withECDSA").apply { initSign(key) }
            val stop = CancellationSignal().also { prompt = it }
            val builder = BiometricPrompt.Builder(activity).setTitle(title)
                .setNegativeButton(activity.getString(android.R.string.cancel), activity.mainExecutor) { _, _ -> say("error", "stop") }
            if (Build.VERSION.SDK_INT >= 29) builder.setConfirmationRequired(false)
            builder.build().authenticate(
                BiometricPrompt.CryptoObject(signer), stop, activity.mainExecutor,
                object : BiometricPrompt.AuthenticationCallback() {
                    override fun onAuthenticationSucceeded(result: BiometricPrompt.AuthenticationResult) {
                        try {
                            val s = result.cryptoObject!!.signature!!
                            s.update(data)
                            say("sig", Base64.encodeToString(s.sign(), Base64.NO_WRAP))
                        } catch (_: Exception) {
                            say("error", "failed")
                        }
                    }

                    override fun onAuthenticationError(code: Int, text: CharSequence) {
                        // canceled by the system, by the user or by the next question
                        say("error", if (code == 5 || code == 10) "stop" else "failed")
                    }
                }
            )
        } catch (_: KeyPermanentlyInvalidatedException) {
            drop(id)
            say("error", "changed")
        } catch (_: Exception) {
            say("error", "failed")
        }
    }

    companion object {
        private const val STORE = "AndroidKeyStore"
        private const val PREFIX = "confirm."
    }
}
