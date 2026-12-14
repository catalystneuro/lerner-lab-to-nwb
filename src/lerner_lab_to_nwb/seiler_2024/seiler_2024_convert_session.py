"""Primary script to run to convert example sessions using the NWBConverter."""
from pathlib import Path
from typing import Union, Literal, Optional
import shutil
from neuroconv.utils import load_dict_from_file, dict_deep_update
from datetime import datetime, date, time
from zoneinfo import ZoneInfo
from tifffile import imread, imwrite
import matplotlib.pyplot as plt

from lerner_lab_to_nwb.seiler_2024 import Seiler2024NWBConverter, Seiler2024WesternBlotNWBConverter

SESSION_TIMEZONE = ZoneInfo("America/Chicago")

# The early and late recordings are on the first and last days of RI60 or RR20 training
PHOTOMETRY_STAGE_TO_DESCRIPTION = {
    "early": "The lab's records mark this as the mouse's early fiber photometry recording.",
    "late": "The lab's records mark this as the mouse's late fiber photometry recording.",
    "neither": "The lab's records mark other recordings as the mouse's early and late fiber photometry recordings.",
}

# On days when a mouse ran the footshock program more than once, the role of each run
# (https://github.com/catalystneuro/lerner-lab-to-nwb/issues/116)
FOOTSHOCK_RUN_ROLE_TO_DESCRIPTION = {
    "probe": (
        "The footshock program was run more than once on this day, and this is the only run that delivered "
        "footshocks, so it is the footshock probe."
    ),
    "probe_by_sheet": (
        "The footshock program was run more than once on this day, and an earlier run also delivered footshocks. "
        "The shock count in the lab's records matches this run, so it is the footshock probe."
    ),
    "restart": (
        "The footshock program was run more than once on this day. This run delivered no footshocks, and a later "
        "run is the footshock probe."
    ),
    "superseded": (
        "The footshock program was run more than once on this day. This run delivered footshocks, but the shock "
        "count in the lab's records matches a later run, which is the footshock probe."
    ),
    "unknown": (
        "The footshock program was run more than once on this day, and more than one run delivered footshocks. The "
        "lab's records do not say which run is the footshock probe."
    ),
}

# (subject ID, start date, start time) of each footshock run on those days: its role. A run that delivered no
# footshocks is a restart, and the only run of the day that did is the probe. Where two runs delivered footshocks, the
# probe is the run whose footshock count (MedPC Q) matches Shock Early or Shock Late in the demographics sheet.
FOOTSHOCK_RUN_TO_ROLE = {
    ("64.205", "10/18/18", "09:29:02"): "restart",
    ("64.205", "10/18/18", "10:39:42"): "probe",
    ("64.205", "11/13/18", "11:17:37"): "superseded",  # 27 footshocks
    ("64.205", "11/13/18", "12:40:55"): "probe_by_sheet",  # 35 footshocks, DPR tab Shock Late 35
    ("87.239", "03/04/19", "09:55:34"): "superseded",  # 15 footshocks
    ("87.239", "03/04/19", "10:35:02"): "probe_by_sheet",  # 5 footshocks, DPR tab Shock Early 5
    ("97.257", "04/18/19", "13:45:03"): "restart",
    ("97.257", "04/18/19", "14:01:29"): "probe",
    ("99.257", "05/07/19", "12:41:09"): "restart",
    ("99.257", "05/07/19", "12:43:44"): "probe",
    ("110.271", "06/25/19", "15:24:20"): "restart",
    ("110.271", "06/25/19", "15:45:24"): "probe",
    ("272.396", "07/08/20", "14:05:28"): "restart",
    ("272.396", "07/08/20", "14:25:24"): "probe",
    ("332.393", "07/13/20", "11:57:48"): "restart",
    ("332.393", "07/13/20", "12:02:33"): "probe",
    ("117.279", "07/10/19", "13:00:42"): "unknown",  # 3 footshocks
    ("117.279", "07/10/19", "13:36:42"): "unknown",  # no footshocks
    ("117.279", "07/10/19", "13:38:08"): "unknown",  # 11 footshocks
    ("119.416", "11/03/20", "09:50:45"): "restart",
    ("119.416", "11/03/20", "10:04:27"): "probe",
    ("239.388", "07/13/20", "11:50:19"): "restart",
    ("239.388", "07/13/20", "12:21:21"): "probe",
    ("311.403", "09/15/20", "11:33:45"): "restart",
    ("311.403", "09/15/20", "12:02:21"): "probe",
    ("441.424", "11/28/20", "11:05:04"): "unknown",  # 10 footshocks
    ("441.424", "11/28/20", "11:38:24"): "unknown",  # 26 footshocks
}

# Recordings whose TDT block covers more than the session's MedPC run
FIBER_PHOTOMETRY_FOLDER_TO_DESCRIPTION = {
    # https://github.com/catalystneuro/lerner-lab-to-nwb/issues/108 (5.5c)
    "Photo_88_239-190219-140027": (
        "The fiber photometry recording starts about 586 s before this session's MedPC run, and event times count from "
        "the start of the recording. From about 24 to 564 s it covers a FOOD_RI 60 LEFT TTL run that was started by "
        "mistake and is not converted as a session, and the TTLs of that run are kept: the 94 left nose pokes, 23 port "
        "entries, 1 right nose poke and 1 right reward before 586 s belong to it."
    ),
}


