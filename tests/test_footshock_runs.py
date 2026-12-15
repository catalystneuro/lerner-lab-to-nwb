from pathlib import Path

import pandas as pd
import pytest
from pynwb import NWBHDF5IO

from lerner_lab_to_nwb.seiler_2024.seiler_2024_convert_session import get_session_description, session_to_nwb


@pytest.fixture
def data_dir_path(tmp_path) -> Path:
    data_dir_path = tmp_path / "data"
    data_dir_path.mkdir()
    pd.DataFrame(
        {
            "Mouse ID": ["87.239"],
            "Sex": ["Male"],
            "Surgical Manipulation": ["Fiber Photometry"],
            "Treatment": [None],
            "Experiment": ["Fiber Photometry"],
            "Hemisphere with DMS": ["Left"],
            "Behavior": ["RI60"],
            "Punishment Group": ["Delayed Punishment Resistant"],
        }
    ).to_excel(data_dir_path / "MouseDemographicsCorrected.xlsx", sheet_name="Mouse Demographics", index=False)
    return data_dir_path


@pytest.fixture
def behavior_file_path(data_dir_path) -> Path:
    # 87.239's two footshock runs on 03/04/19, of which the second is the probe
    run_header = (
        "\n"
        "Start Date: 03/04/19\n"
        "End Date: 03/04/19\n"
        "Subject: 87.239\n"
        "Box: 1\n"
        "Start Time: {start_time}\n"
        "End Time: {end_time}\n"
        "MSN: Footshock Degradation right\n"
    )
    run_counters = (
        "O:       1.000\n"
        "P:       1.000\n"
        "R:       2.000\n"
        "S:       0.000\n"
        "W:       1.000\n"
    )
    run_arrays = (
        "A:\n"
        "     0:       30.000\n"
        "B:\n"
        "C:\n"
        "     0:       10.000       20.000\n"
        "D:\n"
        "     0:       20.000\n"
        "E:\n"
        "     0:        1.000\n"
        "G:\n"
        "     0:       21.000\n"
        "H:\n"
        "     0:       10.000\n"
    )
    file_path = data_dir_path / "87.239"
    file_path.write_text(
        run_header.format(start_time="09:55:34", end_time="10:33:40")
        + run_counters
        + run_arrays
        + run_header.format(start_time="10:35:02", end_time="11:35:05")
        + run_counters
        + run_arrays
    )
    return file_path


def test_get_session_description_of_probe_by_sheet():
    session_description = get_session_description(
        msn_session_description="Footshock Probe, shocks delivered on right nose pokes",
        fiber_photometry_folder_path=None,
        from_ttls=False,
        photometry_stage=None,
        footshock_run_role="probe_by_sheet",
    )
    assert session_description == (
        "Footshock Probe, shocks delivered on right nose pokes. The footshock program was run more than once on this "
        "day, and an earlier run also delivered footshocks. The shock count in the lab's records matches this run, so "
        "it is the footshock probe."
    )


def test_get_session_description_of_restart():
    session_description = get_session_description(
        msn_session_description="Footshock Probe, shocks delivered on left nose pokes",
        fiber_photometry_folder_path=None,
        from_ttls=False,
        photometry_stage=None,
        footshock_run_role="restart",
    )
    assert session_description == (
        "Footshock Probe, shocks delivered on left nose pokes. The footshock program was run more than once on this "
        "day. This run delivered no footshocks, and a later run is the footshock probe."
    )


class TestSessionToNwb:
    @pytest.mark.parametrize(
        "start_time, expected_session_description",
        [
            (
                "09:55:34",
                "Footshock Probe, shocks delivered on right nose pokes. The footshock program was run more than once "
                "on this day. This run delivered footshocks, but the shock count in the lab's records matches a later "
                "run, which is the footshock probe.",
            ),
            (
                "10:35:02",
                "Footshock Probe, shocks delivered on right nose pokes. The footshock program was run more than once "
                "on this day, and an earlier run also delivered footshocks. The shock count in the lab's records "
                "matches this run, so it is the footshock probe.",
            ),
        ],
    )
    def test_footshock_run_session_description(
        self, data_dir_path, behavior_file_path, tmp_path, start_time, expected_session_description
    ):
        output_dir_path = tmp_path / "nwbfiles"
        session_to_nwb(
            data_dir_path=data_dir_path,
            output_dir_path=output_dir_path,
            behavior_file_path=behavior_file_path,
            subject_id="87.239",
            session_conditions={"Start Date": "03/04/19", "Start Time": start_time},
            start_variable="Start Date",
            experiment_type="FP",
            experimental_group="DPR",
            verbose=False,
        )
        nwbfile_path = output_dir_path / f"sub-87.239_ses-FP_DPR_2019-03-04T{start_time.replace(':', '-')}.nwb"
        with NWBHDF5IO(nwbfile_path, mode="r") as io:
            nwbfile = io.read()
            assert nwbfile.session_description == expected_session_description
