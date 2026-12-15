"""Convert the entire dataset to NWB.

This conversion script defines the `dataset_to_nwb()` function, which converts the entire Seiler 2024 dataset to NWB.
When run as a script, this file calls `dataset_to_nwb()` with the appropriate arguments as well as `western_dataset_to_nwb()`, which converts all the western blot data.
The dataset_to_nwb() function first obtains all of the session_to_nwb arguments for each session in the dataset using the fp_to_nwb() and opto_to_nwb() functions.
Then dataset_to_nwb() converts each session to NWB by calling session_to_nwb() with the appropriate arguments, handling any errors by writing each one to a dedicated .txt file.

The fp_to_nwb() function obtains all of the session_to_nwb arguments for each session in the FP Experiments portion of the dataset,
including sessions with concurrent fiber photometry and behavior as well as sessions with behavior alone.
First, the function iterates through all of the fiber photometry folders, extracting the photometry_folder_path and the subject_id from the folder name.
Then, it finds the all the behavior sessions for a given subject_id using get_fp_header_variables().
Then, it matches each fiber photometry session with one of the behavior sessions using the start_date.
The folders in TTL_ONLY_PHOTOMETRY_FOLDER_TO_RUN have no MedPC record, so they are converted from their TTLs alone.
Once, all the fiber photometry sessions have been added,
this function iterates through all of the behavior files to add the behavior sessions without fiber photometry (omitting any duplicates).

The get_fp_header_variables() function obtains a group of header variables for all the behavioral sessions from a subject directory in the following way:
1. From the medpc output files organized by subject,
2. From the medpc output files organized by date whose Subject field names the subject, omitting runs that are also in 1,
3. From the medpc output files organized by date that can be matched with a csv file organized by subject,
4. From the csv files organized by subject that cannot be matched with a medpc output file.
    These sessions have placeholders for missing metadata: start_time = "00:00:00", msn = "Unknown".

The opto_to_nwb() function obtains all of the session_to_nwb arguments for each session in the Opto Experiments portion of the dataset.
First, the function iterates through all of the optogenetic files (both MedPC output and .csv), and extracts all the relevant file info using get_opto_header_variables().
Then, it iterates through all of the sessions for a given file and adds the session_to_nwb arguments for each session (omitting any duplicates).
Then, it adds all the sessions in the DLS Excitatory folder organized by date instead of by subject.

The get_opto_header_variables() function obtains a group of header variables for all the behavioral sessions from a subject_path in the following way:
1. If the subject_path is a MedPC output file, it reads the file and extracts the headers for each session in that file.
2. If the subject_path is a folder, it iterates through all of the medpc files and .csv files in that folder and extracts the headers for each session in each file.
In both cases, when several MedPC runs share a start time, the one whose Subject field refers to the subject is used.

The rest of the functions defined in this script are relatively self-explanatory helpers with their own documentation.

Note that the dataset conversion uses multiprocessing, currently set to 4 workers.  To use more or fewer workers, simply
change the `max_workers` argument to `dataset_to_nwb()`.
"""
from pathlib import Path
from typing import Union
from tqdm import tqdm
from datetime import datetime
import shutil
import pandas as pd
import numpy as np
from concurrent.futures import ProcessPoolExecutor, as_completed
from pprint import pformat
import traceback
import re
import yaml

from lerner_lab_to_nwb.seiler_2024.seiler_2024_convert_session import (
    session_to_nwb,
    western_blot_to_nwb,
    split_western_blot,
)
from lerner_lab_to_nwb.seiler_2024.medpc_helpers import get_medpc_variables, read_medpc_file
from lerner_lab_to_nwb.seiler_2024.seiler_2024csvbehaviorinterface import Seiler2024CSVBehaviorInterface


SUBJECTS_TO_SKIP = {  # subject IDs that are not in the demographics sheet
    "289.407",
    "244.464",
    "264.477",
    "264.478",
    "102.260",
    "262.259",  # parsed from "Scrambled/2021-10-29_262_259 - Copy.478", a copy of 262.478's 10/29/21 run
    "289.408",
    "264.475",
    "129.425",
    "250.427",
    "95.259",
    "309.399",
    "433.421",
    "416.405",
    "364.426",
}

# Runs saved in another mouse's MedPC file, whose Subject field, box, and program match the mouse they belong to
MISFILED_RUN_TO_SUBJECT_ID = {  # (subject ID of the file, start date, start time): subject ID of the run
    ("113.283", "07/18/19", "12:36:46"): "123.280",
    ("322.415", "10/26/20", "11:48:23"): "321.415",
    ("123.411", "11/20/20", "13:43:03"): "441.424",
    ("429.419", "11/20/20", "13:43:53"): "130.425",
    ("343.483", "10/21/21", "15:25:37"): "262.478",
    ("267.476", "10/28/21", "14:23:02"): "260.478",
    ("244.464", "10/27/21", "11:15:55"): "244.465",
    ("479", "06/13/19", "09:43:23"): "480",
}

# Runs that share a start time with another run in the same MedPC file, whose Subject field, box, and program match
# the mouse they belong to
UNLISTED_RUN_TO_SUBJECT_ID = {  # (file relative to data_dir_path, start date, start time, box): subject ID of the run
    ("Opto Experiments/DMS Inhibitory/Group 1/Halo/123.411", "11/20/20", "13:43:03", "2"): "128.424",
    ("Opto Experiments/DMS Inhibitory/Group 1/Halo/123.411", "11/20/20", "13:43:03", "6"): "437.422",
    ("Opto Experiments/DMS Inhibitory/Group 2/Scrambled/2021-10-21_343", "10/21/21", "15:25:37", "5"): "268.476",
    ("Opto Experiments/DMS Inhibitory/Group 2/Scrambled/2021-10-21_343", "10/21/21", "15:25:37", "4"): "259.478",
    ("Opto Experiments/DMS Inhibitory/Group 2/Scrambled/2021-10-21_343", "10/21/21", "15:25:37", "6"): "270.476",
    ("FP Experiments/Behavior/DPR/272.396/272.396", "07/28/20", "13:21:15", "4"): "334.394",
    (
        "Opto Experiments/DLS Excitatory/Scrambled/338/2020-09-07_09h08m_Subject 338.398",
        "09/07/20",
        "09:09:13",
        "3",
    ): "311.403",
    ("Opto Experiments/DMS Excitatory/ChR2/121.280", "06/26/19", "14:16:57", "3"): "114.273",
    ("FP Experiments/Behavior/DPR/346.394/346.394", "07/31/20", "12:03:31", "6"): "333.393",
}


# Subject fields in the MedPC files organized by date that mistype a subject ID, whose box and program match the mouse
# they belong to
MISTYPED_SUBJECT_FIELD_TO_SUBJECT_ID = {
    "98.258": "98.257",
    "101.26": "101.260",
}

# Photometry recordings with no MedPC record, converted from their TTLs alone, with the start date and time of the TDT
# block and the MSN of the program that sent the TTLs
TTL_ONLY_PHOTOMETRY_FOLDER_TO_RUN = {
    # 89.247's footshock probe on 03/08/19 (17 Sock TTLs). The only MedPC run of 89.247 that day is the probe test that
    # started at 10:59:10, after the recording ended (https://github.com/catalystneuro/lerner-lab-to-nwb/issues/106)
    "Photo_89_247-190308-095258": ("03/08/19", "09:53:22", "Footshock Degradation Left"),
    # 99.257's early RR20 recording on 04/16/19. 99.257 has no MedPC run between RR10 on 04/12/19 and the footshock
    # degradation on 04/17/19, and runs RR20_Right_AHJS from 04/18/19
    # (https://github.com/catalystneuro/lerner-lab-to-nwb/issues/118)
    "Photo_99_257-190416-125551": ("04/16/19", "12:56:24", "RR20_Right_AHJS"),
}

# Recordings that only appear in a mouse's subfolder of a Late folder, but whose date is not the late recording of the
# mouse in the demographics sheet's phenotype tabs
LATE_SUBFOLDER_PHOTOMETRY_FOLDER_TO_STAGE = {
    "Photo_61_207-181017-105639": "early",  # the sheet's early date for 61.207
    "Photo_63_207-181015-093910": "early",  # the sheet's early date for 63.207
    "Photo_92_246-190228-132737": "neither",  # the sheet gives 02/27/19 as early and 03/19/19 as late for 92.246
}


