import 'dotenv/config';
import express from 'express';
import swaggerUi from 'swagger-ui-express';
import helmet from 'helmet';
import { rateLimit } from 'express-rate-limit';
import { migrate } from './db.js';
import { apiError, correlation, errorHandler, notFound } from './errors.js';
import { requestLogging } from './request-logging.js';
import { assertSecurityConfig, requireSession, walletSessionGate } from './auth.js';
import { deposits } from './routes/deposits.js';
import { billetera } from './routes/billetera.js';
import { health } from './routes/health.js';
import { fx } from './routes/fx.js';
import { sandbox } from './routes/sandbox.js';
import { getOpenApiSpec, openApiSource } from './openapi.js';

export { getOpenApiSpec } from './openapi.js';

export function createApp() {
  assertSecurityConfig();
  const app = express();
  app.set('trust proxy', 1);
  app.disable('x-powered-by');
  app.use(
    helmet({
      strictTransportSecurity: false,
      contentSecurityPolicy: {
        directives: {
          defaultSrc: ["'self'"],
          scriptSrc: ["'self'", "'unsafe-inline'"],
          styleSrc: ["'self'", "'unsafe-inline'"],
          imgSrc: ["'self'", 'data:'],
          connectSrc: ["'self'"],
          objectSrc: ["'none'"],
          frameAncestors: ["'none'"],
        },
      },
    }),
  );
  app.use(correlation);
  app.use(requestLogging);
  app.use(express.json({ limit: '32kb', strict: true }));

  const apiLimiter = rateLimit({
    windowMs: 60_000,
    limit: 300,
    standardHeaders: 'draft-7',
    legacyHeaders: false,
    handler: (req, _res, next) => next(apiError(429, 'RATE_LIMITED', `demasiadas solicitudes desde ${req.ip}; intenta nuevamente`)),
  });
  const authLimiter = rateLimit({
    windowMs: 15 * 60_000,
    limit: 10,
    standardHeaders: 'draft-7',
    legacyHeaders: false,
    skipSuccessfulRequests: true,
    handler: (_req, _res, next) => next(apiError(429, 'RATE_LIMITED', 'demasiados intentos; espera antes de volver a intentar')),
  });

  app.use('/api/v1', apiLimiter, (_req, res, next) => {
    res.setHeader('Cache-Control', 'no-store');
    next();
  });
  app.use('/api/v1/billetera/login', authLimiter);
  app.use('/api/v1/billetera/registro', authLimiter);

  app.use('/health', health);
  app.use('/api/v1/depositos/usd', requireSession, deposits);
  app.use('/api/v1/billetera', walletSessionGate, billetera);
  app.use('/api/v1/fx', requireSession, fx);
  app.use('/api/v1/sandbox', sandbox);

  const spec = getOpenApiSpec();
  app.get('/docs.json', (_req, res) => res.json(spec));
  app.get('/openapi.yaml', (_req, res) => {
    res.setHeader('Content-Disposition', 'attachment; filename="billetera-digital-usd-openapi.yaml"');
    res.type('application/yaml').send(openApiSource);
  });
  app.get('/openapi.json', (_req, res) => res.json(spec));
  app.use('/docs', swaggerUi.serve, swaggerUi.setup(spec, { customSiteTitle: 'Billetera Digital USD · API' }));

  app.use(notFound);
  app.use(errorHandler);
  return app;
}

const PORT = Number(process.env.PORT ?? 3001);

if (process.env.VITEST !== 'true') {
  await migrate();
  const app = createApp();
  app.listen(PORT, () => console.log(`Billetera Digital USD API en :${PORT} (fakes=${process.env.USE_FAKES ?? 'true'})`));
}
