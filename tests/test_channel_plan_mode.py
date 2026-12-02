"""Channel plans that carry the convention's squelch and digital parameters.

A channel plan records an agreed channel definition. Where that agreement
includes a CTCSS tone (NIFOG interop) or a DMR color code and timeslot (an
agreed simplex channel), the plan is often the only record carrying it --
there may be no deployed station to hang an rf_chain off. See spec 2.6.
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from generate_ssrf_codeplug import _records_from_plan_channel, build_records
from ssrf.models.pydantic_models import ChannelPlan, ChannelPlanChannel, Mode, validate_data


def _record(channel: ChannelPlanChannel) -> dict[str, object]:
    records = _records_from_plan_channel(
        SimpleNamespace(service=None), SimpleNamespace(service=None), channel
    )
    assert len(records) == 1
    return records[0]


def test_simplex_tone_is_encoded_for_the_radio() -> None:
    record = _record(
        ChannelPlanChannel(
            name="VCALL10",
            freq_mhz=155.7525,
            emission="11K0F3E",
            mode={"type": "FM", "ctcss_tx_hz": 156.7, "ctcss_rx_hz": 156.7},
        )
    )

    assert record["mode"] == "FM"
    assert record["ctcss"] == 156.7
    assert record["dcs"] is None


def test_repeater_pair_uses_the_station_perspective() -> None:
    """Mobile TX tone is what the repeater *requires*, so it lives in ctcss_rx_hz."""

    record = _record(
        ChannelPlanChannel(
            name="VTAC36",
            freq_mhz=151.1375,
            rx_freq_mhz=159.4725,
            emission="11K0F3E",
            mode={"type": "FM", "ctcss_tx_hz": 156.7, "ctcss_rx_hz": 136.5},
        )
    )

    assert record["rx_mhz"] == 151.1375
    assert record["tx_mhz"] == 159.4725
    assert record["ctcss"] == 136.5


def test_dmr_simplex_plan_carries_colour_code_and_timeslot() -> None:
    record = _record(
        ChannelPlanChannel(
            name="DMR SIMPLEX 1",
            freq_mhz=441.0,
            emission="7K60FXE",
            mode={"type": "DMR", "color_code": 1, "timeslots": [1]},
        )
    )

    assert record["mode"] == "DMR"
    assert record["color_code"] == 1
    assert record["timeslots"] == [1]


@pytest.mark.parametrize(
    ("mode", "nac", "ran"),
    [
        (Mode(type="P25", nac=0x293), 0x293, None),
        (Mode(type="NXDN", nxdn_ran=0), None, 0),
        (None, None, None),
    ],
)
def test_plan_channel_exports_digital_access_codes(
    mode: Mode | None, nac: int | None, ran: int | None
) -> None:
    record = _record(ChannelPlanChannel(name="Example", freq_mhz=155.0, mode=mode))

    assert record["nac"] == nac
    assert record["nxdn_ran"] == ran


@pytest.mark.parametrize(
    ("mode", "expected"),
    [
        (
            Mode(type="P25", nac_tx=0x293, nac_rx=0x123),
            {"nac_rx": 0x293, "nac_tx": 0x123},
        ),
        (
            Mode(type="NXDN", nxdn_ran_tx=0, nxdn_ran_rx=5, nxdn_rate_bps=9600),
            {"nxdn_ran_rx": 0, "nxdn_ran_tx": 5, "nxdn_rate_bps": 9600},
        ),
        (None, {"nac_rx": None, "nxdn_ran_tx": None, "nxdn_rate_bps": None}),
    ],
)
def test_plan_channel_exports_directional_codes(
    mode: Mode | None, expected: dict[str, int | None]
) -> None:
    record = _record(ChannelPlanChannel(name="Example", freq_mhz=155.0, mode=mode))

    assert {key: record[key] for key in expected} == expected


@pytest.mark.parametrize(
    "values",
    [
        {"nac_tx": -1},
        {"nac_rx": 4096},
        {"nxdn_ran_tx": 64},
        {"nxdn_ran_rx": -1},
        {"nxdn_rate_bps": 2400},
    ],
)
def test_invalid_digital_parameters_are_rejected(values: dict[str, int]) -> None:
    with pytest.raises(ValidationError):
        Mode.model_validate({"type": "NXDN", **values})


def test_plan_defaults_load_and_export_digital_parameters(tmp_path: Path) -> None:
    (tmp_path / "digital.yml").write_text(
        """\
