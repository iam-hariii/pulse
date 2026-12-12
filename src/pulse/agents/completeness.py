"""Telemetry completeness and execution identity reconciliation."""

from collections.abc import Iterable
from enum import StrEnum
from typing import Literal

from pydantic import Field, model_validator

from pulse.agents.provider import (
    LLMProvider,
    LLMRequest,
    ProviderModel,
    ProviderName,
)
from pulse.agents.telemetry import ExecutionTelemetry


class TelemetryCompletenessStatus(StrEnum):
    """Classification of execution telemetry completeness."""

    COMPLETE = "complete"
    INCOMPLETE = "incomplete"
    INCONSISTENT = "inconsistent"
    NO_DATA = "no_data"


class ExpectedExecution(ProviderModel):
    """Immutable identity of an expected logical execution."""

    request_id: str = Field(min_length=1)
    provider: ProviderName
    model: str = Field(min_length=1)

    @classmethod
    def from_request(
        cls,
        request: LLMRequest,
        provider: LLMProvider,
    ) -> "ExpectedExecution":
        """Capture execution identity before provider invocation."""

        if not isinstance(request, LLMRequest):
            raise TypeError("Request must implement the LLMRequest contract")

        if not isinstance(provider, LLMProvider):
            raise TypeError("Provider must implement the LLMProvider contract")

        return cls(
            request_id=request.request_id,
            provider=provider.name,
            model=provider.model,
        )


class ExecutionIdentityMismatch(ProviderModel):
    """Expected and observed identities for a mismatched request."""

    expected: ExpectedExecution
    observed: ExpectedExecution

    @model_validator(mode="after")
    def validate_mismatch(self):
        if self.expected.request_id != self.observed.request_id:
            raise ValueError("Identity mismatch must refer to the same request")

        if (
            self.expected.provider == self.observed.provider
            and self.expected.model == self.observed.model
        ):
            raise ValueError("Expected and observed identities are identical")

        return self


class TelemetryCompletenessReport(ProviderModel):
    """Validated reconciliation of expected and observed executions."""

    schema_version: Literal["1.0"] = "1.0"

    expected_requests: int = Field(ge=0)
    observed_records: int = Field(ge=0)
    unique_observed_requests: int = Field(ge=0)
    matched_requests: int = Field(ge=0)

    missing_request_ids: tuple[str, ...] = ()
    unexpected_request_ids: tuple[str, ...] = ()
    duplicate_request_ids: tuple[str, ...] = ()

    identity_mismatches: tuple[ExecutionIdentityMismatch, ...] = ()

    @model_validator(mode="after")
    def validate_reconciliation(self):
        collections = (
            self.missing_request_ids,
            self.unexpected_request_ids,
            self.duplicate_request_ids,
        )

        for request_ids in collections:
            if any(
                not request_id.strip() or request_id != request_id.strip()
                for request_id in request_ids
            ):
                raise ValueError("Invalid diagnostic request identifier")

            if tuple(sorted(set(request_ids))) != request_ids:
                raise ValueError("Diagnostic identifiers must be unique and sorted")

        mismatch_ids = tuple(mismatch.expected.request_id for mismatch in self.identity_mismatches)

        if tuple(sorted(set(mismatch_ids))) != mismatch_ids:
            raise ValueError("Identity mismatches must be unique and sorted")

        missing = set(self.missing_request_ids)
        unexpected = set(self.unexpected_request_ids)
        duplicates = set(self.duplicate_request_ids)
        mismatched = set(mismatch_ids)

        if missing & unexpected:
            raise ValueError("Missing and unexpected requests cannot overlap")

        if missing & duplicates:
            raise ValueError("Missing requests cannot have observed duplicates")

        if mismatched & (missing | unexpected | duplicates):
            raise ValueError("Identity mismatch classifications overlap")

        if self.unique_observed_requests > self.observed_records:
            raise ValueError("Unique observed requests exceed observed records")

        if self.matched_requests > self.expected_requests:
            raise ValueError("Matched requests exceed expected requests")

        if self.matched_requests > self.unique_observed_requests:
            raise ValueError("Matched requests exceed unique observed requests")

        expected_duplicates = duplicates - unexpected

        reconciled_expected = (
            self.matched_requests + len(missing) + len(mismatched) + len(expected_duplicates)
        )

        if reconciled_expected != self.expected_requests:
            raise ValueError("Expected request counts do not reconcile")

        reconciled_observed = (
            self.matched_requests + len(unexpected) + len(mismatched) + len(expected_duplicates)
        )

        if reconciled_observed != self.unique_observed_requests:
            raise ValueError("Observed request counts do not reconcile")

        excess_records = self.observed_records - self.unique_observed_requests

        if excess_records < len(duplicates):
            raise ValueError("Duplicate record counts do not reconcile")

        if excess_records > 0 and not duplicates:
            raise ValueError("Excess records require duplicate identifiers")

        return self

    @property
    def missing_requests(self) -> int:
        """Number of expected requests without telemetry."""

        return len(self.missing_request_ids)

    @property
    def unexpected_requests(self) -> int:
        """Number of unexpected observed request identifiers."""

        return len(self.unexpected_request_ids)

    @property
    def duplicate_requests(self) -> int:
        """Number of identifiers with multiple records."""

        return len(self.duplicate_request_ids)

    @property
    def duplicate_records(self) -> int:
        """Number of records beyond one per observed identifier."""

        return self.observed_records - self.unique_observed_requests

    @property
    def mismatched_requests(self) -> int:
        """Number of incorrectly attributed unique executions."""

        return len(self.identity_mismatches)

    @property
    def completeness_pct(self) -> float | None:
        """Percentage of expected requests matched unambiguously."""

        if self.expected_requests == 0:
            return None

        return self.matched_requests / self.expected_requests * 100

    @property
    def status(self) -> TelemetryCompletenessStatus:
        """Derive completeness classification from report evidence."""

        if self.unexpected_requests or self.duplicate_requests or self.mismatched_requests:
            return TelemetryCompletenessStatus.INCONSISTENT

        if self.missing_requests:
            return TelemetryCompletenessStatus.INCOMPLETE

        if self.expected_requests == 0:
            return TelemetryCompletenessStatus.NO_DATA

        return TelemetryCompletenessStatus.COMPLETE

    @property
    def is_complete(self) -> bool:
        """Indicate whether telemetry is fully reconciled."""

        return self.status == TelemetryCompletenessStatus.COMPLETE


