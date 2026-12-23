# Drill rules

Generated from `backend/drill/rules.py` and `backend/drill/march.py`. Every check names the précis paragraph it comes from.
Checks marked *standard practice* are not spelled out in the précis available to us and must be confirmed by the instructor.

## How a check is scored

- Inside the target: **PASS** (100).
- Within the tolerance beyond the target: the score falls linearly to 0. **CLOSE** above 50, **FAIL** below.
- No camera with a suitable view: **NO VIEW** (never a guess).
- Checks a camera cannot judge (fists, eyes): **INSTRUCTOR**.

## How a verdict is reached

| Verdict | When |
|---|---|
| NOT EVALUABLE | No check could be judged. |
| WRONG POSITION | The cadet held a different position from the one commanded (Aaram Se and Vishram look the same and are accepted for each other). |
| NEEDS WORK | Any check FAILs, or the average score is below 80. |
| INCOMPLETE | Fewer than half of the camera-measurable checks were judged, or an essential check (below) was not seen by any camera. |
| PASS | Everything else. |

## Savdhan (Attention)

| Check | Précis wording | Target | Tolerance | Judged from | Reference |
|---|---|---|---|---|---|
| **Heels together** (essential) | donon erhian mili hui | ≤ 18 cm | 10 cm | front, back | LO 1.1.1 para 17 |
| Feet at 30° | panjon ka angle 30 degree | 20–40 ° | 15 ° | front | LO 1.1.1 para 17 |
| Left knee braced | donon ghutne kase hue | ≥ 170 ° | 12 ° | profile | LO 1.1.1 para 17 |
| Right knee braced | donon ghutne kase hue | ≥ 170 ° | 12 ° | profile | LO 1.1.1 para 17 |
| Left arm along the trouser seam | baju pant ki silai ke sath mile hue | ≤ 16 cm | 10 cm | front, back | LO 1.1.1 para 17 |
| Left arm hanging straight down | baju pant ki silai ke sath mile hue | ≤ 20 ° | 15 ° | front, back | LO 1.1.1 para 17 |
| Right arm along the trouser seam | baju pant ki silai ke sath mile hue | ≤ 16 cm | 10 cm | front, back | LO 1.1.1 para 17 |
| Right arm hanging straight down | baju pant ki silai ke sath mile hue | ≤ 20 ° | 15 ° | front, back | LO 1.1.1 para 17 |
| Body upright, chest out | pet andar, chhati uthi hui | ≤ 7 ° | 8 ° | profile | LO 1.1.1 para 17 |
| No lean to either side | baki position savdhan | ≤ 4 ° | 6 ° | front, back | LO 1.1.1 para 17 |
| Neck back to the collar, chin up | gardan collar ke sath mili hui, chin upar | ≤ 6 cm | 6 cm | profile | LO 1.1.1 para 17 |
| Shoulders level and back | kandhe pichhe khinche hue | ≤ 4 ° | 6 ° | front, back | LO 1.1.1 para 17 |
| Fists naturally closed | mutthi kudrati taur par bandh | instructor | – | – | LO 1.1.1 para 17 |
| Eyes to the front | nigah samne | instructor | – | – | LO 1.1.1 para 17 |

*Feet at 30°* is measured in the front view. There the feet point roughly at the camera and look far shorter than they are, so the angle between them in the picture is much too wide (a correct 30° V shows as 50–60°). The app instead measures how far each toe turns sideways, compared with the foot's real length, and adds the two turn-outs. The foot length is measured on the cadet by the side camera, where the foot is seen at full length; without a side camera it is taken as 12.5% of the cadet's height (the value measured on the shared footage).

## Vishram (Stand at ease)

| Check | Précis wording | Target | Tolerance | Judged from | Reference |
|---|---|---|---|---|---|
| **Heels 12 inches apart** (essential) | erhi to erhi 12 inch | 24–38 cm | 10 cm | front, back | LO 1.1.1 para 21 |
| Toes 18 inches apart | panja to panja 18 inch | 38–54 cm | 12 cm | front | LO 1.1.1 para 21 |
| Left knee braced | donon ghutne kase hue | ≥ 170 ° | 12 ° | profile | LO 1.1.1 para 17 |
| Right knee braced | donon ghutne kase hue | ≥ 170 ° | 12 ° | profile | LO 1.1.1 para 17 |
| **Both hands behind the back** (essential) | donon hath pichhe, bayen hath niche dahina upar | ≥ 7 cm | 6 cm | profile | LO 1.1.1 para 22 |
| **Hands clasped at the small of the back** (essential) | bayen hath niche se dahina hath upar se pakren | ≤ 22 cm | 12 cm | back | LO 1.1.1 para 21-22 |
| Body upright, chest out | pet andar, chhati uthi hui | ≤ 7 ° | 8 ° | profile | LO 1.1.1 para 17 |
| No lean to either side | baki position savdhan | ≤ 4 ° | 6 ° | front, back | LO 1.1.1 para 17 |
| Neck back to the collar, chin up | gardan collar ke sath mili hui, chin upar | ≤ 6 cm | 6 cm | profile | LO 1.1.1 para 17 |
| Shoulders level and back | kandhe pichhe khinche hue | ≤ 4 ° | 6 ° | front, back | LO 1.1.1 para 17 |

