import java.util.Properties

plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
}

// the release key and its password stay on the build PC, outside git (data/ is ignored)
val signing = rootProject.file("../data/signing/keystore.properties")

android {
    namespace = "in.mceme.drillphone"
    compileSdk = 35
    defaultConfig {
        applicationId = "in.mceme.drillphone"
        minSdk = 26
        targetSdk = 35
        versionCode = 3
        versionName = "1.0.1"
    }
    signingConfigs {
        if (signing.exists()) {
            create("release") {
                val keys = Properties().apply { signing.inputStream().use { load(it) } }
                storeFile = signing.resolveSibling(keys.getProperty("storeFile"))
                storePassword = keys.getProperty("password")
                keyAlias = keys.getProperty("alias")
                keyPassword = keys.getProperty("password")
            }
        }
    }
    buildTypes {
        release {
            isMinifyEnabled = false
            signingConfig = signingConfigs.findByName("release")
        }
    }
    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
    kotlinOptions { jvmTarget = "17" }
}

dependencies {
    implementation("androidx.appcompat:appcompat:1.7.0")
    implementation("androidx.camera:camera-camera2:1.4.1")
    implementation("androidx.camera:camera-lifecycle:1.4.1")
    implementation("androidx.camera:camera-view:1.4.1")
}
