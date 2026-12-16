
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';

const {
    mockGet,
    mockPut,
    mockPost,
    mockDelete,
    mockConfirm,
    mockSuccess,
    mockError,
    mockInvalidate,
    mockCachedGet,
} = vi.hoisted(() => ({
    mockGet: vi.fn(),
    mockPut: vi.fn(),
    mockPost: vi.fn(),
    mockDelete: vi.fn(),
    mockConfirm: vi.fn(),
    mockSuccess: vi.fn(),
    mockError: vi.fn(),
    mockInvalidate: vi.fn(),
    mockCachedGet: vi.fn(),
}));

vi.mock('../../../context/AuthContext', () => ({
    api: {
        get: mockGet,
        put: mockPut,
        post: mockPost,
        delete: mockDelete,
    },
}));

vi.mock('../../../context/ConfirmContext', () => ({
    useConfirm: () => mockConfirm,
}));

vi.mock('../../toast/useToast', () => ({
    useToast: () => ({
        success: mockSuccess,
        error: mockError,
    }),
}));

vi.mock('../../../utils/requestCache', () => ({
    cachedGet: mockCachedGet,
    invalidate: mockInvalidate,
}));

vi.mock('../InviteMemberModal', () => ({
    default: ({ onClose, onInvited }) => (
        <div>
            <span>Mock Invite Modal</span>
            <button onClick={onClose}>Close invite</button>
            <button
                onClick={() =>
                    onInvited({ user_id: 'new-user', email: 'new@example.com', role: 'member' })
                }
            >
                Simulate invitation
            </button>
        </div>
    ),
}));

import MembersTab from '../MembersTab';

const members = [
    {
        user_id: 'user-1',
        email: 'owner@example.com',
        role: 'admin',
        status: 'active',
    },
    {
        user_id: 'user-2',
        email: 'member@example.com',
        role: 'member',
        status: 'active',
    },
];

const pendingApprovalMember = {
    user_id: 'user-3',
    email: 'requester@example.com',
    role: 'member',
    status: 'pending_approval',
};

const pendingAcceptanceMember = {
    invite_id: 'invite-1',          // no user_id yet — uses invite_id as key
    user_id: null,
    email: 'invited@example.com',
    role: 'viewer',
    status: 'pending_acceptance',
};


