from uuid import UUID

from sqlalchemy import Boolean, ForeignKey, Text
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column

from pde_operator.db.models.base import Base


class RunOutput(Base):
    __tablename__ = "run_outputs"

    run_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("runs.id", ondelete="CASCADE"),
        primary_key=True,
    )
    params_yaml: Mapped[str | None] = mapped_column(Text)
    params_secure_yaml: Mapped[str | None] = mapped_column(Text)
    has_output_files: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="false")
