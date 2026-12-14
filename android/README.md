# Sports Centre for Fire TV

This is a lightweight Android TV/Fire TV shell for the live Sports Centre website. The scores, tables, competitions and setting changes continue to come from the hosted site, so dashboard updates do not require reinstalling the app.

## Install on a Fire TV

1. Download `SportsCentre-FireTV.apk` from the repository's **Releases** page.
2. On the Fire TV, allow the installer you use (for example Downloader) under **Settings → My Fire TV → Developer Options → Install unknown apps**.
3. Open the APK with that installer and choose **Install**.
4. Find **Sports Centre** in **Your Apps & Channels**.

The app opens in landscape, uses the full screen, keeps the TV awake, and accepts the remote's directional and select buttons. It requires an internet connection.

## Build

Open this directory in Android Studio, or run `gradle assembleDebug` with Android SDK Platform 36 and JDK 17 installed. The APK is written to `app/build/outputs/apk/debug/app-debug.apk`.
