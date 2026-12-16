package `in`.mceme.drillphone

import org.json.JSONObject
import java.io.IOException
import java.net.HttpURLConnection
import java.net.URL

/** The PC refused the pairing code: it changes each time the phone camera is switched on. */
class WrongCode : IOException("Wrong code")

/** Talks to backend/phone/server.py on the PC. Blocking: call off the main thread. */
class PcClient(address: String, private val code: String) {
    private val base = "http://" + if (':' in address) address else "$address:8765"

    fun hello() = request("/hello", null)

    fun state() = request("/state", null)

    fun frame(jpeg: ByteArray) = request("/frame", jpeg)

    fun command(command: JSONObject) = request("/command", command.toString().toByteArray())

    private fun request(path: String, body: ByteArray?): JSONObject {
        val connection = URL(base + path).openConnection() as HttpURLConnection
        connection.connectTimeout = 4000
        connection.readTimeout = 8000
        connection.setRequestProperty("X-Code", code)
        if (body != null) {
            connection.requestMethod = "POST"
            connection.doOutput = true
            connection.setFixedLengthStreamingMode(body.size)
            connection.outputStream.use { it.write(body) }
        }
        val ok = connection.responseCode == 200
        if (connection.responseCode == 401 || connection.responseCode == 403) throw WrongCode()
        val stream = if (ok) connection.inputStream else connection.errorStream
        val text = stream?.bufferedReader()?.use { it.readText() } ?: ""
        if (!ok) {
            val reason = runCatching { JSONObject(text).getString("error") }.getOrDefault("PC answered ${connection.responseCode}")
            throw IOException(reason)
        }
        return JSONObject(text)
    }
}
