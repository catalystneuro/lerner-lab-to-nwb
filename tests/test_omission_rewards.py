from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import numpy as np
import pytest
from neuroconv.utils import dict_deep_update, load_dict_from_file
from pynwb import NWBFile

import lerner_lab_to_nwb.seiler_2024 as seiler_2024
from lerner_lab_to_nwb.seiler_2024 import Seiler2024CSVBehaviorInterface, Seiler2024OptogeneticInterface
from lerner_lab_to_nwb.seiler_2024.medpc_helpers import read_medpc_file

METADATA_PATH = Path(seiler_2024.__file__).parent / "seiler_2024_metadata.yaml"


@pytest.fixture
def metadata() -> dict:
    return load_dict_from_file(METADATA_PATH)


@pytest.fixture
def medpc_file_path(tmp_path) -> Path:
    # The omission programs write every reward to array D and counter O, and never write array B
    file_path = tmp_path / "276.405"
    file_path.write_text(
        "\n"
        "Start Date: 10/01/20\n"
        "End Date: 10/01/20\n"
        "Subject: 276.405\n"
        "Experiment: \n"
        "Group: \n"
        "Box: 3\n"
        "Start Time: 10:12:40\n"
        "End Time: 10:36:02\n"
        "MSN: 20sOmissions_TTL\n"
        "O:       3.000\n"
        "A:\n"
        "     0:        2.150        4.300\n"
        "B:\n"
        "     0:        0.000\n"
        "C:\n"
        "     0:        0.000\n"
        "D:\n"
        "     0:       24.300       44.350       64.400\n"
    )
    return file_path


@pytest.fixture
def csv_file_path(tmp_path) -> Path:
    file_path = tmp_path / "276.405_10-01-20.csv"
    file_path.write_text(
        ",Start Date,End Date,Subject,Experiment,Group,Box,Start Time,End Time,MSN,"
        "LeftNoseTs,LeftRewardTs,RightNoseTs,RightRewardTs,DurationOfPE,portEntryTs\n"
        # The omission rewards in MedPC array D are exported as RightRewardTs
        "0,10/01/20,10/01/20,276.405,,,3,10:12:40,10:36:02,20sOmissions_TTL,2.15,,,24.3,1.0,25.0\n"
        "1,,,,,,,,,,4.3,,,44.35,2.0,45.1\n"
        "2,,,,,,,,,,,,,64.4,2.0,65.2\n"
    )
    return file_path


@pytest.fixture
def csv_nwbfile(csv_file_path, metadata) -> NWBFile:
    interface = Seiler2024CSVBehaviorInterface(file_path=str(csv_file_path), verbose=False)
    metadata = dict_deep_update(interface.get_metadata(), metadata)
    metadata["NWBFile"]["session_id"] = "test"
    nwbfile = NWBFile(
        session_description="test",
        identifier="test",
        session_start_time=datetime(2020, 10, 1, 10, 12, 40, tzinfo=ZoneInfo("America/Chicago")),
    )
    interface.add_to_nwbfile(nwbfile=nwbfile, metadata=metadata)
    return nwbfile


@pytest.fixture
def optogenetics_nwbfile(medpc_file_path, metadata) -> NWBFile:
    interface = Seiler2024OptogeneticInterface(
        file_path=str(medpc_file_path),
        session_conditions={"Start Date": "10/01/20", "Start Time": "10:12:40"},
        start_variable="Start Date",
        experimental_group="DLS-Excitatory",
        optogenetic_treatment="ChR2Scrambled",
        verbose=False,
    )
    metadata = dict_deep_update(interface.get_metadata(), metadata)
    metadata["MedPC"]["MSN"] = "20sOmissions_TTL"
    metadata["NWBFile"]["session_id"] = "test"
    nwbfile = NWBFile(
        session_description="test",
        identifier="test",
        session_start_time=datetime(2020, 10, 1, 10, 12, 40, tzinfo=ZoneInfo("America/Chicago")),
    )
    interface.add_to_nwbfile(nwbfile=nwbfile, metadata=metadata)
    return nwbfile


@pytest.mark.parametrize("msn", ["20sOmissions_TTL", "20sOmissions"])
def test_omission_rewards_are_not_right_rewards(medpc_file_path, metadata, msn):
    medpc_name_to_output_name = metadata["MedPC"]["msn_to_medpc_name_to_output_name"][msn]
    medpc_name_to_counter_name = metadata["MedPC"]["msn_to_medpc_name_to_counter_name"][msn]
    session_dict = read_medpc_file(
        file_path=medpc_file_path,
        medpc_name_to_info_dict={
            "B": {"name": medpc_name_to_output_name["B"], "is_array": True},
            "D": {"name": medpc_name_to_output_name["D"], "is_array": True},
            "O": {"name": medpc_name_to_counter_name["O"], "is_array": False},
        },
        session_conditions={"Start Date": "10/01/20", "Start Time": "10:12:40"},
        start_variable="Start Date",
    )
    np.testing.assert_array_equal(session_dict["reward_times"], np.array([24.3, 44.35, 64.4]))
    assert session_dict["rewards"] == "3.000"
    assert "right_reward_times" not in session_dict


def test_csv_omission_rewards_are_not_right_rewards(csv_nwbfile):
    behavior = csv_nwbfile.processing["behavior"]
    np.testing.assert_array_equal(behavior["reward_times"].timestamps, np.array([24.3, 44.35, 64.4]))
    assert "right_reward_times" not in behavior.data_interfaces


def test_omission_probe_has_no_optogenetic_series(optogenetics_nwbfile):
    assert "OptogeneticSeries" not in optogenetics_nwbfile.stimulus
    assert "OptogeneticStimulusSite" in optogenetics_nwbfile.ogen_sites
