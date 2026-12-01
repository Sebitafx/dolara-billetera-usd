import { createHash, randomBytes, scrypt as scryptCallback, timingSafeEqual } from 'crypto';
import type { NextFunction, Request, Response } from 'express';
import { pool } from './db.js';
import { apiError } from './errors.js';

const TOKEN_BYTES = 32;
const TOKEN_PATTERN = /^[A-Za-z0-9_-]{43}$/;
const SCRYPT_KEY_LENGTH = 32;
const SCRYPT_N = 32_768;
const SCRYPT_R = 8;
const SCRYPT_P = 1;

export interface AuthContext {
  sessionId: string;
  walletId: string;
  userId: string;
  walletStatus: 'ACTIVE' | 'BLOCKED' | 'CLOSED';
}

declare global {
  namespace Express {
    interface Request {
      walletAuth?: AuthContext;
    }
  }
}

function securityPepper(): string {
  const pepper = process.env.PIN_PEPPER ?? '';
  if (isAuthRequired() && pepper.length < 32) {
    throw new Error('PIN_PEPPER debe tener al menos 32 caracteres cuando AUTH_MODE=required');
  }
  return pepper || 'solo-pruebas-locales-no-usar-en-produccion';
}

function scrypt(input: string, salt: Buffer): Promise<Buffer> {
  return new Promise((resolve, reject) => {
    scryptCallback(
      input,
      salt,
      SCRYPT_KEY_LENGTH,
      { N: SCRYPT_N, r: SCRYPT_R, p: SCRYPT_P, maxmem: 64 * 1024 * 1024 },
      (error, derivedKey) => (error ? reject(error) : resolve(derivedKey)),
    );
  });
}

function pinMaterial(pin: string): string {
  return `${pin}\0${securityPepper()}`;
}

export function isAuthRequired(): boolean {
  if (process.env.AUTH_MODE) return process.env.AUTH_MODE === 'required';
  return process.env.NODE_ENV === 'production';
}

export function assertSecurityConfig(): void {
  if (isAuthRequired()) securityPepper();
}

export async function hashPin(pin: string): Promise<string> {
  const salt = randomBytes(16);
  const hash = await scrypt(pinMaterial(pin), salt);
  return `scrypt$${SCRYPT_N}$${SCRYPT_R}$${SCRYPT_P}$${salt.toString('base64url')}$${hash.toString('base64url')}`;
}

function legacyPinHashes(pin: string): string[] {
  const legacyPrefix = Buffer.from('ZG9sYXJhLWRlbW86', 'base64').toString('utf8');
  return [
    createHash('sha256').update(`billetera-digital-usd-demo:${pin}`).digest('hex'),
    createHash('sha256').update(`${legacyPrefix}${pin}`).digest('hex'),
  ];
}

export async function verifyPin(stored: string, pin: string): Promise<{ valid: boolean; needsRehash: boolean }> {
  if (/^[0-9a-f]{64}$/i.test(stored)) {
    const storedBuffer = Buffer.from(stored, 'hex');
    const valid = legacyPinHashes(pin).some((candidate) => timingSafeEqual(storedBuffer, Buffer.from(candidate, 'hex')));
    return { valid, needsRehash: valid };
  }

  const parts = stored.split('$');
  if (parts.length !== 6 || parts[0] !== 'scrypt') return { valid: false, needsRehash: false };
  const [n, r, p] = parts.slice(1, 4).map(Number);
  if (n !== SCRYPT_N || r !== SCRYPT_R || p !== SCRYPT_P) return { valid: false, needsRehash: false };

  try {
    const salt = Buffer.from(parts[4], 'base64url');
    const expected = Buffer.from(parts[5], 'base64url');
    if (salt.length !== 16 || expected.length !== SCRYPT_KEY_LENGTH) return { valid: false, needsRehash: false };
    const actual = await scrypt(pinMaterial(pin), salt);
    return { valid: timingSafeEqual(expected, actual), needsRehash: false };
  } catch {
    return { valid: false, needsRehash: false };
  }
}

export async function burnInvalidPin(pin: string): Promise<void> {
  await scrypt(pinMaterial(pin), Buffer.alloc(16, 7));
}

function tokenHash(token: string): string {
  return createHash('sha256').update(token).digest('hex');
}

function sessionTtlMinutes(): number {
  const configured = Number(process.env.SESSION_TTL_MIN ?? 30);
  if (!Number.isInteger(configured)) return 30;
  return Math.min(1_440, Math.max(5, configured));
}

export async function createSession(walletId: string): Promise<{ accessToken: string; expiresIn: number }> {
  const accessToken = randomBytes(TOKEN_BYTES).toString('base64url');
  const expiresIn = sessionTtlMinutes() * 60;
  await pool.query(
    `INSERT INTO billetera_sessions (wallet_id, token_hash, expires_at)
     VALUES ($1, $2, now() + ($3 * interval '1 second'))`,
    [walletId, tokenHash(accessToken), expiresIn],
  );
  await pool.query(`DELETE FROM billetera_sessions WHERE wallet_id = $1 AND expires_at < now()`, [walletId]);
  return { accessToken, expiresIn };
}

export async function requireSession(req: Request, _res: Response, next: NextFunction): Promise<void> {
  if (!isAuthRequired()) return next();
  const authorization = req.header('Authorization') ?? '';
  const match = authorization.match(/^Bearer ([A-Za-z0-9_-]+)$/);
  if (!match || !TOKEN_PATTERN.test(match[1])) return next(apiError(401, 'UNAUTHORIZED', 'autenticación requerida'));

  try {
    const { rows } = await pool.query(
      `SELECT s.id AS session_id, w.id AS wallet_id, w.user_id, w.estado
         FROM billetera_sessions s
         JOIN wallets w ON w.id = s.wallet_id
        WHERE s.token_hash = $1
          AND s.revoked_at IS NULL
          AND s.expires_at > now()
        LIMIT 1`,
      [tokenHash(match[1])],
    );
    if (rows.length === 0) return next(apiError(401, 'UNAUTHORIZED', 'sesión inválida o vencida'));
    const row = rows[0];
    if (row.estado === 'BLOCKED') return next(apiError(423, 'WALLET_BLOCKED', 'billetera bloqueada'));
    if (row.estado === 'CLOSED') return next(apiError(410, 'WALLET_CLOSED', 'billetera cerrada'));
    req.walletAuth = {
      sessionId: String(row.session_id),
      walletId: String(row.wallet_id),
      userId: String(row.user_id),
      walletStatus: row.estado,
    };
    next();
  } catch (error) {
    next(error);
  }
}

export function assertWalletOwner(req: Request, walletId: string): void {
  if (isAuthRequired() && req.walletAuth?.walletId !== walletId) {
    throw apiError(403, 'FORBIDDEN', 'no puedes operar una billetera ajena');
  }
}

export function assertUserOwner(req: Request, userId: string): void {
  if (isAuthRequired() && req.walletAuth?.userId !== userId) {
    throw apiError(403, 'FORBIDDEN', 'no puedes consultar datos de otro usuario');
  }
}

export async function revokeCurrentSession(req: Request): Promise<void> {
  if (!req.walletAuth) return;
  await pool.query(`UPDATE billetera_sessions SET revoked_at = now() WHERE id = $1`, [req.walletAuth.sessionId]);
}

export function walletSessionGate(req: Request, res: Response, next: NextFunction): void {
  if ((req.method === 'POST' && req.path === '/registro') || (req.method === 'POST' && req.path === '/login')) {
    next();
    return;
  }
  void requireSession(req, res, next);
}
