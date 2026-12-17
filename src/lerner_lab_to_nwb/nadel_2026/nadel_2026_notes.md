# Notes concerning the nadel_2026 conversion

Whole-cell recordings of intrinsic excitability from retrobead-labeled central amygdala (CeA) neurons in acute slices,
from Nadel et al., "Adolescent stress recruits a latent amygdala-dopamine circuit to drive punishment-resistant
reward-seeking" (bioRxiv, doi:10.64898/2026.07.29.741478). This is the reference dataset for the lab's slice
electrophysiology pipeline (Aim 3 of the 2026 scope of work). It is converted locally and not uploaded to DANDI.

Open questions for the lab are in the lab questions Google Doc shared with the Lerner lab, numbered as "lab question N"
below. Open decisions about the conversion are in `nadel_2026_curator_questions.md`.

## Source data

`aCUS_ephys_raw_for_NWB/` as handed off by Jacob Nadel (README dated 9/28/26):

- `raw_data_organized/`: 32 recording days (Sept 2023 to June 2026), 191 good cell folders
- `timecourse_raw_data_organized/`: 9 recording days of the P40 vs P220 experiment, 62 good cell folders
- `tables/`: Jacob's audit tables. The conversion reads `cells_master.csv` (cell IDs, cluster labels, bead status)
  and `subjects_from_makeMice.csv` (sex, stress group, projection target, age for the timecourse mice; the lab's
  source of truth for subjects)

## Cells converted

The 198 cells in the preprint's figures, plus the 2 cells of `used cells.csv` that the figures leave out, 200 in all,
listed in `nadel_2026_paper_cells.csv` with the evidence for each (curator decision 2). The figures' cells are the cells
of the lab's per-cell analysis tables in the Zenodo bundle, which match the preprint's cell counts and F-I values in
every group of Figs. 2D to 2F: the 158 cells they share with `used cells.csv`, `m108 s1c3` (BNST, unstressed) and
`m011 s2c1 +` (SNL, unstressed), the 3 cells of the June 2026 PAG mouse 2006-151 (Fig. 2E and 2H), and the 35 P40
cells Jacob recorded (Fig. 2N). `m105 s1c1` (BNST, stressed) and `m114 s2c2` (SNL, unstressed) are in `used cells.csv`
but not in the analysis tables; they are converted with `in_preprint_figures` False. Which list is right is lab
question 1.
The P220 cohort, ES's four P40 cells, 610-005, the bead-negative 2023 cells, and the cells dropped in QC are not
converted.

Each `.h5` file is one WaveSurfer 0.945 run of one protocol on one cell, holding one or more sweeps. The six protocols
are the VC test pulse, 30 s spontaneous recording, F-I steps (500 ms, 20 pA), sag steps (500 ms, -50 pA), rheobase
steps (50 ms, 5 pA), and the VC Ih protocol.

## File organization

One NWB file per recording day (one mouse), `sub-<animal id>_ses-<date>.nwb`, 34 files in all (614 MB).

- One `IntracellularElectrode` per cell, named `electrode_<cell id>`, with `cell_id`, `slice`, and `location`.
- Each run (one WaveSurfer file) is one continuous `CurrentClampSeries`, `VoltageClampSeries`, or `IZeroClampSeries`
  in acquisition, named by NeuroConv from the file stem and the response channel (for example
  `CurrentClampSeriesM2030571-0581Electrode1Voltage`), with one stimulus template per distinct command of the run in
  `/stimulus/templates` and, where the command was recorded, a stimulus in `/stimulus/presentation`. Each sweep is a row of the intracellular recordings table that points at its samples of
  these series, and the `sequence` column holds the file stem. The gaps between sweeps make the timestamps irregular,
  so the series store per-sample timestamps.
- Icephys tables: one intracellular recording and one simultaneous recording per sweep, one sequential recording per
  run (`stimulus_type` is the protocol file name, `source_file` the WaveSurfer file, `held_near_minus_60_mV` whether
  the cell was held near -60 mV with DC current during the run).
- Per-cell columns on the `electrodes` category of the intracellular recordings table: `cell_folder`,
  `experimenter`, `snl_cluster`, `stress_group`, `projection_target` (curator decision 12; the latter two repeat what the
  subject and session descriptions say), and `in_preprint_figures`. Every converted cell is retrobead-positive (curator decision 10), which the
  electrode description states.

## Interface mapping

| Stream | Interface | Source | Status |
|---|---|---|---|
| Whole-cell recordings | `WaveSurferIntracellularInterface` and `WaveSurferIntracellularConverter` (NeuroConv) | one `.h5` file per instance | Verified |
| Subject and cell metadata | `nadel_2026_convert_session.py` | `tables/*.csv`, `nadel_2026_metadata.yaml` | Verified |

The WaveSurfer interface was written for this conversion and moved to NeuroConv. Until it is released, the
requirements pin the NeuroConv branch or commit that has it. `Nadel2026NWBConverter` subclasses the WaveSurfer
converter and adds the log sheet columns, the digitizer, and the external resources. WaveSurfer does not record
the cell, so the conversion states one electrode per cell in the metadata and points each run's response series at
its cell's electrode with `electrode_metadata_key`, so the runs of a cell share one electrode.

