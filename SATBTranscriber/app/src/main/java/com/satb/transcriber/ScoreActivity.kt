package com.satb.transcriber

import android.content.Intent
import android.os.Bundle
import android.util.Base64
import android.webkit.WebView
import android.webkit.WebViewClient
import android.widget.Toast
import androidx.appcompat.app.AppCompatActivity
import androidx.core.content.FileProvider
import androidx.lifecycle.lifecycleScope
import com.satb.transcriber.databinding.ActivityScoreBinding
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import okhttp3.OkHttpClient
import okhttp3.Request
import java.io.File
import java.io.FileOutputStream

/**
 * Displays the transcribed score using OpenSheetMusicDisplay -- bundled
 * locally as an asset (app/src/main/assets/opensheetmusicdisplay.min.js) so
 * rendering is fast and doesn't depend on a CDN being reachable -- and lets
 * the user download the PDF / MIDI that the backend (basic-pitch + MuseScore)
 * actually generated.
 */
class ScoreActivity : AppCompatActivity() {

    companion object {
        const val EXTRA_MUSICXML = "musicxml"
        const val EXTRA_PDF_URL = "pdf_url"
        const val EXTRA_MIDI_URL = "midi_url"
        const val EXTRA_KEY = "key_sig"
        const val EXTRA_TIME = "time_sig"
    }

    private lateinit var binding: ActivityScoreBinding

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        binding = ActivityScoreBinding.inflate(layoutInflater)
        setContentView(binding.root)

        val musicXml = intent.getStringExtra(EXTRA_MUSICXML) ?: ""
        val pdfUrl = intent.getStringExtra(EXTRA_PDF_URL)
        val midiUrl = intent.getStringExtra(EXTRA_MIDI_URL)
        val keySig = intent.getStringExtra(EXTRA_KEY) ?: "-"
        val timeSig = intent.getStringExtra(EXTRA_TIME) ?: "-"

        title = getString(R.string.score_title)
        binding.keyTimeLabel.text = getString(R.string.key_time_label, keySig, timeSig)

        setupWebView(musicXml)

        binding.btnDownloadPdf.setOnClickListener {
            val base = resolveBaseUrl()
            val url = pdfUrl?.let { if (it.startsWith("http")) it else base + it }
            if (url != null) downloadAndShare(url, "transcription.pdf", "application/pdf")
        }
        binding.btnDownloadMidi.setOnClickListener {
            val base = resolveBaseUrl()
            val url = midiUrl?.let { if (it.startsWith("http")) it else base + it }
            if (url != null) downloadAndShare(url, "transcription.mid", "audio/midi")
        }
    }

    /** pdfUrl/midiUrl from the backend are relative paths like "/files/<job>/x.pdf";
     * resolve them against the same base URL the app used to reach the backend. */
    private fun resolveBaseUrl(): String = BuildConfig.BACKEND_BASE_URL.trimEnd('/')

    private fun setupWebView(musicXml: String) {
        binding.scoreWebView.settings.javaScriptEnabled = true
        binding.scoreWebView.settings.allowFileAccess = true
        binding.scoreWebView.webViewClient = WebViewClient()

        val encoded = Base64.encodeToString(musicXml.toByteArray(Charsets.UTF_8), Base64.NO_WRAP)

        val html = """
            <!DOCTYPE html>
            <html>
            <head>
              <meta charset="utf-8" />
              <meta name="viewport" content="width=device-width, initial-scale=1.0">
              <script src="file:///android_asset/opensheetmusicdisplay.min.js"></script>
              <style>body { margin: 0; padding: 8px; background: #ffffff; }</style>
            </head>
            <body>
              <div id="osmd-container"></div>
              <script>
                function b64DecodeUnicode(str) {
                  return decodeURIComponent(atob(str).split('').map(function(c) {
                    return '%' + ('00' + c.charCodeAt(0).toString(16)).slice(-2);
                  }).join(''));
                }
                const xml = b64DecodeUnicode("$encoded");
                const osmd = new opensheetmusicdisplay.OpenSheetMusicDisplay("osmd-container", {
                  autoResize: true,
                  drawingParameters: "compacttight"
                });
                osmd.load(xml).then(function() { osmd.render(); });
              </script>
            </body>
            </html>
        """.trimIndent()

        binding.scoreWebView.loadDataWithBaseURL(
            "file:///android_asset/", html, "text/html", "utf-8", null
        )
    }

    private fun downloadAndShare(url: String, filename: String, mimeType: String) {
        lifecycleScope.launch {
            try {
                val file = withContext(Dispatchers.IO) {
                    val client = OkHttpClient()
                    val response = client.newCall(Request.Builder().url(url).build()).execute()
                    if (!response.isSuccessful) throw Exception("HTTP ${response.code}")
                    val outFile = File(getExternalFilesDir("downloads"), filename)
                    outFile.parentFile?.mkdirs()
                    response.body?.byteStream()?.use { input ->
                        FileOutputStream(outFile).use { output -> input.copyTo(output) }
                    }
                    outFile
                }
                val uri = FileProvider.getUriForFile(this@ScoreActivity, "$packageName.fileprovider", file)
                val shareIntent = Intent(Intent.ACTION_SEND).apply {
                    type = mimeType
                    putExtra(Intent.EXTRA_STREAM, uri)
                    addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
                }
                startActivity(Intent.createChooser(shareIntent, getString(R.string.share_file)))
            } catch (e: Exception) {
                Toast.makeText(this@ScoreActivity, getString(R.string.download_failed, e.message ?: "unknown error"), Toast.LENGTH_LONG).show()
            }
        }
    }
}
