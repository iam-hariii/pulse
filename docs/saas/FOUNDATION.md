# Pulse SaaS Foundation

## Status

- Milestone: B01
- Application version: 1.5.0-dev
- Development branch: feat/saas-foundation
- Product maturity: Development foundation

## 1. Business Objective

Evolve Pulse from a standalone revenue intelligence platform
into a multi-tenant B2B SaaS product capable of supporting
multiple customer organizations, secure data integrations,
and continuous revenue protection.

## 2. Architecture

Pulse SaaS introduces a modular application layer while
preserving the existing Pulse V1 intelligence engine.

```text
Customer Applications
         |
         v
    FastAPI Layer
         |
         v
 Application Services
         |
         v
     SQLAlchemy
         |
         v
    PostgreSQL 17
```

Future modules will integrate customer identity, external
business platforms, event processing, revenue intelligence,
and operational dashboards.

## 3. Technology Decisions

| Component | Technology |
|---|---|
| Application runtime | Python 3.11 |
| API framework | FastAPI |
| ASGI server | Uvicorn |
| Database | PostgreSQL 17 |
| ORM | SQLAlchemy 2.0 |
| Database driver | Psycopg 3 |
| Schema management | Alembic |
| Configuration | Pydantic Settings |
| Containerization | Docker |
| Testing | Pytest |
| Code quality | Ruff |
| Continuous integration | GitHub Actions |

## 4. Architectural Decisions

### ADR-001: Modular Monolith

Use a modular monolith initially to reduce operational
complexity while establishing explicit domain boundaries.

Independent services may be introduced when workload
characteristics justify distributed deployment.

### ADR-002: PostgreSQL

Use PostgreSQL for transactional integrity, relational
constraints, concurrent access, and future row-level
security enforcement.

### ADR-003: Backward Compatibility

Preserve Pulse V1 functionality and its existing regression
suite while introducing SaaS-specific functionality.

### ADR-004: Containerized Development

Use Linux containers for reproducible SaaS development
and integration testing across host environments.

### ADR-005: Version-Controlled Schema

Use Alembic migrations instead of unmanaged runtime
schema creation.

## 5. Identity Data Model

### Organizations

Represents customer organization boundaries.

Supported statuses:

- active
- suspended
- archived

### Users

Represents application identities.

External identities are uniquely identified by the
combination of identity issuer and identity subject.

### Memberships

Associates users with organizations.

Supported roles:

- owner
- admin
- analyst
- viewer

The schema prevents duplicate organization memberships
and enforces referential integrity.

These models establish the foundation for authorization.
They do not yet enforce tenant isolation.

## 6. Reliability

Implemented capabilities:

- Database connection pooling
- Connection pre-ping
- Configurable connection timeouts
- Transaction rollback on dependency exceptions
- Application lifecycle management
- Database engine disposal
- Liveness endpoint
- Readiness endpoint
- Database failure handling

### Health Endpoints

GET /health

Reports application liveness.

GET /ready

Reports database connectivity readiness.

Returns HTTP 503 when the database is unavailable.

## 7. Security Foundation

Implemented controls:

- Masked database configuration values
- Hidden SQL statement parameters
- Non-root container execution
- Environment-based configuration
- Database integrity constraints
- Separate integration test database
- Read-only GitHub Actions permissions

Production authentication, authorization, tenant isolation,
and secret management remain future milestones.

## 8. Database Migration

Initial revision:

6097f93d86ee

Tables:

- organizations
- users
- memberships
- alembic_version

Validated operations:

- Initial schema creation
- Migration upgrade
- Migration downgrade
- Schema reconstruction
- Schema drift detection

Downgrade validation is performed against an isolated
test database because it removes application tables.

## 9. Verification Evidence

| Suite | Result |
|---|---|
| Pulse V1 regression | 1086 passed |
| SaaS configuration | 5 passed |
| SaaS database integration | 15 passed |
| SaaS API reliability | 11 passed |
| Total | 1117 passed |

These results represent local development verification.

Remote CI verification is tracked through GitHub Actions.

## 10. Known Limitations

- Authentication is not implemented.
- Role-based authorization is not enforced.
- PostgreSQL row-level security is not implemented.
- Customer integrations are not implemented.
- Production cloud deployment is pending.
- No real customer data is processed.
- Dependency versions are not fully locked.
- The development container includes testing tools.
- Starlette TestClient emits a dependency deprecation warning.
- Readiness currently verifies connectivity, not schema revision.

The foundation is not approved for production customer use.

## 11. Next Milestone

B02: Secure Identity and Multi-Tenancy

- External identity provider integration
- JWT validation
- Organization context resolution
- Role-based access control
- PostgreSQL row-level security
- Least-privilege database roles
- Cross-tenant access prevention
- Authorization integration tests
- Security audit events