def dataset_to_nwb(
    *,
    data_dir_path: Union[str, Path],
    output_dir_path: Union[str, Path],
    max_workers: int = 1,
    stub_test: bool = False,
    verbose: bool = True,
):
    """Convert the entire dataset to NWB.

    Parameters
    ----------
    data_dir_path : Union[str, Path]
        The path to the directory containing the raw data.
    output_dir_path : Union[str, Path]
        The path to the directory where the NWB files will be saved.
    stub_test : bool, optional
        Whether to run a stub test, by default False
    verbose : bool, optional
        Whether to print verbose output, by default True
    """
    start_variable = "Start Date"
    data_dir_path = Path(data_dir_path)
    output_dir_path = Path(output_dir_path)
    fp_session_to_nwb_args_per_session = fp_to_nwb(
        data_dir_path=data_dir_path,
        output_dir_path=output_dir_path,
        start_variable=start_variable,
        stub_test=stub_test,
        verbose=verbose,
    )
    opto_session_to_nwb_args_per_session = opto_to_nwb(
        data_dir_path=data_dir_path,
        output_dir_path=output_dir_path,
        start_variable=start_variable,
        stub_test=stub_test,
        verbose=verbose,
    )
    pre_skip_session_to_nwb_args_per_session = add_unlisted_runs(
        session_to_nwb_args_per_session=reassign_misfiled_runs(
            fp_session_to_nwb_args_per_session + opto_session_to_nwb_args_per_session
        ),
        data_dir_path=data_dir_path,
        unlisted_run_to_subject_id=UNLISTED_RUN_TO_SUBJECT_ID,
    )
    port_entry_duration_path = data_dir_path / "sessions_without_port_entry_durations.yaml"
    no_port_entry_duration_sessions = get_no_port_entry_duration_sessions(
        port_entry_file_path=port_entry_duration_path,
        session_to_nwb_args_per_session=pre_skip_session_to_nwb_args_per_session,
        overwrite=False,
    )
    session_to_nwb_args_per_session = []
    for session_to_nwb_kwargs in pre_skip_session_to_nwb_args_per_session:
        session_key = get_session_key_from_kwargs(session_to_nwb_kwargs)
        if session_key in no_port_entry_duration_sessions:
            session_to_nwb_kwargs["has_port_entry_durations"] = False
        subject_id = session_to_nwb_kwargs["subject_id"]
        if subject_id in SUBJECTS_TO_SKIP:
            continue
        session_to_nwb_args_per_session.append(session_to_nwb_kwargs)

    futures = []
    with ProcessPoolExecutor(max_workers=max_workers) as executor:
        for session_to_nwb_kwargs in session_to_nwb_args_per_session:
            experiment_type = session_to_nwb_kwargs["experiment_type"]
            experimental_group = session_to_nwb_kwargs["experimental_group"]
            subject_id = session_to_nwb_kwargs["subject_id"]
            optogenetic_treatment = session_to_nwb_kwargs.get("optogenetic_treatment", None)
            if experiment_type == "FP":
                exception_file_path = output_dir_path / f"ERROR_{experiment_type}_{experimental_group}_{subject_id}.txt"
            elif experiment_type == "Opto":
                exception_file_path = (
                    output_dir_path
                    / f"ERROR_{experiment_type}_{experimental_group}_{optogenetic_treatment}_{subject_id}.txt"
                )
            futures.append(
                executor.submit(
                    safe_session_to_nwb,
                    session_to_nwb_kwargs=session_to_nwb_kwargs,
                    exception_file_path=exception_file_path,
                )
            )
        for _ in tqdm(as_completed(futures), total=len(futures)):
            pass


def get_no_port_entry_duration_sessions(
    *,
    port_entry_file_path: str,
    session_to_nwb_args_per_session: list[dict],
    overwrite: bool = True,
):
    """Get the sessions that do not have port entry durations.

    Parameters
    ----------
    port_entry_file_path : str
        The path to the yaml file where the sessions without port entry durations will be saved.
    session_to_nwb_args_per_session : list[dict]
        A list of dictionaries containing the arguments for session_to_nwb for each session.
    overwrite : bool, optional
        Whether to overwrite the port entry file, by default True

    Returns
    -------
    set
        A set of session keys for sessions that do not have port entry durations.
    """
    if not overwrite and port_entry_file_path.exists():
        with open(port_entry_file_path, mode="r") as f:
            no_port_entry_duration_sessions = yaml.safe_load(f)
        return no_port_entry_duration_sessions

    no_port_entry_duration_sessions = set()
    for session_to_nwb_kwargs in tqdm(session_to_nwb_args_per_session, desc="Reading port entry durations"):
        behavior_file_path = session_to_nwb_kwargs["behavior_file_path"]
        session_key = get_session_key_from_kwargs(session_to_nwb_kwargs)

        if behavior_file_path is None:  # sessions converted from their TTLs alone have no port entry durations
            continue
        if behavior_file_path.suffix == ".csv":
            csv_name_to_dict_name = {
                "DurationOfPE": "duration_of_port_entry",
            }
            session_dtypes = {
                "Start Date": str,
                "End Date": str,
                "Start Time": str,
                "End Time": str,
                "MSN": str,
                "Experiment": str,
                "Subject": str,
                "Box": str,
            }
            session_df = pd.read_csv(behavior_file_path, dtype=session_dtypes)
            session_dict = {}
            for csv_name, dict_name in csv_name_to_dict_name.items():
                session_dict[dict_name] = np.trim_zeros(session_df[csv_name].dropna().values, trim="b")
        else:
            session_conditions = session_to_nwb_kwargs["session_conditions"]
            start_variable = session_to_nwb_kwargs["start_variable"]
            medpc_name_to_info_dict = {"E": {"name": "duration_of_port_entry", "is_array": True}}
            try:
                session_dict = read_medpc_file(
                    file_path=behavior_file_path,
                    medpc_name_to_info_dict=medpc_name_to_info_dict,
                    session_conditions=session_conditions,
                    start_variable=start_variable,
                )
            except ValueError:
                medpc_name_to_info_dict = {"U": {"name": "duration_of_port_entry", "is_array": True}}
                session_dict = read_medpc_file(
                    file_path=behavior_file_path,
                    medpc_name_to_info_dict=medpc_name_to_info_dict,
                    session_conditions=session_conditions,
                    start_variable=start_variable,
                )
        if len(session_dict["duration_of_port_entry"]) == 0:
            no_port_entry_duration_sessions.add(session_key)

    with open(port_entry_file_path, mode="w") as f:
        yaml.dump(no_port_entry_duration_sessions, f)
    return no_port_entry_duration_sessions


def reassign_misfiled_runs(session_to_nwb_args_per_session: list[dict]) -> list[dict]:
    """Assign each run in MISFILED_RUN_TO_SUBJECT_ID to the mouse it belongs to.

    The run keeps its behavior file and session conditions, and takes the subject ID, experiment type, experimental
    group, and optogenetic treatment of that mouse's other sessions.

    Parameters
    ----------
    session_to_nwb_args_per_session : list[dict]
        The arguments for session_to_nwb for each session.

    Returns
    -------
    list[dict]
        The arguments for session_to_nwb for each session, with the misfiled runs reassigned.
    """
    subject_id_to_session_to_nwb_args = {}
    for session_to_nwb_args in session_to_nwb_args_per_session:
        subject_id_to_session_to_nwb_args.setdefault(session_to_nwb_args["subject_id"], session_to_nwb_args)
    reassigned_session_to_nwb_args_per_session = []
    for session_to_nwb_args in session_to_nwb_args_per_session:
        run = (
            session_to_nwb_args["subject_id"],
            session_to_nwb_args["session_conditions"]["Start Date"],
            session_to_nwb_args["session_conditions"]["Start Time"],
        )
        if run in MISFILED_RUN_TO_SUBJECT_ID:
            session_to_nwb_args = dict(
                subject_id_to_session_to_nwb_args[MISFILED_RUN_TO_SUBJECT_ID[run]],
                behavior_file_path=session_to_nwb_args["behavior_file_path"],
                session_conditions=session_to_nwb_args["session_conditions"],
            )
        reassigned_session_to_nwb_args_per_session.append(session_to_nwb_args)
    return reassigned_session_to_nwb_args_per_session


