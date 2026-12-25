package com.vaaradhi.vaaradhi

import android.content.Context
import android.os.Handler
import android.os.Looper
import com.android.installreferrer.api.InstallReferrerClient
import com.android.installreferrer.api.InstallReferrerStateListener
import com.google.android.play.core.integrity.IntegrityManagerFactory
import com.google.android.play.core.integrity.StandardIntegrityManager
import io.flutter.plugin.common.BinaryMessenger
import io.flutter.plugin.common.MethodChannel

class GrowthBridge(private val context: Context, messenger: BinaryMessenger) {
    init {
        MethodChannel(messenger, "com.varadhi/growth").setMethodCallHandler { call, result ->
            when (call.method) {
                "referrer" -> readReferrer(result)
                "integrity" -> {
                    val project = call.argument<Number>("project")?.toLong()
                    val hash = call.argument<String>("hash")
                    if (project == null || project <= 0 || hash == null || !hash.matches(Regex("[a-f0-9]{64}"))) {
                        result.error("CONFIG", null, null)
                    } else {
                        try {
                            val manager = IntegrityManagerFactory.createStandard(context)
                            val prepare = StandardIntegrityManager.PrepareIntegrityTokenRequest.builder()
                                .setCloudProjectNumber(project).build()
                            manager.prepareIntegrityToken(prepare).onSuccessTask { provider ->
                                provider.request(StandardIntegrityManager.StandardIntegrityTokenRequest.builder()
                                    .setRequestHash(hash).build())
                            }.addOnSuccessListener { result.success(it.token()) }
                                .addOnFailureListener { result.error("INTEGRITY_UNAVAILABLE", null, null) }
                        } catch (_: Exception) {
                            result.error("INTEGRITY_UNAVAILABLE", null, null)
                        }
                    }
                }
                else -> result.notImplemented()
            }
        }
    }

    private fun readReferrer(result: MethodChannel.Result) {
        val client = InstallReferrerClient.newBuilder(context).build()
        val handler = Handler(Looper.getMainLooper())
        var done = false
        fun finish(value: String?) {
            if (done) return
            done = true
            handler.removeCallbacksAndMessages(null)
            runCatching { client.endConnection() }
            if (value == null) result.error("REFERRER_UNAVAILABLE", null, null)
            else result.success(value)
        }
        handler.postDelayed({ finish(null) }, 8000)
        try {
            client.startConnection(object : InstallReferrerStateListener {
                override fun onInstallReferrerSetupFinished(code: Int) {
                    handler.post {
                        if (!done) finish(when (code) {
                            InstallReferrerClient.InstallReferrerResponse.OK ->
                                runCatching { client.installReferrer.installReferrer }.getOrNull()
                            InstallReferrerClient.InstallReferrerResponse.FEATURE_NOT_SUPPORTED -> ""
                            else -> null
                        })
                    }
                }
                override fun onInstallReferrerServiceDisconnected() {
                    handler.post { finish(null) }
                }
            })
        } catch (_: Exception) {
            finish(null)
        }
    }
}
