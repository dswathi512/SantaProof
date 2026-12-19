import { render, screen } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

const cognito = vi.hoisted(() => ({
  getAuthUser: vi.fn(),
  getAccessToken: vi.fn(),
  signInUser: vi.fn(),
  signUpUser: vi.fn(),
  confirmSignUpUser: vi.fn(),
  requestPasswordReset: vi.fn(),
  confirmPasswordReset: vi.fn(),
  signOutUser: vi.fn(),
}));

vi.mock('./auth/cognito', () => cognito);
vi.mock('./api/endpoints', () => ({
  getMe: vi.fn(),
  provisionUser: vi.fn(),
}));

import App from './App';

beforeEach(() => {
  vi.clearAllMocks();
  cognito.getAuthUser.mockResolvedValue(null);
});

describe('App', () => {
  it('renders the SantaProof landing page', async () => {
    render(<App />);
    expect(
      await screen.findByRole('heading', {
        name: /make christmas a little more magical/i,
      }),
    ).toBeInTheDocument();
    expect(screen.getAllByText(/santaproof/i).length).toBeGreaterThan(0);
  });
});