def add_unlisted_runs(
    *, session_to_nwb_args_per_session: list[dict], data_dir_path: Path, unlisted_run_to_subject_id: dict
) -> list[dict]:
    """Add a session for each run in unlisted_run_to_subject_id.

    Each run takes the subject ID, experiment type, experimental group, and optogenetic treatment of a behavior-only
    session of the mouse it belongs to.

    Parameters
    ----------
    session_to_nwb_args_per_session : list[dict]
        The arguments for session_to_nwb for each session.
    data_dir_path : Path
        The path to the directory containing the raw data.
    unlisted_run_to_subject_id : dict
        Maps (file relative to data_dir_path, start date, start time, box) of each run to the subject ID of the run.

    Returns
    -------
    list[dict]
        The arguments for session_to_nwb for each session, followed by the added runs.
    """
    subject_id_to_session_to_nwb_args = {}
    for session_to_nwb_args in session_to_nwb_args_per_session:
        if "fiber_photometry_folder_path" not in session_to_nwb_args:
            subject_id_to_session_to_nwb_args.setdefault(session_to_nwb_args["subject_id"], session_to_nwb_args)
    added_session_to_nwb_args_per_session = [
        dict(
            subject_id_to_session_to_nwb_args[subject_id],
            behavior_file_path=data_dir_path / file_path,
            session_conditions={"Start Date": start_date, "Start Time": start_time, "Box": box_number},
        )
        for (file_path, start_date, start_time, box_number), subject_id in unlisted_run_to_subject_id.items()
    ]
    return session_to_nwb_args_per_session + added_session_to_nwb_args_per_session


def get_session_key_from_kwargs(session_to_nwb_kwargs: dict):
    """Get a string session key from the session_to_nwb_kwargs.

    Specifically, the session key is created from the behavior_file_path and session_conditions.
    For example, session_key = 'behavior_file_path=..._Start Date=..._Start Time=...'

    Parameters
    ----------
    session_to_nwb_kwargs : dict
        The arguments for session_to_nwb.

    Returns
    -------
    str
        The session key.
    """
    behavior_file_path = session_to_nwb_kwargs["behavior_file_path"]
    session_conditions = session_to_nwb_kwargs["session_conditions"]
    session_key = f"behavior_file_path={behavior_file_path}"
    for key, value in session_conditions.items():
        session_key += f"_{key}={value}"
    return session_key


def get_subject_session_start(session_to_nwb_kwargs: dict) -> tuple[str, str, str]:
    """Get the subject ID, start date, and start time of a session.

    For CSV behavior files, the start date and time are read from the CSV itself.

    Parameters
    ----------
    session_to_nwb_kwargs : dict
        The arguments for session_to_nwb.

    Returns
    -------
    tuple[str, str, str]
        The subject ID, start date (mm/dd/yy), and start time (HH:MM:SS) of the session.
    """
    behavior_file_path = session_to_nwb_kwargs["behavior_file_path"]
    if behavior_file_path.suffix in (".csv", ".CSV"):
        behavior_metadata = Seiler2024CSVBehaviorInterface(file_path=str(behavior_file_path)).get_metadata()["Behavior"]
        start_date = behavior_metadata["start_date"]
        start_time = behavior_metadata["start_time"]
    else:
        start_date = session_to_nwb_kwargs["session_conditions"]["Start Date"]
        start_time = session_to_nwb_kwargs["session_conditions"]["Start Time"]
    return session_to_nwb_kwargs["subject_id"], start_date, start_time


def safe_session_to_nwb(*, session_to_nwb_kwargs: dict, exception_file_path: Union[Path, str]):
    """Convert a session to NWB while handling any errors by recording error messages to the exception_file_path.

    Parameters
    ----------
    session_to_nwb_kwargs : dict
        The arguments for session_to_nwb.
    exception_file_path : Path
        The path to the file where the exception messages will be saved.
    """
    exception_file_path = Path(exception_file_path)
    try:
        session_to_nwb(**session_to_nwb_kwargs)
    except Exception as e:
        with open(exception_file_path, mode="w") as f:
            f.write(f"session_to_nwb_kwargs: \n {pformat(session_to_nwb_kwargs)}\n\n")
            f.write(traceback.format_exc())


def get_photometry_folder_to_stage(photometry_path: Path) -> dict[str, str]:
    """Get the training stage of each fiber photometry recording from the folder it is filed in.

    Each experimental group folder holds an Early and a Late folder (spelled variously, ex. 'Late RI60' or 'late').
    A Late folder can hold a subfolder per mouse with both its early and late recordings. A recording in an Early
    folder is early, any other recording is late, except those in LATE_SUBFOLDER_PHOTOMETRY_FOLDER_TO_STAGE.

    Parameters
    ----------
    photometry_path : Path
        The path to the 'Photometry' folder of the FP Experiments.

    Returns
    -------
    dict[str, str]
        A dictionary mapping each fiber photometry folder name to 'early', 'late', or 'neither'.
    """
    folder_name_to_stages = {}
    for experimental_group_path in photometry_path.iterdir():
        if not experimental_group_path.is_dir():
            continue
        for experimental_subgroup in experimental_group_path.iterdir():
            if not experimental_subgroup.is_dir():
                continue
            stage = experimental_subgroup.name.lower().split(" ")[0]
            assert stage in ("early", "late"), f"Unexpected photometry subgroup folder: {experimental_subgroup}"
            for path in experimental_subgroup.iterdir():
                if path.name.startswith("Photo"):
                    folder_name_to_stages.setdefault(path.name, set()).add(stage)
                elif path.is_dir():
                    for subfolder_path in path.iterdir():
                        if subfolder_path.name.startswith("Photo"):
                            folder_name_to_stages.setdefault(subfolder_path.name, set()).add(stage)
    return {
        folder_name: LATE_SUBFOLDER_PHOTOMETRY_FOLDER_TO_STAGE.get(
            folder_name, "early" if "early" in stages else "late"
        )
        for folder_name, stages in folder_name_to_stages.items()
    }


