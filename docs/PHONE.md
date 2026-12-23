# Android phone as one camera

The phone is the camera and a screen. The PC runs the pose model and the rules, exactly as for its own cameras.

## Once
1. Install **Tailscale** on the PC and on the phone, and sign both in to the same account. No shared Wi-Fi is needed: the phone can use mobile data, and Tailscale encrypts the pictures between phone and PC.
2. Install the app's APK on the phone. If a test (debug) version is already there, uninstall it first: the release is signed with a different key.

## Each session
1. On the PC open **Evaluate** and press **📱 Phone camera**. Note the address that starts with `100.` and the 6-digit code (new every time).
2. On the phone open **Drill Evaluation**, type both and press **Connect to the PC**. The app then shows its labels in the PC's language.
3. Choose the cadet, the drill and where the phone stands, then **3. Start live**. Keep only the cadet in the picture until locked (with *Lock by hand signal* on, the cadet raises one hand, then the other).
4. **Save to cadet record** files the result on the PC. **Change PC or code** goes back to the first screen; the app also goes there by itself when the PC shows a new code.

While the cadet is out of view the phone shows **Last result** without a score; saving then files that earlier result. Results judged with the PC's own cameras are neither shown nor saved from the phone.

If it cannot connect, allow `pythonw.exe` through Windows Firewall on the Tailscale network.

With the phone at the side, the hand signal has not been tried and one arm may hide the other: if the cadet does not lock, untick **Lock by hand signal** on the PC before starting.

On one shared trusted network the PC's `192.168.…` address works without Tailscale, but the pictures are then not encrypted (plain HTTP).

## Updates
From 1.0.1 the app looks at this repository's newest GitHub release when it opens (only if the phone has internet) and offers **Download update**; open the downloaded file to install it over the old one. **Check for updates** asks again. Nothing about the phone or cadets is sent.

## Building and installing the app
The source is in `android/` (Kotlin, CameraX). With JDK 17, Gradle 8.9 and the Android SDK (platform 35, build-tools 34) in `tools\android-build`, build it with:

    powershell -ExecutionPolicy Bypass -File android\build_apk.ps1            # test build
    powershell -ExecutionPolicy Bypass -File android\build_apk.ps1 -Release   # signed, needs data\signing

The APK is `android\app\build\outputs\apk\debug\app-debug.apk`. Copy it to the phone (USB cable or a private share), open it there and allow installing from that source. The release key and its password are read from `data\signing` (never in git); back that folder up, or later versions cannot update the installed app. Android Studio can also open `android/` directly.

## What one camera can judge
Measured on the recorded demonstrations (`front.mp4` or `side.mp4` alone). INCOMPLETE means too few checks could be seen.

| Drill | Phone in front | Phone at the side |
|---|---|---|
| Savdhan | PASS | INCOMPLETE |
| Vishram | INCOMPLETE | INCOMPLETE |
| Aaram Se | NEEDS WORK | INCOMPLETE |
| Samne Salute | PASS | PASS |
| Dayne Salute | PASS | no footage |
| Bayne Salute | PASS | no footage |
| Dayne Mudh | not judged (that footage shows marching) | PASS |
| Bayne Mudh | INCOMPLETE | PASS |
| Piche Mudh | PASS | INCOMPLETE |
| Tham | PASS | no footage |
| Tezz Chal, Dheere Chal | not reliable | not reliable |

Use two PC cameras when the result must count.
