from backend.migrations._sqlrun import run_sql_file


revision = "0015_bim_twin_v2"
down_revision = "0014_professional_validation_records"
branch_labels = None
depends_on = None


def upgrade():
    run_sql_file("migrations/sql/20261215_015_bim_twin_v2.sql")


def downgrade():
    raise RuntimeError("downgrade no soportado (migraciones SQL forward-only)")
