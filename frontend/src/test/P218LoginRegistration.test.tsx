import { render, screen } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { MemoryRouter } from 'react-router-dom';
import LoginPage from '../pages/LoginPage';

const mocks = vi.hoisted(() => ({
  registrationConfig: vi.fn(),
  register: vi.fn(),
  login: vi.fn(),
}));

vi.mock('../contexts/AuthContext', () => ({
  useAuth: () => ({ login: mocks.login }),
  authApi: {
    register: (...args: unknown[]) => mocks.register(...args),
    registrationConfig: (...args: unknown[]) => mocks.registrationConfig(...args),
  },
}));

function mockMatchMedia() {
  Object.defineProperty(window, 'matchMedia', {
    configurable: true,
    value: vi.fn().mockImplementation((query: string) => ({
      matches: false,
      media: query,
      onchange: null,
      addListener: vi.fn(),
      removeListener: vi.fn(),
      addEventListener: vi.fn(),
      removeEventListener: vi.fn(),
      dispatchEvent: vi.fn(),
    })),
  });
}

describe('P2-18 登录页公开注册开关', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    mockMatchMedia();
  });

  it('公开注册关闭时隐藏注册入口并提示联系管理员', async () => {
    mocks.registrationConfig.mockResolvedValue({
      data: { public_registration_enabled: false },
    });
    render(
      <MemoryRouter>
        <LoginPage />
      </MemoryRouter>
    );
    expect(await screen.findByTestId('registration-closed-hint')).toHaveTextContent(
      '公开注册已关闭，请联系管理员创建账号'
    );
    expect(screen.queryByTestId('register-link')).toBeNull();
  });

  it('公开注册开启时展示注册首个管理员入口', async () => {
    mocks.registrationConfig.mockResolvedValue({
      data: { public_registration_enabled: true },
    });
    render(
      <MemoryRouter>
        <LoginPage />
      </MemoryRouter>
    );
    expect(await screen.findByTestId('register-link')).toBeInTheDocument();
    expect(screen.queryByTestId('registration-closed-hint')).toBeNull();
  });
});
