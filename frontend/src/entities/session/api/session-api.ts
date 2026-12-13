import { apiRequest } from '@/shared/api'

export interface SessionUser {
  id: string
  email: string
  is_active: boolean
  first_name?: string
  last_name?: string
}

export interface Tokens {
  access_token: string
  refresh_token: string
  token_type: string
}

export interface TelegramChallenge {
  challenge_id: string
  expires_in: number
}

export interface Credentials {
  email: string
  password: string
}

export const sessionApi = {
  register: (credentials: Credentials) =>
    apiRequest<SessionUser>('/auth/register', {
      method: 'POST',
      body: JSON.stringify(credentials),
    }),
  login: (credentials: Credentials) =>
    apiRequest<Tokens | TelegramChallenge>('/auth/login', {
      method: 'POST',
      body: JSON.stringify(credentials),
    }),
  confirmLogin: (challengeId: string, code: string) =>
    apiRequest<Tokens>('/auth/login/confirm', {
      method: 'POST',
      body: JSON.stringify({ challenge_id: challengeId, code }),
    }),
  refresh: (refreshToken: string) =>
    apiRequest<Tokens>('/auth/refresh', {
      method: 'POST',
      body: JSON.stringify({ refresh_token: refreshToken }),
    }),
  logout: (refreshToken: string) =>
    apiRequest<void>('/auth/logout', {
      method: 'POST',
      body: JSON.stringify({ refresh_token: refreshToken }),
    }),
}
