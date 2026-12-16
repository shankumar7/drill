package `in`.mceme.drillphone

import android.content.Context
import android.graphics.Canvas
import android.graphics.Color
import android.graphics.Paint
import android.util.AttributeSet
import android.view.View

/** The skeleton the PC found, drawn over the preview. */
class SkeletonView(context: Context, attrs: AttributeSet?) : View(context, attrs) {
    data class Line(val x1: Float, val y1: Float, val x2: Float, val y2: Float, val colour: Int)

    private var lines: List<Line> = emptyList()
    private var aspect = 3f / 4f // width / height of the pictures sent
    private val paint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        strokeWidth = 4 * resources.displayMetrics.density
        strokeCap = Paint.Cap.ROUND
        color = Color.GREEN
    }

    fun show(found: List<Line>, imageAspect: Float) {
        lines = found
        aspect = imageAspect
        invalidate()
    }

    override fun onDraw(canvas: Canvas) {
        // the preview is fitted inside its box (FIT_CENTER): find the same rectangle
        val drawnWidth = minOf(width.toFloat(), height * aspect)
        val drawnHeight = drawnWidth / aspect
        val left = (width - drawnWidth) / 2
        val top = (height - drawnHeight) / 2
        for (line in lines) {
            paint.color = line.colour
            canvas.drawLine(
                left + line.x1 * drawnWidth, top + line.y1 * drawnHeight,
                left + line.x2 * drawnWidth, top + line.y2 * drawnHeight, paint,
            )
        }
    }
}