def get_session_description(
    *,
    msn_session_description: str,
    fiber_photometry_folder_path: Optional[Union[str, Path]],
    from_ttls: bool,
    photometry_stage: Optional[Literal["early", "late", "neither"]],
    footshock_run_role: Optional[Literal["probe", "probe_by_sheet", "restart", "superseded", "unknown"]] = None,
) -> str:
    """Describe a session from its MedPC program, its fiber photometry recording and the lab's records.

    Parameters
    ----------
    msn_session_description : str
        The description of the session's MedPC program, from msn_to_session_description in the metadata.
    fiber_photometry_folder_path : Optional[Union[str, Path]]
        The session's fiber photometry folder, or None for a behavior-only session.
    from_ttls : bool
        Whether the behavioral events come from the fiber photometry TTLs.
    photometry_stage : Optional[Literal["early", "late", "neither"]]
        Whether the lab's records mark the recording as the mouse's early or late recording, or neither.
    footshock_run_role : Optional[Literal["probe", "probe_by_sheet", "restart", "superseded", "unknown"]], optional
        The role of the run on a day when the mouse ran the footshock program more than once, by default None for
        other sessions.

    Returns
    -------
    str
        The session description.
    """
    session_description = msn_session_description
    if fiber_photometry_folder_path is None:
        session_description = session_description.replace(" with concurrent fiber photometry", "")
    if from_ttls:
        session_description += (
            ". The behavioral events come from the TTLs that the fiber photometry system recorded, because no MedPC "
            "record of this session exists."
        )
    if photometry_stage is not None:
        session_description = f"{session_description.rstrip('.')}. {PHOTOMETRY_STAGE_TO_DESCRIPTION[photometry_stage]}"
    if footshock_run_role is not None:
        footshock_run_description = FOOTSHOCK_RUN_ROLE_TO_DESCRIPTION[footshock_run_role]
        session_description = f"{session_description.rstrip('.')}. {footshock_run_description}"
    if fiber_photometry_folder_path is not None:
        folder_name = Path(fiber_photometry_folder_path).name
        if folder_name in FIBER_PHOTOMETRY_FOLDER_TO_DESCRIPTION:
            folder_description = FIBER_PHOTOMETRY_FOLDER_TO_DESCRIPTION[folder_name]
            session_description = f"{session_description.rstrip('.')}. {folder_description}"
    return session_description


