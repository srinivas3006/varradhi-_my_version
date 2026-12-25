package com.vaaradhi.vaaradhi

import android.graphics.Bitmap
import io.flutter.plugin.common.BinaryMessenger
import io.flutter.plugin.common.MethodChannel
import io.flutter.plugin.common.StandardMethodCodec
import java.io.ByteArrayOutputStream
import java.nio.ByteBuffer

/** Compress opaque Flutter RGBA cards off the Android main thread. */
internal object ShareJpegEncoder {
    fun register(messenger: BinaryMessenger) {
        MethodChannel(
            messenger, "com.varadhi/share_jpeg", StandardMethodCodec.INSTANCE,
            messenger.makeBackgroundTaskQueue()
        ).setMethodCallHandler { call, result ->
            if (call.method != "encode") {
                result.notImplemented()
                return@setMethodCallHandler
            }
            val width = call.argument<Int>("width") ?: 0
            val height = call.argument<Int>("height") ?: 0
            val pixels = call.argument<ByteArray>("rgba")
            if (width != 1600 || height !in 1..2048 || pixels == null ||
                pixels.size != width * height * 4) {
                result.error("invalid_card", "Invalid share card dimensions", null)
                return@setMethodCallHandler
            }
            try {
                val bitmap = Bitmap.createBitmap(width, height, Bitmap.Config.ARGB_8888)
                val bytes = try {
                    bitmap.copyPixelsFromBuffer(ByteBuffer.wrap(pixels))
                    val stream = ByteArrayOutputStream(256 * 1024)
                    check(bitmap.compress(Bitmap.CompressFormat.JPEG, 88, stream))
                    stream.toByteArray()
                } finally {
                    bitmap.recycle()
                }
                result.success(bytes)
            } catch (e: Exception) {
                result.error("encode_failed", "Share card compression failed", null)
            }
        }
    }
}
