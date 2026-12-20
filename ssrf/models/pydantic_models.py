"""Pydantic models for the SSRF-Lite reference schema.

These models intentionally reflect the v0.10.0 specification located in
``ssrf/_schema/SSRF-Lite-Spec.md``. They do not include legacy or policy-layer
fields that appeared in historical data files. Use the helper functions at the
bottom of this file to validate YAML documents against the schema.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple, Union

import yaml
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from typing import Literal

from ssrf.emissions import mode_from_emission


BASE_DIR = Path(__file__).resolve().parent
_SERVICES_PATH = BASE_DIR.parent / "_taxonomies" / "services.yaml"
_DCS_CODES_PATH = BASE_DIR.parent / "_taxonomies" / "dcs_codes.yaml"


def _load_service_ids() -> Tuple[str, ...]:
    try:
        with _SERVICES_PATH.open("r", encoding="utf-8") as handle:
            doc = yaml.safe_load(handle) or {}
    except FileNotFoundError:
        return ()
    except Exception:
        return ()

    services: List[str] = []
    entries = doc.get("services", [])
    if isinstance(entries, list):
        for entry in entries:
            if isinstance(entry, dict):
                svc_id = entry.get("id")
                if isinstance(svc_id, str) and svc_id.strip():
                    services.append(svc_id.strip().lower())
    return tuple(sorted(set(services)))


SERVICE_IDS: Tuple[str, ...] = _load_service_ids()
ALLOWED_SERVICE_VALUES: Tuple[str, ...] = SERVICE_IDS or (
    "amateur",
    "gmrs",
    "murs",
    "noaa_weather_radio",
    "pmr446",
    "public_safety_part90",
    "business_itinerant_part90",
    "railroad_aar",
)

_literal_globals = {"Literal": Literal}
_service_literal_args = ", ".join(repr(val) for val in ALLOWED_SERVICE_VALUES)
ServiceLiteral = eval(f"Literal[{_service_literal_args}]", _literal_globals)


SUPPORTED_MODES: Tuple[str, ...] = (
    "AM",
    "APRS",
    "C4FM",
    "CW",
    "DMR",
    "D-STAR",
    "DSD",
    "FM",
    "LSB",
    "NFM",
    "NXDN",
    "PACKET",
    "P25",
    "USB",
)
_mode_literal_args = ", ".join(repr(val) for val in SUPPORTED_MODES)
ModeLiteral = eval(f"Literal[{_mode_literal_args}]", _literal_globals)


def _load_dcs_codes() -> Tuple[str, ...]:
    """Load the standard DCS code set from the taxonomy.

    Unlike services there is no hard-coded fallback: silently validating
    against a stale copy of a closed numeric vocabulary is worse than failing.
    """
    with _DCS_CODES_PATH.open("r", encoding="utf-8") as handle:
        doc = yaml.safe_load(handle) or {}

    codes: List[str] = []
    for entry in doc.get("dcs_codes", []) or []:
        if not isinstance(entry, str):
            raise ValueError(
                f"{_DCS_CODES_PATH.name}: DCS codes must be quoted strings; "
                f"got {entry!r}. An unquoted leading zero is YAML 1.1 octal."
            )
        candidate = entry.strip()
        if candidate:
            codes.append(candidate)

    if not codes:
        raise ValueError(f"{_DCS_CODES_PATH.name} defines no DCS codes")
    return tuple(sorted(set(codes)))


DCS_CODES: Tuple[str, ...] = _load_dcs_codes()
_dcs_literal_args = ", ".join(repr(val) for val in DCS_CODES)
DcsCodeLiteral = eval(f"Literal[{_dcs_literal_args}]", _literal_globals)


def _normalize_service_optional(value: Any) -> Optional[str]:
    if value is None:
        return None
    if isinstance(value, str):
        candidate = value.strip()
    else:
        candidate = str(value).strip()
    if not candidate:
        return None
    normalized = candidate.lower()
    if normalized not in ALLOWED_SERVICE_VALUES:
        raise ValueError(
            f"Unknown service '{candidate}'. Expected one of: {', '.join(ALLOWED_SERVICE_VALUES)}"
        )
    return normalized


def _normalize_service_required(value: Any) -> str:
    normalized = _normalize_service_optional(value)
    if normalized is None:
        raise ValueError(
            "service is required and must be one of the defined taxonomy ids"
        )
    return normalized


def _normalize_mode(value: Any) -> str:
    if not isinstance(value, str):
        value = str(value)
    candidate = value.strip()
    if not candidate:
        raise ValueError("mode type must be a non-empty string")
    normalized = candidate.upper()
    if normalized == "DSTAR":
        normalized = "D-STAR"
    if normalized not in SUPPORTED_MODES:
        raise ValueError(
            f"Unsupported mode '{candidate}'. Expected one of: {', '.join(SUPPORTED_MODES)}"
        )
    return normalized


def _normalize_optional_string(value: Any) -> Optional[str]:
    if value is None:
        return None
    if isinstance(value, str):
        candidate = value.strip()
    else:
        candidate = str(value).strip()
    return candidate or None


class Organization(BaseModel):
    """Owning or operating body."""

    model_config = ConfigDict(extra="forbid")

    id: str
    name: str


class Location(BaseModel):
    """Geographic site with optional latitude/longitude."""

    model_config = ConfigDict(extra="forbid")

    id: str
    name: str
    lat: Optional[float] = Field(default=None, ge=-90.0, le=90.0)
    lon: Optional[float] = Field(default=None, ge=-180.0, le=180.0)


class Station(BaseModel):
    """Logical station, typically tied to an organization and location."""

    model_config = ConfigDict(extra="forbid")

    id: str
    call_sign: Optional[str] = None
    organization_id: Optional[str] = None
    location_id: Optional[str] = None
    service: Optional[str] = None

    @field_validator("call_sign", mode="before")
    @classmethod
    def _normalize_call_sign(cls, value: Any) -> Optional[str]:
        return _normalize_optional_string(value)

    @field_validator("service", mode="before")
    @classmethod
    def _normalize_service(cls, value: Any) -> Optional[str]:
        return _normalize_service_optional(value)


class Antenna(BaseModel):
    """Antenna definition with optional gain and height references."""

    model_config = ConfigDict(extra="forbid")

    id: str
    station_id: str
    name: Optional[str] = None
    gain_dbi: Optional[float] = None
    height_agl_m: Optional[float] = Field(default=None, ge=0.0)
    height_amsl_m: Optional[float] = Field(default=None, ge=0.0)


class Transmitter(BaseModel):
    """This station's transmitter: what it emits, and how."""

    model_config = ConfigDict(extra="forbid")

    freq_mhz: Optional[float] = Field(
        default=None,
        gt=0,
        description=(
            "Frequency this station transmits on. For a repeater this is the "
            "output. Omit only for a receive-only station."
        ),
    )
    power_w: Optional[float] = Field(default=None, gt=0)
    emission: Optional[str] = None
    bandwidth_khz: Optional[float] = Field(default=None, gt=0)


