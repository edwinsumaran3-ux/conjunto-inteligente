from backend.migrations._sqlrun import run_sql_file

revision = "0019_structural_proposal_workflow"
down_revision = "0018_professional_identity_tsa"
branch_labels = None
depends_on = None


def upgrade():
    run_sql_file("migrations/sql/20261219_019_structural_proposal_workflow.sql")


def downgrade():
    raise RuntimeError("downgrade no soportado (migraciones SQL forward-only)")
