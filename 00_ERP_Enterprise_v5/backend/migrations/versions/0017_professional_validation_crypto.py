from backend.migrations._sqlrun import run_sql_file

revision = "0017_professional_validation_crypto"
down_revision = "0016_structural_design_v2"
branch_labels = None
depends_on = None


def upgrade():
    run_sql_file("migrations/sql/20261218_017_professional_validation_crypto.sql")


def downgrade():
    raise RuntimeError("downgrade no soportado (migraciones SQL forward-only)")