def fp_to_nwb(
    *, data_dir_path: Path, output_dir_path: Path, start_variable: str, stub_test: bool = False, verbose: bool = True
):
    """Convert the Fiber Photometry portion of the dataset to NWB.

    Parameters
    ----------
    data_dir_path : Path
        The path to the directory containing the raw data.
    output_dir_path : Path
        The path to the directory where the NWB files will be saved.
    start_variable : str
        The variable to use as the start variable for the session.
    stub_test : bool, optional
        Whether to run a stub test, by default False
    verbose : bool, optional
        Whether to print verbose output, by default True

    Returns
    -------
    list[dict]
        A list of dictionaries containing the arguments for session_to_nwb for each session.
    """
    # Setup
    experiment_type = "FP"
    experimental_groups = ["DPR", "PR", "PS", "RR20"]
    experimental_group_to_long_name = {
        "DPR": "Delayed Punishment Resistant",
        "PR": "Punishment Resistant",
        "PS": "Punishment Sensitive",
        "RR20": "RR20",
    }
    behavior_path = data_dir_path / f"{experiment_type} Experiments" / "Behavior"
    photometry_path = data_dir_path / f"{experiment_type} Experiments" / "Photometry"
    fi1r_only_sessions = {
        "Photo_333_393-200713-121027",
        "Photo_346_394-200707-141513",
        "Photo_64_205-181017-094913",
        "Photo_81_236-190117-102128",
        "Photo_87_239-190228-111317",
        "Photo_81_236-190207-101451",
        "Photo_87_239-190321-110120",
        "Photo_88_239-190311-112034",
        "Photo_333_393-200729-115506",
        "Photo_346_394-200722-132345",
        "Photo_349_393-200717-123319",
        "Photo_111_285-190605-142759",
        "Photo_141_308-190809-143410",
        "Photo_80_236-190121-093425",
        "Photo_61_207-181017-105639",
        "Photo_63_207-181015-093910",
        "Photo_63_207-181030-103332",
        "Photo_80_236-190121-093425",
        "Photo_89_247-190328-125515",
        "Photo_028_392-200724-130323",
        "Photo_048_392-200728-121222",
        "Photo_112_283-190620-093542",
        "Photo_113_283-190605-115438",
        "Photo_114_273-190607-140822",
        "Photo_115_273-190611-115654",
        "Photo_139_298-190809-132427",
        "Photo_75_214-181029-124815",
        "Photo_92_246-190227-143210",
        "Photo_92_246-190227-150307",
        "Photo_93_246-190222-130128",
        "Photo_75_214-181029-124815",
        "Photo_78_214-181031-131820",
        "Photo_90_247-190328-103249",
        "Photo_92_246-190228-132737",
        "Photo_92_246-190319-114357",
        "Photo_93_246-190222-130128",
        "Photo_94_246-190328-113641",
        "Photo_140_306-190903-102551",
        "Photo_271_396-200722-121638",
        "Photo_347_393-200723-113530",
        "Photo_348_393-200730-113125",
        "Photo_139_298-190912-095034",
        "Photo_88_239-190219-140027",
        "Photo_89_247-190308-095258",
        "Photo_140_306-190809-121107",
        "Photo_271_396-200707-125117",
        "Photo_96_259-190417-160333",
        "Photo_99_257-190416-125551",
        "Photo_97_257-190417-134643",
        "Photo_97_257-190506-120133",
        "Photo_98_257-190424-114024",
        "Photo_98_257-190510-095056",
        "Photo_99_257-190506-130951",
        "Photo_100_258-190423-122632",
        "Photo_100_258-190509-133212",
        "Photo_101_260-190425-120029",
    }
    partial_subject_ids_to_subject_id = {
        "300": "300.405",
        "418": "418.404",
        "299": "299.405",
        "276": "276.405",
        "262.259.478": "262.478",
    }
    raw_file_to_info = get_raw_info(behavior_path)
    photometry_folder_to_stage = get_photometry_folder_to_stage(photometry_path)

    # Iterate through file system to get necessary information for converting each session
    session_to_nwb_args_per_session: list[dict] = []  # Each dict contains the args for session_to_nwb for a session
    unique_session_keys = set()  # Each entry is a unique string key for a session

    # Iterate through all photometry files
    for experimental_group, long_name in experimental_group_to_long_name.items():
        experimental_group_path = photometry_path / long_name
        experimental_subgroups = [subgroup for subgroup in experimental_group_path.iterdir() if subgroup.is_dir()]
        for experimental_subgroup in experimental_subgroups:  # Early or Late but with typos ex. 'late' vs 'Late'
            fiber_photometry_folder_paths = []
            for fiber_photometry_folder_path in experimental_subgroup.iterdir():
                if fiber_photometry_folder_path.name.startswith("Photo"):
                    fiber_photometry_folder_paths.append(fiber_photometry_folder_path)
                elif fiber_photometry_folder_path.is_dir():
                    for fiber_photometry_folder_path_sub in fiber_photometry_folder_path.iterdir():
                        if fiber_photometry_folder_path_sub.name.startswith("Photo"):
                            fiber_photometry_folder_paths.append(fiber_photometry_folder_path_sub)
            for fiber_photometry_folder_path in fiber_photometry_folder_paths:
                photometry_subject_id = (
                    fiber_photometry_folder_path.name.split("-")[0].split("Photo_")[1].replace("_", ".")
                )
                photometry_start_date = fiber_photometry_folder_path.name.split("-")[1]
                photometry_start_date = datetime.strptime(photometry_start_date, "%y%m%d").strftime("%m/%d/%y")
                if fiber_photometry_folder_path.name in TTL_ONLY_PHOTOMETRY_FOLDER_TO_RUN:
                    start_date, start_time, msn = TTL_ONLY_PHOTOMETRY_FOLDER_TO_RUN[fiber_photometry_folder_path.name]
                    session_to_nwb_args = dict(
                        data_dir_path=data_dir_path,
                        output_dir_path=output_dir_path,
                        behavior_file_path=None,
                        ttl_msn=msn,
                        fiber_photometry_folder_path=fiber_photometry_folder_path,
                        photometry_stage=photometry_folder_to_stage[fiber_photometry_folder_path.name],
                        subject_id=photometry_subject_id,
                        session_conditions={"Start Date": start_date, "Start Time": start_time},
                        start_variable=start_variable,
                        experiment_type=experiment_type,
                        experimental_group=experimental_group,
                        stub_test=stub_test,
                        verbose=verbose,
                    )
                    if fiber_photometry_folder_path.name in fi1r_only_sessions:
                        session_to_nwb_args["has_demodulated_commanded_voltages"] = False
                    session_key = get_session_key_from_kwargs(session_to_nwb_args)
                    if session_key not in unique_session_keys:
                        session_to_nwb_args_per_session.append(session_to_nwb_args)
                        unique_session_keys.add(session_key)
                    continue  # not paired with a MedPC run, so the runs of that day are converted as behavior only

                subject_dir = behavior_path / experimental_group / photometry_subject_id
                header_variables = get_fp_header_variables(
                    subject_dir, photometry_subject_id, raw_file_to_info, start_variable
                )
                start_dates, start_times, msns, file_paths, subjects, box_numbers = header_variables
                matching_start_dates = []
                matching_start_times = []
                matching_msns = []
                matching_file_paths = []
                matching_subjects = []
                matching_box_numbers = []
                for start_date, start_time, msn, file, subject, box_number in zip(
                    start_dates, start_times, msns, file_paths, subjects, box_numbers
                ):
                    if (
                        photometry_subject_id == "271.396"
                        and photometry_start_date == "07/07/20"
                        and msn
                        == "FOOD_RI 60 RIGHT TTL"  # This session was accidentally run on the wrong MSN and should be skipped
                        or photometry_subject_id == "88.239"
                        and photometry_start_date == "02/19/19"
                        and msn
                        == "FOOD_RI 60 LEFT TTL"  # This session was accidentally run on the wrong MSN and should be skipped
                    ):
                        continue
                    if start_date == photometry_start_date:
                        matching_start_dates.append(start_date)
                        matching_start_times.append(start_time)
                        matching_msns.append(msn)
                        matching_file_paths.append(file)
                        matching_subjects.append(subject)
                        matching_box_numbers.append(box_number)
                if (
                    (
                        photometry_subject_id == "334.394" and photometry_start_date == "07/21/20"
                    )  # Skipping this session bc photometry data is corrupted
                    or (
                        photometry_subject_id == "64.205"
                        and photometry_start_date == "10/17/18"
                        and experimental_subgroup.name == "Late"
                    )  # This session is a duplicate of Delayed Punishment Resistant/Early/Photo_64_205-181017-094913
                    or (
                        photometry_subject_id == "81.236"
                        and photometry_start_date == "01/17/19"
                        and experimental_subgroup.name == "Late"
                    )  # This session is a duplicate of Delayed Punishment Resistant/Early/Photo_81_236-190117-102128
                    or (
                        photometry_subject_id == "87.239"
                        and photometry_start_date == "02/28/19"
                        and experimental_subgroup.name == "Late"
                    )  # This session is a duplicate of Delayed Punishment Resistant/Early/Photo_87_239-190228-111317
                    or (
                        photometry_subject_id == "88.239"
                        and photometry_start_date == "02/19/19"
                        and experimental_subgroup.name == "Late"
                    )  # This session is a duplicate of Delayed Punishment Resistant/Early/Photo_88_239-190219-140027
                    or (
                        photometry_subject_id == "80.236"
                        and photometry_start_date == "01/21/19"
                        and experimental_subgroup.name == "Late RI60"
                    )  # This session is a duplicate of Delayed Punishment Resistant/Early RI 60/Photo_80_236-190121-093425
                    or (
                        photometry_subject_id == "75.214"
                        and photometry_start_date == "10/29/18"
                        and experimental_subgroup.name == "Late RI60"
                    )  # This session is a duplicate of Punishment Sensitive/Early RI60/Photo_75_214-181029-124815
                    or (
                        photometry_subject_id == "93.246"
                        and photometry_start_date == "02/22/19"
                        and experimental_subgroup.name == "Late RI60"
                    )  # This session is a duplicate of Punishment Sensitive/Early RI60/Photo_93_246-190222-130128
                    or (
                        photometry_subject_id == "78.214"
                        and photometry_start_date == "10/31/18"
                        and experimental_subgroup.name == "Late RI60"
                    )  # This session is a duplicate of Punishment Sensitive/Early RI60/Photo_78_214-181031-131820
                    or (
                        photometry_subject_id == "96.259"
                        and photometry_start_date == "05/06/19"
                        and experimental_subgroup.name == "late"
                    )  # This session is missing RNnR TTLs
                ):
                    continue
                assert (
                    len(matching_start_dates) == 1
                ), f"Expected 1 matching session for {experimental_group}/{photometry_subject_id} on {photometry_start_date}, but found {len(matching_start_dates)}"
                start_date, start_time, msn, file, subject, box_number = (
                    matching_start_dates[0],
                    matching_start_times[0],
                    matching_msns[0],
                    matching_file_paths[0],
                    matching_subjects[0],
                    matching_box_numbers[0],
                )
                session_conditions = {
                    "Start Date": start_date,
                    "Start Time": start_time,
                }
                if subject is not None:
                    session_conditions["Subject"] = subject
                if box_number is not None:
                    session_conditions["Box"] = box_number
                if photometry_subject_id in partial_subject_ids_to_subject_id:
                    photometry_subject_id = partial_subject_ids_to_subject_id[photometry_subject_id]
                session_to_nwb_args = dict(
                    data_dir_path=data_dir_path,
                    output_dir_path=output_dir_path,
                    behavior_file_path=file,
                    fiber_photometry_folder_path=fiber_photometry_folder_path,
                    photometry_stage=photometry_folder_to_stage[fiber_photometry_folder_path.name],
                    subject_id=photometry_subject_id,
                    session_conditions=session_conditions,
                    start_variable=start_variable,
                    experiment_type=experiment_type,
                    experimental_group=experimental_group,
                    stub_test=stub_test,
                    verbose=verbose,
                )
                if fiber_photometry_folder_path.name in fi1r_only_sessions:
                    session_to_nwb_args["has_demodulated_commanded_voltages"] = False
                if fiber_photometry_folder_path.name == "Photo_139_298-190912-095034":
                    session_to_nwb_args["fiber_photometry_t2"] = 2267.0
                    session_to_nwb_args["second_fiber_photometry_folder_path"] = (
                        fiber_photometry_folder_path.parent / "Photo_139_298-190912-103544"
                    )
                if fiber_photometry_folder_path.name == "Photo_139_298-190912-103544":
                    continue  # This is the second_fiber_photometry_folder_path of Photo_139_298-190912-095034
                if fiber_photometry_folder_path.name == "Photo_332_393-200728-122403":
                    session_to_nwb_args["second_fiber_photometry_folder_path"] = (
                        fiber_photometry_folder_path.parent / "Photo_332_393-200728-123314"
                    )
                if fiber_photometry_folder_path.name == "Photo_332_393-200728-123314":
                    continue  # This is the second_fiber_photometry_folder_path of Photo_332_393-200728-122403
                if fiber_photometry_folder_path.name == "Photo_92_246-190227-143210":
                    session_to_nwb_args["second_fiber_photometry_folder_path"] = (
                        fiber_photometry_folder_path.parent / "Photo_92_246-190227-150307"
                    )
                if fiber_photometry_folder_path.name == "Photo_92_246-190227-150307":
                    continue  # This is the second_fiber_photometry_folder_path of Photo_92_246-190227-143210
                if photometry_subject_id == "140.306" and photometry_start_date == "08/09/19":
                    session_to_nwb_args["flip_ttls_lr"] = True

                session_key = get_session_key_from_kwargs(session_to_nwb_args)
                if session_key in unique_session_keys:
                    continue
                session_to_nwb_args_per_session.append(session_to_nwb_args)
                unique_session_keys.add(session_key)

    # Iterate through all behavior files
    for experimental_group in experimental_groups:
        experimental_group_path = behavior_path / experimental_group
        subject_dirs = [subject_dir for subject_dir in experimental_group_path.iterdir() if subject_dir.is_dir()]
        for subject_dir in subject_dirs:
            subject_id = subject_dir.name
            header_variables = get_fp_header_variables(subject_dir, subject_id, raw_file_to_info, start_variable)
            start_dates, start_times, msns, file_paths, subjects, box_numbers = header_variables
            for start_date, start_time, msn, file, subject, box_number in zip(
                start_dates, start_times, msns, file_paths, subjects, box_numbers
            ):
                if session_should_be_skipped(
                    start_date=start_date,
                    start_time=start_time,
                    subject_id=subject_id,
                    msn=msn,
                ):
                    continue
                session_conditions = {
                    "Start Date": start_date,
                    "Start Time": start_time,
                }
                if subject is not None:
                    session_conditions["Subject"] = subject
                if box_number is not None:
                    session_conditions["Box"] = box_number
                if subject_id in partial_subject_ids_to_subject_id:
                    subject_id = partial_subject_ids_to_subject_id[subject_id]
                session_to_nwb_args = dict(
                    data_dir_path=data_dir_path,
                    output_dir_path=output_dir_path,
                    behavior_file_path=file,
                    subject_id=subject_id,
                    session_conditions=session_conditions,
                    start_variable=start_variable,
                    experiment_type=experiment_type,
                    experimental_group=experimental_group,
                    stub_test=stub_test,
                    verbose=verbose,
                )
                session_key = get_session_key_from_kwargs(session_to_nwb_args)
                if session_key in unique_session_keys:
                    continue
                unique_session_keys.add(session_key)
                session_to_nwb_args_per_session.append(session_to_nwb_args)
    return session_to_nwb_args_per_session


