package com.pharmasentinel.ai

import android.content.ActivityNotFoundException
import android.content.ContentValues
import android.content.Intent
import android.os.Build
import android.provider.MediaStore
import androidx.core.content.FileProvider
import io.flutter.embedding.android.FlutterActivity
import io.flutter.embedding.engine.FlutterEngine
import io.flutter.plugin.common.MethodChannel
import java.io.File

/**
 * Stage 14: small native file bridge (channel "pharmasentinel/files").
 * Only files inside cache/shared_files are accepted; they are shared through the
 * non-exported FileProvider with a temporary read grant. No storage permission is used.
 */
class MainActivity : FlutterActivity() {
    override fun configureFlutterEngine(flutterEngine: FlutterEngine) {
        super.configureFlutterEngine(flutterEngine)
        MethodChannel(flutterEngine.dartExecutor.binaryMessenger, "pharmasentinel/files")
            .setMethodCallHandler { call, result ->
                try {
                    when (call.method) {
                        "cacheDir" -> result.success(cacheDir.absolutePath)
                        "open" -> result.success(open(file(call.argument("path")), mime(call.argument("mime"))))
                        "save" -> result.success(
                            save(file(call.argument("path")), call.argument<String>("name") ?: "file",
                                mime(call.argument("mime")))
                        )
                        else -> result.notImplemented()
                    }
                } catch (e: ActivityNotFoundException) {
                    result.error("no_app", "No app can open this file type.", null)
                } catch (e: SecurityException) {
                    result.error("refused", "File outside the app's shared folder.", null)
                } catch (e: Exception) {
                    result.error("failed", e.javaClass.simpleName, null)
                }
            }
    }

    private fun mime(m: String?): String =
        if (m != null && Regex("^[a-z]+/[A-Za-z0-9.+-]+$").matches(m)) m else "application/octet-stream"

    private fun file(path: String?): File {
        val root = File(cacheDir, "shared_files").canonicalFile
        val f = File(path ?: "").canonicalFile
        if (f.parentFile != root || !f.isFile) throw SecurityException("outside shared_files")
        return f
    }

    private fun uri(f: File) = FileProvider.getUriForFile(this, "$packageName.files", f)

    private fun open(f: File, mime: String): Boolean {
        val view = Intent(Intent.ACTION_VIEW).apply {
            setDataAndType(uri(f), mime)
            addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
        }
        startActivity(Intent.createChooser(view, "Open ${f.name}"))
        return true
    }

    /** Android 10+: copy into the public Downloads folder (MediaStore, no permission). Older: share sheet. */
    private fun save(f: File, name: String, mime: String): String {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
            val values = ContentValues().apply {
                put(MediaStore.Downloads.DISPLAY_NAME, name)
                put(MediaStore.Downloads.MIME_TYPE, mime)
                put(MediaStore.Downloads.IS_PENDING, 1)
            }
            val target = contentResolver.insert(MediaStore.Downloads.EXTERNAL_CONTENT_URI, values)
                ?: throw IllegalStateException("MediaStore insert failed")
            contentResolver.openOutputStream(target).use { out ->
                f.inputStream().use { it.copyTo(out!!) }
            }
            values.clear()
            values.put(MediaStore.Downloads.IS_PENDING, 0)
            contentResolver.update(target, values, null, null)
            return "downloads"
        }
        val send = Intent(Intent.ACTION_SEND).apply {
            type = mime
            putExtra(Intent.EXTRA_STREAM, uri(f))
            addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
        }
        startActivity(Intent.createChooser(send, "Save $name"))
        return "shared"
    }
}
