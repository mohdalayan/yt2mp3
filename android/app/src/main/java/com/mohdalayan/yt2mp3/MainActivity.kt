package com.mohdalayan.yt2mp3

import android.content.ClipboardManager
import android.content.ContentValues
import android.content.Context
import android.content.Intent
import android.content.res.ColorStateList
import android.graphics.Color
import android.os.Build
import android.os.Bundle
import android.os.Environment
import android.provider.MediaStore
import android.view.View
import android.widget.EditText
import android.widget.LinearLayout
import android.widget.ProgressBar
import android.widget.TextView
import androidx.appcompat.app.AppCompatActivity
import com.google.android.material.button.MaterialButton
import com.yausername.ffmpeg.FFmpeg
import com.yausername.youtubedl_android.YoutubeDL
import com.yausername.youtubedl_android.YoutubeDLRequest
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import java.io.File
import java.io.FileInputStream

class MainActivity : AppCompatActivity() {

    private val scope = CoroutineScope(Dispatchers.Main + Job())

    private lateinit var urlInput: EditText
    private lateinit var pasteBtn: MaterialButton
    private lateinit var modeSingleBtn: MaterialButton
    private lateinit var modePlaylistBtn: MaterialButton
    private lateinit var q128Btn: MaterialButton
    private lateinit var q192Btn: MaterialButton
    private lateinit var q256Btn: MaterialButton
    private lateinit var q320Btn: MaterialButton
    private lateinit var convertBtn: MaterialButton
    private lateinit var statusBox: LinearLayout
    private lateinit var statusText: TextView
    private lateinit var progressBar: ProgressBar
    private lateinit var errorText: TextView

    private var isPlaylistMode = false
    private var selectedQuality = "192"
    private var isEngineReady = false
    private var isDownloading = false

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setContentView(R.layout.activity_main)

        urlInput = findViewById(R.id.urlInput)
        pasteBtn = findViewById(R.id.pasteBtn)
        modeSingleBtn = findViewById(R.id.modeSingleBtn)
        modePlaylistBtn = findViewById(R.id.modePlaylistBtn)
        q128Btn = findViewById(R.id.q128Btn)
        q192Btn = findViewById(R.id.q192Btn)
        q256Btn = findViewById(R.id.q256Btn)
        q320Btn = findViewById(R.id.q320Btn)
        convertBtn = findViewById(R.id.convertBtn)
        statusBox = findViewById(R.id.statusBox)
        statusText = findViewById(R.id.statusText)
        progressBar = findViewById(R.id.progressBar)
        errorText = findViewById(R.id.errorText)

        // Handle shared YouTube URL from Share menu
        if (intent?.action == Intent.ACTION_SEND && intent.type == "text/plain") {
            intent.getStringExtra(Intent.EXTRA_TEXT)?.let { shared ->
                urlInput.setText(shared.trim())
            }
        }

        pasteBtn.setOnClickListener {
            val cm = getSystemService(Context.CLIPBOARD_SERVICE) as ClipboardManager
            val text = cm.primaryClip?.getItemAt(0)?.coerceToText(this)?.toString()?.trim()
            if (!text.isNullOrEmpty()) {
                urlInput.setText(text)
            }
        }

        modeSingleBtn.setOnClickListener {
            isPlaylistMode = false
            updateSelectionStyles()
        }
        modePlaylistBtn.setOnClickListener {
            isPlaylistMode = true
            updateSelectionStyles()
        }

        val qualityButtons = listOf(
            q128Btn to "128",
            q192Btn to "192",
            q256Btn to "256",
            q320Btn to "320"
        )
        for ((btn, q) in qualityButtons) {
            btn.setOnClickListener {
                selectedQuality = q
                updateSelectionStyles()
            }
        }
        updateSelectionStyles()

        convertBtn.isEnabled = false
        convertBtn.text = "جاري تهيئة المحرّك..."
        initEngine()