def session_to_nwb(
    *,
    data_dir_path: Union[str, Path],
    output_dir_path: Union[str, Path],
    behavior_file_path: Optional[Union[str, Path]],
    subject_id: str,
    session_conditions: dict,
    start_variable: str,
    experiment_type: Literal["FP", "Opto"],
    experimental_group: Literal["DPR", "PR", "PS", "RR20", "DMS-Inhibitory", "DMS-Excitatory", "DLS-Excitatory"],
    optogenetic_treatment: Optional[
        Literal["ChR2", "EYFP", "ChR2Scrambled", "NpHR", "NpHRScrambled", "Unknown"]
    ] = None,
    fiber_photometry_folder_path: Optional[Union[str, Path]] = None,
    photometry_stage: Optional[Literal["early", "late", "neither"]] = None,
    second_fiber_photometry_folder_path: Optional[Union[str, Path]] = None,
    fiber_photometry_t2: Optional[float] = None,
    has_demodulated_commanded_voltages: bool = True,
    flip_ttls_lr: bool = False,
    has_port_entry_durations: bool = True,
    ttl_msn: Optional[str] = None,
    stub_test: bool = False,
    verbose: bool = True,
):
    """Convert a session to NWB.

    Parameters
    ----------
    data_dir_path : Union[str, Path]
        Path to the directory containing the raw data.
    output_dir_path : Union[str, Path]
        Path to the directory to save the NWB file.
    behavior_file_path : Optional[Union[str, Path]]
        Path to the MedPC file. Or path to the csv file if the behavior data is in a csv file.
        Or None if the session has no behavior file, in which case the behavior comes from the TTLs of the fiber
        photometry data and ttl_msn must be given.
    subject_id : str
        The subject ID.
    session_conditions : dict
        The conditions that define the session. The keys are the names of the single-line variables (ex. 'Start Date')
        and the values are the values of those variables for the desired session (ex. '11/09/18').
    start_variable : str
        The name of the variable that starts the session (ex. 'Start Date').
    experiment_type : Literal["FP", "Opto"]
        The type of experiment.
    experimental_group : Literal["DPR", "PR", "PS", "RR20", "DMS-Inhibitory", "DMS-Excitatory", "DLS-Excitatory"]
        The experimental group.
    optogenetic_treatment : Optional[Literal["ChR2", "EYFP", "ChR2Scrambled", "NpHR", "NpHRScrambled", "Unknown"]], optional
        The optogenetic treatment, by default None for FP sessions.
    fiber_photometry_folder_path : Optional[Union[str, Path]], optional
        Path to the folder containing the fiber photometry data, by default None
    photometry_stage : Optional[Literal["early", "late", "neither"]], optional
        Whether the lab's records mark the fiber photometry recording as the mouse's early or late recording, or
        as neither, by default None for sessions without fiber photometry.
    second_fiber_photometry_folder_path : Optional[Union[str, Path]], optional
        Path to the folder containing the second fiber photometry data if the data is split between 2 folders, by default None
    fiber_photometry_t2 : Optional[float], optional
        The ending time for the fiber photometry reader, by default None. If None, all of the data is read.
    flip_ttls_lr : bool, optional
        Whether to flip the left and right TTLs relative to the msn name, by default False
    has_demodulated_commanded_voltages : bool, optional
        Whether the fiber photometry data has demodulated commanded voltages in a dedicated array (Fi1d), by default True
        Note that, sometimes the demodulated commanded voltages are in the same array as the demodulated photometry data (Fi1r).
    has_port_entry_durations : bool, optional
        Whether the behavior data has port entry durations, by default True
    ttl_msn : Optional[str], optional
        The MSN of the MedPC program that sent the TTLs of a session without a behavior file, by default None
    stub_test : bool, optional
        Whether to run a stub test, by default False
    verbose : bool, optional
        Whether to print verbose output, by default True
    """

    data_dir_path = Path(data_dir_path)
    output_dir_path = Path(output_dir_path)
    if stub_test:
        output_dir_path = output_dir_path / "nwb_stub"
    output_dir_path.mkdir(parents=True, exist_ok=True)

    if experiment_type not in ["FP", "Opto"]:
        raise ValueError(f"Invalid experiment type: {experiment_type}")

    source_data = {}
    conversion_options = {}

    # Add Behavior from csv or MedPC, or from the fiber photometry TTLs if there is no behavior file
    from_ttls = behavior_file_path is None
    from_csv = not from_ttls and behavior_file_path.suffix == ".csv"
    if from_ttls:
        assert (
            fiber_photometry_folder_path is not None and ttl_msn is not None
        ), "A session without a behavior file needs fiber_photometry_folder_path and ttl_msn."
        source_data.update(
            dict(TTLBehavior={"folder_path": str(fiber_photometry_folder_path), "msn": ttl_msn, "verbose": verbose})
        )
        conversion_options.update(dict(TTLBehavior={}))
    elif from_csv:
        source_data.update(
            dict(
                Behavior={
                    "file_path": str(behavior_file_path),
                    "has_port_entry_durations": has_port_entry_durations,
                    "verbose": verbose,
                }
            )
        )
        conversion_options.update(dict(Behavior={}))
    else:
        metadata_medpc_name_to_info_dict = {
            "Start Date": {"name": "start_date", "is_array": False},
            "Subject": {"name": "subject", "is_array": False},
            "Box": {"name": "box", "is_array": False},
            "Start Time": {"name": "start_time", "is_array": False},
            "MSN": {"name": "MSN", "is_array": False},
        }
        source_data.update(
            dict(
                MedPC={
                    "file_path": str(behavior_file_path),
                    "session_conditions": session_conditions,
                    "start_variable": start_variable,
                    "metadata_medpc_name_to_info_dict": metadata_medpc_name_to_info_dict,
                    "verbose": verbose,
                }
            )
        )

    # Add Fiber Photometry
    if fiber_photometry_folder_path is not None:
        source_data.update(
            dict(
                FiberPhotometry={
                    "folder_path": str(fiber_photometry_folder_path),
                    "verbose": verbose,
                }
            )
        )
        photometry_options = dict(
            flip_ttls_lr=flip_ttls_lr,
            has_demodulated_commanded_voltages=has_demodulated_commanded_voltages,
        )
        if fiber_photometry_t2:
            photometry_options["t2"] = fiber_photometry_t2
        if second_fiber_photometry_folder_path:
            photometry_options["second_folder_path"] = str(second_fiber_photometry_folder_path)
        conversion_options.update(dict(FiberPhotometry=photometry_options))

    # Add Optogenetics
    if experiment_type == "Opto":
        source_data.update(
            dict(
                Optogenetic={
                    "file_path": str(behavior_file_path),
                    "session_conditions": session_conditions,
                    "start_variable": start_variable,
                    "experimental_group": experimental_group,
                    "optogenetic_treatment": optogenetic_treatment,
                    "verbose": verbose,
                }
            )
        )
        conversion_options.update(dict(Optogenetic={}))

    # Add Excel-based Metadata
    metadata_path = data_dir_path / "MouseDemographicsCorrected.xlsx"
    source_data.update(
        dict(
            Metadata={
                "file_path": str(metadata_path),
                "subject_id": subject_id,
                "verbose": verbose,
            }
        )
    )
    conversion_options.update(dict(Metadata={}))

    converter = Seiler2024NWBConverter(source_data=source_data, verbose=verbose)
    metadata = converter.get_metadata()

    # Update default metadata with the editable in the corresponding yaml file
    editable_metadata_path = Path(__file__).parent / "seiler_2024_metadata.yaml"
    editable_metadata = load_dict_from_file(editable_metadata_path)
    metadata = dict_deep_update(metadata, editable_metadata)

    if from_ttls:
        behavioral_metadata_key = "TTLBehavior"
    else:
        behavioral_metadata_key = "Behavior" if from_csv else "MedPC"
    start_date = datetime.strptime(metadata[behavioral_metadata_key]["start_date"], "%m/%d/%y").date()
    start_time = datetime.strptime(metadata[behavioral_metadata_key]["start_time"], "%H:%M:%S").time()
    session_start_time = datetime.combine(start_date, start_time)
    msn = metadata[behavioral_metadata_key]["MSN"]
    if from_ttls and msn.startswith("Footshock"):  # marks the session so that its footshock TTLs are kept
        session_id = (
            f"{experiment_type}_{experimental_group}_ShockProbe_{session_start_time.isoformat().replace(':', '-')}"
        )
    elif optogenetic_treatment is None:
        session_id = f"{experiment_type}_{experimental_group}_{session_start_time.isoformat().replace(':', '-')}"
    else:
        session_id = f"{experiment_type}-{experimental_group}-{optogenetic_treatment}-{session_start_time.isoformat().replace(':', '-')}"
    metadata["NWBFile"]["session_id"] = session_id
    metadata["NWBFile"]["session_start_time"] = session_start_time.replace(tzinfo=SESSION_TIMEZONE)
    metadata["NWBFile"]["session_description"] = get_session_description(
        msn_session_description=metadata["MedPC"]["msn_to_session_description"][msn],
        fiber_photometry_folder_path=fiber_photometry_folder_path,
        from_ttls=from_ttls,
        photometry_stage=photometry_stage,
        footshock_run_role=FOOTSHOCK_RUN_TO_ROLE.get(
            (subject_id, metadata[behavioral_metadata_key]["start_date"], metadata[behavioral_metadata_key]["start_time"])
        ),
    )
    nwbfile_path = output_dir_path / f"sub-{subject_id}_ses-{session_id}.nwb"

    if not from_csv and not from_ttls:
        msn = metadata["MedPC"]["MSN"]
        box = metadata["MedPC"]["box"]
        metadata["MedPC"]["module_description"] += f"\nMSN = {msn} \nBox = {box}"
        medpc_name_to_output_name = metadata[behavioral_metadata_key]["msn_to_medpc_name_to_output_name"][msn]
        metadata["MedPC"]["medpc_name_to_info_dict"] = {
            medpc_name: {"name": output_name, "is_array": True}
            for medpc_name, output_name in medpc_name_to_output_name.items()
        }
        events = []
        for event in metadata["MedPC"]["Events"]:
            if event["name"] in medpc_name_to_output_name.values():
                events.append(event)
        metadata["MedPC"]["Events"] = events
        if fiber_photometry_folder_path is None:  # photometry sessions store TDT TTL onsets, not the counted events
            metadata["MedPC"]["medpc_name_to_counter_name"] = metadata["MedPC"]["msn_to_medpc_name_to_counter_name"][msn]
        if not has_port_entry_durations:
            metadata["MedPC"]["IntervalSeries"] = []
            metadata["MedPC"]["Events"].append(
                {
                    "name": "reward_port_entry_times",
                    "description": "Reward port entry times",
                }
            )

    # Run conversion
    converter.run_conversion(
        metadata=metadata, nwbfile_path=nwbfile_path, conversion_options=conversion_options, verbose=verbose
    )


