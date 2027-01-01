import groovy.json.JsonSlurper
import java.security.MessageDigest
import org.jetbrains.kotlin.gradle.dsl.JvmTarget

plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
}

/**
 * Safety scanning's models inside the app (internal #534, safety-models/README.md):
 * the `apk` files of the repository's shipped.json, which CI fetches into
 * build/safety-models/models first. Each must match shipped.json; the app
 * gets them as assets under models/, with shipped.json itself as their
 * manifest. Without them the build stops.
 */
abstract class SafetyModels : DefaultTask() {

    @get:InputFile
    abstract val shipped: RegularFileProperty

    @get:InputFiles
    abstract val fetched: ConfigurableFileCollection

    @get:Internal
    abstract val fetchedFolder: DirectoryProperty

    @get:OutputDirectory
    abstract val outputDir: DirectoryProperty

    @TaskAction
    fun copy() {
        val manifest = shipped.get().asFile
        val folder = fetchedFolder.get().asFile
        val target = outputDir.get().dir(ASSETS).asFile

        @Suppress("UNCHECKED_CAST")
        val files = (JsonSlurper().parse(manifest) as Map<String, Any>)[FILES] as List<Map<String, Any>>

        val inApp = files.filter { it[WHERE] == APK }

        val wrong = inApp.filterNot { entry ->
            val file = File(folder, entry[FILE] as String)

            file.isFile && file.length() == (entry[BYTES] as Number).toLong() && sha256(file) == entry[SHA256]
        }

        if (wrong.isNotEmpty()) {
            throw GradleException(
                "Safety scanning models missing or not as shipped: ${wrong.joinToString { it[FILE] as String }}. " +
                    "From the repository: python -I safety-models/fetch.py --where apk --out android/app/build/safety-models/models",
            )
        }

        target.deleteRecursively()
        target.mkdirs()

        inApp.forEach { entry -> File(folder, entry[FILE] as String).copyTo(File(target, entry[FILE] as String)) }

        manifest.copyTo(File(target, manifest.name))
    }

    private fun sha256(file: File): String {
        val digest = MessageDigest.getInstance(ALGORITHM)

        file.inputStream().use { input ->
            val buffer = ByteArray(CHUNK_BYTES)

            while (true) {
                val read = input.read(buffer)

                if (read < 0) {
                    break
                }

                digest.update(buffer, 0, read)
            }
        }

        return digest.digest().joinToString("") { HEX_BYTE.format(it) }
    }

    private companion object {
        const val ASSETS = "models"
        const val FILES = "files"
        const val WHERE = "where"
        const val APK = "apk"
        const val FILE = "file"
        const val BYTES = "bytes"
        const val SHA256 = "sha256"
        const val ALGORITHM = "SHA-256"
        const val CHUNK_BYTES = 1024 * 1024
        const val HEX_BYTE = "%02x"
    }
}

val fetchedModels = layout.buildDirectory.dir("safety-models/models")

val safetyModels = tasks.register<SafetyModels>("safetyModels") {
    shipped.set(rootProject.layout.projectDirectory.file("../safety-models/shipped.json"))
    fetchedFolder.set(fetchedModels)
    fetched.from(fetchedModels)
    outputDir.set(layout.buildDirectory.dir("generated/safety-models"))
}

androidComponents {
    onVariants { variant ->
        variant.sources.assets?.addGeneratedSourceDirectory(safetyModels, SafetyModels::outputDir)
    }
}

// CI passes the run number, so every build's version goes up (the box's
// updates, slice 2, only take a higher one).
val buildNumber = (findProperty("optigate.buildNumber") as String?)?.toInt() ?: 1

/**
 * A public release's version, like 2.0.0 (internal #731): the app is numbered like the
 * release, so 2.0.0 is version code 20000, far above the 0.1.N builds, and each
 * later release is higher.
 */
class ReleaseVersion(private val text: String) {
    private val place = 100

    init {
        require(Regex("""\d+\.\d+\.\d+""").matches(text)) { "optigate.version must look like 2.0.0, not '$text'" }
    }

    private val parts = text.split(".").map { it.toInt() }

    init {
        require(parts[1] < place && parts[2] < place) { "optigate.version's minor and patch must be under $place" }
    }

    val code: Int = (parts[0] * place + parts[1]) * place + parts[2]

    val name: String = text
}

// -Poptigate.version=2.0.0: a public release build; otherwise 0.1.<build number>.
val releaseVersion = (findProperty("optigate.version") as String?)?.let { ReleaseVersion(it) }

// -Poptigate.spike=true: the debug build as its own package, installed next to
// the release app (the #534 spike's companion mode, the internal experiment notes).
val spikeCompanion = findProperty("optigate.spike") == "true"

android {
    namespace = "org.optigate.app"
    compileSdk = 35

    defaultConfig {
        applicationId = "org.optigate.app"
        minSdk = 30
        targetSdk = 35
        versionCode = releaseVersion?.code ?: buildNumber
        versionName = releaseVersion?.name ?: "0.1.$buildNumber"
    }

    // No signing config: the release APK is signed on the owner's PC
    // (android/README.md), never in CI.
    buildTypes {
        release {
            isMinifyEnabled = false
        }

        debug {
            if (spikeCompanion) {
                applicationIdSuffix = ".spike"
            }
        }
    }

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
        isCoreLibraryDesugaringEnabled = true
    }

    buildFeatures {
        buildConfig = true
    }

    // ONNX Runtime's native code for every CPU type is about 120 MB stored
    // as is, and about half compressed (internal #534): compressed keeps the APK
    // near 120 MB, and Android unpacks it once at install.
    packaging {
        jniLibs {
            useLegacyPackaging = true
        }
    }

    // Installed over USB, never from Google Play: Play's target-API deadline doesn't apply.
    lint {
        disable += "ExpiredTargetSdkVersion"
        // Material (internal #481) brings androidx.core-ktx along, and lint then
        // suggests its Kotlin shorthands everywhere. The app doesn't use
        // the KTX libraries itself; the platform calls are kept.
        disable += "UseKtx"
        disable += "KtxExtensionAvailable"
    }
}

kotlin {
    compilerOptions {
        jvmTarget.set(JvmTarget.JVM_17)
    }
}

dependencies {
    coreLibraryDesugaring("com.android.tools:desugar_jdk_libs:2.1.5")

    implementation("com.wireguard.android:tunnel:1.0.20260102")
    implementation("com.squareup.okhttp3:okhttp:4.12.0")
    implementation("com.journeyapps:zxing-android-embedded:4.3.0")
    // The scanner calls ContextCompat but leaves androidx.core to the app;
    // without it, opening the camera crashes. 1.15 is the last for compileSdk 35.
    implementation("androidx.core:core:1.15.0")
    // The screens' look (internal #481): Material 3 cards, chips and fields, themed
    // like the Kids Dashboard. 1.12 is the last for compileSdk 35 without
    // pulling a newer androidx.core.
    implementation("com.google.android.material:material:1.12.0")

    // Safety scanning's models (internal #534, design note 4.9). MIT (Maven Central
    // POM). Every CPU type it ships is kept (owner, 2026-11-27).
    implementation("com.microsoft.onnxruntime:onnxruntime-android:1.32.0")

    testImplementation("junit:junit:4.13.2")
    testImplementation("org.json:json:20250517")
}
