package grpcsvc

import (
	"context"
	"errors"
	"fmt"
	"strings"
	"time"

	"github.com/google/uuid"
	"google.golang.org/grpc/codes"
	"google.golang.org/grpc/status"
	"google.golang.org/protobuf/proto"
	"google.golang.org/protobuf/types/known/timestamppb"

	"voice/backend/role/internal/authctx"
	"voice/backend/role/internal/memberauthority"
	"voice/backend/role/internal/store"
	"voice/backend/role/permissions"

	rolev1 "voice.app/voice/role/v1"
)

func parseUUIDField(field, raw string) (uuid.UUID, error) {
	raw = strings.TrimSpace(raw)
	if raw == "" {
		return uuid.Nil, status.Errorf(codes.InvalidArgument, "%s is required", field)
	}
	id, err := uuid.Parse(raw)
	if err != nil {
		return uuid.Nil, status.Errorf(codes.InvalidArgument, "invalid %s", field)
	}
	return id, nil
}

func roleRowToProto(r *store.RoleRow) *rolev1.Role {
	if r == nil {
		return nil
	}
	out := &rolev1.Role{
		Id:              r.ID.String(),
		SpaceId:         r.SpaceID.String(),
		Name:            r.Name,
		Color:           r.Color,
		PermissionsMask: r.PermissionsMask,
		IsMentionable:   r.IsMentionable,
		Position:        r.Position,
		Managed:         r.Managed,
		CreatedAt:       timestamppb.New(r.CreatedAt),
	}
	if r.CreatedByProfileID != nil && *r.CreatedByProfileID != uuid.Nil {
		id := r.CreatedByProfileID.String()
		out.CreatedByProfileId = &id
	}
	return out
}

func (s *RoleGRPC) bootstrapSpaceRoles(ctx context.Context, req *rolev1.BootstrapSpaceRolesRequest) (*rolev1.BootstrapSpaceRolesResponse, error) {
	if s == nil || s.Store == nil {
		return nil, status.Error(codes.FailedPrecondition, "role persistence not configured")
	}
	spaceID, err := parseUUIDField("space_id", req.GetSpaceId())
	if err != nil {
		return nil, err
	}
	ownerID, err := parseUUIDField("owner_profile_id", req.GetOwnerProfileId())
	if err != nil {
		return nil, err
	}
	createdRoles, err := s.Store.BootstrapSpaceRolesWithCreatedSystemRoles(ctx, spaceID, ownerID)
	if err != nil {
		return nil, status.Error(codes.Internal, err.Error())
	}
	if s.Events != nil {
		for _, r := range createdRoles {
			_ = s.Events.PublishRoleCreated(ctx, spaceID.String(), r.ID.String(), r.Name)
		}
	}
	return &rolev1.BootstrapSpaceRolesResponse{}, nil
}

func (s *RoleGRPC) listRoles(ctx context.Context, req *rolev1.ListRolesRequest) (*rolev1.ListRolesResponse, error) {
	if s == nil || s.Store == nil {
		return nil, status.Error(codes.FailedPrecondition, "role persistence not configured")
	}
	spaceID, err := parseUUIDField("space_id", req.GetSpaceId())
	if err != nil {
		return nil, err
	}
	rows, err := s.Store.ListRoles(ctx, spaceID)
	if err != nil {
		return nil, status.Error(codes.Internal, err.Error())
	}
	out := make([]*rolev1.Role, 0, len(rows))
	for i := range rows {
		out = append(out, roleRowToProto(&rows[i]))
	}
	return &rolev1.ListRolesResponse{RoleList: &rolev1.RoleList{Roles: out}}, nil
}

func (s *RoleGRPC) createRole(ctx context.Context, req *rolev1.CreateRoleRequest) (*rolev1.CreateRoleResponse, error) {
	if s == nil || s.Store == nil {
		return nil, status.Error(codes.FailedPrecondition, "role persistence not configured")
	}
	actor, ok := authctx.ProfileID(ctx)
	if !ok {
		return nil, status.Error(codes.Unauthenticated, "missing profile")
	}
	spaceID, err := parseUUIDField("space_id", req.GetSpaceId())
	if err != nil {
		return nil, err
	}
	if err := s.requireManageRoles(ctx, spaceID, actor); err != nil {
		return nil, err
	}
	name := strings.TrimSpace(req.GetName())
	if name == "" {
		return nil, status.Error(codes.InvalidArgument, "name is required")
	}
	can, err := s.Store.CanCreateRole(ctx, spaceID, actor, req.GetPosition())
	if err != nil {
		return nil, status.Error(codes.Internal, err.Error())
	}
	if !can {
		return nil, status.Error(codes.PermissionDenied, "cannot create role at or above your hierarchy")
	}
	row, err := s.Store.CreateCustomRole(ctx, spaceID, name, req.GetPermissionsMask(), req.GetPosition(), &actor)
	if err != nil {
		return nil, status.Error(codes.Internal, err.Error())
	}
	if s.Events != nil {
		_ = s.Events.PublishRoleCreated(ctx, spaceID.String(), row.ID.String(), row.Name)
	}
	return &rolev1.CreateRoleResponse{Role: roleRowToProto(row)}, nil
}

