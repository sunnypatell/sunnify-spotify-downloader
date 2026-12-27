plugins {
    alias(libs.plugins.android.application)
    alias(libs.plugins.compose.compiler)
    alias(libs.plugins.chaquopy)
}

val repo = rootProject.layout.projectDirectory.dir("..")
val appVersion = providers.fileContents(repo.file("version.txt")).asText.get().trim()

// the engine lives at the repo root, so a change there reaches the desktop app and this one
val engineSources = tasks.register<Sync>("engineSources") {
    from(listOf("sunnify_engine.py", "spotifydown_api.py", "lyrics.py").map(repo::file))
    into(layout.buildDirectory.dir("engine"))
}
// chaquopy reads its source folders as plain paths, so the copy has to be named as a dependency
tasks.named { it.endsWith("PythonSources") }.configureEach { dependsOn(engineSources) }

android {
    namespace = "com.sunnypatel.sunnify"
    compileSdk { version = release(37) { minorApiLevel = 2 } }

    defaultConfig {
        applicationId = "com.sunnypatel.sunnify"
        minSdk = 30
        targetSdk = 37
        versionName = appVersion
        versionCode = appVersion.split(".").map(String::toInt).let { (major, minor, patch) ->
            major * 10000 + minor * 100 + patch
        }
        testInstrumentationRunner = "androidx.test.runner.AndroidJUnitRunner"
        ndk { abiFilters += listOf("arm64-v8a", "x86_64") }
    }

    buildTypes {
        // a test run uninstalls the app it tested, which must never be somebody's real one
        debug { applicationIdSuffix = ".debug" }
        release {
            isMinifyEnabled = true
            isShrinkResources = true
            proguardFiles(getDefaultProguardFile("proguard-android-optimize.txt"), "proguard-rules.pro")
        }
    }

    buildFeatures { compose = true }

    // android only runs a program from the folder the installer unpacks native libraries into
    packaging { jniLibs { useLegacyPackaging = true } }
}

chaquopy {
    defaultConfig {
        version = "3.14"
        pip {
            options("--require-hashes", "-c", "../../requirements-build.txt")
            install("-r", "../../requirements-build.txt")
        }
    }
    sourceSets.getByName("main") { srcDir(layout.buildDirectory.dir("engine")) }
}

// gradle.lockfile lists all that ships, which is what a release is scanned for vulnerabilities by
configurations.matching { it.name == "releaseRuntimeClasspath" }.configureEach {
    resolutionStrategy.activateDependencyLocking()
}

dependencies {
    implementation(libs.androidx.core)
    implementation(libs.androidx.activity.compose)
    implementation(libs.androidx.lifecycle.runtime.compose)
    implementation(platform(libs.androidx.compose.bom))
    implementation(libs.androidx.compose.ui)
    implementation(libs.androidx.compose.foundation)
    implementation(libs.androidx.compose.material3)
    implementation(libs.kotlinx.coroutines.android)

    androidTestImplementation(platform(libs.androidx.compose.bom))
    androidTestImplementation(libs.androidx.compose.ui.test.junit4)
    androidTestImplementation(libs.androidx.test.runner)
    androidTestImplementation(libs.androidx.test.rules)
    androidTestImplementation(libs.androidx.test.junit)
    debugImplementation(libs.androidx.compose.ui.test.manifest)
}
