"""Infrastructure regression test — ApiFunction DynamoDB permissions.

Recovery approval submits a ``TransactWriteItems`` request containing a
``ConditionCheck`` action (the dropped-participant status guard in
``DynamoUnitOfWork``). DynamoDB requires the ``dynamodb:ConditionCheckItem``
IAM action for that — without it the transaction fails with
``AccessDeniedException`` and the API returns HTTP 500. This test pins
the SAM template grant so the permission cannot silently regress.
"""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml

REPO_ROOT = Path(__file__).resolve().parents[2]
TEMPLATE = REPO_ROOT / "infra" / "sam" / "template.yaml"


class _CfnLoader(yaml.SafeLoader):
    """SafeLoader that tolerates CloudFormation intrinsic tags."""


def _construct_unknown(loader, _tag_suffix, node):
    if isinstance(node, yaml.MappingNode):
        return loader.construct_mapping(node, deep=True)
    if isinstance(node, yaml.SequenceNode):
        return loader.construct_sequence(node, deep=True)
    return loader.construct_scalar(node)


_CfnLoader.add_multi_constructor("!", _construct_unknown)


@pytest.fixture(scope="module")
def template():
    return yaml.load(TEMPLATE.read_text(encoding="utf-8"), Loader=_CfnLoader)


def _policies(template) -> list:
    fn = template["Resources"]["ApiFunction"]
    assert fn["Type"] == "AWS::Serverless::Function"
    return fn["Properties"]["Policies"]


def _statements(policies: list):
    for policy in policies:
        yield from policy["Statement"]


def _as_list(value) -> list:
    return value if isinstance(value, list) else [value]


def _condition_check_grants(template) -> list[dict]:
    return [
        stmt
        for stmt in _statements(_policies(template))
        if "dynamodb:ConditionCheckItem" in _as_list(stmt.get("Action", []))
    ]


def test_api_function_role_allows_condition_check_on_participants(template):
    grants = _condition_check_grants(template)
    assert grants, (
        "ApiFunction has no dynamodb:ConditionCheckItem grant — "
        "recovery approval transactions will fail with AccessDenied"
    )
    for stmt in grants:
        assert stmt["Effect"] == "Allow"
        # Least privilege: recovery approval only ConditionChecks the
        # dropped participant's row on the Participants table.
        assert _as_list(stmt["Resource"]) == ["ParticipantsTable.Arn"]


def test_condition_check_not_broadened_to_all_tables(template):
    """The action must not leak into the shared multi-table statement —
    it is granted by a dedicated ParticipantsTable-only statement."""
    broad = [
        stmt
        for stmt in _statements(_policies(template))
        if "dynamodb:ConditionCheckItem" in _as_list(stmt.get("Action", []))
        and len(_as_list(stmt.get("Resource", []))) != 1
    ]
    assert not broad