def opto_to_nwb(
    *, data_dir_path: Path, output_dir_path: Path, start_variable: str, stub_test: bool = False, verbose: bool = True
):
    """Convert the Optogenetic portion of the dataset to NWB.

    Parameters
    ----------
    data_dir_path : Path
        The path to the directory containing the raw data.
    output_dir_path : Path
        The path to the directory where the NWB files will be saved.
    start_variable : str
        The variable to use as the start variable for the session.
    stub_test : bool, optional
        Whether to run a stub test, by default False
    verbose : bool, optional
        Whether to print verbose output, by default True

    Returns
    -------
    list[dict]
        A list of dictionaries containing the arguments for session_to_nwb for each session.
    """
    partial_subject_ids_to_subject_id = {
        "268": "268.476",
        "266": "266.477",
        "244": "244.465",
        "343": "343.483",
        "419": "419.404",
        "245": "245.464",
        "342": "342.483",
        "202": "202.465",
        "313": "313.403",
        "418": "418.404",
        "340": "340.483",
        "259": "259.478",
        "264": "264.478",
        "421": "421.404",
        "417": "417.404",
        "233": "233.469",
        "261": "261.478",
        "265": "265.476",
        "311": "311.403",
        "206": "206.468",
        "243": "243.468",
        "263": "263.477",
        "338": "338.398",
        "414": "414.405",
        "300": "300.405",
        "299": "299.405",
        "276": "276.405",
        "262.259.478": "262.478",
    }
    experiment_type = "Opto"
    experimental_group_to_optogenetic_treatments = {
        "DLS-Excitatory": ["ChR2", "EYFP", "ChR2Scrambled"],
        "DMS-Excitatory": ["ChR2", "EYFP", "ChR2Scrambled"],
        "DMS-Inhibitory": ["NpHR", "EYFP", "NpHRScrambled"],
    }
    experimental_groups = list(experimental_group_to_optogenetic_treatments.keys())
    optogenetic_treatment_to_folder_name = {
        "ChR2": "ChR2",
        "EYFP": "EYFP",
        "ChR2Scrambled": "Scrambled",
        "NpHR": ["Halo", "NpHr"],
        "NpHRScrambled": "Scrambled",
    }
    experimental_group_to_subgroups = {
        "DLS-Excitatory": [""],
        "DMS-Excitatory": [""],
        "DMS-Inhibitory": ["Group 1", "Group 2"],
    }
    opto_path = data_dir_path / f"{experiment_type} Experiments"
    session_to_nwb_args_per_session: list[dict] = []  # Each dict contains the args for session_to_nwb for a session
    unique_session_keys = set()  # Each entry is a unique string key for a session

    for experimental_group in experimental_groups:
        experimental_group_path = opto_path / experimental_group.replace("-", " ")
        for i, subgroup in enumerate(experimental_group_to_subgroups[experimental_group]):
            subgroup_path = experimental_group_path / subgroup if subgroup else experimental_group_path
            optogenetic_treatments = experimental_group_to_optogenetic_treatments[experimental_group]
            for optogenetic_treatment in optogenetic_treatments:
                if optogenetic_treatment == "NpHR":
                    optogenetic_treatment_folder_name = optogenetic_treatment_to_folder_name[optogenetic_treatment][i]
                else:
                    optogenetic_treatment_folder_name = optogenetic_treatment_to_folder_name[optogenetic_treatment]
                optogenetic_treatment_path = subgroup_path / optogenetic_treatment_folder_name
                subject_paths = [
                    path
                    for path in optogenetic_treatment_path.iterdir()
                    if not (
                        path.name.startswith(".")
                        or path.name.endswith(".csv")
                        or path.name.endswith(".CSV")  # session-aggregated CSV files are skipped
                    )
                ]
                for subject_path in subject_paths:
                    if subject_path.relative_to(opto_path).as_posix() == "DLS Excitatory/ChR2/290.407":
                        continue  # CSV exports of 290.407's DMS Excitatory runs that are in the DLS files by date
                    subject_id = get_opto_subject_id(subject_path)
                    header_variables = get_opto_header_variables(subject_path=subject_path, subject_id=subject_id)
                    start_dates, start_times, msns, file_paths, subjects, box_numbers = header_variables
                    for start_date, start_time, msn, file, subject, box_number in zip(
                        start_dates, start_times, msns, file_paths, subjects, box_numbers
                    ):
                        if session_should_be_skipped(
                            start_date=start_date,
                            start_time=start_time,
                            subject_id=subject_id,
                            msn=msn,
                        ):
                            continue
                        session_conditions = {
                            "Start Date": start_date,
                            "Start Time": start_time,
                        }
                        if subject is not None:
                            session_conditions["Subject"] = subject
                        if box_number is not None:
                            session_conditions["Box"] = box_number
                        session_to_nwb_args = dict(
                            data_dir_path=data_dir_path,
                            output_dir_path=output_dir_path,
                            behavior_file_path=file,
                            subject_id=subject_id,
                            session_conditions=session_conditions,
                            start_variable=start_variable,
                            experiment_type=experiment_type,
                            experimental_group=experimental_group,
                            optogenetic_treatment=optogenetic_treatment,
                            stub_test=stub_test,
                            verbose=verbose,
                        )
                        session_key = get_session_key_from_kwargs(session_to_nwb_args)
                        if session_key in unique_session_keys:
                            continue
                        unique_session_keys.add(session_key)
                        session_to_nwb_args_per_session.append(session_to_nwb_args)
    subject_session_starts = {
        get_subject_session_start(session_to_nwb_args) for session_to_nwb_args in session_to_nwb_args_per_session
    }

    # DLS Excitatory raw files by date
    # 290.407 and 291.407 ran their first two days (09/23/20 and 09/24/20) on the DLS rig, but the demographics sheet
    # and all of their later sessions put them in DMS Excitatory
    dms_excitatory_subject_id_to_optogenetic_treatment = {"290.407": "ChR2Scrambled", "291.407": "EYFP"}
    raw_files_by_date_path = data_dir_path / "Opto Experiments" / "DLS Excitatory"
    start_dates, start_times, msns, file_paths, subjects, box_numbers = [], [], [], [], [], []
    for file in raw_files_by_date_path.iterdir():
        if (
            file.name.startswith(".") or file.is_dir() or file.suffix == ".csv"
        ):  # These .csv files are skipped bc they don't have subject info
            continue
        info = get_medpc_variables(file_path=file, variable_names=["Subject", "Start Date", "Start Time", "MSN", "Box"])
        for i in range(len(info["Subject"])):
            start_dates.append(info["Start Date"][i])
            start_times.append(info["Start Time"][i])
            msns.append(info["MSN"][i])
            file_paths.append(file)
            subjects.append(info["Subject"][i])
            box_numbers.append(info["Box"][i])
    for start_date, start_time, msn, file, subject, box_number in zip(
        start_dates, start_times, msns, file_paths, subjects, box_numbers
    ):
        if session_should_be_skipped(
            start_date=start_date,
            start_time=start_time,
            subject_id=subject,
            msn=msn,
        ):
            continue
        session_conditions = {
            "Start Date": start_date,
            "Start Time": start_time,
            "Subject": subject,
            "Box": box_number,
        }
        if subject in partial_subject_ids_to_subject_id:
            subject = partial_subject_ids_to_subject_id[subject]
        if (subject, start_date, start_time) in subject_session_starts:
            continue  # already converted from the subject's own folder, which also gives the treatment
        if subject in dms_excitatory_subject_id_to_optogenetic_treatment:
            experimental_group = "DMS-Excitatory"
            optogenetic_treatment = dms_excitatory_subject_id_to_optogenetic_treatment[subject]
        else:
            experimental_group = "DLS-Excitatory"
            optogenetic_treatment = "Unknown"
        session_to_nwb_args = dict(
            data_dir_path=data_dir_path,
            output_dir_path=output_dir_path,
            behavior_file_path=file,
            subject_id=subject,
            session_conditions=session_conditions,
            start_variable=start_variable,
            experiment_type=experiment_type,
            experimental_group=experimental_group,
            optogenetic_treatment=optogenetic_treatment,
            stub_test=stub_test,
            verbose=verbose,
        )
        session_key = get_session_key_from_kwargs(session_to_nwb_args)
        if session_key in unique_session_keys:
            continue
        unique_session_keys.add(session_key)
        session_to_nwb_args_per_session.append(session_to_nwb_args)
    return session_to_nwb_args_per_session


