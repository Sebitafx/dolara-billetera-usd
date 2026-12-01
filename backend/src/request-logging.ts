import type { Request, Response, NextFunction } from 'express';
import { performance } from 'node:perf_hooks';
import { correlationId } from './errors.js';

// Solo metadatos operacionales. Nunca registrar URL completa, query, body, headers ni identidad.
export function requestLogging(req: Request, res: Response, next: NextFunction): void {
  const start = performance.now();
  res.on('finish', () => {
    if (req.path.startsWith('/health/')) return;
    const status = res.statusCode;
    const event = {
      '@timestamp': new Date().toISOString(),
      level: status >= 500 ? 'error' : status >= 400 ? 'warn' : 'info',
      service: { name: 'billetera-usd-api' },
      event: { action: 'http.request', outcome: status >= 400 ? 'failure' : 'success' },
      http: { request: { method: req.method }, response: { status_code: status } },
      correlation_id: correlationId(req),
      duration_ms: Math.round(performance.now() - start),
      ...(res.locals.errorCode ? { error: { code: res.locals.errorCode } } : {}),
    };
    process.stdout.write(`${JSON.stringify(event)}\n`);
  });
  next();
}