class Receiver(BaseModel):
    """This station's receiver: what it listens on, and how well."""

    model_config = ConfigDict(extra="forbid")

    freq_mhz: Optional[float] = Field(
        default=None,
        gt=0,
        description=(
            "Frequency this station receives on. For a repeater this is the "
            "input. Omit for simplex, where the station receives on its "
            "transmit frequency."
        ),
    )
    sensitivity_dbm: Optional[float] = None


class Mode(BaseModel):
    """Mode definition capturing analogue or digital specifics."""

    model_config = ConfigDict(extra="forbid")

    type: str = Field(description="Modulation or mode (e.g., FM, DMR)")
    ctcss_tx_hz: Optional[float] = Field(default=None, gt=0)
    ctcss_rx_hz: Optional[float] = Field(default=None, gt=0)
    dcs_tx_code: Optional[DcsCodeLiteral] = Field(
        default=None, description='Three-digit octal DCS code as a quoted string, e.g. "023"'
    )
    dcs_rx_code: Optional[DcsCodeLiteral] = Field(
        default=None, description='Three-digit octal DCS code as a quoted string, e.g. "023"'
    )
    dcs_tx_polarity: Literal["N", "I"] = "N"
    dcs_rx_polarity: Literal["N", "I"] = "N"
    color_code: Optional[int] = Field(default=None, ge=0, le=15)
    timeslots: Optional[List[int]] = None
    nac: Optional[int] = Field(
        default=None, ge=0, le=4095, description="P25 NAC with direction unspecified."
    )
    nac_tx: Optional[int] = Field(
        default=None, ge=0, le=4095, description="P25 NAC transmitted by the station."
    )
    nac_rx: Optional[int] = Field(
        default=None, ge=0, le=4095, description="P25 NAC received by the station."
    )
    nxdn_ran: Optional[int] = Field(
        default=None, ge=0, le=63, description="NXDN RAN with direction unspecified."
    )
    nxdn_ran_tx: Optional[int] = Field(
        default=None, ge=0, le=63, description="NXDN RAN transmitted by the station."
    )
    nxdn_ran_rx: Optional[int] = Field(
        default=None, ge=0, le=63, description="NXDN RAN received by the station."
    )
    nxdn_rate_bps: Optional[Literal[4800, 9600]] = Field(
        default=None, description="NXDN air-interface bit rate in bits per second."
    )
    notes: Optional[str] = None

    @field_validator("type", mode="before")
    @classmethod
    def _normalize_type_field(cls, value: Any) -> str:
        return _normalize_mode(value)

    @field_validator("dcs_tx_code", "dcs_rx_code", mode="before")
    @classmethod
    def _normalize_dcs_code(cls, value: Any) -> Optional[str]:
        if value is None:
            return None

        if isinstance(value, bool) or isinstance(value, int):
            raise ValueError(
                f"DCS code must be a quoted three-digit octal string, not the integer {value!r}. "
                "DCS codes are octal, so an integer is ambiguous, and YAML 1.1 reads an "
                f'unquoted leading zero as octal (032 loads as 26). Write it as "{value:03o}" '
                f'if you meant decimal {value}, or "{value:03d}" if those digits are already octal.'
            )

        if not isinstance(value, str):
            raise ValueError(
                f"DCS code must be a quoted three-digit octal string; got {type(value).__name__}."
            )

        candidate = value.strip()
        if not candidate:
            return None
        if candidate.isdigit():
            candidate = candidate.zfill(3)

        # Checked here so the failure names the bad code instead of listing all 104.
        if candidate not in DCS_CODES:
            raise ValueError(
                f"{candidate!r} is not a standard DCS code. Expected one of the "
                f"{len(DCS_CODES)} codes in ssrf/_taxonomies/dcs_codes.yaml."
            )
        return candidate


