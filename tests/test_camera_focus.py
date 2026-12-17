"""Cameras open with autofocus off and a fixed focus (unless switched off in Settings)."""

import cv2

from backend.media import cameras


class _Cap:
    def __init__(self, accepts=True):
        self.props, self.accepts = {}, accepts

    def set(self, prop, value):
        self.props[prop] = value
        return self.accepts


def test_focus_is_locked_by_default():
    cameras.set_focus(True, 0)
    cap = _Cap()
    assert cameras.lock_focus(cap)
    assert cap.props[cv2.CAP_PROP_AUTOFOCUS] == 0 and cap.props[cv2.CAP_PROP_FOCUS] == 0


def test_focus_value_is_clamped_to_logitech_steps():
    cameras.set_focus(True, 37)
    cap = _Cap()
    cameras.lock_focus(cap)
    assert cap.props[cv2.CAP_PROP_FOCUS] == 35
    cameras.set_focus(True, 999)
    assert cameras.FOCUS["value"] == 255
    cameras.set_focus(True, 0)


def test_autofocus_can_be_switched_back_on_and_refusal_is_reported():
    cameras.set_focus(False, 0)
    cap = _Cap()
    assert cameras.lock_focus(cap) and cap.props[cv2.CAP_PROP_AUTOFOCUS] == 1
    cameras.set_focus(True, 0)
    assert cameras.lock_focus(_Cap(accepts=False)) is False


def test_settings_apply_pushes_focus(tmp_path):
    from desktop.settings import Settings

    s = Settings()
    s.lock_focus, s.focus_value = True, 50
    s.apply()
    assert cameras.FOCUS == {"lock": True, "value": 50}
    cameras.set_focus(True, 0)
