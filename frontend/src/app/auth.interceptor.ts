import { HttpInterceptorFn } from '@angular/common/http';

const SESSION_KEY = 'billetera_digital_usd_session';

export const authInterceptor: HttpInterceptorFn = (req, next) => {
  if (!req.url.startsWith('/api/v1/')) return next(req);
  try {
    const raw = sessionStorage.getItem(SESSION_KEY);
    if (!raw) return next(req);
    const session = JSON.parse(raw) as { access_token?: string; expires_at?: number };
    if (!session.access_token || !session.expires_at || session.expires_at <= Date.now()) {
      sessionStorage.removeItem(SESSION_KEY);
      return next(req);
    }
    return next(req.clone({ setHeaders: { Authorization: `Bearer ${session.access_token}` } }));
  } catch {
    sessionStorage.removeItem(SESSION_KEY);
    return next(req);
  }
};
