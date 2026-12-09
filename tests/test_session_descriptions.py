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
            "Mouse ID": ["75.214"],
            "Sex": ["Female"],
            "Surgical Manipulation": ["Fiber Photometry"],
            "Treatment": [None],
            "Experiment": ["Fiber Photometry"],
            "Hemisphere with DMS": ["Left"],
            "Behavior": ["DPR"],
            "Punishment Group": ["Sensitive"],
        }
    ).to_excel(data_dir_path / "MouseDemographicsCorrected.xlsx", sheet_name="Mouse Demographics", index=False)
    return data_dir_path


@pytest.fixture
def behavior_file_path(data_dir_path) -> Path:
    # A behavior-only day on a program that sends TTLs to the photometry rig
    file_path = data_dir_path / "75.214"
    file_path.write_text(
        "\n"
        "Start Date: 10/29/18\n"
        "End Date: 10/29/18\n"
        "Subject: 75.214\n"
        "Box: 1\n"
        "Start Time: 10:30:13\n"
        "End Time: 11:30:16\n"
        "MSN: FOOD_FR1 TTL Left\n"
        "O:       0.000\n"
        "P:       2.000\n"
        "R:       0.000\n"
        "S:       1.000\n"
        "W:       2.000\n"
        "A:\n"
        "     0:       10.000       20.000\n"
        "B:\n"
        "     0:       10.000\n"
        "C:\n"
        "D:\n"
        "E:\n"
        "     0:        0.500        1.000\n"
        "G:\n"
        "     0:       12.000       30.000\n"
    )
    return file_path


class TestSessionToNwb:
    def test_behavior_only_session_description(self, data_dir_path, behavior_file_path, tmp_path):
        output_dir_path = tmp_path / "nwbfiles"
        session_to_nwb(
            data_dir_path=data_dir_path,
            output_dir_path=output_dir_path,
            behavior_file_path=behavior_file_path,
            subject_id="75.214",
            session_conditions={"Start Date": "10/29/18", "Start Time": "10:30:13"},
            start_variable="Start Date",
            experiment_type="FP",
            experimental_group="DPR",
            verbose=False,
        )
        nwbfile_path = output_dir_path / "sub-75.214_ses-FP_DPR_2018-10-29T10-30-13.nwb"
        with NWBHDF5IO(nwbfile_path, mode="r") as io:
            nwbfile = io.read()
            assert nwbfile.session_description == "FR1 Training, rewards delivered on left nose pokes"


def test_get_session_description_of_88_239_left_run():
    session_description = get_session_description(
        msn_session_description="RI60 Training with concurrent fiber photometry, rewards delivered on right nose pokes",
        fiber_photometry_folder_path="Delayed Punishment Resistant/Early/Photo_88_239-190219-140027",
        from_ttls=False,
        photometry_stage="early",
    )
    assert session_description == (
        "RI60 Training with concurrent fiber photometry, rewards delivered on right nose pokes. The lab's records mark "
        "this as the mouse's early fiber photometry recording. The fiber photometry recording starts about 586 s "
        "before this session's MedPC run, and event times count from the start of the recording. From about 24 to "
        "564 s it covers a FOOD_RI 60 LEFT TTL run that was started by mistake and is not converted as a session, and "
        "the TTLs of that run are kept: the 94 left nose pokes, 23 port entries, 1 right nose poke and 1 right reward "
        "before 586 s belong to it."
    )