describe('MembersTab', () => {
    beforeEach(() => {
        vi.clearAllMocks();

        mockCachedGet.mockImplementation((_key, fetcher) => fetcher());
        mockGet.mockResolvedValue({ data: members });
        mockConfirm.mockResolvedValue(true);
    });

    it('shows pending acceptance badge and Cancel invite button', async () => {
        mockCachedGet.mockResolvedValue([pendingAcceptanceMember]);

        render(
            <MembersTab
                workspaceId="workspace-1"
                currentUserId="user-1"
                isAdmin
                ownerId="user-1"
            />,
        );

        expect(
            await screen.findByText('Invite sent — awaiting acceptance'),
        ).toBeInTheDocument();
        expect(screen.getByText('Invited as: viewer')).toBeInTheDocument();
        expect(screen.getByTitle('Cancel invite')).toBeInTheDocument();
    });

    it('cancels a pending invite after confirmation', async () => {
        const user = userEvent.setup();

        mockCachedGet.mockResolvedValue([pendingAcceptanceMember]);
        mockDelete.mockResolvedValue({});

        render(
            <MembersTab
                workspaceId="workspace-1"
                currentUserId="user-1"
                isAdmin
                ownerId="user-1"
            />,
        );

        await screen.findByText('invited@example.com');
        await user.click(screen.getByTitle('Cancel invite'));

        await waitFor(() => {
            expect(mockDelete).toHaveBeenCalledWith(
                '/workspaces/workspace-1/invites/invite-1',
            );
        });
        expect(mockSuccess).toHaveBeenCalledWith('Invite cancelled.');
        await waitFor(() => {
            expect(screen.queryByText('invited@example.com')).not.toBeInTheDocument();
        });
    });

    it('transfers ownership to another member', async () => {
        const user = userEvent.setup();
        const mockOnOwnerChanged = vi.fn();

        mockPost.mockResolvedValue({ data: { owner_id: 'user-2' } });

        render(
            <MembersTab
                workspaceId="workspace-1"
                currentUserId="user-1"
                isAdmin
                ownerId="user-1"
                onOwnerChanged={mockOnOwnerChanged}
            />,
        );

        await screen.findByText('member@example.com');

        // Act: click the Crown (Make owner) button
        await user.click(screen.getByTitle('Make owner'));

        // Assert: correct API call
        await waitFor(() => {
            expect(mockPost).toHaveBeenCalledWith(
                '/workspaces/workspace-1/owner',
                { user_id: 'user-2' },
            );
        });
        expect(mockOnOwnerChanged).toHaveBeenCalledWith({ owner_id: 'user-2' });
        expect(mockSuccess).toHaveBeenCalledWith('member@example.com now owns this workspace.');
    });

    it('does not transfer ownership when confirmation is declined', async () => {
        const user = userEvent.setup();
        mockConfirm.mockResolvedValue(false);

        render(
            <MembersTab
                workspaceId="workspace-1"
                currentUserId="user-1"
                isAdmin
                ownerId="user-1"
            />,
        );

        await screen.findByText('member@example.com');
        await user.click(screen.getByTitle('Make owner'));

        expect(mockPost).not.toHaveBeenCalled();
    });

    it('hides all management controls for non-admin users', async () => {
        render(
            <MembersTab
                workspaceId="workspace-1"
                currentUserId="user-2"
                isAdmin={false}
                ownerId="user-1"
            />,
        );

        await screen.findByText('owner@example.com');

        expect(screen.queryByRole('combobox')).not.toBeInTheDocument();
        expect(screen.queryByTitle('Remove member')).not.toBeInTheDocument();
        expect(screen.queryByTitle('Make owner')).not.toBeInTheDocument();
    });



    it('shows pending approval badge and Approve/Decline buttons', async () => {
        // Arrange: API returns a member waiting for admin approval
        mockCachedGet.mockResolvedValue([pendingApprovalMember]);

        render(
            <MembersTab
                workspaceId="workspace-1"
                currentUserId="user-1"
                isAdmin
                ownerId="user-1"
            />,
        );

        // Assert: correct badge text is visible
        expect(
            await screen.findByText('Invitation sent — waiting approval'),
        ).toBeInTheDocument();
        expect(screen.getByText('Requested role: member')).toBeInTheDocument();

        // Assert: action buttons are rendered
        expect(screen.getByTitle('Approve request')).toBeInTheDocument();
        expect(screen.getByTitle('Decline request')).toBeInTheDocument();
    });

    it('approves a pending request and updates the member in the list', async () => {
        const user = userEvent.setup();

        // Arrange: member starts pending, API returns them as active after approval
        mockCachedGet.mockResolvedValue([pendingApprovalMember]);
        mockPost.mockResolvedValue({
            data: { ...pendingApprovalMember, status: 'active' },
        });

        render(
            <MembersTab
                workspaceId="workspace-1"
                currentUserId="user-1"
                isAdmin
                ownerId="user-1"
            />,
        );

        await screen.findByText('requester@example.com');

        // Act: click the Approve button
        await user.click(screen.getByTitle('Approve request'));

        // Assert: correct API endpoint called
        await waitFor(() => {
            expect(mockPost).toHaveBeenCalledWith(
                '/workspaces/workspace-1/members/user-3/approve',
            );
        });
        expect(mockSuccess).toHaveBeenCalledWith('Request approved.');
    });

    it('declines a pending request after confirmation', async () => {
        const user = userEvent.setup();

        mockCachedGet.mockResolvedValue([pendingApprovalMember]);
        mockDelete.mockResolvedValue({});

        render(
            <MembersTab
                workspaceId="workspace-1"
                currentUserId="user-1"
                isAdmin
                ownerId="user-1"
            />,
        );

        await screen.findByText('requester@example.com');
        await user.click(screen.getByTitle('Decline request'));

        await waitFor(() => {
            expect(mockDelete).toHaveBeenCalledWith(
                '/workspaces/workspace-1/members/user-3',
            );
        });
        expect(mockSuccess).toHaveBeenCalledWith('Request declined.');
        await waitFor(() => {
            expect(screen.queryByText('requester@example.com')).not.toBeInTheDocument();
        });
    });




    it('shows a loading state before members load', () => {
        mockCachedGet.mockReturnValue(new Promise(() => { }));

        render(
            <MembersTab
                workspaceId="workspace-1"
                currentUserId="user-1"
                isAdmin
                ownerId="user-1"
            />,
        );

        expect(screen.getByText('Loading members...')).toBeInTheDocument();
    });

    it('renders members and identifies the current user and owner', async () => {
        render(
            <MembersTab
                workspaceId="workspace-1"
                currentUserId="user-1"
                isAdmin
                ownerId="user-1"
            />,
        );

        expect(await screen.findByText('owner@example.com (you)')).toBeInTheDocument();
        expect(screen.getByText('member@example.com')).toBeInTheDocument();
        expect(screen.getByText('Owner')).toBeInTheDocument();
        expect(screen.getByText('Members (2)')).toBeInTheDocument();
    });



    it('shows an empty state when there are no members', async () => {
        mockCachedGet.mockResolvedValue([]);

        render(
            <MembersTab
                workspaceId="workspace-1"
                currentUserId="user-1"
                isAdmin={false}
                ownerId="user-1"
            />,
        );

        expect(
            await screen.findByText('No members in this workspace yet.'),
        ).toBeInTheDocument();
    });

    it('shows the Invite button only to admins', async () => {
        const { rerender } = render(
            <MembersTab
                workspaceId="workspace-1"
                currentUserId="user-1"
                isAdmin={false}
                ownerId="user-1"
            />,
        );

        await screen.findByText('owner@example.com (you)');
        expect(screen.queryByRole('button', { name: 'Invite' })).not.toBeInTheDocument();

        rerender(
            <MembersTab
                workspaceId="workspace-1"
                currentUserId="user-1"
                isAdmin
                ownerId="user-1"
            />,
        );

        expect(screen.getByRole('button', { name: 'Invite' })).toBeInTheDocument();
    });

    it('opens the invite modal and adds an invited member', async () => {
        const user = userEvent.setup();

        render(
            <MembersTab
                workspaceId="workspace-1"
                currentUserId="user-1"
                isAdmin
                ownerId="user-1"
            />,
        );

        await user.click(await screen.findByRole('button', { name: 'Invite' }));
        expect(screen.getByText('Mock Invite Modal')).toBeInTheDocument();

        await user.click(screen.getByRole('button', { name: 'Simulate invitation' }));

        expect(await screen.findByText('new@example.com')).toBeInTheDocument();
        expect(screen.getByText('Members (3)')).toBeInTheDocument();
        expect(mockInvalidate).toHaveBeenCalledWith('/workspaces/workspace-1/members');
    });

    it('updates a member role successfully', async () => {
        const user = userEvent.setup();

        mockPut.mockResolvedValue({
            data: { ...members[1], role: 'viewer' },
        });

        render(
            <MembersTab
                workspaceId="workspace-1"
                currentUserId="user-1"
                isAdmin
                ownerId="user-1"
            />,
        );

        await screen.findByText('member@example.com');

        const roleSelect = screen.getAllByRole('combobox')[0];
        await user.selectOptions(roleSelect, 'viewer');

        await waitFor(() => {
            expect(mockPut).toHaveBeenCalledWith(
                '/workspaces/workspace-1/members/user-2',
                { role: 'viewer' },
            );
        });

        expect(mockSuccess).toHaveBeenCalledWith('Role updated.');
        expect(await screen.findByText('viewer')).toBeInTheDocument();
    });

    it('shows an error toast when a role update fails', async () => {
        const user = userEvent.setup();
        mockPut.mockRejectedValue({
            response: {
                data: { detail: 'Role update failed' },
            },
        });

        render(
            <MembersTab
                workspaceId="workspace-1"
                currentUserId="user-1"
                isAdmin
                ownerId="user-1"
            />,
        );

        await screen.findByText('member@example.com');

        await user.selectOptions(screen.getAllByRole('combobox')[0], 'viewer');

        await waitFor(() => {
            expect(mockError).toHaveBeenCalledWith(
                'Role update failed'
            );
        });
    });

    it('removes a member after confirmation', async () => {
        const user = userEvent.setup();
        mockDelete.mockResolvedValue({});

        render(
            <MembersTab
                workspaceId="workspace-1"
                currentUserId="user-1"
                isAdmin
                ownerId="user-1"
            />,
        );

        await screen.findByText('member@example.com');
        await user.click(screen.getAllByTitle('Remove member')[0]);

        await waitFor(() => {
            expect(mockDelete).toHaveBeenCalledWith(
                '/workspaces/workspace-1/members/user-2',
            );
        });

        expect(mockSuccess).toHaveBeenCalledWith('Member removed.');
        await waitFor(() => {
            expect(screen.queryByText('member@example.com')).not.toBeInTheDocument();
        });
    });

    it('does not remove a member when confirmation is declined', async () => {
        const user = userEvent.setup();
        mockConfirm.mockResolvedValue(false);

        render(
            <MembersTab
                workspaceId="workspace-1"
                currentUserId="user-1"
                isAdmin
                ownerId="user-1"
            />,
        );

        await screen.findByText('member@example.com');
        await user.click(screen.getAllByTitle('Remove member')[0]);

        expect(mockDelete).not.toHaveBeenCalled();
        expect(screen.getByText('member@example.com')).toBeInTheDocument();
    });

    it('shows an inline error with retry instead of the empty state when initial fetch fails', async () => {
        const user = userEvent.setup();
        mockGet.mockRejectedValueOnce({ response: { data: { detail: 'Forbidden' } } });
        mockGet.mockResolvedValueOnce({ data: members });

        render(
            <MembersTab
                workspaceId="workspace-1"
                currentUserId="user-1"
                isAdmin
                ownerId="user-1"
            />,
        );

        const alert = await screen.findByRole('alert');
        expect(alert).toHaveTextContent('Forbidden');
        expect(screen.queryByText('No members in this workspace yet.')).not.toBeInTheDocument();

        await user.click(screen.getByRole('button', { name: 'Retry' }));

        expect(await screen.findByText('member@example.com')).toBeInTheDocument();
        expect(screen.queryByRole('alert')).not.toBeInTheDocument();
    });

    it('ignores a stale workspace fetch failure after switching workspaces', async () => {
        let rejectFirstWorkspace;
        mockGet.mockImplementationOnce(() => new Promise((_, rej) => { rejectFirstWorkspace = rej; }));
        mockGet.mockResolvedValueOnce({ data: members });

        const { rerender } = render(
            <MembersTab
                workspaceId="workspace-1"
                currentUserId="user-1"
                isAdmin
                ownerId="user-1"
            />,
        );

        rerender(
            <MembersTab
                workspaceId="workspace-2"
                currentUserId="user-1"
                isAdmin
                ownerId="user-1"
            />,
        );

        expect(await screen.findByText('member@example.com')).toBeInTheDocument();

        rejectFirstWorkspace({ response: { data: { detail: 'Workspace 1 failed' } } });
        await waitFor(() => expect(screen.queryByRole('alert')).not.toBeInTheDocument());
        expect(screen.getByText('member@example.com')).toBeInTheDocument();
    });

    it('shows newly invited members even if initial load failed and ignores stale retry response', async () => {
        const user = userEvent.setup();
        let resolveRetry;
        mockGet.mockRejectedValueOnce({ response: { data: { detail: 'Initial load failed' } } });
        mockGet.mockImplementationOnce(() => new Promise((res) => { resolveRetry = res; }));

        render(
            <MembersTab
                workspaceId="workspace-1"
                currentUserId="user-1"
                isAdmin
                ownerId="user-1"
            />,
        );

        expect(await screen.findByRole('alert')).toHaveTextContent('Initial load failed');

        await user.click(screen.getByRole('button', { name: 'Retry' }));
        await user.click(screen.getByRole('button', { name: 'Invite' }));
        await user.click(screen.getByRole('button', { name: 'Simulate invitation' }));

        expect(await screen.findByText('new@example.com')).toBeInTheDocument();

        resolveRetry({ data: [] });
        await waitFor(() => expect(screen.getByText('new@example.com')).toBeInTheDocument());
    });

    it('reconciles in-flight initial GET results with an earlier invitation and clears loading', async () => {
        const user = userEvent.setup();
        let resolveInitial;
        mockGet.mockImplementationOnce(() => new Promise((res) => { resolveInitial = res; }));

        render(
            <MembersTab
                workspaceId="workspace-1"
                currentUserId="user-1"
                isAdmin
                ownerId="user-1"
            />,
        );

        await user.click(screen.getByRole('button', { name: 'Invite' }));
        await user.click(screen.getByRole('button', { name: 'Simulate invitation' }));
        expect(await screen.findByText('new@example.com')).toBeInTheDocument();

        resolveInitial({ data: [members[0]] });

        expect(await screen.findByText(/owner@example\.com/)).toBeInTheDocument();
        expect(screen.getByText('new@example.com')).toBeInTheDocument();
        expect(screen.queryByText('Loading members...')).not.toBeInTheDocument();
    });

    it('hides previous workspace members when switching workspaces and ignores cross-workspace mutation completion', async () => {
        const user = userEvent.setup();
        let resolveRoleUpdate;
        let resolveWorkspace2;
        mockGet.mockResolvedValueOnce({ data: members });
        mockPut.mockImplementationOnce(() => new Promise((res) => { resolveRoleUpdate = res; }));
        mockGet.mockImplementationOnce(() => new Promise((res) => { resolveWorkspace2 = res; }));

        const { rerender } = render(
            <MembersTab
                workspaceId="workspace-1"
                currentUserId="user-1"
                isAdmin
                ownerId="user-1"
            />,
        );

        expect(await screen.findByText('member@example.com')).toBeInTheDocument();

        const roleSelect = screen.getByRole('combobox');
        await user.selectOptions(roleSelect, 'viewer');

        rerender(
            <MembersTab
                workspaceId="workspace-2"
                currentUserId="user-1"
                isAdmin
                ownerId="user-1"
            />,
        );

        expect(screen.getByText('Loading members...')).toBeInTheDocument();
        expect(screen.queryByText('member@example.com')).not.toBeInTheDocument();

        resolveRoleUpdate({ data: { ...members[1], role: 'viewer' } });
        await waitFor(() => expect(mockInvalidate).toHaveBeenCalledWith('/workspaces/workspace-1/members'));
        expect(screen.queryByText('member@example.com')).not.toBeInTheDocument();

        resolveWorkspace2({ data: [{ user_id: 'user-9', email: 'ws2@example.com', role: 'admin', status: 'active' }] });
        expect(await screen.findByText('ws2@example.com')).toBeInTheDocument();
        expect(screen.queryByText('Loading members...')).not.toBeInTheDocument();
    });

    it('hides previous workspace members when switching to a workspace whose fetch fails', async () => {
        const user = userEvent.setup();
        mockGet.mockResolvedValueOnce({ data: members });
        mockGet.mockRejectedValueOnce({ response: { data: { detail: 'Workspace 2 failed' } } });
        mockGet.mockResolvedValueOnce({
            data: [{ user_id: 'user-9', email: 'ws2@example.com', role: 'admin', status: 'active' }],
        });

        const { rerender } = render(
            <MembersTab
                workspaceId="workspace-1"
                currentUserId="user-1"
                isAdmin
                ownerId="user-1"
            />,
        );

        expect(await screen.findByText('member@example.com')).toBeInTheDocument();

        rerender(
            <MembersTab
                workspaceId="workspace-2"
                currentUserId="user-1"
                isAdmin
                ownerId="user-1"
            />,
        );

        const alert = await screen.findByRole('alert');
        expect(alert).toHaveTextContent('Workspace 2 failed');
        expect(screen.queryByText('member@example.com')).not.toBeInTheDocument();
        expect(screen.queryByText(/owner@example\.com/)).not.toBeInTheDocument();

        await user.click(screen.getByRole('button', { name: 'Retry' }));
        expect(await screen.findByText('ws2@example.com')).toBeInTheDocument();
        expect(screen.queryByRole('alert')).not.toBeInTheDocument();
    });

    it('ignores an older request failing after a newer refresh succeeds for the same workspace', async () => {
        let rejectFirstFetch;
        let resolveSecondFetch;
        mockGet.mockImplementationOnce(() => new Promise((_, rej) => { rejectFirstFetch = rej; }));
        mockGet.mockImplementationOnce(() => new Promise((res) => { resolveSecondFetch = res; }));
        mockGet.mockResolvedValueOnce({
            data: [{ user_id: 'user-10', email: 'refreshed@example.com', role: 'member', status: 'active' }],
        });

        const { rerender } = render(
            <MembersTab
                workspaceId="workspace-1"
                currentUserId="user-1"
                isAdmin
                ownerId="user-1"
            />,
        );

        rerender(
            <MembersTab
                workspaceId="workspace-2"
                currentUserId="user-1"
                isAdmin
                ownerId="user-1"
            />,
        );

        rerender(
            <MembersTab
                workspaceId="workspace-1"
                currentUserId="user-1"
                isAdmin
                ownerId="user-1"
            />,
        );

        expect(await screen.findByText('refreshed@example.com')).toBeInTheDocument();

        rejectFirstFetch({ response: { data: { detail: 'Stale workspace-1 error' } } });
        resolveSecondFetch({
            data: [{ user_id: 'user-20', email: 'stale-ws2@example.com', role: 'member', status: 'active' }],
        });

        await waitFor(() => expect(screen.queryByRole('alert')).not.toBeInTheDocument());
        expect(screen.getByText('refreshed@example.com')).toBeInTheDocument();
        expect(screen.queryByText('stale-ws2@example.com')).not.toBeInTheDocument();
    });

    it('keeps workspace B unaffected when an ownership transfer from workspace A completes after switching', async () => {
        const user = userEvent.setup();
        const mockOnOwnerChanged = vi.fn();
        let resolveOwnerTransfer;
        let resolveWorkspace2;
        mockGet.mockResolvedValueOnce({ data: members });
        mockPost.mockImplementationOnce(() => new Promise((res) => { resolveOwnerTransfer = res; }));
        mockGet.mockImplementationOnce(() => new Promise((res) => { resolveWorkspace2 = res; }));

        const { rerender } = render(
            <MembersTab
                workspaceId="workspace-1"
                currentUserId="user-1"
                isAdmin
                ownerId="user-1"
                onOwnerChanged={mockOnOwnerChanged}
            />,
        );

        await screen.findByText('member@example.com');
        await user.click(screen.getByTitle('Make owner'));
        await waitFor(() => expect(mockPost).toHaveBeenCalledWith('/workspaces/workspace-1/owner', { user_id: 'user-2' }));

        rerender(
            <MembersTab
                workspaceId="workspace-2"
                currentUserId="user-1"
                isAdmin
                ownerId="user-1"
                onOwnerChanged={mockOnOwnerChanged}
            />,
        );

        expect(screen.getByText('Loading members...')).toBeInTheDocument();

        resolveOwnerTransfer({ data: { owner_id: 'user-2' } });
        await waitFor(() => expect(mockInvalidate).toHaveBeenCalledWith('/workspaces/workspace-1/members'));
        expect(mockOnOwnerChanged).not.toHaveBeenCalled();
        expect(screen.queryByText('member@example.com')).not.toBeInTheDocument();
        expect(screen.getByText('Loading members...')).toBeInTheDocument();

        resolveWorkspace2({ data: [{ user_id: 'user-9', email: 'ws2@example.com', role: 'admin', status: 'active' }] });
        expect(await screen.findByText('ws2@example.com')).toBeInTheDocument();
        expect(screen.queryByText('Loading members...')).not.toBeInTheDocument();
    });

    it('closes the invite modal on workspace switch and preserves existing rows during same-workspace retry', async () => {
        const user = userEvent.setup();
        let resolveRetry;
        mockGet.mockRejectedValueOnce({ response: { data: { detail: 'Initial load failed' } } });
        mockGet.mockImplementationOnce(() => new Promise((res) => { resolveRetry = res; }));
        mockGet.mockResolvedValueOnce({ data: [] });

        const { rerender } = render(
            <MembersTab
                workspaceId="workspace-1"
                currentUserId="user-1"
                isAdmin
                ownerId="user-1"
            />,
        );

        expect(await screen.findByRole('alert')).toHaveTextContent('Initial load failed');

        await user.click(screen.getByRole('button', { name: 'Invite' }));
        expect(screen.getByText('Mock Invite Modal')).toBeInTheDocument();
        await user.click(screen.getByRole('button', { name: 'Simulate invitation' }));
        expect(await screen.findByText('new@example.com')).toBeInTheDocument();

        await user.click(screen.getByRole('button', { name: 'Retry' }));
        expect(screen.getByText('new@example.com')).toBeInTheDocument();
        expect(screen.queryByText('Loading members...')).not.toBeInTheDocument();

        resolveRetry({
            data: [
                members[0],
                { user_id: 'new-user', email: 'new@example.com', role: 'member', status: 'active' },
            ],
        });
        expect(await screen.findByText(/owner@example\.com/)).toBeInTheDocument();
        expect(screen.getByText('new@example.com')).toBeInTheDocument();

        await user.click(screen.getByRole('button', { name: 'Invite' }));
        expect(screen.getByText('Mock Invite Modal')).toBeInTheDocument();

        rerender(
            <MembersTab
                workspaceId="workspace-2"
                currentUserId="user-1"
                isAdmin
                ownerId="user-1"
            />,
        );

        expect(screen.queryByText('Mock Invite Modal')).not.toBeInTheDocument();
        expect(await screen.findByText('No members in this workspace yet.')).toBeInTheDocument();
    });
});
