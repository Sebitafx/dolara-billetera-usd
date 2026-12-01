import { Injectable, inject, signal, computed } from '@angular/core';
import { Router } from '@angular/router';
import { tap } from 'rxjs';
import { ApiService, Wallet } from './api.service';
import { AuthResponse } from './api-contract';

const KEY = 'billetera_digital_usd_session';

export interface Sesion extends Wallet {
  access_token: string;
  expires_at: number;
}

/** Sesión autenticada de corta duración; se elimina al cerrar la pestaña. */
@Injectable({ providedIn: 'root' })
export class AuthService {
  private api = inject(ApiService);
  private router = inject(Router);
  private _sesion = signal<Sesion | null>(AuthService.leer());

  sesion = this._sesion.asReadonly();
  logueado = computed(() => this._sesion() !== null);

  private static leer(): Sesion | null {
    try {
      localStorage.removeItem(KEY);
      const raw = sessionStorage.getItem(KEY);
      if (!raw) return null;
      const session = JSON.parse(raw) as Sesion;
      if (!session.access_token || session.expires_at <= Date.now()) {
        sessionStorage.removeItem(KEY);
        return null;
      }
      return session;
    } catch {
      return null;
    }
  }

  private guardarAuth(response: AuthResponse) {
    const s: Sesion = {
      ...response.wallet,
      access_token: response.access_token,
      expires_at: Date.now() + response.expires_in * 1000,
    };
    sessionStorage.setItem(KEY, JSON.stringify(s));
    sessionStorage.setItem('billetera_digital_usd_wallet', response.wallet.id);
    this._sesion.set(s);
  }

  private actualizarWallet(w: Wallet) {
    const current = this._sesion();
    if (!current) return;
    const updated: Sesion = { ...current, ...w };
    sessionStorage.setItem(KEY, JSON.stringify(updated));
    this._sesion.set(updated);
  }

  registro(cmd: { user_id: string; nombre: string; pin: string }) {
    return this.api.registro(cmd).pipe(tap((response) => this.guardarAuth(response)));
  }

  login(cmd: { user_id: string; pin: string }) {
    return this.api.login(cmd).pipe(tap((response) => this.guardarAuth(response)));
  }

  /** Refresca saldo/nombre desde el backend (tras operar). */
  refrescar() {
    const s = this._sesion();
    if (!s) return;
    this.api.billetera(s.id).subscribe({ next: (w) => this.actualizarWallet(w), error: () => undefined });
  }

  salir() {
    this.api.logout().subscribe({ error: () => undefined });
    sessionStorage.removeItem(KEY);
    sessionStorage.removeItem('billetera_digital_usd_wallet');
    localStorage.removeItem(KEY);
    localStorage.removeItem('billetera_digital_usd_wallet');
    this._sesion.set(null);
    this.router.navigateByUrl('/acceso');
  }
}
