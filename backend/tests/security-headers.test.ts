import { describe, expect, it } from 'vitest';
import request from 'supertest';
import { createApp } from '../src/index.js';

describe('cabeceras HTTP de la billetera', () => {
  const app = createApp();

  it('entrega salud con protección contra MIME sniffing y framing', async () => {
    const response = await request(app).get('/health/live');
    expect(response.status).toBe(200);
    expect(response.headers['x-content-type-options']).toBe('nosniff');
    expect(response.headers['content-security-policy']).toContain("frame-ancestors 'none'");
    expect(response.headers).not.toHaveProperty('x-powered-by');
  });

  it('impide cachear la respuesta 404 de la API', async () => {
    const response = await request(app).get('/api/v1/control-cabeceras');
    expect(response.status).toBe(404);
    expect(response.headers['cache-control']).toBe('no-store');
  });
});
