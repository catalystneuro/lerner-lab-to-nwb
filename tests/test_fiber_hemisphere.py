from pathlib import Path

import pandas as pd
import pytest

from lerner_lab_to_nwb.seiler_2024.seiler_2024excelmetadatainterface import Seiler2024ExcelMetadataInterface

SUBJECTS = [
    ("1.1", "Fiber Photometry", "Right"),
    ("2.2", "Fiber Photometry", "Left"),
    ("3.3", "Fiber Photometry", None),
    ("4.4", "DMS Excitatory", "Left"),
    ("5.5", "DMS Excitatory", None),
    ("6.6", "DMS Inhibitory", "both"),
    ("7.7", "DMS Inhibitory Group 2", "both"),
    ("8.8", "DLS Excitatory", "DLS-right"),
    ("9.9", "DLS Excitatory", "DLS-left"),
    ("10.10", "DLS Excitatory", "DLS- left"),
    ("11.11", "DLS Excitatory", "DLS-"),
]


@pytest.fixture
def file_path(tmp_path) -> Path:
    file_path = tmp_path / "MouseDemographics.xlsx"
    df = pd.DataFrame(
        {
            "Mouse ID": [subject_id for subject_id, _, _ in SUBJECTS],
            "Experiment": [experiment for _, experiment, _ in SUBJECTS],
            "Behavior": "FR1",
            "Sex": "Male",
            "Surgical Manipulation": "Surgery",
            "Hemisphere with DMS": [hemisphere for _, _, hemisphere in SUBJECTS],
            "Punishment Group": "Resistant",
            "Treatment": "Control",
        }
    )
    df.to_excel(file_path, sheet_name="Mouse Demographics", index=False)
    return file_path


class TestSeiler2024ExcelMetadataInterface:
    @pytest.mark.parametrize(
        "subject_id, expected_note",
        [
            ("1.1", "DMS fiber: right hemisphere; DLS fiber: left hemisphere"),
            ("2.2", "DMS fiber: left hemisphere; DLS fiber: right hemisphere"),
            ("3.3", "DMS and DLS fibers: hemispheres not recorded"),
            ("4.4", "DMS fiber: left hemisphere"),
            ("5.5", "DMS fiber: hemisphere not recorded"),
            ("6.6", "DMS fibers: both hemispheres"),
            ("7.7", "DMS fibers: both hemispheres"),
            ("8.8", "DLS fiber: right hemisphere"),
            ("9.9", "DLS fiber: left hemisphere"),
            ("10.10", "DLS fiber: left hemisphere"),
            ("11.11", "DLS fiber: hemisphere not recorded"),
        ],
    )
    def test_fiber_hemisphere_note(self, file_path, subject_id, expected_note):
        interface = Seiler2024ExcelMetadataInterface(file_path=str(file_path), subject_id=subject_id, verbose=False)
        notes = interface.get_metadata()["NWBFile"]["notes"]
        assert notes.splitlines()[0] == expected_note
