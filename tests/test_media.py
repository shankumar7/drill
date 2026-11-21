import cv2
import numpy as np

from backend.media.audio_sync import HOP, SAMPLE_RATE, estimate_offset
from backend.media.sources import VideoFileSource


def clicks(times, duration, rng):
    audio = rng.normal(0, 0.01, int(duration * SAMPLE_RATE)).astype(np.float32)
    for t in times:
        i = int(t * SAMPLE_RATE)
        audio[i : i + 400] += rng.normal(0, 0.8, 400).astype(np.float32)
    return audio


def test_audio_offset_recovers_a_known_lag():
    rng = np.random.default_rng(0)
    stamps = np.array([1.0, 2.3, 2.8, 4.1, 6.0, 7.7])
    reference = clicks(stamps, 10.0, rng)
    other = clicks(stamps - 1.37, 8.0, rng)  # this phone started 1.37 s later
    result = estimate_offset(reference, other)
    assert abs(result.offset - 1.37) <= 2 * HOP / SAMPLE_RATE
    assert result.confidence > 1.5


def test_video_source_maps_session_time_to_frames(tmp_path):
    path = tmp_path / "v.mp4"
    writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), 10.0, (64, 48))
    for i in range(30):
        writer.write(np.full((48, 64, 3), i * 8, np.uint8))
    writer.release()
    src = VideoFileSource(path, "front", offset=0.5)
    assert abs(src.duration - 3.0) < 0.15
    assert src.frame_at(0.4) is None  # before this view started
    frame = src.frame_at(1.5)
    assert frame.index == 10 and abs(frame.timestamp - 1.5) < 1e-6
    assert src.frame_at(10.0) is None
    src.close()
