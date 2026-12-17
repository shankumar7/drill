package `in`.mceme.drillphone

import org.json.JSONObject
import java.io.IOException
import java.net.HttpURLConnection
import java.net.URL

/** Asks GitHub for the newest published release. Sends nothing about the phone or the cadets. */
object Updates {
    private const val LATEST = "https://api.github.com/repos/shankumar7/drill/releases/latest"

    data class Release(val version: String, val download: String)

    /** The newest release with an APK. Blocking: call off the main thread. */
    fun latest(): Release {
        val connection = URL(LATEST).openConnection() as HttpURLConnection
        connection.connectTimeout = 6000
        connection.readTimeout = 8000
        connection.setRequestProperty("Accept", "application/vnd.github+json")
        connection.setRequestProperty("User-Agent", "DrillEvaluation-app")
        if (connection.responseCode != 200) throw IOException("GitHub answered ${connection.responseCode}")
        val release = JSONObject(connection.inputStream.bufferedReader().use { it.readText() })
        val assets = release.getJSONArray("assets")
        val apk = (0 until assets.length()).map { assets.getJSONObject(it) }
            .firstOrNull { it.getString("name").endsWith(".apk") }
            ?: throw IOException("the newest release has no app file")
        return Release(release.getString("tag_name").removePrefix("v"), apk.getString("browser_download_url"))
    }

    /** "1.0.10" is newer than "1.0.9": compare number by number. */
    fun isNewer(version: String, than: String): Boolean {
        fun parts(v: String) = v.split('.').map { it.toIntOrNull() ?: 0 }
        val a = parts(version)
        val b = parts(than)
        for (i in 0 until maxOf(a.size, b.size)) {
            val x = a.getOrElse(i) { 0 }
            val y = b.getOrElse(i) { 0 }
            if (x != y) return x > y
        }
        return false
    }
}
