package com.satb.transcriber

import android.Manifest
import android.content.Intent
import android.content.pm.PackageManager
import android.net.Uri
import android.os.Bundle
import android.widget.Toast
import androidx.activity.result.contract.ActivityResultContracts
import androidx.appcompat.app.AppCompatActivity
import androidx.core.content.ContextCompat
import androidx.lifecycle.lifecycleScope
import com.satb.transcriber.databinding.ActivityMainBinding
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import okhttp3.MediaType.Companion.toMediaTypeOrNull
import okhttp3.MultipartBody
import okhttp3.RequestBody.Companion.asRequestBody
import okhttp3.RequestBody.Companion.toRequestBody
import java.io.File
import java.io.FileOutputStream

class MainActivity : AppCompatActivity() {

    private lateinit var binding: ActivityMainBinding
    private var pickedAudioFile: File? = null
    private var recorder: AudioRecorderHelper? = null
    private var isRecording = false

    // "melody" = single line, to be auto-harmonized into SATB
    // "choir_mix" = full SATB already present in a single mixed recording
    private var selectedMode = "melody"

    private val pickAudioLauncher =
        registerForActivityResult(ActivityResultContracts.GetContent()) { uri: Uri? ->
            uri?.let { copyUriToCacheFile(it) }
        }

    private val recordAudioPermission =
        registerForActivityResult(ActivityResultContracts.RequestPermission()) { granted ->
            if (granted) toggleRecording() else
                Toast.makeText(this, "Microphone permission is required to record.", Toast.LENGTH_SHORT).show()
        }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        binding = ActivityMainBinding.inflate(layoutInflater)
        setContentView(binding.root)
        recorder = AudioRecorderHelper(this)

        binding.modeToggleGroup.check(binding.modeMelody.id)
        binding.modeToggleGroup.addOnButtonCheckedListener { _, checkedId, isChecked ->
            if (isChecked) {
                selectedMode = if (checkedId == binding.modeMelody.id) "melody" else "choir_mix"
            }
        }

        binding.btnPickFile.setOnClickListener {
            pickAudioLauncher.launch("audio/*")
        }

        binding.btnRecord.setOnClickListener {
            if (ContextCompat.checkSelfPermission(this, Manifest.permission.RECORD_AUDIO)
                != PackageManager.PERMISSION_GRANTED
            ) {
                recordAudioPermission.launch(Manifest.permission.RECORD_AUDIO)
            } else {
                toggleRecording()
            }
        }

        binding.btnTranscribe.setOnClickListener {
            val file = pickedAudioFile
            if (file == null) {
                Toast.makeText(this, "Pick or record an audio file first.", Toast.LENGTH_SHORT).show()
            } else {
                uploadAndTranscribe(file)
            }
        }
    }

    private fun toggleRecording() {
        if (!isRecording) {
            recorder?.startRecording()
            isRecording = true
            binding.btnRecord.text = getString(R.string.stop_recording)
            binding.status.text = getString(R.string.recording_in_progress)
        } else {
            val file = recorder?.stopRecording()
            isRecording = false
            binding.btnRecord.text = getString(R.string.record_audio)
            if (file != null) {
                pickedAudioFile = file
                binding.status.text = getString(R.string.ready_to_transcribe, file.name)
            }
        }
    }

    private fun copyUriToCacheFile(uri: Uri) {
        val name = "picked_${System.currentTimeMillis()}"
        val outFile = File(cacheDir, name)
        contentResolver.openInputStream(uri)?.use { input ->
            FileOutputStream(outFile).use { output -> input.copyTo(output) }
        }
        pickedAudioFile = outFile
        binding.status.text = getString(R.string.ready_to_transcribe, outFile.name)
    }

    private fun uploadAndTranscribe(file: File) {
        binding.progress.visibility = android.view.View.VISIBLE
        binding.btnTranscribe.isEnabled = false
        binding.status.text = getString(R.string.uploading)

        lifecycleScope.launch {
            try {
                val result = withContext(Dispatchers.IO) {
                    val audioBody = file.asRequestBody("audio/*".toMediaTypeOrNull())
                    val audioPart = MultipartBody.Part.createFormData("audio", file.name, audioBody)
                    val modePart = MultipartBody.Part.createFormData(
                        "mode", "", selectedMode.toRequestBody("text/plain".toMediaTypeOrNull())
                    )
                    ApiClient.service.transcribe(audioPart, modePart)
                }

                if (result.isSuccessful && result.body() != null) {
                    val body = result.body()!!
                    binding.status.text = getString(
                        R.string.transcription_done, body.keySignature, body.timeSignature
                    )
                    if (body.warnings.isNotEmpty()) {
                        Toast.makeText(this@MainActivity, body.warnings.joinToString(" "), Toast.LENGTH_LONG).show()
                    }
                    val intent = Intent(this@MainActivity, ScoreActivity::class.java).apply {
                        putExtra(ScoreActivity.EXTRA_MUSICXML, body.musicXml)
                        putExtra(ScoreActivity.EXTRA_PDF_URL, body.pdfUrl)
                        putExtra(ScoreActivity.EXTRA_MIDI_URL, body.midiUrl)
                        putExtra(ScoreActivity.EXTRA_KEY, body.keySignature)
                        putExtra(ScoreActivity.EXTRA_TIME, body.timeSignature)
                    }
                    startActivity(intent)
                } else {
                    binding.status.text = getString(R.string.transcription_failed, result.code().toString())
                }
            } catch (e: Exception) {
                binding.status.text = getString(R.string.transcription_error, e.message ?: "unknown error")
            } finally {
                binding.progress.visibility = android.view.View.GONE
                binding.btnTranscribe.isEnabled = true
            }
        }
    }
}