def get_opto_subject_id(subject_path: Path):
    """Get the subject ID from the subject path for the optogenetic portion of the dataset.

    Parameters
    ----------
    subject_path : Path
        The path to the subject medpc file or directory.

    Returns
    -------
    str
        The subject ID. Ex. '139.298'
    """
    partial_subject_ids_to_subject_id = {
        "268": "268.476",
        "266": "266.477",
        "244": "244.465",
        "343": "343.483",
        "419": "419.404",
        "245": "245.464",
        "342": "342.483",
        "202": "202.465",
        "313": "313.403",
        "418": "418.404",
        "340": "340.483",
        "259": "259.478",
        "264": "264.478",
        "421": "421.404",
        "417": "417.404",
        "233": "233.469",
        "261": "261.478",
        "265": "265.476",
        "311": "311.403",
        "206": "206.468",
        "243": "243.468",
        "263": "263.477",
        "338": "338.398",
        "414": "414.405",
        "300": "300.405",
        "299": "299.405",
        "276": "276.405",
        "262.259.478": "262.478",
        "126": "126.286",
        "127": "127.280",
    }
    eartag_only_subject_ids = {
        "370",
        "371",
        "372",
        "479",
        "480",
        "481",
        "484",
    }

    # fmt: off
    if re.match(r"([0-9]){2,3}\.([0-9]){3}", subject_path.name):
        # ex. subject_path.name = '139.298'
        subject_id = subject_path.name
    elif "Subject" in subject_path.name:
        # ex. subject_path.name = '2021-10-25_10h44m_Subject 266.477'
        subject_id = subject_path.name.split(" ")[1]
    elif re.match(r"[1-2]([0-9]){3}-[0-1][0-9]-[0-3][0-9]_([0-9]){2,3}_([0-9]){3}", subject_path.name):
        # ex. subject_path.name = '2021-10-29_262_259 - Copy.478'
        subject_id = (
            f"{subject_path.name.split('_')[1]}.{subject_path.name.split('_')[2].split(' ')[0]}"
        )
    elif (
        re.match(r"[1-2]([0-9]){3}-[0-1][0-9]-[0-3][0-9]_([0-9]){2,3}\.([0-9]){3}", subject_path.name) or
        re.match(r"[1-2]([0-9]){3}[0-1][0-9][0-3][0-9]_([0-9]){2,3}\.([0-9]){3}", subject_path.name) or
        re.match(r"[1-2]([0-9]){3}-[0-1][0-9]-[0-3][0-9]_([0-9]){2,3}", subject_path.name)
    ):
        # ex. subject_path.name = 2021-10-25_266.477 or 20211025_244.465 or 2021-11-01_202
        subject_id = subject_path.name.split("_")[1]
    elif re.match(r"[1-2]([0-9]){3}-[0-1][0-9]-[0-3][0-9]__", subject_path.name):
        # ex. subject_path.name = 2021-10-29__340.483
        subject_id = subject_path.name.split("__")[1]

    elif re.match(r"[1-2]([0-9]){3}-[0-1][0-9]-[0-3][0-9]-", subject_path.name):
        subject_id = subject_path.name.split("-")[-1]
    elif (
        re.match(r"([0-9]){3}_([0-9]){4}", subject_path.name) or
        re.match(r"([0-9]){3}_([0-9]){2}_([0-9]){2}", subject_path.name)
    ):
        subject_id = subject_path.name.split("_")[0]
    elif subject_path.is_dir():
        subject_id = subject_path.name.replace("_", ".")
    elif subject_path.name == "2021-10-29_262_259.478":
        subject_id = "262.478"
    elif re.fullmatch(r"([0-9]){3}", subject_path.name):
        # ex. subject_path.name = '126'
        subject_id = subject_path.name
    else:
        raise ValueError(f"Subject ID not found in {subject_path}")
    # fmt: on
    if subject_id.endswith(".txt"):
        subject_id = subject_id[:-4]

    if subject_id in partial_subject_ids_to_subject_id:
        subject_id = partial_subject_ids_to_subject_id[subject_id]

    if subject_id in eartag_only_subject_ids:
        assert re.match(
            r"([0-9]){3}", subject_path.name
        ), f"Subject ID {subject_id} with path {subject_path} does not match the expected format."
    else:
        assert re.match(
            r"([0-9]){2,3}\.([0-9]){3}", subject_id
        ), f"Subject ID {subject_id} with path {subject_path} does not match the expected format."

    return subject_id


