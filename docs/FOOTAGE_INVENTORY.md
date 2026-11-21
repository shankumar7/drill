# Footage inventory

Dataset shared on Google Drive (`Drill Footages/`), 168 MB. Footage is not stored in git; regenerate this file with
`python scripts/inventory_footage.py "data/footage/Drill Footages" -o docs/FOOTAGE_INVENTORY.md`.

**Observations**

- One person (an instructor) demonstrates each drill, indoors, filmed on phones in portrait (about 480x864, 30 fps). These are correct reference examples; there is no group footage yet.
- 13 of 30 takes have all three views (front, side, back); 11 takes have a single view.
- The views of a take **start within about 0.2 s of each other** (measured by aligning their audio with `backend/media/audio_sync.py`). Their durations differ by up to 20 s (e.g. Tezz_Chal take_2: 3.1 / 6.3 / 23.4 s) only because recording stopped at different times. The remaining 0.1–0.2 s (3–6 frames) still matters at a foot stamp, so views are aligned on audio before being combined.
- Keypoints are 17-point COCO (no heel/toe points), stored for every 3rd frame.
- A bystander is visible in some front views.

| Drill | Take | Views | Resolution | FPS | Duration (s) front/side/back | Duration spread (s) | Keypoint frames (every Nth) | Frames with both ankles confident front/side/back |
|---|---|---|---|---|---|---|---|---|
| Aaram_Se | take_1 | front, side, back | 478x850, 480x864 | 30 | 3.6/3.2/16.2 | 13.0 | 160 (every 3) | 36/32/160 |
| Bayne_Mudh | take_1 | front, side, back | 478x850, 480x864 | 30 | 5.1/7.4/6.6 | 2.2 | 74 (every 3) | 52/74/66 |
| Bayne_Salute | take_1 | front, back | 478x850, 480x864 | 30 | 4.3/-/6.0 | 1.7 | 60 (every 3) | 43/0/60 |
| Bayne_Salute | take_2 | front | 480x864 | 30 | 4.8/-/- | 0.0 | 48 (every 3) | 48/0/0 |
| Chalte_Chalte_Bayne_Salute | take_1 | front, side, back | 478x850, 480x864 | 30 | 12.0/14.7/10.8 | 3.9 | 147 (every 3) | 87/145/108 |
| Chalte_Chalte_Bayne_Salute | take_2 | front, side | 478x850 | 30 | 12.3/11.5/- | 0.8 | 123 (every 3) | 96/114/0 |
| Chalte_Chalte_Bayne_Salute | take_3 | side | 478x850 | 30 | -/14.7/- | 0.0 | 147 (every 3) | 0/145/0 |
| Chalte_Chalte_Bayne_Salute | take_4 | side | 480x864 | 30 | -/13.2/- | 0.0 | 132 (every 3) | 0/132/0 |
| Chalte_Chalte_Bayne_Salute | take_5 | side | 480x864 | 30 | -/11.3/- | 0.0 | 113 (every 3) | 0/113/0 |
| Chalte_Chalte_Dayne_Salute | take_1 | front, side, back | 478x850, 480x864 | 29, 30 | 13.0/14.1/13.3 | 1.2 | 139 (every 3) | 65/135/133 |
| Chalte_Chalte_Dayne_Salute | take_2 | front, back | 478x850, 480x864 | 30 | 10.3/-/13.6 | 3.3 | 136 (every 3) | 92/0/136 |
| Chalte_Chalte_Dayne_Salute | take_3 | front | 478x850 | 30 | 13.0/-/- | 0.0 | 130 (every 3) | 65/0/0 |
| Dayne_Mudh | take_1 | front, side, back | 478x850, 480x864 | 30 | 6.0/9.3/6.3 | 3.3 | 93 (every 3) | 61/93/63 |
| Dayne_Salute | take_1 | front, back | 480x864 | 30 | 5.0/-/9.4 | 4.4 | 93 (every 3) | 50/0/93 |
| Dheere_Chal | take_1 | front, side, back | 478x850, 480x864 | 30 | 10.3/9.7/8.1 | 2.3 | 103 (every 3) | 43/98/80 |
| Khuli_Line_Chal | take_1 | front, side | 478x850, 480x864 | 30 | 5.3/5.6/- | 0.2 | 56 (every 3) | 54/56/0 |
| Nikhat_Line_Chal | take_1 | front, side, back | 478x850, 480x864 | 29, 30 | 5.2/5.6/4.8 | 0.8 | 56 (every 3) | 52/56/48 |
| Piche_Mudh | take_1 | front, side, back | 478x850, 480x864 | 30 | 5.2/6.2/6.8 | 1.7 | 68 (every 3) | 52/63/68 |
| Salute_And_Chal | take_1 | side, back | 480x864 | 30 | -/9.5/11.0 | 1.6 | 109 (every 3) | 0/95/109 |
| Samne_Ek_Kadam_Chal | take_1 | back | 480x864 | 30 | -/-/7.4 | 0.0 | 73 (every 3) | 0/0/73 |
| Samne_Salute | take_1 | front, side, back | 478x850, 480x864 | 30 | 3.0/3.1/7.1 | 4.1 | 70 (every 3) | 30/32/70 |
| Samne_Salute | take_2 | front | 480x864 | 30 | 4.3/-/- | 0.0 | 43 (every 3) | 43/0/0 |
| Savdhan | take_1 | front, side | 478x850, 480x864 | 29, 30 | 5.4/6.3/- | 0.9 | 63 (every 3) | 53/63/0 |
| Tezz_Chal | take_1 | front, side, back | 478x850, 480x864 | 29, 30 | 5.6/5.5/6.7 | 1.2 | 66 (every 3) | 36/48/66 |
| Tezz_Chal | take_2 | front, side, back | 478x850, 480x864 | 30 | 3.1/6.3/23.4 | 20.3 | 231 (every 3) | 23/62/231 |
| Tezz_Chal_And_Salute | take_1 | front | 480x864 | 30 | 8.8/-/- | 0.0 | 88 (every 3) | 88/0/0 |
| Tham | take_1 | front | 478x850 | 30 | 5.2/-/- | 0.0 | 52 (every 3) | 52/0/0 |
| Tham | take_2 | front | 478x850 | 30 | 4.2/-/- | 0.0 | 43 (every 3) | 43/0/0 |
| Visharjan | take_1 | front | 480x864 | 30 | 25.3/-/- | 0.0 | 254 (every 3) | 254/0/0 |
| Vishram | take_1 | front, side, back | 478x850, 480x864 | 30 | 5.2/5.5/15.5 | 10.3 | 153 (every 3) | 53/55/152 |

## Synced output videos

| File | Resolution | FPS | Duration (s) |
|---|---|---|---|
| aaram_se_synced_output.mp4 | 800x480 | 30 | 3.2 |
| chalte_chalte_dayne_salute_synced_output.mp4 | 800x480 | 30 | 13.0 |
| dayne_mudh_synced_output.mp4 | 800x480 | 30 | 6.0 |
| dayne_salute_synced_output.mp4 | 532x480 | 30 | 5.0 |
| dheere_chal_synced_output.mp4 | 800x480 | 30 | 8.0 |
| khuli_line_chal_synced_output.mp4 | 534x480 | 30 | 5.3 |
| nikhat_line_chal_synced_output.mp4 | 800x480 | 30 | 4.8 |
| piche_mudh_synced_output.mp4 | 800x480 | 30 | 5.2 |
| samne_ek_kadam_chal_synced_output.mp4 | 266x480 | 30 | 7.4 |
| savadhan_synced_output.mp4 | 804x480 | 29 | 4.4 |
| tezz_chal_synced_output.mp4 | 800x480 | 29 | 5.6 |

**Totals:** 20 drills, 30 takes, 61 camera views, 11 synced videos.