def western_blot_to_nwb(
    *,
    file_path: Union[str, Path],
    output_dir_path: Union[str, Path],
    verbose: bool = True,
):
    """Convert a western blot to NWB.

    Parameters
    ----------
    file_path : Union[str, Path]
        Path to the western blot .tif file.
    output_dir_path : Union[str, Path]
        Path to the directory to save the NWB file.
    verbose : bool, optional
        Whether to print verbose output, by default True
    """
    file_path = Path(file_path)
    output_dir_path = Path(output_dir_path)
    output_dir_path.mkdir(parents=True, exist_ok=True)

    source_data = dict(WesternBlot={"file_path": str(file_path), "verbose": verbose})
    conversion_options = dict(WesternBlot={})

    converter = Seiler2024WesternBlotNWBConverter(source_data=source_data, verbose=verbose)
    metadata = converter.get_metadata()

    # Update default metadata with the editable in the corresponding yaml file
    editable_metadata_path = Path(__file__).parent / "seiler_2024_metadata.yaml"
    editable_metadata = load_dict_from_file(editable_metadata_path)
    metadata = dict_deep_update(metadata, editable_metadata)

    metadata["NWBFile"]["session_start_time"] = metadata["NWBFile"]["session_start_time"].replace(
        tzinfo=SESSION_TIMEZONE
    )

    sex, region, protein, genotype = file_path.stem.split("_")
    protein_name = {"DAT": "DAT", "Actin": "β-actin"}[protein]
    genotype_name, genotype_description, subject_genotype = {
        "WT": ("wild-type", "wild-type (C57BL/6J)", "WT: C57BL/6J"),
        "DAT-IRES-Cre-het": (
            "DAT-IRES-Cre heterozygous",
            "DAT-IRES-Cre heterozygous (backcrossed to C57BL/6J)",
            "DAT-IRES-Cre heterozygous: B6.SJL-Slc6a3tm1.1(cre)Bkmn/J",
        ),
    }[genotype]
    metadata["NWBFile"]["session_description"] = (
        f"Western blot of {protein_name} in {region} from {sex.lower()} {genotype_name} mice."
    )
    metadata["Subject"]["genotype"] = subject_genotype
    metadata["Subject"]["description"] = (
        f"Adult {sex.lower()} {genotype_description} mice whose {region} tissue was used for quantitative immunoblotting."
    )

    nwbfile_path = output_dir_path / f"{file_path.stem}.nwb"

    # Run conversion
    converter.run_conversion(metadata=metadata, nwbfile_path=nwbfile_path, conversion_options=conversion_options)


def split_western_blot(*, file_path: Union[str, Path]):
    """Split tif file into WT and DAT-IRES-Cre-het then writes back to two separate files.

    Parameters
    ----------
    file_path : Union[str, Path]
        Path to the western blot .tif file.

    Returns
    -------
    wt_file_path : Path
        Path to the WT western blot .tif file.
    dat_file_path : Path
        Path to the DAT-IRES-Cre-het western blot .tif file.
    """
    raw_western_file_names_to_slices = {
        "Female_DLS_Actin.tif": (slice(None, 200), slice(200, None)),
        "Female_DLS_DAT.tif": (slice(50, 235), slice(235, None)),
        "Female_DMS_Actin.tif": (slice(None, 230), slice(230, None)),
        "Female_DMS_DAT.tif": (slice(55, 245), slice(245, None)),
        "Male_DLS_Actin.tif": (slice(None, 260), slice(260, None)),
        "Male_DLS_DAT.tif": (slice(40, 290), slice(290, None)),
        "Male_DMS_Actin.tif": (slice(None, 250), slice(250, None)),
        "Male_DMS_DAT.tif": (slice(50, 300), slice(300, None)),
    }
    file_path = Path(file_path)
    western_blot = imread(file_path)
    wt_slice, dat_slice = raw_western_file_names_to_slices[file_path.name]
    wt_western_blot = western_blot[:, wt_slice]
    dat_western_blot = western_blot[:, dat_slice]
    wt_file_path = file_path.parent / f"{file_path.stem}_WT.tif"
    dat_file_path = file_path.parent / f"{file_path.stem}_DAT-IRES-Cre-het.tif"
    imwrite(wt_file_path, wt_western_blot)
    imwrite(dat_file_path, dat_western_blot)

    return wt_file_path, dat_file_path


