/**
 * Typed endpoints matching backend/handlers/api.py::_routes().
 * Only routes implemented so far are wrapped here — Phase 8B adds the
 * exchange/participant/wishlist/recovery surface.
 */

import type { User } from '../types';
import { apiRequest } from './client';

/** GET /users/me — actor-scoped profile. 401 when the Cognito subject
 *  has no linked internal user yet (provisioning required). */
export function getMe(token: string): Promise<User> {
  return apiRequest<User>('/users/me', { token });
}

/** POST /users/provision — first-login provisioning. Identity-scoped:
 *  accepts verified claims without an existing link. */
export function provisionUser(
  token: string,
  input: { email: string; display_name: string },
): Promise<User> {
  return apiRequest<User>('/users/provision', {
    method: 'POST',
    token,
    body: input,
  });
}