func (s *RoleGRPC) assignRole(ctx context.Context, req *rolev1.AssignRoleRequest) (*rolev1.AssignRoleResponse, error) {
	if s == nil || s.Store == nil {
		return nil, status.Error(codes.FailedPrecondition, "role persistence not configured")
	}
	actor, ok := authctx.ProfileID(ctx)
	if !ok {
		return nil, status.Error(codes.Unauthenticated, "missing profile")
	}
	spaceID, err := parseUUIDField("space_id", req.GetSpaceId())
	if err != nil {
		return nil, err
	}
	profileID, err := parseUUIDField("profile_id", req.GetProfileId())
	if err != nil {
		return nil, err
	}
	roleID, err := parseUUIDField("role_id", req.GetRoleId())
	if err != nil {
		return nil, err
	}
	role, err := s.Store.GetRoleByIDInSpace(ctx, spaceID, roleID)
	if err != nil {
		return nil, ordinaryStoreError(err)
	}
	if role == nil {
		return nil, status.Error(codes.NotFound, "role not found")
	}
	if role.Name == permissions.RoleOwner {
		return nil, status.Error(codes.PermissionDenied, "Owner role requires the ownership transfer lifecycle")
	}
	can, err := s.Store.CanManageRole(ctx, spaceID, actor, roleID)
	if err != nil {
		return nil, ordinaryStoreError(err)
	}
	if !can {
		return nil, status.Error(codes.PermissionDenied, "cannot assign this role")
	}
	native, err := s.Store.NativeMembershipRequired(ctx)
	if err != nil {
		return nil, ordinaryStoreError(err)
	}
	if native {
		// ROLE-MUTATION-OPERATION-v1 c5 / ROLE-LEGACY-SAME-CORE-v1: the legacy
		// three-field compatibility wire invokes the SAME qualified durable
		// core with a receiver-owned operation ID. Never ACK an unresolved raw
		// tuple while that core is available.
		if err := s.assignNativeMemberRole(ctx, spaceID, profileID, roleID); err != nil {
			return nil, nativeRoleMutationError(ctx, err)
		}
	} else if err := s.Store.AssignMemberRole(ctx, spaceID, profileID, roleID, actor); err != nil {
		return nil, ordinaryStoreError(err)
	}
	if s.Events != nil {
		_ = s.Events.PublishRoleAssigned(ctx, spaceID.String(), profileID.String(), roleID.String())
	}
	return &rolev1.AssignRoleResponse{}, nil
}

func (s *RoleGRPC) revokeRole(ctx context.Context, req *rolev1.RevokeRoleRequest) (*rolev1.RevokeRoleResponse, error) {
	if s == nil || s.Store == nil {
		return nil, status.Error(codes.FailedPrecondition, "role persistence not configured")
	}
	actor, ok := authctx.ProfileID(ctx)
	if !ok {
		return nil, status.Error(codes.Unauthenticated, "missing profile")
	}
	spaceID, err := parseUUIDField("space_id", req.GetSpaceId())
	if err != nil {
		return nil, err
	}
	profileID, err := parseUUIDField("profile_id", req.GetProfileId())
	if err != nil {
		return nil, err
	}
	roleID, err := parseUUIDField("role_id", req.GetRoleId())
	if err != nil {
		return nil, err
	}
	role, err := s.Store.GetRoleByIDInSpace(ctx, spaceID, roleID)
	if err != nil {
		return nil, ordinaryStoreError(err)
	}
	if role == nil {
		return nil, status.Error(codes.NotFound, "role not found")
	}
	if role.Name == permissions.RoleOwner {
		return nil, status.Error(codes.PermissionDenied, "Owner role requires the ownership transfer lifecycle")
	}
	can, err := s.Store.CanManageRole(ctx, spaceID, actor, roleID)
	if err != nil {
		return nil, ordinaryStoreError(err)
	}
	if !can {
		return nil, status.Error(codes.PermissionDenied, "cannot revoke this role")
	}
	native, err := s.Store.NativeMembershipRequired(ctx)
	if err != nil {
		return nil, ordinaryStoreError(err)
	}
	if native {
		// ROLE-LEGACY-SAME-CORE-v1: finite whole-role revoke through the SAME
		// qualified durable core; the legacy wire keeps its empty success.
		if err := s.revokeNativeMemberRole(ctx, spaceID, profileID, roleID); err != nil {
			return nil, nativeRoleMutationError(ctx, err)
		}
	} else if err := s.Store.RevokeMemberRole(ctx, spaceID, profileID, roleID); err != nil {
		return nil, ordinaryStoreError(err)
	}
	if s.Events != nil {
		_ = s.Events.PublishRoleRevoked(ctx, spaceID.String(), profileID.String(), roleID.String())
	}
	return &rolev1.RevokeRoleResponse{}, nil
}

