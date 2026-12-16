package `in`.mceme.drillphone

import android.Manifest
import android.content.pm.PackageManager
import android.graphics.Bitmap
import android.graphics.Color
import android.graphics.Matrix
import android.os.Bundle
import android.os.SystemClock
import android.view.View
import android.widget.ArrayAdapter
import android.widget.Button
import android.widget.EditText
import android.widget.Spinner
import android.widget.TextView
import androidx.activity.result.contract.ActivityResultContracts
import androidx.appcompat.app.AppCompatActivity
import androidx.camera.core.CameraSelector
import androidx.camera.core.ImageAnalysis
import androidx.camera.core.ImageProxy
import androidx.camera.core.Preview
import androidx.camera.core.resolutionselector.AspectRatioStrategy
import androidx.camera.core.resolutionselector.ResolutionSelector
import androidx.camera.lifecycle.ProcessCameraProvider
import androidx.camera.view.PreviewView
import androidx.core.content.ContextCompat
import org.json.JSONObject
import java.io.ByteArrayOutputStream
import java.util.concurrent.Executors

/** Camera and screen only: the PC runs the model and scores the drill. */
class MainActivity : AppCompatActivity() {
    private val camera = Executors.newSingleThreadExecutor() // frames: one in flight, older ones dropped
    private val network = Executors.newSingleThreadExecutor() // buttons

    @Volatile private var client: PcClient? = null
    @Volatile private var streaming = false
    @Volatile private var seenLive = false
    @Volatile private var startedAt = 0L

    private var drills = listOf<Pair<String, String>>()
    private var cadets = listOf<Pair<Int?, String>>()

    private val askCamera = registerForActivityResult(ActivityResultContracts.RequestPermission()) { granted ->
        if (granted) openCamera() else say("Allow the camera to use this app.")
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setContentView(R.layout.activity_main)
        val saved = getPreferences(MODE_PRIVATE)
        find<EditText>(R.id.address).setText(saved.getString("address", ""))
        spinner(R.id.view, listOf("In front of the cadet", "At the cadet's side"))
        find<PreviewView>(R.id.preview).scaleType = PreviewView.ScaleType.FIT_CENTER
        find<Button>(R.id.connect).setOnClickListener { connect() }
        find<Button>(R.id.start).setOnClickListener { if (streaming) stopLive() else startLive() }
        find<Button>(R.id.save).setOnClickListener { save() }
        if (ContextCompat.checkSelfPermission(this, Manifest.permission.CAMERA) == PackageManager.PERMISSION_GRANTED) {
            openCamera()
        } else {
            askCamera.launch(Manifest.permission.CAMERA)
        }
    }

    override fun onStop() {
        super.onStop()
        if (streaming) stopLive()
    }

    override fun onDestroy() {
        super.onDestroy()
        camera.shutdown()
        network.shutdown()
    }

    private fun <T : View> find(id: Int): T = findViewById(id)

    private fun say(text: String) = runOnUiThread { find<TextView>(R.id.status).text = text }

    private fun spinner(id: Int, items: List<String>) {
        val adapter = ArrayAdapter(this, android.R.layout.simple_spinner_item, items)
        adapter.setDropDownViewResource(android.R.layout.simple_spinner_dropdown_item)
        find<Spinner>(id).adapter = adapter
    }

    /** Run on the network thread; say what went wrong instead of crashing. */
    private fun send(action: (PcClient) -> Unit) {
        val pc = client ?: return
        network.execute {
            try {
                action(pc)
            } catch (error: Exception) {
                say("PC not reached: ${error.message}")
            }
        }
    }

    private fun connect() {
        val address = find<EditText>(R.id.address).text.toString().trim()
        val code = find<EditText>(R.id.code).text.toString().trim()
        if (address.isEmpty() || code.length != 6) {
            say("Type the address and the 6-digit code shown on the PC.")
            return
        }
        client = PcClient(address, code)
        say("Connecting…")
        send { pc ->
            val hello = pc.hello()
            val drillList = hello.getJSONArray("drills")
            val cadetList = hello.getJSONArray("cadets")
            runOnUiThread {
                drills = (0 until drillList.length()).map { drillList.getJSONObject(it) }
                    .map { it.getString("id") to it.getString("title") }
                cadets = (0 until cadetList.length()).map { cadetList.getJSONObject(it) }
                    .map { (if (it.isNull("id")) null else it.getInt("id")) to it.getString("name") }
                spinner(R.id.drill, drills.map { it.second })
                spinner(R.id.cadet, cadets.map { it.second })
                getPreferences(MODE_PRIVATE).edit().putString("address", address).apply()
                find<View>(R.id.connectCard).visibility = View.GONE
                find<View>(R.id.setupCard).visibility = View.VISIBLE
                say("Connected. Stand the phone so the whole body is in the picture.")
            }
        }
    }

