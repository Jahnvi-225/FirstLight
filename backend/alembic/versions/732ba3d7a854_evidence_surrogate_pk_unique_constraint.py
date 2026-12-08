"""evidence surrogate pk + unique constraint

Revision ID: 732ba3d7a854
Revises: 3b8ade8ccdd8
Create Date: 2026-12-08 20:05:44.313654

"""
from alembic import op
import sqlalchemy as sa


revision = '732ba3d7a854'
down_revision = '3b8ade8ccdd8'
branch_labels = None
depends_on = None


def upgrade() -> None:
    # move PK from agent evidence `id` to surrogate `row_id` (identity).
    # Table is empty at migration time in practice; row_id is added as IDENTITY.
    op.drop_constraint('investigation_evidence_pkey', 'investigation_evidence', type_='primary')
    op.add_column('investigation_evidence',
                  sa.Column('row_id', sa.Integer(), sa.Identity(), nullable=False))
    op.create_primary_key('investigation_evidence_pkey', 'investigation_evidence', ['row_id'])
    op.create_index(op.f('ix_investigation_evidence_id'), 'investigation_evidence', ['id'], unique=False)
    op.create_unique_constraint('uq_evidence_inv_id', 'investigation_evidence', ['investigation_id', 'id'])


def downgrade() -> None:
    op.drop_constraint('uq_evidence_inv_id', 'investigation_evidence', type_='unique')
    op.drop_index(op.f('ix_investigation_evidence_id'), table_name='investigation_evidence')
    op.drop_constraint('investigation_evidence_pkey', 'investigation_evidence', type_='primary')
    op.drop_column('investigation_evidence', 'row_id')
    op.create_primary_key('investigation_evidence_pkey', 'investigation_evidence', ['id'])