// assignNativeMemberRole and revokeNativeMemberRole supply the receiver-owned
// operation identities the three-field wire cannot carry. The coordinator has
// already collected the target's fresh protected observation; the store core
// rechecks it under the Space lock and publishes typed provenance atomically
// with the immutable audit request.
func (s *RoleGRPC) assignNativeMemberRole(ctx context.Context, space, target, role uuid.UUID) error {
	observation, ok := memberauthority.FromContext(ctx, space.String(), target.String())
	if !ok || !observation.Available(time.Now()) {
		return store.ErrScopeUnavailable
	}
	request, err := proto.Marshal(&rolev1.AssignRoleRequest{SpaceId: space.String(), ProfileId: target.String(), RoleId: role.String()})
	if err != nil {
		return fmt.Errorf("%w: %w", store.ErrScopeUnavailable, err)
	}
	return s.Store.AssignQualifiedMemberRole(ctx, store.MemberRoleOperation{SpaceID: space, ProfileID: target, RoleID: role, OperationID: uuid.New(), AuditEventID: uuid.New(), RequestBytes: request}, observation)
}

func (s *RoleGRPC) revokeNativeMemberRole(ctx context.Context, space, target, role uuid.UUID) error {
	observation, ok := memberauthority.FromContext(ctx, space.String(), target.String())
	if !ok || !observation.Available(time.Now()) {
		return store.ErrScopeUnavailable
	}
	request, err := proto.Marshal(&rolev1.RevokeRoleRequest{SpaceId: space.String(), ProfileId: target.String(), RoleId: role.String()})
	if err != nil {
		return fmt.Errorf("%w: %w", store.ErrScopeUnavailable, err)
	}
	return s.Store.RevokeQualifiedMemberRole(ctx, store.MemberRoleOperation{SpaceID: space, ProfileID: target, RoleID: role, OperationID: uuid.New(), AuditEventID: uuid.New(), RequestBytes: request}, observation)
}

func nativeRoleMutationError(ctx context.Context, err error) error {
	if ctx.Err() != nil {
		return status.FromContextError(ctx.Err()).Err()
	}
	if errors.Is(err, store.ErrRoleOperationConflict) {
		return status.Error(codes.AlreadyExists, "role_operation_conflict")
	}
	if errors.Is(err, store.ErrOrdinaryBindingRequired) {
		return status.Error(codes.FailedPrecondition, "ordinary_membership_binding_required")
	}
	if errors.Is(err, store.ErrSpaceFrozen) || errors.Is(err, store.ErrSpaceRetired) || errors.Is(err, store.ErrScopeUnavailable) {
		return status.Error(codes.Unavailable, err.Error())
	}
	return status.Error(codes.Internal, err.Error())
}

func (s *RoleGRPC) getMemberRoles(ctx context.Context, req *rolev1.GetMemberRolesRequest) (*rolev1.GetMemberRolesResponse, error) {
	if s == nil || s.Store == nil {
		return nil, status.Error(codes.FailedPrecondition, "role persistence not configured")
	}
	spaceID, err := parseUUIDField("space_id", req.GetSpaceId())
	if err != nil {
		return nil, err
	}
	profileID, err := parseUUIDField("profile_id", req.GetProfileId())
	if err != nil {
		return nil, err
	}
	rows, err := s.Store.GetMemberRoles(ctx, spaceID, profileID)
	if err != nil {
		return nil, ordinaryStoreError(err)
	}
	out := make([]*rolev1.Role, 0, len(rows))
	for i := range rows {
		out = append(out, roleRowToProto(&rows[i]))
	}
	return &rolev1.GetMemberRolesResponse{RoleList: &rolev1.RoleList{Roles: out}}, nil
}

