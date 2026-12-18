plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
}

// Version from android/VERSION (0.1.x); versionCode = major*10000 + minor*100 + patch
val appVersion = rootProject.file("VERSION").readText().trim()
val v = appVersion.split(".").map { it.toInt() }
val keystore: String? = System.getenv("ANDROID_KEYSTORE_FILE")

android {
    namespace = "eu.housecontrol.app"
    compileSdk = 35

    defaultConfig {
        applicationId = "eu.housecontrol.app"
        minSdk = 26
        targetSdk = 35
        versionName = appVersion
        versionCode = v[0] * 10000 + v[1] * 100 + v[2]
    }

    signingConfigs {
        create("release") {
            if (keystore != null) {
                storeFile = file(keystore)
                storeType = "pkcs12"
                storePassword = System.getenv("ANDROID_KEYSTORE_PASSWORD")
                keyAlias = System.getenv("ANDROID_KEY_ALIAS")
                keyPassword = System.getenv("ANDROID_KEY_PASSWORD")
            }
        }
    }

    buildTypes {
        release {
            isMinifyEnabled = false
            // CI signs with the release key from GitHub secrets; local builds fall back to the debug key
            signingConfig = signingConfigs.getByName(if (keystore != null) "release" else "debug")
        }
    }

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
    kotlinOptions {
        jvmTarget = "17"
    }
}