## Aaram Se (Stand easy)

| Check | Précis wording | Target | Tolerance | Judged from | Reference |
|---|---|---|---|---|---|
| **Heels 12 inches apart** (essential) | erhi to erhi 12 inch | 24–38 cm | 10 cm | front, back | LO 1.1.1 para 21 |
| Toes 18 inches apart | panja to panja 18 inch | 38–54 cm | 12 cm | front | LO 1.1.1 para 21 |
| **Both hands behind the back** (essential) | donon hath pichhe, bayen hath niche dahina upar | ≥ 7 cm | 6 cm | profile | LO 1.1.1 para 22 |
| **Hands clasped at the small of the back** (essential) | bayen hath niche se dahina hath upar se pakren | ≤ 22 cm | 12 cm | back | LO 1.1.1 para 21-22 |

## Samne Salute (Salute to the front)

| Check | Précis wording | Target | Tolerance | Judged from | Reference |
|---|---|---|---|---|---|
| Salute with the right hand, left arm down | standard practice | ≤ -20 cm | 15 cm | front, back, profile | standard practice (confirm with instructor) |
| **Right upper arm level with the shoulder** (essential) | standard practice | 80–115 ° | 20 ° | front, back | standard practice (confirm with instructor) |
| **Hand at the right eyebrow** (essential) | standard practice | ≤ 30 cm | 12 cm | front, back, profile | standard practice (confirm with instructor) |
| Forearm angled up to the head | standard practice | 35–80 ° | 20 ° | front, back | standard practice (confirm with instructor) |
| Left arm along the trouser seam | baju pant ki silai ke sath mile hue | ≤ 16 cm | 10 cm | front, back | LO 1.1.1 para 17 |
| Left arm hanging straight down | baju pant ki silai ke sath mile hue | ≤ 20 ° | 15 ° | front, back | LO 1.1.1 para 17 |
| Heels together | donon erhian mili hui | ≤ 18 cm | 10 cm | front, back | LO 1.1.1 para 17 |
| Left knee braced | donon ghutne kase hue | ≥ 170 ° | 12 ° | profile | LO 1.1.1 para 17 |
| Right knee braced | donon ghutne kase hue | ≥ 170 ° | 12 ° | profile | LO 1.1.1 para 17 |
| Body upright, chest out | pet andar, chhati uthi hui | ≤ 7 ° | 8 ° | profile | LO 1.1.1 para 17 |
| Neck back to the collar, chin up | gardan collar ke sath mili hui, chin upar | ≤ 6 cm | 6 cm | profile | LO 1.1.1 para 17 |

## Tej Chaal (quick march), experimental: target follows Settings, default 120/min

| Check | Précis wording | Target | Tolerance | Judged from | Reference |
|---|---|---|---|---|---|
| **Pace rate** (essential) | kadam ki raftar ek minute mein 120 kadam | 115–125 /min | 10 /min | front, back, profile | LO 1.1.4 para 3 |
| Pace length 30 inches | kadam ki lambai 30-inch | 70–83 cm | 12 cm | profile | LO 1.1.4 para 3 |
| Arm swings forward to shoulder height | dahina baju aage kandhe ki line mein | 70–110 ° | 25 ° | profile | LO 1.1.4 para 6 |

## Dhire Chaal (slow march), experimental

| Check | Précis wording | Target | Tolerance | Judged from | Reference |
|---|---|---|---|---|---|
| **Pace rate** (essential) | kadam ki raftar 1-minute mein 70 kadam | 66–74 /min | 8 /min | front, back, profile | LO 1.1.4 para 11 |
| Pace length 30 inches | kadam ki lambai 30-inch | 70–83 cm | 12 cm | profile | LO 1.1.4 para 3 |
| Arms steady at the sides | baki position savdhan | ≤ 30 ° | 20 ° | profile | LO 1.1.4 para 14 |
## Check against the instructor's demonstrations