channel_plans:
  - id: plan_nxdn
    name: NXDN
    mode:
      type: NXDN
      nxdn_ran: 4
      nxdn_ran_tx: 0
      nxdn_ran_rx: 5
      nxdn_rate_bps: 4800
    channels:
      - name: Example
        freq_mhz: 155.0
assignments:
  - id: asg_example
    channel_plan_id: plan_nxdn
    usage: simplex
""",
        encoding="utf-8",
    )

    record = build_records([tmp_path])[0]
    assert record["mode"] == "NXDN"
    assert record["nxdn_ran"] == 4
    assert record["nxdn_ran_rx"] == 0
    assert record["nxdn_ran_tx"] == 5
    assert record["nxdn_rate_bps"] == 4800


def test_plan_level_mode_applies_to_channels_without_one() -> None:
    plan = ChannelPlan(
        id="chplan_test",
        name="Test",
        mode={"type": "FM", "ctcss_tx_hz": 156.7, "ctcss_rx_hz": 156.7},
        channels=[
            ChannelPlanChannel(name="One", freq_mhz=155.7525),
            ChannelPlanChannel(
                name="Two",
                freq_mhz=155.475,
                mode={"type": "FM", "ctcss_tx_hz": 127.3, "ctcss_rx_hz": 127.3},
            ),
        ],
    )

    assert plan.channels[0].mode is not None
    assert plan.channels[0].mode.ctcss_rx_hz == 156.7
    assert plan.channels[1].mode.ctcss_rx_hz == 127.3
    # Each channel gets its own copy, not a shared reference.
    assert plan.channels[0].mode is not plan.mode


def test_mode_type_must_agree_with_the_emission() -> None:
    with pytest.raises(ValidationError, match="implies 'FM'"):
        ChannelPlanChannel(
            name="Bad", freq_mhz=146.52, emission="16K0F3E", mode={"type": "DMR"}
        )


def test_j3e_does_not_pin_a_sideband() -> None:
    ChannelPlanChannel(
        name="CB 38 LSB", freq_mhz=27.385, emission="4K00J3E", mode={"type": "LSB"}
    )


def test_mode_cannot_span_several_emissions() -> None:
    with pytest.raises(ValidationError, match="alongside 2 `emissions`"):
        ChannelPlanChannel(
            name="Bad",
            freq_mhz=27.0,
            emissions=[{"emission": "8K00A3E"}, {"emission": "8K00F3E"}],
            mode={"type": "AM"},
        )


def test_plan_default_mode_is_checked_against_channel_emissions() -> None:
    with pytest.raises(ValidationError, match="alongside 2 `emissions`"):
        ChannelPlan(
            id="chplan_bad",
            name="Bad",
            mode={"type": "AM"},
            channels=[
                ChannelPlanChannel(
                    name="CB 01",
                    freq_mhz=26.965,
                    emissions=[{"emission": "8K00A3E"}, {"emission": "8K00F3E"}],
                )
            ],
        )


def test_unknown_channel_keys_are_rejected_not_dropped() -> None:
    """The loader used to whitelist channel keys and silently discard the rest."""

    with pytest.raises(ValidationError, match="ctcss"):
        validate_data(
            {
                "channel_plans": [
                    {
                        "id": "chplan_x",
                        "name": "X",
                        "channels": [{"name": "A", "freq_mhz": 146.52, "ctcss": 100.0}],
                    }
                ]
            }
        )


def test_legacy_assignment_policy_keys_are_rejected() -> None:
    """`codeplug`, `zones`, `scan`, `comment` were dropped on read before 0.10.0."""

    for key in ("codeplug", "zones", "scan", "comment"):
        with pytest.raises(ValidationError, match=key):
            validate_data(
                {"assignments": [{"id": "asg_x", "channel_plan_id": "p", key: "x"}]}
            )
