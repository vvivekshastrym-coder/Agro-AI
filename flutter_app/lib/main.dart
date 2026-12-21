// Agro AI — Flutter shell.
//
// Runs the existing Agro AI app (agro-ai-app, bundled into assets/web by
// `npm run flutter:sync`) unchanged, the same way the Capacitor app did:
//   * Android serves it from https://localhost/ and iOS from capacitor://localhost/,
//     the origins the backend CORS list and the app already expect.
//   * Links to other sites open in the phone's browser (Capacitor's default).
//   * Capacitor's platform check reports "android"/"ios", and the FirebaseAppCheck
//     plugin calls used by Drone Services are answered natively by Flutter.
import 'dart:collection';
import 'dart:io';

import 'package:firebase_app_check/firebase_app_check.dart';
import 'package:firebase_core/firebase_core.dart';
import 'package:flutter/foundation.dart';
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_inappwebview/flutter_inappwebview.dart';
import 'package:permission_handler/permission_handler.dart';
import 'package:url_launcher/url_launcher.dart';

const _cream = Color(0xFFFFF8EC);

Future<void> main() async {
  WidgetsFlutterBinding.ensureInitialized();
  SystemChrome.setSystemUIOverlayStyle(const SystemUiOverlayStyle(
    statusBarColor: _cream,
    statusBarIconBrightness: Brightness.dark,
    systemNavigationBarColor: _cream,
    systemNavigationBarIconBrightness: Brightness.dark,
  ));
  if (!kIsWeb && Platform.isAndroid) {
    await InAppWebViewController.setWebContentsDebuggingEnabled(kDebugMode);
  }
  runApp(const AgroShellApp());
}

class AgroShellApp extends StatelessWidget {
  const AgroShellApp({super.key});

  @override
  Widget build(BuildContext context) => MaterialApp(
        title: 'Agro AI',
        debugShowCheckedModeBanner: false,
        theme: ThemeData(scaffoldBackgroundColor: _cream, colorSchemeSeed: const Color(0xFF1F4D2B)),
        home: const AgroWebShell(),
      );
}

/// Where the bundled app is served inside the WebView.
class ShellOrigin {
  static bool get isIOS => !kIsWeb && Platform.isIOS;
  static String get scheme => isIOS ? 'capacitor' : 'https';
  static const host = 'localhost';
  static WebUri get start => WebUri('$scheme://$host/');

  static bool isApp(Uri? url) => url != null && url.scheme == scheme && url.host == host;
}

/// Maps an app URL to a bundled asset. Unknown paths without a file extension are
/// single-page-app routes (e.g. /diagnose, /auth/callback) and get index.html.
String assetPathFor(Uri url) {
  var p = Uri.decodeComponent(url.path);
  if (p.isEmpty || p == '/') return 'assets/web/index.html';
  p = p.replaceFirst(RegExp(r'^/+'), '');
  if (p.contains('..')) return 'assets/web/index.html';
  final last = p.split('/').last;
  return last.contains('.') ? 'assets/web/$p' : 'assets/web/index.html';
}

String contentTypeFor(String path) {
  final ext = path.split('.').last.toLowerCase();
  return const {
        'html': 'text/html',
        'js': 'application/javascript',
        'mjs': 'application/javascript',
        'css': 'text/css',
        'json': 'application/json',
        'png': 'image/png',
        'jpg': 'image/jpeg',
        'jpeg': 'image/jpeg',
        'webp': 'image/webp',
        'svg': 'image/svg+xml',
        'ico': 'image/x-icon',
        'woff': 'font/woff',
        'woff2': 'font/woff2',
        'ttf': 'font/ttf',
        'txt': 'text/plain',
        'webmanifest': 'application/manifest+json',
      }[ext] ??
      'application/octet-stream';
}

/// Injected before the app's own scripts. Uses Capacitor's documented
/// CapacitorCustomPlatform hook plus plugin headers so @capacitor/core routes the
/// FirebaseAppCheck plugin to Flutter. The app's code is not modified.
String capacitorShim(String platform) => '''
(function () {
  var ready = new Promise(function (resolve) {
    if (window.flutter_inappwebview && window.flutter_inappwebview.callHandler) return resolve();
    window.addEventListener('flutterInAppWebViewPlatformReady', function () { resolve(); }, { once: true });
  });
  window.CapacitorCustomPlatform = { name: '$platform', plugins: {} };
  window.Capacitor = window.Capacitor || {};
  window.Capacitor.PluginHeaders = [
    { name: 'FirebaseAppCheck', methods: [
      { name: 'initialize', rtype: 'promise' },
      { name: 'getToken', rtype: 'promise' }
    ] }
  ];
  window.Capacitor.nativePromise = function (plugin, method, options) {
    return ready.then(function () {
      return window.flutter_inappwebview.callHandler('capacitor', plugin, method, options || {});
    }).then(function (res) {
      if (res && res.error) { var e = new Error(res.error); e.code = res.code || 'UNAVAILABLE'; throw e; }
      return res || {};
    });
  };
})();
''';