VerificationMethodLiteral = Literal[
    "on-air",
    "monitor",
    "licensee",
    "published",
    "survey",
]


class Verification(BaseModel):
    """Freshness marker: when, how, and by whom a record was last confirmed.

    Reference data goes stale. ``verified`` records the most recent positive
    confirmation that an entry still reflects on-the-air reality, so that
    downstream tooling can surface records which have not been checked
    within a chosen window. It is a provenance claim about the *record*,
    not an operational fact about the RF resource itself.

    Scope matters. On an assignment it means "this operational use is still
    current"; on an RF chain it means "these radio parameters still produce
    a usable contact". The two are independent: a tone can be re-confirmed
    without re-confirming who is using the channel, and vice versa.
    """

    model_config = ConfigDict(extra="forbid")

    date: str = Field(
        pattern=r"^\d{4}-\d{2}-\d{2}$",
        description="ISO 8601 calendar date (YYYY-MM-DD) of the confirmation.",
    )
    method: VerificationMethodLiteral = Field(
        description=(
            "How the record was confirmed: on-air (an operator transmitted "
            "through or worked the resource), monitor (received on a "
            "receiver or SDR without transmitting, attended or unattended), "
            "licensee (owner, trustee, or coordinator confirmed), published "
            "(authoritative document or database), survey (deliberate RF "
            "survey or measurement)."
        )
    )
    by: Optional[str] = Field(
        default=None,
        description="Call sign, unit ID, or handle of whoever confirmed it.",
    )
    note: Optional[str] = Field(
        default=None,
        description="Optional detail about the confirmation.",
    )