`python scripts/evaluate_take.py "data/footage/Drill Footages/Dataset" --all` on the shared footage (YOLO11 pose):

| Take | Result |
|---|---|
| Savdhan take 1 | PASS 100: heels 15 cm (ankle bones), knees 176–177°, arms 9–12 cm from the seam |
| Vishram take 1 | PASS 100: heels 32 cm apart (précis 12″ = 30.5 cm), hands behind back from side and back cameras |
| Aaram Se take 1 | PASS 100 |
| Samne Salute takes 1–2, Dayne Salute | PASS 100: upper arm 93°, forearm 51°, wrist 25 cm from the eye |
| Bayne Salute takes 1–2 | NEEDS WORK 83 / PASS 95: a salute to the left, a different drill, scored here as a front salute |
| Tej Chaal, Dhire Chaal | NOT EVALUABLE: hand-held panning phones, short clips; pace rate needs fixed cameras |

## Side salutes, turns and halt (experimental)

Targets come from one instructor demonstration of each on the shared footage and are standard practice, to be confirmed by the instructor.

| Drill | How it is judged |
|---|---|
| Dayne / Bayne Salute | The front salute checks, plus the head turned at least 5 cm (nose off the line of the shoulders) to that side. For Bayne the right upper arm may be 105–145° (127–135° on the footage). |
| Dayne / Bayne / Piche Mudh | Heading at the end minus heading at the start (90° right, 90° left, 180°), then the Savdhan it ends in. |
| Tham | At least 0.5 s of marching with both feet taking paces, then still for 1 s or more in Savdhan. |

Heading is read from the order of the shoulders and, side on, from the nose, to the nearest 90°; a turn of the wrong size by less than 45° is not told apart from a correct one. Live mode needs a moment of stillness before and after a turn.

Footage notes: the front and back files of the Dayne_Mudh take show marching, so that turn was checked on its side view only. Tham has front views only.


## Fair scoring · 23 December 2026

This section replaces the older text above where they differ. Changed after a correct cadet's video was marked wrong. Checked on 16 takes of one instructor and one video of one cadet; the limits were adjusted on those same videos, so new cadets are the real test.

- **Defining checks** decide the verdict: heels together or apart, hand at the brow, arm raised, head direction, turn angle, halted from the march, arms swinging or steady.
- **Details** give advice only: feet at 30°, pace rate and pace length never fail a drill. Knees, body and side lean, level shoulders, toe gap and forearm angle fail only when more than one tolerance out (neck: two). A missed detail scores at least 80.
- **Hands behind the back**: the side and back cameras can confirm this but not rule it out. The front camera fails it only when the hands are plainly at the sides.
- **Side salutes**: the head turn is read while the arm is rising, because the hand then hides the face. An unclear head gives INCOMPLETE, never WRONG POSITION. The right upper arm may be 80–145° in every salute.
- **Salutes, live**: standing before or after the salute shows no result instead of WRONG POSITION. A hold is split where a hand goes above or below the shoulder.
- **Turns**: measured from the direction he first faced. A short stop counts once both feet are together. Side on, the feet are checked in the picture's width.
- **Marches**: at least 4 paces seen. Tej and Dhire Chaal are told apart by the arms: hands reaching 60% of the way from hip to shoulder, or staying under 35%. The instructor's own Tej Chaal is about 84 paces a minute, so the 120 target is advice.
- **Tham**: at least 3 paces seen by one camera, so the two steps of an about turn are not a march.
- **Recorded takes**: weak detections (tree trunks, railings) are ignored and a passer-by no longer replaces the cadet.

### Several cadets · 23 December 2026

Checked against videos of seven cadets and three soldiers. The limits were adjusted on cadets 1 and 2 only.

- **Heels**: together up to 14 cm (was 18); correct cadets measured 6–10 cm. In Vishram the target stays 24–38 cm, but 16 cm or more is advice: correct cadets measured 17–36 cm.
- **Toe gap in Vishram** fails only when more than two tolerances out.
- **Salutes** are judged from the front or back only: side on, the pose model mixes up the arms.
- **Tham** also accepts feet together as seen side on.
- **Turns**: a stop of 0.4 s is enough once the feet are together. A camera that could first tell his heading late does not count against one that saw the whole turn.
- **Shaking camera**: a back-and-forth shift of the whole body is left out when deciding whether he stands still. A steady drift still counts as moving.
- **The right person**: a much smaller or larger person in the same spot is never taken for the cadet, someone already standing beside him cannot become him, and a thin strip of a person at the picture's edge is ignored. Live, one distorted moment (a raised knee, a side-on face) no longer drops the lock.

