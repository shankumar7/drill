"""Which person signals "evaluate me": one hand raised above the head, lowered, then the other.

Either hand may go first, so it also works with a mirrored camera (where the model's left and
right are swapped). Drill itself never does this: the salute raises only the right hand.
"""

from __future__ import annotations

from dataclasses import dataclass

from backend.drill.take import _match_cost
from backend.pose.skeleton import Pose

HOLD_S = 0.5  # each hand must stay up this long
NEXT_S = 8.0  # the second hand must follow within this time
FORGET_S = 1.0  # a person not seen this long starts again
MIN_CONF = 0.4


def raised_hand(pose: Pose) -> str | None:
    """"left" or "right" when exactly that hand is above the head and the other is down."""
    names = ("nose", "left_shoulder", "right_shoulder", "left_wrist", "right_wrist")
    if not pose.has("nose", "left_shoulder", "right_shoulder", min_conf=MIN_CONF):
        return None
    nose, ls, rs, lw, rw = (pose.xy(n) for n in names)
    shoulder_y = (ls[1] + rs[1]) / 2
    high = nose[1] - 0.3 * max(shoulder_y - nose[1], 0.0)  # clearly above the face, not scratching it
    for side, wrist, other, other_name in (("left", lw, rw, "right_wrist"), ("right", rw, lw, "left_wrist")):
        if pose.has(f"{side}_wrist", min_conf=MIN_CONF) and wrist[1] < high:
            if not pose.has(other_name, min_conf=MIN_CONF) or other[1] > shoulder_y:
                return side
    return None


@dataclass(eq=False)  # compared by identity: the boxes are arrays
class _Signaller:
    bbox: object
    seen: float
    hand: str | None = None  # hand currently up
    since: float = 0.0
    first: str | None = None  # hand already completed
    first_at: float = 0.0


class HandSignal:
    def __init__(self) -> None:
        self.people: list[_Signaller] = []

    @property
    def started(self) -> bool:
        return any(p.first for p in self.people)

    def update(self, poses: list[Pose], t: float) -> Pose | None:
        """The person who has just completed the signal, or None."""
        people, free = [], [p for p in self.people if t - p.seen < FORGET_S]
        for pose in poses:
            near = min(free, key=lambda p: _match_cost(p.bbox, pose), default=None)
            if near is not None and _match_cost(near.bbox, pose) < 1.0:
                free.remove(near)
            else:
                near = _Signaller(pose.bbox.copy(), t)
            near.bbox, near.seen = pose.bbox.copy(), t
            people.append(near)
            if near.first and t - near.first_at > NEXT_S:
                near.first = None
            hand = raised_hand(pose)
            if hand != near.hand:
                near.hand, near.since = hand, t
            if hand is None or t - near.since < HOLD_S:
                continue
            if near.first is None or near.first == hand:
                near.first, near.first_at = hand, t
            else:
                self.people = []
                return pose
        self.people = people + free  # keep those briefly missed
        return None