func (s *RoleGRPC) checkPermission(ctx context.Context, req *rolev1.CheckPermissionRequest) (*rolev1.CheckPermissionResponse, error) {
	if s == nil || s.Store == nil {
		return nil, status.Error(codes.FailedPrecondition, "role persistence not configured")
	}
	spaceID, err := parseUUIDField("space_id", req.GetSpaceId())
	if err != nil {
		return nil, err
	}
	profileID, err := parseUUIDField("profile_id", req.GetProfileId())
	if err != nil {
		return nil, err
	}
	var chatID, voiceRoomID *uuid.UUID
	if req.GetChat() != nil && strings.TrimSpace(req.GetChat().GetId()) != "" {
		id, err := parseUUIDField("chat_id", req.GetChat().GetId())
		if err != nil {
			return nil, err
		}
		chatID = &id
	}
	if req.VoiceRoomId != nil && strings.TrimSpace(req.GetVoiceRoomId()) != "" {
		id, err := parseUUIDField("voice_room_id", req.GetVoiceRoomId())
		if err != nil {
			return nil, err
		}
		voiceRoomID = &id
	}
	mask, err := s.Store.GetEffectiveMask(ctx, spaceID, profileID, chatID, voiceRoomID)
	if err != nil {
		return nil, ordinaryStoreError(err)
	}
	allowed, err := permissions.HasPermission(mask, req.GetPermissionName())
	if err != nil {
		return nil, status.Error(codes.InvalidArgument, err.Error())
	}
	return &rolev1.CheckPermissionResponse{Allowed: allowed}, nil
}

func (s *RoleGRPC) setChatOverride(ctx context.Context, req *rolev1.SetChatOverrideRequest) (*rolev1.SetChatOverrideResponse, error) {
	if s == nil || s.Store == nil {
		return nil, status.Error(codes.FailedPrecondition, "role persistence not configured")
	}
	actor, ok := authctx.ProfileID(ctx)
	if !ok {
		return nil, status.Error(codes.Unauthenticated, "missing profile")
	}
	spaceID, err := parseUUIDField("space_id", req.GetSpaceId())
	if err != nil {
		return nil, err
	}
	if err := s.requireManageRoles(ctx, spaceID, actor); err != nil {
		return nil, err
	}
	if req.GetChat() == nil || strings.TrimSpace(req.GetChat().GetId()) == "" {
		return nil, status.Error(codes.InvalidArgument, "chat is required")
	}
	chatID, err := parseUUIDField("chat_id", req.GetChat().GetId())
	if err != nil {
		return nil, err
	}
	roleID, err := parseUUIDField("role_id", req.GetRoleId())
	if err != nil {
		return nil, err
	}
	row, err := s.Store.GetRoleByIDInSpace(ctx, spaceID, roleID)
	if err != nil {
		return nil, ordinaryStoreError(err)
	}
	if row == nil {
		return nil, status.Error(codes.NotFound, "role not found")
	}
	if err := s.Store.SetChatOverride(ctx, chatID, roleID, req.GetAllowMask(), req.GetDenyMask()); err != nil {
		return nil, ordinaryStoreError(err)
	}
	if s.Events != nil {
		_ = s.Events.PublishChatOverrideSet(ctx, spaceID.String(), chatID.String(), roleID.String())
	}
	return &rolev1.SetChatOverrideResponse{}, nil
}

func (s *RoleGRPC) getEffectivePermissions(ctx context.Context, req *rolev1.GetEffectivePermissionsRequest) (*rolev1.GetEffectivePermissionsResponse, error) {
	if s == nil || s.Store == nil {
		return nil, status.Error(codes.FailedPrecondition, "role persistence not configured")
	}
	spaceID, err := parseUUIDField("space_id", req.GetSpaceId())
	if err != nil {
		return nil, err
	}
	profileID, err := parseUUIDField("profile_id", req.GetProfileId())
	if err != nil {
		return nil, err
	}
	var chatID, voiceRoomID *uuid.UUID
	if req.GetChat() != nil && strings.TrimSpace(req.GetChat().GetId()) != "" {
		id, err := parseUUIDField("chat_id", req.GetChat().GetId())
		if err != nil {
			return nil, err
		}
		chatID = &id
	}
	if req.VoiceRoomId != nil && strings.TrimSpace(req.GetVoiceRoomId()) != "" {
		id, err := parseUUIDField("voice_room_id", req.GetVoiceRoomId())
		if err != nil {
			return nil, err
		}
		voiceRoomID = &id
	}
	mask, err := s.Store.GetEffectiveMask(ctx, spaceID, profileID, chatID, voiceRoomID)
	if err != nil {
		return nil, ordinaryStoreError(err)
	}
	return &rolev1.GetEffectivePermissionsResponse{
		PermissionSet: &rolev1.PermissionSet{
			EffectiveMask:   mask,
			PermissionNames: permissions.NamesFor(mask),
		},
	}, nil
}
