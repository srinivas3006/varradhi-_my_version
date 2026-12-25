package com.vaaradhi.vaaradhi

import android.content.Intent
import android.os.Bundle
import android.net.ConnectivityManager
import android.net.Network
import android.net.NetworkCapabilities
import androidx.core.view.WindowCompat
import io.flutter.embedding.android.FlutterActivity
import io.flutter.embedding.engine.FlutterEngine
import io.flutter.plugin.common.MethodChannel

class MainActivity : FlutterActivity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        // Edge-to-edge on every Android version, as Android 15+ already
        // enforces for apps targeting SDK 35+ (Play Console). Flutter's
        // SafeArea / MediaQuery padding keep content clear of the bars.
        //
        // WindowCompat, not androidx.activity's enableEdgeToEdge(): that one
        // calls Window.setStatusBarColor / setNavigationBarColor on older
        // versions, which Play reports as deprecated Android 15 APIs.
        WindowCompat.setDecorFitsSystemWindows(window, false)
        super.onCreate(savedInstanceState)
    }

    private var connectionChannel: MethodChannel? = null
    private var networkCallback: ConnectivityManager.NetworkCallback? = null

    private fun registerConnection(engine: FlutterEngine) {
        val manager = getSystemService(ConnectivityManager::class.java) ?: return
        val channel = MethodChannel(engine.dartExecutor.binaryMessenger, "com.varadhi/news_connection")
        connectionChannel = channel
        fun connected(): Boolean {
            val network = manager.activeNetwork ?: return false
            return manager.getNetworkCapabilities(network)
                ?.hasCapability(NetworkCapabilities.NET_CAPABILITY_VALIDATED) == true
        }
        channel.setMethodCallHandler { call, result ->
            if (call.method == "current") result.success(connected()) else result.notImplemented()
        }
        val callback = object : ConnectivityManager.NetworkCallback() {
            private fun publish() {
                runOnUiThread {
                    if (connectionChannel === channel) channel.invokeMethod("changed", connected())
                }
            }
            override fun onAvailable(network: Network) = publish()
            override fun onLost(network: Network) = publish()
            override fun onCapabilitiesChanged(network: Network, caps: NetworkCapabilities) = publish()
        }
        runCatching { manager.registerDefaultNetworkCallback(callback) }
            .onSuccess { networkCallback = callback }
    }

    private var deepLinkChannel: MethodChannel? = null
    private var initialLinkConsumed = false
    private var watermarkChannel: MethodChannel? = null

    override fun configureFlutterEngine(flutterEngine: FlutterEngine) {
        super.configureFlutterEngine(flutterEngine)
        registerWatermark(flutterEngine)
        registerConnection(flutterEngine)
        ShareJpegEncoder.register(flutterEngine.dartExecutor.binaryMessenger)
        MethodChannel(flutterEngine.dartExecutor.binaryMessenger, "com.varadhi/arc_flex")
            .setMethodCallHandler { call, result ->
                if (call.method == "lowRam") {
                    val manager = getSystemService(ACTIVITY_SERVICE) as android.app.ActivityManager
                    result.success(manager.isLowRamDevice)
                } else {
                    result.notImplemented()
                }
            }
        GrowthBridge(applicationContext, flutterEngine.dartExecutor.binaryMessenger)
        deepLinkChannel = MethodChannel(
            flutterEngine.dartExecutor.binaryMessenger,
            DEEP_LINK_CHANNEL,
        ).also { channel ->
            channel.setMethodCallHandler { call, result ->
                if (call.method == "getInitialLink") {
                    val initialLink = if (initialLinkConsumed) null else intent?.dataString
                    initialLinkConsumed = true
                    result.success(initialLink)
                } else {
                    result.notImplemented()
                }
            }
        }
    }

    private fun registerWatermark(flutterEngine: FlutterEngine) {
        val watermarker = VideoWatermarker(applicationContext)
        watermarkChannel = MethodChannel(
            flutterEngine.dartExecutor.binaryMessenger,
            WATERMARK_CHANNEL,
        ).also { channel ->
            channel.setMethodCallHandler { call, result ->
                if (call.method == "watermark") {
                    val input = call.argument<String>("input")
                    val output = call.argument<String>("output")
                    val label = call.argument<String>("label") ?: "Vaaradhi"
                    if (input == null || output == null) {
                        result.error("bad_args", "input and output are required", null)
                    } else {
                        watermarker.handle(input, output, label, result)
                    }
                } else {
                    result.notImplemented()
                }
            }
        }
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        setIntent(intent)
        initialLinkConsumed = true
        intent.dataString?.let { deepLink ->
            deepLinkChannel?.invokeMethod("onDeepLink", deepLink)
        }
    }

    override fun cleanUpFlutterEngine(flutterEngine: FlutterEngine) {
        connectionChannel?.setMethodCallHandler(null)
        connectionChannel = null
        networkCallback?.let { callback ->
            runCatching { getSystemService(ConnectivityManager::class.java)?.unregisterNetworkCallback(callback) }
        }
        networkCallback = null
        deepLinkChannel?.setMethodCallHandler(null)
        deepLinkChannel = null
        watermarkChannel?.setMethodCallHandler(null)
        watermarkChannel = null
        super.cleanUpFlutterEngine(flutterEngine)
    }

    companion object {
        private const val DEEP_LINK_CHANNEL = "com.vaaradhi.vaaradhi/deep_links"
        private const val WATERMARK_CHANNEL = "com.vaaradhi.vaaradhi/video_watermark"
    }
}