if __name__ == "__main__":
    # Parameters for conversion
    data_dir_path = Path("/Volumes/T7/CatalystNeuro/NWB/Lerner/raw_data")
    output_dir_path = Path("/Volumes/T7/CatalystNeuro/NWB/Lerner/conversion_nwb")
    stub_test = False

    if output_dir_path.exists():
        shutil.rmtree(
            output_dir_path, ignore_errors=True
        )  # ignore errors due to MacOS race condition (https://github.com/python/cpython/issues/81441)

    # No-shock example session
    experiment_type = "FP"
    experimental_group = "RR20"
    subject_id = "96.259"
    start_datetime = datetime(2019, 4, 9, 10, 34, 30)
    behavior_file_path = (
        data_dir_path
        / f"{experiment_type} Experiments"
        / "Behavior"
        / f"{experimental_group}"
        / f"{subject_id}"
        / f"{subject_id}"
    )
    session_conditions = {
        "Start Date": start_datetime.strftime("%m/%d/%y"),
        "Start Time": start_datetime.strftime("%H:%M:%S"),
    }
    start_variable = "Start Date"
    session_to_nwb(
        data_dir_path=data_dir_path,
        output_dir_path=output_dir_path,
        behavior_file_path=behavior_file_path,
        subject_id=subject_id,
        session_conditions=session_conditions,
        start_variable=start_variable,
        experiment_type=experiment_type,
        experimental_group=experimental_group,
        stub_test=stub_test,
    )

    # Shock session
    experiment_type = "FP"
    experimental_group = "RR20"
    subject_id = "96.259"
    start_datetime = datetime(2019, 4, 18, 9, 28, 20)
    session_conditions = {
        "Start Date": start_datetime.strftime("%m/%d/%y"),
        "Start Time": start_datetime.strftime("%H:%M:%S"),
    }
    start_variable = "Start Date"
    behavior_file_path = (
        data_dir_path
        / f"{experiment_type} Experiments"
        / "Behavior"
        / f"{experimental_group}"
        / f"{subject_id}"
        / f"{subject_id}"
    )
    session_to_nwb(
        data_dir_path=data_dir_path,
        output_dir_path=output_dir_path,
        behavior_file_path=behavior_file_path,
        subject_id=subject_id,
        session_conditions=session_conditions,
        start_variable=start_variable,
        experiment_type=experiment_type,
        experimental_group=experimental_group,
        stub_test=stub_test,
    )

    # session with lots of trailing whitespace
    experiment_type = "FP"
    experimental_group = "PR"
    subject_id = "141.308"
    start_datetime = datetime(2019, 8, 1, 14, 1, 17)
    session_conditions = {
        "Start Date": start_datetime.strftime("%m/%d/%y"),
        "Start Time": start_datetime.strftime("%H:%M:%S"),
    }
    start_variable = "Start Date"
    behavior_file_path = (
        data_dir_path
        / f"{experiment_type} Experiments"
        / "Behavior"
        / f"{experimental_group}"
        / f"{subject_id}"
        / f"{subject_id}"
    )
    session_to_nwb(
        data_dir_path=data_dir_path,
        output_dir_path=output_dir_path,
        behavior_file_path=behavior_file_path,
        subject_id=subject_id,
        session_conditions=session_conditions,
        start_variable=start_variable,
        experiment_type=experiment_type,
        experimental_group=experimental_group,
        stub_test=stub_test,
    )

    # session with missing medpc file and missing subject info, but has csv file
    experiment_type = "FP"
    experimental_group = "PS"
    subject_id = "75.214"
    start_datetime = datetime(2018, 11, 9, 11, 46, 33)
    box = "1"
    session_conditions = {
        "Start Date": start_datetime.strftime("%m/%d/%y"),
        "Start Time": start_datetime.strftime("%H:%M:%S"),
        "Box": box,
    }
    start_variable = "Start Date"
    behavior_file_path = (
        data_dir_path
        / f"{experiment_type} Experiments"
        / "Behavior"
        / "MEDPC_RawFilesbyDate"
        / f"{start_datetime.date().isoformat()}"
    )
    session_to_nwb(
        data_dir_path=data_dir_path,
        output_dir_path=output_dir_path,
        behavior_file_path=behavior_file_path,
        subject_id=subject_id,
        session_conditions=session_conditions,
        start_variable=start_variable,
        experiment_type=experiment_type,
        experimental_group=experimental_group,
        stub_test=stub_test,
    )

    # Behavior session from csv file
    experiment_type = "FP"
    experimental_group = "DPR"
    subject_id = "87.239"
    start_datetime = datetime(2019, 3, 19, 14, 1, 54)
    session_conditions = {}
    start_variable = ""
    behavior_file_path = (
        data_dir_path
        / f"{experiment_type} Experiments"
        / "Behavior"
        / f"{experimental_group}"
        / f"{subject_id}"
        / f"{subject_id}_{start_datetime.strftime('%m-%d-%y')}.csv"
    )
    session_to_nwb(
        data_dir_path=data_dir_path,
        output_dir_path=output_dir_path,
        behavior_file_path=behavior_file_path,
        subject_id=subject_id,
        session_conditions=session_conditions,
        start_variable=start_variable,
        experiment_type=experiment_type,
        experimental_group=experimental_group,
        stub_test=stub_test,
    )

    # session with missing medpc file
    experiment_type = "FP"
    experimental_group = "PS"
    subject_id = "75.214"
    start_datetime = datetime(2018, 10, 29, 12, 41, 44)
    session_conditions = {
        "Start Date": start_datetime.strftime("%m/%d/%y"),
        "Start Time": start_datetime.strftime("%H:%M:%S"),
        "Subject": subject_id,
    }
    start_variable = "Start Date"
    behavior_file_path = (
        data_dir_path
        / f"{experiment_type} Experiments"
        / "Behavior"
        / "MEDPC_RawFilesbyDate"
        / f"{start_datetime.date().isoformat()}"
    )
    fiber_photometry_folder_path = (
        data_dir_path
        / f"{experiment_type} Experiments"
        / "Photometry"
        / f"Punishment Sensitive"
        / f"Early RI60"
        / f"Photo_{subject_id.split('.')[0]}_{subject_id.split('.')[1]}-181029-124815"
    )
    session_to_nwb(
        data_dir_path=data_dir_path,
        output_dir_path=output_dir_path,
        behavior_file_path=behavior_file_path,
        fiber_photometry_folder_path=fiber_photometry_folder_path,
        has_demodulated_commanded_voltages=False,
        subject_id=subject_id,
        session_conditions=session_conditions,
        start_variable=start_variable,
        experiment_type=experiment_type,
        experimental_group=experimental_group,
        stub_test=stub_test,
    )

    # Fiber Photometry session
    experiment_type = "FP"
    experimental_group = "PS"
    subject_id = "112.283"
    start_datetime = datetime(2019, 6, 20, 9, 32, 4)
    session_conditions = {
        "Start Date": start_datetime.strftime("%m/%d/%y"),
        "Start Time": start_datetime.strftime("%H:%M:%S"),
    }
    start_variable = "Start Date"
    behavior_file_path = (
        data_dir_path
        / f"{experiment_type} Experiments"
        / "Behavior"
        / f"{experimental_group}"
        / f"{subject_id}"
        / f"{subject_id}"
    )
    fiber_photometry_folder_path = (
        data_dir_path
        / f"{experiment_type} Experiments"
        / "Photometry"
        / f"Punishment Sensitive"
        / f"Early RI60"
        / f"Photo_{subject_id.split('.')[0]}_{subject_id.split('.')[1]}-190620-093542"
    )
    session_to_nwb(
        data_dir_path=data_dir_path,
        output_dir_path=output_dir_path,
        behavior_file_path=behavior_file_path,
        fiber_photometry_folder_path=fiber_photometry_folder_path,
        has_demodulated_commanded_voltages=False,
        subject_id=subject_id,
        session_conditions=session_conditions,
        start_variable=start_variable,
        experiment_type=experiment_type,
        experimental_group=experimental_group,
        stub_test=stub_test,
    )

    # Fiber Photometry session without unrewarded port entries
    experiment_type = "FP"
    experimental_group = "PS"
    subject_id = "249.391"
    start_datetime = datetime(2020, 7, 21, 11, 42, 49)
    session_conditions = {
        "Start Date": start_datetime.strftime("%m/%d/%y"),
        "Start Time": start_datetime.strftime("%H:%M:%S"),
    }
    start_variable = "Start Date"
    behavior_file_path = (
        data_dir_path
        / f"{experiment_type} Experiments"
        / "Behavior"
        / f"{experimental_group}"
        / f"{subject_id}"
        / f"{subject_id}"
    )
    fiber_photometry_folder_path = (
        data_dir_path
        / f"{experiment_type} Experiments"
        / "Photometry"
        / f"Punishment Sensitive"
        / f"Late RI60"
        / f"Photo_{subject_id.split('.')[0]}_{subject_id.split('.')[1]}-200721-120136"
    )
    session_to_nwb(
        data_dir_path=data_dir_path,
        output_dir_path=output_dir_path,
        behavior_file_path=behavior_file_path,
        has_port_entry_durations=False,
        fiber_photometry_folder_path=fiber_photometry_folder_path,
        subject_id=subject_id,
        session_conditions=session_conditions,
        start_variable=start_variable,
        experiment_type=experiment_type,
        experimental_group=experimental_group,
        stub_test=stub_test,
    )

    # Fiber Photometry session with only Fi1r (no Fi1d) BUT has demodulated commanded voltages in Fi1r
    experiment_type = "FP"
    experimental_group = "DPR"
    subject_id = "333.393"
    start_datetime = datetime(2020, 7, 13, 11, 57, 48)
    session_conditions = {
        "Start Date": start_datetime.strftime("%m/%d/%y"),
        "Start Time": start_datetime.strftime("%H:%M:%S"),
    }
    start_variable = "Start Date"
    behavior_file_path = (
        data_dir_path
        / f"{experiment_type} Experiments"
        / "Behavior"
        / f"{experimental_group}"
        / f"{subject_id}"
        / f"{subject_id}"
    )
    fiber_photometry_folder_path = (
        data_dir_path
        / f"{experiment_type} Experiments"
        / "Photometry"
        / f"Delayed Punishment Resistant"
        / f"Early"
        / f"Photo_{subject_id.split('.')[0]}_{subject_id.split('.')[1]}-200713-121027"
    )
    session_to_nwb(
        data_dir_path=data_dir_path,
        output_dir_path=output_dir_path,
        behavior_file_path=behavior_file_path,
        has_port_entry_durations=False,
        fiber_photometry_folder_path=fiber_photometry_folder_path,
        has_demodulated_commanded_voltages=False,
        subject_id=subject_id,
        session_conditions=session_conditions,
        start_variable=start_variable,
        experiment_type=experiment_type,
        experimental_group=experimental_group,
        stub_test=stub_test,
    )
    # Fiber Photometry session with partial corruption AND missing Fi1d AND stitching two sessions together
    experiment_type = "FP"
    experimental_group = "PS"
    subject_id = "139.298"
    start_datetime = datetime(2019, 9, 12, 9, 33, 41)
    session_conditions = {
        "Start Date": start_datetime.strftime("%m/%d/%y"),
        "Start Time": start_datetime.strftime("%H:%M:%S"),
    }
    start_variable = "Start Date"
    behavior_file_path = (
        data_dir_path
        / f"{experiment_type} Experiments"
        / "Behavior"
        / f"{experimental_group}"
        / f"{subject_id}"
        / f"{subject_id}"
    )
    fiber_photometry_folder_path = (
        data_dir_path
        / f"{experiment_type} Experiments"
        / "Photometry"
        / f"Punishment Sensitive"
        / f"Late RI60"
        / f"Photo_{subject_id.split('.')[0]}_{subject_id.split('.')[1]}-190912-095034"
    )
    fiber_photometry_t2 = 2267.0
    second_fiber_photometry_folder_path = fiber_photometry_folder_path.parent / "Photo_139_298-190912-103544"
    session_to_nwb(
        data_dir_path=data_dir_path,
        output_dir_path=output_dir_path,
        behavior_file_path=behavior_file_path,
        fiber_photometry_folder_path=fiber_photometry_folder_path,
        second_fiber_photometry_folder_path=second_fiber_photometry_folder_path,
        fiber_photometry_t2=fiber_photometry_t2,
        has_demodulated_commanded_voltages=False,
        subject_id=subject_id,
        session_conditions=session_conditions,
        start_variable=start_variable,
        experiment_type=experiment_type,
        experimental_group=experimental_group,
        stub_test=stub_test,
    )

    # Fiber Photometry session with swapped left and right TTLs and missing Fi1d BUT Fi1r has demodulated commanded voltages
    experiment_type = "FP"
    experimental_group = "PS"
    subject_id = "140.306"
    start_datetime = datetime(2019, 8, 9, 12, 10, 58)
    session_conditions = {
        "Start Date": start_datetime.strftime("%m/%d/%y"),
        "Start Time": start_datetime.strftime("%H:%M:%S"),
    }
    start_variable = "Start Date"
    behavior_file_path = (
        data_dir_path
        / f"{experiment_type} Experiments"
        / "Behavior"
        / f"{experimental_group}"
        / f"{subject_id}"
        / f"{subject_id}"
    )
    fiber_photometry_folder_path = (
        data_dir_path
        / f"{experiment_type} Experiments"
        / "Photometry"
        / f"Punishment Sensitive"
        / f"Early RI60"
        / f"Photo_{subject_id.split('.')[0]}_{subject_id.split('.')[1]}-190809-121107"
    )
    session_to_nwb(
        data_dir_path=data_dir_path,
        output_dir_path=output_dir_path,
        behavior_file_path=behavior_file_path,
        fiber_photometry_folder_path=fiber_photometry_folder_path,
        flip_ttls_lr=True,
        has_demodulated_commanded_voltages=False,
        subject_id=subject_id,
        session_conditions=session_conditions,
        start_variable=start_variable,
        experiment_type=experiment_type,
        experimental_group=experimental_group,
        stub_test=stub_test,
    )

    # Fiber Photometry footshock probe without a MedPC record: the behavior comes from the TTLs
    experiment_type = "FP"
    experimental_group = "PR"
    subject_id = "89.247"
    start_datetime = datetime(2019, 3, 8, 9, 53, 22)
    session_conditions = {
        "Start Date": start_datetime.strftime("%m/%d/%y"),
        "Start Time": start_datetime.strftime("%H:%M:%S"),
    }
    start_variable = "Start Date"
    fiber_photometry_folder_path = (
        data_dir_path
        / f"{experiment_type} Experiments"
        / "Photometry"
        / f"Punishment Resistant"
        / f"Early RI60"
        / f"Photo_89_247-190308-095258"
    )
    session_to_nwb(
        data_dir_path=data_dir_path,
        output_dir_path=output_dir_path,
        behavior_file_path=None,
        ttl_msn="Footshock Degradation Left",
        fiber_photometry_folder_path=fiber_photometry_folder_path,
        has_demodulated_commanded_voltages=False,
        subject_id=subject_id,
        session_conditions=session_conditions,
        start_variable=start_variable,
        experiment_type=experiment_type,
        experimental_group=experimental_group,
        stub_test=stub_test,
    )

    # Fiber Photometry session with missing RNRW
    experiment_type = "FP"
    experimental_group = "PS"
    subject_id = "332.393"
    start_datetime = datetime(2020, 7, 28, 12, 4, 1)
    session_conditions = {
        "Start Date": start_datetime.strftime("%m/%d/%y"),
        "Start Time": start_datetime.strftime("%H:%M:%S"),
    }
    start_variable = "Start Date"
    behavior_file_path = (
        data_dir_path
        / f"{experiment_type} Experiments"
        / "Behavior"
        / f"{experimental_group}"
        / f"{subject_id}"
        / f"{subject_id}"
    )
    fiber_photometry_folder_path = (
        data_dir_path
        / f"{experiment_type} Experiments"
        / "Photometry"
        / f"Punishment Sensitive"
        / f"Late RI60"
        / f"Photo_{subject_id.split('.')[0]}_{subject_id.split('.')[1]}-200728-122403"
    )
    second_fiber_photometry_folder_path = (
        data_dir_path
        / f"{experiment_type} Experiments"
        / "Photometry"
        / f"Punishment Sensitive"
        / f"Late RI60"
        / f"Photo_{subject_id.split('.')[0]}_{subject_id.split('.')[1]}-200728-123314"
    )
    session_to_nwb(
        data_dir_path=data_dir_path,
        output_dir_path=output_dir_path,
        behavior_file_path=behavior_file_path,
        has_port_entry_durations=False,
        fiber_photometry_folder_path=fiber_photometry_folder_path,
        second_fiber_photometry_folder_path=second_fiber_photometry_folder_path,
        subject_id=subject_id,
        session_conditions=session_conditions,
        start_variable=start_variable,
        experiment_type=experiment_type,
        experimental_group=experimental_group,
        stub_test=stub_test,
    )

    # Example DMS-Inhibitory Opto session
    experiment_type = "Opto"
    experimental_group = "DMS-Inhibitory"
    optogenetic_treatment = "NpHR"
    subject_id = "112.415"
    start_datetime = datetime(2020, 10, 21, 13, 8, 39)
    session_conditions = {
        "Start Date": start_datetime.strftime("%m/%d/%y"),
        "Start Time": start_datetime.strftime("%H:%M:%S"),
    }
    start_variable = "Start Date"
    behavior_file_path = (
        data_dir_path
        / f"{experiment_type} Experiments"
        / f"{experimental_group.replace('-', ' ')}"
        / f"Group 1"
        / f"Halo"
        / f"{subject_id}"
    )
    session_to_nwb(
        data_dir_path=data_dir_path,
        output_dir_path=output_dir_path,
        behavior_file_path=behavior_file_path,
        has_port_entry_durations=False,
        subject_id=subject_id,
        session_conditions=session_conditions,
        start_variable=start_variable,
        experiment_type=experiment_type,
        experimental_group=experimental_group,
        optogenetic_treatment=optogenetic_treatment,
        stub_test=stub_test,
    )

    # Example DMS-Excitatory Opto session
    experiment_type = "Opto"
    experimental_group = "DMS-Excitatory"
    optogenetic_treatment = "ChR2"
    subject_id = "119.416"
    start_datetime = datetime(2020, 10, 20, 13, 0, 57)
    session_conditions = {
        "Start Date": start_datetime.strftime("%m/%d/%y"),
        "Start Time": start_datetime.strftime("%H:%M:%S"),
    }
    start_variable = "Start Date"
    behavior_file_path = (
        data_dir_path
        / f"{experiment_type} Experiments"
        / f"{experimental_group.replace('-', ' ')}"
        / f"{optogenetic_treatment}"
        / f"{subject_id}"
    )
    session_to_nwb(
        data_dir_path=data_dir_path,
        output_dir_path=output_dir_path,
        behavior_file_path=behavior_file_path,
        has_port_entry_durations=False,
        subject_id=subject_id,
        session_conditions=session_conditions,
        start_variable=start_variable,
        experiment_type=experiment_type,
        experimental_group=experimental_group,
        optogenetic_treatment=optogenetic_treatment,
        stub_test=stub_test,
    )

    # Example DLS-Excitatory Opto session
    experiment_type = "Opto"
    experimental_group = "DLS-Excitatory"
    optogenetic_treatment = "ChR2"
    subject_id = "242.388"
    start_datetime = datetime(2020, 6, 26, 12, 10, 40)
    session_conditions = {
        "Start Date": start_datetime.strftime("%m/%d/%y"),
        "Start Time": start_datetime.strftime("%H:%M:%S"),
    }
    start_variable = "Start Date"
    behavior_file_path = (
        data_dir_path
        / f"{experiment_type} Experiments"
        / f"{experimental_group.replace('-', ' ')}"
        / f"{optogenetic_treatment}"
        / f"{subject_id}"
    )
    session_to_nwb(
        data_dir_path=data_dir_path,
        output_dir_path=output_dir_path,
        behavior_file_path=behavior_file_path,
        subject_id=subject_id,
        session_conditions=session_conditions,
        start_variable=start_variable,
        experiment_type=experiment_type,
        experimental_group=experimental_group,
        optogenetic_treatment=optogenetic_treatment,
        stub_test=stub_test,
    )

    # Opto session with both left and right rewards
    experiment_type = "Opto"
    experimental_group = "DMS-Excitatory"
    optogenetic_treatment = "ChR2"
    subject_id = "281.402"
    start_datetime = datetime(2020, 9, 23, 12, 36, 30)
    session_conditions = {
        "Start Date": start_datetime.strftime("%m/%d/%y"),
        "Start Time": start_datetime.strftime("%H:%M:%S"),
    }
    start_variable = "Start Date"
    behavior_file_path = (
        data_dir_path
        / f"{experiment_type} Experiments"
        / f"{experimental_group.replace('-', ' ')}"
        / f"{optogenetic_treatment}"
        / "2020-09-23_12h36m_Subject 281.402"
    )
    session_to_nwb(
        data_dir_path=data_dir_path,
        output_dir_path=output_dir_path,
        behavior_file_path=behavior_file_path,
        subject_id=subject_id,
        session_conditions=session_conditions,
        start_variable=start_variable,
        experiment_type=experiment_type,
        experimental_group=experimental_group,
        optogenetic_treatment=optogenetic_treatment,
        stub_test=stub_test,
    )

    # Opto session from csv file
    experiment_type = "Opto"
    experimental_group = "DLS-Excitatory"
    optogenetic_treatment = "ChR2"
    subject_id = "290.407"
    start_datetime = datetime(2020, 9, 23, 0, 0, 0)
    session_conditions = {}
    start_variable = ""
    behavior_file_path = (
        data_dir_path
        / f"{experiment_type} Experiments"
        / f"{experimental_group.replace('-', ' ')}"
        / f"{optogenetic_treatment}"
        / f"{subject_id}"
        / f"{subject_id}_{start_datetime.strftime('%m-%d-%y')}.csv"
    )
    session_to_nwb(
        data_dir_path=data_dir_path,
        output_dir_path=output_dir_path,
        behavior_file_path=behavior_file_path,
        subject_id=subject_id,
        session_conditions=session_conditions,
        start_variable=start_variable,
        experiment_type=experiment_type,
        experimental_group=experimental_group,
        optogenetic_treatment=optogenetic_treatment,
        stub_test=stub_test,
    )

    # Opto session from csv file with scrambled optogenetic stimulation
    experiment_type = "Opto"
    experimental_group = "DLS-Excitatory"
    optogenetic_treatment = "ChR2Scrambled"
    subject_id = "276.405"
    start_datetime = datetime(2020, 9, 21, 0, 0, 0)
    session_conditions = {}
    start_variable = ""
    behavior_file_path = (
        data_dir_path
        / f"{experiment_type} Experiments"
        / f"{experimental_group.replace('-', ' ')}"
        / "Scrambled"
        / f"{subject_id.replace('.', '_')}"
        / f"{subject_id}_{start_datetime.strftime('%m-%d-%y')}.csv"
    )
    session_to_nwb(
        data_dir_path=data_dir_path,
        output_dir_path=output_dir_path,
        behavior_file_path=behavior_file_path,
        subject_id=subject_id,
        session_conditions=session_conditions,
        start_variable=start_variable,
        experiment_type=experiment_type,
        experimental_group=experimental_group,
        optogenetic_treatment=optogenetic_treatment,
        stub_test=stub_test,
    )

    # Opto Omission Probe session from csv file
    experiment_type = "Opto"
    experimental_group = "DLS-Excitatory"
    optogenetic_treatment = "ChR2Scrambled"
    subject_id = "276.405"
    start_datetime = datetime(2020, 10, 1, 0, 0, 0)
    session_conditions = {}
    start_variable = ""
    behavior_file_path = (
        data_dir_path
        / f"{experiment_type} Experiments"
        / f"{experimental_group.replace('-', ' ')}"
        / "Scrambled"
        / f"{subject_id.replace('.', '_')}"
        / f"{subject_id}_{start_datetime.strftime('%m-%d-%y')}.csv"
    )
    session_to_nwb(
        data_dir_path=data_dir_path,
        output_dir_path=output_dir_path,
        behavior_file_path=behavior_file_path,
        subject_id=subject_id,
        session_conditions=session_conditions,
        start_variable=start_variable,
        experiment_type=experiment_type,
        experimental_group=experimental_group,
        optogenetic_treatment=optogenetic_treatment,
        stub_test=stub_test,
    )

    # Opto session with mixed dtype
    experiment_type = "Opto"
    experimental_group = "DLS-Excitatory"
    optogenetic_treatment = "ChR2"
    subject_id = "299.405"
    start_datetime = datetime(2020, 9, 11, 0, 0, 0)
    session_conditions = {}
    start_variable = ""
    behavior_file_path = (
        data_dir_path
        / f"{experiment_type} Experiments"
        / f"{experimental_group.replace('-', ' ')}"
        / f"{optogenetic_treatment}"
        / f"{subject_id}"
        / f"{subject_id}_{start_datetime.strftime('%m-%d-%y')}.csv"
    )
    session_to_nwb(
        data_dir_path=data_dir_path,
        output_dir_path=output_dir_path,
        behavior_file_path=behavior_file_path,
        subject_id=subject_id,
        session_conditions=session_conditions,
        start_variable=start_variable,
        experiment_type=experiment_type,
        experimental_group=experimental_group,
        optogenetic_treatment=optogenetic_treatment,
        stub_test=stub_test,
    )

    # Western blot
    western_path = data_dir_path / "DATCre Western blot final images and analysis"
    file_path = western_path / "Female_DLS_Actin.tif"
    wt_file_path, dat_file_path = split_western_blot(file_path=file_path)
    western_blot_to_nwb(file_path=wt_file_path, output_dir_path=output_dir_path)
    western_blot_to_nwb(file_path=dat_file_path, output_dir_path=output_dir_path)
