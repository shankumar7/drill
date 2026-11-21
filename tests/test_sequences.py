import numpy as np

from backend.core.types import PoseDetection
from backend.evaluation.sequence import VisarjanSequence

VALID_STATUSES = {"pass", "fail", "partial_pass", "not_evaluable"}


def test_visarjan_returns_status_and_score_in_the_right_fields():
    det = PoseDetection(track_id=1, bbox=np.zeros(4), confidence=0.9, keypoints=np.zeros((17, 3)))
    result = VisarjanSequence().evaluate(det)
    assert result.status in VALID_STATUSES
    assert isinstance(result.score, (int, float))