def get_opto_header_variables(*, subject_path: Path, subject_id: str):
    """Get the header variables for the Optogenetic portion of the dataset.

    Parameters
    ----------
    subject_path : Path
        The path to the subject directory.
    subject_id : str
        The subject ID of the subject_path.

    Returns
    -------
    tuple
        A tuple containing the start dates, start times, MSNs, file paths, subjects, and box numbers.
    """
    if subject_path.is_file():
        start_dates, start_times, msns, box_numbers = get_subject_medpc_header_variables(
            file_path=subject_path, subject_id=subject_id
        )
        file_paths = [subject_path] * len(start_dates)
        subjects = [None] * len(start_dates)
    elif subject_path.is_dir():
        start_dates, start_times, msns, file_paths, box_numbers = [], [], [], [], []
        medpc_files, csv_files = [], []
        for file in subject_path.iterdir():
            if file.name.startswith("."):
                continue
            if file.suffix == ".csv" or file.suffix == ".CSV":
                csv_files.append(file)
            elif not file.name.startswith("."):
                medpc_files.append(file)
        for file in medpc_files:
            file_start_dates, file_start_times, file_msns, file_box_numbers = get_subject_medpc_header_variables(
                file_path=file, subject_id=subject_id
            )
            start_dates.extend(file_start_dates)
            start_times.extend(file_start_times)
            msns.extend(file_msns)
            box_numbers.extend(file_box_numbers)
            file_paths.extend([file] * len(file_start_dates))
        for file in csv_files:
            start_date = file.stem.split("_")[1].replace("-", "/")
            start_time = "00:00:00"
            msn = "Unknown"
            start_dates.append(start_date)
            start_times.append(start_time)
            msns.append(msn)
            file_paths.append(file)
            box_numbers.append(None)
        subjects = [None] * len(start_dates)

    return start_dates, start_times, msns, file_paths, subjects, box_numbers


def subject_field_refers_to_subject(*, subject_field: str, subject_id: str) -> bool:
    """Return True if the Subject field of a MedPC run refers to the given subject.

    The Subject field is often abbreviated: it may hold the mouse number without leading zeros (ex. '28' for
    '028.392') or with a prefix (ex. 'DAT-127' for '127.280'), drop a trailing zero (ex. '121.28' for '121.280'), hold
    only the tag (ex. '391' for '249.391'), or be blank, which is taken to refer to the subject.

    Parameters
    ----------
    subject_field : str
        The value of the Subject field of the MedPC run.
    subject_id : str
        The subject ID. Ex. '139.298'

    Returns
    -------
    bool
        True if the Subject field refers to the subject, False otherwise.
    """
    if subject_field == "":
        return True
    mouse_number, *tag = subject_id.split(".")
    if int(re.search(r"[0-9]+", subject_field).group()) == int(mouse_number):
        return True
    return tag == [subject_field]


def get_subject_medpc_header_variables(*, file_path: Path, subject_id: str):
    """Get the header variables of the runs in a subject's own MedPC file, one run per start date and time.

    When several runs share a start date and time, the first one whose Subject field refers to the subject is
    kept, or the first one listed if none does.

    Parameters
    ----------
    file_path : Path
        The path to the subject's MedPC file.
    subject_id : str
        The subject ID. Ex. '139.298'

    Returns
    -------
    tuple
        A tuple containing the start dates, start times, MSNs, and box numbers.
    """
    variable_names = ["Start Date", "Start Time", "MSN", "Subject", "Box"]
    medpc_variables = get_medpc_variables(file_path=file_path, variable_names=variable_names)
    start_to_runs = {}
    for start_date, start_time, msn, subject_field, box_number in zip(
        *[medpc_variables[name] for name in variable_names], strict=True
    ):
        start_to_runs.setdefault((start_date, start_time), []).append((msn, subject_field, box_number))
    start_dates, start_times, msns, box_numbers = [], [], [], []
    for (start_date, start_time), runs in start_to_runs.items():
        subject_runs = [
            run for run in runs if subject_field_refers_to_subject(subject_field=run[1], subject_id=subject_id)
        ]
        msn, _, box_number = subject_runs[0] if subject_runs else runs[0]
        start_dates.append(start_date)
        start_times.append(start_time)
        msns.append(msn)
        box_numbers.append(box_number)
    return start_dates, start_times, msns, box_numbers


def session_should_be_skipped(*, start_date, start_time, subject_id, msn):
    """Return True if the session should be skipped, False otherwise.

    Sessions should be skipped if their msn is irrelevant to the dataset or
    if they have subject_ids that don't match the file structure.

    Parameters
    ----------
    start_date : str
        The start date of the session.
    start_time : str
        The start time of the session.
    subject_id : str
        The subject ID of the session.
    msn : str
        The MSN of the session.

    Returns
    -------
    bool
        True if the session should be skipped, False otherwise.
    """
    msns_to_skip = {
        "RR10_Right_AHJS",
        "Magazine Training 1 hr",
        "FOOD_Magazine Training 1 hr",
        "RI_60_Left_Probability_AH_050619",
        "RI_60_Right_Probability_AH_050619",
        "Extinction - 1 HR",
        "RR10_Left_AHJS",
        "Probe Test Habit Training CC",
        "FOOD_FR1 Hapit Training TTL",
        "RK_C_FR1_BOTH_1hr",
        "Footshock_Right_Stim",
        "Footshock_Left_Stim",
        "ICSS_Right",
        "RI_60_Right_Probability_AH_FINAL",
        "RI_60_Left_Probability_AH_FINAL",
        "PelletStimD_Right",
        "PelletStimD_Left",
        "PelletStimBoth",
    }
    if subject_id == "":
        return True
    if msn in msns_to_skip:
        return True
    if (
        (
            start_date == "06/16/20"
            and start_time == "11:59:32"
            and subject_id == "028.392"
            and msn == "FOOD_FR1 HT TTL (Both)"
        )  # This session is only 2 mins long and has no behavioral data (likely an error)
        or (
            start_date == "02/25/19" and start_time == "11:08:22" and subject_id == "87.239"
        )  # This session is <1min long and has no behavioral data (likely an error)
        or (
            start_date == "03/12/19" and start_time == "14:27:00" and subject_id == "88.239"
        )  # This session is 13min long and has no behavioral data (likely an error)
        or (
            start_date == "03/14/19" and start_time == "10:52:10" and subject_id == "88.239"
        )  # This session is <1min long and has no behavioral data (likely an error)
        or (
            start_date == "02/08/19" and start_time == "12:49:58" and subject_id == "80.236"
        )  # This session is <1min long and has no behavioral data (likely an error)
        or (
            start_date == "03/15/19" and start_time == "10:20:33" and subject_id == "89.247"
        )  # This session is <1min long and has no behavioral data (likely an error)
        or (
            start_date == "06/25/19" and start_time == "11:06:21" and subject_id == "111.285"
        )  # This session is <10min long and has no behavioral data (likely an error)
        or (
            start_date == "02/17/19" and start_time == "14:35:42" and subject_id == "90.247"
        )  # This session is <1min long and has no behavioral data (likely an error)
        or (
            start_date == "03/20/19" and start_time == "14:02:22" and subject_id == "92.246"
        )  # This session is <5min long and has no behavioral data (likely an error)
        or (
            start_date == "03/01/19" and start_time == "15:15:07" and subject_id == "92.246"
        )  # This session is <10min long and has no behavioral data (likely an error)
        or (
            start_date == "03/15/19" and start_time == "13:43:48" and subject_id == "93.246"
        )  # This session is <1min long and has no behavioral data (likely an error)
        or (
            start_date == "02/26/19" and start_time == "16:48:27" and subject_id == "93.246"
        )  # This session is <10min long and has no behavioral data (likely an error)
        or (
            start_date == "06/10/19" and start_time == "12:26:59" and subject_id == "110.271"
        )  # This session is <2min long and has no behavioral data (likely an error)
        or (
            start_date == "06/25/19" and start_time == "12:58:56" and subject_id == "112.283"
        )  # This session is <8min long and has no behavioral data (likely an error)
        or (start_date == "06/05/19" and start_time == "10:32:25" and subject_id == "112.283")
        or (
            start_date == "05/31/19" and start_time == "10:21:31" and subject_id == "112.283"
        )  # This session is <10min long and has no behavioral data (likely an error)
        or (
            start_date == "07/26/19" and start_time == "12:20:57" and subject_id == "113.283"
        )  # This session is <10min long and has no behavioral data (likely an error)
        or (
            start_date == "06/28/19" and start_time == "08:51:30" and subject_id == "115.273"
        )  # This session is <10min long and has no behavioral data (likely an error)
        or (
            start_date == "06/12/19" and start_time == "11:56:29" and subject_id == "115.273"
        )  # This session is <10min long and has no behavioral data (likely an error)
        or (
            start_date == "09/13/19" and start_time == "10:01:57" and subject_id == "139.298"
        )  # This session is <10min long and has no behavioral data (likely an error)
        or (
            start_date == "08/10/19" and start_time == "13:57:04" and subject_id == "139.298"
        )  # This session is <10min long and has no behavioral data (likely an error)
        or (
            start_date == "05/14/19" and start_time == "11:35:01" and subject_id == "98.257"
        )  # This session is <10min long and has no behavioral data (likely an error)
        or (
            start_date == "07/13/20" and start_time == "12:10:51" and subject_id == "239.388"
        )  # This session is <10min long and has no behavioral data (likely an error)
        or (
            start_date == "07/26/19" and start_time == "11:32:18" and subject_id == "117.279"
        )  # This session is <10min long and has no behavioral data (likely an error)
        or (
            start_date == "07/10/19" and start_time == "14:42:46" and subject_id == "117.279"
        )  # This session is <10min long and has no behavioral data (likely an error)
        or (
            start_date == "05/21/19" and start_time == "12:55:19" and subject_id == "479"
        )  # This session is <10min long and has no behavioral data (likely an error)
    ):
        return True
    return False