class RFChain(BaseModel):
    """One station's transmitter + receiver + mode, described from that station.

    Every frequency here belongs to the station itself: ``tx`` is what it
    radiates, ``rx`` is what it listens for. A repeater's ``tx`` is therefore
    its output and its ``rx`` is its input.
    """

    model_config = ConfigDict(extra="forbid")

    id: str
    station_id: str
    antenna_id: Optional[str] = None
    tx: Transmitter = Field(default_factory=Transmitter)
    rx: Receiver = Field(default_factory=Receiver)
    mode: Mode
    #: Most recent positive confirmation that these radio parameters still
    #: produce a usable contact. Independent of the owning assignment's own
    #: ``verified`` block. Optional; absence means "never verified".
    verified: Optional[Verification] = None

    @model_validator(mode="after")
    def _require_a_frequency(self) -> "RFChain":
        if self.tx.freq_mhz is None and self.rx.freq_mhz is None:
            raise ValueError(
                f"rf_chain '{self.id}' sets neither tx.freq_mhz nor rx.freq_mhz. "
                "Give the station's transmit frequency (repeater output), its "
                "receive frequency (repeater input), or both."
            )
        return self

    @property
    def simplex(self) -> bool:
        """True when the station receives on the frequency it transmits on."""

        return self.rx.freq_mhz is None or self.rx.freq_mhz == self.tx.freq_mhz


class Emission(BaseModel):
    """One way a channel may be used: an ITU designator plus its parameters.

    Channels that permit several incompatible modulations on the same
    frequency -- US CB allows AM, SSB, and FM on all 40 channels -- carry one
    of these per permitted modulation rather than collapsing to a single
    designator.
    """

    model_config = ConfigDict(extra="forbid")

    emission: str = Field(description='ITU emission designator, e.g. "8K00A3E".')
    mode: Optional[ModeLiteral] = Field(
        default=None,
        description=(
            "Mode this emission corresponds to. Set it where the designator "
            'is ambiguous -- J3E covers both "USB" and "LSB".'
        ),
    )
    bandwidth_khz: Optional[float] = Field(default=None, gt=0)
    power_w: Optional[float] = Field(
        default=None,
        gt=0,
        description="Power limit for this emission, where it differs by modulation.",
    )
    notes: Optional[str] = None

    @field_validator("mode", mode="before")
    @classmethod
    def _normalize_type_field(cls, value: Any) -> Optional[str]:
        return None if value is None else _normalize_mode(value)


#: Radios with narrow channel displays (Yaesu 6-character alpha tags being the
#: tightest common limit) need a label that is authored, not truncated. A name
#: that fits 6 characters fits every wider radio, so one short tier plus the
#: full name spans the whole range.
SHORT_NAME_MAX_LEN = 6
_SHORT_NAME_PATTERN = r"^[A-Z0-9][A-Z0-9 /-]*$"
_SHORT_NAME_DESCRIPTION = (
    "Uppercase label of at most 6 characters for radios with narrow channel "
    "displays. House style: amateur = club + band (SARA2M, NSRC7C), GMRS = "
    "system + site (NSEAPK, NSEAEV), public safety = agency + function "
    "(CPDZ1), plan channels = plan prefix + number (M06, WX1). Omit to let "
    "consumers abbreviate the full name automatically."
)


