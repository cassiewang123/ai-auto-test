import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import ChangePasswordModal from '../components/ChangePasswordModal';

const mockChangePassword = vi.fn().mockResolvedValue('密码修改成功');
vi.mock('../contexts/AuthContext', () => ({
  useAuth: () => ({ changePassword: mockChangePassword }),
}));

describe('ChangePasswordModal', () => {
  beforeEach(() => { mockChangePassword.mockClear(); });

  it('submits old/new password and closes on success', async () => {
    const onClose = vi.fn();
    render(<ChangePasswordModal open onClose={onClose} />);
    const inputs = document.querySelectorAll('input');
    fireEvent.change(inputs[0], { target: { value: 'OldPass123!' } });
    fireEvent.change(inputs[1], { target: { value: 'NewPass123!' } });
    fireEvent.change(inputs[2], { target: { value: 'NewPass123!' } });
    fireEvent.click(screen.getByText('确认修改'));
    await waitFor(() => {
      expect(mockChangePassword).toHaveBeenCalledWith('OldPass123!', 'NewPass123!');
    });
    await waitFor(() => expect(onClose).toHaveBeenCalled());
  });

  it('rejects mismatched confirmation', async () => {
    const onClose = vi.fn();
    render(<ChangePasswordModal open onClose={onClose} />);
    const inputs = document.querySelectorAll('input');
    fireEvent.change(inputs[0], { target: { value: 'OldPass123!' } });
    fireEvent.change(inputs[1], { target: { value: 'NewPass123!' } });
    fireEvent.change(inputs[2], { target: { value: 'Other123!' } });
    fireEvent.click(screen.getByText('确认修改'));
    await screen.findByText('两次输入的新密码不一致');
    expect(mockChangePassword).not.toHaveBeenCalled();
  });
});
