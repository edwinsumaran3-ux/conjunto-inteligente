from backend.migrations._sqlrun import run_sql_file

revision = "0014_professional_validation_records"
down_revision = "0013_maintenance_operations"
branch_labels = None
depends_on = None


def upgrade():
    run_sql_file("migrations/sql/20261215_014_professional_validation_records.sql")


def downgrade():
    raise RuntimeError("downgrade no soportado (migraciones SQL forward-only)")