class AgroWebShell extends StatefulWidget {
  const AgroWebShell({super.key});

  @override
  State<AgroWebShell> createState() => _AgroWebShellState();
}

/// True for sign-in pages (Supabase auth / Google accounts) that open outside the app.
bool isExternalSignIn(Uri url) =>
    (url.host.endsWith('.supabase.co') && url.path.startsWith('/auth/')) ||
    url.host == 'accounts.google.com' ||
    (url.host.endsWith('agroai.live') && url.path == '/app-auth.html');

class _AgroWebShellState extends State<AgroWebShell> with WidgetsBindingObserver {
  static const _deepLinkChannel = MethodChannel('com.agroai.kisan/deeplink');

  InAppWebViewController? _web;
  bool _appCheckReady = false;
  int _progress = 0;

  /// Set when a sign-in page was opened in the phone's browser. The app's sign-in
  /// button waits for a page change that never happens inside the app, so when the
  /// farmer comes back without a deep-link callback we reload to clear the waiting state.
  bool _leftForSignIn = false;
  String? _pendingAuthUrl;

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addObserver(this);
    _deepLinkChannel.setMethodCallHandler((call) async {
      if (call.method == 'onAuthCallback' && call.arguments is String) {
        _openAuthCallbackInApp(call.arguments as String);
      }
    });
    _deepLinkChannel.invokeMethod<String>('getInitialLink').then((link) {
      if (link != null && link.isNotEmpty) {
        _openAuthCallbackInApp(link);
      }
    }).catchError((_) {});
  }

  void _openAuthCallbackInApp(String rawLink) {
    final incoming = Uri.tryParse(rawLink);
    if (incoming == null || incoming.scheme.toLowerCase() != 'com.agroai.kisan') return;
    _leftForSignIn = false;
    final target = Uri(
      scheme: ShellOrigin.scheme,
      host: ShellOrigin.host,
      path: '/auth/callback',
      query: incoming.hasQuery ? incoming.query : null,
      fragment: incoming.hasFragment ? incoming.fragment : null,
    ).toString();
    final web = _web;
    if (web != null) {
      web.loadUrl(urlRequest: URLRequest(url: WebUri(target)));
    } else {
      _pendingAuthUrl = target;
    }
  }

  @override
  void dispose() {
    WidgetsBinding.instance.removeObserver(this);
    super.dispose();
  }

  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    if (state == AppLifecycleState.resumed && _leftForSignIn) {
      _leftForSignIn = false;
      _web?.reload();
    }
  }

  Future<WebResourceResponse> _serve(Uri url) async {
    final path = assetPathFor(url);
    ByteData bytes;
    var status = 200;
    try {
      bytes = await rootBundle.load(path);
    } catch (_) {
      bytes = await rootBundle.load('assets/web/index.html');
      status = path.endsWith('.html') ? 200 : 404;
    }
    final type = status == 404 ? 'text/html' : contentTypeFor(path);
    return WebResourceResponse(
      contentType: type,
      contentEncoding: 'utf-8',
      data: bytes.buffer.asUint8List(),
      statusCode: status,
      reasonPhrase: status == 200 ? 'OK' : 'Not Found',
      headers: {'Cache-Control': type == 'text/html' ? 'no-cache' : 'public, max-age=31536000'},
    );
  }

  Future<Map<String, Object?>> _capacitor(List<dynamic> args) async {
    final plugin = args.isNotEmpty ? '${args[0]}' : '';
    final method = args.length > 1 ? '${args[1]}' : '';
    final options = args.length > 2 && args[2] is Map ? Map<String, dynamic>.from(args[2] as Map) : const {};
    if (plugin != 'FirebaseAppCheck') return {'error': '"$plugin" plugin is not implemented', 'code': 'UNIMPLEMENTED'};
    if (!Platform.isAndroid) return {'error': 'App Check is available only in the Android app', 'code': 'UNAVAILABLE'};
    try {
      if (!_appCheckReady) {
        await Firebase.initializeApp();
        await FirebaseAppCheck.instance.activate(
          providerAndroid: kReleaseMode ? const AndroidPlayIntegrityProvider() : const AndroidDebugProvider(),
        );
        await FirebaseAppCheck.instance.setTokenAutoRefreshEnabled(options['isTokenAutoRefreshEnabled'] != false);
        _appCheckReady = true;
      }
      if (method == 'initialize') return {};
      if (method == 'getToken') {
        final token = await FirebaseAppCheck.instance.getToken(options['forceRefresh'] == true);
        return {'token': token ?? ''};
      }
      return {'error': 'FirebaseAppCheck.$method is not implemented', 'code': 'UNIMPLEMENTED'};
    } catch (e) {
      return {'error': 'App Check failed: $e', 'code': 'UNAVAILABLE'};
    }
  }

  Future<NavigationActionPolicy> _route(NavigationAction action) async {
    final url = action.request.url;
    if (url == null || ShellOrigin.isApp(url) || url.scheme == 'about' || url.scheme == 'data' || url.scheme == 'blob') {
      return NavigationActionPolicy.ALLOW;
    }
    // Other sites (sign-in providers, maps, Play Store, tel:, mailto:, whatsapp:) open outside the app.
    try {
      final opened = await launchUrl(url, mode: LaunchMode.externalApplication);
      if (opened && isExternalSignIn(url)) _leftForSignIn = true;
    } catch (_) {}
    return NavigationActionPolicy.CANCEL;
  }

  Future<PermissionResponse> _permissions(PermissionRequest request) async {
    final granted = <PermissionResourceType>[];
    for (final r in request.resources) {
      final p = r == PermissionResourceType.CAMERA
          ? Permission.camera
          : r == PermissionResourceType.MICROPHONE
              ? Permission.microphone
              : null;
      if (p != null && (await p.request()).isGranted) granted.add(r);
    }
    return PermissionResponse(
      resources: granted,
      action: granted.isEmpty ? PermissionResponseAction.DENY : PermissionResponseAction.GRANT,
    );
  }

  @override
  Widget build(BuildContext context) {
    final platform = ShellOrigin.isIOS ? 'ios' : 'android';
    return PopScope(
      canPop: false,
      onPopInvokedWithResult: (didPop, _) async {
        if (didPop) return;
        final web = _web;
        if (web != null && await web.canGoBack()) {
          await web.goBack();
        } else {
          await SystemNavigator.pop();
        }
      },
      child: Scaffold(
        body: SafeArea(
          child: Stack(children: [
            InAppWebView(
              initialUrlRequest: URLRequest(url: ShellOrigin.start),
              initialUserScripts: UnmodifiableListView([
                UserScript(source: capacitorShim(platform), injectionTime: UserScriptInjectionTime.AT_DOCUMENT_START),
              ]),
              initialSettings: InAppWebViewSettings(
                javaScriptEnabled: true,
                domStorageEnabled: true,
                databaseEnabled: true,
                useShouldInterceptRequest: true,
                useShouldOverrideUrlLoading: true,
                resourceCustomSchemes: ShellOrigin.isIOS ? const ['capacitor'] : const [],
                mediaPlaybackRequiresUserGesture: false,
                allowsInlineMediaPlayback: true,
                geolocationEnabled: true,
                allowFileAccess: false,
                allowFileAccessFromFileURLs: false,
                allowUniversalAccessFromFileURLs: false,
                mixedContentMode: MixedContentMode.MIXED_CONTENT_NEVER_ALLOW,
                supportMultipleWindows: false,
                transparentBackground: true,
                isInspectable: kDebugMode,
              ),
              onWebViewCreated: (c) {
                _web = c;
                c.addJavaScriptHandler(handlerName: 'capacitor', callback: _capacitor);
                final pending = _pendingAuthUrl;
                if (pending != null) {
                  _pendingAuthUrl = null;
                  c.loadUrl(urlRequest: URLRequest(url: WebUri(pending)));
                }
              },
              shouldInterceptRequest: (c, request) async =>
                  ShellOrigin.isApp(request.url) ? _serve(request.url) : null,
              onLoadResourceWithCustomScheme: (c, request) async {
                if (!ShellOrigin.isApp(request.url)) return null;
                final r = await _serve(request.url);
                return CustomSchemeResponse(data: r.data!, contentType: r.contentType ?? 'text/html');
              },
              shouldOverrideUrlLoading: (c, action) => _route(action),
              onPermissionRequest: (c, request) => _permissions(request),
              onGeolocationPermissionsShowPrompt: (c, origin) async {
                final ok = (await Permission.locationWhenInUse.request()).isGranted;
                return GeolocationPermissionShowPromptResponse(origin: origin, allow: ok, retain: false);
              },
              onProgressChanged: (c, p) => setState(() => _progress = p),
            ),
            if (_progress < 100) LinearProgressIndicator(value: _progress / 100, minHeight: 2),
          ]),
        ),
      ),
    );
  }
}