class ChannelPlanChannel(BaseModel):
    """Single entry in a channel plan."""

    model_config = ConfigDict(extra="forbid")

    name: str
    short_name: Optional[str] = Field(
        default=None,
        max_length=SHORT_NAME_MAX_LEN,
        pattern=_SHORT_NAME_PATTERN,
        description=_SHORT_NAME_DESCRIPTION,
    )
    freq_mhz: float = Field(
        gt=0,
        description=(
            "Frequency the channel's transmitting station radiates on -- the "
            "coast station, repeater output, or broadcaster."
        ),
    )
    rx_freq_mhz: Optional[float] = Field(
        default=None,
        gt=0,
        description=(
            "Frequency that same station receives on, for duplex channels. "
            "Omit for simplex."
        ),
    )
    notes: Optional[str] = None
    emission: Optional[str] = Field(
        default=None,
        description="Shorthand for a channel permitting a single emission.",
    )
    bandwidth_khz: Optional[float] = Field(default=None, gt=0)
    max_power_w: Optional[float] = Field(
        default=None,
        gt=0,
        description=(
            "Highest transmitter output power the regulator permits on this "
            "channel, in watts. Use when the rule is written as transmitter "
            "or carrier output power (MURS 47 CFR 95.2763). This is a ceiling "
            "the channel imposes, not the power a particular station runs -- "
            "that belongs to the station's rf_chain."
        ),
    )
    max_erp_w: Optional[float] = Field(
        default=None,
        gt=0,
        description=(
            "Highest effective radiated power the regulator permits on this "
            "channel, in watts. Use when the rule is written as ERP (FRS 47 "
            "CFR 95.567, GMRS 47 CFR 95.1767). Set alongside `max_power_w` only if the "
            "rule genuinely constrains both."
        ),
    )
    emissions: Optional[List[Emission]] = Field(
        default=None,
        description=(
            "Every emission this channel permits, most typical first. Use "
            "instead of `emission` when more than one is allowed."
        ),
    )
    mode: Optional[Mode] = Field(
        default=None,
        description=(
            "Squelch and digital parameters that are part of the channel's "
            "definition -- a regulator- or convention-specified CTCSS/DCS tone "
            "(NIFOG 156.7 Hz, GMRS travel tone 141.3 Hz) or a shared DMR "
            "simplex colour code. Written from the channel's transmitting "
            "station like an rf_chain mode: `ctcss_tx_hz` is what it sends, "
            "`ctcss_rx_hz` what keys it. A system's rf_chain on the same "
            "frequency describes an actual deployment and takes precedence."
        ),
    )

    @model_validator(mode="after")
    def _one_emission_style(self) -> "ChannelPlanChannel":
        if self.emissions is not None:
            if self.emission is not None:
                raise ValueError(
                    f"channel '{self.name}' sets both `emission` and `emissions`. "
                    "Use `emission` for a single permitted emission, or list them "
                    "all under `emissions`."
                )
            if not self.emissions:
                raise ValueError(
                    f"channel '{self.name}' has an empty `emissions` list. Omit "
                    "the key, or list at least one emission."
                )
        self.check_mode_agrees_with_emissions()
        return self

    def check_mode_agrees_with_emissions(self) -> None:
        """A `mode` block describes one modulation; it cannot span several."""

        if self.mode is None:
            return
        permitted = self.permitted_emissions()
        if len(permitted) > 1:
            raise ValueError(
                f"channel '{self.name}' sets `mode` alongside {len(permitted)} "
                "`emissions`. Tones and colour codes belong to one modulation; "
                "split the channel per emission or drop `mode`."
            )
        if permitted:
            spec = permitted[0]
            implied = spec.mode or mode_from_emission(spec.emission)
            # J3E alone cannot tell USB from LSB; only an explicit spec.mode can.
            ambiguous = spec.mode is None and implied in ("USB", "LSB")
            if implied and not ambiguous and implied != self.mode.type:
                raise ValueError(
                    f"channel '{self.name}' has mode.type {self.mode.type!r} but "
                    f"its emission {spec.emission!r} implies {implied!r}."
                )

    def permitted_emissions(self) -> List[Emission]:
        """Emissions this channel allows, whichever style declared them."""

        if self.emissions:
            return list(self.emissions)
        if self.emission:
            return [Emission(emission=self.emission, bandwidth_khz=self.bandwidth_khz)]
        return []


