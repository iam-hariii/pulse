from uuid import UUID, uuid4

import pytest
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from pulse.saas.identity.models import Membership, User
from pulse.saas.tenants.models import Organization


def create_organization(session, **overrides):
    values = {
        "name": "Test Commerce",
        "slug": f"test-{uuid4().hex}",
    }

    values.update(overrides)

    organization = Organization(**values)
    session.add(organization)
    session.flush()

    return organization


def create_user(session, **overrides):
    values = {
        "email": f"{uuid4().hex}@example.com",
        "display_name": "Test User",
        "identity_issuer": "https://identity.example.com",
        "identity_subject": uuid4().hex,
    }

    values.update(overrides)

    user = User(**values)
    session.add(user)
    session.flush()

    return user


def create_membership(session, organization, user, **overrides):
    values = {
        "organization_id": organization.id,
        "user_id": user.id,
        "role": "owner",
    }

    values.update(overrides)

    membership = Membership(**values)
    session.add(membership)
    session.flush()

    return membership


def assert_constraint(error, expected_name):
    assert error.value.orig.diag.constraint_name == expected_name


def test_create_organization(db_session):
    organization = create_organization(db_session)

    assert isinstance(organization.id, UUID)
    assert organization.status == "active"
    assert organization.created_at is not None
    assert organization.created_at.utcoffset() is not None
    assert organization.updated_at is not None


def test_create_user(db_session):
    user = create_user(db_session)

    assert isinstance(user.id, UUID)
    assert user.is_active is True


def test_create_membership(db_session):
    organization = create_organization(db_session)
    user = create_user(db_session)

    membership = create_membership(
        db_session,
        organization,
        user,
    )

    assert membership.organization_id == organization.id
    assert membership.user_id == user.id
    assert membership.role == "owner"


def test_duplicate_organization_slug(db_session):
    organization = create_organization(db_session)

    with pytest.raises(IntegrityError) as error:
        create_organization(
            db_session,
            slug=organization.slug,
        )

    assert_constraint(error, "uq_organizations_slug")


def test_duplicate_external_identity(db_session):
    user = create_user(db_session)

    with pytest.raises(IntegrityError) as error:
        create_user(
            db_session,
            identity_issuer=user.identity_issuer,
            identity_subject=user.identity_subject,
        )

    assert_constraint(error, "uq_users_external_identity")


def test_duplicate_membership(db_session):
    organization = create_organization(db_session)
    user = create_user(db_session)

    create_membership(db_session, organization, user)

    with pytest.raises(IntegrityError) as error:
        create_membership(db_session, organization, user)

    assert_constraint(
        error,
        "uq_memberships_organization_user",
    )


def test_invalid_organization_status(db_session):
    with pytest.raises(IntegrityError) as error:
        create_organization(
            db_session,
            status="invalid",
        )

    assert_constraint(
        error,
        "ck_organizations_valid_status",
    )


def test_invalid_membership_role(db_session):
    organization = create_organization(db_session)
    user = create_user(db_session)

    with pytest.raises(IntegrityError) as error:
        create_membership(
            db_session,
            organization,
            user,
            role="superuser",
        )

    assert_constraint(
        error,
        "ck_memberships_valid_role",
    )


def test_invalid_organization_reference(db_session):
    organization = create_organization(db_session)
    user = create_user(db_session)

    with pytest.raises(IntegrityError) as error:
        create_membership(
            db_session,
            organization,
            user,
            organization_id=uuid4(),
        )

    assert_constraint(
        error,
        "fk_memberships_organization_id_organizations",
    )


def test_invalid_user_reference(db_session):
    organization = create_organization(db_session)
    user = create_user(db_session)

    with pytest.raises(IntegrityError) as error:
        create_membership(
            db_session,
            organization,
            user,
            user_id=uuid4(),
        )

    assert_constraint(
        error,
        "fk_memberships_user_id_users",
    )


def test_organization_cascade_delete(db_session):
    organization = create_organization(db_session)
    user = create_user(db_session)

    create_membership(db_session, organization, user)

    organization_id = organization.id

    db_session.delete(organization)
    db_session.flush()

    count = db_session.scalar(
        select(func.count())
        .select_from(Membership)
        .where(Membership.organization_id == organization_id)
    )

    assert count == 0


def test_user_cascade_delete(db_session):
    organization = create_organization(db_session)
    user = create_user(db_session)

    create_membership(db_session, organization, user)

    user_id = user.id

    db_session.delete(user)
    db_session.flush()

    count = db_session.scalar(
        select(func.count()).select_from(Membership).where(Membership.user_id == user_id)
    )

    assert count == 0


def test_transaction_rollback(db_session):
    organization = create_organization(db_session)
    organization_id = organization.id

    db_session.rollback()

    assert db_session.get(Organization, organization_id) is None


def test_user_can_join_multiple_organizations(db_session):
    first = create_organization(db_session)
    second = create_organization(db_session)
    user = create_user(db_session)

    create_membership(
        db_session,
        first,
        user,
        role="owner",
    )

    create_membership(
        db_session,
        second,
        user,
        role="viewer",
    )

    count = db_session.scalar(
        select(func.count()).select_from(Membership).where(Membership.user_id == user.id)
    )

    assert count == 2


def test_default_membership_role(db_session):
    organization = create_organization(db_session)
    user = create_user(db_session)

    membership = Membership(
        organization_id=organization.id,
        user_id=user.id,
    )

    db_session.add(membership)
    db_session.flush()

    assert membership.role == "viewer"