        convertBtn.setOnClickListener {
            startDownload()
        }
    }

    private fun updateSelectionStyles() {
        val activeBg = ColorStateList.valueOf(Color.parseColor("#3B1B22"))
        val inactiveBg = ColorStateList.valueOf(Color.parseColor("#202432"))
        val activeStroke = ColorStateList.valueOf(Color.parseColor("#EF4444"))
        val inactiveStroke = ColorStateList.valueOf(Color.parseColor("#2B3042"))

        fun styleToggle(btn: MaterialButton, active: Boolean) {
            btn.backgroundTintList = if (active) activeBg else inactiveBg
            btn.strokeColor = if (active) activeStroke else inactiveStroke
            btn.strokeWidth = 2
            btn.setTextColor(if (active) Color.WHITE else Color.parseColor("#9AA3B8"))
        }

        styleToggle(modeSingleBtn, !isPlaylistMode)
        styleToggle(modePlaylistBtn, isPlaylistMode)

        styleToggle(q128Btn, selectedQuality == "128")
        styleToggle(q192Btn, selectedQuality == "192")
        styleToggle(q256Btn, selectedQuality == "256")
        styleToggle(q320Btn, selectedQuality == "320")
    }

    private fun initEngine() {
        scope.launch {
            try {
                withContext(Dispatchers.IO) {
                    YoutubeDL.getInstance().init(application)
                    FFmpeg.getInstance().init(application)
                    runOnUiThread {
                        convertBtn.text = "جاري تحديث محرّك يوتيوب..."
                    }
                    try {
                        YoutubeDL.getInstance().updateYoutubeDL(
                            application,
                            YoutubeDL.UpdateChannel._STABLE
                        )
                    } catch (_: Exception) {
                        // Continue with bundled yt-dlp if offline
                    }
                }
                isEngineReady = true
                convertBtn.isEnabled = true
                convertBtn.text = "تحويل وتحميل MP3"
            } catch (e: Exception) {
                showError("فشل تهيئة محرك التحويل: ${e.message}")
            }
        }
    }

    private fun startDownload() {
        val url = urlInput.text.toString().trim()
        if (url.isEmpty()) {
            showError("الرجاء إدخال رابط يوتيوب أولاً.")
            return
        }
        if (!isEngineReady || isDownloading) return

        isDownloading = true
        errorText.visibility = View.GONE
        statusBox.visibility = View.VISIBLE
        progressBar.progress = 0
        statusText.text = "جاري بدء التحميل..."
        convertBtn.isEnabled = false

        scope.launch {
            val tmpDir = File(cacheDir, "yt2mp3_${System.currentTimeMillis()}")
            tmpDir.mkdirs()
            try {
                val savedCount = withContext(Dispatchers.IO) {
                    val request = YoutubeDLRequest(url)
                    request.addOption("-x")
                    request.addOption("--audio-format", "mp3")
                    request.addOption("--audio-quality", "${selectedQuality}K")
                    request.addOption("--add-metadata")
                    request.addOption("-o", "${tmpDir.absolutePath}/%(title).120B.%(ext)s")
                    if (isPlaylistMode) {
                        request.addOption("--yes-playlist")
                        request.addOption("--ignore-errors")
                    } else {
                        request.addOption("--no-playlist")
                    }

                    YoutubeDL.getInstance().execute(request) { progress, _, line ->
                        runOnUiThread {
                            val pct = progress.toInt().coerceIn(0, 100)
                            if (pct > 0) {
                                progressBar.progress = pct
                                statusText.text = "جاري التحميل والتحويل... ($pct%)"
                            } else if (!line.isNullOrBlank()) {
                                statusText.text = "جاري المعالجة..."
                            }
                        }
                    }

                    val mp3Files = tmpDir.listFiles { f -> f.extension.equals("mp3", ignoreCase = true) }
                        ?.sortedBy { it.name }
                        ?: emptyList()

                    if (mp3Files.isEmpty()) {
                        throw RuntimeException("لم يتم إنتاج أي ملف MP3. تأكد من صحة الرابط.")
                    }

                    var count = 0
                    for (file in mp3Files) {
                        saveToDownloads(file)
                        count++
                    }
                    count
                }

                progressBar.progress = 100
                statusText.text = "تم الحفظ بنجاح! ($savedCount ${if (savedCount == 1) "ملف" else "ملفات"}) في مجلد Downloads/YT2MP3"
            } catch (e: Exception) {
                showError("حدث خطأ: ${e.message}")
            } finally {
                tmpDir.deleteRecursively()
                isDownloading = false
                convertBtn.isEnabled = true
            }
        }
    }

    private fun saveToDownloads(file: File) {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
            val values = ContentValues().apply {
                put(MediaStore.Downloads.DISPLAY_NAME, file.name)
                put(MediaStore.Downloads.MIME_TYPE, "audio/mpeg")
                put(MediaStore.Downloads.RELATIVE_PATH, "${Environment.DIRECTORY_DOWNLOADS}/YT2MP3")
                put(MediaStore.Downloads.IS_PENDING, 1)
            }
            val resolver = contentResolver
            val uri = resolver.insert(MediaStore.Downloads.EXTERNAL_CONTENT_URI, values)
                ?: throw RuntimeException("تعذّر إنشاء الملف في مجلد التنزيلات.")
            resolver.openOutputStream(uri)?.use { out ->
                FileInputStream(file).use { input ->
                    input.copyTo(out)
                }
            }
            values.clear()
            values.put(MediaStore.Downloads.IS_PENDING, 0)
            resolver.update(uri, values, null, null)
        } else {
            @Suppress("DEPRECATION")
            val dir = File(
                Environment.getExternalStoragePublicDirectory(Environment.DIRECTORY_DOWNLOADS),
                "YT2MP3"
            )
            dir.mkdirs()
            file.copyTo(File(dir, file.name), overwrite = true)
        }
    }

    private fun showError(msg: String) {
        errorText.text = msg
        errorText.visibility = View.VISIBLE
    }
}