def get_csv_session_dates(subject_dir: Path):
    """Get the session dates from the CSV files in the subject directory.

    Parameters
    ----------
    subject_dir : Path
        The path to the subject directory.

    Returns
    -------
    list[str]
        A list of session dates in the format 'MM/DD/YY'.
    """
    csv_session_dates = []
    for file in subject_dir.iterdir():
        if file.suffix == ".csv" and not file.name.startswith(".") and not "dataForEachAnimal" in file.name:
            date = file.stem.split("_")[1].replace("-", "/")
            csv_session_dates.append(date)
    return csv_session_dates


def get_fp_header_variables(subject_dir, subject_id, raw_file_to_info, start_variable):
    """Get the header variables for the Fiber Photometry portion of the dataset.

    Parameters
    ----------
    subject_dir : Path
        The path to the subject directory.
    subject_id : str
        The subject ID.
    raw_file_to_info : dict
        A dictionary mapping raw files to their information.
    start_variable : str
        The variable to use as the start variable for the session.

    Returns
    -------
    tuple
        A tuple containing the start dates, start times, MSNs, file paths, subjects, and box numbers.
    """
    start_dates, start_times, msns, file_paths, subjects, box_numbers = [], [], [], [], [], []
    medpc_file_path = subject_dir / f"{subject_id}"
    if medpc_file_path.exists():
        start_dates, start_times, msns, box_numbers = get_subject_medpc_header_variables(
            file_path=medpc_file_path, subject_id=subject_id
        )
        file_paths = [medpc_file_path] * len(start_dates)
        subjects = [None] * len(start_dates)

    # Add the subject's runs from the Medpc files organized by date that are not in the subject's own Medpc file
    subject_starts = set(zip(start_dates, start_times))
    for file, info in raw_file_to_info.items():
        for subject, start_date, start_time, msn in zip(
            info["Subject"], info["Start Date"], info["Start Time"], info["MSN"]
        ):
            if MISTYPED_SUBJECT_FIELD_TO_SUBJECT_ID.get(subject, subject) != subject_id:
                continue
            if (start_date, start_time) in subject_starts:
                continue
            start_dates.append(start_date)
            start_times.append(start_time)
            msns.append(msn)
            file_paths.append(file)
            subjects.append(subject)
            box_numbers.append(None)

    # Some subjects have sessions in the Medpc files organized by date without identifying subject info
    # We can identify these sessions by matching them to the CSV files in the subject directory
    csv_session_dates = get_csv_session_dates(subject_dir)
    for csv_date in csv_session_dates:
        if csv_date in start_dates:
            continue
        csv_file_path = subject_dir / f"{subject_id}_{csv_date.replace('/', '-')}.csv"
        session_df = pd.read_csv(csv_file_path)
        port_entry_times = np.trim_zeros(session_df["portEntryTs"].dropna().values, trim="b")
        start_date, start_time, msn, file, subject, box_number = match_csv_session_to_medpc_session(
            raw_file_to_info=raw_file_to_info,
            csv_date=csv_date,
            port_entry_times=port_entry_times,
            start_variable=start_variable,
        )
        if start_date is None:  # If we can't find a matching session in the Medpc files, we'll use the CSV file
            start_date = csv_date
            start_time = "00:00:00"
            msn = "Unknown"
            file = csv_file_path
            subject = subject_id
            box_number = None

        start_dates.append(start_date)
        start_times.append(start_time)
        msns.append(msn)
        file_paths.append(file)
        subjects.append(subject)
        box_numbers.append(box_number)

    return start_dates, start_times, msns, file_paths, subjects, box_numbers


def match_csv_session_to_medpc_session(
    *, raw_file_to_info: dict[Path, dict], csv_date: str, port_entry_times: np.ndarray, start_variable: str
):
    """Match a CSV session to a Medpc session using the port entry times.

    Parameters
    ----------
    raw_file_to_info : dict[Path, dict]
        A dictionary mapping raw file paths to their info dict, which contains the MedPC variables: Subject, Start Date, Start Time, MSN, and Box.
    csv_date : str
        The date of the CSV session in the format 'MM/DD/YY'.
    port_entry_times : np.ndarray
        The port entry times from the CSV session.
    start_variable : str
        The variable to use as the start variable for the session.

    Returns
    -------
    tuple
        A tuple containing the start date, start time, MSN, file path, subject, and box number.
        If no match is found, returns None, None, None, None, None, None.
    """
    subject = None
    for file, info in raw_file_to_info.items():
        for start_date, start_time, msn, box_number in zip(
            info["Start Date"], info["Start Time"], info["MSN"], info["Box"]
        ):
            if start_date != csv_date:
                continue
            medpc_name_to_info_dict = {"G": {"name": "port_entry_times", "is_array": True}}
            session_conditions = {
                "Start Date": start_date,
                "Start Time": start_time,
                "Box": box_number,
            }
            session_dict = read_medpc_file(
                file_path=file,
                medpc_name_to_info_dict=medpc_name_to_info_dict,
                session_conditions=session_conditions,
                start_variable=start_variable,
            )
            if np.array_equal(port_entry_times, session_dict["port_entry_times"]):
                return start_date, start_time, msn, file, subject, box_number
    return None, None, None, None, None, None


def get_raw_info(behavior_path: Path):
    """Get the header info for the MEDPC_RawFilesbyDate.

    Parameters
    ----------
    behavior_path : Path
        The path to the behavior directory.

    Returns
    -------
    dict[Path, dict]
        A dictionary mapping raw file paths to their info dict, which contains the MedPC variables: Subject, Start Date, Start Time, MSN, and Box.
    """
    raw_files_by_date_path = behavior_path / "MEDPC_RawFilesbyDate"
    raw_files_by_date = [file for file in raw_files_by_date_path.iterdir() if not file.name.startswith(".")]
    raw_file_to_info = {}
    for file in raw_files_by_date:
        info = get_medpc_variables(file_path=file, variable_names=["Subject", "Start Date", "Start Time", "MSN", "Box"])
        raw_file_to_info[file] = info
    return raw_file_to_info


def western_dataset_to_nwb(*, data_dir_path: Path, output_dir_path: Path, verbose: bool = True):
    """Convert all Western Blot data to NWB.

    Parameters
    ----------
    data_dir_path : Path
        The path to the directory containing the raw data.
    output_dir_path : Path
        The path to the directory where the NWB files will be saved.
    verbose : bool, optional
        Whether to print verbose output, by default True
    """
    western_path = data_dir_path / "DATCre Western blot final images and analysis"
    raw_western_file_names = [
        "Female_DLS_Actin.tif",
        "Female_DLS_DAT.tif",
        "Female_DMS_Actin.tif",
        "Female_DMS_DAT.tif",
        "Male_DLS_Actin.tif",
        "Male_DLS_DAT.tif",
        "Male_DMS_Actin.tif",
        "Male_DMS_DAT.tif",
    ]
    for raw_western_file_name in raw_western_file_names:
        raw_western_file_path = western_path / raw_western_file_name
        wt_file_path, dat_file_path = split_western_blot(file_path=raw_western_file_path)
        western_blot_to_nwb(file_path=wt_file_path, output_dir_path=output_dir_path, verbose=verbose)
        western_blot_to_nwb(file_path=dat_file_path, output_dir_path=output_dir_path, verbose=verbose)


if __name__ == "__main__":
    data_dir_path = Path("/Volumes/T7/CatalystNeuro/NWB/Lerner/raw_data")
    output_dir_path = Path("/Volumes/T7/CatalystNeuro/NWB/Lerner/conversion_nwb")
    if output_dir_path.exists():
        shutil.rmtree(
            output_dir_path, ignore_errors=True
        )  # ignore errors due to MacOS race condition (https://github.com/python/cpython/issues/81441)
    max_workers = 4
    dataset_to_nwb(
        data_dir_path=data_dir_path,
        output_dir_path=output_dir_path,
        max_workers=max_workers,
        stub_test=False,
        verbose=False,
    )
    western_dataset_to_nwb(data_dir_path=data_dir_path, output_dir_path=output_dir_path, verbose=False)