class ChannelPlan(BaseModel):
    """Collection of reusable channels (e.g., NOAA, marine)."""

    model_config = ConfigDict(extra="forbid")

    id: str
    name: str
    channels: List[ChannelPlanChannel]
    service: Optional[str] = None
    emissions: Optional[List[Emission]] = Field(
        default=None,
        description=(
            "Emissions permitted on every channel in the plan, most typical "
            "first. Saves repeating a service-wide rule -- US CB allows AM, "
            "SSB, and FM on all 40 -- on each channel. A channel that "
            "declares its own `emission` or `emissions` overrides this."
        ),
    )
    mode: Optional[Mode] = Field(
        default=None,
        description=(
            "Mode applied to every channel that does not declare its own. "
            "Saves repeating a plan-wide tone (NIFOG non-federal channels "
            "are 156.7 Hz throughout) on each channel."
        ),
    )

    @field_validator("service", mode="before")
    @classmethod
    def _normalize_service(cls, value: Any) -> Optional[str]:
        return _normalize_service_optional(value)

    @model_validator(mode="after")
    def _apply_plan_defaults(self) -> "ChannelPlan":
        for channel in self.channels:
            if self.emissions and channel.emission is None and channel.emissions is None:
                channel.emissions = list(self.emissions)
            if self.mode is not None and channel.mode is None:
                channel.mode = self.mode.model_copy(deep=True)
            # Re-check: a plan default may have landed next to the channel's
            # own emissions after the channel validated itself.
            channel.check_mode_agrees_with_emissions()
        return self


class Authorization(BaseModel):
    """License or permission data."""

    model_config = ConfigDict(extra="forbid")

    id: str
    authority: str
    service: str
    class_field: Optional[str] = Field(default=None, alias="class")
    identifier: Optional[str] = None
    notes: Optional[str] = None

    @field_validator("service", mode="before")
    @classmethod
    def _normalize_service(cls, value: Any) -> str:
        return _normalize_service_required(value)

    @property
    def class_(self) -> Optional[str]:
        """Expose the authorization class without colliding with the keyword."""

        return self.class_field


class Contact(BaseModel):
    """DMR talkgroup or similar contact directory entry."""

    model_config = ConfigDict(extra="forbid")

    id: str
    name: str
    kind: str = Field(description="Group, Private, or AllCall")
    number: Optional[int] = Field(default=None, ge=0)
    default_timeslot: Optional[int] = None
    notes: Optional[str] = None


class Assignment(BaseModel):
    """Link between RF resources and an operational use."""

    model_config = ConfigDict(extra="forbid")

    id: str
    rf_chain_id: Optional[str] = None
    channel_plan_id: Optional[str] = None
    channel_name: Optional[str] = None
    #: Local label for a plan channel, e.g. ``M06 SAFETY`` for the national
    #: ``Ch 06``. Lets a downstream document reuse a shared channel plan
    #: without forking it just to rename channels. Only honoured when
    #: ``channel_name`` selects exactly one channel from the plan; ignored for
    #: ``rf_chain_id`` assignments, which already name their own channel.
    display_name: Optional[str] = None
    #: Applies directly to ``rf_chain_id`` assignments; for ``channel_plan_id``
    #: assignments it overrides the plan channel's own ``short_name`` under the
    #: same single-channel rule as ``display_name``.
    short_name: Optional[str] = Field(
        default=None,
        max_length=SHORT_NAME_MAX_LEN,
        pattern=_SHORT_NAME_PATTERN,
        description=_SHORT_NAME_DESCRIPTION,
    )
    usage: str
    service: Optional[str] = None
    authorization_id: Optional[str] = None
    notes: Optional[str] = None
    #: Most recent positive confirmation that this assignment still reflects
    #: reality. Optional; absence means "never verified", not "stale".
    verified: Optional[Verification] = None

    @field_validator("service", mode="before")
    @classmethod
    def _normalize_service(cls, value: Any) -> Optional[str]:
        return _normalize_service_optional(value)


