from backend.migrations._sqlrun import run_sql_file

revision = "0018_professional_identity_tsa"
down_revision = "0017_professional_validation_crypto"
branch_labels = None
depends_on = None


def upgrade():
    run_sql_file("migrations/sql/20261219_018_professional_identity_tsa.sql")


def downgrade():
    raise RuntimeError("downgrade no soportado (migraciones SQL forward-only)")