def reconcile_execution_telemetry(
    expected: Iterable[ExpectedExecution],
    observed: Iterable[ExecutionTelemetry],
) -> TelemetryCompletenessReport:
    """Reconcile expected executions against terminal telemetry.

    Duplicate expected identifiers are rejected because they make
    the submission manifest ambiguous.

    Duplicate observed identifiers are reported as inconsistencies
    rather than silently discarded.
    """

    expected_by_id: dict[str, ExpectedExecution] = {}

    for execution in expected:
        if not isinstance(execution, ExpectedExecution):
            raise TypeError("Expected executions must be ExpectedExecution instances")

        request_id = execution.request_id

        if request_id in expected_by_id:
            raise ValueError("Duplicate expected request identifier")

        expected_by_id[request_id] = execution

    observed_by_id: dict[str, list[ExecutionTelemetry]] = {}

    observed_records = 0

    for event in observed:
        if not isinstance(event, ExecutionTelemetry):
            raise TypeError("Observed records must be ExecutionTelemetry instances")

        observed_records += 1

        observed_by_id.setdefault(event.request_id, []).append(event)

    expected_ids = set(expected_by_id)
    observed_ids = set(observed_by_id)

    missing_ids = expected_ids - observed_ids
    unexpected_ids = observed_ids - expected_ids

    duplicate_ids = {
        request_id for request_id, records in observed_by_id.items() if len(records) > 1
    }

    matched_requests = 0

    identity_mismatches: list[ExecutionIdentityMismatch] = []

    shared_ids = expected_ids & observed_ids

    for request_id in sorted(shared_ids):
        if request_id in duplicate_ids:
            continue

        expected_execution = expected_by_id[request_id]
        observed_event = observed_by_id[request_id][0]

        observed_identity = ExpectedExecution(
            request_id=observed_event.request_id,
            provider=observed_event.provider,
            model=observed_event.model,
        )

        if (
            expected_execution.provider != observed_identity.provider
            or expected_execution.model != observed_identity.model
        ):
            identity_mismatches.append(
                ExecutionIdentityMismatch(
                    expected=expected_execution,
                    observed=observed_identity,
                )
            )
            continue

        matched_requests += 1

    return TelemetryCompletenessReport(
        expected_requests=len(expected_by_id),
        observed_records=observed_records,
        unique_observed_requests=len(observed_by_id),
        matched_requests=matched_requests,
        missing_request_ids=tuple(sorted(missing_ids)),
        unexpected_request_ids=tuple(sorted(unexpected_ids)),
        duplicate_request_ids=tuple(sorted(duplicate_ids)),
        identity_mismatches=tuple(identity_mismatches),
    )
