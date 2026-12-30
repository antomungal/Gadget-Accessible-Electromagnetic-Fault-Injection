# EMS-ANA-01 — A0 multimeter measurements and hardware photographs

## Provenance and scope
Readings supplied by the author in the second-revision discussion on 29 December 2026; acquisition date and individual reading timestamps were not supplied in that message. The manuscript identifies the instrument as an RS-14 multimeter. These CSVs are a faithful transcription of the reported readings, not an instrument-generated export. The measurement point is A0; the background readings were taken with the Arduino powered and Raspberry Pi off. Repeatability readings were taken with the probe in a fixed position. Do not equate five displayed readings with five independent acquisition sessions.

- data/preliminary-a0.csv: preliminary DC and AC readings per condition.
- data/background.csv: four background configurations; replicate positions/settings are as reported, not inferred.
- data/repeatability-raw.csv: five readings per condition and mode (30 numerical observations).
- results: sample standard deviations, descriptive CV, means, extrema, and changes of AC means. Run `python3 recompute_statistics.py` from any working directory.
- photographs: three author-supplied original WebP files showing the EM-Sense prototype, Arduino UNO R4 WiFi, breadboard, coaxial connection and microSD card adapter. Exact photograph dates and correspondence to specific individual measurements were not supplied.

For the off-state DC readings the minimum is 1.2 mV (not 1.1 mV in the author-supplied summary); the raw readings are not changed. AC readings are the multimeter's displayed values, not independently calibrated RMS or frequency-response measurements. The preliminary and repeatability measurements are separate sets and are not pooled. Differences in reported AC readings do not establish attribution to software-specific emissions or prove effective analogue bandwidth/absence of aliasing.

Reviewer references: R1.3/R1.15; hardware configuration and analogue acquisition limitations.