    private fun startLive() {
        val command = JSONObject().put("name", "start")
            .put("drill", drills.getOrNull(find<Spinner>(R.id.drill).selectedItemPosition)?.first)
            .put("cadet", cadets.getOrNull(find<Spinner>(R.id.cadet).selectedItemPosition)?.first ?: JSONObject.NULL)
            .put("view", if (find<Spinner>(R.id.view).selectedItemPosition == 1) "side" else "front")
        send { pc ->
            pc.command(command)
            seenLive = false
            startedAt = SystemClock.elapsedRealtime()
            streaming = true
            runOnUiThread { showButton(true) }
        }
    }

    private fun stopLive() {
        streaming = false
        showButton(false)
        send { pc -> pc.command(JSONObject().put("name", "stop")) }
    }

    private fun save() {
        send { pc ->
            pc.command(JSONObject().put("name", "save"))
            Thread.sleep(600) // the PC answers before its window has saved
            val state = pc.state()
            runOnUiThread { say(state.optString("message")) }
        }
    }

    private fun showButton(live: Boolean) {
        val button = find<Button>(R.id.start)
        button.text = if (live) "Stop live" else "3. Start live"
        button.setBackgroundResource(if (live) R.drawable.button_stop else R.drawable.button_primary)
    }

    private fun openCamera() {
        val providers = ProcessCameraProvider.getInstance(this)
        providers.addListener({
            val shape = ResolutionSelector.Builder()
                .setAspectRatioStrategy(AspectRatioStrategy.RATIO_4_3_FALLBACK_AUTO_STRATEGY).build()
            val preview = Preview.Builder().setResolutionSelector(shape).build()
            preview.setSurfaceProvider(find<PreviewView>(R.id.preview).surfaceProvider)
            val analysis = ImageAnalysis.Builder().setResolutionSelector(shape)
                .setBackpressureStrategy(ImageAnalysis.STRATEGY_KEEP_ONLY_LATEST)
                .setOutputImageFormat(ImageAnalysis.OUTPUT_IMAGE_FORMAT_RGBA_8888)
                .build()
            analysis.setAnalyzer(camera) { image -> image.use { sendFrame(it) } }
            val provider = providers.get()
            provider.unbindAll()
            provider.bindToLifecycle(this, CameraSelector.DEFAULT_BACK_CAMERA, preview, analysis)
        }, ContextCompat.getMainExecutor(this))
    }

    private fun sendFrame(image: ImageProxy) {
        val pc = client
        if (!streaming || pc == null) return
        try {
            // upright, as the person looking at the phone sees it
            val raw = image.toBitmap()
            val turn = Matrix().apply { postRotate(image.imageInfo.rotationDegrees.toFloat()) }
            val upright = Bitmap.createBitmap(raw, 0, 0, raw.width, raw.height, turn, true)
            val jpeg = ByteArrayOutputStream()
            upright.compress(Bitmap.CompressFormat.JPEG, 75, jpeg)
            val state = pc.frame(jpeg.toByteArray())
            runOnUiThread { show(state, upright.width.toFloat() / upright.height) }
        } catch (error: Exception) {
            say("PC not reached: ${error.message}")
            Thread.sleep(500)
        }
    }

    private fun show(state: JSONObject, aspect: Float) {
        if (!streaming) return
        val live = state.optBoolean("live")
        if (live) {
            seenLive = true
        } else if (seenLive || SystemClock.elapsedRealtime() - startedAt > 5000) {
            streaming = false // stopped on the PC, or it could not start
            showButton(false)
        }
        val bones = state.optJSONArray("bones")
        val lines = (0 until (bones?.length() ?: 0)).map { bones!!.getJSONArray(it) }.map {
            SkeletonView.Line(
                it.getDouble(0).toFloat(), it.getDouble(1).toFloat(), it.getDouble(2).toFloat(), it.getDouble(3).toFloat(),
                Color.parseColor(it.getString(4)),
            )
        }
        find<SkeletonView>(R.id.skeleton).show(if (streaming) lines else emptyList(), aspect)
        say(state.optString("message").ifEmpty { state.optString("status") })
        val colour = ContextCompat.getColor(
            this,
            when (state.optString("verdict_key")) {
                "PASS" -> R.color.pass
                "INCOMPLETE" -> R.color.warn
                "NOT EVALUABLE" -> R.color.grey
                "" -> R.color.ink
                else -> R.color.fail
            },
        )
        find<TextView>(R.id.score).apply {
            text = if (state.isNull("score")) "–" else state.optInt("score").toString()
            setTextColor(colour)
        }
        find<TextView>(R.id.verdict).apply {
            text = state.optString("verdict")
            setTextColor(colour)
        }
        find<TextView>(R.id.detail).text = state.optString("detail")
        find<TextView>(R.id.corrections).text = state.optString("corrections")
    }
}
