package com.agroai.kisan

import android.content.Intent
import android.os.Bundle
import io.flutter.embedding.android.FlutterActivity
import io.flutter.embedding.engine.FlutterEngine
import io.flutter.plugin.common.MethodChannel

class MainActivity : FlutterActivity() {
    companion object {
        private const val DEEPLINK_CHANNEL = "com.agroai.kisan/deeplink"
    }

    private var pendingLink: String? = null
    private var deepLinkChannel: MethodChannel? = null

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        extractAuthLink(intent)?.let { pendingLink = it }
    }

    override fun configureFlutterEngine(flutterEngine: FlutterEngine) {
        super.configureFlutterEngine(flutterEngine)
        deepLinkChannel = MethodChannel(flutterEngine.dartExecutor.binaryMessenger, DEEPLINK_CHANNEL)
        deepLinkChannel?.setMethodCallHandler { call, result ->
            if (call.method == "getInitialLink") {
                val link = pendingLink
                pendingLink = null
                result.success(link)
            } else {
                result.notImplemented()
            }
        }
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        setIntent(intent)
        extractAuthLink(intent)?.let { link ->
            if (deepLinkChannel != null) {
                deepLinkChannel?.invokeMethod("onAuthCallback", link)
            } else {
                pendingLink = link
            }
        }
    }

    private fun extractAuthLink(intent: Intent?): String? {
        val data = intent?.data ?: return null
        if (!"com.agroai.kisan".equals(data.scheme, ignoreCase = true)) return null
        if (!"auth".equals(data.host, ignoreCase = true)) return null
        return data.toString()
    }
}
