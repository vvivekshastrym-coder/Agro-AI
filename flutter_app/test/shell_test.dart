import 'dart:io';

import 'package:flutter_test/flutter_test.dart';
import 'package:kisan/main.dart';

void main() {
  test('app routes load index.html, files load themselves', () {
    expect(assetPathFor(Uri.parse('https://localhost/')), 'assets/web/index.html');
    expect(assetPathFor(Uri.parse('https://localhost/diagnose')), 'assets/web/index.html');
    expect(assetPathFor(Uri.parse('https://localhost/auth/callback?code=abc')), 'assets/web/index.html');
    expect(assetPathFor(Uri.parse('https://localhost/assets/index-123.js')), 'assets/web/assets/index-123.js');
    expect(assetPathFor(Uri.parse('https://localhost/fonts/font-3.woff2')), 'assets/web/fonts/font-3.woff2');
  });

  test('path traversal never escapes the bundled app', () {
    expect(assetPathFor(Uri.parse('https://localhost/..%2F..%2Fpubspec.yaml')), 'assets/web/index.html');
  });

  test('content types', () {
    expect(contentTypeFor('a/index.html'), 'text/html');
    expect(contentTypeFor('a/x.js'), 'application/javascript');
    expect(contentTypeFor('a/f.woff2'), 'font/woff2');
    expect(contentTypeFor('a/logo.png'), 'image/png');
  });

  test('Capacitor shim exposes the platform and routes App Check to Flutter', () {
    final js = capacitorShim('android');
    expect(js, contains("CapacitorCustomPlatform = { name: 'android'"));
    expect(js, contains("name: 'FirebaseAppCheck'"));
    expect(js, contains("callHandler('capacitor'"));
  });

  test('the bundled app is present and points at the live server', () {
    final index = File('assets/web/index.html');
    expect(index.existsSync(), isTrue, reason: 'run npm run flutter:sync');
    final js = Directory('assets/web/assets')
        .listSync()
        .whereType<File>()
        .where((f) => f.path.endsWith('.js'))
        .map((f) => f.readAsStringSync())
        .join();
    expect(js, contains('https://www.agroai.live'));
    expect(js, isNot(contains('localhost:8000')));
  });

  test('sign-in pages opened outside the app are recognised', () {
    expect(isExternalSignIn(Uri.parse('https://eziigoiirqdsgimfkquv.supabase.co/auth/v1/authorize?provider=google')), isTrue);
    expect(isExternalSignIn(Uri.parse('https://accounts.google.com/o/oauth2/v2/auth')), isTrue);
    expect(isExternalSignIn(Uri.parse('https://www.agroai.live/privacy')), isFalse);
    expect(isExternalSignIn(Uri.parse('https://eziigoiirqdsgimfkquv.supabase.co/rest/v1/x')), isFalse);
  });
}