### Wrong passes closed · 23 December 2026

Found on the cadets' videos and in an outside code review. No correct drill in the videos lost its pass; the videos are the ones the limits were set on, so new cadets are the real test.

- **Both feet on the ground** is a new defining check, seen from the front or back: one ankle more than 6.5 cm lower than the other fails. Correct cadets measured up to 4 cm; men stopped in mid-step 7–15 cm. A foot only slightly forward (under about 5 cm in the picture) is still missed from the front.
- **Turns**: nothing is measured across a march, so walking past and stopping is not a turn. Going 35° or more too far for 0.3 s before coming back fails, when he ends facing the camera or with his back to it. A raised foot is not "feet together".
- **Salute to the front** needs a camera that saw which way the head was. A glance that ended before the arm went up does not count, and the camera that sees him most squarely decides.
- **Vishram**: feet 16–19.5 cm apart with the hands behind the back is a narrow Vishram, not Savdhan. If the side camera sees both hands in front of him, the front camera's guess about the hands is not used.
- **Tej Chaal** needs an arm that swings up and down, not one held up. The same foot lifted again and again is not marching.
- **Shaking camera**: a clear sway (over 0.1 body heights a second) is forgiven only if the feet move with the body.
- **Two cameras** judge one position together only if they saw it at the same time.
- **The right person**: live, nothing is judged or learned while it is unclear whether it is still the cadet, and what a camera saw of somebody else is thrown away. A face that does not match overrules the floor position. In a recording, a man of another build is not joined to the cadet's track.
- **Stalled camera**: repeated pictures in a recording are not scored.

## Evidence handling · 17 December 2026

No numerical target or tolerance changed. Minimum support stays at four frames, now from a single physical camera and facing. Previously all cameras with that facing were pooled and the first allowed facing won. Now the strongest eligible view supplies a confidence-weighted median. Evidence quality combines coverage and available pose confidence. It is not a calibrated likelihood of passing.

For Halpe-26 a hidden heel now leaves heel spacing unjudged. Previously the software used the ankle even for a missing heel observation. The COCO-17 fallback still uses the historical ankle proxy because it has no heel landmarks. Both hands behind the back now uses the smaller of the two wrist setbacks instead of their average. In the regression case the old 14.1 cm passed while one wrist was at the hip. The new measurement is 0 cm, against the unchanged 7 cm minimum.

### Reference replay

Balanced RTMPose, 30 original takes, best complete rule result per take where available. Counts below show observable checks and FAIL flags. **Accuracy is unknown for every check** because none of the 30 has independent check labels. Zero observations means no measurement. Flags are not confirmed errors. Do not tune thresholds on these examples.

| Rule ID | Judged | FAIL flags |
|---|---:|---:|
| heels_together | 10 | 0 |
| feet_30_degrees | 1 | 0 |
| left_knee_braced | 4 | 0 |
| right_knee_braced | 4 | 0 |
| left_arm_at_seam | 10 | 0 |
| left_arm_hanging | 10 | 0 |
| right_arm_at_seam | 5 | 0 |
| right_arm_hanging | 5 | 0 |
| body_upright | 4 | 0 |
| no_side_lean | 6 | 0 |
| neck_to_collar | 2 | 0 |
| shoulders_level | 6 | 0 |
| fists_closed | 0 | 0 |
| eyes_front | 0 | 0 |
| heel_gap_12in | 2 | 0 |
| toe_gap_18in | 2 | 0 |
| hands_behind_back | 2 | 1 |
| hands_clasped_behind | 0 | 0 |
| salute_right_hand | 5 | 0 |
| salute_upper_arm_level | 5 | 0 |
| salute_hand_at_eyebrow | 5 | 0 |
| salute_forearm_angle | 5 | 0 |
| head_to_front | 2 | 0 |
| head_to_right | 1 | 0 |
| head_to_left | 2 | 0 |
| turn_right | 0 | 0 |
| turn_left | 1 | 0 |
| turn_about | 1 | 0 |
| halt_from_march | 2 | 0 |
| halt_steady | 2 | 0 |
| cadence | 1 | 1 |
| cadence_slow | 0 | 0 |
| pace_length | 0 | 0 |
| arm_swing_forward | 1 | 0 |
| arms_still_slow_march | 0 | 0 |
