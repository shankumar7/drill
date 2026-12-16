# Android phone as one camera

The phone is the camera and a screen. The PC runs the pose model and the rules, exactly as for its own cameras.

## On the PC
1. Open **Evaluate** and press **📱 Phone camera**. The page shows the address, port and a 6-digit code (new every time).
2. The first time, Windows asks whether to allow Python on the network: allow it on **private** networks only.
   Windows names `pythonw.exe` in that question. If the PC's Wi-Fi is marked **Public**, the phone cannot get in: change that Wi-Fi to **Private** in Windows settings.

## On the phone
1. Join the same Wi-Fi as the PC (guest Wi-Fi often blocks phone-to-PC connections).
2. Type the address and code, press **Connect to the PC**.
3. Choose the cadet, the drill and where the phone stands, then **3. Start live**. Keep only the cadet in the picture until locked (with *Lock by hand signal* on, the cadet raises one hand, then the other).

With the phone at the side, the hand signal has not been tried and one arm may hide the other: if the cadet does not lock, untick **Lock by hand signal** on the PC before starting.

The connection is plain HTTP: the pictures and names are not encrypted, so use a network you trust.

## Building and installing the app
The source is in `android/` (Kotlin, CameraX). With JDK 17, Gradle 8.9 and the Android SDK (platform 35, build-tools 34) in `tools\android-build`, build it with:

    powershell -ExecutionPolicy Bypass -File android\build_apk.ps1

The APK is `android\app\build\outputs\apk\debug\app-debug.apk`. Copy it to the phone (USB cable or a private share), open it there and allow installing from that source. It is a debug build for your own phones, not for a store. Android Studio can also open `android/` directly.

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
