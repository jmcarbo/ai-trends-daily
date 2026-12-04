import { readFileSync } from 'node:fs';

export type LinkedInAuth = {
  accessToken: string;
  personUrn: string;
  scope: string;
  expiresAt: string;
  source: 'env' | 'file';
};

export const API = 'https://api.linkedin.com';
export const VERSION = '202611';

export function loadLinkedInAuth(): LinkedInAuth | null {
  const token = process.env.LINKEDIN_ACCESS_TOKEN;
  const personUrn = process.env.LINKEDIN_PERSON_URN;
  if (token && personUrn) {
    return {
      accessToken: token,
      personUrn,
      scope: process.env.LINKEDIN_SCOPE ?? 'w_member_social',
      expiresAt: '',
      source: 'env',
    };
  }

  try {
    const stored = JSON.parse(readFileSync('.secrets/linkedin-token.json', 'utf8'));
    return { ...stored, source: 'file' };
  } catch {
    return null;
  }
}

export function apiHeaders(auth: LinkedInAuth) {
  return {
    Authorization: `Bearer ${auth.accessToken}`,
    'LinkedIn-Version': VERSION,
    'X-Restli-Protocol-Version': '2.0.0',
  };
}