## Data decisions

- Response data are the raw int16 ADC counts. WaveSurfer scales counts to volts with a cubic polynomial
  (`AnalogScalingCoefficients`, lowest order first) and then divides by `AnalogChannelScales`. The quadratic and cubic
  terms change the result by less than one ADC count over the full int16 range, so `conversion` and `offset` use the
  linear terms. Checked against `read_wavesurfer_example.py`: largest difference 3e-5 mV in current clamp and 0.025 pA
  in voltage clamp. Scales are read per file, since the current monitor gain changes between runs.
- Stimulus templates are built by NeuroConv from the stimulus library in each file header, following the WaveSurfer
  0.945 source: the selected map, the first stimulus bound to the electrode's command channel, amplitude expressions
  evaluated with i = sweep position in the run, on WaveSurfer's time grid at the stimulation rate. The VC test pulse
  runs stimulate at 20 kHz, so their templates have twice the samples of their responses. The VC Ih protocol binds a
  second -0.005 mV pulse to the same channel, which WaveSurfer does not play; the conversion before NeuroConv added it.
  A run that stopped early has a template for the full sweep and a shorter response.
- The library waveform is written as each sweep's stimulus template (`/stimulus/templates`). The command loopback
  recorded on the second analog input is written as the delivered stimulus (`/stimulus/presentation`, raw int16 with
  that channel's scaling) wherever it exists (curator decision 7). Where it is valid it matches the library waveform
  within ADC noise.
- Jacob's Sept 2023 runs have no recorded command: README item 1 says their second analog input does not track the
  stimulus. Those runs have a template only, and the duplicate voltage channel is not written. Runs whose
  second input has units that do not match the clamp mode, and the I=0 run, also have no recorded command.
- Voltage clamp stimuli are stored relative to the holding potential of -70 mV, which is set on the amplifier and not
  stored in the file. Their descriptions state it.
- Three converted runs were recorded in a different clamp mode than their protocol file was saved in, listed in
  `nadel_2026_clamp_mode_mismatches.csv`. Each `.cfg` in `metadata/wavesurfer_protocols/` saves an electrode mode, and
  the header's `Ephys/ElectrodeManager/Electrodes/element1/Mode` is the mode the amplifier reported at run start. All
  2523 converted runs use one of these protocols, and the other 2520 match. At run start WaveSurfer sets the units and
  scales of the electrode's own channels (the first analog input and the analog output) from the amplifier's mode.
  The second analog input is not tied to the electrode and keeps the protocol's units and scale, and every channel
  keeps the protocol's name.
- The clamp mode in the header decides the series type (README item 5): the spontaneous run MZ recorded in VC in
  `m006 s4c1` (`m006_2023-09-12_0238.h5`, logged as "238 (VC)") is a `VoltageClampSeries`, and the I=0 run in
  `m401 s2c3` (`m401_0360.h5`) is an `IZeroClampSeries` with no stimulus. Neither is in the figure values: the notebook
  uses only the current clamp spontaneous runs, and the `sweep` value of `m006 s4c1` in `baseline RMP.csv` (126) is its
  earlier CC run. Whether to keep these runs is lab question 24.
- `m114_0433-0435.h5`, a run of the VC test pulse protocol in `m114 s2c2`, was recorded in CC. WaveSurfer set the
  first input, still named `Electrode 1 Current`, to mV at 0.01 V/mV and the output to pA at 400 pA/V, so the
  template is a -5 pA pulse. The second input, `Voltage Cmd`, kept the protocol's mV at 0.05 V/mV. During the pulse
  (0.1 to 0.2 s) it reads -0.24 "mV", which is -0.0118 V at the DAQ, close to the -0.0125 V of a -5 pA command at
  400 pA/V, so it records the current command under the protocol's voltage label. The run is a `CurrentClampSeries`
  with no recorded stimulus, since the conversion takes the recorded command in CC only from `Current Injection`, and
  NeuroConv refuses a stimulus channel in mV in current clamp. In sweep 3 the response jumps at 0.1426 s, one sample
  at 1023 mV and then near 0.7 mV, and stays there to the end of the sweep. `m114_0432-0434.h5`, recorded in VC 15 s
  after this run started, runs the test pulse again with the sweep counter set back to 432, so its sweep numbers
  overlap this run's and those of the F-I run `m114_0422-0432.h5`. The log's end test pulse, sweeps 436-438 at
  15 MΩ, is in no test pulse file (lab question 19). The cell is not in the figures.
- Runs held near -60 mV with DC current are converted and marked (`held_near_minus_60_mV`), 107 files from 13 SNL
  cells, listed in `nadel_2026_log_held_runs.csv` from the log's "holding at -60 mV" rows and notes (README "Holding").
  The logged holding current, where the log gives one per run, is the `bias_current` of each response series. The
  lab's per-cell values average these runs with the runs at rest (for `m021 s1c2`, the F-I `sweep` value 200.5 in
  `baseline Firing Rate.csv` is the mean of sweeps 120, 131, 142 at rest and 259, 270, 281 held), so keeping them
  reproduces the figures. The README asks for them to be excluded; whether they belong in the analysis is lab
  question 2.
