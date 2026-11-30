from pathlib import Path

import pytest

from lerner_lab_to_nwb.seiler_2024.seiler_2024_convert_dataset import get_photometry_folder_to_stage

PHOTOMETRY_FOLDERS = [
    "Delayed Punishment Resistant/Early/Photo_1_1-190101-100000",
    "Delayed Punishment Resistant/Late/1.1/Photo_1_1-190101-100000",  # the early recording, copied next to the late one
    "Delayed Punishment Resistant/Late/1.1/Photo_1_1-190120-100000",
    "Punishment Sensitive/Early RI60/Photo_2_2-190102-100000",
    "Punishment Sensitive/Late RI60/Photo_3_3-190121-100000",
    "Punishment Sensitive/Late RI60/92.246/Photo_92_246-190228-132737",
    "Punishment Resistant/Late RI60/61.207/Photo_61_207-181017-105639",
    "RR20/late/Photo_4_4-190122-100000",
]


@pytest.fixture
def photometry_path(tmp_path) -> Path:
    photometry_path = tmp_path / "Photometry"
    for folder in PHOTOMETRY_FOLDERS:
        (photometry_path / folder).mkdir(parents=True)
    return photometry_path


def test_get_photometry_folder_to_stage(photometry_path):
    assert get_photometry_folder_to_stage(photometry_path) == {
        "Photo_1_1-190101-100000": "early",
        "Photo_1_1-190120-100000": "late",
        "Photo_2_2-190102-100000": "early",
        "Photo_3_3-190121-100000": "late",
        "Photo_92_246-190228-132737": "neither",
        "Photo_61_207-181017-105639": "early",
        "Photo_4_4-190122-100000": "late",
    }
