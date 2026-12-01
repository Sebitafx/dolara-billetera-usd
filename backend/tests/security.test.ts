import { afterAll, beforeAll, describe, expect, it } from 'vitest';
import request from 'supertest';
import { randomUUID } from 'crypto';
import { pool, migrate } from '../src/db.js';
import { createApp } from '../src/index.js';

process.env.VITEST = 'true';
process.env.USE_FAKES = 'true';
process.env.AUTH_MODE = 'required';
process.env.PIN_PEPPER = 'test-pepper-de-32-caracteres-minimo-seguro';
process.env.SESSION_TTL_MIN = '30';

describe('seguridad y reglas monetarias', () => {
  const app = createApp();
  let aliceId = '';
  let bobId = '';
  let aliceToken = '';
  let bobToken = '';

  const auth = (token: string) => ({ Authorization: `Bearer ${token}` });

  beforeAll(async () => {
    await migrate();
    await pool.query(`DELETE FROM billetera_sessions`);
    await pool.query(`DELETE FROM billetera_movimientos`);
    await pool.query(`DELETE FROM wallets`);

    const alice = await request(app).post('/api/v1/billetera/registro').send({
      user_id: 'alice-segura',
      nombre: 'Alice',
      pin: '746291',
    });
    const bob = await request(app).post('/api/v1/billetera/registro').send({
      user_id: 'bob-seguro',
      nombre: 'Bob',
      pin: '395184',
    });
    expect(alice.status).toBe(201);
    expect(bob.status).toBe(201);
    aliceId = alice.body.wallet.id;
    bobId = bob.body.wallet.id;
    aliceToken = alice.body.access_token;
    bobToken = bob.body.access_token;
  });

  afterAll(async () => {
    delete process.env.AUTH_MODE;
    delete process.env.PIN_PEPPER;
    delete process.env.SESSION_TTL_MIN;
    await pool.end();
  });

  it('protege rutas y nunca expone el PIN ni su hash', async () => {
    const missing = await request(app).get(`/api/v1/billetera/wallets/${aliceId}`);
    expect(missing.status).toBe(401);
    expect(missing.body.code).toBe('UNAUTHORIZED');
    expect(missing.headers['www-authenticate']).toBe('Bearer');

    const forbidden = await request(app).get(`/api/v1/billetera/wallets/${bobId}`).set(auth(aliceToken));
    expect(forbidden.status).toBe(403);
    expect(forbidden.body.code).toBe('FORBIDDEN');

    const { rows } = await pool.query(`SELECT pin_hash FROM wallets WHERE id = $1`, [aliceId]);
    expect(String(rows[0].pin_hash)).toMatch(/^scrypt\$/);
    expect(String(rows[0].pin_hash)).not.toContain('746291');
  });

  it('rechaza montos negativos, cero, tipos numéricos y formatos ambiguos sin cambiar saldo', async () => {
    const invalid = [-1, -0.01, 0, '-0.01', '-0', '0', '00.00', '1e3', 'NaN', 'Infinity', '0x10', ' 1.00', '1.000', null];
    for (const monto of invalid) {
      const transfer = await request(app)
        .post('/api/v1/billetera/transferencias')
        .set(auth(aliceToken))
        .set('Idempotency-Key', randomUUID())
        .send({ origen_id: aliceId, destino_id: bobId, monto });
      expect(transfer.status, `transferencia aceptó ${String(monto)}`).toBe(400);

      const withdrawal = await request(app)
        .post(`/api/v1/billetera/wallets/${aliceId}/retiros`)
        .set(auth(aliceToken))
        .send({ monto });
      expect(withdrawal.status, `retiro aceptó ${String(monto)}`).toBe(400);
    }

    const alice = await request(app).get(`/api/v1/billetera/wallets/${aliceId}`).set(auth(aliceToken));
    const bob = await request(app).get(`/api/v1/billetera/wallets/${bobId}`).set(auth(bobToken));
    expect(alice.body.balance).toBe('0.00');
    expect(bob.body.balance).toBe('0.00');
  });

  it('serializa concurrencia: no permite sobregiro y una idempotencia acredita una sola vez', async () => {
    const funding = await request(app)
      .post(`/api/v1/billetera/wallets/${aliceId}/depositos`)
      .set(auth(aliceToken))
      .send({ monto: '100.00' });
    expect(funding.status).toBe(201);

    const replayKey = randomUUID();
    const replays = await Promise.all(
      Array.from({ length: 10 }, () =>
        request(app)
          .post('/api/v1/billetera/transferencias')
          .set(auth(aliceToken))
          .set('Idempotency-Key', replayKey)
          .send({ origen_id: aliceId, destino_id: bobId, monto: '10.00' }),
      ),
    );
    expect(replays.filter((response) => response.status === 201)).toHaveLength(1);
    expect(replays.every((response) => response.status === 201 || response.status === 200)).toBe(true);

    const concurrent = await Promise.all(
      [randomUUID(), randomUUID()].map((key) =>
        request(app)
          .post('/api/v1/billetera/transferencias')
          .set(auth(aliceToken))
          .set('Idempotency-Key', key)
          .send({ origen_id: aliceId, destino_id: bobId, monto: '80.00' }),
      ),
    );
    expect(concurrent.map((response) => response.status).sort()).toEqual([201, 422]);

    const alice = await request(app).get(`/api/v1/billetera/wallets/${aliceId}`).set(auth(aliceToken));
    const bob = await request(app).get(`/api/v1/billetera/wallets/${bobId}`).set(auth(bobToken));
    expect(alice.body.balance).toBe('10.00');
    expect(bob.body.balance).toBe('90.00');
  });

  it('evita enumeración de usuarios, respeta bloqueo y revoca la sesión', async () => {
    const unknown = await request(app).post('/api/v1/billetera/login').send({ user_id: 'nadie-existe', pin: '111111' });
    const wrong = await request(app).post('/api/v1/billetera/login').send({ user_id: 'alice-segura', pin: '111111' });
    expect(unknown.status).toBe(401);
    expect(wrong.status).toBe(401);
    expect(unknown.body).toMatchObject({ code: 'CREDENCIALES_INVALIDAS', message: wrong.body.message });

    await pool.query(`UPDATE wallets SET estado = 'BLOCKED' WHERE id = $1`, [bobId]);
    const blocked = await request(app).get(`/api/v1/billetera/wallets/${bobId}`).set(auth(bobToken));
    expect(blocked.status).toBe(423);
    expect(blocked.body.code).toBe('WALLET_BLOCKED');
    await pool.query(`UPDATE wallets SET estado = 'ACTIVE' WHERE id = $1`, [bobId]);

    const logout = await request(app).post('/api/v1/billetera/logout').set(auth(aliceToken)).send({});
    expect(logout.status).toBe(204);
    const revoked = await request(app).get(`/api/v1/billetera/wallets/${aliceId}`).set(auth(aliceToken));
    expect(revoked.status).toBe(401);
  });
});