- `nadel_2026_misfiled_runs.csv` reassigns `m009_0001-0003.h5` and `m009_0004.h5`, which sit in MZ's `m009 s3c1`
  folder but are the first test pulse and spontaneous run of Jacob's `m009 s1c1` (README item 3). The 12 copies of
  other `m009 s1c1` runs in that folder are not read, since MZ's cell is not in the paper.
- Not converted: `bad/` folders, `pics/`, the per-cell slice images, and the free-text notes in the log sheets (lab
  question 9).

## Reproduction of the preprint figures

`notebooks/nadel_2026_figure_2_reproduction.ipynb` recomputes the data panels of Fig. 2 (except 2K) and Fig. S4 from the NWB
files, to compare with the preprint's panels. Every curve panel (2D to 2I, 2N, and S4A to S4I) matches the values in
the preprint's statistics tables. The lab's measurement rules that this required, found by
matching the lab's per-cell tables in the Zenodo bundle:

- Firing rate counts upward crossings of 0 mV at least 5 ms apart over the whole 2 s sweep and divides by the 0.5 s
  step, so spikes after the step count toward the rate.
- Latency, mean ISI, and adaptation index come from ipfx 2.1.2 with no filter and spikes detected over the whole sweep.
  A cell's latency at a current is the mean over its runs, including runs whose first spike precedes the step
  (negative latency), and is left out when that mean is negative.
- Runs held near -60 mV are averaged with the runs at rest, and only cells with `in_preprint_figures` True are used.
- The bar panels (2J to 2M) remove outliers within each group with ROUT (Q = 0.1%), as the preprint describes; the curve
  panels keep every cell.
- A rheobase run that never fires counts as its largest step plus 5 pA, and the runs of a cell are averaged.

2M is not reproduced: the lab averaged only some rheobase runs for seven cells and used the F-I steps for eight cells
that have the 5 pA protocol, with no rule the files show. 2K is not drawn, since the preprint does not describe how
capacitance was calculated from the test pulse.

## Log sheet metadata

The three Excel log sheets in `metadata/log_sheets/` are read directly by `nadel_2026_extract_log_sheets.py`, which
writes `nadel_2026_log_cells.csv`, `nadel_2026_log_test_pulses.csv`, `nadel_2026_log_held_runs.csv`, and
`nadel_2026_log_sessions.csv` (curator
decision 9). Each row records its source sheet and rows, and every typo fix or blanked entry is listed in the script
and in the `extraction_note` column. Cells are matched to their log block by the sweep numbers of their files, since
many blocks are mislabeled or unlabeled; MZ's cells are read from his own sheet under his numbering.

- On the electrode: `resistance` (pipette resistance) where the log has it, as text such as "4.1 MOhm".
  `initial_access_resistance` would hold access at break-in, but that column is empty for every paper cell.
- Per-cell columns: `time_of_recording`, `pipette_offset`, `fast_capacitance_compensation`,
  `holding_current_to_minus_70_mV`, `resting_potential`, `bath_drugs`. Holding current and resting potential are text,
  since some entries hold two readings. The log states no units; descriptions give units only where Jacob's README
  does. A column is left out of a file when no cell that day has a value.
- Per run: `access_resistance` (MOhm) on the sequential recordings table for the 373 test-pulse runs with a logged
  value.
- Per day: the NWBFile `notes` field holds the internal, surgery, slicing outcome, and days since surgery.
- Coverage is better than Jacob's scraped CSVs (for example time of recording 193 vs 173 cells, pipette offset 84 vs
  70), but several fields stay sparse because the sheets are.

## Synchronization

All data in a file come from one DAQ and one WaveSurfer clock per run. Runs are placed on one timeline by
`ClockAtRunStart` (local time, America/Chicago); the session start is the earliest run of the day, and each sweep starts
at its run start plus its `timestamp`.

## Metadata

- Session-level text (slices, pharmacology, internal, devices, surgery) is from the preprint methods.
- Subject sex, stress group, and projection target come from `subjects_from_makeMice.csv`. Age is set only for the
  P40 mice (from makeMice); the P70 mice have no age or date of birth yet (lab question 6), which NWB Inspector
  reports as critical for those 30 files.
- Experimenters are the preprint's authors, in author order, for every file. The per-cell `experimenter` column keeps
  the initials of the person who recorded the cell (JN or MZ), as in the folder names.

## Ontology annotation

`nadel_2026_external_resources.yaml`, written into each file as HERD references:

- species `Mus musculus`: NCBITaxon:10090
- strain `C57BL/6J`: RRID:IMSR_JAX:000664 (Jackson Laboratory strain 000664, from the preprint's key resources table)
- institution `Northwestern University`: ROR:000e0be47 (Evanston, United States)
- electrode location `Central amygdalar nucleus`: MBA:536, and UBERON:0002883 (its cross-references include
  Allen 536)

Not annotated: experimenters (no ORCIDs in the preprint).
