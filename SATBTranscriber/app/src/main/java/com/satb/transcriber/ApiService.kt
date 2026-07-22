package com.satb.transcriber

import okhttp3.MultipartBody
import retrofit2.Response
import retrofit2.http.Multipart
import retrofit2.http.Part

/** Matches the JSON produced by backend/main.py -> POST /transcribe */
data class TranscriptionResult(
    val jobId: String,
    val keySignature: String,
    val timeSignature: String,
    val musicXml: String,
    val pdfUrl: String,
    val midiUrl: String,
    val warnings: List<String> = emptyList()
)

interface ApiService {

    @Multipart
    @retrofit2.http.POST("transcribe")
    suspend fun transcribe(
        @Part audio: MultipartBody.Part,
        @Part mode: MultipartBody.Part // "melody" or "choir_mix"
    ): Response<TranscriptionResult>
}
