import { readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import path from 'node:path';

const ROOT = fileURLToPath(new URL('..', import.meta.url));
const TOKEN_FILE = path.isAbsolute(process.env.LINKEDIN_TOKEN_FILE ?? '')
  ? process.env.LINKEDIN_TOKEN_FILE
  : path.join(ROOT, process.env.LINKEDIN_TOKEN_FILE ?? '.secrets/linkedin-token.json');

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
  const token = (process.env.LINKEDIN_ACCESS_TOKEN ?? '').trim();
  const personUrn = (process.env.LINKEDIN_PERSON_URN ?? '').trim();
  if (token) {
    if (!personUrn) {
      throw new Error('set both LINKEDIN_ACCESS_TOKEN and LINKEDIN_PERSON_URN, or neither');
    }
    return {
      accessToken: token,
      personUrn,
      scope: process.env.LINKEDIN_SCOPE ?? '',
      expiresAt: process.env.LINKEDIN_TOKEN_EXPIRES_AT ?? '',
      source: 'env',
    };
  }
  if (personUrn) return null;

  let raw;
  try {
    raw = readFileSync(TOKEN_FILE, 'utf8');
  } catch (error) {
    if (error.code === 'ENOENT') return null;
    throw error;
  }

  const stored = JSON.parse(raw);
  if (typeof stored?.accessToken !== 'string' || !stored.accessToken || typeof stored?.personUrn !== 'string' || !stored.personUrn) {
    throw new Error(`invalid token file ${TOKEN_FILE}: missing accessToken or personUrn`);
  }
  return { ...stored, source: 'file' };
}

export function apiHeaders(auth: LinkedInAuth) {
  return {
    Authorization: `Bearer ${auth.accessToken}`,
    'LinkedIn-Version': VERSION,
    'X-Restli-Protocol-Version': '2.0.0',
  };
}
