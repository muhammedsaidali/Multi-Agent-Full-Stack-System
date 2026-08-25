"""Repository for workspaces, owners, and memberships."""

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from packages.domain import (
    DuplicateEntityError,
    EntityNotFoundError,
    User,
    Workspace,
    WorkspaceAccessError,
    WorkspaceMember,
    WorkspaceRole,
)

_ROLE_RANK = {
    WorkspaceRole.VIEWER: 0,
    WorkspaceRole.MEMBER: 1,
    WorkspaceRole.ADMIN: 2,
    WorkspaceRole.OWNER: 3,
}


def _workspace_name(value: str) -> str:
    normalized = value.strip()
    if not normalized:
        raise ValueError("workspace name must not be empty")
    return normalized


class WorkspaceRepository:
    """Persist workspaces while enforcing membership at every lookup boundary."""

    def __init__(self, session: Session) -> None:
        self._session = session

    def create_with_owner(self, *, owner_user_id: UUID, name: str) -> Workspace:
        """Create a workspace and its owner membership in one transaction."""

        owner = self._session.scalar(
            select(User).where(User.id == owner_user_id, User.is_active.is_(True))
        )
        if owner is None:
            raise EntityNotFoundError("owner user")
        workspace = Workspace(owner_user_id=owner.id, name=_workspace_name(name))
        self._session.add(workspace)
        self._session.flush()
        self._session.add(
            WorkspaceMember(
                workspace_id=workspace.id,
                user_id=owner.id,
                role=WorkspaceRole.OWNER,
            )
        )
        self._session.flush()
        return workspace

    def add_member(
        self,
        *,
        workspace_id: UUID,
        user_id: UUID,
        role: WorkspaceRole = WorkspaceRole.MEMBER,
    ) -> WorkspaceMember:
        """Add an existing user with a non-owner workspace role."""

        self.get(workspace_id)
        if role is WorkspaceRole.OWNER:
            raise ValueError("owner membership is created with the workspace")
        user = self._session.scalar(
            select(User).where(User.id == user_id, User.is_active.is_(True))
        )
        if user is None:
            raise EntityNotFoundError("user")
        membership = WorkspaceMember(
            workspace_id=workspace_id,
            user_id=user_id,
            role=role,
        )
        self._session.add(membership)
        try:
            self._session.flush()
        except IntegrityError as error:
            raise DuplicateEntityError("workspace membership") from error
        return membership

    def get(self, workspace_id: UUID, *, include_deleted: bool = False) -> Workspace:
        """Return one workspace, excluding soft-deleted records by default."""

        statement = select(Workspace).where(Workspace.id == workspace_id)
        if not include_deleted:
            statement = statement.where(Workspace.deleted_at.is_(None))
        workspace = self._session.scalar(statement)
        if workspace is None:
            raise EntityNotFoundError("workspace")
        return workspace

    def get_for_user(self, *, workspace_id: UUID, user_id: UUID) -> Workspace:
        """Return a workspace only when the requesting user is a member."""

        workspace = self.get(workspace_id)
        membership = self._session.scalar(
            select(WorkspaceMember).where(
                WorkspaceMember.workspace_id == workspace_id,
                WorkspaceMember.user_id == user_id,
            )
        )
        if membership is None:
            raise WorkspaceAccessError
        return workspace

    def list_for_user(self, user_id: UUID) -> list[Workspace]:
        """List only active workspaces where the user has membership."""

        statement = (
            select(Workspace)
            .join(WorkspaceMember, WorkspaceMember.workspace_id == Workspace.id)
            .where(
                WorkspaceMember.user_id == user_id,
                Workspace.deleted_at.is_(None),
            )
            .order_by(Workspace.created_at, Workspace.id)
        )
        return list(self._session.scalars(statement))

    def get_membership(self, *, workspace_id: UUID, user_id: UUID) -> WorkspaceMember:
        """Return one membership or a stable access failure."""

        membership = self._session.scalar(
            select(WorkspaceMember).where(
                WorkspaceMember.workspace_id == workspace_id,
                WorkspaceMember.user_id == user_id,
            )
        )
        if membership is None:
            raise WorkspaceAccessError
        return membership

    def require_role(
        self,
        *,
        workspace_id: UUID,
        user_id: UUID,
        minimum_role: WorkspaceRole,
    ) -> WorkspaceMember:
        """Return membership only when its role meets the required authority."""

        self.get(workspace_id)
        membership = self.get_membership(workspace_id=workspace_id, user_id=user_id)
        if _ROLE_RANK[membership.role] < _ROLE_RANK[minimum_role]:
            raise WorkspaceAccessError
        return membership
