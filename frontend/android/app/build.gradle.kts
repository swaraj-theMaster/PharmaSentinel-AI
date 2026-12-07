plugins {
    id("com.android.application")
    // The Flutter Gradle Plugin must be applied after the Android and Kotlin Gradle plugins.
    id("dev.flutter.flutter-gradle-plugin")
}

// Stage 14 release signing. NOTHING secret is stored in this repository:
//   PHARMA_ANDROID_KEYSTORE           path of the private upload/release keystore (kept outside the project)
//   PHARMA_ANDROID_KEY_ALIAS          key alias (default "pharmasentinel")
//   PHARMA_ANDROID_KEYSTORE_PASSWORD  given only for one build by scripts/android-build-release.ps1 (hidden prompt)
// A release build without these FAILS - it is never signed with the debug key.
val releaseKeystore: String? = System.getenv("PHARMA_ANDROID_KEYSTORE")

android {
    namespace = "com.pharmasentinel.ai"
    compileSdk = flutter.compileSdkVersion
    ndkVersion = flutter.ndkVersion

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }

    defaultConfig {
        applicationId = "com.pharmasentinel.ai"
        // Android 7.0+ (API 24, Flutter default); mobile_scanner needs 23+.
        minSdk = flutter.minSdkVersion
        targetSdk = flutter.targetSdkVersion
        versionCode = flutter.versionCode
        versionName = flutter.versionName
    }

    signingConfigs {
        create("release") {
            if (releaseKeystore != null) {
                storeFile = file(releaseKeystore)
                storePassword = System.getenv("PHARMA_ANDROID_KEYSTORE_PASSWORD")
                keyAlias = System.getenv("PHARMA_ANDROID_KEY_ALIAS") ?: "pharmasentinel"
                keyPassword = System.getenv("PHARMA_ANDROID_KEY_PASSWORD")
                    ?: System.getenv("PHARMA_ANDROID_KEYSTORE_PASSWORD")
            }
        }
    }

    buildTypes {
        release {
            signingConfig = if (releaseKeystore != null) signingConfigs.getByName("release") else null
        }
    }
}

gradle.taskGraph.whenReady {
    val wantsRelease = allTasks.any { it.name.contains("Release") && it.project.name == "app" }
    if (wantsRelease && (releaseKeystore == null || System.getenv("PHARMA_ANDROID_KEYSTORE_PASSWORD").isNullOrEmpty())) {
        throw GradleException(
            "Release builds must be signed with the private PharmaSentinel key. " +
                "Run scripts\\android-build-release.ps1 (it asks for the password without showing it).",
        )
    }
}

dependencies {
    implementation("androidx.core:core-ktx:1.16.0")
}

kotlin {
    compilerOptions {
        jvmTarget = org.jetbrains.kotlin.gradle.dsl.JvmTarget.JVM_17
    }
}

flutter {
    source = "../.."
}
