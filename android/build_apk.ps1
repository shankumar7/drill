# Build the debug APK with the tools kept in tools\android-build (JDK 17, Gradle 8.9, Android SDK).
$root = Split-Path $PSScriptRoot -Parent
$tools = Join-Path $root "tools\android-build"
$env:JAVA_HOME = (Get-ChildItem (Join-Path $tools "jdk") -Directory | Select-Object -First 1).FullName
$env:ANDROID_HOME = Join-Path $tools "sdk"
$env:ANDROID_USER_HOME = Join-Path $tools "user"
$env:GRADLE_USER_HOME = Join-Path $tools "gradle-home"
& (Join-Path $tools "gradle\gradle-8.9\bin\gradle.bat") -p $PSScriptRoot assembleDebug --no-daemon --console=plain
if ($LASTEXITCODE -eq 0) { Write-Host "APK: $PSScriptRoot\app\build\outputs\apk\debug\app-debug.apk" }
exit $LASTEXITCODE