class SSRFReference(BaseModel):
    """Top-level SSRF-Lite reference document."""

    model_config = ConfigDict(extra="forbid")

    organizations: List[Organization] = Field(default_factory=list)
    locations: List[Location] = Field(default_factory=list)
    stations: List[Station] = Field(default_factory=list)
    antennas: List[Antenna] = Field(default_factory=list)
    rf_chains: List[RFChain] = Field(default_factory=list)
    channel_plans: List[ChannelPlan] = Field(default_factory=list)
    authorizations: List[Authorization] = Field(default_factory=list)
    contacts: List[Contact] = Field(default_factory=list)
    assignments: List[Assignment] = Field(default_factory=list)


def _extract_reference_payload(data: Any) -> Dict[str, Any]:
    """Return the payload that should feed :class:`SSRFReference`."""

    if not isinstance(data, dict):
        raise TypeError("SSRF documents must be mappings at the top level")

    if "ssrf_lite" in data and not isinstance(data["ssrf_lite"], dict):
        raise TypeError("'ssrf_lite' key must point to a mapping")

    allowed_keys = {
        "organizations",
        "locations",
        "stations",
        "antennas",
        "rf_chains",
        "channel_plans",
        "authorizations",
        "contacts",
        "assignments",
    }

    filtered: Dict[str, Any] = {
        key: value for key, value in data.items() if key in allowed_keys
    }

    # Pydantic's extra="forbid" would reject this too, but with a message that
    # cannot explain the 0.9.0 rename or that the value is kept as-is.
    for plan in filtered.get("channel_plans") or []:
        if not isinstance(plan, dict):
            continue
        for ch in plan.get("channels") or []:
            if isinstance(ch, dict) and "tx_freq_mhz" in ch:
                raise ValueError(
                    f"channel {ch.get('name', '?')!r} uses `tx_freq_mhz`, "
                    "removed in SSRF-Lite 0.9.0. Channel plans now describe "
                    "the transmitting station: `freq_mhz` is what it "
                    "radiates and `rx_freq_mhz` is what it receives. The "
                    "old `tx_freq_mhz` value is the station's receive "
                    "frequency, so rename the key and keep the value."
                )

    return filtered


def load_ssrf_document(path: Union[str, Path]) -> SSRFReference:
    """Load and validate a single SSRF-Lite YAML document."""

    resolved = Path(path)
    with resolved.open("r", encoding="utf-8") as handle:
        raw = yaml.safe_load(handle) or {}

    payload = _extract_reference_payload(raw)
    return SSRFReference.model_validate(payload)


def load_multiple(paths: Sequence[Union[str, Path]]) -> List[SSRFReference]:
    """Validate several SSRF-Lite documents in order."""

    documents: List[SSRFReference] = []
    for path in paths:
        documents.append(load_ssrf_document(path))
    return documents


def validate_data(data: Dict[str, Any]) -> SSRFReference:
    """Validate an in-memory mapping against the SSRF-Lite schema."""

    payload = _extract_reference_payload(data)
    return SSRFReference.model_validate(payload)


__all__ = [
    "Assignment",
    "Antenna",
    "Authorization",
    "ChannelPlan",
    "ChannelPlanChannel",
    "Contact",
    "Emission",
    "Location",
    "Mode",
    "Organization",
    "RFChain",
    "Receiver",
    "SSRFReference",
    "Station",
    "Transmitter",
    "load_multiple",
    "load_ssrf_document",
    "validate_data",
]
