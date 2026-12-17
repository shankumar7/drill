# Recording drills for training

## Before the first take

Use a private local folder on this PC. Assign each performer a permanent code such as P001. Use P followed by 3–8 digits. One person keeps the same code across all drills, dates and uniforms. Never reuse a code for another person. Keep names, numbers, photos and personal details out of notes. Leave the cadet selection empty for training.

1. Mount a front camera facing the centre of the chest and a side camera at 90° to the front. Assign them in Cameras. Add a rear view looking at both hands and a diagonal corner view at about 45° if available. Enter their device indices or local camera addresses in the back and corner boxes on Record footage before connecting. Use different devices. Check the four previews.
2. Frame the entire body, with space above the raised hand and below the boots throughout the movement. Keep bystanders clear. Use fixed cameras, avoid panning and mark a measured route for marches. Repeat floor calibration after moving or rotating a camera. See [placement drawing](camera_placement.svg).
3. Check cables, free space, light and focus. Try a short recording. Check that every intended view plays and that the recorded roles match the actual cameras.

## Each recording

Choose one drill and code. Set lighting and indoor or outdoor. If unsure, leave the take unlabelled. Use F9 or Start recording. Allow two seconds of stillness before the command and after the movement. Hold a stationary position for at least three seconds. For a march, film several complete strides without leaving the frame. Press F9 again. If a camera drops out or the disk fills, correct the problem and repeat in a new take.

Open **Dataset** with Ctrl+D. Review the actual videos in the recording folder. Select the take, label the observed performance correct or incorrect, tick every confirmed fault, add useful notes and save the review. Do not assume a deliberately attempted fault happened. Mark uncertain takes unlabelled. The flag marks examples selected for further review. A check that cannot be seen needs another angle or an instructor observation. Do not turn missing evidence into a pass. Review the code, conditions and notes before every take.

For a drill with multiple phases, record separate phases where practical. For precise timing and measurements an analyst can enter phase intervals and independently measured values in take.json as described in the [model card](MODEL_CARD.md). Never copy model predictions into labels.

## Collection plan

For **each of the 20 drills**, start with at least **30 correct and 30 faulty takes from at least 8 different performers**. Have each person demonstrate both correct execution and each common fault deliberately, first one fault at a time, then combinations. Collect several takes per person on different days. Vary distance, lighting, uniforms, backgrounds and location. Balance conditions across labels. Avoid collecting all faults from one person or in one location.

Use the dashboard to check shortfalls after each session. Re-record broken clips. Reserve test performers before model development. Keep their takes out of coaching, tuning and review queues for training. Keep all clips, labels, caches, photos, model files and backups on this PC.
